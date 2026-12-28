"""The page in a real browser, over the real server, the stand-in and a set clock."""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from haushalt.web import Server
from tests.serving import serving
from tests.support import World, contract, job

RED, YELLOW, MUTED = "rgb(229, 72, 77)", "rgb(242, 179, 61)", "rgb(38, 46, 58)"


@pytest.fixture
def server(world: World) -> Iterator[Server]:
    with serving(world) as server:
        yield server


def show(page: Page, server: Server) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_viewport_size({"width": 1300, "height": 900})
    page.goto(f"http://{server.host}/")
    page.wait_for_load_state("networkidle")
    assert errors == []


def test_first_entry_button_and_add(page: Page, server: Server, world: World) -> None:
    show(page, server)
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()
    page.get_by_label("Art").select_option("cancellation")
    page.get_by_label("Name").fill("Strom")
    page.get_by_label("Termin (Vertragsende)").fill("2027-12-31")
    expect(page.locator("#preview")).to_have_text("Kündigen bis 30.09.2027.")
    assert not world.data.exists()  # the date is shown before saving
    page.get_by_role("button", name="Speichern").click()
    expect(page.locator("#panel")).to_be_hidden()
    expect(page.locator("#tiles .tile")).to_contain_text(["Strom"])


def test_invalid_input_is_shown_at_the_field(page: Page, server: Server, world: World) -> None:
    show(page, server)
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()
    page.get_by_role("button", name="Speichern").click()
    expect(page.locator('.error[data-for="title"]')).to_have_text("Bitte einen Namen eingeben.")
    assert not world.data.exists()


def test_edit_form_is_filled_and_saves(page: Page, server: Server, world: World) -> None:
    world.home.add(job("Filter", every=(4, "weeks"), mode="fixed", lead=9, note="Typ G4\nKeller"))
    world.home.add(contract("Strom", renewal=None))
    show(page, server)
    page.locator("#tiles .tile", has_text="Filter").click()
    panel = page.locator("#panel")
    expect(panel.get_by_label("Name")).to_have_value("Filter")
    expect(panel.get_by_label("Termin", exact=True)).to_have_value("2027-01-15")
    expect(panel.get_by_label("Anzahl", exact=True)).to_have_value("4")
    expect(panel.get_by_label("Einheit", exact=True)).to_have_value("weeks")
    expect(panel.get_by_label("Gezählt")).to_have_value("fixed")
    expect(panel.get_by_label("Erste Erinnerung")).to_have_value("9")
    expect(panel.get_by_label("Notiz")).to_have_value("Typ G4\nKeller")
    panel.get_by_label("Name").fill("Sieb")
    panel.get_by_role("button", name="Speichern").click()
    expect(panel).to_be_hidden()
    expect(page.locator("#tiles .tile").first).to_contain_text("Sieb")

    page.locator("#tiles .tile", has_text="Strom").click()
    expect(panel.get_by_label("Termin (Vertragsende)")).to_have_value("2027-12-31")
    expect(panel.get_by_label("Verlängert sich automatisch")).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()


def test_edit_form_keeps_notice_and_renewal(page: Page, server: Server, world: World) -> None:
    # Numbers and units that differ from what an empty form starts with.
    world.home.add(contract("Strom", notice=(6, "weeks"), renewal=(2, "years")))
    show(page, server)
    page.locator("#tiles .tile", has_text="Strom").click()
    panel = page.locator("#panel")
    expect(panel.get_by_label("Anzahl der Frist")).to_have_value("6")
    expect(panel.get_by_label("Einheit der Frist")).to_have_value("weeks")
    expect(panel.get_by_label("Verlängert sich automatisch")).to_be_checked()
    expect(panel.get_by_label("Anzahl der Verlängerung")).to_have_value("2")
    expect(panel.get_by_label("Einheit der Verlängerung")).to_have_value("years")
    panel.get_by_label("Notiz").fill("Kundennummer 7")
    panel.get_by_role("button", name="Speichern").click()
    expect(panel).to_be_hidden()
    stored = world.stored("Strom")
    assert (stored["notice"], stored["renewal"], stored["note"]) == (
        [6, "weeks"],
        [2, "years"],
        "Kundennummer 7",
    )


