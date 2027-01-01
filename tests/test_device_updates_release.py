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
    note(folder, s.base)
    s.target = commit(folder)
    git(folder, "push", "-q", "origin", "main")
    note(s.first, s.base, "wrong")
    return s


def terminal(s, *args, replies=(), extra=None, ok=True):
    home = s.first.parent
    pid, fd = pty.fork()
    if not pid:
        os.chdir(s.first)
        program = (
            f"import sys; sys.path.insert(0,{str(ROOT)!r}); "
            "from device_updates.release import main; "
            f"main(sys.argv[1:], {s.remote.as_uri()!r}, 'file')"
        )
        os.execve(
            sys.executable,
            [sys.executable, "-I", "-c", program, *map(str, args)],
            dict(
                HOME=str(home),
                PATH="/dev/null",
                SSH_ASKPASS_REQUIRE="force",
                SSH_ASKPASS="/bin/false",
                **(extra or {}),
            ),
        )
    output = b""
    answers = iter(replies)
    pending = b""
    try:
        while True:
            if not select.select([fd], [], [], 15)[0]:
                os.kill(pid, 9)
                pytest.fail("terminal stalled " + repr(output))
            try:
                part = os.read(fd, 8192)
            except OSError:
                break
            if not part:
                break
            output += part
            pending += part
            if pending.rstrip().endswith((b":", b"?")):
                os.write(fd, next(answers, "no").encode() + b"\n")
                pending = b""
    finally:
        os.close(fd)
        status = os.waitpid(pid, 0)[1]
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
    env = dict(SSH_AUTH_SOCK=sock)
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
