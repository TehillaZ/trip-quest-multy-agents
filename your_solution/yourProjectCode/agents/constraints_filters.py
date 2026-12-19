"""Constraints Agent, part 4: pre-filters for the proposers.

Checking AFTER a proposal costs a revision round. Filtering BEFORE means the Logistics and
Itinerary agents simply never see an option that is illegal for a traveler.
These return plain data (ids + who may use each item) to put in the proposers' prompts.
"""

from common.time_utils import parse_date, weekday_code


def travelers_blocked_by_steps(scenario: dict, steps: int) -> list[str]:
    """Who can't reach a place with this many steps."""
    return [t["id"] for t in scenario["travelers"] if t["max_steps"] is not None and steps > t["max_steps"]]


def allowed_transport(scenario: dict, world: dict, destination: str) -> dict:
    """Outbound options that run on the first day and return options that run on the last day."""
    first_day = weekday_code(parse_date(scenario["trip"]["start_date"]))
    last_day = weekday_code(parse_date(scenario["trip"]["end_date"]))
    options = {"outbound": [], "return": []}
    for item in world["transport"]:
        if item["city"] != destination:
            continue
        needed_day = first_day if item["direction"] == "outbound" else last_day
        if needed_day in item["days"]:
            options[item["direction"]].append(item)
    return options


def allowed_hotels(scenario: dict, world: dict, destination: str) -> list[dict]:
    """Hotels in the destination, each marked with who may NOT stay there (stairs).
    A hotel isn't dropped just because one traveler can't use it: the group may split."""
    return [
        {**hotel, "not_allowed_for": travelers_blocked_by_steps(scenario, hotel["steps"])}
        for hotel in world["hotels"]
        if hotel["city"] == destination
    ]


def can_join_activity(traveler: dict, activity: dict) -> bool:
    """Stairs and diet: the per-traveler rules that don't depend on the date."""
    if traveler["max_steps"] is not None and activity["steps"] > traveler["max_steps"]:
        return False
    if traveler["dietary"] == "vegetarian" and activity["category"] == "food" and not activity["vegetarian_ok"]:
        return False
    return True


def allowed_activities(scenario: dict, world: dict, destination: str) -> list[dict]:
    """Activities in the destination, each with the list of travelers allowed to join.
    Activities nobody may join are dropped. (Opening days/hours are still checked by check_plan.)"""
    result = []
    for activity in world["activities"]:
        if activity["city"] != destination:
            continue
        allowed = [t["id"] for t in scenario["travelers"] if can_join_activity(t, activity)]
        if allowed:
            result.append({**activity, "allowed_travelers": allowed})
    return result
