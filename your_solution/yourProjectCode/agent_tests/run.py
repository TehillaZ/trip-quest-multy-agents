"""Stage 3: run one agent alone on its fixed test input and save the real output.

Run from yourProjectCode:  python -m agent_tests.run constraints   (or: budget, logistics, itinerary)
Reads  your_solution/stage3-agents/<agent>/test_input.json
Writes your_solution/stage3-agents/<agent>/test_output.json
"""

import json
import logging
import sys

from agents.budget_agent import check_budget, relaxation_prices, set_envelope
from agents.constraints_agent import check_plan, check_skeleton, screen_destinations
from agents.itinerary_agent import propose_itinerary
from agents.logistics_agent import propose_skeleton
from common.data_loader import REPO_ROOT, load_scenario, load_world

STAGE3_DIR = REPO_ROOT / "your_solution" / "stage3-agents"

# action name in test_input.json -> function(scenario, world, case) -> result
ACTIONS = {
    "screen_destinations": lambda scenario, world, case: screen_destinations(scenario, world),
    "check_skeleton": lambda scenario, world, case: check_skeleton(scenario, world, case["proposal"], case.get("relaxes")),
    "check_plan": lambda scenario, world, case: check_plan(scenario, world, case["proposal"], case.get("relaxes")),
    # Budget Agent. The envelope gets the destinations the Constraints Agent allowed, as in the real flow.
    "set_envelope": lambda scenario, world, case: set_envelope(
        scenario, world, screen_destinations(scenario, world)["eligible_destinations"]),
    "check_budget": lambda scenario, world, case: check_budget(scenario, world, case["proposal"], case.get("relaxes")),
    "relaxation_prices": lambda scenario, world, case: relaxation_prices(scenario, world),
    # Logistics and Itinerary agents (call the LLM). The checkers' verdicts are added so the output shows if it passed.
    "propose_skeleton": lambda scenario, world, case: propose_and_check(scenario, world, case),
    "propose_itinerary": lambda scenario, world, case: plan_and_check(scenario, world, case),
}


def propose_and_check(scenario: dict, world: dict, case: dict) -> dict:
    destination = case["destination"]
    envelope = set_envelope(scenario, world, [destination])["destinations"][destination]
    result = propose_skeleton(scenario, world, destination, envelope, case.get("feedback"))
    if "proposal" in result and not result["format_problems"]:
        result["checked_by"] = {
            "constraints": check_skeleton(scenario, world, result["proposal"]),
            "budget": check_budget(scenario, world, result["proposal"]),
        }
    return result


def plan_and_check(scenario: dict, world: dict, case: dict) -> dict:
    result = propose_itinerary(scenario, world, case["skeleton"], case.get("feedback"))
    if "proposal" in result and not result["format_problems"]:
        result["checked_by"] = {
            "constraints": check_plan(scenario, world, result["proposal"]),
            "budget": check_budget(scenario, world, result["proposal"]),
        }
    return result

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("stage3")


def run_case(case: dict, world: dict) -> dict:
    action = ACTIONS.get(case["action"])
    if action is None:
        raise ValueError(f"Unknown action '{case['action']}'. Known: {sorted(ACTIONS)}")
    result = action(load_scenario(case["scenario_id"]), world, case)
    return {"name": case["name"], "result": result}


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m agent_tests.run <agent-folder-name>")
    agent_dir = STAGE3_DIR / sys.argv[1]
    test_input = json.loads((agent_dir / "test_input.json").read_text(encoding="utf-8"))
    world = load_world()

    outputs = []
    for case in test_input["cases"]:
        try:
            outputs.append(run_case(case, world))
            logger.info("OK   %s", case["name"])
        except Exception as error:
            logger.exception("FAIL %s", case["name"])
            outputs.append({"name": case["name"], "error": str(error)})

    output = {"agent": test_input["agent"], "cases": outputs}
    (agent_dir / "test_output.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved %s", agent_dir / "test_output.json")


if __name__ == "__main__":
    main()
