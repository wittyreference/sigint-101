# ABOUTME: Publishes private SigMF pairs below the configured data directory.
# ABOUTME: Checks space and ownership under a cross-console lock, with passive catalog reads.

import ctypes
import errno
import fcntl
import logging
import os
import re
import stat
import time
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .snapshot import SnapshotError, read_fd_mount_id
from .staging import (
    _DIR_FLAGS,
    _OWNER_LOCK,
    _OWNER_NAME,
    _PENDING_NAME,
    _open_lock_file,
    _still_named,
    create_owner,
    sweep_owners,
)
from .storage import fsync_fd

PAIR_ALLOWANCE = 5_000_000
QUOTA = 25_000_000
HEADROOM = 64 * 1024 * 1024
META_LIMIT = 65_536
STEM = re.compile(r"c-[0-9]{8}t[0-9]{6}z-[0-9a-f]{32}")
FILE_FLAGS = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
ROOT = "captures"
STAGING = ".staging"
LOCK = ".store.lock"
PAYLOAD = "payload"
PUBLISHING = ".publishing"
SUFFIXES = (".sigmf-data", ".sigmf-meta")
_LOG = logging.getLogger(__name__)


class CaptureStorageError(RuntimeError):
    def __init__(self, message, *, full=False, busy=False):
        super().__init__(message)
        self.full = full
        self.busy = busy


class CaptureNotFound(CaptureStorageError):
    def __init__(self, message="No such saved clip"):
        super().__init__(message)


def _invalid(what):
    return OSError(errno.EPERM, f"cannot verify {what}")


def _private_file(fd):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise _invalid("capture file")
    return info


def _private_dir(fd, *, mount=None, parent=False):
    info = os.fstat(fd)
    mode = stat.S_IMODE(info.st_mode)
    if (info.st_uid != os.geteuid() or (mode & 0o022 if parent else mode != 0o700)
            or (mount is not None and read_fd_mount_id(fd) != mount)):
        raise _invalid("capture directory")
    return info


@contextmanager
def _directory(parent, name, mount, *, create=False):
    made = False
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
        else:
            made = True
    fd = os.open(name, _DIR_FLAGS, dir_fd=parent)
    try:
        if made:
            # A setgid data parent can pass its bit to a mkdir that requested 0700.
            _private_dir(fd, mount=mount, parent=True)
            if not _still_named(parent, name, fd):
                raise _invalid("capture directory identity")
            os.fchmod(fd, 0o700)
            fsync_fd(fd)
            fsync_fd(parent)
        _private_dir(fd, mount=mount)
        yield fd
    finally:
        os.close(fd)


def _names(stem):
    return [stem + suffix for suffix in SUFFIXES]


def _rename_new(src_fd, src, dst_fd, dst):
    # Linux renameat2 makes the absence check part of the rename. Plain rename could
    # replace a pre-existing empty directory between a userspace check and the syscall.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOTSUP, "atomic no-replace rename is unavailable")
    if rename(src_fd, os.fsencode(src), dst_fd, os.fsencode(dst), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


@contextmanager
def _entries(fd, names, mount):
    """Keep checked descriptors open while the caller verifies identities or unlinks."""
    with ExitStack() as stack:
        files = {}
        for name in names:
            entry = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=fd)
            stack.callback(os.close, entry)
            info = _private_file(entry)
            if read_fd_mount_id(entry) != mount or not _still_named(fd, name, entry):
                raise _invalid("capture file identity")
            files[name] = (entry, info)
        yield files


def _empty_stage(staging, name, owner, owner_info):
    mount = read_fd_mount_id(staging)
    _private_dir(owner, mount=mount)
    if not _still_named(staging, name, owner):
        raise _invalid("capture staging owner identity")
    entries = set(os.listdir(owner))
    if entries - {_OWNER_LOCK, PAYLOAD}:
        raise _invalid("capture staging contents")
    if PAYLOAD in entries:
        with _directory(owner, PAYLOAD, mount) as payload:
            names = os.listdir(payload)
            pair_names = set(names) - {PUBLISHING}
            stems = {entry.removesuffix(suffix) for entry in pair_names for suffix in SUFFIXES
                     if entry.endswith(suffix)}
            if pair_names and (len(stems) != 1 or not STEM.fullmatch(stem := next(iter(stems)))
                               or not pair_names <= set(_names(stem))):
                raise _invalid("capture staging payload names")
            with _entries(payload, names, mount) as files:
                if (not _still_named(staging, name, owner)
                        or not _still_named(owner, PAYLOAD, payload)
                        or not all(_still_named(payload, n, f) for n, (f, _) in files.items())):
                    raise _invalid("capture staging identity")
                for entry in names:
                    os.unlink(entry, dir_fd=payload)
            if _still_named(owner, PAYLOAD, payload):
                os.rmdir(PAYLOAD, dir_fd=owner)
    if _OWNER_LOCK in entries:
        with _entries(owner, [_OWNER_LOCK], mount):
            os.unlink(_OWNER_LOCK, dir_fd=owner)
    if os.path.samestat(os.stat(name, dir_fd=staging, follow_symlinks=False), owner_info):
        os.rmdir(name, dir_fd=staging)


