# ABOUTME: Tests build metadata from Git checkout files and the console's version route.
# ABOUTME: Exercises the in-process app without hardware or Git subprocesses on the request path.

import random
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sigint101 import app as console_app
from sigint101.buildinfo import read_build
from tests.test_app import _client

COMMIT = "a" * 40
PEELED_COMMIT = "b" * 40
MAIN_HEAD = "ref: refs/heads/main\n"
MAIN_BUILD = {"commit": COMMIT, "short": COMMIT[:7], "branch": "main"}


@pytest.mark.parametrize(
    "files, expected, reason_fragment",
    [
        pytest.param(
            {"checkout/.git/HEAD": MAIN_HEAD, "checkout/.git/refs/heads/main": f"{COMMIT}\n"},
            MAIN_BUILD, None, id="loose-ref",
        ),
        pytest.param(
            {
                "checkout/.git/HEAD": MAIN_HEAD,
                "checkout/.git/packed-refs": (
                    "# pack-refs with: peeled fully-peeled sorted\n"
                    f"{COMMIT} refs/heads/main\n^{PEELED_COMMIT}\n"
                ),
            },
            MAIN_BUILD, None, id="packed-ref",
        ),
        pytest.param(
            {"checkout/.git/HEAD": f"{COMMIT}\n"},
            {**MAIN_BUILD, "branch": None}, None, id="detached",
        ),
        pytest.param(
            {
                "checkout/.git": "gitdir: ../store/wt\n",
                "store/wt/HEAD": MAIN_HEAD,
                "store/wt/refs/heads/main": f"{COMMIT}\n",
            },
            MAIN_BUILD, None, id="gitdir-file",
        ),
        pytest.param(
            {
                "checkout/.git": "gitdir: {tmp_path}/main/.git/worktrees/wt\n",
                "main/.git/worktrees/wt/HEAD": "ref: refs/heads/feature\n",
                "main/.git/worktrees/wt/commondir": "../..\n",
                "main/.git/packed-refs": f"{COMMIT} refs/heads/feature\n",
            },
            {**MAIN_BUILD, "branch": "feature"}, None, id="worktree",
        ),
        pytest.param(
            {}, {"commit": None, "short": None, "branch": None}, "no checkout", id="no-checkout",
        ),
        pytest.param(
            {"checkout/.git/HEAD": "ref: refs/heads/gone\n"},
            {"commit": None}, "refs/heads/gone", id="missing-ref",
        ),
        pytest.param(
            {"checkout/.git/HEAD": "not a commit\n"}, {"commit": None}, None, id="bad-head",
        ),
    ],
)
def test_read_build(tmp_path, files, expected, reason_fragment):
    root = tmp_path / "checkout"
    root.mkdir()
    for name, contents in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents.format(tmp_path=tmp_path), encoding="utf-8")

    build = read_build(root)

    assert isinstance(build, dict)
    assert set(build) == {"commit", "short", "branch", "reason"}
    assert {key: build[key] for key in expected} == expected
    if expected["commit"] is not None:
        assert build["reason"] is None
    else:
        assert isinstance(build["reason"], str) and build["reason"]
        if reason_fragment is not None:
            assert reason_fragment in build["reason"]


def _git_rev_parse(*args):
    root = Path(__file__).resolve().parents[1]
    assert (root / ".git").exists(), "No .git at the repository root"
    return subprocess.check_output(["git", "rev-parse", *args], cwd=root, text=True).strip()