def test_preview_in_the_edit_form_honours_ticks(page: Page, server: Server, world: World) -> None:
    world.home.add(contract("Strom"))
    world.tick("2027-09-30")
    show(page, server)
    page.locator("#tiles .tile", has_text="Strom").click()
    expect(page.locator("#preview")).to_have_text("Kündigen bis 30.09.2028.")


def test_planner_months_colours_and_no_movement(page: Page, server: Server, world: World) -> None:
    for title, first in [("Rot", "2026-10-05"), ("Gelb", "2027-01-11"), ("Still", "2027-01-12")]:
        world.home.add(job(title, first))
    show(page, server)
    months = page.locator("#planner .month")
    expect(months).to_have_count(12)
    expect(months.first).to_have_text("Dezember 2026")
    expect(months.last).to_have_text("November 2027")
    expect(page.locator(".today")).to_have_count(1)
    for title, colour in [("Rot", RED), ("Gelb", YELLOW), ("Still", MUTED)]:
        day = page.locator("#planner .entry", has_text=title).locator(".day")
        expect(day).to_have_css("background-color", colour)
    moving = page.evaluate(
        """() => document.getAnimations().length + [...document.querySelectorAll('*')].filter(
          (n) => getComputedStyle(n).animationName !== 'none'
              || getComputedStyle(n).transitionDuration !== '0s').length"""
    )
    assert moving == 0


def test_entries_of_one_month_do_not_overlap_and_end_is_flipped(
    page: Page, server: Server, world: World
) -> None:
    for number in range(4):
        world.home.add(job(f"Gleicher Tag {number}", "2027-01-31"))
    show(page, server)
    boxes = [page.locator("#planner .entry").nth(n).bounding_box() for n in range(4)]
    tops = [b["y"] for b in boxes if b]
    assert len(set(tops)) == 4
    days = page.locator("#planner .days").nth(1).bounding_box()
    assert days
    assert all(b and b["x"] + b["width"] <= days["x"] + days["width"] + 1 for b in boxes)


def test_far_entries_are_listed_and_changeable(page: Page, server: Server, world: World) -> None:
    world.home.add(job("Fern", "2028-06-01"))
    show(page, server)
    page.get_by_role("button", name="01.06.2028 · Fern").click()
    page.locator("#panel").get_by_label("Notiz").fill("geändert")
    page.get_by_role("button", name="Speichern").click()
    expect(page.locator("#panel")).to_be_hidden()
    assert world.stored("Fern")["note"] == "geändert"


def test_tick_delete_and_cancel_from_the_panel(page: Page, server: Server, world: World) -> None:
    world.home.add(job("Filter", "2027-01-15"))
    world.home.add(contract("Strom"))
    show(page, server)
    tile = page.locator("#tiles .tile", has_text="Filter")
    tile.click()
    page.get_by_role("button", name="Abhaken").click()
    expect(tile).to_contain_text("in 182 Tagen")
    tile.click()
    page.get_by_role("button", name="Löschen").click()
    assert world.stored("Filter")  # asked once more first
    page.get_by_role("button", name="Wirklich löschen?").click()
    expect(tile).to_have_count(0)
    page.locator("#tiles .tile", has_text="Strom").click()
    page.get_by_role("button", name="Gekündigt").click()
    page.get_by_role("button", name="Wirklich gekündigt?").click()
    expect(page.locator("#empty")).to_be_visible()


def test_missing_access_and_failed_copy_are_shown(page: Page, server: Server, world: World) -> None:
    world.bridge.access = "denied"
    world.icloud.rmdir()
    world.home.add(job())
    world.run()
    show(page, server)
    expect(page.locator("#problems")).to_contain_text("Kein Zugriff auf Erinnerungen")
    expect(page.locator("#problems")).to_contain_text("Kopie nach iCloud Drive ist fehlgeschlagen")


def test_markup_in_names_is_shown_as_text(page: Page, server: Server, world: World) -> None:
    name = "<img src=x onerror=alert(1)>"
    world.home.add(job(name, "2027-01-11", note="<script>alert(2)</script>"))
    show(page, server)
    expect(page.locator("#tiles .tile")).to_contain_text(name)
    expect(page.locator("img")).to_have_count(0)