def _warn_stage(name, error):
    _LOG.warning("Capture left staging entry %s in place: %s", name, error)


def _write(parent, name, data, mount):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FILE_FLAGS, 0o600, dir_fd=parent)
    try:
        if read_fd_mount_id(fd) != mount:
            raise _invalid("capture storage mount")
        _private_file(fd)
        view = memoryview(data)
        while view:
            count = os.write(fd, view)
            if not count:
                raise OSError(errno.EIO, "capture write made no progress")
            view = view[count:]
        fsync_fd(fd)
    finally:
        os.close(fd)


def _sync_marker(clip, mount):
    _write(clip, PUBLISHING, b"", mount)
    fsync_fd(clip)


def _reclaim_marked(root, stem, clip, mount):
    names = set(os.listdir(clip))
    if PUBLISHING not in names:
        return False
    pair = _names(stem)
    if names - {PUBLISHING, *pair}:
        raise _invalid("marked capture contents")
    with _entries(clip, names, mount) as files:
        for name in pair:
            if name in files:
                if (not _still_named(root, stem, clip)
                        or not _still_named(clip, PUBLISHING, files[PUBLISHING][0])
                        or not _still_named(clip, name, files[name][0])):
                    raise _invalid("marked capture identity")
                os.unlink(name, dir_fd=clip)
        # Make the absence of the pair durable before removing what hides it.
        fsync_fd(clip)
        if (not _still_named(root, stem, clip) or set(os.listdir(clip)) != {PUBLISHING}
                or not _still_named(clip, PUBLISHING, files[PUBLISHING][0])):
            raise _invalid("marked capture marker identity")
        os.unlink(PUBLISHING, dir_fd=clip)
        try:
            os.rmdir(stem, dir_fd=root)
        except OSError:
            if _still_named(root, stem, clip):
                _sync_marker(clip, mount)
            raise
    return True


def _sweep_marked(root, mount):
    for stem in os.listdir(root):
        if not STEM.fullmatch(stem):
            continue
        try:
            info = os.stat(stem, dir_fd=root, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                continue
            with _directory(root, stem, mount) as clip:
                if _reclaim_marked(root, stem, clip, mount):
                    fsync_fd(root)
        except (OSError, SnapshotError) as exc:
            _LOG.warning("Capture could not reclaim marked pair %s: %s", stem, exc)


def _measure_files(parent):
    total = 0
    for name in os.listdir(parent):
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def _used(root, staging, mount):
    size = 0
    for stem in os.listdir(root):
        if not STEM.fullmatch(stem):
            continue
        try:
            with _directory(root, stem, mount) as clip:
                size += _measure_files(clip)
        except OSError as exc:
            # A stray link or a vanished name is not a clip. Checked directory opens never
            # follow it. Ownership, mount and other verification failures still refuse.
            if exc.errno not in {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}:
                raise
    for name in os.listdir(staging):
        if not (_OWNER_NAME.fullmatch(name) or _PENDING_NAME.fullmatch(name)):
            continue
        try:
            with (_directory(staging, name, mount) as owner,
                  _directory(owner, PAYLOAD, mount) as payload):
                size += _measure_files(payload)
        except FileNotFoundError:
            pass
    return size


def _space(root, staging, mount):
    disk = os.fstatvfs(root)
    if disk.f_bavail * disk.f_frsize < PAIR_ALLOWANCE + HEADROOM:
        raise CaptureStorageError("Capture storage is full: keep 64 MiB free", full=True)
    if _used(root, staging, mount) + PAIR_ALLOWANCE > QUOTA:
        raise CaptureStorageError("Capture storage is full: 25 MB capture quota", full=True)


def _is_full(exc):
    return isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT}


