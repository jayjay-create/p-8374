"""The real server on a free port, over a World."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from haushalt.web import Server
from tests.support import World


@contextmanager
def serving(world: World) -> Iterator[Server]:
    server = Server(0, world.home, lambda: None)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
