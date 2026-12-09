# ABOUTME: Tests the M8 "Two Shapes: AM vs FM" lesson pack loads as a valid six-stage intro —
# ABOUTME: id 8, every stage non-empty, and every predict choice a well-formed string key+label.

import re
from pathlib import Path

import pytest

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_m9 import _lesson_page, _picture, _unit46_client

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "08-am-vs-fm.yaml"


def test_m8_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 8
    assert lesson.slug == "am-vs-fm"
    assert lesson.title == "Two Shapes: AM vs FM"


def test_m8_has_all_intro_stages_and_a_final_check():
    # An intro lesson teaches from a blank slate, so the console walks all six stages in order
    # (frame -> demo -> try -> predict -> observe -> explain); any one of them blank would strand
    # a beginner mid-lesson, which is the failure the loader exists to catch at load.
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m8_needs_a_radio_and_does_not_transmit():
    # M8 compares two live receptions on the waterfall, so it needs a real RTL-SDR attached; it is
    # receive-only (listen after you look), so it must never flag itself as a transmit lesson.
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m8_predict_choices_are_well_formed_string_key_label():
    # Guard against the past bug where choices used `value` instead of `key`: the console cannot
    # record a tap against a missing key. Every predict chip must carry a non-empty string key and
    # a non-empty string label, so a bool-like key (yes/no/on/off) quoted into a string also holds.
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M8 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


def test_m8_puts_the_instrument_on_the_airband():
    # The AM half of the lesson is a controller's carrier somewhere in 118-137 MHz; without a tune
    # band the sweep stays on FM broadcast and there is no AM line to find.
    tune = load_lesson_file(PACK).tune
    assert tune is not None
    assert tune["low_hz"] <= 118_000_000 and tune["high_hz"] >= 137_000_000
    # An AM voice channel is under 10 kHz wide: a bin of at most 50 kHz keeps it one thin line,
    # and the row stays within what the waterfall can show one bin per pixel.
    assert tune["bin_hz"] and tune["bin_hz"] <= 50_000
    assert tune["span_hz"] // tune["bin_hz"] <= 760


def _teaches_key_and_rate(text):
    return (re.search(r"\bpush[- ]to[- ]talk\b", text, re.I)
            and re.search(r"\b(?:one|1) (?:waterfall )?row\b[^.]*"
                          r"\b(?:a|each|per|every) second\b", text, re.I))


def _try_uses_picture_and_key(text):
    return (re.search(r"\b(?:worked (?:picture|example)|diagram)\b", text, re.I)
            and re.search(r"\b(?:keyed|key (?:is )?held)\b", text, re.I)
            and not re.search(r"\b(?:lit|lights?)\b[^.]*\b(?:someone talks|speaking)\b",
                              text, re.I))


def _predict_is_controlled(text):
    return (re.search(r"\ba different airband transmitter\b", text, re.I)
            and re.search(r"\blit\b[^.]*\b(?:dark|unlit)\b[^.]*\blit\b", text, re.I)
            and not re.search(r"\b(?:watch|live|fade)\b", text, re.I))


def _observe_names_line_and_release(text):
    return (re.search(r"\bAM (?:line|carrier|column)\b", text, re.I)
            and re.search(r"\b(?:release|unkeys?)\b", text, re.I)
            and not re.search(r"\b(?:between words|word gaps?|speech pauses?)\b", text, re.I))


def _scopes_dark_rows(text):
    return (re.search(r"\b(?:this (?:steady-signal )?example|this controlled case)\b", text, re.I)
            and re.search(r"\b(?:dark|unlit)\b", text, re.I))


@pytest.mark.parametrize(("field", "claim", "restatement", "rewording"), [
    ("demo", _teaches_key_and_rate, "Airband AM is thin; FM is wide.",
     "Push to talk holds the key down to send. One waterfall row appears per second."),
    ("try", _try_uses_picture_and_key, "The line lights while someone talks.",
     "While the key is held, compare the AM trace with the diagram."),
    ("predict", _predict_is_controlled, "Watch the live carrier go dark; what happened?",
     "A different airband transmitter is lit, then unlit, then lit once more."),
    ("observe", _observe_names_line_and_release,
     "Watch the AM column after release and find its speech pauses.",
     "Observe the AM carrier when the sender unkeys."),
    ("explain", _scopes_dark_rows, "A dark row always means the carrier was unkeyed.",
     "In this controlled case, darkness starts with an unlit row after release."),
    ("verdict", _scopes_dark_rows, "Dark rows prove the sender stopped.",
     "The line goes unlit after release in this example."),
], ids=["demo", "try", "predict", "observe", "explain", "verdict"])
def test_m8_scopes_airband_cues(field, claim, restatement, rewording):
    assert not claim(restatement)
    assert claim(rewording)
    lesson = load_lesson_file(PACK)
    text = lesson.verdict if field == "verdict" else lesson.stages[field]
    assert claim(text), f"Lesson 8 {field} does not teach the controlled airband example: {text}"
    if field == "predict":
        assert text == (
            "A different airband transmitter's AM line is lit for five rows, dark for two, then "
            "lit for four. Reception stays steady whenever it sends. What did the speaker do? "
            "Lock it in."
        )


def test_m8_predict_rules_out_fading_before_scoring_a_release():
    lesson = load_lesson_file(PACK)
    predict = lesson.stages["predict"]
    assert re.search(r"\breception\b[^.]*\bsteady\b", predict, re.I)
    assert "lit for five rows, dark for two, then lit for four" in predict
    assert lesson.answer == ("ptt",)
    assert "steady reception rules out a fade" in lesson.stages["explain"]


def test_m8_declares_a_worked_picture_without_changing_the_prediction_keys():
    lesson = load_lesson_file(PACK)
    assert [c["key"] for c in lesson.choices] == ["ptt", "words", "faded"]
    assert list(lesson.answer) == ["ptt"]
    assert getattr(lesson, "visuals", {}) == {"frame": "am-fm-rows"}


def test_m8_renders_the_keyed_and_released_rows_beside_the_fm_block(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 8, "frame")
    _picture(html, "frame", "am-fm-rows", "AM", "FM", "200 kHz", "key", "release")
