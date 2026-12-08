# ABOUTME: The curriculum map: the six-unit numbered spine (U1-U6) plus the U7 counter-
# ABOUTME: surveillance track, grouping lessons for the home nav; membership looked up by id.

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    """One curriculum unit: a named group of lessons the home grid drills into.

    Membership is the plan's fixed module spine (U1 = M1-M4, and so on), so it lives here
    as curriculum rather than being declared per pack — a pack's id is enough to place it.
    `glyph` names the line icon the home tile draws (see home.html's glyph macro).
    `lesson_ids` is every *planned* lesson in the unit, in order; a unit shows only the ones
    whose packs have actually loaded, so unbuilt lessons simply do not appear yet (no lock, D16).
    """

    id: int
    slug: str
    title: str
    glyph: str
    lesson_ids: tuple


# The curriculum spine from the plan. Glyphs map 1:1 onto the home template's icon set.
# U7 is the counter-surveillance track (activated 2026-10-29); it is built first, so its
# lesson ids (17-19) are the lowest of the as-yet-unbuilt range even though it displays last.
UNITS: tuple = (
    Unit(1, "instrument", "Instrument", "waterfall", (1, 2, 3, 4)),
    Unit(3, "antennas", "Antennas", "antenna", (6, 7)),
    Unit(4, "modulation", "Modulation", "wave", (8, 9, 10, 11, 12)),
    Unit(5, "decode", "Decode", "decode", (13, 14, 15, 16, 26, 27, 39)),
    Unit(6, "under-the-hood", "Under the Hood", "gear", (20, 21, 22, 23)),
    Unit(7, "counter-surveillance", "Counter-Surveillance", "counter-surv", (17, 18, 19)),
    Unit(8, "images", "Images", "images", (24, 25)),
    Unit(9, "mesh", "Mesh", "mesh", (28,)),
    # U10 the Flipper unit (2026-10-31): a device-in-hand tour of the base capabilities, with the
    # nomad console as a live mirror over USB. M29 intro, M30-M36 one per capability, M37 rig
    # rescue, M38 capstone. Lesson ids are planned; a lesson appears once its pack has loaded.
    Unit(10, "flipper", "Flipper", "flipper", (29, 30, 31, 32, 33, 34, 35, 36, 37, 38)),
    # U11 closing unit: leave the garden and run the field card's real tool in Terminal.
    Unit(11, "field", "Field", "field", (40,)),
    Unit(12, "cardputer", "Cardputer", "cardputer", (41, 42, 43, 44, 45, 46, 47, 48)),
    Unit(13, "portapack-hackrf", "PortaPack", "portapack", (49, 50, 51, 52, 53, 54, 55, 56)),
    Unit(14, "baofeng", "Baofeng Handhelds", "baofeng", (57, 58, 59, 60, 61, 62, 63, 64)),
    Unit(15, "orbic-rayhunter", "Orbic + Rayhunter", "orbic", (65, 66, 67, 68, 69, 70, 71, 72)),
    Unit(16, "flock-handheld", "Flock-You Handheld", "flockyou", (73, 74, 75, 76, 77, 78, 79, 80)),
)

# Retired teaching-order positions stay unused so live lessons keep their L-numbers unchanged.
_RETIRED_POSITIONS: tuple[int, ...] = (5,)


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

    Ids were handed out as lessons were built, so they are not this order (AIS, id 26, is the 17th
    lesson taught). Ids stay the storage keys and the URLs; this order is what the learner is shown.
    """
    return tuple(lesson_id for unit in UNITS for lesson_id in unit.lesson_ids)


def teaching_position(lesson_id: int) -> int | None:
    """Where a lesson falls in the teaching order, counting from 1; None if it is in no unit."""
    order = teaching_order()
    if lesson_id not in order:
        return None
    pos = order.index(lesson_id) + 1
    for retired in _RETIRED_POSITIONS:
        if pos >= retired:
            pos += 1
    return pos
