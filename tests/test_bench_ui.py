# ABOUTME: Slice 3 UI, CSS accessibility, read-only GET, logbook PRACTICE, and C101(1)
# ABOUTME: learner-safe error message tests for Tier A bench challenges.

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101 import app as app_mod
from sigint101 import challenges, replay
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from sigint101.replay import ReplayDecoder
from tests.child_fakes import Child
from tests.test_templates import THEMES, _contrast, _theme_tokens
from tests.test_theme_accessibility import _decls_for, _font_size_of, _resolve_colour

BENCH_DATA = bytes((127, 129, 130, 126, 128, 127))
BENCH_SHA512 = hashlib.sha512(BENCH_DATA).hexdigest()
BENCH_MATCH_LINE = (
    '{"time":"2026-11-02 07:58:35","model":"Acurite-Tower","id":12345,'
    '"channel":"A","temperature_C":16.0,"humidity":42,"mod":"ASK",'
    '"freq":433.952,"snr":30.8}'
)


def _absent():
    return RadioProbe(False, "lsusb", "no radio attached")


def _write_clip(root: Path, stem: str = "u4-ism-bench") -> None:
    root.mkdir(parents=True, exist_ok=True)
    meta = {
        "global": {
            "core:version": "1.2.0",
            "core:datatype": "cu8",
            "core:sample_rate": 250000,
            "core:hw": "RTL-SDR",
            "core:license": "https://creativecommons.org/publicdomain/zero/1.0/",
            "core:extensions": [{"name": "sigint101", "version": "1.0.0", "optional": False}],
            "sigint101:source": "Bench UI test capture",
            "sigint101:instrument": "ism",
            "core:sha512": BENCH_SHA512,
        },
        "captures": [{
            "core:sample_start": 0,
            "core:frequency": 433920000,
            "core:datetime": "2026-11-28T00:00:00Z",
        }],
        "annotations": [],
    }
    (root / f"{stem}.sigmf-meta").write_text(json.dumps(meta), encoding="utf-8")
    (root / f"{stem}.sigmf-data").write_bytes(BENCH_DATA)


def _make_ui_app(tmp_path: Path, *, with_clip: bool = False, spawn_fn=None):
    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    if with_clip:
        _write_clip(rec_dir)
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    def _default_spawn(argv, **kwargs):
        return Child(argv, code=0, said=BENCH_MATCH_LINE)

    app = app_mod.create_app(
        data_dir=data_dir,
        recordings_dir=rec_dir,
        probe=_absent,
        replay_factory=lambda **kw: ReplayDecoder(
            spawn=spawn_fn or _default_spawn,
            which=lambda _: "rtl_433",
            **kw,
        ),
    )
    return app, rec_dir, data_dir


def test_unit_4_shows_bench_tile_with_no_clip_when_absent_and_ready_when_present(tmp_path):
    # Absent clip -> "Bench (replay)" tile with NO CLIP badge, live find tile untouched.
    app_empty, _, _ = _make_ui_app(tmp_path / "empty", with_clip=False)
    with TestClient(app_empty) as client:
        html = client.get("/unit/4").text
        assert 'href="/unit/4/bench"' in html
        assert "Bench (replay)" in html
        assert "NO CLIP" in html
        assert "bench-mark--no_clip" in html
        assert 'href="/unit/4/challenge"' in html

    # Present clip -> READY mark; unit 5 (no bench catalog entry) has no bench tile.
    app_clip, _, _ = _make_ui_app(tmp_path / "clip", with_clip=True)
    with TestClient(app_clip) as client:
        html4 = client.get("/unit/4").text
        assert 'href="/unit/4/bench"' in html4
        assert "Bench (replay)" in html4
        assert "bench-mark--idle" in html4
        assert "NO CLIP" not in html4
        assert "data-bench-tile" not in client.get("/unit/5").text


