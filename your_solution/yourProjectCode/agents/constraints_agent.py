"""Constraints Agent: guards the rules and the travelers. Pure code, no LLM in the checks.

Part 1: screen_destinations() - which destinations are legal before anything is booked.
Part 2: check_skeleton()       - is a transport + hotel proposal legal for every traveler.
Part 3: check_plan()           - the full plan: skeleton + daily activities + entry documents.
"""

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from agents.proposal_format import Stage, format_problems
from common.time_utils import add_months, parse_date, to_minutes, weekday_code

AGENT_NAME = "constraints"
# The data pack gives a fixed departure only as free text: "יציאה אחת ביום, 08:00" (one departure a day)
FIXED_DEPARTURE = re.compile(r"יציאה אחת ביום, (\d{2}:\d{2})")


class Verdict:
    APPROVE = "approve"
    VETO = "veto"


class ViolationType:
    PASSPORT = "passport"
    ABROAD_ONLY = "abroad_only"
    NOT_ALLOWED = "destination_not_allowed"
    EVERYONE_TRAVELS = "everyone_travels"
    UNKNOWN_ID = "unknown_id"        # an id that is not in the data pack (hallucination)
    WRONG_CITY = "wrong_city"
    TRANSPORT = "transport"
    LODGING = "lodging"
    STEPS = "steps"
    ACTIVITY = "activity"            # closed day, outside opening hours, too short, outside the trip
    DIETARY = "dietary"
    TIMING = "timing"                # not enough time after landing / before the return trip
    OVERLAP = "overlap"              # one traveler in two places at once
    DOCUMENTS = "documents"
    FORMAT = "format"                # the proposal is malformed (missing field, bad date...)


# The only constraints Noa may drop in an alternative (from the output-format README).
# Stairs, diet, opening hours etc. are never relaxable.
RELAXABLE = {"budget", ViolationType.PASSPORT, ViolationType.ABROAD_ONLY, ViolationType.EVERYONE_TRAVELS}


class PassportRule:
    SCHENGEN = "schengen"                      # valid N months after leaving (Athens)
    VALID_THROUGH_STAY = "valid_through_stay"  # valid until the trip ends (London)


@dataclass
class Violation:
    type: str
    detail: str
    traveler_id: str | None = None
    item_id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def check_passport(traveler: dict, destination_id: str, rule: dict | None, trip_end: date) -> Violation | None:
    """Return a Violation if the traveler's passport does not meet the destination's rule."""
    if rule is None:  # e.g. Eilat: domestic, no passport needed
        return None

    expires = parse_date(traveler["passport_expires"])
    if rule["type"] == PassportRule.SCHENGEN:
        needed_until = add_months(trip_end, rule["min_validity_months_after_departure"])
    elif rule["type"] == PassportRule.VALID_THROUGH_STAY:
        needed_until = trip_end
    else:
        raise ValueError(f"Unknown passport rule type: {rule['type']}")

    if expires < needed_until:
        return Violation(
            type=ViolationType.PASSPORT,
            traveler_id=traveler["id"],
            item_id=destination_id,
            detail=f"Passport valid until {expires}, but {destination_id} requires validity until {needed_until}",
        )
    return None


def check_destination(scenario: dict, world: dict, destination_id: str) -> list[Violation]:
    """All the reasons this destination is illegal for this group (empty list = legal)."""
    destination = world["rules"]["destinations"][destination_id]
    violations = []

    if destination_id not in scenario["destinations_allowed"]:
        violations.append(Violation(ViolationType.NOT_ALLOWED, f"{destination_id} is not allowed in this scenario"))

    if scenario.get("abroad_only") and not destination["abroad"]:
        violations.append(Violation(ViolationType.ABROAD_ONLY, f"{destination_id} is not abroad, and management requires abroad"))

    trip_end = parse_date(scenario["trip"]["end_date"])
    for traveler in scenario["travelers"]:
        problem = check_passport(traveler, destination_id, destination.get("passport"), trip_end)
        if problem:
            violations.append(problem)

    return violations


