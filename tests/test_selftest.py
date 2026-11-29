# ABOUTME: Checks the Makefile's test targets and the slow pytest marker configuration.
# ABOUTME: Uses dry runs and pytestconfig to verify gates without starting a nested test suite.

import shlex
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("target, workers", [("selftest", ["-n", "auto"]),
                                              ("selftest-serial", [])])
def test_selftest_targets_use_the_same_coverage_gate(target, workers):
    result = subprocess.run(["make", "--no-print-directory", "-n", target], cwd=REPO,
                            capture_output=True,
                            text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    command = shlex.split(result.stdout)
    assert command == [".venv/bin/pytest", *workers, "--cov=sigint101", "--cov-fail-under=80", "-q"]


def test_slow_marker_is_registered_with_strict_markers(pytestconfig):
    registered = {
        line.split(":", 1)[0].split("(", 1)[0].strip()
        for line in pytestconfig.getini("markers")
    }
    assert "slow" in registered
    assert pytestconfig.getoption("strict_markers") or pytestconfig.getini("strict_markers")


def test_test_fast_target_skips_slow_tests_without_coverage():
    result = subprocess.run(["make", "--no-print-directory", "-n", "test-fast"], cwd=REPO,
                            capture_output=True,
                            text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    command = shlex.split(result.stdout)
    assert command == [
        "PYTEST_XDIST_AUTO_NUM_WORKERS=2", ".venv/bin/pytest",
        "-n", "auto", "-m", "not slow", "-q",
    ]
