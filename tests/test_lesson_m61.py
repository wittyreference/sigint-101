# ABOUTME: Contract and claim tests for Lesson 61 ("Handheld Beside the Recon").
# ABOUTME: Guards 2m simplex waterfall math, L28 transmit template, overload honesty, and sources.

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.spectrum import hop_plan, validate_target_span
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, wrapped_lines
from tests.test_legal_surfaces_retired import RETIRED_LAW
from tests.test_lesson_answers import VERDICT_MAX_CHARS
from tests.test_lesson_reading_load import (
    EXPLAIN_MAX_WORDS,
    NARRATION_MAX_WORDS,
    _check_unsealed_copy,
)
from tests.test_voice import _learner_texts

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "61-baofeng-with-recon.yaml"
FRAME_MAX_WORDS = 141

# Documented constants for the optional handheld simplex call.
SIMPLEX_MEMORY = "CALL2M"
TX_POWER_LABEL = "Low"
TX_POWER_MENU = "TXP"  # classic menu 2, 5RM documentation label; select saved Low memory in MR
PTT_SEQUENCE = ("hold PTT", "pause", "speak", "release", "listen")
BANDS = ("2 m", "70 cm")
DUMMY_LOAD_OHMS = 50

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)

# --- claim helper modeled on tests/test_lesson_m28.py:118-154 ------------------------------

_COURSE_NEVER_KEYS_RE = re.compile(
    r"\bcourse\b[^.?!]*\b(?:never|does\s+not|doesn't)\b[^.?!]*\bkeys?\b",
    re.I,
)
_COURSE_NEVER_CHANGES_SETTINGS_RE = re.compile(
    r"\bcourse\b[^.?!]*\b(?:never|does\s+not|doesn't)\b[^.?!]*\bchanges?\b[^.?!]*\bsettings?\b",
    re.I,
)
_ANTENNA_OR_LOAD_FIRST_RE = re.compile(
    r"\b(?:fit|attach|connect)\b[^.?!]*\bantenna\s+or\s+(?:a\s+)?(?:50-ohm\s+(?:dummy\s+)?)?load\b"
    r"[^.?!]*\bfirst\b"
    r"|\bantenna\s+or\s+load\b[^.?!]*\b(?:first|before\s+(?:keying|power|PTT))\b",
    re.I,
)
_SEPARATION_PROTECTS_RECON_RE = re.compile(
    r"\b(?:apart|separated|separation)\b[^.?!]*\b(?:Recon(?:'s)?\s+SDR\s+antenna|SDR\s+antenna)\b"
    r"[^.?!]*\bprotect\b[^.?!]*\binput\b"
    r"|\bkeep(?:ing)?\b[^.?!]*\bantenna\w*\s+apart\s+from\s+the\s+(?:reference\s+)?Recon(?:'s)?"
    r"\s+SDR\s+antenna\b",
    re.I,
)
_CALL2M_LOW_RE = re.compile(
    r"\b" + re.escape(SIMPLEX_MEMORY) + r"\b[^.?!]*\b" + re.escape(TX_POWER_LABEL) + r"\b"
    r"|\b" + re.escape(TX_POWER_LABEL) + r"\b[^.?!]*\b" + re.escape(SIMPLEX_MEMORY) + r"\b",
    re.I,
)
_PTT_REQUESTS_TX_RE = re.compile(
    r"\bPTT\b[^.?!]*\brequests?\s+transmission\b[^.?!]*\btransmit-enabled\s+channel\b",
    re.I,
)
_BCL_INHIBITS_RE = re.compile(
    r"\b(?:BCL|Busy\s+Channel\s+Lock)\b[^.?!]*\bbusy\b[^.?!]*\b(?:stop|inhibit|prevent)\b"
    r"|\b(?:stop|inhibit|prevent)\b[^.?!]*\b(?:BCL|Busy\s+Channel\s+Lock)\b",
    re.I,
)
_VOX_KEYS_RE = re.compile(
    r"\bVOX\b[^.?!]*\bkey\b[^.?!]*\benabled\b"
    r"|\bVOX\b[^.?!]*\benabled\b[^.?!]*\bkey\b",
    re.I,
)
_DUMMY_LOAD_50_RE = re.compile(
    r"\b" + str(DUMMY_LOAD_OHMS) + r"[- ]ohm\s+dummy\s+load\b",
    re.I,
)
_HYPOTHETICAL_OVERLOAD_RE = re.compile(
    r"\b(?:thought\s+experiment|hypothetical)\b",
    re.I,
)

