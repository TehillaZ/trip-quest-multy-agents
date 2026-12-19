"""Tests for the Constraints Agent additions: broken input, relaxes validation, pre-filters."""

import copy

import pytest

from agents.constraints_agent import Verdict, ViolationType, check_plan, check_skeleton
from agents.constraints_filters import allowed_activities, allowed_hotels, allowed_transport
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")  # Thu 2027-03-11 -> Mon 2027-03-15


@pytest.fixture
def good_plan():
    return {
        "destination": "ETH",
        "transport": [
            {"transport_id": "T-ETH-F1", "date": "2027-03-11", "traveler_ids": list(EVERYONE)},
            {"transport_id": "T-ETH-R2", "date": "2027-03-15", "traveler_ids": list(EVERYONE)},
        ],
        "lodging": [{
            "hotel_id": "H-ETH-1", "check_in": "2027-03-11", "check_out": "2027-03-15",
            "rooms": [
                {"room_type": "double", "traveler_ids": ["noa", "dana"]},
                {"room_type": "double", "traveler_ids": ["itai", "ran"]},
                {"room_type": "single", "traveler_ids": ["yael"]},
            ],
        }],
        "days": [{"date": "2027-03-11", "items": [
            {"activity_id": "A-ETH-06", "start": "12:30", "end": "14:00", "traveler_ids": list(EVERYONE)},
        ]}],
        "documents": [],
    }


def format_details(result: dict) -> list[str]:
    return [v["detail"] for v in result["violations"] if v["type"] == ViolationType.FORMAT]


# --- 2. broken input from the LLM: a clear violation, never a crash --------------

def test_well_formed_plan_has_no_format_problems(world, s2, good_plan):
    assert check_plan(s2, world, good_plan)["verdict"] == Verdict.APPROVE


@pytest.mark.parametrize("break_it, expected", [
    (lambda p: p["transport"][0].update(date="11/3"), "transport[0].date has an invalid value"),
    (lambda p: p["transport"][0].update(date="2027-02-30"), "transport[0].date has an invalid value"),
    (lambda p: p["transport"][0].pop("traveler_ids"), "transport[0] is missing 'traveler_ids'"),
    (lambda p: p.pop("lodging"), "proposal.lodging must be a list"),
    (lambda p: p["lodging"][0].update(check_out="2027-03-10"), "check_out must be after check_in"),
    (lambda p: p["days"][0]["items"][0].update(start="8:30"), "start has an invalid value"),
    (lambda p: p["days"][0]["items"][0].update(end="25:00"), "end has an invalid value"),
    (lambda p: p["days"][0]["items"][0].update(start="15:00"), "ends before it starts"),
    (lambda p: p["days"][0].update(items="lunch"), "days[0].items must be a list"),
])
def test_broken_field_becomes_format_violation(world, s2, good_plan, break_it, expected):
    break_it(good_plan)
    result = check_plan(s2, world, good_plan)
    assert result["verdict"] == Verdict.VETO
    assert any(expected in detail for detail in format_details(result)), result["violations"]


@pytest.mark.parametrize("garbage", [None, "a trip to Eilat", [], {}, {"destination": 42}])
def test_garbage_never_crashes(world, s2, garbage):
    for check in (check_skeleton, check_plan):
        result = check(s2, world, garbage)
        assert result["verdict"] == Verdict.VETO
        assert format_details(result)


def test_skeleton_does_not_require_days(world, s2, good_plan):
    """The Logistics Agent sends no days yet; that is fine at the skeleton stage."""
    skeleton = {k: good_plan[k] for k in ("destination", "transport", "lodging")}
    assert check_skeleton(s2, world, skeleton)["verdict"] == Verdict.APPROVE


# --- 3. only the 4 allowed constraints can be relaxed ---------------------------

@pytest.mark.parametrize("relax", ["budget", "passport", "abroad_only", "everyone_travels"])
def test_allowed_relaxes(world, s2, good_plan, relax):
    check_plan(s2, world, good_plan, relaxes={relax})  # no exception


@pytest.mark.parametrize("relax", ["steps", "dietary", "activity", "typo"])
def test_stairs_and_diet_can_never_be_relaxed(world, s2, good_plan, relax):
    with pytest.raises(ValueError, match="cannot be relaxed"):
        check_plan(s2, world, good_plan, relaxes={relax})


# --- 1. pre-filters for the proposers -------------------------------------------

def test_transport_runs_on_the_right_days(world, s2):
    options = allowed_transport(s2, world, "ETH")
    assert {t["id"] for t in options["outbound"]} == {"T-ETH-F1", "T-ETH-F2", "T-ETH-B1"}  # Thursday
    assert {t["id"] for t in options["return"]} == {"T-ETH-R1", "T-ETH-R2", "T-ETH-B2"}    # Monday


def test_no_transport_when_trip_starts_on_shabbat(world, s2):
    shabbat_start = copy.deepcopy(s2)
    shabbat_start["trip"]["start_date"] = "2027-03-13"
    assert allowed_transport(shabbat_start, world, "ETH")["outbound"] == []


def test_hotels_marked_with_who_cannot_stay(world, s2):
    hotels = {h["id"]: h["not_allowed_for"] for h in allowed_hotels(s2, world, "ETH")}
    assert hotels == {"H-ETH-1": [], "H-ETH-2": [], "H-ETH-3": ["dana"]}


def test_activities_marked_with_who_may_join(world, s2):
    activities = {a["id"]: a["allowed_travelers"] for a in allowed_activities(s2, world, "ETH")}
    assert "itai" not in activities["A-ETH-05"]   # no vegetarian option
    assert "dana" not in activities["A-ETH-03"]   # 40 steps
    assert activities["A-ETH-06"] == EVERYONE     # vegetarian-friendly, no stairs
