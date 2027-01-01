# ABOUTME: Switch the course under both admission locks and verify the running commit.
# ABOUTME: The persistent unit selects the code, an exchanged marker selects the progress.
import ctypes
import fcntl
import http.client
import json
import os
import re
import shutil
import stat
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .fetch import FAILURES, git, previous_commit, protected_versions, recheck
from .signed import require
from .store import publish, sync, write


@contextmanager
def course_lock(s):
    cache = s.home / ".cache"
    directory = cache / "sigint101"
    cache.mkdir(exist_ok=True)
    require(not cache.is_symlink())
    directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(os.fstat(fd).st_uid == os.getuid() and not cache.is_symlink())
        os.fchmod(fd, 0o700)
        require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o700)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open("install.lock", flags, 0o600, dir_fd=fd), "a") as lock:
            info = os.fstat(lock.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid())
            require(os.path.samestat(info, (directory / "install.lock").lstat()))
            require(directory.resolve() == s.home.resolve() / ".cache/sigint101")
            deadline = time.monotonic() + 10
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
            yield
    finally:
        os.close(fd)


def request(cfg, path, deadline):
    url = urlsplit(cfg["address"])
    conn = http.client.HTTPConnection(
        url.hostname, url.port, timeout=min(2, max(0.001, deadline - time.monotonic()))
    )
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        require(response.status == 200)
        if path != "/":
            result = json.loads(response.read(65536))
            require(isinstance(result, dict))
            return result
    finally:
        conn.close()


def battery(s, seconds):
    cfg = s.config()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            value = request(cfg, "/api/battery", end)
            return (
                value.get("present") is False
                or value.get("charging") is True
                or value.get("percent", 0) >= 30
            )
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            time.sleep(min(1, max(0, end - time.monotonic())))
    return False


def answers(s, version, commit=None):
    cfg = s.config()
    folder = s.versions / version if version else Path(cfg["first_folder"])
    if not commit:
        try:
            ref = (
                f"refs/tags/updates/{cfg['thing']}/{version.split('-')[0]}^{{commit}}"
                if version
                else "HEAD"
            )
            commit = git(folder, "rev-parse", ref).decode().strip()
        except FAILURES:
            return False
    end = time.monotonic() + cfg["answer_seconds"]
    hits = 0
    while time.monotonic() < end:
        try:
            require(request(cfg, "/api/version", end).get("commit") == commit)
            request(cfg, "/", end)
            hits += 1
            if hits == 3:
                return time.monotonic() <= end
        except (OSError, ValueError, http.client.HTTPException):
            hits = 0
        time.sleep(min(1, max(0, end - time.monotonic())))
    return False


def control(s, action, *args):
    cfg = s.config()
    unit = [] if action == "daemon-reload" else [cfg["service"]]
    return subprocess.run(
        [cfg.get("systemctl", "systemctl"), "--user", action, *args, *unit],
        check=True,
        timeout=90,
        stdout=subprocess.PIPE,
    ).stdout.strip()


def stop(s):
    control(s, "stop")
    require(control(s, "show", "-p", "ActiveState", "--value") in (b"inactive", b"failed"))


def start(s, version, commit=None):
    control(s, "daemon-reload")
    control(s, "reset-failed")
    control(s, "start")
    return answers(s, version, commit)


def trial(s):
    runtime = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    return runtime / "systemd/user" / s.switch.parent.name / "60-device-updates-trial.conf"


def select(path, version):
    if version:
        path.parent.mkdir(parents=True, exist_ok=True)
        sync(path.parent.parent)
        write(
            path,
            f"[Service]\nWorkingDirectory=%h/.local/state/device-updates/versions/{version}\n"
            "Environment=PYTHONPYCACHEPREFIX=%h/.cache/device-updates/pycache\n",
        )
    elif path.exists():
        path.unlink()
        sync(path.parent)


def point(s, version, data):
    link = s.versions / version / "data"
    part = s.versions / (version + ".link.part")
    part.unlink(missing_ok=True)
    part.symlink_to(data)
    publish(part, link)
    sync(s.versions)