def _storage_error(exc):
    if _is_full(exc):
        return CaptureStorageError("Capture storage is full: disk write refused", full=True)
    return CaptureStorageError(f"Capture storage error: {exc}")


def _restore_marker(clip, stem, mount, files, errors):
    try:
        _sync_marker(clip, mount)
    except (OSError, SnapshotError) as exc:
        errors.append(("restore its marker", exc))
        try:
            if PUBLISHING in os.listdir(clip):
                # A marker left by a failed file sync has unconfirmed durability.
                # Syncing the directory alone cannot make that file durable.
                with _entries(clip, [PUBLISHING], mount) as marker:
                    fsync_fd(marker[PUBLISHING][0])
            else:
                # A full disk can refuse a new marker file. Use the failed pair's
                # own metadata as the marker, so this can never be a complete pair.
                meta = _names(stem)[1]
                if not _still_named(clip, meta, files[meta][0]):
                    raise _invalid("capture rollback metadata identity")
                _rename_new(clip, meta, clip, PUBLISHING)
                fsync_fd(files[meta][0])
            fsync_fd(clip)
        except (OSError, SnapshotError) as recovery_error:
            errors.append(("hide the failed pair", recovery_error))


def _commit_pair(root, stem, owner, payload, mount, files):
    marker_removed = False
    try:
        # Keep the synced marker until both parents are durable.
        fsync_fd(owner)
        fsync_fd(root)
        if (not _still_named(root, stem, payload)
                or not _still_named(payload, PUBLISHING, files[PUBLISHING][0])):
            raise _invalid("capture publication marker identity")
        os.unlink(PUBLISHING, dir_fd=payload)
        marker_removed = True
        fsync_fd(payload)
    except OSError as publication_error:
        parent, name = root, stem
        try:
            if not _still_named(root, stem, payload):
                raise _invalid("capture rollback identity")
            _rename_new(root, stem, owner, PAYLOAD)
            parent, name = owner, PAYLOAD
            fsync_fd(root)
            fsync_fd(owner)
        except OSError as rollback_error:
            errors = [("sync saved pair", publication_error), ("roll it back", rollback_error)]
            if marker_removed:
                try:
                    if not _still_named(parent, name, payload):
                        raise _invalid("capture marker restoration identity")
                    _restore_marker(payload, stem, mount, files, errors)
                except OSError as exc:
                    errors.append(("restore its marker", exc))
            # If unlink succeeded but the payload sync, rollback rename and marker
            # restoration all failed, catalog() can see the complete pair after save()
            # reports failure. Whether it remains after a reboot depends on the unlink.
            full = any(_is_full(error) for _, error in errors)
            label = "Capture storage is full" if full else "Capture storage error"
            details = " or ".join(f"{action} ({error})" for action, error in errors)
            raise CaptureStorageError(
                f"{label}: could not {details}", full=full,
            ) from rollback_error
        raise


def _lock_exclusive(fd):
    deadline = time.monotonic() + 0.25
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise CaptureStorageError("Capture storage is busy", busy=True) from None
            time.sleep(0.01)


