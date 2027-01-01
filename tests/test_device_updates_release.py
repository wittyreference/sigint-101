# ABOUTME: Exercise publisher commands in a real controlling terminal with disposable keys.
# ABOUTME: Substitute a file transport at the public repository boundary only.
import hashlib
import os
import pty
import re
import select
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from device_updates import fetch, switch
from tests.test_device_updates_fetch import device, git  # noqa: F401
from tests.test_device_updates_switch import running

ROOT = Path(__file__).resolve().parents[1]
NOTE = "device_updates/releases/course/1"


def test_inventory():
    from device_updates.release import SYSTEM

    installer = (ROOT / "deploy/install.sh").read_text()
    copies = re.findall(r'install .*?"\$HERE/([^"]+)"', installer)
    assert len(copies) >= 7
    for name in copies:
        assert "deploy/" + name in SYSTEM
    for name in ("sigint101/battery.py", "sigint101/power_desktop.py", "requirements.txt"):
        assert name in SYSTEM


def test_install(tmp_path):
    report = subprocess.check_output([ROOT / "device_updates/install-publisher.sh", tmp_path])
    prefix = tmp_path / "usr/local"
    for name in (
        "bin/make-update-key",
        "bin/release-update",
        "lib/device-updates/release.py",
        "lib/device-updates/signed.py",
    ):
        path = prefix / name
        assert not path.stat().st_mode & 0o022
        assert hashlib.sha256(path.read_bytes()).hexdigest().encode() in report
        if name.startswith("bin"):
            assert os.access(path, os.X_OK)
            assert (
                "/usr/bin/python3 -I /usr/local/lib/device-updates/release.py" in path.read_text()
            )


def commit(folder):
    git(folder, "add", ".")
    git(folder, "-c", "user.name=Test", "-c", "user.email=<>", "commit", "-qm", "test")
    return git(folder, "rev-parse", "HEAD")


def note(folder, base, back="keeps"):
    path = folder / NOTE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"from: {base}\nback: {back}\nsays: Read this.\n")


@pytest.fixture
def public(device):  # noqa: F811
    s = device
    folder = s.first.parent / "public"
    git(s.first.parent, "clone", "-q", s.remote, folder)
    git(folder, "branch", "-M", "main")
    gh = s.first.parent / "gh"
    gh.write_text('#!/bin/sh\n[ "$*" = "auth status" ] && [ "$PATH" = /usr/bin ]\n')
    gh.chmod(0o755)
    note(folder, s.base)
    s.target = commit(folder)
    git(folder, "push", "-q", "origin", "main")
    note(s.first, s.base, "wrong")
    return s


def terminal(s, *args, replies=(), extra=None, ok=True):
    home = s.first.parent
    fd, slave = pty.openpty()
    try:
        program = (
            "import fcntl,termios; fcntl.ioctl(0,termios.TIOCSCTTY,0); "
            f"import sys; sys.path.insert(0,{str(ROOT)!r}); "
            "from device_updates.release import main; "
            f"main(sys.argv[1:], {s.remote.as_uri()!r}, 'file', {str(home / 'gh')!r})"
        )
        child = subprocess.Popen(
            [sys.executable, "-I", "-c", program, *map(str, args)],
            cwd=s.first,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
            env=dict(
                HOME=str(home),
                PATH="/dev/null",
                SSH_ASKPASS_REQUIRE="force",
                SSH_ASKPASS="/bin/false",
                **(extra or {}),
            ),
        )
    finally:
        os.close(slave)
    output = b""
    answers = iter(replies)
    pending = b""
    try:
        while True:
            if not select.select([fd], [], [], 15)[0]:
                child.kill()
                pytest.fail("terminal stalled " + repr(output))
            try:
                part = os.read(fd, 8192)
            except OSError:
                break
            if not part:
                break
            output += part
            pending += part
            if re.search(rb"(?:passphrase[^\r\n]*:|Publish this key\?) $", pending):
                os.write(fd, next(answers, "no").encode() + b"\n")
                pending = b""
    finally:
        os.close(fd)
        status = child.wait()
    assert (status == 0) == ok, output
    return output.decode().replace("\r", "")


def generate(s):
    result = terminal(s, "make-update-key", replies=["secret", "secret"])
    assert "SHA256:" in result
    public = (s.first.parent / ".ssh/device-update.pub").read_text().strip()
    assert public in result
    (s.keys / "release").write_text(f'release namespaces="git" {public}\n')


