"""Tests for the Constraints Agent, part 2: checking a transport + hotel proposal."""

import copy

import pytest

from agents.constraints_agent import Verdict, ViolationType, check_skeleton
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")  # Thu 2027-03-11 -> Mon 2027-03-15, includes Shabbat


@pytest.fixture
def good_skeleton():
    """A legal Eilat skeleton for s2: everyone has 2 tickets and a bed every night."""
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
    }


def types_of(result: dict) -> set[str]:
    return {v["type"] for v in result["violations"]}


def test_good_skeleton_is_approved(world, s2, good_skeleton):
    result = check_skeleton(s2, world, good_skeleton)
    assert result["verdict"] == Verdict.APPROVE, result["violations"]


# --- stairs -----------------------------------------------------------------

def test_dana_cannot_stay_in_hotel_with_24_steps(world, s2, good_skeleton):
    good_skeleton["lodging"][0]["hotel_id"] = "H-ETH-3"  # 24 steps
    result = check_skeleton(s2, world, good_skeleton)
    assert result["verdict"] == Verdict.VETO
    steps = [v for v in result["violations"] if v["type"] == ViolationType.STEPS]
    assert [v["traveler_id"] for v in steps] == ["dana"]


# --- transport --------------------------------------------------------------

def test_no_flight_on_shabbat(world, s2, good_skeleton):
    s2["trip"]["start_date"] = "2027-03-13"  # Saturday
    good_skeleton["transport"][0]["date"] = "2027-03-13"
    result = check_skeleton(s2, world, good_skeleton)
    assert any("does not run on sat" in v["detail"] for v in result["violations"])


def test_missing_return_ticket(world, s2, good_skeleton):
    good_skeleton["transport"][1]["traveler_ids"].remove("yael")
    result = check_skeleton(s2, world, good_skeleton)
    assert any(v["type"] == ViolationType.TRANSPORT and v["traveler_id"] == "yael" for v in result["violations"])


def test_outbound_on_wrong_day(world, s2, good_skeleton):
    good_skeleton["transport"][0]["date"] = "2027-03-12"
    result = check_skeleton(s2, world, good_skeleton)
    assert any("must be on 2027-03-11" in v["detail"] for v in result["violations"])


# --- lodging ----------------------------------------------------------------

def test_three_people_in_a_double_room(world, s2, good_skeleton):
    rooms = good_skeleton["lodging"][0]["rooms"]
    rooms[0]["traveler_ids"].append("yael")
    rooms.pop()  # remove Yael's single room
    result = check_skeleton(s2, world, good_skeleton)
    assert any("3 people in a double" in v["detail"] for v in result["violations"])


def test_missing_bed_on_last_night(world, s2, good_skeleton):
    good_skeleton["lodging"][0]["check_out"] = "2027-03-14"
    result = check_skeleton(s2, world, good_skeleton)
    night_problems = [v for v in result["violations"] if "night of 2027-03-14" in v["detail"]]
    assert len(night_problems) == len(EVERYONE)


# --- grounding (hallucinations) ---------------------------------------------

def test_hotel_that_does_not_exist(world, s2, good_skeleton):
    good_skeleton["lodging"][0]["hotel_id"] = "H-ETH-99"
    result = check_skeleton(s2, world, good_skeleton)
    assert ViolationType.UNKNOWN_ID in types_of(result)


def test_hotel_in_another_city(world, s2, good_skeleton):
    good_skeleton["lodging"][0]["hotel_id"] = "H-LON-1"
    result = check_skeleton(s2, world, good_skeleton)
    assert ViolationType.WRONG_CITY in types_of(result)


# --- relaxed constraints (for alternatives Noa can choose) ------------------

@pytest.fixture
def athens_skeleton(good_skeleton):
    skeleton = copy.deepcopy(good_skeleton)
    skeleton["destination"] = "ATH"
    skeleton["transport"][0]["transport_id"] = "T-ATH-F1"
    skeleton["transport"][1]["transport_id"] = "T-ATH-R2"
    skeleton["lodging"][0]["hotel_id"] = "H-ATH-2"  # 3 steps, OK for Dana
    return skeleton


def test_athens_vetoed_for_yael_passport(world, s2, athens_skeleton):
    result = check_skeleton(s2, world, athens_skeleton)
    assert ViolationType.PASSPORT in types_of(result)


def test_athens_ok_if_noa_relaxes_passport(world, s2, athens_skeleton):
    result = check_skeleton(s2, world, athens_skeleton, relaxes={ViolationType.PASSPORT})
    assert result["verdict"] == Verdict.APPROVE, result["violations"]


def test_athens_without_yael_needs_everyone_travels_relaxed(world, s2, athens_skeleton):
    athens_skeleton["traveler_ids"] = ["noa", "dana", "itai", "ran"]
    for booking in athens_skeleton["transport"]:
        booking["traveler_ids"].remove("yael")
    athens_skeleton["lodging"][0]["rooms"].pop()

    strict = check_skeleton(s2, world, athens_skeleton)
    assert types_of(strict) == {ViolationType.EVERYONE_TRAVELS}  # no passport veto: Yael isn't going

    relaxed = check_skeleton(s2, world, athens_skeleton, relaxes={ViolationType.EVERYONE_TRAVELS})
    assert relaxed["verdict"] == Verdict.APPROVE, relaxed["violations"]
