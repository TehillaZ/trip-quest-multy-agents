"""Itinerary Agent: fills an approved skeleton with daily activities.

An LLM agent. It proposes; it never decides. Its plan goes to the Constraints Agent (check_plan,
absolute veto) and the Budget Agent (check_budget, negotiable veto).

Part 1: build_itinerary_input() - exactly what the model sees. Only activities someone may join
        (stairs and diet already filtered in code), for every date the activities open THAT day with
        that day's hours, each traveler's free hours on the first and last day, and the money left.
Part 2: propose_itinerary()     - asks the model for the days, adds the entry documents in code,
        then checks its own answer before handing it on: the shape, the rules (the Constraints
        Agent's own check_plan, used as a tool), the money (models are bad at sums, so code adds up
        the prices), repeats and wishes. If any is off, asks again with exact numbers. After the last
        try it returns the BEST attempt, not the last one: legal first, then cheapest.
"""

import json
import logging
from datetime import timedelta
from pathlib import Path

from agents.budget_agent import check_budget
from agents.constraints_agent import check_plan, format_minutes, free_time_window, index_by_id, opening_hours
from agents.constraints_filters import allowed_activities
from agents.proposal_format import Stage, format_problems
from common.llm_client import ask_llm
from common.time_utils import parse_date, to_minutes, weekday_code

AGENT_NAME = "itinerary"
PROMPT_PATH = Path(__file__).parent / "prompts" / "itinerary.md"
MAX_RETRIES = 2  # extra calls for a malformed answer, broken rules, wrong sums, repeats or missed wishes
SKELETON_KEYS = ("destination", "transport", "lodging")

# Which activities answer which wish (the wishes are written in Hebrew in the scenarios).
WISH_MATCHERS = {
    "שקט": ("quiet", lambda activity: activity["quiet"] is True),
    "טבע": ("nature", lambda activity: activity["category"] == "nature"),
    "חיי לילה": ("nightlife", lambda activity: activity["category"] == "nightlife"),
}

logger = logging.getLogger(__name__)


# --- Part 1: what the model sees ---------------------------------------------------

def activity_view(activity: dict) -> dict:
    keys = ("id", "name", "category", "price_pp", "duration_min", "quiet", "notes", "allowed_travelers")
    return {k: activity[k] for k in keys}


def traveler_view(traveler: dict) -> dict:
    keys = ("id", "wishes", "dietary", "max_steps", "personal_budget_ils", "notes")
    return {k: traveler[k] for k in keys}


def trip_dates(scenario: dict, activities: list[dict]) -> list[dict]:
    """Every date of the trip with the activities open THAT day and that day's real hours
    (Friday closes early, most places are closed on Shabbat). The model never reads `days` itself.
    `latest_start` = close - duration: models get "15:15 + 3 hours" wrong, code does not."""
    day, end = parse_date(scenario["trip"]["start_date"]), parse_date(scenario["trip"]["end_date"])
    dates = []
    while day <= end:
        weekday = weekday_code(day)
        open_today = []
        for activity in activities:
            if weekday in activity["days"]:
                opens, closes = opening_hours(activity, weekday)
                latest_start = format_minutes(to_minutes(closes) - activity["duration_min"])
                open_today.append({"activity_id": activity["id"], "open": opens, "close": closes,
                                   "latest_start": latest_start})
        dates.append({"date": day.isoformat(), "weekday": weekday, "open_activities": open_today})
        day += timedelta(days=1)
    return dates


def time_limits(scenario: dict, world: dict, skeleton: dict) -> dict:
    """First day: when each traveler reaches the hotel. Last day: when each must leave for the airport/bus."""
    ready_from, must_leave_by = free_time_window(world, skeleton)
    return {
        "first_day": {"date": scenario["trip"]["start_date"],
                      "free_from": {t: format_minutes(m) for t, m in ready_from.items()}},
        "last_day": {"date": scenario["trip"]["end_date"],
                     "done_by": {t: format_minutes(m) for t, m in must_leave_by.items()}},
    }


def activity_money(scenario: dict, world: dict, skeleton: dict) -> dict:
    """What is left for activities after transport, rooms, local transport and entry documents."""
    projected = check_budget(scenario, world, skeleton)["costs"]["projected_with_documents"]
    personal = {
        t["id"]: t["personal_budget_ils"] - projected["per_traveler"][t["id"]]
        for t in scenario["travelers"]
        if t["personal_budget_ils"] is not None and t["id"] in projected["per_traveler"]
    }
    return {"group_max_ils": scenario["group_budget_ils"] - projected["total"],
            "personal_max_ils": personal}


def traveling_ids(skeleton: dict) -> list[str]:
    """Everyone with an outbound or return ticket, in booking order."""
    ids = []
    for booking in skeleton.get("transport", []):
        ids += [t for t in booking.get("traveler_ids", []) if t not in ids]
    return ids


