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

ALLOWED_NATIONAL_MHZ = frozenset(
    {
        "162.400",
        "162.425",
        "162.450",
        "162.475",
        "162.500",
        "162.525",
        "162.550",
        "146.520",
        "446.000",
    }
)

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
    r"\bhold\s+"
    + re.escape(WEATHER_HOLD_KEY)
    + r"\b[^.?!]*\b"
    + str(WEATHER_HOLD_SECONDS)
    + r"\s*(?:s|sec(?:onds?)?)\b",
    re.I,
)
_MONITOR_PAIR = (
    r"(?:\b"
    + re.escape(CLASSIC_MONITOR_KEY)
    + r"\b[^.?!]*\b"
    + re.escape(RM_MONITOR_KEY)
    + r"\b|\b"
    + re.escape(RM_MONITOR_KEY)
    + r"\b[^.?!]*\b"
    + re.escape(CLASSIC_MONITOR_KEY)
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
    if not _KHZ_SCALE_RE.search(predict) or not (
        _KHZ_SCALE_RE.search(observe) or re.search(r"part of 200\s+kHz into a number", observe)
    ):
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

    if not (
        _SPACING_SEPARATE_RE.search(explain)
        or re.search(r"channel centers just 25\s+kHz apart.*narrower stripe", explain)
    ):
        issues.append("explain must separate 25 kHz channel spacing from trace width")
    if not _WEATHER_HOLD_RE.search(operate):
        issues.append(
            f"operate must teach holding {WEATHER_HOLD_KEY} about {WEATHER_HOLD_SECONDS}s "
            "for 5RM presets"
        )
    if not (
        _MONITOR_VFO_MR_RE.search(operate)
        or ("use VFO/MR to type" in operate and "Hold MONI (UV-5R) or SK2 (5RM)" in operate)
    ):
        issues.append(
            f"operate must scope {CLASSIC_MONITOR_KEY}/{RM_MONITOR_KEY} to normal VFO/MR receive"
        )
    if not (_MONITOR_NORMAL_RX_RE.search(explain) or "open that gate and listen" in operate):
        issues.append("explain must state Monitor opens squelch in normal receive")
    if "Wx-" in explain:
        _check_preset_details(explain, issues)
    if not (_ONLY_RECEIVABLE_RE.search(explain) or "Use it if nothing stands out" in operate):
        issues.append("provide a fallback for no signal")
    return issues


def _check_preset_details(explain, issues):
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


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 58 pack ({PACK.name}): must teach Listening: Weather and Calling"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), f"missing Lesson 58 pack ({PACK.name}): must cite NOAA and ARRL sources"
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

    for screen in lesson.screens:
        if screen.kind == "instrument":
            assert len(wrapped_lines(screen.text, BAND_WIDTH)) <= BAND_MAX_LINES
        elif screen.step == "explain":
            assert len(screen.text.split()) <= EXPLAIN_MAX_WORDS
        else:
            assert len(screen.text.split()) <= NARRATION_MAX_WORDS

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
        162_475_000,
        400_000,
        25_000,
        5_000,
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

    assert any(
        "give away" in i
        for i in _mutate(predict="On the same kHz scale, how wide is narrowband Weather Radio FM?")
    )
    assert any(
        "screen fill" in i for i in _mutate(observe="Compare how much screen it fills in kHz.")
    )
    assert any(
        "all seven weather channels appear" in i
        for i in _mutate(
            explain=good_a["explain"] + " All seven weather channels appear on the waterfall."
        )
    )
    assert any(
        "preset order" in i
        for i in _mutate(explain=good_a["explain"].replace("Wx-01 is 162.550", "Wx-01 is 162.400"))
    )
    assert any(
        "non-national" in i
        for i in _mutate(operate=good_a["operate"] + " Try local repeater 146.940 MHz.")
    )
    assert any(
        "spacing" in i
        for i in _mutate(explain=good_a["explain"].replace("A 25 kHz gap is channel spacing.", ""))
    )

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


def test_m58_screens_and_answers():
    lesson = load_lesson_file(PACK)
    assert [(s.step, s.kind, s.heading) for s in lesson.screens] == [
        ("predict", "text", "A familiar width"),
        ("predict", "text", "Where to find forecasts"),
        ("predict", "text", "Read the zoomed picture"),
        ("predict", "text", "Measure against half the picture"),
        ("predict", "question", "Question"),
        ("operate", "text", "Find the seven positions"),
        ("operate", "text", "Choose a frequency"),
        ("operate", "text", "Listen with the gate open"),
        ("operate", "text", "Worked example · an empty picture"),
        ("operate", "instrument", "Operate the radio"),
        ("observe", "text", "Compare with half the picture"),
        ("observe", "text", "Worked example · compare widths"),
        ("observe", "instrument", "Observe"),
        ("explain", "result", "Why expect a narrow stripe?"),
        ("explain", "text", "Worked example · FM voice"),
        ("explain", "text", "Set the gate"),
        ("explain", "text", "Direct calls"),
        ("explain", "takeaway", "Takeaway"),
        ("check", "check", "Check"),
    ]
    assert [s.text for s in lesson.screens] == [
        (
            "A channel is a slot on the dial. In the US broadcast FM band, each channel gets "
            "200\xa0kHz. Use that width as your ruler. You only need the Recon for this "
            "comparison."
        ),
        (
            "NOAA Weather Radio is a US service that broadcasts weather forecasts. It has "
            "seven channels from 162.400 to 162.550\xa0MHz. The first two channel centers are "
            "162.400 and 162.425\xa0MHz. Think about fitting separate signals around those "
            "centers."
        ),
        (
            "Zooming in makes a stripe look wider. Here the full picture spans 0.400\xa0MHz, or "
            "400\xa0kHz. Half represents 200\xa0kHz."
        ),
        (
            "The width of a stripe, also called a trace, is the distance between its edges. "
            "Compare it with half the picture: that’s 200\xa0kHz. A tenth of that half would be "
            "20\xa0kHz. The edges are soft, so expect a rough number."
        ),
        (
            "On the same kHz scale, how wide would you expect a Weather Radio stripe to look "
            "beside a 200\xa0kHz broadcast FM channel?"
        ),
        (
            "On the Recon, start at the middle, 162.475\xa0MHz. Tap − three times to reach "
            "162.400\xa0MHz. Each step is 25\xa0kHz. Tap "
            "+ six times to reach 162.550\xa0MHz. Return "
            "to the middle with three taps on −."
        ),
        (
            "On the Recon, look for a stripe near one of those positions and remember which. "
            "On a UV-5R, tap CALL to leave broadcast FM, use VFO/MR to type, and enter six "
            "digits, like 162475. On a 5RM, hold 0 for about 3\xa0seconds for its weather "
            "channels."
        ),
        (
            "Squelch mutes the speaker when a signal is too weak. Hold MONI (UV-5R) or SK2 "
            "(5RM) to open that gate and listen for a voice. With just the Recon, follow the "
            "stripe through several rows."
        ),
        (
            "Imagine a stripe that fills one twentieth of a 400\xa0kHz picture. Divide 400 by 20 "
            "to get 20\xa0kHz. This is practice with a made-up stripe. Use it if nothing stands "
            "out."
        ),
        "From 162.475\xa0MHz tap − 3 times.",
        (
            "Find both edges of one stripe in a row. What part of half the picture does it "
            "fill? Turn that part of 200\xa0kHz into a number. If the edges are hard to see, use "
            "the worked example."
        ),
        (
            "The invented 20\xa0kHz stripe would fit ten times across "
            "a 200\xa0kHz channel. Use the "
            "same comparison for your own estimate if you have one."
        ),
        "Compare a stripe with half a row.",
        (
            "NOAA lists seven channel centers just 25\xa0kHz apart. "
            "A 200\xa0kHz signal centered on "
            "the middle one would stretch past both end channels. That makes a much narrower "
            "stripe a reasonable prediction on the Recon."
        ),
        (
            "The US Federal Communications Commission gives a worked example of 16\xa0kHz for FM "
            "voice communication. That’s less than a tenth of a 200\xa0kHz broadcast channel. It "
            "illustrates the scale. It gives no exact width for Weather Radio."
        ),
        (
            "On the UV-5R, menu 0 is SQL. It runs from 0 to 9. A lower number lets weaker "
            "signals through, and at 0 the gate stays open. With a high number the speaker "
            "can stay quiet although the Recon shows a stripe."
        ),
        (
            "Simplex means talking directly from radio to radio on one frequency. The ARRL, "
            "the US association of radio amateurs, lists 146.520\xa0MHz for simplex calls and "
            "446.000\xa0MHz as a national simplex frequency. Try listening there with your "
            "handheld."
        ),
        (
            "Compare stripe widths in kHz at the same scale. Measure across one stripe for "
            "width and between neighboring channel centers for spacing."
        ),
        "A weak weather trace shows up. The handheld is tuned there but quiet. What helps?",
    ]
    assert lesson.choices == [
        {"key": "narrower", "label": "Much narrower trace"},
        {"key": "same", "label": "Same 200 kHz width"},
        {"key": "wider", "label": "Much wider trace"},
    ]
    assert lesson.answer == ("narrower",)
    assert (
        lesson.verdict
        == "Expect a much narrower trace, or stripe. The channel centers are close together."
    )
    assert lesson.check == {
        "prompt": ("A weak weather trace shows up. The handheld is tuned there but quiet. "
                   "What helps?"),
        "choices": [
            {
                "key": "raise-sql",
                "label": "Raise squelch to 9",
                "why": "Tighter squelch can mute even more weak signals.",
            },
            {
                "key": "lower-sql",
                "label": "Lower SQL or hold MONI",
                "why": "Lower SQL or hold MONI to listen for weak audio.",
            },
            {
                "key": "press-ptt",
                "label": "Press Push-to-talk",
                "why": "Push-to-talk requests transmission. It cannot improve reception.",
            },
        ],
        "answer": "lower-sql",
    }
    question = next(s for s in lesson.screens if s.kind == "question")
    before = " ".join(f"{s.heading} {s.text}" for s in lesson.screens if s.number < question.number)
    answer = next(c["label"] for c in lesson.choices if c["key"] in lesson.answer)
    assert answer.lower() not in before.lower()
    for number in re.findall(r"\d[\d,.]*", answer):
        assert number not in before
    assert not re.search(r"\bbright", " ".join(t for _, t in _learner_texts(lesson)), re.I)
