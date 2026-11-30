# ABOUTME: Tests Tier C solos engine, validator, audit gate, F6 receiver stand-down,
# ABOUTME: process-order gating, legal-call scoring, leak-free GETs, and rack Back preservation.

from __future__ import annotations

import copy
import json
import re
import sqlite3
from contextlib import closing
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101 import app as console
from sigint101 import events as events_mod
from sigint101.acars import AcarsDecoder
from sigint101.app import create_app
from sigint101.decode import Decoder
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from sigint101.migrations import migrate_store_copy
from sigint101.pocsag import PocsagDecoder
from sigint101.sstv import DEFAULT_SSTV_HZ, SstvDecoder
from tests.child_fakes import Child
from tests.test_updater_storage import _counting_write_authorizer

pytestmark = pytest.mark.slow

FIXTURE_PACKS = Path(__file__).resolve().parent / "fixtures" / "lesson_packs"
RTL433_ASK = (
    '{"time" : "2026-11-28 12:00:00", "model" : "Acurite-Tower", "id" : 12345, '
    '"channel" : "A", "battery_ok" : 1, "temperature_C" : 18.0, "humidity" : 51, '
    '"mod" : "ASK", "freq" : 433.920, "snr" : 36.2}'
)
POCSAG_ALPHA = "POCSAG1200: Address: 1234567  Function: 3  Alpha:   CALL EXT 2210 URGENT"
ACARS_TEXT = (
    '{"timestamp":1793151825.5348461,"station_id":"recon","channel":0,"freq":131.550,'
    '"level":-8.5,"error":0,"mode":"G","label":"H1","block_id":"3","ack":false,'
    '"tail":"F-GTAE","flight":"AF7728","msgno":"D65C",'
    '"text":"#DFB00000/V206,05,124,183,02,00,00000/V7044,078,00081,22222222222111/",'
    '"app":{"name":"acarsdec","ver":"3.7"}}'
)


def _present():
    return RadioProbe(True, "lsusb", "RTL2832U 0bda:2838 on USB bus")


def _absent():
    return RadioProbe(False, "lsusb", "no RTL2832U on USB bus")


def _tools():
    return {"radio_present": lambda: True, "which": lambda name: "/usr/bin/" + name}


class _StubLora:
    """App-boundary LoRa listener stand-in that tracks start/stop cleanly without a daemon."""

    def __init__(self):
        self.hostname = "localhost"
        self.port = 4403
        self.running = False
        self.starts = 0
        self.stops = 0
        self.on_reception = None
        self.reception_sink = None

    def start(self):
        self.running = True
        self.starts += 1

    def stop(self):
        if self.running:
            self.running = False
            self.stops += 1

    def recent(self, limit=None):
        return []

    def send_state(self):
        return {"radio": {"region": "US", "tx_enabled": False}, "sends": []}

    def emit(self, from_id="!abc123"):
        assert self.on_reception is not None
        self.on_reception(
            {"from_id": from_id, "snr_db": -4.5, "rssi_dbm": -108, "summary": "ping"},
            freq_hz=None,
            radio={"kind": "meshtasticd", "host": f"{self.hostname}:{self.port}"},
        )


def _sample_solos_and_audits():
    """Build test-only solos (1-leg SDR, 1-leg LoRa, 2-leg capstone) with valid audit records."""
    from sigint101.solos import Solo, SoloAuditRecord, SoloBandLeg, SoloWhyOption

    ism_leg = SoloBandLeg(
        slot=0,
        unit_id=4,
        band_label="420–450 MHz",
        clue="Short unlicensed telemetry bursts from nearby environmental sensors.",
        instrument="ism",
        band_hz=((420_000_000, 450_000_000),),
        hardware_note="",
        legal_prompt="Is passively receiving this unencrypted sensor telemetry lawful in the US?",
        legal_answers=("legal",),
        ambiguous=False,
        why_options=(
            SoloWhyOption(
                key="readily-accessible",
                label=(
                    "Unencrypted public radio transmissions are exempt under "
                    "18 USC 2511(2)(g)(i)."
                ),
                supports=("legal",),
                feedback=(
                    "18 USC 2511(2)(g)(i) exempts electronic communications readily "
                    "accessible to the general public."
                ),
                cite="18 USC 2511(2)(g)(i)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2511",
                read_date="2026-11-28",
                law_section="wiretap-open",
            ),
            SoloWhyOption(
                key="encrypted-bar",
                label=(
                    "Scrambled or encrypted radio traffic is excluded from readily "
                    "accessible radio."
                ),
                supports=(),
                feedback=(
                    "True for encrypted signals under 18 USC 2510(16)(A), but this "
                    "sensor telemetry is unencrypted."
                ),
                cite="18 USC 2510(16)(A)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2510",
                read_date="2026-11-28",
                law_section="wiretap-limits",
            ),
            SoloWhyOption(
                key="scanner-rule",
                label=(
                    "47 CFR 15.121 restricts cellular scanner certification, not "
                    "general SDR ownership."
                ),
                supports=(),
                feedback=(
                    "True under 47 CFR 15.121, though it governs scanner certification "
                    "rather than this reception."
                ),
                cite="47 CFR 15.121",
                source_url="https://www.ecfr.gov/current/title-47/section-15.121",
                read_date="2026-11-28",
                law_section="scanner-15121",
            ),
        ),
        sources=("18 USC 2511(2)(g)(i)", "18 USC 2510(16)(A)", "47 CFR 15.121"),
        audit_id="audit-u4-0",
        item_revision="rev-u4-1",
    )

    lora_leg = SoloBandLeg(
        slot=0,
        unit_id=9,
        band_label="902–928 MHz",
        clue="Low-power chirp packets from a peer node on the default public channel.",
        instrument="lora",
        band_hz=(),
        hardware_note="Requires a second peer node in range.",
        legal_prompt=(
            "Does decoding the default published-key channel clearly qualify as "
            "readily accessible?"
        ),
        legal_answers=("depends",),
        ambiguous=True,
        why_options=(
            SoloWhyOption(
                key="published-key-tension",
                label=(
                    "Encrypted traffic falls under 18 USC 2510(16)(A), even when a "
                    "default key is published."
                ),
                supports=("depends", "not_sure"),
                feedback=(
                    "Published default keys sit in tension between 2510(16)(A) "
                    "encryption and 2511(2)(g)(i) open access."
                ),
                cite="18 USC 2510(16)(A)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2510",
                read_date="2026-11-28",
                law_section="wiretap-limits",
            ),
            SoloWhyOption(
                key="divulge-rule",
                label=(
                    "47 USC 605(a) bars divulging or using private radio interceptions "
                    "you lack authority to receive."
                ),
                supports=(),
                feedback=(
                    "True under 47 USC 605(a), governing divulging and use rather "
                    "than the encryption boundary itself."
                ),
                cite="47 USC 605(a)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title47/USCODE-2023-title47-chap5-subchapVI-sec605",
                read_date="2026-11-28",
                law_section="divulge-605",
            ),
        ),
        sources=("18 USC 2510(16)(A)", "47 USC 605(a)"),
        audit_id="audit-u9-0",
        item_revision="rev-u9-1",
    )

    pager_leg = SoloBandLeg(
        slot=0,
        unit_id=5,
        band_label="929–932 MHz",
        clue="High-power FSK paging bursts carrying commercial dispatch framing.",
        instrument="pager",
        band_hz=((929_000_000, 932_000_000),),
        hardware_note="",
        legal_prompt="Is intercepting a commercial display page's words lawful in the US?",
        legal_answers=("illegal",),
        ambiguous=False,
        why_options=(
            SoloWhyOption(
                key="carrier-pager",
                label=(
                    "Display pagers on common carriers are excluded from readily "
                    "accessible radio under 18 USC 2510(16)(D)."
                ),
                supports=("illegal",),
                feedback=(
                    "18 USC 2510(16)(D) and 2511(1)(a) exclude commercial text/numeric "
                    "pagers; only tone-only pagers are carved out."
                ),
                cite="18 USC 2510(16)(D)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2510",
                read_date="2026-11-28",
                law_section="wiretap-limits",
            ),
            SoloWhyOption(
                key="open-broadcast",
                label=(
                    "Open radio broadcasts intended for the general public are exempt "
                    "under 18 USC 2511(2)(g)(i)."
                ),
                supports=(),
                feedback=(
                    "True for general broadcasts, but commercial paging is not "
                    "intended for the general public."
                ),
                cite="18 USC 2511(2)(g)(i)",
                source_url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2511",
                read_date="2026-11-28",
                law_section="wiretap-open",
            ),
        ),
        sources=("18 USC 2510(16)(D)", "18 USC 2511(2)(g)(i)"),
        audit_id="audit-u5-0",
        item_revision="rev-u5-1",
    )

    cap_leg0 = copy.deepcopy(ism_leg)
    cap_leg1 = SoloBandLeg(
        **{**lora_leg.__dict__, "slot": 1, "audit_id": "audit-cap-1"}
    )
    cap_leg0 = SoloBandLeg(
        **{**ism_leg.__dict__, "slot": 0, "audit_id": "audit-cap-0"}
    )

    u4 = Solo(
        id="u4-solo", unit_id=4, title="Unlicensed telemetry solo",
        legs=(ism_leg,), window_s=900,
    )
    u5 = Solo(
        id="u5-solo", unit_id=5, title="Commercial dispatch solo",
        legs=(pager_leg,), window_s=900,
    )
    u9 = Solo(id="u9-solo", unit_id=9, title="Peer packet solo", legs=(lora_leg,), window_s=900)
    cap = Solo(
        id="capstone-4-9",
        unit_id=None,
        title="Two-band solo capstone",
        legs=(cap_leg0, cap_leg1),
        window_s=2700,
    )
    audits = {
        "audit-u4-0": SoloAuditRecord(
            "audit-u4-0", "u4-solo", 0, "author-a", "reviewer-b", "pass", "2026-11-28", "rev-u4-1"
        ),
        "audit-u5-0": SoloAuditRecord(
            "audit-u5-0", "u5-solo", 0, "author-a", "reviewer-b", "pass", "2026-11-28", "rev-u5-1"
        ),
        "audit-u9-0": SoloAuditRecord(
            "audit-u9-0", "u9-solo", 0, "author-a", "reviewer-b", "pass", "2026-11-28", "rev-u9-1"
        ),
        "audit-cap-0": SoloAuditRecord(
            "audit-cap-0", "capstone-4-9", 0, "author-a", "reviewer-b",
            "pass", "2026-11-28", "rev-u4-1",
        ),
        "audit-cap-1": SoloAuditRecord(
            "audit-cap-1", "capstone-4-9", 1, "author-a", "reviewer-b",
            "pass", "2026-11-28", "rev-u9-1",
        ),
    }
    return (u4, u5, u9, cap), audits


def _pin_log_clock(monkeypatch, now_box):
    real_log = events_mod.log_event
    monkeypatch.setattr(
        console,
        "log_event",
        lambda *args, **kwargs: real_log(*args, **kwargs, clock=lambda: now_box[0]),
    )


def _solo_client(tmp_path, *, clock=None, solos=None, solo_audits=None, probe=_absent,
                 managed=False, pack_dir=FIXTURE_PACKS, **factories):
    default_solos, default_audits = _sample_solos_and_audits()
    use_solos = default_solos if solos is None else solos
    use_audits = default_audits if solo_audits is None else solo_audits
    app = create_app(
        pack_dir=pack_dir,
        data_dir=tmp_path,
        probe=probe,
        clock=clock or (lambda: 1_764_330_000.0),
        managed=managed,
        solos=use_solos,
        solo_audits=use_audits,
        **factories,
    )
    return TestClient(app)


# --- 1. Validator, audit gate, caps, US allocation labels, and derived forbidden words --------


def test_solo_catalog_validates_one_instrument_per_leg_disjointness_caps_audit_and_no_leaks():
    from sigint101.solos import (
        Solo,
        SoloAuditRecord,
        SoloBandLeg,
        SoloWhyOption,
        forbidden_leak_words,
        validate_solo_catalog,
    )

    solos, audits = _sample_solos_and_audits()
    validate_solo_catalog(solos, audits, require_audit=True)

    # Derived forbidden words include keys, slash-split labels, tools, rack_label, and Meshtastic.
    words = {w.lower() for w in forbidden_leak_words()}
    for expected in ("ism", "rtl_433", "pocsag", "pager framing", "dmr", "p25", "meshtastic",
                     "satdump", "rtl_power", "sstv", "tcpdump"):
        assert expected in words

    base_solo = solos[0]
    base_leg = base_solo.legs[0]
    base_opt = base_leg.why_options[0]

    # Forbidden instrument (apt/flock/rayhunter) rejected.
    bad_inst = SoloBandLeg(**{**base_leg.__dict__, "instrument": "apt"})
    with pytest.raises(ValueError, match="forbid"):
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (bad_inst,)}),), audits)

    # LoRa leg with non-empty band_hz rejected (F5).
    lora_solo = solos[2]
    bad_lora = SoloBandLeg(
        **{**lora_solo.legs[0].__dict__, "band_hz": ((902_000_000, 928_000_000),)}
    )
    with pytest.raises(ValueError, match="band_hz"):
        validate_solo_catalog((Solo(**{**lora_solo.__dict__, "legs": (bad_lora,)}),), audits)

    # Overlapping legs (instrument or band_hz) rejected (F12).
    dup_leg = SoloBandLeg(
        **{**base_leg.__dict__, "slot": 1, "unit_id": 5, "audit_id": "audit-cap-1"}
    )
    with pytest.raises(ValueError, match="disjoint|duplicate|overlap"):
        validate_solo_catalog(
            (Solo(**{**base_solo.__dict__, "legs": (base_leg, dup_leg)}),), audits
        )

    # > 3 why options rejected (F8).
    four_opts = tuple(SoloWhyOption(**{**base_opt.__dict__, "key": f"k{i}"}) for i in range(4))
    with pytest.raises(ValueError, match="why_options"):
        four_leg = SoloBandLeg(**{**base_leg.__dict__, "why_options": four_opts})
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (four_leg,)}),), audits)

    # Chip label > 130 chars rejected (F8).
    long_opt = SoloWhyOption(**{**base_opt.__dict__, "label": "x" * 131})
    with pytest.raises(ValueError, match="130"):
        long_leg = SoloBandLeg(**{**base_leg.__dict__, "why_options": (long_opt,)})
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (long_leg,)}),), audits)

    # Unknown law_section rejected (F7).
    bad_law = SoloWhyOption(**{**base_opt.__dict__, "law_section": "no-such-section"})
    with pytest.raises(ValueError, match="law_section"):
        bad_law_leg = SoloBandLeg(**{**base_leg.__dict__, "why_options": (bad_law,)})
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (bad_law_leg,)}),), audits)

    # Ambiguous=False with not_sure supported rejected (F10).
    bad_ns = SoloWhyOption(**{**base_opt.__dict__, "supports": ("legal", "not_sure")})
    with pytest.raises(ValueError, match="not_sure"):
        bad_ns_leg = SoloBandLeg(**{**base_leg.__dict__, "why_options": (bad_ns,)})
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (bad_ns_leg,)}),), audits)

    # Self-audit (author == evaluator) rejected (F10).
    self_audits = {
        **audits,
        "audit-u4-0": SoloAuditRecord(
            "audit-u4-0", "u4-solo", 0, "same", "same", "pass", "2026-11-28", "rev-u4-1"
        ),
    }
    with pytest.raises(ValueError, match="audit"):
        validate_solo_catalog((base_solo,), self_audits, require_audit=True)

    # Leaking an instrument or tool name in title, band_label, or clue rejected (F2).
    with pytest.raises(ValueError, match="forbidden|leak"):
        validate_solo_catalog(
            (Solo(**{**base_solo.__dict__, "title": "Listen with rtl_433"}),), audits
        )
    with pytest.raises(ValueError, match="forbidden|leak"):
        leak_leg = SoloBandLeg(**{**base_leg.__dict__, "clue": "Decode a P25 frame"})
        validate_solo_catalog((Solo(**{**base_solo.__dict__, "legs": (leak_leg,)}),), audits)

    # Decoder internal range or ITU Region 1 label rejected (N6, R2-F4).
    for bad_band in ("300–928 MHz", "87.5–108 MHz", "433.05–434.79 MHz"):
        with pytest.raises(ValueError, match="band_label"):
            bad_band_leg = SoloBandLeg(**{**base_leg.__dict__, "band_label": bad_band})
            validate_solo_catalog(
                (Solo(**{**base_solo.__dict__, "legs": (bad_band_leg,)}),), audits
            )


# --- 2. Window, LoRa freq_hz=None, and 4 required R2-B2 stand-down / process-order tests ------


def test_solo_window_provenance_lora_band_and_receiver_standdown_process_order(
    tmp_path, monkeypatch
):
    now = [1_764_330_000.0]
    _pin_log_clock(monkeypatch, now)
    lora_stub = _StubLora()
    decode_spawns = []
    pocsag_spawns = []

    def make_decoder():
        def spawn(cmd):
            decode_spawns.append(cmd)
            n = len(decode_spawns)
            line = (
                RTL433_ASK.replace('"id" : 12345', f'"id" : {12340 + n}')
                .replace("12:00:00", f"12:00:0{n}")
            )
            return Child(cmd, said=line)
        return Decoder(spawn=spawn, **_tools())

    def make_pocsag():
        def spawn(freq_hz, device):
            pocsag_spawns.append((freq_hz, device))
            return Child(["rtl_fm", "-M", "fm", "-f", str(freq_hz), "-d", str(device)],
                         said=POCSAG_ALPHA)
        return PocsagDecoder(spawn=spawn, **_tools())

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: lora_stub,
        decoder_factory=make_decoder,
        pocsag_factory=make_pocsag,
    ) as client:
        # (1) LoRa opened before Start -> solo Start stands down LoRa -> GET /operate/lora writes
        # nothing -> /api/lora logs fresh lora_start -> LoRa packet (freq_hz=None) passes!
        assert client.get("/api/lora").status_code == 200
        assert lora_stub.running is True and lora_stub.starts == 1
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert lora_stub.running is False and lora_stub.stops == 1

        # A packet emitted before a fresh /api/lora start cannot pass.
        lora_stub.emit("!pre")
        assert client.get("/api/solos/u9-solo").json()["state"] == "active"

        # GET /operate/lora writes zero DB rows and zero events.
        events_before = (tmp_path / "events.jsonl").read_bytes()
        assert client.get("/operate/lora").status_code == 200
        assert (tmp_path / "events.jsonl").read_bytes() == events_before

        # Panel polls /api/lora -> fresh lora_start -> packet passes!
        assert client.get("/api/lora").status_code == 200
        assert lora_stub.starts == 2
        now[0] += 10.0
        lora_stub.emit("!post1")
        body = client.get("/api/solos/u9-solo").json()
        assert body["state"] == "reception_passed"
        assert body["legs"][0]["heard"]["instrument"] == "lora"
        assert body["legs"][0]["heard"]["freq_hz"] is None

        # (2) "Try again" after a pass stands down receivers and passes again on fresh start.
        assert client.post(
            "/api/solos/u9-solo/call",
            json={
                "attempt_id": body["attempt_id"],
                "started_at": body["started_at"],
                "band_slot": 0,
                "call": "not_sure",
                "why_key": "published-key-tension",
            },
        ).status_code == 200
        assert client.get("/api/solos/u9-solo").json()["state"] == "passed"

        now[0] += 20.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert lora_stub.running is False and lora_stub.stops == 2
        assert client.get("/api/lora").status_code == 200
        assert lora_stub.starts == 3
        now[0] += 5.0
        lora_stub.emit("!post2")
        assert client.get("/api/solos/u9-solo").json()["state"] == "reception_passed"

        # (3) SDR decoder left running from Tier B (keyed by operate.instrument(key).api:
        # ism -> decode_start, pager -> pocsag_start) is released by solo Start; only post-restart
        # receptions count both live and on startup backfill.
        assert client.get("/api/pocsag").status_code == 200
        assert len(pocsag_spawns) == 1
        now[0] += 5.0
        assert client.post("/api/solos/u5-solo/start").status_code == 200
        assert client.app.state.pocsag.running is False
        assert client.get("/api/pocsag").status_code == 200
        assert len(pocsag_spawns) == 2
        client.app.state.pocsag.drain()
        assert client.get("/api/solos/u5-solo").json()["state"] == "reception_passed"

        # (4) Backward clock step between receiver start and solo Start:
        # Start decoder at T=100, step clock BACKWARD to T=50, start u4-solo (without restarting
        # decoder via a spoofed pre-Start emit) -> process-order counter rejects pre-Start run!
        now[0] += 50.0
        assert client.get("/api/decode").status_code == 200
        # Simulate clock step backward, then Start u4-solo, then inject a reception with old order.
        now[0] -= 30.0
        pre_order = client.app.state.decoder._run.order
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        saved_u4 = client.app.state.progress.attempt(
            console.SOLO_KIND, "u4-solo"
        )["attempt"]
        assert saved_u4["attempt_order"] > pre_order
        # Without restarting /api/decode, emitting on decoder must NOT credit u4-solo!
        client.app.state.decoder.on_reception(
            {"model": "Acurite-Tower", "mod": "ASK", "readings": {"temperature_C": 18.0}},
            command="rtl_433 -f 433920000 -F json -d 0",
            freq_hz=433_920_000,
            radio={"kind": "rtl-sdr", "index": 0, "serial": None},
        )
        assert client.get("/api/solos/u4-solo").json()["state"] == "active"

        # After restarting /api/decode (fresh decode_start after solo_start), reception credits!
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        assert client.get("/api/solos/u4-solo").json()["state"] == "reception_passed"


