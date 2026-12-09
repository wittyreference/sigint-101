# ABOUTME: Tests the M18 "The Camera's Fingerprint" pack loads as a valid six-stage intro —
# ABOUTME: id 18, the Flock recording, no SDR tune, and the limits of split evidence.

import re
from pathlib import Path

import pytest

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file

PACK = (Path(__file__).resolve().parent.parent / "lesson_packs"
        / "18-flock-detector.yaml")
KIT_MAPPING = "The kit's Wi-Fi monitor is the Marauder board for your Flipper Zero."


def _learner_lines(lesson):
    """Every line of lesson 18 the learner reads: title, concept, stages, verdict and chips."""
    yield "title", lesson.title
    yield "concept", lesson.concept
    yield from lesson.stages.items()
    yield "verdict", lesson.verdict
    for choice in lesson.choices:
        yield f"chip {choice['key']}", choice["label"]


# The site picks the Flock radio (SIGINT101_FLOCK_SOURCE): tcpdump on wlan1, a USB WiFi adapter, or
# Marauder on the Flipper's Wi-Fi devboard, read over its USB-UART bridge. The lesson's text is the
# same under both. The frame introduces the shipped board once as kit context, not as a claim
# about the rack's current source. The other text must not identify a source-specific radio/tool.
WLAN1_ONLY = re.compile(
    r"\bwlan\d*\b|\btcpdump\b|\busb\b|\badapters?\b|\bdongles?\b|\brtl8821\w*", re.I)
MARAUDER_ONLY = re.compile(
    r"\bmarauder\b|\bdevboards?\b|\besp32\w*|\bflipper\b|\buart\b|\bbridges?\b|\bsniffprobe\b",
    re.I)

# tcpdump keeps every management frame (`type mgt`), but Marauder's sniffprobe buffers probe
# requests only: in its probe scan a beacon is dropped, buffered only by its PWN and AP scans
# (ESP32 Marauder v1.20.0, esp32_marauder/WiFiScan.cpp:9019-9087 and :9088-9144). A line saying
# the detector hears beacons, or every management frame, holds for wlan1 alone.
HEARS_MORE_THAN_PROBES = re.compile(
    r"\bbeacon\w*|\b(?:every|all|each|any)\s+(?:of\s+)?(?:the\s+)?(?:802\.11\s+|wi-?fi\s+)?"
    r"(?:management|mgmt|mgt)\s+frames?\b|\b(?:every|all)\s+(?:the\s+)?frames?\b", re.I)


def _one_source_hardware(text):
    """The words in a line that name hardware or a tool only one Flock source has."""
    return [m.group(0) for pattern in (WLAN1_ONLY, MARAUDER_ONLY) for m in pattern.finditer(text)]


def _hears_more_than_probes(text):
    """The words in a line that say the detector hears more than probe requests."""
    return [m.group(0) for m in HEARS_MORE_THAN_PROBES.finditer(text)]


def test_m18_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 18
    assert lesson.slug == "flock-detector"


def test_m18_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m18_uses_the_flock_instrument_on_a_separate_radio_not_the_sdr():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_flock is True
    assert lesson.panels == ["flock"]
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False
    # The Flock detector reads wlan1, not the SDR tuner, so the pack names no SDR tune band.
    assert lesson.tune is None


def test_m18_offers_the_honest_tiered_answer_as_a_predict_choice():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M18 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"
    assert [c["key"] for c in lesson.choices] == ["first-row", "second-row", "neither-row"]
    assert lesson.answer == ("neither-row",)


def test_m18_carries_the_counter_surveillance_honesty_law_in_the_reveal():
    """The camera honesty law sits past the predict gate, in explain."""
    lesson = load_lesson_file(PACK)
    assert "explain" in lesson.sealed_stages
    explain = " ".join(lesson.stages["explain"].split())
    assert "no alert does not prove there is no camera" in explain


def test_m18_concept_states_the_law_in_plain_words():
    lesson = load_lesson_file(PACK)
    concept = " ".join(lesson.concept.split())
    assert "no alert does not prove there is no camera" in concept


def test_flock_quiet_line_says_no_alert_does_not_prove_there_is_no_camera():
    script = PACK.parent.parent / "sigint101" / "static" / "flock.js"
    source = script.read_text(encoding="utf-8")
    prefix = "no matching signatures heard yet. "
    assert f'"{prefix}No alert does not prove there is no camera."' in source
    assert f'"{prefix}No alert never means no camera."' not in source


def test_no_line_of_m18_names_hardware_only_one_flock_source_has():
    lesson = load_lesson_file(PACK)
    assert lesson.stages["frame"].count(KIT_MAPPING) == 1
    lines = [(where, text.replace(KIT_MAPPING, "") if where == "frame" else text)
             for where, text in _learner_lines(lesson)]
    found = [f"{where}: {_one_source_hardware(text)}" for where, text in lines
             if _one_source_hardware(text)]
    assert not found, f"lesson 18 names a radio or tool only one Flock source has: {found}"


def test_no_line_of_m18_says_the_detector_hears_more_than_probe_requests():
    lesson = load_lesson_file(PACK)
    found = [f"{where}: {_hears_more_than_probes(text)}" for where, text in _learner_lines(lesson)
             if _hears_more_than_probes(text)]
    assert not found, f"lesson 18 says the detector hears what only tcpdump keeps: {found}"


@pytest.mark.parametrize("field, expected", [
    ("frame", (KIT_MAPPING, "The MAC prefix is the first half of a device's hardware address")),
    ("demo", ("MAC prefix: first half of the hardware address.",
              "IE fingerprint: the order of information elements in a probe.",
              "See a prefix-only flag beside a full match.")),
    ("try", ("Compare the flags in the recording.", "both clues belong to the same device")),
    ("predict", ("Two probes from different devices each match one clue.",
                 "The first matches the MAC prefix.", "The second matches the IE fingerprint.",
                 "Which earns a full match?")),
    ("observe", ("Look back at the recorded strong hit.", "A clue from another device")),
    ("explain", ("Neither row earns a full match.",
                 "Both clues have to agree for the same probe.")),
    ("verdict", ("Neither row earns a full match.", "The two clues must match on the same probe.")),
    ("answer", ("neither-row",)),
], ids=["frame", "demo", "try", "predict", "observe", "explain", "verdict", "answer"])
def test_l25_terms_and_split_probe_case(field, expected):
    lesson = load_lesson_file(PACK)
    assert lesson.id == 18 and lesson.type == "intro"
    if field == "answer":
        assert lesson.answer == expected
        assert [(c["key"], c["label"]) for c in lesson.choices] == [
            ("first-row", "First row"), ("second-row", "Second row"),
            ("neither-row", "Neither row"),
        ]
    else:
        text = lesson.verdict if field == "verdict" else lesson.stages[field]
        for anchor in expected:
            assert anchor in text, (field, text)