def copy_item(source, dest, marker=None):
    # copy2 reads the source before taking its stat, losing its original atime.
    info = source.lstat()
    if stat.S_ISDIR(info.st_mode):
        dest.mkdir(mode=0o700)
        for child in source.iterdir():
            copy_item(child, dest / child.name)
        if marker:
            write(dest / marker, "")
    else:
        shutil.copyfile(source, dest, follow_symlinks=False)
    shutil.copystat(source, dest, follow_symlinks=False)
    os.utime(dest, ns=(info.st_atime_ns, info.st_mtime_ns), follow_symlinks=False)
    if not stat.S_ISLNK(info.st_mode):
        sync(dest)


def copy(source, dest, marker=None):
    part = dest.with_suffix(".part")
    copy_item(source, part, marker)
    publish(part, dest)


rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)


def exchange(data, backup):
    if not rename:
        raise OSError("Restoring saved progress requires renameat2")
    if rename(-100, bytes(data), -100, bytes(backup), 2):  # AT_FDCWD, RENAME_EXCHANGE
        raise OSError(ctypes.get_errno(), "renameat2 exchange failed")
    sync(data.parent)
    sync(backup.parent)


def progress(s):
    return Path(s.config()["first_folder"]) / "data"


def can_restore(s):
    return bool(rename and progress(s).stat().st_dev == s.copies.stat().st_dev)


def prune(s, note):
    history = note.get("interrupted", {}).get("history", {})
    copies = {source.get(k) for source in (note, history) for k in ("before", "saved")}
    versions = protected_versions(s, note) | {note.get("waiting")}
    for folder, keep in ((s.versions, versions), (s.copies, copies)):
        for path in folder.iterdir():
            if path.name not in keep and path.is_dir():
                shutil.rmtree(path)


def discard_scratch(s):
    s.cleanup()
    for path in s.copies.glob("trial-*"):
        shutil.rmtree(path)
    for unit in (trial(s), s.switch):
        for part in unit.parent.glob(unit.name + ".*.part"):
            part.unlink()


def settle(s, note):
    discard_scratch(s)
    # Never infer an exchange from which code booted. A learner may already
    # have written answers with the old code on today's data.
    current = s.current()
    note["current"] = current
    job = note.pop("pending")
    marker = job.get("marker")
    if job["kind"] == "update":
        if current == job["to"]:
            note.update(previous=job["from"], before=job["copy"], missing=job["missing"])
            note.pop("waiting", None)
            note.pop("manual", None)
            note.pop("saved", None)
        else:
            note["manual"] = job["to"]
    elif marker and not (progress(s) / marker).exists():
        note["interrupted"] = job
    elif current == job["to"]:
        note.pop("interrupted", None)
        note.pop("before", None)
        note.pop("missing", None)
        note["previous"] = None
        note.update(job.get("history", {}))
        if marker:
            note.update(saved=job["copy"], clear=marker)
    prune(s, note)
    if job["kind"] == "update" and current != job["to"]:
        point(s, job["to"], progress(s))
    # A kill after this save leaves no pending job to trigger a reload.
    control(s, "daemon-reload")
    s.save(note)
    clear_marker(s, note)


def clear_marker(s, note):
    if "clear" in note:
        (progress(s) / note.pop("clear")).unlink(missing_ok=True)
        sync(progress(s))
        s.save(note)


def recover(s):
    note = s.state()
    if trial(s).exists() or "pending" in note:
        with course_lock(s):
            if trial(s).exists():
                stop(s)
                select(trial(s), None)
            # A kill can also fall between unlink and daemon-reload.
            control(s, "daemon-reload")
            control(s, "reset-failed")
            if "pending" in note:
                settle(s, note)
                return note
    discard_scratch(s)
    clear_marker(s, note)
    if note.get("current") != s.current():
        note.update(current=s.current(), previous=None)
        s.save(note)
    return note


