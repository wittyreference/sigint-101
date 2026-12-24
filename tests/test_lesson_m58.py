# ABOUTME: Contract and claim tests for Lesson 58 ("Listening: Weather and Calling").
# ABOUTME: Guards NOAA tune geometry, national-only frequencies, kHz width vs spacing, and sources.

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.spectrum import hop_plan, validate_target_span
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, wrapped_lines
from tests.test_lesson_answers import VERDICT_MAX_CHARS
from tests.test_lesson_reading_load import (
    EXPLAIN_MAX_WORDS,
    NARRATION_MAX_WORDS,
    _check_unsealed_copy,
)
from tests.test_voice import _learner_texts

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "58-baofeng-receive.yaml"

NOAA_FREQS = (
    162_400_000,
    162_425_000,
    162_450_000,
    162_475_000,
    162_500_000,
    162_525_000,
    162_550_000,
)
# Documented bench pins (from maker manuals and NOAA; unprinted preset slots are bench evidence).
WEATHER_HOLD_KEY = "0"
WEATHER_HOLD_SECONDS = 3  # about 3 seconds
WX_PRESET_COUNT = 10
NOAA_PRESET_COUNT = 7
NOAA_PRESET_ORDER_HZ = (
    162_550_000,
    162_400_000,
    162_475_000,
    162_425_000,
    162_450_000,
    162_500_000,
    162_525_000,
)
CLASSIC_MONITOR_KEY = "MONI"
RM_MONITOR_KEY = "SK2"

ALLOWED_NATIONAL_MHZ = frozenset({
    "162.400", "162.425", "162.450", "162.475", "162.500", "162.525", "162.550",
    "146.520", "446.000",
})

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)
_MHZ_NUMBER_RE = re.compile(r"\b(\d{2,4}\.\d{3})\b")
_PREDICT_NARROW_GIVEAWAY_RE = re.compile(r"\bnarrow(?:band|er)?\b", re.I)
_KHZ_SCALE_RE = re.compile(
    r"\b(?:same\s+(?:kHz|frequency)\s+scale|widths?\s+in\s+kHz|in\s+kHz)\b", re.I
)
_SCREEN_FILL_DEFECT_RE = re.compile(
    r"\bcompare\b[^.?!]*\b(?:screen\s+fill|how\s+much\s+screen\s+it\s+fills|pixel\s+width)\b",
    re.I,
)
_SCREEN_FILL_NEGATION_RE = re.compile(
    r"\b(?:not|never)\s+(?:by\s+)?(?:how\s+much\s+)?(?:screen\s+fill|screen|pixel\s+width)\b",
    re.I,
)
_ALL_CHANNELS_APPEAR_DEFECT_RE = re.compile(
    r"\ball\s+(?:seven|7)\s+(?:weather\s+|NOAA\s+)?channels\s+(?:appear|show\s+up|are\s+visible|are\s+broadcasting)\b"
    r"|\bdisplay(?:s|ing)\s+all\s+(?:seven|7)\s+NOAA\s+carriers\s+at\s+once\b",
    re.I,
)
_PRESET_ASCENDING_DEFECT_RE = re.compile(
    r"\bpresets?\s+(?:step|go|run|are\s+ordered)\s+(?:upward|in\s+ascending|by\s+25\s*kHz)\b"
    r"|\bWx-01\s+is\s+162\.400\b",
    re.I,
)
_SPACING_SEPARATE_RE = re.compile(
    r"\b25\s*kHz\b[^.?!]*\b(?:channel\s+spacing|spacing)\b",
    re.I,
)
_WEATHER_HOLD_RE = re.compile(
    r"\bhold\s+" + re.escape(WEATHER_HOLD_KEY) + r"\b[^.?!]*\b" + str(WEATHER_HOLD_SECONDS)
    + r"\s*(?:s|sec(?:onds?)?)\b",
    re.I,
)
_MONITOR_PAIR = (
    r"(?:\b" + re.escape(CLASSIC_MONITOR_KEY) + r"\b[^.?!]*\b" + re.escape(RM_MONITOR_KEY)
    + r"\b|\b" + re.escape(RM_MONITOR_KEY) + r"\b[^.?!]*\b" + re.escape(CLASSIC_MONITOR_KEY)
    + r"\b)"
)
_MONITOR_VFO_MR_RE = re.compile(
    r"\bVFO/MR\b[^.?!]*" + _MONITOR_PAIR + r"|" + _MONITOR_PAIR + r"[^.?!]*\bVFO/MR\b",
    re.I,
)
_MONITOR_NORMAL_RX_RE = re.compile(
    r"\bMonitor\b[^.?!]*\b(?:normal\s+receive|squelch)\b",
    re.I,
)
_WX_PRESETS_COUNT_RE = re.compile(
    r"\b(?:ten|" + str(WX_PRESET_COUNT) + r")\s+weather\s+presets\b[^.?!]*"
    r"\b(?:seven|" + str(NOAA_PRESET_COUNT) + r")\b[^.?!]*\bNOAA\b",
    re.I,
)
_ONLY_RECEIVABLE_RE = re.compile(
    r"\bonly\s+(?:receivable|picked[- ]up|measured)\s+signals?\s+appear\b",
    re.I,
)


