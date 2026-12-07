# ABOUTME: Tests plain-word modulation terms across Unit 4 and the later lessons that reuse them.
# ABOUTME: Keeps the decode panel's label recognizable and marks Lesson 9's Flipper steps optional.

import re
from pathlib import Path

import pytest

from sigint101.lessons import REQUIRED_STAGES, load_lessons
from tests.test_lesson_m22 import _sentences

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
UNIT_4 = range(8, 13)


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(PACK_DIR)


def _learner_text(lesson):
    """Pack copy in lesson order, with chips at Predict and the concept after the reveal."""
    yield "title", lesson.title
    for stage in REQUIRED_STAGES["intro"]:
        yield stage, lesson.stages.get(stage, "")
        if stage == "predict":
            for choice in lesson.choices:
                yield "predict chip", choice["label"]
    yield "verdict", lesson.verdict
    yield "concept", lesson.concept
    if lesson.check:
        yield "check prompt", lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            yield "check label", choice["label"]
            yield "check why", choice["why"]


def _learner_sentences(lesson):
    for where, content in _learner_text(lesson):
        for sentence in _sentences(" ".join(content.split())):
            yield where, sentence


def _has(pattern, sentence, *, case_sensitive=False):
    return re.search(rf"\b(?:{pattern})\b", sentence, 0 if case_sensitive else re.I) is not None


def _mentions(lesson, pattern, *, case_sensitive=False):
    return ((where, sentence) for where, sentence in _learner_sentences(lesson)
            if _has(pattern, sentence, case_sensitive=case_sensitive))


def test_u4_says_once_that_height_is_amplitude_and_pitch_is_frequency(lessons):
    terms = ("height", "amplitude", "pitch", "frequency")
    matches = [(lesson_id, where, sentence) for lesson_id in (*UNIT_4, 24, 25, 29)
               for where, sentence in _learner_sentences(lessons[lesson_id])
               if all(_has(term, sentence) for term in terms)]
    frame = lessons[8].stages.get("frame", "")
    assert len(matches) == 1 and matches[0][:2] == (8, "frame"), (
        "Lesson 8 frame must have the only sentence with height, amplitude, pitch and frequency; "
        f"found {matches!r}. Lesson 8 frame: {frame!r}"
    )


def test_u4_ook_is_the_one_name_and_ask_shows_once_as_the_panels_label(lessons):
    # The decode row displays the decoder's own modulation label (static/decode.js).
    matches = [(lesson_id, where, sentence) for lesson_id in UNIT_4
               for where, sentence in _mentions(lessons[lesson_id], "ASK", case_sensitive=True)]
    assert len(matches) == 1 and matches[0][0] == 10, (
        f"Lesson 10 must have the only sentence in lessons 8–12 with ASK; found {matches!r}"
    )
    _, where, sentence = matches[0]
    assert _has("OOK", sentence), f"Lesson 10 {where} must link ASK to OOK: {sentence!r}"


def test_u4_lesson_10_defines_a_bin_where_it_first_names_one(lessons):
    first = next(_mentions(lessons[10], "bins?"), None)
    assert first is not None, "Lesson 10 has no learner sentence naming a bin"
    where, sentence = first
    assert _has("columns?|slices?", sentence), (
        f"Lesson 10 {where} must name a column or slice in the first bin sentence: {sentence!r}"
    )


def test_u4_lesson_10_sensors_send_and_nothing_chirps(lessons):
    lesson = lessons[10]
    chirps = list(_mentions(lesson, r"chirp\w*"))
    assert not chirps, f"Lesson 10 must not use words starting with 'chirp': {chirps!r}"
    attempt = " ".join(lesson.stages.get("try", "").split())
    assert _has("send", attempt), f"Lesson 10 try must say 'send': {attempt!r}"


def test_u4_lesson_9_flipper_steps_are_optional(lessons):
    menus = "Flipper|Sub-GHz|Frequency Analyzer|Read RAW"
    steps = [(where, sentence) for where, sentence in _mentions(lessons[9], menus)
             if where in ("frame", "try")]
    assert steps, "Lesson 9 frame or try must keep a sentence naming the Flipper or its menus"
    required = ("optional", "if you have the Flipper Zero")
    unmarked = [(where, sentence) for where, sentence in steps
                if not all(_has(phrase, sentence) for phrase in required)]
    assert not unmarked, (
        "Lesson 9 must say 'optional' and 'if you have the Flipper Zero' in each Flipper step: "
        f"{unmarked!r}"
    )
