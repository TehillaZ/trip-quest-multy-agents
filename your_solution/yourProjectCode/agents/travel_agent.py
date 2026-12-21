"""Travel Agent (orchestrator): runs the team and returns the trip_plan and the trace.

The specialists never talk to each other. Every message goes through the Travel Agent, and every
message becomes one line in the trace. Order of work:
  1. Constraints Agent screens the destinations; Budget Agent sets the envelope (before booking).
  2. The Travel Agent ranks the legal and affordable destinations (its one LLM decision).
  3. Logistics proposes a skeleton; both checkers check it; on a veto it goes back, up to 3 rounds.
  4. Itinerary fills the days; same loop. If after round 3 only the budget still vetoes, the
     Travel Agent applies the Budget Agent's own savings, re-checked by both checkers.
  5. A destination that cannot pass -> the next one. None left -> infeasible: violated
     constraints, at least 2 complete alternatives (each built and checked by the same
     pipeline under its `relaxes`), and one question for Noa.
Priority on conflicts: constraints > budget > wishes. Nothing is compromised silently.
Languages: the trace (and the terminal) is English. What Noa reads in the plan is Hebrew:
the question for her, the alternatives' summaries and the trade-offs.
"""

import copy
import json
import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from agents.budget_agent import (activity_reserve_pp, apply_saving, calculate_costs, check_budget,
                                 destination_floor, relaxation_prices, set_envelope)
from agents.constraints_agent import Verdict, check_plan, check_skeleton, index_by_id, screen_destinations
from agents.itinerary_agent import is_repeatable, propose_itinerary
from agents.logistics_agent import propose_skeleton
from agents.proposal_format import Stage, format_problems
from common.llm_client import ask_llm
from common.wishes import WISH_MATCHERS, unmet_wishes

AGENT_NAME = "travel_agent"
PROMPT_PATH = Path(__file__).parent / "prompts" / "travel_agent.md"
MAX_ROUNDS = 3                 # revision rounds per proposal (skeleton, then days)
MAX_SAVINGS_STEPS = 6          # Budget Agent savings the Travel Agent may apply after round 3
MAX_ALTERNATIVES = 3           # complete alternatives to build when infeasible (at least 2 required)
NEVER_OFFERED = {"passport"}   # an alternative that ignores a passport law would not let Yael board
BUDGET_MARGIN = 1.15           # a relaxed budget: the cheapest trip + activities, plus 15%
CALL_RETRY_WAIT_SECONDS = 30   # a failed model call (e.g. 503 "high demand") is tried once more after this

logger = logging.getLogger(__name__)
PLACE_EN = {"ETH": "Eilat", "ATH": "Athens", "LON": "London"}

VIOLATION_LABEL = {
    "passport": "passport", "abroad_only": "abroad only", "destination_not_allowed": "destination not allowed",
    "everyone_travels": "everyone travels", "unknown_id": "unknown id", "wrong_city": "wrong city",
    "transport": "transport", "lodging": "lodging", "steps": "stairs", "activity": "activity",
    "dietary": "diet", "timing": "timing", "overlap": "overlap", "documents": "documents",
    "format": "structure", "cannot_price": "cannot price", "group_budget": "group budget",
    "personal_budget": "personal budget", "no_room_for_activities": "no money left for activities",
}
RELAX_LABEL = {"budget": "over budget", "abroad_only": "not abroad", "everyone_travels": "not everyone travels",
               "passport": "ignoring a passport rule"}
SAVING_HE = {"cheaper_transport": "תחבורה זולה יותר", "cheaper_hotel": "מלון זול יותר",
             "share_room": "חדר משותף", "skip_activity": "ויתור על פעילות"}  # trade-offs are for Noa


# --- The trace: one line per message ------------------------------------------------

