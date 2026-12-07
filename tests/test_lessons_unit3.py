# ABOUTME: Tests the Unit 3 lesson packs (M6-M7) load together via load_lessons: both present,
# ABOUTME: each an intro with a final check, non-empty stages, and well-formed predict choices.

import re
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lessons
from sigint101.units import unit_for_lesson

# load_lessons takes a path relative to the working directory. The acceptance gate
# (make selftest) runs pytest from the repo root, but pin the cwd here so the test is correct
# no matter where pytest is invoked, while still calling the loader exactly as the console does.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Unit 3 is the antenna pair: M6 resonance, M7 build/aim. Both are intro packs.
UNIT3_IDS = (6, 7)


@pytest.fixture
def unit3_lessons(monkeypatch):
    """Load every pack in lesson_packs/ the way the console does, from the repo root."""
    monkeypatch.chdir(REPO_ROOT)
    return load_lessons("lesson_packs")


def test_unit3_has_both_lessons(unit3_lessons):
    # Unit 3 is M6-M7; a missing id means a pack failed to load or was never written.
    for lesson_id in UNIT3_IDS:
        assert lesson_id in unit3_lessons, f"lesson {lesson_id} is missing from lesson_packs/"


def test_each_unit3_lesson_is_an_intro_with_a_final_check(unit3_lessons):
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert lesson.type == "intro", f"lesson {lesson_id} must be an intro lesson"
        assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                      "check")
        for stage in REQUIRED_STAGES["intro"]:
            assert lesson.stages[stage].strip(), (
                f"lesson {lesson_id} stage {stage!r} must carry real teaching text"
            )


def test_every_unit3_choice_has_a_key_and_a_label(unit3_lessons):
    # Guard against the past bug: predict choices once used `value` instead of `key`, which the
    # console's loader cannot record a tap against. Each antenna pack carries predict choices, and
    # every entry must have both a non-empty key and a non-empty label.
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert lesson.choices, f"lesson {lesson_id} must offer predict choices"
        for choice in lesson.choices:
            assert choice.get("key"), f"lesson {lesson_id} has a choice missing 'key'"
            assert choice.get("label"), f"lesson {lesson_id} has a choice missing 'label'"


def test_both_antenna_lessons_put_the_instrument_on_1090_mhz(unit3_lessons):
    # The demo and try stages are "the radio on 1090": without a tune band the sweep stays on FM
    # and the learner shortens the dipole against a band nobody is looking at.
    for lesson_id in UNIT3_IDS:
        tune = unit3_lessons[lesson_id].tune
        assert tune is not None, f"lesson {lesson_id} must declare its band"
        assert tune["low_hz"] < 1_090_000_000 < tune["high_hz"]
        # ADS-B replies are about 2 MHz wide, so tens of bins across the span show the hump at
        # its real width; the bin is named so the sweep does not fall back to 16 FM-sized bins.
        assert tune["bin_hz"] and tune["span_hz"] // tune["bin_hz"] >= 32


# Lesson 7's plain-word pass (ED20 / S17): defines "front end" and "vertical" before leaning on
# them, drops "neighbour" and "radio's ear", keeps one physical change at a time in try, and makes
# the FM notch a thought step because the kit ships a telescopic dipole rather than a notch filter.
M7_PLAIN_WORD_TEXTS = (
    (
        "concept",
        'Matching length and orientation, and keeping strong FM from a nearby tower out of the '
        'front end, turns "nothing" into a clean signal — a missing signal is sometimes too much, '
        'not too little antenna.',
    ),
    (
        "frame",
        "Tonight, you learn three ways to turn a dead-looking band into clean aircraft traffic: "
        "the right rod length, the right aim, and keeping strong FM from a nearby tower out of "
        "the front end, the radio's first stage, which every signal from the antenna enters. A "
        "missing signal sometimes means too much of the wrong thing, not too little antenna.",
    ),
    (
        "demo",
        "Watch — hands off. At 1090 MHz, rods near 6.9 cm, three things decide what gets in: "
        "length, vertical aim (rods upright) and an FM notch filter blocking 88–108 MHz.",
    ),
    (
        "try",
        "One change at a time: set the rods to 6.9 cm, then stand the dipole upright. Say what "
        "each changed. A weak 1090 is a real result. Would a notch filter help?",
    ),
    (
        "predict",
        "Your 915 MHz gadget reads weak. No FM tower is near, and your dipole rods are still "
        "cut for 1090. Would an FM notch filter make 915 stronger? Lock it in.",
    ),
    (
        "explain",
        "No — FM isn't the culprit. The notch is a targeted tool, not a cleanup: it removes the "
        "FM broadcast band, 88 to 108 MHz, and nothing else. It helps another band only when "
        "strong FM is swamping the front end and blinding the whole radio, as under a tower. "
        "With no tower near, there is nothing to take away, and the noise at 915 isn't FM, so "
        "it isn't quieter either. Weak 915 wants last lesson's fix: rods grown to about 8.2 cm, "
        "turned to match the gadget's antenna, upright or flat. Takeaway: find the cause first. "
        "Length and aim are fixed at the antenna, overload from strong FM with a notch, and "
        "excess gain fixes neither.",
    ),
)

