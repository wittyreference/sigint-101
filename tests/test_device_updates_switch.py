# ABOUTME: Exercise switching with a real course process and cached user unit definitions.
# ABOUTME: Kill a child on both sides of each mutation and replay boot and desktop recovery.
import builtins
import contextlib
import ctypes
import io
import json
import multiprocessing
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from device_updates.fetch import look
from device_updates.store import Store, write
from tests.test_device_updates_fetch import device, publish  # noqa: F401

PACKAGE = Path("device_updates").resolve()
UNIT = Path("deploy/kiosk/sigint101.service").resolve()
CTL = """#!/bin/bash
set -eu
cd "$HOME"
[[ $1 == --user ]]
case $2 in
daemon-reload)
  shopt -s nullglob
  unit=.config/systemd/user/sigint101.service
  files=("$unit" "$unit".d/*.conf "$XDG_RUNTIME_DIR"/systemd/user/sigint101.service.d/*.conf)
  for f in "${files[@]}"; do
    while read -r line; do
      if [[ $line == WorkingDirectory=* ]]; then dir=${line#WorkingDirectory=}; fi
    done < "$f"
  done
  echo "${dir/#%h/$HOME}" > cached ;;
stop)
  if [[ $3 == device-updates-page.service ]]; then exit 0; fi
  if [[ -s pid ]]; then
    pid=$(<pid)
    kill "$pid" || :
    while read -r _ _ status _ < "/proc/$pid/stat" && [[ $status != Z ]]; do :; done
    : > pid
  fi ;;
show) if [[ -s pid ]]; then echo active; else echo inactive; fi ;;
reset-failed) ;;
start)
  if [[ -s pid ]]; then exit 0; fi
  : > ready
  cd "$(<cached)"
  python3 -S "$HOME/server" </dev/null >/dev/null &
  echo $! > "$HOME/pid"
  for ((i=0;i<500;i++)); do
    if [[ -s $HOME/ready ]]; then exit 0; fi
    sleep .002
  done
  exit 1 ;;
*) exit 2 ;;
esac
"""
SERVER = """
import os, socket, json
home = os.environ['HOME'] + '/'
commit = open('.git/HEAD').read().strip()
if commit.startswith('ref: '):
    commit = open('.git/' + commit[5:]).read().strip()
mode = open(home+'mode').read()
trial = os.path.basename(os.path.realpath('data')).startswith('trial-')
if mode == 'third' and os.path.basename(os.getcwd()).startswith('3-'):
    mode = 'fail-real'
if mode == 'fail-real' and not trial and open('lesson').read() == 'new':
    open('data/save','w').write('changed by migration')
    mode = 'wrong'
if mode == 'dead' and trial:
    open(home+'ready','w').write('dead')
    os._exit(0)
if trial:
    open('data/save','w').write('trial only')
if os.path.exists(home+'boot'):
    with open('data/save','a') as f:
        f.write('+boot')
sock = socket.socket()
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(('127.0.0.1', int(os.environ['PORT'])))
sock.listen()
open(home+'ready','w').write(os.getcwd())
hits = 0
while True:
    conn, _ = sock.accept()
    with conn:
        path = conn.recv(4096).split()[1]
        if path == b'/api/battery':
            content = open(home+'battery','rb').read()
        else:
            if path == b'/api/version':
                hits += 1
            if mode == 'twice' and trial and hits > 2:
                os._exit(0)
            bad = mode == "wrong" and open("lesson").read() == "new"
            content = json.dumps(dict(commit='bad' if bad else commit)).encode()
        conn.sendall(b'HTTP/1.0 200 OK\\r\\n\\r\\n'+content)
"""


def ctl(*args):
    for op in args:
        subprocess.run(["systemctl", "--user", op, "sigint101.service"], check=True)


