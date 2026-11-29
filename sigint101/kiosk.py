# ABOUTME: Exit SIGINT 101 to the Pi desktop: flag the exit, then close the full-screen browser.
# ABOUTME: The flag sits in XDG_RUNTIME_DIR (a tmpfs) so the watchdog holds off until the next boot.

from __future__ import annotations

import errno
import fcntl
import os
import re
import signal
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# The kiosk Chromium's own profile; deploy/kiosk/start-kiosk.sh launches it with this
# --user-data-dir, which is how the kiosk browser is told apart from any other Chromium.
KIOSK_PROFILE = Path(".config") / "chromium-kiosk"

# The watchdog relaunches the kiosk after a crash only while this flag is absent. The desktop
# icon's opener removes it again.
EXIT_FLAG_NAME = "sigint101-kiosk-exited"

# Bounded exclusive wait on ~/.cache/sigint101/install.lock for legacy console Exit requests.
LEGACY_EXIT_WAIT_S = 5.0


class KioskExitBlocked(RuntimeError):
    """Raised when the legacy admission gate refuses or times out on a desktop Exit request."""

    def __init__(self, message: str, *, status: int = 503):
        super().__init__(message)
        self.status = status


def _legacy_exit_wait_s(wait_s: float | None) -> float:
    if wait_s is not None:
        return max(0.0, float(wait_s))
    if os.environ.get("SIGINT101_TESTING") == "1":
        raw = os.environ.get("SIGINT101_TEST_INSTALL_WAIT_S", "")
        if raw.isdigit() and int(raw) > 0:
            return float(int(raw))
    return LEGACY_EXIT_WAIT_S


