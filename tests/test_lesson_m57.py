# ABOUTME: Contract and claim tests for Lesson 57 ("Meet the Baofeng Handhelds"), Unit 14's opener.
# ABOUTME: Guards intro shape, FM waterfall, Baofeng badge, A/B vs TDR, charging, and sources.

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from html import unescape
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.spectrum import DEFAULT_HIGH, DEFAULT_LOW
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, wrapped_lines
from tests.test_lesson_answers import VERDICT_MAX_CHARS
from tests.test_lesson_reading_load import (
    EXPLAIN_MAX_WORDS,
    NARRATION_MAX_WORDS,
    _check_unsealed_copy,
)
from tests.test_templates import _grid_tiles, _section
from tests.test_voice import _learner_texts

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "57-meet-baofeng.yaml"
FRAME_MAX_WORDS = 141

# Documented bench pins (starting values from maker manuals and CHIRP; not confirmed on kit).
UV5R_FM_KEY = "CALL"
UV5RM_FM_KEY = "SK1"  # short press, 5RM manual §4.4 (documented)
TDR_MENU = 7
UV5R_SQL_RANGE = (0, 9)
UV5R_CHARGE = "cradle"
USB_C_PACK_CHARGE = "separate USB-C charger"
UV5RM_FACE = ("colour screen", "USB-C")
MONO_SCREEN_MODEL = "UV-5R"
UV5R_MEMORIES = 128
UV5RM_MEMORIES = 999

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)

# --- claim helper (A/B vs TDR, antenna-before-power, charging, variants, sweep hops) ---------

_VFO_MR_RE = re.compile(
    r"\bVFO/MR\b[^.?!]*\b(?:frequency|frequencies)\b[^.?!]*\b(?:saved\s+channel|channel|memory)\b"
    r"|\bVFO/MR\b[^.?!]*\b(?:saved\s+channel|channel|memory)\b[^.?!]*\b(?:frequency|frequencies)\b",
    re.I,
)
_AB_ROW_RE = re.compile(
    r"\bA/B\b[^.?!]*\b(?:top\s+or\s+bottom|upper\s+or\s+lower|active)\s+(?:row|line)\b",
    re.I,
)
_TDR_DUAL_WATCH_RE = re.compile(
    r"\b(?:dual\s+watch|TDR)\b[^.?!]*\b(?:menu\s+" + str(TDR_MENU) + r")\b[^.?!]*"
    r"\b(?:checks?\s+both\s+(?:rows|lines)\s+in\s+turn|alternates?\s+between\s+both\s+(?:rows|lines))\b"
    r"|\bTDR\b[^.?!]*\bchecks?\s+both\s+(?:rows|lines)\s+in\s+turn\b",
    re.I,
)
_TDR_MENU_RE = re.compile(
    r"\b(?:TDR|dual\s+watch)\b[^.?!]*\bmenu\s+" + str(TDR_MENU) + r"\b"
    r"|\bmenu\s+" + str(TDR_MENU) + r"\b[^.?!]*\b(?:TDR|dual\s+watch)\b",
    re.I,
)
_AB_IS_DUAL_WATCH_DEFECT_RE = re.compile(
    r"\bA/B\b[^.?!]*\b(?:for|turns?\s+on|enables?|starts?|is)\s+dual\s+watch\b"
    r"|\bpress\s+A/B\s+to\s+(?:monitor|watch)\s+both\b",
    re.I,
)
_ANTENNA_BEFORE_POWER_RE = re.compile(
    r"\bantenna\b[^.?!]*\bbefore\b[^.?!]*\bpower\b"
    r"|\bantenna\s+on\s+first\b",
    re.I,
)
_CRADLE_CHARGE_RE = re.compile(
    r"\b(?:classic|UV-5R)\b[^.?!]*\b" + re.escape(UV5R_CHARGE) + r"\b"
    r"|\b" + re.escape(UV5R_CHARGE) + r"\b[^.?!]*\b(?:classic|UV-5R)\b",
    re.I,
)
_USBC_SEPARATE_CHARGE_RE = re.compile(
    r"\bUSB-C\b[^.?!]*\bseparate\s+(?:USB-C\s+)?charger\b"
    r"|\bseparate\s+USB-C\s+charger\b",
    re.I,
)
_CHARGE_FROM_RECON_DEFECT_RE = re.compile(
    r"\bcharge\b[^.?!]*\b(?:directly\s+)?(?:from|on|via|through)\s+the\s+(?:reference\s+)?Recon\b"
    r"|\bplug\b[^.?!]*\binto\s+the\s+(?:reference\s+)?Recon(?:'s)?\s+USB\s+port\s+to\s+charge\b",
    re.I,
)
_VARIANT_5RM_FACE_RE = re.compile(
    r"\b(?:colour|color)\s+screen\b[^.?!]*\bUSB-C\b[^.?!]*\b(?:5RM|UV-5RM)\b"
    r"|\b(?:5RM|UV-5RM)\b[^.?!]*\b(?:colour|color)\s+screen\b[^.?!]*\bUSB-C\b",
    re.I,
)
_VARIANT_MONO_RE = re.compile(
    r"\b(?:mono[- ]screen|monochrome|black-and-white\s+screen)\b[^.?!]*\b"
    + re.escape(MONO_SCREEN_MODEL)
    + r"\b|\b"
    + re.escape(MONO_SCREEN_MODEL)
    + r"\b[^.?!]*\b(?:mono[- ]screen|monochrome|black-and-white\s+screen)\b",
    re.I,
)
_FM_KEYS_DEMO_RE = re.compile(
    r"\b" + re.escape(UV5R_FM_KEY) + r"\b[^.?!]*\b" + re.escape(UV5RM_FM_KEY) + r"\b"
    r"|\b" + re.escape(UV5RM_FM_KEY) + r"\b[^.?!]*\b" + re.escape(UV5R_FM_KEY) + r"\b",
    re.I,
)
_DOCUMENTED_VARIANT_RE = re.compile(r"\bdocumented\b", re.I)
_SWEEP_HOPS_RE = re.compile(
    r"\b20\s*MHz\b[^.?!]*\b(?:hops?|steps?)\b[^.?!]*\b(?:one\s+row|sweep|view)\b"
    r"|\beight\s+2\.5\s*MHz\s+(?:hops?|steps?)\b",
    re.I,
)
_INSTANTANEOUS_20MHZ_DEFECT_RE = re.compile(
    r"\b20\s*MHz\b[^.?!]*\b(?:instantaneous(?:ly)?|in\s+one\s+(?:instant|single\s+capture|snapshot|sample))\b"
    r"|\bcaptures?\s+(?:all\s+)?20\s*MHz\s+(?:at\s+once|instantaneously|in\s+one\s+sample)\b",
    re.I,
)
_SQL_RANGE_RE = re.compile(
    r"\b(?:SQL|squelch)\b[^.?!]*\b"
    + str(UV5R_SQL_RANGE[0])
    + r"\s*(?:to|[-–—])\s*"
    + str(UV5R_SQL_RANGE[1])
    + r"\b",
    re.I,
)
_MEMORIES_RE = re.compile(
    r"\b" + str(UV5R_MEMORIES) + r"\s+(?:channels|memories)\b.*\b"
    + str(UV5RM_MEMORIES) + r"\s+(?:channels|memories)\b",
    re.I | re.S,
)
_QUIET_OR_MISSING_EXIT_RE = re.compile(
    r"\b(?:no\s+handheld|no\s+trace|only\s+one\s+working|either\s+side\s+is\s+quiet)\b[^.!]*"
    r"\b(?:Next\s+step|note\s+it)\b",
    re.I,
)


