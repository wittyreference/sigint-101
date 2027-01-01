# ABOUTME: Look through real file transport at a bare repository.
# ABOUTME: Verify retry, replacement and local tamper handling end to end.
import json
import os
import subprocess
import sys

import pytest

from device_updates import fetch
from device_updates.fetch import look, recheck
from device_updates.store import Store, write
from tests.test_device_updates_signed import keys, replacement, tag


def git(path, *args, data=None):
    return (
        subprocess.check_output(
            ["/usr/bin/git", "-C", path, *args],
            input=data,
            env={"PATH": "/usr/bin", "HOME": str(path)},
        )
        .decode()
        .strip()
    )


@pytest.fixture
def device(tmp_path):
    s = Store(tmp_path)
    s.public = keys(s.keys)
    s.first = tmp_path / "first"
    (s.first / "data").mkdir(parents=True)
    git(s.first, "init", "-q")
    (s.first / "data/save").write_text("mine")
    (s.first / "lesson").write_text("old")
    (s.first / "link").symlink_to("lesson")
    git(s.first, "add", ".")
    for message in ("one", "two"):
        git(s.first, "-c", "user.name=Test", "-c", "user.email=<>", "commit", "-qm", message, "-a")
        if message == "one":
            s.base = git(s.first, "rev-parse", "HEAD")
            (s.first / "lesson").write_text("new")
    s.commit = git(s.first, "rev-parse", "HEAD")
    s.remote = tmp_path / "bare"
    git(tmp_path, "clone", "-q", "--bare", s.first, s.remote)
    git(s.first, "checkout", "-q", s.base)
    write(
        s.root / "config.json",
        json.dumps(
            dict(
                thing="course",
                first_folder=str(s.first),
                repository=s.remote.as_uri(),
                protocol="file",
            )
        ),
    )
    return s


def publish(s, n, role="release", base=None, rotation=False, alias=None):
    name = f"updates/{'keys' if rotation else 'course'}/{n}"
    lines = (
        replacement(s.public, n)
        if rotation
        else [
            "device-update 1",
            "thing: course",
            f"number: {n}",
            "from: " + (base or s.base),
            "back: keeps",
            "says: Read",
        ]
    )
    raw = tag(s.keys, lines, name, s.commit, role)
    oid = git(s.remote, "hash-object", "-w", "-t", "tag", "--stdin", data=raw)
    git(s.remote, "update-ref", "refs/tags/" + (alias or name), oid)
    return f"{n}-{oid[:12]}"


def test_retry_clock_and_order(device):
    s = device
    look(s, now=100)
    assert not s.state().get("waiting")
    good = publish(s, 2)
    publish(s, 3, None)
    publish(s, 4, base=s.commit)
    publish(s, 6, alias="updates/course/5")
    look(s, now=101)
    assert not list(s.versions.iterdir())
    look(s, now=99)
    assert s.state()["waiting"] == good
    for n in (3, 4, 5):
        fixed = publish(s, n)
        look(s, now=n * 72000)
        assert list(s.versions.iterdir()) == [s.versions / fixed]
        assert s.state()["waiting"] == fixed


def test_taken_and_limit(device):
    s = device
    publish(s, 1)
    publish(s, 2)
    s.save({"taken": 2})
    look(s, now=1)
    assert not list(s.versions.iterdir())
    s.save({"taken": 0})
    for n in range(3, 13):
        publish(s, n, None)
    look(s, now=2)
    assert not list(s.versions.iterdir())
    git(s.remote, "tag", "-d", "updates/course/12")
    look(s, now=80000)
    assert s.state()["waiting"].startswith("2-")
    git(s.remote, "tag", "-d", "updates/course/2")
    look(s, now=160000)
    assert s.state()["waiting"].startswith("2-")


def test_offline_cut_space(device):
    s = device
    good = publish(s, 1)
    part = s.versions / (good + ".part")
    part.mkdir()
    git(part, "init", "-q")
    (part / "lesson").write_bytes(b"n")
    away = s.remote.rename(s.remote.with_suffix(".away"))
    look(s, now=10)
    assert not part.exists() and not s.state().get("looked")
    away.rename(s.remote)
    with (s.first / "data/big").open("wb") as file:
        file.truncate(10**12)
    look(s, now=11)
    assert s.state()["problem"] == "no room" and not list(s.versions.iterdir())
    (s.first / "data/big").unlink()
    look(s, now=80000)
    assert s.state()["waiting"] == good


