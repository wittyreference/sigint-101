# ABOUTME: Slice 1 tests for Tier A bench challenges: catalog, ownership, two-phase Start/Restart,
# ABOUTME: atomic Answer races, full-pair staleness, rollback quarantine, and trial isolation.

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101 import app as app_mod
from sigint101 import challenges, replay
from sigint101.decode import Decoder
from sigint101.events import read_events
from sigint101.hardware import RadioProbe, RtlSdrDevice
from sigint101.migrations import migrate_store_copy
from sigint101.progress import Progress
from sigint101.replay import ReplayDecoder
from sigint101.trial import create_trial_app
from tests.child_fakes import Child
from tests.test_recording_asset import _u4_shipped_annotation

BENCH_DATA = bytes((127, 129, 130, 126, 128, 127))
BENCH_SHA512 = hashlib.sha512(BENCH_DATA).hexdigest()
BENCH_SHA256 = hashlib.sha256(BENCH_DATA).hexdigest()
BENCH_MATCH_LINE = (
    '{"time":"2026-11-02 07:58:35","model":"Acurite-Tower",'
    f'"id":{json.dumps(challenges.bench_for(4).expected_value)},'
    '"channel":"A","temperature_C":16.0,"humidity":42,"mod":"ASK",'
    '"freq":433.952,"snr":30.8}'
)
OTHER_SENSOR_LINE = (
    '{"time":"2026-11-02 07:58:35","model":"Other-Sensor","id":99999,'
    '"mod":"ASK","freq":433.92,"snr":12.0}'
)
BENCH_ARGV = [
    "rtl_433", "-F", "json", "-M", "level", "-s", "250000",
    "-f", "433920000", "-r", "cu8:-",
]

ALLOWED_BENCH_KEYS = frozenset({
    "unit_id",
    "mode",
    "state",
    "prompt",
    "display_field",
    "choices",
    "clip_available",
    "clip_stale",
    "can_answer",
    "attempt",
    "decodes",
    "passed_ever",
    "pass_count",
    "latest_pass",
    "practice_badge",
    "evidence",
    "error",
    "save_warning",
})


def _absent():
    return RadioProbe(False, "lsusb", "no radio attached")


def _bench_meta(*, freq: int = 433920000, sha512: str | None = BENCH_SHA512,
                instrument: str = "ism") -> dict:
    meta = {
        "global": {
            "core:version": "1.2.0",
            "core:datatype": "cu8",
            "core:sample_rate": 250000,
            "core:hw": "RTL-SDR",
            "core:license": "https://creativecommons.org/publicdomain/zero/1.0/",
            "core:extensions": [{"name": "sigint101", "version": "1.0.0", "optional": False}],
            "sigint101:source": "Bench test capture, 2026-11-28",
            "sigint101:instrument": instrument,
        },
        "captures": [{
            "core:sample_start": 0,
            "core:frequency": freq,
            "core:datetime": "2026-11-28T00:00:00Z",
        }],
        "annotations": [],
    }
    if sha512 is not None:
        meta["global"]["core:sha512"] = sha512
    return meta


def _write_bench_clip(root: Path, stem: str = "u4-ism-bench", *,
                      meta: dict | None = None, data: bytes = BENCH_DATA) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    meta_path = root / f"{stem}.sigmf-meta"
    data_path = root / f"{stem}.sigmf-data"
    meta_path.write_text(
        json.dumps(_bench_meta() if meta is None else meta),
        encoding="utf-8",
    )
    data_path.write_bytes(data)
    return meta_path, data_path


def _assert_projected_bench_body(body: dict) -> None:
    assert set(body.keys()) == ALLOWED_BENCH_KEYS
    for forbidden in ("command", "input", "retry_in", "frequency_hz", "sample_rate",
                      "expected_value", "recording_identity"):
        assert forbidden not in body
    for choice in body["choices"]:
        assert set(choice.keys()) == {"id", "label"}


def _wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate()


def _make_bench_app(tmp_path: Path, *, spawn_fn=None, which_fn=None,
                    decoder_factory=None, probe=_absent, list_devices=None,
                    clock=None, create_clip: bool = True):
    rec_dir = tmp_path / "recordings"
    if create_clip:
        _write_bench_clip(rec_dir)
    else:
        rec_dir.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    def _default_spawn(argv, **kwargs):
        return Child(argv, code=0, said=BENCH_MATCH_LINE)

    def _replay_factory(**kwargs):
        return ReplayDecoder(
            spawn=spawn_fn or _default_spawn,
            which=which_fn or (lambda _: "rtl_433"),
            **kwargs,
        )

    kwargs = {
        "data_dir": data_dir,
        "recordings_dir": rec_dir,
        "replay_factory": _replay_factory,
        "probe": probe,
    }
    if decoder_factory is not None:
        kwargs["decoder_factory"] = decoder_factory
    if list_devices is not None:
        kwargs["list_devices"] = list_devices
    if clock is not None:
        kwargs["clock"] = clock
    return app_mod.create_app(**kwargs), rec_dir, data_dir


# --- Catalog & exact-type decoding ------------------------------------------------------------


def test_bench_catalog_validation_and_exact_type_matching():
    bench = challenges.bench_for(4)
    assert bench is not None
    assert bench.unit_id == 4
    assert bench.instrument == "ism"
    assert len(bench.choices) == 3
    assert challenges.BENCH_KIND.credit == "replay_answer"
    assert challenges.BENCH_KIND.identity_column == "attempt_id"
    assert challenges.BENCH_KIND.replay_binding_columns == ("recording", "digest")

    # Exact Python type check: int matches int; bool and str are rejected.
    assert challenges.matches_bench_decode(
        bench, {"model": bench.match_model, "readings": {bench.answer_field: bench.expected_value}}
    )
    assert not challenges.matches_bench_decode(
        bench,
        {"model": bench.match_model, "readings": {bench.answer_field: str(bench.expected_value)}},
    )
    bool_bench = challenges.BenchChallenge(
        unit_id=4,
        instrument="ism",
        recording="u4-ism-bench",
        prompt="Which bit?",
        match_model="Sensor",
        answer_field="flag",
        display_field="flag",
        expected_value=1,
        choices=(
            challenges.BenchChoice("c1", "1", 1),
            challenges.BenchChoice("c2", "2", 2),
            challenges.BenchChoice("c3", "3", 3),
        ),
        window_s=900,
    )
    assert challenges.matches_bench_decode(
        bool_bench, {"model": "Sensor", "readings": {"flag": 1}}
    )
    assert not challenges.matches_bench_decode(
        bool_bench, {"model": "Sensor", "readings": {"flag": True}}
    )