@contextlib.contextmanager
def running(s, patch):
    # Adopt and reap the processes started by the short-lived systemctl script.
    libc = ctypes.CDLL(None)
    old = ctypes.c_int()
    libc.prctl(37, ctypes.byref(old), 0, 0, 0)
    libc.prctl(36, 1, 0, 0, 0)
    home = s.first.parent
    # Reserve the port across service stops, including the wait before first bind.
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = str(sock.getsockname()[1])
    patch.setenv("HOME", str(home))
    patch.setenv("PORT", port)
    patch.setenv("PATH", f"{home}:/usr/bin:/bin")
    patch.setenv("XDG_RUNTIME_DIR", str(home / "runtime"))
    (home / "sigint-101").symlink_to(s.first)
    s.switch.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(UNIT, s.switch.parent.parent)
    (home / "server").write_text(SERVER)
    for name, body in (("systemctl", CTL), ("timeout", "#!/bin/sh\nexit 137\n")):
        (home / name).write_text(body)
        (home / name).chmod(0o755)
    (home / "battery").write_text('{"present":false}')
    (home / "mode").write_text("")
    cfg = dict(
        s.config(),
        systemctl=str(home / "systemctl"),
        service="sigint101.service",
        address="http://127.0.0.1:" + port,
        answer_seconds=1,
    )
    write(s.root / "config.json", json.dumps(cfg))
    sleep = time.sleep
    patch.setattr(time, "sleep", lambda seconds: sleep(min(seconds, 0.001)))
    try:
        ctl("daemon-reload", "start")
        yield s
    finally:
        ctl("stop")
        sock.close()
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        libc.prctl(36, old.value, 0, 0, 0)


@pytest.fixture
def ready(device, monkeypatch):  # noqa: F811
    from device_updates import switch  # noqa: F401

    device.version = publish(device, 1)
    look(device, 1)
    with running(device, monkeypatch):
        yield device


def test_round_trip(ready):
    from device_updates import switch

    s = ready
    data = s.first / "data"
    data.chmod(0o700)
    recording = data / "save"
    recording.chmod(0o600)
    os.utime(recording, (100, 200))
    assert switch.at_start(s)["status"] == "ready"
    assert switch.update(s) == "updated"
    assert (s.versions / s.version / "data/save").read_bytes() == b"mine"
    assert s.switch.read_text() == (
        f"[Service]\nWorkingDirectory=%h/.local/state/device-updates/versions/{s.version}\n"
        "Environment=PYTHONPYCACHEPREFIX=%h/.cache/device-updates/pycache\n"
    )
    recording.write_text("today")
    for n in (2, 3):
        version = publish(s, n)
        look(s, n * 72000)
        assert switch.update(s) == "updated"
        assert s.current() == version
    assert len(list(s.versions.iterdir())) == 2
    recording.write_text("later")
    assert switch.back(s, older=True) == "back"
    assert s.current().startswith("2-")
    assert recording.read_text() == "today"
    assert recording.stat().st_mode & 0o777 == 0o600
    assert data.stat().st_mode & 0o777 == 0o700
    assert switch.back(s) == "back"
    assert s.current() is None and s.state()["taken"] == 3
    assert recording.read_text() == "today"
    assert [p.read_text() for p in s.copies.glob("*/save")] == ["later"]


@pytest.mark.parametrize("mode", ["wrong", "twice", "fail-real", "dead"])
def test_failure(ready, mode):
    from device_updates import switch

    s = ready
    (s.first.parent / "mode").write_text(mode)
    s_file = s.root / "config.json"
    write(s_file, json.dumps(dict(s.config(), answer_seconds=0.15)))
    assert switch.update(s) == "failed"
    assert s.current() is None and s.state()["taken"] == 1
    assert (s.first / "data/save").read_text() == "mine"
    assert switch.at_start(s) is None


def test_preconditions_and_later_failure(ready):
    from device_updates import switch

    s = ready
    battery = s.first.parent / "battery"
    assert switch.at_start(s)["status"] == "ready"
    battery.write_text('{"present":true,"charging":false,"percent":29}')
    assert switch.update(s) == "low"
    assert switch.at_start(s) is None
    battery.write_text('{"present":true,"charging":true,"percent":29}')
    assert switch.update(s) == "updated"
    ctl("stop")
    write(s.root / "config.json", json.dumps(dict(s.config(), answer_seconds=0.05)))
    assert switch.at_start(s)["status"] == "broken"