# --- 3. Shared live path, table separation, containment, rollback, legacy reopen, multi-leg ---


def test_solo_shared_live_path_separation_containment_rollback_and_multileg(
    tmp_path, monkeypatch
):
    now = [1_764_331_000.0]
    _pin_log_clock(monkeypatch, now)
    lora_stub = _StubLora()

    # Legacy pre-solo DB (no solo tables) reopens intact without losing existing data.
    legacy_db = tmp_path / "progress.db"
    with closing(sqlite3.connect(legacy_db)) as conn:
        conn.executescript(
            "CREATE TABLE progress ("
            "lesson_id INTEGER PRIMARY KEY, opened INTEGER NOT NULL DEFAULT 0, "
            "completed INTEGER NOT NULL DEFAULT 0, updated REAL);"
            "INSERT INTO progress VALUES(1, 1, 1, 50.0);"
        )
        conn.commit()

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        lora_factory=lambda: lora_stub,
    ) as client:
        assert client.app.state.progress.get(1)["completed"] == 1

        # Start 2-leg capstone AND verify Tier B tables stay untouched while solo tables populate.
        assert client.post("/api/solos/capstone-4-9/start").status_code == 200

        # Credit-failure containment: if solo credit fails in SQLite inside _heard, reception event
        # and badge (stamps) still save, and startup backfill recovers on restart!
        with closing(sqlite3.connect(legacy_db)) as db, db:
            db.execute(
                "CREATE TRIGGER block_solo_pass BEFORE INSERT ON solo_passes "
                "BEGIN SELECT RAISE(ABORT, 'solo disk full'); END"
            )
        now[0] += 5.0
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        assert client.get("/api/solos/capstone-4-9").json()["state"] == "active"
        assert "solo disk full" in (client.get("/api/solos/capstone-4-9").json()["error"] or "")
        stamps = {s["instrument"]: s for s in client.get("/api/stamps").json()["stamps"]}
        assert stamps["ism"]["count"] >= 1
        with closing(sqlite3.connect(legacy_db)) as db, db:
            db.execute("DROP TRIGGER block_solo_pass")

    # Restarting recovers leg 0 via startup backfill (respecting decode_start > solo_start)!
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        lora_factory=lambda: lora_stub,
    ) as client:
        cap = client.get("/api/solos/capstone-4-9").json()
        assert cap["state"] == "reception_passed"
        assert cap["legs"][0]["passed"] is True
        assert cap["legs"][1]["passed"] is False

        # Backward clock step between leg 0 and leg 1 still allows leg 1 inside window!
        assert client.get("/api/lora").status_code == 200
        now[0] += 15.0
        lora_stub.emit("!mesh-leg1")
        cap2 = client.get("/api/solos/capstone-4-9").json()
        assert cap2["legs"][0]["passed"] is True
        assert cap2["legs"][1]["passed"] is True

        # Separation: challenges & challenge_passes have zero rows written by solos.
        with closing(sqlite3.connect(legacy_db)) as db:
            assert db.execute("SELECT count(*) FROM challenges").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM challenge_passes").fetchone() == (0,)

        # Start rollback when solo_start log_event fails restores previous attempt and error.
        prev_started = cap2["started_at"]
        now[0] += 50.0
        with monkeypatch.context() as mp:
            def fail_log(path, kind, payload, **kw):
                if kind == "solo_start":
                    raise OSError("disk full on solo_start")
                return events_mod.log_event(path, kind, payload, **kw)
            mp.setattr(console, "log_event", fail_log)
            resp = client.post("/api/solos/capstone-4-9/start")
            assert resp.status_code == 500
            assert "disk full on solo_start" in (resp.json()["error"] or "")
        after = client.get("/api/solos/capstone-4-9").json()
        assert after["started_at"] == prev_started
        assert "disk full on solo_start" in (after["error"] or "")

        # Start on closed store logs NO solo_start event.
        before_starts = sum(
            1 for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "solo_start"
        )
        client.app.state.progress.close()
        resp_closed = client.post("/api/solos/u4-solo/start")
        assert resp_closed.status_code == 500
        after_starts = sum(
            1 for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "solo_start"
        )
        assert after_starts == before_starts


# --- 4. Legal call scoring, 400/409, stale started_at, 500 rollback, managed sync, D16 --------


def test_legal_call_scoring_per_leg_stale_page_409_log_rollback_and_d16(tmp_path, monkeypatch):
    from sigint101.solos import score_legal_call

    solos, audits = _sample_solos_and_audits()
    ism_leg = solos[0].legs[0]
    lora_leg = solos[2].legs[0]

    # Pure scoring: unambiguous leg rejects not_sure; ambiguous leg accepts not_sure.
    ok_res = score_legal_call(ism_leg, "legal", "readily-accessible")
    assert ok_res["call_correct"] is True and ok_res["why_correct"] is True
    assert ok_res["legal_passed"] is True and ok_res["item_revision"] == "rev-u4-1"

    bad_ns = score_legal_call(ism_leg, "not_sure", "readily-accessible")
    assert bad_ns["call_correct"] is False and bad_ns["legal_passed"] is False

    ok_ns = score_legal_call(lora_leg, "not_sure", "published-key-tension")
    assert ok_ns["call_correct"] is True and ok_ns["why_correct"] is True
    assert ok_ns["legal_passed"] is True

    # Managed mode sync test: bootstrap migrated DBs first.
    gen_dir = tmp_path / "gen"
    gen_dir.mkdir()
    migrate_store_copy(tmp_path / "m_p.db", gen_dir / "progress.db",
                       store="progress", allow_missing_source=True,
                       scratch_dir=tmp_path / "scratch_p")
    migrate_store_copy(tmp_path / "m_e.db", gen_dir / "exam.db",
                       store="exam", allow_missing_source=True,
                       scratch_dir=tmp_path / "scratch_e")

    now = [1_764_332_000.0]

    sync_calls: list[tuple[str, bool]] = []
    real_log_event = events_mod.log_event

    def spy_log_event(path, kind, payload, **kw):
        sync_calls.append((kind, bool(kw.get("sync", False))))
        return real_log_event(path, kind, payload, clock=lambda: now[0], **kw)

    monkeypatch.setattr(console, "log_event", spy_log_event)

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        gen_dir,
        clock=lambda: now[0],
        probe=_present,
        managed=True,
        decoder_factory=make_decoder,
    ) as client:
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        u4_state = client.get("/api/solos/u4-solo").json()
        started = u4_state["started_at"]
        attempt_id = u4_state["attempt_id"]

        good_call = {
            "attempt_id": attempt_id,
            "started_at": started,
            "band_slot": 0,
            "call": "legal",
            "why_key": "readily-accessible",
        }

        # Call before reception passes -> 409, writes nothing.
        r_pre = client.post("/api/solos/u4-solo/call", json=good_call)
        assert r_pre.status_code == 409

        # Hear ISM reception to unlock legal call.
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        assert client.get("/api/solos/u4-solo").json()["state"] == "reception_passed"

        # 400 on blank/missing/unknown/other-solo why_key, missing attempt_id, or unknown call.
        for bad_body in (
            {
                "started_at": started,
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
            {
                "attempt_id": attempt_id,
                "started_at": started,
                "band_slot": 0,
                "call": "legal",
                "why_key": "",
            },
            {"attempt_id": attempt_id, "started_at": started, "band_slot": 0, "call": "legal"},
            {
                "attempt_id": attempt_id,
                "started_at": started,
                "band_slot": 0,
                "call": "legal",
                "why_key": "unknown-key",
            },
            {
                "attempt_id": attempt_id,
                "started_at": started,
                "band_slot": 0,
                "call": "legal",
                "why_key": "published-key-tension",
            },
            {
                "attempt_id": attempt_id,
                "started_at": started,
                "band_slot": 0,
                "call": "maybe",
                "why_key": "readily-accessible",
            },
        ):
            assert client.post("/api/solos/u4-solo/call", json=bad_body).status_code == 400

        # 409 on stale-page attempt_id mismatch (F2).
        r_stale = client.post(
            "/api/solos/u4-solo/call",
            json={**good_call, "attempt_id": "stale-attempt-id"},
        )
        assert r_stale.status_code == 409

        # 500 on solo_calls DB write failure appends nothing so learner can resubmit!
        with closing(sqlite3.connect(gen_dir / "progress.db")) as db, db:
            db.execute(
                "CREATE TRIGGER fail_solo_call_write BEFORE INSERT ON solo_calls "
                "BEGIN SELECT RAISE(ABORT, 'call db locked'); END"
            )
        try:
            r_err = client.post("/api/solos/u4-solo/call", json=good_call)
            assert r_err.status_code == 500
        finally:
            with closing(sqlite3.connect(gen_dir / "progress.db")) as db, db:
                db.execute("DROP TRIGGER fail_solo_call_write")

        # Resubmit succeeds cleanly after DB error!
        r_ok = client.post("/api/solos/u4-solo/call", json=good_call)
        assert r_ok.status_code == 200
        assert r_ok.json()["state"] == "passed"
        assert r_ok.json()["legs"][0]["call_result"]["item_revision"] == "rev-u4-1"

        # Duplicate call on same attempt -> 409.
        r_dup = client.post("/api/solos/u4-solo/call", json=good_call)
        assert r_dup.status_code == 409

        # Managed mode synced solo_start, solo_pass, and solo_call.
        for kind in ("solo_start", "solo_pass", "solo_call"):
            assert (kind, True) in sync_calls, (kind, sync_calls)

        # D16: lessons and rack stay completely accessible regardless of solo state.
        assert client.get("/lesson/1").status_code == 200
        assert client.get("/operate/ism").status_code == 200


# --- 5. Read-only GETs, audit-gated tile visibility, no pre-pass leak, and Back preservation --


def test_all_solo_gets_write_nothing_audit_hides_tile_and_rack_preserves_back_link(
    tmp_path, monkeypatch
):
    from sigint101.solos import find_leaked_words

    solos, audits = _sample_solos_and_audits()

    # Unaudited solo is hidden on /unit/4 and returns 404 on /unit/4/solo and /api/solos/u4-solo.
    with _solo_client(
        tmp_path / "unaudited", solos=solos, solo_audits={}, pack_dir=console.PACK_DIR
    ) as client:
        assert "data-solo-tile" not in client.get("/unit/4").text
        assert client.get("/unit/4/solo").status_code == 404
        assert client.get("/capstone").status_code == 404
        assert client.get("/api/solos/u4-solo").status_code == 404

    # Audited solos: GETs write nothing, Back is preserved across rack picks, and no pre-pass leak!
    now = [1_764_333_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        tmp_path / "audited",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        decoder_factory=make_decoder,
    ) as client:
        # First pass u4-solo completely, then start a NEW attempt (active) so we also test F1
        # leak prevention AFTER an earlier pass!
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        u4_1 = client.get("/api/solos/u4-solo").json()
        started1 = u4_1["started_at"]
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        assert client.post(
            "/api/solos/u4-solo/call",
            json={
                "attempt_id": u4_1["attempt_id"],
                "started_at": started1,
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        ).status_code == 200
        assert client.get("/api/solos/u4-solo").json()["state"] == "passed"

        now[0] += 60.0
        assert client.post("/api/solos/u4-solo/start").status_code == 200

        # Check zero DB writes and zero event writes on every GET route!
        writes: list[str] = []
        client.app.state.progress._conn.set_authorizer(_counting_write_authorizer(writes))
        events_path = tmp_path / "audited" / "events.jsonl"
        events_before = events_path.read_bytes()

        r_unit = client.get("/unit/4")
        r_solo_html = client.get("/unit/4/solo")
        r_cap_html = client.get("/capstone")
        r_solo_api = client.get("/api/solos/u4-solo")
        r_lora_rack = client.get("/operate/lora")

        assert r_unit.status_code == 200 and "data-solo-tile" in r_unit.text
        assert r_solo_html.status_code == 200
        assert r_cap_html.status_code == 200
        assert r_solo_api.status_code == 200
        assert r_lora_rack.status_code == 200
        assert writes == [], f"GET wrote to SQLite: {writes}"
        assert events_path.read_bytes() == events_before

        # F1 / F2: Pre-pass JSON and hunt HTML leak ZERO forbidden words or scoring fields even
        # after an earlier pass — only "Passed before · YYYY-MM-DD".
        payload = r_solo_api.json()
        assert payload["state"] == "active"
        assert payload["passed_before_date"] == "2025-11-28"
        raw_json = json.dumps(payload)
        for secret_key in ("legal_answers", "ambiguous", "supports", "feedback", "allowed",
                           "freq_hz", "rtl_433"):
            assert secret_key not in raw_json, (secret_key, raw_json)
        assert find_leaked_words(raw_json) == []
        # Extract the solo-screen body (excluding script/nav chrome) and confirm no leaks.
        assert "Passed before" in r_solo_html.text
        assert "rtl_433" not in r_solo_html.text
        assert "433.92" not in r_solo_html.text

        # F4: /operate?back=/unit/4/solo and /operate?back=/capstone preserve back on redirect
        # and across rack picker links; unsafe external back is dropped to "/".
        for back_path, label in (("/unit/4/solo", "Solo"), ("/capstone", "Capstone")):
            redir = client.get(f"/operate?back={back_path}", follow_redirects=False)
            assert redir.status_code == 303
            assert redir.headers["location"].endswith(f"?back={back_path}")
            rack_page = client.get(redir.headers["location"]).text
            assert f'class="btn-back" href="{back_path}"' in rack_page
            assert label in rack_page
            # Picking a second instrument preserves back!
            assert f'href="/operate/rds?back={back_path}"' in rack_page
            second = client.get(f"/operate/rds?back={back_path}").text
            assert f'class="btn-back" href="{back_path}"' in second

        unsafe = client.get("/operate?back=https://evil.example/x", follow_redirects=False)
        assert unsafe.status_code == 303
        assert "evil.example" not in unsafe.headers["location"]
        assert "?back=" not in unsafe.headers["location"]


def test_solo_stand_down_honors_tuning_gate_launch_permit_and_replay_refusal(
    tmp_path, monkeypatch
):
    """Solo Start obeys C81 tuning gate + launch permit, C76a release_for_claim, and 5a-2 replay."""
    from sigint101.radio_control import TuningBusy

    with _solo_client(tmp_path / "gate", probe=_present) as client:
        # 1. While a SigMF replay is running, solo Start refuses with 503 and does NOT stop replay.
        replay = client.app.state.replay
        stopped_replay = [False]
        with monkeypatch.context() as mp:
            mp.setattr(type(replay), "running", property(lambda _self: True))
            mp.setattr(replay, "stop", lambda: stopped_replay.__setitem__(0, True))
            r_rep = client.post("/api/solos/u4-solo/start")
        assert r_rep.status_code == 503
        assert console.REPLAY_RUNNING in (r_rep.json().get("error") or "")
        assert stopped_replay[0] is False

    with _solo_client(tmp_path / "permit", probe=_present) as client:
        gate = client.app.state.tuning_gate
        # 2. If a lesson tuning restore holds the gate past budget, solo Start refuses with 503.
        real_wait = gate.wait_idle
        monkeypatch.setattr(
            gate,
            "wait_idle",
            lambda **kw: (_ for _ in ()).throw(TuningBusy("lesson tuning restore in progress")),
        )
        r_busy = client.post("/api/solos/u4-solo/start")
        assert r_busy.status_code == 503
        assert "restore" in (r_busy.json().get("error") or "").lower()
        monkeypatch.setattr(gate, "wait_idle", real_wait)

        # 3. Normal stand-down acquires launch permit and uses release_for_claim inside it.
        events_seen: list[str] = []
        real_admit = gate.admit_claim
        real_end = gate.end_claim

        def spy_admit(owner=None):
            events_seen.append(f"admit:{owner}")
            return real_admit(owner)

        def spy_end(owner=None):
            events_seen.append(f"end:{owner}")
            return real_end(owner)

        monkeypatch.setattr(gate, "admit_claim", spy_admit)
        monkeypatch.setattr(gate, "end_claim", spy_end)

        dec = client.app.state.decoder
        real_rfc = getattr(dec, "release_for_claim", dec.release)

        def spy_rfc():
            events_seen.append("release_for_claim")
            return real_rfc()

        monkeypatch.setattr(dec, "release_for_claim", spy_rfc)
        r_ok = client.post("/api/solos/u4-solo/start")
        assert r_ok.status_code == 200
        assert events_seen == ["admit:solo", "release_for_claim", "end:solo"]


# --- 7. Round 4 TDD regressions: F1 exact run identity, F2 attempt_id, F3 call durability, F4 ---


def test_f1_parked_pocsag_hook_cannot_borrow_reopened_run_live_or_backfill(
    tmp_path, monkeypatch
):
    """F1: a stopped POCSAG reader hook released after reopen must not credit live or backfill."""
    import threading

    now = [1_764_340_000.0]
    _pin_log_clock(monkeypatch, now)

    children: list = []

    def make_pocsag():
        def spawn(freq_hz, device):
            n = len(children) + 1
            # First run emits a page; second run is silent.
            said = POCSAG_ALPHA if n == 1 else ""
            ch = Child(
                ["rtl_fm", "-M", "fm", "-f", str(freq_hz), "-d", str(device)],
                said=said,
            )
            children.append(ch)
            return ch

        return PocsagDecoder(spawn=spawn, **_tools())

    hook_entered = threading.Event()
    release_hook = threading.Event()
    hook_done = threading.Event()

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        pocsag_factory=make_pocsag,
    ) as client:
        pocsag = client.app.state.pocsag
        real_hook = pocsag.on_reception
        first_parked = [True]

        def parked_hook(*args, **kwargs):
            if first_parked[0]:
                first_parked[0] = False
                hook_entered.set()
                assert release_hook.wait(timeout=5.0), "test timed out releasing parked hook"
                try:
                    return real_hook(*args, **kwargs)
                finally:
                    hook_done.set()
            return real_hook(*args, **kwargs)

        pocsag.on_reception = parked_hook

        # 1. Start POCSAG child 1; its reader thread enters parked_hook before reception_lock.
        assert client.get("/api/pocsag").status_code == 200
        assert len(children) == 1
        assert hook_entered.wait(timeout=5.0), "POCSAG child 1 reader never reached parked hook"

        # 2. Solo Start stands down and reaps child 1 while its reader hook is still parked.
        now[0] += 5.0
        assert client.post("/api/solos/u5-solo/start").status_code == 200
        assert children[0].poll() is not None, "solo Start did not reap POCSAG child 1"

        # 3. Reopen POCSAG with a silent child 2 while the solo is active.
        assert client.get("/api/pocsag").status_code == 200
        assert len(children) == 2
        assert children[1].poll() is None

        # 4. Release child 1's parked hook: must NOT credit u5-solo live!
        now[0] += 5.0
        release_hook.set()
        assert hook_done.wait(timeout=5.0), "parked hook did not finish after release"
        assert client.get("/api/solos/u5-solo").json()["state"] == "active", (
            "stopped POCSAG child 1 borrowed reopened child 2's order to credit live"
        )

    # 5. Restart console (startup backfill): child 1's reception must STILL not credit u5-solo!
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        pocsag_factory=make_pocsag,
    ) as client2:
        assert client2.get("/api/solos/u5-solo").json()["state"] == "active", (
            "stopped POCSAG child 1 reception credited u5-solo on startup backfill"
        )


def test_f1_parked_pocsag_failed_live_credit_then_restart_backfill(tmp_path, monkeypatch):
    """F1: failed live solo credit on a stopped run must not credit on restart backfill either."""
    import threading

    now = [1_764_341_000.0]
    _pin_log_clock(monkeypatch, now)
    children: list = []

    def make_pocsag():
        def spawn(freq_hz, device):
            n = len(children) + 1
            said = POCSAG_ALPHA if n == 1 else ""
            ch = Child(
                ["rtl_fm", "-M", "fm", "-f", str(freq_hz), "-d", str(device)],
                said=said,
            )
            children.append(ch)
            return ch

        return PocsagDecoder(spawn=spawn, **_tools())

    hook_entered = threading.Event()
    release_hook = threading.Event()
    hook_done = threading.Event()

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        pocsag_factory=make_pocsag,
    ) as client:
        pocsag = client.app.state.pocsag
        real_hook = pocsag.on_reception
        first_parked = [True]

        def parked_hook(*args, **kwargs):
            if first_parked[0]:
                first_parked[0] = False
                hook_entered.set()
                assert release_hook.wait(timeout=5.0), "timed out waiting to release hook"
                try:
                    return real_hook(*args, **kwargs)
                finally:
                    hook_done.set()
            return real_hook(*args, **kwargs)

        pocsag.on_reception = parked_hook
        assert client.get("/api/pocsag").status_code == 200
        assert hook_entered.wait(timeout=5.0)

        now[0] += 5.0
        assert client.post("/api/solos/u5-solo/start").status_code == 200
        assert children[0].poll() is not None
        assert client.get("/api/pocsag").status_code == 200

        # Block solo_passes inserts to simulate a failed live solo credit write.
        db_path = tmp_path / "progress.db"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute(
                "CREATE TRIGGER fail_solo_credit BEFORE INSERT ON solo_passes "
                "BEGIN SELECT RAISE(ABORT, 'credit busy'); END"
            )
        now[0] += 5.0
        release_hook.set()
        assert hook_done.wait(timeout=5.0)
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("DROP TRIGGER fail_solo_credit")

    # Restart console -> backfill must NOT grant the stopped child 1's reception!
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        pocsag_factory=make_pocsag,
    ) as client2:
        assert client2.get("/api/solos/u5-solo").json()["state"] == "active", (
            "backfill credited stopped POCSAG child 1 after failed live credit and restart"
        )