def _format_mhz(hz: int) -> str:
    return f"{hz / 1_000_000:.3f}"


def _check_m58_claims(
    *, predict: str, operate: str, observe: str, explain: str, full: str
) -> list[str]:
    issues: list[str] = []
    if _PREDICT_NARROW_GIVEAWAY_RE.search(predict):
        issues.append("predict must not give away the narrower answer with 'narrow'/'narrowband'")
    if not _KHZ_SCALE_RE.search(predict) or not _KHZ_SCALE_RE.search(observe):
        issues.append("predict and observe must compare FM widths on the same kHz/frequency scale")
    if any(
        _SCREEN_FILL_DEFECT_RE.search(sent) and not _SCREEN_FILL_NEGATION_RE.search(sent)
        for sent in re.split(r"[.?!]+", full)
    ):
        issues.append("copy must not ask learners to compare widths by screen fill")
    if _ALL_CHANNELS_APPEAR_DEFECT_RE.search(full):
        issues.append("copy must not promise all seven weather channels appear live")
    if _PRESET_ASCENDING_DEFECT_RE.search(full):
        issues.append("copy must not treat weather preset order as ascending 25 kHz VFO steps")

    for freq in ("162.400", "162.550", "146.520", "446.000"):
        if freq not in full:
            issues.append(f"missing required national frequency {freq} MHz")
    unexpected = sorted(set(_MHZ_NUMBER_RE.findall(full)) - ALLOWED_NATIONAL_MHZ)
    if unexpected:
        issues.append(f"non-national or unexpected MHz frequency named: {unexpected}")

    if not _SPACING_SEPARATE_RE.search(explain):
        issues.append("explain must separate 25 kHz channel spacing from trace width")
    if not _WEATHER_HOLD_RE.search(operate):
        issues.append(
            f"operate must teach holding {WEATHER_HOLD_KEY} about {WEATHER_HOLD_SECONDS}s "
            "for 5RM presets"
        )
    if not _MONITOR_VFO_MR_RE.search(operate):
        issues.append(
            f"operate must scope {CLASSIC_MONITOR_KEY}/{RM_MONITOR_KEY} to normal VFO/MR receive"
        )
    if not _MONITOR_NORMAL_RX_RE.search(explain):
        issues.append("explain must state Monitor opens squelch in normal receive")
    if not _WX_PRESETS_COUNT_RE.search(explain):
        issues.append(
            f"explain must note {WX_PRESET_COUNT} weather presets including "
            f"{NOAA_PRESET_COUNT} NOAA"
        )
    wx1 = _format_mhz(NOAA_PRESET_ORDER_HZ[0])
    wx2 = _format_mhz(NOAA_PRESET_ORDER_HZ[1])
    if not re.search(rf"\bWx-01\b[^.?!]*\b{re.escape(wx1)}\b", explain, re.I):
        issues.append(f"explain must pin Wx-01 to {wx1} MHz")
    if not re.search(rf"\bWx-02\b[^.?!]*\b{re.escape(wx2)}\b", explain, re.I):
        issues.append(f"explain must pin Wx-02 to {wx2} MHz")
    if not _ONLY_RECEIVABLE_RE.search(explain):
        issues.append("explain must state that only receivable signals appear on the sweep")
    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 58 pack ({PACK.name}): must teach Listening: Weather and Calling"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 58 pack ({PACK.name}): must cite NOAA and ARRL sources"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m58_pack_is_a_valid_consolidation_lesson():
    lesson = _load_pack()
    assert lesson.id == 58
    assert lesson.slug == "baofeng-receive"
    assert lesson.title == "Listening: Weather\u00a0and\u00a0Calling"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == (*REQUIRED_STAGES["consolidation"], "check")
    assert lesson.hardware == ["rtl-sdr", "baofeng"]
    assert lesson.panels == []
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"

    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    for stage in ("operate", "observe"):
        body = lesson.stages[stage]
        assert len(body.split()) <= NARRATION_MAX_WORDS, stage
        assert len(wrapped_lines(body, BAND_WIDTH)) <= BAND_MAX_LINES, stage

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["narrower", "same", "wider"]
    assert lesson.answer == ("narrower",)
    assert keys.index(lesson.answer[0]) == 0  # position A
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["raise-sql", "lower-sql", "press-ptt"]
    assert lesson.check["answer"] == "lower-sql"
    assert check_keys.index(lesson.check["answer"]) == 1  # position B
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m58_tunes_noaa_band_with_dc_gap_clear_of_all_seven_channels():
    lesson = _load_pack()
    assert lesson.tune is not None
    t = lesson.tune
    assert (t["center_hz"], t["span_hz"], t["step_hz"], t["bin_hz"]) == (
        162_475_000, 400_000, 25_000, 5_000,
    )
    low, high, bin_size = validate_target_span(
        t["center_hz"], t["high_hz"] - t["low_hz"], t["bin_hz"]
    )
    assert (low, high, bin_size) == (162_287_500, 162_687_500, 5_000)

    plan = hop_plan(low, high, bin_size)
    assert plan.centres == [162_487_500]
    assert plan.hop_width == 400_000
    assert plan.bins == 128
    assert plan.step == 3125.0

    for freq in NOAA_FREQS:
        assert low < freq < high, f"NOAA frequency {freq} outside sweep {low}..{high}"
    assert min(abs(freq - plan.centres[0]) for freq in NOAA_FREQS) == 12_500