def test_lock(ready):
    from device_updates import switch

    s = ready
    folder = s.first.parent / ".cache/sigint101"
    folder.mkdir(parents=True)
    lock = folder / "install.lock"
    lock.symlink_to(s.first / "lesson")
    with pytest.raises(OSError):
        with switch.course_lock(s):
            pytest.fail("followed lock")
    lock.unlink()
    with switch.course_lock(s):
        assert subprocess.call(["flock", "-n", lock, "true"]) == 1
        assert folder.stat().st_mode & 0o777 == 0o700


def instrument(stop):
    from device_updates import switch

    tempfile.gettempdir()  # Warm up the per-process writable-directory probe.
    count = 0

    def point():
        nonlocal count
        count += 1
        if count == stop:
            os.kill(os.getpid(), signal.SIGKILL)

    def watch(module, name, changes=lambda *a, **kw: True):
        original = getattr(module, name)

        def call(*args, **kw):
            if not changes(*args, **kw):
                return original(*args, **kw)
            point()
            try:
                return original(*args, **kw)
            finally:
                point()

        setattr(module, name, call)

    for name in (
        "replace rename unlink remove mkdir rmdir chmod fchmod chown utime symlink link "
        "write fsync sendfile copy_file_range setxattr truncate ftruncate"
    ).split():
        watch(os, name)
    watch(os, "open", lambda path, flags, *a, **kw: flags & (os.O_CREAT | os.O_TRUNC))
    for module in (io, builtins):
        watch(module, "open", lambda path, mode="r", *a, **kw: set(mode) & set("wax"))

    # Buffered file writes bypass os.write. Include the flush from store.write.
    def buffered(frame, event, method):
        if event in ("c_call", "c_return") and method.__name__ in ("write", "flush"):
            if isinstance(method.__self__, io.BufferedIOBase):
                point()

    sys.setprofile(buffered)
    watch(tempfile, "NamedTemporaryFile")
    watch(subprocess, "run", lambda cmd, **kw: "--user" in cmd)
    watch(switch, "exchange")
    return lambda: count


COPY_FAILURES = {"step3": "before-", "step4": "trial-", "back-copy": "back-"}
RETURNS = ("today", "older", "back-copy")


def fail_copy(prefix):
    copyfile = shutil.copyfile

    def partial(source, dest, **kwargs):
        if dest.parent.name.startswith(prefix):
            dest.write_bytes(b"x")
            raise OSError("full")
        return copyfile(source, dest, **kwargs)

    return partial


def invoke(s, action, stop):
    from device_updates import switch

    reader, writer = os.pipe()
    child = os.fork()
    if not child:
        os.close(reader)
        try:
            if action == "rollback":

                def answer(store, version, commit=None):
                    nonlocal counted
                    if (
                        store.current() == store.state().get("waiting")
                        and version == store.current()
                    ):
                        (store.first / "data/save").write_text("migration")
                        counted = instrument(stop)
                        return False
                    return True

                switch.answers = answer
            else:
                if action == "trial":
                    answers = switch.answers

                    def no_trial_answer(store, *args):
                        return not switch.trial(store).exists() and answers(store, *args)

                    switch.answers = no_trial_answer
                elif action in COPY_FAILURES:
                    shutil.copyfile = fail_copy(COPY_FAILURES[action])
                counted = instrument(stop)
            if action in RETURNS:
                expected = "broken" if action == "back-copy" else "back"
                assert switch.back(s, older=action != "today") == expected
            else:
                assert switch.update(s) == ("updated" if action == "update" else "failed")
            os.write(writer, str(counted()).encode())
            os._exit(0)
        except BaseException:
            import traceback

            traceback.print_exc()
            os._exit(1)
    os.close(writer)
    _, status = os.waitpid(child, 0)
    number = os.read(reader, 32)
    os.close(reader)
    assert os.waitstatus_to_exitcode(status) == (-signal.SIGKILL if stop else 0), (
        action,
        stop,
        status,
        number,
    )
    return int(number or 0)