def test_f1_parked_rtl433_get_cannot_advance_order_after_solo_start(tmp_path, monkeypatch):
    """F1: a parked GET /api/decode resuming after solo Start must not advance order."""
    import threading

    now = [1_764_342_000.0]
    _pin_log_clock(monkeypatch, now)
    children: list = []

    def make_decoder():
        def spawn(cmd):
            ch = Child(cmd, said="")
            children.append(ch)
            return ch

        return Decoder(spawn=spawn, **_tools())

    get_claimed = threading.Event()
    release_get = threading.Event()
    get_status: list[int] = []

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
    ) as client:
        real_log = console.log_event
        park_first = [True]

        def park_decode_start(path, kind, payload, **kw):
            if kind == "decode_start" and park_first[0]:
                park_first[0] = False
                get_claimed.set()
                assert release_get.wait(timeout=5.0), "timed out releasing parked GET /api/decode"
            return real_log(path, kind, payload, **kw)

        monkeypatch.setattr(console, "log_event", park_decode_start)

        t = threading.Thread(
            target=lambda: get_status.append(client.get("/api/decode").status_code),
            daemon=True,
        )
        t.start()
        assert get_claimed.wait(timeout=5.0), "GET /api/decode never reached _started"
        assert len(children) == 1 and children[0].poll() is None

        # Solo Start stands down and reaps child 1 while the earlier GET is parked before _started.
        now[0] += 5.0
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert children[0].poll() is not None

        # Release the parked GET so _started("decode", ...) finishes without spawning a new child.
        release_get.set()
        t.join(timeout=5.0)
        assert not t.is_alive()
        assert get_status == [200]
        assert len(children) == 1

        # Emitting on the already-released decoder must NOT credit u4-solo live or on backfill!
        now[0] += 5.0
        client.app.state.decoder.on_reception(
            {"model": "Acurite-Tower", "mod": "ASK", "readings": {"temperature_C": 18.0}},
            command="rtl_433 -f 433920000 -F json -d 0",
            freq_hz=433_920_000,
            radio={"kind": "rtl-sdr", "index": 0, "serial": None},
        )
        assert client.get("/api/solos/u4-solo").json()["state"] == "active", (
            "parked GET /api/decode advanced order of released decoder and credited u4-solo"
        )

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
    ) as client2:
        assert client2.get("/api/solos/u4-solo").json()["state"] == "active", (
            "parked GET /api/decode caused backfill to credit released decoder"
        )


def test_f2_try_again_at_same_clock_reading_does_not_reuse_pass_or_call_and_refuses_stale(
    tmp_path, monkeypatch
):
    """F2: Try again at the exact same wall-clock reading starts a fresh attempt_id."""
    now = [1_764_343_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
    ) as client:
        # 1. Start attempt 1, hear live ISM, submit legal call -> passed.
        r1 = client.post("/api/solos/u4-solo/start")
        assert r1.status_code == 200
        body1 = r1.json()
        aid1 = body1.get("attempt_id")
        assert isinstance(aid1, str) and aid1, "solo payload must expose durable attempt_id"
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["state"] == "reception_passed"
        assert heard["attempt_id"] == aid1

        call1 = client.post(
            "/api/solos/u4-solo/call",
            json={
                "attempt_id": aid1,
                "started_at": heard["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        )
        assert call1.status_code == 200
        assert call1.json()["state"] == "passed"

        # 2. Press Try again at the EXACT SAME clock reading (now[0] unchanged)!
        r2 = client.post("/api/solos/u4-solo/start")
        assert r2.status_code == 200
        body2 = r2.json()
        aid2 = body2.get("attempt_id")
        assert isinstance(aid2, str) and aid2 and aid2 != aid1
        assert body2["started_at"] == body1["started_at"]
        assert body2["state"] == "active", (
            "Try again at same clock reading inherited old pass/call state"
        )
        assert body2["legs"][0]["passed"] is False
        assert body2["legs"][0]["called"] is False
        assert "heard" not in body2["legs"][0]
        assert "call_result" not in body2["legs"][0]
        assert body2["passed_before_date"] is not None

        # 3. Stale submission carrying attempt 1's attempt_id (same started_at!) is refused 409.
        stale = client.post(
            "/api/solos/u4-solo/call",
            json={
                "attempt_id": aid1,
                "started_at": body2["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        )
        assert stale.status_code == 409

    # 4. Restart console (backfill): old attempt's reception at same clock must not credit #2.
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
    ) as client2:
        after = client2.get("/api/solos/u4-solo").json()
        assert after["attempt_id"] == aid2
        assert after["state"] == "active"
        assert after["legs"][0]["passed"] is False


@pytest.mark.parametrize("managed", [False, True])
def test_f3_legal_call_unconfirmed_rollback_quarantines_store(
    tmp_path, monkeypatch, managed
):
    """F3: if SQLite COMMIT and rollback both fail, the store quarantines and appends nothing."""
    now = [1_764_344_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    q_dir = tmp_path / f"quarantine_{managed}"
    q_dir.mkdir()
    if managed:
        migrate_store_copy(
            tmp_path / "f3q_p.db", q_dir / "progress.db",
            store="progress", allow_missing_source=True,
            scratch_dir=tmp_path / "f3q_sp",
        )
        migrate_store_copy(
            tmp_path / "f3q_e.db", q_dir / "exam.db",
            store="exam", allow_missing_source=True,
            scratch_dir=tmp_path / "f3q_se",
        )
    with _solo_client(
        q_dir,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        managed=managed,
    ) as client_q:
        assert client_q.post("/api/solos/u4-solo/start").status_code == 200
        assert client_q.get("/api/decode").status_code == 200
        client_q.app.state.decoder.drain()
        heard_q = client_q.get("/api/solos/u4-solo").json()
        aid_q = heard_q["attempt_id"]

        orig_conn = client_q.app.state.progress._conn

        class _BadCommitAndRollbackConn:
            def __getattr__(self, name):
                return getattr(orig_conn, name)

            def commit(self):
                raise sqlite3.OperationalError("commit refused")

            def rollback(self):
                raise sqlite3.OperationalError("rollback refused")

        client_q.app.state.progress._conn = _BadCommitAndRollbackConn()
        r_q = client_q.post(
            "/api/solos/u4-solo/call",
            json={
                "attempt_id": aid_q,
                "started_at": heard_q["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        )
        assert r_q.status_code == 500
        assert client_q.app.state.progress.quarantined_reason is not None
        r_get = client_q.get("/api/solos/u4-solo")
        assert r_get.status_code == 503
        assert r_get.json()["state"] == "unreadable"
        assert [
            e for e in read_events(q_dir / "events.jsonl") if e["kind"] == "solo_call"
        ] == []
        with closing(sqlite3.connect(q_dir / "progress.db")) as db:
            assert db.execute("SELECT count(*) FROM solo_calls").fetchone() == (0,)


def test_f4_leaf_order_lock_never_nests_and_stand_down_uses_claim_sdr(tmp_path, monkeypatch):
    """F4: order_lock never nests with reception_lock; stand-down delegates to _claim_sdr."""
    import inspect
    import threading

    now = [1_764_345_000.0]
    _pin_log_clock(monkeypatch, now)

    overlap_detected: list[str] = []
    held_locks: set[str] = set()
    real_lock_cls = threading.Lock

    class _TrackedLock:
        def __init__(self, label):
            self._label = label
            self._inner = real_lock_cls()

        def __enter__(self):
            self._inner.acquire()
            if self._label == "order" and "reception" in held_locks:
                overlap_detected.append("order inside reception")
            if self._label == "reception" and "order" in held_locks:
                overlap_detected.append("reception inside order")
            held_locks.add(self._label)
            return self

        def __exit__(self, *exc):
            held_locks.discard(self._label)
            self._inner.release()
            return False

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
    ) as client:
        # Expose and wrap the app's reception_lock and order_lock via app.state probes.
        assert hasattr(client.app.state, "order_lock")
        assert hasattr(client.app.state, "reception_lock")

        # Check stand-down source does not duplicate radio_arbiter.reserve.
        app_src = inspect.getsource(console.create_app)
        sd_idx = app_src.index("def _stand_down_for_solo")
        sd_end = app_src.index("def _solo_qualifies", sd_idx)
        sd_body = app_src[sd_idx:sd_end]
        assert "radio_arbiter.reserve" not in sd_body, (
            "_stand_down_for_solo must delegate to _claim_sdr instead of repeating admission"
        )

        # Verify order_lock is never acquired while reception_lock is held during Start or credit.
        orig_order = client.app.state.order_lock
        orig_rec = client.app.state.reception_lock
        tracked_order = _TrackedLock("order")
        tracked_rec = _TrackedLock("reception")
        assert orig_order is not orig_rec
        client.app.state.order_lock = tracked_order
        client.app.state.reception_lock = tracked_rec

        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        assert client.get("/api/solos/u4-solo").json()["state"] == "reception_passed"
        assert overlap_detected == [], f"order_lock nested with reception_lock: {overlap_detected}"


# --- Round 5 tests: F3 (DB authority + main events.py) and F1 (unbound LoRa callback) --------


@pytest.mark.parametrize("managed", [False, True])
def test_f3_r5_commit_refusal_appends_nothing_and_returns_500(tmp_path, monkeypatch, managed):
    """F3 r5: SQLite COMMIT refusal returns 500, appends no solo_call event, and leaves no row."""
    now = [1_764_346_000.0]
    _pin_log_clock(monkeypatch, now)
    run_dir = tmp_path / ("managed" if managed else "legacy")
    run_dir.mkdir()
    if managed:
        migrate_store_copy(
            tmp_path / "f3r5c_p.db", run_dir / "progress.db",
            store="progress", allow_missing_source=True,
            scratch_dir=tmp_path / "f3r5c_sp",
        )
        migrate_store_copy(
            tmp_path / "f3r5c_e.db", run_dir / "exam.db",
            store="exam", allow_missing_source=True,
            scratch_dir=tmp_path / "f3r5c_se",
        )

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        run_dir,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        managed=managed,
    ) as client:
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["state"] == "reception_passed"
        call_payload = {
            "attempt_id": heard["attempt_id"],
            "started_at": heard["started_at"],
            "band_slot": 0,
            "call": "legal",
            "why_key": "readily-accessible",
        }

        orig_conn = client.app.state.progress._conn

        class _FailCommitConn:
            def __getattr__(self, name):
                return getattr(orig_conn, name)

            def commit(self):
                raise sqlite3.OperationalError("commit refused")

        client.app.state.progress._conn = _FailCommitConn()
        try:
            r_err = client.post("/api/solos/u4-solo/call", json=call_payload)
        finally:
            client.app.state.progress._conn = orig_conn

        assert r_err.status_code == 500
        assert [
            e for e in read_events(run_dir / "events.jsonl") if e["kind"] == "solo_call"
        ] == [], "COMMIT refusal still appended a solo_call event"
        assert client.get("/api/solos/u4-solo").json()["state"] == "reception_passed"
        with closing(sqlite3.connect(run_dir / "progress.db")) as db:
            assert db.execute("SELECT count(*) FROM solo_calls").fetchone() == (0,)

        # Retry succeeds cleanly once COMMIT works again.
        r_ok = client.post("/api/solos/u4-solo/call", json=call_payload)
        assert r_ok.status_code == 200
        assert r_ok.json()["state"] == "passed"


@pytest.mark.parametrize("managed", [False, True])
def test_f3_r5_append_failure_after_commit_keeps_call_warns_and_reopens_from_db(
    tmp_path, monkeypatch, managed
):
    """F3 r5: append failure after COMMIT keeps the call, warns, and DB is the sole authority."""
    now = [1_764_347_000.0]
    _pin_log_clock(monkeypatch, now)
    run_dir = tmp_path / ("managed" if managed else "legacy")
    run_dir.mkdir()
    if managed:
        migrate_store_copy(
            tmp_path / "f3r5a_p.db", run_dir / "progress.db",
            store="progress", allow_missing_source=True,
            scratch_dir=tmp_path / "f3r5a_sp",
        )
        migrate_store_copy(
            tmp_path / "f3r5a_e.db", run_dir / "exam.db",
            store="exam", allow_missing_source=True,
            scratch_dir=tmp_path / "f3r5a_se",
        )

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        run_dir,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        managed=managed,
    ) as client:
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["state"] == "reception_passed"
        call_payload = {
            "attempt_id": heard["attempt_id"],
            "started_at": heard["started_at"],
            "band_slot": 0,
            "call": "legal",
            "why_key": "readily-accessible",
        }

        real_log = console.log_event
        with monkeypatch.context() as mp:
            mp.setattr(
                console,
                "log_event",
                lambda path, kind, payload, **kw: (
                    (_ for _ in ()).throw(OSError("journal disk full"))
                    if kind == "solo_call"
                    else real_log(path, kind, payload, **kw)
                ),
            )
            r_call = client.post("/api/solos/u4-solo/call", json=call_payload)

        assert r_call.status_code == 200, r_call.text
        body = r_call.json()
        assert body["state"] == "passed"
        assert body["legs"][0]["called"] is True
        assert "saved, but its journal entry failed" in (body.get("warning") or "")
        assert [
            e for e in read_events(run_dir / "events.jsonl") if e["kind"] == "solo_call"
        ] == []
        # Duplicate submit is refused because the call is already committed in SQLite.
        assert client.post("/api/solos/u4-solo/call", json=call_payload).status_code == 409

    # Reopen console: call is still visible once from SQLite despite zero solo_call log lines.
    with _solo_client(
        run_dir,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        managed=managed,
    ) as client2:
        reopened = client2.get("/api/solos/u4-solo").json()
        assert reopened["state"] == "passed"
        assert reopened["legs"][0]["called"] is True
        with closing(sqlite3.connect(run_dir / "progress.db")) as db:
            assert db.execute("SELECT count(*) FROM solo_calls").fetchone() == (1,)

        # Orphan solo_call event in events.jsonl with no DB row is ignored by reads/scoring.
        now[0] += 30.0
        assert client2.post("/api/solos/u4-solo/start").status_code == 200
        assert client2.get("/api/decode").status_code == 200
        client2.app.state.decoder.drain()
        heard2 = client2.get("/api/solos/u4-solo").json()
        assert heard2["state"] == "reception_passed"
        events_mod.log_event(
            run_dir / "events.jsonl",
            "solo_call",
            {
                "solo_id": "u4-solo",
                "attempt_id": heard2["attempt_id"],
                "started_at": heard2["started_at"],
                "band_slot": 0,
                "answered_at": now[0],
                "call": "legal",
                "why_key": "readily-accessible",
                "call_correct": True,
                "why_correct": True,
                "legal_passed": True,
                "item_revision": "rev-u4-1",
            },
            clock=lambda: now[0],
            sync=managed,
        )
        assert client2.get("/api/solos/u4-solo").json()["state"] == "reception_passed"

    with _solo_client(
        run_dir,
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        managed=managed,
    ) as client3:
        after_orphan = client3.get("/api/solos/u4-solo").json()
        assert after_orphan["state"] == "reception_passed"
        assert after_orphan["legs"][0]["called"] is False


def test_f3_r5_events_py_reverted_and_baseline_follower_unchanged(tmp_path, monkeypatch):
    """F3 r5: events.py uses main's buffered text log_event (no ftruncate) and follower is clean."""
    events_src = Path(events_mod.__file__).read_text(encoding="utf-8")
    assert "ftruncate" not in events_src, "events.py still truncates on append failure"
    assert 'open(path, "a", encoding="utf-8")' in events_src

    log_path = tmp_path / "events.jsonl"
    follower = events_mod.EventFollower(log_path, kind="baseline_sample")
    events_mod.log_event(log_path, "baseline_sample", {"db": -40.0}, clock=lambda: 10.0)
    assert [e["payload"]["db"] for e in follower.events()] == [-40.0]

    # Even if fsync fails on a solo_call append, no truncation occurs so the follower never
    # double-counts or skips the next baseline sample.
    def fail_sync(_handle):
        raise OSError("sync failed")

    with monkeypatch.context() as mp:
        mp.setattr(events_mod, "fsync_handle", fail_sync)
        with pytest.raises(OSError, match="sync failed"):
            events_mod.log_event(
                log_path, "solo_call", {"solo_id": "u4-solo"}, clock=lambda: 11.0, sync=True
            )
    assert [e["payload"]["db"] for e in follower.events()] == [-40.0]
    events_mod.log_event(log_path, "baseline_sample", {"db": -39.5}, clock=lambda: 12.0)
    assert [e["payload"]["db"] for e in follower.events()] == [-40.0, -39.5]


def test_f1_r5_parked_lora_send_callback_earns_nothing_while_listening_reopen_credits(
    tmp_path, monkeypatch
):
    """F1 r5: parked LoRa callback from send-opened connection earns nothing; listen reopen does."""
    import re
    import threading
    from types import SimpleNamespace

    from google.protobuf.json_format import MessageToDict
    from meshtastic.protobuf import config_pb2, localonly_pb2, mesh_pb2
    from pubsub import pub

    from sigint101.lora import LoRaListener

    now = [1_764_348_000.0]
    _pin_log_clock(monkeypatch, now)
    LoRaConfig = config_pb2.Config.LoRaConfig
    LOCAL_NODE = 123

    class FakeLoRaRadio:
        def __init__(self, *, tx_enabled=True):
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=LOCAL_NODE)
            cfg = localonly_pb2.LocalConfig()
            cfg.lora.CopyFrom(
                LoRaConfig(region=LoRaConfig.US, modem_preset=LoRaConfig.LONG_TURBO,
                           use_preset=True, tx_enabled=tx_enabled, tx_power=8)
            )
            self.localNode = SimpleNamespace(localConfig=cfg)
            self.isConnected = threading.Event()
            self.isConnected.set()
            self.calls = []
            self.closed = False

        def sendText(self, text, **kwargs):
            self.calls.append((text, kwargs))
            return mesh_pb2.MeshPacket(id=len(self.calls))

        def close(self):
            self.closed = True
            self.isConnected.clear()

        def routing(self, packet_id, reason="NONE", source=LOCAL_NODE):
            routing = mesh_pb2.Routing(error_reason=mesh_pb2.Routing.Error.Value(reason))
            decoded = MessageToDict(mesh_pb2.Routing.FromString(routing.SerializeToString()))
            packet = {
                "from": source, "rxSnr": 2.0,
                "decoded": {"portnum": "ROUTING_APP", "requestId": packet_id, "routing": decoded},
            }
            pub.sendMessage("meshtastic.receive", packet=packet, interface=self)

        def emit_air_text(self, sender_num, text="ping", snr=-4.5):
            packet = {
                "from": sender_num,
                "fromId": f"!{sender_num:08x}",
                "rxSnr": snr,
                "rxRssi": -108,
                "rxTime": int(now[0]),
                "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": text},
            }
            pub.sendMessage("meshtastic.receive", packet=packet, interface=self)

    radios: list[FakeLoRaRadio] = []

    def connect(host, port):
        r = FakeLoRaRadio(tx_enabled=(len(radios) != 2))
        radios.append(r)
        return r

    listener = LoRaListener(connect=connect)
    hook_entered = threading.Event()
    release_hook = threading.Event()
    hook_done = threading.Event()

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: listener,
    ) as client:
        # 1. Pin outbound send behavior unchanged: permit required, fixed text, broadcast ACK.
        page = client.get("/operate/lora").text
        match = re.search(r'data-lora-send-permit="([^"]+)"', page)
        assert match, "rack LoRa page missing send permit"
        headers = {"X-LoRa-Send": match[1]}
        assert client.post("/api/lora/send").status_code == 403
        sent = client.post("/api/lora/send", headers=headers)
        assert sent.status_code == 200
        assert len(radios) == 1
        assert len(radios[0].calls) == 1
        sent_text, sent_kw = radios[0].calls[0]
        assert re.fullmatch(r"SIGINT 101 test [0-9a-f]{4}", sent_text)
        assert sent_kw == {"destinationId": "^all", "wantAck": True, "channelIndex": 0}
        assert listener._run is None, "send-opened LoRa connection must not bind a solo run"
        radios[0].routing(1, "NONE")
        assert listener.send_state()["sends"][-1]["status"] == "repeated"

        # 2. Park a receive callback from send-opened radio[0] AFTER _on_receive's interface check.
        real_hook = listener.on_reception
        park_first = [True]

        def parked_hook(*args, **kwargs):
            if park_first[0]:
                park_first[0] = False
                hook_entered.set()
                assert release_hook.wait(timeout=5.0), "timed out waiting to release LoRa hook"
                try:
                    return real_hook(*args, **kwargs)
                finally:
                    hook_done.set()
            return real_hook(*args, **kwargs)

        listener.on_reception = parked_hook
        rx_thread = threading.Thread(
            target=lambda: radios[0].emit_air_text(0x11223344, "from-send-conn"),
            daemon=True,
        )
        rx_thread.start()
        assert hook_entered.wait(timeout=5.0), "LoRa callback never reached parked hook"

        # 3. Solo Start stops radio[0], then GET /api/lora reopens radio[1] with a new RunRef.
        now[0] += 5.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert radios[0].closed is True
        assert client.get("/api/lora").status_code == 200
        assert len(radios) == 2
        assert listener._run is not None

        # 4. Release parked radio[0] callback: recorded as reception without run_id, NO live credit.
        now[0] += 5.0
        release_hook.set()
        assert hook_done.wait(timeout=5.0), "parked LoRa hook did not finish"
        rx_thread.join(timeout=5.0)
        assert not rx_thread.is_alive()

        receptions = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions) == 1
        assert "run_id" not in receptions[0]["payload"], (
            "unbound LoRa callback borrowed newer connection's run_id"
        )
        assert client.get("/api/solos/u9-solo").json()["state"] == "active", (
            "parked callback from send-opened LoRa connection credited u9-solo live"
        )

    # 5. Restart console (backfill): newly issued attempt requires exact run_id, so still active!
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: LoRaListener(connect=connect),
    ) as client2:
        assert client2.get("/api/solos/u9-solo").json()["state"] == "active", (
            "backfill credited unbound LoRa reception without exact run_id"
        )

        # 6. Current-connection control: GET /api/lora opens radio[2] (with RunRef) -> credits!
        assert client2.get("/api/lora").status_code == 200
        assert len(radios) == 3
        now[0] += 5.0
        radios[2].emit_air_text(0x55667788, "from-listening-conn")
        receptions2 = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions2) == 2
        assert receptions2[1]["payload"].get("run_id")
        assert client2.get("/api/solos/u9-solo").json()["state"] == "reception_passed"

        # Pin outbound tx_enabled=False refusal unchanged on radio[2].
        page2 = client2.get("/operate/lora").text
        match2 = re.search(r'data-lora-send-permit="([^"]+)"', page2)
        assert match2
        assert client2.post(
            "/api/lora/send", headers={"X-LoRa-Send": match2[1]}
        ).status_code == 409

        # 7. Unparked reception on a current send-opened connection (no GET /api/lora reopen)
        # still logs as a reception without run_id and earns no live or backfill solo credit.
        now[0] += 10.0
        assert client2.post("/api/solos/u9-solo/start").status_code == 200
        assert client2.post(
            "/api/lora/send", headers={"X-LoRa-Send": match2[1]}
        ).status_code == 200
        assert len(radios) == 4
        now[0] += 5.0
        radios[3].emit_air_text(0x99aabbcc, "unparked-send-conn")
        receptions3 = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions3) == 3
        assert "run_id" not in receptions3[2]["payload"]
        assert client2.get("/api/solos/u9-solo").json()["state"] == "active"

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: LoRaListener(connect=connect),
    ) as client3:
        assert client3.get("/api/solos/u9-solo").json()["state"] == "active"


