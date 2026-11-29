# ABOUTME: Registers shared fixtures for the suite and isolates HOME per test.
# ABOUTME: Radio and hardware isolation live in the radio fixtures plugin.

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest_plugins = ("tests.radio_fixtures",)


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME and Path.home() at each test's tmp_path so no test reaches real ~/.cache."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        Path,
        "home",
        classmethod(lambda cls: Path(os.environ.get("HOME") or str(tmp_path))),
    )
    return tmp_path