# Forbidden contrary claims across concept, all stages, verdict, and every check prompt/why.
_RECEIVE_ONLY_LESSON_DEFECT_RE = re.compile(
    r"\b(?:this\s+)?lesson\s+is\s+(?:receive-only|for\s+listening)\b"
    r"|\bfor\s+listening\b"
    r"|\bleave\s+(?:it|the\s+setting)\s+as\s+it\s+is\b",
    re.I,
)
_ALWAYS_KEYS_DEFECT_RE = re.compile(
    r"\b(?:transmits?|keys?)\s+(?:whenever|every\s+time)\s+you\s+press\s+(?:push-to-talk|PTT)\b"
    r"|\bPTT\s+always\s+(?:keys?|transmits?)\b",
    re.I,
)
_TRACE_PROVES_OVERLOAD_DEFECT_RE = re.compile(
    r"(?<!not\s)(?<!never\s)(?<!doesn't\s)(?<!cannot\s)\b(?:proves?|confirms?)\s+overload\b",
    re.I,
)
_NUMERIC_DAMAGE_OR_DISTANCE_DEFECT_RE = re.compile(
    r"[+-]?\d+\s*dBm\b[^.?!]*\b(?:damage|survival|overload)\b"
    r"|\b(?:damage|survival|overload)\b[^.?!]*[+-]?\d+\s*dBm\b"
    r"|\b(?:at\s+least\s+)?\d+\s*(?:m|metres?|meters?|feet|ft|cm)\b[^.?!]*"
    r"\b(?:safe|separation|away\s+to\s+protect)\b"
    r"|\bsafe\s+(?:bench\s+)?(?:distance|separation)\s+(?:is|of)\s+\d+",
    re.I,
)


def _check_ptt_sequence_order(frame: str) -> str | None:
    positions: list[tuple[str, int]] = []
    lower = frame.lower()
    cursor = 0
    for step in PTT_SEQUENCE:
        match = re.search(r"\b" + re.escape(step.lower()) + r"\b", lower[cursor:])
        if not match:
            return f"frame missing ordered PTT sequence {PTT_SEQUENCE!r} (failed at {step!r})"
        positions.append((step, cursor + match.start()))
        cursor += match.end()
    return None