@dataclass
class Trace:
    events: list = field(default_factory=list)

    def log(self, agent: str, action: str, summary: str, round_: int, **details) -> None:
        event = {"step": len(self.events) + 1, "agent": agent, "action": action,
                 "summary": summary, "round": round_}
        if details:
            event["details"] = details
        self.events.append(event)
        logger.info("[%d] %s %s (round %d): %s", event["step"], agent, action, round_, summary)


@dataclass
class Team:
    """The LLM calls, injectable so tests can run the whole flow with fakes."""
    propose_skeleton: callable = propose_skeleton
    propose_itinerary: callable = propose_itinerary
    ask: callable = ask_llm  # the Travel Agent's own LLM call (ranking destinations)


# --- Naming helpers --------------------------------------------------------------------

def place_name(destination: str) -> str:
    """'ETH' -> 'Eilat' for the English trace (the data pack names places in Hebrew)."""
    return PLACE_EN.get(destination, destination)


def place_he(world: dict, destination: str) -> str:
    return world["rules"]["destinations"][destination]["name"]


def person(traveler_id: str) -> str:
    return traveler_id.capitalize()


def name_he(scenario: dict, traveler_id: str) -> str:
    return next((t["name"] for t in scenario["travelers"] if t["id"] == traveler_id), traveler_id)


def violations_text(violations: list[dict]) -> str:
    """'stairs: H-ETH-3 has 24 steps...; personal budget: ...' (the details are the checkers' own words)."""
    return "; ".join(f"{VIOLATION_LABEL.get(v['type'], v['type'])}: {v['detail']}" for v in violations)


def ils(amount: float) -> str:
    return f"{round(amount):,} ILS"


def shekels(amount: float) -> str:
    return f"{round(amount):,} ₪"


# --- Step 1: screening and the envelope ------------------------------------------------

def screening_reasons(scenario: dict, world: dict, destination: str, violations: list[dict]) -> list[str]:
    """Why a destination was ruled out, for the trace and violated_constraints."""
    place = place_name(destination)
    travelers = {t["id"]: t for t in scenario["travelers"]}
    reasons = []
    for v in violations:
        if v["type"] == "passport":
            t = travelers[v["traveler_id"]]
            reasons.append(f"{person(t['id'])}'s passport is valid until {t['passport_expires']}, "
                           f"not enough for the entry rules of {place}")
        elif v["type"] == "abroad_only":
            reasons.append(f"{place} is not abroad, and management approved only a trip abroad")
        elif v["type"] == "destination_not_allowed":
            reasons.append(f"{place} is not on the scenario's list of allowed destinations")
        else:
            reasons.append(f"{place}: {v['detail']}")
    return reasons


def budget_reasons(scenario: dict, world: dict, entry: dict) -> list[str]:
    place = place_name(entry["destination"])
    if not entry["possible"]:
        return [f"no way to get to {place} and back on these dates, or no hotel that suits everyone"]
    reasons = []
    if entry["floor_total"] > scenario["group_budget_ils"]:
        reasons.append(f"the cheapest trip to {place} costs {ils(entry['floor_total'])}, "
                       f"over the budget of {ils(scenario['group_budget_ils'])}")
    reserve = activity_reserve_pp(scenario)
    for t in scenario["travelers"]:
        cap = t["personal_budget_ils"]
        if cap is not None and entry["personal_floor"][t["id"]] + reserve > cap:
            reasons.append(f"{person(t['id'])}'s cheapest share in {place} ({ils(entry['personal_floor'][t['id']])}) "
                           f"doesn't leave {ils(reserve)} for activities within the personal cap ({ils(cap)})")
    return reasons


