"""Install and uninstall on macOS. The data stays in both cases."""

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from haushalt.bridge import EventKitBridge
from haushalt.daemon import PORT, data_folder, helper_path

LABEL = "de.haushalt-tool.daemon"
HELPER_ID = "de.haushalt-tool.reminders"
PROJECT = Path(__file__).resolve().parent.parent


def plist_path(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def webloc_path(home: Path) -> Path:
    return home / "Desktop" / "Haushalt.webloc"


def agent(home: Path) -> dict[str, object]:
    log = str(home / "Library" / "Logs" / "Haushalt.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "haushalt", "serve"],
        "WorkingDirectory": str(PROJECT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def _build_helper(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    source = PROJECT / "helper"
    plist_flags = ["-sectcreate", "__TEXT", "__info_plist", str(source / "Info.plist")]
    flags = [part for flag in plist_flags for part in ("-Xlinker", flag)]
    subprocess.run(
        [
            "swiftc",
            "-swift-version",
            "5",
            "-O",
            str(source / "reminders.swift"),
            *flags,
            "-o",
            str(target),
        ],
        check=True,
    )
    subprocess.run(
        ["codesign", "--force", "--sign", "-", "--identifier", HELPER_ID, str(target)],
        check=True,
    )


def _launchctl(*arguments: str, check: bool = True) -> None:
    subprocess.run(["launchctl", *arguments], check=check, capture_output=not check)


def _load_agent(domain: str, plist: Path) -> None:
    """A service just ended may still be going away: then loading fails for a moment."""
    for _ in range(4):
        try:
            _launchctl("bootstrap", domain, str(plist))
            return
        except subprocess.CalledProcessError:
            time.sleep(1)
    _launchctl("bootstrap", domain, str(plist))


def install() -> int:
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        print("Die Installation braucht macOS und Swift (xcode-select --install).")
        return 1
    home = Path.home()
    helper = helper_path(home)
    try:
        print("Das Hilfsprogramm für Erinnerungen wird gebaut …")
        _build_helper(helper)
        print("macOS fragt jetzt einmal nach dem Zugriff auf Erinnerungen. Bitte erlauben.")
        answer = EventKitBridge(helper, timeout=600).call({"op": "request_access"})
        plist = plist_path(home)
        for folder in (plist.parent, home / "Library" / "Logs", webloc_path(home).parent):
            folder.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(plistlib.dumps(agent(home)))
        webloc_path(home).write_bytes(plistlib.dumps({"URL": f"http://127.0.0.1:{PORT}/"}))
        domain = f"gui/{os.getuid()}"
        _launchctl("bootout", f"{domain}/{LABEL}", check=False)
        _load_agent(domain, plist)
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Die Installation ist fehlgeschlagen: {error}")
        return 1
    if answer.get("ok") is not True:
        print("Der Zugriff auf Erinnerungen fehlt noch. Die Seite sagt, was zu tun ist.")
    print("Fertig. Ein Doppelklick auf „Haushalt“ auf dem Schreibtisch öffnet den Planer.")
    return 0


def uninstall() -> int:
    home = Path.home()
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}", check=False)
    for path in (plist_path(home), webloc_path(home), helper_path(home)):
        path.unlink(missing_ok=True)
    print(f"Das Programm ist beendet. Die Daten liegen weiter in {data_folder(home)}.")
    return 0
