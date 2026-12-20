"""Tests for the Logistics Agent. No real LLM: a fake `ask` returns fixed answers,
so the tests are free, fast and always give the same result."""

import copy
import json

import pytest

from agents.budget_agent import set_envelope
from agents.logistics_agent import build_logistics_input, propose_skeleton
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]

GOOD_ANSWER = {
    "destination": "ETH",
    "transport": [
        {"transport_id": "T-ETH-F1", "date": "2027-03-11", "traveler_ids": EVERYONE},
        {"transport_id": "T-ETH-R2", "date": "2027-03-15", "traveler_ids": EVERYONE},
    ],
    "lodging": [{"hotel_id": "H-ETH-1", "check_in": "2027-03-11", "check_out": "2027-03-15", "rooms": [
        {"room_type": "double", "traveler_ids": ["noa", "dana"]},
        {"room_type": "double", "traveler_ids": ["itai", "ran"]},
        {"room_type": "single", "traveler_ids": ["yael"]},
    ]}],
    "estimated_cost_ils": {"transport": 2800, "lodging": 9600, "total": 12400},
    "rationale": "Quiet hotel with no stairs for everyone.",
    "tradeoffs": ["Itai is far from the nightlife"],
}


class FakeLLM:
    """Returns the given answers one by one and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, system_prompt, user_prompt):
        self.calls.append(json.loads(user_prompt))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")


@pytest.fixture
def envelope(world, s2):
    return set_envelope(s2, world, ["ETH"])["destinations"]["ETH"]


# --- what the model sees -----------------------------------------------------------

def test_model_sees_only_legal_transport(world, s2, envelope):
    """s2 starts on Thursday: the evening flight T-ETH-F2 runs on Thursdays too.
    Moved to a Friday start, T-ETH-F2 (no Friday service) must disappear."""
    s2["trip"]["start_date"] = "2027-03-12"  # Friday
    task = build_logistics_input(s2, world, "ETH", envelope)
    outbound = {t["id"] for t in task["transport_options"]["outbound"]}
    assert "T-ETH-F2" not in outbound and "T-ETH-F1" in outbound


def test_model_is_told_who_may_not_stay_where(world, s2, envelope):
    hotels = {h["id"]: h for h in build_logistics_input(s2, world, "ETH", envelope)["hotel_options"]}
    assert hotels["H-ETH-3"]["not_allowed_for"] == ["dana"]   # 24 steps
    assert hotels["H-ETH-1"]["not_allowed_for"] == []


def test_model_gets_the_budget_envelope(world, s2, envelope):
    budget = build_logistics_input(s2, world, "ETH", envelope)["budget"]
    assert budget["transport_and_lodging_max_ils"] == envelope["skeleton_max"]
    assert budget["personal_limits_ils"]["ran"]["cap"] == 3200
    assert budget["personal_limits_ils"]["ran"]["max_for_tickets_and_room"] == 2700  # 3,200 - 500 for activities


def test_model_does_not_see_other_cities(world, s2, envelope):
    task = build_logistics_input(s2, world, "ETH", envelope)
    ids = [t["id"] for d in task["transport_options"].values() for t in d] + [h["id"] for h in task["hotel_options"]]
    assert all("-ETH-" in i for i in ids)


def test_checker_feedback_is_passed_to_the_model(world, s2, envelope):
    feedback = [{"agent": "budget", "type": "personal_budget", "detail": "ran is over by 120"}]
    fake = FakeLLM(GOOD_ANSWER)
    propose_skeleton(s2, world, "ETH", envelope, feedback=feedback, ask=fake)
    assert fake.calls[0]["feedback_from_checkers"] == feedback


# --- the answer ------------------------------------------------------------------

def test_good_answer_becomes_a_proposal(world, s2, envelope):
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(GOOD_ANSWER))
    assert result["format_problems"] == [] and result["attempts"] == 1
    assert set(result["proposal"]) == {"destination", "transport", "lodging"}  # notes kept apart
    assert result["notes"]["tradeoffs"] == ["Itai is far from the nightlife"]


def test_malformed_answer_gets_one_more_try_with_the_problems(world, s2, envelope):
    broken = {**GOOD_ANSWER, "transport": [{"transport_id": "T-ETH-F1", "date": "11/03/2027", "traveler_ids": EVERYONE}]}
    fake = FakeLLM(broken, GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert result["attempts"] == 2 and result["format_problems"] == []
    second_try_feedback = fake.calls[1]["feedback_from_checkers"]
    assert any("date" in f["detail"] for f in second_try_feedback)


def test_still_malformed_is_returned_not_crashed(world, s2, envelope):
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(["not a dict"], {"hello": 1}))
    assert result["attempts"] == 2 and result["format_problems"]


def test_llm_failure_is_reported_not_crashed(world, s2, envelope):
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(RuntimeError("503 model busy")))
    assert "503" in result["error"]
