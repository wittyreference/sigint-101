# ABOUTME: Tests the M13 "The Sky Talks" ADS-B lesson pack loads as a valid six-stage intro —
# ABOUTME: id 13, every stage non-empty, string choices, the ADS-B radar instrument, the 1090 band.

import hashlib
import json
import re
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_instrument_fit import wrapped_lines

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "13-adsb.yaml"


def test_m13_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 13
    assert lesson.slug == "adsb"


def test_m13_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m13_needs_a_radio_and_does_not_transmit():
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m13_uses_the_adsb_instrument_not_the_waterfall():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_adsb is True
    assert lesson.panels == ["adsb"]


def test_m13_tunes_to_the_1090_mhz_band():
    lesson = load_lesson_file(PACK)
    assert lesson.tune is not None, "M13 must name the 1090 MHz ADS-B band"
    assert lesson.tune["center_hz"] == 1_090_000_000


def test_m13_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M13 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


def assert_stage_copy(lesson, expected):
    """Pin edited stages and check the shared reading and instrument budgets."""
    for stage, copy in expected.items():
        actual = lesson.stages[stage]
        if stage in ("frame", "explain"):
            assert len(actual.split()) <= {"frame": 141, "explain": 120}[stage]
        elif stage in ("demo", "try", "observe", "operate"):
            assert len(actual.split()) <= 60
            assert len(wrapped_lines(actual, 58)) <= 3
            if lesson.id == 13:
                assert len(wrapped_lines(actual, 35)) <= 7
        # Do not echo old learner copy on a failure.
        matches = actual == copy
        assert matches, f"pack {lesson.id} {stage} differs from the agreed text"


