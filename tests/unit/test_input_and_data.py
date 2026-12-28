"""Refused input, the data file and its copy, at the Household."""

import json
from collections.abc import Callable

import pytest

from haushalt.household import CannotSave
from haushalt.model import Invalid, parse_draft
from tests.support import World, contract, job


@pytest.mark.parametrize(
    ("make", "field"),
    [
        (lambda: job(title="  "), "title"),
        (lambda: job(title="a\nb"), "title"),
        (lambda: job(title="x" * 121), "title"),
        (lambda: job(note="x" * 2001), "note"),
        (lambda: job(note="\ud800"), "note"),
        (lambda: job(first="1999-01-01"), "first_due"),
        (lambda: job(every=(0, "months")), "every"),
        (lambda: job(every=(1, "fortnights")), "every"),
        (lambda: job(mode="sometimes"), "mode"),
        (lambda: job(lead=-1), "lead_days"),
        (lambda: job(lead=731), "lead_days"),
        (lambda: contract(notice=(-1, "months")), "notice"),
        (lambda: contract(renewal=(0, "months")), "renewal"),
        (lambda: contract(renewal=(10**9, "years")), "renewal"),
        (lambda: contract(end="2020-12-31", renewal=None), "contract_end"),
    ],
)
def test_invalid_input_is_refused_in_german_and_nothing_saved(
    world: World, make: Callable[[], object], field: str
) -> None:
    with pytest.raises(Invalid) as refused:
        world.home.add(make())  # type: ignore[arg-type]
    assert refused.value.field == field
    assert any(
        word in refused.value.message for word in ("Bitte", "Höchstens", "Der", "Das", "Die")
    )
    assert not world.data.exists()


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {},
        {"kind": "birthday"},
        {"kind": "maintenance", "title": 5, "first_due": "2027-01-01"},
        {"kind": "maintenance", "title": "a", "first_due": "2027-02-30"},
        {"kind": "maintenance", "title": "a", "first_due": "20270101"},
        {"kind": "inspection", "title": "a", "first_due": "2027-01-01", "every": {"n": "1"}},
        {"kind": "cancellation", "title": "a", "contract_end": "2027-01-01", "notice": [1]},
        {
            "kind": "maintenance",
            "title": "a",
            "first_due": "2027-01-01",
            "every": {"n": True, "unit": "days"},
            "mode": "fixed",
        },
        {
            "kind": "maintenance",
            "title": "a",
            "first_due": "2027-01-01",
            "every": {"n": 1, "unit": []},
            "mode": "fixed",
        },
    ],
)
def test_unreadable_drafts_are_refused(raw: object) -> None:
    with pytest.raises(Invalid):
        parse_draft(raw)


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"\xff\xfe", b"[]", b'{"schema": 2}', b'{"schema": 1, "entries": []}'],
)
def test_unreadable_data_file_is_left_unchanged(world: World, content: bytes) -> None:
    world.home.add(job())
    world.run()
    good_copy = world.copy.read_bytes()
    writes = world.bridge.writes
    world.data.write_bytes(content)
    world.run("2027-02-01")
    with pytest.raises(CannotSave):
        world.home.add(job("B"))
    assert world.data.read_bytes() == content
    assert world.copy.read_bytes() == good_copy
    assert world.bridge.writes == writes
    assert "data_unreadable" in world.problems()
    assert not world.home.wall()["empty"]


def test_missing_data_file_does_not_overwrite_the_copy(world: World) -> None:
    world.home.add(job("Alt"))
    world.run()
    old = world.copy.read_bytes()
    world.data.unlink()
    world.restart()
    world.run("2027-01-02")
    assert "data_missing" in world.problems()
    assert world.copy.read_bytes() == old
    assert not world.data.exists()

    world.home.add(job("Neu"))
    world.run()
    (kept,) = world.copy.parent.glob("data-aufbewahrt-*.json")
    assert kept.read_bytes() == old
    assert "Neu" in world.copy.read_text()
    assert "copy_kept" in world.problems()


def test_data_is_copied_after_every_change(world: World) -> None:
    world.home.add(job("A"))
    world.run()
    assert world.copy.read_bytes() == world.data.read_bytes()
    world.home.delete(world.entry_id("A"))
    world.run()
    assert world.copy.read_bytes() == world.data.read_bytes()


def test_copy_also_without_access_to_reminders(world: World) -> None:
    world.bridge.access = "denied"
    world.home.add(job())
    world.run()
    assert world.copy.read_bytes() == world.data.read_bytes()


def test_failed_copy_is_reported_and_tried_again(world: World) -> None:
    world.home.add(job())
    world.copy.parent.write_text("a file where the folder belongs")
    world.run()
    assert "copy_failed" in world.problems()
    world.copy.parent.unlink()
    world.run()
    assert "copy_failed" not in world.problems()
    assert world.copy.read_bytes() == world.data.read_bytes()


def test_missing_icloud_drive_is_reported_and_never_created(world: World) -> None:
    world.icloud.rmdir()
    world.home.add(job())
    world.run()
    assert "copy_failed" in world.problems()
    assert not world.icloud.exists()


def test_full_disk_keeps_the_old_file(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.home.add(job("A"))
    before = world.data.read_bytes()

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.replace", full)
    with pytest.raises(CannotSave):
        world.home.add(job("B"))
    assert world.data.read_bytes() == before
    assert list(world.data.parent.glob(".haushalt-*")) == []


def test_stored_form(world: World) -> None:
    world.home.add(contract())
    world.run()
    stored = json.loads(world.data.read_text())
    assert stored["schema"] == 1
    assert stored["list"]["title"] == "Haushalt"
    assert stored["list"]["id"] in world.bridge.lists


def test_ticked_occurrence_keeps_no_date_in_the_ledger(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    world.tick("2027-01-15")
    world.run()
    records = json.loads(world.data.read_text())["reminders"].values()
    assert [r["key"] for r in records if r["state"] == "settled"] == [None]


def test_full_disk_during_a_run_is_reported(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.home.add(job("A"))

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.replace", full)
    world.run()
    assert "save_failed" in world.problems()
    assert world.bridge.lists != {}
    world.run()
    assert len(world.bridge.lists) == 1  # not a new list on every run
    monkeypatch.undo()
    world.run()
    assert "save_failed" not in world.problems()