def test_m58_names_only_national_frequencies_and_separates_spacing_from_width():
    good_a = {
        "predict": (
            "On the same kHz scale, how does Weather Radio's FM trace compare with broadcast FM?"
        ),
        "operate": (
            "In VFO, step 162.400-162.550 MHz by 25 kHz. On a 5RM, hold 0 about 3 seconds for "
            "presets. In VFO/MR, hold MONI or SK2 if quiet. Try 146.520 and 446.000 MHz."
        ),
        "observe": "The sweep is zoomed in. Compare widths in kHz. No trace? Tap Next step.",
        "explain": (
            "Much narrower on the same frequency scale. A 25 kHz gap is channel spacing. Only "
            "receivable signals appear. The 5RM lists ten weather presets, including seven US "
            "NOAA channels. Wx-01 is 162.550 MHz and Wx-02 is 162.400 MHz. Monitor opens squelch "
            "in normal receive."
        ),
    }
    good_a["full"] = " ".join(good_a.values())
    assert _check_m58_claims(**good_a) == []

    good_b = {
        "predict": (
            "Measured on the same frequency scale, how wide is a weather voice FM trace beside "
            "broadcast FM?"
        ),
        "operate": (
            "Step 162.400 to 162.550 MHz in VFO, or hold 0 for 3 s on a 5RM. Hold SK2 or MONI in "
            "VFO/MR if quiet, then check 146.520 and 446.000 MHz."
        ),
        "observe": "Compare trace widths in kHz, not by screen fill. Quiet? Tap Next step.",
        "explain": (
            "The 25 kHz step is channel spacing, not trace width. Only measured signals appear. "
            "There are 10 weather presets (7 US NOAA); Wx-01 tunes 162.550 and Wx-02 tunes "
            "162.400. Monitor opens squelch during normal receive."
        ),
    }
    good_b["full"] = " ".join(good_b.values())
    assert _check_m58_claims(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["full"] = " ".join(case[k] for k in ("predict", "operate", "observe", "explain"))
        return _check_m58_claims(**case)

    assert any("give away" in i for i in _mutate(
        predict="On the same kHz scale, how wide is narrowband Weather Radio FM?"
    ))
    assert any("screen fill" in i for i in _mutate(
        observe="Compare how much screen it fills in kHz."
    ))
    assert any("all seven weather channels appear" in i for i in _mutate(
        explain=good_a["explain"] + " All seven weather channels appear on the waterfall."
    ))
    assert any("preset order" in i for i in _mutate(
        explain=good_a["explain"].replace("Wx-01 is 162.550", "Wx-01 is 162.400")
    ))
    assert any("non-national" in i for i in _mutate(
        operate=good_a["operate"] + " Try local repeater 146.940 MHz."
    ))
    assert any("spacing" in i for i in _mutate(
        explain=good_a["explain"].replace("A 25 kHz gap is channel spacing.", "")
    ))

    lesson = _load_pack()
    full_text = "\n".join(text for _, text in _learner_texts(lesson))
    issues = _check_m58_claims(
        predict=lesson.stages["predict"],
        operate=lesson.stages["operate"],
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        full=full_text,
    )
    assert issues == [], f"Lesson 58 claim issues: {issues}"


def test_m58_cites_noaa_and_arrl_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 58 must declare a non-empty sources list"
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

    assert any("weather.gov" in u for u in urls), f"missing weather.gov source: {urls!r}"
    assert any("arrl.org" in u for u in urls), f"missing arrl.org source: {urls!r}"


def test_m58_splits_predict_opening_and_explain_into_screens():
    lesson = _load_pack()
    assert len(lesson.screens) == 11
    assert [(s.number, s.step, s.kind) for s in lesson.screens] == [
        (1, "predict", "text"),
        (2, "predict", "text"),
        (3, "predict", "text"),
        (4, "predict", "question"),
        (5, "operate", "instrument"),
        (6, "observe", "instrument"),
        (7, "explain", "result"),
        (8, "explain", "text"),
        (9, "explain", "text"),
        (10, "explain", "takeaway"),
        (11, "check", "check"),
    ]
    assert [(s.heading, s.text) for s in lesson.screens[:3]] == [
        (
            "What you know already",
            "Broadcast FM carries music and speech. One station takes a block of the band "
            "that is 200 kHz wide.",
        ),
        (
            "What is new",
            "The US weather service sends spoken forecasts all day on seven channels near "
            "162 MHz. This is called Weather Radio. Your handheld can receive it, and so can "
            "the Recon.",
        ),
        (
            "Reading width",
            "The picture will be zoomed in: it shows only 0.4 MHz instead of 20. A stripe "
            "looks wider when you zoom in. So don't trust your eye, read the kHz scale at "
            "both edges and subtract.",
        ),
    ]
    assert lesson.screens[3].heading == "Question"
    assert lesson.screens[3].text == (
        "Weather Radio is voice FM, like your handheld's channels. On the same kHz scale, "
        "how does its trace compare with broadcast FM? Lock it in."
    )
    assert lesson.screens[9].heading == "Takeaway"
    assert lesson.screens[9].text == lesson.concept
    # Raw pack uses literal blocks (`|-`) for split stages.
    raw_text = PACK.read_text(encoding="utf-8")
    assert "  predict: |-\n" in raw_text
    assert "  explain: |-\n" in raw_text