# --- 8. Shipped Unit 4 solo (433 MHz sensors, 420-450 MHz US allocation) ---------------------


def test_shipped_solo_catalog_validates_with_audits_required():
    from sigint101.solos import SOLO_AUDITS, SOLOS, validate_solo_catalog

    validate_solo_catalog(SOLOS, SOLO_AUDITS, require_audit=False)
    audited_ids = {rec.solo_id for rec in SOLO_AUDITS.values()}
    audited = tuple(solo for solo in SOLOS if solo.id in audited_ids)
    assert [solo.id for solo in audited] == ["u4-solo", "u5-solo", "u9-solo", "capstone-4-9"]
    validate_solo_catalog(audited, SOLO_AUDITS, require_audit=True)


@pytest.mark.parametrize("unit_id", [4, 5, 9])
def test_shipped_solo_is_visible_on_default_routes(tmp_path, unit_id):
    solo_id = f"u{unit_id}-solo"
    unit_path = f"/unit/{unit_id}"
    hunt_path = f"{unit_path}/solo"
    app = create_app(pack_dir=console.PACK_DIR, data_dir=tmp_path, probe=_absent)
    with TestClient(app) as client:
        unit = client.get(unit_path)
        assert unit.status_code == 200
        assert "data-solo-tile" in unit.text
        assert f'href="{hunt_path}"' in unit.text

        hunt = client.get(hunt_path)
        assert hunt.status_code == 200
        assert "data-solo-start" in hunt.text

        state = client.get(f"/api/solos/{solo_id}")
        assert state.status_code == 200
        assert state.json()["id"] == solo_id
        assert state.json()["state"] == "idle"


def test_shipped_capstone_is_visible_on_default_routes(tmp_path):
    app = create_app(pack_dir=console.PACK_DIR, data_dir=tmp_path, probe=_absent)
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert 'href="/capstone"' in home.text
        assert 'data-solo-id="capstone-4-9"' in home.text
        assert "data-solo-tile" in home.text

        hunt = client.get("/capstone")
        assert hunt.status_code == 200
        assert "data-solo-start" in hunt.text

        state = client.get("/api/solos/capstone-4-9")
        assert state.status_code == 200
        assert state.json()["state"] == "idle"
        assert [leg["slot"] for leg in state.json()["legs"]] == [0, 1, 2]


def test_u4_solo_catalog_validates_single_leg_us_allocation_sources_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Unit 4 solo validates structurally, stays hidden unaudited, and leaks nothing."""
    from sigint101.law import LAW_SECTIONS
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
        score_legal_call,
        solo_is_audited,
        validate_solo_catalog,
    )

    u4 = next((s for s in SOLOS if s.id == "u4-solo"), None)
    assert u4 is not None, "SOLOS must define 'u4-solo' for Unit 4"
    assert u4.unit_id == 4
    assert u4.window_s == 900
    assert len(u4.legs) == 1

    leg = u4.legs[0]
    assert leg.slot == 0
    assert leg.unit_id == 4
    assert leg.instrument == "ism"
    assert leg.instrument not in FORBIDDEN_INSTRUMENTS
    assert leg.instrument != "lora"
    assert leg.band_label == "420\u2013450 MHz"
    assert leg.band_hz == ((420_000_000, 450_000_000),)
    assert leg.hardware_note.strip(), "Unit 4 solo needs a stock-kit hardware note"

    # Leak-free learner-visible hunt fields.
    for field_text in (u4.title, leg.band_label, leg.clue, leg.hardware_note):
        assert find_leaked_words(field_text) == [], field_text

    # An unaudited catalog validates structurally but does not pass the audit gate.
    validate_solo_catalog(SOLOS, {}, require_audit=False)
    assert solo_is_audited(u4, {}) is False

    # Every why option cites a direct official primary source and valid /law section;
    # distractors are distinct true statements of law (supports == ()).
    known_laws = {sec.id for sec in LAW_SECTIONS}
    assert len(leg.why_options) == 3
    supporting = [opt for opt in leg.why_options if "legal" in opt.supports]
    distractors = [opt for opt in leg.why_options if opt.supports == ()]
    assert len(supporting) == 1
    assert len(distractors) == 2
    assert len({opt.cite for opt in leg.why_options}) == 3
    assert {opt.law_section for opt in distractors} == {"part15-eavesdrop", "divulge-605"}
    for opt in leg.why_options:
        assert opt.law_section in known_laws
        assert opt.read_date
        assert "law.cornell.edu" not in opt.source_url
        assert "uscode.house.gov" not in opt.source_url
        assert any(host in opt.source_url for host in ("govinfo.gov", "ecfr.gov"))

    # Qualification: accepts in-band 433.92 MHz ISM stamp; rejects out-of-band or other instruments.
    attempt = {"started_at": 1000.0, "window_s": 900}
    in_band_stamp = {
        "instrument": "ism",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 433_920_000},
    }
    out_of_band_stamp = {
        "instrument": "ism",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 915_000_000},
    }
    wrong_inst_stamp = {
        "instrument": "rds",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 106_500_000},
    }
    assert qualifies_leg(leg, attempt, in_band_stamp) is True
    assert qualifies_leg(leg, attempt, out_of_band_stamp) is False
    assert qualifies_leg(leg, attempt, wrong_inst_stamp) is False

    # The shipped solo stays hidden on the console routes if its audit record is missing.
    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "hidden",
            probe=_absent,
            solo_audits={},
        )
    ) as hidden_client:
        assert "data-solo-tile" not in hidden_client.get("/unit/4").text
        assert hidden_client.get("/unit/4/solo").status_code == 404
        assert hidden_client.get("/api/solos/u4-solo").status_code == 404

    # With a test-only independent audit record, pre-pass payload is leak-free and end-to-end works.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u4.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u4,), test_audits, require_audit=True)

    now = [1_764_400_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    with _solo_client(
        tmp_path / "audited",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u4,),
        solo_audits=test_audits,
        decoder_factory=make_decoder,
    ) as client:
        for state_step in ("idle", "active", "expired"):
            if state_step == "active":
                assert client.post("/api/solos/u4-solo/start").status_code == 200
            elif state_step == "expired":
                now[0] += 1000.0
            payload = client.get("/api/solos/u4-solo").json()
            assert payload["state"] == state_step
            raw = json.dumps(payload)
            for secret in (
                "legal_answers", "ambiguous", "supports", "feedback",
                "allowed", "freq_hz", "rtl_433",
            ):
                assert secret not in raw, (state_step, secret, raw)
            assert find_leaked_words(raw) == [], (state_step, raw)

        hunt_html = client.get("/unit/4/solo").text
        assert "420\u2013450 MHz" in hunt_html
        assert leg.hardware_note in hunt_html
        assert "rtl_433" not in hunt_html

        # Start fresh, hear live 433.92 MHz sensor, and score both right and distractor whys.
        now[0] += 10.0
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["state"] == "reception_passed"
        assert heard["legs"][0]["heard"]["instrument"] == "ism"

        ok = score_legal_call(leg, "legal", supporting[0].key)
        assert ok["legal_passed"] is True
        for dist in distractors:
            miss = score_legal_call(leg, "legal", dist.key)
            assert miss["call_correct"] is True
            assert miss["why_correct"] is False
            assert miss["legal_passed"] is False
            assert miss["cite"] == dist.cite

        r_call = client.post(
            "/api/solos/u4-solo/call",
            json={
                "attempt_id": heard["attempt_id"],
                "started_at": heard["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": supporting[0].key,
            },
        )
        assert r_call.status_code == 200
        assert r_call.json()["state"] == "passed"


def _check_u4_legal_prompt_premise(prompt: str) -> None:
    """Guard Blocker 1: the scored prompt must supply facts supporting 18 USC 2511(2)(g)(i)."""
    assert re.search(
        r"\b(openly\s+documented|openly\s+specified|publicly\s+documented|documented\s+open)\b",
        prompt,
        re.I,
    ), "prompt must supply open/documented framing rather than bare decodability"
    assert re.search(
        r"\b(compatible\s+receivers?|any\s+receiver|general\s+public|readily\s+obtainable)\b",
        prompt,
        re.I,
    ), "prompt must supply the public-accessibility premise for 18 USC 2511(2)(g)(i)"
    assert re.search(r"\bunencrypted\b", prompt, re.I), "prompt must state unencrypted transmission"
    assert re.search(r"\b(environmental|weather)\b", prompt, re.I), (
        "prompt must identify environmental/weather telemetry"
    )


def _check_605_beneficial_use_qualifier(feedback: str) -> None:
    """Guard Note 1: 47 USC 605(a) distractor feedback keeps the statutory beneficial-use scope."""
    assert re.search(r"\bfor\s+(his|one's|their|your)\s+own\s+benefit\b", feedback, re.I), (
        "605(a) feedback must keep the own-benefit qualifier"
    )
    assert re.search(
        r"\bfor\s+the\s+benefit\s+of\s+another\s+not\s+entitled\s+thereto\b",
        feedback,
        re.I,
    ), "605(a) feedback must keep the 'benefit of another not entitled thereto' qualifier"


def test_u4_solo_r2_prompt_supplies_public_accessibility_facts():
    """Round 2 Blocker 1: scored scenario supplies facts supporting 18 USC 2511(2)(g)(i)."""
    from sigint101.solos import SOLOS

    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    leg = u4.legs[0]
    assert leg.ambiguous is False
    _check_u4_legal_prompt_premise(leg.legal_prompt)


def test_u4_solo_r2_605_distractor_keeps_beneficial_use_qualifier():
    """Round 2 Note 1: 47 USC 605(a) feedback retains the statutory beneficial-use qualifier."""
    from sigint101.solos import SOLOS

    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    divulge = next(opt for opt in u4.legs[0].why_options if opt.key == "divulge-605")
    _check_605_beneficial_use_qualifier(divulge.feedback)


def test_u4_solo_r2_supporting_option_has_direct_2510_and_2511_sources():
    """Round 2 Note 2: supporting option carries direct govinfo URLs for both 2511 and 2510."""
    from sigint101.solos import SOLOS, Solo, SoloBandLeg, SoloWhyOption, validate_solo_catalog

    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    leg = u4.legs[0]
    support_opt = next(opt for opt in leg.why_options if opt.key == "readily-accessible")

    urls = support_opt.source_urls
    assert len(urls) >= 2
    assert any("govinfo.gov" in u and "sec2511" in u for u in urls), urls
    assert any("govinfo.gov" in u and "sec2510" in u for u in urls), urls
    for url in urls:
        assert "law.cornell.edu" not in url
        assert "uscode.house.gov" not in url

    # Validator rejects invalid or duplicate extra_source_urls.
    bad_extra = SoloWhyOption(**{**support_opt.__dict__, "extra_source_urls": ("http://bad.example",)})
    bad_leg = SoloBandLeg(**{**leg.__dict__, "why_options": (bad_extra, *leg.why_options[1:])})
    with pytest.raises(ValueError, match="extra_source_urls"):
        validate_solo_catalog((Solo(**{**u4.__dict__, "legs": (bad_leg,)}),), require_audit=False)

    dup_extra = SoloWhyOption(
        **{**support_opt.__dict__, "extra_source_urls": (support_opt.source_url,)}
    )
    dup_leg = SoloBandLeg(**{**leg.__dict__, "why_options": (dup_extra, *leg.why_options[1:])})
    with pytest.raises(ValueError, match="extra_source_urls"):
        validate_solo_catalog((Solo(**{**u4.__dict__, "legs": (dup_leg,)}),), require_audit=False)


# --- 9. Slice 2 (Unit 5): Shipped Unit 5 solo (VHF ACARS, 117.975-137 MHz US allocation) ------


def test_u5_solo_catalog_validates_single_leg_us_allocation_sources_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2 (Unit 5): ACARS solo validates, stays hidden unaudited, and leaks nothing."""
    from sigint101.law import LAW_SECTIONS
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
        score_legal_call,
        solo_is_audited,
        validate_solo_catalog,
    )

    u5 = next((s for s in SOLOS if s.id == "u5-solo"), None)
    assert u5 is not None, "SOLOS must define 'u5-solo' for Unit 5"
    assert u5.unit_id == 5
    assert u5.window_s == 900
    assert len(u5.legs) == 1

    leg = u5.legs[0]
    assert leg.slot == 0
    assert leg.unit_id == 5
    assert leg.instrument == "acars"
    assert leg.instrument not in FORBIDDEN_INSTRUMENTS
    assert leg.band_label == "117.975\u2013137 MHz"
    assert leg.band_hz == ((117_975_000, 137_000_000),)
    assert leg.hardware_note.strip(), "Unit 5 solo needs a stock-kit hardware note"

    # Disjoint from Unit 4's leg for future Slice 3 capstone composition.
    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    assert leg.instrument != u4.legs[0].instrument
    assert leg.band_hz[0][1] < u4.legs[0].band_hz[0][0]

    # Leak-free learner-visible hunt fields.
    for field_text in (u5.title, leg.band_label, leg.clue, leg.hardware_note):
        assert find_leaked_words(field_text) == [], field_text

    # The catalog validates structurally without audits, and Unit 5 requires its own audit.
    validate_solo_catalog(SOLOS, {}, require_audit=False)
    assert solo_is_audited(u5, {}) is False

    # Every why option cites direct official primary source(s) and a valid /law section:
    # one supporting "legal", one supporting "not_sure", and one true-law distractor.
    known_laws = {sec.id for sec in LAW_SECTIONS}
    assert len(leg.why_options) == 3
    legal_whys = [opt for opt in leg.why_options if "legal" in opt.supports]
    not_sure_whys = [opt for opt in leg.why_options if "not_sure" in opt.supports]
    distractors = [opt for opt in leg.why_options if opt.supports == ()]
    assert len(legal_whys) == 1
    assert len(not_sure_whys) == 1
    assert len(distractors) == 1
    assert len({opt.cite for opt in leg.why_options}) == 3
    assert legal_whys[0].law_section == "service-aviation-marine"
    assert not_sure_whys[0].law_section == "service-aviation-marine"
    assert distractors[0].law_section == "divulge-605"
    for opt in leg.why_options:
        assert opt.law_section in known_laws
        assert opt.read_date
        for url in opt.source_urls:
            assert "law.cornell.edu" not in url
            assert "uscode.house.gov" not in url
            assert any(
                host in url for host in ("govinfo.gov", "ecfr.gov", "cdn.ca9.uscourts.gov")
            )

    # Qualification: accepts in-band 131.550 MHz ACARS stamp; rejects out-of-band or other tools.
    attempt = {"started_at": 1000.0, "window_s": 900}
    in_band_stamp = {
        "instrument": "acars",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 131_550_000},
    }
    out_of_band_stamp = {
        "instrument": "acars",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 144_390_000},
    }
    wrong_inst_stamp = {
        "instrument": "adsb",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 1_090_000_000},
    }
    assert qualifies_leg(leg, attempt, in_band_stamp) is True
    assert qualifies_leg(leg, attempt, out_of_band_stamp) is False
    assert qualifies_leg(leg, attempt, wrong_inst_stamp) is False

    # Unit 5 stays hidden when its audit record is absent.
    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "hidden-u5",
            probe=_absent,
            solo_audits={},
        )
    ) as hidden_client:
        assert "data-solo-tile" not in hidden_client.get("/unit/5").text
        assert hidden_client.get("/unit/5/solo").status_code == 404
        assert hidden_client.get("/api/solos/u5-solo").status_code == 404

    # With a test-only independent audit record, pre-pass payload is leak-free and end-to-end works.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u5.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u5,), test_audits, require_audit=True)

    now = [1_764_410_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_acars():
        return AcarsDecoder(
            spawn=lambda freq_hz, dev: Child(
                ["acarsdec", "-o", "4", "-g", "49.6", "-r", str(dev), f"{freq_hz / 1e6:.3f}"],
                said=ACARS_TEXT,
            ),
            **_tools(),
        )

    with _solo_client(
        tmp_path / "audited-u5",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u5,),
        solo_audits=test_audits,
        acars_factory=make_acars,
    ) as client:
        for state_step in ("idle", "active", "expired"):
            if state_step == "active":
                assert client.post("/api/solos/u5-solo/start").status_code == 200
            elif state_step == "expired":
                now[0] += 1000.0
            payload = client.get("/api/solos/u5-solo").json()
            assert payload["state"] == state_step
            raw = json.dumps(payload)
            for secret in (
                "legal_answers", "ambiguous", "supports", "feedback",
                "allowed", "freq_hz", "acarsdec",
            ):
                assert secret not in raw, (state_step, secret, raw)
            assert find_leaked_words(raw) == [], (state_step, raw)

        hunt_html = client.get("/unit/5/solo").text
        assert "117.975\u2013137 MHz" in hunt_html
        assert leg.hardware_note in hunt_html
        assert "acarsdec" not in hunt_html

        # Start fresh, hear live 131.550 MHz ACARS message, and score right and distractor whys.
        now[0] += 10.0
        assert client.post("/api/solos/u5-solo/start").status_code == 200
        assert client.get("/api/acars").status_code == 200
        client.app.state.acars.drain()
        heard = client.get("/api/solos/u5-solo").json()
        assert heard["state"] == "reception_passed"
        assert heard["legs"][0]["heard"]["instrument"] == "acars"

        ok_legal = score_legal_call(leg, "legal", legal_whys[0].key)
        assert ok_legal["legal_passed"] is True
        ok_not_sure = score_legal_call(leg, "not_sure", not_sure_whys[0].key)
        assert ok_not_sure["legal_passed"] is True
        for dist in distractors:
            miss = score_legal_call(leg, "legal", dist.key)
            assert miss["call_correct"] is True
            assert miss["why_correct"] is False
            assert miss["legal_passed"] is False
            assert miss["cite"] == dist.cite

        r_call = client.post(
            "/api/solos/u5-solo/call",
            json={
                "attempt_id": heard["attempt_id"],
                "started_at": heard["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": legal_whys[0].key,
            },
        )
        assert r_call.status_code == 200
        assert r_call.json()["state"] == "passed"


def _check_u5_legal_prompt_facts(prompt: str) -> None:
    """Guard prompt facts: states ACARS facts truthfully without stipulating statutory category."""
    assert re.search(r"\baircraft\b", prompt, re.I), "prompt must state aircraft send the messages"
    assert re.search(r"\bunencrypted\b", prompt, re.I), (
        "prompt must state the transmission is unencrypted"
    )
    assert re.search(r"\bdigital\s+text\b", prompt, re.I), (
        "prompt must describe digital text messages rather than audio"
    )
    assert re.search(r"\baeronautical\b", prompt, re.I) and re.search(
        r"\bVHF\b", prompt, re.I
    ) and re.search(r"\bdata\s+link\b", prompt, re.I), (
        "prompt must identify the aeronautical VHF data link"
    )
    assert re.search(r"\bpassive\w*\b", prompt, re.I), (
        "prompt must state passive reception/decoding only"
    )
    assert re.search(r"\bdivulg\w*\b", prompt, re.I) and re.search(
        r"\buse\b|\busing\b", prompt, re.I
    ) and re.search(r"\b(nothing|without|neither|no)\b", prompt, re.I), (
        "prompt must rule out divulging and beneficial use under 47 USC 605(a)"
    )
    assert re.search(r"\bUS\s+federal\s+law\b", prompt, re.I), (
        "prompt must scope the question to US federal law"
    )
    assert not re.search(r"\bradio\s+(communication|message)s?\b", prompt, re.I), (
        "prompt must not stipulate the disputed Title 18 'radio communication' category"
    )


def _check_u5_passing_feedback_cross_references(
    legal_feedback: str, not_sure_feedback: str
) -> None:
    """Each passing feedback teaches both 2511(2)(g)(ii)(IV) and Joffe/2510(16) readings."""
    assert "2511(2)(g)(ii)(IV)" in legal_feedback
    assert re.search(r"\bnot\s+sure\b", legal_feedback, re.I)
    assert re.search(r"\bJoffe\b", legal_feedback) and "2510(16)" in legal_feedback
    assert re.search(r"\bpredominantly\s+auditory\b", legal_feedback, re.I)

    assert re.search(r"\bJoffe\b", not_sure_feedback) and "2510(16)" in not_sure_feedback
    assert re.search(r"\bpredominantly\s+auditory\b", not_sure_feedback, re.I)
    assert re.search(r"\blegal\b", not_sure_feedback, re.I)
    assert "2511(2)(g)(ii)(IV)" in not_sure_feedback
    assert re.search(r"\baeronautical\b", not_sure_feedback, re.I)


def test_u5_solo_scores_uncertainty_with_both_legal_and_not_sure_passing(tmp_path, monkeypatch):
    """Round 2 blocker fix: u5-solo is ambiguous=True so Legal and Not sure pass with own whys."""
    from sigint101.solos import (
        SOLOS,
        SoloAuditRecord,
        score_legal_call,
        validate_solo_catalog,
    )

    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    leg = u5.legs[0]

    assert leg.ambiguous is True
    assert leg.legal_answers == ("legal",)
    assert leg.item_revision != "rev-u5-1"
    assert len(leg.why_options) <= 3

    legal_why = next(opt for opt in leg.why_options if "legal" in opt.supports)
    not_sure_why = next(opt for opt in leg.why_options if "not_sure" in opt.supports)
    distractor = next(opt for opt in leg.why_options if opt.supports == ())

    # Not sure why cites amended Joffe and 18 USC 2510(16) directly and states the open question.
    assert re.search(r"\bJoffe\b", not_sure_why.cite) and "2510(16)" in not_sure_why.cite
    assert any("cdn.ca9.uscourts.gov" in u for u in not_sure_why.source_urls)
    assert any("govinfo.gov" in u and "sec2510" in u for u in not_sure_why.source_urls)
    assert re.search(r"\bpredominantly\s+auditory\b", not_sure_why.label, re.I)
    assert re.search(r"\bunsettled\b|\bno\s+court\b|\bopen\b", not_sure_why.label, re.I)

    # Prompt states the facts without stipulating 'radio communication', and feedbacks teach both.
    _check_u5_legal_prompt_facts(leg.legal_prompt)
    _check_u5_passing_feedback_cross_references(legal_why.feedback, not_sure_why.feedback)

    # Direct scoring matrix: only matched (call, why) pairs pass.
    assert score_legal_call(leg, "legal", legal_why.key)["legal_passed"] is True
    assert score_legal_call(leg, "not_sure", not_sure_why.key)["legal_passed"] is True

    wrong_why_for_legal = score_legal_call(leg, "legal", not_sure_why.key)
    assert wrong_why_for_legal["call_correct"] is True
    assert wrong_why_for_legal["why_correct"] is False
    assert wrong_why_for_legal["legal_passed"] is False

    wrong_why_for_ns = score_legal_call(leg, "not_sure", legal_why.key)
    assert wrong_why_for_ns["call_correct"] is True
    assert wrong_why_for_ns["why_correct"] is False
    assert wrong_why_for_ns["legal_passed"] is False

    for passing_call in ("legal", "not_sure"):
        dist_res = score_legal_call(leg, passing_call, distractor.key)
        assert dist_res["call_correct"] is True
        assert dist_res["why_correct"] is False
        assert dist_res["legal_passed"] is False

    for opt in leg.why_options:
        ill_res = score_legal_call(leg, "illegal", opt.key)
        assert ill_res["call_correct"] is False
        assert ill_res["legal_passed"] is False

    # End-to-end API flow: both 'legal' and 'not_sure' reach state == 'passed' with their own whys.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u5.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u5,), test_audits, require_audit=True)

    now = [1_764_420_000.0]
    _pin_log_clock(monkeypatch, now)

    def make_acars():
        return AcarsDecoder(
            spawn=lambda freq_hz, dev: Child(
                ["acarsdec", "-o", "4", "-g", "49.6", "-r", str(dev), f"{freq_hz / 1e6:.3f}"],
                said=ACARS_TEXT,
            ),
            **_tools(),
        )

    with _solo_client(
        tmp_path / "u5-ambiguous",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u5,),
        solo_audits=test_audits,
        acars_factory=make_acars,
    ) as client:
        for call, why_key in (("not_sure", not_sure_why.key), ("legal", legal_why.key)):
            now[0] += 10.0
            assert client.post("/api/solos/u5-solo/start").status_code == 200
            assert client.get("/api/acars").status_code == 200
            client.app.state.acars.drain()
            heard = client.get("/api/solos/u5-solo").json()
            assert heard["state"] == "reception_passed"
            r_call = client.post(
                "/api/solos/u5-solo/call",
                json={
                    "attempt_id": heard["attempt_id"],
                    "started_at": heard["started_at"],
                    "band_slot": 0,
                    "call": call,
                    "why_key": why_key,
                },
            )
            assert r_call.status_code == 200
            body = r_call.json()
            assert body["state"] == "passed"
            assert body["legs"][0]["call_result"]["legal_passed"] is True


