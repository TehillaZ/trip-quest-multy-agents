"""Tests for the Travel Agent (orchestrator). No real LLM: the proposers are simple fakes, and every
finished plan and trace is checked by the official self-validator, exactly as in the submission."""

import copy

import pytest

from agents.budget_agent import calculate_costs
from agents.constraints_filters import allowed_hotels, allowed_transport
from agents.itinerary_agent import trip_dates
from agents.travel_agent import MAX_ROUNDS, Team, run_scenario
from common.data_loader import DATA_DIR, load_scenario, load_world
from tests.test_budget import load_official_validator


# --- fake proposers ------------------------------------------------------------------

def cheapest_skeleton(scenario, world, destination, envelope=None, feedback=None):
    """Cheapest legal transport and the cheapest hotel everyone may stay in, two to a room."""
    transport = allowed_transport(scenario, world, destination)
    outbound = min(transport["outbound"], key=lambda t: t["price_pp"])
    back = min(transport["return"], key=lambda t: t["price_pp"])
    ids = [t["id"] for t in scenario["travelers"]]
    hotel = min((h for h in allowed_hotels(scenario, world, destination) if not h["not_allowed_for"]),
                key=lambda h: h["room_price_per_night"]["double"])
    rooms = [{"room_type": "double" if len(ids[i:i + 2]) == 2 else "single", "traveler_ids": ids[i:i + 2]}
             for i in range(0, len(ids), 2)]
    start, end = scenario["trip"]["start_date"], scenario["trip"]["end_date"]
    return {"destination": destination,
            "transport": [{"transport_id": outbound["id"], "date": start, "traveler_ids": ids},
                          {"transport_id": back["id"], "date": end, "traveler_ids": ids}],
            "lodging": [{"hotel_id": hotel["id"], "check_in": start, "check_out": end, "rooms": rooms}]}


def fake_logistics(scenario, world, destination, envelope, feedback=None):
    return {"agent": "logistics", "proposal": cheapest_skeleton(scenario, world, destination),
            "notes": {"tradeoffs": []}, "attempts": 1}


def empty_days(scenario, world, skeleton, feedback=None):
    """A legal plan with no activities (the Travel Agent must then add the missed wishes as trade-offs)."""
    plan = {k: skeleton[k] for k in ("destination", "transport", "lodging")}
    plan["days"] = [{"date": d["date"], "items": []} for d in trip_dates(scenario, [])]
    documents = world["rules"]["destinations"][skeleton["destination"]]["documents"]
    ids = [t["id"] for t in scenario["travelers"]]
    plan["documents"] = [{"doc_id": doc, "traveler_ids": ids} for doc in documents]
    return {"agent": "itinerary", "proposal": plan, "notes": {"tradeoffs": []}, "attempts": 1}


def no_llm(system_prompt, user_prompt):
    raise RuntimeError("no LLM in this test")


FAKE_TEAM = Team(propose_skeleton=fake_logistics, propose_itinerary=empty_days, ask=no_llm)


# --- the official validator ----------------------------------------------------------

@pytest.fixture(scope="module")
def world():
    return load_world()


@pytest.fixture(scope="module")
def official():
    module = load_official_validator()
    return module, module.World(str(DATA_DIR))


def assert_official_ok(official, scenario, plan, trace):
    module, official_world = official
    fails, _ = module.check_trip_plan(official_world, scenario, copy.deepcopy(plan))
    trace_fails, _ = module.check_trace(trace, scenario, plan["status"])
    assert fails == [] and trace_fails == []


# --- whole scenarios ------------------------------------------------------------------

@pytest.mark.parametrize("scenario_id", ["s1", "s2", "s3"])
def test_feasible_scenarios_pass_the_official_validator(world, official, scenario_id):
    scenario = load_scenario(scenario_id)
    plan, trace = run_scenario(scenario, world, FAKE_TEAM)
    assert plan["status"] == "feasible"
    assert_official_ok(official, scenario, plan, trace)


def test_s4_escalates_with_complete_alternatives(world, official):
    """Abroad only + 17,000: London costs at least 21,305 and Athens rejects Yael's passport."""
    scenario = load_scenario("s4")
    plan, trace = run_scenario(scenario, world, FAKE_TEAM)
    assert plan["status"] == "infeasible"
    assert len(plan["alternatives"]) >= 2
    assert all("passport" not in a["relaxes"] for a in plan["alternatives"])   # never offered
    assert {a["destination"] for a in plan["alternatives"]} == {"ETH", "ATH", "LON"}
    assert plan["question_for_human"].startswith("נועה")
    assert any("21,305" in c for c in plan["violated_constraints"])
    assert trace[-1]["action"] == "escalate"
    assert_official_ok(official, scenario, plan, trace)


