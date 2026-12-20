"""Tests for the Budget Agent on skeletons: count the documents still to come and keep money for activities.
Found in a real Gemini run: a London skeleton both checkers approved left Ran 50 ILS for 5 days."""

import pytest

from agents.budget_agent import BudgetViolation, check_budget, set_envelope
from agents.constraints_agent import Verdict
from agents.logistics_agent import build_logistics_input
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


def skeleton(destination, start, end, hotel, rooms, outbound, back):
    return {
        "destination": destination,
        "transport": [
            {"transport_id": outbound, "date": start, "traveler_ids": list(EVERYONE)},
            {"transport_id": back, "date": end, "traveler_ids": list(EVERYONE)},
        ],
        "lodging": [{"hotel_id": hotel, "check_in": start, "check_out": end, "rooms": rooms}],
    }


@pytest.fixture
def gemini_london():
    """The real Gemini proposal for s3: Ran alone in a single at H-LON-1."""
    return skeleton("LON", "2027-03-21", "2027-03-25", "H-LON-1", [
        {"room_type": "double", "traveler_ids": ["dana", "yael"]},
        {"room_type": "double", "traveler_ids": ["noa", "itai"]},
        {"room_type": "single", "traveler_ids": ["ran"]},
    ], "T-LON-F1", "T-LON-R2")


@pytest.fixture
def ran_alone_in_eilat():
    """s2: Ran in a single at H-ETH-1. Tickets 560 + room 600 x 4 = 2,960 of his 3,200 cap."""
    return skeleton("ETH", "2027-03-11", "2027-03-15", "H-ETH-1", [
        {"room_type": "double", "traveler_ids": ["noa", "dana"]},
        {"room_type": "single", "traveler_ids": ["itai"]},
        {"room_type": "single", "traveler_ids": ["ran"]},
        {"room_type": "single", "traveler_ids": ["yael"]},
    ], "T-ETH-F1", "T-ETH-R2")


def test_skeleton_cannot_hide_the_uk_eta(world, gemini_london):
    """5,950 without the ETA looked fine. With the ETA (75) Ran pays 6,025: over his 6,000 cap."""
    result = check_budget(load_scenario("s3"), world, gemini_london)
    assert result["verdict"] == Verdict.VETO
    assert result["costs"]["per_traveler"]["ran"] == 5_950
    assert result["costs"]["projected_with_documents"]["per_traveler"]["ran"] == 6_025
    personal = [v for v in result["violations"] if v["type"] == BudgetViolation.PERSONAL]
    assert [(v["traveler_id"], v["over_by"]) for v in personal] == [("ran", 25)]


def test_skeleton_must_leave_money_for_activities(world, ran_alone_in_eilat):
    """Ran keeps 240 ILS, but 5 days x 100 = 500 must stay for activities: short by 260."""
    result = check_budget(load_scenario("s2"), world, ran_alone_in_eilat)
    room = [v for v in result["violations"] if v["type"] == BudgetViolation.NO_ACTIVITY_ROOM]
    assert [(v["traveler_id"], v["over_by"]) for v in room] == [("ran", 260)]


def test_no_room_veto_comes_with_savings_that_help_ran(world, ran_alone_in_eilat):
    options = check_budget(load_scenario("s2"), world, ran_alone_in_eilat)["savings_options"]
    assert options and all(o["saves_for"]["ran"] > 0 for o in options)
    assert any(o["action"] == "share_room" and o["enough_alone"] for o in options)


def test_reserve_applies_to_skeletons_only(world, ran_alone_in_eilat):
    """Once activities are planned, the real numbers count: no reserve on a full plan."""
    full_plan = {**ran_alone_in_eilat, "days": [], "documents": []}
    result = check_budget(load_scenario("s2"), world, full_plan)
    assert result["verdict"] == Verdict.APPROVE and result["skeleton_limits_pp"] is None


def test_relaxed_budget_also_clears_the_reserve(world, ran_alone_in_eilat):
    result = check_budget(load_scenario("s2"), world, ran_alone_in_eilat, relaxes={"budget"})
    assert result["verdict"] == Verdict.APPROVE


def test_logistics_sees_ran_limit_for_london(world):
    """s3 London: cap 6,000 - local transport 350 - ETA 75 - activity reserve 500 = 5,075."""
    s3 = load_scenario("s3")
    envelope = set_envelope(s3, world, ["LON"])["destinations"]["LON"]
    limits = build_logistics_input(s3, world, "LON", envelope)["budget"]["personal_limits_ils"]
    assert limits["ran"]["max_for_tickets_and_room"] == 5_075


def test_skeleton_max_counts_only_transport_and_lodging(world):
    """s1 London: cheapest transport 13,500 + hotel 5,680 = 19,180, plus half the spare money
    (38,000 - 21,305 = 16,695 / 2). ETA and local transport are fixed costs, not Logistics money."""
    london = set_envelope(load_scenario("s1"), world, ["LON"])["destinations"]["LON"]
    assert london["skeleton_max"] == round(19_180 + 16_695 * 0.5)
