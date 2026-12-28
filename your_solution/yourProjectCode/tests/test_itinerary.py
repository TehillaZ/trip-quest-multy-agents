"""Tests for the Itinerary Agent. No real LLM: a fake `ask` returns fixed answers."""

import copy
import json

import pytest

from agents.budget_agent import check_budget
from agents.constraints_agent import check_plan
from agents.itinerary_agent import build_itinerary_input, propose_itinerary, required_documents
from common.data_loader import load_scenario, load_world
from tests.test_logistics import EVERYONE, FakeLLM

# The s2 Eilat skeleton both checkers approved in the Logistics stage-3 run (Ran shares with Itai).
SKELETON = {
    "destination": "ETH",
    "transport": [
        {"transport_id": "T-ETH-F1", "date": "2027-03-11", "traveler_ids": EVERYONE},
        {"transport_id": "T-ETH-R2", "date": "2027-03-15", "traveler_ids": EVERYONE},
    ],
    "lodging": [{"hotel_id": "H-ETH-1", "check_in": "2027-03-11", "check_out": "2027-03-15", "rooms": [
        {"room_type": "double", "traveler_ids": ["ran", "itai"]},
        {"room_type": "double", "traveler_ids": ["dana", "yael"]},
        {"room_type": "single", "traveler_ids": ["noa"]},
    ]}],
}

# A plan that keeps every rule: Friday's desert trip ends before the 14:00 Friday close,
# Saturday has only the nightlife bar (open on Shabbat), nothing on the last day.
GOOD_ANSWER = {
    "days": [
        {"date": "2027-03-11", "items": [
            {"activity_id": "A-ETH-01", "start": "10:00", "end": "13:00", "traveler_ids": EVERYONE},
            {"activity_id": "A-ETH-06", "start": "13:30", "end": "15:00", "traveler_ids": EVERYONE},
            {"activity_id": "A-ETH-07", "start": "20:30", "end": "23:30", "traveler_ids": ["itai"]},
        ]},
        {"date": "2027-03-12", "items": [
            {"activity_id": "A-ETH-02", "start": "08:00", "end": "13:00", "traveler_ids": ["noa", "dana", "yael"]},
        ]},
        {"date": "2027-03-13", "items": [
            {"activity_id": "A-ETH-10", "start": "21:00", "end": "23:30", "traveler_ids": ["itai"]},
        ]},
        {"date": "2027-03-14", "items": [
            {"activity_id": "A-ETH-08", "start": "10:00", "end": "12:00", "traveler_ids": ["noa", "dana", "yael", "ran"]},
        ]},
        {"date": "2027-03-15", "items": []},
    ],
    "estimated_activities_cost_ils": {"total": 2425},
    "rationale": "Nature for Noa, two nights out for Itai, Ran keeps to cheap activities.",
    "tradeoffs": [{"traveler_id": "ran", "issue": "Skips the desert jeep trip", "decision": "Free time on Friday",
                   "reason": "220 ILS would leave too little of his cap"}],
}


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")


# --- what the model sees -----------------------------------------------------------

def test_every_date_comes_with_its_weekday(world, s2):
    dates = build_itinerary_input(s2, world, SKELETON)["dates"]
    assert [d["weekday"] for d in dates] == ["thu", "fri", "sat", "sun", "mon"]


def open_on(world, s2, date: str) -> dict:
    day = next(d for d in build_itinerary_input(s2, world, SKELETON)["dates"] if d["date"] == date)
    return {a["activity_id"]: (a["open"], a["close"]) for a in day["open_activities"]}


def test_shabbat_shows_only_what_is_open(world, s2):
    """Seen in the real run: the spa (A-ETH-08) on Saturday. Now Saturday lists only the 3 places open."""
    assert set(open_on(world, s2, "2027-03-13")) == {"A-ETH-01", "A-ETH-07", "A-ETH-10"}


def test_friday_comes_with_friday_hours(world, s2):
    assert open_on(world, s2, "2027-03-12")["A-ETH-02"] == ("08:00", "14:00")   # not 17:00
    assert open_on(world, s2, "2027-03-14")["A-ETH-02"] == ("08:00", "17:00")   # a normal Sunday


def test_latest_start_is_worked_out_in_code(world, s2):
    """The spa takes 120 minutes: on Friday (closes 14:00) it must start by 12:00.
    The jeep tour leaves once a day, so its latest start is that departure, not close - duration."""
    day = next(d for d in build_itinerary_input(s2, world, SKELETON)["dates"] if d["date"] == "2027-03-12")
    latest = {a["activity_id"]: a["latest_start"] for a in day["open_activities"]}
    assert latest["A-ETH-08"] == "12:00"
    assert latest["A-ETH-02"] == "08:00"


