"""Reminder timing and the monthly reminder, at the Household."""

from datetime import date, timedelta

import pytest

from haushalt.model import Draft
from tests.support import World, contract, inspection, job


def alarms(world: World, title: str, start: str, days: int) -> list[str]:
    """Run once a day, early. The days on which the reminder was due that very day."""
    rang = []
    day = date.fromisoformat(start)
    for _ in range(days):
        world.run(day.isoformat(), "07:00")
        rang += [day.isoformat() for r in world.reminders(title) if r["due"][:10] == str(day)]
        day += timedelta(days=1)
    return rang


def days(first: str, *offsets: int) -> list[str]:
    return [str(date.fromisoformat(first) + timedelta(days=n)) for n in offsets]


@pytest.mark.parametrize(
    ("draft", "due", "lead"),
    [
        (contract("X"), "2027-09-30", 42),
        (inspection("X", "2027-03-01"), "2027-03-01", 28),
        (job("X", "2027-03-01"), "2027-03-01", 7),
        (job("X", "2027-03-01", lead=20), "2027-03-01", 20),
    ],
)
def test_first_notification_is_the_lead_time_ahead(
    world: World, draft: Draft, due: str, lead: int
) -> None:
    world.home.add(draft)
    first = date.fromisoformat(due) - timedelta(days=lead)
    world.run(str(first - timedelta(days=14)))
    assert world.reminder("X")["due"] == f"{first}T09:00"


def test_no_reminder_long_before_the_first_notification(world: World) -> None:
    world.home.add(job("X", "2027-03-01"))
    world.run("2027-02-07")  # 15 days before the first notification
    assert world.reminders("X") == []


def test_weekly_then_daily_in_the_last_week_and_afterwards(world: World) -> None:
    world.home.add(contract("X"))  # due 30.09., lead 42 days: first on 19.08.
    rang = alarms(world, "X", "2027-08-10", 55)  # to 03.10.
    weekly = days("2027-08-19", 0, 7, 14, 21, 28)  # 19.08. to 16.09.
    daily = days("2027-09-23", *range(11))  # 23.09. to 03.10.
    assert rang == weekly + daily


def test_lead_under_seven_days_is_daily_from_its_start(world: World) -> None:
    world.home.add(job("X", "2027-03-10", lead=3))
    assert alarms(world, "X", "2027-03-01", 12) == days("2027-03-07", *range(6))


def test_alarm_that_has_passed_today_is_set_two_minutes_ahead(world: World) -> None:
    world.home.add(job("X", "2026-12-01"))
    world.run("2026-12-28", "14:30")
    assert world.reminder("X")["due"] == "2026-12-28T14:32"
    world.run("2026-12-28", "14:35")
    assert world.reminder("X")["due"] == "2026-12-28T14:32"  # not rung again


def test_monthly_reminder_once_per_month_with_alarm_and_what_is_next(world: World) -> None:
    for title, first in [("A", "2027-03-01"), ("B", "2027-01-15"), ("C", "2027-02-01")]:
        world.home.add(job(title, first))
    world.home.add(job("D", "2027-04-01"))

    def heartbeats() -> list[tuple[str, str, bool]]:
        return [
            (i["title"], i["due"], i["completed"])
            for i in world.own_items()
            if i["title"].startswith("Haushalt läuft")
        ]

    text = "Haushalt läuft. Als Nächstes: B (15.01.2027), C (01.02.2027), A (01.03.2027)."
    world.run("2026-12-28", "08:00")
    world.run("2026-12-29")
    world.restart().run()
    assert heartbeats() == [(text, "2026-12-28T09:00", False)]
    world.run("2027-01-01", "10:00")
    assert [(due, done) for _, due, done in heartbeats()] == [
        ("2026-12-28T09:00", True),  # the older one, still open, is completed
        ("2027-01-01T10:02", False),
    ]


def test_monthly_reminder_with_nothing_entered(world: World) -> None:
    world.run()
    assert [i["title"] for i in world.own_items()] == [
        "Haushalt läuft. Als Nächstes: nichts offen."
    ]


def test_idle_run_writes_nothing(world: World) -> None:
    world.home.add(job())
    world.run("2027-01-10")
    before = (world.data.stat().st_mtime_ns, world.bridge.writes)
    world.run()
    assert (world.data.stat().st_mtime_ns, world.bridge.writes) == before


def test_reminder_deleted_on_the_phone_comes_back_after_two_runs(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    item_id = next(i for i, v in world.bridge.items.items() if v["title"].startswith("Filter"))
    del world.bridge.items[item_id]
    world.run()
    assert world.reminders("Filter") == []
    assert world.due_dates() == ["2027-01-15"]  # deleting is not ticking
    world.run()
    assert world.reminder("Filter")


def test_change_rewrites_the_open_reminder(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    old = world.reminder("Filter")
    world.home.change(world.entry_id("Filter"), job("Sieb", "2027-01-20", note="Keller"))
    world.run()  # the date is the key: the old reminder goes, a new one comes
    world.run()
    assert world.reminders("Filter") == []
    new = world.reminder("Sieb")
    assert new["notes"].startswith("Keller\nhaushalt-tool://r/")
    assert new["url"] != old["url"]