def test_u5_solo_prompt_supplies_aeronautical_and_passive_premises():
    """Unit 5 solo prompt states factual ACARS premises without stipulating statutory category."""
    from sigint101.solos import SOLOS

    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    leg = u5.legs[0]
    assert leg.ambiguous is True
    _check_u5_legal_prompt_facts(leg.legal_prompt)


def test_u5_solo_distractor_keeps_605_unauthorized_and_beneficial_use_qualifiers():
    """Unit 5 distractor keeps 47 USC 605(a)'s unauthorized and beneficial-use qualifiers."""
    from sigint101.solos import SOLOS

    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    leg = u5.legs[0]
    divulge = next(opt for opt in leg.why_options if opt.key == "divulge-605")
    assert divulge.supports == ()
    assert re.search(r"\bunauthorized\b", divulge.label, re.I)
    assert re.search(r"\bunauthorized\b", divulge.feedback, re.I)
    _check_605_beneficial_use_qualifier(divulge.feedback)
    assert re.search(r"\bnon-distress\b|\bdistress\b", divulge.feedback, re.I)
    for opt in leg.why_options:
        for text in (opt.label, opt.feedback):
            if "605(a)" in text:
                assert re.search(r"\bunauthorized\b", text, re.I), text


# --- 10. Slice 2 (Unit 9): Shipped Unit 9 solo (LoRa default channel, published AES key) -----


_U9_PRECEDENT_CLAIM_RE = re.compile(
    r"\b("
    r"no\s+court\b|"
    r"never\s+(been\s+)?(decided|ruled|tested|adjudicated)\b|"
    r"not\s+(been\s+)?(decided|adjudicated)\s+by\s+(any\s+)?court\b|"
    r"untested\b|"
    r"no\s+(reported\s+)?(case|ruling|decision|opinion|precedent)\b|"
    r"without\s+precedent\b"
    r")",
    re.I,
)


def _check_u9_legal_prompt_facts(prompt: str) -> None:
    """Guard prompt facts: stated scenario with every mesh/consent/purpose fact; no category."""
    assert re.search(r"\b(suppose|assume|imagine)\b", prompt, re.I), (
        "prompt must frame the legal facts as a stated scenario (LoRa stamp does not prove text)"
    )
    assert re.search(r"\bPart\s+15\b", prompt, re.I), (
        "prompt must establish Part 15 operation so 47 CFR 15.9 is grounded in the facts"
    )
    assert re.search(r"\bdefault[- ]channel\b", prompt, re.I), (
        "prompt must state traffic is on the mesh's default channel"
    )
    assert re.search(r"\b(digital\s+)?text\b", prompt, re.I), (
        "prompt must describe text rather than audio"
    )
    assert re.search(r"\bAES\b", prompt) and re.search(r"\bpublished\b", prompt, re.I), (
        "prompt must state AES encryption with a published key"
    )
    assert re.search(
        r"\b(any\s+(stock\s+)?node\s+decodes|any\s+node\s+can\s+decode|stock\s+nodes?\s+decode)\b",
        prompt,
        re.I,
    ), "prompt must state the system configuration fact that any node decodes the default key"
    assert re.search(r"\b(not\s+a\s+party|non-party|third\s+party)\b", prompt, re.I), (
        "prompt must state you are not a party to the conversation (18 USC 2511(2)(d))"
    )
    assert re.search(
        r"\b(no\s+(one\s+)?consent\w*|nobody\s+consent\w*|without\s+consent)\b",
        prompt,
        re.I,
    ), "prompt must state nobody consented (18 USC 2511(2)(d), 47 CFR 15.9)"
    assert re.search(
        r"\b(purpose\s+(is\s+)?(not\s+stated|unstated)|unstated\s+purpose)\b",
        prompt,
        re.I,
    ), "prompt must leave the sender's purpose unstated (18 USC 2511(2)(g)(ii)(I))"
    assert re.search(r"\bpassive\w*\b", prompt, re.I), (
        "prompt must state passive reception/decoding only"
    )
    assert re.search(r"\bdivulg\w*\b", prompt, re.I) and re.search(
        r"\buse\b|\busing\b", prompt, re.I
    ) and re.search(r"\b(nothing|without|neither|no)\b", prompt, re.I), (
        "prompt must rule out divulging and beneficial use under 47 USC 605(a)"
    )
    assert re.search(r"\bUS\s+federal\s+law\b", prompt, re.I), (
        "prompt must scope the question to US federal law"
    )
    assert not re.search(r"\bradio\s+(communication|message)s?\b", prompt, re.I), (
        "prompt must not stipulate the disputed Title 18 'radio communication' category"
    )
    assert not re.search(r"\belectronic\s+communications?\b", prompt, re.I), (
        "prompt must not stipulate a Title 18 statutory category"
    )
    assert not re.search(r"\breadily\s+accessible\b", prompt, re.I), (
        "prompt must not stipulate the legal conclusion 'readily accessible'"
    )
    assert not re.search(r"\bprivate\s+conversations?\b", prompt, re.I), (
        "prompt must not stipulate the 47 CFR 15.9 'private conversation' category"
    )


_U9_UNCONDITIONAL_NO_PUBLIC_USE_RE = re.compile(
    r"\b(?:is|was|are|were)\s+not\s+(?:sent\s+)?for\s+(?:the\s+)?(?:use\s+of\s+the\s+)?(?:general\s+)?public\b",
    re.I,
)


def _check_u9_legal_why_claim(label: str, feedback: str) -> None:
    """Legal why attaches 'readily accessible' to this communication and separates 47 CFR 15.9."""
    _system_attached = re.compile(
        r"\bsystem\s+(is\s+)?configured\s+(as|to\s+be)\s+readily\s+accessible\b",
        re.I,
    )
    for text in (label, feedback):
        assert not _U9_PRECEDENT_CLAIM_RE.search(text), (
            f"Legal why/feedback must not assert unsupported claims about precedent: {text!r}"
        )
        assert "2511(2)(g)(i)" in text
        assert re.search(r"\bWiretap\s+Act\b", text, re.I) and re.search(
            r"\breading\b", text, re.I
        ), f"must label 2511(2)(g)(i) as a reading of the Wiretap Act exception: {text!r}"
        assert re.search(
            r"\b(this\s+(communication|message|text)|such\s+(electronic\s+)?communication)\b"
            r".{0,40}\breadily\s+accessible\s+to\s+the\s+general\s+public\b",
            text,
            re.I,
        ), f"must attach 'readily accessible to the general public' to this communication: {text!r}"
        assert not _system_attached.search(text), (
            f"must not attach 'readily accessible' to the system instead of the message: {text!r}"
        )

    assert "15.9" in feedback and re.search(r"\bseparate\b", feedback, re.I), (
        "Legal feedback must treat 47 CFR 15.9 as a separate question"
    )
    assert re.search(r"\bconditional\b.{0,20}\bnot\s+legal\b", feedback, re.I), (
        f"Legal feedback must name the conditional Not legal reading: {feedback!r}"
    )
    assert re.search(r"\bnot\s+sure\b", feedback, re.I), (
        f"Legal feedback must name the Not sure reading: {feedback!r}"
    )
    assert "2510(16)(A)" in feedback and "2511(1)(a)" in feedback
    assert re.search(r"\bJoffe\b", feedback)


def _check_u9_illegal_why_claim(label: str, feedback: str) -> None:
    """Conditional Not legal why: radio, 2510(16)(A), no 2511(2)(g)(i)/(2)(d)/(2)(g)(ii)(I)."""
    for text in (label, feedback):
        assert not _U9_PRECEDENT_CLAIM_RE.search(text), (
            f"Not legal why/feedback must not assert precedent claims: {text!r}"
        )
        assert not _U9_UNCONDITIONAL_NO_PUBLIC_USE_RE.search(text), (
            f"Not legal why/feedback must not claim public use is disproved: {text!r}"
        )
        assert re.search(r"\bif\b", text, re.I), (
            f"Not legal why/feedback must be expressly conditional ('if'): {text!r}"
        )
        assert re.search(r"\b(can|may)\s+apply\b", text, re.I), (
            f"Not legal why/feedback must stay conditional ('can apply'): {text!r}"
        )
        assert re.search(r"\bstatutory\s+radio\b", text, re.I), (
            f"Not legal why/feedback must state the statutory radio condition: {text!r}"
        )
        assert re.search(r"\bpublished-key\s+AES\b|\bpublished\b.*\bAES\b", text, re.I), (
            f"Not legal why/feedback must name published-key AES: {text!r}"
        )
        assert re.search(r"\bencrypted\b", text, re.I), (
            f"Not legal why/feedback must state the encryption condition: {text!r}"
        )
        assert "2510(16)(A)" in text
        assert "2511(2)(g)(i)" in text
        assert re.search(
            r"\b(no|removes?|drops?|excludes?|bars?|doesn't\s+apply|does\s+not\s+apply)\b",
            text,
            re.I,
        ), f"must state 2511(2)(g)(i) does not apply: {text!r}"
        assert "2511(1)(a)" in text
        assert re.search(r"\bconsent\w*\b", text, re.I), (
            f"Not legal why/feedback must address the consent condition: {text!r}"
        )
        assert re.search(
            r"\b(use\s+of\s+the\s+general\s+public|general[- ]public\s+use|"
            r"public[- ]use|public\s+use)\b",
            text,
            re.I,
        ), f"Not legal why/feedback must address the public-use condition: {text!r}"
        assert re.search(r"\b(shown|established)\b", text, re.I), (
            f"Not legal why/feedback must frame unshown exceptions carefully: {text!r}"
        )

    assert re.search(r"\bstatutory\s+radio\s+communication\b", feedback, re.I), (
        f"feedback must name 'statutory radio communication': {feedback!r}"
    )
    assert re.search(r"\bscrambled\s+or\s+encrypted\b", feedback, re.I), (
        f"feedback must name 'scrambled or encrypted': {feedback!r}"
    )
    assert "2511(2)(d)" in feedback and re.search(r"\bparty\b", feedback, re.I), (
        f"feedback must cite 2511(2)(d) and non-party/no-consent: {feedback!r}"
    )
    assert "2511(2)(g)(ii)(I)" in feedback and re.search(
        r"\b(not\s+shown|isn't\s+shown|no\b.{0,50}\bshown)\b", feedback, re.I
    ), f"feedback must cite 2511(2)(g)(ii)(I) as not shown: {feedback!r}"
    assert re.search(r"\buse\s+of\s+the\s+general\s+public\b", feedback, re.I), (
        f"feedback must name 'use of the general public': {feedback!r}"
    )
    assert re.search(r"\blegal\b", feedback, re.I), (
        f"feedback must name the Legal reading: {feedback!r}"
    )
    assert re.search(r"\bnot\s+sure\b", feedback, re.I), (
        f"feedback must name the Not sure reading: {feedback!r}"
    )


def _check_u9_not_sure_why_claim(label: str, feedback: str) -> None:
    """Not sure why drops precedent claims, applies questions to message, and scopes Joffe/15.9."""
    for text in (label, feedback):
        assert not _U9_PRECEDENT_CLAIM_RE.search(text), (
            f"Not sure why/feedback must not assert unsupported claims about precedent: {text!r}"
        )

    assert re.search(r"\bthis\s+(message|communication|text)\b", label, re.I), (
        "Not sure chip must apply the radio and privacy questions to this message"
    )
    assert "2510(16)(A)" in label
    assert re.search(r"\bJoffe\b", label)
    assert "15.9" in label and re.search(r"\bprivate\s+conversation\b", label, re.I)

    assert re.search(r"\bJoffe\b", feedback) and re.search(r"\bWi-Fi\s+payloads?\b", feedback, re.I)
    assert "2510(16)" in feedback and "2510(16)(A)" in feedback
    assert re.search(r"\binference\b|\banalogy\b", feedback, re.I)
    assert "15.9" in feedback and re.search(r"\bPart\s+15\b", feedback, re.I)
    assert re.search(r"\boverhear\w*\b", feedback, re.I)
    assert re.search(r"\bprivate\s+conversation\b", feedback, re.I)
    assert re.search(r"\blegal\b", feedback, re.I) and "2511(2)(g)(i)" in feedback
    assert re.search(r"\bconditional\b.{0,20}\bnot\s+legal\b", feedback, re.I), (
        f"Not sure feedback must name the conditional Not legal reading: {feedback!r}"
    )


