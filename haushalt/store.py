"""The data file on the Mac and its copy in iCloud Drive."""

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
    """One copy in a folder of iCloud Drive. The iCloud Drive root itself is never created."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.folder = root / "Haushalt"
        self.path = self.folder / "data.json"

    def exists(self) -> bool:
        try:
            self.path.stat()
        except FileNotFoundError:
            return False
        return True

    def write(self, content: bytes) -> None:
        if not self.root.is_dir():
            raise OSError("iCloud Drive is not there")
        self.folder.mkdir(exist_ok=True)
        try:
            if self.path.read_bytes() == content:
                return
        except OSError:
            pass  # not there or not readable: writing says whether it works
        write_atomically(self.path, content)

    def preserve(self, now: datetime) -> Path:
        """Keep the copy under another name, so that nothing new overwrites it."""
        for number in range(1000):
            suffix = f"-{number}" if number else ""
            kept = self.folder / f"data-aufbewahrt-{now:%Y%m%d-%H%M%S}{suffix}.json"
            if not kept.exists():
                os.rename(self.path, kept)
                return kept
        raise OSError("no free name for the old copy")
