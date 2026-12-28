"""Everything the page draws. The page computes no date, colour or label. Pure."""

from datetime import date
from typing import Any

from haushalt.dates import month_end, shift
from haushalt.model import CANCELLATION, KIND_LABELS, Data, Entry
from haushalt.rules import Occurrence, later_dates, open_occurrences

MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
SOON_DAYS = 14


def countdown(due: date, today: date) -> str:
    days = (due - today).days
    if days == 0:
        return "heute"
    if days == 1:
        return "morgen"
    if days == -1:
        return "seit gestern überfällig"
    return f"in {days} Tagen" if days > 0 else f"seit {-days} Tagen überfällig"


def tone(due: date, today: date) -> str:
    if due < today:
        return "overdue"
    return "soon" if (due - today).days <= SOON_DAYS else "later"


def _item(entry_id: str, entry: Entry, today: date, due: date, key: str | None) -> dict[str, Any]:
    can = (["tick"] if key else []) + ["change", "delete"]
    if entry.kind == CANCELLATION:
        can.append("cancel")
    return {
        "ref": {"entry": entry_id, "key": key},
        "title": entry.title,
        "note": entry.note,
        "kind": entry.kind,
        "kind_label": KIND_LABELS[entry.kind],
        "due": due.isoformat(),
        "due_text": f"{due:%d.%m.}",
        "date_text": f"{due:%d.%m.%Y}",
        "countdown": countdown(due, today),
        "day": due.day,
        "tone": tone(due, today),
        "label": None,
        "can": can,
    }


def _undated(entry_id: str, entry: Entry) -> dict[str, Any]:
    """An entry with nothing left open stays reachable."""
    return _item(entry_id, entry, date.max, date.max, None) | {
        "due": None,
        "due_text": "–",
        "date_text": "kein offener Termin",
        "countdown": "entschieden",
        "tone": "later",
    }


def _items(data: Data, today: date, until: date) -> tuple[list[dict[str, Any]], list[str]]:
    dated: list[dict[str, Any]] = []
    undated: list[str] = []
    for entry_id, entry in data.entries.items():
        if entry.kind == CANCELLATION and getattr(entry, "ended", None):
            continue
        open_now: list[Occurrence] = open_occurrences(entry, today)
        if not open_now:
            undated.append(entry_id)
        for occurrence in open_now:
            item = _item(entry_id, entry, today, occurrence.due, occurrence.key)
            if occurrence.missed:
                item["label"] = "Frist verpasst"
            dated.append(item)
        for due in later_dates(entry, today, until):
            dated.append(_item(entry_id, entry, today, due, None))
    dated.sort(key=lambda i: (i["due"], i["title"]))
    return dated, undated


def wall(data: Data, today: date) -> dict[str, Any]:
    first = today.replace(day=1)
    starts = [shift(first, (k, "months")) for k in range(12)]
    until = month_end(starts[-1].year, starts[-1].month)
    dated, undated = _items(data, today, until)
    months = []
    for index, start in enumerate(starts):
        key = f"{start:%Y-%m}"
        items = [i for i in dated if i["due"][:7] == key]
        if index == 0:
            # Older overdue dates sit in the first row, on its first day, with their date.
            older = [i | {"day": 1, "older": True} for i in dated if i["due"][:7] < key]
            items = older + items
        months.append(
            {
                "month": key,
                "label": f"{MONTHS[start.month - 1]} {start.year}",
                "days": month_end(start.year, start.month).day,
                "today": today.day if index == 0 else None,
                "items": items,
                "count": len(items),
            }
        )
    beyond = [i for i in dated if i["due"] > until.isoformat()]
    beyond += [_undated(entry_id, data.entries[entry_id]) for entry_id in undated]
    return {
        "today": today.isoformat(),
        "empty": not dated and not undated,
        "next": [i for i in dated if i["ref"]["key"]][:4],
        "months": months,
        "beyond": beyond,
    }
