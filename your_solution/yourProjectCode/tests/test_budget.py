"""Tests for the Budget Agent, part 1: cost calculator and budget veto."""

import copy
import importlib.util
import json

import pytest

from agents.budget_agent import BudgetViolation, calculate_costs, check_budget
from agents.constraints_agent import Verdict
from common.data_loader import DATA_DIR, INSTRUCTIONS_DIR, REPO_ROOT, load_scenario, load_world

EVERYONE = ["noa", "dana", "itai", "ran", "yael"]


@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture
def s2():
    return load_scenario("s2")  # budget 17,500; Ran's cap 3,200


@pytest.fixture
def eilat_plan():
    """s2 Eilat plan. Expected cost, by hand:
    transport  280 x 2 tickets x 5 people         = 2,800
    lodging    2 doubles x 900 x 4 nights + single 600 x 4 = 9,600
    activities A-ETH-06 140 x 5 people             =   700
    local transport in Eilat                        =     0
    total                                           = 13,100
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
                {"room_type": "double", "traveler_ids": ["itai", "ran"]},
                {"room_type": "single", "traveler_ids": ["yael"]},
            ],
        }],
        "days": [{"date": "2027-03-11", "items": [
            {"activity_id": "A-ETH-06", "start": "12:30", "end": "14:00", "traveler_ids": list(EVERYONE)},
        ]}],
        "documents": [],
    }


# --- calculator ----------------------------------------------------------------

def test_total_and_categories(world, s2, eilat_plan):
    costs = calculate_costs(s2, world, eilat_plan)
    assert costs["total"] == 13_100
    assert costs["by_category"] == {"transport": 2_800, "lodging": 9_600, "activities": 700, "documents": 0, "local_transport": 0}


def test_room_price_is_split_between_occupants(world, s2, eilat_plan):
    shares = calculate_costs(s2, world, eilat_plan)["per_traveler"]
    assert shares["ran"] == 560 + 3_600 / 2 + 140    # shares a double: 2,500
    assert shares["yael"] == 560 + 2_400 + 140        # single room: 3,100
    assert sum(shares.values()) == 13_100             # both views add up to the same total


def test_london_adds_eta_and_local_transport(world):
    s1 = load_scenario("s1")  # Sun 2027-03-07 -> Thu 2027-03-11 = 5 days
    plan = {"destination": "LON", "transport": [], "lodging": [], "days": [],
            "documents": [{"doc_id": "DOC-UK-ETA", "traveler_ids": list(EVERYONE)}]}
    costs = calculate_costs(s1, world, plan)
    assert costs["by_category"]["documents"] == 75 * 5
    assert costs["by_category"]["local_transport"] == 70 * 5 * 5   # 70 per person per day


# --- veto ------------------------------------------------------------------------

def test_plan_within_budget_is_approved(world, s2, eilat_plan):
    result = check_budget(s2, world, eilat_plan)
    assert result["verdict"] == Verdict.APPROVE
    assert result["budget_left"] == 17_500 - 13_100


def test_ran_over_his_personal_budget(world, s2, eilat_plan):
    rooms = eilat_plan["lodging"][0]["rooms"]
    rooms[1]["traveler_ids"] = ["itai"]
    rooms[1]["room_type"] = "single"
    rooms.append({"room_type": "single", "traveler_ids": ["ran"]})          # Ran alone: 2,400
    eilat_plan["days"][0]["items"].append(
        {"activity_id": "A-ETH-09", "start": "19:00", "end": "20:30", "traveler_ids": ["ran"]})  # +220
    result = check_budget(s2, world, eilat_plan)                            # Ran: 560 + 2,400 + 140 + 220 = 3,320
    assert result["verdict"] == Verdict.VETO
    personal = [v for v in result["violations"] if v["type"] == BudgetViolation.PERSONAL]
    assert [(v["traveler_id"], v["over_by"]) for v in personal] == [("ran", 120)]


def test_group_over_budget(world, s2, eilat_plan):
    s2["group_budget_ils"] = 13_000
    result = check_budget(s2, world, eilat_plan)
    group = [v for v in result["violations"] if v["type"] == BudgetViolation.GROUP]
    assert group and group[0]["over_by"] == 100


def test_relaxed_budget_is_approved_but_still_reports_costs(world, s2, eilat_plan):
    s2["group_budget_ils"] = 13_000
    result = check_budget(s2, world, eilat_plan, relaxes={"budget"})
    assert result["verdict"] == Verdict.APPROVE
    assert result["costs"]["total"] == 13_100
    assert result["budget_left"] == -100


def test_cannot_relax_something_unknown(world, s2, eilat_plan):
    with pytest.raises(ValueError):
        check_budget(s2, world, eilat_plan, relaxes={"cheap"})


# --- cross-check: our calculator agrees with the official self-validator -----------

def load_official_validator():
    path = INSTRUCTIONS_DIR / "selfValidationTool" / "validate.py"
    spec = importlib.util.spec_from_file_location("official_validate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stage1_feasible_plans() -> list:
    runs = REPO_ROOT / "your_solution" / "stage1-single-agent" / "runs"
    plans = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(runs.glob("*/*/trip_plan_*.json"))]
    return [p for p in plans if p.get("status") == "feasible"]


@pytest.mark.parametrize("plan", stage1_feasible_plans(), ids=lambda p: p["scenario_id"])
def test_matches_official_validator(world, plan):
    official = load_official_validator()
    scenario = load_scenario(plan["scenario_id"])
    official_total, official_per_traveler = official.compute(official.World(str(DATA_DIR)), scenario, copy.deepcopy(plan), [])
    ours = calculate_costs(scenario, world, plan)
    assert ours["total"] == round(official_total)
    assert ours["per_traveler"] == {k: round(v) for k, v in official_per_traveler.items()}


def test_a_broken_proposal_is_vetoed_not_a_crash(world, s2, eilat_plan):
    """A model answer cut off mid-JSON: days missing. A price is never guessed, so it is a veto."""
    eilat_plan["days"] = None
    result = check_budget(s2, world, eilat_plan)
    assert result["verdict"] == Verdict.VETO
    assert result["violations"][0]["type"] == BudgetViolation.CANNOT_PRICE