def screen_and_envelope(scenario: dict, world: dict, trace: Trace) -> tuple[list[str], dict, list[str]]:
    """Constraints screening, then the Budget envelope. Returns (candidates, envelope, reasons)."""
    screening = screen_destinations(scenario, world)
    reasons = []
    for destination, violations in screening["rejected"].items():
        why = screening_reasons(scenario, world, destination, violations)
        reasons += why
        trace.log("constraints", "veto", f"Rules out {place_name(destination)}: " + "; ".join(why), 1)
    eligible = screening["eligible_destinations"]
    trace.log("constraints", "approve",
              "Legal for the whole group: " + (", ".join(place_name(d) for d in eligible) or "none"), 1)

    envelope = set_envelope(scenario, world, eligible)
    candidates = []
    for destination, entry in envelope["destinations"].items():
        place = place_name(destination)
        if entry.get("affordable"):
            candidates.append(destination)
            trace.log("budget", "propose", f"{place}: the cheapest trip is {ils(entry['floor_total'])}, "
                      f"up to {ils(entry['skeleton_max'])} allowed for transport and hotel", 1)
        else:
            why = budget_reasons(scenario, world, entry)
            reasons += why
            trace.log("budget", "veto", f"{place} doesn't fit the budget: " + "; ".join(why), 1)
    return candidates, envelope, reasons


# --- Step 2: ranking the destinations (the Travel Agent's LLM decision) ---------------

def wish_counts(world: dict, destination: str) -> dict:
    activities = [a for a in world["activities"] if a["city"] == destination]
    return {wish: sum(1 for a in activities if matches(a)) for wish, (_, matches) in WISH_MATCHERS.items()}


def ranking_input(scenario: dict, world: dict, candidates: list[str], envelope: dict, rejected: list[str]) -> dict:
    min_steps = min((t["max_steps"] for t in scenario["travelers"] if t["max_steps"] is not None), default=None)
    rows = []
    for destination in candidates:
        entry = envelope["destinations"][destination]
        hotels = [h for h in world["hotels"] if h["city"] == destination]
        rows.append({
            "id": destination, "name": place_name(destination),
            "abroad": world["rules"]["destinations"][destination]["abroad"],
            "cheapest_trip_ils": entry["floor_total"],
            "money_left_after_cheapest_ils": scenario["group_budget_ils"] - entry["floor_total"],
            "activities_for_wish": wish_counts(world, destination),
            "quiet_hotel_for_everyone": any(h["quiet"] and (min_steps is None or h["steps"] <= min_steps) for h in hotels),
            "entry_documents": world["rules"]["destinations"][destination]["documents"],
        })
    return {
        "travelers": [{k: t[k] for k in ("id", "wishes", "notes", "personal_budget_ils")} for t in scenario["travelers"]],
        "group_budget_ils": scenario["group_budget_ils"],
        "trip": scenario["trip"],
        "candidates": rows,
        "rejected": rejected,
    }


def rank_destinations(scenario: dict, world: dict, candidates: list[str], envelope: dict,
                      rejected: list[str], team: Team, trace: Trace) -> list[str]:
    """The model ranks; code checks the ranking. Any problem -> cheapest first (and the trace says so)."""
    cheapest_first = sorted(candidates, key=lambda d: envelope["destinations"][d]["floor_total"])
    if len(candidates) == 1:
        trace.log(AGENT_NAME, "propose", f"One possible destination: {place_name(candidates[0])}", 1)
        return candidates
    try:
        answer = team.ask(PROMPT_PATH.read_text(encoding="utf-8"),
                          json.dumps(ranking_input(scenario, world, candidates, envelope, rejected), ensure_ascii=False))
        ranking = answer.get("ranking") if isinstance(answer, dict) else None
        if not isinstance(ranking, list) or sorted(ranking) != sorted(candidates):
            raise ValueError(f"ranking {ranking!r} is not an order of {candidates}")
        trace.log(AGENT_NAME, "propose", "Destination order: " + " -> ".join(place_name(d) for d in ranking)
                  + f". {answer.get('reason', '')}", 1)
        return ranking
    except Exception as error:  # the LLM failed or answered nonsense: code decides, and says so
        logger.warning("Travel Agent: ranking failed (%s), cheapest first", error)
        trace.log(AGENT_NAME, "propose", "The model's ranking failed, so trying cheapest first: "
                  + " -> ".join(place_name(d) for d in cheapest_first), 1)
        return cheapest_first


