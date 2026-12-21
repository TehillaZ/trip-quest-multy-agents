"""Budget Agent: holds the money. Calculates costs in code - never estimates them.

Part 1: calculate_costs() - exact cost of a proposal, total / per category / per traveler.
        check_budget()    - veto if the group budget or a personal budget is exceeded.
Part 2: set_envelope()    - BEFORE booking: the cheapest possible trip per destination, and how
                            much may go to transport + hotel vs. activities.
Part 3: savings_options() - on a veto: concrete changes, each with its saving recalculated
                            and re-checked by the Constraints Agent.
Part 4: relaxation_prices() - when nothing fits: what each possible compromise costs.

Cost rules (rules.json "costs"):
  transport       price_pp per ticket
  lodging         room_price_per_night x nights, split equally between the room's occupants
  activities      price_pp per participant
  documents       fee_pp_ils per traveler who needs it (e.g. UK ETA)
  local_transport local_transport_pp_per_day x trip days, per traveler
Assumes the proposal is well-formed: the Constraints Agent's format check runs first.
"""

import copy
from collections import Counter
from itertools import combinations, product

from agents.constraints_agent import (RELAXABLE, Verdict, ViolationType, check_destination, check_plan,
                                       check_skeleton, index_by_id)
from agents.constraints_filters import allowed_hotels, allowed_transport
from agents.proposal_format import Stage, format_problems
from common.time_utils import parse_date
from common.wishes import unmet_wishes

AGENT_NAME = "budget"
BUDGET_RELAX = "budget"
COST_CATEGORIES = ("transport", "lodging", "activities", "documents", "local_transport")


# Money each traveler must still have for activities once transport + hotel are booked.
# A skeleton that leaves less is vetoed: legal, but it would leave the Itinerary Agent stuck.
ACTIVITY_RESERVE_PP_PER_DAY = 100


class BudgetViolation:
    GROUP = "group_budget"
    PERSONAL = "personal_budget"
    NO_ACTIVITY_ROOM = "no_room_for_activities"
    CANNOT_PRICE = "cannot_price"  # a broken proposal (e.g. the model's JSON was cut off)


PERSONAL_TYPES = {BudgetViolation.PERSONAL, BudgetViolation.NO_ACTIVITY_ROOM}


def traveling_ids(scenario: dict, proposal: dict) -> list[str]:
    return proposal.get("traveler_ids") or [t["id"] for t in scenario["travelers"]]


def trip_days(scenario: dict) -> int:
    """5-day trip: Thu..Mon = 4 nights + 1 = 5 days of local transport."""
    start = parse_date(scenario["trip"]["start_date"])
    end = parse_date(scenario["trip"]["end_date"])
    return (end - start).days + 1


def activity_reserve_pp(scenario: dict) -> int:
    return ACTIVITY_RESERVE_PP_PER_DAY * trip_days(scenario)


def is_skeleton(proposal: dict) -> bool:
    """A Logistics proposal: transport + lodging, no days planned yet."""
    return "days" not in proposal


def documents_not_yet_listed(world: dict, proposal: dict, traveler_ids: list[str]) -> dict:
    """Entry documents the destination requires but the proposal doesn't list yet (a skeleton
    never lists them). Counted for the budget check, so a skeleton can't hide the UK ETA."""
    listed = {d["doc_id"] for d in proposal.get("documents", [])}
    destination = world["rules"]["destinations"].get(proposal["destination"], {})
    fee = sum(world["rules"]["documents"][doc]["fee_pp_ils"]
              for doc in destination.get("documents", []) if doc not in listed)
    return {tid: fee for tid in traveler_ids}


class CostSheet:
    """Accumulates costs by category and by traveler, so both views always add up to the same total."""

    def __init__(self, traveler_ids: list[str]):
        self.by_category = {category: 0.0 for category in COST_CATEGORIES}
        self.per_traveler = {traveler_id: 0.0 for traveler_id in traveler_ids}

    def charge(self, category: str, traveler_id: str, amount: float) -> None:
        if traveler_id not in self.per_traveler:
            return  # not on this trip: the Constraints Agent reports it
        self.by_category[category] += amount
        self.per_traveler[traveler_id] += amount

    def to_dict(self) -> dict:
        return {
            "total": round(sum(self.by_category.values())),
            "by_category": {k: round(v) for k, v in self.by_category.items()},
            "per_traveler": {k: round(v) for k, v in self.per_traveler.items()},
        }


