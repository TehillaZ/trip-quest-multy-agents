"""Checks that a proposal has the right SHAPE before any rule is checked.

Proposals come from an LLM, so a missing field or a date like "11/3" must come back
as a clear violation the proposer can fix - never as a crash.
"""

import re
from datetime import date

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")   # 2027-03-11
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")  # 08:30


class Stage:
    SKELETON = "skeleton"  # destination + transport + lodging (Logistics Agent)
    PLAN = "plan"          # skeleton + days + documents (Itinerary Agent)


def is_date(value) -> bool:
    if not isinstance(value, str) or not DATE_PATTERN.match(value):
        return False
    try:
        date.fromisoformat(value)  # also rejects 2027-02-30
        return True
    except ValueError:
        return False


def is_time(value) -> bool:
    return isinstance(value, str) and bool(TIME_PATTERN.match(value))


def is_id_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def require_list(container: dict, key: str, where: str, problems: list[str], optional: bool = False) -> list:
    """Return container[key] if it is a list; otherwise record a problem and return []."""
    value = container.get(key)
    if value is None and optional:
        return []
    if not isinstance(value, list):
        problems.append(f"{where}.{key} must be a list")
        return []
    return value


def check_fields(entry, where: str, rules: dict, problems: list[str]) -> bool:
    """rules: {field: validator}. Records a problem for each missing/invalid field."""
    if not isinstance(entry, dict):
        problems.append(f"{where} must be an object")
        return False
    ok = True
    for field, validator in rules.items():
        if field not in entry:
            problems.append(f"{where} is missing '{field}'")
            ok = False
        elif not validator(entry[field]):
            problems.append(f"{where}.{field} has an invalid value: {entry[field]!r}")
            ok = False
    return ok


def format_problems(proposal, stage: str) -> list[str]:
    """All shape problems in the proposal (empty list = well-formed)."""
    if not isinstance(proposal, dict):
        return ["The proposal must be a JSON object"]
    problems = []
    if not isinstance(proposal.get("destination"), str):
        problems.append("'destination' is missing or not a string")
    if "traveler_ids" in proposal and not is_id_list(proposal["traveler_ids"]):
        problems.append("'traveler_ids' must be a list of traveler ids")

    for i, booking in enumerate(require_list(proposal, "transport", "proposal", problems)):
        check_fields(booking, f"transport[{i}]", {"transport_id": lambda v: isinstance(v, str), "date": is_date, "traveler_ids": is_id_list}, problems)

    for i, stay in enumerate(require_list(proposal, "lodging", "proposal", problems)):
        if check_fields(stay, f"lodging[{i}]", {"hotel_id": lambda v: isinstance(v, str), "check_in": is_date, "check_out": is_date}, problems):
            if stay["check_out"] <= stay["check_in"]:
                problems.append(f"lodging[{i}].check_out must be after check_in")
            for j, room in enumerate(require_list(stay, "rooms", f"lodging[{i}]", problems)):
                check_fields(room, f"lodging[{i}].rooms[{j}]", {"room_type": lambda v: isinstance(v, str), "traveler_ids": is_id_list}, problems)

    if stage == Stage.PLAN:
        for i, day in enumerate(require_list(proposal, "days", "proposal", problems)):
            if check_fields(day, f"days[{i}]", {"date": is_date}, problems):
                for j, item in enumerate(require_list(day, "items", f"days[{i}]", problems)):
                    if check_fields(item, f"days[{i}].items[{j}]", {"activity_id": lambda v: isinstance(v, str), "start": is_time, "end": is_time, "traveler_ids": is_id_list}, problems):
                        if item["end"] <= item["start"]:
                            problems.append(f"days[{i}].items[{j}] ends before it starts")
        for i, document in enumerate(require_list(proposal, "documents", "proposal", problems, optional=True)):
            check_fields(document, f"documents[{i}]", {"doc_id": lambda v: isinstance(v, str), "traveler_ids": is_id_list}, problems)
    return problems
