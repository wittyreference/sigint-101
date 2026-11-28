# ABOUTME: Tests Slice A's shared legacy admission lock (~/.cache/sigint101/install.lock) across
# ABOUTME: deploy/provision.sh, deploy/install.sh, and deploy/kiosk/start-kiosk.sh (Open/Exit).

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101 import kiosk
from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.migrations import migrate_store_copy
from tests.test_kiosk_deploy import INSTALL, LAUNCHER, Box, _stub
from tests.test_provision import PROVISION, REPO, ProvisionBox, _setup_power_box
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
    old_install_bytes = subprocess.check_output(
        ["git", "-C", str(REPO), "show", "1226620:deploy/install.sh"]
    )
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
        _stub(
            box.bin,
            "chromium",
            f'touch "{browser_alive}"\n'
            f'echo launch >> "{launch_count}"\n'
            f'echo "chromium $*" >> "{box.log}"\n'
            'exit 0',
        )

        env = box.env(SIGINT101_TESTING="1", SIGINT101_TEST_INSTALL_WAIT_S="10")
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

            open1_go.write_text("go\n", encoding="utf-8")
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