def calculate_costs(scenario: dict, world: dict, proposal: dict) -> dict:
    """Cost of a skeleton or a full plan, rounded to whole shekels for reports."""
    return build_cost_sheet(scenario, world, proposal).to_dict()


def build_cost_sheet(scenario: dict, world: dict, proposal: dict) -> CostSheet:
    """Exact (unrounded) costs. Unknown ids cost 0 (the Constraints Agent vetoes them)."""
    transport = index_by_id(world["transport"])
    hotels = index_by_id(world["hotels"])
    activities = index_by_id(world["activities"])
    documents = world["rules"]["documents"]
    destination = world["rules"]["destinations"][proposal["destination"]]
    sheet = CostSheet(traveling_ids(scenario, proposal))

    for booking in proposal.get("transport", []):
        item = transport.get(booking["transport_id"])
        for traveler_id in booking["traveler_ids"] if item else []:
            sheet.charge("transport", traveler_id, item["price_pp"])

    for stay in proposal.get("lodging", []):
        hotel = hotels.get(stay["hotel_id"])
        if hotel is None:
            continue
        nights = (parse_date(stay["check_out"]) - parse_date(stay["check_in"])).days
        for room in stay.get("rooms", []):
            room_price = hotel["room_price_per_night"].get(room["room_type"], 0) * nights
            occupants = room["traveler_ids"]
            for traveler_id in occupants:
                sheet.charge("lodging", traveler_id, room_price / len(occupants))

    for day in proposal.get("days", []):
        for item in day.get("items", []):
            activity = activities.get(item["activity_id"])
            for traveler_id in item["traveler_ids"] if activity else []:
                sheet.charge("activities", traveler_id, activity["price_pp"])

    for document in proposal.get("documents", []):
        info = documents.get(document["doc_id"])
        for traveler_id in document["traveler_ids"] if info else []:
            sheet.charge("documents", traveler_id, info["fee_pp_ils"])

    local_per_traveler = destination["local_transport_pp_per_day"] * trip_days(scenario)
    for traveler_id in list(sheet.per_traveler):
        sheet.charge("local_transport", traveler_id, local_per_traveler)
    return sheet