def test_u4_bench_accepts_shipped_annotation_row(tmp_path):
    model, annotation_id, id_label = _u4_shipped_annotation()
    line = json.dumps({"model": model, "id": annotation_id, "mod": "ASK"})
    app, _, _ = _make_bench_app(
        tmp_path, spawn_fn=lambda argv, **kwargs: Child(argv, code=0, said=line),
    )
    bench = challenges.bench_for(4)
    # Use the current key's valid slug so the request reaches grading even if the key is wrong.
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)

    with TestClient(app) as client:
        assert client.get("/unit/4/bench").status_code == 200
        start = client.post("/api/challenges/4/bench/start")
        assert start.status_code == 200
        attempt = start.json()["attempt"]
        token = {key: attempt[key] for key in ("attempt_id", "run_id", "started_at")}

        body = {}

        def owned_row_visible():
            nonlocal body
            response = client.get("/api/challenges/4/bench")
            assert response.status_code == 200
            body = response.json()
            return bool(body["decodes"])

        _wait_until(owned_row_visible)
        assert {key: body["attempt"][key] for key in token} == token
        row, = body["decodes"]
        assert row["model"] == model
        assert type(row["readings"]["id"]) is int
        assert row["readings"]["id"] == annotation_id

        answer = client.post("/api/challenges/4/bench/answer", json={"choice": right_id, **token})
        assert answer.status_code == 200, answer.json()["error"]
        assert body["can_answer"] is True
        assert {"id": right_id, "label": id_label} in body["choices"]
        assert answer.json()["state"] == "passed"
        assert answer.json()["practice_badge"] == "PRACTICE"


# --- F1a: Intervening M10 replay replacement & zero raw-key leak ------------------------------


def test_f1a_failed_bench_start_spares_intervening_ism_replay_and_leaks_zero_raw_keys(
    tmp_path, monkeypatch,
):
    """If an ISM replay replaces A while A fails to persist, A's cleanup spares B and leaks
    zero foreign rows or raw replay.snapshot() keys."""
    spawned: list[Child] = []
    a_parked = threading.Event()
    a_resume = threading.Event()

    def spawn_fn(argv, **kwargs):
        if len(spawned) == 0:
            ch = Child(argv, code=0, said=BENCH_MATCH_LINE)
        else:
            ch = Child(argv, said=OTHER_SENSOR_LINE)
        spawned.append(ch)
        return ch

    app, rec_dir, _ = _make_bench_app(tmp_path, spawn_fn=spawn_fn)
    _write_bench_clip(rec_dir, stem="operate-ism-clip")

    with TestClient(app) as client:
        assert client.get("/api/challenges/4/bench").status_code == 200
        orig_stage = app.state.progress.stage_attempt

        def parked_failing_stage(kind, *args, **kwargs):
            if kind == challenges.BENCH_KIND:
                a_parked.set()
                assert a_resume.wait(timeout=3.0)
                raise OSError("disk full during bench_start")
            return orig_stage(kind, *args, **kwargs)

        monkeypatch.setattr(app.state.progress, "stage_attempt", parked_failing_stage)

        result_a: dict = {}

        def run_a():
            result_a["resp"] = client.post("/api/challenges/4/bench/start")

        t_a = threading.Thread(target=run_a)
        t_a.start()
        assert a_parked.wait(timeout=3.0)
        # Wait for A's finite clip to finish cleanly so ISM replay B can launch.
        _wait_until(lambda: not app.state.replay.running)

        resp_b = client.post("/api/replay/ism/start", json={"recording": "operate-ism-clip"})
        assert resp_b.status_code == 200
        assert app.state.replay.running

        a_resume.set()
        t_a.join(timeout=3.0)
        assert not t_a.is_alive()

        resp_a = result_a["resp"]
        assert resp_a.status_code == 503
        body_a = resp_a.json()
        _assert_projected_bench_body(body_a)
        assert body_a["decodes"] == []
        assert app.state.replay.running, "A's failed Start cleanup killed intervening ISM replay B"
        assert spawned[1].sent == []
        app.state.replay.stop()


# --- F1b: Concurrent bench Starts & fixed 404 body + allowlist --------------------------------


def test_f1b_concurrent_bench_starts_older_start_cannot_overwrite_newer_attempt(
    tmp_path, monkeypatch,
):
    """Two bench Starts for Unit 4 with A parked before persistence: B saves, A gets 409
    without overwriting B or killing B's replay, and B's Answer passes with PRACTICE."""
    a_parked = threading.Event()
    a_resume = threading.Event()
    calls = {"count": 0}
    children: list[Child] = []

    def spawn_fn(argv, **kwargs):
        idx = len(children)
        if idx == 0:
            ch = Child(argv, code=0, said=BENCH_MATCH_LINE)
        else:
            ch = Child(argv, said=BENCH_MATCH_LINE)
        children.append(ch)
        return ch

    app, _, _ = _make_bench_app(tmp_path, spawn_fn=spawn_fn)
    with TestClient(app) as client:
        assert client.get("/api/challenges/4/bench").status_code == 200
        orig_start_replay = app_mod.start_replay

        def start_replay_with_park(state, rec):
            handle = orig_start_replay(state, rec)
            calls["count"] += 1
            if calls["count"] == 1:
                # Park Start A right after launch returns its OwnedRun, before persistence.
                a_parked.set()
                assert a_resume.wait(timeout=3.0)
            return handle

        monkeypatch.setattr(app_mod, "start_replay", start_replay_with_park)

        res_a: dict = {}

        def run_a():
            res_a["resp"] = client.post("/api/challenges/4/bench/start")

        t_a = threading.Thread(target=run_a)
        t_a.start()
        assert a_parked.wait(timeout=3.0)
        # Let A's finite replay finish so B can launch cleanly.
        _wait_until(lambda: not app.state.replay.running)

        resp_b = client.post("/api/challenges/4/bench/start")
        assert resp_b.status_code == 200
        body_b = resp_b.json()
        _assert_projected_bench_body(body_b)
        b_attempt = body_b["attempt"]
        assert b_attempt is not None

        a_resume.set()
        t_a.join(timeout=3.0)
        assert not t_a.is_alive()

        resp_a = res_a["resp"]
        assert resp_a.status_code == 409
        _assert_projected_bench_body(resp_a.json())

        # B's attempt is still intact in SQLite and B's replay is still alive.
        saved = app.state.progress.attempt(challenges.BENCH_KIND, 4)
        assert saved["attempt"]["attempt_id"] == b_attempt["attempt_id"]
        assert saved["attempt"]["replay_run_id"] == b_attempt["run_id"]
        assert app.state.replay.running

        # Wait for B's matching decode row, then answer B -> PRACTICE pass!
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)
        bench = challenges.bench_for(4)
        right = next(c.id for c in bench.choices if c.value == bench.expected_value)
        ans = client.post(
            "/api/challenges/4/bench/answer",
            json={
                "choice": right,
                "attempt_id": b_attempt["attempt_id"],
                "run_id": b_attempt["run_id"],
                "started_at": b_attempt["started_at"],
            },
        )
        assert ans.status_code == 200
        ans_body = ans.json()
        _assert_projected_bench_body(ans_body)
        assert ans_body["state"] == "passed"
        assert ans_body["practice_badge"] == "PRACTICE"
        app.state.replay.stop()


