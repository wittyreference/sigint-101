# ABOUTME: Checks that the quick start accurately describes course checks and kit setup.
# ABOUTME: Compares the documented check scope with the lesson packs.

import re
from pathlib import Path

import yaml

from sigint101.units import get_unit

QUICKSTART = Path(__file__).resolve().parent.parent / "docs" / "quickstart.md"
PACKS = QUICKSTART.parent.parent / "lesson_packs"
README = PACKS.parent / "README.md"

ANT500_KIT_ROW = (
    "| ANT500 telescopic antenna (75 MHz–1 GHz, 20–88 cm, SMA male) | "
    "Ships on the Recon's SDR jack. M6–M7 antennas, plus FM reception for M1–M4 and M12 |"
)
LORA_WHIP_KIT_ROW = (
    "| Fitted 915 MHz LoRa whip (about 17 cm) | "
    "Stays on the Recon's LoRa jack whenever it is powered. "
    "The fixed 915 MHz example in M6; live radio for M11, M28 and M44 |"
)


def test_quickstart_kit_table_names_the_shipped_antennas():
    text = QUICKSTART.read_text(encoding="utf-8")
    section = text.partition("## Kit pieces some lessons use\n")[2].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    assert any(row.startswith("| A second Meshtastic node |") for row in rows)
    assert any(row.startswith("| An antenna for the band |") for row in rows)
    off_kit = [row for row in rows if "dipole" in row.lower()]
    missing = [row for row in (ANT500_KIT_ROW, LORA_WHIP_KIT_ROW) if row not in rows]
    assert not (off_kit or missing), f"off-kit rows: {off_kit}; missing shipped rows: {missing}"


def test_readme_does_not_promise_building_an_antenna():
    text = README.read_text(encoding="utf-8").lower()
    assert "build an antenna" not in text and "tune an antenna" in text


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


_BENCH_SHIPS_TX_OFF_RE = re.compile(
    r"\b(?:ships?|arrives?|comes?)\b[^.?!]*\b(?:transmit|tx)\b[^.?!]*\b(?:off|disabled)\b"
    r"|\b(?:transmit|tx)\b[^.?!]*\b(?:off|disabled)\b[^.?!]*\b(?:ships?|out of the box)\b",
    re.I,
)
_LESSON_28_TX_ON_RE = re.compile(
    r"\blesson\s+28\b[^.?!]*\b(?:turn(?:ing)?\s+(?:it|transmit|tx)\s+on"
    r"|enabl(?:e|ing)\s+(?:it|transmit|tx))\b"
    r"|\b(?:turn(?:ing)?\s+(?:it|transmit|tx)\s+on|enabl(?:e|ing)\s+(?:it|transmit|tx))\b"
    r"[^.?!]*\blesson\s+28\b",
    re.I,
)


def _markdown_section(text: str, heading: str) -> str:
    match = re.search(
        rf"^###\s+{re.escape(heading)}\s*$(.*?)(?=^##|\Z)",
        text,
        re.M | re.S,
    )
    assert match, f"docs/quickstart.md is missing section '### {heading}'"
    return match.group(1)


def _check_bench_radio_tx_off_note(section: str) -> list[str]:
    issues: list[str] = []
    if not _BENCH_SHIPS_TX_OFF_RE.search(section):
        issues.append("missing statement that the box ships with transmit off")
    if not _LESSON_28_TX_ON_RE.search(section):
        issues.append("missing pointer to lesson 28 for turning transmit on")
    return issues


def test_bench_radio_tx_off_probe_rejects_defects_and_accepts_rewordings():
    good_a = (
        'The box ships with transmit off; lesson 28, "A Message That Hops", '
        "shows how to turn it on."
    )
    good_b = "Transmit is disabled when the box ships, and Lesson 28 explains enabling transmit."
    assert _check_bench_radio_tx_off_note(good_a) == []
    assert _check_bench_radio_tx_off_note(good_b) == []

    missing_l28 = "The box ships with transmit off until you enable it."
    assert any("lesson 28" in i for i in _check_bench_radio_tx_off_note(missing_l28))

    missing_ships_off = "Lesson 28 shows how to turn transmit on when you want to send."
    assert any("ships with transmit off" in i
               for i in _check_bench_radio_tx_off_note(missing_ships_off))


def test_quickstart_bench_radio_section_notes_tx_ships_off_and_names_lesson_28():
    quickstart = QUICKSTART.read_text(encoding="utf-8")
    section = _markdown_section(quickstart, "Setting up the bench radio")
    issues = _check_bench_radio_tx_off_note(section)
    assert issues == [], f"Setting up the bench radio issues: {issues}"


def test_quickstart_exam_is_study_and_bench_keeps_conducted_provenance():
    text = QUICKSTART.read_text(encoding="utf-8")
    exam = text.split("## Licence exam trainer", 1)[1].split("\n## ", 1)[0]
    assert "**Licence exam**" in exam and "EXAM" in exam
    bench = _markdown_section(text, "Setting up the bench radio")
    assert re.search(r"\b8\s*dBm\b", bench, re.I)
    assert re.search(r"\b0\.0076\s*W\s+conducted\b", bench, re.I)
    assert not re.search(r"transmit\w*[^.?!]*\b(?:requires?|takes?|needs?)\s+(?:an?\s+)?"
                         r"(?:amateur\s+)?licen[cs]e\b|\bon-ramp to one\b", exam, re.I)
