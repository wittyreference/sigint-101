# ABOUTME: Check private storage, lock contention and interrupted writes.
# ABOUTME: Recover the highest visible number only when the note is lost.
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
    assert s.state()["taken"] == 5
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