def test_f1b_unknown_unit_404_fixed_body_and_projection_allowlist(tmp_path):
    app, _, _ = _make_bench_app(tmp_path)
    with TestClient(app) as client:
        for unit in (1, 999):
            for method, path, payload in (
                ("get", f"/api/challenges/{unit}/bench", None),
                ("post", f"/api/challenges/{unit}/bench/start", None),
                ("post", f"/api/challenges/{unit}/bench/answer",
                 {"choice": "x", "attempt_id": "a", "run_id": "r", "started_at": 1.0}),
            ):
                resp = getattr(client, method)(path, json=payload) if payload else getattr(
                    client, method)(path)
                assert resp.status_code == 404
                body = resp.json()
                assert set(body.keys()) == {"detail"}
                assert isinstance(body["detail"], str) and body["detail"]

        # 200 on GET, 400 on bad answer payload, 409 on answer with no attempt
        get_resp = client.get("/api/challenges/4/bench")
        assert get_resp.status_code == 200
        _assert_projected_bench_body(get_resp.json())

        bad_resp = client.post("/api/challenges/4/bench/answer", json={"choice": "nope"})
        assert bad_resp.status_code == 400
        _assert_projected_bench_body(bad_resp.json())

        bench = challenges.bench_for(4)
        conflict_resp = client.post(
            "/api/challenges/4/bench/answer",
            json={
                "choice": bench.choices[0].id,
                "attempt_id": "missing",
                "run_id": "missing",
                "started_at": 100.0,
            },
        )
        assert conflict_resp.status_code == 409
        _assert_projected_bench_body(conflict_resp.json())


# --- F3a: Phase A1 validation refusal vs Phase A2 handover & post-spawn unconfirmed reap -----


def test_f3a_phase_a1_validation_refusal_keeps_live_ism_running_and_writes_nothing(tmp_path):
    """Phase A1 refusal (corrupt core:sha512 or missing rtl_433) leaves live ISM running,
    writes zero DB rows, zero events.jsonl entries, and zero replay_blocked."""
    live_children: list[Child] = []

    def live_spawn(argv, **kwargs):
        ch = Child(argv)
        live_children.append(ch)
        return ch

    devs = [RtlSdrDevice(0, "00000001")]
    live_decoder = Decoder(
        spawn=live_spawn,
        which=lambda _: "rtl_433",
        radio_present=lambda: True,
        list_devices=lambda: devs,
    )
    app, rec_dir, data_dir = _make_bench_app(
        tmp_path,
        decoder_factory=lambda: live_decoder,
        probe=lambda: RadioProbe(True, "lsusb", "ok"),
        list_devices=lambda: devs,
        create_clip=False,
    )
    # Write clip with corrupt core:sha512.
    _write_bench_clip(rec_dir, meta=_bench_meta(sha512="0" * 128))

    with TestClient(app) as client:
        # Start live ISM decoder.
        app.state.claim_sdr("decoder", start=live_decoder.start)
        assert live_decoder.running
        assert len(live_children) == 1
        events_before = read_events(data_dir / "events.jsonl")

        resp = client.post("/api/challenges/4/bench/start")
        assert resp.status_code == 409
        _assert_projected_bench_body(resp.json())
        assert live_decoder.running, "Phase A1 clip refusal stood down live ISM decoder"
        assert live_children[0].sent == []
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"] is None
        assert read_events(data_dir / "events.jsonl") == events_before

        # Now fix clip but make rtl_433 missing -> 503 Phase A1 refusal, live decoder still up.
        _write_bench_clip(rec_dir)
        app.state.replay._which = lambda _: None
        resp_503 = client.post("/api/challenges/4/bench/start")
        assert resp_503.status_code == 503
        _assert_projected_bench_body(resp_503.json())
        assert live_decoder.running, "Phase A1 missing-tool refusal stood down live ISM decoder"
        assert live_children[0].sent == []
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"] is None
        assert read_events(data_dir / "events.jsonl") == events_before

        live_decoder.stop()


def test_f3a_phase_a2_failed_restart_handover_preserves_prior_attempt(tmp_path, monkeypatch):
    """Late TOCTOU clip change stays typed 409 and spawn handover failure stays typed 503;
    both keep zero new child, prior attempt row intact, and zero bench_start/replay_blocked."""
    spawn_calls = {"count": 0}
    mode = {"next": "ok"}
    rec_dir_box: dict[str, Path] = {}

    def spawn_fn(argv, **kwargs):
        spawn_calls["count"] += 1
        if mode["next"] == "oserror":
            raise OSError("rtl_433 exec failed")
        return Child(argv, code=0, said=BENCH_MATCH_LINE)

    app, rec_dir, data_dir = _make_bench_app(tmp_path, spawn_fn=spawn_fn)
    rec_dir_box["dir"] = rec_dir

    with TestClient(app) as client:
        first = client.post("/api/challenges/4/bench/start")
        assert first.status_code == 200
        prior_attempt = first.json()["attempt"]
        _wait_until(lambda: not app.state.replay.running)
        events_after_first = read_events(data_dir / "events.jsonl")
        spawns_after_first = spawn_calls["count"]

        # Case 1: Late TOCTOU clip mutation after preflight -> typed 409.
        orig_preflight = app.state.replay.preflight_replay

        def mutate_after_preflight(rec, **kw):
            orig_preflight(rec, **kw)
            # Mutate the data file right after preflight passes!
            (rec_dir / "u4-ism-bench.sigmf-data").write_bytes(b"\x01\x02\x03\x04")

        monkeypatch.setattr(app.state.replay, "preflight_replay", mutate_after_preflight)
        toctou_resp = client.post("/api/challenges/4/bench/start")
        assert toctou_resp.status_code == 409, (
            f"late clip change must stay 409, got {toctou_resp.status_code}: {toctou_resp.json()}"
        )
        _assert_projected_bench_body(toctou_resp.json())
        assert spawn_calls["count"] == spawns_after_first
        saved_after_toctou = app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]
        assert saved_after_toctou["attempt_id"] == prior_attempt["attempt_id"]
        new_events = read_events(data_dir / "events.jsonl")[len(events_after_first):]
        assert not any(ev["kind"] in ("bench_start", "replay_blocked") for ev in new_events)

        # Case 2: Restore valid clip and fail spawn inside handover -> typed 503.
        monkeypatch.setattr(app.state.replay, "preflight_replay", orig_preflight)
        _write_bench_clip(rec_dir)
        mode["next"] = "oserror"
        handover_resp = client.post("/api/challenges/4/bench/start")
        assert handover_resp.status_code == 503
        _assert_projected_bench_body(handover_resp.json())
        saved_after_err = app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]
        assert saved_after_err["attempt_id"] == prior_attempt["attempt_id"]
        new_events_2 = read_events(data_dir / "events.jsonl")[len(events_after_first):]
        assert not any(ev["kind"] in ("bench_start", "replay_blocked") for ev in new_events_2)

        # Case 3: Restart while prior live own run fails to confirm stop -> typed 503, zero child.
        monkeypatch.setattr("sigint101.receiver_lifecycle.REAP_RETRY_MIN_S", 30)
        monkeypatch.setattr("sigint101.receiver_lifecycle.PHYSICAL_WAIT_S", 0.4)
        stubborn = Child(BENCH_ARGV, unkillable=True)
        mode["next"] = "ok"
        monkeypatch.setattr(app.state.replay, "_spawn", lambda argv, **kw: stubborn)
        live_first = client.post("/api/challenges/4/bench/start")
        assert live_first.status_code == 200
        live_prior_id = live_first.json()["attempt"]["attempt_id"]
        assert app.state.replay.running

        extra_spawns: list[int] = []
        monkeypatch.setattr(
            app.state.replay,
            "_spawn",
            lambda argv, **kw: (extra_spawns.append(1), Child(argv, code=0))[1],
        )
        events_before_c3 = read_events(data_dir / "events.jsonl")
        unconfirmed_resp = client.post("/api/challenges/4/bench/start")
        assert unconfirmed_resp.status_code == 503
        unconfirmed_body = unconfirmed_resp.json()
        _assert_projected_bench_body(unconfirmed_body)
        assert unconfirmed_body["error"] == "The bench replay could not start."
        for field in ("error", "evidence", "save_warning"):
            assert "survived kill" not in (unconfirmed_body[field] or "")
        assert "survived kill" in (app.state.replay.release_failure(pending=True) or "")
        assert "survived kill" in (
            app.state.attempt_start_errors.get((challenges.BENCH_KIND.kind, 4)) or ""
        )
        assert extra_spawns == []
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]["attempt_id"] == (
            live_prior_id
        )
        new_events_3 = read_events(data_dir / "events.jsonl")[len(events_before_c3):]
        assert not any(ev["kind"] in ("bench_start", "replay_blocked") for ev in new_events_3)
        stubborn.unkillable = False
        stubborn.code = -9
        app.state.replay.stop()


