"""Tests for the Budget Agent, part 2: the cheapest possible trip and the envelope."""

import copy

import pytest

from agents.budget_agent import cheapest_lodging, destination_floor, set_envelope
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


def test_eilat_floor_for_s2(world):
    """By hand (s2: Thu -> Mon, 4 nights):
    transport  cheapest = bus 120 + bus 120 = 240 pp x 5      = 1,200
    lodging    4 people in H-ETH-3 (2 doubles x 380)          =   760 / night
               Dana can't climb its 24 steps -> single in H-ETH-2 = 500 / night
               (1,260 / night x 4 nights)                     = 5,040
    total                                                     = 6,240
    """
    floor = destination_floor(load_scenario("s2"), world, "ETH")
    assert floor["floor_by_category"]["transport"] == 1_200
    assert floor["floor_by_category"]["lodging"] == 5_040
    assert floor["floor_total"] == 6_240


def test_ran_cheapest_share_in_eilat(world):
    """Ran: bus 240 + half a double in H-ETH-3 (190 x 4 nights = 760) = 1,000."""
    floor = destination_floor(load_scenario("s2"), world, "ETH")
    assert floor["personal_floor"]["ran"] == 1_000


def test_dana_never_placed_in_a_hotel_with_too_many_steps(world):
    s2 = load_scenario("s2")
    everyone_in_cheapest = 760 + 380  # all 5 in H-ETH-3 (2 doubles + 1 double alone) per night
    assert cheapest_lodging(s2, world, "ETH", EVERYONE) > everyone_in_cheapest * 4


def test_london_is_too_expensive_for_s4(world):
    """s4 (17,000 ILS): the cheapest London trip is
    flights 2,700 x 5 = 13,500 + hotel 5,680 + ETA 375 + local transport 1,750 = 21,305."""
    envelope = set_envelope(load_scenario("s4"), world, ["LON"])
    london = envelope["destinations"]["LON"]
    assert london["floor_total"] == 21_305
    assert london["affordable"] is False
    assert envelope["affordable_destinations"] == []
    assert "over the group budget" in london["reasons"][0]


def test_envelope_splits_spare_money(world):
    """s2: budget 17,500 - floor 6,240 = 11,260 spare. Half may go to transport + hotel."""
    eilat = set_envelope(load_scenario("s2"), world, ["ETH"])["destinations"]["ETH"]
    assert eilat["spare"] == 11_260
    assert eilat["skeleton_max"] == 6_240 + 5_630


def test_affordable_destinations_sorted_cheapest_first(world):
    envelope = set_envelope(load_scenario("s1"), world, ["LON", "ETH"])
    assert envelope["affordable_destinations"] == ["ETH", "LON"]


def test_personal_cap_can_make_a_destination_unaffordable(world):
    s2 = copy.deepcopy(load_scenario("s2"))
    next(t for t in s2["travelers"] if t["id"] == "ran")["personal_budget_ils"] = 900
    eilat = set_envelope(s2, world, ["ETH"])["destinations"]["ETH"]
    assert eilat["affordable"] is False
    assert any("ran" in reason for reason in eilat["reasons"])


def test_no_transport_on_shabbat_means_impossible(world):
    s2 = copy.deepcopy(load_scenario("s2"))
    s2["trip"]["start_date"] = "2027-03-13"  # Saturday
    eilat = set_envelope(s2, world, ["ETH"])["destinations"]["ETH"]
    assert eilat["possible"] is False and eilat["affordable"] is False