def replay(case):
    from device_updates import switch
    from device_updates.__main__ import main

    template, action, boot, stop = case
    with tempfile.TemporaryDirectory(dir=template.parent) as tmp, pytest.MonkeyPatch.context() as p:
        home = Path(tmp)
        for item in ("first", ".local", ".config"):
            shutil.copytree(template / item, home / item, symlinks=True)
        s = Store(home)
        s.first = home / "first"
        original = s.state()
        version = original.get("waiting") or original["current"]
        link = s.versions / version / "data"
        for item in s.versions.glob("*/data"):
            item.unlink()
            item.symlink_to(s.first / "data")
        write(s.root / "config.json", json.dumps(dict(s.config(), first_folder=str(s.first))))
        with running(s, p):
            data = s.first / "data/save"
            count = invoke(s, action, stop)
            if not stop:
                return count
            chosen = s.current()
            before = data.read_bytes()
            if action == "rollback":
                assert before in (b"two", b"migration")
            elif action not in RETURNS:
                assert before == b"mine"
            elif action == "back-copy":
                assert chosen == version and before == b"today"
            elif action == "today" or s.current():
                assert before == b"today"
            else:
                assert before in (b"mine", b"today")
                if before == b"mine":
                    assert b"today" in [f.read_bytes() for f in s.copies.glob("back-*/save")]
            if boot is True:
                ctl("stop")
                shutil.rmtree(home / "runtime", ignore_errors=True)
                (home / "boot").touch()
                ctl("daemon-reload", "start")
                p.setattr(sys, "argv", ["device_updates", "at-start"])
                main()
                if action == "older" and not s.current() and before == b"today":
                    assert switch.at_start(s)["status"] == "interrupted"
            else:
                lib = home / ".local/lib/device-updates"
                lib.mkdir(parents=True)
                (lib / "device_updates").symlink_to(PACKAGE)
                for script in ("run", "at-start"):
                    shutil.copy(PACKAGE / script, lib)
                args = [lib / "at-start"]
                if boot == "menu":
                    # The menu child was killed. Replay its wrapper's exit path.
                    shim = home / "python3"
                    shim.write_text(
                        '#!/bin/sh\n[ "$3" = open ] && exit 137\nexec /usr/bin/python3 "$@"\n'
                    )
                    shim.chmod(0o755)
                    args.append("open")
                subprocess.run(args, check=True)
                ctl("start")
            folder = s.versions / chosen if chosen else s.first

            def check():
                assert s.current() == chosen
                assert Path((home / "cached").read_text().strip()).resolve() == folder, case
                assert (home / "ready").read_text() == str(folder)
                assert (folder / "data").resolve() == s.first / "data"
                assert not link.parent.exists() or link.readlink() == s.first / "data"
                assert data.read_bytes() == before + (b"+boot" if boot is True else b"")
                note = s.state()
                assert note.get("current") == chosen and "pending" not in note
                assert not switch.trial(s).exists()
                assert not list(s.copies.glob("*.part")) and not list(s.copies.glob("trial-*"))
                copies = {p.name: (p / "save").read_bytes() for p in s.copies.iterdir()}
                if action == "back-copy":
                    assert copies == {original["before"]: b"mine"}
                elif action in ("step3", "step4", "trial"):
                    assert not chosen and not copies
                return note, copies

            settled = check()
            switch.at_start(s)
            assert check() == settled
            assert switch.answers(s, chosen)
            if action == "rollback":
                if s.state().get("interrupted"):
                    assert switch.back(s, older=True) == "back"
                elif chosen == version:
                    # No durable rollback intent yet. The switch file wins.
                    assert s.state()["previous"] == original["current"]
                    return
                for key in ("current", "previous", "before", "missing"):
                    assert s.state()[key] == original[key]
                assert data.read_text().startswith("two")
                assert (s.copies / original["before"] / "save").read_text() == "one"
                assert (s.versions / original["previous"]).is_dir()


