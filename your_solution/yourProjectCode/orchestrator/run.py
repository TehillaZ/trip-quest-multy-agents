"""Stage 4: run the Travel Agent on the scenarios and save trip_plan_<id>.json and trace_<id>.json.

Run from yourProjectCode:  python -m orchestrator.run s1 s2 s3 s4   (calls the LLM)
Writes your_solution/outputs/. Then check with the official validator:
  python ../../instructions_and_data/selfValidationTool/validate.py

Demo:  python -m orchestrator.run --no-self-check s1
  The proposers send their first answer without checking it themselves, so the checkers catch the
  mistakes and the veto rounds between agents show in the trace. Written to
  your_solution/stage4-travel-agent/demo_no_self_check/, never to outputs/.
"""

import argparse
import json
import logging

from pathlib import Path

from agents import proposer
from agents.travel_agent import run_scenario
from common.data_loader import REPO_ROOT, load_scenario, load_world
from common.llm_client import current_model

OUTPUTS_DIR = REPO_ROOT / "your_solution" / "outputs"
DEMO_DIR = REPO_ROOT / "your_solution" / "stage4-travel-agent" / "demo_no_self_check"
SCENARIOS = ["s1", "s2", "s3", "s4"]

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("stage4")


def save(folder, name: str, data) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Travel Agent on the scenarios.")
    parser.add_argument("scenarios", nargs="*", default=SCENARIOS, help="scenario ids, default: all four")
    parser.add_argument("--no-self-check", action="store_true",
                        help="demo: proposers skip their self-check; output goes to the demo folder")
    parser.add_argument("--out", type=Path, help="write to this folder instead (e.g. for a try-out run)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    folder = OUTPUTS_DIR
    if args.no_self_check:
        proposer.MAX_RETRIES = 0  # one answer per round, checked only by the checkers
        folder = DEMO_DIR
    if args.out:
        folder = args.out
    world = load_world()
    logger.info("Model: %s, self-check: %s, writing to %s", current_model(),
                "off" if args.no_self_check else "on", folder)
    scenario_ids = args.scenarios
    for scenario_id in scenario_ids:
        try:
            plan, trace = run_scenario(load_scenario(scenario_id), world)
        except Exception:
            logger.exception("FAIL %s", scenario_id)
            continue
        save(folder, f"trip_plan_{scenario_id}.json", plan)
        save(folder, f"trace_{scenario_id}.json", trace)
        logger.info("OK   %s: %s, %d trace events", scenario_id, plan["status"], len(trace))


if __name__ == "__main__":
    main()