def test_athens_alternative_names_who_stays_home(world):
    plan, _ = run_scenario(load_scenario("s4"), world, FAKE_TEAM)
    athens = next(a for a in plan["alternatives"] if a["destination"] == "ATH")
    assert athens["relaxes"] == ["everyone_travels"] and "yael" not in athens["traveler_ids"]
    assert "יעל" in athens["summary"]


def test_missed_wishes_become_tradeoffs(world):
    """Empty days answer nobody's wish. The Travel Agent never compromises silently."""
    plan, _ = run_scenario(load_scenario("s2"), world, FAKE_TEAM)
    wished = {(t.get("traveler_id"), t["issue"]) for t in plan["tradeoffs"]}
    assert ("noa", 'הרצון "טבע" לא נענה בפעילויות') in wished
    assert ("itai", 'הרצון "חיי לילה" לא נענה בפעילויות') in wished


# --- the veto loop -----------------------------------------------------------------------

def test_veto_goes_back_and_the_fix_is_approved(world, official):
    """Round 1 puts Dana in H-ETH-3 (24 steps). The Constraints Agent vetoes; round 2 fixes it."""
    calls = []

    def stubborn_then_fixed(scenario, world_, destination, envelope, feedback=None):
        calls.append(feedback)
        skeleton = cheapest_skeleton(scenario, world_, destination)
        if not feedback:
            skeleton["lodging"][0]["hotel_id"] = "H-ETH-3"
        return {"agent": "logistics", "proposal": skeleton, "notes": {}, "attempts": 1}

    scenario = load_scenario("s2")
    plan, trace = run_scenario(scenario, world, Team(stubborn_then_fixed, empty_days, no_llm))
    assert plan["status"] == "feasible" and plan["lodging"][0]["hotel_id"] != "H-ETH-3"
    assert any(f["agent"] == "constraints" and f["type"] == "steps" for f in calls[1])
    assert any(f["type"] == "your_last_proposal" for f in calls[1])
    vetoes = [e for e in trace if e["action"] == "veto" and e["agent"] == "constraints" and e["round"] == 1]
    assert any("stairs" in e["summary"] for e in vetoes)
    assert any(e["agent"] == "logistics" and e["action"] == "revise" and e["round"] == 2 for e in trace)
    assert_official_ok(official, scenario, plan, trace)


def test_rounds_never_go_above_three(world):
    def always_stairs(scenario, world_, destination, envelope, feedback=None):
        skeleton = cheapest_skeleton(scenario, world_, destination)
        skeleton["lodging"][0]["hotel_id"] = "H-ETH-3"
        return {"agent": "logistics", "proposal": skeleton, "notes": {}, "attempts": 1}

    plan, trace = run_scenario(load_scenario("s2"), world, Team(always_stairs, empty_days, no_llm))
    assert max(e["round"] for e in trace) == MAX_ROUNDS
    assert plan["status"] == "infeasible"   # Eilat never passed, so it escalates with alternatives
    assert any("Eilat" in c for c in plan["violated_constraints"])


def test_after_round_three_the_budget_agents_savings_are_applied(world, official):
    """Ran joins too many paid activities, every round. After round 3 the Travel Agent applies the
    Budget Agent's savings (here: Ran and Itai move to the cheaper hostel) until both checkers approve,
    and says so in the trade-offs."""
    scenario = load_scenario("s2")
    skeleton_cost = calculate_costs(scenario, world, cheapest_skeleton(scenario, world, "ETH"))["per_traveler"]["ran"]
    scenario["travelers"][3]["personal_budget_ils"] = round(skeleton_cost) + 600   # 880 of activities is too much

    def ran_does_everything(scenario_, world_, skeleton, feedback=None):
        result = empty_days(scenario_, world_, skeleton)
        days = {d["date"]: d for d in result["proposal"]["days"]}
        days["2027-03-12"]["items"] = [{"activity_id": "A-ETH-02", "start": "08:00", "end": "13:00", "traveler_ids": ["ran"]}]
        days["2027-03-13"]["items"] = [{"activity_id": "A-ETH-07", "start": "20:30", "end": "23:30", "traveler_ids": ["ran"]}]
        days["2027-03-14"]["items"] = [
            {"activity_id": "A-ETH-08", "start": "10:00", "end": "12:00", "traveler_ids": ["ran"]},
            {"activity_id": "A-ETH-05", "start": "13:00", "end": "14:30", "traveler_ids": ["ran"]},
            {"activity_id": "A-ETH-04", "start": "17:00", "end": "19:00", "traveler_ids": ["ran"]},
            {"activity_id": "A-ETH-10", "start": "21:00", "end": "23:30", "traveler_ids": ["ran"]},
        ]
        return result

    plan, trace = run_scenario(scenario, world, Team(fake_logistics, ran_does_everything, no_llm))
    assert plan["status"] == "feasible"
    applied = [e for e in trace if e["agent"] == "travel_agent" and "Applies the Budget Agent's saving" in e["summary"]]
    assert applied and all(e["round"] == MAX_ROUNDS for e in applied)
    assert any(t["issue"].startswith("חיסכון: ") for t in plan["tradeoffs"])   # whichever saving the Budget Agent ranked first
    assert_official_ok(official, scenario, plan, trace)


