# ABOUTME: Tests Slice A's shared legacy admission lock (~/.cache/sigint101/install.lock) across
# ABOUTME: deploy/provision.sh, deploy/install.sh, and deploy/kiosk/start-kiosk.sh (Open/Exit).

from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101 import kiosk
from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.migrations import migrate_store_copy
from tests.test_kiosk_deploy import INSTALL, LAUNCHER, Box, _stub
from tests.test_provision import PROVISION, REPO, ProvisionBox, _setup_power_box
from tests.test_provision import _stub as _prov_stub

pytestmark = pytest.mark.slow

BASH = shutil.which("bash")
# deploy/install.sh as it was at commit 1226620, before it handed its lock over on fd 7.
# One comment differs: it names the owner by role.
PRE_HANDOFF_INSTALL = REPO / "tests" / "fixtures" / "kiosk" / "install-1226620.sh"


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


def _running(pid: int) -> bool:
    """True while `pid` is a live (not zombie) process."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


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

    # Wire apt, git pull --ff-only, and bootstrap.sh to perform observable fixture writes.
    apt_marker = box.home / ".apt-ran"
    pull_marker = box.home / "sigint-101" / ".pull-ran"
    venv_marker = box.home / "sigint-101" / ".venv-ran"
    _prov_stub(box.bin / "dpkg-query", "exit 1")
    _prov_stub(
        box.bin / "sudo",
        f'echo "sudo $*" >> "{box.log}"\n'
        'case "$*" in\n'
        f'  *apt-get*) echo apt > "{apt_marker}" ;;\n'
        'esac\n'
        'if [ "$1" = tee ]; then exec cat >/dev/null; fi\n'
        'exit 0',
    )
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

    assert not apt_marker.exists(), "standalone provision.sh ran apt while lock was held"
    assert not pull_marker.exists(), "standalone provision.sh mutated checkout while lock was held"
    assert not venv_marker.exists(), "standalone provision.sh ran bootstrap.sh while lock was held"
    assert res.returncode == 1, (res.stdout, res.stderr)
    assert "still held" in res.stderr, res.stderr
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
    assert "enrolled" in res_enrolled.stderr, res_enrolled.stderr
    assert not apt_marker.exists()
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
    assert "enrolled" in res_sym.stderr or "unreadable" in res_sym.stderr, res_sym.stderr
    assert not apt_marker.exists()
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
    # (A) Missing lock on an enrolled root: refuses before creating ~/.cache/sigint101!
    enrolled_box = Box(_subdir(tmp_path, "open-enrolled"))
    try:
        enrolled_box.flag.write_text("exit requested\n", encoding="utf-8")
        _make_enrolled_root(enrolled_box.home)
        lock_path = enrolled_box.home / ".cache" / "sigint101" / "install.lock"
        assert not lock_path.exists()

        res_enr = enrolled_box.run(LAUNCHER, "open")
        assert enrolled_box.flag.exists(), "desktop Open cleared Exit flag on an enrolled root"
        assert res_enr.returncode == 1, (res_enr.stdout, res_enr.stderr)
        assert not (enrolled_box.home / ".cache" / "sigint101").exists(), (
            "refused enrolled Open created ~/.cache/sigint101"
        )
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
        # During wait_for_server's systemctl start, probe whether parent holds an EXCLUSIVE lock!
        _stub(
            open_box.bin,
            "systemctl",
            f'echo "systemctl $*" >> "{open_box.log}"\n'
            f'if [ ! -f "{lock_path}" ]; then\n'
            f'  echo MISSING > "{lock_probe_file}"\n'
            f'elif flock -s -n "{lock_path}" true; then\n'
            f'  echo NOT_EXCLUSIVE > "{lock_probe_file}"\n'
            'else\n'
            f'  echo LOCKED_EX > "{lock_probe_file}"\n'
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
        assert lock_probe_file.read_text(encoding="utf-8").strip() == "LOCKED_EX", (
            "desktop Open did not hold exclusive validated install.lock through startup steps"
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

    # (C) Exclusive install.lock held past wait bound -> desktop Open returns 75 without clearing.
    busy_box = Box(_subdir(tmp_path, "open-busy"))
    try:
        busy_box.flag.write_text("exit requested\n", encoding="utf-8")
        lock_path = _prepare_install_lock(busy_box.home)
        with open(lock_path, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            res_busy = busy_box.run(
                LAUNCHER, "open",
                SIGINT101_TESTING="1",
                SIGINT101_TEST_INSTALL_WAIT_S="1",
            )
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

        # (E) Concurrent legacy writers queue cleanly: park provision.sh holding install.lock,
        # start an independent install.sh, prove it has not written while queued, then release
        # provision.sh (with its own nested install.sh) and prove both complete cleanly.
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

        parked_flag = tmp_path / "prov-parked"
        release_flag = tmp_path / "prov-release"
        indep_log = tmp_path / "indep-systemctl.log"
        # Park provision.sh inside step_node (after lock acquisition, before step_kiosk).
        _prov_stub(
            q_box.bin / "node",
            f'touch "{parked_flag}"\n'
            f'while [ ! -e "{release_flag}" ]; do sleep 0.05; done\n'
            'echo v20.19.0\nexit 0',
        )
        nested_unit = q_box.home / ".config" / "systemd" / "user" / "sigint101.service"

        prov_proc = subprocess.Popen(
            [BASH, str(PROVISION)],
            env={**q_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "15"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        indep_proc = None
        try:
            assert _wait_until(parked_flag.exists, timeout=10.0), "provision.sh never parked"
            assert prov_proc.poll() is None

            # Start an independent install.sh with its own bin logging systemctl calls.
            indep_bin = _subdir(tmp_path, "indep-bin")
            for entry in q_box.bin.iterdir():
                if entry.name != "systemctl":
                    (indep_bin / entry.name).symlink_to(entry)
            _prov_stub(
                indep_bin / "systemctl",
                f'echo "indep-systemctl $*" >> "{indep_log}"\nexit 0',
            )
            indep_env = {
                **q_box.env,
                "PATH": str(indep_bin),
                "SIGINT101_TESTING": "1",
                "SIGINT101_TEST_INSTALL_WAIT_S": "15",
            }
            indep_proc = subprocess.Popen(
                [BASH, str(real_install)],
                env=indep_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            assert indep_proc.stderr is not None
            err_fd = indep_proc.stderr.fileno()
            os.set_blocking(err_fd, False)
            indep_err_chunks: list[bytes] = []

            def _indep_waiting() -> bool:
                try:
                    chunk = os.read(err_fd, 4096)
                except BlockingIOError:
                    chunk = b""
                if chunk:
                    indep_err_chunks.append(chunk)
                return b"waiting for it" in b"".join(indep_err_chunks)

            assert _wait_until(_indep_waiting, timeout=5.0), (
                f"independent install.sh did not queue: {b''.join(indep_err_chunks)!r}"
            )
            assert indep_proc.poll() is None
            assert not nested_unit.exists(), "independent install.sh wrote unit while queued"
            assert not indep_log.exists(), "independent install.sh ran systemctl while queued"

            # Release provision.sh: nested install.sh adopts fd 7, then independent install.sh runs.
            release_flag.write_text("go\n", encoding="utf-8")
            p_out, p_err = prov_proc.communicate(timeout=40)
            assert prov_proc.returncode == 0, (p_out, p_err)
            os.set_blocking(err_fd, True)
            i_out, i_rest = indep_proc.communicate(timeout=40)
            i_err = b"".join(indep_err_chunks).decode("utf-8", "replace") + i_rest
            assert indep_proc.returncode == 0, (i_out, i_err)
            assert nested_unit.is_file()
            assert indep_log.exists() and "daemon-reload" in indep_log.read_text(encoding="utf-8")
        finally:
            release_flag.touch(exist_ok=True)
            for p in (prov_proc, indep_proc):
                if p is not None and p.poll() is None:
                    p.kill()
                    p.wait(timeout=5)
        nested_lock = q_box.home / ".cache" / "sigint101" / "install.lock"
        assert nested_lock.is_file()
        # Lock is released cleanly as soon as both writers finish.
        with open(nested_lock, "a+", encoding="utf-8") as check_fd:
            fcntl.flock(check_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(check_fd, fcntl.LOCK_UN)
    finally:
        box.close()


def test_legacy_exit_route_requires_admission_gate_and_keeps_managed_exit_available(
    tmp_path, monkeypatch
):
    """Blocker 1: legacy POST /api/kiosk/exit must take install.lock and check selector first."""
    home = _subdir(tmp_path, "exit-home")
    runtime = _subdir(tmp_path, "runtime")
    data_dir = _subdir(tmp_path, "data")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SIGINT101_TESTING", "1")
    monkeypatch.setenv("SIGINT101_TEST_INSTALL_WAIT_S", "1")

    fixture_packs = REPO / "tests" / "fixtures" / "lesson_packs"
    profile_arg = f"--user-data-dir={home / kiosk.KIOSK_PROFILE}"
    processes = [
        (101, ["/usr/lib/chromium/chromium", "--kiosk", profile_arg, "--app=http://127.0.0.1:8008"])
    ]
    signals_sent: list[tuple[int, int]] = []

    def fake_signal(pid: int, sig: int) -> None:
        signals_sent.append((pid, sig))

    def _make_client(*, managed: bool, client_data_dir: Path = data_dir) -> TestClient:
        app = create_app(
            pack_dir=fixture_packs,
            data_dir=client_data_dir,
            probe=lambda: RadioProbe(False, "lsusb", "no radio"),
            kiosk_exit=lambda: kiosk.request_exit(
                runtime_dir=runtime,
                home=home,
                processes=lambda: processes,
                send_signal=fake_signal,
            ),
            managed=managed,
        )
        return TestClient(app)

    flag_path = runtime / kiosk.EXIT_FLAG_NAME
    events_path = data_dir / "events.jsonl"
    events_path.write_text('{"kind":"seed","payload":{},"ts":1}\n', encoding="utf-8")
    seed_bytes = events_path.read_bytes()
    lock = _prepare_install_lock(home)

    # (A) Held install.lock -> legacy Exit refuses, flag untouched, no signal, events bytes intact.
    with _make_client(managed=False) as client:
        with open(lock, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            resp_busy = client.post("/api/kiosk/exit")
        assert resp_busy.status_code == 503, resp_busy.text
        assert resp_busy.json()["exited"] is False
        assert not flag_path.exists(), "legacy Exit wrote Exit flag while install.lock was held"
        assert signals_sent == [], "legacy Exit signalled browser while install.lock was held"
        assert events_path.read_bytes() == seed_bytes, (
            "legacy Exit appended to events.jsonl while install.lock was held"
        )

        # (B) Queued Exit wakes after enrollment -> post-acquisition selector check refuses!
        alt_root = _subdir(tmp_path, "alt-unenrolled")
        monkeypatch.setenv("SIGINT101_UPDATER_ROOT", str(alt_root))
        queued_resp: list = []

        with open(lock, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            worker = threading.Thread(
                target=lambda: queued_resp.append(client.post("/api/kiosk/exit")),
                daemon=True,
            )
            worker.start()
            time.sleep(0.15)
            _make_enrolled_root(home)
            fcntl.flock(held, fcntl.LOCK_UN)
            worker.join(timeout=5.0)
            assert not worker.is_alive()

        assert len(queued_resp) == 1
        assert queued_resp[0].status_code == 409, queued_resp[0].text
        assert queued_resp[0].json()["exited"] is False
        assert not flag_path.exists(), "queued legacy Exit wrote Exit flag after enrollment"
        assert signals_sent == [], "queued legacy Exit signalled browser after enrollment"
        assert events_path.read_bytes() == seed_bytes, (
            "queued legacy Exit logged event after enrollment"
        )

        # (C) Direct post-enrollment call (lock free) -> still refused with zero mutations.
        resp_enrolled = client.post("/api/kiosk/exit")
        assert resp_enrolled.status_code == 409, resp_enrolled.text
        assert not flag_path.exists()
        assert signals_sent == []
        assert events_path.read_bytes() == seed_bytes

    # (D) Managed console's own Exit stays available even when enrolled and install.lock is held.
    managed_data = _subdir(tmp_path, "managed-data")
    migrate_store_copy(
        tmp_path / "none_p.db",
        managed_data / "progress.db",
        store="progress",
        allow_missing_source=True,
        scratch_dir=tmp_path / "sc-p",
    )
    migrate_store_copy(
        tmp_path / "none_e.db",
        managed_data / "exam.db",
        store="exam",
        allow_missing_source=True,
        scratch_dir=tmp_path / "sc-e",
    )
    managed_events = managed_data / "events.jsonl"
    managed_events.write_text('{"kind":"seed","payload":{},"ts":1}\n', encoding="utf-8")
    managed_seed = managed_events.read_bytes()
    with _make_client(managed=True, client_data_dir=managed_data) as managed_client:
        with open(lock, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            resp_mgr = managed_client.post("/api/kiosk/exit")
        assert resp_mgr.status_code == 200, resp_mgr.text
        assert resp_mgr.json()["exited"] is True
        assert flag_path.exists()
        assert signals_sent == [(101, signal.SIGTERM)]
        assert managed_events.read_bytes() != managed_seed

    # (E) Unenrolled legacy console with lock free succeeds normally.
    flag_path.unlink()
    signals_sent.clear()
    (home / ".local" / "state" / "sigint101-updater" / "current.json").unlink()
    with _make_client(managed=False) as client:
        resp_ok = client.post("/api/kiosk/exit")
    assert resp_ok.status_code == 200, resp_ok.text
    assert resp_ok.json()["exited"] is True
    assert flag_path.exists()
    assert signals_sent == [(101, signal.SIGTERM)]


def test_provision_refuses_previous_installer_without_fd7_handoff_before_any_mutation(tmp_path):
    """Blocker 2: provision refuses a checkout carrying 1226620's install.sh before mutating."""
    box = ProvisionBox(_subdir(tmp_path, "old-installer"))
    old_install_bytes = PRE_HANDOFF_INSTALL.read_bytes()
    old_install = box.home / "sigint-101" / "deploy" / "install.sh"
    old_install.write_bytes(old_install_bytes)
    old_install.chmod(0o755)
    # Copy kiosk files so step_kiosk sees a stale/missing installed unit and would invoke install.
    shutil.copytree(INSTALL.parent / "kiosk", box.home / "sigint-101" / "deploy" / "kiosk")
    shutil.copytree(INSTALL.parent / "system", box.home / "sigint-101" / "deploy" / "system")

    apt_marker = box.home / ".apt-ran"
    pull_marker = box.home / "sigint-101" / ".pull-ran"
    _prov_stub(box.bin / "dpkg-query", "exit 1")
    _prov_stub(
        box.bin / "sudo",
        f'echo "sudo $*" >> "{box.log}"\n'
        'case "$*" in\n'
        f'  *apt-get*) echo apt > "{apt_marker}" ;;\n'
        'esac\n'
        'exit 0',
    )
    # Local edits keep step_course from updating the tree (matching the real offline/edited box).
    _prov_stub(
        box.bin / "git",
        f'echo "git $*" >> "{box.log}"\n'
        'case "$*" in\n'
        '  *"remote get-url"*) echo "https://github.com/wittyreference/sigint-101" ;;\n'
        '  *"rev-parse --abbrev-ref"*) echo main ;;\n'
        '  *"rev-parse HEAD"*) echo 1226620000000000 ;;\n'
        '  *"status --porcelain"*) echo " M deploy/install.sh" ;;\n'
        f'  *"pull --ff-only"*) echo pulled > "{pull_marker}" ;;\n'
        'esac\n'
        'exit 0',
    )

    env = {
        **box.env,
        "SIGINT101_TESTING": "1",
        "SIGINT101_TEST_INSTALL_WAIT_S": "2",
    }
    res = subprocess.run(
        [BASH, str(PROVISION)],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res.returncode == 1, (res.stdout, res.stderr)
    assert "update" in res.stderr.lower() and "handoff" in res.stderr.lower(), res.stderr
    assert not apt_marker.exists(), "provision ran apt before refusing old install.sh"
    assert not pull_marker.exists(), "provision mutated checkout before refusing old install.sh"
    assert not (box.home / ".config" / "systemd" / "user" / "sigint101.service").exists()
    assert "still holds" not in res.stderr, "provision deadlocked on its own lock via old install"

    # Read-only --check still runs cleanly without mutating or refusing.
    res_chk = subprocess.run(
        [BASH, str(PROVISION), "--check"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_chk.returncode == 0, (res_chk.stdout, res_chk.stderr)


def test_desktop_open_serializes_concurrent_opens_and_queues_until_enrollment(tmp_path):
    """Fix 3: desktop Open takes a bounded exclusive wait and rechecks selector after acquiring."""
    # (A) Two concurrent Opens serialize; second waits and does not launch a second browser.
    box = Box(_subdir(tmp_path, "two-opens"))
    open1_in = tmp_path / "open1-in"
    open1_go = tmp_path / "open1-go"
    browser_alive = tmp_path / "browser-alive"
    launch_count = tmp_path / "launch-count"
    try:
        box.flag.write_text("exit requested\n", encoding="utf-8")
        # First open triggers systemctl start (curl fails until open1_go exists); second waits.
        _stub(
            box.bin,
            "curl",
            f'if [ -e "{open1_go}" ]; then exit 0; fi\nexit 1',
        )
        _stub(
            box.bin,
            "systemctl",
            f'echo "systemctl $*" >> "{box.log}"\n'
            f'touch "{open1_in}"\n'
            f'while [ ! -e "{open1_go}" ]; do sleep 0.05; done\n'
            'exit 0',
        )
        _stub(
            box.bin,
            "pgrep",
            f'if [ -e "{browser_alive}" ]; then exit 0; fi\nexit 1',
        )
        real_sleep = shutil.which("sleep")
        assert real_sleep is not None
        chromium_started = tmp_path / "chromium-started"
        chromium_visible = tmp_path / "chromium-visible"
        _stub(
            box.bin,
            "sleep",
            f'exec "{real_sleep}" "$@"',
        )
        _stub(
            box.bin,
            "chromium",
            f'echo launch >> "{launch_count}"\n'
            f'echo "chromium $*" >> "{box.log}"\n'
            f'touch "{chromium_started}"\n'
            f'while [ ! -e "{chromium_visible}" ]; do "{real_sleep}" 0.05; done\n'
            f'touch "{browser_alive}"\n'
            'exit 0',
        )

        env = box.env(
            SIGINT101_TESTING="1",
            SIGINT101_TEST_INSTALL_WAIT_S="10",
            SIGINT101_TEST_LAUNCH_WAIT_S="5",
        )
        p1 = subprocess.Popen(
            [BASH, str(LAUNCHER), "open"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        p2 = None
        try:
            assert _wait_until(open1_in.exists, timeout=5.0), "first Open did not reach systemctl"
            assert p1.poll() is None

            p2 = subprocess.Popen(
                [BASH, str(LAUNCHER), "open"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            assert p2.stderr is not None
            err_fd = p2.stderr.fileno()
            os.set_blocking(err_fd, False)
            chunks: list[bytes] = []

            def _p2_waiting() -> bool:
                try:
                    c = os.read(err_fd, 4096)
                except BlockingIOError:
                    c = b""
                if c:
                    chunks.append(c)
                return b"waiting" in b"".join(chunks)

            assert _wait_until(_p2_waiting, timeout=5.0), (
                f"second Open did not queue behind first Open: {b''.join(chunks)!r}"
            )
            assert p2.poll() is None, "second Open raced past first Open instead of queueing"
            assert not launch_count.exists(), "browser launched while first Open was still parked"

            # Let first Open finish systemctl and spawn Chromium, while Chromium is NOT yet visible.
            open1_go.write_text("go\n", encoding="utf-8")
            assert _wait_until(chromium_started.exists, timeout=5.0), (
                "first Open did not spawn Chromium"
            )
            # First Open must hold the gate until Chromium becomes visible in pgrep, so second Open
            # cannot acquire the lock early and launch a second browser.
            time.sleep(0.25)
            assert p1.poll() is None, "first Open released gate before Chromium became visible"
            assert p2.poll() is None, "second Open ran before Chromium became visible"
            assert launch_count.read_text(encoding="utf-8").splitlines() == ["launch"], (
                "second Open launched a duplicate Chromium while first browser was still starting"
            )

            chromium_visible.write_text("visible\n", encoding="utf-8")
            o1, e1 = p1.communicate(timeout=15)
            os.set_blocking(err_fd, True)
            o2, e2_rest = p2.communicate(timeout=15)
            e2 = b"".join(chunks).decode("utf-8", "replace") + e2_rest
            assert p1.returncode == 0, (o1, e1)
            assert p2.returncode == 0, (o2, e2)
            assert launch_count.read_text(encoding="utf-8").splitlines() == ["launch"], (
                "two Opens launched Chromium twice instead of serializing"
            )
        finally:
            open1_go.touch(exist_ok=True)
            chromium_visible.touch(exist_ok=True)
            for p in (p1, p2):
                if p is not None and p.poll() is None:
                    p.kill()
                    p.wait(timeout=5)
    finally:
        box.close()

    # (B) Queued Open whose selector appears before the holder releases -> refuses cleanly.
    q_box = Box(_subdir(tmp_path, "open-queued-enrolled"))
    try:
        q_box.flag.write_text("exit requested\n", encoding="utf-8")
        lock = _prepare_install_lock(q_box.home)
        with open(lock, "a+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            proc = subprocess.Popen(
                [BASH, str(LAUNCHER), "open"],
                env=q_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="10"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                assert proc.stderr is not None
                err_fd = proc.stderr.fileno()
                os.set_blocking(err_fd, False)
                chunks2: list[bytes] = []

                def _open_waiting() -> bool:
                    try:
                        c = os.read(err_fd, 4096)
                    except BlockingIOError:
                        c = b""
                    if c:
                        chunks2.append(c)
                    return b"waiting" in b"".join(chunks2)

                assert _wait_until(_open_waiting, timeout=5.0), (
                    f"desktop Open did not queue behind held lock: {b''.join(chunks2)!r}"
                )
                assert proc.poll() is None
                _make_enrolled_root(q_box.home)
                fcntl.flock(held, fcntl.LOCK_UN)
                os.set_blocking(err_fd, True)
                out, rest = proc.communicate(timeout=15)
                err = b"".join(chunks2).decode("utf-8", "replace") + rest
            except BaseException:
                proc.kill()
                proc.wait(timeout=5)
                raise

        assert proc.returncode == 1, (out, err)
        assert "enrolled" in err, err
        assert q_box.flag.exists(), "queued Open cleared Exit flag after enrollment appeared"
        assert q_box.calls("systemctl") == []
        assert q_box.launches(wait=0.2) == []
    finally:
        q_box.close()


def test_selector_classifier_handles_fifo_symlink_component_and_root_override(
    tmp_path, monkeypatch
):
    """Fix 4: non-blocking stat handles FIFO/symlink selectors; step_power uses canonical root."""
    # (A) FIFO current.json must NEVER block provision, install, Open, or legacy Exit.
    fifo_box = Box(_subdir(tmp_path, "fifo"))
    try:
        updater = fifo_box.home / ".local" / "state" / "sigint101-updater"
        updater.mkdir(parents=True, mode=0o700)
        os.mkfifo(updater / "current.json", 0o600)
        fifo_box.flag.write_text("exit requested\n", encoding="utf-8")

        res_inst = subprocess.run(
            [BASH, str(INSTALL)],
            env=fifo_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert res_inst.returncode == 1, (res_inst.stdout, res_inst.stderr)
        assert not (fifo_box.home / ".config" / "systemd" / "user" / "sigint101.service").exists()

        res_open = subprocess.run(
            [BASH, str(LAUNCHER), "open"],
            env=fifo_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert res_open.returncode == 1, (res_open.stdout, res_open.stderr)
        assert fifo_box.flag.exists()

        p_box = ProvisionBox(_subdir(tmp_path, "fifo-prov"))
        p_updater = p_box.home / ".local" / "state" / "sigint101-updater"
        p_updater.mkdir(parents=True, mode=0o700)
        os.mkfifo(p_updater / "current.json", 0o600)
        res_prov = subprocess.run(
            [BASH, str(PROVISION)],
            env={**p_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert res_prov.returncode == 1, (res_prov.stdout, res_prov.stderr)

        monkeypatch.setenv("HOME", str(fifo_box.home))
        monkeypatch.setenv("SIGINT101_TESTING", "1")
        monkeypatch.setenv("SIGINT101_TEST_INSTALL_WAIT_S", "2")
        app = create_app(
            pack_dir=REPO / "tests" / "fixtures" / "lesson_packs",
            data_dir=_subdir(tmp_path, "fifo-data"),
            probe=lambda: RadioProbe(False, "lsusb", "no radio"),
            kiosk_exit=lambda: kiosk.request_exit(
                runtime_dir=_subdir(tmp_path, "fifo-rt"),
                home=fifo_box.home,
                processes=lambda: [],
                send_signal=lambda *_: None,
            ),
            managed=False,
        )
        with TestClient(app) as client:
            resp_fifo = client.post("/api/kiosk/exit")
        assert resp_fifo.status_code in (409, 503), resp_fifo.text
        assert not (_subdir(tmp_path, "fifo-rt") / kiosk.EXIT_FLAG_NAME).exists()
    finally:
        fifo_box.close()

    # (B) Symlinked intermediate component (.local/state -> real_dir) fails closed everywhere.
    sym_box = Box(_subdir(tmp_path, "sym-comp"))
    try:
        real_state = _subdir(tmp_path, "real-state")
        (sym_box.home / ".local").mkdir(parents=True, mode=0o700)
        (sym_box.home / ".local" / "state").symlink_to(real_state)
        sym_box.flag.write_text("exit requested\n", encoding="utf-8")

        res_s_inst = subprocess.run(
            [BASH, str(INSTALL)],
            env=sym_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert res_s_inst.returncode == 1, (res_s_inst.stdout, res_s_inst.stderr)
        assert not (sym_box.home / ".config" / "systemd" / "user" / "sigint101.service").exists()

        res_s_open = subprocess.run(
            [BASH, str(LAUNCHER), "open"],
            env=sym_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert res_s_open.returncode == 1, (res_s_open.stdout, res_s_open.stderr)
        assert sym_box.flag.exists()
    finally:
        sym_box.close()

    # (C) Misleading SIGINT101_UPDATER_ROOT override must NOT suppress step_power on unenrolled box.
    pwr_dir = _subdir(tmp_path, "power-override")
    pwr_box = ProvisionBox(pwr_dir)
    sysroot = _setup_power_box(pwr_box, pwr_dir)
    fake_enrolled = _subdir(tmp_path, "fake-enrolled-root")
    (fake_enrolled / "current.json").write_text("{}\n", encoding="utf-8")
    (fake_enrolled / "control.json").write_text("{}\n", encoding="utf-8")
    env_override = {**pwr_box.env, "SIGINT101_UPDATER_ROOT": str(fake_enrolled)}

    res_chk = subprocess.run(
        [BASH, str(PROVISION), "--check"],
        env=env_override,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_chk.returncode == 0, (res_chk.stdout, res_chk.stderr)
    assert "managed box, the updater owns the watcher" not in res_chk.stdout, (
        "misleading SIGINT101_UPDATER_ROOT suppressed step_power in --check"
    )

    res_run = subprocess.run(
        [BASH, str(PROVISION)],
        env=env_override,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_run.returncode == 0, (res_run.stdout, res_run.stderr)
    assert (sysroot / "usr/local/lib/systemd/system/sigint101-power.service").is_file(), (
        "misleading SIGINT101_UPDATER_ROOT suppressed step_power install on unenrolled box"
    )


def test_legacy_exit_route_refuses_fifo_install_lock_within_bound(tmp_path, monkeypatch):
    """Blocker 1 (round 3): a FIFO in place of install.lock must not block Exit before its bound."""
    home = _subdir(tmp_path, "fifo-lock-home")
    runtime = _subdir(tmp_path, "fifo-lock-rt")
    data_dir = _subdir(tmp_path, "fifo-lock-data")
    lock_dir = home / ".cache" / "sigint101"
    lock_dir.mkdir(parents=True, mode=0o700)
    lock_dir.chmod(0o700)
    fifo_lock = lock_dir / "install.lock"
    os.mkfifo(fifo_lock, 0o600)

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SIGINT101_TESTING", "1")
    monkeypatch.setenv("SIGINT101_TEST_INSTALL_WAIT_S", "1")

    signals_sent: list[tuple[int, int]] = []
    events_path = data_dir / "events.jsonl"
    events_path.write_text('{"kind":"seed","payload":{},"ts":1}\n', encoding="utf-8")
    seed_bytes = events_path.read_bytes()
    flag_path = runtime / kiosk.EXIT_FLAG_NAME

    app = create_app(
        pack_dir=REPO / "tests" / "fixtures" / "lesson_packs",
        data_dir=data_dir,
        probe=lambda: RadioProbe(False, "lsusb", "no radio"),
        kiosk_exit=lambda: kiosk.request_exit(
            runtime_dir=runtime,
            home=home,
            processes=lambda: [
                (
                    101,
                    [
                        "/usr/lib/chromium/chromium",
                        f"--user-data-dir={home / kiosk.KIOSK_PROFILE}",
                    ],
                )
            ],
            send_signal=lambda pid, sig: signals_sent.append((pid, sig)),
        ),
        managed=False,
    )

    browser_headers = {"accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    responses: list = []

    def _call_exit() -> None:
        with TestClient(app) as client:
            responses.append(client.post("/api/kiosk/exit", headers=browser_headers))

    worker = threading.Thread(target=_call_exit, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(timeout=2.5)
    elapsed = time.monotonic() - started
    still_blocked = worker.is_alive()
    if still_blocked:
        # Unblock a stuck O_WRONLY FIFO open (as on 4af4a0e) so the test cleans up without hanging.
        try:
            rfd = os.open(os.fspath(fifo_lock), os.O_RDONLY | os.O_NONBLOCK)
            os.close(rfd)
        except OSError:
            pass
        worker.join(timeout=2.0)

    assert not still_blocked, f"legacy Exit blocked on FIFO install.lock for {elapsed:.2f}s"
    assert elapsed < 2.0, f"legacy Exit exceeded bound on FIFO install.lock: {elapsed:.2f}s"
    assert len(responses) == 1
    resp = responses[0]
    assert resp.status_code == 503, resp.text
    assert resp.headers["content-type"].startswith("text/html")
    assert 'class="app"' in resp.text and "Exit unavailable" in resp.text
    assert not flag_path.exists(), "legacy Exit wrote flag despite FIFO install.lock"
    assert signals_sent == [], "legacy Exit signalled browser despite FIFO install.lock"
    assert events_path.read_bytes() == seed_bytes, "legacy Exit wrote event despite FIFO lock"


def _init_course_bare_repo(tmp_path: Path) -> Path:
    """Create a real local bare git repo with branches exercising installer handoff states."""
    real_git = shutil.which("git")
    assert real_git is not None
    git_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }

    def _git(cwd: Path, *args: str) -> str:
        res = subprocess.run(
            [real_git, *args],
            cwd=cwd,
            env=git_env,
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        return res.stdout.strip()

    bare = tmp_path / "course-origin.git"
    bare.mkdir()
    _git(bare, "init", "--bare")

    work = tmp_path / "course-work"
    work.mkdir()
    _git(work, "init", "-b", "main")
    _git(work, "remote", "add", "origin", str(bare))

    old_install_bytes = PRE_HANDOFF_INSTALL.read_bytes()
    new_install_bytes = INSTALL.read_bytes()

    (work / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (work / "bootstrap.sh").write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    (work / "bootstrap.sh").chmod(0o755)
    (work / "deploy").mkdir()
    shutil.copytree(INSTALL.parent / "kiosk", work / "deploy" / "kiosk")
    shutil.copytree(INSTALL.parent / "system", work / "deploy" / "system")

    # main: current Slice A installer WITH fd 7 handoff.
    (work / "deploy" / "install.sh").write_bytes(new_install_bytes)
    (work / "deploy" / "install.sh").chmod(0o755)
    _git(work, "add", ".")
    _git(work, "commit", "-m", "main with fd7 handoff")
    _git(work, "push", "origin", "main")

    # old-branch: carries 1226620's installer WITHOUT fd 7 handoff.
    _git(work, "checkout", "-b", "old-branch", "main")
    (work / "deploy" / "install.sh").write_bytes(old_install_bytes)
    (work / "deploy" / "install.sh").chmod(0o755)
    _git(work, "add", "deploy/install.sh")
    _git(work, "commit", "-m", "old installer without fd7 handoff")
    _git(work, "push", "origin", "old-branch")

    # no-installer: checkout branch with deploy/install.sh deleted.
    _git(work, "checkout", "-b", "no-installer", "main")
    _git(work, "rm", "deploy/install.sh")
    _git(work, "commit", "-m", "remove deploy/install.sh")
    _git(work, "push", "origin", "no-installer")

    return bare


def _install_real_git_redirect(box: ProvisionBox, bare_repo: Path) -> None:
    """Wrap real system git so COURSE_REPO points at a local bare repo with zero network."""
    real_git = shutil.which("git")
    assert real_git is not None
    _prov_stub(
        box.bin / "git",
        f'echo "git $*" >> "{box.log}"\n'
        'args=()\n'
        'for a in "$@"; do\n'
        '  if [ "$a" = "https://github.com/wittyreference/sigint-101" ]; then\n'
        f'    args+=("{bare_repo}")\n'
        '  else\n'
        '    args+=("$a")\n'
        '  fi\n'
        'done\n'
        f'exec "{real_git}" "${{args[@]}}"',
    )


def _wire_early_mutation_markers(box: ProvisionBox) -> dict[str, Path]:
    """Instrument desktop, group and apt steps so any early mutation leaves an observable file."""
    markers = {
        "apt": box.home / ".marker-apt",
        "group": box.home / ".marker-group",
        "desktop": box.home / ".marker-desktop",
    }
    _prov_stub(box.bin / "dpkg-query", "exit 1")
    _prov_stub(
        box.bin / "id",
        'case "$1" in\n'
        '  -u) echo 1000 ;;\n'
        '  -un) echo learner ;;\n'
        '  -nG) echo "learner" ;;\n'
        '  *) echo learner ;;\n'
        'esac',
    )
    _prov_stub(
        box.bin / "systemctl",
        f'echo "systemctl $*" >> "{box.log}"\n'
        'if [ "$1" = "get-default" ]; then echo multi-user.target; fi\n'
        'exit 0',
    )
    _prov_stub(
        box.bin / "raspi-config",
        f'echo "raspi-config $*" >> "{box.log}"\n'
        f'echo desktop > "{markers["desktop"]}"\n'
        'exit 0',
    )
    _prov_stub(
        box.bin / "sudo",
        f'echo "sudo $*" >> "{box.log}"\n'
        'case "$*" in\n'
        f'  *apt-get*) echo apt > "{markers["apt"]}" ;;\n'
        f'  *usermod*) echo group > "{markers["group"]}" ;;\n'
        f'  *raspi-config*) echo desktop > "{markers["desktop"]}" ;;\n'
        'esac\n'
        'if [ "$1" = tee ]; then exec cat >/dev/null; fi\n'
        'exit 0',
    )
    return markers


def test_provision_final_check_refuses_old_branch_and_bare_kit_reaches_apt(tmp_path):
    """Blocker 2 (round 4): descoped staging fetch; fresh --branch refuses at final check, bare
    kit without git reaches apt, and an existing checkout with missing installer refuses early."""
    bare = _init_course_bare_repo(_subdir(tmp_path, "origin"))
    real_git = shutil.which("git")
    assert real_git is not None

    # (A) Fresh --branch run onto a pre-Slice-A revision: no pre-mutation staging fetch; refuses
    # cleanly at step_kiosk's final check within bound, with no deadlock and no staging dir left.
    fresh_box = ProvisionBox(_subdir(tmp_path, "fresh-old-branch"))
    shutil.rmtree(fresh_box.home / "sigint-101")
    _install_real_git_redirect(fresh_box, bare)
    fresh_markers = _wire_early_mutation_markers(fresh_box)
    stage_tmp = _subdir(tmp_path, "stage-tmp-fresh")

    started = time.monotonic()
    res_fresh = subprocess.run(
        [BASH, str(PROVISION), "--branch", "old-branch"],
        env={
            **fresh_box.env,
            "TMPDIR": str(stage_tmp),
            "SIGINT101_TESTING": "1",
            "SIGINT101_TEST_INSTALL_WAIT_S": "2",
        },
        capture_output=True,
        text=True,
        timeout=20,
    )
    elapsed = time.monotonic() - started
    assert res_fresh.returncode == 1, (res_fresh.stdout, res_fresh.stderr)
    assert elapsed < 10.0, f"fresh --branch refusal took too long ({elapsed:.2f}s)"
    assert "still holds" not in res_fresh.stderr, "provision deadlocked on its own held fd 7"
    assert "update the checkout" in res_fresh.stderr.lower(), res_fresh.stderr
    assert "handoff" in res_fresh.stderr.lower(), res_fresh.stderr
    # No pre-mutation staging fetch ran, and no staging directory was left behind.
    assert list(stage_tmp.iterdir()) == [], (
        f"staging directory left behind: {list(stage_tmp.iterdir())}"
    )
    assert "fetch --depth 1" not in fresh_box.calls(), "pre-mutation staging fetch still ran"
    # Documented residual: earlier steps (including clone) ran before step_kiosk refused cleanly.
    assert (fresh_box.home / "sigint-101" / ".git").is_dir(), (
        "fresh --branch did not reach step_course before step_kiosk's final check"
    )
    assert fresh_markers["apt"].exists(), "fresh --branch stopped before apt instead of final check"
    assert not (fresh_box.home / ".config" / "systemd" / "user" / "sigint101.service").exists()
    # Admission lock must be released cleanly after the final-check refusal.
    fresh_lock = fresh_box.home / ".cache" / "sigint101" / "install.lock"
    with open(fresh_lock, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fh, fcntl.LOCK_UN)

    # (B) Existing checkout with NO deploy/install.sh still refuses early before any mutation.
    miss_box = ProvisionBox(_subdir(tmp_path, "missing-installer"))
    shutil.rmtree(miss_box.home / "sigint-101")
    subprocess.run(
        [
            real_git,
            "clone",
            "--branch",
            "no-installer",
            str(bare),
            str(miss_box.home / "sigint-101"),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    subprocess.run(
        [
            real_git,
            "-C",
            str(miss_box.home / "sigint-101"),
            "remote",
            "set-url",
            "origin",
            "https://github.com/wittyreference/sigint-101",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    _install_real_git_redirect(miss_box, bare)
    miss_markers = _wire_early_mutation_markers(miss_box)

    res_miss = subprocess.run(
        [BASH, str(PROVISION), "--branch", "no-installer"],
        env={**miss_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_miss.returncode == 1, (res_miss.stdout, res_miss.stderr)
    assert "update the checkout" in res_miss.stderr.lower(), res_miss.stderr
    for name, marker in miss_markers.items():
        assert not marker.exists(), f"missing-installer checkout ran {name} before refusing"


def test_bare_kit_without_git_reaches_apt_step(tmp_path):
    """Blocker 2 (round 4): a bare kit without git installed reaches step_apt to install git."""
    bare = _init_course_bare_repo(_subdir(tmp_path, "origin"))
    real_git = shutil.which("git")
    assert real_git is not None

    bare_box = ProvisionBox(_subdir(tmp_path, "bare-no-git"))
    shutil.rmtree(bare_box.home / "sigint-101")
    (bare_box.bin / "git").unlink()
    apt_marker = bare_box.home / ".marker-apt-bare"
    _prov_stub(bare_box.bin / "dpkg-query", "exit 1")
    # Once apt-get runs, record the marker and install the local-repo git shim (mirroring apt
    # installing git on a bare kit) so step_course can clone main.
    _prov_stub(
        bare_box.bin / "sudo",
        f'echo "sudo $*" >> "{bare_box.log}"\n'
        'case "$*" in\n'
        '  *apt-get*install*)\n'
        f'    echo apt > "{apt_marker}"\n'
        f'    cat > "{bare_box.bin}/git" <<\'GITWRAP\'\n'
        f'#!{BASH}\n'
        f'echo "git $*" >> "{bare_box.log}"\n'
        'args=()\n'
        'for a in "$@"; do\n'
        '  if [ "$a" = "https://github.com/wittyreference/sigint-101" ]; then\n'
        f'    args+=("{bare}")\n'
        '  else\n'
        '    args+=("$a")\n'
        '  fi\n'
        'done\n'
        f'exec "{real_git}" "${{args[@]}}"\n'
        'GITWRAP\n'
        f'    chmod +x "{bare_box.bin}/git"\n'
        '    ;;\n'
        'esac\n'
        'if [ "$1" = tee ]; then exec cat >/dev/null; fi\n'
        'exit 0',
    )
    res_bare = subprocess.run(
        [BASH, str(PROVISION)],
        env={**bare_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert apt_marker.exists(), (
        f"bare kit without git never reached apt step: rc={res_bare.returncode}, "
        f"stderr={res_bare.stderr!r}"
    )
    assert (bare_box.home / "sigint-101" / ".git").is_dir(), (
        f"bare kit did not clone after apt installed git: {res_bare.stdout}\n{res_bare.stderr}"
    )


def test_desktop_open_holds_gate_until_browser_visible_for_exit_and_bounds_wait(
    tmp_path, monkeypatch
):
    """Fix 3 (round 3): Open holds gate until Chromium is visible (so Exit finds it) or bound."""
    real_sleep = shutil.which("sleep")
    assert real_sleep is not None

    # (A) Delayed browser start + concurrent legacy Exit: Exit waits until browser is visible.
    box = Box(_subdir(tmp_path, "open-exit-order"))
    chromium_started = tmp_path / "exit-chromium-started"
    chromium_visible = tmp_path / "exit-chromium-visible"
    browser_alive = tmp_path / "exit-browser-alive"
    try:
        box.flag.write_text("exit requested\n", encoding="utf-8")
        _stub(box.bin, "sleep", f'exec "{real_sleep}" "$@"')
        _stub(box.bin, "pgrep", f'if [ -e "{browser_alive}" ]; then exit 0; fi\nexit 1')
        _stub(
            box.bin,
            "chromium",
            f'echo "chromium $*" >> "{box.log}"\n'
            f'touch "{chromium_started}"\n'
            f'while [ ! -e "{chromium_visible}" ]; do "{real_sleep}" 0.05; done\n'
            f'touch "{browser_alive}"\n'
            'exit 0',
        )

        open_env = box.env(
            SIGINT101_TESTING="1",
            SIGINT101_TEST_INSTALL_WAIT_S="10",
            SIGINT101_TEST_LAUNCH_WAIT_S="5",
        )
        p_open = subprocess.Popen(
            [BASH, str(LAUNCHER), "open"],
            env=open_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert _wait_until(chromium_started.exists, timeout=5.0), "Open did not spawn Chromium"
            assert p_open.poll() is None, "Open released gate before Chromium became visible"

            signals_sent: list[tuple[int, int]] = []
            profile_arg = f"--user-data-dir={box.home / kiosk.KIOSK_PROFILE}"

            def _live_processes():
                if browser_alive.exists():
                    return [
                        (
                            101,
                            [
                                "/usr/lib/chromium/chromium",
                                "--kiosk",
                                profile_arg,
                                "--app=http://127.0.0.1:8008",
                            ],
                        )
                    ]
                return []

            monkeypatch.setenv("HOME", str(box.home))
            monkeypatch.setenv("SIGINT101_TESTING", "1")
            monkeypatch.setenv("SIGINT101_TEST_INSTALL_WAIT_S", "5")
            app = create_app(
                pack_dir=REPO / "tests" / "fixtures" / "lesson_packs",
                data_dir=_subdir(tmp_path, "open-exit-data"),
                probe=lambda: RadioProbe(False, "lsusb", "no radio"),
                kiosk_exit=lambda: kiosk.request_exit(
                    runtime_dir=box.runtime,
                    home=box.home,
                    processes=_live_processes,
                    send_signal=lambda pid, sig: signals_sent.append((pid, sig)),
                ),
                managed=False,
            )

            exit_resps: list = []

            def _post_exit() -> None:
                with TestClient(app) as client:
                    exit_resps.append(client.post("/api/kiosk/exit"))

            t_exit = threading.Thread(target=_post_exit, daemon=True)
            t_exit.start()
            time.sleep(0.25)
            assert t_exit.is_alive(), (
                f"Exit ran before Chromium became visible: "
                f"{[r.status_code for r in exit_resps]}"
            )
            assert signals_sent == []

            chromium_visible.write_text("visible\n", encoding="utf-8")
            o_out, o_err = p_open.communicate(timeout=10)
            t_exit.join(timeout=10)
            assert p_open.returncode == 0, (o_out, o_err)
            assert not t_exit.is_alive()
            assert len(exit_resps) == 1
            assert exit_resps[0].status_code == 200, exit_resps[0].text
            assert exit_resps[0].json()["exited"] is True
            assert signals_sent == [(101, signal.SIGTERM)]
            assert box.flag.exists()
        finally:
            chromium_visible.touch(exist_ok=True)
            if p_open.poll() is None:
                p_open.kill()
                p_open.wait(timeout=5)
    finally:
        box.close()

    # (B) Startup wait is bounded: if Chromium never appears, Open still releases fd 7 cleanly.
    bound_box = Box(_subdir(tmp_path, "open-bound"))
    try:
        _stub(bound_box.bin, "sleep", f'exec "{real_sleep}" "$@"')
        _stub(bound_box.bin, "pgrep", "exit 1")
        _stub(bound_box.bin, "chromium", f'echo "chromium $*" >> "{bound_box.log}"\nexit 0')
        started = time.monotonic()
        res = subprocess.run(
            [BASH, str(LAUNCHER), "open"],
            env=bound_box.env(
                SIGINT101_TESTING="1",
                SIGINT101_TEST_INSTALL_WAIT_S="5",
                SIGINT101_TEST_LAUNCH_WAIT_S="1",
            ),
            capture_output=True,
            text=True,
            timeout=10,
        )
        elapsed = time.monotonic() - started
        assert res.returncode == 0, (res.stdout, res.stderr)
        assert elapsed >= 0.8 and elapsed < 4.0, f"unexpected startup wait duration: {elapsed:.2f}s"
        lock = bound_box.home / ".cache" / "sigint101" / "install.lock"
        with open(lock, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        bound_box.close()


def test_provision_refuses_installer_stub_mentioning_handoff_only_in_comment(tmp_path):
    """C102 Fix 1: provision probes install.sh --handoff-version rather than grepping a comment."""
    # (A) Real deploy/install.sh --handoff-version reports version read-only without writing cache.
    probe_box = Box(_subdir(tmp_path, "probe-home"))
    try:
        res_probe = probe_box.run(INSTALL, "--handoff-version")
        assert res_probe.returncode == 0, (res_probe.stdout, res_probe.stderr)
        assert res_probe.stdout.strip() == "sigint101-install-handoff-v1", res_probe.stdout
        assert not (probe_box.home / ".cache").exists(), "--handoff-version created ~/.cache"
        assert probe_box.calls("systemctl") == [] and probe_box.calls("sudo") == []
    finally:
        probe_box.close()

    # (B) Stub mentioning SIGINT101_INSTALL_LOCK_INHERITED only in a comment is refused early.
    comment_box = ProvisionBox(_subdir(tmp_path, "comment-stub"))
    stub = comment_box.home / "sigint-101" / "deploy" / "install.sh"
    stub.write_text("#!/bin/bash\n# SIGINT101_INSTALL_LOCK_INHERITED\nexit 0\n", encoding="utf-8")
    stub.chmod(0o755)
    markers = _wire_early_mutation_markers(comment_box)

    res_comment = subprocess.run(
        [BASH, str(PROVISION)],
        env={**comment_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_comment.returncode == 1, (res_comment.stdout, res_comment.stderr)
    assert "handoff" in res_comment.stderr.lower(), res_comment.stderr
    assert "update" in res_comment.stderr.lower(), res_comment.stderr
    for name, marker in markers.items():
        assert not marker.exists(), f"comment-only stub ran {name} before being refused"

    # (C) Stub mentioning --handoff-version in a comment (or returning wrong version) is refused.
    wrong_box = ProvisionBox(_subdir(tmp_path, "wrong-ver-stub"))
    wrong_stub = wrong_box.home / "sigint-101" / "deploy" / "install.sh"
    wrong_stub.write_text(
        "#!/bin/bash\n"
        "# SIGINT101_INSTALL_LOCK_INHERITED --handoff-version\n"
        "echo sigint101-install-handoff-v0\n"
        "exit 0\n",
        encoding="utf-8",
    )
    wrong_stub.chmod(0o755)
    wrong_markers = _wire_early_mutation_markers(wrong_box)

    res_wrong = subprocess.run(
        [BASH, str(PROVISION)],
        env={**wrong_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_wrong.returncode == 1, (res_wrong.stdout, res_wrong.stderr)
    assert "handoff" in res_wrong.stderr.lower(), res_wrong.stderr
    for name, marker in wrong_markers.items():
        assert not marker.exists(), f"wrong-version stub ran {name} before being refused"


def test_enrolled_exit_and_open_do_not_create_cache_dir(tmp_path, monkeypatch):
    """C102 Nit 3: enrolled kit refused by Exit or Open without creating ~/.cache/sigint101."""
    # (A) Refused desktop Open on an enrolled kit with no ~/.cache must not create ~/.cache.
    open_box = Box(_subdir(tmp_path, "nit3-open"))
    try:
        open_box.flag.write_text("exit requested\n", encoding="utf-8")
        _make_enrolled_root(open_box.home)
        assert not (open_box.home / ".cache").exists()
        res_open = open_box.run(LAUNCHER, "open")
        assert res_open.returncode == 1, (res_open.stdout, res_open.stderr)
        assert open_box.flag.exists()
        assert not (open_box.home / ".cache" / "sigint101").exists(), (
            "refused enrolled Open created ~/.cache/sigint101"
        )
        assert not (open_box.home / ".cache").exists(), "refused enrolled Open created ~/.cache"
    finally:
        open_box.close()

    # (B) Refused legacy Exit on an enrolled kit with no ~/.cache must not create ~/.cache.
    exit_home = _subdir(tmp_path, "nit3-exit-home")
    exit_rt = _subdir(tmp_path, "nit3-exit-rt")
    exit_data = _subdir(tmp_path, "nit3-exit-data")
    _make_enrolled_root(exit_home)
    assert not (exit_home / ".cache").exists()

    signals_sent: list[tuple[int, int]] = []
    app = create_app(
        pack_dir=REPO / "tests" / "fixtures" / "lesson_packs",
        data_dir=exit_data,
        probe=lambda: RadioProbe(False, "lsusb", "no radio"),
        kiosk_exit=lambda: kiosk.request_exit(
            runtime_dir=exit_rt,
            home=exit_home,
            processes=lambda: [
                (
                    101,
                    [
                        "/usr/lib/chromium/chromium",
                        f"--user-data-dir={exit_home / kiosk.KIOSK_PROFILE}",
                    ],
                )
            ],
            send_signal=lambda pid, sig: signals_sent.append((pid, sig)),
        ),
        kiosk_home=exit_home,
        managed=False,
    )
    with TestClient(app) as client:
        resp = client.post("/api/kiosk/exit")
    assert resp.status_code == 409, resp.text
    assert signals_sent == []
    assert not (exit_rt / kiosk.EXIT_FLAG_NAME).exists()
    assert not (exit_home / ".cache" / "sigint101").exists(), (
        "refused enrolled Exit created ~/.cache/sigint101"
    )
    assert not (exit_home / ".cache").exists(), "refused enrolled Exit created ~/.cache"


def test_symlinked_dot_cache_refusal_names_cache_symlink(tmp_path):
    """C102 Nit 5: every admission gate names the ~/.cache symlink case when refusing."""
    real_cache = _subdir(tmp_path, "real-cache")

    # (A) deploy/provision.sh
    prov_box = ProvisionBox(_subdir(tmp_path, "sym-cache-prov"))
    (prov_box.home / ".cache").symlink_to(real_cache)
    res_prov = subprocess.run(
        [BASH, str(PROVISION)],
        env={**prov_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_prov.returncode == 1, (res_prov.stdout, res_prov.stderr)
    prov_msg = res_prov.stderr.replace(str(tmp_path), "").lower()
    assert ".cache" in prov_msg and "symlink" in prov_msg, res_prov.stderr

    # (B) deploy/install.sh
    inst_box = Box(_subdir(tmp_path, "sym-cache-inst"))
    try:
        (inst_box.home / ".cache").symlink_to(real_cache)
        res_inst = subprocess.run(
            [BASH, str(INSTALL)],
            env=inst_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert res_inst.returncode == 1, (res_inst.stdout, res_inst.stderr)
        inst_msg = res_inst.stderr.replace(str(tmp_path), "").lower()
        assert ".cache" in inst_msg and "symlink" in inst_msg, res_inst.stderr

        # (C) deploy/kiosk/start-kiosk.sh open
        inst_box.flag.write_text("exit requested\n", encoding="utf-8")
        res_open = subprocess.run(
            [BASH, str(LAUNCHER), "open"],
            env=inst_box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="2"),
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert res_open.returncode == 1, (res_open.stdout, res_open.stderr)
        open_msg = res_open.stderr.replace(str(tmp_path), "").lower()
        assert ".cache" in open_msg and "symlink" in open_msg, res_open.stderr
        assert inst_box.flag.exists()
    finally:
        inst_box.close()

    # (D) legacy POST /api/kiosk/exit
    exit_home = _subdir(tmp_path, "sym-cache-exit-home")
    (exit_home / ".cache").symlink_to(real_cache)
    app = create_app(
        pack_dir=REPO / "tests" / "fixtures" / "lesson_packs",
        data_dir=_subdir(tmp_path, "sym-cache-exit-data"),
        probe=lambda: RadioProbe(False, "lsusb", "no radio"),
        kiosk_exit=lambda: kiosk.request_exit(
            runtime_dir=_subdir(tmp_path, "sym-cache-exit-rt"),
            home=exit_home,
            processes=lambda: [],
            send_signal=lambda *_: None,
        ),
        kiosk_home=exit_home,
        managed=False,
    )
    with TestClient(app) as client:
        resp = client.post("/api/kiosk/exit")
    assert resp.status_code == 503, resp.text
    reason = resp.json()["reason"]
    assert ".cache" in reason and "symlink" in reason.lower(), reason


def _wire_real_install_stubs(box: ProvisionBox) -> None:
    """Stub desktop/systemd tools so a real deploy/install.sh runs safely in a ProvisionBox."""
    if not (box.bin / "bash").exists():
        (box.bin / "bash").symlink_to(BASH)
    for name in ("gsettings", "fc-cache", "pkill", "loginctl"):
        _prov_stub(box.bin / name, f'echo "{name} $*" >> "{box.log}"\nexit 0')
    _prov_stub(box.bin / "fc-list", 'echo "PT Mono"; echo "Russo One"; echo "DejaVu Sans Mono"')
    _prov_stub(box.bin / "systemd-cat", f'echo "systemd-cat $*" >> "{box.log}"\nshift 2; exec "$@"')
    real_install = shutil.which("install")
    assert real_install is not None
    _prov_stub(
        box.bin / "install",
        'args=()\n'
        'for a in "$@"; do\n'
        '  case "$a" in\n'
        f'    /usr/local/*|/etc/*) args+=("{box.root}$a") ;;\n'
        '    *) args+=("$a") ;;\n'
        '  esac\n'
        'done\n'
        f'exec "{real_install}" "${{args[@]}}"',
    )
    _prov_stub(
        box.bin / "sudo",
        f'echo "sudo $*" >> "{box.log}"\n'
        'if [ "$1" = tee ]; then exec cat >/dev/null; fi\n'
        'if [ "$1" = install ]; then shift; exec install "$@"; fi\n'
        'exit 0',
    )
    # Minimal desktop theme script and real provision.sh (sourced by install.sh for AIS check).
    desktop_dir = box.home / "sigint-101" / "deploy" / "desktop"
    desktop_dir.mkdir(parents=True, exist_ok=True)
    _prov_stub(desktop_dir / "apply-theme.sh", "exit 0")
    shutil.copy2(INSTALL.parent / "watchdog_helper.py", box.home / "sigint-101" / "deploy")
    shutil.copy2(PROVISION, box.home / "sigint-101" / "deploy" / "provision.sh")


def test_provision_probe_anchors_handler_line_and_adopts_real_installer_fd7(tmp_path):
    """C102 r2 F1: comment mentioning --handoff-version is never executed; real install.sh works."""
    # (A) Installer mentioning --handoff-version only in comments writes a marker if executed.
    comment_box = ProvisionBox(_subdir(tmp_path, "f1-comment-marker"))
    ran_marker = tmp_path / "f1-installer-ran"
    stub = comment_box.home / "sigint-101" / "deploy" / "install.sh"
    stub.write_text(
        "#!/bin/bash\n"
        "# --handoff-version\n"
        '# if [ "${1:-}" = "--handoff-version" ] && [ "$#" -eq 1 ]; then\n'
        f'echo ran > "{ran_marker}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    early_markers = _wire_early_mutation_markers(comment_box)

    res = subprocess.run(
        [BASH, str(PROVISION)],
        env={**comment_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res.returncode == 1, (res.stdout, res.stderr)
    assert "handoff" in res.stderr.lower(), res.stderr
    assert not ran_marker.exists(), "provision executed an installer that only commented the flag"
    for name, marker in early_markers.items():
        assert not marker.exists(), f"comment-only installer allowed {name} before refusal"

    # (B) Positive case: real deploy/install.sh from the tree passes probe and adopts locked fd 7.
    real_box = ProvisionBox(_subdir(tmp_path, "f1-real-install"))
    deploy_dir = real_box.home / "sigint-101" / "deploy"
    shutil.copy2(INSTALL, deploy_dir / "install.sh")
    (deploy_dir / "install.sh").chmod(0o755)
    shutil.copytree(INSTALL.parent / "kiosk", deploy_dir / "kiosk")
    shutil.copytree(INSTALL.parent / "system", deploy_dir / "system")
    _wire_real_install_stubs(real_box)

    res_real = subprocess.run(
        [BASH, str(PROVISION)],
        env={**real_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_real.returncode == 0, (res_real.stdout, res_real.stderr)
    assert (real_box.home / ".config" / "systemd" / "user" / "sigint101.service").is_file()
    assert "waiting for it" not in res_real.stderr, (
        "real install.sh queued instead of adopting fd 7"
    )
    assert "still holds" not in res_real.stderr
    lock_file = real_box.home / ".cache" / "sigint101" / "install.lock"
    with open(lock_file, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fh, fcntl.LOCK_UN)


def test_provision_accepts_reviewed_slice_a_installer_by_digest_on_existing_and_fresh_branch(
    tmp_path,
):
    """C102 r2 F2: reviewed Slice A installer (513f615) passes early and final checks by digest."""
    slice_a_fixture = REPO / "tests" / "fixtures" / "kiosk" / "install-513f615.sh"
    assert slice_a_fixture.is_file()
    slice_a_bytes = slice_a_fixture.read_bytes()
    assert hashlib.sha256(slice_a_bytes).hexdigest() == (
        "2405e513a853757366b08b3a6510619e38e44e008e291f5c99bd6d307e6307d6"
    )

    # (A) Existing checkout carrying exact 513f615 deploy/install.sh passes and adopts fd 7.
    exist_box = ProvisionBox(_subdir(tmp_path, "f2-existing-513f615"))
    deploy_dir = exist_box.home / "sigint-101" / "deploy"
    (deploy_dir / "install.sh").write_bytes(slice_a_bytes)
    (deploy_dir / "install.sh").chmod(0o755)
    shutil.copytree(INSTALL.parent / "kiosk", deploy_dir / "kiosk")
    shutil.copytree(INSTALL.parent / "system", deploy_dir / "system")
    _wire_real_install_stubs(exist_box)

    res_exist = subprocess.run(
        [BASH, str(PROVISION)],
        env={**exist_box.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_exist.returncode == 0, (res_exist.stdout, res_exist.stderr)
    assert (exist_box.home / ".config" / "systemd" / "user" / "sigint101.service").is_file()
    assert "waiting for it" not in res_exist.stderr

    # (B) Fresh --branch run at 513f615 passes final check; pre-Slice-A branch still refuses.
    real_git = shutil.which("git")
    assert real_git is not None
    bare = _init_course_bare_repo(_subdir(tmp_path, "f2-origin"))
    git_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    work = _subdir(tmp_path, "f2-work")
    subprocess.run(
        [real_git, "clone", "--branch", "main", str(bare), str(work)],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    subprocess.run(
        [real_git, "-C", str(work), "checkout", "-b", "slice-a-513f615", "main"],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    (work / "deploy" / "install.sh").write_bytes(slice_a_bytes)
    (work / "deploy" / "install.sh").chmod(0o755)
    shutil.copy2(PROVISION, work / "deploy" / "provision.sh")
    shutil.copy2(INSTALL.parent / "watchdog_helper.py", work / "deploy" / "watchdog_helper.py")
    (work / "deploy" / "desktop").mkdir(exist_ok=True)
    _prov_stub(work / "deploy" / "desktop" / "apply-theme.sh", "exit 0")
    subprocess.run(
        [real_git, "-C", str(work), "add", "deploy"],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    subprocess.run(
        [real_git, "-C", str(work), "commit", "-m", "Slice A 513f615 installer"],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    subprocess.run(
        [real_git, "-C", str(work), "push", "origin", "slice-a-513f615"],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )

    fresh_ok = ProvisionBox(_subdir(tmp_path, "f2-fresh-513f615"))
    shutil.rmtree(fresh_ok.home / "sigint-101")
    _install_real_git_redirect(fresh_ok, bare)
    _wire_real_install_stubs(fresh_ok)
    # Fake venv python after clone so step_venv passes without pip.
    shutil.rmtree(fresh_ok.home / "sigint-101")
    res_fresh_ok = subprocess.run(
        [BASH, str(PROVISION), "--branch", "slice-a-513f615"],
        env={**fresh_ok.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_fresh_ok.returncode == 0, (res_fresh_ok.stdout, res_fresh_ok.stderr)
    assert (fresh_ok.home / ".config" / "systemd" / "user" / "sigint101.service").is_file()
    assert "waiting for it" not in res_fresh_ok.stderr

    # Companion pre-Slice-A branch still refuses cleanly at step_kiosk without deadlocking.
    fresh_old = ProvisionBox(_subdir(tmp_path, "f2-fresh-old"))
    shutil.rmtree(fresh_old.home / "sigint-101")
    _install_real_git_redirect(fresh_old, bare)
    res_fresh_old = subprocess.run(
        [BASH, str(PROVISION), "--branch", "old-branch"],
        env={**fresh_old.env, "SIGINT101_TESTING": "1", "SIGINT101_TEST_INSTALL_WAIT_S": "2"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_fresh_old.returncode == 1, (res_fresh_old.stdout, res_fresh_old.stderr)
    assert "still holds" not in res_fresh_old.stderr
    assert "handoff" in res_fresh_old.stderr.lower(), res_fresh_old.stderr


def test_provision_handoff_probe_enforces_exact_one_line_and_bounded_temp_file(tmp_path):
    """C102 r2 F3: probe requires exact single line + exit 0 via private temp file, bounded."""
    real_sleep = shutil.which("sleep")
    real_setsid = shutil.which("setsid")
    assert real_sleep is not None and real_setsid is not None
    handler = 'if [ "${1:-}" = "--handoff-version" ] && [ "$#" -eq 1 ]; then'

    def _run_probe_case(label: str, body: str, *, run_timeout: float = 10.0):
        box = ProvisionBox(_subdir(tmp_path, f"f3-{label}"))
        probe_tmp = _subdir(tmp_path, f"f3-tmp-{label}")
        stub = box.home / "sigint-101" / "deploy" / "install.sh"
        stub.write_text(f"#!/bin/bash\n{handler}\n{body}\nfi\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)
        markers = _wire_early_mutation_markers(box)
        started = time.monotonic()
        res = subprocess.run(
            [BASH, str(PROVISION)],
            env={
                **box.env,
                "TMPDIR": str(probe_tmp),
                "SIGINT101_TESTING": "1",
                "SIGINT101_TEST_INSTALL_WAIT_S": "2",
                "SIGINT101_TEST_PROBE_TIMEOUT_S": "1",
            },
            capture_output=True,
            text=True,
            timeout=run_timeout,
        )
        elapsed = time.monotonic() - started
        assert res.returncode == 1, (label, res.stdout, res.stderr)
        assert "handoff" in res.stderr.lower(), (label, res.stderr)
        assert list(probe_tmp.iterdir()) == [], (
            f"{label} left temp files: {list(probe_tmp.iterdir())}"
        )
        for name, marker in markers.items():
            assert not marker.exists(), f"{label} ran {name} before refusing"
        return elapsed

    # (A) Right text with extra blank lines must be refused (bash $(...) would strip them).
    _run_probe_case("extra-blank-lines", "  printf 'sigint101-install-handoff-v1\\n\\n'\n  exit 0")

    # (B) Right text with non-zero exit status must be refused.
    _run_probe_case("nonzero-exit", "  printf 'sigint101-install-handoff-v1\\n'\n  exit 1")

    # (C) Ordinary hang (even ignoring TERM) must be killed and refused within bound.
    hang_elapsed = _run_probe_case(
        "ordinary-hang",
        f"  trap '' TERM\n  exec \"{real_sleep}\" 15",
        run_timeout=10.0,
    )
    assert hang_elapsed < 5.0, f"ordinary hang probe exceeded bound: {hang_elapsed:.2f}s"

    # (D) Descendant leaving the timeout group with stdout open must not hold provision past bound.
    desc_pid_file = tmp_path / "f3-descendant.pid"
    try:
        desc_elapsed = _run_probe_case(
            "descendant-open-stdout",
            f'  "{real_setsid}" "{real_sleep}" 15 </dev/null 2>/dev/null &\n'
            f'  echo $! > "{desc_pid_file}"\n'
            f'  exec "{real_sleep}" 15',
            run_timeout=6.5,
        )
        assert desc_elapsed < 4.5, f"descendant keeping stdout open held probe: {desc_elapsed:.2f}s"
    finally:
        if desc_pid_file.exists():
            try:
                pid = int(desc_pid_file.read_text(encoding="utf-8").strip())
                os.kill(pid, signal.SIGKILL)
            except (ValueError, ProcessLookupError, OSError):
                pass


def test_provision_handoff_probe_timeout_kills_same_group_helper_ignoring_term(tmp_path):
    """C102 r3 F3: timeout SIGKILLs the probe's process group before reaping the leader,
    so a same-group helper ignoring TERM is gone even if the leader exits on TERM."""
    real_sleep = shutil.which("sleep")
    assert real_sleep is not None
    handler = 'if [ "${1:-}" = "--handoff-version" ] && [ "$#" -eq 1 ]; then'

    box = ProvisionBox(_subdir(tmp_path, "f3-r3-same-group"))
    probe_tmp = _subdir(tmp_path, "f3-r3-tmp")
    leader_pid_file = tmp_path / "f3-r3-leader.pid"
    helper_info_file = tmp_path / "f3-r3-helper.info"

    stub = box.home / "sigint-101" / "deploy" / "install.sh"
    stub.write_text(
        f"#!/bin/bash\n"
        f"{handler}\n"
        f'  printf \'%s\\n\' "$$" > "{leader_pid_file}"\n'
        f"  (\n"
        f"    trap '' TERM\n"
        f'    stat_line=$(<"/proc/$BASHPID/stat")\n'
        f'    read -r _ _ helper_pgid _ <<< "${{stat_line##*) }}"\n'
        f'    printf \'%s %s\\n\' "$BASHPID" "$helper_pgid" > "{helper_info_file}"\n'
        f'    exec "{real_sleep}" 30\n'
        f"  ) </dev/null >/dev/null 2>&1 &\n"
        f'  until [ -s "{helper_info_file}" ]; do "{real_sleep}" 0.01; done\n'
        f'  exec "{real_sleep}" 30\n'
        f"fi\n"
        f"exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    markers = _wire_early_mutation_markers(box)

    leader_pid: int | None = None
    helper_pid: int | None = None
    provision_returned = False
    helper_gone = False
    try:
        started = time.monotonic()
        res = subprocess.run(
            [BASH, str(PROVISION)],
            env={
                **box.env,
                "TMPDIR": str(probe_tmp),
                "SIGINT101_TESTING": "1",
                "SIGINT101_TEST_INSTALL_WAIT_S": "2",
                "SIGINT101_TEST_PROBE_TIMEOUT_S": "1",
            },
            capture_output=True,
            text=True,
            timeout=10.0,
        )
        provision_returned = True
        elapsed = time.monotonic() - started
        assert res.returncode == 1, (res.stdout, res.stderr)
        assert "handoff" in res.stderr.lower(), res.stderr
        assert elapsed < 4.5, f"probe timeout cleanup exceeded bound: {elapsed:.2f}s"
        assert list(probe_tmp.iterdir()) == [], (
            f"probe left temp files: {list(probe_tmp.iterdir())}"
        )
        for name, marker in markers.items():
            assert not marker.exists(), f"provision ran {name} before refusing"

        leader_pid = int(leader_pid_file.read_text(encoding="utf-8").strip())
        raw_pid, raw_pgid = helper_info_file.read_text(encoding="utf-8").strip().split()
        helper_pid = int(raw_pid)
        helper_pgid = int(raw_pgid)
        assert helper_pgid == leader_pid, (
            f"fixture bug: helper pgid {helper_pgid} != leader pid {leader_pid}"
        )

        # Allow a brief moment for the kill to land, while a surviving 30s sleeper remains
        # alive well past this window. A zombie is dead: when init reaps it is the host's affair.
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            if not _running(helper_pid):
                helper_gone = True
                break
            time.sleep(0.02)
        assert helper_gone, (
            f"same-group helper pid {helper_pid} (pgid {helper_pgid}) survived probe timeout"
        )
    finally:
        if not provision_returned:
            if leader_pid is None and leader_pid_file.exists():
                try:
                    leader_pid = int(leader_pid_file.read_text(encoding="utf-8").strip())
                except (ValueError, OSError):
                    leader_pid = None
            if leader_pid is not None:
                try:
                    os.kill(leader_pid, signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    pass
        if not helper_gone:
            if helper_pid is None and helper_info_file.exists():
                try:
                    helper_pid = int(
                        helper_info_file.read_text(encoding="utf-8").strip().split()[0]
                    )
                except (ValueError, IndexError, OSError):
                    helper_pid = None
            if helper_pid is not None:
                try:
                    os.kill(helper_pid, signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    pass