# --- Steps 3-4: one proposal, up to 3 rounds -------------------------------------------

@dataclass
class Context:
    """What one planning attempt needs: who plans (relaxed scenario), what is checked (original + relaxes)."""
    scenario: dict          # the original scenario: rules are always checked against it
    planning: dict          # the scenario the proposers and the Budget Agent work with (maybe relaxed)
    world: dict
    destination: str
    relaxes: set
    team: Team
    trace: Trace
    label: str = ""         # "" for the main plan, "Alternative 2 (...): " for an alternative

    @property
    def traveler_ids(self) -> list[str]:
        return [t["id"] for t in self.planning["travelers"]]

    def with_ids(self, proposal: dict) -> dict:
        """Name who travels when not everyone does (the checkers and the validator read traveler_ids)."""
        if "everyone_travels" in self.relaxes:
            return {**proposal, "traveler_ids": self.traveler_ids}
        return proposal

    def check(self, proposal: dict) -> dict:
        rule_check = check_plan if "days" in proposal else check_skeleton
        return {"constraints": rule_check(self.scenario, self.world, proposal, self.relaxes - {"budget"}),
                "budget": check_budget(self.planning, self.world, proposal)}


def feedback_for(verdicts: dict, proposal: dict) -> list[dict]:
    """What goes back to the proposer: constraints first (priority), then money, then its own last answer."""
    feedback = [{"agent": "constraints", **v} for v in verdicts["constraints"]["violations"]]
    budget = verdicts["budget"]
    feedback += [{"agent": "budget", **v} for v in budget["violations"]]
    if budget["savings_options"]:
        feedback.append({"agent": "budget", "type": "savings_options",
                         "options": [{k: o[k] for k in ("action", "detail", "saves_total")} for o in budget["savings_options"]]})
    if "days" in proposal:
        feedback.append({"agent": AGENT_NAME, "type": "your_last_days", "days": proposal["days"]})
    else:
        feedback.append({"agent": AGENT_NAME, "type": "your_last_proposal",
                         "proposal": {k: proposal[k] for k in ("destination", "transport", "lodging")}})
    return feedback


def stage_of(proposal: dict) -> str:
    return Stage.PLAN if "days" in proposal else Stage.SKELETON


def describe(proposal: dict) -> str:
    """One line for the trace. A broken answer (e.g. JSON cut off) is said to be broken, never crashes:
    the Constraints Agent then vetoes its structure and the proposer gets another round."""
    problems = format_problems(proposal, stage_of(proposal))
    if problems:
        return f"broken answer ({len(problems)} structure problems, e.g. {problems[0]})"
    if "days" in proposal:
        items = sum(len(d["items"]) for d in proposal["days"])
        return f"{items} activities in {len(proposal['days'])} days"
    transport = " + ".join(b["transport_id"] for b in proposal["transport"])
    hotels = ", ".join(s["hotel_id"] for s in proposal["lodging"])
    return f"{transport}, hotel {hotels}"


def log_verdicts(ctx: Context, verdicts: dict, round_: int) -> bool:
    """One trace line per checker. True if both approved."""
    approved = True
    for agent in ("constraints", "budget"):
        verdict = verdicts[agent]
        if verdict["verdict"] == Verdict.APPROVE:
            note = f", {ils(verdict['budget_left'])} left" if agent == "budget" else ""
            ctx.trace.log(agent, "approve", f"{ctx.label}Approved{note}", round_)
        else:
            approved = False
            ctx.trace.log(agent, "veto", f"{ctx.label}Vetoed: {violations_text(verdict['violations'])}", round_)
    return approved


