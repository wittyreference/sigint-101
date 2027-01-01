# ABOUTME: Find and stage the highest compatible authenticated version.
# ABOUTME: Recheck the local tag, commit and every installed file without a network.
import hashlib
import os
import re
import resource
import shutil
import stat
import subprocess
import time
from pathlib import Path

from .signed import key_order, require, verify
from .store import VERSION, fail, publish, sync_tree, write

FAILURES = (ValueError, subprocess.SubprocessError, OSError)


def limit():
    resource.setrlimit(resource.RLIMIT_FSIZE, (200 * 1024**2,) * 2)


def git(path, *args, protocol="https"):
    env = dict(
        PATH="/usr/bin",
        HOME="/dev/null",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL=protocol,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CEILING_DIRECTORIES=str(path.parent),
    )
    return subprocess.run(
        [
            "/usr/bin/git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "-c",
            "transfer.fsckObjects=true",
            "-c",
            "fetch.writeCommitGraph=false",
            "-c",
            "http.lowSpeedLimit=1000",
            "-c",
            "http.lowSpeedTime=60",
            *args,
        ],
        cwd=path,
        env=env,
        timeout=1800 if args[0] == "fetch" else 120,
        preexec_fn=limit,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if args[0] == "fetch" else subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
    ).stdout


def tag_oid(path, name, prefix):
    ref = "refs/tags/" + name
    oid = git(path, "rev-parse", "--verify", ref).decode().strip()
    require(oid.startswith(prefix) and git(path, "cat-file", "-t", oid) == b"tag\n")
    return oid


def inspect_tag(s, cfg, path, name, prefix):
    oid = tag_oid(path, name, prefix)
    require(int(git(path, "cat-file", "-s", oid)) <= 8192)
    git(path, "fsck", "--strict", "--no-dangling")
    info = verify(git(path, "cat-file", "tag", oid), name, s.keys, cfg["thing"])
    require(git(path, "cat-file", "-t", info["object"]) == b"commit\n")
    if "from" in info:
        first = git(Path(cfg["first_folder"]), "rev-parse", "HEAD").decode().strip()
        require(first in info["from"])
    return info


def compare(path, commit, data):
    require(git(path, "rev-parse", "HEAD").decode().strip() == commit)
    require((path / "data").readlink() == data)
    expected = {}
    for row in git(path, "ls-tree", "-rz", commit).split(b"\0")[:-1]:
        meta, name = row.split(b"\t", 1)
        if name.split(b"/", 1)[0] != b"data":
            mode, kind, oid = meta.split()
            require(kind == b"blob")
            expected[path / os.fsdecode(name)] = (mode, oid)

    for root, dirs, files in os.walk(path, onerror=fail):
        base = Path(root)
        if base == path:
            dirs.remove(".git")
        for item in dirs + files:
            file = base / item
            if file == path / "data":
                continue
            st = file.lstat()
            if stat.S_ISDIR(st.st_mode):
                continue
            require(file in expected)
            mode, oid = expected.pop(file)
            digest = hashlib.sha1(f"blob {st.st_size}\0".encode())
            if stat.S_ISLNK(st.st_mode):
                require(mode == b"120000")
                digest.update(os.readlink(bytes(file)))
            else:
                require(stat.S_ISREG(st.st_mode))
                require(mode == (b"100755" if st.st_mode & 0o100 else b"100644"))
                with file.open("rb") as stream:
                    while chunk := stream.read(65536):
                        digest.update(chunk)
            require(digest.hexdigest().encode() == oid)
    require(not expected)


def previous_commit(s, version):
    require(version == s.state().get("previous") and re.fullmatch(VERSION, version))
    path = s.versions / version
    number, prefix = version.split("-")
    cfg = s.config()
    oid = tag_oid(path, f"updates/{cfg['thing']}/{number}", prefix)
    commit = git(path, "rev-parse", "--verify", oid + "^{commit}").decode().strip()
    compare(path, commit, Path(cfg["first_folder"]) / "data")
    return commit


def recheck(s, version):
    require("rotation" not in s.state())
    require(re.fullmatch(VERSION, version))
    number, prefix = version.split("-")
    cfg = s.config()
    path = s.versions / version
    try:
        info = inspect_tag(s, cfg, path, f"updates/{cfg['thing']}/{number}", prefix)
        compare(path, info["object"], Path(cfg["first_folder"]) / "data")
        return info
    except FAILURES as error:
        raise ValueError("version failed verification") from error