# --- choosing the destination ---------------------------------------------------------------

def test_the_models_ranking_is_used(world):
    def london_first(system_prompt, user_prompt):
        return {"ranking": ["LON", "ETH"], "reason": "A big budget: London gives Itai nightlife"}

    plan, trace = run_scenario(load_scenario("s1"), world, Team(fake_logistics, empty_days, london_first))
    assert plan["destination"] == "LON"
    assert any("London -> Eilat" in e["summary"] for e in trace)


def test_a_bad_ranking_falls_back_to_cheapest_first(world):
    def invents_athens(system_prompt, user_prompt):
        return {"ranking": ["ATH", "LON"], "reason": "..."}   # Athens was screened out

    plan, trace = run_scenario(load_scenario("s1"), world, Team(fake_logistics, empty_days, invents_athens))
    assert plan["destination"] == "ETH"
    assert any("ranking failed" in e["summary"] for e in trace)


def test_a_busy_model_is_asked_once_more(world, official, monkeypatch):
    """Gemini answers 503 once: the Travel Agent waits, asks again, and the plan is still made."""
    import agents.travel_agent as travel_agent
    monkeypatch.setattr(travel_agent, "CALL_RETRY_WAIT_SECONDS", 0)
    calls = []

    def busy_once(scenario, world_, destination, envelope, feedback=None):
        calls.append(destination)
        if len(calls) == 1:
            return {"agent": "logistics", "error": "LLM call failed: 503", "attempts": 1}
        return fake_logistics(scenario, world_, destination, envelope)

    scenario = load_scenario("s2")
    plan, trace = run_scenario(scenario, world, Team(busy_once, empty_days, no_llm))
    assert plan["status"] == "feasible" and calls == ["ETH", "ETH"]
    assert any("trying again" in e["summary"] for e in trace)
    assert_official_ok(official, scenario, plan, trace)


def test_a_destination_that_fails_moves_to_the_next(world, official, monkeypatch):
    import agents.travel_agent as travel_agent
    monkeypatch.setattr(travel_agent, "CALL_RETRY_WAIT_SECONDS", 0)

    def london_is_down(scenario, world_, destination, envelope, feedback=None):
        if destination == "LON":
            return {"agent": "logistics", "error": "LLM call failed: 503", "attempts": 1}
        return fake_logistics(scenario, world_, destination, envelope)

    def london_first(system_prompt, user_prompt):
        return {"ranking": ["LON", "ETH"], "reason": "..."}

    scenario = load_scenario("s1")
    plan, trace = run_scenario(scenario, world, Team(london_is_down, empty_days, london_first))
    assert plan["destination"] == "ETH"
    assert any("next destination" in e["summary"] for e in trace)
    assert_official_ok(official, scenario, plan, trace)


def test_the_proposers_self_check_is_visible_in_the_trace(world):
    """A proposer that fixed problems with the checkers' functions: every fixed attempt is a trace line."""
    def fixed_two_problems(scenario, world_, destination, envelope, feedback=None):
        result = fake_logistics(scenario, world_, destination, envelope)
        return {**result, "attempts": 2, "chosen_attempt": 2, "self_check": [
            {"attempt": 1, "problems": ["H-ETH-3 has 24 steps, max is 10", "ran's share is over by 120"]},
            {"attempt": 2, "problems": []}]}

    _, trace = run_scenario(load_scenario("s2"), world, Team(fixed_two_problems, empty_days, no_llm))
    line = next(e for e in trace if "self-check" in e["summary"])
    assert line["agent"] == "logistics" and line["action"] == "propose"   # attempt 1 is the proposal
    final = trace[trace.index(line) + 1]
    assert final["action"] == "revise" and "chose attempt 2 of 2" in final["summary"]
    assert "attempt 1: 2 problems" in line["summary"] and "24 steps" in line["summary"]


# --- tidy: repeats ---------------------------------------------------------------------------

