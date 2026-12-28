"""The data file on the Mac and its copy in iCloud Drive."""

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from haushalt.model import Data, data_from_json, data_to_json


class Unreadable(Exception):
    """The data file is there but cannot be read. It is left as it is."""


def write_atomically(path: Path, content: bytes) -> None:
    handle, temp = tempfile.mkstemp(prefix=".haushalt-", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise Unreadable(str(error)) from error

    def load(self) -> Data | None:
        content = self.read()
        if content is None:
            return None
        try:
            return data_from_json(json.loads(content))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            raise Unreadable(str(error)) from error

    def save(self, data: Data) -> None:
        content = json.dumps(data_to_json(data), ensure_ascii=False, indent=2).encode()
        if content == self.read():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomically(self.path, content)


class Backup:
    """One copy in a folder of iCloud Drive. The iCloud Drive root itself is never created.

    `memory` notes what was last written there. A copy that is not noted was not written
    by this program, or by it before the data was lost: it is kept under another name.
    """

    def __init__(self, root: Path, memory: Path) -> None:
        self.root = root
        self.folder = root / "Haushalt"
        self.path = self.folder / "data.json"
        self.memory = memory

    def exists(self) -> bool:
        try:
            self.path.stat()
        except FileNotFoundError:
            return False
        return True

    def forget(self) -> None:
        """From now on no copy that is there counts as written by this program."""
        self.memory.unlink(missing_ok=True)

    def write(self, content: bytes, now: datetime) -> Path | None:
        """Returns where an older copy was kept. What cannot be read is not overwritten."""
        if not self.root.is_dir():
            raise OSError("iCloud Drive is not there")
        self.folder.mkdir(exist_ok=True)
        try:
            current = self.path.read_bytes()
        except FileNotFoundError:
            current = None
        noted = self._noted()
        new = hashlib.sha256(content).hexdigest()
        if current == content:
            if noted != [new]:
                self._note([new])
            return None
        kept = None
        old = [] if current is None else [hashlib.sha256(current).hexdigest()]
        if old and old[0] not in noted:
            kept, old = self._preserve(now), []
        self._note([*old, new])  # both, so that a failed write leaves the old one known
        write_atomically(self.path, content)
        return kept

    def _noted(self) -> list[str]:
        try:
            return self.memory.read_text("ascii").split()
        except OSError, ValueError:
            return []  # not known: the copy is kept rather than overwritten

    def _note(self, digests: list[str]) -> None:
        self.memory.parent.mkdir(parents=True, exist_ok=True)
        write_atomically(self.memory, "\n".join(digests).encode())

    def _preserve(self, now: datetime) -> Path:
        for number in range(1000):
            suffix = f"-{number}" if number else ""
            kept = self.folder / f"data-aufbewahrt-{now:%Y%m%d-%H%M%S}{suffix}.json"
            if not kept.exists():
                os.rename(self.path, kept)
                return kept
        raise OSError("no free name for the old copy")