def log_self_check(ctx: Context, agent: str, result: dict, phase: str, round_: int, action: str) -> str:
    """Every self-check attempt that found problems is one trace line: nothing the proposer fixed
    with the checkers' functions stays hidden. The first line is the proposal, the rest revisions.
    Returns the action for the line of the final answer."""
    for entry in result.get("self_check", [])[:-1]:
        problems = entry["problems"]
        sample = "; ".join(problems[:3]) + (f" and {len(problems) - 3} more" if len(problems) > 3 else "")
        ctx.trace.log(agent, action, f"{ctx.label}{phase}, self-check, attempt {entry['attempt']}: "
                      f"{len(problems)} problems, fixing and trying again. {sample}", round_)
        action = "revise"
    return action


def repair_budget(ctx: Context, proposal: dict, verdicts: dict, applied: list[dict]) -> tuple[dict, dict] | None:
    """After round 3, if only the budget vetoes: apply the Budget Agent's own savings one by one,
    each re-checked by both checkers. Returns (proposal, verdicts) when both approve, else None."""
    for _ in range(MAX_SAVINGS_STEPS):
        if verdicts["constraints"]["verdict"] != Verdict.APPROVE:
            return None  # constraints first: a saving never buys a broken rule
        if verdicts["budget"]["verdict"] == Verdict.APPROVE:
            return proposal, verdicts
        options = verdicts["budget"]["savings_options"]
        if not options:
            return None
        option = options[0]
        changed = apply_saving(ctx.planning, ctx.world, proposal, verdicts["budget"]["violations"], option)
        if changed is None:
            return None
        applied.append(option)
        ctx.trace.log(AGENT_NAME, "revise", f"{ctx.label}Applies the Budget Agent's saving: {option['detail']} "
                      f"(saves {ils(option['saves_total'])})", MAX_ROUNDS)
        proposal = ctx.with_ids(changed)
        verdicts = ctx.check(proposal)
        log_verdicts(ctx, verdicts, MAX_ROUNDS)
    return (proposal, verdicts) if verdicts["budget"]["verdict"] == Verdict.APPROVE else None


def run_phase(ctx: Context, propose, phase: str) -> dict:
    """Propose -> check -> send back, up to MAX_ROUNDS. Returns {ok, proposal, notes, savings, problems}."""
    feedback = []
    for round_ in range(1, MAX_ROUNDS + 1):
        result = propose(feedback)
        agent = result["agent"]
        action = "propose" if round_ == 1 else "revise"
        if "error" in result:  # the model is busy or down: wait and ask once more before giving up
            ctx.trace.log(agent, action, f"{ctx.label}{phase}: the model call failed ({result['error']}), "
                          f"trying again in {CALL_RETRY_WAIT_SECONDS} seconds", round_)
            time.sleep(CALL_RETRY_WAIT_SECONDS)
            result = propose(feedback)
        if "error" in result:
            ctx.trace.log(agent, action, f"{ctx.label}{phase}: the model call failed ({result['error']})", round_)
            return {"ok": False, "problems": [f"{phase}: the model call failed"]}
        proposal = ctx.with_ids(result["proposal"])
        action = log_self_check(ctx, agent, result, phase, round_, action)
        chosen = f" (chose attempt {result['chosen_attempt']} of {result['attempts']})" if result.get("attempts", 1) > 1 else ""
        ctx.trace.log(agent, action, f"{ctx.label}{phase}: {describe(proposal)}{chosen}", round_)
        if "days" in proposal and not format_problems(proposal, Stage.PLAN):
            proposal = tidy_days(ctx, proposal, round_)
        verdicts = ctx.check(proposal)
        if log_verdicts(ctx, verdicts, round_):
            return {"ok": True, "proposal": proposal, "notes": result.get("notes", {}), "savings": [], "round": round_}
        if round_ < MAX_ROUNDS:
            feedback = feedback_for(verdicts, proposal)
            ctx.trace.log(AGENT_NAME, "revise", f"{ctx.label}Sends it back to {agent} "
                          f"({len(verdicts['constraints']['violations'])} rule vetoes, "
                          f"{len(verdicts['budget']['violations'])} budget vetoes)", round_ + 1)

    applied = []
    repaired = repair_budget(ctx, proposal, verdicts, applied)
    if repaired:
        return {"ok": True, "proposal": repaired[0], "notes": result.get("notes", {}), "savings": applied,
                "round": MAX_ROUNDS}
    problems = [violations_text(verdicts["constraints"]["violations"] + verdicts["budget"]["violations"])]
    return {"ok": False, "problems": [f"{phase}: {p}" for p in problems if p]}