def test_model_no_longer_reads_opening_days_itself(world, s2):
    option = build_itinerary_input(s2, world, SKELETON)["activity_options"][0]
    assert not {"days", "open", "close", "hours_override"} & set(option)


def test_stairs_and_diet_are_filtered_before_the_model(world, s2):
    options = {a["id"]: a for a in build_itinerary_input(s2, world, SKELETON)["activity_options"]}
    assert "dana" not in options["A-ETH-03"]["allowed_travelers"]   # 40 steps
    assert "itai" not in options["A-ETH-05"]["allowed_travelers"]   # no vegetarian option
    assert all("-ETH-" in a for a in options)


def test_model_gets_free_hours_from_the_skeleton(world, s2):
    """T-ETH-F1 lands 08:25 + 30 min to the hotel; T-ETH-R2 leaves 19:30 - 180 buffer - 30 transfer."""
    limits = build_itinerary_input(s2, world, SKELETON)["time_limits"]
    assert limits["first_day"]["free_from"]["dana"] == "08:55"
    assert limits["last_day"]["done_by"]["dana"] == "16:00"


def test_model_gets_the_money_left_for_activities(world, s2):
    """Ran: 3,200 cap - 2,360 (tickets + half a double) = 840. Group: 17,500 - 12,400 = 5,100."""
    money = build_itinerary_input(s2, world, SKELETON)["activity_money"]
    assert money == {"group_max_ils": 5100, "personal_max_ils": {"ran": 840}}


def test_traveler_left_home_is_not_offered(world, s2):
    """If Noa relaxed 'everyone travels' and Yael stayed home, she must not appear anywhere."""
    without_yael = copy.deepcopy(SKELETON)
    for booking in without_yael["transport"]:
        booking["traveler_ids"] = [t for t in EVERYONE if t != "yael"]
    without_yael["lodging"][0]["rooms"][1]["traveler_ids"] = ["dana"]
    task = build_itinerary_input(s2, world, without_yael)
    assert "yael" not in [t["id"] for t in task["travelers"]]
    assert all("yael" not in a["allowed_travelers"] for a in task["activity_options"])


def test_checker_feedback_is_passed_to_the_model(world, s2):
    feedback = [{"agent": "constraints", "type": "activity", "detail": "A-ETH-02 is closed on sat"}]
    fake = FakeLLM(GOOD_ANSWER)
    propose_itinerary(s2, world, SKELETON, feedback=feedback, ask=fake)
    assert fake.calls[0]["feedback_from_checkers"] == feedback


# --- the answer ------------------------------------------------------------------

def test_good_answer_passes_both_checkers(world, s2):
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(GOOD_ANSWER))
    plan = result["proposal"]
    assert result["format_problems"] == [] and result["attempts"] == 1
    assert check_plan(s2, world, plan)["verdict"] == "approve"
    budget = check_budget(s2, world, plan)
    assert budget["verdict"] == "approve"
    assert budget["costs"]["by_category"]["activities"] == 2425


def test_model_cannot_change_the_skeleton(world, s2):
    """Transport and hotels were approved already: anything the model says about them is ignored."""
    sneaky = {**GOOD_ANSWER, "lodging": [{"hotel_id": "H-ETH-3"}], "destination": "LON"}
    plan = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(sneaky))["proposal"]
    assert plan["lodging"] == SKELETON["lodging"] and plan["destination"] == "ETH"
    assert set(plan) == {"destination", "transport", "lodging", "days", "documents"}  # notes kept apart


def test_documents_are_added_by_code(world):
    london = {**SKELETON, "destination": "LON"}
    assert required_documents(world, london) == [{"doc_id": "DOC-UK-ETA", "traveler_ids": EVERYONE}]
    assert required_documents(world, SKELETON) == []   # Eilat needs nothing


def test_rule_breaking_plan_is_returned_for_the_checkers_to_veto(world, s2):
    """The agent proposes, it never decides: a Shabbat desert trip and Dana on 40 steps reach
    check_plan, which vetoes them."""
    bad = copy.deepcopy(GOOD_ANSWER)
    bad["days"][2]["items"].append(
        {"activity_id": "A-ETH-02", "start": "08:00", "end": "13:00", "traveler_ids": ["itai"]})
    bad["days"][3]["items"].append(
        {"activity_id": "A-ETH-03", "start": "13:00", "end": "15:00", "traveler_ids": ["dana"]})
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(bad, bad, bad))
    violations = check_plan(s2, world, result["proposal"])["violations"]
    assert {v["type"] for v in violations} == {"activity", "steps"}
    assert len(result["rule_problems"]) == 2   # the agent saw them too, and says so for the trace


