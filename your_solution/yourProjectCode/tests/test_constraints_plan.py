"""Tests for the Constraints Agent, part 3: daily activities and entry documents.

s2 runs Thu 2027-03-11 -> Mon 2027-03-15 (Fri 12, Sat 13, Sun 14).
With T-ETH-F1 the group is free from 08:55 on day 1 (landing 08:25 + 30 min transfer).
With T-ETH-R2 they must leave by 16:00 on the last day (19:30 - 180 min check-in - 30 min transfer).
"""

import pytest

from agents.constraints_agent import Verdict, ViolationType, check_documents, check_plan
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")


def item(activity_id, start, end, travelers=None):
    return {"activity_id": activity_id, "start": start, "end": end, "traveler_ids": list(travelers or EVERYONE)}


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
        "days": [
            {"date": "2027-03-11", "items": [item("A-ETH-06", "12:30", "14:00")]},          # vegetarian-friendly lunch
            {"date": "2027-03-12", "items": [item("A-ETH-02", "08:00", "13:00", ["noa", "dana"])]},  # Friday: closes 14:00
            {"date": "2027-03-13", "items": [item("A-ETH-01", "09:00", "12:00"),            # open on Shabbat
                                             item("A-ETH-07", "20:30", "23:30", ["itai"])]},
            {"date": "2027-03-15", "items": [item("A-ETH-08", "10:00", "12:00")]},
        ],
        "documents": [],
    }


def add(plan, date, *items):
    """Add items to a day in the plan (creating the day if needed)."""
    for day in plan["days"]:
        if day["date"] == date:
            day["items"].extend(items)
            return
    plan["days"].append({"date": date, "items": list(items)})


def found(result, violation_type, traveler_id=None):
    return [v for v in result["violations"]
            if v["type"] == violation_type and (traveler_id is None or v["traveler_id"] == traveler_id)]


def test_good_plan_is_approved(world, s2, good_plan):
    result = check_plan(s2, world, good_plan)
    assert result["verdict"] == Verdict.APPROVE, result["violations"]


# --- the stage 1 story: steakhouse and stairs --------------------------------

def test_itai_not_in_a_steakhouse(world, s2, good_plan):
    add(good_plan, "2027-03-14", item("A-ETH-05", "19:00", "20:30"))
    result = check_plan(s2, world, good_plan)
    assert [v["traveler_id"] for v in found(result, ViolationType.DIETARY)] == ["itai"]


def test_dana_not_up_40_steps(world, s2, good_plan):
    add(good_plan, "2027-03-14", item("A-ETH-03", "09:00", "11:00"))
    result = check_plan(s2, world, good_plan)
    assert [v["traveler_id"] for v in found(result, ViolationType.STEPS)] == ["dana"]


# --- opening days and hours ------------------------------------------------------

def test_restaurant_closed_on_shabbat(world, s2, good_plan):
    add(good_plan, "2027-03-13", item("A-ETH-06", "13:00", "14:30"))
    result = check_plan(s2, world, good_plan)
    assert any("closed on sat" in v["detail"] for v in found(result, ViolationType.ACTIVITY))


def test_friday_closes_early(world, s2, good_plan):
    add(good_plan, "2027-03-12", item("A-ETH-06", "18:00", "19:30"))
    result = check_plan(s2, world, good_plan)
    assert any("open 12:00-15:00 on fri" in v["detail"] for v in found(result, ViolationType.ACTIVITY))


def test_activity_too_short(world, s2, good_plan):
    add(good_plan, "2027-03-14", item("A-ETH-01", "09:00", "10:00"))
    result = check_plan(s2, world, good_plan)
    assert any("at least 180 minutes" in v["detail"] for v in found(result, ViolationType.ACTIVITY))


# --- timing on arrival and departure days -------------------------------------

def test_activity_before_the_group_lands(world, s2, good_plan):
    add(good_plan, "2027-03-11", item("A-ETH-01", "08:30", "11:30", ["noa"]))
    result = check_plan(s2, world, good_plan)
    assert any("Arrives only at 08:55" in v["detail"] for v in found(result, ViolationType.TIMING, "noa"))


def test_activity_too_close_to_the_return_flight(world, s2, good_plan):
    add(good_plan, "2027-03-15", item("A-ETH-04", "17:00", "19:00", ["ran"]))
    result = check_plan(s2, world, good_plan)
    assert any("Must leave by 16:00" in v["detail"] for v in found(result, ViolationType.TIMING, "ran"))


def test_traveler_in_two_places_at_once(world, s2, good_plan):
    add(good_plan, "2027-03-13", item("A-ETH-10", "21:00", "23:30", ["itai"]))  # overlaps A-ETH-07 20:30-23:30
    result = check_plan(s2, world, good_plan)
    assert len(found(result, ViolationType.OVERLAP, "itai")) == 1


# --- grounding --------------------------------------------------------------------

def test_activity_that_does_not_exist(world, s2, good_plan):
    add(good_plan, "2027-03-14", item("A-ETH-77", "10:00", "12:00"))
    result = check_plan(s2, world, good_plan)
    assert found(result, ViolationType.UNKNOWN_ID)


# --- entry documents (London needs a UK ETA per traveler) ---------------------------

def test_london_needs_eta_for_everyone(world):
    plan = {"destination": "LON", "documents": [{"doc_id": "DOC-UK-ETA", "traveler_ids": ["noa", "dana", "itai", "ran"]}]}
    violations = check_documents(world, plan, EVERYONE)
    assert [v.traveler_id for v in violations] == ["yael"]


def test_eilat_needs_no_documents(world):
    assert check_documents(world, {"destination": "ETH", "documents": []}, EVERYONE) == []


def test_the_jeep_tour_leaves_only_at_its_one_departure(world, s2, good_plan):
    """Its notes say one departure a day, 08:00. 09:00-14:00 is inside opening hours, but there is no such tour."""
    jeep = next(i for d in good_plan["days"] for i in d["items"] if i["activity_id"] == "A-ETH-02")
    jeep["start"], jeep["end"] = "09:00", "14:00"
    result = check_plan(s2, world, good_plan)
    assert any("leaves once a day, at 08:00" in v["detail"] for v in result["violations"])
