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
    "tradeoffs": [{"traveler_id": "itai", "issue": "Far from the nightlife", "decision": "The quiet H-ETH-1",
                   "reason": "No stairs for Dana and quiet for Noa"}],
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
    assert result["notes"]["tradeoffs"][0]["traveler_id"] == "itai"
    assert result["rule_problems"] == result["money_problems"] == result["wish_problems"] == []


def test_malformed_answer_gets_one_more_try_with_the_problems(world, s2, envelope):
    broken = {**GOOD_ANSWER, "transport": [{"transport_id": "T-ETH-F1", "date": "11/03/2027", "traveler_ids": EVERYONE}]}
    fake = FakeLLM(broken, GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert result["attempts"] == 2 and result["format_problems"] == []
    second_try_feedback = fake.calls[1]["feedback_from_checkers"]
    assert any("date" in f.get("detail", "") for f in second_try_feedback)


def test_still_malformed_is_returned_not_crashed(world, s2, envelope):
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(["not a dict"], {"hello": 1}, {"lodging": 3}))
    assert result["attempts"] == 3 and result["format_problems"]


def test_llm_failure_is_reported_not_crashed(world, s2, envelope):
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(RuntimeError("503 model busy")))
    assert "503" in result["error"]



# --- the self-check (shared with the Itinerary Agent, agents/proposer.py) ----------

def test_broken_json_gets_another_try(world, s2, envelope):
    """Before the upgrade, broken JSON from the model ended the run with an error."""
    fake = FakeLLM(json.JSONDecodeError("Expecting ',' delimiter", "{...}", 3), GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert "error" not in result and result["attempts"] == 2


def test_dana_in_the_stairs_hotel_goes_back_with_the_checkers_words(world, s2, envelope):
    stairs = copy.deepcopy(GOOD_ANSWER)
    stairs["lodging"].append({"hotel_id": "H-ETH-3", "check_in": "2027-03-11", "check_out": "2027-03-15",
                              "rooms": [{"room_type": "single", "traveler_ids": ["dana"]}]})
    stairs["lodging"][0]["rooms"][0]["traveler_ids"] = ["noa"]
    stairs["lodging"][0]["rooms"][0]["room_type"] = "single"
    fake = FakeLLM(stairs, GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert result["attempts"] == 2 and result["rule_problems"] == []
    feedback = fake.calls[1]["feedback_from_checkers"]
    assert any("dana" in f.get("detail", "") or "H-ETH-3" in f.get("detail", "") for f in feedback)
    assert any(f["type"] == "your_last_proposal" for f in feedback)


def test_over_budget_goes_back_with_the_budget_agents_numbers(world, s2, envelope):
    """Ran alone in a single in H-ETH-1: 4 x 600 + 2 tickets is over his 3,200 with the activity reserve."""
    ran_alone = copy.deepcopy(GOOD_ANSWER)
    ran_alone["lodging"][0]["rooms"] = [
        {"room_type": "double", "traveler_ids": ["noa", "dana"]},
        {"room_type": "double", "traveler_ids": ["itai", "yael"]},
        {"room_type": "single", "traveler_ids": ["ran"]},
    ]
    fake = FakeLLM(ran_alone, GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert result["attempts"] == 2 and result["money_gap"] == 0
    assert any("ran" in f.get("detail", "") for f in fake.calls[1]["feedback_from_checkers"])


def test_quiet_wish_needs_a_quiet_hotel_or_a_reason(world, s2, envelope):
    """Noa wishes for quiet. H-ETH-2 is by the bars. With no trade-off for Noa, it goes back."""
    loud = copy.deepcopy(GOOD_ANSWER)
    loud["lodging"][0]["hotel_id"] = "H-ETH-2"
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(loud, loud, loud))
    assert result["wish_problems"] == [
        "noa wished for quiet but sleeps in H-ETH-2 (quiet: false). Move them to a quiet hotel, "
        "or add a trade-off for noa that explains why not."]
    explained = {**loud, "tradeoffs": [{"traveler_id": "noa", "issue": "Not quiet", "decision": "H-ETH-2",
                                         "reason": "Cheaper, near Itai's nightlife"}]}
    assert propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(explained))["wish_problems"] == []


def test_wrong_destination_is_a_shape_problem(world, s2, envelope):
    elsewhere = {**GOOD_ANSWER, "destination": "LON"}
    fake = FakeLLM(elsewhere, GOOD_ANSWER)
    result = propose_skeleton(s2, world, "ETH", envelope, ask=fake)
    assert result["attempts"] == 2 and result["proposal"]["destination"] == "ETH"


def test_legal_beats_cheap_when_choosing_the_best_attempt(world, s2, envelope):
    """Everyone in the cheap H-ETH-3 saves money but breaks Dana's stairs: the legal answer wins."""
    cheap_illegal = copy.deepcopy(GOOD_ANSWER)
    cheap_illegal["lodging"][0]["hotel_id"] = "H-ETH-3"
    cheap_illegal["tradeoffs"] = [{"traveler_id": "noa", "issue": "Not quiet", "decision": "-", "reason": "-"}]
    over_budget = copy.deepcopy(GOOD_ANSWER)
    over_budget["lodging"][0]["rooms"] = [{"room_type": "single", "traveler_ids": [t]} for t in EVERYONE]
    result = propose_skeleton(s2, world, "ETH", envelope, ask=FakeLLM(cheap_illegal, over_budget, cheap_illegal))
    assert result["chosen_attempt"] == 2 and result["rule_problems"] == [] and result["money_gap"] > 0
