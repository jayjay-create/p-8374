"""JSON in, JSON out: the way to Apple Reminders, and a stand-in for it.

Requests: ensure_list, fetch, save, remove, request_access. An answer is
{"ok": true, ...} or {"ok": false, "error": code, "message": text}.
"""

import copy
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Protocol

Answer = dict[str, Any]


class Bridge(Protocol):
    def call(self, request: dict[str, Any]) -> Answer: ...


def _error(code: str, message: str = "") -> Answer:
    return {"ok": False, "error": code, "message": message}


class EventKitBridge:
    """Runs the Swift helper once per request."""

    def __init__(self, helper: Path, timeout: float = 60) -> None:
        self.helper = helper
        self.timeout = timeout

    def call(self, request: dict[str, Any]) -> Answer:
        try:
            # The program is the built helper, never input; the request goes to stdin, no shell.
            done = subprocess.run(  # nosemgrep: python.django.security.injection.command.subprocess-injection.subprocess-injection  # noqa: E501
                [str(self.helper)],
                input=json.dumps(request),
                capture_output=True,
                encoding="utf-8",
                timeout=self.timeout,
                check=False,
            )
            answer = json.loads(done.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            return _error("failed", str(error))
        if not isinstance(answer, dict):
            return _error("failed", "unreadable answer")
        return answer


class FakeBridge:
    """A stand-in that refuses the same writes as the helper.

    With a path, the state lives in that file and may be edited by hand to play the iPhone.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.access = "ok"  # or "denied", "failed"
        self.icloud = True
        self.lists: dict[str, str] = {}
        self.items: dict[str, dict[str, Any]] = {}
        self.writes = 0
        self.crash_after: int | None = None
        self._next = 0
        if path is not None and not path.exists():
            self._store()

    def _load(self) -> None:
        if self.path is None:
            return
        state = json.loads(self.path.read_text("utf-8"))
        self.access, self.icloud = state["access"], state["icloud"]
        self.lists, self.items, self._next = state["lists"], state["items"], state["next"]

    def _store(self) -> None:
        if self.path is None:
            return
        state = {
            "access": self.access,
            "icloud": self.icloud,
            "lists": self.lists,
            "items": self.items,
            "next": self._next,
        }
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        os.replace(temp, self.path)

    def _new_id(self, prefix: str) -> str:
        self._next += 1
        return f"{prefix}{self._next}"

    def add_list(self, title: str) -> str:
        list_id = self._new_id("list")
        self.lists[list_id] = title
        self._store()
        return list_id

    def add_item(self, list_id: str, title: str, **fields: Any) -> str:
        item_id = self._new_id("item")
        self.items[item_id] = {
            "list_id": list_id,
            "title": title,
            "notes": "",
            "url": None,
            "due": None,
            "completed": False,
            "completed_on": None,
        } | fields
        self._store()
        return item_id

    def call(self, request: dict[str, Any]) -> Answer:
        self._load()
        answer = self._answer(json.loads(json.dumps(request)))
        self._store()
        return answer

    def _answer(self, request: dict[str, Any]) -> Answer:
        if self.access != "ok":
            return _error(self.access)
        op = request["op"]
        if op == "request_access":
            return {"ok": True}
        if op == "ensure_list":
            wanted = request["list"]
            if wanted["id"] in self.lists:
                return {"ok": True, "list": {"id": wanted["id"]}}
            if not self.icloud:
                return _error("no_icloud")
            return {"ok": True, "list": {"id": self.add_list(wanted["title"])}}
        list_id = request["list_id"]
        if list_id not in self.lists:
            return _error("not_found", "list")
        if op == "fetch":
            found = [
                copy.deepcopy(item) | {"item_id": item_id}
                for item_id, item in self.items.items()
                if item["list_id"] == list_id
            ]
            return {"ok": True, "items": found}
        item_id, mark = request["item_id"], request["marker"]
        if item_id is not None:
            item = self.items.get(item_id)
            if item is None:
                return _error("not_found", "item")
            last = (item["notes"] or "").rstrip().split("\n")[-1].strip()
            if item["list_id"] != list_id or mark not in (item["url"], last):
                return _error("not_own")
        self._write()
        if op == "remove":
            del self.items[item_id]
            return {"ok": True}
        fields = request["item"]
        if item_id is None:
            item_id = self.add_item(list_id, "", url=mark)
        self.items[item_id].update(fields)
        return {"ok": True, "item_id": item_id}

    def _write(self) -> None:
        if self.crash_after is not None and self.writes >= self.crash_after:
            raise Crash
        self.writes += 1


class Crash(BaseException):
    """The stand-in's way of ending the process in the middle of a run."""
