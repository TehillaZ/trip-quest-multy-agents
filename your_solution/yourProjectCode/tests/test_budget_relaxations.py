"""Tests for the Budget Agent, part 4: the price of each compromise."""

import pytest

from agents.budget_agent import relaxation_prices
from common.data_loader import load_scenario, load_world


@pytest.fixture(scope="module")
def world():
    return load_world()


def option(result, destination, relaxes):
    return next(o for o in result["options"] if o["destination"] == destination and o["relaxes"] == relaxes)


def test_s4_has_no_trip_without_a_compromise(world):
    result = relaxation_prices(load_scenario("s4"), world)
    assert all(o["relaxes"] for o in result["options"])


def test_s4_every_compromise_is_priced(world):
    """s4: budget 17,000, abroad only, Yael's passport blocks Athens."""
    result = relaxation_prices(load_scenario("s4"), world)
    assert option(result, "ETH", ["abroad_only"])["floor_total"] == 6_240
    assert option(result, "ATH", ["passport"])["floor_total"] == 11_205
    london = option(result, "LON", ["budget"])
    assert london["floor_total"] == 21_305 and london["over_group_budget_by"] == 4_305


def test_leaving_yael_home_is_an_alternative_to_relaxing_her_passport(world):
    result = relaxation_prices(load_scenario("s4"), world)
    without_yael = option(result, "ATH", ["everyone_travels"])
    assert "yael" not in without_yael["traveler_ids"] and len(without_yael["traveler_ids"]) == 4


def test_personal_overrun_also_needs_budget_relax(world):
    """s2 London: the group is over by 3,805, and Ran's cheapest share 4,165 is over his 3,200 cap by 965."""
    london = option(relaxation_prices(load_scenario("s2"), world), "LON", ["budget"])
    assert london["over_group_budget_by"] == 3_805
    assert london["over_personal_by"] == {"ran": 965}


def test_fewest_compromises_first_then_cheapest(world):
    options = relaxation_prices(load_scenario("s2"), world)["options"]
    keys = [(len(o["relaxes"]), o["floor_total"]) for o in options]
    assert keys == sorted(keys)
    assert options[0]["destination"] == "ETH" and options[0]["relaxes"] == []


def test_a_rule_noa_cannot_relax_is_never_offered(world):
    s2 = load_scenario("s2")
    s2["destinations_allowed"] = ["ETH", "LON"]  # Athens not allowed at all: not relaxable
    result = relaxation_prices(s2, world)
    assert not any(o["destination"] == "ATH" for o in result["options"])
