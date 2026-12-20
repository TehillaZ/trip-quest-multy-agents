"""Logistics Agent: proposes the trip skeleton - transport there and back, hotels and rooms.

An LLM agent (Amazon Bedrock). It proposes; it never decides. Its answer goes to the Constraints Agent
(absolute veto) and the Budget Agent (negotiable veto), and comes back with their violations.

Part 1: build_logistics_input() - exactly what the model sees. Only legal options, already
        filtered in code: transport that runs on the needed day, hotels marked with who may
        not stay there (stairs), and the budget envelope.
Part 2: propose_skeleton()      - asks the model, checks the shape of its answer, asks once
        more if the shape is broken.
"""

import json
import logging
from pathlib import Path

from agents.constraints_filters import allowed_hotels, allowed_transport
from agents.proposal_format import Stage, format_problems
from common.llm_client import ask_llm
from common.time_utils import parse_date

AGENT_NAME = "logistics"
PROMPT_PATH = Path(__file__).parent / "prompts" / "logistics.md"
MAX_FORMAT_RETRIES = 1  # one extra call if the answer is malformed; real rule problems go to the checkers

logger = logging.getLogger(__name__)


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


# --- Part 2: ask the model, check the shape ----------------------------------------

SKELETON_KEYS = ("destination", "transport", "lodging")


def split_answer(answer: dict) -> tuple[dict, dict]:
    """The model's answer = the proposal (checked by the checkers) + its notes (for the trace)."""
    proposal = {k: answer[k] for k in SKELETON_KEYS if k in answer}
    notes = {k: answer.get(k) for k in ("estimated_cost_ils", "rationale", "tradeoffs")}
    return proposal, notes


def format_feedback(problems: list[str]) -> list[dict]:
    return [{"agent": AGENT_NAME, "type": "format", "detail": p} for p in problems]


def propose_skeleton(scenario: dict, world: dict, destination: str, envelope: dict,
                     feedback: list[dict] | None = None, ask=ask_llm) -> dict:
    """One proposal from the model. `ask` is the LLM call (a fake one in tests).
    Returns {agent, proposal, notes, format_problems, attempts} or {agent, error, attempts}."""
    system_prompt = load_prompt()
    task = build_logistics_input(scenario, world, destination, envelope, feedback)
    attempts = 0

    while True:
        attempts += 1
        try:
            answer = ask(system_prompt, json.dumps(task, ensure_ascii=False))
        except Exception as error:  # network, quota, invalid JSON from the model
            logger.exception("Logistics Agent: the LLM call failed")
            return {"agent": AGENT_NAME, "error": f"LLM call failed: {error}", "attempts": attempts}

        if not isinstance(answer, dict):
            answer = {}
        proposal, notes = split_answer(answer)
        problems = format_problems(proposal, Stage.SKELETON)
        if not problems or attempts > MAX_FORMAT_RETRIES:
            if problems:
                logger.warning("Logistics Agent: answer still malformed after %d attempts", attempts)
            return {"agent": AGENT_NAME, "proposal": proposal, "notes": notes,
                    "format_problems": problems, "attempts": attempts}

        logger.info("Logistics Agent: malformed answer (%d problems), asking again", len(problems))
        task = {**task, "feedback_from_checkers": (feedback or []) + format_feedback(problems)}