def finish_rotation(s, state):
    # Persist the recovery decision before replacing the other file.
    write(s.keys / "release", state.pop("rotation"))
    replace_waiting(s, state, None)


def replace_waiting(s, state, version):
    old = state.pop("waiting", None)
    if version:
        state["waiting"] = version
    s.save(state)
    if (
        old
        and old not in (version, s.current(), state.get("previous"))
        and re.fullmatch(VERSION, old)
        and (s.versions / old).exists()
    ):
        shutil.rmtree(s.versions / old)


def load(s, cfg, version, name, oid, rotation):
    data = Path(cfg["first_folder"]) / "data"
    final = s.versions / version
    # A rename can survive a cut before the state note was written.
    if not rotation:
        require(version not in (s.current(), s.state().get("previous")))
        if final.is_symlink() or final.is_file():
            final.unlink()
        elif final.exists():
            try:
                info = inspect_tag(s, cfg, final, name, oid)
                compare(final, info["object"], data)
                return info
            except FAILURES:
                shutil.rmtree(final)

    part = s.versions / (version + ".part")
    ref = "refs/tags/" + name
    part.mkdir(mode=0o700)
    try:
        git(part, "init", "-q", "--template=")
        try:
            git(
                part,
                "fetch",
                "--depth=1",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                cfg["repository"],
                f"{ref}:{ref}",
                protocol=cfg.get("protocol", "https"),
            )
        except subprocess.SubprocessError as error:
            # Git can reject a malformed object during transfer, before inspect_tag.
            if b"fatal: fsck error" in (getattr(error, "stderr", None) or b""):
                raise
            # A broken transfer says nothing about this or any lower release.
            return None
        info = inspect_tag(s, cfg, part, name, oid)
        if not rotation:
            attributes = part / ".git/info/attributes"
            attributes.parent.mkdir(exist_ok=True)
            write(attributes, "* !text !eol !ident !filter !working-tree-encoding\n")
            git(part, "checkout", "--detach", info["object"])
            target = part / "data"
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.exists():
                shutil.rmtree(target)
            target.symlink_to(data)
            compare(part, info["object"], data)
            sync_tree(part)
            publish(part, final)
        return info
    finally:
        if part.exists():
            shutil.rmtree(part)


def look(s, now=None, prepare=None):
    with s.lock() as held:
        if not held:
            return
        # A page claims its offer before reading state under the main lock.
        # A look already past this point finishes before that read.
        with s.page_lock() as free:
            if not free:
                return
        if prepare:
            prepare(s)
        s.cleanup()
        state = s.state()
        if "rotation" in state:
            finish_rotation(s, state)
        now = time.time() if now is None else now
        if "looked" in state and 0 <= now - state["looked"] < 72000:
            return
        cfg = s.config()
        protocol = cfg.get("protocol", "https")
        repo = cfg["repository"]
        thing = cfg["thing"]
        try:
            listing = git(
                s.root,
                "ls-remote",
                "--refs",
                "--tags",
                "--",
                repo,
                "updates/keys/*",
                f"updates/{thing}/*",
                protocol=protocol,
            )
        except subprocess.SubprocessError:
            return
        data = Path(cfg["first_folder"]) / "data"
        tags = re.findall(
            rb"^([0-9a-f]{40})\trefs/tags/updates/([^/\n]+)/([1-9][0-9]{0,8})$", listing, re.M
        )
        for kind in ("keys", thing):
            rotation = kind == "keys"
            if not rotation:
                if not s.room(data):
                    state.update(problem="no room", looked=now)
                    s.save(state)
                    return
                state.pop("problem", None)
            floor = key_order(s.keys) if rotation else state["taken"]
            if not rotation and state.get("waiting"):
                floor = max(floor, int(state["waiting"].split("-")[0]) - 1)
            candidates = sorted(
                (
                    (int(n), oid.decode())
                    for oid, k, n in tags
                    if k == kind.encode() and int(n) > floor
                ),
                reverse=True,
            )
            for n, oid in candidates[:10]:
                name = f"updates/{kind}/{n}"
                version = f"{n}-{oid[:12]}"
                try:
                    info = load(s, cfg, version, name, oid, rotation)
                except FAILURES:
                    continue
                if info is None:
                    return
                if rotation:
                    state.update(rotation=info["release"], taken=info["course"])
                    s.save(state)
                    finish_rotation(s, state)
                    break
                state["looked"] = now
                replace_waiting(s, state, version)
                return
        state["looked"] = now
        s.save(state)
