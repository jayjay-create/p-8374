"""Calendar arithmetic. A month end stays a month end."""

from calendar import monthrange
from datetime import date, timedelta

UNITS = ("days", "weeks", "months", "years")

Period = tuple[int, str]


def month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def shift(start: date, period: Period, times: int = 1) -> date:
    """`start` plus `times` periods, always counted from `start`, so nothing drifts."""
    n, unit = period
    count = n * times
    if unit == "days":
        return start + timedelta(days=count)
    if unit == "weeks":
        return start + timedelta(weeks=count)
    months = count * 12 if unit == "years" else count
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    last = month_end(year, month + 1)
    if start == month_end(start.year, start.month):
        return last
    return date(year, month + 1, min(start.day, last.day))
