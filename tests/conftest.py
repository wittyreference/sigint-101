# ABOUTME: Registers shared fixtures for the suite and isolates HOME per test.
# ABOUTME: Radio and hardware isolation live in the radio fixtures plugin.

from __future__ import annotations

import os
from pathlib import Path

import pytest
from starlette.testclient import TestClient

pytest_plugins = ("tests.radio_fixtures",)

# The console answers only to an address or localhost, and the test client asks by the made-up name
# "testserver". Every test asks as the kiosk does, unless it names a base_url of its own.
_client_init = TestClient.__init__


def _ask_by_address(self, app, base_url="http://127.0.0.1:8008", *args, **kwargs):
    _client_init(self, app, base_url, *args, **kwargs)


TestClient.__init__ = _ask_by_address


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
