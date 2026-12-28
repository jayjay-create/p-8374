"""The page and its HTTP interface, on 127.0.0.1 only."""

import http.client
import json
import logging
import re
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from haushalt.household import CannotSave, Household, NotFound, Ref
from haushalt.model import Invalid, parse_draft

PAGE = Path(__file__).parent / "page"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
CUSTOM_HEADER = "X-Haushalt"
MAX_BODY = 64 * 1024
ENTRY = re.compile(r"/api/entries/([0-9a-z_]+)(/cancel)?")
NOT_FOUND = "Diesen Eintrag gibt es nicht mehr."


def answers(port: int, timeout: float = 2) -> bool:
    """Whether this program's page is what answers on the port."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/api/wall")
        response = connection.getresponse()
        return response.status == HTTPStatus.OK and "months" in json.loads(response.read())
    except OSError, http.client.HTTPException, ValueError, TypeError:
        return False
    finally:
        connection.close()


class Refused(Exception):
    def __init__(self, status: HTTPStatus, message: str, field: str = "") -> None:
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, household: Household, changed: Callable[[], None]) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.household = household
        self.changed = changed

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.server_address[1]}"


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 10  # a client that stops sending does not hold a thread

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_POST(self) -> None:
        self._answer(self._write)

    def do_PUT(self) -> None:
        self._answer(self._write)

    def do_DELETE(self) -> None:
        self._answer(self._write)

    def _answer(self, handle: Callable[[], None]) -> None:
        try:
            if self.headers.get_all("Host") != [self.server.host]:
                raise Refused(HTTPStatus.FORBIDDEN, "Unerwarteter Host.")
            handle()
        except Refused as refused:
            self._json({"error": refused.message, "field": refused.field}, refused.status)
        except Invalid as invalid:
            self._json({"error": invalid.message, "field": invalid.field}, HTTPStatus.BAD_REQUEST)
        except NotFound:
            self._json({"error": NOT_FOUND, "field": ""}, HTTPStatus.NOT_FOUND)
        except CannotSave as error:
            self._json({"error": str(error), "field": ""}, HTTPStatus.CONFLICT)
        except ConnectionError, TimeoutError:
            self.close_connection = True
        except Exception:
            logging.getLogger("haushalt").exception("request failed")
            message = "Im Programm ist ein Fehler aufgetreten."
            self._json({"error": message, "field": ""}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _send(self, content: bytes, kind: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, value: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        content = json.dumps(value, ensure_ascii=False).encode()
        self._send(content, "application/json; charset=utf-8", status)

    def _get(self) -> None:
        if self.path in FILES:
            name, kind = FILES[self.path]
            self._send((PAGE / name).read_bytes(), kind)
        elif self.path == "/api/wall":
            self._json(self.server.household.wall())
        elif (match := ENTRY.fullmatch(self.path)) and not match[2]:
            self._json(self.server.household.entry(match[1]))
        else:
            raise Refused(HTTPStatus.NOT_FOUND, "Nicht gefunden.")

    def _body(self) -> Any:
        """The JSON body of a write, after the checks that keep other web pages out."""
        if (
            self.headers.get("Origin") != f"http://{self.server.host}"
            or self.headers.get(CUSTOM_HEADER) != "1"
        ):
            raise Refused(HTTPStatus.FORBIDDEN, "Diese Anfrage ist nicht erlaubt.")
        if self.headers.get_content_type() != "application/json":
            raise Refused(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Erwartet wird JSON.")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,9}", length):
            raise Refused(HTTPStatus.LENGTH_REQUIRED, "Die Länge der Eingabe fehlt.")
        if int(length) > MAX_BODY:
            self.close_connection = True
            raise Refused(HTTPStatus.CONTENT_TOO_LARGE, "Die Eingabe ist zu groß.")
        content = self.rfile.read(int(length))
        try:
            return json.loads(content) if content else None
        except ValueError, RecursionError:
            raise Refused(HTTPStatus.BAD_REQUEST, "Die Eingabe ist nicht lesbar.") from None

    def _write(self) -> None:
        body = self._body()
        household = self.server.household
        match = ENTRY.fullmatch(self.path)
        route = (self.command, self.path)
        if route == ("POST", "/api/preview"):
            draft = parse_draft(body)
            entry_id = body.get("entry")
            if not isinstance(entry_id, str | None):
                raise Refused(HTTPStatus.BAD_REQUEST, "Die Eingabe ist nicht lesbar.")
            self._json(household.preview(draft, entry_id))
            return
        if route == ("POST", "/api/tick"):
            result = household.tick(_ref(body))
        elif route == ("POST", "/api/entries"):
            result = household.add(parse_draft(body))
        elif match and self.command == "PUT" and not match[2]:
            draft = parse_draft(body)
            shown = body.get("shown_due")
            result = household.change(match[1], draft, shown)
        elif match and self.command == "POST" and match[2]:
            result = household.cancel(match[1])
        elif match and self.command == "DELETE" and not match[2]:
            result = household.delete(match[1])
        else:
            raise Refused(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
        self.server.changed()
        self._json(result)


def _ref(body: object) -> Ref:
    if isinstance(body, dict):
        entry, key = body.get("entry"), body.get("key")
        if isinstance(entry, str) and isinstance(key, str):
            return Ref(entry, key)
    raise Refused(HTTPStatus.BAD_REQUEST, "Die Eingabe ist nicht lesbar.")
