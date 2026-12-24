# ABOUTME: Tests the M13 "The Sky Talks" ADS-B lesson pack loads as a valid six-stage intro —
# ABOUTME: id 13, every stage non-empty, string choices, the ADS-B radar instrument, the 1090 band.

import hashlib
import json
import re
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_instrument_fit import wrapped_lines
from tests.test_voice import _learner_texts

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


def test_m13_loaded_copy_teaches_from_the_worked_scope():
    lesson = load_lesson_file(PACK)
    assert lesson.id == 13 and lesson.title == "The Sky Talks"
    assert lesson.hardware == ["rtl-sdr"] and lesson.band_map is None
    assert lesson.tune == {
        "center_hz": 1_090_000_000,
        "span_hz": 2_000_000,
        "step_hz": 1_000_000,
        "low_hz": 1_089_000_000,
        "high_hz": 1_091_000_000,
        "bin_hz": None,
    }
    assert lesson.predict_kind == "knowledge"
    assert [(chip["key"], chip["label"]) for chip in lesson.choices] == [
        ("key", "A decryption key"),
        ("query", "A radar query"),
        ("nothing", "Nothing extra"),
    ]
    assert lesson.answer == ("nothing",)


def _adsb_copy_defects(field, text):
    defects = set()
    if field == "frame" and re.search(
        r"\b(?:open\s+(?:broadcast|standard)|in the clear|unscrambled|unencrypted|"
        r"no\s+(?:key|query)|without (?:a )?(?:key|query|decrypt\w*))\b",
        text,
        re.I,
    ):
        defects.add("spoils the prediction")
    for clause in re.split(r"[.!?;]\s+|[—–]", text):
        antenna = re.search(r"\b(?:ANT500|antenna|whip)\b", clause, re.I)
        adsb = re.search(r"1090|ADS-B|Mode S|aircraft|airliners?", clause, re.I)
        deaf = re.search(r"\b(?:deaf\w*|useless|hears? nothing|can't hear)\b", clause, re.I)
        if antenna and deaf:
            defects.add("calls the antenna deaf")
        if (
            antenna
            and adsb
            and re.search(
                r"\b(?:extend|tune|lengthen|adjust|pull out)\b|"
                r"\b(?:receives?|picks? up|hears?|catches|works at)\b",
                clause,
                re.I,
            )
        ):
            defects.add("promises or invites antenna reception")
    return defects


def test_m13_copy_does_not_promise_live_reception_or_spoil_the_frame():
    for field, bad, defect in (
        ("frame", "The report arrives unscrambled.", "spoils the prediction"),
        ("try", "Lengthen the ANT500 for ADS-B.", "promises or invites antenna reception"),
        (
            "concept",
            "The ANT500 picks up reports at 1090 MHz.",
            "promises or invites antenna reception",
        ),
        ("observe", "Your whip hears nothing.", "calls the antenna deaf"),
    ):
        assert defect in _adsb_copy_defects(field, bad)
    assert not _adsb_copy_defects("frame", "Aircraft send short reports on 1090 MHz.")
    assert not _adsb_copy_defects("explain", "1090 MHz exceeds the rating of the ANT500.")

    lesson = load_lesson_file(PACK)
    fields = {
        "title": lesson.title,
        "concept": lesson.concept,
        **lesson.stages,
        "verdict": lesson.verdict,
        **{f"chip {chip['key']}": chip["label"] for chip in lesson.choices},
    }
    if lesson.check:
        fields["check prompt"] = lesson.check["prompt"]
        for chip in lesson.check["choices"]:
            fields[f"check {chip['key']} label"] = chip["label"]
            fields[f"check {chip['key']} why"] = chip["why"]
    defects = {
        field: issues
        for field, copy in fields.items()
        if (issues := _adsb_copy_defects(field, copy))
    }
    assert not defects, defects


