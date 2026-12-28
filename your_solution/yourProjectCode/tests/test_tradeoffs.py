"""The trade-offs Noa reads are facts from the plan, each with its real reason."""

import pytest

from common.data_loader import load_scenario, load_world
from common.tradeoffs import plan_tradeoffs

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")


def plan_with(hotel, items, destination="ETH"):
    return {"destination": destination, "days": [{"date": "2027-03-12", "items": items}],
            "lodging": [{"hotel_id": hotel, "rooms": [{"room_type": "double", "traveler_ids": EVERYONE}]}]}


def item(activity_id, traveler_ids):
    return {"activity_id": activity_id, "start": "10:00", "end": "12:00", "traveler_ids": traveler_ids}


def about(tradeoffs, traveler_id, text):
    return [t for t in tradeoffs if t.get("traveler_id") == traveler_id and text in t["issue"]]


def costs(ran=0):
    return {"total": 10000, "per_traveler": {"ran": ran}}


def test_a_noisy_hotel_is_explained_by_price_when_dana_could_use_the_quiet_one(world, s2):
    line, = about(plan_tradeoffs(s2, world, plan_with("H-ETH-2", []), costs()), "noa", "מלון שקט")
    assert "900" in line["reason"] and "דנה" not in line["reason"]


def test_a_quiet_hotel_with_stairs_is_explained_by_dana(world, s2):
    line, = about(plan_tradeoffs(s2, world, plan_with("H-LON-3", [], "LON"), costs()), "noa", "מלון שקט")
    assert "18 מדרגות" in line["reason"] and "דנה" in line["reason"]


def test_who_misses_an_activity_and_why(world, s2):
    items = [item("A-ETH-03", ["noa"]), item("A-ETH-05", ["noa"]), item("A-ETH-02", ["noa"])]
    found = plan_tradeoffs(s2, world, plan_with("H-ETH-1", items), costs(ran=3150))
    reasons = {(t["traveler_id"], t["reason"]) for t in found if "אין השתתפות" in t["issue"]}
    assert any(tid == "dana" and "מדרגות" in why for tid, why in reasons)
    assert ("itai", "אין שם אפשרות צמחונית") in reasons
    assert any(tid == "ran" and "חורג מהתקציב האישי" in why for tid, why in reasons)
    assert not any(tid == "noa" for tid, _ in reasons)  # she is in all three


def test_empty_days_are_said_out_loud(world, s2):
    free = [t for t in plan_tradeoffs(s2, world, plan_with("H-ETH-1", []), costs()) if "2027-03-12" in t["issue"]]
    assert len(free) == 1 and "7,500" in free[0]["reason"]