def test_drop_repeats_keeps_the_first_visit_only():
    from agents.travel_agent import drop_repeats
    activities = {"A": {"category": "nature"}, "FOOD": {"category": "food"}}
    plan = {"days": [
        {"date": "d1", "items": [{"activity_id": "A", "traveler_ids": ["noa", "dana"]},
                                 {"activity_id": "FOOD", "traveler_ids": ["itai"]}]},
        {"date": "d2", "items": [{"activity_id": "A", "traveler_ids": ["dana"]},
                                 {"activity_id": "A", "traveler_ids": ["noa", "itai"]},
                                 {"activity_id": "FOOD", "traveler_ids": ["itai"]}]}]}
    tidy, removed = drop_repeats(plan, activities)
    assert tidy["days"][1]["items"] == [{"activity_id": "A", "traveler_ids": ["itai"]},   # Dana's item is gone
                                        {"activity_id": "FOOD", "traveler_ids": ["itai"]}]  # a second meal stays
    assert removed == ["A on d2 (dana)", "A on d2 (noa)"]
    assert plan["days"][1]["items"][0]["traveler_ids"] == ["dana"]                         # original untouched


def test_repeated_visits_are_removed_and_rechecked(world, official):
    """Dana goes to the spa twice. The Travel Agent removes the second visit before the checkers see
    the plan, and the trace says what was removed."""
    def spa_twice(scenario, world_, skeleton, feedback=None):
        result = empty_days(scenario, world_, skeleton)
        days = {d["date"]: d for d in result["proposal"]["days"]}
        for date in ("2027-03-12", "2027-03-14"):
            days[date]["items"] = [{"activity_id": "A-ETH-08", "start": "10:00", "end": "12:00", "traveler_ids": ["dana"]}]
        return result

    scenario = load_scenario("s2")
    plan, trace = run_scenario(scenario, world, Team(fake_logistics, spa_twice, no_llm))
    visits = [i for d in plan["days"] for i in d["items"] if i["activity_id"] == "A-ETH-08"]
    assert len(visits) == 1 and visits[0]["traveler_ids"] == ["dana"]
    line = next(e for e in trace if "Tidies the days" in e["summary"])
    assert line["agent"] == "travel_agent" and "A-ETH-08 on 2027-03-14 (dana)" in line["summary"]
    checked = trace[trace.index(line) + 1]                  # the checkers see the tidy plan
    assert checked["agent"] == "constraints" and checked["action"] == "approve"
    assert_official_ok(official, scenario, plan, trace)


# --- broken answers never crash the Travel Agent ------------------------------------------------

def test_a_cut_off_answer_is_vetoed_and_fixed_not_a_crash(world, official):
    """Found in a live run: Gemini's JSON was cut off, so the days came back as None.
    The Constraints Agent vetoes the structure, and round 2 gets a good answer."""
    calls = []

    def cut_off_then_fine(scenario, world_, skeleton, feedback=None):
        calls.append(feedback)
        result = empty_days(scenario, world_, skeleton)
        if len(calls) == 1:
            result["proposal"]["days"] = None
        return result

    scenario = load_scenario("s2")
    plan, trace = run_scenario(scenario, world, Team(fake_logistics, cut_off_then_fine, no_llm))
    assert plan["status"] == "feasible" and len(calls) == 2
    assert any("broken answer" in e["summary"] for e in trace)
    assert any(e["agent"] == "constraints" and e["action"] == "veto" and e["round"] == 1 for e in trace)
    assert_official_ok(official, scenario, plan, trace)


def test_the_trace_is_english_and_noas_parts_are_hebrew(world):
    """No mixed languages in the trace (and the terminal). Noa reads the question, summaries and trade-offs in Hebrew."""
    import re
    plan, trace = run_scenario(load_scenario("s4"), world, FAKE_TEAM)
    hebrew = re.compile("[\u0590-\u05FF]")
    assert not [e["summary"] for e in trace if hebrew.search(e["summary"])]
    assert hebrew.search(plan["question_for_human"]) and all(hebrew.search(a["summary"]) for a in plan["alternatives"])


# --- found by reading the plans by hand: the official validator does not check these ---------

def test_an_activity_with_nobody_in_it_is_removed_even_a_meal():
    from agents.travel_agent import drop_repeats
    plan = {"days": [{"date": "d1", "items": [{"activity_id": "FOOD", "traveler_ids": []}]}]}
    tidy, removed = drop_repeats(plan, {"FOOD": {"category": "food"}})
    assert tidy["days"][0]["items"] == [] and removed == ["FOOD on d1 (nobody is in it)"]


def test_tradeoffs_come_from_the_plan_not_from_the_model(world):
    """The model claims Ran was taken out of an activity. No such thing in the plan, so Noa never reads it."""
    def storyteller(scenario, world_, skeleton, feedback=None):
        result = empty_days(scenario, world_, skeleton)
        result["notes"] = {"tradeoffs": [{"traveler_id": "ran", "issue": "a story", "decision": "-", "reason": "-"}]}
        return result

    plan, _ = run_scenario(load_scenario("s2"), world, Team(fake_logistics, storyteller, no_llm))
    assert not any(t["issue"] == "a story" for t in plan["tradeoffs"])
