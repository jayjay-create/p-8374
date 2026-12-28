"""The JSON request and answer of the Swift helper.

The malformed requests end before Reminders is touched. The rest runs against real
Apple Reminders and only when asked for, on the Mac:

    HAUSHALT_REAL_REMINDERS=1 uv run pytest tests/integration/test_helper.py

It works in two new throwaway lists and leaves them empty, to be deleted by hand.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from haushalt.bridge import EventKitBridge

HELPER = Path(__file__).resolve().parents[2] / "helper"
pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("swiftc"), reason="needs macOS and swiftc"
)


@pytest.fixture(scope="module")
def helper(tmp_path_factory: pytest.TempPathFactory) -> EventKitBridge:
    target = tmp_path_factory.mktemp("helper") / "haushalt-reminders"
    source, plist = str(HELPER / "reminders.swift"), str(HELPER / "Info.plist")
    command = "swiftc -swift-version 5 -Xlinker -sectcreate -Xlinker __TEXT"
    command += " -Xlinker __info_plist -Xlinker"
    subprocess.run([*command.split(), plist, source, "-o", str(target)], check=True)
    return EventKitBridge(target, timeout=600)


@pytest.mark.parametrize(
    "request_",
    [
        {},
        {"op": "remove_list"},
        {"op": "fetch"},
        {"op": "ensure_list", "list": {"id": None, "title": ""}},
        {"op": "remove", "list_id": "a", "item_id": "b", "marker": "anything"},
        {"op": "remove", "list_id": "a", "item_id": "b", "marker": "haushalt-tool://r/"},
        {"op": "save", "list_id": "a", "marker": "haushalt-tool://r/x"},
    ],
)
def test_malformed_requests_are_refused(helper: EventKitBridge, request_: dict[str, Any]) -> None:
    answer = helper.call(request_)
    assert answer["ok"] is False and answer["error"] == "failed"


@pytest.mark.skipif(
    os.environ.get("HAUSHALT_REAL_REMINDERS") != "1",
    reason="touches real Apple Reminders; set HAUSHALT_REAL_REMINDERS=1",
)
def test_only_an_item_with_matching_list_and_marker_is_written(helper: EventKitBridge) -> None:
    def ok(request: dict[str, Any]) -> dict[str, Any]:
        answer = helper.call(request)
        assert answer["ok"], answer
        return answer

    ok({"op": "request_access"})
    lists = [
        ok({"op": "ensure_list", "list": {"id": None, "title": title}})["list"]["id"]
        for title in ("Haushalt-Prüfung A", "Haushalt-Prüfung B")
    ]
    mark, other = "haushalt-tool://r/r_check", "haushalt-tool://r/r_other"
    item = {"title": "Prüfung", "notes": mark, "due": "2030-01-01T09:00", "completed": False}
    item_id = ok(
        {"op": "save", "list_id": lists[0], "item_id": None, "marker": mark, "item": item}
    )["item_id"]
    for list_id, marker in [(lists[0], other), (lists[1], mark)]:
        for op in ("save", "remove"):
            answer = helper.call(
                {
                    "op": op,
                    "list_id": list_id,
                    "item_id": item_id,
                    "marker": marker,
                    "item": {"title": "verändert"},
                }
            )
            assert answer["error"] == "not_own", answer
    (seen,) = ok({"op": "fetch", "list_id": lists[0]})["items"]
    assert (seen["title"], seen["url"], seen["due"]) == ("Prüfung", mark, "2030-01-01T09:00")
    assert seen["alarm"] == "2030-01-01T09:00"  # without it nothing rings
    later = {"due": "2030-01-08T09:00"}
    ok({"op": "save", "list_id": lists[0], "item_id": item_id, "marker": mark, "item": later})
    (moved,) = ok({"op": "fetch", "list_id": lists[0]})["items"]
    assert (moved["due"], moved["alarm"]) == ("2030-01-08T09:00", "2030-01-08T09:00")
    ok({"op": "remove", "list_id": lists[0], "item_id": item_id, "marker": mark})
    assert ok({"op": "fetch", "list_id": lists[0]})["items"] == []
