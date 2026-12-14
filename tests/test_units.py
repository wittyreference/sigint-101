# ABOUTME: Tests the six-unit curriculum map (U1-U6) and its lookups, plus the contract
# ABOUTME: that every shipped lesson pack belongs to exactly one unit.

import re
from pathlib import Path

import yaml

from sigint101.lessons import load_lessons
from sigint101.units import (
    UNITS,
    get_unit,
    teaching_order,
    teaching_position,
    unit_for_lesson,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_the_units_are_the_spine_plus_the_extra_tracks():
    """The hand-over units follow Field in display order with their planned identities."""
    # The numbered spine (with U2 retired) leads into the shipped extra tracks through U11,
    # followed by the five hardware hand-over units in order.
    assert [u.id for u in UNITS] == [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    # Names come from the plan's curriculum spine.
    assert get_unit(1).title == "Instrument"
    assert get_unit(6).slug == "under-the-hood"
    assert get_unit(7).slug == "counter-surveillance"
    assert get_unit(7).title == "Counter-Surveillance"
    assert get_unit(8).slug == "images"
    assert get_unit(8).title == "Images"
    assert get_unit(9).slug == "mesh"
    assert get_unit(9).title == "Mesh"
    assert get_unit(10).slug == "flipper"
    assert get_unit(10).title == "Flipper"
    assert get_unit(11).slug == "field"
    assert get_unit(11).title == "Field"
    for unit_id, slug, title, glyph, lesson_ids in HANDOVER_UNITS:
        unit = get_unit(unit_id)
        assert unit is not None, f"missing Unit {unit_id}"
        assert (unit.slug, unit.title, unit.glyph, unit.lesson_ids) == (
            slug, title, glyph, lesson_ids,
        )


def test_units_partition_the_planned_lessons_without_overlap_or_gap():
    """Every planned id from 1 through 80 belongs to exactly one unit, except retired id 5.

    The numbered spine M1-M23 is fully placed; the Decode+ data/voice/survey group (M26 AIS,
    M27 DMR/P25, M39 Wi-Fi survey) joins Unit 5 Decode, the Images pair (M24 APT, M25 SSTV) forms
    Unit 8, Meshtastic (M28) forms the Unit 9 mesh mini-track, the Flipper unit (U10) plans
    M29-M38, and Field (U11) holds L40. The hand-over units (U12-U16) plan L41-L80.
    """
    seen = []
    for u in UNITS:
        seen.extend(u.lesson_ids)
    assert sorted(seen) == [lid for lid in range(1, 81) if lid != 5]
    assert len(seen) == len(set(seen)), "a lesson id appears in two units"


def test_unit_for_lesson_maps_ids_to_their_unit():
    assert unit_for_lesson(1).id == 1    # M1 -> U1 Instrument
    assert unit_for_lesson(8).id == 4    # M8 -> U4 Modulation
    assert unit_for_lesson(17).id == 7   # M17 -> U7 counter-surveillance (built first)
    assert unit_for_lesson(18).id == 7   # M18 -> U7 counter-surveillance
    assert unit_for_lesson(20).id == 6   # M20 -> U6 Under the Hood
    assert unit_for_lesson(999) is None


def test_get_unit_rejects_unknown_ids():
    assert get_unit(99) is None
    assert get_unit(0) is None


def test_every_shipped_pack_belongs_to_a_unit(monkeypatch):
    """Guard: a new pack whose id falls outside the unit map would orphan it on the home grid."""
    monkeypatch.chdir(REPO_ROOT)
    lessons = load_lessons("lesson_packs")
    assert lessons, "expected at least one shipped pack"
    for lesson_id in lessons:
        assert unit_for_lesson(lesson_id) is not None, \
            f"lesson {lesson_id} is in no unit — add it to sigint101/units.py UNITS"


def test_teaching_order_walks_the_units_in_display_order():
    """The order a learner meets lessons: unit by unit as the home grid shows them.

    Ids were handed out as lessons were built, so they drift from that order once a unit holds a
    later-built lesson (AIS and DMR close Unit 5; counter-surveillance displays after Unit 6).
    The hand-over ids follow Field in ascending order without moving the shipped lessons.
    """
    order = teaching_order()
    assert order[:15] == (1, 2, 3, 4, *range(6, 17))
    assert order[15:18] == (26, 27, 39)       # Decode+ lessons close Unit 5
    assert order[18:22] == (20, 21, 22, 23)   # Unit 6 Under the Hood
    assert order[22:25] == (17, 18, 19)       # Unit 7 counter-surveillance
    assert order[25:28] == (24, 25, 28)       # Unit 8 Images, Unit 9 Mesh
    assert order[28:38] == tuple(range(29, 39))  # Unit 10 Flipper: M29 intro, then its plan
    assert order[38:39] == (40,)                # Unit 11 Field
    assert order[39:47] == tuple(range(41, 49))  # Unit 12 Cardputer
    assert order[47:55] == tuple(range(49, 57))  # Unit 13 PortaPack
    assert order[55:63] == tuple(range(57, 65))  # Unit 14 Baofeng Handhelds
    assert order[63:71] == tuple(range(65, 73))  # Unit 15 Orbic + Rayhunter
    assert order[71:] == tuple(range(73, 81))    # Unit 16 Flock-You Handheld


def test_teaching_position_is_where_the_lesson_falls_in_that_order():
    assert teaching_position(1) == 1
    assert teaching_position(16) == 15
    assert teaching_position(26) == 16        # AIS: id 26, the 16th lesson taught
    assert teaching_position(39) == 18        # Wi-Fi survey closes Decode
    assert teaching_position(17) == 23        # counter-surveillance framing
    assert teaching_position(28) == 28
    assert teaching_position(29) == 29        # Meet the Flipper opens Flipper, after the mesh
    assert teaching_position(40) == 30        # Leave the Garden closes Field
    assert teaching_position(999) is None     # not in the curriculum map


# A cross-reference in pack copy: "Back in Lesson 13 the aircraft told you where…".
LESSON_REF = re.compile(r"\bLesson (\d+)\b")


def _copy_strings(node):
    """Every string a pack carries — concept, stage bodies, choices, hints — wherever it nests."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _copy_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _copy_strings(value)


def test_every_lesson_n_in_pack_copy_is_the_lesson_shown_as_ln():
    """A "Lesson N" in copy must name the lesson whose tile reads LN.

    Tiles show the teaching-order position (LN = the Nth lesson taught), while pack authors number
    a cross-reference by lesson id. The two agree only when the id-N lesson sits at position N, so
    this holds every reference to that: a "Lesson 17" written for id 17 (shown as L23) fails here
    instead of sending the learner to the wrong tile.
    """
    wrong = []
    for path in sorted((REPO_ROOT / "lesson_packs").glob("*.yaml")):
        pack = yaml.safe_load(path.read_text(encoding="utf-8"))
        for text in _copy_strings(pack):
            for match in LESSON_REF.finditer(text):
                n = int(match.group(1))
                if teaching_position(n) != n:
                    wrong.append(f"{path.name}: 'Lesson {n}'")
    assert not wrong, f"copy names a lesson by id where the tile shows another number: {wrong}"


HANDOVER_UNITS = (
    (12, "cardputer", "Cardputer", "cardputer", tuple(range(41, 49))),
    (13, "portapack-hackrf", "PortaPack", "portapack", tuple(range(49, 57))),
    (14, "baofeng", "Baofeng Handhelds", "baofeng", tuple(range(57, 65))),
    (15, "orbic-rayhunter", "Orbic + Rayhunter", "orbic", tuple(range(65, 73))),
    (16, "flock-handheld", "Flock-You Handheld", "flockyou", tuple(range(73, 81))),
)


def test_handover_units_own_lesson_ids_41_to_80():
    for unit_id, _, _, _, lesson_ids in HANDOVER_UNITS:
        for lesson_id in lesson_ids:
            unit = unit_for_lesson(lesson_id)
            assert unit is not None, f"lesson {lesson_id} has no registered unit"
            assert unit.id == unit_id, f"lesson {lesson_id} belongs to the wrong unit"
    assert unit_for_lesson(81) is None
    assert get_unit(2) is None
    assert get_unit(17) is None
    assert len({unit.slug.casefold() for unit in UNITS}) == len(UNITS)
    assert len({unit.title.casefold() for unit in UNITS}) == len(UNITS)
    assert len({unit.glyph for unit in UNITS}) == len(UNITS)


def test_handover_lessons_take_their_own_numbers_and_shipped_positions_hold():
    built_handover = (
        41, 43, 44,
        49, 50, 51, 52, 53, 54,
        57, 58, 59, 60, 61, 62,
        65, 66, 67, 68, 69,
        73, 74, 75, 76,
    )
    assert [teaching_position(lid) for lid in built_handover] == list(range(31, 55))
    built_from_30 = {39, 40, *built_handover}
    for lesson_id in range(30, 81):
        if lesson_id not in built_from_30:
            assert teaching_position(lesson_id) is None, lesson_id
    assert teaching_position(5) is None

    shipped_positions = {
        **{lid: lid for lid in range(1, 5)},
        **{lid: lid - 1 for lid in range(6, 17)},
        26: 16, 27: 17, 39: 18,
        **{lid: lid - 1 for lid in range(20, 24)},
        17: 23, 18: 24, 19: 25, 24: 26, 25: 27, 28: 28,
        29: 29,
        40: 30,
    }
    assert {lid: teaching_position(lid) for lid in shipped_positions} == shipped_positions