@pytest.fixture
def running_bench(tmp_path):
    children = []

    def spawn(argv, **_kwargs):
        child = Child(argv, said=BENCH_MATCH_LINE)
        children.append(child)
        return child

    app, _, data_dir = _make_bench_app(tmp_path, spawn_fn=spawn)
    events_path = data_dir / "events.jsonl"
    with TestClient(app) as client:
        first = client.post("/api/challenges/4/bench/start")
        assert first.status_code == 200
        assert len(children) == 1 and children[0].poll() is None
        _wait_until(lambda: any(e["kind"] == "replay_start" for e in read_events(events_path)))
        yield client, children, events_path


@pytest.mark.parametrize("refusal", ["busy", "closing"])
def test_bench_restart_arbiter_preflight_refusal_keeps_prior_run(
    running_bench, monkeypatch, refusal,
):
    client, children, events_path = running_bench
    state = client.app.state
    arbiter = state.radio_arbiter
    prior = state.progress.attempt(challenges.BENCH_KIND, 4)
    events_before = read_events(events_path)
    reservations = []
    reserve = arbiter.reserve
    releases = []

    def observed_reserve(target, *args):
        reservations.append(target)
        return reserve(target, *args)

    monkeypatch.setattr(app_mod, "CLAIM_QUEUE_WAIT_S", 0)
    with ExitStack() as holder:
        if refusal == "busy":
            holder.enter_context(reserve("rds", AssertionError, float("inf")))
        else:
            arbiter.close()
        monkeypatch.setattr(arbiter, "reserve", observed_reserve)
        monkeypatch.setattr(state.decoder, "release", lambda: releases.append("release"))
        refused = client.post("/api/challenges/4/bench/start")

    assert refused.status_code == 409, (refused.json(), children[0].sent)
    body = refused.json()
    _assert_projected_bench_body(body)
    assert body["error"] == "The bench replay is unavailable right now."
    assert body["state"] == "replaying"
    assert body["attempt"]["run_id"] == prior["attempt"]["replay_run_id"]
    assert state.progress.attempt(challenges.BENCH_KIND, 4) == prior
    assert len(children) == 1 and children[0].poll() is None and children[0].sent == []
    assert reservations == releases == []
    assert read_events(events_path) == events_before


def test_bench_restart_waits_read_only_then_reserves_at_launch(running_bench, monkeypatch):
    client, children, events_path = running_bench
    state = client.app.state
    arbiter = state.radio_arbiter
    prior = state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]
    steps = []
    reserve = arbiter.reserve
    stop_run_id = state.replay.stop_run_id
    monkeypatch.setattr(app_mod, "CLAIM_QUEUE_WAIT_S", 10)

    def observed_reserve(target, *args):
        steps.append(("reserve", target))
        return reserve(target, *args)

    def observed_stop(run_id):
        busy = arbiter.busy
        steps.append(("stop", run_id, busy))
        # A separate claim can still take and release the radio before replay launch.
        if not busy:
            with reserve("decoder", AssertionError, 0):
                assert children[0].poll() is None
        return stop_run_id(run_id)

    with ExitStack() as holder:
        holder.enter_context(reserve("rds", AssertionError, float("inf")))

        def free_on_wait(_timeout):
            steps.append(("holder frees", children[0].poll()))
            holder.close()
            return True

        monkeypatch.setattr(arbiter._lock, "wait", free_on_wait)
        monkeypatch.setattr(arbiter, "reserve", observed_reserve)
        monkeypatch.setattr(state.replay, "stop_run_id", observed_stop)
        restarted = client.post("/api/challenges/4/bench/start")

    assert steps == [
        ("holder frees", None), ("stop", prior["replay_run_id"], False), ("reserve", "replay"),
    ]
    assert restarted.status_code == 200
    assert len(children) == 2 and children[0].sent == ["TERM"] and children[1].poll() is None
    assert restarted.json()["attempt"]["attempt_id"] != prior["attempt_id"]
    assert restarted.json()["attempt"]["run_id"] != prior["replay_run_id"]
    assert [e["kind"] for e in read_events(events_path)].count("bench_start") == 2