def build_itinerary_input(scenario: dict, world: dict, skeleton: dict,
                          feedback: list[dict] | None = None) -> dict:
    """The model's whole world for this task. `skeleton` is a skeleton both checkers approved.
    `feedback` is the checkers' violations from the last round."""
    on_trip = set(traveling_ids(skeleton))
    destination = skeleton["destination"]
    activities = [{**a, "allowed_travelers": [t for t in a["allowed_travelers"] if t in on_trip]}
                  for a in allowed_activities(scenario, world, destination)]
    return {
        "destination": {"id": destination, "name": world["rules"]["destinations"][destination]["name"]},
        "dates": trip_dates(scenario, activities),
        "time_limits": time_limits(scenario, world, skeleton),
        "travelers": [traveler_view(t) for t in scenario["travelers"] if t["id"] in on_trip],
        "activity_money": activity_money(scenario, world, skeleton),
        "activity_options": [activity_view(a) for a in activities],
        "feedback_from_checkers": feedback or [],
    }


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


# --- Part 2: ask the model, build the full plan, check it before handing it on ------

def required_documents(world: dict, skeleton: dict) -> list[dict]:
    """Entry documents are not a choice: every traveler gets every document the destination needs."""
    needed = world["rules"]["destinations"][skeleton["destination"]]["documents"]
    return [{"doc_id": doc_id, "traveler_ids": traveling_ids(skeleton)} for doc_id in needed]


def build_plan(skeleton: dict, answer: dict, world: dict) -> dict:
    """The full plan = the approved skeleton (untouched) + the model's days + documents from code."""
    plan = {k: skeleton[k] for k in SKELETON_KEYS}
    plan["days"] = answer.get("days")
    plan["documents"] = required_documents(world, skeleton)
    return plan


def activity_costs(world: dict, days: list[dict]) -> tuple[int, dict]:
    """The real price of the planned activities: the group total and each traveler's share."""
    activities = index_by_id(world["activities"])
    total, per_traveler = 0, {}
    for day in days:
        for item in day["items"]:
            activity = activities.get(item["activity_id"])
            if activity is None:
                continue  # unknown id: the Constraints Agent reports it
            for traveler_id in item["traveler_ids"]:
                total += activity["price_pp"]
                per_traveler[traveler_id] = per_traveler.get(traveler_id, 0) + activity["price_pp"]
    return total, per_traveler


def money_problems(world: dict, plan: dict, money: dict) -> list[str]:
    """Sums the model got wrong, said with exact numbers so the next try can fix them.
    This is the agent checking its own arithmetic; the Budget Agent still holds the veto."""
    total, per_traveler = activity_costs(world, plan["days"])
    problems = []
    if total > money["group_max_ils"]:
        problems.append(f"Your activities cost {total} ILS in total; the most is {money['group_max_ils']} ILS. "
                        f"Remove or shrink activities worth at least {total - money['group_max_ils']} ILS.")
    for traveler_id, limit in money["personal_max_ils"].items():
        spent = per_traveler.get(traveler_id, 0)
        if spent > limit:
            problems.append(f"{traveler_id}'s activities cost {spent} ILS; the most is {limit} ILS. "
                            f"Take {traveler_id} out of activities worth at least {spent - limit} ILS.")
    return problems


def money_gap(world: dict, plan: dict, money: dict) -> int:
    """How far over the limits the plan is, in ILS (0 = within them). Used to rank attempts."""
    total, per_traveler = activity_costs(world, plan["days"])
    gap = max(0, total - money["group_max_ils"])
    for traveler_id, limit in money["personal_max_ils"].items():
        gap += max(0, per_traveler.get(traveler_id, 0) - limit)
    return gap


def repeat_problems(plan: dict) -> list[str]:
    """The prompt asks for variety; models still repeat. Code counts it."""
    seen = {}  # (traveler_id, activity_id) -> dates
    for day in plan["days"]:
        for item in day["items"]:
            for traveler_id in item["traveler_ids"]:
                seen.setdefault((traveler_id, item["activity_id"]), []).append(day["date"])
    return [f"{traveler_id} is in {activity_id} more than once ({', '.join(dates)}). "
            f"Keep one and replace the others with a different activity or free time."
            for (traveler_id, activity_id), dates in seen.items() if len(dates) > 1]


def explained_travelers(tradeoffs) -> set[str]:
    """Travelers the model wrote a trade-off for (so a missed wish is at least explained)."""
    if not isinstance(tradeoffs, list):
        return set()
    return {t.get("traveler_id") for t in tradeoffs if isinstance(t, dict)}


