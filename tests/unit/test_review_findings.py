"""Ticked terms after a change, default lead times and the place of the copy, at the Household."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest

from haushalt.model import parse_draft
from tests.support import World, contract, job


@pytest.mark.parametrize("renewal", [(24, "months"), None])
def test_ticked_term_stays_closed_when_the_renewal_changes(
    world: World, renewal: tuple[int, str] | None
) -> None:
    world.home.add(contract())
    world.tick("2027-09-30")
    world.home.change(world.entry_id("Strom"), contract(renewal=renewal))
    assert "2027-09-30" not in world.due_dates()


def test_renewal_switched_off_after_a_missed_deadline_was_ticked(world: World) -> None:
    world.home.add(contract())
    world.run("2027-10-05")
    world.tick("2027-09-30")
    world.home.change(world.entry_id("Strom"), contract(renewal=None))
    assert world.due_dates() == []


def test_ticked_missed_term_stays_closed_when_the_notice_changes(world: World) -> None:
    world.home.add(contract())
    world.run("2027-10-05")
    world.tick("2027-09-30")
    world.home.change(world.entry_id("Strom"), contract(notice=(0, "days")))
    assert world.due_dates() == ["2028-12-31"]


def switch(world: World, title: str, kind: str) -> None:
    """Change the kind the way the form does: with the fields it was filled with."""
    entry_id = world.entry_id(title)
    world.home.change(entry_id, parse_draft(world.home.entry(entry_id) | {"kind": kind}))


@pytest.mark.parametrize(
    ("lead", "first_reminder"),
    [(None, "2027-02-01"), (7, "2027-02-22"), (10, "2027-02-19")],
)
def test_switched_kind_takes_its_default_lead_unless_one_was_set(
    world: World, lead: int | None, first_reminder: str
) -> None:
    world.home.add(job("X", "2027-03-01", lead=lead))
    switch(world, "X", "inspection")
    world.run(str(date.fromisoformat(first_reminder) - timedelta(days=10)))
    assert world.reminder("X")["due"][:10] == first_reminder


def test_switched_back_takes_the_default_of_the_first_kind_again(world: World) -> None:
    world.home.add(job("X", "2027-03-01"))
    switch(world, "X", "inspection")
    switch(world, "X", "maintenance")
    world.run("2027-02-15")
    assert world.reminder("X")["due"][:10] == "2027-02-22"


@contextmanager
def shut(path: Path) -> Iterator[None]:
    mode = path.stat().st_mode
    path.chmod(0)
    try:
        yield
    finally:
        path.chmod(mode)


@contextmanager
def unusable(world: World, how: str) -> Iterator[None]:
    folder = world.copy.parent
    if how == "a file in the way":
        folder.write_text("in the way")
        yield
        folder.unlink()
    else:
        folder.mkdir(exist_ok=True)
        with shut(folder):
            yield


@pytest.mark.parametrize("how", ["a file in the way", "permission denied"])
def test_copy_place_that_cannot_be_looked_at_stops_nothing_else(world: World, how: str) -> None:
    with unusable(world, how):
        world.home.add(job("A", "2027-01-15"))
        world.run("2027-01-10")
        assert world.reminder("A")
        assert "copy_failed" in world.problems()
        assert "data_missing" not in world.problems()
    world.run()
    assert world.copy.read_bytes() == world.data.read_bytes()


def kept(world: World) -> list[bytes]:
    return [p.read_bytes() for p in world.copy.parent.glob("data-aufbewahrt-*.json")]


@pytest.mark.parametrize("target", ["folder", "file"])
def test_copy_that_could_not_be_looked_at_is_kept(world: World, target: str) -> None:
    world.copy.parent.mkdir()
    world.copy.write_text("older")
    with shut(world.copy.parent if target == "folder" else world.copy):
        world.home.add(job("A"))
        world.run()
    world.run()
    assert kept(world) == [b"older"]
    assert world.copy.read_bytes() == world.data.read_bytes()


@pytest.mark.parametrize("restarted", [False, True])
def test_older_copy_that_appears_later_is_kept(world: World, restarted: bool) -> None:
    world.home.add(job("A"))
    world.copy.parent.write_text("iCloud Drive not ready")
    world.run()
    world.copy.parent.unlink()
    world.copy.parent.mkdir()
    world.copy.write_text("from before")
    if restarted:
        world.restart()
    world.run()
    assert kept(world) == [b"from before"]
    assert world.copy.read_bytes() == world.data.read_bytes()
    assert "copy_kept" in world.problems()


def test_own_copies_are_overwritten_without_keeping_them(world: World) -> None:
    for title in ("A", "B", "C"):
        world.home.add(job(title))
        world.restart().run()
    assert kept(world) == []
