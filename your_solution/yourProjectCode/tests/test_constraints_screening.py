"""Tests for the Constraints Agent, part 1: destination screening."""

import copy
from datetime import date

import pytest

from agents.constraints_agent import ViolationType, check_passport, screen_destinations
from common.data_loader import load_scenario, load_world
from common.time_utils import add_months


@pytest.fixture(scope="module")
def world():
    return load_world()


def rejected_types(result: dict, destination: str) -> set[str]:
    return {v["type"] for v in result["rejected"].get(destination, [])}


# --- passport rules ---------------------------------------------------------

def test_yael_cannot_go_to_athens(world):
    result = screen_destinations(load_scenario("s3"), world)
    assert "ATH" not in result["eligible_destinations"]
    passport_problems = [v for v in result["rejected"]["ATH"] if v["type"] == ViolationType.PASSPORT]
    assert [v["traveler_id"] for v in passport_problems] == ["yael"]


def test_yael_can_go_to_london(world):
    """Stage 1 failure 1: the single agent wrongly ruled London out for Yael."""
    result = screen_destinations(load_scenario("s3"), world)
    assert "LON" in result["eligible_destinations"]


def test_eilat_needs_no_passport(world):
    """Stage 1 failure 4: the single agent forgot Eilat."""
    result = screen_destinations(load_scenario("s3"), world)
    assert "ETH" in result["eligible_destinations"]


def test_valid_through_stay_fails_if_passport_expires_during_trip(world):
    traveler = {"id": "x", "passport_expires": "2027-03-10"}
    rule = world["rules"]["destinations"]["LON"]["passport"]
    assert check_passport(traveler, "LON", rule, trip_end=date(2027, 3, 11)) is not None


# --- scenario rules ---------------------------------------------------------

def test_abroad_only_rejects_eilat(world):
    result = screen_destinations(load_scenario("s4"), world)
    assert "ETH" not in result["eligible_destinations"]
    assert ViolationType.ABROAD_ONLY in rejected_types(result, "ETH")


def test_s4_only_london_is_left(world):
    """s4: abroad only + Yael's passport -> London is the only legal destination."""
    result = screen_destinations(load_scenario("s4"), world)
    assert result["eligible_destinations"] == ["LON"]


def test_destination_not_in_allowed_list_is_rejected(world):
    scenario = copy.deepcopy(load_scenario("s1"))
    scenario["destinations_allowed"] = ["ETH"]
    result = screen_destinations(scenario, world)
    assert result["eligible_destinations"] == ["ETH"]
    assert ViolationType.NOT_ALLOWED in rejected_types(result, "LON")


# --- date helper ------------------------------------------------------------

@pytest.mark.parametrize("start, months, expected", [
    (date(2027, 3, 11), 3, date(2027, 6, 11)),
    (date(2027, 11, 30), 3, date(2028, 2, 29)),   # clamps to month end, crosses a year
    (date(2027, 8, 31), 3, date(2027, 11, 30)),
])
def test_add_months(start, months, expected):
    assert add_months(start, months) == expected