def test_bench_restart_arbiter_refusal_after_preflight_keeps_launch_outcome(
    running_bench, monkeypatch,
):
    client, children, events_path = running_bench
    state = client.app.state
    arbiter = state.radio_arbiter
    prior = state.progress.attempt(challenges.BENCH_KIND, 4)
    before = read_events(events_path)
    steps = []
    wait_available = getattr(arbiter, "wait_available", None)
    stop_run_id = state.replay.stop_run_id
    reserve = arbiter.reserve

    def observed_preflight(*args):
        wait_available(*args)
        steps.append("preflight passed")

    def close_after_preflight(run_id):
        steps.append("stop prior run")
        arbiter.close()
        return stop_run_id(run_id)

    def observed_reserve(target, *args):
        steps.append(f"reserve {target}")
        return reserve(target, *args)

    monkeypatch.setattr(arbiter, "wait_available", observed_preflight, raising=False)
    monkeypatch.setattr(state.replay, "stop_run_id", close_after_preflight)
    monkeypatch.setattr(arbiter, "reserve", observed_reserve)
    refused = client.post("/api/challenges/4/bench/start")

    assert refused.status_code == 503
    assert refused.json()["error"] == "The bench replay could not start."
    assert len(children) == 1 and children[0].sent == ["TERM"] and children[0].poll() is not None
    assert state.progress.attempt(challenges.BENCH_KIND, 4) == prior
    assert [e["kind"] for e in read_events(events_path)[len(before):]] == ["replay_end"]
    assert steps == ["preflight passed", "stop prior run", "reserve replay"]


def test_f3a_cancellation_after_spawn_with_unconfirmed_reap_writes_nothing(tmp_path, monkeypatch):
    """Concurrent public Stop cancels launch_start during spawn with an unkillable child:
    bench Start returns 503 surfacing the failure and writes zero bench_attempts or bench_start."""
    in_spawn = threading.Event()
    release_spawn = threading.Event()
    child_box: list[Child] = []

    def spawn_fn(argv, **kwargs):
        in_spawn.set()
        assert release_spawn.wait(timeout=3.0)
        ch = Child(argv, unkillable=True)
        child_box.append(ch)
        return ch

    monkeypatch.setattr("sigint101.receiver_lifecycle.REAP_RETRY_MIN_S", 30)
    monkeypatch.setattr("sigint101.receiver_lifecycle.PHYSICAL_WAIT_S", 0.4)
    app, _, data_dir = _make_bench_app(tmp_path, spawn_fn=spawn_fn)

    with TestClient(app) as client:
        assert client.get("/api/challenges/4/bench").status_code == 200
        start_res: dict = {}

        def do_start():
            start_res["resp"] = client.post("/api/challenges/4/bench/start")

        t_start = threading.Thread(target=do_start)
        t_start.start()
        assert in_spawn.wait(timeout=3.0)

        # Cancel the in-flight launch via public replay stop while spawn is running.
        stop_res: dict = {}

        def do_stop():
            stop_res["resp"] = client.post("/api/replay/ism/stop")

        t_stop = threading.Thread(target=do_stop)
        t_stop.start()
        _wait_until(lambda: app.state.replay._intent is not None
                    and app.state.replay._intent.cancelled)
        release_spawn.set()

        t_start.join(timeout=5.0)
        t_stop.join(timeout=5.0)
        assert not t_start.is_alive() and not t_stop.is_alive()

        resp = start_res["resp"]
        assert resp.status_code == 503
        body = resp.json()
        _assert_projected_bench_body(body)
        assert body["error"] == "The bench replay could not start."
        for field in ("error", "evidence", "save_warning"):
            assert "survived kill" not in (body[field] or "")
        assert "survived kill" in (app.state.replay.release_failure(pending=True) or "")
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"] is None
        ev_kinds = [ev["kind"] for ev in read_events(data_dir / "events.jsonl")]
        assert "bench_start" not in ev_kinds

        # Clean up stubborn fake child before TestClient shutdown.
        if child_box:
            child_box[0].unkillable = False
            child_box[0].code = -9
            app.state.replay.stop()


# --- F3b: Rollback failure surfacing & quarantine ---------------------------------------------


def test_f3b_rollback_failure_surfaces_both_errors_and_quarantines_subsequent_start(
    tmp_path, monkeypatch,
):
    """Injected events.jsonl OSError + failing SQLite rollback raises RollbackQuarantineError
    preserving both errors, stops spawned replay, returns 503 unreadable, and blocks later Start."""
    children: list[Child] = []

    def spawn_fn(argv, **kwargs):
        ch = Child(argv, said=BENCH_MATCH_LINE)
        children.append(ch)
        return ch

    app, _, data_dir = _make_bench_app(tmp_path, spawn_fn=spawn_fn)
    with TestClient(app) as client:
        # First Start succeeds cleanly so there is a valid prior attempt row.
        first = client.post("/api/challenges/4/bench/start")
        assert first.status_code == 200
        prior_id = first.json()["attempt"]["attempt_id"]
        children[0].code = 0
        _wait_until(lambda: not app.state.replay.running)

        # Now inject OSError on bench_start log AND a broken rollback on Progress's connection.
        real_log = app_mod.log_event

        def fail_bench_start(path, kind, payload, **kw):
            if kind == "bench_start":
                raise OSError("injected events write failure")
            return real_log(path, kind, payload, **kw)

        monkeypatch.setattr(app_mod, "log_event", fail_bench_start)

        real_conn = app.state.progress._conn

        class BrokenRollbackConn:
            def __getattr__(self, name):
                return getattr(real_conn, name)

            def __enter__(self):
                return real_conn.__enter__()

            def __exit__(self, *exc_info):
                return real_conn.__exit__(*exc_info)

            def rollback(self):
                raise sqlite3.OperationalError("injected rollback failure")

        monkeypatch.setattr(app.state.progress, "_conn", BrokenRollbackConn())

        second = client.post("/api/challenges/4/bench/start")
        assert second.status_code == 503
        body2 = second.json()
        _assert_projected_bench_body(body2)
        assert body2["state"] == "unreadable"
        assert body2["error"] == "The progress store is unreadable."
        assert "injected rollback failure" not in (body2["error"] or "")
        assert "injected events write failure" not in (body2["error"] or "")
        assert app.state.progress.quarantined_reason is not None
        assert "injected rollback failure" in app.state.progress.quarantined_reason
        assert "injected events write failure" in app.state.progress.quarantined_reason
        assert not app.state.replay.running, "spawned replay was not stopped on quarantine"

        # Restore log_event; a subsequent Start MUST still be refused 503 and never commit.
        monkeypatch.setattr(app_mod, "log_event", real_log)
        third = client.post("/api/challenges/4/bench/start")
        assert third.status_code == 503
        body3 = third.json()
        _assert_projected_bench_body(body3)
        assert body3["state"] == "unreadable"

        get_after = client.get("/api/challenges/4/bench")
        assert get_after.status_code == 503
        assert get_after.json()["state"] == "unreadable"

        # Quarantine already closed the underlying connection; reopening confirms prior row intact.
        reopened = Progress(data_dir / "progress.db")
        try:
            saved = reopened.attempt(challenges.BENCH_KIND, 4)
            assert saved["attempt"]["attempt_id"] == prior_id
        finally:
            reopened.close()


# --- F4: Same-run wrong/right race, 503 storage failure, saved-pass warning, isolation -------


