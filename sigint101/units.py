# ABOUTME: Groups lesson packs into curriculum units for the home grid and lesson navigation.
# ABOUTME: Assigns display numbers in teaching order and looks up membership by stable id.

from __future__ import annotations

from dataclasses import dataclass

# BEGIN GENERATED DISPLAY NUMBERS (tools/renumber.py writes this block; do not edit by hand)
UNIT_NUMBERS = {
    1: 1,
    3: 2,
    4: 3,
    5: 4,
    6: 5,
    7: 6,
    8: 7,
    9: 8,
    10: 9,
    11: 10,
    12: 11,
    13: 12,
    14: 13,
    15: 14,
    16: 15,
}

LESSON_NUMBERS = {
    1: 1,
    2: 2,
    3: 3,
    4: 4,
    6: 5,
    7: 6,
    8: 7,
    9: 8,
    10: 9,
    11: 10,
    12: 11,
    13: 12,
    14: 13,
    15: 14,
    16: 15,
    26: 16,
    27: 17,
    39: 18,
    20: 19,
    21: 20,
    22: 21,
    23: 22,
    17: 23,
    18: 24,
    19: 25,
    24: 26,
    25: 27,
    28: 28,
    29: 29,
    40: 30,
    41: 31,
    43: 32,
    44: 33,
    49: 34,
    50: 35,
    51: 36,
    52: 37,
    53: 38,
    54: 39,
    57: 40,
    58: 41,
    59: 42,
    60: 43,
    61: 44,
    62: 45,
    65: 46,
    66: 47,
    67: 48,
    68: 49,
    69: 50,
    73: 51,
    74: 52,
    75: 53,
    76: 54,
}
# END GENERATED DISPLAY NUMBERS


@dataclass(frozen=True)
class Unit:
    """One curriculum unit: a named group of lessons the home grid drills into.

    Membership follows the plan's fixed module spine: a pack's id is enough to place it.
    `number` is the unit's display number in the home grid.
    `glyph` names the line icon the home tile draws (see home.html's glyph macro).
    `lesson_ids` is every *planned* lesson in the unit, in order; a unit shows only the ones
    whose packs have actually loaded, so unbuilt lessons simply do not appear yet (no lock, D16).
    """

    id: int
    slug: str
    title: str
    glyph: str
    lesson_ids: tuple

    @property
    def number(self) -> int:
        return UNIT_NUMBERS[self.id]


# The curriculum spine from the plan. Glyphs map 1:1 onto the home template's icon set.
# The counter-surveillance track was built ahead of Under the Hood, giving it lesson ids 17-19.
UNITS: tuple = (
    Unit(1, "instrument", "Instrument", "waterfall", (1, 2, 3, 4)),
    Unit(3, "antennas", "Antennas", "antenna", (6, 7)),
    Unit(4, "modulation", "Modulation", "wave", (8, 9, 10, 11, 12)),
    Unit(5, "decode", "Decode", "decode", (13, 14, 15, 16, 26, 27, 39)),
    Unit(6, "under-the-hood", "Under the Hood", "gear", (20, 21, 22, 23)),
    Unit(7, "counter-surveillance", "Counter-Surveillance", "counter-surv", (17, 18, 19)),
    Unit(8, "images", "Images", "images", (24, 25)),
    Unit(9, "mesh", "Mesh", "mesh", (28,)),
    # The Flipper unit: a device-in-hand tour of the base capabilities, with the
    # nomad console as a live mirror over USB. M29 intro, M30-M36 one per capability, M37 rig
    # rescue, M38 capstone. Lesson ids are planned; a lesson appears once its pack has loaded.
    Unit(10, "flipper", "Flipper", "flipper", (29, 30, 31, 32, 33, 34, 35, 36, 37, 38)),
    # The Field unit: leave the garden and run the field card's real tool in Terminal.
    Unit(11, "field", "Field", "field", (40,)),
    Unit(12, "cardputer", "Cardputer", "cardputer", (41, 42, 43, 44, 45, 46, 47, 48)),
    Unit(13, "portapack-hackrf", "PortaPack", "portapack", (49, 50, 51, 52, 53, 54, 55, 56)),
    Unit(14, "baofeng", "Baofeng Handhelds", "baofeng", (57, 58, 59, 60, 61, 62, 63, 64)),
    Unit(15, "orbic-rayhunter", "Orbic + Rayhunter", "orbic", (65, 66, 67, 68, 69, 70, 71, 72)),
    Unit(16, "flock-handheld", "Flock-You Handheld", "flockyou", (73, 74, 75, 76, 77, 78, 79, 80)),
)

def get_unit(unit_id: int) -> Unit | None:
    """The unit with this id, or None if there is no such unit."""
    for unit in UNITS:
        if unit.id == unit_id:
            return unit
    return None


def unit_for_lesson(lesson_id: int) -> Unit | None:
    """The unit a lesson id belongs to, or None if it falls outside the curriculum map."""
    for unit in UNITS:
        if lesson_id in unit.lesson_ids:
            return unit
    return None


def teaching_order() -> tuple:
    """Every planned lesson id in the order a learner meets them: unit by unit, as displayed.

    Ids stay the storage keys and the URLs. Display numbers follow this order, skipping plans
    without a built pack.
    """
    return tuple(lesson_id for unit in UNITS for lesson_id in unit.lesson_ids)


def teaching_position(lesson_id: int) -> int | None:
    """The display number of a built lesson, or None for an unbuilt or unknown id."""
    return LESSON_NUMBERS.get(lesson_id)