def _check_m61_claims(
    *, frame: str, observe: str, explain: str, full: str
) -> list[str]:
    issues: list[str] = []

    # Guard (b): Frame teaches the M28-style optional call sequence without course transmit/edits.
    if not _COURSE_NEVER_KEYS_RE.search(frame):
        issues.append("frame must state that the course never keys the radio")
    if not _COURSE_NEVER_CHANGES_SETTINGS_RE.search(frame):
        issues.append("frame must state that the course never changes radio settings")
    antenna_match = _ANTENNA_OR_LOAD_FIRST_RE.search(frame)
    if not antenna_match:
        issues.append("frame must place fitting an antenna or load first")
    if not _SEPARATION_PROTECTS_RECON_RE.search(frame):
        issues.append(
            "frame must teach separation from the Recon's SDR antenna to protect its input"
        )
    call_match = _CALL2M_LOW_RE.search(frame)
    if not call_match:
        issues.append(f"frame must select {SIMPLEX_MEMORY} with saved {TX_POWER_LABEL} power")
    if not re.search(r"\b" + re.escape(TX_POWER_MENU) + r"\b", frame):
        issues.append(f"frame must name {TX_POWER_MENU} transmit power setting")
    seq_issue = _check_ptt_sequence_order(frame)
    if seq_issue:
        issues.append(seq_issue)
    if antenna_match and call_match and antenna_match.start() >= call_match.start():
        issues.append("frame must put antenna/load protection before CALL2M and PTT steps")
    for band in BANDS:
        if not re.search(r"\b" + re.escape(band) + r"\b", frame, re.I):
            issues.append(f"frame must name the {band} band")
    if "LEGAL-NOTICE.md" not in frame:
        issues.append("frame must carry the LEGAL-NOTICE.md pointer")

    # Guard (a): PTT, BCL, and VOX handset behaviour.
    if not _PTT_REQUESTS_TX_RE.search(frame):
        issues.append("frame must explain PTT requests transmission on a transmit-enabled channel")
    if not _BCL_INHIBITS_RE.search(frame):
        issues.append("frame must note BCL can inhibit PTT on a busy channel")
    if not _VOX_KEYS_RE.search(frame):
        issues.append("frame must note VOX can key when enabled")

    # Guard (c): Honest hypothetical overload scope + 50-ohm dummy load.
    if not _HYPOTHETICAL_OVERLOAD_RE.search(observe):
        issues.append("observe must call the overload example hypothetical / a thought experiment")
    if not _HYPOTHETICAL_OVERLOAD_RE.search(explain):
        issues.append("explain must call the overload example hypothetical / a thought experiment")
    if not _DUMMY_LOAD_50_RE.search(explain):
        issues.append(f"explain must note a {DUMMY_LOAD_OHMS}-ohm dummy load")

    # Contrary-claim rejections across every learner-visible field.
    if _RECEIVE_ONLY_LESSON_DEFECT_RE.search(full):
        issues.append(
            "copy must not revert to receive-only / 'for listening' / 'leave it as it is'"
        )
    if _ALWAYS_KEYS_DEFECT_RE.search(full):
        issues.append("copy must not claim PTT always transmits whenever pressed")
    if _LOCKOUT_RE.search(full):
        issues.append("copy must not use course lockout phrasing")
    if RETIRED_LAW.search(full):
        issues.append("copy must not include extra operating-law prose beyond LEGAL-NOTICE.md")
    if _TRACE_PROVES_OVERLOAD_DEFECT_RE.search(full):
        issues.append("copy must not treat a waterfall trace as proof of overload")
    if _NUMERIC_DAMAGE_OR_DISTANCE_DEFECT_RE.search(full):
        issues.append("copy must not prescribe a numeric damage level or safe separation distance")

    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 61 pack ({PACK.name}): must teach Handheld Beside the Recon"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 61 pack ({PACK.name}): must cite Baofeng, ARRL, and RTL-SDR sources"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m61_pack_is_a_valid_intro_lesson_on_2m_simplex_waterfall():
    lesson = _load_pack()
    assert lesson.id == 61
    assert lesson.slug == "baofeng-with-recon"
    assert lesson.title == "Handheld Beside the Recon"
    assert lesson.type == "intro"
    assert lesson.stage_order == (*REQUIRED_STAGES["intro"], "check")
    assert lesson.hardware == ["rtl-sdr", "baofeng"]
    assert lesson.panels == []
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"

    assert len(lesson.stages["frame"].split()) <= FRAME_MAX_WORDS
    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    for stage in ("demo", "try", "observe"):
        body = lesson.stages[stage]
        assert len(body.split()) <= NARRATION_MAX_WORDS, stage
        assert len(wrapped_lines(body, BAND_WIDTH)) <= BAND_MAX_LINES, stage

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["overload", "clean-line", "no-effect"]
    assert lesson.answer == ("overload",)
    assert keys.index(lesson.answer[0]) == 0  # position A
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["high-power", "fit-antenna", "open-sql"]
    assert lesson.check["answer"] == "fit-antenna"
    assert check_keys.index(lesson.check["answer"]) == 1  # position B
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    # Tune geometry: 146.520 MHz target with DC offset at 146.55125 MHz (31.25 kHz clear).
    assert lesson.tune is not None
    t = lesson.tune
    assert (t["center_hz"], t["span_hz"], t["step_hz"], t["bin_hz"]) == (
        146_520_000, 1_000_000, 5_000, 12_500,
    )
    low, high, bin_size = validate_target_span(
        t["center_hz"], t["high_hz"] - t["low_hz"], t["bin_hz"]
    )
    assert (low, high, bin_size) == (146_051_250, 147_051_250, 12_500)
    midpoint = (low + high) // 2
    assert midpoint == 146_551_250
    assert t["center_hz"] != midpoint  # dial target and shifted midpoint differ

    plan = hop_plan(low, high, bin_size)
    assert plan.centres == [146_551_250]
    assert plan.bins == 128
    assert plan.step == 7812.5
    assert abs(plan.centres[0] - t["center_hz"]) == 31_250

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m61_follows_m28_transmit_template_and_honest_overload_scope():
    good_a = {
        "frame": (
            "The course never keys the radio. The course never changes radio settings. Fit an "
            "antenna or load first. Keep the transmitting antenna apart from the Recon's SDR "
            "antenna to protect its input. For a simplex call, select CALL2M in Channel (MR) mode "
            "with Low power saved. TXP is the transmit power setting. Hold PTT, pause, speak, "
            "release, then listen. PTT requests transmission on a transmit-enabled channel. A "
            "receive-only channel or Busy Channel Lock (BCL) on a busy channel can stop PTT from "
            "keying. VOX can key when enabled. These radios use 2 m and 70 cm. See LEGAL-NOTICE.md."
        ),
        "observe": "A wide trace alone does not tell why. Overload is a thought experiment.",
        "explain": (
            "A single trace does not prove overload; the overload example is a thought experiment. "
            "An antenna or a 50-ohm dummy load gives the transmitter a path."
        ),
    }
    good_a["full"] = " ".join(good_a.values())
    assert _check_m61_claims(**good_a) == []

    good_b = {
        "frame": (
            "This course does not key the handheld and does not change radio settings. Attach an "
            "antenna or load before keying, and keep antennas apart from the Recon's SDR antenna "
            "to protect its input. Pick saved Low on CALL2M (TXP sets power), then hold PTT, "
            "pause, speak, release and listen. PTT requests transmission on a transmit-enabled "
            "channel; a receive-only weather memory or BCL on a busy frequency can inhibit it, "
            "and VOX can key if enabled. Simplex runs on 2 m and 70 cm. Check LEGAL-NOTICE.md."
        ),
        "observe": "This overload case is hypothetical, not tested live.",
        "explain": (
            "Overload here is hypothetical and a wide trace never proves overload. Use an antenna "
            "or a 50-ohm dummy load."
        ),
    }
    good_b["full"] = " ".join(good_b.values())
    assert _check_m61_claims(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["full"] = " ".join(case[k] for k in ("frame", "observe", "explain"))
        return _check_m61_claims(**case)

    assert any("receive-only" in i for i in _mutate(
        frame=good_a["frame"] + " This lesson is for listening; leave it as it is."
    ))
    assert any("ordered PTT sequence" in i for i in _mutate(
        frame=good_a["frame"].replace(
            "Hold PTT, pause, speak, release, then listen.",
            "Hold PTT, speak, pause, release, then listen.",
        )
    ))
    assert any("before CALL2M" in i for i in _mutate(
        frame=(
            "The course never keys the radio. The course never changes radio settings. Select "
            "CALL2M with Low power (TXP). Hold PTT, pause, speak, release, then listen. Fit an "
            "antenna or load first. Keep the transmitting antenna apart from the Recon's SDR "
            "antenna to protect its input. PTT requests transmission on a transmit-enabled "
            "channel; BCL on a busy channel can stop it, and VOX can key when enabled. "
            "Use 2 m and 70 cm. See LEGAL-NOTICE.md."
        )
    ))
    assert any("always transmits" in i for i in _mutate(
        frame=good_a["frame"] + " The radio transmits whenever you press PTT."
    ))
    assert any("lockout" in i for i in _mutate(
        frame=good_a["frame"] + " You cannot transmit here."
    ))
    assert any("operating-law" in i for i in _mutate(
        frame=good_a["frame"] + " Part 97 requires an amateur license."
    ))
    assert any("proof of overload" in i for i in _mutate(
        explain=good_a["explain"] + " A wide smear proves overload."
    ))
    assert any("numeric damage" in i for i in _mutate(
        explain=good_a["explain"] + " Over +10 dBm causes damage; stay 3 m away for safety."
    ))

    lesson = _load_pack()
    full_text = "\n".join(text for _, text in _learner_texts(lesson))
    issues = _check_m61_claims(
        frame=lesson.stages["frame"],
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        full=full_text,
    )
    assert issues == [], f"Lesson 61 claim issues: {issues}"


def test_m61_cites_baofeng_arrl_and_rtlsdr_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 61 must declare a non-empty sources list"
    urls: list[str] = []
    for entry in sources:
        assert isinstance(entry, dict)
        title = entry.get("title", "")
        assert isinstance(title, str) and title.strip()
        url = entry.get("url", "")
        assert isinstance(url, str) and url.startswith("https://"), f"non-HTTPS source: {url!r}"
        read_val = entry.get("read")
        assert isinstance(read_val, str), f"source read date must be a quoted ISO string: {entry!r}"
        date.fromisoformat(read_val)
        urls.append(url)
        if "rtl-sdr.com" in url:
            assert not re.search(r"\b(?:Recon|survival\s+limit|damage\s+rating)\b", title, re.I), (
                f"RTL-SDR citation must stay external background, not a Recon rating: {title!r}"
            )

    assert any("baofeng" in u or "device.report/manual/" in u for u in urls), (
        f"missing Baofeng maker manual source: {urls!r}"
    )
    assert any("arrl.org" in u for u in urls), f"missing ARRL source: {urls!r}"
    assert any("rtl-sdr.com" in u for u in urls), f"missing RTL-SDR source: {urls!r}"