def test_f4_same_run_wrong_and_right_interleaving_both_orderings(tmp_path, monkeypatch):
    """(A) Wrong tap commits right before right tap -> pass records tries==2 in SQLite and event;
    (B) Right tap commits pass before wrong tap -> wrong tap returns 409, tries stays 1."""
    app, _, data_dir = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)
    wrong_id = next(c.id for c in bench.choices if c.value != bench.expected_value)

    with TestClient(app) as client:
        # Ordering A: right tap parks right before record_attempt_pass while wrong tap commits.
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att1 = r1.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        right_parked = threading.Event()
        right_go = threading.Event()
        orig_rec_pass = app.state.progress.record_attempt_pass

        def parked_pass(*args, **kwargs):
            right_parked.set()
            assert right_go.wait(timeout=3.0)
            return orig_rec_pass(*args, **kwargs)

        monkeypatch.setattr(app.state.progress, "record_attempt_pass", parked_pass)
        right_res: dict = {}

        def do_right():
            right_res["resp"] = client.post(
                "/api/challenges/4/bench/answer",
                json={
                    "choice": right_id,
                    "attempt_id": att1["attempt_id"],
                    "run_id": att1["run_id"],
                    "started_at": att1["started_at"],
                },
            )

        t_r = threading.Thread(target=do_right)
        t_r.start()
        assert right_parked.wait(timeout=3.0)

        wrong_resp = client.post(
            "/api/challenges/4/bench/answer",
            json={
                "choice": wrong_id,
                "attempt_id": att1["attempt_id"],
                "run_id": att1["run_id"],
                "started_at": att1["started_at"],
            },
        )
        assert wrong_resp.status_code == 200
        assert wrong_resp.json()["attempt"]["tries"] == 1

        right_go.set()
        t_r.join(timeout=3.0)
        assert not t_r.is_alive()
        assert right_res["resp"].status_code == 200
        body_r = right_res["resp"].json()
        assert body_r["state"] == "passed"
        assert body_r["latest_pass"]["tries"] == 2
        assert body_r["attempt"]["tries"] == 2
        pass_events = [ev for ev in read_events(data_dir / "events.jsonl")
                       if ev["kind"] == "bench_pass"]
        assert pass_events[-1]["payload"]["tries"] == 2
        assert pass_events[-1]["payload"]["replay"] is True
        assert pass_events[-1]["payload"]["source"] == "replay"

        # Ordering B: wrong tap parks right before increment_attempt_tries while right tap passes.
        monkeypatch.setattr(app.state.progress, "record_attempt_pass", orig_rec_pass)
        r2 = client.post("/api/challenges/4/bench/start")
        assert r2.status_code == 200
        att2 = r2.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        wrong_parked = threading.Event()
        wrong_go = threading.Event()
        orig_inc = app.state.progress.increment_attempt_tries

        def parked_inc(*args, **kwargs):
            wrong_parked.set()
            assert wrong_go.wait(timeout=3.0)
            return orig_inc(*args, **kwargs)

        monkeypatch.setattr(app.state.progress, "increment_attempt_tries", parked_inc)
        wrong_res: dict = {}

        def do_wrong():
            wrong_res["resp"] = client.post(
                "/api/challenges/4/bench/answer",
                json={
                    "choice": wrong_id,
                    "attempt_id": att2["attempt_id"],
                    "run_id": att2["run_id"],
                    "started_at": att2["started_at"],
                },
            )

        t_w = threading.Thread(target=do_wrong)
        t_w.start()
        assert wrong_parked.wait(timeout=3.0)

        right_resp2 = client.post(
            "/api/challenges/4/bench/answer",
            json={
                "choice": right_id,
                "attempt_id": att2["attempt_id"],
                "run_id": att2["run_id"],
                "started_at": att2["started_at"],
            },
        )
        assert right_resp2.status_code == 200
        assert right_resp2.json()["latest_pass"]["tries"] == 1

        wrong_go.set()
        t_w.join(timeout=3.0)
        assert not t_w.is_alive()
        assert wrong_res["resp"].status_code == 409
        saved2 = app.state.progress.attempt(challenges.BENCH_KIND, 4)
        assert saved2["attempt"]["tries"] == 1
        assert saved2["attempt_pass"]["tries"] == 1


def test_f4_answer_storage_failure_returns_503_never_409_and_log_failure_keeps_saved_pass_warning(
    tmp_path, monkeypatch,
):
    app, _, _ = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)
    wrong_id = next(c.id for c in bench.choices if c.value != bench.expected_value)

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att = r1.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)
        payload_right = {
            "choice": right_id,
            "attempt_id": att["attempt_id"],
            "run_id": att["run_id"],
            "started_at": att["started_at"],
        }
        payload_wrong = {**payload_right, "choice": wrong_id}

        # 1. Storage failure on wrong tap -> 503, never 409.
        orig_inc = app.state.progress.increment_attempt_tries
        monkeypatch.setattr(
            app.state.progress,
            "increment_attempt_tries",
            lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("db locked")),
        )
        w_err = client.post("/api/challenges/4/bench/answer", json=payload_wrong)
        assert w_err.status_code == 503
        w_body = w_err.json()
        _assert_projected_bench_body(w_body)
        assert w_body["error"] == "The bench answer could not be saved."
        for field in ("error", "evidence", "save_warning"):
            assert "db locked" not in (w_body[field] or "")
        assert "db locked" in (app.state.attempt_errors.get(challenges.BENCH_KIND.kind) or "")
        monkeypatch.setattr(app.state.progress, "increment_attempt_tries", orig_inc)

        # 2. Storage failure on right tap -> 503, never 409.
        orig_pass = app.state.progress.record_attempt_pass
        monkeypatch.setattr(
            app.state.progress,
            "record_attempt_pass",
            lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error")),
        )
        r_err = client.post("/api/challenges/4/bench/answer", json=payload_right)
        assert r_err.status_code == 503
        r_body = r_err.json()
        _assert_projected_bench_body(r_body)
        assert r_body["error"] == "The bench answer could not be saved."
        for field in ("error", "evidence", "save_warning"):
            assert "disk I/O error" not in (r_body[field] or "")
        assert "disk I/O error" in (
            app.state.attempt_errors.get(challenges.BENCH_KIND.kind) or ""
        )
        monkeypatch.setattr(app.state.progress, "record_attempt_pass", orig_pass)

        # 3. Successful SQLite insert + events.jsonl OSError -> 200 PRACTICE + save_warning.
        real_log = app_mod.log_event

        def fail_bench_pass(path, kind, payload, **kw):
            if kind == "bench_pass":
                raise OSError("log disk full")
            return real_log(path, kind, payload, **kw)

        monkeypatch.setattr(app_mod, "log_event", fail_bench_pass)
        saved_resp = client.post("/api/challenges/4/bench/answer", json=payload_right)
        assert saved_resp.status_code == 200
        body = saved_resp.json()
        _assert_projected_bench_body(body)
        assert body["state"] == "passed"
        assert body["practice_badge"] == "PRACTICE"
        assert body["save_warning"] == "Practice saved, but the event log could not be written."
        for field in ("error", "evidence", "save_warning"):
            assert "log disk full" not in (body[field] or "")
        assert "log disk full" in (
            app.state.attempt_errors.get(challenges.BENCH_KIND.kind) or ""
        )
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["passes"] == 1


