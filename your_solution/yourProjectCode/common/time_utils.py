"""Small date/time helpers shared by all agents."""

import calendar
from datetime import date

# Python's weekday(): Monday=0 ... Sunday=6. The data pack uses "mon".."sun".
WEEKDAY_CODES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def parse_date(text: str) -> date:
    """'2027-03-11' -> date(2027, 3, 11)"""
    return date.fromisoformat(text)


def weekday_code(day: date) -> str:
    """date(2027, 3, 13) -> 'sat'"""
    return WEEKDAY_CODES[day.weekday()]


def to_minutes(hhmm: str) -> int:
    """'08:30' -> 510, so times can be compared and subtracted."""
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def add_months(day: date, months: int) -> date:
    """date(2027, 3, 15) + 3 months -> date(2027, 6, 15). Clamps to month end (Nov 30, not 31)."""
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))
