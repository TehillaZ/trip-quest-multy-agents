"""Loads the scenario files and the travel-world data pack (read-only)."""

import json
from pathlib import Path

# yourProjectCode/common/data_loader.py -> repo root is three levels up
REPO_ROOT = Path(__file__).resolve().parents[3]
INSTRUCTIONS_DIR = REPO_ROOT / "instructions_and_data"
DATA_DIR = INSTRUCTIONS_DIR / "data"
SCENARIOS_DIR = INSTRUCTIONS_DIR / "scenarios"

WORLD_FILES = ("transport", "hotels", "activities", "rules")


def read_json(path: Path):
    """Read one JSON file (UTF-8, because the data contains Hebrew)."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_scenario(scenario_id: str) -> dict:
    """Load one scenario, e.g. load_scenario("s2")."""
    path = SCENARIOS_DIR / f"{scenario_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Scenario not found: {path}")
    return read_json(path)


def load_world() -> dict:
    """Load the whole data pack: {"transport": [...], "hotels": [...], ...}."""
    return {name: read_json(DATA_DIR / f"{name}.json") for name in WORLD_FILES}


if __name__ == "__main__":
    # Quick check: python -m common.data_loader
    world = load_world()
    for name in ("transport", "hotels", "activities"):
        print(f"{name}: {len(world[name])} items")
    print("destinations:", list(world["rules"]["destinations"]))
    print("s2 budget:", load_scenario("s2")["group_budget_ils"])