M7_CHECK_WHYS = {
    "notch": "Cut the loud FM before it swamps the radio's front end.",
    "legs": "The rods already match 1090. Changing them leaves the loud FM in the radio.",
    "gain": "More gain leaves the loud FM in the radio's front end.",
}

FORBIDDEN_M7_WORDING = re.compile(r"\bneighbou?r\w*\b|\bradios?['’]s?\s+ears?\b", re.I)
TILE_NEED = re.compile(r'tile__need">\s*([^<]*?)\s*<')


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _shown_fields(lesson) -> dict[str, str]:
    fields = {"title": lesson.title, "concept": lesson.concept, **lesson.stages,
              "verdict": lesson.verdict}
    fields.update((f"chip {choice['key']}", choice["label"]) for choice in lesson.choices)
    if lesson.check:
        fields["check prompt"] = lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            fields[f"check {choice['key']} label"] = choice["label"]
            fields[f"check {choice['key']} why"] = choice["why"]
    return fields


@pytest.mark.parametrize(
    ("part", "expected"),
    M7_PLAIN_WORD_TEXTS,
    ids=[part for part, _ in M7_PLAIN_WORD_TEXTS],
)
def test_m7_texts_are_the_plain_word_texts(unit3_lessons, part, expected):
    lesson = unit3_lessons[7]
    actual = lesson.concept if part == "concept" else lesson.stages[part]
    assert _collapse(actual) == expected


def test_m7_check_whys_say_loud_fm_and_front_end(unit3_lessons):
    whys = {choice["key"]: _collapse(choice["why"])
            for choice in unit3_lessons[7].check["choices"]}
    assert whys == M7_CHECK_WHYS


def test_m7_shows_no_neighbour_and_no_radios_ear(unit3_lessons):
    hits = [
        f"{where}: {match.group(0)!r}"
        for where, text in _shown_fields(unit3_lessons[7]).items()
        for match in FORBIDDEN_M7_WORDING.finditer(_collapse(text))
    ]
    assert not hits, f"lesson 7 still uses neighbour or radio's ear wording: {hits}"


def test_both_antenna_lessons_need_the_dipole(unit3_lessons):
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert "dipole" in lesson.hardware, (
            f"lesson {lesson_id} must declare 'dipole' in hardware; got {lesson.hardware!r}"
        )
        assert lesson.hardware_badges == ["Dipole"], (
            f"lesson {lesson_id} must badge ['Dipole']; got {lesson.hardware_badges!r}"
        )


def test_unit3_tiles_show_the_dipole_badge(tmp_path):
    app = create_app(
        pack_dir=REPO_ROOT / "lesson_packs",
        data_dir=tmp_path,
        probe=lambda: RadioProbe(False, "lsusb", "none"),
    )
    with TestClient(app) as client:
        response = client.get(f"/unit/{unit_for_lesson(6).id}")
    assert response.status_code == 200
    needs_by_lesson = {}
    for lesson_id in UNIT3_IDS:
        tiles = re.findall(rf'href="/lesson/{lesson_id}">(.*?)</a>', response.text, re.S)
        assert len(tiles) == 1, f"expected one tile for /lesson/{lesson_id}, found {len(tiles)}"
        needs_by_lesson[lesson_id] = [unescape(need) for need in TILE_NEED.findall(tiles[0])]
    assert needs_by_lesson == {6: ["Dipole"], 7: ["Dipole"]}