def _check_canonical_selector_absent(home_real: str) -> None:
    """Verify <realpath(home)>/.local/state/sigint101-updater/current.json is absent without
    following symlinks or doing a blocking open (safe against FIFOs and env overrides)."""
    euid = os.geteuid()
    try:
        cur_fd = os.open(home_real, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        raise KioskExitBlocked(f"cannot open home directory: {exc}", status=503) from exc
    try:
        for part in (".local", "state", "sigint101-updater"):
            try:
                nxt = os.open(
                    part,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=cur_fd,
                )
            except FileNotFoundError:
                return
            except OSError as exc:
                raise KioskExitBlocked(
                    f"cannot verify updater root ({part}): {exc}", status=503
                ) from exc
            os.close(cur_fd)
            cur_fd = nxt
            st = os.fstat(cur_fd)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != euid:
                raise KioskExitBlocked(f"untrusted updater path ({part})", status=503)
            if part == "sigint101-updater" and (st.st_mode & 0o002):
                raise KioskExitBlocked("untrusted updater root permissions", status=503)
        try:
            sel_st = os.stat("current.json", dir_fd=cur_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise KioskExitBlocked(
                f"cannot verify updater selector (current.json): {exc}", status=503
            ) from exc
        if not stat.S_ISREG(sel_st.st_mode) or sel_st.st_uid != euid:
            raise KioskExitBlocked(
                "untrusted or nonregular updater selector (current.json)", status=503
            )
        raise KioskExitBlocked(
            "this kit is enrolled in the managed updater; legacy Exit refused", status=409
        )
    finally:
        os.close(cur_fd)


@contextmanager
def legacy_exit_gate(*, home=None, wait_s: float | None = None):
    """Hold the shared ~/.cache/sigint101/install.lock exclusively and verify unenrolled state."""
    home_raw = str(Path(home) if home is not None else Path.home())
    if not home_raw:
        raise KioskExitBlocked("HOME is unset", status=503)
    home_real = os.path.realpath(home_raw)
    # Check canonical selector before touching ~/.cache so an enrolled kit never gets a new
    # ~/.cache/sigint101 directory from a refused legacy Exit; recheck below after locking.
    _check_canonical_selector_absent(home_real)
    euid = os.geteuid()
    home_fd = cache_fd = lock_dir_fd = lock_fd = None
    try:
        try:
            home_fd = os.open(home_real, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                cache_pre = os.stat(".cache", dir_fd=home_fd, follow_symlinks=False)
            except FileNotFoundError:
                cache_pre = None
            if cache_pre is not None:
                if stat.S_ISLNK(cache_pre.st_mode):
                    raise KioskExitBlocked(
                        "~/.cache cannot be a symlink; replace it with a real user-owned directory",
                        status=503,
                    )
                if not stat.S_ISDIR(cache_pre.st_mode) or cache_pre.st_uid != euid:
                    raise KioskExitBlocked("~/.cache is not a user-owned directory", status=503)
            try:
                os.mkdir(".cache", 0o700, dir_fd=home_fd)
            except FileExistsError:
                pass
            cache_fd = os.open(
                ".cache", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=home_fd,
            )
            cache_st = os.fstat(cache_fd)
            if not stat.S_ISDIR(cache_st.st_mode) or cache_st.st_uid != euid:
                raise KioskExitBlocked("~/.cache is not a user-owned directory", status=503)
            try:
                os.mkdir("sigint101", 0o700, dir_fd=cache_fd)
            except FileExistsError:
                pass
            lock_dir_fd = os.open(
                "sigint101", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=cache_fd,
            )
            dir_st = os.fstat(lock_dir_fd)
            if not stat.S_ISDIR(dir_st.st_mode) or dir_st.st_uid != euid:
                raise KioskExitBlocked(
                    "~/.cache/sigint101 is not a user-owned directory", status=503
                )
            os.fchmod(lock_dir_fd, 0o700)
            dir_st = os.fstat(lock_dir_fd)
            if (stat.S_IMODE(dir_st.st_mode) != 0o700
                    or not os.path.samestat(
                        dir_st, os.stat("sigint101", dir_fd=cache_fd, follow_symlinks=False)
                    )):
                raise KioskExitBlocked(
                    "~/.cache/sigint101 could not be verified as 0700", status=503
                )
            try:
                pre_st = os.stat("install.lock", dir_fd=lock_dir_fd, follow_symlinks=False)
            except FileNotFoundError:
                pre_st = None
            if pre_st is not None and (not stat.S_ISREG(pre_st.st_mode) or pre_st.st_uid != euid):
                raise KioskExitBlocked(
                    "~/.cache/sigint101/install.lock is not a user-owned plain file", status=503
                )
            lock_fd = os.open(
                "install.lock",
                (
                    os.O_WRONLY
                    | os.O_CREAT
                    | os.O_APPEND
                    | os.O_NOFOLLOW
                    | os.O_CLOEXEC
                    | os.O_NONBLOCK
                ),
                0o600,
                dir_fd=lock_dir_fd,
            )
            lock_st = os.fstat(lock_fd)
            if (not stat.S_ISREG(lock_st.st_mode) or lock_st.st_uid != euid
                    or not os.path.samestat(
                        lock_st, os.stat("install.lock", dir_fd=lock_dir_fd, follow_symlinks=False)
                    )):
                raise KioskExitBlocked(
                    "~/.cache/sigint101/install.lock is not a user-owned plain file", status=503
                )
        except OSError as exc:
            raise KioskExitBlocked(f"cannot open legacy admission lock: {exc}", status=503) from exc

        deadline = time.monotonic() + _legacy_exit_wait_s(wait_s)
        while True:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    raise KioskExitBlocked(
                        f"cannot lock legacy admission gate: {exc}", status=503
                    ) from exc
                if time.monotonic() >= deadline:
                    raise KioskExitBlocked(
                        "install or maintenance in progress; retry shortly", status=503
                    ) from None
                time.sleep(0.02)

        _check_canonical_selector_absent(home_real)
        yield
    finally:
        for fd in (lock_fd, lock_dir_fd, cache_fd, home_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass


@dataclass(frozen=True)
class KioskExit:
    """What an Exit did: where it flagged the exit, which browsers it closed, and why not."""

    flag: Path
    closed: tuple
    reason: str = ""

    @property
    def exited(self) -> bool:
        return bool(self.closed)


def exit_flag(runtime_dir=None) -> Path:
    """The exit flag's path, in the session's runtime dir (systemd's /run/user/<uid> by default)."""
    runtime = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / EXIT_FLAG_NAME


def proc_cmdlines(proc=Path("/proc")) -> list:
    """Every process's (pid, argv) from /proc. Kernel threads and vanished pids are skipped."""
    found = []
    for entry in Path(proc).iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        if argv:
            found.append((int(entry.name), argv))
    return sorted(found)


def request_exit(*, runtime_dir=None, home=None, processes=proc_cmdlines,
                 send_signal=os.kill) -> KioskExit:
    """Flag a deliberate exit, then SIGTERM the kiosk browser so the desktop shows.

    The flag goes down first: the watchdog takes "no kiosk browser alive" for a crash unless the
    flag is already there. Only the browser process itself is signalled (its helpers carry a
    --type= and go down with it); a Chromium on any other profile is the learner's own and stays.
    """
    flag = exit_flag(runtime_dir)
    flag.write_text(f"exit requested {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n", encoding="utf-8")
    marker = f"--user-data-dir={Path(home or Path.home()) / KIOSK_PROFILE}"
    # Matched on the joined command line, whole flags only: Chromium retitles its processes, so
    # /proc shows the browser's flags as one space-joined string rather than one per argument.
    is_kiosk = re.compile(rf"(?:^|\s){re.escape(marker)}(?:\s|$)")
    is_helper = re.compile(r"(?:^|\s)--type=")
    browsers = [pid for pid, argv in processes()
                if is_kiosk.search(" ".join(argv)) and not is_helper.search(" ".join(argv))]
    closed = []
    for pid in browsers:
        try:
            send_signal(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        closed.append(pid)
    reason = "" if closed else (f"no kiosk browser is running (none with {marker}), "
                                "so there is nothing to close")
    return KioskExit(flag=flag, closed=tuple(closed), reason=reason)