# --- Tidy: repeats the checkers allow but nobody wants -------------------------------------

def drop_repeats(plan: dict, activities: dict) -> tuple[dict, list[str]]:
    """Each traveler keeps the first visit to an activity; later visits lose that traveler, and an
    item nobody is left in is removed. Meals may repeat. Only removes, so it can only make the plan cheaper."""
    tidy, seen, removed = copy.deepcopy(plan), set(), []
    for day in tidy["days"]:
        kept_items = []
        for item in day["items"]:
            if is_repeatable(activities, item["activity_id"]):
                kept_items.append(item)
                continue
            stays = [tid for tid in item["traveler_ids"] if (tid, item["activity_id"]) not in seen]
            gone = [tid for tid in item["traveler_ids"] if tid not in stays]
            if gone:
                removed.append(f"{item['activity_id']} on {day['date']} ({', '.join(gone)})")
            seen.update((tid, item["activity_id"]) for tid in stays)
            if stays:
                kept_items.append({**item, "traveler_ids": stays})
        day["items"] = kept_items
    return tidy, removed


def tidy_days(ctx: Context, proposal: dict, round_: int) -> dict:
    """Before the checkers see a days proposal: remove repeated visits (and say so in the trace).
    Removing people from activities cannot break a rule and only lowers the cost, so the checkers
    then judge the tidy plan, and no saving is spent on money a repeat was wasting."""
    tidy, removed = drop_repeats(proposal, index_by_id(ctx.world["activities"]))
    if removed:
        ctx.trace.log(AGENT_NAME, "revise", f"{ctx.label}Removes repeats before checking (the same person in "
                      f"the same activity twice keeps the first visit): {'; '.join(removed)}", round_)
    return tidy


# --- The whole plan for one destination --------------------------------------------------

def missing_wish_tradeoffs(ctx: Context, plan: dict, tradeoffs: list[dict]) -> list[dict]:
    """No silent compromise: every wish nobody answered and nobody explained gets a trade-off line."""
    explained = {t.get("traveler_id") for t in tradeoffs}
    return [{"traveler_id": tid, "issue": f"הרצון \"{wish}\" לא נענה במלואו",
             "decision": "התוכנית נשארה כך",
             "reason": "סוכן הנסיעות מצא שזה מה שאפשר בתוך האילוצים והתקציב"}
            for tid, wish in sorted(unmet_wishes(ctx.planning, ctx.world, plan)) if tid not in explained]


def plan_destination(ctx: Context) -> dict:
    """Skeleton (Logistics) then days (Itinerary), each with up to 3 rounds. {ok, plan | problems}."""
    world, place = ctx.world, place_name(ctx.destination)
    envelope = set_envelope(ctx.planning, world, [ctx.destination])["destinations"][ctx.destination]
    if not envelope.get("affordable"):
        return {"ok": False, "problems": budget_reasons(ctx.planning, world, envelope)}
    ctx.trace.log(AGENT_NAME, "propose", f"{ctx.label}Asks the Logistics Agent for a skeleton for {place}, "
                  f"up to {ils(envelope['skeleton_max'])} for transport and hotel", 1)

    skeleton = run_phase(ctx, lambda fb: ctx.team.propose_skeleton(
        ctx.planning, world, ctx.destination, envelope, fb), "Skeleton")
    if not skeleton["ok"]:
        return skeleton
    ctx.trace.log(AGENT_NAME, "propose", f"{ctx.label}Skeleton approved. Asks the Itinerary Agent for the days", 1)

    days = run_phase(ctx, lambda fb: ctx.team.propose_itinerary(
        ctx.planning, world, skeleton["proposal"], fb), "Days")
    if not days["ok"]:
        return days

    plan = days["proposal"]
    tradeoffs = [t for t in (skeleton["notes"].get("tradeoffs") or []) + (days["notes"].get("tradeoffs") or [])
                 if isinstance(t, dict) and t.get("issue")]
    for option in skeleton["savings"] + days["savings"]:
        tradeoffs.append({"issue": f"חיסכון: {SAVING_HE.get(option['action'], option['action'])}",
                          "decision": "סוכן הנסיעות יישם את החיסכון שסוכן התקציב הציע",
                          "reason": f"ההצעה לא נכנסה לתקציב אחרי {MAX_ROUNDS} סבבים; החיסכון חוסך {shekels(option['saves_total'])}"})
    tradeoffs += missing_wish_tradeoffs(ctx, plan, tradeoffs)
    costs = calculate_costs(ctx.scenario, world, plan)
    return {"ok": True, "plan": {**plan, "budget": {"total": costs["total"], "by_category": costs["by_category"]},
                                 "tradeoffs": tradeoffs}}