def test_protect_key(public):
    for env in (dict(TMUX="session"), dict(CLAUDECODE="1"), dict(CODEX_THREAD_ID="session")):
        terminal(public, "make-update-key", extra=env, ok=False)
    terminal(public, "make-update-key", replies=["", ""], ok=False)
    assert not (public.first.parent / ".ssh/device-update").exists()
    generate(public)
    terminal(public, "make-update-key", ok=False)


def test_publish_and_switch(public, monkeypatch):
    s = public
    generate(s)
    terminal(s, "release-update", replies=["wrong"], ok=False)
    assert not git(s.remote, "tag")
    result = terminal(s, "release-update", replies=["secret"])
    preview = result.split("Enter passphrase")[0]
    assert max(map(len, preview.splitlines())) <= 46
    assert f"\n{s.target}\n" in preview and s.base in preview and "Read this." in preview
    assert git(s.remote, "tag") == "updates/course/1"
    fetch.look(s, 1)
    assert fetch.recheck(s, s.state()["waiting"])["object"] == s.target
    with running(s, monkeypatch):
        assert switch.update(s) == "updated"
        assert s.current().startswith("1-")


def test_recovery(public):
    s = public
    home = s.first.parent
    folder = home / ".ssh"
    folder.mkdir()
    recovery = folder / "recovery.pub"
    shutil.copy(s.keys / "recovery.key.pub", recovery)
    key = s.keys / "other.key.pub"
    args = ("release-update", "--replace-key", key)
    terminal(s, *args)
    file = s.first / "device-key-1"
    assert key.read_text().strip() in file.read_text()
    sock = str(home / "socket")
    env = dict(HOME=str(home), SSH_AUTH_SOCK=sock)
    with subprocess.Popen(["ssh-agent", "-D", "-a", sock], stdout=subprocess.PIPE) as agent:
        try:
            agent.stdout.readline()
            subprocess.run(["ssh-add", s.keys / "recovery.key"], env=env, check=True)
            subprocess.run(
                ["ssh-keygen", "-Y", "sign", "-f", recovery, "-n", "git", file], env=env, check=True
            )
        finally:
            agent.terminate()
    args += ("--signature", str(file) + ".sig")
    terminal(s, *args, replies=["no"], ok=False)
    assert not git(s.remote, "tag")
    terminal(s, *args, replies=["yes"])
    fetch.look(s, 1)
    assert key.read_text().strip() in (s.keys / "release").read_text()


