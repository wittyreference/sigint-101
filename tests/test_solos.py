# ABOUTME: Tests Tier C solos engine, validator, audit gate, F6 receiver stand-down,
# ABOUTME: process-order gating, leak-free GETs, and rack Back preservation.

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import replace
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


_LORA_CAP = re.compile(r"(?<![\w-])LoRa cap(?![\w-])")
_HUNT_GEAR = re.compile(r'(<p\b[^>]*\bdata-solo-hw\b[^>]*>)([^<]*)(</p>)')


def _gear_without_part_name(note):
    """Mask the one allowed part name in a gear field, leaving other instrument names intact."""
    return _LORA_CAP.sub("second-node accessory", note)


def _hunt_without_gear_part_name(html):
    return _HUNT_GEAR.sub(
        lambda field: field[1] + _gear_without_part_name(unescape(field[2])) + field[3], html,
    )


def _payload_without_gear_part_name(payload):
    return json.dumps({**payload, "legs": [
        {**leg, "hardware_note": _gear_without_part_name(leg["hardware_note"])}
        for leg in payload["legs"]
    ]})


SOLO_KIT = {
    5: ("rev-u5-2", "rev-u5-3",
        "The ANT500 on the Recon's SDR covers VHF air-band; near a window or outdoors helps."),
    8: ("rev-u8-2", "rev-u8-3",
        "The shipped ANT500 telescopic antenna covers the 70 cm band; clear sky outdoors helps "
        "for orbital passes."),
    9: ("rev-u9-4", "rev-u9-5",
        "Needs a second mesh node in range (the Cardputer with its LoRa cap works) on the same "
        "preset and default channel."),
}


@pytest.mark.parametrize("unit_id", SOLO_KIT)
def test_shipped_solo_hunt_names_the_supplied_hardware(tmp_path, unit_id):
    _, _, note = SOLO_KIT[unit_id]
    app = create_app(
        data_dir=tmp_path, pack_dir=console.PACK_DIR, probe=_absent, list_devices=lambda: (),
        power_notice_path=tmp_path / "no-power-notice",
    )
    with TestClient(app) as client:
        response = client.get(f"/unit/{unit_id}/solo")
        assert response.status_code == 200
        gear = [unescape(field[1]) for field in _HUNT_GEAR.findall(response.text)]
        assert gear == [note]
        payload = client.get(f"/api/solos/u{unit_id}-solo").json()
        assert payload["legs"][0]["hardware_note"] == note


def test_revised_solo_legs_and_capstone_share_the_shipped_kit_notes_and_revisions():
    from sigint101.solos import SOLOS

    def unshipped(note):
        return re.search(r"\b(?:extended whip|band antenna tuned)\b", note, re.I)

    assert unshipped("Fit a 70 cm band antenna tuned for the pass.")
    assert not unshipped("The stock ANT500 covers this band.")
    assert not [(solo.id, leg.slot) for solo in SOLOS for leg in solo.legs
                if unshipped(leg.hardware_note)], "the catalog still names unshipped gear"
    unit_legs = {solo.unit_id: solo.legs[0] for solo in SOLOS if solo.unit_id in SOLO_KIT}
    assert unit_legs.keys() == SOLO_KIT.keys()
    for unit_id, (base, expected, note) in SOLO_KIT.items():
        leg = unit_legs[unit_id]
        assert leg.hardware_note == note
        assert leg.item_revision != base and leg.item_revision == expected

    cap = next(solo for solo in SOLOS if solo.id == "capstone-4-9")
    shared = {leg.unit_id: leg for leg in cap.legs if leg.unit_id in (5, 9)}
    assert shared.keys() == {5, 9}
    for unit_id, leg in shared.items():
        assert leg == replace(unit_legs[unit_id], slot=leg.slot, audit_id=leg.audit_id)