def cuts(pool, s, action):
    template = s.first.parent
    count = pool.apply(replay, ((template, action, False, 0),))
    assert count > 10
    boots = (False, True, "menu") if action == "update" else (False, True)
    pool.map(
        replay,
        [(template, action, boot, n) for n in range(1, count + 1) for boot in boots],
        1,
    )


@pytest.mark.slow
def test_every_cut(ready):
    from device_updates import switch

    with multiprocessing.get_context("spawn").Pool(12) as pool:
        cuts(pool, ready, "update")
        assert switch.update(ready) == "updated"
        (ready.first / "data/save").write_text("today")
        for action in RETURNS:
            cuts(pool, ready, action)


@pytest.mark.slow
@pytest.mark.parametrize("action", ["trial", "step3", "step4"])
def test_failed_update_cuts(ready, action):
    with multiprocessing.get_context("spawn").Pool(12) as pool:
        cuts(pool, ready, action)


@pytest.mark.parametrize("older", [False, True])
def test_choose_again_after_a_boot_write(ready, older, monkeypatch):
    from device_updates import switch

    s = ready
    data = s.first / "data/save"
    assert switch.update(s) == "updated"
    data.write_bytes(b"today")
    with monkeypatch.context() as patch:

        def interrupt(*args):
            raise KeyboardInterrupt

        patch.setattr(switch, "exchange", interrupt)
        with pytest.raises(KeyboardInterrupt):
            switch.back(s, older=True)
    ctl("daemon-reload", "start")
    data.write_bytes(b"today + another lesson")
    page = switch.at_start(s)
    assert page["status"] == "interrupted" and page["older"]
    assert switch.back(s, older=older) == "back"
    assert switch.at_start(s) is None
    if older:
        assert data.read_bytes() == b"mine"
        assert [f.read_bytes() for f in s.copies.glob("*/save")] == [b"today + another lesson"]
    else:
        assert data.read_bytes() == b"today + another lesson"


def test_preflight_refusals(ready, monkeypatch):
    from device_updates import switch

    s = ready
    with monkeypatch.context() as p:
        p.setattr(switch, "rename", None)
        assert switch.update(s) == "renameat2 unavailable"
    huge = s.first / "data/huge"
    with huge.open("wb") as file:
        file.truncate(10**12)
    assert switch.update(s) == "no room"
    huge.unlink()
    (s.versions / s.version / "lesson").write_text("tampered")
    assert switch.at_start(s) is None
    assert switch.update(s) == "invalid"
    assert s.state()["taken"] == 0


def test_copy_metadata(ready):
    from device_updates import switch

    s = ready
    source = s.first / "data"
    dest = s.copies / "snapshot"
    for item in (source, source / "save"):
        item.chmod(0o700 if item.is_dir() else 0o600)
        os.utime(item, ns=(100, 200))
    switch.copy(source, dest)
    for item in (dest, dest / "save"):
        st = item.stat()
        assert st.st_mode & 0o777 == (0o700 if item.is_dir() else 0o600)
        assert (st.st_atime_ns, st.st_mtime_ns) == (100, 200)


def test_browser_and_battery_absent(ready):
    from device_updates import switch

    s = ready
    profile = s.home / ".config/chromium-kiosk"
    browser = subprocess.Popen([f"--user-data-dir={profile}", "30"], executable="/bin/sleep")
    try:
        assert switch.update(s) == "open"
    finally:
        browser.terminate()
        browser.wait()
    ctl("stop")
    assert not switch.battery(s, 0.02)
    assert not s.current() and s.state()["taken"] == 0


def test_cannot_copy_keeps_the_original(ready):
    from device_updates import switch

    s = ready
    os.mkfifo(s.first / "data/busy")
    assert switch.update(s) == "failed"
    assert (s.first / "data/save").read_text() == "mine"
    assert not list(s.copies.iterdir())
    assert switch.at_start(s) is None
    assert switch.answers(s, None)


