"""Stage 4: run the Travel Agent on the scenarios and save trip_plan_<id>.json and trace_<id>.json.

Run from yourProjectCode:  python -m orchestrator.run s1 s2 s3 s4   (calls the LLM)
Writes your_solution/outputs/. Then check with the official validator:
  python ../../instructions_and_data/selfValidationTool/validate.py
"""

import json
import logging
import sys

from agents.travel_agent import run_scenario
from common.data_loader import REPO_ROOT, load_scenario, load_world
from common.llm_client import current_model

OUTPUTS_DIR = REPO_ROOT / "your_solution" / "outputs"
SCENARIOS = ["s1", "s2", "s3", "s4"]

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("stage4")


def save(name: str, data) -> None:
    (OUTPUTS_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    scenario_ids = sys.argv[1:] or SCENARIOS
    world = load_world()
    logger.info("Model: %s", current_model())
    for scenario_id in scenario_ids:
        try:
            plan, trace = run_scenario(load_scenario(scenario_id), world)
        except Exception:
            logger.exception("FAIL %s", scenario_id)
            continue
        save(f"trip_plan_{scenario_id}.json", plan)
        save(f"trace_{scenario_id}.json", trace)
        logger.info("OK   %s: %s, %d trace events", scenario_id, plan["status"], len(trace))


if __name__ == "__main__":
    main()
