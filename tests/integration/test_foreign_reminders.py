"""The tool never changes or removes a reminder that is not its own (Bridge.call, FakeBridge)."""

import copy
import json
import random
from typing import Any

import pytest

from haushalt.bridge import Crash, FakeBridge
from haushalt.household import CannotSave, Ref
from haushalt.model import Draft
from tests.support import World, contract, job

ACTIONS = [
    "add",
    "add",
    "change",
    "tick",
    "phone",
    "delete",
    "cancel",
    "run",
    "run",
    "day",
    "crash",
    "access",
    "lose_item",
]


def seed_foreign(world: World) -> dict[str, dict[str, Any]]:
    """Foreign reminders in other lists and unmarked or unknown ones in the tool's own."""
    world.run()  # creates the tool's list
    (own_list,) = world.bridge.lists
    marker = "haushalt-tool://r/r_unknown"
    groceries = world.bridge.add_list("Einkauf")
    namesake = world.bridge.add_list("Haushalt")
    ids = [
        world.bridge.add_item(groceries, "Filter: fällig am 15.01.2027", due="2027-01-15T09:00"),
        world.bridge.add_item(groceries, "markiert", url=marker, notes=marker),
        world.bridge.add_item(namesake, "Strom: kündigen bis 30.09.2027"),
        world.bridge.add_item(own_list, "von Hand", notes="Milch"),
        world.bridge.add_item(own_list, "Filter: fällig am 15.01.2027"),
        world.bridge.add_item(own_list, "unbekannte Kennung", url=marker, notes=marker),
        world.bridge.add_item(own_list, "erledigt", completed=True, completed_on="2026-12-01"),
    ]
    return {i: copy.deepcopy(world.bridge.items[i]) for i in ids}


def assert_untouched(world: World, foreign: dict[str, dict[str, Any]]) -> None:
    assert {i: world.bridge.items.get(i) for i in foreign} == foreign


@pytest.mark.parametrize("seed", range(40))
def test_foreign_reminders_unchanged_under_any_sequence(world: World, seed: int) -> None:
    rng = random.Random(seed)
    foreign = seed_foreign(world)
    today = 0
    for step in range(60):
        action = rng.choice(ACTIONS)
        entries = list(json.loads(world.data.read_text())["entries"])
        drafts: list[Draft] = [
            job(f"J{step}", "2027-01-15"),
            contract(f"C{step}"),
            contract(f"M{step}", lead=700),
        ]
        draft = rng.choice(drafts)
        try:
            if action == "add":
                world.home.add(draft)
            elif action == "change" and entries:
                world.home.change(rng.choice(entries), draft)
            elif action == "tick" and world.marks():
                world.home.tick(Ref(**rng.choice(world.marks())["ref"]))
            elif action == "phone" and (mine := world.reminders()):
                item = rng.choice(mine)
                if item["url"].endswith("r_unknown") is False:
                    item["completed"], item["completed_on"] = True, str(world.clock.now().date())
            elif action == "delete" and entries:
                world.home.delete(rng.choice(entries))
            elif action == "cancel" and entries:
                world.home.cancel(rng.choice(entries))
            elif action == "run":
                world.run()
            elif action == "day":
                today += rng.randint(1, 120)
                day = world.clock.now().date().toordinal() + rng.randint(1, 120)
                world.clock.set(str(world.clock.now().date().fromordinal(day)))
            elif action == "crash":
                world.bridge.crash_after = world.bridge.writes + rng.randint(0, 2)
                try:
                    world.run()
                except Crash:
                    world.restart()
                finally:
                    world.bridge.crash_after = None
            elif action == "access":
                world.bridge.access = rng.choice(["ok", "denied", "failed"])
            elif action == "lose_item" and (mine := world.own_items()):
                lost = rng.choice(mine)
                key = next(k for k, v in world.bridge.items.items() if v is lost)
                if key not in foreign:
                    del world.bridge.items[key]
        except Exception as error:
            # A draft of another kind or an entry without that action is refused.
            assert type(error).__name__ in ("Invalid", "NotFound"), error
            assert not isinstance(error, CannotSave)
        assert_untouched(world, foreign)
    world.bridge.access = "ok"
    for _ in range(3):
        world.run()
    assert_untouched(world, foreign)


def test_entries_deleted_leave_only_foreign_reminders(world: World) -> None:
    foreign = seed_foreign(world)
    world.home.add(job(first="2027-01-15"))
    world.home.add(contract())
    world.run("2027-01-10")
    world.tick_on_phone("Filter", "2027-01-10")
    world.run("2027-08-01")
    for title in ("Filter", "Strom"):
        world.home.delete(world.entry_id(title))
    world.run()
    titles = [i["title"] for k, i in world.bridge.items.items() if k not in foreign]
    assert all(t.startswith("Haushalt läuft") for t in titles)
    assert_untouched(world, foreign)


def test_delete_is_done_later_when_reminders_is_unreachable(world: World) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    world.tick("2027-01-15")
    world.run("2027-07-05")
    assert len(world.reminders("Filter")) == len(world.reminders("Filter", done=True)) == 1
    world.bridge.access = "failed"
    world.home.delete(world.entry_id("Filter"))
    world.run()
    assert "reminders_failed" in world.problems()
    assert len(world.reminders("Filter")) == 1
    world.restart()
    world.bridge.access = "ok"
    world.run()
    assert world.reminders("Filter") == world.reminders("Filter", done=True) == []


