"""The core: one run that talks to Reminders, and what the page can do."""

import logging
import secrets
import threading
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from haushalt import view
from haushalt.model import (
    Contract,
    Data,
    Draft,
    Entry,
    Repeat,
    parse_date,
)
from haushalt.ownlist import Complete, Create, Delete, Op, OwnList, RemindersError
from haushalt.plan import HEARTBEAT, plan, take_over_ticks
from haushalt.rules import changed_entry, deadline, new_entry, open_occurrences, roll, tick
from haushalt.store import Backup, Store, Unreadable

log = logging.getLogger("haushalt")


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now()


@dataclass(frozen=True)
class Ref:
    entry: str
    key: str


class NotFound(KeyError):
    """No entry with this id."""


class CannotSave(Exception):
    """Nothing was written. The message is German and is shown on the page."""


PROBLEMS = {
    "reminders_denied": "Kein Zugriff auf Erinnerungen. Bitte in den Systemeinstellungen unter "
    "Datenschutz & Sicherheit → Erinnerungen erlauben.",
    "reminders_failed": "Erinnerungen ließen sich nicht abgleichen. "
    "Das Programm versucht es weiter.",
    "no_icloud": "Für Erinnerungen ist kein iCloud-Account eingerichtet, "
    "die Liste kann nicht angelegt werden.",
    "duplicate": "Eine Erinnerung des Programms ist doppelt vorhanden. Keine der beiden wird "
    "geändert; bitte eine davon in der App Erinnerungen löschen.",
    "copy_failed": "Die Kopie nach iCloud Drive ist fehlgeschlagen. "
    "Das Programm versucht es weiter.",
    "data_unreadable": "Die Datendatei ist nicht lesbar. Sie bleibt unverändert, "
    "und es wird nichts gespeichert.",
    "data_missing": "Die Datendatei fehlt, in iCloud Drive liegt eine Kopie. Sie wird unter "
    "anderem Namen aufbewahrt, bevor etwas Neues kopiert wird.",
    "save_failed": "Speichern ist fehlgeschlagen. Ist die Festplatte voll? "
    "Das Programm versucht es weiter.",
    "internal": "Beim letzten Durchlauf ist ein Fehler aufgetreten.",
}