def test_unit_4_bench_screen_reuses_challenge_template_and_decode_panel(tmp_path):
    app, _, _ = _make_ui_app(tmp_path, with_clip=True)
    with TestClient(app) as client:
        resp = client.get("/unit/4/bench")
        assert resp.status_code == 200
        html = resp.text
        assert "find-screen" in html
        assert "data-bench-screen" in html
        assert 'href="/unit/4"' in html
        assert 'src="/static/decode.js"' in html
        assert 'src="/static/find.js"' in html
        assert "data-replay-mark" in html
        assert "data-bench-run" in html
        assert "data-bench-choice" in html
        # Unknown/non-bench unit returns 404.
        assert client.get("/unit/1/bench").status_code == 404
        assert client.get("/unit/999/bench").status_code == 404


def test_bench_ui_gets_are_strictly_read_only_and_hash_zero_iq(tmp_path, monkeypatch):
    app, _, data_dir = _make_ui_app(tmp_path, with_clip=True)
    digest_calls: list[str] = []
    monkeypatch.setattr(replay, "digest_of", lambda r: digest_calls.append(r.stem))
    with TestClient(app) as client:
        db_before = (data_dir / "progress.db").read_bytes()
        events_before = read_events(data_dir / "events.jsonl")
        for path in ("/unit/4", "/unit/4/bench", "/logbook"):
            assert client.get(path).status_code == 200
        assert (data_dir / "progress.db").read_bytes() == db_before
        assert read_events(data_dir / "events.jsonl") == events_before
        assert digest_calls == []
        assert not app.state.replay.running


def test_logbook_shows_practice_mark_without_altering_live_api_stamps(tmp_path):
    app, _, _ = _make_ui_app(tmp_path, with_clip=True)
    with TestClient(app) as client:
        stamps_before = client.get("/api/stamps").json()
        # Seed a real bench pass through Progress's guarded path.
        assert app.state.progress.stage_attempt(
            challenges.BENCH_KIND, 4, 1000.0, 900,
            extra={
                "replay_run_id": "run-logbook",
                "recording": "u4-ism-bench",
                "digest": "aa" * 32,
                "recording_identity": '{"data":[1],"meta":[2],"root":[3]}',
                "tries": 0,
            },
        )
        aid = app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]["attempt_id"]
        inserted, tries = app.state.progress.record_attempt_pass(
            challenges.BENCH_KIND, 4, 1000.0, None,
            {
                "passed_at": 1005.0,
                "window_s": 900,
                "recording": "u4-ism-bench",
                "digest": "aa" * 32,
                "answer_field": "id",
                "choice": "id-12345",
            },
            attempt_id=aid,
            tries_from_attempt=True,
        )
        assert inserted and tries == 1

        # /logbook displays PRACTICE mark and bench row.
        logbook_html = client.get("/logbook").text
        assert "logbook-mark--practice" in logbook_html
        assert "PRACTICE" in logbook_html
        assert 'data-logbook-bench="4"' in logbook_html

        # /api/stamps live fields are completely unchanged!
        assert client.get("/api/stamps").json() == stamps_before

        # /unit/4 tile now displays PRACTICE.
        unit4_html = client.get("/unit/4").text
        assert "bench-mark--passed" in unit4_html
        assert "PRACTICE" in unit4_html