def test_repair_does_not_overwrite_a_tracked_sibling(ready):
    from device_updates import switch

    s = ready
    folder = s.versions / s.version
    sibling = folder / "data.part"
    sibling.write_text("lesson")
    switch.point(s, s.version, s.first / "data")
    assert sibling.read_text() == "lesson"


def test_unverified_previous_never_runs(ready):
    from device_updates import switch

    s = ready
    assert switch.update(s) == "updated"
    current = publish(s, 2)
    look(s, 80000)
    assert switch.update(s) == "updated"
    (s.versions / s.version / "lesson").write_text("damaged")
    assert switch.back(s) == "broken"
    assert s.current() == current
    assert switch.answers(s, current)
    assert switch.back(s, first=True) == "back"
    assert switch.answers(s, None)


@pytest.mark.parametrize("runtime", (False, True))
def test_cut_before_drop_in_rename(ready, runtime, monkeypatch):
    from device_updates import switch

    s = ready
    path = switch.trial(s) if runtime else s.switch
    path.parent.mkdir(parents=True, exist_ok=True)
    unrelated = path.parent / "other.part"
    unrelated.write_text("keep")
    replace = os.replace

    def interrupt(src, dest, **kw):
        if dest == path:
            raise KeyboardInterrupt
        replace(src, dest, **kw)

    with monkeypatch.context() as p:
        p.setattr(os, "replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            switch.update(s)
    switch.recover(s)
    assert list(path.parent.iterdir()) == [unrelated]


def test_back_after_rotation(ready):
    from device_updates import switch

    s = ready
    assert switch.update(s) == "updated"
    second = publish(s, 2)
    look(s, 72001)
    assert switch.update(s) == "updated"
    publish(s, 1, "recovery", rotation=True)
    look(s, 144001)
    lesson = s.versions / s.version / "lesson"
    lesson.write_text("damaged")
    assert switch.back(s) == "broken"
    assert s.current() == second
    lesson.write_text("new")
    assert switch.back(s) == "back"
    assert s.current() == s.version


def test_prune_obeys_switch(device):  # noqa: F811
    from device_updates import switch

    s = device
    current = publish(s, 13)
    look(s, 1)
    switch.select(s.switch, current)
    (s.root / "state.json").unlink()
    publish(s, 14)
    look(s, 2)
    switch.prune(s, s.state())
    assert (s.versions / current / "lesson").read_text() == "new"


def test_only_previous_can_skip_signature(ready):
    from device_updates import switch

    s = ready
    with pytest.raises(ValueError):
        switch.go_back(s, s.state(), s.version, False)


def test_slow_battery(ready, monkeypatch):
    from types import SimpleNamespace

    from device_updates import switch

    write(ready.root / "config.json", json.dumps(dict(ready.config(), answer_seconds=0.06)))
    clock = SimpleNamespace(time=time.time, monotonic=lambda: 0, sleep=lambda seconds: None)
    calls = []
    monkeypatch.setattr(switch, "time", clock)

    def delayed(cfg, path, end):
        assert path == "/api/battery"
        assert end == 0.06
        calls.append(path)
        if len(calls) == 1:
            raise OSError
        clock.monotonic = lambda: 0.04
        return {"present": False}

    monkeypatch.setattr(switch, "request", delayed)
    assert switch.at_start(ready)["status"] == "ready"
    assert len(calls) == 2


def third_ready(ready):
    from device_updates import switch

    s = ready
    data = s.first / "data/save"
    assert switch.update(s) == "updated"
    data.write_text("one")
    publish(s, 2)
    look(s, 80000)
    assert switch.update(s) == "updated"
    data.write_text("two")
    note = dict(s.state(), missing=["Second lesson"])
    s.save(note)
    publish(s, 3)
    look(s, 160000)
    return note


@pytest.mark.slow
def test_rollback_cuts(ready):
    third_ready(ready)
    with multiprocessing.get_context("spawn").Pool(12) as pool:
        cuts(pool, ready, "rollback")


def test_failed_third(ready):
    from device_updates import switch

    s = ready
    note = third_ready(s)
    data = s.first / "data/save"
    (s.home / "mode").write_text("third")
    assert switch.update(s) == "failed"
    assert data.read_text() == "two"
    assert s.state()["taken"] == 3 and "waiting" not in s.state()
    for key in ("current", "previous", "before", "missing"):
        assert s.state()[key] == note[key]
    assert switch.back(s, older=True) == "back"
    assert s.current() == s.version and data.read_text() == "one"


@pytest.mark.parametrize("real", [False, True])
def test_old_also_broken(ready, monkeypatch, real):
    from device_updates import switch

    monkeypatch.setattr(switch, "answers", lambda s, *args: real and switch.trial(s).exists())
    assert switch.update(ready) == "broken"


def test_other_thing(ready):
    from device_updates import switch
    from tests.test_device_updates_fetch import git

    assert switch.update(ready) == "updated"
    folder = ready.versions / ready.version
    git(folder, "update-ref", "refs/tags/updates/other/1", ready.commit)
    git(folder, "update-ref", "-d", "refs/tags/updates/course/1")
    write(ready.root / "config.json", json.dumps(dict(ready.config(), thing="other")))
    assert switch.answers(ready, ready.version)


@pytest.mark.parametrize("pending", [True, False])
def test_full_recovery(ready, monkeypatch, pending):
    import errno

    from device_updates import store, switch

    s = ready
    note = dict(s.state(), current=s.version)
    if pending:
        note.update(pending=dict(kind="update", to=s.version))
        (s.copies / "before-1-123").mkdir()
    s.save(note)
    for name in ("before.part", "trial-before"):
        (s.copies / name).mkdir()

    def guard(func):
        def checked(*args):
            if list(s.copies.iterdir()):
                raise OSError(errno.ENOSPC, "full")
            return func(*args)

        return checked

    monkeypatch.setattr(store, "write", guard(store.write))
    monkeypatch.setattr(switch, "point", guard(switch.point))
    switch.recover(s)
    assert s.state()["current"] is None


@pytest.mark.parametrize("full", [False, True])
def test_restart_after_cleanup(ready, monkeypatch, full):
    from device_updates import switch

    s = ready
    start = switch.start
    restarts = []

    def checked(store, version, commit=None):
        if version:
            return False
        restarts.append(list(store.copies.iterdir()))
        return start(store, version, commit)

    point = switch.point

    def fail_restore(store, version, data):
        if data == switch.progress(store):
            raise OSError("full")
        point(store, version, data)

    monkeypatch.setattr(switch, "start", checked)
    if full:
        monkeypatch.setattr(switch, "point", fail_restore)
        with pytest.raises(OSError, match="full"):
            switch.update(s)
    else:
        assert switch.update(s) == "failed"
    assert restarts == [[]]
    assert switch.answers(s, None)


@pytest.mark.parametrize("full", [False, True])
def test_restart_after_failed_return(ready, monkeypatch, full):
    from device_updates import switch

    s = ready
    assert switch.update(s) == "updated"
    start = switch.start
    restarts = []

    def checked(store, version):
        restarts.append(list(store.copies.glob("*.part")))
        return start(store, version)

    def fail_save(note):
        if "interrupted" in note:
            raise OSError("cannot settle")
        save(note)

    save = s.save
    monkeypatch.setattr(shutil, "copyfile", fail_copy("back-"))
    monkeypatch.setattr(switch, "start", checked)
    if full:
        monkeypatch.setattr(s, "save", fail_save)
        with pytest.raises(OSError, match="cannot settle"):
            switch.back(s, older=True)
    else:
        assert switch.back(s, older=True) == "broken"
    assert restarts == [[]]
    assert switch.answers(s, s.version)


def test_update_waits_for_interrupted_return(ready):
    from device_updates import switch

    s = ready
    assert switch.update(s) == "updated"
    publish(s, 2)
    look(s, 80000)
    note = dict(s.state(), interrupted={"kind": "back", "to": None})
    s.save(note)
    assert switch.update(s) == "interrupted"
    assert s.state() == note and s.current() == s.version
    assert switch.back(s) == "back"
    assert switch.update(s) == "updated"