def screen_destinations(scenario: dict, world: dict) -> dict:
    """Step 1 of the flow: split all destinations into eligible and rejected (with reasons)."""
    eligible, rejected = [], {}
    for destination_id in world["rules"]["destinations"]:
        violations = check_destination(scenario, world, destination_id)
        if violations:
            rejected[destination_id] = [v.to_dict() for v in violations]
        else:
            eligible.append(destination_id)
    return {"agent": AGENT_NAME, "eligible_destinations": eligible, "rejected": rejected}


# --- Part 2: checking a skeleton proposal (transport + lodging) -------------

def index_by_id(items: list[dict]) -> dict:
    """[{"id": "H-ETH-1", ...}] -> {"H-ETH-1": {...}} for fast lookup."""
    return {item["id"]: item for item in items}


def traveling_ids(scenario: dict, proposal: dict, relaxes: set[str]) -> tuple[list[str], list[Violation]]:
    """Who travels in this proposal. Leaving someone out is a violation, unless relaxed."""
    all_ids = [t["id"] for t in scenario["travelers"]]
    ids = proposal.get("traveler_ids") or all_ids
    missing = [i for i in all_ids if i not in ids]
    if missing and ViolationType.EVERYONE_TRAVELS not in relaxes:
        return ids, [Violation(ViolationType.EVERYONE_TRAVELS, f"Not everyone travels. Missing: {', '.join(missing)}")]
    return ids, []


def check_transport(scenario: dict, world: dict, proposal: dict, traveler_ids: list[str]) -> list[Violation]:
    """Each traveler: exactly one outbound ticket on the first day and one return ticket on the last day,
    on a weekday the service runs (no flights or buses on Shabbat)."""
    transport = index_by_id(world["transport"])
    destination = proposal["destination"]
    start = parse_date(scenario["trip"]["start_date"])
    end = parse_date(scenario["trip"]["end_date"])
    violations = []
    tickets = Counter()  # (traveler_id, direction) -> number of tickets

    for booking in proposal.get("transport", []):
        item_id = booking.get("transport_id")
        item = transport.get(item_id)
        if item is None:
            violations.append(Violation(ViolationType.UNKNOWN_ID, f"Transport {item_id} is not in the data pack", item_id=item_id))
            continue
        if item["city"] != destination:
            violations.append(Violation(ViolationType.WRONG_CITY, f"{item_id} goes to {item['city']}, not {destination}", item_id=item_id))
            continue

        day = parse_date(booking["date"])
        if weekday_code(day) not in item["days"]:
            violations.append(Violation(ViolationType.TRANSPORT, f"{item_id} does not run on {weekday_code(day)} ({day})", item_id=item_id))
        expected_day = start if item["direction"] == "outbound" else end
        if day != expected_day:
            violations.append(Violation(ViolationType.TRANSPORT, f"{item_id} must be on {expected_day}, not {day}", item_id=item_id))

        for traveler_id in booking.get("traveler_ids", []):
            tickets[(traveler_id, item["direction"])] += 1

    for traveler_id in traveler_ids:
        for direction in ("outbound", "return"):
            count = tickets[(traveler_id, direction)]
            if count != 1:
                violations.append(Violation(ViolationType.TRANSPORT, f"Has {count} {direction} tickets, needs exactly 1", traveler_id=traveler_id))
    return violations


