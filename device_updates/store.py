# ABOUTME: Private device update storage, shared exclusion and disk budget.
# ABOUTME: Publish synced files and trees by rename, recovering lost state conservatively.
import fcntl
import json
import math
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

VERSION = r"([1-9][0-9]{0,8})-[0-9a-f]{12}"


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(part, path):
    part.replace(path)
    sync(path.parent)


def write(path, text):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=path.name + ".", suffix=".part", delete=False
    ) as f:
        f.write(text.encode())
        f.flush()
        os.fsync(f.fileno())
    publish(Path(f.name), path)


def fail(error):
    raise error


def sync_tree(path):
    for root, _, files in os.walk(path, topdown=False, onerror=fail):
        for file in files:
            item = Path(root) / file
            if not item.is_symlink():
                sync(item)
        sync(root)


class Store:
    def __init__(self, home=None):
        self.home = home = home or Path.home()
        self.root = home / ".local/state/device-updates"
        self.switch = home / ".config/systemd/user/sigint101.service.d/50-device-updates.conf"
        self.keys = self.root / "keys"
        self.versions = self.root / "versions"
        self.copies = self.root / "copies"
        for path in (self.root, self.keys, self.versions, self.copies):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.chmod(0o700)

    def config(self):
        return json.loads((self.root / "config.json").read_bytes())

    def state(self):
        try:
            note = json.loads((self.root / "state.json").read_bytes())
            if isinstance(note, dict) and type(note.get("taken")) is int and note["taken"] >= 0:
                looked = note.get("looked")
                if type(looked) not in (int, float) or not 0 <= looked < math.inf:
                    note.pop("looked", None)
                waiting = note.get("waiting")
                if not isinstance(waiting, str) or not re.fullmatch(VERSION, waiting):
                    note.pop("waiting", None)
                return note
        except (OSError, ValueError):
            pass
        current = self.current()
        return {"taken": int(current.split("-")[0]) if current else 0}

    def current(self):
        try:
            text = self.switch.read_text()
        except FileNotFoundError:
            return None
        match = re.search(
            r"^WorkingDirectory=%h/\.local/state/device-updates/versions/(" + VERSION + ")$",
            text,
            re.M,
        )
        if not match:
            raise ValueError("unrecognized course switch file")
        return match[1]

    def save(self, note):
        write(self.root / "state.json", json.dumps(note))

    def lock(self, timeout=10):
        return self._lock("lock", timeout)

    def page_lock(self):
        return self._lock("page.lock", 0)

    @contextmanager
    def _lock(self, name, timeout):
        deadline = time.monotonic() + timeout
        with (self.root / name).open("a") as file:
            while True:
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        yield False
                        return
                    time.sleep(0.1)
            yield True

    def cleanup(self):
        for parent in (self.root, self.keys, self.versions, self.copies):
            for path in parent.glob("*.part"):
                if path.is_symlink() or not path.is_dir():
                    path.unlink()
                else:
                    shutil.rmtree(path)

    def room(self, data):
        size = sum(
            (Path(root) / name).lstat().st_size
            for root, _, files in os.walk(data, onerror=fail)
            for name in files
        )
        return shutil.disk_usage(self.root).free >= 1024**3 + 2 * size
