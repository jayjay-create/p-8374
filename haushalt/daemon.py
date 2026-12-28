"""The one process: serves the page and reminds, every 5 minutes and right after a change."""

import logging
import threading
import time
from pathlib import Path

from haushalt.bridge import Bridge, EventKitBridge, FakeBridge
from haushalt.household import Household, SystemClock
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store
from haushalt.web import Server

PORT = 8737
EVERY = 300.0


def data_folder(home: Path) -> Path:
    return home / "Library" / "Application Support" / "Haushalt"


def icloud_root(home: Path) -> Path:
    return home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"


def helper_path(home: Path) -> Path:
    return data_folder(home) / "haushalt-reminders"


def household(data: Path, icloud: Path, bridge: Bridge) -> Household:
    return Household(Store(data), OwnList(bridge), Backup(icloud), SystemClock())


def loop(home: Household, wake: threading.Event) -> None:
    while True:
        wake.clear()  # before the run: a change during it brings another one
        home.run()
        # Wall-clock time in short slices, so a run follows soon after the Mac wakes.
        deadline = time.time() + EVERY
        while time.time() < deadline and not wake.wait(5):
            pass


def serve(home: Household, port: int) -> None:
    wake = threading.Event()
    server = Server(port, home, wake.set)
    threading.Thread(target=loop, args=(home, wake), daemon=True).start()
    logging.getLogger("haushalt").info("page at http://%s/", server.host)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def serve_real(port: int = PORT) -> None:
    user = Path.home()
    helper = helper_path(user)
    # Asked from here, too, macOS grants access to the process that will use it.
    threading.Thread(
        target=lambda: EventKitBridge(helper, timeout=600).call({"op": "request_access"}),
        daemon=True,
    ).start()
    home = household(data_folder(user) / "data.json", icloud_root(user), EventKitBridge(helper))
    serve(home, port)


def serve_stand_in(folder: Path, port: int = PORT) -> None:
    """Everything in one folder, with a stand-in for Reminders."""
    (folder / "icloud").mkdir(parents=True, exist_ok=True)
    bridge = FakeBridge(folder / "reminders.json")
    serve(household(folder / "data.json", folder / "icloud", bridge), port)