@pytest.mark.parametrize("theme", THEMES)
def test_bench_marks_are_hollow_18px_bundled_font_and_meet_wcag_aa(theme):
    tokens = _theme_tokens(theme)
    base = _decls_for(".bench-mark")
    assert _font_size_of(".bench-mark") >= 18
    assert base.get("font-family") == "var(--font-mono)"
    for mod in ("idle", "replaying", "no_clip", "passed", "unreadable"):
        decls = base | _decls_for(f".bench-mark--{mod}")
        assert decls.get("background") == "transparent", f".bench-mark--{mod} must stay hollow"
        fg = _resolve_colour(decls["color"], tokens)
        for surface in ("--bg", "--surface"):
            ratio = _contrast(fg, tokens[surface])
            assert ratio >= 4.5, f"{theme} .bench-mark--{mod} on {surface}: {ratio:.2f}:1"

    # Logbook PRACTICE mark: hollow dashed >= 18px distinct from solid STAMP and solid-square REPLAY
    practice = _decls_for(".logbook-mark") | _decls_for(".logbook-mark--practice")
    stamp = _decls_for(".logbook-mark") | _decls_for(".logbook-mark--stamp")
    replay_m = _decls_for(".logbook-mark") | _decls_for(".logbook-mark--replay")
    assert _font_size_of(".logbook-mark--practice") >= 18
    assert practice.get("background") == "transparent"
    assert "dashed" in practice.get("border", "")
    assert stamp.get("background") != "transparent"
    assert "dashed" not in replay_m.get("border", "")
    fg_p = _resolve_colour(practice["color"], tokens)
    for surface in ("--bg", "--surface"):
        assert _contrast(fg_p, tokens[surface]) >= 4.5


def test_c101_bench_routes_never_leak_raw_exception_text_or_paths(tmp_path, monkeypatch):
    """C101(1): bench error, evidence, and save_warning return fixed learner-safe messages,
    never raw sqlite/OSError text or local filesystem paths."""
    secret_path = "/var/private/secret/progress.db"
    raw_err = f"disk failure on {secret_path}: errno 28"

    def _boom_spawn(*_args, **_kwargs):
        raise OSError(raw_err)

    app, _, _ = _make_ui_app(tmp_path, with_clip=True, spawn_fn=_boom_spawn)
    with TestClient(app) as client:
        # 1. Spawn OSError with path -> fixed 503 message, zero path leak.
        r_spawn = client.post("/api/challenges/4/bench/start")
        assert r_spawn.status_code == 503
        b_spawn = r_spawn.json()
        assert b_spawn["error"]
        assert secret_path not in b_spawn["error"]
        assert secret_path not in b_spawn["evidence"]
        assert "errno 28" not in b_spawn["error"]

    app2, _, _ = _make_ui_app(tmp_path / "two", with_clip=True)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)
    with TestClient(app2) as client:
        r_ok = client.post("/api/challenges/4/bench/start")
        assert r_ok.status_code == 200
        att = r_ok.json()["attempt"]
        # Wait for decode.
        for _ in range(100):
            if client.get("/api/challenges/4/bench").json()["can_answer"]:
                break

        # 2. Storage OperationalError with path on answer -> fixed 503, zero leak.
        orig_pass = app2.state.progress.record_attempt_pass
        monkeypatch.setattr(
            app2.state.progress,
            "record_attempt_pass",
            lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError(raw_err)),
        )
        r_db = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att["attempt_id"],
                  "run_id": att["run_id"], "started_at": att["started_at"]},
        )
        assert r_db.status_code == 503
        assert secret_path not in (r_db.json()["error"] or "")
        assert "errno 28" not in (r_db.json()["error"] or "")
        monkeypatch.setattr(app2.state.progress, "record_attempt_pass", orig_pass)

        # 3. Log OSError with path after pass saved -> fixed save_warning, zero leak.
        real_log = app_mod.log_event
        monkeypatch.setattr(
            app_mod,
            "log_event",
            lambda p, k, pl, **kw: (_ for _ in ()).throw(OSError(raw_err))
            if k == "bench_pass" else real_log(p, k, pl, **kw),
        )
        r_warn = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att["attempt_id"],
                  "run_id": att["run_id"], "started_at": att["started_at"]},
        )
        assert r_warn.status_code == 200
        bw = r_warn.json()
        assert bw["state"] == "passed"
        assert bw["save_warning"]
        assert secret_path not in bw["save_warning"]
        assert "errno 28" not in bw["save_warning"]
        assert secret_path not in bw["evidence"]