@pytest.mark.parametrize("choice_kind", ["wrong", "right"])
def test_r2_f1_store_closed_before_answer_write_returns_503_never_409(
    tmp_path, monkeypatch, choice_kind,
):
    """F1: if Progress closes after Answer reads attempt/evidence and before the write takes
    Progress._lock, both wrong and right answers return projected 503 with zero writes."""
    app, _, data_dir = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)
    wrong_id = next(c.id for c in bench.choices if c.value != bench.expected_value)
    chosen_id = right_id if choice_kind == "right" else wrong_id

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att = r1.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        after_evidence = threading.Event()
        resume_write = threading.Event()
        orig_snap = app.state.replay.snapshot
        park_next = {"armed": True}

        def snap_then_park(*args, **kwargs):
            res = orig_snap(*args, **kwargs)
            if park_next["armed"]:
                park_next["armed"] = False
                after_evidence.set()
                assert resume_write.wait(timeout=3.0)
            return res

        monkeypatch.setattr(app.state.replay, "snapshot", snap_then_park)

        ans_box: dict = {}

        def do_answer():
            ans_box["resp"] = client.post(
                "/api/challenges/4/bench/answer",
                json={
                    "choice": chosen_id,
                    "attempt_id": att["attempt_id"],
                    "run_id": att["run_id"],
                    "started_at": att["started_at"],
                },
            )

        t_ans = threading.Thread(target=do_answer)
        t_ans.start()
        assert after_evidence.wait(timeout=3.0)
        # Close Progress before the Answer write branch acquires Progress._lock.
        app.state.progress.close()
        resume_write.set()
        t_ans.join(timeout=3.0)
        assert not t_ans.is_alive()

        resp = ans_box["resp"]
        assert resp.status_code == 503, (
            f"closed store before {choice_kind} write returned {resp.status_code}: {resp.json()}"
        )
        body = resp.json()
        _assert_projected_bench_body(body)
        assert body["state"] == "unreadable"

    reopened = Progress(data_dir / "progress.db")
    try:
        saved = reopened.attempt(challenges.BENCH_KIND, 4)
        assert saved["attempt"]["tries"] == 0
        assert saved["passes"] == 0
    finally:
        reopened.close()


def test_r2_f2_oversized_started_at_integer_returns_projected_400_with_zero_writes(tmp_path):
    """F2: a 351-digit integer started_at overflows float conversion and must return the
    allowlisted 400 response with zero writes (never an unhandled OverflowError 500)."""
    app, _, _ = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att = r1.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        resp = client.post(
            "/api/challenges/4/bench/answer",
            json={
                "choice": right_id,
                "attempt_id": att["attempt_id"],
                "run_id": att["run_id"],
                "started_at": 10**350,
            },
        )
        assert resp.status_code == 400
        body = resp.json()
        _assert_projected_bench_body(body)
        assert body["error"]
        saved = app.state.progress.attempt(challenges.BENCH_KIND, 4)
        assert saved["attempt"]["tries"] == 0
        assert saved["passes"] == 0


def test_f4_stale_tap_historical_passes_and_live_stamp_isolation(tmp_path, monkeypatch):
    now = [round(time.time(), 3)]
    app, _, data_dir = _make_bench_app(tmp_path, clock=lambda: now[0])
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att1 = r1.json()["attempt"]
        assert att1["window_s"] == 900
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        # Stale taps (wrong attempt_id, run_id, started_at) all return 409.
        for bad in (
            {"attempt_id": "wrong", "run_id": att1["run_id"], "started_at": att1["started_at"]},
            {"attempt_id": att1["attempt_id"], "run_id": "wrong", "started_at": att1["started_at"]},
            {"attempt_id": att1["attempt_id"], "run_id": att1["run_id"], "started_at": 1.0},
        ):
            resp = client.post("/api/challenges/4/bench/answer", json={"choice": right_id, **bad})
            assert resp.status_code == 409

        # Pass #1 at window_s=900 (tests composite PK (unit_id, attempt_id) even if clock stalls).
        p1 = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att1["attempt_id"],
                  "run_id": att1["run_id"], "started_at": att1["started_at"]},
        )
        assert p1.status_code == 200
        assert p1.json()["pass_count"] == 1

        # Change Unit 4's catalog window to 600s for Pass #2 at the SAME clock value:
        # both historical rows must preserve their own original window_s (900 and 600).
        monkeypatch.setitem(challenges._BENCH_BY_UNIT, 4, replace(bench, window_s=600))
        r2 = client.post("/api/challenges/4/bench/start")
        assert r2.status_code == 200
        att2 = r2.json()["attempt"]
        assert att2["attempt_id"] != att1["attempt_id"]
        assert att2["window_s"] == 600
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)
        p2 = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att2["attempt_id"],
                  "run_id": att2["run_id"], "started_at": att2["started_at"]},
        )
        assert p2.status_code == 200
        assert p2.json()["pass_count"] == 2
        assert p2.json()["latest_pass"]["window_s"] == 600

        with app.state.progress._lock:
            pass_windows = {
                row["attempt_id"]: row["window_s"]
                for row in app.state.progress._conn.execute(
                    "SELECT attempt_id, window_s FROM bench_challenge_passes WHERE unit_id=4"
                ).fetchall()
            }
        assert pass_windows == {att1["attempt_id"]: 900, att2["attempt_id"]: 600}

        # Live stamps & Tier B challenges remain strictly zero after bench passes!
        assert app.state.progress.stamps() == []
        assert app.state.progress.challenge(4)["passes"] == 0

        # Reverse isolation control: open BOTH a live Tier B Unit 4 attempt AND a fresh Tier A
        # bench attempt, then feed a real-shaped live ISM reception via decoder.on_reception ->
        # live reception mints a live stamp & credits ONLY Tier B, never bench!
        r3 = client.post("/api/challenges/4/bench/start")
        assert r3.status_code == 200
        live_start = client.post("/api/challenges/4/start")
        assert live_start.status_code == 200
        app.state.decoder.on_reception(
            {
                "model": "Acurite-Tower",
                "mod": "ASK",
                "readings": {"id": bench.expected_value, "channel": "A", "temperature_C": 16.0},
            },
            command="rtl_433 -f 433920000 -F json -d 0",
            freq_hz=433_920_000,
            radio={"kind": "rtl-sdr", "index": 0, "serial": None},
        )
        assert len(app.state.progress.stamps()) == 1
        assert app.state.progress.stamps()[0]["instrument"] == "ism"
        assert app.state.progress.challenge(4)["passes"] == 1
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["passes"] == 2
        assert app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt_passes"] == []

    # Re-open app (triggers _backfill_stamps over events.jsonl containing bench_start/bench_pass):
    # bench passes stay at 2 and never inflate live stamps or Tier B passes beyond the 1 live rx.
    app2, _, _ = _make_bench_app(tmp_path)
    with TestClient(app2):
        assert len(app2.state.progress.stamps()) == 1
        assert app2.state.progress.challenge(4)["passes"] == 1
        assert app2.state.progress.attempt(challenges.BENCH_KIND, 4)["passes"] == 2