def test_m13_screens_and_answers():
    lesson = load_lesson_file(PACK)
    assert [(s.step, s.kind, s.heading) for s in lesson.screens] == [
        ("frame", "text", "From radio to a map"),
        ("frame", "text", "Worked example · distance"),
        ("frame", "text", "Worked example · direction"),
        ("demo", "text", "Worked example · find A"),
        ("demo", "instrument", "Watch it happen"),
        ("try", "text", "Worked example · read A"),
        ("try", "instrument", "Your turn"),
        ("predict", "text", "Two things you might need"),
        ("predict", "text", "Worked example · how A arrived"),
        ("predict", "question", "Question"),
        ("observe", "text", "Worked example · read B"),
        ("observe", "instrument", "Observe"),
        ("explain", "result", "Why listening worked"),
        ("explain", "text", "Where radar fits"),
        ("explain", "text", "How separate reports join"),
        ("explain", "takeaway", "Takeaway"),
    ]
    assert [s.text for s in lesson.screens] == [
        (
            "A decoder is a program that turns radio signals into readable information. Here "
            "the program is called dump1090. It reads aircraft reports at 1090\xa0MHz. The "
            "traffic scope is a map of those reports with you at the center."
        ),
        (
            "The planes in this exercise are invented. Each ring on the scope adds ten "
            "nautical miles of distance from you. A nautical mile is 1,852\xa0meters. The scope "
            "abbreviates it as nm."
        ),
        (
            "Bearing is the angle clockwise from north. N at the top is north, 0°. E on the "
            "right is east, 90°. S is south, 180°. W is west, 270°. Halfway from north to "
            "east is 45°."
        ),
        (
            "Start at the center and look toward the upper right. Find A. Which two rings is "
            "the dot between? Imagine a line from you to A. Which two compass letters does it "
            "fall between?"
        ),
        "Worked example · Find A’s rings.",
        (
            "A is between the 10 and 20\xa0nm rings, in the direction halfway between N and E. "
            "That’s a bearing of 45°. Our example report puts A at 8,000\xa0feet (ft). Read all "
            "three values together."
        ),
        "Worked example · Check A’s angle.",
        (
            "A decryption key unlocks scrambled data. A radar query is a radio request asking "
            "a plane to reply."
        ),
        (
            "Your radio only listened. You typed no key. Yet the decoder read A’s report and "
            "you could place A on the map."
        ),
        (
            "Now reports from a second plane, B, reach your radio. What else does the decoder "
            "need to read them?"
        ),
        (
            "Find B below and left of center. It’s just beyond the 20\xa0nm ring, between south "
            "and west. Its label reads “B 12,350\xa0ft”. The number gives you height. The dot "
            "gives you direction and distance."
        ),
        "Worked example · Read B’s height.",
        (
            "ADS-B is short for Automatic Dependent Surveillance–Broadcast. Aircraft send "
            "these reports regularly without being asked. Anyone can read them because the "
            "data is sent unscrambled."
        ),
        (
            "Mode S is the radio system that carries these ADS-B reports on 1090\xa0MHz. Mode S "
            "also carries replies to a radar’s query."
        ),
        (
            "A callsign is the name a flight uses by radio. It arrives in an identification "
            "message. Position and height arrive in a separate message. Both carry the same "
            "aircraft address, a number that belongs to the aircraft. That’s how the decoder "
            "joins them."
        ),
        (
            "The decoder matches separate reports by aircraft address. That’s how a single "
            "dot can show you a flight’s callsign, position and height together."
        ),
    ]
    assert lesson.choices == [
        {"key": "key", "label": "A decryption key"},
        {"key": "query", "label": "A radar query"},
        {"key": "nothing", "label": "Nothing extra"},
    ]
    assert lesson.answer == ("nothing",)
    assert lesson.verdict == "Nothing extra. The decoder can read B’s reports just as it read A’s."
    assert lesson.check is None
    question = next(s for s in lesson.screens if s.kind == "question")
    before = " ".join(f"{s.heading} {s.text}" for s in lesson.screens if s.number < question.number)
    answer = next(c["label"] for c in lesson.choices if c["key"] in lesson.answer)
    assert answer.lower() not in before.lower()
    for number in re.findall(r"\d[\d,.]*", answer):
        assert number not in before
    assert not re.search(r"\bbright", " ".join(t for _, t in _learner_texts(lesson)), re.I)
