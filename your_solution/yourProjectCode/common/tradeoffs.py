"""The trade-offs Noa reads, written by code from the FINAL plan.

The models write trade-offs too, but some were not true: "Ran was taken out of the jeep tour" when he
was in it, or "the noisy hotel is needed for Dana" when the quiet one also suits her. So a trade-off is
treated like prices and opening hours: a fact that code reads from the plan, in Hebrew.
"""

from agents.constraints_agent import index_by_id
from common.wishes import QUIET, WISH_MATCHERS

NIGHTLIFE = "חיי לילה"
NEAR_BARS = "ברים"  # hotels say "near the bars" only in their free-text notes


def too_many_steps(traveler: dict, place: dict) -> bool:
    return traveler["max_steps"] is not None and place["steps"] > traveler["max_steps"]


def tradeoff(traveler_id: str | None, issue: str, decision: str, reason: str) -> dict:
    entry = {"issue": issue, "decision": decision, "reason": reason}
    return {"traveler_id": traveler_id, **entry} if traveler_id else entry


def why_not_hotel(wanted: dict, chosen: dict, group: list[dict]) -> str:
    """The real reason the wished-for hotel was not taken: stairs, price, noise, or simply a choice."""
    blocked = [t for t in group if too_many_steps(t, wanted)]
    if blocked:
        return (f"ב-{wanted['id']} יש {wanted['steps']} מדרגות, והמקסימום של {blocked[0]['name']} הוא "
                f"{blocked[0]['max_steps']}. הקבוצה לא התפצלה בין מלונות")
    price, chosen_price = wanted["room_price_per_night"]["double"], chosen["room_price_per_night"]["double"]
    if price > chosen_price:
        return f"{wanted['id']} יקר יותר: {price} ₪ ללילה בחדר זוגי, לעומת {chosen_price} ₪"
    if chosen["quiet"] and not wanted["quiet"]:
        return f"{chosen['id']} הוא המלון השקט, ו-{wanted['id']} רועש. הקבוצה לא התפצלה בין מלונות"
    return f"סוכן הלוגיסטיקה בחר ב-{chosen['id']}"


def hotel_tradeoffs(travelers: list[dict], world: dict, plan: dict) -> list[dict]:
    """A quiet wish in a hotel that is not quiet; a nightlife wish in a hotel far from the bars."""
    hotels = index_by_id(world["hotels"])
    sleeps_in = {tid: hotels[stay["hotel_id"]] for stay in plan["lodging"]
                 for room in stay["rooms"] for tid in room["traveler_ids"]}
    in_city = [h for h in world["hotels"] if h["city"] == plan["destination"]]
    kinds = {QUIET: ("מלון שקט", lambda h: h["quiet"]), NIGHTLIFE: ("מלון קרוב לברים", lambda h: NEAR_BARS in h["notes"])}
    found = []
    for traveler in travelers:
        chosen = sleeps_in.get(traveler["id"])
        for wish, (label, fits) in kinds.items():
            if chosen is None or wish not in traveler["wishes"] or fits(chosen):
                continue
            wanted = min((h for h in in_city if fits(h)), key=lambda h: h["steps"], default=None)
            reason = why_not_hotel(wanted, chosen, travelers) if wanted else "אין מלון כזה ביעד הזה"
            found.append(tradeoff(traveler["id"], f"אין {label}", f"לינה ב-{chosen['id']}", reason))
    return found


def why_not_activity(traveler: dict, activity: dict, spent: dict) -> str | None:
    """Stairs, diet or money. None = nothing stopped them, the group just split, and that is no compromise."""
    if too_many_steps(traveler, activity):
        return f"יש שם {activity['steps']} מדרגות, והמקסימום הוא {traveler['max_steps']}"
    if traveler["dietary"] == "vegetarian" and activity["category"] == "food" and not activity["vegetarian_ok"]:
        return "אין שם אפשרות צמחונית"
    cap = traveler["personal_budget_ils"]
    if cap is not None and spent.get(traveler["id"], 0) + activity["price_pp"] > cap:
        return f"המחיר ({activity['price_pp']} ₪) חורג מהתקציב האישי"
    return None


def activity_tradeoffs(travelers: list[dict], world: dict, plan: dict, spent: dict) -> list[dict]:
    """A wish with no matching activity, and every activity of the group that someone cannot join."""
    activities = index_by_id(world["activities"])
    joined = {t["id"]: set() for t in travelers}
    for day in plan["days"]:
        for item in day["items"]:
            for tid in item["traveler_ids"]:
                joined[tid].add(item["activity_id"])
    planned = sorted(set().union(*joined.values()))
    found = []
    for traveler in travelers:
        mine = joined[traveler["id"]]
        for wish in traveler["wishes"]:
            if wish in WISH_MATCHERS and not any(WISH_MATCHERS[wish][1](activities[a]) for a in mine):
                found.append(tradeoff(traveler["id"], f"הרצון \"{wish}\" לא נענה בפעילויות", "אין פעילות כזו בתוכנית",
                                      "אף פעילות כזו לא נשארה בתוכנית שעברה את הבודקים"))
        for activity_id in planned:
            activity = activities[activity_id]
            reason = why_not_activity(traveler, activity, spent) if activity_id not in mine else None
            if reason:
                found.append(tradeoff(traveler["id"], f"אין השתתפות בפעילות: {activity['name']}",
                                      "שאר המשתתפים הולכים, וזה זמן חופשי", reason))
    return found


def free_day_tradeoffs(plan: dict, budget_left: int) -> list[dict]:
    free = [day["date"] for day in plan["days"] if not day["items"]]
    if not free:
        return []
    return [tradeoff(None, f"ימים בלי פעילות מתוכננת: {', '.join(free)}", "זמן חופשי לכל הקבוצה",
                     f"בתקציב הקבוצתי נשארו {budget_left:,} ₪")]


def plan_tradeoffs(scenario: dict, world: dict, plan: dict, costs: dict) -> list[dict]:
    """Every trade-off in the final plan. `scenario` is the one it was planned with, `costs` its real prices."""
    on_trip = {tid for stay in plan["lodging"] for room in stay["rooms"] for tid in room["traveler_ids"]}
    travelers = [t for t in scenario["travelers"] if t["id"] in on_trip]
    return (hotel_tradeoffs(travelers, world, plan)
            + activity_tradeoffs(travelers, world, plan, costs["per_traveler"])
            + free_day_tradeoffs(plan, round(scenario["group_budget_ils"] - costs["total"])))