def test_check(tmp_path):
    git(tmp_path, "init", "-q")
    for name in ("sigint101", "lesson_packs"):
        shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    base = commit(tmp_path)
    note(tmp_path, base)
    power = tmp_path / "sigint101/power.py"
    original = power.read_bytes()
    power.write_bytes(original + b"\n")
    commit(tmp_path)

    def check():
        return subprocess.run(
            [sys.executable, ROOT / "device_updates/release.py", "check", "1"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=120,
        )

    result = check()
    assert result.returncode and "power.py" in result.stderr
    power.write_bytes(original)
    app = tmp_path / "sigint101/app.py"
    app.write_text(
        app.read_text().replace(
            "state.progress.ensure_store_id()",
            """state.progress.ensure_store_id()
            with sqlite3.connect(state.data_dir / "progress.db") as db:
                db.execute("UPDATE sort_answers SET choice='changed'")""",
        )
    )
    commit(tmp_path)
    result = check()
    assert result.returncode and "sort_answers" in result.stdout, result.stderr
    note(tmp_path, base, "loses\nmissing: The card answer.")
    commit(tmp_path)
    result = check()
    assert result.returncode == 0, result.stderr


def test_preview_for_multiple_bases(capsys):
    from device_updates.release import show

    bases = ["a" * 40, "b" * 40]
    data = f"object {bases[0]}\nfrom: {' '.join(bases)}\nsays: {'界' * 160}\n"
    show(data.encode())
    preview = capsys.readouterr().out
    assert preview.replace("\n", "") == data.replace("\n", "")
    assert max(map(len, preview.splitlines())) <= 46


def test_publisher_checks_system_before_signing(public):
    s = public
    folder = s.first.parent / "public"
    git(folder, "reset", "--soft", "HEAD^")
    (folder / "requirements.txt").write_text("extra")
    commit(folder)
    git(folder, "push", "-q", "-f", "origin", "main")
    generate(s)
    output = terminal(s, "release-update", ok=False)
    assert "requirements.txt" in output and "passphrase" not in output
    assert not git(s.remote, "tag")


def test_full_logbook(tmp_path):
    import sqlite3

    from sigint101 import progress
    from sigint101.capture_store import CaptureStore

    destination = tmp_path / "books"
    subprocess.run(
        [sys.executable, "-I", ROOT / "tools/update_logbook.py", "--fill", destination], check=True
    )
    answers, stages, lessons = set(), set(), set()
    for book in destination.iterdir():
        assert CaptureStore(book).catalog()
        for db in ("progress.db", "exam.db"):
            with sqlite3.connect(book / db) as conn:
                for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                    assert conn.execute(f'SELECT * FROM "{table}"').fetchone()
                if db == "progress.db":
                    answers.update(conn.execute("SELECT lesson_id,kind,body FROM responses"))
                    stages.update(conn.execute("SELECT lesson_id,stage FROM stages"))
                    lessons.update(row[0] for row in conn.execute("SELECT lesson_id FROM progress"))
    assert progress.RETIRED_ANSWER_KEYS <= answers
    assert progress.RETIRED_LESSONS <= lessons
    for lesson, spec in progress.STAGE_LAYOUT_MIGRATIONS.items():
        assert {(lesson, stage) for stage in spec["from_order"]} <= stages


def test_link_must_work_for_saved_recordings(tmp_path):
    git(tmp_path, "init", "-q")
    for name in ("sigint101", "lesson_packs"):
        shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    base = commit(tmp_path)
    app = tmp_path / "sigint101/app.py"
    app.write_text(app.read_text().replace('(REPO_DIR / "data").resolve()', 'REPO_DIR / "data"'))
    target = commit(tmp_path)
    result = subprocess.run(
        [sys.executable, "-I", ROOT / "tools/update_logbook.py", base, target],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode and "recording" in result.stderr


@pytest.mark.parametrize("missing", [True, False])
def test_login_before_passphrase(public, missing):
    generate(public)
    gh = public.first.parent / "gh"
    if missing:
        gh.unlink()
    else:
        gh.write_text("#!/bin/sh\nexit 1\n")
    output = terminal(public, "release-update", ok=False)
    assert "gh" in output and "passphrase" not in output
    assert ("missing" if missing else "gh auth login") in output


def test_publish_environment(tmp_path, monkeypatch):
    from device_updates import signed

    calls = []
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GH_TOKEN", "unused")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: calls.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0, b""),
    )
    signed.git(tmp_path, "clone", signed.REPOSITORY)
    signed.git(tmp_path, "push", signed.REPOSITORY)
    signed.git(tmp_path, "ls-remote", signed.REPOSITORY)
    for index, (cmd, kwargs) in enumerate(calls):
        env = kwargs["env"]
        assert env["GIT_ALLOW_PROTOCOL"] == "https"
        assert "GH_TOKEN" not in env and env["PATH"] == "/usr/bin"
        assert env["HOME"] == (str(tmp_path) if index == 1 else "/dev/null")
        assert ("credential.helper=!/usr/bin/gh auth git-credential" in cmd) == (index == 1)
    assert calls[0][1]["timeout"] == 1800


def test_system_scripts(tmp_path):
    from device_updates import release

    git(tmp_path, "init", "-q")
    (tmp_path / "deploy").mkdir()
    scripts = [tmp_path / "deploy" / name for name in ("install.sh", "provision.sh")]
    for script in scripts:
        script.write_text('  # first\nstep "old"\nrun # original\n')
    base = commit(tmp_path)
    note(tmp_path, base)
    (tmp_path / "bootstrap.sh").touch()
    (tmp_path / "githooks").mkdir()
    (tmp_path / "githooks/pre-commit").touch()
    harmless = """# second
  say 'fixed'
echo "also fixed"
run # original
"""
    for script in scripts:
        script.write_text(harmless)
    release.course(tmp_path, 1, commit(tmp_path))
    for script in scripts:
        for change in (
            'step "$var"',
            'say "`cmd`"',
            'echo "text" >file',
            "apt install extra",
            'step "text" # note',
            'echo "a"; run; echo "b"',
            "",
        ):
            script.write_text(harmless + change + "\n")
            with pytest.raises(ValueError, match=script.name):
                release.course(tmp_path, 1, commit(tmp_path))
        script.write_text(harmless.replace("original", "changed"))
        with pytest.raises(ValueError, match=script.name):
            release.course(tmp_path, 1, commit(tmp_path))
        script.write_text(harmless)