class CaptureStore:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)

    @contextmanager
    def _parent(self):
        parent = os.open(self.data_dir, _DIR_FLAGS)
        try:
            _private_dir(parent, parent=True)
            yield parent, read_fd_mount_id(parent)
        finally:
            os.close(parent)

    @contextmanager
    def _root(self, *, create):
        with self._parent() as (parent, mount):
            with _directory(parent, ROOT, mount, create=create) as root:
                yield parent, root, mount

    @contextmanager
    def _locked(self, *, create=True, check_space=True):
        try:
            with ExitStack() as stack:
                parent, mount = stack.enter_context(self._parent())
                try:
                    root = stack.enter_context(_directory(parent, ROOT, mount, create=create))
                except FileNotFoundError as exc:
                    if not create:
                        raise CaptureNotFound() from exc
                    raise
                lock = _open_lock_file(root, LOCK, create=True)
                stack.callback(os.close, lock)
                _private_file(lock)
                _lock_exclusive(lock)
                if not _still_named(root, LOCK, lock) or not _still_named(parent, ROOT, root):
                    raise _invalid("capture store lock or root")
                staging = stack.enter_context(_directory(root, STAGING, mount, create=True))
                sweep_owners(staging, _empty_stage, _warn_stage)
                _sweep_marked(root, mount)
                if check_space:
                    _space(root, staging, mount)
                yield parent, root, staging, mount
        except (OSError, SnapshotError) as exc:
            raise _storage_error(exc) from exc

    @contextmanager
    def _writer(self):
        with self._locked(create=True, check_space=True) as context:
            yield context

    def preflight(self):
        with self._writer():
            pass

    def delete(self, clip_id):
        """Remove one verified saved pair and return its receipt."""
        if not isinstance(clip_id, str) or not STEM.fullmatch(clip_id):
            raise CaptureNotFound()
        with self._locked(create=False, check_space=False) as (parent, root, _staging, mount):
            try:
                info = os.stat(clip_id, dir_fd=root, follow_symlinks=False)
            except FileNotFoundError:
                raise CaptureNotFound() from None
            if not stat.S_ISDIR(info.st_mode):
                raise _invalid("capture directory")
            with _directory(root, clip_id, mount) as clip:
                _lock_exclusive(clip)
                if not _still_named(root, clip_id, clip) or not _still_named(parent, ROOT, root):
                    raise _invalid("capture directory identity")
                names = _names(clip_id)
                if set(os.listdir(clip)) != set(names):
                    raise _invalid("capture contents")
                with _entries(clip, names, mount) as files:
                    total_bytes = sum(entry_info.st_size for _, entry_info in files.values())
                _sync_marker(clip, mount)
                if not _reclaim_marked(root, clip_id, clip, mount):
                    raise _invalid("marked capture marker")
                fsync_fd(root)
            return {"id": clip_id, "bytes": total_bytes}

    def catalog(self):
        """List complete private pairs without creating anything or taking the writer lock."""
        result = []
        try:
            with self._root(create=False) as (parent, root, mount):
                for stem in sorted(os.listdir(root)):
                    if not STEM.fullmatch(stem):
                        continue
                    try:
                        with _directory(root, stem, mount) as clip:
                            # Skip only the pair whose final sync or recovery is in progress.
                            fcntl.flock(clip, fcntl.LOCK_SH | fcntl.LOCK_NB)
                            if set(os.listdir(clip)) != set(names := _names(stem)):
                                continue
                            with _entries(clip, names, mount) as files:
                                if (_still_named(root, stem, clip)
                                        and _still_named(parent, ROOT, root)):
                                    result.append({"id": stem, "bytes": sum(
                                        info.st_size for _, info in files.values())})
                    except (OSError, SnapshotError):
                        pass
        except (OSError, SnapshotError):
            pass
        return result

    def save(self, data, meta, admit=lambda: True):
        if len(meta) > META_LIMIT or len(data) + len(meta) > PAIR_ALLOWANCE:
            raise CaptureStorageError("Capture storage error: pair exceeds its size limit")
        with self._writer() as (parent, root, staging, mount):
            while True:
                date = datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%Sz")
                stem = f"c-{date}-{uuid.uuid4().hex}"
                try:
                    os.stat(stem, dir_fd=root, follow_symlinks=False)
                except FileNotFoundError:
                    break
            name, owner, lock = create_owner(staging, "Capture")
            try:
                _private_dir(owner, mount=mount)
                _private_file(lock)
                with _directory(owner, PAYLOAD, mount, create=True) as payload:
                    names = _names(stem)
                    _write(payload, PUBLISHING, b"", mount)
                    for entry, contents in zip(names, (data, meta), strict=True):
                        _write(payload, entry, contents, mount)
                    fsync_fd(payload)
                    if not admit():
                        return None
                    entries = [PUBLISHING, *names]
                    with _entries(payload, entries, mount) as files:
                        data_parent = os.stat(self.data_dir, follow_symlinks=False)
                        if (not os.path.samestat(data_parent, os.fstat(parent))
                                or not _still_named(parent, ROOT, root)
                                or not _still_named(root, STAGING, staging)
                                or not _still_named(staging, name, owner)
                                or not _still_named(owner, PAYLOAD, payload)
                                or set(os.listdir(payload)) != set(entries)
                                or not all(_still_named(payload, n, fd)
                                           for n, (fd, _) in files.items())):
                            raise _invalid("capture publish identity")
                        fcntl.flock(payload, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        _rename_new(owner, PAYLOAD, root, stem)
                        _commit_pair(root, stem, owner, payload, mount, files)
                return {"id": stem, "bytes": len(data) + len(meta)}
            finally:
                try:
                    _empty_stage(staging, name, owner, os.fstat(owner))
                except (OSError, SnapshotError) as exc:
                    _warn_stage(name, exc)
                finally:
                    os.close(lock)
                    os.close(owner)