def wish_problems(scenario: dict, world: dict, plan: dict, tradeoffs) -> list[str]:
    """The checkers only check what is forbidden. This checks the trip is good for each person:
    every wish gets at least one matching activity, or a trade-off that explains why not."""
    activities = index_by_id(world["activities"])
    joined = {}  # traveler_id -> activities they are in
    for day in plan["days"]:
        for item in day["items"]:
            activity = activities.get(item["activity_id"])
            for traveler_id in item["traveler_ids"] if activity else []:
                joined.setdefault(traveler_id, []).append(activity)

    explained = explained_travelers(tradeoffs)
    on_trip = traveling_ids(plan)
    problems = []
    for traveler in scenario["travelers"]:
        if traveler["id"] not in on_trip or traveler["id"] in explained:
            continue
        for wish in traveler["wishes"]:
            if wish not in WISH_MATCHERS:
                continue  # a wish code cannot judge
            label, matches = WISH_MATCHERS[wish]
            if not any(matches(a) for a in joined.get(traveler["id"], [])):
                problems.append(f"{traveler['id']} wished for \"{wish}\" ({label}) but has no {label} activity. "
                                f"Add one, or add a trade-off for {traveler['id']} that explains why not.")
    return problems


def attempt_score(attempt: dict) -> tuple:
    """Lower is better, in the team's priority order: constraints > budget > wishes.
    A well-formed plan, then the fewest broken rules, then the smallest overspend, then the fewest other problems."""
    others = attempt["money_problems"] + attempt["repeat_problems"] + attempt["wish_problems"]
    return (bool(attempt["format_problems"]), len(attempt["rule_problems"]), attempt["money_gap"], len(others))


def split_notes(answer: dict) -> dict:
    return {k: answer.get(k) for k in ("estimated_activities_cost_ils", "rationale", "tradeoffs")}


def self_check_feedback(problems: list[str], last_days) -> list[dict]:
    """What goes back to the model: each problem, plus the days it proposed so it can edit them."""
    feedback = [{"agent": AGENT_NAME, "type": "self_check", "detail": p} for p in problems]
    if isinstance(last_days, list):
        feedback.append({"agent": AGENT_NAME, "type": "your_last_days", "days": last_days})
    return feedback


def check_attempt(scenario: dict, world: dict, skeleton: dict, answer: dict, money: dict) -> dict:
    """Build the full plan from one answer and run every self-check on it. The rule check is the
    Constraints Agent's check_plan: the agent uses it to fix its plan early; the real veto still
    happens when the Travel Agent sends the plan to the Constraints Agent."""
    plan = build_plan(skeleton, answer, world)
    shape = format_problems(plan, Stage.PLAN)
    if "_broken_json" in answer:
        shape = [f"Your answer was not valid JSON ({answer['_broken_json']})"]
    well_formed = not shape
    return {
        "proposal": plan, "notes": split_notes(answer), "format_problems": shape,
        "rule_problems": [v["detail"] for v in check_plan(scenario, world, plan)["violations"]] if well_formed else [],
        "money_problems": money_problems(world, plan, money) if well_formed else [],
        "repeat_problems": repeat_problems(plan) if well_formed else [],
        "wish_problems": wish_problems(scenario, world, plan, answer.get("tradeoffs")) if well_formed else [],
        "money_gap": money_gap(world, plan, money) if well_formed else 0,
    }


def all_problems(attempt: dict) -> list[str]:
    return (attempt["format_problems"] + attempt["rule_problems"] + attempt["money_problems"]
            + attempt["repeat_problems"] + attempt["wish_problems"])


def propose_itinerary(scenario: dict, world: dict, skeleton: dict,
                      feedback: list[dict] | None = None, ask=ask_llm) -> dict:
    """One full plan from the model. `ask` is the LLM call (a fake one in tests).
    Returns {agent, proposal, notes, format_problems, rule_problems, money_problems, repeat_problems, wish_problems,
    money_gap, attempts, chosen_attempt} or {agent, error, attempts}."""
    system_prompt = load_prompt()
    task = build_itinerary_input(scenario, world, skeleton, feedback)
    tried = []  # every checked attempt, to return the best one

    while True:
        try:
            answer = ask(system_prompt, json.dumps(task, ensure_ascii=False))
        except json.JSONDecodeError as error:  # broken JSON is a shape problem: worth another try
            answer = {"_broken_json": str(error)}
        except Exception as error:  # network, quota
            logger.exception("Itinerary Agent: the LLM call failed")
            if tried:  # keep what we already have rather than lose it
                break
            return {"agent": AGENT_NAME, "error": f"LLM call failed: {error}", "attempts": 1}

        if not isinstance(answer, dict):
            answer = {}
        attempt = check_attempt(scenario, world, skeleton, answer, task["activity_money"])
        tried.append(attempt)
        problems = all_problems(attempt)
        if not problems or len(tried) > MAX_RETRIES:
            break

        logger.info("Itinerary Agent: attempt %d has %d problems, asking again", len(tried), len(problems))
        task = {**task, "feedback_from_checkers": (feedback or []) + self_check_feedback(problems, answer.get("days"))}

    best_index = min(range(len(tried)), key=lambda i: attempt_score(tried[i]))
    best = tried[best_index]
    if all_problems(best):
        logger.warning("Itinerary Agent: %d problems left after %d attempts (returning attempt %d)",
                       len(all_problems(best)), len(tried), best_index + 1)
    return {"agent": AGENT_NAME, **best, "attempts": len(tried), "chosen_attempt": best_index + 1}