def assert_pack_remainder(path, digest, *, stages, fields=()):
    """Pin the base values outside the edit, including pack metadata the loader drops."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["stages"] = {name: copy for name, copy in raw["stages"].items() if name not in stages}
    for name in fields:
        raw.pop(name, None)
    canonical = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    assert hashlib.sha256(canonical.encode()).hexdigest() == digest, (
        f"{path.name} changed outside its agreed fields"
    )


M13_CONCEPT = (
    "Every airliner overhead sends short Mode S radio reports on 1090 MHz, and a report can "
    "carry who it is, how high it flies and where it sits, in an open published standard. This "
    "opens the decode unit: you stop naming a signal's shape and start turning it into meaning. "
    "dump1090 reads those reports and hands you callsign, altitude and position, and the console "
    "places each aircraft on a traffic scope by its range and bearing. 1090 MHz is above the "
    "ANT500's rated 75 MHz to 1 GHz, so this lesson draws a labeled worked example of the scope, "
    "not a live one. Nothing is cracked: the standard is simply decoded."
)
M13_STAGES = {
    "frame": (
        "A new unit, comrade, and a new kind of listening. All of Unit 4 you spent naming shapes "
        "— on, off, a pitch, a chirp, a phase. Tonight you stop naming and start reading. Above "
        "you, airliners send short Mode S radio reports on 1090 MHz, several times a second, and "
        "a report can carry a plane's identity, its height and its position. 1090 MHz is above "
        "the ANT500's rated range of 75 MHz to 1 GHz, so tonight's scope is a labeled worked "
        "example with made-up planes, drawn the way a real one draws. Tonight you build a traffic "
        "scope."
    ),
    "demo": (
        "Watch — hands off. The decoder program dump1090 draws a scope like this: you at center, "
        "rings for distance, angle for bearing. Plane A is a made-up contact."
    ),
    "try": (
        "Read plane A: its ring is distance, its angle is bearing. Legend: a key unlocks "
        "scrambled data; a query asks a target to reply."
    ),
    "predict": (
        "The worked scope also holds a complete position report from a second plane, B. What "
        "extra step does the decoder need before it can read that report? Lock it in."
    ),
    "observe": (
        "The worked scope gives a label, a height and a place, not just energy at 1090 MHz. What "
        "turned plane B's report into range and bearing?"
    ),
    "explain": (
        "Nothing extra. ADS-B, Automatic Dependent Surveillance–Broadcast, has every 1090-equipped "
        "aircraft announce its identity and position unscrambled on 1090 MHz, because air traffic "
        "is built on everyone hearing everyone. Decoding demodulates pulses into bits and reads "
        "the fields a published international standard defines: a 24-bit aircraft address, "
        "callsign, barometric altitude, latitude and longitude; the console turns each position "
        "into range and bearing. This scope is a labeled worked example with made-up planes, "
        "not a reception: 1090 MHz is above the ANT500's rated 75 MHz to 1 GHz. Takeaway: in Unit "
        "4 a signal's value was its shape; from here it is its content, read by a decoder."
    ),
}


def test_m13_loaded_copy_teaches_from_the_worked_scope():
    lesson = load_lesson_file(PACK)
    assert lesson.id == 13 and lesson.title == "The Sky Talks"
    assert lesson.hardware == ["rtl-sdr"] and lesson.band_map is None
    assert lesson.tune == {
        "center_hz": 1_090_000_000, "span_hz": 2_000_000, "step_hz": 1_000_000,
        "low_hz": 1_089_000_000, "high_hz": 1_091_000_000, "bin_hz": None,
    }
    assert lesson.predict_kind == "knowledge"
    assert [(chip["key"], chip["label"]) for chip in lesson.choices] == [
        ("key", "A decryption key"), ("query", "A radar query"), ("nothing", "Nothing extra"),
    ]
    assert lesson.answer == ("nothing",)
    assert lesson.verdict == (
        "Nothing extra: ADS-B is an open, published standard broadcast; "
        "decoding it needs no key or query."
    )
    assert "a radar scope" not in lesson.concept
    assert lesson.concept == M13_CONCEPT
    expected_stages = {
        **M13_STAGES,
        "frame": M13_STAGES["frame"].replace("All of Unit 4", "All of Unit 3"),
        "explain": M13_STAGES["explain"].replace("in Unit 4", "in Unit 3"),
    }
    assert_stage_copy(lesson, expected_stages)


def _adsb_copy_defects(field, text):
    defects = set()
    if field == "frame" and re.search(
        r"\b(?:open\s+(?:broadcast|standard)|in the clear|unscrambled|unencrypted|"
        r"no\s+(?:key|query)|without (?:a )?(?:key|query|decrypt\w*))\b", text, re.I,
    ):
        defects.add("spoils the prediction")
    for clause in re.split(r"[.!?;]\s+|[—–]", text):
        antenna = re.search(r"\b(?:ANT500|antenna|whip)\b", clause, re.I)
        adsb = re.search(r"1090|ADS-B|Mode S|aircraft|airliners?", clause, re.I)
        deaf = re.search(r"\b(?:deaf\w*|useless|hears? nothing|can't hear)\b", clause, re.I)
        if antenna and deaf:
            defects.add("calls the antenna deaf")
        if antenna and adsb and re.search(
            r"\b(?:extend|tune|lengthen|adjust|pull out)\b|"
            r"\b(?:receives?|picks? up|hears?|catches|works at)\b", clause, re.I,
        ):
            defects.add("promises or invites antenna reception")
    return defects


def test_m13_copy_does_not_promise_live_reception_or_spoil_the_frame():
    for field, bad, defect in (
        ("frame", "The report arrives unscrambled.", "spoils the prediction"),
        ("try", "Lengthen the ANT500 for ADS-B.", "promises or invites antenna reception"),
        ("concept", "The ANT500 picks up reports at 1090 MHz.",
         "promises or invites antenna reception"),
        ("observe", "Your whip hears nothing.", "calls the antenna deaf"),
    ):
        assert defect in _adsb_copy_defects(field, bad)
    assert not _adsb_copy_defects("frame", "Aircraft send short reports on 1090 MHz.")
    assert not _adsb_copy_defects("explain", "1090 MHz exceeds the rating of the ANT500.")

    lesson = load_lesson_file(PACK)
    fields = {"title": lesson.title, "concept": lesson.concept, **lesson.stages,
              "verdict": lesson.verdict,
              **{f"chip {chip['key']}": chip["label"] for chip in lesson.choices}}
    if lesson.check:
        fields["check prompt"] = lesson.check["prompt"]
        for chip in lesson.check["choices"]:
            fields[f"check {chip['key']} label"] = chip["label"]
            fields[f"check {chip['key']} why"] = chip["why"]
    defects = {field: issues for field, copy in fields.items()
               if (issues := _adsb_copy_defects(field, copy))}
    assert not defects, defects
