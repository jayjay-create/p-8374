"""From the ledger, the reminders seen and the time, the changes to make. No I/O."""

import secrets
from datetime import date, datetime, time, timedelta

from haushalt.model import CANCELLATION, INSPECTION, Data, Entry, Record
from haushalt.ownlist import Complete, Content, Create, Delete, Op, Seen, Update
from haushalt.rules import Occurrence, open_occurrences, ping_day, roll, tick

HEARTBEAT = "heartbeat/"
CREATE_AHEAD = timedelta(days=14)  # so the iPhone notifies even if the Mac is off that day


def reminder_time(day: date, now: datetime) -> datetime:
    at = datetime.combine(day, time(9))
    if at <= now:
        return (now + timedelta(minutes=2)).replace(second=0, microsecond=0)
    return at


def take_over_ticks(data: Data, seen: dict[str, list[Seen]], today: date) -> None:
    ticked = []
    for rid, items in seen.items():
        record = data.reminders.get(rid)
        done = [i for i in items if i.completed]
        if record and record.state == "open" and done:
            ticked.append((record.key or "", rid, done[0].completed_on or today))
    for key, rid, on in sorted(ticked):  # earlier terms first
        record = data.reminders[rid]
        if key.startswith(HEARTBEAT):
            del data.reminders[rid]
            continue
        entry = data.entries.get(record.entry or "")
        if entry:
            tick(entry, key, min(on, today), today)
        record.state, record.key, record.sent = "settled", None, True


def _text(entry: Entry, occurrence: Occurrence) -> str:
    when = f"{occurrence.due:%d.%m.%Y}"
    if entry.kind == CANCELLATION:
        if occurrence.missed:
            return f"Frist verpasst: {entry.title} (kündigen bis {when})"
        return f"{entry.title}: kündigen bis {when}"
    word = "Prüftermin am" if entry.kind == INSPECTION else "fällig am"
    return f"{entry.title}: {word} {when}"


def _heartbeat_text(data: Data, today: date) -> str:
    coming = sorted(
        (occurrence.due, entry.title)
        for entry in data.entries.values()
        for occurrence in open_occurrences(entry, today)
    )[:3]
    named = ", ".join(f"{title} ({due:%d.%m.%Y})" for due, title in coming)
    return f"Haushalt läuft. Als Nächstes: {named or 'nichts offen'}."


def _gone(record: Record, now: datetime) -> bool:
    """True once a reminder that was there has been missing for two runs."""
    if not record.sent or record.missing_since:
        return True
    record.missing_since = now.isoformat(timespec="seconds")
    return False


def _new_record(data: Data, entry: str | None, key: str) -> str:
    rid = f"r_{secrets.token_hex(8)}"
    data.reminders[rid] = Record(entry, key, "open")
    return rid


def plan(data: Data, seen: dict[str, list[Seen]], now: datetime) -> list[Op]:
    """Brings the ledger up to date and says what to write. Call after the ticks are taken over."""
    today = now.date()
    wanted: dict[tuple[str | None, str | None], tuple[Entry, Occurrence]] = {}
    for entry_id, entry in data.entries.items():
        roll(entry, today)
        for occurrence in open_occurrences(entry, today):
            first_ping = occurrence.due - timedelta(days=entry.lead_days)
            if today >= first_ping - CREATE_AHEAD:
                wanted[(entry_id, occurrence.key)] = (entry, occurrence)

    def content(entry: Entry, occurrence: Occurrence, item: Seen | None) -> Content:
        day = ping_day(occurrence.due, entry.lead_days, today)
        unchanged = item and item.due and item.due.date() == day
        due = item.due if item and unchanged and item.due else reminder_time(day, now)
        return Content(_text(entry, occurrence), entry.note, due)

    ops: list[Op] = []
    claimed: set[tuple[str | None, str | None]] = set()
    month = f"{today:%Y-%m}"
    for rid, record in list(data.reminders.items()):
        items = seen.get(rid, [])
        pair = (record.entry, record.key)
        if len(items) > 1:  # copies of one marker: neither is changed or removed
            if record.state == "open":
                claimed.add(pair)
            continue
        item = items[0] if items else None
        if item:
            record.sent, record.missing_since = True, None
        heartbeat = (record.key or "").startswith(HEARTBEAT)
        if record.state == "open" and heartbeat:
            if record.key != HEARTBEAT + month:
                record.state = "complete"
            elif not item and not record.sent:
                text = _heartbeat_text(data, today)
                ops.append(Create(rid, Content(text, "", reminder_time(today, now))))
        elif record.state == "open":
            if pair not in wanted or pair in claimed:
                record.state = "remove"
            else:
                claimed.add(pair)
                entry, occurrence = wanted[pair]
                if item is None:
                    if _gone(record, now):
                        record.sent, record.missing_since = False, None
                        ops.append(Create(rid, content(entry, occurrence, None)))
                else:
                    new = content(entry, occurrence, item)
                    if (item.title, item.note, item.due) != (new.title, new.note, new.due):
                        ops.append(Update(rid, new))

        if record.state == "complete":
            if item is None:
                if _gone(record, now):
                    del data.reminders[rid]
            elif not item.completed:
                ops.append(Complete(rid))
            else:
                record.state = "settled"
        elif record.state == "remove":
            if item:
                ops.append(Delete(rid))
            elif _gone(record, now):
                del data.reminders[rid]
        if record.state == "settled" and heartbeat:
            data.reminders.pop(rid, None)

    for pair, (entry, occurrence) in wanted.items():
        if pair not in claimed:
            rid = _new_record(data, pair[0], occurrence.key)
            ops.append(Create(rid, content(entry, occurrence, None)))

    if data.heartbeat != month:
        data.heartbeat = month
        rid = _new_record(data, None, HEARTBEAT + month)
        text = _heartbeat_text(data, today)
        ops.append(Create(rid, Content(text, "", reminder_time(today, now))))
    return ops
