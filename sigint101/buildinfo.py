# ABOUTME: Reads checkout build metadata from Git files on disk without launching Git.
# ABOUTME: Resolves loose refs, packed-refs, detached HEAD, gitdir files, and worktrees.

from __future__ import annotations

import re
from pathlib import Path

_COMMIT_PATTERN = r"[0-9a-fA-F]{40}"
_COMMIT_RE = re.compile(_COMMIT_PATTERN)
_PACKED_REF_RE = re.compile(rf"({_COMMIT_PATTERN}) (\S+)")
_BRANCH_PREFIX = "refs/heads/"
_HEAD_LIMIT = 1024
_LOOSE_REF_LIMIT = 128


def _empty(reason: str) -> dict[str, str | None]:
    return {"commit": None, "short": None, "branch": None, "reason": reason}


def _ok(commit: str, branch: str | None) -> dict[str, str | None]:
    sha = commit.lower()
    return {"commit": sha, "short": sha[:7], "branch": branch, "reason": None}


def _first_line(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    return lines[0].strip() if lines else ""


def _read_prefix(path: Path, limit: int) -> bytes:
    with path.open("rb", buffering=0) as record:
        return record.read(limit)


def _resolve_git_dir(root: Path) -> tuple[Path | None, str | None]:
    dot_git = root / ".git"
    if not dot_git.exists():
        return None, "no checkout: .git not found"
    if dot_git.is_dir():
        return dot_git, None
    if dot_git.is_file():
        line = _first_line(dot_git)
        if not line.startswith("gitdir:"):
            return None, "invalid .git file: missing gitdir"
        target = line[len("gitdir:"):].strip()
        if not target:
            return None, "invalid .git file: empty gitdir"
        target_path = Path(target)
        git_dir = target_path if target_path.is_absolute() else (root / target_path)
        if not git_dir.is_dir():
            return None, "git directory not found"
        return git_dir, None
    return None, "no checkout: .git is not a directory or file"


def _resolve_common_dir(git_dir: Path) -> tuple[Path | None, str | None]:
    commondir_file = git_dir / "commondir"
    if not commondir_file.exists():
        return git_dir, None
    if not commondir_file.is_file():
        return None, "invalid commondir: not a file"
    target = _first_line(commondir_file)
    if not target:
        return None, "invalid commondir: empty path"
    target_path = Path(target)
    common_dir = target_path if target_path.is_absolute() else (git_dir / target_path)
    if not common_dir.is_dir():
        return None, "common git directory not found"
    return common_dir, None


def _valid_ref_name(refname: str) -> bool:
    # Deliberately narrow Git's ref-name rules to printable ASCII for the build response.
    if not refname.startswith("refs/") or not re.fullmatch(r"[!-~]{1,255}", refname):
        return False
    if refname.endswith(".") or ".." in refname or "@{" in refname:
        return False
    if any(char in refname for char in "~^:?*[\\"):
        return False
    return all(
        part and not part.startswith(".") and not part.endswith(".lock")
        for part in refname.split("/")
    )


def _resolve_packed_ref(common_dir: Path, refname: str) -> str | None:
    packed = common_dir / "packed-refs"
    if not packed.is_file():
        return None
    for line in packed.read_bytes().decode("utf-8").split("\n"):
        if not line or line[0] in "#^":
            continue
        match = _PACKED_REF_RE.fullmatch(line)
        if match and match[2] == refname:
            return match[1]
    return None


def _resolve_ref(common_dir: Path, refname: str) -> tuple[str | None, str | None]:
    loose = common_dir / refname
    if loose.is_file():
        record = _read_prefix(loose, _LOOSE_REF_LIMIT)
        if len(record) < _LOOSE_REF_LIMIT:
            sha = record.decode("utf-8").removesuffix("\n")
            if _COMMIT_RE.fullmatch(sha):
                return sha, None
        return None, f"invalid commit in ref {refname}"
    sha = _resolve_packed_ref(common_dir, refname)
    if sha is not None:
        return sha, None
    return None, f"ref not found: {refname}"


def read_build(root: Path | str) -> dict[str, str | None]:
    """Return the commit, short SHA, branch, and reason for the checkout at root."""
    try:
        root_path = Path(root)
        git_dir, reason = _resolve_git_dir(root_path)
        if git_dir is None:
            return _empty(reason or "no checkout")

        common_dir, reason = _resolve_common_dir(git_dir)
        if common_dir is None:
            return _empty(reason or "common git directory not found")

        head_path = git_dir / "HEAD"
        if not head_path.is_file():
            return _empty("HEAD not found")

        head_bytes = _read_prefix(head_path, _HEAD_LIMIT + 1)
        if len(head_bytes) > _HEAD_LIMIT:
            return _empty("unrecognized HEAD format")
        head_text = head_bytes.decode("utf-8").removesuffix("\n")
        if head_text.startswith("ref: "):
            refname = head_text[len("ref: "):]
            if not refname:
                return _empty("empty ref in HEAD")
            if not _valid_ref_name(refname):
                return _empty("invalid ref name in HEAD")
            sha, reason = _resolve_ref(common_dir, refname)
            if sha is None:
                return _empty(reason or f"ref not found: {refname}")
            branch = (
                refname[len(_BRANCH_PREFIX):]
                if refname.startswith(_BRANCH_PREFIX)
                else None
            )
            return _ok(sha, branch)

        if _COMMIT_RE.fullmatch(head_text):
            return _ok(head_text, None)

        return _empty("unrecognized HEAD format")
    except OSError as exc:
        detail = exc.strerror or type(exc).__name__
        return _empty(f"unreadable checkout: {detail}")
    except UnicodeDecodeError:
        return _empty("unreadable checkout: invalid UTF-8")