def test_full_but_current(device):
    publish(device, 1)
    device.save(dict(taken=1, problem="no room"))
    device.room = lambda data: False
    look(device, 1)
    assert "problem" not in device.state()


def test_recovery(device):
    s = device
    old = publish(s, 21)
    look(s, now=1)
    assert s.state()["waiting"] == old
    s.save(dict(s.state(), taken=20))
    publish(s, 2, "recovery", rotation=True)
    publish(s, 1, "recovery", rotation=True)
    fresh = publish(s, 13, "other")
    look(s, now=80000)
    assert s.state()["taken"] == 12 and (s.keys / "release").read_text().endswith(" order-2\n")
    assert list(s.versions.iterdir()) == [s.versions / fresh]
    assert recheck(s, fresh)["number"] == 13
    s.save(dict(s.state(), taken=14, waiting=None))
    look(s, now=160000)
    assert s.state()["taken"] == 14


def test_look_command_and_recheck(device):
    s = device
    good = publish(s, 1)
    home = s.first.parent
    (home / ".gitconfig").write_text("[broken")
    (home / ".ssh").mkdir()
    (home / ".ssh/config").write_text("BadOption yes")
    subprocess.run(
        [sys.executable, "-m", "device_updates", "look"],
        check=True,
        env=dict(
            os.environ,
            HOME=str(home),
            GIT_DIR=str(home),
            GIT_ALLOW_PROTOCOL="none",
            GIT_CONFIG_COUNT="bad",
            SSH_AUTH_SOCK="bad",
        ),
    )
    path = s.versions / good
    assert (path / "data").readlink() == s.first / "data"
    assert (path / "data/save").read_text() == "mine"
    assert git(path, "rev-parse", "HEAD") == s.commit
    assert git(path, "rev-parse", "--is-shallow-repository") == "true"
    assert recheck(s, good)["says"] == ["Read"]
    lesson = path / "lesson"
    stat = lesson.stat()
    lesson.write_text("bad")
    os.utime(lesson, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    with pytest.raises(ValueError):
        recheck(s, good)
    lesson.write_text("new")
    assert recheck(s, good)
    extra = path / "unexpected"
    extra.write_bytes(b"extra")
    with pytest.raises(ValueError):
        recheck(s, good)
    extra.unlink()
    assert recheck(s, good)
    git(path, "update-ref", "refs/tags/updates/course/1", s.commit)
    with pytest.raises(ValueError):
        recheck(s, good)


def test_cut_after_rename(device):
    s = device
    good = publish(s, 1)
    s.save({"taken": 0})
    look(s, now=1)
    assert s.state()["waiting"] == good
    # Disk after the rename but before the state write.
    s.save({"taken": 0})
    look(s, now=2)
    assert s.state()["waiting"] == good
    assert recheck(s, good)


def test_protocol_and_loaded_key(device):
    s = device
    good = publish(s, 1)
    config = s.config()
    del config["protocol"]
    write(s.root / "config.json", json.dumps(config))
    look(s, now=1)
    assert not s.state().get("waiting")
    write(s.root / "config.json", json.dumps(dict(config, protocol="file")))
    look(s, now=2)
    assert recheck(s, good)
    write(s.keys / "release", f'release namespaces="git" {s.public}\n')
    with pytest.raises(ValueError):
        recheck(s, good)


@pytest.mark.parametrize("taken", [1, 2])
def test_same_and_lower_number(device, taken):
    s = device
    good = publish(s, 1)
    s.save({"taken": taken})
    look(s, now=1)
    assert not list(s.versions.iterdir())
    assert s.state()["taken"] == taken
    s.save({"taken": 0})
    look(s, now=2)
    assert s.state()["waiting"] == good


@pytest.mark.parametrize("owner", [None, "waiting", "previous", "current", "history"])
def test_damaged_folder(device, owner):
    s = device
    version = publish(s, 2)
    look(s, now=1)
    lesson = s.versions / version / "lesson"
    lesson.write_text("damaged")
    state = {"taken": 0}
    if owner == "current":
        s.switch.parent.mkdir(parents=True)
        write(
            s.switch,
            "[Service]\nWorkingDirectory=%h/.local/state/device-updates/versions/"
            + version
            + "\nEnvironment=PYTHONPYCACHEPREFIX=%h/.cache/device-updates/pycache\n",
        )
        (s.root / "state.json").unlink()
        assert s.state()["taken"] == 2
        assert s.current() == version
    elif owner == "history":
        state["interrupted"] = {"history": {"previous": version}}
    elif owner:
        state[owner] = version
    s.save(state)
    look(s, now=2)
    if owner in ("previous", "current", "history"):
        assert lesson.read_text() == "damaged"
        assert "waiting" not in s.state()
    else:
        assert s.state()["waiting"] == version
        assert recheck(s, version)["object"] == s.commit


def test_transport_break_after_listing(device, monkeypatch):
    s = device
    publish(s, 1)
    good = publish(s, 2)
    original = subprocess.run
    away = s.remote.with_suffix(".away")

    def disconnect(args, **kwargs):
        if "fetch" in args and "updates/course/2:" in args[-1]:
            s.remote.rename(away)
            try:
                return original(args, **kwargs)
            finally:
                away.rename(s.remote)
        return original(args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", disconnect)
        look(s, now=1)
    assert "looked" not in s.state()
    assert not list(s.versions.iterdir())
    look(s, now=3601)
    assert s.state()["waiting"] == good


def test_fetch_budget(device, monkeypatch):
    s = device
    publish(s, 1)
    original = subprocess.run
    budgets = []

    def record(args, **kwargs):
        if args[0] == "/usr/bin/git":
            assert "http.lowSpeedLimit=1000" in args and "http.lowSpeedTime=60" in args
            budgets.append(("fetch" in args, kwargs["timeout"]))
        return original(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", record)
    look(s, now=1)
    assert set(budgets) == {(True, 1800), (False, 120)}


def test_replay_after_state_loss(device):
    s = device
    publish(s, 1, "recovery", rotation=True)
    s.public = (s.keys / "release.key.pub").read_text().strip()
    publish(s, 2, "recovery", rotation=True)
    look(s, 1)
    key = (s.keys / "release").read_text()
    git(s.remote, "tag", "-d", "updates/keys/2")
    (s.root / "state.json").unlink()
    look(s, 2)
    assert (s.keys / "release").read_text() == key


def test_reoffer_after_state_loss(device):
    s = device
    waiting = publish(s, 14)
    look(s, 1)
    (s.root / "state.json").unlink()
    look(s, 2)
    assert s.state()["waiting"] == waiting


def test_cut_during_rotation(device, monkeypatch):
    s = device
    old = publish(s, 13)
    look(s, 1)
    publish(s, 1, "recovery", rotation=True)
    with monkeypatch.context() as patch:

        def cut(*args):
            raise OSError("cut")

        patch.setattr(fetch, "finish_rotation", cut)
        with pytest.raises(OSError, match="cut"):
            look(s, 72001)
    assert "rotation" in s.state()
    with pytest.raises(ValueError):
        recheck(s, old)
    look(s, 72002)
    assert "rotation" not in s.state() and not (s.versions / old).exists()


@pytest.mark.parametrize(
    "invalid,expected,room",
    [(1, [12, 11], True), (1, [12, 11], False), (10, list(range(12, 2, -1)), True)],
)
def test_key_order(device, monkeypatch, invalid, expected, room):
    s = device
    if room and invalid == 1:
        s.save({"taken": 0, "key_number": 99})
    for n in range(1, 13):
        publish(s, n, None if n > 12 - invalid else "recovery", rotation=True)
    seen = []
    load = fetch.load

    def record(*args):
        seen.append(int(args[3].split("/")[-1]))
        return load(*args)

    monkeypatch.setattr(fetch, "load", record)
    monkeypatch.setattr(s, "room", lambda data: room)
    look(s, 1)
    assert seen == expected
    assert s.state()["taken"] == (0 if invalid == 10 else 12)


def test_attributes(device):
    s = device
    (s.first / "lesson").write_bytes(b"$Id$\n")
    git(s.first, "add", "lesson")
    (s.first / ".gitattributes").write_text("lesson text eol=crlf ident\n")
    git(s.first, "add", ".gitattributes")
    git(s.first, "-c", "user.name=Test", "-c", "user.email=<>", "commit", "-qm", "attrs")
    s.commit = git(s.first, "rev-parse", "HEAD")
    git(s.first, "push", s.remote, "HEAD:refs/heads/attrs")
    git(s.first, "checkout", "-q", s.base)
    version = publish(s, 1)
    look(s, 1)
    assert (s.versions / version / "lesson").read_bytes() == b"$Id$\n"
    assert recheck(s, version)


@pytest.mark.parametrize("fault", ["missing", "mode", "link", "data", "head"])
def test_compare(device, fault):
    s = device
    path = s.versions / publish(s, 1)
    look(s, 1)
    data = s.first / "data"
    fetch.compare(path, s.commit, data)
    if fault == "missing":
        (path / "lesson").unlink()
    elif fault == "mode":
        (path / "lesson").chmod(0o755)
    elif fault == "head":
        git(path, "fetch", s.remote, s.base)
        git(path, "update-ref", "HEAD", s.base)
    else:
        (path / fault).unlink()
        (path / fault).symlink_to("absent")
    with pytest.raises(ValueError):
        fetch.compare(path, s.commit, data)


@pytest.mark.parametrize("fault", ["signature", "files"])
def test_existing_load(device, fault):
    s = device
    version = publish(s, 1)
    look(s, 1)
    if fault == "signature":
        write(s.keys / "release", f'release namespaces="git" {s.public} order-1\n')
    else:
        (s.versions / version / "lesson").write_text("bad")
    s.save({"taken": 0})
    look(s, 2)
    if fault == "signature":
        assert not (s.versions / version).exists()
    else:
        assert (s.versions / version / "lesson").read_text() == "new"


def test_moved_tag(device):
    s = device
    publish(s, 1, base=s.commit)
    name = "updates/course/1"
    listed = git(s.remote, "rev-parse", name)
    publish(s, 1)
    with pytest.raises(ValueError):
        fetch.load(s, s.config(), "1-" + listed[:12], name, listed, False)


def test_replace_objects(device):
    s = device
    version = publish(s, 1)
    look(s, 1)
    path = s.versions / version
    git(path, "fetch", s.remote, s.base)
    git(path, "replace", s.commit, s.base)
    assert recheck(s, version)["object"] == s.commit


def test_concurrent_look(device, monkeypatch):
    s = device
    publish(s, 1)
    lock = s.lock
    monkeypatch.setattr(s, "lock", lambda: lock(timeout=0))

    def competing(store):
        look(store, 2)
        assert not list(store.versions.iterdir()) and "looked" not in store.state()

    look(s, 1, prepare=competing)
    assert s.state()["looked"] == 1


def test_file_limit(device):
    s = device
    with (s.first / "big").open("wb") as stream:
        stream.truncate(200 * 1024**2 + 1)
    git(s.first, "add", "big")
    (s.first / "big").unlink()
    with pytest.raises(subprocess.CalledProcessError):
        fetch.git(s.first, "checkout-index", "big")


def test_git_refuses_higher(device):
    s = device
    good = publish(s, 1)
    name = "updates/course/2"
    lines = [
        "device-update 1",
        "thing: course",
        "number: 2",
        "from: " + s.base,
        "back: keeps",
        "says: Read",
    ]

    def bad_date(head):
        head[3] = "tagger Test <> 01700000000 +0000"

    raw = tag(s.keys, lines, name, s.commit, change=bad_date)
    oid = git(s.remote, "hash-object", "-w", "--literally", "-t", "tag", "--stdin", data=raw)
    git(s.remote, "update-ref", "refs/tags/" + name, oid)
    with pytest.raises(subprocess.CalledProcessError):
        git(s.remote, "fsck", "--strict")
    look(s, 1)
    assert s.state()["waiting"] == good


@pytest.mark.parametrize("kind", ["commit", "tree"])
def test_tag_object_types(device, kind):
    s = device
    name = "updates/course/2"
    oid = s.commit
    if kind == "tree":
        tree = git(s.remote, "rev-parse", "HEAD^{tree}")
        lines = [
            "device-update 1",
            "thing: course",
            "number: 2",
            "from: " + s.base,
            "back: keeps",
            "says: Read",
        ]
        raw = tag(s.keys, lines, oid=tree, change=lambda head: head.__setitem__(1, "type tree"))
        oid = git(s.remote, "hash-object", "-w", "-t", "tag", "--stdin", data=raw)
    git(s.remote, "update-ref", "refs/tags/" + name, oid)
    with pytest.raises(ValueError):
        fetch.inspect_tag(s, s.config(), s.remote, name, oid)


def test_replace_waiting_keeps_history(device):
    s = device
    version = publish(s, 1)
    look(s, 1)
    state = dict(s.state(), interrupted={"history": {"previous": version}})
    fetch.replace_waiting(s, state, None)
    assert "waiting" not in s.state()
    assert (s.versions / version).is_dir()
