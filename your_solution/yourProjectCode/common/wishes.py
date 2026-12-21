"""The travelers' wishes, as code can judge them. One place, used by the Itinerary Agent (self-check),
the Budget Agent (a saving that hurts a wish comes last) and the Travel Agent (unmet wishes become trade-offs)."""

from agents.constraints_agent import index_by_id

QUIET = "שקט"

# Which activities answer which wish (the wishes are written in Hebrew in the scenarios).
WISH_MATCHERS = {
    QUIET: ("quiet", lambda activity: activity["quiet"] is True),
    "טבע": ("nature", lambda activity: activity["category"] == "nature"),
    "חיי לילה": ("nightlife", lambda activity: activity["category"] == "nightlife"),
}


def unmet_wishes(scenario: dict, world: dict, plan: dict) -> set[tuple[str, str]]:
    """(traveler_id, wish) for every wish the plan does not answer. Quiet also needs a quiet hotel.
    A skeleton (no days yet) is judged by its hotels only."""
    hotels, activities = index_by_id(world["hotels"]), index_by_id(world["activities"])
    sleeps_in = {tid: stay["hotel_id"] for stay in plan.get("lodging", [])
                 for room in stay["rooms"] for tid in room["traveler_ids"]}
    joined = {}
    for day in plan.get("days", []):
        for item in day["items"]:
            activity = activities.get(item["activity_id"])
            for tid in item["traveler_ids"] if activity else []:
                joined.setdefault(tid, []).append(activity)
    unmet = set()
    for traveler in scenario["travelers"]:
        tid = traveler["id"]
        if tid not in sleeps_in:
            continue  # not on this trip
        for wish in traveler["wishes"]:
            if wish not in WISH_MATCHERS:
                continue  # a wish code cannot judge
            _, matches = WISH_MATCHERS[wish]
            answered = any(matches(a) for a in joined.get(tid, [])) if "days" in plan else wish == QUIET
            if wish == QUIET:
                answered = answered and hotels[sleeps_in[tid]]["quiet"]
            if not answered:
                unmet.add((tid, wish))
    return unmet