def test_version_route_reports_the_checkout_commit(tmp_path):
    commit = _git_rev_parse("HEAD")
    branch = _git_rev_parse("--abbrev-ref", "HEAD")
    with _client(tmp_path) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    build = response.json()
    assert set(build) == {"commit", "short", "branch", "reason", "started_utc"}
    assert re.fullmatch(r"[0-9a-f]{40}", build["commit"])
    assert build["commit"] == commit
    assert build["short"] == commit[:7]
    assert build["branch"] == (None if branch == "HEAD" else branch)
    assert build["reason"] is None
    assert re.fullmatch(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", build["started_utc"])
    assert "no-store" in response.headers.get("Cache-Control", "").lower()


def test_version_route_starts_no_git_process(tmp_path, monkeypatch):
    commit = _git_rev_parse("HEAD")

    def refuse_subprocess(*args, **kwargs):
        raise AssertionError("The version route must not start a subprocess")

    with monkeypatch.context() as patch:
        for name in ("run", "Popen", "check_output"):
            patch.setattr(subprocess, name, refuse_subprocess)
        with _client(tmp_path) as client:
            response = client.get("/api/version")

    assert response.status_code == 200
    assert response.json()["commit"] == commit


FIXED_HEAD_REASONS = {"unrecognized HEAD format", "invalid ref name in HEAD", "empty ref in HEAD"}
HOSTILE_PATH = "/home/learner/secret-notes"
HOSTILE_WORD = "SECRETWORD"
OTHER = PEELED_COMMIT
COMMIT_BYTES = COMMIT.encode()
MAIN_HEAD_BYTES = MAIN_HEAD.encode()
MAIN_LOOSE = ".git/refs/heads/main"
MAIN_PACKED_ENTRY = COMMIT_BYTES + b" refs/heads/main"


def write_tree(tmp_path, files):
    root = tmp_path / "checkout"
    root.mkdir(parents=True)
    for relative_path, content in files.items():
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return root


def plain(build):
    assert set(build) == {"commit", "short", "branch", "reason"}
    for value in build.values():
        if isinstance(value, str):
            assert value.isprintable()
            assert len(value) <= 300


def assert_no_commit(build):
    assert (build["commit"], build["short"], build["branch"]) == (None, None, None)


@pytest.mark.parametrize(
    "head, loose",
    [
        pytest.param(f"ref: {HOSTILE_PATH}/x\n".encode(), False, id="absolute-ref"),
        pytest.param(MAIN_HEAD_BYTES + b"SECRETWORD second line\n", True, id="multiline"),
        pytest.param(b"ref: refs/heads/" + b"a" * 100_000 + b"\n", False, id="oversized-ref"),
        pytest.param(HOSTILE_WORD.encode() * 20_000, False, id="oversized-garbage"),
        pytest.param(b"ref: refs/heads/a\x1b[31mSECRETWORD\x07\n", True, id="control-chars"),
        pytest.param(b"ref: refs/heads/a\x00SECRETWORD\n", True, id="nul"),
        pytest.param(b"ref: refs/heads/a\tSECRETWORD\n", True, id="tab"),
        pytest.param(b"ref: refs/heads/a\rSECRETWORD\n", True, id="cr"),
        pytest.param(
            b"ref: refs/heads/../../../../home/learner/secret-notes\n", True, id="parents",
        ),
        pytest.param("ref: refs/heads/caf\u00e9-SECRETWORD\n".encode(), True, id="non-ascii"),
        pytest.param(b"SECRETWORD not a commit\n", False, id="garbage"),
        pytest.param(b"ref: \n", False, id="empty-ref"),
    ],
)
def test_malformed_head_is_never_echoed(tmp_path, head, loose):
    files = {".git/HEAD": head}
    if loose:
        files[MAIN_LOOSE] = COMMIT_BYTES
    build = read_build(write_tree(tmp_path, files))

    assert_no_commit(build)
    assert build["reason"] in FIXED_HEAD_REASONS
    if head == b"ref: \n":
        assert build["reason"] == "empty ref in HEAD"
    plain(build)
    raw = head.decode()
    for value in build.values():
        if isinstance(value, str):
            assert HOSTILE_PATH not in value
            assert HOSTILE_WORD not in value
            assert raw not in value
            assert all(value[start:start + 20] not in raw for start in range(len(value) - 19))


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"SECRETWORD not a hash\n", id="garbage"),
        pytest.param(
            (HOSTILE_WORD.encode() * (2**20 // len(HOSTILE_WORD) + 1))[:2**20],
            id="oversized-garbage",
        ),
        pytest.param(COMMIT_BYTES + b" \n", id="trailing-blank"),
        pytest.param(COMMIT_BYTES + b"\r\n", id="crlf"),
        pytest.param(COMMIT_BYTES + b"\nSECRETWORD\n", id="second-line"),
    ],
)
def test_loose_ref_content_is_never_echoed(tmp_path, content):
    build = read_build(write_tree(tmp_path, {".git/HEAD": MAIN_HEAD_BYTES, MAIN_LOOSE: content}))

    assert_no_commit(build)
    assert build["reason"] == "invalid commit in ref refs/heads/main"
    plain(build)
    for value in build.values():
        if isinstance(value, str):
            assert HOSTILE_WORD not in value
            assert content.decode() not in value


def test_a_dangling_valid_ref_names_only_the_validated_ref(tmp_path):
    build = read_build(write_tree(tmp_path, {
        ".git/HEAD": b"ref: refs/heads/gone\n",
        ".git/packed-refs": (
            f"{COMMIT} refs/heads/gone2\n{COMMIT} refs/heads/Gone\n{COMMIT} refs/tags/gone\n"
        ).encode(),
    }))

    assert_no_commit(build)
    assert build["reason"] == "ref not found: refs/heads/gone"
    plain(build)


