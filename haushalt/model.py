"""The stored data, the drafts a user enters, and their checks."""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from haushalt.dates import UNITS, Period

SCHEMA = 1
MAINTENANCE, INSPECTION, CANCELLATION = "maintenance", "inspection", "cancellation"
KIND_LABELS = {MAINTENANCE: "Wartung", INSPECTION: "Prüftermin", CANCELLATION: "Kündigung"}
DEFAULT_LEAD = {MAINTENANCE: 7, INSPECTION: 28, CANCELLATION: 42}
MODES = ("after_completion", "fixed")
RECORD_STATES = ("open", "complete", "settled", "remove")

MAX_TITLE = 120
MAX_NOTE = 2000
MAX_LEAD = 730
MAX_PERIOD = {"days": 3650, "weeks": 520, "months": 240, "years": 50}
YEARS = (2000, 2200)


class Invalid(ValueError):
    """Refused input. `message` is German and is shown at `field`."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


def _text(name: str, value: object, limit: int, *, one_line: bool) -> str:
    if not isinstance(value, str):
        raise Invalid(name, "Bitte Text eingeben.")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    allowed = "" if one_line else "\n\t"
    if any((ord(c) < 32 or 127 <= ord(c) < 160) and c not in allowed for c in text):
        raise Invalid(name, "Der Text enthält unerlaubte Zeichen.")
    try:
        text.encode()
    except UnicodeEncodeError:
        raise Invalid(name, "Der Text enthält unerlaubte Zeichen.") from None
    if len(text) > limit:
        raise Invalid(name, f"Höchstens {limit} Zeichen.")
    return text


def _title(value: object) -> str:
    title = _text("title", value, MAX_TITLE, one_line=True)
    if not title:
        raise Invalid("title", "Bitte einen Namen eingeben.")
    return title


def _date(name: str, value: object) -> date:
    if not isinstance(value, date):
        raise Invalid(name, "Bitte ein gültiges Datum eingeben.")
    if not YEARS[0] <= value.year <= YEARS[1]:
        raise Invalid(name, f"Das Jahr muss zwischen {YEARS[0]} und {YEARS[1]} liegen.")
    return value


def _integer(name: str, value: object, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise Invalid(name, f"Bitte eine ganze Zahl von {low} bis {high} eingeben.")
    return value


def _period(name: str, value: object, low: int) -> Period:
    if not (isinstance(value, tuple) and len(value) == 2 and value[1] in UNITS):
        raise Invalid(name, "Bitte Anzahl und Einheit angeben.")
    return (_integer(name, value[0], low, MAX_PERIOD[value[1]]), value[1])


@dataclass(frozen=True)
class _Repeating:
    title: str
    note: str
    first_due: date
    every: Period
    mode: str = "after_completion"
    lead_days: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", _title(self.title))
        object.__setattr__(self, "note", _text("note", self.note, MAX_NOTE, one_line=False))
        _date("first_due", self.first_due)
        object.__setattr__(self, "every", _period("every", self.every, 1))
        if self.mode not in MODES:
            raise Invalid("mode", "Bitte wählen, wie sich der Termin wiederholt.")
        if self.lead_days is not None:
            _integer("lead_days", self.lead_days, 0, MAX_LEAD)


@dataclass(frozen=True)
class Maintenance(_Repeating):
    kind = MAINTENANCE


@dataclass(frozen=True)
class Inspection(_Repeating):
    kind = INSPECTION


@dataclass(frozen=True)
class Cancellation:
    title: str
    note: str
    contract_end: date
    notice: Period
    renewal: Period | None
    lead_days: int | None = None
    kind = CANCELLATION

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", _title(self.title))
        object.__setattr__(self, "note", _text("note", self.note, MAX_NOTE, one_line=False))
        _date("contract_end", self.contract_end)
        object.__setattr__(self, "notice", _period("notice", self.notice, 0))
        if self.renewal is not None:
            object.__setattr__(self, "renewal", _period("renewal", self.renewal, 1))
        if self.lead_days is not None:
            _integer("lead_days", self.lead_days, 0, MAX_LEAD)


Draft = Maintenance | Inspection | Cancellation


def parse_date(name: str, value: object) -> date:
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise Invalid(name, "Bitte ein gültiges Datum eingeben.")


def _parse_period(value: object) -> Any:
    if isinstance(value, dict):
        unit = value.get("unit")
        if isinstance(unit, str):
            return (value.get("n"), unit)
    return value


def parse_draft(raw: object) -> Draft:
    """A draft from the JSON the page sends."""
    if not isinstance(raw, dict):
        raise Invalid("", "Die Eingabe ist nicht lesbar.")
    kind = raw.get("kind")
    title: Any = raw.get("title")
    note: Any = raw.get("note", "")
    lead: Any = raw.get("lead_days")
    if not isinstance(kind, str) or kind not in KIND_LABELS:
        raise Invalid("kind", "Bitte eine Art wählen.")
    _title(title)  # first in the form, so it is the first to be named
    if kind == CANCELLATION:
        renewal = raw.get("renewal")
        return Cancellation(
            title,
            note,
            parse_date("contract_end", raw.get("contract_end")),
            _parse_period(raw.get("notice")),
            None if renewal is None else _parse_period(renewal),
            lead,
        )
    cls = Maintenance if kind == MAINTENANCE else Inspection
    mode: Any = raw.get("mode")
    return cls(
        title,
        note,
        parse_date("first_due", raw.get("first_due")),
        _parse_period(raw.get("every")),
        mode,
        lead,
    )


@dataclass
class Repeat:
    """A stored maintenance job or inspection date."""

    kind: str
    title: str
    note: str
    lead_days: int | None  # None: the kind's default
    every: Period
    mode: str
    anchor: date
    due: date
    last_done: date | None = None

    @property
    def lead(self) -> int:
        return DEFAULT_LEAD[self.kind] if self.lead_days is None else self.lead_days


@dataclass
class Contract:
    """A stored cancellation deadline. Terms are named by the date the contract term ends."""

    title: str
    note: str
    lead_days: int | None  # None: the kind's default
    contract_end: date
    notice: Period
    renewal: Period | None
    watch_from: date  # deadlines before this day are accounted for
    decided_end: date | None = None  # latest term decided ahead or in time
    missed: list[date] = field(default_factory=list)  # passed and not ticked, each on its own
    ended: date | None = None  # "Gekündigt"
    kind: str = CANCELLATION

    @property
    def lead(self) -> int:
        return DEFAULT_LEAD[self.kind] if self.lead_days is None else self.lead_days


Entry = Repeat | Contract


@dataclass
class Record:
    """One line of the ledger: which reminder belongs to which entry and occurrence."""

    entry: str | None
    key: str | None
    state: str
    sent: bool = False  # the reminder was seen or written at least once
    missing_since: str | None = None


@dataclass
class Data:
    list_id: str | None = None
    heartbeat: str | None = None  # month of the last monthly reminder
    entries: dict[str, Entry] = field(default_factory=dict)
    reminders: dict[str, Record] = field(default_factory=dict)


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _opt(value: object) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("date expected")
    return date.fromisoformat(value)


def _stored_period(value: Any) -> Period:
    n, unit = value
    if unit not in UNITS or type(n) is not int or n < 0 or n > MAX_PERIOD[unit]:
        raise ValueError("period expected")
    return (n, unit)


def _require(value: Any, kind: type) -> Any:
    if type(value) is not kind:
        raise ValueError(f"{kind.__name__} expected")
    return value


def entry_to_json(entry: Entry) -> dict[str, Any]:
    common = {
        "kind": entry.kind,
        "title": entry.title,
        "note": entry.note,
        "lead_days": entry.lead_days,
    }
    if isinstance(entry, Repeat):
        return common | {
            "every": list(entry.every),
            "mode": entry.mode,
            "anchor": _iso(entry.anchor),
            "due": _iso(entry.due),
            "last_done": _iso(entry.last_done),
        }
    return common | {
        "contract_end": _iso(entry.contract_end),
        "notice": list(entry.notice),
        "renewal": None if entry.renewal is None else list(entry.renewal),
        "watch_from": _iso(entry.watch_from),
        "decided_end": _iso(entry.decided_end),
        "missed": [d.isoformat() for d in entry.missed],
        "ended": _iso(entry.ended),
    }


def _entry_from_json(raw: dict[str, Any]) -> Entry:
    kind = raw["kind"]
    title = _require(raw["title"], str)
    note = _require(raw["note"], str)
    lead = None if raw["lead_days"] is None else _require(raw["lead_days"], int)
    if kind == CANCELLATION:
        renewal = None if raw["renewal"] is None else _stored_period(raw["renewal"])
        if renewal is not None and renewal[0] < 1:
            raise ValueError("renewal must be at least 1")
        return Contract(
            title,
            note,
            lead,
            date.fromisoformat(raw["contract_end"]),
            _stored_period(raw["notice"]),
            renewal,
            date.fromisoformat(raw["watch_from"]),
            _opt(raw["decided_end"]),
            [date.fromisoformat(d) for d in raw["missed"]],
            _opt(raw["ended"]),
        )
    every = _stored_period(raw["every"])
    if kind not in (MAINTENANCE, INSPECTION) or raw["mode"] not in MODES or every[0] < 1:
        raise ValueError("unknown entry")
    return Repeat(
        kind,
        title,
        note,
        lead,
        every,
        raw["mode"],
        date.fromisoformat(raw["anchor"]),
        date.fromisoformat(raw["due"]),
        _opt(raw["last_done"]),
    )


def data_to_json(data: Data) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "list": {"id": data.list_id, "title": "Haushalt"},
        "heartbeat": data.heartbeat,
        "entries": {i: entry_to_json(e) for i, e in data.entries.items()},
        "reminders": {
            rid: {
                "entry": r.entry,
                "key": r.key,
                "state": r.state,
                "sent": r.sent,
                "missing_since": r.missing_since,
            }
            for rid, r in data.reminders.items()
        },
    }


def data_from_json(raw: Any) -> Data:
    """Raises ValueError, KeyError or TypeError on anything this version did not write."""
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        raise ValueError("unknown schema")
    records = {}
    for rid, r in _require(raw["reminders"], dict).items():
        if r["state"] not in RECORD_STATES:
            raise ValueError("unknown state")
        records[rid] = Record(r["entry"], r["key"], r["state"], bool(r["sent"]), r["missing_since"])
    return Data(
        raw["list"]["id"],
        raw["heartbeat"],
        {i: _entry_from_json(e) for i, e in _require(raw["entries"], dict).items()},
        records,
    )
