"""Stage 1: one agent gets everything and returns a trip plan.

Run from yourProjectCode:  python -m stage1.single_agent s2 s3
"""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from common.data_loader import INSTRUCTIONS_DIR, REPO_ROOT, load_scenario, load_world, read_json
from common.llm_client import DEFAULT_MODEL, ask_llm

PROMPT_PATH = Path(__file__).parent / "single_agent_prompt.md"
OUTPUT_FORMAT_DIR = INSTRUCTIONS_DIR / "output-format"
RUNS_DIR = REPO_ROOT / "your_solution" / "stage1-single-agent" / "runs"
DEFAULT_SCENARIOS = ("s2", "s3")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("stage1")


def to_json_text(data) -> str:
    """Pretty JSON that keeps Hebrew readable (no \\u05d3 escapes)."""
    return json.dumps(data, ensure_ascii=False, indent=2)


def build_user_prompt(scenario: dict, world: dict) -> str:
    """Put the scenario, the data pack and the output format into one message."""
    schema = read_json(OUTPUT_FORMAT_DIR / "trip_plan.schema.json")
    example = read_json(OUTPUT_FORMAT_DIR / "example_trip_plan.json")
    return (
        f"## Scenario\n{to_json_text(scenario)}\n\n"
        f"## Data pack\n{to_json_text(world)}\n\n"
        f"## Output schema\n{to_json_text(schema)}\n\n"
        f"## Example plan (for a different scenario, do not copy it)\n{to_json_text(example)}"
    )


def make_run_dir() -> Path:
    """Each run gets its own folder, e.g. runs/gemini-2.5-flash/20261219-2015."""
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    run_dir = RUNS_DIR / model / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def run_scenario(scenario_id: str, system_prompt: str, world: dict, run_dir: Path) -> Path:
    """Ask the agent for one plan and save it to <run_dir>/trip_plan_<id>.json."""
    scenario = load_scenario(scenario_id)
    logger.info("Planning %s: %s", scenario_id, scenario["title"])
    plan = ask_llm(system_prompt, build_user_prompt(scenario, world))

    out_path = run_dir / f"trip_plan_{scenario_id}.json"
    out_path.write_text(to_json_text(plan), encoding="utf-8")
    logger.info("Saved %s (status=%s)", out_path.name, plan.get("status"))
    return out_path


def main() -> None:
    scenario_ids = sys.argv[1:] or DEFAULT_SCENARIOS
    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    world = load_world()
    run_dir = make_run_dir()
    logger.info("Saving this run to %s", run_dir)
    for scenario_id in scenario_ids:
        try:
            run_scenario(scenario_id, system_prompt, world, run_dir)
        except Exception:
            # one broken scenario should not stop the others
            logger.exception("Scenario %s failed", scenario_id)


if __name__ == "__main__":
    main()
