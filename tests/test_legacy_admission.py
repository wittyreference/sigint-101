# ABOUTME: Tests Slice A's shared legacy admission lock (~/.cache/sigint101/install.lock) across
# ABOUTME: deploy/provision.sh, deploy/install.sh, and deploy/kiosk/start-kiosk.sh (Open/Exit).

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from tests.test_kiosk_deploy import INSTALL, LAUNCHER, Box, _stub
from tests.test_provision import PROVISION, ProvisionBox
from tests.test_provision import _stub as _prov_stub

BASH = shutil.which("bash")


def _subdir(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _make_enrolled_root(home: Path) -> Path:
    root = home / ".local" / "state" / "sigint101-updater"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    sel = root / "current.json"
    sel.write_text('{"format_version": 2, "mode": "legacy"}\n', encoding="utf-8")
    sel.chmod(0o600)
    return sel


def _prepare_install_lock(home: Path) -> Path:
    lock_dir = home / ".cache" / "sigint101"
    lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_dir.chmod(0o700)
    lock = lock_dir / "install.lock"
    lock.touch(exist_ok=True)
    return lock


def _wait_until(predicate, *, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_standalone_provision_blocks_on_held_install_lock_and_refuses_enrolled_root(tmp_path):
    """Red 1 on main: standalone provision.sh mutates checkout while install.lock is held."""
    box = ProvisionBox(_subdir(tmp_path, "held"))
    for tool in ("chmod", "ls"):
        found = shutil.which(tool)
        assert found
        if not (box.bin / tool).exists():
            (box.bin / tool).symlink_to(found)

    # Wire git pull --ff-only and bootstrap.sh to perform observable fixture writes in the checkout.
    pull_marker = box.home / "sigint-101" / ".pull-ran"
    venv_marker = box.home / "sigint-101" / ".venv-ran"
    _prov_stub(
        box.bin / "git",
        f'echo "git $*" >> "{box.log}"\n'
        'case "$*" in\n'
        '  *"remote get-url"*) echo "https://github.com/wittyreference/sigint-101" ;;\n'
        '  *"rev-parse --abbrev-ref"*) echo main ;;\n'
        '  *"rev-parse HEAD"*) echo 1111111111111111 ;;\n'
        '  *"ls-remote"*) printf "2222222222222222\\trefs/heads/main\\n" ;;\n'
        f'  *"pull --ff-only"*) echo pulled > "{pull_marker}" ;;\n'
        'esac\n'
        'exit 0',
    )
    _prov_stub(
        box.home / "sigint-101" / ".venv" / "bin" / "python",
        'exit 1',
    )
    _prov_stub(
        box.home / "sigint-101" / "bootstrap.sh",
        f'echo bootstrapped > "{venv_marker}"\nexit 0',
    )

    lock = _prepare_install_lock(box.home)
    env = {
        **box.env,
        "SIGINT101_TESTING": "1",
        "SIGINT101_TEST_INSTALL_WAIT_S": "1",
    }
    with open(lock, "a+", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        res = subprocess.run(
            [BASH, str(PROVISION)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    assert not pull_marker.exists(), "standalone provision.sh mutated checkout while lock was held"
    assert not venv_marker.exists(), "standalone provision.sh ran bootstrap.sh while lock was held"
    assert res.returncode == 1, (res.stdout, res.stderr)
    assert "install.sh" not in box.calls()

    # Enrolled root under canonical HOME is refused with zero writes (even if env override set).
    _make_enrolled_root(box.home)
    alt_root = tmp_path / "alt-unenrolled-root"
    alt_root.mkdir()
    res_enrolled = subprocess.run(
        [BASH, str(PROVISION)],
        env={**env, "SIGINT101_UPDATER_ROOT": str(alt_root)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_enrolled.returncode == 1, (res_enrolled.stdout, res_enrolled.stderr)
    assert not pull_marker.exists()
    assert not venv_marker.exists()

    # Symlinked current.json fails closed too.
    sel = box.home / ".local" / "state" / "sigint101-updater" / "current.json"
    sel.unlink()
    sel.symlink_to(tmp_path / "nonexistent-target")
    res_sym = subprocess.run(
        [BASH, str(PROVISION)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_sym.returncode == 1, (res_sym.stdout, res_sym.stderr)
    assert not pull_marker.exists()

    # Read-only --check on a fresh unenrolled box makes zero lock or checkout writes.
    chk_box = ProvisionBox(_subdir(tmp_path, "check"))
    res_chk = subprocess.run(
        [BASH, str(PROVISION), "--check"],
        env=chk_box.env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_chk.returncode == 0, (res_chk.stdout, res_chk.stderr)
    assert not (chk_box.home / ".cache" / "sigint101" / "install.lock").exists()


def test_queued_installer_wakes_after_enrollment_and_refuses_without_writing(tmp_path):
    """Red 2 on main: an install.sh queued on install.lock wakes after enrollment and writes."""
    box = Box(_subdir(tmp_path, "queued"))
    try:
        lock = _prepare_install_lock(box.home)
        unit_dst = box.home / ".config" / "systemd" / "user" / "sigint101.service"
        alt_root = tmp_path / "alt-empty-root"
        alt_root.mkdir()

        with open(lock, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            proc = subprocess.Popen(
                ["bash", str(INSTALL)],
                env=box.env(
                    SIGINT101_TESTING="1",
                    SIGINT101_TEST_INSTALL_WAIT_S="10",
                    SIGINT101_UPDATER_ROOT=str(alt_root),
                ),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                # Wait until install.sh is genuinely queued waiting for install.lock.
                stderr_chunks: list[bytes] = []
                assert proc.stderr is not None
                err_fd = proc.stderr.fileno()
                os.set_blocking(err_fd, False)

                def _is_waiting() -> bool:
                    try:
                        chunk = os.read(err_fd, 4096)
                    except BlockingIOError:
                        chunk = b""
                    if chunk:
                        stderr_chunks.append(chunk)
                    return b"waiting for it" in b"".join(stderr_chunks)

                assert _wait_until(_is_waiting, timeout=5.0), (
                    f"install.sh never queued on install.lock: {b''.join(stderr_chunks)!r}"
                )
                assert proc.poll() is None

                # Publish enrolled selector while still holding install.lock, then release lock.
                _make_enrolled_root(box.home)
                fcntl.flock(held, fcntl.LOCK_UN)

                os.set_blocking(err_fd, True)
                stdout, rest_err = proc.communicate(timeout=20)
                stderr = b"".join(stderr_chunks).decode("utf-8", "replace") + rest_err
            except BaseException:
                proc.kill()
                proc.wait(timeout=5)
                raise

        assert not unit_dst.exists(), "queued install.sh wrote unit file after root was enrolled"
        assert proc.returncode == 1, (stdout, stderr)
        assert box.calls("systemctl") == []
        assert box.calls("sudo") == []
    finally:
        box.close()


def test_first_desktop_open_with_missing_lock_creates_locks_keeps_parent_fd_and_closes_in_child(
    tmp_path,
):
    """Red 3 on main: first desktop Open with lock missing clears Exit flag and opens Chromium."""
    # (A) Missing lock on an enrolled root: must create/validate lock, detect enrollment, refuse!
    enrolled_box = Box(_subdir(tmp_path, "open-enrolled"))
    try:
        enrolled_box.flag.write_text("exit requested\n", encoding="utf-8")
        _make_enrolled_root(enrolled_box.home)
        lock_path = enrolled_box.home / ".cache" / "sigint101" / "install.lock"
        assert not lock_path.exists()

        res_enr = enrolled_box.run(LAUNCHER, "open")
        assert enrolled_box.flag.exists(), "desktop Open cleared Exit flag on an enrolled root"
        assert res_enr.returncode == 1, (res_enr.stdout, res_enr.stderr)
        assert lock_path.is_file() and not lock_path.is_symlink()
        assert (lock_path.parent.stat().st_mode & 0o7777) == 0o700
        assert enrolled_box.flag.exists(), "desktop Open cleared Exit flag on an enrolled root"
        assert enrolled_box.calls("systemctl") == []
        assert enrolled_box.launches(wait=0.2) == []
    finally:
        enrolled_box.close()

    # (B) Missing lock on an unenrolled root: creates/locks install.lock, holds fd 7 across
    # rm -f $FLAG + wait_for_server, and closes fd 7 in the lasting Chromium child!
    open_box = Box(_subdir(tmp_path, "open-fresh"))
    child_pid_file = tmp_path / "chromium-child.pid"
    lock_probe_file = tmp_path / "lock-during-start.txt"
    curl_once = tmp_path / "curl-once"
    try:
        open_box.flag.write_text("exit requested\n", encoding="utf-8")
        lock_path = open_box.home / ".cache" / "sigint101" / "install.lock"
        assert not lock_path.exists()

        _stub(
            open_box.bin,
            "curl",
            f'if [ ! -e "{curl_once}" ]; then touch "{curl_once}"; exit 1; fi\nexit 0',
        )
        # During wait_for_server's systemctl start, probe whether parent holds install.lock!
        _stub(
            open_box.bin,
            "systemctl",
            f'echo "systemctl $*" >> "{open_box.log}"\n'
            f'if [ ! -f "{lock_path}" ]; then\n'
            f'  echo MISSING > "{lock_probe_file}"\n'
            f'elif flock -n "{lock_path}" true; then\n'
            f'  echo UNLOCKED > "{lock_probe_file}"\n'
            'else\n'
            f'  echo LOCKED > "{lock_probe_file}"\n'
            'fi\n'
            'exit 0',
        )
        # Lasting child process representing Chromium staying open after `open` returns.
        # Close stdio so subprocess.run(capture_output=True) returns as soon as `open` finishes.
        real_sleep = shutil.which("sleep")
        _stub(
            open_box.bin,
            "chromium",
            f'echo $$ > "{child_pid_file}"\n'
            f'echo "chromium $*" >> "{open_box.log}"\n'
            f'exec "{real_sleep}" 30 </dev/null >/dev/null 2>&1',
        )

        res_ok = open_box.run(LAUNCHER, "open")
        assert res_ok.returncode == 0, (res_ok.stdout, res_ok.stderr)
        assert not open_box.flag.exists(), "desktop Open did not clear Exit flag on unenrolled root"
        assert lock_path.is_file() and not lock_path.is_symlink()
        assert (lock_path.parent.stat().st_mode & 0o7777) == 0o700
        assert lock_probe_file.read_text(encoding="utf-8").strip() == "LOCKED", (
            "desktop Open did not hold validated install.lock through protected startup steps"
        )
        assert _wait_until(child_pid_file.exists, timeout=3.0)
        child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
        try:
            # Child is still alive; exclusive flock on install.lock MUST succeed immediately!
            os.kill(child_pid, 0)
            with open(lock_path, "a+", encoding="utf-8") as probe_fd:
                fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(probe_fd, fcntl.LOCK_UN)
        finally:
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    finally:
        open_box.close()

    # (C) Exclusive install.lock held -> desktop Open returns 75 without clearing Exit flag.
    busy_box = Box(_subdir(tmp_path, "open-busy"))
    try:
        busy_box.flag.write_text("exit requested\n", encoding="utf-8")
        lock_path = _prepare_install_lock(busy_box.home)
        with open(lock_path, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            res_busy = busy_box.run(LAUNCHER, "open")
        assert res_busy.returncode == 75, (res_busy.stdout, res_busy.stderr)
        assert busy_box.flag.exists(), "desktop Open cleared Exit flag while install.lock was held"
        assert busy_box.calls("systemctl") == []
        assert busy_box.launches(wait=0.2) == []
    finally:
        busy_box.close()


def test_nested_installer_refuses_unlocked_fd7_naming_right_inode(tmp_path):
    """Red 4 on main: nested install.sh handed an unlocked fd 7 naming install.lock writes."""
    box = Box(_subdir(tmp_path, "unlocked-fd7"))
    try:
        lock = _prepare_install_lock(box.home)
        unit_dst = box.home / ".config" / "systemd" / "user" / "sigint101.service"

        def _run_with_fd7(*, lock_mode: int | None, competing_holder: bool = False):
            holder = None
            try:
                if competing_holder:
                    holder = open(lock, "a+", encoding="utf-8")
                    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)

                helper = (
                    "import fcntl, os, sys\n"
                    "lock_path, mode_s, bash_bin, script = sys.argv[1:5]\n"
                    "fd = os.open(lock_path, os.O_WRONLY | os.O_APPEND)\n"
                    "if mode_s == 'EX':\n"
                    "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                    "elif mode_s == 'SH':\n"
                    "    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)\n"
                    "if fd != 7:\n"
                    "    os.dup2(fd, 7)\n"
                    "    os.close(fd)\n"
                    "os.set_inheritable(7, True)\n"
                    "os.execv(bash_bin, [bash_bin, script])\n"
                )
                mode_arg = (
                    "EX"
                    if lock_mode == fcntl.LOCK_EX
                    else ("SH" if lock_mode == fcntl.LOCK_SH else "NONE")
                )
                return subprocess.run(
                    [
                        "/usr/bin/python3",
                        "-I",
                        "-S",
                        "-B",
                        "-c",
                        helper,
                        str(lock),
                        mode_arg,
                        BASH,
                        str(INSTALL),
                    ],
                    env=box.env(
                        SIGINT101_INSTALL_LOCK_INHERITED="7",
                        SIGINT101_TESTING="1",
                        SIGINT101_TEST_INSTALL_WAIT_S="1",
                    ),
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
            finally:
                if holder is not None:
                    holder.close()

        # (A) Unlocked fd 7 naming the exact right inode (no competing holder) -> MUST refuse!
        res_unlocked = _run_with_fd7(lock_mode=None, competing_holder=False)
        assert not unit_dst.exists(), "install.sh wrote unit file with unlocked inherited fd 7"
        assert res_unlocked.returncode == 1, (res_unlocked.stdout, res_unlocked.stderr)
        assert box.calls("systemctl") == []
        assert box.calls("sudo") == []

        # (B) Unlocked fd 7 naming the right inode while a competing holder holds LOCK_EX -> refuse!
        res_competing = _run_with_fd7(lock_mode=None, competing_holder=True)
        assert res_competing.returncode == 1, (res_competing.stdout, res_competing.stderr)
        assert not unit_dst.exists()
        assert box.calls("systemctl") == []

        # (C) Shared-locked (LOCK_SH) fd 7 naming the right inode -> refuse (must be exclusive)!
        res_shared = _run_with_fd7(lock_mode=fcntl.LOCK_SH, competing_holder=False)
        assert res_shared.returncode == 1, (res_shared.stdout, res_shared.stderr)
        assert not unit_dst.exists()
        assert box.calls("systemctl") == []

        # (D) Genuinely LOCK_EX-held fd 7 naming the right inode -> adopted cleanly and installs!
        res_valid = _run_with_fd7(lock_mode=fcntl.LOCK_EX, competing_holder=False)
        assert res_valid.returncode == 0, (res_valid.stdout, res_valid.stderr)
        assert unit_dst.is_file()
        assert any("daemon-reload" in c for c in box.calls("systemctl"))

        # (E) Concurrent legacy writers queue cleanly: a second install.sh started while
        # standalone provision.sh holds install.lock waits and runs once provision finishes.
        q_box = ProvisionBox(_subdir(tmp_path, "nested-real"))
        real_install = q_box.home / "sigint-101" / "deploy" / "install.sh"
        shutil.copytree(
            INSTALL.parent / "kiosk",
            q_box.home / "sigint-101" / "deploy" / "kiosk",
        )
        shutil.copytree(
            INSTALL.parent / "system",
            q_box.home / "sigint-101" / "deploy" / "system",
        )
        shutil.copytree(
            INSTALL.parent / "desktop",
            q_box.home / "sigint-101" / "deploy" / "desktop",
        )
        (q_box.home / "sigint-101" / "sigint101" / "static").mkdir(parents=True)
        (q_box.home / "sigint-101" / "sigint101" / "static" / "fonts").symlink_to(
            INSTALL.parent.parent / "sigint101" / "static" / "fonts"
        )
        shutil.copyfile(INSTALL, real_install)
        real_install.chmod(0o755)
        shutil.copyfile(PROVISION, q_box.home / "sigint-101" / "deploy" / "provision.sh")
        shutil.copyfile(
            INSTALL.parent / "watchdog_helper.py",
            q_box.home / "sigint-101" / "deploy" / "watchdog_helper.py",
        )
        for tool in ("bash", "install", "sed", "touch", "cp"):
            if not (q_box.bin / tool).exists():
                found = shutil.which(tool)
                if found:
                    (q_box.bin / tool).symlink_to(found)
        _prov_stub(q_box.bin / "loginctl", "exit 0")
        _prov_stub(q_box.bin / "pgrep", "exit 1")
        _prov_stub(q_box.bin / "gsettings", "exit 0")
        _prov_stub(q_box.bin / "fc-cache", "exit 0")
        _prov_stub(q_box.bin / "pkill", "exit 0")
        res_nested = subprocess.run(
            [BASH, str(PROVISION)],
            env=q_box.env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res_nested.returncode == 0, (res_nested.stdout, res_nested.stderr)
        assert (q_box.home / ".config" / "systemd" / "user" / "sigint101.service").is_file()
        nested_lock = q_box.home / ".cache" / "sigint101" / "install.lock"
        assert nested_lock.is_file()
        # Lock is released cleanly as soon as provision.sh (and nested install.sh) finish.
        with open(nested_lock, "a+", encoding="utf-8") as check_fd:
            fcntl.flock(check_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(check_fd, fcntl.LOCK_UN)
    finally:
        box.close()