def feasible_plan(scenario: dict, plan: dict) -> dict:
    return {"scenario_id": scenario["scenario_id"], "status": "feasible", "destination": plan["destination"],
            "traveler_ids": plan.get("traveler_ids") or [t["id"] for t in scenario["travelers"]],
            **{k: plan[k] for k in ("transport", "lodging", "days", "documents", "budget", "tradeoffs")}}


# --- Step 5: infeasible - alternatives and the question for Noa -------------------------

def round_up(value: float, step: int) -> int:
    return int(math.ceil(value / step) * step)


def relaxed_scenario(scenario: dict, world: dict, option: dict) -> dict:
    """The scenario the proposers plan with under these relaxes. The rules are still checked
    against the original scenario, with the relaxes named."""
    planning = copy.deepcopy(scenario)
    relaxes = set(option["relaxes"])
    if "everyone_travels" in relaxes:
        planning["travelers"] = [t for t in planning["travelers"] if t["id"] in option["traveler_ids"]]
    if "abroad_only" in relaxes:
        planning["abroad_only"] = False
    if "budget" in relaxes:  # a budget that fits the cheapest trip + activities, so the plan stays frugal
        floor = destination_floor(planning, world, option["destination"])
        reserve = activity_reserve_pp(planning)
        needed = floor["floor_total"] + reserve * len(planning["travelers"])
        planning["group_budget_ils"] = max(planning["group_budget_ils"], round_up(needed * BUDGET_MARGIN, 500))
        for t in planning["travelers"]:
            if t["personal_budget_ils"] is not None:
                need = floor["personal_floor"][t["id"]] + reserve
                t["personal_budget_ils"] = max(t["personal_budget_ils"], round_up(need * BUDGET_MARGIN, 100))
    return planning


def alternative_summary(scenario: dict, world: dict, option: dict, plan: dict) -> str:
    place = place_he(world, option["destination"])
    parts = [f"{place}, {shekels(plan['budget']['total'])}"]
    if "abroad_only" in option["relaxes"]:
        parts.append("יעד בארץ במקום בחו\"ל")
    if "everyone_travels" in option["relaxes"]:
        home = [name_he(scenario, t["id"]) for t in scenario["travelers"] if t["id"] not in option["traveler_ids"]]
        parts.append(f"בלי {' ו'.join(home)}")
    if "budget" in option["relaxes"]:
        over = plan["budget"]["total"] - scenario["group_budget_ils"]
        if over > 0:
            parts.append(f"חריגה של {shekels(over)} מהתקציב")
        costs = calculate_costs(scenario, world, plan)["per_traveler"]
        for t in scenario["travelers"]:
            if t["personal_budget_ils"] is not None and costs.get(t["id"], 0) > t["personal_budget_ils"]:
                parts.append(f"חריגה של {shekels(costs[t['id']] - t['personal_budget_ils'])} מהתקרה האישית של {t['name']}")
    return ", ".join(parts)