@pytest.mark.parametrize("completed", [False, True])
def test_of_two_items_with_one_marker_neither_is_touched(world: World, completed: bool) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    (list_id,) = world.bridge.lists
    original = world.reminder("Filter")
    twin = world.bridge.add_item(
        list_id,
        "Kopie",
        url=original["url"],
        notes=original["notes"],
        completed=completed,
        completed_on="2027-01-10" if completed else None,
    )
    pair = [original, world.bridge.items[twin]]
    before = copy.deepcopy(pair)
    world.run("2027-01-12")
    # A completed one counts as the tick.
    assert world.due_dates() == (["2027-07-10"] if completed else ["2027-01-15"])
    world.home.change(world.entry_id("Filter"), job("Neu", "2027-01-15"))
    world.run()
    assert pair == before
    assert "duplicate" in world.problems()
    world.home.delete(world.entry_id("Neu"))
    world.run()
    world.run()
    assert pair == before
    assert all(any(item is v for v in world.bridge.items.values()) for item in pair)


@pytest.mark.parametrize("name", ["Haushalt", "Meine Liste"])
def test_lost_list_is_replaced_and_none_adopted(world: World, name: str) -> None:
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    (old,) = world.bridge.lists
    other = world.bridge.add_list(name)
    moved = world.reminder("Filter")
    moved["list_id"] = other  # carries a marker of the tool
    before = copy.deepcopy(moved)
    del world.bridge.lists[old]
    for key, item in list(world.bridge.items.items()):
        if item["list_id"] == old:
            del world.bridge.items[key]

    for _ in range(3):
        world.run()
    new = json.loads(world.data.read_text())["list"]["id"]
    assert new not in (old, other)
    assert world.bridge.lists[new] == "Haushalt"
    assert moved == before
    assert [r["list_id"] for r in world.reminders("Filter")] == [other, new]


def test_no_icloud_account_is_reported_and_no_list_made(world: World) -> None:
    world.bridge.icloud = False
    world.run()
    assert world.bridge.lists == {}
    assert "no_icloud" in world.problems()


def test_without_access_actions_are_stored_and_the_problem_reported(world: World) -> None:
    world.bridge.access = "denied"
    world.home.add(job(first="2027-01-15"))
    world.run("2027-01-10")
    assert "reminders_denied" in world.problems()
    world.tick("2027-01-15")
    assert world.due_dates() == ["2027-07-10"]
    world.home.delete(world.entry_id("Filter"))
    assert world.marks() == []
    world.bridge.access = "ok"
    world.run()
    assert world.problems() == set()


def test_page_change_during_a_run_is_not_lost(world: World) -> None:
    world.home.add(job("A", "2027-01-15"))
    world.clock.set("2027-01-10")
    real = world.bridge.call

    def call(request: dict[str, Any]) -> dict[str, Any]:
        if request["op"] == "save" and "A:" in str(request):
            world.home.delete(world.entry_id("A"))
        return real(request)

    world.bridge.call = call  # type: ignore[method-assign]
    world.run()
    world.bridge.call = real  # type: ignore[method-assign]
    world.run()
    assert world.reminders("A:") == []


@pytest.mark.parametrize("writes", [0, 1, 2])
def test_crash_between_writes_leaves_no_duplicate(world: World, writes: int) -> None:
    world.home.add(job("A", "2027-01-15"))
    world.home.add(job("B", "2027-01-15"))
    world.clock.set("2027-01-10")
    world.bridge.crash_after = writes
    with pytest.raises(Crash):
        world.run()
    world.bridge.crash_after = None
    world.restart().run()
    world.run()
    assert len(world.own_items()) == 3  # two entries and the monthly reminder


def test_stand_in_refuses_what_the_helper_refuses() -> None:
    bridge = FakeBridge()
    mine, other = bridge.add_list("Haushalt"), bridge.add_list("Einkauf")
    mark = "haushalt-tool://r/r_1"
    foreign = bridge.add_item(mine, "Milch")
    elsewhere = bridge.add_item(other, "x", url=mark)
    for op in ("save", "remove"):
        for list_id, item_id in [(mine, foreign), (mine, elsewhere)]:
            answer = bridge.call(
                {
                    "op": op,
                    "list_id": list_id,
                    "item_id": item_id,
                    "marker": mark,
                    "item": {"title": "neu"},
                }
            )
            assert answer["error"] == "not_own"
    assert [bridge.items[foreign]["title"], bridge.items[elsewhere]["title"]] == ["Milch", "x"]


def test_tick_on_the_phone_between_reading_and_writing_survives(world: World) -> None:
    world.home.add(job("A", "2027-01-15"))
    world.run("2027-01-10")
    world.home.change(world.entry_id("A"), job("B", "2027-01-15"))  # the run rewrites the title
    real = world.bridge.call

    def call(request: dict[str, Any]) -> dict[str, Any]:
        if request["op"] == "save" and "B:" in str(request):
            world.tick_on_phone("A:", "2027-01-10")
        return real(request)

    world.bridge.call = call  # type: ignore[method-assign]
    world.run()
    world.bridge.call = real  # type: ignore[method-assign]
    assert world.reminders("B:", done=True)
    world.run()
    assert world.due_dates() == ["2027-07-10"]
