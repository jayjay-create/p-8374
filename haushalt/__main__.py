"""python3 -m haushalt install | uninstall | serve [--stand-in FOLDER] [--port N]"""

import argparse
import logging
import sys
from pathlib import Path


def main() -> int:
    if sys.version_info < (3, 14):  # noqa: UP036 - a person may run an older python3
        print("Haushalt braucht Python 3.14 oder neuer.")
        return 1
    from haushalt import daemon
    from haushalt.install import install, uninstall

    parser = argparse.ArgumentParser(prog="python3 -m haushalt")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install", help="einrichten und starten")
    commands.add_parser("uninstall", help="beenden und entfernen; die Daten bleiben")
    serving = commands.add_parser("serve", help="im Terminal laufen lassen")
    serving.add_argument("--stand-in", type=Path, metavar="ORDNER", help="ohne Apple Erinnerungen")
    serving.add_argument("--port", type=int, default=daemon.PORT)
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if arguments.command == "install":
        return install()
    if arguments.command == "uninstall":
        return uninstall()
    if arguments.stand_in:
        daemon.serve_stand_in(arguments.stand_in, arguments.port)
    else:
        daemon.serve_real(arguments.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