def test_hostile_head_through_the_route(tmp_path, monkeypatch):
    root = write_tree(tmp_path, {
        ".git/HEAD": MAIN_HEAD_BYTES + b"SECRETWORD second line\n",
        MAIN_LOOSE: COMMIT_BYTES,
    })
    monkeypatch.setattr(console_app, "read_build", lambda _root: read_build(root))
    with _client(tmp_path) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    build = response.json()
    assert set(build) == {"commit", "short", "branch", "reason", "started_utc"}
    assert_no_commit(build)
    assert build["reason"] in FIXED_HEAD_REASONS
    for value in build.values():
        if isinstance(value, str):
            assert value.isprintable() and len(value) <= 300
    assert HOSTILE_WORD not in response.text
    assert HOSTILE_PATH not in response.text


@pytest.mark.parametrize("size", [0, 1, 40, 41, 64, 300, 5000])
def test_read_build_never_raises_on_random_bytes(tmp_path, size):
    content = random.Random(476).randbytes(size)
    for label, files in (
        ("head", {".git/HEAD": content}),
        ("loose", {".git/HEAD": MAIN_HEAD_BYTES, MAIN_LOOSE: content}),
        ("packed", {".git/HEAD": MAIN_HEAD_BYTES, ".git/packed-refs": content}),
    ):
        plain(read_build(write_tree(tmp_path / label, files)))


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("refs/heads/a..b", id="double-dot"),
        pytest.param("refs/heads/./main", id="dot-component"),
        pytest.param("refs/heads//main", id="double-slash"),
        pytest.param("refs/heads/main/", id="trailing-slash"),
        pytest.param("refs/heads/main.", id="trailing-dot"),
        pytest.param("refs/heads/main.lock", id="lock-suffix"),
        pytest.param("refs/heads/.hidden", id="hidden-component"),
        pytest.param("refs/heads/a~b", id="tilde"),
        pytest.param("refs/heads/a^b", id="caret"),
        pytest.param("refs/heads/a:b", id="colon"),
        pytest.param("refs/heads/a?b", id="question-mark"),
        pytest.param("refs/heads/a*b", id="asterisk"),
        pytest.param("refs/heads/a[b", id="open-bracket"),
        pytest.param("refs/heads/a\\b", id="backslash"),
        pytest.param("refs/heads/a@{b", id="reflog-syntax"),
        pytest.param("refs/heads/caf\u00e9", id="non-ascii"),
        pytest.param("refs/heads/x\x7f", id="del"),
        pytest.param("refs/heads/we ird", id="interior-space"),
        pytest.param("HEAD", id="head"),
        pytest.param("heads/main", id="missing-refs-prefix"),
        pytest.param("refs", id="refs-without-slash"),
        pytest.param("refs/", id="empty-ref-suffix"),
        pytest.param("refs/heads/", id="empty-branch-suffix"),
        pytest.param("refs/../x", id="parent-component"),
        pytest.param("../refs/heads/main", id="leading-parent"),
        pytest.param("/refs/heads/main", id="absolute"),
        pytest.param("refs/heads/" + "a" * 300, id="overlength"),
    ],
)
def test_invalid_ref_names_cannot_resolve(tmp_path, name):
    files = {
        ".git/HEAD": f"ref: {name}\n".encode(),
        ".git/packed-refs": f"{COMMIT} {name}\n".encode(),
    }
    if name == "refs/heads/we ird":
        files[f".git/{name}"] = COMMIT_BYTES
    build = read_build(write_tree(tmp_path, files))

    assert_no_commit(build)
    assert build["reason"] == "invalid ref name in HEAD"
    plain(build)
    for key, value in build.items():
        if key != "reason" and isinstance(value, str):
            assert name not in value


@pytest.mark.parametrize(
    "head, valid",
    [
        pytest.param(COMMIT_BYTES + b"\n", True, id="lf"),
        pytest.param(COMMIT_BYTES, True, id="no-lf"),
        pytest.param(COMMIT_BYTES + b" \n", False, id="trailing-blank"),
        pytest.param(COMMIT_BYTES + b"\t\n", False, id="trailing-tab"),
        pytest.param(COMMIT_BYTES + b"\r\n", False, id="crlf"),
        pytest.param(b" " + COMMIT_BYTES + b"\n", False, id="leading-blank"),
        pytest.param(COMMIT_BYTES + b"\n\n", False, id="extra-lf"),
        pytest.param(COMMIT_BYTES + b"\nextra\n", False, id="second-line"),
    ],
)
def test_detached_head_record_syntax(tmp_path, head, valid):
    build = read_build(write_tree(tmp_path, {".git/HEAD": head}))

    if valid:
        assert build == {**MAIN_BUILD, "branch": None, "reason": None}
    else:
        assert_no_commit(build)
        assert build["reason"] == "unrecognized HEAD format"
    plain(build)