def test_each_revised_solo_and_capstone_leg_has_a_real_audit_for_that_revision():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    selected = [solo for solo in SOLOS if solo.unit_id in SOLO_KIT or solo.id == "capstone-4-9"]
    assert {solo.id for solo in selected} == {"u5-solo", "u8-solo", "u9-solo", "capstone-4-9"}
    audited = {
        (solo.id, leg.slot): SOLO_AUDITS[leg.audit_id].item_revision
        for solo in selected for leg in solo.legs
        if leg.unit_id in SOLO_KIT and leg.audit_id in SOLO_AUDITS
    }
    assert audited == {
        ("u5-solo", 0): "rev-u5-3", ("u8-solo", 0): "rev-u8-3", ("u9-solo", 0): "rev-u9-5",
        ("capstone-4-9", 1): "rev-u5-3", ("capstone-4-9", 2): "rev-u9-5",
    }
    assert all(solo_is_audited(solo, SOLO_AUDITS) for solo in selected)


def test_solo_catalog_allows_the_exact_part_name_in_a_hardware_note():
    from sigint101.solos import SOLOS, validate_solo_catalog

    solo = next(item for item in SOLOS if item.id == "u9-solo")
    for note in (SOLO_KIT[9][2], "Attach the supplied LoRa cap to the second node."):
        variant = replace(solo, legs=(replace(solo.legs[0], hardware_note=note),))
        error = None
        try:
            validate_solo_catalog((variant,), {}, require_audit=False)
        except ValueError as exc:
            error = str(exc)
        assert error is None, f"stock part in a Solo hardware note should validate: {error}"


def test_solo_catalog_keeps_other_fields_and_instrument_names_guarded():
    from sigint101.solos import SOLOS, find_leaked_words, validate_solo_catalog

    solo = next(item for item in SOLOS if item.id == "u9-solo")
    leg = solo.legs[0]
    assert "lora" in {hit.lower() for hit in find_leaked_words("LoRa cap")}
    for field in ("title", "band_label", "clue"):
        variant = (replace(solo, title="Listen near the LoRa cap") if field == "title" else
                   replace(solo, legs=(replace(leg, **{field: "Listen near the LoRa cap"}),)))
        with pytest.raises(ValueError, match=rf"{field} leaks? forbidden"):
            validate_solo_catalog((variant,), {}, require_audit=False)
    for note in (
        "Check the LoRa caps.", "Check the lora cap.", "Check the LoRa  cap.", "Listen for LoRa.",
        "Open meshtasticd.", "Use dump1090 with the LoRa cap.", "Use the LoRa cap to read LoRa.",
    ):
        variant = replace(solo, legs=(replace(leg, hardware_note=note),))
        with pytest.raises(ValueError, match="hardware_note leaks forbidden"):
            validate_solo_catalog((variant,), {}, require_audit=False)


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
    """Use shipped signal legs and test-only audits for the pager and two-leg cases."""
    from sigint101.solos import SOLO_AUDITS, SOLOS

    u4, u5, u9 = (next(s for s in SOLOS if s.unit_id == unit) for unit in (4, 5, 9))
    pager = replace(u5.legs[0], instrument="pager", band_hz=((929_000_000, 932_000_000),),
                    band_label="929–932 MHz", clue="High-power FSK paging bursts.",
                    hardware_note="")
    u5 = replace(u5, title="Commercial dispatch solo", legs=(pager,))
    capstone = next(s for s in SOLOS if s.unit_id is None)
    cap_legs = tuple(replace(solo.legs[0], slot=slot, audit_id=capstone.legs[slot].audit_id)
                  for slot, solo in enumerate((u4, u9)))
    capstone = replace(capstone, title="Two-band solo capstone", legs=cap_legs)
    audits = dict(SOLO_AUDITS)
    for leg in capstone.legs:
        old = SOLO_AUDITS[leg.audit_id]
        audits[leg.audit_id] = replace(old, item_revision=leg.item_revision)
    return (u4, u5, u9, capstone), audits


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
        SoloBandLeg,
        forbidden_leak_words,
        validate_solo_catalog,
    )

    solos, audits = _sample_solos_and_audits()
    validate_solo_catalog(solos, audits, require_audit=True)

    # Derived forbidden words include keys, slash-split labels, tools, rack_label, and Meshtastic.
    words = {w.lower() for w in forbidden_leak_words()}
    for expected in ("ism", "rtl_433", "pocsag", "dmr", "p25", "meshtastic",
                     "satdump", "rtl_power", "sstv", "tcpdump"):
        assert expected in words

    # The rack labels feed the derivation: every instrument's label and rack label is a forbidden
    # word, so a rename of a rack label (the pager's is now POCSAG) moves the word with it and
    # the old label no longer lingers in the list.
    from sigint101 import operate as operate_mod
    from sigint101.challenges import rack_label

    for inst in operate_mod.INSTRUMENTS:
        assert inst.label.lower() in words, inst.key
        assert rack_label(inst.key).lower() in words, inst.key
    assert operate_mod.instrument("pager").label.lower() in words
    assert "pager framing" not in words

    base_solo = solos[0]
    base_leg = base_solo.legs[0]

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

    # Self-audit (author == evaluator) rejected (F10).
    audit_id = base_leg.audit_id
    self_audits = {**audits, audit_id: replace(audits[audit_id], author="same", evaluator="same")}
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
        assert body["legs"][0]["passed"] is True
        assert body["legs"][0]["heard"]["instrument"] == "lora"
        assert body["legs"][0]["heard"]["freq_hz"] is None

        # (2) "Try again" after a pass stands down receivers and passes again on fresh start.
        now[0] += 20.0
        assert client.post("/api/solos/u9-solo/start").status_code == 200
        assert lora_stub.running is False and lora_stub.stops == 2
        assert client.get("/api/lora").status_code == 200
        assert lora_stub.starts == 3
        now[0] += 5.0
        lora_stub.emit("!post2")
        assert client.get("/api/solos/u9-solo").json()["legs"][0]["passed"] is True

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
        assert client.get("/api/solos/u5-solo").json()["legs"][0]["passed"] is True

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
        assert client.get("/api/solos/u4-solo").json()["legs"][0]["passed"] is True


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
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        finished = client.get("/api/solos/u4-solo").json()
        assert finished["legs"][0]["passed"] is True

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
        raw_json = json.dumps(payload)
        for secret_key in ("legal_answers", "ambiguous", "supports", "feedback", "allowed",
                           "freq_hz", "rtl_433"):
            assert secret_key not in raw_json, (secret_key, raw_json)
        assert find_leaked_words(raw_json) == []
        # Extract the solo-screen body (excluding script/nav chrome) and confirm no leaks.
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
        assert finished["state"] == "passed", "the solo still waits for a legal call"
        assert payload["passed_before_date"] == "2025-11-28"
        assert "Passed before" in r_solo_html.text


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


