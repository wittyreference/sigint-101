# ABOUTME: Check private storage, lock contention and interrupted writes.
# ABOUTME: Recover the accepted number from the switch when the note is lost.

import shutil

import pytest

from device_updates.store import Store, write


def test_store(tmp_path):
    s = Store(tmp_path)
    for folder in (s.root, s.keys, s.versions, s.copies):
        assert folder.stat().st_mode & 0o777 == 0o700
    with s.lock() as held, s.lock(timeout=0) as second:
        assert held and not second
    with s.lock(timeout=0) as held:
        assert held
    assert s.state()["taken"] == 0
    (s.versions / "5-aaaaaaaaaaaa").mkdir()
    (s.versions / "8-bbbbbbbbbbbb.part").mkdir()
    (s.copies / "copy.part").mkdir()
    assert s.state()["taken"] == 0
    s.switch.parent.mkdir(parents=True)
    write(
        s.switch,
        "[Service]\nWorkingDirectory=%h/.local/state/device-updates/versions/7-aaaaaaaaaaaa\n",
    )
    for bad in ("", "x", "[]", "{}"):
        write(s.root / "state.json", bad)
        assert s.state()["taken"] == 7
    s.save({"taken": 2})
    assert s.state()["taken"] == 2
    s.cleanup()
    assert len(list(s.versions.iterdir())) == 1 and not list(s.copies.iterdir())


def test_room(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "progress").write_bytes(bytes(100))
    s = Store(tmp_path)
    assert s.room(data)
    with (data / "progress").open("wb") as file:
        file.truncate(10**12)
    assert not s.room(data)


@pytest.mark.parametrize(
    "field,value",
    [
        ("looked", True),
        ("looked", -1),
        ("looked", "1"),
        ("looked", float("inf")),
        ("waiting", []),
        ("waiting", "01-aaaaaaaaaaaa"),
        ("waiting", "2-../bad"),
    ],
)
def test_bad_fields(tmp_path, field, value):
    s = Store(tmp_path)
    s.save({"taken": 7, field: value})
    assert s.state() == {"taken": 7}


def test_reserve(tmp_path, monkeypatch):
    s = Store(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "save").write_bytes(bytes(100))
    usage = shutil.disk_usage(tmp_path)
    for free in (1024**3 + 199, 1024**3 + 200):
        monkeypatch.setattr(shutil, "disk_usage", lambda path: usage._replace(free=free))
        assert s.room(data) == (free == 1024**3 + 200)