@pytest.mark.parametrize(
    "head, valid",
    [
        pytest.param(MAIN_HEAD_BYTES, True, id="lf"),
        pytest.param(b"ref: refs/heads/main", True, id="no-lf"),
        pytest.param(b"ref: refs/heads/main \n", False, id="trailing-blank"),
        pytest.param(b"ref:  refs/heads/main\n", False, id="double-space"),
        pytest.param(b"ref:refs/heads/main\n", False, id="no-space"),
        pytest.param(b"ref: refs/heads/main\r\n", False, id="crlf"),
        pytest.param(b" ref: refs/heads/main\n", False, id="leading-blank"),
        pytest.param(MAIN_HEAD_BYTES + b"\n", False, id="extra-lf"),
    ],
)
def test_symbolic_head_record_syntax(tmp_path, head, valid):
    build = read_build(write_tree(tmp_path, {".git/HEAD": head, MAIN_LOOSE: COMMIT_BYTES}))

    if valid:
        assert build == {**MAIN_BUILD, "reason": None}
    else:
        assert_no_commit(build)
        assert build["reason"] in FIXED_HEAD_REASONS
    plain(build)


@pytest.mark.parametrize("ending", [pytest.param(b"\n", id="lf"), pytest.param(b"", id="no-lf")])
def test_loose_ref_record_syntax(tmp_path, ending):
    build = read_build(write_tree(tmp_path, {
        ".git/HEAD": MAIN_HEAD_BYTES, MAIN_LOOSE: COMMIT_BYTES + ending,
    }))

    assert build == {**MAIN_BUILD, "reason": None}
    plain(build)


@pytest.mark.parametrize(
    "packed, valid",
    [
        pytest.param(MAIN_PACKED_ENTRY + b"\n", True, id="lf"),
        pytest.param(MAIN_PACKED_ENTRY, True, id="no-lf"),
        pytest.param(COMMIT_BYTES + b"\trefs/heads/main\n", False, id="tab"),
        pytest.param(COMMIT_BYTES + b"  refs/heads/main\n", False, id="double-space"),
        pytest.param(b" " + MAIN_PACKED_ENTRY + b"\n", False, id="leading-blank"),
        pytest.param(MAIN_PACKED_ENTRY + b" \n", False, id="trailing-blank"),
        pytest.param(MAIN_PACKED_ENTRY + b"\r\n", False, id="crlf"),
        pytest.param(
            f"# pack-refs with: peeled fully-peeled sorted \n^{OTHER}\n\ngarbage\n".encode()
            + MAIN_PACKED_ENTRY + b"\n",
            True, id="skip-non-entries",
        ),
        pytest.param(
            f"{OTHER} refs/heads/elsewhere\n".encode() + MAIN_PACKED_ENTRY + b"\n",
            True, id="match-by-name",
        ),
    ],
)
def test_packed_ref_record_syntax(tmp_path, packed, valid):
    build = read_build(write_tree(tmp_path, {
        ".git/HEAD": MAIN_HEAD_BYTES, ".git/packed-refs": packed,
    }))

    if valid:
        assert build == {**MAIN_BUILD, "reason": None}
    else:
        assert_no_commit(build)
        assert build["reason"] == "ref not found: refs/heads/main"
    plain(build)


@pytest.mark.parametrize("layout", ["loose", "packed"])
@pytest.mark.parametrize(
    "name, branch",
    [
        ("refs/heads/main", "main"),
        ("refs/heads/feature/x-1_2.3", "feature/x-1_2.3"),
        ("refs/heads/release-1.2", "release-1.2"),
        ("refs/tags/v1.0", None),
        ("refs/remotes/origin/main", None),
    ],
    ids=["main", "nested-branch", "release-branch", "tag", "remote"],
)
def test_supported_layouts_with_valid_names(tmp_path, layout, name, branch):
    files = {".git/HEAD": f"ref: {name}\n".encode()}
    if layout == "loose":
        files[f".git/{name}"] = COMMIT_BYTES + b"\n"
    else:
        files[".git/packed-refs"] = f"{COMMIT} {name}\n".encode()
    build = read_build(write_tree(tmp_path, files))

    assert build == {**MAIN_BUILD, "branch": branch, "reason": None}
    plain(build)


