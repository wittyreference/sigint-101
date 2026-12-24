# ABOUTME: Contract test over the shipped hardware lessons' instrument-stage narration: every demo,
# ABOUTME: try and observe fits the 800x480 band without scrolling (3x58, or 7x35 beside the radar).

import re
import textwrap
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
LESSONS = load_lessons(PACK_DIR)

# On the fixed 800x480 screen, an instrument stage's narration sits in a three-line band (~58
# characters wide) under the live instrument; Lesson 13's ADS-B radar stands beside the narration
# at full height (~7 lines of 35 characters). Lessons that need no radio (L5, L17, Unit 7) render
# their stages as scrollable prose and are outside this rule.
INSTRUMENT_STAGES = ("demo", "try", "operate", "observe")
BAND_WIDTH = 58
BAND_MAX_LINES = 3
RADAR_WIDTH = 35
RADAR_MAX_LINES = 7
CUE_WIDTH = 35
CUE_MAX_LINES = 2


def wrapped_lines(text: str, width: int) -> list:
    """Break narration into display lines at `width` without splitting words or hyphenated terms."""
    return textwrap.wrap(text.strip(), width=width,
                         break_long_words=False, break_on_hyphens=False)


def band_limits(lesson) -> tuple:
    """Return (width, max_lines) for an instrument stage of `lesson`."""
    if lesson.uses_adsb:
        return RADAR_WIDTH, RADAR_MAX_LINES
    return BAND_WIDTH, BAND_MAX_LINES


def fits_instrument_band(text: str, *, width: int = BAND_WIDTH,
                         max_lines: int = BAND_MAX_LINES) -> bool:
    """Whether `text` wraps within `max_lines` lines at `width` characters."""
    lines = wrapped_lines(text, width)
    return len(lines) <= max_lines and all(len(line) <= width for line in lines)


def test_fits_instrument_band_accepts_three_lines_and_rejects_four():
    three = ("Watch — hands off. rtl_433 prints each device's make, reading and modulation: "
             "ASK, one frequency, or FSK, two. You're reading a signal you cannot see.")
    four = three + " One extra clause pushes this onto a fourth line."
    assert len(wrapped_lines(three, BAND_WIDTH)) == BAND_MAX_LINES
    assert fits_instrument_band(three)
    assert len(wrapped_lines(four, BAND_WIDTH)) == BAND_MAX_LINES + 1
    assert not fits_instrument_band(four)


def test_fits_instrument_band_uses_narrow_tall_budget_beside_radar():
    seven = " ".join(["word"] * 45)
    eight = " ".join(["word"] * 52)
    assert len(wrapped_lines(seven, RADAR_WIDTH)) == RADAR_MAX_LINES
    assert fits_instrument_band(seven, width=RADAR_WIDTH, max_lines=RADAR_MAX_LINES)
    assert len(wrapped_lines(eight, RADAR_WIDTH)) == RADAR_MAX_LINES + 1
    assert not fits_instrument_band(eight, width=RADAR_WIDTH, max_lines=RADAR_MAX_LINES)


def test_fits_instrument_band_uses_two_line_cue_budget_for_cued_demo():
    two = "Watch the top edge. A new row arrives about once a second."
    three = two + " Look for a bright stripe."
    assert len(wrapped_lines(two, CUE_WIDTH)) == CUE_MAX_LINES
    assert fits_instrument_band(two, width=CUE_WIDTH, max_lines=CUE_MAX_LINES)
    assert len(wrapped_lines(three, CUE_WIDTH)) == CUE_MAX_LINES + 1
    assert not fits_instrument_band(three, width=CUE_WIDTH, max_lines=CUE_MAX_LINES)


def test_fits_instrument_band_refuses_a_single_word_longer_than_width():
    assert fits_instrument_band("a" * CUE_WIDTH, width=CUE_WIDTH, max_lines=CUE_MAX_LINES)
    assert not fits_instrument_band("a" * (CUE_WIDTH + 1), width=CUE_WIDTH, max_lines=CUE_MAX_LINES)
    assert fits_instrument_band("a" * BAND_WIDTH)
    assert not fits_instrument_band("a" * (BAND_WIDTH + 1))


def test_no_radio_lessons_are_excluded_from_the_band_contract():
    # Lessons 5 and 17 (and Unit 7's conceptual lessons) render as scrollable prose.
    hw_ids = {lesson_id for lesson_id, lesson in LESSONS.items() if lesson.needs_hardware}
    assert 5 not in hw_ids
    assert 17 not in hw_ids
    assert 13 in hw_ids
    assert band_limits(LESSONS[13]) == (RADAR_WIDTH, RADAR_MAX_LINES)
    assert band_limits(LESSONS[1]) == (BAND_WIDTH, BAND_MAX_LINES)


HARDWARE_STAGES = [
    (lesson_id, stage)
    for lesson_id in sorted(i for i, lesson in LESSONS.items() if lesson.needs_hardware)
    for stage in INSTRUMENT_STAGES
    if stage in LESSONS[lesson_id].stages
]


@pytest.mark.parametrize(("lesson_id", "stage"), HARDWARE_STAGES,
                         ids=lambda item: f"L{item:02d}" if isinstance(item, int) else item)