def check_lodging(scenario: dict, world: dict, proposal: dict, traveler_ids: list[str]) -> list[Violation]:
    """Each traveler: exactly one bed every night, in a room that fits, in a hotel they can reach (stairs)."""
    hotels = index_by_id(world["hotels"])
    room_capacity = world["rules"]["room_types"]  # {"single": 1, "double": 2}
    travelers = {t["id"]: t for t in scenario["travelers"]}
    start = parse_date(scenario["trip"]["start_date"])
    end = parse_date(scenario["trip"]["end_date"])
    violations = []
    beds = Counter()  # (traveler_id, night) -> number of beds

    for stay in proposal.get("lodging", []):
        hotel_id = stay.get("hotel_id")
        hotel = hotels.get(hotel_id)
        if hotel is None:
            violations.append(Violation(ViolationType.UNKNOWN_ID, f"Hotel {hotel_id} is not in the data pack", item_id=hotel_id))
            continue
        if hotel["city"] != proposal["destination"]:
            violations.append(Violation(ViolationType.WRONG_CITY, f"{hotel_id} is in {hotel['city']}", item_id=hotel_id))
            continue
        check_in, check_out = parse_date(stay["check_in"]), parse_date(stay["check_out"])
        nights = [check_in + timedelta(days=k) for k in range((check_out - check_in).days)]

        for room in stay.get("rooms", []):
            room_type, occupants = room.get("room_type"), room.get("traveler_ids", [])
            if room_type not in room_capacity:
                violations.append(Violation(ViolationType.LODGING, f"Unknown room type '{room_type}' in {hotel_id}", item_id=hotel_id))
                continue
            if len(occupants) > room_capacity[room_type]:
                violations.append(Violation(ViolationType.LODGING, f"{len(occupants)} people in a {room_type} room in {hotel_id}", item_id=hotel_id))
            for traveler_id in occupants:
                max_steps = travelers.get(traveler_id, {}).get("max_steps")
                if max_steps is not None and hotel["steps"] > max_steps:
                    violations.append(Violation(ViolationType.STEPS, f"{hotel_id} has {hotel['steps']} steps, max is {max_steps}", traveler_id=traveler_id, item_id=hotel_id))
                for night in nights:
                    beds[(traveler_id, night)] += 1

    for traveler_id in traveler_ids:
        for k in range((end - start).days):
            night = start + timedelta(days=k)
            if beds[(traveler_id, night)] != 1:
                violations.append(Violation(ViolationType.LODGING, f"Has {beds[(traveler_id, night)]} beds on the night of {night}, needs exactly 1", traveler_id=traveler_id))
    return violations


def validate_relaxes(relaxes) -> set[str]:
    """Only the 4 constraints the challenge allows Noa to drop. Dana's stairs can never be relaxed.
    A wrong value is a bug in the Travel Agent's code, so it raises instead of becoming a violation."""
    relaxes = set(relaxes or ())
    unknown = relaxes - RELAXABLE
    if unknown:
        raise ValueError(f"These constraints cannot be relaxed: {sorted(unknown)}. Allowed: {sorted(RELAXABLE)}")
    return relaxes


def make_result(violations: list[Violation]) -> dict:
    verdict = Verdict.VETO if violations else Verdict.APPROVE
    return {"agent": AGENT_NAME, "verdict": verdict, "violations": [v.to_dict() for v in violations]}


def format_violations(proposal, stage: str) -> list[Violation]:
    return [Violation(ViolationType.FORMAT, problem) for problem in format_problems(proposal, stage)]


def skeleton_violations(scenario: dict, world: dict, proposal: dict, relaxes: set[str]) -> tuple[list[Violation], list[str] | None]:
    """Rule violations of the skeleton, plus who travels (None if the destination is unknown)."""
    destination = proposal["destination"]
    if destination not in world["rules"]["destinations"]:
        return [Violation(ViolationType.UNKNOWN_ID, f"Destination {destination} is not in the data pack", item_id=destination)], None

    traveler_ids, violations = traveling_ids(scenario, proposal, relaxes)
    # passport problems only count for people who actually travel (e.g. "everyone but Yael")
    violations += [
        v for v in check_destination(scenario, world, destination)
        if v.type not in relaxes and (v.traveler_id is None or v.traveler_id in traveler_ids)
    ]
    violations += check_transport(scenario, world, proposal, traveler_ids)
    violations += check_lodging(scenario, world, proposal, traveler_ids)
    return violations, traveler_ids


def check_skeleton(scenario: dict, world: dict, proposal: dict, relaxes: set[str] | None = None) -> dict:
    """Check a Logistics proposal. relaxes: constraints Noa agreed to drop (for alternatives)."""
    relaxes = validate_relaxes(relaxes)
    problems = format_violations(proposal, Stage.SKELETON)
    if problems:
        return make_result(problems)  # can't check rules on a broken shape
    violations, _ = skeleton_violations(scenario, world, proposal, relaxes)
    return make_result(violations)


# --- Part 3: checking the full plan (activities + documents) ----------------

