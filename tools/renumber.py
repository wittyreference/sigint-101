# ABOUTME: Generates display numbers for curriculum units and built lessons in teaching order.
# ABOUTME: Updates the display tables and registered text while preserving ids and links.

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

import yaml

OLD_UNIT_CODES = {
    1: "U1", 3: "U3", 4: "U4", 5: "U5", 6: "U6",
    7: "U7", 8: "U8", 9: "U9", 10: "U10", 11: "U11",
    12: "U12", 13: "U13", 14: "U14", 15: "U15", 16: "U16",
}
OLD_LESSON_CODES = {
    1: "L1", 2: "L2", 3: "L3", 4: "L4",
    6: "L6", 7: "L7", 8: "L8", 9: "L9", 10: "L10", 11: "L11", 12: "L12",
    13: "L13", 14: "L14", 15: "L15", 16: "L16", 26: "L17", 27: "L18", 39: "L19",
    20: "L20", 21: "L21", 22: "L22", 23: "L23",
    17: "L24", 18: "L25", 19: "L26", 24: "L27", 25: "L28", 28: "L29", 29: "L30",
    40: "L40", 41: "L41", 43: "L43", 44: "L44",
    49: "L49", 50: "L50", 51: "L51", 52: "L52", 53: "L53", 54: "L54",
    57: "L57", 58: "L58", 59: "L59", 60: "L60", 61: "L61", 62: "L62",
    65: "L65", 66: "L66", 67: "L67", 68: "L68", 69: "L69",
    73: "L73", 74: "L74", 75: "L75", 76: "L76",
}

UNITS_FILE = "sigint101/units.py"
TABLE_FILE = "docs/curriculum/numbering-2026-12.md"
REGISTRY_FILE = "tools/numbering_refs.json"
BEGIN = (
    "# BEGIN GENERATED DISPLAY NUMBERS "
    "(tools/renumber.py writes this block; do not edit by hand)"
)
END = "# END GENERATED DISPLAY NUMBERS"
PLACEHOLDER = re.compile(r"\{((?:lesson|unit):[^{}]+)\}")


def numbering(root: Path) -> dict:
    """Read the curriculum and number the packs that exist on disk."""
    spec = importlib.util.spec_from_file_location("_renumber_units", root / UNITS_FILE)
    curriculum = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = curriculum
    spec.loader.exec_module(curriculum)

    packs = {}
    for path in sorted((root / "lesson_packs").glob("*.yaml")):
        pack = yaml.safe_load(path.read_text(encoding="utf-8"))
        pack_id = pack["id"]
        if pack_id not in OLD_LESSON_CODES:
            raise ValueError(
                f"{path.relative_to(root)}: pack {pack_id} missing from OLD_LESSON_CODES"
            )
        packs[pack_id] = pack["title"]

    built = [pack_id for pack_id in curriculum.teaching_order() if pack_id in packs]
    if unplaced := packs.keys() - set(built):
        raise ValueError(f"{UNITS_FILE}: packs missing from teaching order: {sorted(unplaced)}")
    return {
        "units": [
            {"id": unit.id, "slug": unit.slug, "title": unit.title,
             "old": OLD_UNIT_CODES[unit.id], "new": f"U{number}"}
            for number, unit in enumerate(curriculum.UNITS, start=1)
        ],
        "lessons": [
            {"pack": pack_id, "title": packs[pack_id],
             "old": OLD_LESSON_CODES[pack_id], "new": f"L{number}"}
            for number, pack_id in enumerate(built, start=1)
        ],
    }


def updated_units(source: str, table: dict) -> str:
    block = [BEGIN]
    for name, rows, id_key in (
        ("UNIT_NUMBERS", table["units"], "id"),
        ("LESSON_NUMBERS", table["lessons"], "pack"),
    ):
        if len(block) > 1:
            block.append("")
        block.append(f"{name} = {{")
        block.extend(f'    {row[id_key]}: {row["new"][1:]},' for row in rows)
        block.append("}")
    block.append(END)
    pattern = re.escape(BEGIN) + r".*?" + re.escape(END)
    updated, count = re.subn(pattern, lambda _: "\n".join(block), source, flags=re.S)
    if count != 1:
        raise ValueError(
            f"{UNITS_FILE}: expected one generated display numbers block, found {count}"
        )
    return updated


def markdown_table(table: dict) -> str:
    lines = [
        "# Curriculum display numbers",
        "",
        "Units and built lessons are numbered in teaching order. The ID columns identify the",
        "units and packs used in URLs and saved progress. Run `python tools/renumber.py` to",
        "regenerate these tables and update the registered references in learner text.",
        "",
        "## Units",
        "",
        "| Unit ID | Slug | Unit | Previous tile | Display tile |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        "| {id} | {slug} | {title} | {old} | {new} |".format_map(row) for row in table["units"]
    )
    lines.extend([
        "",
        "## Lessons",
        "",
        "| Pack ID | Lesson | Previous tile | Display tile |",
        "| --- | --- | --- | --- |",
    ])
    lines.extend(
        "| {pack} | {title} | {old} | {new} |".format_map(row) for row in table["lessons"]
    )
    return "\n".join(lines)


def output_files(root: Path, table: dict) -> dict[str, str]:
    updates = {
        UNITS_FILE: updated_units((root / UNITS_FILE).read_text(encoding="utf-8"), table),
        TABLE_FILE: markdown_table(table),
    }
    display = {f"unit:{row['slug']}": row["new"][1:] for row in table["units"]}
    display.update({f"lesson:{row['pack']}": row["new"][1:] for row in table["lessons"]})
    registry = json.loads((root / REGISTRY_FILE).read_text(encoding="utf-8"))
    for entry in registry["references"]:
        path, template = entry["file"], entry["template"]
        context = f"{path}: template {template!r}"
        parts = PLACEHOLDER.split(template)
        if len(parts) == 1:
            raise ValueError(f"{context} has no target")
        try:
            updated = PLACEHOLDER.sub(lambda match: display[match[1]], template)
        except KeyError as exc:
            raise ValueError(f"{context} names unknown target {exc.args[0]}") from exc
        pattern = r"\d+".join(re.escape(literal) for literal in parts[::2])
        if path not in updates:
            try:
                updates[path] = (root / path).read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(f"{context} could not read file: {exc.strerror}") from exc
        updates[path], count = re.subn(pattern, lambda _: updated, updates[path])
        if count != 1:
            raise ValueError(f"{context} matched {count} times (expected 1)")
    return updates


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate curriculum display numbers.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--check", action="store_true", help="check for drift without writing")
    parser.add_argument("--json", action="store_true", help="print the numbering as JSON")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    try:
        table = numbering(args.root)
        updates = output_files(args.root, table)
        drift = []
        for name, source in updates.items():
            path = args.root / name
            expected = (source.rstrip("\n") + "\n").encode("utf-8")
            if path.is_file() and path.read_bytes() == expected:
                continue
            if args.check:
                drift.append(name)
            elif not args.json:
                path.write_bytes(expected)
        if args.json:
            print(json.dumps(table, ensure_ascii=False, indent=2))
        for name in drift:
            print(f"{name}: numbering differs", file=sys.stderr)
        return int(bool(drift))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"renumber.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