def check_budget(scenario: dict, world: dict, proposal: dict, relaxes: set[str] | None = None) -> dict:
    """Veto if the group total or any personal share is over budget (unless Noa relaxed 'budget')."""
    relaxes = set(relaxes or ())
    unknown = relaxes - RELAXABLE
    if unknown:
        raise ValueError(f"These constraints cannot be relaxed: {sorted(unknown)}")

    broken = format_problems(proposal, Stage.SKELETON if is_skeleton(proposal) else Stage.PLAN)
    if broken:  # a price is never guessed: a proposal that cannot be read cannot be approved
        return {"agent": AGENT_NAME, "verdict": Verdict.VETO, "savings_options": [], "savings_rejected": [],
                "costs": None, "budget_left": None, "skeleton_limits_pp": None,
                "violations": [{"type": BudgetViolation.CANNOT_PRICE, "traveler_id": None, "over_by": 0,
                                "detail": f"Cannot price a broken proposal: {broken[0]}"}]}

    sheet = build_cost_sheet(scenario, world, proposal)
    costs = sheet.to_dict()
    exact_total = sum(sheet.by_category.values())  # compare unrounded: 3200.4 is over 3200
    group_budget = scenario["group_budget_ils"]
    violations = []

    skeleton = is_skeleton(proposal)
    if skeleton:  # judge what the trip WILL cost: documents still to add, and money kept for activities
        missing_docs = documents_not_yet_listed(world, proposal, list(sheet.per_traveler))
        reserve = activity_reserve_pp(scenario)
        projected = {tid: share + missing_docs[tid] for tid, share in sheet.per_traveler.items()}
        projected_total = sum(projected.values())
        costs["projected_with_documents"] = {"total": round(projected_total),
                                             "per_traveler": {k: round(v) for k, v in projected.items()}}
        costs["activity_reserve_pp"] = reserve
        if projected_total + reserve * len(projected) > group_budget >= projected_total:
            violations.append({
                "type": BudgetViolation.NO_ACTIVITY_ROOM, "traveler_id": None,
                "over_by": round(projected_total + reserve * len(projected) - group_budget),
                "detail": f"After transport, hotel and documents ({round(projected_total)} ILS) the group has "
                          f"{round(group_budget - projected_total)} ILS left, less than {reserve} ILS per traveler for activities",
            })
        exact_total = projected_total
    else:
        projected = sheet.per_traveler

    if exact_total > group_budget:
        violations.append({
            "type": BudgetViolation.GROUP, "traveler_id": None,
            "over_by": round(exact_total - group_budget),
            "detail": f"Total {costs['total']} ILS is over the group budget of {group_budget} ILS",
        })
    for traveler in scenario["travelers"]:
        cap, share = traveler["personal_budget_ils"], projected.get(traveler["id"])
        if cap is None or share is None:
            continue
        if share > cap:
            violations.append({
                "type": BudgetViolation.PERSONAL, "traveler_id": traveler["id"],
                "over_by": round(share - cap),
                "detail": f"{traveler['id']}'s share {round(share)} ILS is over their personal budget of {cap} ILS",
            })
        elif skeleton and cap - share < reserve:
            violations.append({
                "type": BudgetViolation.NO_ACTIVITY_ROOM, "traveler_id": traveler["id"],
                "over_by": round(reserve - (cap - share)),
                "detail": f"{traveler['id']}'s transport, room and documents cost {round(share)} ILS, leaving "
                          f"{round(cap - share)} of their {cap} ILS cap; at least {reserve} ILS must stay for activities",
            })

    rejected = []  # savings ideas the Constraints Agent refused, kept for the trace
    if BUDGET_RELAX in relaxes:
        violations = []  # Noa approved going over budget in this alternative; costs are still reported
    return {
        "agent": AGENT_NAME,
        "verdict": Verdict.VETO if violations else Verdict.APPROVE,
        "violations": violations,
        "savings_options": savings_options(scenario, world, proposal, violations, relaxes, rejected),
        "savings_rejected": rejected,
        "costs": costs,
        "budget_left": round(group_budget - exact_total),
        "skeleton_limits_pp": personal_skeleton_limits(scenario, world, proposal["destination"]) if skeleton else None,
    }


# --- Part 2: the budget envelope, set before anything is booked ------------------

# Money left after the cheapest possible trip is split: this share may go to better
# transport/hotels, the rest is kept for activities.
SPARE_FOR_SKELETON = 0.5


