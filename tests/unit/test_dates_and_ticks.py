"""Date rules, ticks and missed deadlines, at the Household."""

import pytest

from haushalt.household import Ref
from tests.support import World, contract, inspection, job


@pytest.mark.parametrize(
    ("end", "notice", "deadline"),
    [
        ("2027-12-31", (3, "months"), "2027-09-30"),
        ("2027-06-30", (3, "months"), "2027-03-31"),  # a month end stays a month end
        ("2027-05-31", (3, "months"), "2027-02-28"),
        ("2028-05-30", (3, "months"), "2028-02-29"),  # no 30 February
        ("2027-07-15", (6, "weeks"), "2027-06-03"),
        ("2028-07-15", (1, "years"), "2027-07-15"),
        ("2027-07-15", (0, "days"), "2027-07-15"),
    ],
)
def test_deadline_is_term_end_minus_notice(
    world: World, end: str, notice: tuple[int, str], deadline: str
) -> None:
    world.home.add(contract(end=end, notice=notice, renewal=None))
    assert world.due_dates() == [deadline]


def test_contract_starts_at_first_deadline_not_passed(world: World) -> None:
    world.home.add(contract(end="2020-12-31"))
    assert world.due_dates() == ["2027-09-30"]
    assert world.mark("2027-09-30")["label"] is None


def test_preview_names_the_deadline_and_saves_nothing(world: World) -> None:
    assert world.home.preview(contract())["date"] == "2027-09-30"
    assert not world.data.exists()