class Household:
    def __init__(self, store: Store, reminders: OwnList, backup: Backup, clock: Clock) -> None:
        self.store = store
        self.reminders = reminders
        self.backup = backup
        self.clock = clock
        self._lock = threading.RLock()  # around every read and write of the data file
        self._run_lock = threading.Lock()
        self._list_id: str | None = None
        self._problems: set[str] = set()  # of the last run
        self._copy_failed = False
        self._last_run: datetime | None = None
        self._kept: Path | None = None

    # The background call

    def run(self) -> None:
        """Safe at any moment, any number of times, after any downtime. Never raises."""
        with self._run_lock:
            problems: set[str] = set()
            try:
                self._run(problems)
            except RemindersError as error:
                log.warning("Reminders: %s", error)
                problems.add(error.code)
            except Unreadable as error:
                log.warning("data file: %s", error)
            except CannotSave:  # logged where it happened
                problems.add("save_failed")
            except Exception:
                log.exception("run failed")
                problems.add("internal")
            self._problems = problems
            self._last_run = self.clock.now()

    def _run(self, problems: set[str]) -> None:
        with self._lock:
            if self._orphaned():
                return  # nothing new until the user enters something
            data = self.store.load() or Data()
        try:
            self._sync(data.list_id or self._list_id, problems)
        finally:
            self._copy()

    def _sync(self, list_id: str | None, problems: set[str]) -> None:
        self._list_id = self.reminders.ensure(list_id)
        with self._lock:
            data = self.store.load() or Data()
            data.list_id = self._list_id
            self._save(data)
        seen = self.reminders.fetch(self._list_id, set(data.reminders))
        if any(len(items) > 1 for items in seen.values()):
            problems.add("duplicate")
        with self._lock:
            data = self.store.load() or Data()
            now = self.clock.now()
            take_over_ticks(data, seen, now.date())
            ops = plan(data, seen, now)
            self._save(data)  # before writing: a crash leaves ids that are found or reused
            planned = {op.rid: deepcopy(data.reminders.get(op.rid)) for op in ops}
        results = self.reminders.apply(ops)
        if not all(results):
            problems.add("reminders_failed")
        with self._lock:
            data = self.store.load() or Data()
            for op, done in zip(ops, results, strict=True):
                if done and data.reminders.get(op.rid) == planned[op.rid]:
                    self._applied(data, op)
            self._save(data)

    @staticmethod
    def _applied(data: Data, op: Op) -> None:
        record = data.reminders[op.rid]
        if isinstance(op, Create):
            record.sent = True
        elif isinstance(op, Delete):
            del data.reminders[op.rid]
        elif isinstance(op, Complete):
            if (record.key or "").startswith(HEARTBEAT):
                del data.reminders[op.rid]
            else:
                record.state = "settled"

    def _copy(self) -> None:
        with self._lock:
            content = self.store.read()
            if content is None:
                return
            self.store.load()  # an unreadable file never replaces the good copy
            try:
                self._kept = self.backup.write(content, self.clock.now()) or self._kept
                self._copy_failed = False
            except OSError as error:
                log.warning("copy: %s", error)
                self._copy_failed = True

    # The file

    def _orphaned(self) -> bool:
        """The data file is missing, but its copy is there to be seen."""
        if self.store.read() is not None:
            return False
        try:
            return self.backup.exists()
        except OSError:
            return False  # not to be seen: the copy fails and says so, nothing else stops

    def _save(self, data: Data) -> None:
        try:
            if self.store.read() is None:
                self.backup.forget()  # whatever copy is there is older than this data
            self.store.save(data)
        except OSError as error:
            log.warning("save: %s", error)
            raise CannotSave("Speichern ist fehlgeschlagen. Es wurde nichts geändert.") from error

    def _load(self) -> Data:
        try:
            return self.store.load() or Data()
        except Unreadable as error:
            raise CannotSave(PROBLEMS["data_unreadable"]) from error

    # The page

    def wall(self) -> dict[str, Any]:
        """A pure read, without Reminders."""
        now = self.clock.now()
        codes = set(self._problems)
        data = Data()
        with self._lock:
            try:
                loaded = self.store.load()
                if loaded is None and self._orphaned():
                    codes.add("data_missing")
                data = loaded or data
            except Unreadable:
                codes.add("data_unreadable")
        if self._copy_failed:
            codes.add("copy_failed")
        problems = [{"code": c, "text": t} for c, t in PROBLEMS.items() if c in codes]
        if self._kept:
            text = f"Die ältere Kopie in iCloud Drive wurde als {self._kept.name} aufbewahrt."
            problems.append({"code": "copy_kept", "text": text})
        result = view.wall(data, now.date())
        if "data_unreadable" in codes:
            result["empty"] = False
        last = None if self._last_run is None else self._last_run.isoformat(timespec="seconds")
        return result | {"problems": problems, "last_run": last}

    def entry(self, entry_id: str) -> dict[str, Any]:
        """The stored fields, to fill the edit form."""
        with self._lock:
            entry = self._find(self._load(), entry_id)
        common = {
            "id": entry_id,
            "kind": entry.kind,
            "title": entry.title,
            "note": entry.note,
            "lead_days": entry.lead_days,
        }
        if isinstance(entry, Repeat):
            n, unit = entry.every
            return common | {
                "first_due": entry.due.isoformat(),
                "every": {"n": n, "unit": unit},
                "mode": entry.mode,
            }
        renewal = None
        if entry.renewal is not None:
            renewal = {"n": entry.renewal[0], "unit": entry.renewal[1]}
        return common | {
            "contract_end": entry.contract_end.isoformat(),
            "notice": {"n": entry.notice[0], "unit": entry.notice[1]},
            "renewal": renewal,
        }

    def preview(self, draft: Draft, entry_id: str | None = None) -> dict[str, Any]:
        """The date the entry will have once saved, without saving anything."""
        today = self.clock.now().date()
        if entry_id is None:
            entry = new_entry(draft, today)
        else:
            with self._lock:
                old = self._find(self._load(), entry_id)
            entry = changed_entry(old, draft, today)
        if isinstance(entry, Repeat):
            return {
                "date": entry.due.isoformat(),
                "text": f"Nächster Termin: {entry.due:%d.%m.%Y}.",
            }
        occurrences = open_occurrences(entry, today)
        parts = [f"Frist verpasst: {o.due:%d.%m.%Y}." for o in occurrences if o.missed]
        parts += [f"Kündigen bis {o.due:%d.%m.%Y}." for o in occurrences if not o.missed]
        if entry_id is None and occurrences:
            last_day = deadline(entry, entry.contract_end)
            if occurrences[0].due != last_day:
                parts.append(
                    f"(Die Frist zum eingegebenen Vertragsende war der {last_day:%d.%m.%Y}.)"
                )
        due = occurrences[-1].due.isoformat() if occurrences else None
        return {"date": due, "text": " ".join(parts) or "Kein offener Termin mehr."}

    def add(self, draft: Draft) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            entry = new_entry(draft, self.clock.now().date())
            data.entries[f"e_{secrets.token_hex(4)}"] = entry
            self._save(data)
        return self.wall()

    def change(self, entry_id: str, draft: Draft, shown_due: str | None = None) -> dict[str, Any]:
        shown = None if shown_due is None else parse_date("first_due", shown_due)
        return self._edit(
            entry_id,
            lambda data, old, today: data.entries.__setitem__(
                entry_id, changed_entry(old, draft, today, shown)
            ),
        )

    def tick(self, ref: Ref) -> dict[str, Any]:
        """Ticking twice, or on the iPhone and here, counts once."""
        with self._lock:
            data = self._load()
            entry = data.entries.get(ref.entry)
            today = self.clock.now().date()
            if entry and ref.key in {o.key for o in open_occurrences(entry, today)}:
                tick(entry, ref.key, today, today)
                for record in data.reminders.values():
                    if (record.entry, record.key, record.state) == (ref.entry, ref.key, "open"):
                        record.state, record.key = "complete", None
                self._save(data)
        return self.wall()

    def cancel(self, entry_id: str) -> dict[str, Any]:
        """ "Gekündigt": the entry stays in the file and leaves the planner."""

        def end(data: Data, entry: Entry, today: date) -> None:
            if not isinstance(entry, Contract):
                raise NotFound(entry_id)
            roll(entry, today)
            entry.ended = entry.ended or today
            for record in data.reminders.values():
                if record.entry == entry_id and record.state == "open":
                    record.state, record.key = "complete", None

        return self._edit(entry_id, end)

    def delete(self, entry_id: str) -> dict[str, Any]:
        def remove(data: Data, entry: Entry, today: date) -> None:
            del data.entries[entry_id]
            for record in data.reminders.values():
                if record.entry == entry_id:
                    record.entry, record.key, record.state = None, None, "remove"

        return self._edit(entry_id, remove)

    @staticmethod
    def _find(data: Data, entry_id: str) -> Entry:
        if entry_id not in data.entries:
            raise NotFound(entry_id)
        return data.entries[entry_id]

    def _edit(self, entry_id: str, action: Callable[[Data, Entry, date], None]) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            action(data, self._find(data, entry_id), self.clock.now().date())
            self._save(data)
        return self.wall()