def opening_hours(activity: dict, weekday: str) -> tuple[str, str]:
    """Regular hours, unless this weekday has its own (e.g. Friday closes early)."""
    override = activity.get("hours_override", {}).get(weekday)
    return (override[0], override[1]) if override else (activity["open"], activity["close"])


def fixed_departure(activity: dict) -> str | None:
    """'08:00' for an activity that leaves once a day at a set time (the jeep tour), else None."""
    match = FIXED_DEPARTURE.search(activity.get("notes") or "")
    return match.group(1) if match else None


def free_time_window(world: dict, proposal: dict) -> tuple[dict, dict]:
    """Per traveler: earliest minute on day 1 (landing + transfer to the hotel) and
    latest minute on the last day (departure - check-in buffer - transfer to the airport)."""
    transport = index_by_id(world["transport"])
    rules = world["rules"]
    transfer = rules["destinations"][proposal["destination"]]["transfer_min"]
    ready_from, must_leave_by = {}, {}
    for booking in proposal.get("transport", []):
        item = transport.get(booking.get("transport_id"))
        if item is None:
            continue  # already reported by check_transport
        for traveler_id in booking.get("traveler_ids", []):
            if item["direction"] == "outbound":
                ready_from[traveler_id] = to_minutes(item["arrive"]) + transfer
            else:
                buffer_key = "flight_checkin_buffer_min" if item["mode"] == "flight" else "bus_buffer_min"
                must_leave_by[traveler_id] = to_minutes(item["depart"]) - rules["timing"][buffer_key] - transfer
    return ready_from, must_leave_by