def test_u9_solo_catalog_validates_lora_no_freq_sources_no_leaks_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2 (Unit 9): LoRa solo validates with band_hz=(), stays hidden, and leaks nothing."""
    from sigint101.law import LAW_SECTIONS
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        NO_FREQ_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
        solo_is_audited,
        validate_solo_catalog,
    )
    from sigint101.units import get_unit

    u9 = next((s for s in SOLOS if s.id == "u9-solo"), None)
    assert u9 is not None, "SOLOS must define 'u9-solo' for Unit 9"
    assert u9.unit_id == 9
    assert u9.window_s == 900
    assert len(u9.legs) == 1

    leg = u9.legs[0]
    assert leg.slot == 0
    assert leg.unit_id == 9
    assert leg.instrument == "lora"
    assert leg.instrument in NO_FREQ_INSTRUMENTS
    assert leg.instrument not in FORBIDDEN_INSTRUMENTS
    assert leg.band_hz == ()
    assert leg.band_label == "902\u2013928 MHz"
    assert leg.item_revision == "rev-u9-4"
    assert re.search(r"\bsecond\s+mesh\s+node\b", leg.hardware_note, re.I), leg.hardware_note

    # Disjoint from Units 4 and 5 for future Slice 3 capstone composition.
    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    assert leg.instrument not in {u4.legs[0].instrument, u5.legs[0].instrument}

    # Hunt fields leak no instrument, tool, or mesh software name (Unit 9's own title is Mesh).
    assert get_unit(9).title == "Mesh"
    for field_text in (u9.title, leg.band_label, leg.clue, leg.hardware_note):
        assert find_leaked_words(field_text) == [], field_text
        for forbidden in ("meshtastic", "meshtasticd", "lora"):
            assert not re.search(rf"\b{forbidden}\b", field_text, re.I), (forbidden, field_text)

    # An unaudited catalog validates structurally but does not pass the audit gate.
    validate_solo_catalog(SOLOS, {}, require_audit=False)
    assert solo_is_audited(u9, {}) is False

    # Every why option cites direct official primary source(s) and points to mesh-encryption.
    known_laws = {sec.id for sec in LAW_SECTIONS}
    assert len(leg.why_options) == 3
    legal_whys = [opt for opt in leg.why_options if "legal" in opt.supports]
    illegal_whys = [opt for opt in leg.why_options if "illegal" in opt.supports]
    not_sure_whys = [opt for opt in leg.why_options if "not_sure" in opt.supports]
    assert len(legal_whys) == 1
    assert len(illegal_whys) == 1
    assert len(not_sure_whys) == 1
    assert len({opt.cite for opt in leg.why_options}) == 3
    for opt in leg.why_options:
        assert opt.law_section == "mesh-encryption"
        assert opt.law_section in known_laws
        assert opt.read_date
        for url in opt.source_urls:
            assert "law.cornell.edu" not in url
            assert "uscode.house.gov" not in url
            assert any(
                host in url for host in ("govinfo.gov", "ecfr.gov", "cdn.ca9.uscourts.gov")
            )

    # Qualification: accepts LoRa stamp with freq_hz=None; rejects numeric freq_hz or other tools.
    attempt = {"started_at": 1000.0, "window_s": 900}
    lora_stamp = {
        "instrument": "lora",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": None, "radio": {"kind": "meshtasticd", "host": "localhost:4403"}},
    }
    freq_stamp = {
        "instrument": "lora",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 906_875_000},
    }
    wrong_inst_stamp = {
        "instrument": "ism",
        "first_ts": 1010.0,
        "provenance": {"freq_hz": 433_920_000},
    }
    assert qualifies_leg(leg, attempt, lora_stamp) is True
    assert qualifies_leg(leg, attempt, freq_stamp) is False
    assert qualifies_leg(leg, attempt, wrong_inst_stamp) is False

    # The audit gate hides Unit 9 on every solo route when the audit is absent.
    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "hidden-u9",
            probe=_absent,
            solo_audits={},
        )
    ) as hidden_client:
        assert "data-solo-tile" not in hidden_client.get("/unit/9").text
        assert hidden_client.get("/unit/9/solo").status_code == 404
        assert hidden_client.get("/api/solos/u9-solo").status_code == 404

    # With a test-only independent audit record, pre-pass payload and hunt HTML leak nothing.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u9.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u9,), test_audits, require_audit=True)

    now = [1_764_430_000.0]
    _pin_log_clock(monkeypatch, now)
    stub_lora = _StubLora()

    with _solo_client(
        tmp_path / "audited-u9",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u9,),
        solo_audits=test_audits,
        lora_factory=lambda: stub_lora,
    ) as client:
        for state_step in ("idle", "active", "expired"):
            if state_step == "active":
                assert client.post("/api/solos/u9-solo/start").status_code == 200
            elif state_step == "expired":
                now[0] += 1000.0
            payload = client.get("/api/solos/u9-solo").json()
            assert payload["state"] == state_step
            raw = json.dumps(payload)
            for secret in (
                "legal_answers", "ambiguous", "supports", "feedback",
                "allowed", "freq_hz", "meshtasticd", "meshtastic",
            ):
                assert secret not in raw.lower(), (state_step, secret, raw)
            assert find_leaked_words(raw) == [], (state_step, raw)

        hunt_html = client.get("/unit/9/solo").text
        assert "902\u2013928 MHz" in hunt_html
        assert leg.hardware_note in hunt_html
        for forbidden in ("meshtastic", "meshtasticd", "lora"):
            assert not re.search(rf"\b{forbidden}\b", hunt_html, re.I), (forbidden, hunt_html)


def test_u9_solo_scoring_matrix_passes_exact_three_call_why_pairs(
    tmp_path, monkeypatch
):
    """Unit 9 (rev-u9-4): Legal, conditional Not legal, and Not sure pass only with own reason."""
    from sigint101.solos import (
        LEGAL_CALLS,
        SOLOS,
        SoloAuditRecord,
        score_legal_call,
        validate_solo_catalog,
    )

    u9 = next(s for s in SOLOS if s.id == "u9-solo")
    leg = u9.legs[0]

    assert leg.ambiguous is True
    assert leg.legal_answers == ("legal", "illegal")
    assert len(leg.why_options) == 3

    by_key = {opt.key: opt for opt in leg.why_options}
    legal_why = by_key["readily-accessible-channel"]
    encrypted_why = by_key["encrypted-radio-wiretap"]
    open_why = by_key["published-key-open"]
    assert legal_why.supports == ("legal",)
    assert encrypted_why.supports == ("illegal",)
    assert open_why.supports == ("not_sure",)

    # Each why option carries its own primary sources.
    assert "2511(2)(g)(i)" in legal_why.cite
    assert any("govinfo.gov" in u and "sec2511" in u for u in legal_why.source_urls)

    assert "2511(1)(a)" in encrypted_why.cite and "2510(16)(A)" in encrypted_why.cite
    assert "2511(2)(d)" in encrypted_why.cite and "2511(2)(g)(ii)(I)" in encrypted_why.cite
    assert any("govinfo.gov" in u and "sec2511" in u for u in encrypted_why.source_urls)
    assert any("govinfo.gov" in u and "sec2510" in u for u in encrypted_why.source_urls)

    assert "2510(16)(A)" in open_why.cite
    assert re.search(r"\bJoffe\b", open_why.cite)
    assert "15.9" in open_why.cite
    assert any("govinfo.gov" in u and "sec2510" in u for u in open_why.source_urls)
    assert any("cdn.ca9.uscourts.gov" in u for u in open_why.source_urls)
    assert any("ecfr.gov" in u and "section-15.9" in u for u in open_why.source_urls)

    # Prompt gives stated-scenario premises; all three whys satisfy rev-u9-4 legal-precision rules.
    _check_u9_legal_prompt_facts(leg.legal_prompt)
    _check_u9_legal_why_claim(legal_why.label, legal_why.feedback)
    _check_u9_illegal_why_claim(encrypted_why.label, encrypted_why.feedback)
    _check_u9_not_sure_why_claim(open_why.label, open_why.feedback)

    # Exhaustive 4x3 scoring matrix over every (call, why_option) pair.
    expected_passing = {
        ("legal", legal_why.key),
        ("illegal", encrypted_why.key),
        ("not_sure", open_why.key),
    }
    for call in LEGAL_CALLS:
        for opt in leg.why_options:
            res = score_legal_call(leg, call, opt.key)
            should_pass = (call, opt.key) in expected_passing
            assert res["legal_passed"] is should_pass, (call, opt.key, res)
            assert res["call_correct"] is (call in ("legal", "illegal", "not_sure")), (
                call,
                opt.key,
                res,
            )
            assert res["why_correct"] is should_pass, (call, opt.key, res)

    # End-to-end API flow: live LoRa packet unlocks Step A; matching pairs pass, crossed miss.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u9.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u9,), test_audits, require_audit=True)

    now = [1_764_440_000.0]
    _pin_log_clock(monkeypatch, now)
    stub_lora = _StubLora()

    with _solo_client(
        tmp_path / "u9-three-readings",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u9,),
        solo_audits=test_audits,
        lora_factory=lambda: stub_lora,
    ) as client:
        for call, why_key, expected_state, expected_pass in (
            ("not_sure", open_why.key, "passed", True),
            ("legal", legal_why.key, "passed", True),
            ("illegal", encrypted_why.key, "passed", True),
            ("not_sure", encrypted_why.key, "call_missed", False),
            ("illegal", open_why.key, "call_missed", False),
        ):
            now[0] += 10.0
            assert client.post("/api/solos/u9-solo/start").status_code == 200
            assert client.get("/api/lora").status_code == 200
            now[0] += 5.0
            stub_lora.emit("!11223344")
            heard = client.get("/api/solos/u9-solo").json()
            assert heard["state"] == "reception_passed"
            assert heard["legs"][0]["heard"]["instrument"] == "lora"
            r_call = client.post(
                "/api/solos/u9-solo/call",
                json={
                    "attempt_id": heard["attempt_id"],
                    "started_at": heard["started_at"],
                    "band_slot": 0,
                    "call": call,
                    "why_key": why_key,
                },
            )
            assert r_call.status_code == 200
            body = r_call.json()
            assert body["state"] == expected_state
            assert body["legs"][0]["call_result"]["legal_passed"] is expected_pass


def test_u9_solo_prompt_supplies_mesh_and_passive_premises():
    """Unit 9 solo prompt frames a stated scenario with every keyed fact and no category."""
    from sigint101.solos import SOLOS

    u9 = next(s for s in SOLOS if s.id == "u9-solo")
    leg = u9.legs[0]
    assert leg.ambiguous is True
    assert leg.item_revision == "rev-u9-4"
    _check_u9_legal_prompt_facts(leg.legal_prompt)


def test_u9_solo_and_capstone_accept_conditional_illegal_and_exact_three_pairs():
    """rev-u9-4: illegal passes only with encrypted-radio-wiretap on u9-solo and capstone leg 2."""
    from sigint101.solos import (
        LEGAL_CALLS,
        MAX_FEEDBACK_CHARS,
        MAX_WHY_LABEL_CHARS,
        SOLOS,
        score_legal_call,
    )

    u9_leg = next(s for s in SOLOS if s.id == "u9-solo").legs[0]
    cap_leg = next(s for s in SOLOS if s.id == "capstone-4-9").legs[2]

    expected_passing = {
        ("legal", "readily-accessible-channel"),
        ("illegal", "encrypted-radio-wiretap"),
        ("not_sure", "published-key-open"),
    }

    for leg in (u9_leg, cap_leg):
        illegal_res = score_legal_call(leg, "illegal", "encrypted-radio-wiretap")
        assert illegal_res["legal_passed"] is True, (
            f"{leg.audit_id} must pass 'illegal' with encrypted-radio-wiretap: {illegal_res}"
        )
        assert illegal_res["call_correct"] is True
        assert illegal_res["why_correct"] is True
        assert leg.legal_answers == ("legal", "illegal")
        assert leg.ambiguous is True
        assert leg.item_revision == "rev-u9-4"

        for call in LEGAL_CALLS:
            for opt in leg.why_options:
                res = score_legal_call(leg, call, opt.key)
                should_pass = (call, opt.key) in expected_passing
                assert res["legal_passed"] is should_pass, (
                    leg.audit_id,
                    call,
                    opt.key,
                    res,
                )
                assert res["why_correct"] is should_pass, (
                    leg.audit_id,
                    call,
                    opt.key,
                    res,
                )

    by_key = {opt.key: opt for opt in u9_leg.why_options}
    for opt in u9_leg.why_options:
        assert len(opt.label) <= MAX_WHY_LABEL_CHARS, (opt.key, len(opt.label))
        assert len(opt.feedback) <= MAX_FEEDBACK_CHARS, (opt.key, len(opt.feedback))
    _check_u9_legal_why_claim(
        by_key["readily-accessible-channel"].label,
        by_key["readily-accessible-channel"].feedback,
    )
    _check_u9_illegal_why_claim(
        by_key["encrypted-radio-wiretap"].label,
        by_key["encrypted-radio-wiretap"].feedback,
    )
    _check_u9_not_sure_why_claim(
        by_key["published-key-open"].label,
        by_key["published-key-open"].feedback,
    )


# --- Round 7 tests: Sonnet safety review Fix 1 and Nits 2-4 ---------------------------------


def test_r7_fix1_busy_lora_send_refuses_solo_start_409_and_stop_unavailable_returns_503(
    tmp_path, monkeypatch
):
    """Fix 1: pending LoRa send returns 409 before stand-down; stop LoRaUnavailable -> 503."""
    import re
    import threading
    from types import SimpleNamespace

    from google.protobuf.json_format import MessageToDict
    from meshtastic.protobuf import config_pb2, localonly_pb2, mesh_pb2
    from pubsub import pub

    from sigint101.lora import LoRaListener, LoRaUnavailable

    now = [1_764_350_000.0]
    _pin_log_clock(monkeypatch, now)
    LoRaConfig = config_pb2.Config.LoRaConfig
    LOCAL_NODE = 321

    send_entered = threading.Event()
    release_send = threading.Event()
    park_next_send = [True]

    class BlockingSendRadio:
        def __init__(self):
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=LOCAL_NODE)
            cfg = localonly_pb2.LocalConfig()
            cfg.lora.CopyFrom(
                LoRaConfig(
                    region=LoRaConfig.US,
                    modem_preset=LoRaConfig.LONG_TURBO,
                    use_preset=True,
                    tx_enabled=True,
                    tx_power=8,
                )
            )
            self.localNode = SimpleNamespace(localConfig=cfg)
            self.isConnected = threading.Event()
            self.isConnected.set()
            self.calls = []
            self.closed = False

        def sendText(self, text, **kwargs):
            self.calls.append((text, kwargs))
            if park_next_send[0]:
                park_next_send[0] = False
                send_entered.set()
                assert release_send.wait(timeout=5.0), "timed out waiting to release sendText"
            return mesh_pb2.MeshPacket(id=len(self.calls))

        def close(self):
            self.closed = True
            self.isConnected.clear()

        def routing(self, packet_id, reason="NONE", source=LOCAL_NODE):
            routing = mesh_pb2.Routing(error_reason=mesh_pb2.Routing.Error.Value(reason))
            decoded = MessageToDict(mesh_pb2.Routing.FromString(routing.SerializeToString()))
            packet = {
                "from": source,
                "rxSnr": 2.0,
                "decoded": {"portnum": "ROUTING_APP", "requestId": packet_id, "routing": decoded},
            }
            pub.sendMessage("meshtastic.receive", packet=packet, interface=self)

    radios: list[BlockingSendRadio] = []

    def connect(host, port):
        r = BlockingSendRadio()
        radios.append(r)
        return r

    children: list = []

    def make_decoder():
        def spawn(cmd):
            ch = Child(cmd, said="")
            children.append(ch)
            return ch

        return Decoder(spawn=spawn, **_tools())

    listener = LoRaListener(connect=connect)
    monkeypatch.setattr("sigint101.lora.OPERATION_WAIT_S", 0.2)

    with _solo_client(
        tmp_path / "busy",
        clock=lambda: now[0],
        probe=_present,
        decoder_factory=make_decoder,
        lora_factory=lambda: listener,
    ) as client:
        page = client.get("/operate/lora").text
        match = re.search(r'data-lora-send-permit="([^"]+)"', page)
        assert match
        headers = {"X-LoRa-Send": match[1]}

        # Start an SDR decoder so we can prove NOTHING is stood down on 409!
        assert client.get("/api/decode").status_code == 200
        assert len(children) == 1 and children[0].poll() is None

        # (A) In-flight send holding _operation: solo_start returns 409 BEFORE stand-down!
        send_resp: list = []
        t = threading.Thread(
            target=lambda: send_resp.append(client.post("/api/lora/send", headers=headers)),
            daemon=True,
        )
        t.start()
        assert send_entered.wait(timeout=5.0), "sendText never entered"

        try:
            r_busy = client.post("/api/solos/u4-solo/start")
        finally:
            release_send.set()
            t.join(timeout=5.0)
        assert not t.is_alive()

        assert r_busy.status_code == 409, r_busy.text
        assert "LoRa send" in (r_busy.json().get("error") or "")
        assert children[0].poll() is None, "SDR decoder was stood down despite busy LoRa send"
        assert client.app.state.decoder.running is True
        assert radios[0].closed is False
        assert client.app.state.progress.attempt(console.SOLO_KIND, "u4-solo")["attempt"] is None

        # The in-flight send completed its handoff and is now awaiting its radio ACK ("handed").
        assert len(send_resp) == 1 and send_resp[0].status_code == 200
        assert listener.send_state()["sends"][-1]["status"] == "handed"

        # (B) Handed send still awaiting ACK on the live connection -> also 409 before stand-down!
        r_pending = client.post("/api/solos/u4-solo/start")
        assert r_pending.status_code == 409, r_pending.text
        assert "LoRa send" in (r_pending.json().get("error") or "")
        assert children[0].poll() is None
        assert radios[0].closed is False
        assert client.app.state.progress.attempt(console.SOLO_KIND, "u4-solo")["attempt"] is None

        # Once the send settles normally, solo_start succeeds cleanly.
        radios[0].routing(1, "NONE")
        assert listener.send_state()["sends"][-1]["status"] == "repeated"
        r_ok = client.post("/api/solos/u4-solo/start")
        assert r_ok.status_code == 200
        assert children[0].poll() is not None
        assert radios[0].closed is True

    # (C) LoRaUnavailable raised by stop() turns into SoloStandDownError (503, never bare 500).
    class _FailingStopLora(_StubLora):
        def stop(self):
            raise LoRaUnavailable("meshtasticd stop timed out")

    bad_lora = _FailingStopLora()
    bad_lora.running = True
    with _solo_client(
        tmp_path / "stop_err",
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: bad_lora,
    ) as client_err:
        r_err = client_err.post("/api/solos/u4-solo/start")
        assert r_err.status_code == 503, r_err.text
        assert "meshtasticd stop timed out" in (r_err.json().get("error") or "")
        assert client_err.app.state.progress.attempt(
            console.SOLO_KIND, "u4-solo"
        )["attempt"] is None


def test_r7_nit2_second_lifespan_mints_fresh_boot_id_and_drops_unused_order_dicts(
    tmp_path, monkeypatch
):
    """Nit 2: initialize_console_state mints fresh boot_id on rx_order reset; drops dead dicts."""
    now = [1_764_351_000.0]
    _pin_log_clock(monkeypatch, now)
    solos, audits = _sample_solos_and_audits()
    app = create_app(
        pack_dir=FIXTURE_PACKS,
        data_dir=tmp_path,
        probe=_present,
        clock=lambda: now[0],
        solos=solos,
        solo_audits=audits,
    )
    with TestClient(app) as c1:
        boot_1 = app.state.boot_id
        assert not hasattr(app.state, "rx_start_order")
        assert not hasattr(app.state, "attempt_start_order")
        assert c1.post("/api/solos/u4-solo/start").status_code == 200
        assert app.state.rx_order > 0

    with TestClient(app):
        boot_2 = app.state.boot_id
        assert boot_2 != boot_1, "second lifespan reset rx_order without minting a fresh boot_id"
        assert app.state.rx_order == 0
        assert not hasattr(app.state, "rx_start_order")
        assert not hasattr(app.state, "attempt_start_order")


def test_r7_nit3_cross_boot_reception_token_qualifies_live_and_backfill(tmp_path, monkeypatch):
    """Nit 3: a reception token from a different boot qualifies (even with smaller rx_order)."""
    now = [1_764_352_000.0]
    _pin_log_clock(monkeypatch, now)
    solos, audits = _sample_solos_and_audits()

    def make_decoder():
        return Decoder(spawn=lambda cmd: Child(cmd, said=RTL433_ASK), **_tools())

    app = create_app(
        pack_dir=FIXTURE_PACKS,
        data_dir=tmp_path,
        probe=_present,
        clock=lambda: now[0],
        decoder_factory=make_decoder,
        solos=solos,
        solo_audits=audits,
    )
    # Boot 1: advance rx_order via two starts so attempt_order > 1.
    with TestClient(app) as c1:
        boot_1 = app.state.boot_id
        assert c1.post("/api/solos/u4-solo/start").status_code == 200
        now[0] += 2.0
        assert c1.post("/api/solos/u4-solo/start").status_code == 200
        att = app.state.progress.attempt(console.SOLO_KIND, "u4-solo")["attempt"]
        assert att["boot_id"] == boot_1
        assert att["attempt_order"] >= 2

    # Boot 2 (second lifespan on the same app): fresh boot_id, rx_order=1 (< attempt_order),
    # and a reception token from boot_2 qualifies live!
    now[0] += 5.0
    with TestClient(app) as c2:
        boot_2 = app.state.boot_id
        assert boot_2 != boot_1
        assert c2.get("/api/decode").status_code == 200
        app.state.decoder.drain()
        assert app.state.decoder._run.order == 1
        assert c2.get("/api/solos/u4-solo").json()["state"] == "reception_passed"


def test_r7_nit4_legacy_no_identity_solo_attempt_fails_closed_on_backfill(tmp_path, monkeypatch):
    """Nit 4: an attempt row with empty boot_id and attempt_order=0 fails closed on backfill."""
    now = [1_764_353_000.0]
    _pin_log_clock(monkeypatch, now)

    with _solo_client(tmp_path, clock=lambda: now[0], probe=_present) as client:
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        att = client.app.state.progress.attempt(console.SOLO_KIND, "u4-solo")["attempt"]
        aid = att["attempt_id"]
        started = att["started_at"]

    # Rewrite solo_attempts row to simulate the legacy no-identity shape (boot_id='', order=0),
    # and append decode_start + an unbound reception (no run_id) after solo_start.
    with closing(sqlite3.connect(tmp_path / "progress.db")) as db, db:
        db.execute(
            "UPDATE solo_attempts SET boot_id='', attempt_order=0 WHERE solo_id='u4-solo'"
        )
    events_mod.log_event(
        tmp_path / "events.jsonl",
        "decode_start",
        {"freq_hz": 433_920_000, "tool": "rtl_433"},
        clock=lambda: started + 2.0,
    )
    events_mod.log_event(
        tmp_path / "events.jsonl",
        "reception",
        {
            "instrument": "ism",
            "tool": "rtl_433",
            "freq_hz": 433_920_000,
            "command": "rtl_433 -f 433920000 -F json -d 0",
            "radio": {"kind": "rtl-sdr", "index": 0, "serial": None},
            "item": {"model": "Acurite-Tower", "mod": "ASK", "readings": {"temperature_C": 18.0}},
            "summary": "Acurite-Tower ASK",
        },
        clock=lambda: started + 5.0,
    )

    now[0] = started + 10.0
    with _solo_client(tmp_path, clock=lambda: now[0], probe=_present) as client2:
        state = client2.get("/api/solos/u4-solo").json()
        assert state["attempt_id"] == aid
        assert state["state"] == "active", (
            "legacy no-identity solo attempt (boot_id='', attempt_order=0) was credited on backfill"
        )



def test_f1_r6_early_routing_buffer_preserves_run_ref_and_absence(tmp_path, monkeypatch):
    """F1 r6: early routing buffer keeps callback RunRef on settle/failure and None on send."""
    import re
    import threading
    from types import SimpleNamespace

    from google.protobuf.json_format import MessageToDict
    from meshtastic.protobuf import config_pb2, localonly_pb2, mesh_pb2
    from pubsub import pub

    from sigint101.lora import LoRaListener, LoRaQueueFull

    now = [1_764_350_000.0]
    _pin_log_clock(monkeypatch, now)
    LoRaConfig = config_pb2.Config.LoRaConfig
    LOCAL_NODE = 123

    class EarlyRoutingRadio:
        def __init__(self, *, early_packets=(), error=None):
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=LOCAL_NODE)
            cfg = localonly_pb2.LocalConfig()
            cfg.lora.CopyFrom(
                LoRaConfig(region=LoRaConfig.US, modem_preset=LoRaConfig.LONG_TURBO,
                           use_preset=True, tx_enabled=True, tx_power=8)
            )
            self.localNode = SimpleNamespace(localConfig=cfg)
            self.isConnected = threading.Event()
            self.isConnected.set()
            self.calls = []
            self.closed = False
            self._early_packets = list(early_packets)
            self._error = error

        def routing(self, packet_id, reason="NO_ROUTE", source=LOCAL_NODE + 1, snr=2.0):
            routing = mesh_pb2.Routing(error_reason=mesh_pb2.Routing.Error.Value(reason))
            decoded = MessageToDict(mesh_pb2.Routing.FromString(routing.SerializeToString()))
            packet = {
                "from": source, "rxSnr": snr,
                "decoded": {"portnum": "ROUTING_APP", "requestId": packet_id, "routing": decoded},
            }
            pub.sendMessage("meshtastic.receive", packet=packet, interface=self)

        def sendText(self, text, **kwargs):
            self.calls.append((text, kwargs))
            packet_id = len(self.calls)
            for req_id, reason, source, snr in self._early_packets:
                self.routing(req_id, reason=reason, source=source, snr=snr)
            if self._error is not None:
                raise self._error
            return mesh_pb2.MeshPacket(id=packet_id)

        def close(self):
            self.closed = True
            self.isConnected.clear()

    # 0: bound listening + successful send (unrelated peer NO_ROUTE + matched ACK)
    # 1: bound listening + queue-full failure drain (finally: _resolve_early())
    # 2: bound listening + lost-connection failure drain (_finish_send + _stop())
    # 3: send-opened control (no GET /api/lora -> explicit absence -> no run_id, no credit)
    plans = [
        ([(99, "NO_ROUTE", LOCAL_NODE + 1, 2.0), (1, "NONE", LOCAL_NODE, 2.0)], None),
        ([(77, "NO_ROUTE", LOCAL_NODE + 2, 1.5)], LoRaQueueFull("queue full")),
        ([(88, "NO_ROUTE", LOCAL_NODE + 3, 1.0)], OSError("broken pipe")),
        ([(55, "NO_ROUTE", LOCAL_NODE + 4, 2.0)], None),
    ]
    radios: list[EarlyRoutingRadio] = []

    def connect(host, port):
        early_packets, error = plans[len(radios)]
        radio = EarlyRoutingRadio(early_packets=early_packets, error=error)
        radios.append(radio)
        return radio

    listener = LoRaListener(connect=connect)

    def _permit(client):
        page = client.get("/operate/lora").text
        match = re.search(r'data-lora-send-permit="([^"]+)"', page)
        assert match
        return {"X-LoRa-Send": match[1]}

    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: listener,
    ) as client:
        headers = _permit(client)

        # 1. Bound listening connection: unrelated early routing reception keeps run_id & credits.
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert client.get("/api/lora").status_code == 200
        run_id_1 = listener._run.token
        assert run_id_1
        now[0] += 5.0
        sent = client.post("/api/lora/send", headers=headers)
        assert sent.status_code == 200
        assert sent.json()["send"]["status"] == "repeated"
        receptions = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions) == 1
        assert receptions[0]["payload"].get("run_id") == run_id_1
        assert client.get("/api/solos/u9-solo").json()["state"] == "reception_passed"

        # 2a. Bound listening connection + LoRaQueueFull: finally drain keeps run_id & credits.
        now[0] += 10.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert client.get("/api/lora").status_code == 200
        run_id_2 = listener._run.token
        assert run_id_2 and run_id_2 != run_id_1
        now[0] += 5.0
        queued = client.post("/api/lora/send", headers=headers)
        assert queued.status_code == 503
        receptions = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions) == 2
        assert receptions[1]["payload"].get("run_id") == run_id_2
        assert client.get("/api/solos/u9-solo").json()["state"] == "reception_passed"

        # 2b. Bound listening connection + OSError lost send: drained reception keeps run_id.
        now[0] += 10.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert client.get("/api/lora").status_code == 200
        run_id_3 = listener._run.token
        assert run_id_3 and run_id_3 != run_id_2
        now[0] += 5.0
        lost = client.post("/api/lora/send", headers=headers)
        assert lost.status_code == 503
        assert lost.json()["send"]["status"] == "lost"
        assert radios[2].closed is True
        receptions = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions) == 3
        assert receptions[2]["payload"].get("run_id") == run_id_3
        assert client.get("/api/solos/u9-solo").json()["state"] == "reception_passed"

        # 3. Send-opened control: explicit absence -> no run_id and no live or backfill credit.
        now[0] += 10.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        now[0] += 5.0
        sent_ctrl = client.post("/api/lora/send", headers=headers)
        assert sent_ctrl.status_code == 200
        assert listener._run is None
        receptions = [
            e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "reception"
        ]
        assert len(receptions) == 4
        assert "run_id" not in receptions[3]["payload"]
        assert client.get("/api/solos/u9-solo").json()["state"] == "active"

    # Restart backfill check for the send-opened control: still active (no credit).
    with _solo_client(
        tmp_path,
        clock=lambda: now[0],
        probe=_present,
        lora_factory=lambda: LoRaListener(connect=connect),
    ) as client2:
        assert client2.get("/api/solos/u9-solo").json()["state"] == "active"


# --- 11. Slice 3: Shipped Capstone across Units 4, 5, and 9 ----------------------------------


def test_capstone_validates_reuses_unit_legs_unchanged_and_stays_hidden_unaudited(tmp_path):
    """Slice 3: capstone-4-9 validates, reuses unit legs unchanged, and stays hidden unaudited."""
    from dataclasses import replace

    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        NO_FREQ_INSTRUMENTS,
        SOLOS,
        find_leaked_words,
        solo_is_audited,
        validate_solo_catalog,
    )

    cap = next((s for s in SOLOS if s.id == "capstone-4-9"), None)
    assert cap is not None, "SOLOS must define 'capstone-4-9'"
    assert cap.unit_id is None
    assert cap.window_s == 2700
    assert len(cap.legs) == 3

    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    u9 = next(s for s in SOLOS if s.id == "u9-solo")
    unit_legs = (u4.legs[0], u5.legs[0], u9.legs[0])

    # Pairwise-disjoint single-instrument legs: Unit 4 sensor, Unit 5 ACARS, Unit 9 mesh.
    assert [leg.slot for leg in cap.legs] == [0, 1, 2]
    assert [leg.unit_id for leg in cap.legs] == [4, 5, 9]
    assert [leg.instrument for leg in cap.legs] == ["ism", "acars", "lora"]
    for leg in cap.legs:
        assert leg.instrument not in FORBIDDEN_INSTRUMENTS
    assert cap.legs[0].band_hz == ((420_000_000, 450_000_000),)
    assert cap.legs[1].band_hz == ((117_975_000, 137_000_000),)
    assert cap.legs[2].instrument in NO_FREQ_INSTRUMENTS
    assert cap.legs[2].band_hz == ()

    # Every capstone leg carries its unit leg's reviewed legal item unchanged, with only its own
    # slot and its own audit_id (reused, never forked).
    seen_audit_ids: set[str] = set()
    for slot, (cap_leg, unit_leg) in enumerate(zip(cap.legs, unit_legs, strict=True)):
        assert cap_leg.slot == slot
        assert cap_leg.audit_id != unit_leg.audit_id
        assert cap_leg.audit_id not in seen_audit_ids
        seen_audit_ids.add(cap_leg.audit_id)
        assert cap_leg == replace(unit_leg, slot=slot, audit_id=cap_leg.audit_id)
        assert cap_leg.legal_prompt == unit_leg.legal_prompt
        assert cap_leg.why_options == unit_leg.why_options
        assert cap_leg.legal_answers == unit_leg.legal_answers
        assert cap_leg.ambiguous == unit_leg.ambiguous
        assert cap_leg.item_revision == unit_leg.item_revision

    # Leak-free hunt copy and structural catalog validation.
    assert find_leaked_words(cap.title) == []
    for leg in cap.legs:
        for text in (leg.band_label, leg.clue, leg.hardware_note):
            assert find_leaked_words(text) == [], text
    validate_solo_catalog(SOLOS, {}, require_audit=False)

    # With no audit records, the capstone is hidden on Home, /capstone, and its API.
    assert solo_is_audited(cap, {}) is False

    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "hidden-capstone",
            probe=_absent,
            solo_audits={},
        )
    ) as client:
        home_html = client.get("/").text
        assert 'href="/capstone"' not in home_html
        assert "capstone-4-9" not in home_html
        assert "data-solo-tile" not in home_html
        assert client.get("/capstone").status_code == 404
        assert client.get("/api/solos/capstone-4-9").status_code == 404
        assert client.post("/api/solos/capstone-4-9/start").status_code == 404
        assert client.post("/api/solos/capstone-4-9/call", json={}).status_code == 404


def test_capstone_hunt_renders_each_gear_note_without_leaking_the_instrument(tmp_path):
    from sigint101.solos import SOLO_AUDITS, SOLOS, find_leaked_words

    cap = next(s for s in SOLOS if s.id == "capstone-4-9")
    with _solo_client(tmp_path, solos=(cap,), solo_audits=SOLO_AUDITS) as client:
        response = client.get("/capstone")
    assert response.status_code == 200
    cards = re.findall(r'<div class="solo-leg" data-solo-leg="(\d+)">(.*?)</div>',
                       response.text, re.S)
    assert [int(slot) for slot, _ in cards] == [leg.slot for leg in cap.legs]
    for (_, card), leg in zip(cards, cap.legs, strict=True):
        visible_text = unescape(re.sub(r"<[^>]*>", " ", card))
        assert leg.hardware_note in visible_text, f"Hunt omitted gear for {leg.band_label}"
        assert not find_leaked_words(visible_text), visible_text


def test_capstone_reserves_one_empty_mark_per_band_in_the_result_head(tmp_path):
    from sigint101.solos import SOLO_AUDITS, SOLOS

    cap = next(s for s in SOLOS if s.id == "capstone-4-9")
    with _solo_client(tmp_path, solos=(cap,), solo_audits=SOLO_AUDITS) as client:
        response = client.get("/capstone")
    assert response.status_code == 200
    head = response.text.split('class="solo-result__head', 1)[1].split(
        'class="scroll-frame solo-result__frame"', 1
    )[0]
    marks = re.findall(r'data-solo-result-summary="(\d+)"[^>]*>(.*?)</span>', head, re.S)
    assert marks == [(str(leg.slot), "") for leg in cap.legs]


def test_capstone_requires_distinct_single_instrument_legs_across_units_4_5_9(
    tmp_path, monkeypatch
):
    """Slice 3 (plan test 6): 3 distinct legs, Home entry, rack Back, and per-leg call keys."""
    from sigint101.solos import (
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        validate_solo_catalog,
    )

    cap = next((s for s in SOLOS if s.id == "capstone-4-9"), None)
    assert cap is not None, "SOLOS must define 'capstone-4-9'"

    cap_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=cap.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
        for leg in cap.legs
    }
    validate_solo_catalog((cap,), cap_audits, require_audit=True)

    rtl433_second = (
        '{"time" : "2026-11-28 12:00:05", "model" : "LaCrosse-TX", "id" : 99999, '
        '"channel" : "B", "battery_ok" : 1, "temperature_C" : 21.5, "humidity" : 44, '
        '"mod" : "ASK", "freq" : 433.920, "snr" : 31.0}'
    )
    now = [1_764_450_000.0]
    _pin_log_clock(monkeypatch, now)
    stub_lora = _StubLora()

    def make_decoder():
        return Decoder(
            spawn=lambda cmd: Child(cmd, said=f"{RTL433_ASK}\n{rtl433_second}"),
            **_tools(),
        )

    def make_acars():
        return AcarsDecoder(
            spawn=lambda dev, freq_hz: Child(
                ["acarsdec", "-o", "4", "-g", "49.6", "-r", str(dev), f"{freq_hz / 1e6:.3f}"],
                said=ACARS_TEXT,
            ),
            **_tools(),
        )

    with _solo_client(
        tmp_path / "audited-capstone",
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(cap,),
        solo_audits=cap_audits,
        decoder_factory=make_decoder,
        acars_factory=make_acars,
        lora_factory=lambda: stub_lora,
    ) as client:
        # Home shows the capstone entry when audited and writes nothing to SQLite or events.
        writes: list[str] = []
        client.app.state.progress._conn.set_authorizer(_counting_write_authorizer(writes))
        events_path = tmp_path / "audited-capstone" / "events.jsonl"
        events_before = events_path.read_bytes() if events_path.exists() else b""

        home_resp = client.get("/")
        assert home_resp.status_code == 200
        assert 'href="/capstone"' in home_resp.text
        assert 'data-solo-id="capstone-4-9"' in home_resp.text
        assert "data-solo-tile" in home_resp.text
        assert "/static/solo.js" in home_resp.text

        hunt_resp = client.get("/capstone")
        assert hunt_resp.status_code == 200
        assert 'href="/operate?back=/capstone"' in hunt_resp.text
        for leg in cap.legs:
            assert leg.band_label in hunt_resp.text
            assert leg.clue in hunt_resp.text
        assert writes == [], f"GET / or /capstone wrote to SQLite: {writes}"
        assert (events_path.read_bytes() if events_path.exists() else b"") == events_before
        client.app.state.progress._conn.set_authorizer(None)

        # Back from the rack returns to /capstone and stays preserved across rack picks.
        redir = client.get("/operate?back=/capstone", follow_redirects=False)
        assert redir.status_code == 303
        assert redir.headers["location"].endswith("?back=/capstone")
        rack_html = client.get("/operate/ism?back=/capstone").text
        assert 'href="/capstone"' in rack_html
        assert ">Capstone<" in rack_html
        assert 'href="/operate/acars?back=/capstone"' in rack_html
        assert 'href="/operate/lora?back=/capstone"' in rack_html

        # Pre-pass payloads leak nothing across idle, active, and expired.
        for phase in ("idle", "active", "expired"):
            if phase == "active":
                assert client.post("/api/solos/capstone-4-9/start").status_code == 200
            elif phase == "expired":
                now[0] += 2800.0
            snap = client.get("/api/solos/capstone-4-9").json()
            assert snap["state"] == phase
            assert snap["window_s"] == 2700
            raw = json.dumps(snap)
            for secret in (
                "legal_answers", "ambiguous", "supports", "feedback",
                "allowed", "freq_hz", "rtl_433", "acarsdec", "meshtastic",
            ):
                assert secret not in raw.lower(), (phase, secret, raw)
            assert find_leaked_words(raw) == [], (phase, raw)

        # Start a fresh 45-minute capstone attempt.
        now[0] += 10.0
        r_start = client.post("/api/solos/capstone-4-9/start")
        assert r_start.status_code == 200
        started = r_start.json()
        assert started["state"] == "active"
        assert started["window_s"] == 2700
        attempt_id = started["attempt_id"]
        started_at = started["started_at"]

        # Two receptions of Unit 4's 433 MHz signal fill ONLY leg 0 (never leg 1 or leg 2).
        now[0] += 5.0
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        after_u4 = client.get("/api/solos/capstone-4-9").json()
        assert after_u4["state"] == "reception_passed"
        assert [leg["passed"] for leg in after_u4["legs"]] == [True, False, False]
        assert [leg["called"] for leg in after_u4["legs"]] == [False, False, False]
        assert after_u4["legs"][0]["heard"]["instrument"] == "ism"

        with closing(sqlite3.connect(tmp_path / "audited-capstone" / "progress.db")) as db:
            pass_rows = db.execute(
                "SELECT solo_id, attempt_id, band_slot FROM solo_passes "
                "WHERE solo_id=? AND attempt_id=? ORDER BY band_slot",
                ("capstone-4-9", attempt_id),
            ).fetchall()
        assert pass_rows == [("capstone-4-9", attempt_id, 0)]

        # Unheard legs 1 and 2 cannot be called yet (409).
        for unheard_slot, why_key in ((1, "radio-category-open"), (2, "published-key-open")):
            r_early = client.post(
                "/api/solos/capstone-4-9/call",
                json={
                    "attempt_id": attempt_id,
                    "started_at": started_at,
                    "band_slot": unheard_slot,
                    "call": "not_sure",
                    "why_key": why_key,
                },
            )
            assert r_early.status_code == 409

        # Leg 0 scores its own call and returns capstone to active for legs 1 & 2.
        now[0] += 5.0
        r_call0 = client.post(
            "/api/solos/capstone-4-9/call",
            json={
                "attempt_id": attempt_id,
                "started_at": started_at,
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        )
        assert r_call0.status_code == 200
        body0 = r_call0.json()
        assert body0["state"] == "active"
        assert body0["legs"][0]["called"] is True
        assert body0["legs"][0]["call_result"]["legal_passed"] is True
        assert body0["legs"][0]["call_result"]["item_revision"] == cap.legs[0].item_revision

        # Duplicate call on leg 0 returns 409.
        assert client.post(
            "/api/solos/capstone-4-9/call",
            json={
                "attempt_id": attempt_id,
                "started_at": started_at,
                "band_slot": 0,
                "call": "legal",
                "why_key": "readily-accessible",
            },
        ).status_code == 409

        # Leg 1: Unit 5 VHF ACARS reception unlocks and scores slot 1.
        now[0] += 5.0
        assert client.get("/api/acars").status_code == 200
        client.app.state.acars.drain()
        after_u5 = client.get("/api/solos/capstone-4-9").json()
        assert after_u5["state"] == "reception_passed"
        assert [leg["passed"] for leg in after_u5["legs"]] == [True, True, False]
        assert [leg["called"] for leg in after_u5["legs"]] == [True, False, False]
        assert after_u5["legs"][1]["heard"]["instrument"] == "acars"

        now[0] += 5.0
        r_call1 = client.post(
            "/api/solos/capstone-4-9/call",
            json={
                "attempt_id": attempt_id,
                "started_at": started_at,
                "band_slot": 1,
                "call": "not_sure",
                "why_key": "radio-category-open",
            },
        )
        assert r_call1.status_code == 200
        body1 = r_call1.json()
        assert body1["state"] == "active"
        assert body1["legs"][1]["called"] is True
        assert body1["legs"][1]["call_result"]["legal_passed"] is True
        assert body1["legs"][1]["call_result"]["item_revision"] == cap.legs[1].item_revision

        # Leg 2: Unit 9 LoRa mesh reception unlocks and scores slot 2, completing the capstone.
        now[0] += 5.0
        assert client.get("/api/lora").status_code == 200
        now[0] += 5.0
        stub_lora.emit("!44556677")
        after_u9 = client.get("/api/solos/capstone-4-9").json()
        assert after_u9["state"] == "reception_passed"
        assert [leg["passed"] for leg in after_u9["legs"]] == [True, True, True]
        assert [leg["called"] for leg in after_u9["legs"]] == [True, True, False]
        assert after_u9["legs"][2]["heard"]["instrument"] == "lora"

        now[0] += 5.0
        r_call2 = client.post(
            "/api/solos/capstone-4-9/call",
            json={
                "attempt_id": attempt_id,
                "started_at": started_at,
                "band_slot": 2,
                "call": "not_sure",
                "why_key": "published-key-open",
            },
        )
        assert r_call2.status_code == 200
        body2 = r_call2.json()
        assert body2["state"] == "passed"
        assert all(leg["passed"] and leg["called"] for leg in body2["legs"])
        assert all(leg["call_result"]["legal_passed"] for leg in body2["legs"])

        # All 3 calls are stored separately keyed on (solo_id, attempt_id, band_slot).
        with closing(sqlite3.connect(tmp_path / "audited-capstone" / "progress.db")) as db:
            call_rows = db.execute(
                "SELECT solo_id, attempt_id, band_slot, call, why_key, call_correct, "
                "why_correct, item_revision FROM solo_calls "
                "WHERE solo_id=? AND attempt_id=? ORDER BY band_slot",
                ("capstone-4-9", attempt_id),
            ).fetchall()
        assert call_rows == [
            ("capstone-4-9", attempt_id, 0, "legal", "readily-accessible", 1, 1,
             cap.legs[0].item_revision),
            ("capstone-4-9", attempt_id, 1, "not_sure", "radio-category-open", 1, 1,
             cap.legs[1].item_revision),
            ("capstone-4-9", attempt_id, 2, "not_sure", "published-key-open", 1, 1,
             cap.legs[2].item_revision),
        ]


# --- 12. Slice 2b (Unit 8): Shipped Unit 8 solo (SSTV on 70 cm, 420-450 MHz US allocation) ---


def _make_u8_sstv_decoder(data_dir: Path) -> SstvDecoder:
    def spawn(freq_hz, device, output_path):
        Path(output_path).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        return Child(
            ["rtl_fm", "-M", "fm", "-f", str(int(freq_hz)), "-d", str(device)],
            code=0,
            said="Detected SSTV mode Robot 36\n",
        )

    return SstvDecoder(
        spawn=spawn,
        output_dir=data_dir / "sstv",
        data_dir=data_dir,
        **_tools(),
    )


def _check_u8_legal_prompt_facts(prompt: str) -> None:
    """Guard prompt facts: stated amateur 70 cm SSTV image scenario without stipulating category."""
    assert re.search(r"\b(suppose|assume|imagine)\b", prompt, re.I), (
        "prompt must frame the legal facts as a stated scenario (SDR stamp does not prove licence)"
    )
    assert re.search(r"\bamateur\s+station\b", prompt, re.I), (
        "prompt must establish an amateur station for 18 USC 2511(2)(g)(ii)(III)"
    )
    assert re.search(r"\bauthorized\b", prompt, re.I) and re.search(
        r"\b70\s*cm\b", prompt, re.I
    ), "prompt must state an authorized 70 cm frequency"
    assert re.search(r"\bunencrypted\b", prompt, re.I), (
        "prompt must state the transmission is unencrypted"
    )
    assert re.search(r"\bstill\s+image\b|\bimage\b", prompt, re.I) and re.search(
        r"\bFM\s+audio\s+tones?\b|\baudio\s+tones?\b", prompt, re.I
    ), "prompt must describe an image sent as FM audio tones"
    assert re.search(r"\bpassive\w*\b", prompt, re.I), (
        "prompt must state passive decoding/reception only"
    )
    assert re.search(r"\bdivulg\w*\b", prompt, re.I) and re.search(
        r"\buse\b|\busing\b", prompt, re.I
    ) and re.search(r"\b(nothing|without|neither|no)\b", prompt, re.I), (
        "prompt must rule out divulging and beneficial use"
    )
    assert re.search(r"\bUS\s+federal\s+law\b", prompt, re.I), (
        "prompt must scope the question to US federal law"
    )
    assert not re.search(r"\bradio\s+(communication|message)s?\b", prompt, re.I), (
        "prompt must not stipulate the disputed Title 18 'radio communication' category"
    )
    assert not re.search(r"\belectronic\s+communications?\b", prompt, re.I), (
        "prompt must not stipulate a Title 18 statutory category"
    )
    assert not re.search(r"\breadily\s+accessible\b", prompt, re.I), (
        "prompt must not stipulate the legal conclusion 'readily accessible'"
    )
    assert not re.search(r"\bbroadcast\w*\b", prompt, re.I), (
        "prompt must not call amateur traffic a broadcast (47 CFR 97.113(b))"
    )


def _check_u8_why_claims(legal_opt, not_sure_opt, distractor_opt) -> None:
    """Guard legal precision across Unit 8's passing reasons and true-law distractor."""
    for opt in (legal_opt, not_sure_opt, distractor_opt):
        for text in (opt.label, opt.feedback):
            assert not _U9_PRECEDENT_CLAIM_RE.search(text), (
                f"Unit 8 why/feedback must not assert unsupported claims about precedent: {text!r}"
            )

    # Legal reason: 18 USC 2511(2)(g)(ii)(III) amateur-band exception + cross-ref to Not sure/Joffe.
    assert "2511(2)(g)(ii)(III)" in legal_opt.label
    assert re.search(r"\bauthorized\b", legal_opt.label, re.I)
    assert re.search(r"\bamateur\b", legal_opt.label, re.I)
    assert "2511(2)(g)(ii)(III)" in legal_opt.feedback
    assert "605(a)" in legal_opt.feedback
    assert re.search(r"\bnot\s+sure\b", legal_opt.feedback, re.I)
    assert re.search(r"\bJoffe\b", legal_opt.feedback) and "2510(16)" in legal_opt.feedback
    assert re.search(r"\bpredominantly\s+auditory\b", legal_opt.feedback, re.I)

    # Not sure reason: amended Joffe Wi-Fi holding, visual/TV inference, 2511(2)(g)(i), Legal xref.
    assert re.search(r"\bJoffe\b", not_sure_opt.label) and "2510(16)" in not_sure_opt.label
    assert re.search(r"\bpredominantly\s+auditory\b", not_sure_opt.label, re.I)
    assert re.search(r"\bimage\b", not_sure_opt.label, re.I)
    assert re.search(r"\bopen\b|\bunsettled\b", not_sure_opt.label, re.I)

    assert re.search(r"\bJoffe\b", not_sure_opt.feedback)
    assert re.search(r"\bWi-Fi\s+payloads?\b", not_sure_opt.feedback, re.I)
    assert "2510(16)" in not_sure_opt.feedback
    assert re.search(r"\bpredominantly\s+auditory\b", not_sure_opt.feedback, re.I)
    assert re.search(r"\binference\b|\banalogy\b", not_sure_opt.feedback, re.I)
    assert "2511(2)(g)(i)" in not_sure_opt.feedback
    assert re.search(r"\blegal\b", not_sure_opt.feedback, re.I)
    assert "2511(2)(g)(ii)(III)" in not_sure_opt.feedback

    # True-law distractor: 47 CFR 97.5(a) requires physical control by a person named in an
    # amateur [station] license grant or authorized by 97.107 before transmitting (not passive
    # reception); "control operator" belongs to 97.7, not 97.5(a).
    assert distractor_opt.supports == ()
    assert "97.5(a)" in distractor_opt.label and "97.107" in distractor_opt.label
    assert re.search(r"\bphysical\s+control\b", distractor_opt.label, re.I)
    assert re.search(r"\btransmit\w*\b", distractor_opt.label, re.I)
    if "97.7" not in distractor_opt.label:
        assert not re.search(r"\bcontrol[-\s]+operator\b", distractor_opt.label, re.I), (
            f"97.5(a) distractor label must not cite control operator without 97.7: "
            f"{distractor_opt.label!r}"
        )
    assert "97.5(a)" in distractor_opt.feedback and "97.107" in distractor_opt.feedback
    if "97.7" not in distractor_opt.feedback:
        assert not re.search(r"\bcontrol[-\s]+operator\b", distractor_opt.feedback, re.I), (
            "97.5(a) distractor feedback must not attribute 97.7's control-operator rule to "
            f"97.5(a): {distractor_opt.feedback!r}"
        )
    assert re.search(r"\bphysical\s+control\b", distractor_opt.feedback, re.I), (
        f"97.5(a) distractor feedback must state physical control: {distractor_opt.feedback!r}"
    )
    assert re.search(
        r"\b(?:person|someone)\s+named\s+(?:in|on)\s+an?\s+amateur(?:\s+station)?\s+"
        r"licen[cs]e\s+grant\b",
        distractor_opt.feedback,
        re.I,
    ), (
        "97.5(a) distractor feedback must name a person in an amateur license grant: "
        f"{distractor_opt.feedback!r}"
    )
    assert re.search(r"\b(authorized|reciprocal)\b", distractor_opt.feedback, re.I)
    assert re.search(r"\btransmit\w*\b", distractor_opt.feedback, re.I)
    assert re.search(r"\bnot\s+govern\s+passive\s+reception\b|\bpassive\s+reception\b",
                     distractor_opt.feedback, re.I)