# --- 7. Round 4 TDD regressions: exact run identity, attempt_id, and lock ordering ---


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


def test_f2_try_again_at_same_clock_reading_does_not_reuse_pass(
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
        # 1. Start attempt 1, hear a qualifying ISM reception.
        r1 = client.post("/api/solos/u4-solo/start")
        assert r1.status_code == 200
        body1 = r1.json()
        aid1 = body1.get("attempt_id")
        assert isinstance(aid1, str) and aid1, "solo payload must expose durable attempt_id"
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["legs"][0]["passed"] is True
        assert heard["attempt_id"] == aid1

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
        assert "heard" not in body2["legs"][0]

    # 3. Restart console (backfill): old attempt's reception at same clock must not credit #2.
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
        assert body2["passed_before_date"] is not None, "a reception alone must earn pass history"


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
        assert client.get("/api/solos/u4-solo").json()["legs"][0]["passed"] is True
        assert overlap_detected == [], f"order_lock nested with reception_lock: {overlap_detected}"


# --- Round 5 tests: shared events and unbound LoRa callbacks --------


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
        assert client2.get("/api/solos/u9-solo").json()["legs"][0]["passed"] is True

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
    assert [solo.id for solo in audited] == [
        "u4-solo", "u5-solo", "u8-solo", "u9-solo", "capstone-4-9"
    ]
    validate_solo_catalog(audited, SOLO_AUDITS, require_audit=True)


@pytest.mark.parametrize("unit_id", [4, 5, 8, 9])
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
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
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
        assert leg.hardware_note in [unescape(field[1]) for field in _HUNT_GEAR.findall(hunt_html)]
        assert "rtl_433" not in hunt_html

        # Start fresh, hear live 433.92 MHz sensor,.
        now[0] += 10.0
        assert client.post("/api/solos/u4-solo/start").status_code == 200
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        heard = client.get("/api/solos/u4-solo").json()
        assert heard["legs"][0]["passed"] is True
        assert heard["legs"][0]["heard"]["instrument"] == "ism"


def test_u5_solo_catalog_validates_single_leg_us_allocation_sources_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2 (Unit 5): ACARS solo validates, stays hidden unaudited, and leaks nothing."""
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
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
        assert leg.hardware_note in [unescape(field[1]) for field in _HUNT_GEAR.findall(hunt_html)]
        assert "acarsdec" not in hunt_html

        # Start fresh, hear live 131.550 MHz ACARS message,.
        now[0] += 10.0
        assert client.post("/api/solos/u5-solo/start").status_code == 200
        assert client.get("/api/acars").status_code == 200
        client.app.state.acars.drain()
        heard = client.get("/api/solos/u5-solo").json()
        assert heard["legs"][0]["passed"] is True
        assert heard["legs"][0]["heard"]["instrument"] == "acars"


def test_u9_solo_catalog_validates_lora_no_freq_sources_no_leaks_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2 (Unit 9): LoRa solo validates with band_hz=(), stays hidden, and leaks nothing."""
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
    assert re.search(r"\bsecond\s+mesh\s+node\b", leg.hardware_note, re.I), leg.hardware_note

    # Disjoint from Units 4 and 5 for future Slice 3 capstone composition.
    u4 = next(s for s in SOLOS if s.id == "u4-solo")
    u5 = next(s for s in SOLOS if s.id == "u5-solo")
    assert leg.instrument not in {u4.legs[0].instrument, u5.legs[0].instrument}

    # Hunt fields leak no instrument, tool, or mesh software name (Unit 9's own title is Mesh).
    assert get_unit(9).title == "Mesh"
    for field_text in (u9.title, leg.band_label, leg.clue,
                       _gear_without_part_name(leg.hardware_note)):
        assert find_leaked_words(field_text) == [], field_text
        for forbidden in ("meshtastic", "meshtasticd", "lora"):
            assert not re.search(rf"\b{forbidden}\b", field_text, re.I), (forbidden, field_text)

    # An unaudited catalog validates structurally but does not pass the audit gate.
    validate_solo_catalog(SOLOS, {}, require_audit=False)
    assert solo_is_audited(u9, {}) is False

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
            leak_scan = _payload_without_gear_part_name(payload)
            assert find_leaked_words(leak_scan) == [], (state_step, leak_scan)

        hunt_html = client.get("/unit/9/solo").text
        assert "902\u2013928 MHz" in hunt_html
        assert leg.hardware_note in [unescape(field[1]) for field in _HUNT_GEAR.findall(hunt_html)]
        leak_scan = _hunt_without_gear_part_name(hunt_html)
        for _, gear, _ in _HUNT_GEAR.findall(leak_scan):
            assert find_leaked_words(unescape(gear)) == [], gear
        for forbidden in ("meshtastic", "meshtasticd", "lora"):
            assert not re.search(rf"\b{forbidden}\b", leak_scan, re.I), (forbidden, leak_scan)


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
        assert c2.get("/api/solos/u4-solo").json()["legs"][0]["passed"] is True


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
        assert client.get("/api/solos/u9-solo").json()["legs"][0]["passed"] is True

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
        assert client.get("/api/solos/u9-solo").json()["legs"][0]["passed"] is True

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
        assert client.get("/api/solos/u9-solo").json()["legs"][0]["passed"] is True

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

    # Every capstone leg carries its unit leg unchanged, with only its own
    # slot and its own audit_id (reused, never forked).
    seen_audit_ids: set[str] = set()
    for slot, (cap_leg, unit_leg) in enumerate(zip(cap.legs, unit_legs, strict=True)):
        assert cap_leg.slot == slot
        assert cap_leg.audit_id != unit_leg.audit_id
        assert cap_leg.audit_id not in seen_audit_ids
        seen_audit_ids.add(cap_leg.audit_id)
        assert cap_leg == replace(unit_leg, slot=slot, audit_id=cap_leg.audit_id)
        assert cap_leg.item_revision == unit_leg.item_revision

    # Leak-free hunt copy and structural catalog validation.
    assert find_leaked_words(cap.title) == []
    for leg in cap.legs:
        for text in (leg.band_label, leg.clue, _gear_without_part_name(leg.hardware_note)):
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
        leak_scan = unescape(re.sub(r"<[^>]*>", " ", _hunt_without_gear_part_name(card)))
        assert not find_leaked_words(leak_scan), leak_scan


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
    """Three independent band receptions, Home entry, and rack Back."""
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
            leak_scan = _payload_without_gear_part_name(snap)
            assert find_leaked_words(leak_scan) == [], (phase, leak_scan)

        # Start a fresh 45-minute capstone attempt.
        now[0] += 10.0
        r_start = client.post("/api/solos/capstone-4-9/start")
        assert r_start.status_code == 200
        started = r_start.json()
        assert started["state"] == "active"
        assert started["window_s"] == 2700
        attempt_id = started["attempt_id"]

        # Two receptions of Unit 4's 433 MHz signal fill ONLY leg 0 (never leg 1 or leg 2).
        now[0] += 5.0
        assert client.get("/api/decode").status_code == 200
        client.app.state.decoder.drain()
        after_u4 = client.get("/api/solos/capstone-4-9").json()
        assert [leg["passed"] for leg in after_u4["legs"]] == [True, False, False]
        assert after_u4["legs"][0]["heard"]["instrument"] == "ism"

        with closing(sqlite3.connect(tmp_path / "audited-capstone" / "progress.db")) as db:
            pass_rows = db.execute(
                "SELECT solo_id, attempt_id, band_slot FROM solo_passes "
                "WHERE solo_id=? AND attempt_id=? ORDER BY band_slot",
                ("capstone-4-9", attempt_id),
            ).fetchall()
        assert pass_rows == [("capstone-4-9", attempt_id, 0)]

        # Leg 1 then leg 2 complete the remaining independent band receptions.
        now[0] += 10.0
        assert client.get("/api/acars").status_code == 200
        client.app.state.acars.drain()
        after_u5 = client.get("/api/solos/capstone-4-9").json()
        assert [leg["passed"] for leg in after_u5["legs"]] == [True, True, False]
        assert after_u5["legs"][1]["heard"]["instrument"] == "acars"

        now[0] += 10.0
        assert client.get("/api/lora").status_code == 200
        stub_lora.emit()
        after_u9 = client.get("/api/solos/capstone-4-9").json()
        assert all(leg["passed"] for leg in after_u9["legs"])
        assert after_u9["legs"][2]["heard"]["instrument"] == "lora"
        assert after_u9["state"] == "passed", "all three bands were heard without a legal call"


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


def test_u8_solo_catalog_validates_single_leg_us_allocation_sources_and_stays_hidden_unaudited(
    tmp_path, monkeypatch
):
    """Slice 2b (Unit 8): SSTV solo validates on 70 cm, stays hidden unaudited, leaks nothing."""
    from sigint101 import operate
    from sigint101.solos import (
        FORBIDDEN_INSTRUMENTS,
        SOLOS,
        SoloAuditRecord,
        find_leaked_words,
        qualifies_leg,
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

    # An unaudited catalog validates structurally but does not pass the audit gate.
    validate_solo_catalog(SOLOS, {}, require_audit=False)
    assert solo_is_audited(u8, {}) is False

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

    # The audit gate hides Unit 8 on every solo route when the audit is absent.
    with TestClient(
        create_app(
            pack_dir=console.PACK_DIR,
            data_dir=tmp_path / "hidden-u8",
            probe=_absent,
            solo_audits={},
        )
    ) as hidden_client:
        assert "data-solo-tile" not in hidden_client.get("/unit/8").text
        assert hidden_client.get("/unit/8/solo").status_code == 404
        assert hidden_client.get("/api/solos/u8-solo").status_code == 404
        assert hidden_client.post("/api/solos/u8-solo/start").status_code == 404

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

        # Start fresh, hear live 437.550 MHz SSTV image,.
        now[0] += 10.0
        assert client.post("/api/solos/u8-solo/start").status_code == 200
        assert client.get("/api/sstv").status_code == 200
        client.app.state.sstv.drain()
        heard = client.get("/api/solos/u8-solo").json()
        assert heard["legs"][0]["passed"] is True
        assert heard["legs"][0]["heard"]["instrument"] == "sstv"
        assert heard["legs"][0]["heard"]["freq_hz"] == DEFAULT_SSTV_HZ