def format_minutes(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def check_activity_item(item: dict, activity: dict, day: date) -> list[Violation]:
    """Rules about the activity itself: open that day, within opening hours, on its departure, long enough."""
    weekday = weekday_code(day)
    activity_id = activity["id"]
    if weekday not in activity["days"]:
        return [Violation(ViolationType.ACTIVITY, f"{activity_id} is closed on {weekday} ({day})", item_id=activity_id)]

    violations = []
    opens, closes = opening_hours(activity, weekday)
    start, end = to_minutes(item["start"]), to_minutes(item["end"])
    if start < to_minutes(opens) or end > to_minutes(closes):
        violations.append(Violation(ViolationType.ACTIVITY, f"{activity_id} is open {opens}-{closes} on {weekday}, planned {item['start']}-{item['end']}", item_id=activity_id))
    departure = fixed_departure(activity)
    if departure and start != to_minutes(departure):
        violations.append(Violation(ViolationType.ACTIVITY, f"{activity_id} leaves once a day, at {departure}, planned {item['start']}", item_id=activity_id))
    if end - start < activity["duration_min"]:
        violations.append(Violation(ViolationType.ACTIVITY, f"{activity_id} needs at least {activity['duration_min']} minutes", item_id=activity_id))
    return violations


def check_traveler_in_activity(traveler: dict, activity: dict, item: dict, day: date,
                               trip: tuple[date, date], window: tuple[dict, dict]) -> list[Violation]:
    """Rules about this traveler in this activity: stairs, diet, enough time on arrival/departure day."""
    traveler_id, activity_id = traveler["id"], activity["id"]
    start, end = to_minutes(item["start"]), to_minutes(item["end"])
    first_day, last_day = trip
    ready_from, must_leave_by = window
    violations = []

    if traveler["max_steps"] is not None and activity["steps"] > traveler["max_steps"]:
        violations.append(Violation(ViolationType.STEPS, f"{activity_id} has {activity['steps']} steps, max is {traveler['max_steps']}", traveler_id, activity_id))
    if traveler["dietary"] == "vegetarian" and activity["category"] == "food" and not activity["vegetarian_ok"]:
        violations.append(Violation(ViolationType.DIETARY, f"{activity_id} has no vegetarian option", traveler_id, activity_id))
    if day == first_day and traveler_id in ready_from and start < ready_from[traveler_id]:
        violations.append(Violation(ViolationType.TIMING, f"Arrives only at {format_minutes(ready_from[traveler_id])}, but {activity_id} starts at {item['start']}", traveler_id, activity_id))
    if day == last_day and traveler_id in must_leave_by and end > must_leave_by[traveler_id]:
        violations.append(Violation(ViolationType.TIMING, f"Must leave by {format_minutes(must_leave_by[traveler_id])}, but {activity_id} ends at {item['end']}", traveler_id, activity_id))
    return violations


def check_days(scenario: dict, world: dict, proposal: dict, traveler_ids: list[str]) -> list[Violation]:
    """Check every activity in the daily plan, for every traveler in it."""
    activities = index_by_id(world["activities"])
    travelers = {t["id"]: t for t in scenario["travelers"]}
    trip = (parse_date(scenario["trip"]["start_date"]), parse_date(scenario["trip"]["end_date"]))
    window = free_time_window(world, proposal)
    busy = defaultdict(list)  # (traveler_id, day) -> [(start, end, activity_id)]
    violations = []

    for plan_day in proposal.get("days", []):
        day = parse_date(plan_day["date"])
        if not trip[0] <= day <= trip[1]:
            violations.append(Violation(ViolationType.ACTIVITY, f"{day} is outside the trip dates"))
        for item in plan_day.get("items", []):
            activity_id = item.get("activity_id")
            activity = activities.get(activity_id)
            if activity is None:
                violations.append(Violation(ViolationType.UNKNOWN_ID, f"Activity {activity_id} is not in the data pack", item_id=activity_id))
                continue
            if activity["city"] != proposal["destination"]:
                violations.append(Violation(ViolationType.WRONG_CITY, f"{activity_id} is in {activity['city']}", item_id=activity_id))
                continue
            violations += check_activity_item(item, activity, day)
            if weekday_code(day) not in activity["days"]:
                continue  # closed that day: no point checking the people in it

            start, end = to_minutes(item["start"]), to_minutes(item["end"])
            for traveler_id in item.get("traveler_ids", []):
                if traveler_id not in traveler_ids:
                    violations.append(Violation(ViolationType.ACTIVITY, f"{traveler_id} is not on this trip", traveler_id, activity_id))
                    continue
                violations += check_traveler_in_activity(travelers[traveler_id], activity, item, day, trip, window)
                for other_start, other_end, other_id in busy[(traveler_id, day)]:
                    if start < other_end and other_start < end:
                        violations.append(Violation(ViolationType.OVERLAP, f"In {other_id} and {activity_id} at the same time on {day}", traveler_id, activity_id))
                busy[(traveler_id, day)].append((start, end, activity_id))
    return violations


def check_documents(world: dict, proposal: dict, traveler_ids: list[str]) -> list[Violation]:
    """Every traveler has every entry document the destination requires (e.g. UK ETA for London)."""
    known_documents = world["rules"]["documents"]
    required = world["rules"]["destinations"][proposal["destination"]]["documents"]
    holders = defaultdict(set)
    violations = []
    for document in proposal.get("documents", []):
        doc_id = document.get("doc_id")
        if doc_id not in known_documents:
            violations.append(Violation(ViolationType.UNKNOWN_ID, f"Document {doc_id} is not in the data pack", item_id=doc_id))
            continue
        holders[doc_id].update(document.get("traveler_ids", []))
    for doc_id in required:
        for traveler_id in traveler_ids:
            if traveler_id not in holders[doc_id]:
                violations.append(Violation(ViolationType.DOCUMENTS, f"Missing {doc_id}", traveler_id, doc_id))
    return violations


def check_plan(scenario: dict, world: dict, plan: dict, relaxes: set[str] | None = None) -> dict:
    """Check the full plan (skeleton + days + documents). Used after the Itinerary Agent."""
    relaxes = validate_relaxes(relaxes)
    problems = format_violations(plan, Stage.PLAN)
    if problems:
        return make_result(problems)

    violations, traveler_ids = skeleton_violations(scenario, world, plan, relaxes)
    if traveler_ids is None:
        return make_result(violations)  # unknown destination: nothing else can be checked
    violations += check_days(scenario, world, plan, traveler_ids)
    violations += check_documents(world, plan, traveler_ids)
    return make_result(violations)