def go_back(s, note, target, older):
    data = progress(s)
    job = {"kind": "back", "to": target}
    pending = note.get("pending", {})
    if pending.get("kind") == "update":
        # Keep X's own way back while the exchange uses the copy made for N.
        job["history"] = {k: note[k] for k in ("previous", "before", "missing") if k in note}
        note.update(before=pending["copy"], previous=target, missing=pending["missing"])
        note.pop("waiting", None)
    elif "history" in note.get("interrupted", {}):
        job["history"] = note["interrupted"]["history"]
    if older:
        if not can_restore(s):
            raise OSError("Restoring progress requires renameat2 on one filesystem")
        job.update(marker=".restore-" + uuid.uuid4().hex, copy=f"back-{time.time_ns()}")
    note["pending"] = job
    s.save(note)
    if older:
        copy(s.copies / note["before"], s.copies / job["copy"], job["marker"])
    stop(s)
    commit = previous_commit(s, target) if target else None
    select(s.switch, target)
    if older:
        exchange(data, s.copies / job["copy"])
    ok = start(s, target, commit)
    settle(s, note)
    return "back" if ok else "broken"


def install(s, note, report=None):
    version = note["waiting"]
    try:
        info = recheck(s, version)
    except FAILURES:
        return "invalid"
    data = progress(s)
    if not s.room(data):
        return "no room"
    if not battery(s, 2):
        return "low"
    old = s.current()
    name = f"before-{info['number']}-{time.time_ns()}"
    job = {"kind": "update", "from": old, "to": version, "copy": name, "missing": info["missing"]}
    note.update(pending=job, taken=max(note["taken"], info["number"]))
    scratch = s.copies / ("trial-" + name)
    try:
        s.save(note)
        if report:
            report(1)
        stop(s)
        if report:
            report(2)
        copy(data, s.copies / name)
        copy(data, scratch)
        if report:
            report(3)
        point(s, version, scratch)
        select(trial(s), version)
        require(start(s, version, info["object"]))
        stop(s)
        select(trial(s), None)
        control(s, "daemon-reload")
        point(s, version, data)
        if report:
            report(4)
        select(s.switch, version)
        require(start(s, version, info["object"]))
    except FAILURES:
        stop(s)
        select(trial(s), None)
        if s.current() == version:
            shutil.rmtree(scratch)
            result = go_back(s, note, old, True)
            return "failed" if result == "back" else result
        try:
            settle(s, note)
        finally:
            ok = start(s, old)
        return "failed" if ok else "broken"
    settle(s, note)
    return "updated"


def course_open(s):
    profile = s.home / ".config/chromium-kiosk"
    return (
        subprocess.call(
            ["pgrep", "-f", f"[u]ser-data-dir={re.escape(str(profile))}"],
            stdout=subprocess.DEVNULL,
        )
        != 1
    )


def change(s, backwards, older=False, first=False, report=None):
    with s.lock() as held:
        if not held:
            return
        note = recover(s)
        if not backwards and note.get("interrupted"):
            return "interrupted"
        with course_lock(s):
            if course_open(s):
                return "open"
            if (older or not backwards) and not can_restore(s):
                return "renameat2 unavailable" if not rename else "different filesystems"
            if not backwards:
                return install(s, note, report)
            target = note.get("interrupted", {}).get("to", note.get("previous"))
            try:
                return go_back(s, note, None if first else target, older)
            except FAILURES:
                stop(s)
                try:
                    if "pending" in note:
                        settle(s, note)
                finally:
                    start(s, s.current())
                return "broken"


def update(s, report=None):
    return change(s, False, report=report)


def back(s, older=False, first=False):
    return change(s, True, older, first)


def at_start(s):
    with s.lock() as held:
        if not held:
            return
        note = recover(s)
        current = s.current()
        ok = not current or answers(s, current)
        if note.get("interrupted"):
            return dict(status="interrupted", older=can_restore(s), note=note)
        if not ok:
            return dict(status="broken", note=note)
        waiting = note.get("waiting")
        if not waiting or waiting == note.get("manual") or note.get("problem"):
            return
        now = time.time()
        if note.get("deferred", 0) > now:
            note["deferred"] = now
            s.save(note)
        if "deferred" in note and now - note["deferred"] < 7 * 86400:
            return
        try:
            info = recheck(s, waiting)
            if s.room(progress(s)) and battery(s, s.config()["answer_seconds"]):
                return dict(status="ready", info=info, note=note)
        except FAILURES:
            return
