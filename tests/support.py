"""A household in a temporary folder, with the stand-in for Reminders and a set clock."""

import json
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from haushalt.bridge import FakeBridge
from haushalt.household import Household, Ref
from haushalt.model import Cancellation, Inspection, Maintenance
from haushalt.ownlist import MARKER, OwnList
from haushalt.store import Backup, Store


class FixedClock:
    def __init__(self, day: str = "2026-12-28", at: str = "08:00") -> None:
        self.set(day, at)

    def set(self, day: str, at: str = "08:00") -> None:
        self.time = datetime.combine(date.fromisoformat(day), time.fromisoformat(at))

    def now(self) -> datetime:
        return self.time


class World:
    def __init__(self, folder: Path, day: str = "2026-12-28") -> None:
        self.data = folder / "data.json"
        self.icloud = folder / "icloud"
        self.icloud.mkdir(exist_ok=True)
        self.copy = self.icloud / "Haushalt" / "data.json"
        self.clock = FixedClock(day)
        self.bridge = FakeBridge()
        self.home = self.restart()

    def restart(self) -> Household:
        self.home = Household(
            Store(self.data),
            OwnList(self.bridge),
            Backup(self.icloud, self.data.with_name("last-copy.sha256")),
            self.clock,
        )
        return self.home

    def run(self, day: str | None = None, at: str = "08:00") -> None:
        if day:
            self.clock.set(day, at)
        self.home.run()

    def entry_id(self, title: str) -> str:
        entries = json.loads(self.data.read_text())["entries"]
        return next(str(i) for i, e in entries.items() if e["title"] == title)

    def stored(self, title: str) -> dict[str, Any]:
        stored = json.loads(self.data.read_text())["entries"][self.entry_id(title)]
        assert isinstance(stored, dict)
        return stored

    def marks(self) -> list[dict[str, Any]]:
        """What the planner and the list beyond it show, open occurrences only."""
        wall = self.home.wall()
        items = [i for month in wall["months"] for i in month["items"]] + wall["beyond"]
        return [i for i in items if i["ref"]["key"]]

    def mark(self, due: str) -> dict[str, Any]:
        return next(i for i in self.marks() if i["due"] == due)

    def due_dates(self) -> list[str]:
        return [i["due"] for i in self.marks()]

    def tick(self, due: str) -> None:
        self.home.tick(Ref(**self.mark(due)["ref"]))

    # The stand-in

    def own_items(self) -> list[dict[str, Any]]:
        return [i for i in self.bridge.items.values() if (i["url"] or "").startswith(MARKER)]

    def reminders(self, contains: str = "", *, done: bool = False) -> list[dict[str, Any]]:
        return [
            i
            for i in self.own_items()
            if contains in i["title"]
            and i["completed"] == done
            and not i["title"].startswith("Haushalt läuft")
        ]

    def reminder(self, contains: str) -> dict[str, Any]:
        (item,) = self.reminders(contains)
        return item

    def tick_on_phone(self, contains: str, day: str) -> None:
        item = self.reminder(contains)
        item["completed"], item["completed_on"] = True, day

    def problems(self) -> set[str]:
        return {p["code"] for p in self.home.wall()["problems"]}


def contract(
    title: str = "Strom",
    end: str = "2027-12-31",
    notice: tuple[int, str] = (3, "months"),
    renewal: tuple[int, str] | None = (12, "months"),
    lead: int | None = None,
    note: str = "",
) -> Cancellation:
    return Cancellation(title, note, date.fromisoformat(end), notice, renewal, lead)


def job(
    title: str = "Filter",
    first: str = "2027-01-15",
    every: tuple[int, str] = (6, "months"),
    mode: str = "after_completion",
    lead: int | None = None,
    note: str = "",
) -> Maintenance:
    return Maintenance(title, note, date.fromisoformat(first), every, mode, lead)


def inspection(title: str = "TÜV", first: str = "2027-03-01") -> Inspection:
    return Inspection(title, "", date.fromisoformat(first), (2, "years"), "fixed")