def test_hardware_instrument_narration_fits_band(lesson_id, stage):
    lesson = LESSONS[lesson_id]
    cues = getattr(lesson, "cues", None) or {}
    stage_cues = cues.get(stage)
    if stage_cues:
        items = (
            [(f"{stage} {mode} cue", text) for mode, text in stage_cues.items()]
            if isinstance(stage_cues, dict)
            else [(f"{stage} cue", stage_cues)]
        )
        for kind, text in items:
            lines = wrapped_lines(text, CUE_WIDTH)
            assert fits_instrument_band(text, width=CUE_WIDTH, max_lines=CUE_MAX_LINES), (
                f"L{lesson_id:02d} {kind} wraps to {len(lines)}/{CUE_MAX_LINES} lines at "
                f"{CUE_WIDTH} chars ({len(text)} chars): {lines!r}"
            )
        return
    width, max_lines = band_limits(lesson)
    text = lesson.stages[stage]
    lines = wrapped_lines(text, width)
    assert fits_instrument_band(text, width=width, max_lines=max_lines), (
        f"L{lesson_id:02d} {stage} wraps to {len(lines)}/{max_lines} lines at {width} chars "
        f"({len(text)} chars): {lines!r}"
    )


# Fidelity pins for instructions, questions, moved facts, and exact number forms across the trimmed
# hardware packs: each pin checks that trimming kept the original meaning and spelling intact.
FIDELITY_PINS = [
    ("L03-frame-reference", 3, "frame",
     [r"panel that records your setup", r"REF shows the power in the bin nearest"], []),
    ("L04-try-no-pilot", 4, "try", [r"no clear pilot”, try another station"], []),
    ("L04-observe-ten-times-clock", 4, "observe",
     [r"ten lots of 19\xa0kHz", r"30\xa0Hz", r"Measuring the clock doesn’t change the dial"], []),
    ("L06-frame-kit", 6, "frame",
     [r"20 to 88 cm", r"75 MHz to 1 GHz", r"fitted 915 MHz LoRa whip"], [r"1090", r"aircraft"]),
    # "÷" or "/": the narration font may not draw "÷", so the pin takes either sign.
    ("L06-demo-number-form", 6, "demo",
     [r"At 88 MHz one wave is 3\.4 m", r"\[====/----/----/----\]", r"about 85 cm",
      r"Wavelength in meters = 300 [÷/] MHz"], [r"1090"]),
    ("L07-demo-compare-angles", 7, "demo",
     [r"wave \| with antenna \|", r"wave — with antenna —"], [r"\bdipole\b"]),
    ("L07-try-one-change-at-a-time", 7, "try",
     [r"one FM stripe", r"between stops", r"tilt it at fixed length", r"both antenna angles"],
     [r"\bnotch\b"]),
    ("L08-demo-ten-khz", 8, "demo", [r"under ten kHz"], [r"under 10 kHz"]),
    ("L08-try-hold-against-fm", 8, "try", [r"hold it against\b[^:]*\bFM"], []),
    ("L09-observe-go-back", 9, "observe", [r"go back to 433\.92"], []),
    ("L11-try-cardputer-send", 11, "try",
     [r"Cardputer", r"press Enter to send", r"repeat", r"at least 50 cm from the Recon"],
     [r"\bNomad\b"]),
    ("L12-demo-ps-eight-characters", 12, "demo",
     [r"the PS, eight characters"], [r"PS, 8 chars"]),
    ("L14-observe-question-preserved", 14, "observe",
     [r"how much\b[^?]*\bwaiting for something that knew the frame\?"], []),
    ("L18-demo-definitions-and-comparison", 18, "demo",
     [r"MAC prefix: first half of the hardware address",
      r"IE fingerprint: the order of information elements in a probe",
      r"prefix-only flag beside a full match"], [r"matched to a Flock camera\b"]),
    ("L19-try-status-line-legend", 19, "try",
     [r"green means recording with no warning", r"yellow dots, orange dashes and solid red",
      r"white means paused"], [r"yellow–red"]),
    ("L19-demo-report-tags", 19, "demo", [r"tags them low, medium or high"], []),
    ("L19-explain-orbic-own-wifi", 19, "explain",
     [r"only reads Rayhunter's report over the Orbic's own Wi-" "\u2060" r"?Fi"],
     [r"receive[ -]only", r"never means no"]),
    ("L24-demo-tone-on-fm-carrier", 24, "demo",
     [r"137 megahertz", r"2400-hertz tone on an FM carrier"], [r"2400 Hz FM tone"]),
    ("L24-observe-past-its-error-correction", 24, "observe",
     [r"past its error correction", r"fails its checksum"], []),
    ("L25-try-ariss-since-2026", 25, "try",
     [r"since 2026", r"ariss\.org lists each event's frequency and mode", r"\b437\.550\b"],
     [r"437\.550 MHz"]),
    ("L26-demo-aivdm-sentences", 26, "demo", [r"AIVDM sentences"], [r"AIVDM lines"]),
    ("L26-try-nine-digit-mmsi", 26, "try", [r"the nine-digit MMSI"], [r"9-digit MMSI"]),
    ("L28-try-tap-send-long-turbo-antenna", 28, "try",
     [r"\bTap Send\b", r"\bLong Turbo\b", r"\bantenna always on\b"],
     [r"\blong[\s_-]?fast\b"]),
    ("L29-observe-contact-versus-probes", 29, "observe",
     [r"wired contact in the Flipper Zero view", r"probe list in the Marauder view"], []),
]


@pytest.mark.parametrize(("pin_id", "lesson_id", "stage", "required", "forbidden"),
                         FIDELITY_PINS, ids=[pin[0] for pin in FIDELITY_PINS])
def test_trimmed_narration_preserves_pinned_instructions_and_numbers(
    pin_id, lesson_id, stage, required, forbidden
):
    text = LESSONS[lesson_id].stages[stage]
    for pattern in required:
        assert re.search(pattern, text, re.I), (
            f"{pin_id}: missing {pattern!r} in L{lesson_id:02d} {stage}: {text!r}"
        )
    for pattern in forbidden:
        assert not re.search(pattern, text, re.I), (
            f"{pin_id}: forbidden {pattern!r} in L{lesson_id:02d} {stage}: {text!r}"
        )
