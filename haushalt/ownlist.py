"""The tool's own list: the only holder of the bridge.

A reminder is the tool's own only if it is in the tool's list, carries the marker and its
id is in the ledger. No operation here can name anything else.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from haushalt.bridge import Bridge

LIST_TITLE = "Haushalt"
MARKER = "haushalt-tool://r/"
_MARKER = re.compile(re.escape(MARKER) + r"([0-9a-z_]+)")


class RemindersError(Exception):
    code = "reminders_failed"


class Denied(RemindersError):
    code = "reminders_denied"


class NoICloud(RemindersError):
    code = "no_icloud"


@dataclass(frozen=True)
class Seen:
    item_id: str
    title: str
    note: str  # without the marker line
    due: datetime | None
    completed: bool
    completed_on: date | None


@dataclass(frozen=True)
class Content:
    title: str
    note: str
    due: datetime


@dataclass(frozen=True)
class Create:
    rid: str
    content: Content


@dataclass(frozen=True)
class Update:
    rid: str
    content: Content


@dataclass(frozen=True)
class Complete:
    rid: str


@dataclass(frozen=True)
class Delete:
    rid: str


Op = Create | Update | Complete | Delete


def marker(rid: str) -> str:
    return MARKER + rid


def _split(url: object, notes: str) -> tuple[str | None, str]:
    """The id the item carries, and its notes without the marker line."""
    text = notes.replace("\r\n", "\n").rstrip()
    head, _, last = text.rpartition("\n")
    in_notes = _MARKER.fullmatch(last.strip())
    in_url = _MARKER.fullmatch(url) if isinstance(url, str) else None
    if in_notes:
        text = head.rstrip()
    ids = {m.group(1) for m in (in_url, in_notes) if m}
    return (ids.pop() if len(ids) == 1 else None), text


class OwnList:
    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge
        self._list_id: str | None = None
        self._seen: dict[str, list[Seen]] = {}

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        answer = self._bridge.call(request)
        if answer.get("ok") is True:
            return answer
        error = {"denied": Denied, "no_icloud": NoICloud}.get(str(answer.get("error")))
        raise (error or RemindersError)(f"{answer.get('error')}: {answer.get('message', '')}")

    def ensure(self, list_id: str | None) -> str:
        """The stored list, or a new one. Never adopts a list by name or content."""
        answer = self._call({"op": "ensure_list", "list": {"id": list_id, "title": LIST_TITLE}})
        try:
            return str(answer["list"]["id"])
        except (KeyError, TypeError) as error:
            raise RemindersError("unreadable answer") from error

    def fetch(self, list_id: str, known: set[str]) -> dict[str, list[Seen]]:
        answer = self._call({"op": "fetch", "list_id": list_id})
        found: dict[str, list[Seen]] = {}
        try:
            for item in answer["items"]:
                if item["list_id"] != list_id:
                    continue
                rid, note = _split(item.get("url"), item.get("notes") or "")
                if rid is None or rid not in known:
                    continue
                due, done_on = item.get("due"), item.get("completed_on")
                found.setdefault(rid, []).append(
                    Seen(
                        str(item["item_id"]),
                        item.get("title") or "",
                        note,
                        datetime.fromisoformat(due) if due else None,
                        bool(item["completed"]),
                        date.fromisoformat(done_on) if done_on else None,
                    )
                )
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise RemindersError("unreadable answer") from error
        self._list_id, self._seen = list_id, found
        return found

    def apply(self, ops: Sequence[Op]) -> list[bool]:
        """One result per operation. Items that are not exactly one own item are not touched."""
        results = []
        for op in ops:
            try:
                results.append(self._apply(op))
            except Denied:
                raise
            except RemindersError:
                results.append(False)
        return results

    def _apply(self, op: Op) -> bool:
        items = self._seen.get(op.rid, [])
        if self._list_id is None or len(items) != (0 if isinstance(op, Create) else 1):
            return False
        request: dict[str, Any] = {
            "op": "save",
            "list_id": self._list_id,
            "item_id": items[0].item_id if items else None,
            "marker": marker(op.rid),
        }
        if isinstance(op, Delete):
            request["op"] = "remove"
        elif isinstance(op, Complete):
            request["item"] = {"completed": True}
        else:
            content = op.content
            notes = f"{content.note}\n{marker(op.rid)}" if content.note else marker(op.rid)
            request["item"] = {
                "title": content.title,
                "notes": notes,
                "due": content.due.isoformat(timespec="minutes"),
            }
            # "completed" is left alone: a tick made since the list was read must survive.
        self._call(request)
        return True
