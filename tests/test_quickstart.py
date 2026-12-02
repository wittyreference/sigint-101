# ABOUTME: Checks that the quick start accurately describes course checks and kit setup.
# ABOUTME: Compares the documented check scope with the lesson packs.

import re
from pathlib import Path

import yaml

from sigint101.units import get_unit

QUICKSTART = Path(__file__).resolve().parent.parent / "docs" / "quickstart.md"
PACKS = QUICKSTART.parent.parent / "lesson_packs"


def test_quickstart_names_the_lessons_with_a_check():
    packs = [yaml.safe_load(path.read_text(encoding="utf-8")) for path in PACKS.glob("*.yaml")]
    checked = {pack["id"] for pack in packs if pack.get("check")}
    text = QUICKSTART.read_text(encoding="utf-8")
    paragraph = re.search(r"^\*\*The check\.\*\*.*?(?=\n\n|\Z)", text, re.M | re.S)
    assert paragraph, "the quick start must have a The check paragraph"

    span = r"(\d+)(?:\s*(?:[-–—]|to|through)\s*(\d+))?"
    scope = re.search(rf"\blessons?\s+({span}(?:\s*(?:,\s*(?:and\s+)?|and\s+){span})*)",
                      paragraph[0], re.I)
    if scope:
        named = {lesson for first, last in re.findall(span, scope[1], re.I)
                 for lesson in range(int(first), int(last or first) + 1)}
    else:
        unit_scope = re.search(r"\bUnit (\d+)'s lessons\b", paragraph[0], re.I)
        assert unit_scope, "The check paragraph must name the lessons with a check"
        unit = get_unit(int(unit_scope[1]))
        assert unit, f"the quick start names an unknown unit: {unit_scope[1]}"
        named = set(unit.lesson_ids) & {pack["id"] for pack in packs}
        missing = sorted(checked - named)
        if missing:
            line = text.count("\n", 0, paragraph.start() + unit_scope.start()) + 1
            omitted = ", ".join(map(str, missing))
            if len(missing) > 1 and missing == list(range(missing[0], missing[-1] + 1)):
                omitted = f"{missing[0]}-{missing[-1]}"
            assert not missing, (f":{line} says only Unit {unit.id}'s lessons end on a check, "
                                 f"but lessons {omitted} carry one too (f11329e).")

    assert named == checked, (f"The check paragraph omits {sorted(checked - named)} "
                              f"and adds {sorted(named - checked)}")


def test_quickstart_says_how_to_set_up_the_second_meshtastic_node():
    # The try stages of lessons 11 and 28 have room for the antenna, the region and the preset
    # only. A node whose primary channel was renamed lands on another frequency slot even with
    # those right, so the kit table carries the whole set-up, the primary channel included.
    rows = [line.lower() for line in QUICKSTART.read_text(encoding="utf-8").splitlines()
            if line.startswith("| A second Meshtastic node |")]
    assert len(rows) == 1, "the kit table must have one row for 'A second Meshtastic node'"
    missing = [words for words in ("antenna", "region", "long turbo", "primary channel")
               if words not in rows[0]]
    assert not missing, f"the second-node row must name {missing}"
