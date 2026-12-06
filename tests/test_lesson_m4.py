# ABOUTME: Tests the M4 "The Number on the Dial" lesson pack wording: plain radio naming,
# ABOUTME: ppm and sample-clock framing, latest build-unit reading, takeaway and dial-number check.

import re
from pathlib import Path

from sigint101.lessons import load_lesson_file

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "04-ppm-error.yaml"

_SENTENCE_BREAK = re.compile(r"(?<=[.?!])\s+")
_FORBIDDEN_RADIO_TERMS = re.compile(r"\bbuilt[\s-]+in\b|\bthe\s+(?:raspberry\s+)?pi\b", re.I)
_CUT_EXPLAIN_TERMS = re.compile(r"\bads[\s-]?b\b|\bdump1090\b|\bv3\b|\bppm[\s-]+raw\b", re.I)
_PPM = re.compile(r"\bppm\b", re.I)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _first_sentence(text: str) -> str:
    return _SENTENCE_BREAK.split(_collapse(text), maxsplit=1)[0]


def _learner_lines(lesson):
    """Every text M4 shows the learner: title, concept, stages, verdict, chips and check."""
    lines = [
        ("title", lesson.title),
        ("concept", lesson.concept),
        *lesson.stages.items(),
        ("verdict", lesson.verdict),
        *(("chip", choice["label"]) for choice in lesson.choices),
    ]
    if lesson.check:
        lines.append(("check.prompt", lesson.check["prompt"]))
        for choice in lesson.check["choices"]:
            lines.append((f"check.{choice['key']}.label", choice["label"]))
            lines.append((f"check.{choice['key']}.why", choice["why"]))
    return lines


def test_m4_says_the_radio_never_built_in_or_the_pi():
    lesson = load_lesson_file(PACK)
    hits = [
        (where, match.group(0))
        for where, text in _learner_lines(lesson)
        for match in _FORBIDDEN_RADIO_TERMS.finditer(_collapse(text))
    ]
    assert not hits, f"M4 must say the radio, never 'built-in' or 'the Pi': {hits}"
    assert re.search(r"\bthe radio\b", _collapse(lesson.stages["observe"]), re.I), (
        f"M4 observe must say 'the radio'; got {lesson.stages['observe']!r}"
    )


def test_m4_concept_is_the_one_idea():
    concept = _collapse(load_lesson_file(PACK).concept)
    assert concept == (
        "Your radio's frequency is off by a fixed share, counted in parts per million (ppm), "
        "so the error in kHz grows as you tune higher."
    )


def test_m4_frame_defines_ppm_the_clock_and_a_sample():
    frame = _collapse(load_lesson_file(PACK).stages["frame"])
    assert frame.startswith("Tonight"), f"M4 frame must open with 'Tonight'; got {frame!r}"
    assert re.search(r"\bfixed share\b", frame, re.I), (
        f"M4 frame must define ppm as a fixed share; got {frame!r}"
    )
    assert re.search(r"\bparts per million\b", frame, re.I), (
        f"M4 frame must spell out 'parts per million'; got {frame!r}"
    )
    assert _PPM.search(frame), f"M4 frame must introduce 'ppm'; got {frame!r}"
    assert re.search(
        r"[Tt]he radio's cheap timing clock runs a little fast or slow", frame
    ), f"M4 frame must keep the timing-clock clause; got {frame!r}"
    assert (
        "That clock sets when the radio measures the incoming wave; each measurement is a sample."
        in frame
    ), f"M4 frame must keep the exact sample sentence; got {frame!r}"


def test_m4_demo_gives_the_build_units_latest_reading():
    demo = _collapse(load_lesson_file(PACK).stages["demo"])
    assert demo == (
        "Watch, hands off. Stereo FM stations send a steady 19 kHz tone, the pilot. "
        "The panel times it with the radio's clock. Ours was about +145 ppm off."
    )


def test_m4_explain_answers_first_and_ends_on_the_two_errors():
    explain = _collapse(load_lesson_file(PACK).stages["explain"])
    assert _first_sentence(explain) == "Bigger, about eleven times bigger."
    assert re.search(
        r"[Yy]our panel's number is the error of the clock that times the samples; "
        r"the dial has its own, separate error\.",
        explain,
    ), f"M4 explain must carry the pinned takeaway; got {explain!r}"
    cut = [match.group(0) for match in _CUT_EXPLAIN_TERMS.finditer(explain)]
    assert not cut, f"M4 explain must drop cut terms: {cut}"


def test_m4_check_is_posed_in_dial_numbers():
    check = load_lesson_file(PACK).check
    assert check is not None
    assert _collapse(check["prompt"]) == (
        "Say your dial reads a station 5 kHz high at 100 MHz. "
        "About how far off is it near 400 MHz?"
    )
    assert [(choice["key"], choice["label"]) for choice in check["choices"]] == [
        ("five", "About 5 kHz"),
        ("twenty", "About 20 kHz"),
        ("one", "About 1 kHz"),
    ]
    assert check["answer"] == "twenty"
    texts = [("prompt", check["prompt"])]
    for choice in check["choices"]:
        texts.append((f"{choice['key']}.label", choice["label"]))
        texts.append((f"{choice['key']}.why", choice["why"]))
    ppm_hits = [
        (where, match.group(0))
        for where, text in texts
        for match in _PPM.finditer(_collapse(text))
    ]
    assert not ppm_hits, f"M4 check must not mention ppm: {ppm_hits}"


def test_m4_frame_names_both_errors_and_the_pilot():
    frame = _collapse(load_lesson_file(PACK).stages["frame"])
    assert frame == (
        "Tonight you meet your radio's two small errors. The clock error: the radio's cheap "
        "timing clock runs a little fast or slow. That clock sets when the radio measures the "
        "incoming wave; each measurement is a sample. The tuning error: the dial has its own, "
        "separate error. Both are a fixed share, counted in parts per million (ppm). You measure "
        "the clock error against the pilot, a steady 19 kHz tone stereo FM stations send."
    )