def cheapest_rooms_cost(hotel: dict, people: int) -> int:
    """Cheapest rooms for N people in one hotel, per night: pairs in doubles, a leftover alone."""
    prices = hotel["room_price_per_night"]
    leftover = min(prices["single"], prices["double"]) if people % 2 else 0
    return (people // 2) * prices["double"] + leftover


def cheapest_lodging(scenario: dict, world: dict, destination: str, traveler_ids: list[str]) -> int | None:
    """Cheapest legal way to give everyone a bed every night (the group may split between hotels).
    Tries every traveler -> hotel assignment: at most 3 hotels ^ 5 travelers = 243 options.
    Returns None if some traveler can't stay anywhere (stairs)."""
    hotels = allowed_hotels(scenario, world, destination)
    nights = trip_days(scenario) - 1
    best = None
    for assignment in product(hotels, repeat=len(traveler_ids)):
        if any(tid in hotel["not_allowed_for"] for tid, hotel in zip(traveler_ids, assignment)):
            continue
        people_per_hotel = Counter(hotel["id"] for hotel in assignment)
        by_id = {hotel["id"]: hotel for hotel in hotels}
        per_night = sum(cheapest_rooms_cost(by_id[hid], n) for hid, n in people_per_hotel.items())
        best = per_night if best is None else min(best, per_night)
    return None if best is None else best * nights


def cheapest_bed_share(scenario: dict, world: dict, destination: str, traveler_id: str) -> float | None:
    """The least one traveler can pay for lodging: half a double, or a single if that is cheaper."""
    nights = trip_days(scenario) - 1
    shares = [
        min(h["room_price_per_night"]["double"] / 2, h["room_price_per_night"]["single"])
        for h in allowed_hotels(scenario, world, destination)
        if traveler_id not in h["not_allowed_for"]
    ]
    return min(shares) * nights if shares else None


def destination_floor(scenario: dict, world: dict, destination: str) -> dict:
    """The cheapest legal trip to one destination: transport + hotel + documents + local transport."""
    rules = world["rules"]
    info = rules["destinations"][destination]
    traveler_ids = [t["id"] for t in scenario["travelers"]]
    transport = allowed_transport(scenario, world, destination)
    reasons = []

    if not transport["outbound"] or not transport["return"]:
        reasons.append("No transport runs on the departure or return day (e.g. Shabbat)")
    lodging = cheapest_lodging(scenario, world, destination, traveler_ids)
    if lodging is None:
        reasons.append("Some traveler cannot stay in any hotel there (stairs)")
    if reasons:
        return {"destination": destination, "possible": False, "reasons": reasons}

    ticket_pp = min(t["price_pp"] for t in transport["outbound"]) + min(t["price_pp"] for t in transport["return"])
    documents_pp = sum(rules["documents"][doc]["fee_pp_ils"] for doc in info["documents"])
    local_pp = info["local_transport_pp_per_day"] * trip_days(scenario)
    people = len(traveler_ids)
    by_category = {
        "transport": ticket_pp * people,
        "lodging": lodging,
        "activities": 0,
        "documents": documents_pp * people,
        "local_transport": local_pp * people,
    }
    personal_floor = {
        tid: round(ticket_pp + cheapest_bed_share(scenario, world, destination, tid) + documents_pp + local_pp)
        for tid in traveler_ids
    }
    return {"destination": destination, "possible": True, "floor_total": sum(by_category.values()),
            "floor_by_category": by_category, "personal_floor": personal_floor}


def personal_skeleton_limits(scenario: dict, world: dict, destination: str) -> dict:
    """For each capped traveler: the most their tickets + share of a room may cost, after the
    fixed costs (local transport, entry documents) and the activity reserve."""
    info = world["rules"]["destinations"][destination]
    local = info["local_transport_pp_per_day"] * trip_days(scenario)
    documents = sum(world["rules"]["documents"][doc]["fee_pp_ils"] for doc in info["documents"])
    reserve = activity_reserve_pp(scenario)
    return {
        t["id"]: {"cap": t["personal_budget_ils"], "local_transport": local, "documents": documents,
                  "activity_reserve": reserve,
                  "max_for_tickets_and_room": t["personal_budget_ils"] - local - documents - reserve}
        for t in scenario["travelers"] if t["personal_budget_ils"] is not None
    }


def set_envelope(scenario: dict, world: dict, eligible_destinations: list[str]) -> dict:
    """Step 2 of the flow. For each destination the Constraints Agent allowed: is it affordable at all,
    and how much may Logistics spend on transport + hotel so that money is left for activities."""
    group_budget = scenario["group_budget_ils"]
    caps = {t["id"]: t["personal_budget_ils"] for t in scenario["travelers"] if t["personal_budget_ils"] is not None}
    destinations = {}

    for destination in eligible_destinations:
        floor = destination_floor(scenario, world, destination)
        if not floor["possible"]:
            destinations[destination] = {**floor, "affordable": False}
            continue
        problems = []
        if floor["floor_total"] > group_budget:
            problems.append(f"Even the cheapest trip costs {floor['floor_total']} ILS, over the group budget of {group_budget} ILS")
        reserve = activity_reserve_pp(scenario)
        for tid, cap in caps.items():
            if floor["personal_floor"][tid] > cap:
                problems.append(f"Even the cheapest share for {tid} is {floor['personal_floor'][tid]} ILS, over their cap of {cap} ILS")
            elif floor["personal_floor"][tid] + reserve > cap:
                problems.append(f"Even the cheapest share for {tid} ({floor['personal_floor'][tid]} ILS) leaves less than "
                                f"{reserve} ILS of their {cap} ILS cap for activities")
        spare = group_budget - floor["floor_total"]
        transport_and_lodging = floor["floor_by_category"]["transport"] + floor["floor_by_category"]["lodging"]
        destinations[destination] = {
            **floor,
            "affordable": not problems,
            "reasons": problems,
            "spare": spare,
            # Logistics spends on transport + lodging only: documents and local transport are fixed costs
            "skeleton_max": round(transport_and_lodging + spare * SPARE_FOR_SKELETON) if not problems else None,
            "skeleton_limits_pp": personal_skeleton_limits(scenario, world, destination),
        }

    affordable = sorted((d for d in destinations if destinations[d]["affordable"]),
                        key=lambda d: destinations[d]["floor_total"])
    return {"agent": AGENT_NAME, "group_budget": group_budget, "personal_caps": caps,
            "affordable_destinations": affordable, "destinations": destinations}


# --- Part 3: savings options - when it doesn't fit, say exactly where to save ------
# Each option is one concrete change. Its saving is not guessed: the change is applied to a
# copy of the proposal and the costs are recalculated. Options never break a hard rule
# (only transport that runs that day, only hotels the occupants may stay in).

MAX_SAVINGS_OPTIONS = 5


class SavingAction:
    CHEAPER_TRANSPORT = "cheaper_transport"
    CHEAPER_HOTEL = "cheaper_hotel"
    SHARE_ROOM = "share_room"
    SKIP_ACTIVITY = "skip_activity"


def transport_changes(scenario: dict, world: dict, proposal: dict):
    """Swap a ticket for the cheapest one in the same direction that runs that day."""
    options = allowed_transport(scenario, world, proposal["destination"])
    prices = {t["id"]: t["price_pp"] for t in world["transport"]}
    for index, booking in enumerate(proposal.get("transport", [])):
        current = prices.get(booking["transport_id"])
        for direction in ("outbound", "return"):
            for item in options[direction]:
                same_direction = any(o["id"] == booking["transport_id"] for o in options[direction])
                if same_direction and current is not None and item["price_pp"] < current:
                    changed = copy.deepcopy(proposal)
                    changed["transport"][index]["transport_id"] = item["id"]
                    yield SavingAction.CHEAPER_TRANSPORT, f"Switch {booking['transport_id']} to {item['id']} ({item['mode']}, {item['depart']})", changed


def hotel_changes(scenario: dict, world: dict, proposal: dict):
    """Move one room to a cheaper hotel that all its occupants may stay in."""
    hotels = allowed_hotels(scenario, world, proposal["destination"])
    for s_index, stay in enumerate(proposal.get("lodging", [])):
        current = next((h for h in hotels if h["id"] == stay["hotel_id"]), None)
        for r_index, room in enumerate(stay.get("rooms", [])):
            for hotel in hotels:
                if current is None or hotel["id"] == current["id"]:
                    continue
                if any(tid in hotel["not_allowed_for"] for tid in room["traveler_ids"]):
                    continue
                if hotel["room_price_per_night"][room["room_type"]] >= current["room_price_per_night"][room["room_type"]]:
                    continue
                changed = copy.deepcopy(proposal)
                moved = changed["lodging"][s_index]["rooms"].pop(r_index)
                changed["lodging"].append({**{k: stay[k] for k in ("check_in", "check_out")}, "hotel_id": hotel["id"], "rooms": [moved]})
                changed["lodging"] = [st for st in changed["lodging"] if st["rooms"]]  # no empty stays
                who = ", ".join(room["traveler_ids"])
                yield SavingAction.CHEAPER_HOTEL, f"Move {who} from {current['id']} to {hotel['id']} (quiet={hotel['quiet']})", changed


def room_sharing_changes(scenario: dict, world: dict, proposal: dict):
    """Two people in single rooms of the same hotel share one double instead."""
    for s_index, stay in enumerate(proposal.get("lodging", [])):
        singles = [i for i, r in enumerate(stay.get("rooms", [])) if r["room_type"] == "single" and len(r["traveler_ids"]) == 1]
        for a, b in combinations(singles, 2):
            changed = copy.deepcopy(proposal)
            rooms = changed["lodging"][s_index]["rooms"]
            pair = rooms[a]["traveler_ids"] + rooms[b]["traveler_ids"]
            rooms[a] = {"room_type": "double", "traveler_ids": pair}
            rooms.pop(b)
            yield SavingAction.SHARE_ROOM, f"{pair[0]} and {pair[1]} share a double in {stay['hotel_id']} instead of two singles", changed


def activity_changes(scenario: dict, world: dict, proposal: dict, focus_traveler: str | None):
    """Skip a paid activity: for everyone, or only for the traveler who is over their cap."""
    for d_index, day in enumerate(proposal.get("days", [])):
        for i_index, item in enumerate(day.get("items", [])):
            changed = copy.deepcopy(proposal)
            items = changed["days"][d_index]["items"]
            if focus_traveler and focus_traveler in item["traveler_ids"] and len(item["traveler_ids"]) > 1:
                items[i_index]["traveler_ids"].remove(focus_traveler)
                yield SavingAction.SKIP_ACTIVITY, f"{focus_traveler} skips {item['activity_id']} on {day['date']}", changed
            else:
                items.pop(i_index)
                yield SavingAction.SKIP_ACTIVITY, f"Drop {item['activity_id']} on {day['date']}", changed


def constraint_problems(scenario: dict, world: dict, proposal: dict, relaxes: set[str]) -> set[tuple]:
    """Ask the Constraints Agent (skeleton or full plan) and return its violations as comparable keys."""
    check = check_plan if "days" in proposal else check_skeleton
    result = check(scenario, world, proposal, relaxes - {BUDGET_RELAX})
    return {(v["type"], v.get("traveler_id"), v.get("item_id"), v["detail"]) for v in result["violations"]}


def focus_traveler(violations: list[dict]) -> str | None:
    """The capped traveler a personal violation is about (savings then focus on them)."""
    over_cap = next((v for v in violations if v["type"] in PERSONAL_TYPES and v.get("traveler_id")), None)
    return over_cap["traveler_id"] if over_cap else None


def saving_candidates(scenario: dict, world: dict, proposal: dict, focus: str | None) -> list[tuple]:
    """Every single change that might save money: (action, detail, changed proposal)."""
    return [
        *transport_changes(scenario, world, proposal),
        *hotel_changes(scenario, world, proposal),
        *room_sharing_changes(scenario, world, proposal),
        *activity_changes(scenario, world, proposal, focus),
    ]


def apply_saving(scenario: dict, world: dict, proposal: dict, violations: list[dict], option: dict) -> dict | None:
    """The proposal with one of the savings options applied (matched by its detail).
    The Travel Agent uses it when a proposer could not fit the budget in 3 rounds."""
    for _, detail, changed in saving_candidates(scenario, world, proposal, focus_traveler(violations)):
        if detail == option["detail"]:
            return changed
    return None


def savings_options(scenario: dict, world: dict, proposal: dict, violations: list[dict],
                    relaxes: set[str] | None = None, rejected: list | None = None) -> list[dict]:
    """Concrete, calculated ways to fix the budget violations, biggest relevant saving first.
    Every option is re-checked by the Constraints Agent: an option that adds a new violation
    (e.g. a cheaper bus that arrives after the first activity) is dropped and listed in `rejected`."""
    if not violations:
        return []
    relaxes = set(relaxes or ())
    rejected = rejected if rejected is not None else []
    problems_before = constraint_problems(scenario, world, proposal, relaxes)
    wishes_before = unmet_wishes(scenario, world, proposal)
    before = build_cost_sheet(scenario, world, proposal)
    over_cap = next((v for v in violations if v["type"] in PERSONAL_TYPES and v.get("traveler_id")), None)
    focus = focus_traveler(violations)
    group = next((v for v in violations if v.get("traveler_id") is None), None)

    options = []
    for action, detail, changed in saving_candidates(scenario, world, proposal, focus):
        after = build_cost_sheet(scenario, world, changed)
        saves_total = round(sum(before.by_category.values()) - sum(after.by_category.values()))
        saves_for_focus = round(before.per_traveler[focus] - after.per_traveler[focus]) if focus else 0
        relevant = saves_for_focus if focus else saves_total
        if relevant <= 0:
            continue
        new_problems = constraint_problems(scenario, world, changed, relaxes) - problems_before
        if new_problems:
            rejected.append({"detail": detail, "saves_total": saves_total,
                             "constraints_veto": sorted({p[3] for p in new_problems})})
            continue
        needed = over_cap["over_by"] if over_cap else group["over_by"]
        hurts = sorted(f"{tid}: {wish}" for tid, wish in unmet_wishes(scenario, world, changed) - wishes_before)
        options.append({
            "action": action,
            "detail": detail,
            "saves_total": saves_total,
            "saves_for": {focus: saves_for_focus} if focus else {},
            "enough_alone": relevant >= needed,
            "hurts_wishes": hurts,
        })
    # Priority constraints > budget > wishes: a saving that costs someone a wish comes after those that don't.
    options.sort(key=lambda o: (bool(o["hurts_wishes"]), not o["enough_alone"],
                                -(o["saves_for"].get(focus, 0) if focus else o["saves_total"])))
    return pick_varied(options)


def pick_varied(options: list[dict]) -> list[dict]:
    """Best option of each kind first (hotel, room, transport, activity), then fill up to the limit,
    so the human sees different ways to save, not five variations of the same idea."""
    first_of_each = []
    for option in options:
        if option["action"] not in {o["action"] for o in first_of_each}:
            first_of_each.append(option)
    rest = [o for o in options if o not in first_of_each]
    chosen = first_of_each + rest
    order = {id(o): i for i, o in enumerate(options)}
    return sorted(chosen[:MAX_SAVINGS_OPTIONS], key=lambda o: order[id(o)])


# --- Part 4: the price of each compromise - feeds the "infeasible" alternatives -----
# For every destination: which relaxes would make it legal, and is it then affordable?
# If not, "budget" is added to the relaxes with the exact amount over.

def required_relaxes(scenario: dict, world: dict, destination: str) -> tuple[set[str], set[str]] | None:
    """(rule relaxes needed, travelers blocked by their passport). None if no relax can make it legal."""
    violations = check_destination(scenario, world, destination)
    types = {v.type for v in violations}
    if not types <= RELAXABLE:
        return None  # e.g. not in destinations_allowed: Noa can't relax that
    blocked = {v.traveler_id for v in violations if v.type == ViolationType.PASSPORT}
    return types, blocked


def price_option(scenario: dict, world: dict, destination: str, relaxes: set[str], traveler_ids: list[str]) -> dict:
    """Cheapest trip to one destination under these relaxes, for these travelers."""
    group = {**scenario, "travelers": [t for t in scenario["travelers"] if t["id"] in traveler_ids]}
    floor = destination_floor(group, world, destination)
    option = {"destination": destination, "relaxes": sorted(relaxes), "traveler_ids": traveler_ids}
    if not floor["possible"]:
        return {**option, "possible": False, "reasons": floor["reasons"]}

    over_group = floor["floor_total"] - scenario["group_budget_ils"]
    over_personal = {
        t["id"]: floor["personal_floor"][t["id"]] - t["personal_budget_ils"]
        for t in group["travelers"]
        if t["personal_budget_ils"] is not None and floor["personal_floor"][t["id"]] > t["personal_budget_ils"]
    }
    if over_group > 0 or over_personal:
        option["relaxes"] = sorted(relaxes | {BUDGET_RELAX})
    return {**option, "possible": True, "floor_total": floor["floor_total"],
            "over_group_budget_by": max(over_group, 0), "over_personal_by": over_personal}


def relaxation_prices(scenario: dict, world: dict) -> dict:
    """All the ways to get a trip, each with what must be given up and what it costs.
    Fewest compromises first, then cheapest. Used by the Travel Agent to build alternatives."""
    everyone = [t["id"] for t in scenario["travelers"]]
    options = []
    for destination in world["rules"]["destinations"]:
        needed = required_relaxes(scenario, world, destination)
        if needed is None:
            continue
        types, blocked = needed
        options.append(price_option(scenario, world, destination, types, everyone))
        if blocked:  # instead of relaxing the passport rule: the blocked travelers stay home
            others = [tid for tid in everyone if tid not in blocked]
            leave_behind = (types - {ViolationType.PASSPORT}) | {ViolationType.EVERYONE_TRAVELS}
            options.append(price_option(scenario, world, destination, leave_behind, others))

    possible = [o for o in options if o["possible"]]
    possible.sort(key=lambda o: (len(o["relaxes"]), o["floor_total"]))
    return {"agent": AGENT_NAME, "options": possible,
            "impossible": [o for o in options if not o["possible"]]}