def test_u8_solo_catalog_validates_single_leg_us_allocation_sources_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2b (Unit 8): SSTV solo validates on 70 cm, stays hidden unaudited, leaks nothing."""
    from sigint101 import operate
    from sigint101.law import LAW_SECTIONS
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLO_AUDITS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
        score_legal_call,
        solo_is_audited,
        validate_solo_catalog,
    )

    u8 = next((s for s in SOLOS if s.id == "u8-solo"), None)
    assert u8 is not None, "SOLOS must define 'u8-solo' for Unit 8"
    assert u8.unit_id == 8
    assert u8.window_s == 900
    assert len(u8.legs) == 1

    leg = u8.legs[0]
    assert leg.slot == 0
    assert leg.unit_id == 8
    assert leg.instrument == "sstv"
    assert leg.instrument not in FORBIDDEN_INSTRUMENTS
    assert leg.band_label == "420\u2013450 MHz"
    sstv_band = operate.instrument("sstv").band
    assert leg.band_hz == ((sstv_band.low_hz, sstv_band.high_hz),) == ((420_000_000, 450_000_000),)
    assert leg.band_hz[0][0] <= DEFAULT_SSTV_HZ <= leg.band_hz[0][1]
    assert re.search(r"\b70\s*cm\b", leg.hardware_note, re.I), leg.hardware_note
    assert re.search(r"\bantenna\b", leg.hardware_note, re.I), leg.hardware_note

    # Capstone stays Units 4, 5, and 9 only.
    cap = next(s for s in SOLOS if s.id == "capstone-4-9")
    assert [c_leg.unit_id for c_leg in cap.legs] == [4, 5, 9]
    assert "sstv" not in {c_leg.instrument for c_leg in cap.legs}

    # Hunt fields leak no instrument, tool, or mode name.
    for field_text in (u8.title, leg.band_label, leg.clue, leg.hardware_note):
        assert find_leaked_words(field_text) == [], field_text
        for forbidden in ("sstv", "rtl_fm", "sox", "satdump", "apt", "robot36", "robot 36"):
            assert not re.search(rf"\b{re.escape(forbidden)}\b", field_text, re.I), (
                forbidden,
                field_text,
            )

    # Structural validation succeeds, and u8-solo has NO audit record in shipped SOLO_AUDITS.
    validate_solo_catalog(SOLOS, SOLO_AUDITS, require_audit=False)
    assert leg.audit_id not in SOLO_AUDITS
    assert solo_is_audited(u8, SOLO_AUDITS) is False
    assert solo_is_audited(u8, {}) is False

    # Every why option cites direct official primary source(s) and points to wiretap-amateur.
    known_laws = {sec.id for sec in LAW_SECTIONS}
    assert len(leg.why_options) == 3
    legal_whys = [opt for opt in leg.why_options if "legal" in opt.supports]
    not_sure_whys = [opt for opt in leg.why_options if "not_sure" in opt.supports]
    distractors = [opt for opt in leg.why_options if opt.supports == ()]
    assert len(legal_whys) == 1
    assert len(not_sure_whys) == 1
    assert len(distractors) == 1
    assert len({opt.cite for opt in leg.why_options}) == 3
    for opt in leg.why_options:
        assert opt.law_section == "wiretap-amateur"
        assert opt.law_section in known_laws
        assert opt.read_date
        for url in opt.source_urls:
            assert "law.cornell.edu" not in url
            assert "uscode.house.gov" not in url
            assert any(
                host in url for host in ("govinfo.gov", "ecfr.gov", "cdn.ca9.uscourts.gov")
            )

    # Qualification: accepts 437.550 MHz (and 70 cm edges); rejects 2 m SSTV and other instruments.
    attempt = {"started_at": 1000.0, "window_s": 900}
    for hz in (420_000_000, DEFAULT_SSTV_HZ, 450_000_000):
        assert qualifies_leg(
            leg,
            attempt,
            {"instrument": "sstv", "first_ts": 1010.0, "provenance": {"freq_hz": hz}},
        ) is True
    for bad_stamp in (
        {"instrument": "sstv", "first_ts": 1010.0, "provenance": {"freq_hz": 145_800_000}},
        {"instrument": "sstv", "first_ts": 1010.0, "provenance": {"freq_hz": 450_000_001}},
        {"instrument": "ism", "first_ts": 1010.0, "provenance": {"freq_hz": 433_920_000}},
    ):
        assert qualifies_leg(leg, attempt, bad_stamp) is False

    # Unit 8 solo stays hidden on default console routes (with shipped SOLO_AUDITS).
    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "default-hidden-u8",
            probe=_absent,
        )
    ) as default_client:
        assert "data-solo-tile" not in default_client.get("/unit/8").text
        assert default_client.get("/unit/8/solo").status_code == 404
        assert default_client.get("/api/solos/u8-solo").status_code == 404
        assert default_client.post("/api/solos/u8-solo/start").status_code == 404
        assert default_client.post("/api/solos/u8-solo/call", json={}).status_code == 404

    # With a test-only independent audit record, pre-pass payloads and Hunt HTML leak nothing.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u8.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-30",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u8,), test_audits, require_audit=True)

    now = [1_764_460_000.0]
    _pin_log_clock(monkeypatch, now)
    audited_dir = tmp_path / "audited-u8"

    with _solo_client(
        audited_dir,
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u8,),
        solo_audits=test_audits,
        sstv_factory=lambda: _make_u8_sstv_decoder(audited_dir),
    ) as client:
        for state_step in ("idle", "active", "expired"):
            if state_step == "active":
                assert client.post("/api/solos/u8-solo/start").status_code == 200
            elif state_step == "expired":
                now[0] += 1000.0
            payload = client.get("/api/solos/u8-solo").json()
            assert payload["state"] == state_step
            raw = json.dumps(payload)
            for secret in (
                "legal_answers", "ambiguous", "supports", "feedback",
                "allowed", "freq_hz", "rtl_fm", "sox",
            ):
                assert secret not in raw.lower(), (state_step, secret, raw)
            assert find_leaked_words(raw) == [], (state_step, raw)

        hunt_html = client.get("/unit/8/solo").text
        assert "420\u2013450 MHz" in hunt_html
        assert leg.hardware_note in hunt_html
        for forbidden in ("sstv", "rtl_fm", "sox"):
            assert not re.search(rf"\b{forbidden}\b", hunt_html, re.I), (forbidden, hunt_html)

        # Start fresh, hear live 437.550 MHz SSTV image, and pass legal call.
        now[0] += 10.0
        assert client.post("/api/solos/u8-solo/start").status_code == 200
        assert client.get("/api/sstv").status_code == 200
        client.app.state.sstv.drain()
        heard = client.get("/api/solos/u8-solo").json()
        assert heard["state"] == "reception_passed"
        assert heard["legs"][0]["heard"]["instrument"] == "sstv"
        assert heard["legs"][0]["heard"]["freq_hz"] == DEFAULT_SSTV_HZ

        ok_legal = score_legal_call(leg, "legal", legal_whys[0].key)
        assert ok_legal["legal_passed"] is True
        r_call = client.post(
            "/api/solos/u8-solo/call",
            json={
                "attempt_id": heard["attempt_id"],
                "started_at": heard["started_at"],
                "band_slot": 0,
                "call": "legal",
                "why_key": legal_whys[0].key,
            },
        )
        assert r_call.status_code == 200
        assert r_call.json()["state"] == "passed"


def test_u8_solo_scoring_matrix_passes_exact_supported_pairs(tmp_path, monkeypatch):
    """Unit 8: Legal and Not sure pass only with their own reasons; distractor/crossed miss."""
    from sigint101.solos import (
        LEGAL_CALLS,
        MAX_FEEDBACK_CHARS,
        MAX_WHY_LABEL_CHARS,
        SOLOS,
        SoloAuditRecord,
        score_legal_call,
        validate_solo_catalog,
    )

    u8 = next(s for s in SOLOS if s.id == "u8-solo")
    leg = u8.legs[0]

    assert leg.ambiguous is True
    assert leg.legal_answers == ("legal",)
    assert len(leg.why_options) == 3

    by_key = {opt.key: opt for opt in leg.why_options}
    legal_why = by_key["amateur-band-exception"]
    not_sure_why = by_key["image-radio-category-open"]
    distractor = by_key["amateur-tx-licence"]
    assert legal_why.supports == ("legal",)
    assert not_sure_why.supports == ("not_sure",)
    assert distractor.supports == ()

    # Each option carries direct official URLs for its citations and fits text caps.
    for opt in leg.why_options:
        assert len(opt.label) <= MAX_WHY_LABEL_CHARS, (opt.key, len(opt.label))
        assert len(opt.feedback) <= MAX_FEEDBACK_CHARS, (opt.key, len(opt.feedback))
    assert "2511(2)(g)(ii)(III)" in legal_why.cite and "605(a)" in legal_why.cite
    assert any("govinfo.gov" in u and "sec2511" in u for u in legal_why.source_urls)
    assert any("govinfo.gov" in u and "sec605" in u for u in legal_why.source_urls)

    assert re.search(r"\bJoffe\b", not_sure_why.cite)
    assert "2510(16)" in not_sure_why.cite and "2511(2)(g)(i)" in not_sure_why.cite
    assert any("cdn.ca9.uscourts.gov" in u for u in not_sure_why.source_urls)
    assert any("govinfo.gov" in u and "sec2510" in u for u in not_sure_why.source_urls)
    assert any("govinfo.gov" in u and "sec2511" in u for u in not_sure_why.source_urls)

    assert "47 CFR 97.5(a)" in distractor.cite
    assert any("govinfo.gov" in u and "sec97-5" in u for u in distractor.source_urls)

    _check_u8_legal_prompt_facts(leg.legal_prompt)
    _check_u8_why_claims(legal_why, not_sure_why, distractor)
    assert leg.item_revision == "rev-u8-2"

    # Exhaustive 4x3 scoring matrix: only the two matched (call, why) pairs pass.
    expected_passing = {
        ("legal", legal_why.key),
        ("not_sure", not_sure_why.key),
    }
    for call in LEGAL_CALLS:
        for opt in leg.why_options:
            res = score_legal_call(leg, call, opt.key)
            should_pass = (call, opt.key) in expected_passing
            assert res["legal_passed"] is should_pass, (call, opt.key, res)
            assert res["call_correct"] is (call in ("legal", "not_sure")), (call, opt.key, res)
            assert res["why_correct"] is should_pass, (call, opt.key, res)

    # End-to-end API flow: both supported pairs pass; crossed and distractor pairs miss.
    test_audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=u8.id,
            slot=leg.slot,
            author="test-author",
            evaluator="test-evaluator",
            verdict="pass",
            date="2026-11-30",
            item_revision=leg.item_revision,
        )
    }
    validate_solo_catalog((u8,), test_audits, require_audit=True)

    now = [1_764_470_000.0]
    _pin_log_clock(monkeypatch, now)
    api_dir = tmp_path / "u8-matrix"

    with _solo_client(
        api_dir,
        clock=lambda: now[0],
        probe=_present,
        pack_dir=console.PACK_DIR,
        solos=(u8,),
        solo_audits=test_audits,
        sstv_factory=lambda: _make_u8_sstv_decoder(api_dir),
    ) as client:
        for call, why_key, expected_state, expected_pass in (
            ("not_sure", not_sure_why.key, "passed", True),
            ("legal", legal_why.key, "passed", True),
            ("legal", not_sure_why.key, "call_missed", False),
            ("not_sure", legal_why.key, "call_missed", False),
            ("legal", distractor.key, "call_missed", False),
            ("illegal", distractor.key, "call_missed", False),
        ):
            now[0] += 10.0
            assert client.post("/api/solos/u8-solo/start").status_code == 200
            assert client.get("/api/sstv").status_code == 200
            client.app.state.sstv.drain()
            heard = client.get("/api/solos/u8-solo").json()
            assert heard["state"] == "reception_passed"
            r_call = client.post(
                "/api/solos/u8-solo/call",
                json={
                    "attempt_id": heard["attempt_id"],
                    "started_at": heard["started_at"],
                    "band_slot": 0,
                    "call": call,
                    "why_key": why_key,
                },
            )
            assert r_call.status_code == 200
            body = r_call.json()
            assert body["state"] == expected_state
            assert body["legs"][0]["call_result"]["legal_passed"] is expected_pass


def test_u8_solo_prompt_supplies_amateur_and_passive_premises():
    """Unit 8 solo prompt gives amateur 70 cm image facts without stipulating statutory category."""
    from sigint101.solos import SOLOS

    u8 = next(s for s in SOLOS if s.id == "u8-solo")
    leg = u8.legs[0]
    assert leg.ambiguous is True
    _check_u8_legal_prompt_facts(leg.legal_prompt)