def test_repeat_from_completion_starts_at_completion_date(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.clock.set("2027-02-03")
    world.tick("2027-01-15")
    assert world.due_dates() == ["2027-08-03"]
    assert world.stored("Filter")["last_done"] == "2027-02-03"


def test_completion_on_the_phone_counts_from_that_day(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-14")
    world.tick_on_phone("Filter", "2027-01-16")
    world.run("2027-02-20")  # the Mac was off
    assert world.due_dates() == ["2027-07-16"]


def test_fixed_rhythm_does_not_drift_from_its_anchor(world: World) -> None:
    world.clock.set("2027-01-20")
    world.home.add(job(first="2027-01-30", every=(1, "months"), mode="fixed"))
    seen = []
    for day in ("2027-02-02", "2027-02-28", "2027-04-01"):  # late, on time, late
        seen.append(world.marks()[0]["due"])
        world.clock.set(day)
        world.tick(seen[-1])
    assert seen == ["2027-01-30", "2027-02-28", "2027-03-30"]
    assert world.due_dates() == ["2027-04-30"]


def test_passed_deadline_is_missed_until_ticked_and_next_is_open(world: World) -> None:
    world.home.add(contract())
    world.run("2027-09-30")
    assert world.mark("2027-09-30")["label"] is None
    world.run("2027-10-01")
    assert world.mark("2027-09-30")["label"] == "Frist verpasst"
    assert world.mark("2027-09-30")["tone"] == "overdue"
    assert world.mark("2028-09-30")["label"] is None
    assert world.reminder("Frist verpasst")
    world.run("2027-11-01")
    assert "2027-09-30" in world.due_dates()
    world.tick("2027-09-30")
    assert world.due_dates() == ["2028-09-30"]


def test_two_missed_deadlines_stay_and_a_later_tick_leaves_the_earlier(world: World) -> None:
    world.home.add(contract())
    world.run("2028-10-02")  # off for two years
    assert world.due_dates() == ["2027-09-30", "2028-09-30", "2029-09-30"]
    world.tick("2028-09-30")
    assert world.due_dates() == ["2027-09-30", "2029-09-30"]
    world.tick("2029-09-30")
    assert world.due_dates() == ["2027-09-30", "2030-09-30"]
    assert world.mark("2027-09-30")["label"] == "Frist verpasst"


def test_later_tick_on_the_phone_leaves_the_earlier_missed_open(world: World) -> None:
    world.home.add(contract(lead=730))
    world.run("2027-10-01")
    assert len(world.reminders("Strom")) == 2
    world.tick_on_phone("30.09.2028", "2027-10-02")
    world.run("2027-10-03")
    assert world.due_dates() == ["2027-09-30", "2029-09-30"]


def test_term_ticked_before_its_deadline_is_no_longer_open(world: World) -> None:
    world.home.add(contract())
    world.clock.set("2027-09-01")
    world.tick("2027-09-30")
    assert world.due_dates() == ["2028-09-30"]
    world.run("2027-10-05")
    assert world.due_dates() == ["2028-09-30"]


@pytest.mark.parametrize("earlier_run_without_access", [False, True])
def test_tick_before_deadline_read_after_it_is_not_missed(
    world: World, earlier_run_without_access: bool
) -> None:
    world.home.add(contract())
    world.run("2027-09-20")
    world.tick_on_phone("Strom", "2027-09-29")
    if earlier_run_without_access:
        world.bridge.access = "denied"
        world.run("2027-10-05")
        world.bridge.access = "ok"
    world.run("2027-10-10")
    assert world.due_dates() == ["2028-09-30"]


def test_ticking_the_same_occurrence_twice_changes_nothing(world: World) -> None:
    world.home.add(job(first="2027-01-15", mode="fixed", every=(1, "months")))
    ref = Ref(**world.mark("2027-01-15")["ref"])
    world.home.tick(ref)
    once = world.data.read_bytes()
    world.home.tick(ref)
    assert world.data.read_bytes() == once
    assert world.due_dates()[0] == "2027-02-15"


@pytest.mark.parametrize("draft", [job(), contract(), inspection()])
def test_tick_here_and_on_the_phone_counts_once(world: World, draft: object) -> None:
    world.home.add(draft)  # type: ignore[arg-type]
    title = draft.title  # type: ignore[attr-defined]
    due = world.marks()[0]["due"]
    world.clock.set(due)
    world.run()
    ref = Ref(**world.mark(due)["ref"])
    world.tick_on_phone(title, due)
    world.home.tick(ref)
    once = world.marks()
    world.run()
    world.run()
    assert [m["due"] for m in world.marks()] == [m["due"] for m in once]
    world.home.tick(ref)
    assert [m["due"] for m in world.marks()] == [m["due"] for m in once]


def test_tick_in_the_browser_completes_the_reminder(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    world.tick("2027-01-15")
    world.run()
    assert [r["title"] for r in world.reminders(done=True)] == ["Filter: fällig am 15.01.2027"]
    assert world.reminders("Filter") == []  # the next one is months away


def test_cancelled_contract_ends_and_completes_its_reminders(world: World) -> None:
    world.home.add(contract())
    world.run("2027-10-02")
    world.home.cancel(world.entry_id("Strom"))
    world.run("2027-10-03")
    assert world.marks() == []
    assert world.reminders("Strom") == []
    assert len(world.reminders("Strom", done=True)) >= 1
    assert world.stored("Strom")["ended"] == "2027-10-02"


def test_contract_without_renewal_has_one_deadline_and_stays_reachable(world: World) -> None:
    world.home.add(contract(renewal=None))
    world.tick("2027-09-30")
    assert world.marks() == []
    wall = world.home.wall()
    assert not wall["empty"]
    assert [i["date_text"] for i in wall["beyond"]] == ["kein offener Termin"]


def test_change_without_touching_the_date_keeps_it_after_a_tick_elsewhere(world: World) -> None:
    world.home.add(job(first="2027-01-15", note="alt"))
    entry_id = world.entry_id("Filter")
    world.tick("2027-01-15")
    world.home.change(entry_id, job(first="2027-01-15", note="neu"), shown_due="2027-01-15")
    assert world.due_dates() == ["2027-06-28"]
    assert world.home.entry(entry_id)["note"] == "neu"


def test_change_of_the_note_keeps_a_fixed_rhythm_anchor(world: World) -> None:
    world.home.add(job(first="2027-01-30", every=(1, "months"), mode="fixed"))
    world.tick("2027-01-30")
    entry_id = world.entry_id("Filter")
    world.home.change(entry_id, job(first="2027-02-28", every=(1, "months"), mode="fixed"))
    world.tick("2027-02-28")
    assert world.due_dates()[0] == "2027-03-30"


def test_change_keeps_a_missed_deadline(world: World) -> None:
    world.home.add(contract())
    world.clock.set("2027-10-02")
    world.home.change(world.entry_id("Strom"), contract(end="2029-06-30"))
    assert world.mark("2027-09-30")["label"] == "Frist verpasst"
    assert "2029-03-31" in world.due_dates()