def test_broken_rule_goes_back_with_the_checkers_words(world, s2):
    """Seen in the real run: A-LON-01 planned until 18:30 but closes at 17:00."""
    late = copy.deepcopy(GOOD_ANSWER)
    late["days"][0]["items"][0]["end"] = "18:00"   # A-ETH-01 closes at 17:00 (and now overlaps A-ETH-06)
    fake = FakeLLM(late, GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["rule_problems"] == []
    details = [f.get("detail", "") for f in fake.calls[1]["feedback_from_checkers"]]
    assert "A-ETH-01 is open 08:30-17:00 on thu, planned 10:00-18:00" in details


def test_legal_beats_cheap_when_choosing_the_best_attempt(world, s2):
    """Constraints > budget: a legal plan Ran is 65 over beats a cheaper plan that breaks opening hours."""
    cheap_but_illegal = copy.deepcopy(GOOD_ANSWER)
    cheap_but_illegal["days"][0]["items"][0]["end"] = "17:30"
    cheap_but_illegal["days"][0]["items"].pop(1)  # no overlap: only the opening-hours problem is left
    fake = FakeLLM(cheap_but_illegal, too_expensive_for_ran(), cheap_but_illegal)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["chosen_attempt"] == 2 and result["rule_problems"] == [] and result["money_gap"] == 65


def test_malformed_answer_gets_one_more_try_with_the_problems(world, s2):
    broken = copy.deepcopy(GOOD_ANSWER)
    broken["days"][0]["items"][0]["start"] = "10am"
    fake = FakeLLM(broken, GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["format_problems"] == []
    assert any("start" in f["detail"] for f in fake.calls[1]["feedback_from_checkers"])


def test_still_malformed_is_returned_not_crashed(world, s2):
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(["not a dict"], {"hello": 1}, {"days": 5}))
    assert result["attempts"] == 3 and result["format_problems"]


def test_broken_json_gets_another_try(world, s2):
    """Seen in the real Gemini run: "Expecting ',' delimiter". That is a shape problem, not a crash."""
    broken = json.JSONDecodeError("Expecting ',' delimiter", "{...}", 3)
    fake = FakeLLM(broken, GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["format_problems"] == []
    assert any("not valid JSON" in f["detail"] for f in fake.calls[1]["feedback_from_checkers"])


# --- the money self-check ----------------------------------------------------------

def too_expensive_for_ran() -> dict:
    """GOOD_ANSWER gives Ran 345 ILS. Add the jeep trip (220), a restaurant (180) and the spa again on
    Monday (160): 905 ILS, over his 840."""
    answer = copy.deepcopy(GOOD_ANSWER)
    answer["days"][1]["items"][0]["traveler_ids"].append("ran")
    answer["days"][1]["items"].append(
        {"activity_id": "A-ETH-05", "start": "13:30", "end": "15:00", "traveler_ids": ["ran"]})
    answer["days"][4]["items"].append(
        {"activity_id": "A-ETH-08", "start": "10:00", "end": "12:00", "traveler_ids": ["ran"]})
    return answer


def test_wrong_sums_go_back_with_exact_numbers_and_the_last_days(world, s2):
    fake = FakeLLM(too_expensive_for_ran(), GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["money_problems"] == []
    feedback = fake.calls[1]["feedback_from_checkers"]
    assert any(f.get("detail") == "ran's activities cost 905 ILS; the most is 840 ILS. "
               "Take ran out of activities worth at least 65 ILS." for f in feedback)
    assert any(f["type"] == "your_last_days" for f in feedback)


def test_group_total_is_checked_too(world, s2):
    """With a 14,000 ILS budget only 1,600 is left for activities; GOOD_ANSWER costs 2,425."""
    s2["group_budget_ils"] = 14000
    fake = FakeLLM(GOOD_ANSWER, GOOD_ANSWER, GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 3   # gave up after 2 extra tries...
    assert result["money_problems"] == [   # ...and says why, for the trace
        "Your activities cost 2425 ILS in total; the most is 1600 ILS. Remove or shrink activities worth at least 825 ILS."]


def test_llm_failure_is_reported_not_crashed(world, s2):
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(RuntimeError("429 quota")))
    assert "429" in result["error"]


def test_repeated_activity_goes_back_for_variety(world, s2):
    """Seen in the real run: A-ETH-01 on two days for the same people. Not illegal, just a dull trip."""
    repeated = copy.deepcopy(GOOD_ANSWER)
    repeated["days"][4]["items"].append(
        {"activity_id": "A-ETH-01", "start": "09:00", "end": "12:00", "traveler_ids": ["noa"]})
    fake = FakeLLM(repeated, GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["repeat_problems"] == []
    assert any(f.get("detail", "").startswith("noa is in A-ETH-01 more than once (2027-03-11, 2027-03-15)")
               for f in fake.calls[1]["feedback_from_checkers"])



# --- the best attempt, not the last ------------------------------------------------

def test_the_best_attempt_is_returned_not_the_last(world, s2):
    """Seen in the real run: a retry made it worse. Here attempt 2 is the closest (Ran 65 over)."""
    much_worse = too_expensive_for_ran()
    much_worse["days"][2]["items"].append(
        {"activity_id": "A-ETH-01", "start": "10:00", "end": "13:00", "traveler_ids": ["ran"]})  # + a repeat
    much_worse["days"][3]["items"].append(
        {"activity_id": "A-ETH-04", "start": "17:00", "end": "19:00", "traveler_ids": EVERYONE})  # +600, Ran +120
    fake = FakeLLM(much_worse, too_expensive_for_ran(), much_worse)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 3 and result["chosen_attempt"] == 2
    assert result["money_gap"] == 65


def test_a_failed_retry_keeps_what_we_have(world, s2):
    """The first answer was only a bit off; the retry hit a quota error. Return the first, don't crash."""
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(too_expensive_for_ran(), RuntimeError("429")))
    assert "error" not in result and result["attempts"] == 1 and result["money_gap"] == 65


# --- wishes --------------------------------------------------------------------------

def without_nightlife() -> dict:
    answer = copy.deepcopy(GOOD_ANSWER)
    for day in answer["days"]:
        day["items"] = [i for i in day["items"] if i["activity_id"] not in ("A-ETH-07", "A-ETH-10")]
    answer["tradeoffs"] = []
    return answer


def test_missed_wish_goes_back_to_the_model(world, s2):
    fake = FakeLLM(without_nightlife(), GOOD_ANSWER)
    result = propose_itinerary(s2, world, SKELETON, ask=fake)
    assert result["attempts"] == 2 and result["wish_problems"] == []
    details = [f.get("detail", "") for f in fake.calls[1]["feedback_from_checkers"]]
    assert any(d.startswith('itai wished for "חיי לילה" (nightlife) but has no nightlife activity') for d in details)


def test_explained_missed_wish_is_accepted(world, s2):
    """Giving up a wish is allowed: it just has to be said in a trade-off."""
    explained = without_nightlife()
    explained["tradeoffs"] = [{"traveler_id": "itai", "issue": "No nightlife", "decision": "Early nights",
                               "reason": "Money went to the desert trip"}]
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(explained))
    assert result["attempts"] == 1 and result["wish_problems"] == []


def test_quiet_and_nature_are_both_checked_for_noa(world, s2):
    """Noa wishes for quiet AND nature. Out of the snorkeling and the spa (both quiet), she still has
    the desert jeeps: nature, but not quiet."""
    loud_nature = copy.deepcopy(GOOD_ANSWER)
    loud_nature["days"][0]["items"][0]["traveler_ids"] = ["dana", "itai", "ran", "yael"]  # Noa leaves A-ETH-01
    loud_nature["days"][3]["items"][0]["traveler_ids"] = ["dana", "yael", "ran"]          # and the spa A-ETH-08
    result = propose_itinerary(s2, world, SKELETON, ask=FakeLLM(loud_nature, loud_nature, loud_nature))
    assert result["wish_problems"] == [
        'noa wished for "שקט" (quiet) but has no quiet activity. Add one, or add a trade-off for noa that explains why not.']


def test_a_second_meal_at_the_same_restaurant_is_not_a_repeat(world):
    from agents.itinerary_agent import repeat_problems
    plan = {"days": [
        {"date": "d1", "items": [{"activity_id": "A-ETH-06", "traveler_ids": ["itai"]},    # vegetarian restaurant
                                 {"activity_id": "A-ETH-02", "traveler_ids": ["itai"]}]},  # jeep trip
        {"date": "d2", "items": [{"activity_id": "A-ETH-06", "traveler_ids": ["itai"]},
                                 {"activity_id": "A-ETH-02", "traveler_ids": ["itai"]}]}]}
    problems = repeat_problems(world, plan)
    assert len(problems) == 1 and "A-ETH-02" in problems[0]


def test_a_provider_error_is_short_in_the_trace():
    from agents.proposer import short_error
    assert short_error(RuntimeError("429 RESOURCE_EXHAUSTED. {'error': {'code': 429}}")) == "429 RESOURCE_EXHAUSTED"
    assert short_error(RuntimeError("no network")) == "no network"
