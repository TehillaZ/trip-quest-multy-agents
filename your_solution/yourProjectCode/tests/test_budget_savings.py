"""Tests for the Budget Agent, part 3: savings options on a veto."""

import pytest

from agents.budget_agent import SavingAction, check_budget, savings_options
from agents.constraints_agent import Verdict
from common.data_loader import load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")  # Ran's cap 3,200


@pytest.fixture
def ran_over_cap():
    """Ran pays 3,320 (cap 3,200, over by 120):
    flights 280 + 280, single room in H-ETH-1 600 x 4 = 2,400, A-ETH-06 140, A-ETH-09 220 (alone).
    """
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
                {"room_type": "single", "traveler_ids": ["itai"]},
                {"room_type": "single", "traveler_ids": ["ran"]},
                {"room_type": "single", "traveler_ids": ["yael"]},
            ],
        }],
        "days": [{"date": "2027-03-11", "items": [
            {"activity_id": "A-ETH-06", "start": "12:30", "end": "14:00", "traveler_ids": list(EVERYONE)},
            {"activity_id": "A-ETH-09", "start": "19:00", "end": "20:30", "traveler_ids": ["ran"]},
        ]}],
        "documents": [],
    }


def by_detail(options, text):
    return next(o for o in options if text in o["detail"])


def test_veto_comes_with_savings_options(world, s2, ran_over_cap):
    result = check_budget(s2, world, ran_over_cap)
    assert result["verdict"] == Verdict.VETO
    assert result["savings_options"], "a veto must say where to save"


def test_every_option_really_saves_for_ran(world, s2, ran_over_cap):
    options = check_budget(s2, world, ran_over_cap)["savings_options"]
    assert all(o["saves_for"]["ran"] > 0 for o in options)


def test_savings_are_calculated_not_guessed(world, s2, ran_over_cap):
    options = check_budget(s2, world, ran_over_cap)["savings_options"]
    share = by_detail(options, "share a double")   # two singles 600+600 -> one double 900, over 4 nights
    assert share["action"] == SavingAction.SHARE_ROOM
    assert share["saves_for"]["ran"] == 600          # Ran: 2,400 -> 1,800
    assert share["saves_total"] == 1_200
    bus = by_detail(options, "to T-ETH-B2")          # return flight 280 -> bus 120
    assert bus["saves_for"]["ran"] == 160 and bus["saves_total"] == 800


def test_option_that_breaks_the_schedule_is_rejected(world, s2, ran_over_cap):
    """The outbound bus is cheaper, but it arrives at 13:30 and A-ETH-06 starts at 12:30.
    The Constraints Agent vetoes it, so it is not offered - and the trace says why."""
    result = check_budget(s2, world, ran_over_cap)
    assert not any("to T-ETH-B1" in o["detail"] for o in result["savings_options"])
    rejected = next(r for r in result["savings_rejected"] if "to T-ETH-B1" in r["detail"])
    assert rejected["constraints_veto"] == ["Arrives only at 13:30, but A-ETH-06 starts at 12:30"]


def test_options_that_fix_it_alone_come_first(world, s2, ran_over_cap):
    options = check_budget(s2, world, ran_over_cap)["savings_options"]
    flags = [o["enough_alone"] for o in options]
    assert flags == sorted(flags, reverse=True)
    assert options[0]["enough_alone"]


def test_never_suggests_breaking_a_hard_rule(world, s2, ran_over_cap):
    """Dana can't climb the 24 steps of H-ETH-3, so no option may move her there,
    and no option may switch to transport that doesn't run that day."""
    options = savings_options(s2, world, ran_over_cap, [{"type": "group_budget", "over_by": 5_000}])
    assert not any("dana" in o["detail"] and "H-ETH-3" in o["detail"] for o in options)
    assert options, "a group overrun should still get options"


def test_no_veto_no_options(world, s2, ran_over_cap):
    s2["travelers"] = [{**t, "personal_budget_ils": None} for t in s2["travelers"]]
    result = check_budget(s2, world, ran_over_cap)
    assert result["verdict"] == Verdict.APPROVE and result["savings_options"] == []


def test_a_saving_that_costs_a_wish_comes_last(world, s2, ran_over_cap, monkeypatch):
    """Priority constraints > budget > wishes: moving Noa out of the quiet hotel saves money,
    but costs her "quiet", so every option that hurts nobody comes first."""
    import agents.budget_agent as budget_agent
    monkeypatch.setattr(budget_agent, "MAX_SAVINGS_OPTIONS", 100)   # see the whole list, not the top 5
    ran_over_cap["days"][0]["items"].append(   # Noa's quiet: a quiet hotel and a quiet activity (the spa)
        {"activity_id": "A-ETH-08", "start": "15:00", "end": "17:00", "traveler_ids": ["noa"]})
    options = savings_options(s2, world, ran_over_cap, [{"type": "group_budget", "over_by": 5_000}])
    hurts = [bool(o["hurts_wishes"]) for o in options]
    assert any(hurts) and not hurts[0]
    assert hurts == sorted(hurts)                                  # all the harmless ones first
    noa_moves = [o for o in options if o["detail"].startswith("Move noa")]
    assert noa_moves and all("noa: שקט" in o["hurts_wishes"] for o in noa_moves if "quiet=False" in o["detail"])
