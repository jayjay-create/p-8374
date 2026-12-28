"""The HTTP interface: requests and refusals."""

import http.client
import json
import socket
from collections.abc import Iterator
from typing import Any

import pytest

from haushalt import web
from haushalt.web import Server
from tests.serving import serving
from tests.support import World

JOB = {
    "kind": "maintenance",
    "title": "Filter",
    "note": "",
    "first_due": "2027-01-15",
    "every": {"n": 6, "unit": "months"},
    "mode": "after_completion",
    "lead_days": None,
}


@pytest.fixture
def server(world: World) -> Iterator[Server]:
    with serving(world) as server:
        yield server


def request(
    server: Server,
    method: str,
    path: str,
    body: object = None,
    headers: dict[str, str | None] | None = None,
) -> tuple[int, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    sent: dict[str, str | None] = {"Host": server.host}
    content = None
    if method != "GET":
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        sent |= {
            "Origin": f"http://{server.host}",
            "Content-Type": "application/json",
            "X-Haushalt": "1",
            "Content-Length": str(len(content)),
        }
    sent |= headers or {}
    connection.putrequest(method, path, skip_host=True)
    for name, value in sent.items():
        if value is not None:
            connection.putheader(name, value)
    connection.endheaders(content)
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    is_json = response.headers.get_content_type() == "application/json"
    return response.status, json.loads(raw) if is_json else raw


def test_add_read_change_tick_delete(server: Server, world: World) -> None:
    status, wall = request(server, "POST", "/api/entries", JOB)
    assert status == 200 and not wall["empty"]
    entry_id = wall["next"][0]["ref"]["entry"]
    status, entry = request(server, "GET", f"/api/entries/{entry_id}")
    assert (entry["title"], entry["first_due"], entry["lead_days"]) == (
        "Filter",
        "2027-01-15",
        None,
    )
    status, wall = request(server, "PUT", f"/api/entries/{entry_id}", JOB | {"title": "Sieb"})
    assert wall["next"][0]["title"] == "Sieb"
    status, wall = request(server, "POST", "/api/tick", wall["next"][0]["ref"])
    assert wall["next"][0]["due"] == "2027-06-28"
    status, wall = request(server, "DELETE", f"/api/entries/{entry_id}", {})
    assert status == 200 and wall["empty"]


def test_cancel(server: Server) -> None:
    contract = {
        "kind": "cancellation",
        "title": "Strom",
        "contract_end": "2027-12-31",
        "notice": {"n": 3, "unit": "months"},
        "renewal": {"n": 12, "unit": "months"},
    }
    assert request(server, "POST", "/api/preview", contract)[1]["date"] == "2027-09-30"
    wall = request(server, "POST", "/api/entries", contract)[1]
    entry_id = wall["next"][0]["ref"]["entry"]
    status, wall = request(server, "POST", f"/api/entries/{entry_id}/cancel", {})
    assert status == 200 and wall["empty"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Origin": None},
        {"Origin": "http://localhost:8737"},
        {"Host": "evil.example"},
        {"Host": "localhost"},
        {"Host": None},
        {"X-Haushalt": None},
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/x-www-form-urlencoded"},
    ],
)
def test_foreign_writes_are_refused(
    server: Server, world: World, headers: dict[str, str | None]
) -> None:
    status, _ = request(server, "POST", "/api/entries", JOB, headers)
    assert status in (403, 415)
    assert not world.data.exists()


@pytest.mark.parametrize("path", ["/", "/api/wall"])
def test_every_request_needs_the_expected_host(server: Server, path: str) -> None:
    assert request(server, "GET", path)[0] == 200
    assert request(server, "GET", path, headers={"Host": "evil.example"})[0] == 403


def test_invalid_input_names_the_field(server: Server, world: World) -> None:
    status, answer = request(server, "POST", "/api/entries", JOB | {"title": ""})
    assert (status, answer["field"], answer["error"]) == (
        400,
        "title",
        "Bitte einen Namen eingeben.",
    )
    assert not world.data.exists()


@pytest.mark.parametrize(
    ("method", "path", "body", "headers", "status"),
    [
        ("POST", "/api/entries", b"{", None, 400),
        ("POST", "/api/entries", b"[" * 50_000, None, 400),
        ("POST", "/api/entries", b"", None, 400),
        ("POST", "/api/entries", None, {"Content-Length": "70000"}, 413),
        ("POST", "/api/entries", JOB, {"Content-Length": "-1"}, 411),
        ("POST", "/api/tick", {"entry": 1}, None, 400),
        ("POST", "/api/nothing", {}, None, 404),
        ("GET", "/api/entries/e_none", None, None, 404),
        ("PUT", "/api/entries/e_none", JOB, None, 404),
        ("DELETE", "/api/entries/e_none", {}, None, 404),
        ("GET", "/../haushalt/web.py", None, None, 404),
    ],
)
def test_wrong_requests(
    server: Server,
    world: World,
    method: str,
    path: str,
    body: object,
    headers: dict[str, str | None] | None,
    status: int,
) -> None:
    assert request(server, method, path, body, headers)[0] == status
    assert not world.data.exists()


def test_unreadable_data_refuses_writes_in_german(server: Server, world: World) -> None:
    world.data.write_text("{")
    status, answer = request(server, "POST", "/api/entries", JOB)
    assert status == 409 and "nicht lesbar" in answer["error"]
    assert world.data.read_text() == "{"


CONTRACT = {
    "kind": "cancellation",
    "title": "Strom",
    "contract_end": "2027-12-31",
    "notice": {"n": 3, "unit": "months"},
    "renewal": {"n": 12, "unit": "months"},
}


def preview_of_stored(server: Server, entry_id: str, **changes: object) -> str:
    status, answer = request(
        server, "POST", "/api/preview", CONTRACT | {"entry": entry_id} | changes
    )
    assert status == 200, answer
    return str(answer["text"])


@pytest.mark.parametrize("renewal", [{"n": 12, "unit": "months"}, None])
def test_preview_of_a_ticked_contract_does_not_name_the_decided_deadline(
    server: Server, renewal: object
) -> None:
    wall = request(server, "POST", "/api/entries", CONTRACT | {"renewal": renewal})[1]
    ref = wall["next"][0]["ref"]
    request(server, "POST", "/api/tick", ref)
    text = preview_of_stored(server, ref["entry"], renewal=renewal)
    assert "30.09.2027" not in text
    assert text == ("Kündigen bis 30.09.2028." if renewal else "Kein offener Termin mehr.")


def test_preview_of_a_missed_contract_without_renewal(server: Server, world: World) -> None:
    single = CONTRACT | {"renewal": None}
    wall = request(server, "POST", "/api/entries", single)[1]
    entry_id = wall["next"][0]["ref"]["entry"]
    world.clock.set("2027-10-05")
    assert preview_of_stored(server, entry_id, renewal=None) == "Frist verpasst: 30.09.2027."


def test_answers_tells_this_program_from_nothing_and_from_another(server: Server) -> None:
    assert web.answers(server.server_address[1])
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        assert not web.answers(other.getsockname()[1], timeout=0.2)  # takes, says nothing
        free = other.getsockname()[1]
    assert not web.answers(free, timeout=0.2)