def _check_m57_claims(
    *, frame: str, demo: str, try_text: str, observe: str, explain: str, full: str
) -> list[str]:
    issues: list[str] = []
    if not _VFO_MR_RE.search(frame):
        issues.append("frame must distinguish VFO/MR frequency mode from saved channel mode")
    if not _AB_ROW_RE.search(frame):
        issues.append("frame must state that A/B selects the active top or bottom row")
    if not (_TDR_DUAL_WATCH_RE.search(frame) and _TDR_MENU_RE.search(frame)):
        issues.append(f"frame must distinguish TDR (menu {TDR_MENU}) checking both rows in turn")
    if _AB_IS_DUAL_WATCH_DEFECT_RE.search(full):
        issues.append("copy must not treat A/B as dual watch")
    if not _ANTENNA_BEFORE_POWER_RE.search(frame):
        issues.append("frame must require fitting the antenna before power")
    if not _CRADLE_CHARGE_RE.search(frame):
        issues.append("frame must specify cradle charging for a classic UV-5R pack")
    if not _USBC_SEPARATE_CHARGE_RE.search(frame):
        issues.append("frame must specify a separate charger for a USB-C battery pack")
    if _CHARGE_FROM_RECON_DEFECT_RE.search(full):
        issues.append("copy must not instruct charging the handheld from the reference Recon")
    if not (_VARIANT_5RM_FACE_RE.search(frame) and _VARIANT_MONO_RE.search(frame)):
        issues.append("frame must state the variant face rule (colour+USB-C vs mono UV-5R)")
    if not _FM_KEYS_DEMO_RE.search(demo):
        issues.append(f"demo must name FM key variants {UV5R_FM_KEY} and {UV5RM_FM_KEY}")
    if not _DOCUMENTED_VARIANT_RE.search(demo) or not _DOCUMENTED_VARIANT_RE.search(explain):
        issues.append("variant pins must be labelled as documented rather than confirmed on kit")
    if not _SWEEP_HOPS_RE.search(explain):
        issues.append("explain must describe the 20 MHz sweep as successive hops into one row")
    if _INSTANTANEOUS_20MHZ_DEFECT_RE.search(full):
        issues.append("copy must not describe the 20 MHz sweep as one instantaneous capture")
    if not _SQL_RANGE_RE.search(explain):
        issues.append(f"explain must state classic UV-5R SQL range {UV5R_SQL_RANGE}")
    if not _MEMORIES_RE.search(explain):
        issues.append(f"explain must distinguish {UV5R_MEMORIES} vs {UV5RM_MEMORIES} channels")
    if not (
        _QUIET_OR_MISSING_EXIT_RE.search(try_text) and _QUIET_OR_MISSING_EXIT_RE.search(observe)
    ):
        issues.append("try and observe must tell the learner how to continue when quiet or missing")
    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 57 pack ({PACK.name}): must teach Meet the Baofeng Handhelds"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 57 pack ({PACK.name}): must cite maker manuals and CHIRP sources"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m57_pack_is_a_valid_intro_lesson():
    lesson = _load_pack()
    assert lesson.id == 57
    assert lesson.slug == "meet-baofeng"
    assert lesson.title == "Meet the Baofeng Handhelds"
    assert lesson.type == "intro"
    assert lesson.stage_order == (*REQUIRED_STAGES["intro"], "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must be non-empty"

    assert len(lesson.stages["frame"].split()) <= FRAME_MAX_WORDS
    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    for stage in ("demo", "try", "observe"):
        body = lesson.stages[stage]
        assert len(body.split()) <= NARRATION_MAX_WORDS, stage
        assert len(wrapped_lines(body, BAND_WIDTH)) <= BAND_MAX_LINES, stage

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["louder-audio", "many-stations", "more-power"]
    assert lesson.answer == ("many-stations",)
    assert keys.index(lesson.answer[0]) == 1  # position B
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["vfo-mr", "ab", "ptt"]
    assert lesson.check["answer"] == "vfo-mr"
    assert check_keys.index(lesson.check["answer"]) == 0  # position A
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m57_uses_default_fm_waterfall_and_baofeng_badge(tmp_path):
    lesson = _load_pack()
    assert lesson.hardware == ["rtl-sdr", "baofeng"]
    assert lesson.panels == []
    assert lesson.tune is None
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"
    assert lesson.hardware_badges == ["Baofeng"]

    # Default FM sweep plan: 88 / 98 / 108 MHz, separate from the pending 100.300 MHz dial target.
    assert (DEFAULT_LOW, (DEFAULT_LOW + DEFAULT_HIGH) // 2, DEFAULT_HIGH) == (
        88_000_000, 98_000_000, 108_000_000,
    )

    app = create_app(
        pack_dir=PACK.parent,
        data_dir=tmp_path,
        probe=lambda: RadioProbe(False, "lsusb", "test"),
    )
    with TestClient(app) as client:
        unit_resp = client.get("/unit/14")
        assert unit_resp.status_code == 200
        tiles = {
            m.group(1): inner
            for tag, inner in _grid_tiles(unit_resp.text)
            if (m := re.search(r'\bhref="(/lesson/\d+)"', tag))
        }
        assert "/lesson/57" in tiles
        needs = re.findall(r'class="tile__need"[^>]*>\s*([^<]*?)\s*<', tiles["/lesson/57"])
        assert needs == ["Baofeng"]

        lesson_resp = client.get("/lesson/57")
        assert lesson_resp.status_code == 200
        predict = _section(lesson_resp.text, "predict")
        axis = re.search(r'<div class="waterfall__axis"[^>]*>(.*?)</div>', predict, re.S)
        assert axis, "expected planned sweep axis in Lesson 57 Predict"
        parts = re.findall(r"<(?:span|b)\b[^>]*>(.*?)</(?:span|b)>", axis.group(1), re.S)
        ticks = tuple(
            int(Decimal(re.search(r"(\d+(?:\.\d+)?)", unescape(p)).group(1)) * Decimal(1_000_000))
            for p in parts
        )
        assert ticks == (88_000_000, 98_000_000, 108_000_000)
        assert "Planned sweep" in unescape(parts[1])
        assert "100.300" in _section(lesson_resp.text, "observe")


def test_m57_distinguishes_ab_from_tdr_and_covers_antenna_and_charging():
    # Both-directions probes run before pack presence so the claim guard itself is verified.
    good_a = {
        "frame": (
            "New unit, comrade. Fit the antenna before power. A colour screen and USB-C mark the "
            "later 5RM family; treat a mono-screen handheld as a UV-5R. Charge a classic pack in "
            "its cradle. For a USB-C pack, use a separate USB-C charger and leave the Recon's USB "
            "free. VFO/MR switches between typing a frequency and picking a saved channel. A/B "
            "picks the top or bottom row. Dual watch (TDR, menu 7 on documented models) checks "
            "both rows in turn."
        ),
        "demo": "Sweeps 88-108 MHz. Tap CALL on UV-5R or SK1 on a documented 5RM for FM.",
        "try_text": "Press VFO/MR and A/B. No handheld or no trace? Tap Next step.",
        "observe": "Handheld plays one channel. Only one working or no trace? Tap Next step.",
        "explain": (
            "The Recon sweeps 20 MHz in eight 2.5 MHz hops into one row. On a classic UV-5R, "
            "SQL runs 0 to 9 and memory holds 128 channels. Documented UV-5RM sets hold 999 "
            "channels."
        ),
    }
    good_a["full"] = " ".join(good_a.values())
    assert _check_m57_claims(**good_a) == []

    good_b = {
        "frame": (
            "Attach the antenna before power. A 5RM has a colour screen and USB-C, while a "
            "monochrome UV-5R uses its desktop cradle and a USB-C pack uses a separate charger. "
            "VFO/MR toggles memory channels and frequency entry. A/B chooses the active line, "
            "and menu 7 TDR checks both lines in turn."
        ),
        "demo": "Use SK1 on a documented 5RM or CALL on UV-5R for broadcast FM.",
        "try_text": "No handheld? Note it and tap Next step.",
        "observe": "No trace? Note it and tap Next step.",
        "explain": (
            "The 20 MHz sweep steps through hops into one view. Classic SQL spans 0-9 with 128 "
            "memories; documented 5RM builds store 999 memories."
        ),
    }
    good_b["full"] = " ".join(good_b.values())
    assert _check_m57_claims(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["full"] = " ".join(
            case[k] for k in ("frame", "demo", "try_text", "observe", "explain")
        )
        return _check_m57_claims(**case)

    assert any("A/B as dual watch" in i for i in _mutate(
        frame=good_a["frame"] + " Press A/B for dual watch."
    ))
    assert any("charging the handheld from the reference Recon" in i for i in _mutate(
        frame=good_a["frame"] + " Charge the battery directly from the Recon."
    ))
    assert any("instantaneous capture" in i for i in _mutate(
        explain=good_a["explain"] + " It captures all 20 MHz instantaneously."
    ))
    assert any("antenna before power" in i for i in _mutate(
        frame=good_a["frame"].replace("Fit the antenna before power.", "Turn the knob on.")
    ))
    assert any("FM key variants" in i for i in _mutate(
        demo="The Recon sweeps 88-108 MHz on a documented 5RM."
    ))
    assert any("TDR" in i for i in _mutate(
        frame=good_a["frame"].replace(
            "Dual watch (TDR, menu 7 on documented models) checks both rows in turn.", ""
        )
    ))

    lesson = _load_pack()
    full_text = "\n".join(text for _, text in _learner_texts(lesson))
    issues = _check_m57_claims(
        frame=lesson.stages["frame"],
        demo=lesson.stages["demo"],
        try_text=lesson.stages["try"],
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        full=full_text,
    )
    assert issues == [], f"Lesson 57 claim issues: {issues}"


def test_m57_cites_maker_and_chirp_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 57 must declare a non-empty sources list"
    urls: list[str] = []
    for entry in sources:
        assert isinstance(entry, dict)
        assert isinstance(entry.get("title"), str) and entry["title"].strip()
        url = entry.get("url", "")
        assert isinstance(url, str) and url.startswith("https://"), f"non-HTTPS source: {url!r}"
        read_val = entry.get("read")
        assert isinstance(read_val, str), f"source read date must be a quoted ISO string: {entry!r}"
        date.fromisoformat(read_val)
        urls.append(url)

    assert any("baofengradio.com" in u or "baofeng.s3.amazonaws.com" in u for u in urls), (
        f"missing Baofeng maker manual/spec source: {urls!r}"
    )
    assert any("device.report/manual/" in u for u in urls), (
        f"missing 5RM manual source: {urls!r}"
    )
    assert any("github.com/kk7ds/chirp" in u for u in urls), (
        f"missing CHIRP driver source: {urls!r}"
    )
