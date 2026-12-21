"""How stable is the team? Runs each scenario several times (the LLM answers differently each time)
and checks every run with the official validator. Writes a table, never touches outputs/.

Run from yourProjectCode:  python -m orchestrator.stability --runs 3   (calls the LLM: many calls)
"""

import argparse
import copy
import importlib.util
import json
import logging
import time
from statistics import mean

from agents.travel_agent import run_scenario
from common.data_loader import DATA_DIR, INSTRUCTIONS_DIR, REPO_ROOT, load_scenario, load_world
from common.llm_client import current_model

SCENARIOS = ["s1", "s2", "s3", "s4"]
RESULTS_DIR = REPO_ROOT / "your_solution" / "stage4-travel-agent" / "stability"
SCREENING_MARKS = ("פוסל את", "לא נכנס לתקציב")  # vetoes of a whole destination, before planning

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger("stability")
logger.setLevel(logging.INFO)


def load_official_validator():
    path = INSTRUCTIONS_DIR / "selfValidationTool" / "validate.py"
    spec = importlib.util.spec_from_file_location("official_validate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def one_run(official, official_world, world, scenario_id: str) -> dict:
    scenario = load_scenario(scenario_id)
    started = time.monotonic()
    try:
        plan, trace = run_scenario(scenario, world)
    except Exception as error:
        logger.exception("run failed: %s", scenario_id)
        return {"scenario": scenario_id, "crashed": str(error)}
    fails, warnings = official.check_trip_plan(official_world, scenario, copy.deepcopy(plan))
    trace_fails, trace_warnings = official.check_trace(trace, scenario, plan["status"])
    return {
        "scenario": scenario_id, "status": plan["status"], "destination": plan.get("destination"),
        "total": (plan.get("budget") or {}).get("total"),
        "alternatives": [a["destination"] for a in plan.get("alternatives", [])],
        "official_fails": len(fails) + len(trace_fails), "official_warnings": len(warnings) + len(trace_warnings),
        "planning_vetoes": sum(e["action"] == "veto" and not any(m in e["summary"] for m in SCREENING_MARKS)
                               for e in trace),
        "max_round": max(e["round"] for e in trace), "tradeoffs": len(plan.get("tradeoffs", [])),
        "seconds": round(time.monotonic() - started),
    }


def table(results: list[dict], runs: int) -> str:
    lines = ["| Scenario | Passed the official validator | Status | Destination / alternatives | Total (ILS) | Planning vetoes | Max round | Seconds |",
             "|---|---|---|---|---|---|---|---|"]
    for scenario_id in SCENARIOS:
        rows = [r for r in results if r["scenario"] == scenario_id]
        if not rows:
            continue
        ok = [r for r in rows if not r.get("crashed") and r["official_fails"] == 0]
        done = [r for r in rows if not r.get("crashed")]
        statuses = ", ".join(sorted({r["status"] for r in done}))
        places = ", ".join(sorted({r["destination"] or "/".join(r["alternatives"]) for r in done}))
        totals = [r["total"] for r in done if r["total"]]
        total = f"{min(totals):,}–{max(totals):,}" if totals else "-"
        lines.append(f"| {scenario_id} | {len(ok)}/{len(rows)} | {statuses} | {places} | {total} | "
                     f"{', '.join(str(r['planning_vetoes']) for r in done)} | {max(r['max_round'] for r in done)} | "
                     f"{round(mean(r['seconds'] for r in done))} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run each scenario several times and validate every run.")
    parser.add_argument("scenarios", nargs="*", default=SCENARIOS)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    official = load_official_validator()
    official_world = official.World(str(DATA_DIR))
    world = load_world()
    results = []
    for scenario_id in args.scenarios:
        for n in range(1, args.runs + 1):
            result = one_run(official, official_world, world, scenario_id)
            results.append(result)
            logger.info("%s run %d: %s", scenario_id, n, json.dumps(result, ensure_ascii=False))

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "results.json").write_text(json.dumps(
        {"model": current_model(), "runs_per_scenario": args.runs, "results": results},
        ensure_ascii=False, indent=2), encoding="utf-8")
    (RESULTS_DIR / "table.md").write_text(table(results, args.runs) + "\n", encoding="utf-8")
    print(table(results, args.runs))


if __name__ == "__main__":
    main()
