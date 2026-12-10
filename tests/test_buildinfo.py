# ABOUTME: Tests build metadata from Git checkout files and the console's version route.
# ABOUTME: Exercises the in-process app without hardware or Git subprocesses on the request path.

import re
import subprocess
from pathlib import Path

import pytest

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