# --- F5: Full pair staleness on GET & Answer, one passive snapshot, zero digest calls ---------


@pytest.mark.parametrize("swap_kind", ["meta", "data"])
def test_f5_metadata_only_replacement_and_replace_after_get_stale_on_answer(tmp_path, swap_kind):
    """Replacing either .sigmf-meta (metadata-only) or .sigmf-data after GET and answering
    before the next poll returns 409 stale with zero writes; GET also hides rows."""
    app, rec_dir, _ = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)
    wrong_id = next(c.id for c in bench.choices if c.value != bench.expected_value)

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att = r1.json()["attempt"]
        _wait_until(lambda: client.get("/api/challenges/4/bench").json()["can_answer"] is True)

        if swap_kind == "meta":
            # Replace ONLY .sigmf-meta (valid changed in-band freq; .sigmf-data untouched!).
            meta_path = rec_dir / "u4-ism-bench.sigmf-meta"
            tmp_meta = rec_dir / "u4-ism-bench.sigmf-meta.tmp"
            tmp_meta.write_text(json.dumps(_bench_meta(freq=433930000)), encoding="utf-8")
            tmp_meta.replace(meta_path)
        else:
            # Replace ONLY .sigmf-data (new bytes/inode; .sigmf-meta untouched!).
            data_path = rec_dir / "u4-ism-bench.sigmf-data"
            tmp_data = rec_dir / "u4-ism-bench.sigmf-data.tmp"
            tmp_data.write_bytes(bytes((120, 121, 122, 123, 124, 125, 126, 127)))
            tmp_data.replace(data_path)

        # Answer IMMEDIATELY without polling GET first -> 409 stale, zero tries, zero pass!
        ans_right = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att["attempt_id"],
                  "run_id": att["run_id"], "started_at": att["started_at"]},
        )
        assert ans_right.status_code == 409
        ans_wrong = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": wrong_id, "attempt_id": att["attempt_id"],
                  "run_id": att["run_id"], "started_at": att["started_at"]},
        )
        assert ans_wrong.status_code == 409
        saved = app.state.progress.attempt(challenges.BENCH_KIND, 4)
        assert saved["attempt"]["tries"] == 0
        assert saved["passes"] == 0

        # GET also reports clip_stale=True, hides rows, and disables can_answer.
        get_stale = client.get("/api/challenges/4/bench")
        assert get_stale.status_code == 200
        gbody = get_stale.json()
        _assert_projected_bench_body(gbody)
        assert gbody["clip_stale"] is True
        assert gbody["decodes"] == []
        assert gbody["can_answer"] is False


def test_f5_get_uses_one_passive_snapshot_and_zero_digest_calls_on_get_and_answer(
    tmp_path, monkeypatch,
):
    app, _, _ = _make_bench_app(tmp_path)
    bench = challenges.bench_for(4)
    right_id = next(c.id for c in bench.choices if c.value == bench.expected_value)

    with TestClient(app) as client:
        r1 = client.post("/api/challenges/4/bench/start")
        assert r1.status_code == 200
        att = r1.json()["attempt"]
        _wait_until(lambda: not app.state.replay.running)

        snap_calls: list[dict] = []
        orig_snap = app.state.replay.snapshot

        def spy_snap(*args, **kwargs):
            snap_calls.append(dict(kwargs))
            return orig_snap(*args, **kwargs)

        digest_calls: list[str] = []
        orig_digest = replay.digest_of

        def spy_digest(rec):
            digest_calls.append(rec.stem)
            return orig_digest(rec)

        monkeypatch.setattr(app.state.replay, "snapshot", spy_snap)
        monkeypatch.setattr(replay, "digest_of", spy_digest)
        monkeypatch.setattr(app_mod, "digest_of", spy_digest, raising=False)

        g = client.get("/api/challenges/4/bench")
        assert g.status_code == 200
        assert len(snap_calls) == 1
        assert snap_calls[0].get("consume_error") is False
        assert digest_calls == []

        a = client.post(
            "/api/challenges/4/bench/answer",
            json={"choice": right_id, "attempt_id": att["attempt_id"],
                  "run_id": att["run_id"], "started_at": att["started_at"]},
        )
        assert a.status_code == 200
        assert digest_calls == []


# --- F7: Trial app 404 (zero writes, zero replay factory) & public missing replay 503 --------


def test_f7_trial_app_404_with_zero_writes_and_public_missing_replay_503(tmp_path):
    gen = tmp_path / "gen"
    gen.mkdir()
    migrate_store_copy(
        tmp_path / "missing_p.db", gen / "progress.db",
        store="progress", allow_missing_source=True, scratch_dir=tmp_path / "sc_p",
    )
    migrate_store_copy(
        tmp_path / "missing_e.db", gen / "exam.db",
        store="exam", allow_missing_source=True, scratch_dir=tmp_path / "sc_e",
    )
    before_bytes = (gen / "progress.db").read_bytes()
    trial_app = create_trial_app(data_dir=gen, require_release_manifest=False)
    with TestClient(trial_app) as client:
        assert not hasattr(trial_app.state, "replay")
        for method, path, payload in (
            ("get", "/api/challenges/4/bench", None),
            ("post", "/api/challenges/4/bench/start", None),
            ("post", "/api/challenges/4/bench/answer",
             {"choice": "id-12345", "attempt_id": "a", "run_id": "r", "started_at": 1.0}),
        ):
            resp = getattr(client, method)(path, json=payload) if payload else getattr(
                client, method)(path)
            assert resp.status_code == 404
    assert (gen / "progress.db").read_bytes() == before_bytes
    assert not (gen / "events.jsonl").exists()

    # Public defensive 503 when app.state.replay is None.
    pub_app, _, pub_data = _make_bench_app(tmp_path / "pub")
    with TestClient(pub_app) as client:
        pub_app.state.replay = None
        for method, path, payload in (
            ("get", "/api/challenges/4/bench", None),
            ("post", "/api/challenges/4/bench/start", None),
            ("post", "/api/challenges/4/bench/answer",
             {"choice": "id-12345", "attempt_id": "a", "run_id": "r", "started_at": 1.0}),
        ):
            resp = getattr(client, method)(path, json=payload) if payload else getattr(
                client, method)(path)
            assert resp.status_code == 503
            _assert_projected_bench_body(resp.json())
        assert pub_app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"] is None
        assert read_events(pub_data / "events.jsonl") == []