def build_alternatives(scenario: dict, world: dict, team: Team, trace: Trace) -> list[dict]:
    """Complete alternatives, each planned and checked by the same pipeline under its relaxes."""
    options = [o for o in relaxation_prices(scenario, world)["options"]
               if o["relaxes"] and not set(o["relaxes"]) & NEVER_OFFERED]
    alternatives = []
    for option in options[:MAX_ALTERNATIVES]:
        number = len(alternatives) + 1
        label = f"Alternative {number} ({place_name(option['destination'])}, "
        label += ", ".join(RELAX_LABEL[r] for r in option["relaxes"]) + "): "
        trace.log(AGENT_NAME, "propose", f"{label}Builds a complete plan", 1)
        ctx = Context(scenario, relaxed_scenario(scenario, world, option), world, option["destination"],
                      set(option["relaxes"]), team, trace, label)
        result = plan_destination(ctx)
        if not result["ok"]:
            trace.log(AGENT_NAME, "revise", f"{label}Failed: " + "; ".join(result["problems"]), 1)
            continue
        plan = feasible_plan(scenario, result["plan"])
        plan.pop("scenario_id"), plan.pop("status")
        alternatives.append({"relaxes": sorted(option["relaxes"]),
                             "summary": alternative_summary(scenario, world, option, plan), **plan})
        trace.log(AGENT_NAME, "approve", f"{label}Ready: {ils(plan['budget']['total'])}", 1)
    return alternatives


def question_for_noa(alternatives: list[dict]) -> str:
    choices = "; ".join(f"({n}) {a['summary']}" for n, a in enumerate(alternatives, 1))
    return f"נועה, אי אפשר לעמוד בכל הדרישות יחד. איזו פשרה עדיפה: {choices}?"


# --- The whole run -----------------------------------------------------------------------

def run_scenario(scenario: dict, world: dict, team: Team | None = None) -> tuple[dict, list[dict]]:
    """Plan one scenario. Returns (trip_plan, trace)."""
    team = team or Team()
    trace = Trace()
    trace.log(AGENT_NAME, "propose", f"Opens scenario {scenario['scenario_id']}: budget {ils(scenario['group_budget_ils'])}, "
              f"{scenario['trip']['start_date']} to {scenario['trip']['end_date']}", 1)

    candidates, envelope, reasons = screen_and_envelope(scenario, world, trace)
    if candidates:
        for destination in rank_destinations(scenario, world, candidates, envelope, reasons, team, trace):
            ctx = Context(scenario, scenario, world, destination, set(), team, trace)
            result = plan_destination(ctx)
            if result["ok"]:
                plan = feasible_plan(scenario, result["plan"])
                trace.log(AGENT_NAME, "approve", f"The plan for {place_name(destination)} is ready: "
                          f"{ils(plan['budget']['total'])} of {ils(scenario['group_budget_ils'])}",
                          trace.events[-1]["round"])
                return plan, trace.events
            reasons += [f"{place_name(destination)}: {p}" for p in result["problems"]]
            trace.log(AGENT_NAME, "revise", f"{place_name(destination)} didn't pass the checkers in {MAX_ROUNDS} "
                      "rounds. Moving to the next destination", 1)

    alternatives = build_alternatives(scenario, world, team, trace)
    plan = {"scenario_id": scenario["scenario_id"], "status": "infeasible",
            "violated_constraints": reasons, "question_for_human": question_for_noa(alternatives),
            "alternatives": alternatives}
    choices = "; ".join(f"({n}) {place_name(a['destination'])}, {ils(a['budget']['total'])}, "
                        + ", ".join(RELAX_LABEL[r] for r in a["relaxes"]) for n, a in enumerate(alternatives, 1))
    trace.log(AGENT_NAME, "escalate", f"No plan meets every constraint. Asking Noa to choose between "
              f"{len(alternatives)} complete alternatives: {choices}", 1)
    return plan, trace.events
