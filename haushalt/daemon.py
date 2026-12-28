"""The one process: serves the page and reminds, every 5 minutes and right after a change."""

import fcntl
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from haushalt.bridge import Bridge, EventKitBridge, FakeBridge
from haushalt.household import Household, SystemClock
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store
from haushalt.web import Server

PORT = 8737
EVERY = 300.0
RETRY = 30.0  # until the port is free again


def data_folder(home: Path) -> Path:
    return home / "Library" / "Application Support" / "Haushalt"


def icloud_root(home: Path) -> Path:
    return home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"


def helper_path(home: Path) -> Path:
    return data_folder(home) / "haushalt-reminders"


def household(data: Path, icloud: Path, bridge: Bridge) -> Household:
    backup = Backup(icloud, data.with_name("last-copy.sha256"))
    return Household(Store(data), OwnList(bridge), backup, SystemClock())


def loop(home: Household, wake: threading.Event) -> None:
    while True:
        wake.clear()  # before the run: a change during it brings another one
        home.run()
        # Wall-clock time in short slices, so a run follows soon after the Mac wakes.
        deadline = time.time() + EVERY
        while time.time() < deadline and not wake.wait(5):
            pass


def bind(home: Household, port: int, changed: Callable[[], None]) -> Server:
    """The page's server, as soon as the port can be had. Reminding goes on meanwhile."""
    said = False
    while True:
        try:
            return Server(port, home, changed)
        except OSError as error:
            if not said:
                logging.getLogger("haushalt").error(
                    "Die Seite ist nicht erreichbar: Port %s ist nicht frei (%s). "
                    "Erinnert wird trotzdem.",
                    port,
                    error.strerror,
                )
                said = True
            time.sleep(RETRY)


def serve(home: Household, port: int, lock: Path) -> int:
    log = logging.getLogger("haushalt")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as held:
        # The port no longer keeps a second process from reminding over the same data.
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.error("Haushalt läuft schon. Dieser zweite Start wird beendet.")
            return 1
        wake = threading.Event()
        threading.Thread(target=loop, args=(home, wake), daemon=True).start()
        try:
            with bind(home, port, wake.set) as server:
                log.info("page at http://%s/", server.host)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def serve_real(port: int = PORT) -> int:
    user = Path.home()
    helper = helper_path(user)
    # Asked from here, too, macOS grants access to the process that will use it.
    threading.Thread(
        target=lambda: EventKitBridge(helper, timeout=600).call({"op": "request_access"}),
        daemon=True,
    ).start()
    data = data_folder(user) / "data.json"
    home = household(data, icloud_root(user), EventKitBridge(helper))
    return serve(home, port, data.with_name("lock"))


def serve_stand_in(folder: Path, port: int = PORT) -> int:
    """Everything in one folder, with a stand-in for Reminders."""
    (folder / "icloud").mkdir(parents=True, exist_ok=True)
    bridge = FakeBridge(folder / "reminders.json")
    home = household(folder / "data.json", folder / "icloud", bridge)
    return serve(home, port, folder / "lock")