def test_a_real_git_checkout_reads_back_correctly(tmp_path):
    assert shutil.which("git"), "git is required to test real checkout layouts"

    def git(cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def check_build(root, branch):
        commit = git(root, "rev-parse", "HEAD")
        build = read_build(root)
        assert build == {"commit": commit, "short": commit[:7], "branch": branch, "reason": None}
        plain(build)

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main", "--object-format=sha1")
    git(repo, "-c", "user.name=t", "-c", "user.email=t", "-c", "commit.gpgsign=false",
        "commit", "--quiet", "--allow-empty", "-m", "Fixture commit")
    check_build(repo, "main")
    git(repo, "pack-refs", "--all")
    check_build(repo, "main")

    worktree = tmp_path / "worktree"
    git(repo, "worktree", "add", "--quiet", "-b", "feature/worktree", str(worktree))
    check_build(worktree, "feature/worktree")


@pytest.mark.parametrize(
    "head, expected_size, expected_reason",
    [
        pytest.param(
            b"ref: refs/heads/" + b"a" * 1020 + b"\xff",
            1037,
            "unrecognized HEAD format",
            id="oversized-non-utf8",
        ),
        pytest.param(
            b"ref: refs/heads/" + b"a" * 1008 + b"\xff",
            1025,
            "unrecognized HEAD format",
            id="exact-1025-non-utf8",
        ),
        pytest.param(
            b"ref: refs/heads/" + b"a" * 1007 + b"\n",
            1024,
            "invalid ref name in HEAD",
            id="exact-1024-ref",
        ),
    ],
)
def test_head_size_bound_outcomes(tmp_path, head, expected_size, expected_reason):
    assert len(head) == expected_size
    build = read_build(write_tree(tmp_path, {".git/HEAD": head}))

    assert_no_commit(build)
    assert build["reason"] == expected_reason
    plain(build)


def test_oversized_head_bound_through_the_route(tmp_path, monkeypatch):
    root = write_tree(tmp_path, {".git/HEAD": b"ref: refs/heads/" + b"a" * 1020 + b"\xff"})
    monkeypatch.setattr(console_app, "read_build", lambda _root: read_build(root))
    with _client(tmp_path) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    build = response.json()
    assert set(build) == {"commit", "short", "branch", "reason", "started_utc"}
    assert_no_commit(build)
    assert build["reason"] == "unrecognized HEAD format"
    for value in build.values():
        if isinstance(value, str):
            assert value.isprintable() and len(value) <= 300


def test_head_read_is_bounded(tmp_path, monkeypatch):
    root = write_tree(tmp_path, {".git/HEAD": b"ref: refs/heads/" + b"a" * 100_000 + b"\n"})
    head_path = root / ".git" / "HEAD"
    real_open = Path.open
    bytes_read = 0
    head_opened = False

    class CountingReader:
        def __init__(self, stream):
            self._stream = stream

        def __enter__(self):
            self._stream.__enter__()
            return self

        def __exit__(self, *args):
            return self._stream.__exit__(*args)

        def read(self, size=-1):
            nonlocal bytes_read
            chunk = self._stream.read(size)
            bytes_read += len(chunk)
            return chunk

        def read1(self, size=-1):
            nonlocal bytes_read
            chunk = self._stream.read1(size)
            bytes_read += len(chunk)
            return chunk

        def readall(self):
            nonlocal bytes_read
            chunk = self._stream.readall()
            bytes_read += len(chunk)
            return chunk

        def readline(self, size=-1):
            nonlocal bytes_read
            chunk = self._stream.readline(size)
            bytes_read += len(chunk)
            return chunk

        def readinto(self, buffer):
            nonlocal bytes_read
            count = self._stream.readinto(buffer)
            if count:
                bytes_read += count
            return count

        def __getattr__(self, name):
            return getattr(self._stream, name)

    def tracked_open(self, *args, **kwargs):
        nonlocal head_opened
        stream = real_open(self, *args, **kwargs)
        if self == head_path:
            head_opened = True
            return CountingReader(stream)
        return stream

    monkeypatch.setattr(Path, "open", tracked_open)
    build = read_build(root)

    assert head_opened
    assert 0 < bytes_read <= 1025
    assert_no_commit(build)
    assert build["reason"] == "unrecognized HEAD format"
    plain(build)
