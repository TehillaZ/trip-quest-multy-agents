"""Logistics Agent: proposes the trip skeleton - transport there and back, hotels and rooms.

An LLM agent (Gemini or Amazon Bedrock). It proposes; it never decides. Its answer goes to the Constraints Agent
(absolute veto) and the Budget Agent (negotiable veto), and comes back with their violations.

Part 1: build_logistics_input() - exactly what the model sees. Only legal options, already
        filtered in code: transport that runs on the needed day, hotels marked with who may
        not stay there (stairs), and the budget envelope.
Part 2: propose_skeleton()      - asks the model, then checks its own answer before handing it on:
        the shape (including broken JSON), the rules and the money (the Constraints and Budget
        agents' own checks, used as tools) and the quiet-hotel wish. If any is off, asks again
        with the exact problems, and returns the BEST attempt: legal first, then cheapest.
"""

from pathlib import Path

from agents.budget_agent import check_budget
from agents.constraints_agent import check_skeleton, index_by_id
from agents.constraints_filters import allowed_hotels, allowed_transport
from agents.proposal_format import Stage, format_problems
from agents.proposer import ask_with_self_check, broken_json_problems, explained_travelers
from common.llm_client import ask_llm
from common.time_utils import parse_date

AGENT_NAME = "logistics"
PROMPT_PATH = Path(__file__).parent / "prompts" / "logistics.md"
QUIET_WISH = "שקט"  # the one wish a hotel field can answer (`quiet`); nightlife is only in free-text notes


# --- Part 1: what the model sees ---------------------------------------------------

def transport_view(item: dict) -> dict:
    return {k: item[k] for k in ("id", "mode", "depart", "arrive", "price_pp")}


def hotel_view(hotel: dict) -> dict:
    keys = ("id", "stars", "steps", "quiet", "room_price_per_night", "not_allowed_for", "notes")
    return {k: hotel[k] for k in keys}


def traveler_view(traveler: dict) -> dict:
    keys = ("id", "max_steps", "wishes", "personal_budget_ils", "notes")
    return {k: traveler[k] for k in keys}


def build_logistics_input(scenario: dict, world: dict, destination: str, envelope: dict,
                          feedback: list[dict] | None = None) -> dict:
    """The model's whole world for this task. `envelope` is the Budget Agent's entry for this
    destination (from set_envelope). `feedback` is the checkers' violations from the last round."""
    start, end = scenario["trip"]["start_date"], scenario["trip"]["end_date"]
    transport = allowed_transport(scenario, world, destination)
    return {
        "destination": {"id": destination, "name": world["rules"]["destinations"][destination]["name"]},
        "trip": {"start_date": start, "end_date": end,
                 "nights": (parse_date(end) - parse_date(start)).days},
        "travelers": [traveler_view(t) for t in scenario["travelers"]],
        "budget": {
            "transport_and_lodging_max_ils": envelope["skeleton_max"],
            "group_budget_ils": scenario["group_budget_ils"],
            # per capped traveler: cap, fixed costs, activity reserve, and what is left for tickets + room
            "personal_limits_ils": envelope["skeleton_limits_pp"],
        },
        "room_types": world["rules"]["room_types"],
        "transport_options": {
            "outbound": [transport_view(t) for t in transport["outbound"]],
            "return": [transport_view(t) for t in transport["return"]],
        },
        "hotel_options": [hotel_view(h) for h in allowed_hotels(scenario, world, destination)],
        "feedback_from_checkers": feedback or [],
    }


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


# --- Part 2: ask the model, check the answer before handing it on --------------------

SKELETON_KEYS = ("destination", "transport", "lodging")


def split_answer(answer: dict) -> tuple[dict, dict]:
    """The model's answer = the proposal (checked by the checkers) + its notes (for the trace)."""
    proposal = {k: answer[k] for k in SKELETON_KEYS if k in answer}
    notes = {k: answer.get(k) for k in ("estimated_cost_ils", "rationale", "tradeoffs")}
    return proposal, notes


def hotel_of(proposal: dict) -> dict:
    """traveler_id -> hotel_id they sleep in."""
    return {traveler_id: stay["hotel_id"]
            for stay in proposal["lodging"] for room in stay["rooms"] for traveler_id in room["traveler_ids"]}


def wish_problems(scenario: dict, world: dict, proposal: dict, tradeoffs) -> list[str]:
    """A traveler who wished for quiet sleeps in a quiet hotel, or a trade-off explains why not."""
    hotels = index_by_id(world["hotels"])
    explained = explained_travelers(tradeoffs)
    problems = []
    for traveler_id, hotel_id in hotel_of(proposal).items():
        traveler = next((t for t in scenario["travelers"] if t["id"] == traveler_id), None)
        hotel = hotels.get(hotel_id)
        if traveler is None or hotel is None or traveler_id in explained:
            continue  # unknown ids are the Constraints Agent's to report
        if QUIET_WISH in traveler["wishes"] and not hotel["quiet"]:
            problems.append(f"{traveler_id} wished for quiet but sleeps in {hotel_id} (quiet: false). Move them to "
                            f"a quiet hotel, or add a trade-off for {traveler_id} that explains why not.")
    return problems


def check_attempt(scenario: dict, world: dict, destination: str, answer: dict) -> dict:
    """Run every self-check on one answer. The rule and money checks are the checkers' own
    functions, used as tools: the real vetoes still come when the Travel Agent asks them."""
    proposal, notes = split_answer(answer)
    shape = broken_json_problems(answer) or format_problems(proposal, Stage.SKELETON)
    if not shape and proposal["destination"] != destination:
        shape = [f"'destination' must be {destination}, the destination you were asked to plan"]
    rules, money, gap, wishes = [], [], 0, []
    if not shape:
        rules = [v["detail"] for v in check_skeleton(scenario, world, proposal)["violations"]]
        budget = check_budget(scenario, world, proposal)
        money = [v["detail"] for v in budget["violations"]]
        gap = sum(v["over_by"] for v in budget["violations"])
        wishes = wish_problems(scenario, world, proposal, notes.get("tradeoffs"))
    return {
        "proposal": proposal, "notes": notes, "format_problems": shape, "rule_problems": rules,
        "money_problems": money, "money_gap": gap, "wish_problems": wishes,
        "_problems": shape + rules + money + wishes,
        "_score": (bool(shape), len(rules), gap, len(wishes)),  # constraints > budget > wishes
        "_last": {"type": "your_last_proposal", "proposal": proposal} if proposal else None,
    }


def propose_skeleton(scenario: dict, world: dict, destination: str, envelope: dict,
                     feedback: list[dict] | None = None, ask=ask_llm) -> dict:
    """One skeleton from the model. `ask` is the LLM call (a fake one in tests).
    Returns {agent, proposal, notes, format_problems, rule_problems, money_problems, money_gap,
    wish_problems, attempts, chosen_attempt} or {agent, error, attempts}."""
    task = build_logistics_input(scenario, world, destination, envelope, feedback)
    return ask_with_self_check(AGENT_NAME, ask, load_prompt(), task, feedback,
                               lambda answer: check_attempt(scenario, world, destination, answer))
