# ABOUTME: Pins display-only renumbering of units (U1-U15) and lessons (L1-L54) in teaching order.
# ABOUTME: Covers units.py, rendered routes, learner references, tools/renumber.py, and saved state.

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101 import bandmap, challenges
from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.progress import Progress
from sigint101.units import UNITS, get_unit, teaching_order, teaching_position
from tests.test_retrieval import _recall_client, _seed_completed

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "tools" / "renumber.py"
REGISTRY_PATH = REPO_ROOT / "tools" / "numbering_refs.json"
TABLE_DOC_PATH = REPO_ROOT / "docs" / "curriculum" / "numbering-2026-12.md"

PINNED_UNITS = (
    (1, "instrument", "Instrument", "U1", "U1"),
    (3, "antennas", "Antennas", "U3", "U2"),
    (4, "modulation", "Modulation", "U4", "U3"),
    (5, "decode", "Decode", "U5", "U4"),
    (6, "under-the-hood", "Under the Hood", "U6", "U5"),
    (7, "counter-surveillance", "Counter-Surveillance", "U7", "U6"),
    (8, "images", "Images", "U8", "U7"),
    (9, "mesh", "Mesh", "U9", "U8"),
    (10, "flipper", "Flipper", "U10", "U9"),
    (11, "field", "Field", "U11", "U10"),
    (12, "cardputer", "Cardputer", "U12", "U11"),
    (13, "portapack-hackrf", "PortaPack", "U13", "U12"),
    (14, "baofeng", "Baofeng Handhelds", "U14", "U13"),
    (15, "orbic-rayhunter", "Orbic + Rayhunter", "U15", "U14"),
    (16, "flock-handheld", "Flock-You Handheld", "U16", "U15"),
)

PINNED_LESSONS = (
    (1, "See the Invisible", "L1", "L1"),
    (2, "Turn It Up", "L2", "L2"),
    (3, "Know Your Instrument", "L3", "L3"),
    (4, "The Number on the Dial", "L4", "L4"),
    (6, "Antennas Are Tuning Forks", "L6", "L5"),
    (7, "Length & Aim", "L7", "L6"),
    (8, "Two Shapes: AM vs FM", "L8", "L7"),
    (9, "The Carrier That Vanishes", "L9", "L8"),
    (10, "The Carrier That Shifts", "L10", "L9"),
    (11, "Below the Noise Floor", "L11", "L10"),
    (12, "The Hidden Text", "L12", "L11"),
    (13, "The Sky Talks", "L13", "L12"),
    (14, "The Return Address", "L14", "L13"),
    (15, "The Envelope Only", "L15", "L14"),
    (16, "What the Aircraft Says", "L16", "L15"),
    (26, "The Sea Talks", "L17", "L16"),
    (27, "The Coded Voice", "L18", "L17"),
    (39, "Envelopes, Not Letters", "L19", "L18"),
    (20, "The First Inch", "L20", "L19"),
    (21, "Slide It Down", "L21", "L20"),
    (22, "Two Streams", "L22", "L21"),
    (23, "What Every Pixel Is", "L23", "L22"),
    (17, "Who's Watching", "L24", "L23"),
    (18, "The Camera's Fingerprint", "L25", "L24"),
    (19, "Catch the Catcher", "L26", "L25"),
    (24, "A Picture From Space", "L27", "L26"),
    (25, "A Picture in the Air", "L28", "L27"),
    (28, "A Message That Hops", "L29", "L28"),
    (29, "Meet the Flipper", "L30", "L29"),
    (40, "Leave the Garden", "L40", "L30"),
    (41, "Meet the Cardputer", "L41", "L31"),
    (43, "Send a Handheld Text", "L43", "L32"),
    (44, "Match the Two Radios", "L44", "L33"),
    (49, "Meet the PortaPack", "L49", "L34"),
    (50, "Find it, then hear it", "L50", "L35"),
    (51, "Save a signal", "L51", "L36"),
    (52, "Two views of the sky", "L52", "L37"),
    (53, "Two views of a page", "L53", "L38"),
    (54, "A computer or the kit", "L54", "L39"),
    (57, "Meet the Baofeng Handhelds", "L57", "L40"),
    (58, "Listening: Weather and Calling", "L58", "L41"),
    (59, "Programming With CHIRP", "L59", "L42"),
    (60, "One Shared Channel Plan", "L60", "L43"),
    (61, "Handheld Beside the Recon", "L61", "L44"),
    (62, "Channels and Firmware", "L62", "L45"),
    (65, "Meet the Orbic", "L65", "L46"),
    (66, "Rayhunter's Web Page", "L66", "L47"),
    (67, "Reading the Result", "L67", "L48"),
    (68, "Side by Side With the Recon", "L68", "L49"),
    (69, "Updating Rayhunter", "L69", "L50"),
    (73, "Meet the handheld", "L73", "L51"),
    (74, "Read the alert", "L74", "L52"),
    (75, "Compare two receivers", "L75", "L53"),
    (76, "Keep a reading", "L76", "L54"),
)

PINNED_UNIT_NUMBERS = {uid: int(new[1:]) for uid, _, _, _, new in PINNED_UNITS}
PINNED_UNIT_NUMBERS_BY_SLUG = {slug: int(new[1:]) for _, slug, _, _, new in PINNED_UNITS}
PINNED_LESSON_NUMBERS = {pack: int(new[1:]) for pack, _, _, new in PINNED_LESSONS}

EXPECTED_JSON_TABLE = {
    "units": [
        {"id": uid, "slug": slug, "title": title, "old": old, "new": new}
        for uid, slug, title, old, new in PINNED_UNITS
    ],
    "lessons": [
        {"pack": pack, "title": title, "old": old, "new": new}
        for pack, title, old, new in PINNED_LESSONS
    ],
}

REF_RE = re.compile(r"(?i:\b(?:units?|lessons?)\s+\d+)|\b[LU]\d{1,2}\b")
PLACEHOLDER_RE = re.compile(r"\{(lesson:\d+|unit:[a-z0-9-]+)\}")
JS_TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\])*"'
    r"|'(?:\\.|[^'\\])*'"
    r"|`(?:\\.|[^`\\])*`"
    r"|(?P<comment>/\*.*?\*/|//[^\n]*)",
    re.S,
)

KNOWN_REFERENCES = (
    ("lesson_packs/11-lora.yaml", r"Unit (\d+) introduces the Cardputer", "unit", "cardputer", 11),
    ("lesson_packs/13-adsb.yaml", r"All of Unit (\d+) you spent naming shapes",
     "unit", "modulation", 3),
    ("lesson_packs/13-adsb.yaml", r"in Unit (\d+) a signal's value was its shape",
     "unit", "modulation", 3),
    ("lesson_packs/19-catch-the-catcher.yaml", r"in Unit (\d+)\. Rayhunter reads",
     "unit", "orbic-rayhunter", 14),
    ("lesson_packs/53-portapack-pocsag.yaml", r"Tap Unit (\d+), Home, Operator mode",
     "unit", "portapack-hackrf", 12),
    ("lesson_packs/68-orbic-with-recon.yaml", r"tap Unit (\d+), Home, Exit SIGINT 101",
     "unit", "orbic-rayhunter", 14),
    ("sigint101/templates/_panels.html", r"Use L(\d+) for recorded APT imagery",
     "lesson", 24, 26),
    ("sigint101/templates/_panels.html", r'href="/lesson/24">Open L(\d+)<',
     "lesson", 24, 26),
    ("docs/quickstart.md", r"L(\d+) meets it", "lesson", 29, 29),
    ("docs/quickstart.md", r"L(\d+) Flock detector", "lesson", 18, 24),
    ("docs/quickstart.md", r"and L(\d+) compare two receivers", "lesson", 75, 53),
    ("docs/quickstart.md", r"\| L(\d+) and Unit \d+'s live panels", "lesson", 19, 25),
    ("docs/quickstart.md", r"and Unit (\d+)'s live panels", "unit", "orbic-rayhunter", 14),
    ("docs/quickstart.md", r"live panels \(L(\d+) to L\d+\)", "lesson", 65, 46),
    ("docs/quickstart.md", r"live panels \(L\d+ to L(\d+)\)", "lesson", 69, 50),
    ("docs/quickstart.md", r"L(\d+) LoRa and", "lesson", 11, 10),
    ("docs/quickstart.md", r"and L(\d+) Meshtastic", "lesson", 28, 28),
    ("docs/quickstart.md", r"\| L(\d+) and the Operate Flock panel", "lesson", 75, 53),
    ("docs/quickstart.md", r"\(L(\d+) plays a recording\)", "lesson", 18, 24),
    ("docs/quickstart.md", r"Open Lesson (\d+) and look at the FM band", "lesson", 1, 1),
    ("docs/quickstart.md", r'lesson (\d+), "A Message That Hops"', "lesson", 28, 28),
    ("docs/quickstart.md", r"lesson (\d+) ships a\s+recorded NOAA-19 APT image",
     "lesson", 24, 26),
)


def _offline_app(tmp_path: Path, **kwargs):
    return create_app(
        pack_dir=PACK_DIR,
        data_dir=tmp_path,
        probe=lambda: RadioProbe(False, "test", "no radio attached"),
        list_devices=lambda: [],
        power_notice_path=tmp_path / "no-power-notice",
        **kwargs,
    )


def _blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _blank_js_comments(text: str) -> str:
    def _replace(match: re.Match) -> str:
        if match.group("comment") is not None:
            return _blank(match)
        return match.group(0)

    return JS_TOKEN_RE.sub(_replace, text)


def _line_offsets(text: str) -> list[int]:
    offsets = [0]
    for line in text.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _compile_template(template: str) -> tuple[re.Pattern, list[tuple[str, int | str]]]:
    parts: list[str] = []
    targets: list[tuple[str, int | str]] = []
    pos = 0
    for match in PLACEHOLDER_RE.finditer(template):
        parts.append(re.escape(template[pos:match.start()]))
        parts.append(r"(\d+)")
        kind, raw_target = match.group(1).split(":", 1)
        targets.append((kind, int(raw_target) if kind == "lesson" else raw_target))
        pos = match.end()
    parts.append(re.escape(template[pos:]))
    return re.compile("".join(parts)), targets


def _load_registry() -> tuple[list[dict], list[dict]]:
    assert REGISTRY_PATH.is_file(), f"missing numbering registry: {REGISTRY_PATH}"
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "tools/numbering_refs.json must be a JSON object"
    assert isinstance(data.get("references"), list), (
        "tools/numbering_refs.json must have a 'references' list"
    )
    assert isinstance(data.get("ignore"), list), (
        "tools/numbering_refs.json must have an 'ignore' list"
    )
    return data["references"], data["ignore"]


def _tile_entries(html: str) -> list[tuple[str, str, str]]:
    """Return (classes, href, inner_html) for every anchor tile in document order."""
    entries = []
    for attrs, body in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.S):
        cls_match = re.search(r'\bclass="([^"]*)"', attrs)
        href_match = re.search(r'\bhref="([^"]*)"', attrs)
        if not cls_match or not href_match:
            continue
        classes = cls_match.group(1).split()
        if "tile" in classes:
            entries.append((cls_match.group(1), href_match.group(1), body))
    return entries


def _tile_code(tile_body: str) -> str:
    match = re.search(r'<span class="tile__code"[^>]*>(.*?)</span>', tile_body, re.S)
    assert match is not None, f"missing .tile__code in tile: {tile_body!r}"
    return " ".join(unescape(match.group(1)).split())


def _page_title(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.S)
    assert match is not None, "missing <title>"
    return " ".join(unescape(match.group(1)).split())


def _back_label(html: str) -> str:
    match = re.search(r'<span class="btn-back__label"[^>]*>(.*?)</span>', html, re.S)
    assert match is not None, "missing .btn-back__label"
    return " ".join(unescape(match.group(1)).split())


# --- R1: units.py display numbers ---------------------------------------------------------------


def test_built_lessons_number_one_to_fifty_four_in_teaching_order():
    lessons = load_lessons(PACK_DIR)
    assert set(lessons) == set(PINNED_LESSON_NUMBERS), (
        f"shipped pack set drifted: {sorted(lessons)}"
    )
    failures: list[str] = []
    for pack_id, expected in PINNED_LESSON_NUMBERS.items():
        actual = teaching_position(pack_id)
        if actual != expected:
            failures.append(f"pack {pack_id}: teaching_position={actual!r} != {expected}")
    built_in_order = [lid for lid in teaching_order() if lid in lessons]
    actual_sequence = [teaching_position(lid) for lid in built_in_order]
    if actual_sequence != list(range(1, 55)):
        failures.append(f"teaching-order sequence={actual_sequence!r} != 1..54")
    for absent_id in (5, 30, 42, 80, 999):
        actual = teaching_position(absent_id)
        if actual is not None:
            failures.append(f"unbuilt/unknown id {absent_id}: teaching_position={actual!r} != None")
    assert not failures, "R1 lesson numbering failures:\n" + "\n".join(failures)


def test_units_number_one_to_fifteen_in_home_order():
    assert len(UNITS) == 15
    failures: list[str] = []
    for idx, unit in enumerate(UNITS, start=1):
        actual = getattr(unit, "number", None)
        expected = PINNED_UNIT_NUMBERS[unit.id]
        if actual != idx or actual != expected:
            failures.append(
                f"unit id {unit.id} ({unit.slug}): number={actual!r} != {idx} (pinned {expected})"
            )
    antennas = get_unit(3)
    if antennas is None or antennas.title != "Antennas":
        failures.append(f"get_unit(3) unexpected: {antennas!r}")
    elif getattr(antennas, "number", None) != 2:
        failures.append(f"get_unit(3).number={getattr(antennas, 'number', None)!r} != 2")
    assert not failures, "R1 unit numbering failures:\n" + "\n".join(failures)


# --- R2: rendered surfaces ----------------------------------------------------------------------


def test_home_unit_tiles_read_u1_to_u15(tmp_path):
    with TestClient(_offline_app(tmp_path)) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    unit_tiles = [
        (href, _tile_code(body))
        for _, href, body in _tile_entries(resp.text)
        if href.startswith("/unit/")
    ]
    expected = [(f"/unit/{uid}", new) for uid, _, _, _, new in PINNED_UNITS]
    assert unit_tiles == expected


def test_unit_pages_read_l1_to_l54(tmp_path):
    failures: list[str] = []
    all_codes: list[str] = []
    with TestClient(_offline_app(tmp_path)) as client:
        for unit in UNITS:
            resp = client.get(f"/unit/{unit.id}")
            assert resp.status_code == 200, unit.id
            for _, href, body in _tile_entries(resp.text):
                match = re.fullmatch(r"/lesson/(\d+)", href)
                if not match:
                    continue
                pack_id = int(match.group(1))
                code = _tile_code(body)
                all_codes.append(code)
                expected = f"L{PINNED_LESSON_NUMBERS[pack_id]}"
                if code != expected:
                    failures.append(
                        f"/unit/{unit.id} {href}: code={code!r} != {expected!r}"
                    )
    if all_codes != [f"L{i}" for i in range(1, 55)]:
        failures.append(f"all unit-page lesson codes={all_codes!r} != L1..L54")
    assert not failures, "R2 unit-page tile failures:\n" + "\n".join(failures)


def test_band_map_uses_the_new_numbers(tmp_path):
    with TestClient(_offline_app(tmp_path)) as client:
        resp = client.get("/bands")
    assert resp.status_code == 200
    rows = re.findall(r'<a class="bandmap__row(?:\s[^"]*)?"([^>]*)>(.*?)</a>', resp.text, re.S)
    assert rows, "expected lesson rows on GET /bands"
    failures: list[str] = []
    for attrs, body in rows:
        lid_match = re.search(r'\bdata-lesson-id="(\d+)"', attrs)
        line_match = re.search(r'<span class="bandmap__line1"[^>]*>(.*?)</span>', body, re.S)
        assert lid_match and line_match, (attrs, body)
        pack_id = int(lid_match.group(1))
        line1 = " ".join(unescape(line_match.group(1)).split())
        expected_prefix = f"L{PINNED_LESSON_NUMBERS[pack_id]} ·"
        if not line1.startswith(expected_prefix):
            failures.append(f"pack {pack_id}: bandmap__line1={line1!r} does not start with "
                            f"{expected_prefix!r}")
    for ids, expected in (
        ((3, 4, 6), "No radio in: L3-L5"),
        ((6, 7, 8), "No radio in: L5-L7"),
        ((39, 20), "No radio in: L18, L19"),
    ):
        actual = bandmap.format_lesson_ids(ids)
        if actual != expected:
            failures.append(f"format_lesson_ids({ids})={actual!r} != {expected!r}")
    assert not failures, "R2 band-map failures:\n" + "\n".join(failures)


def test_recall_eyebrow_uses_the_new_number(tmp_path):
    data_dir = tmp_path / "data"
    _seed_completed(data_dir, (7,))
    now = [1_700_000_000.0]
    with _recall_client(data_dir, PACK_DIR, lambda: now[0]) as client:
        first = client.get("/lesson/13")
        assert first.status_code == 200
        assert 'data-stage="recall"' not in first.text
        now[0] += 86_400
        due = client.get("/lesson/13")
    assert due.status_code == 200
    assert 'data-stage="recall"' in due.text
    text = unescape(due.text)
    failures: list[str] = []
    if "FROM LESSON 6" not in text:
        eyebrow = re.search(r'class="stage-panel__eyebrow"[^>]*>(.*?)</div>', text, re.S)
        failures.append(f"recall eyebrow missing 'FROM LESSON 6': {eyebrow and eyebrow.group(1)!r}")
    back = _back_label(due.text)
    if back != "Unit 4":
        failures.append(f"recall Back label={back!r} != 'Unit 4'")
    assert not failures, "R2 recall failures:\n" + "\n".join(failures)


def test_unit_titles_and_back_labels_use_the_new_number(tmp_path):
    cases = (
        ("/unit/4/challenge", "Unit 3 · Live find", "Unit 3"),
        ("/unit/4/bench", "Unit 3 · Bench (replay)", "Unit 3"),
        ("/unit/4/solo", "Unit 3 · Solo", "Unit 3"),
        ("/unit/5/challenge", "Unit 4 · Live find", "Unit 4"),
        ("/lesson/13", None, "Unit 4"),
        ("/operate/ism?back=/unit/4", None, "Unit 3"),
        ("/operate/ism?back=/lesson/26", None, "Lesson 16"),
        ("/operate/ism?back=/unit/999", None, "Unit"),
    )
    failures: list[str] = []
    with TestClient(_offline_app(tmp_path)) as client:
        for url, title_prefix, expected_back in cases:
            resp = client.get(url)
            assert resp.status_code == 200, (url, resp.status_code)
            if title_prefix is not None:
                title = _page_title(resp.text)
                if not title.startswith(title_prefix):
                    failures.append(f"{url}: title={title!r} does not start with {title_prefix!r}")
            back = _back_label(resp.text)
            if back != expected_back:
                failures.append(f"{url}: back={back!r} != {expected_back!r}")
    assert not failures, "R2 titles/back-label failures:\n" + "\n".join(failures)


def test_logbook_bench_entry_uses_the_new_number(tmp_path):
    app = _offline_app(tmp_path)
    with TestClient(app) as client:
        assert app.state.progress.stage_attempt(
            challenges.BENCH_KIND,
            4,
            1000.0,
            900,
            extra={
                "replay_run_id": "run-renumber",
                "recording": "u4-ism-bench",
                "digest": "aa" * 32,
                "recording_identity": '{"data":[1],"meta":[2],"root":[3]}',
                "tries": 0,
            },
        )
        aid = app.state.progress.attempt(challenges.BENCH_KIND, 4)["attempt"]["attempt_id"]
        inserted, tries = app.state.progress.record_attempt_pass(
            challenges.BENCH_KIND,
            4,
            1000.0,
            None,
            {
                "passed_at": 1005.0,
                "window_s": 900,
                "recording": "u4-ism-bench",
                "digest": "aa" * 32,
                "answer_field": "id",
                "choice": "id-12345",
            },
            attempt_id=aid,
            tries_from_attempt=True,
        )
        assert inserted and tries == 1
        resp = client.get("/logbook")
    assert resp.status_code == 200
    entry = re.search(
        r'<li\b[^>]*data-logbook-bench="4"[^>]*>(.*?)</li>', resp.text, re.S
    )
    assert entry is not None, 'missing data-logbook-bench="4" row on /logbook'
    entry_text = " ".join(unescape(re.sub(r"<[^>]+>", " ", entry.group(1))).split())
    assert "Unit 3 · Bench (replay)" in entry_text, (
        f"logbook bench row did not use display unit number: {entry_text!r}"
    )


def test_apt_note_points_at_the_new_tile(tmp_path):
    with TestClient(_offline_app(tmp_path)) as client:
        resp = client.get("/operate/apt")
    assert resp.status_code == 200
    text = unescape(resp.text)
    failures: list[str] = []
    if "Use L26 for recorded APT imagery" not in text:
        failures.append("GET /operate/apt missing 'Use L26 for recorded APT imagery'")
    if 'href="/lesson/24">Open L26</a>' not in resp.text:
        failures.append('GET /operate/apt missing \'href="/lesson/24">Open L26</a>\'')
    assert not failures, "R2 APT note failures:\n" + "\n".join(failures)


# --- R3: learner-text reference registry --------------------------------------------------------


def _scan_text_file(path: Path, cleaned: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0)) for m in REF_RE.finditer(cleaned)]


def _scan_py_strings(path: Path) -> list[tuple[int, int, str]]:
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                doc_ids.add(id(node.body[0].value))
    offsets = _line_offsets(src)
    hits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in doc_ids
        ):
            if not REF_RE.search(node.value):
                continue
            start = offsets[node.lineno - 1] + node.col_offset
            end = offsets[node.end_lineno - 1] + node.end_col_offset
            raw_segment = src[start:end]
            raw_matches = list(REF_RE.finditer(raw_segment))
            if raw_matches:
                for m in raw_matches:
                    hits.append((start + m.start(), start + m.end(), m.group(0)))
            else:
                for m in REF_RE.finditer(node.value):
                    hits.append((start, end, m.group(0)))
    return hits


def _scan_all_learner_files() -> dict[str, list[tuple[int, int, str]]]:
    found: dict[str, list[tuple[int, int, str]]] = {}

    for path in sorted((REPO_ROOT / "lesson_packs").glob("*.yaml")):
        cleaned = re.sub(r"(?m)^\s*#.*$", _blank, path.read_text(encoding="utf-8"))
        hits = _scan_text_file(path, cleaned)
        if hits:
            found[path.relative_to(REPO_ROOT).as_posix()] = hits

    for path in sorted((REPO_ROOT / "sigint101" / "templates").glob("*.html")):
        cleaned = path.read_text(encoding="utf-8")
        cleaned = re.sub(r"\{#.*?#\}", _blank, cleaned, flags=re.S)
        cleaned = re.sub(r"<!--.*?-->", _blank, cleaned, flags=re.S)
        cleaned = re.sub(r"<svg\b.*?</svg>", _blank, cleaned, flags=re.S | re.I)
        hits = _scan_text_file(path, cleaned)
        if hits:
            found[path.relative_to(REPO_ROOT).as_posix()] = hits

    for path in sorted((REPO_ROOT / "sigint101").glob("*.py")):
        hits = _scan_py_strings(path)
        if hits:
            found[path.relative_to(REPO_ROOT).as_posix()] = hits

    for path in sorted((REPO_ROOT / "sigint101" / "static").glob("*.js")):
        cleaned = _blank_js_comments(path.read_text(encoding="utf-8"))
        hits = _scan_text_file(path, cleaned)
        if hits:
            found[path.relative_to(REPO_ROOT).as_posix()] = hits

    quickstart = REPO_ROOT / "docs" / "quickstart.md"
    qs_hits = _scan_text_file(quickstart, quickstart.read_text(encoding="utf-8"))
    if qs_hits:
        found["docs/quickstart.md"] = qs_hits

    return found


def test_every_numbered_reference_in_learner_text_is_registered():
    problems: list[str] = []
    allowed_spans: dict[str, list[tuple[int, int]]] = {}

    if not REGISTRY_PATH.is_file():
        problems.append(f"missing registry file: {REGISTRY_PATH.relative_to(REPO_ROOT)}")
    else:
        references, ignores = _load_registry()
        for entry in references:
            rel = entry["file"]
            template = entry["template"]
            file_path = REPO_ROOT / rel
            if not file_path.is_file():
                problems.append(f"registry names missing file: {rel}")
                continue
            raw = file_path.read_text(encoding="utf-8")
            pattern, _ = _compile_template(template)
            matches = list(pattern.finditer(raw))
            if len(matches) != 1:
                problems.append(
                    f"{rel}: template {template!r} matched {len(matches)} times (expected 1)"
                )
                continue
            allowed_spans.setdefault(rel, []).append((matches[0].start(), matches[0].end()))

        for entry in ignores:
            rel = entry["file"]
            text = entry["text"]
            reason = entry.get("reason", "")
            if not isinstance(text, str) or not text or not isinstance(reason, str) or not reason:
                problems.append(f"malformed ignore entry: {entry!r}")
                continue
            file_path = REPO_ROOT / rel
            if not file_path.is_file():
                problems.append(f"ignore names missing file: {rel}")
                continue
            raw = file_path.read_text(encoding="utf-8")
            matches = list(re.finditer(re.escape(text), raw))
            if not matches:
                problems.append(f"{rel}: ignore text not found: {text!r}")
                continue
            for m in matches:
                allowed_spans.setdefault(rel, []).append((m.start(), m.end()))

    for rel, hits in sorted(_scan_all_learner_files().items()):
        raw = (REPO_ROOT / rel).read_text(encoding="utf-8")
        spans = allowed_spans.get(rel, [])
        for start, end, token in hits:
            if not any(s <= start and end <= e for s, e in spans):
                line_no = raw.count("\n", 0, start) + 1
                problems.append(f"unregistered reference {rel}:{line_no}: {token!r}")

    assert not problems, "R3 unregistered reference failures:\n" + "\n".join(problems)


def test_registered_references_resolve_to_their_targets():
    references, _ = _load_registry()
    problems: list[str] = []
    resolved_spans: dict[tuple[str, int, int], tuple[str, int | str]] = {}

    for entry in references:
        rel = entry.get("file")
        template = entry.get("template")
        if not isinstance(rel, str) or not isinstance(template, str):
            problems.append(f"malformed reference entry: {entry!r}")
            continue
        file_path = REPO_ROOT / rel
        if not file_path.is_file():
            problems.append(f"missing referenced file: {rel}")
            continue
        pattern, targets = _compile_template(template)
        if not targets:
            problems.append(f"{rel}: template has no placeholder: {template!r}")
            continue
        raw = file_path.read_text(encoding="utf-8")
        matches = list(pattern.finditer(raw))
        if len(matches) != 1:
            problems.append(
                f"{rel}: template {template!r} matched {len(matches)} times (expected 1)"
            )
            continue
        match = matches[0]
        for group_idx, (kind, target) in enumerate(targets, start=1):
            if kind == "lesson":
                expected = PINNED_LESSON_NUMBERS.get(target)
            else:
                expected = PINNED_UNIT_NUMBERS_BY_SLUG.get(target)
            if expected is None:
                problems.append(f"{rel}: unknown placeholder target {kind}:{target}")
                continue
            actual = int(match.group(group_idx))
            if actual != expected:
                problems.append(
                    f"{rel}: template {template!r} placeholder {kind}:{target} reads "
                    f"{actual}, expected {expected}"
                )
            resolved_spans[(rel, match.start(group_idx), match.end(group_idx))] = (kind, target)

    for rel, known_pat, expected_kind, expected_target, expected_num in KNOWN_REFERENCES:
        raw = (REPO_ROOT / rel).read_text(encoding="utf-8")
        match = re.search(known_pat, raw)
        if match is None:
            continue
        actual_num = int(match.group(1))
        if actual_num != expected_num:
            problems.append(
                f"{rel}: known ref {known_pat!r} reads {actual_num}, expected {expected_num}"
            )
        span_key = (rel, match.start(1), match.end(1))
        registered_target = resolved_spans.get(span_key)
        if registered_target != (expected_kind, expected_target):
            problems.append(
                f"{rel}: known ref {known_pat!r} at {span_key[1:]} has registry target "
                f"{registered_target!r}, expected {(expected_kind, expected_target)!r}"
            )

    assert not problems, "R3 registry resolution failures:\n" + "\n".join(problems)


# --- R4: deterministic re-runnable renumber script ----------------------------------------------


def test_script_reproduces_the_committed_numbering():
    assert SCRIPT_PATH.is_file(), f"missing script: {SCRIPT_PATH}"
    check_proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_proc.returncode == 0, (
        f"renumber.py --check failed (rc={check_proc.returncode}):\n"
        f"stdout:\n{check_proc.stdout}\nstderr:\n{check_proc.stderr}"
    )

    json_proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert json_proc.returncode == 0, (
        f"renumber.py --json failed (rc={json_proc.returncode}):\n"
        f"stdout:\n{json_proc.stdout}\nstderr:\n{json_proc.stderr}"
    )
    payload = json.loads(json_proc.stdout)
    assert payload == EXPECTED_JSON_TABLE


def test_script_is_deterministic_and_rerunnable(tmp_path):
    assert SCRIPT_PATH.is_file(), f"missing script: {SCRIPT_PATH}"
    assert REGISTRY_PATH.is_file(), f"missing registry: {REGISTRY_PATH}"
    assert TABLE_DOC_PATH.is_file(), f"missing numbering table doc: {TABLE_DOC_PATH}"
    references, ignores = _load_registry()

    to_copy: set[str] = {
        "sigint101/units.py",
        "tools/numbering_refs.json",
        "docs/curriculum/numbering-2026-12.md",
    }
    for pack in (REPO_ROOT / "lesson_packs").glob("*.yaml"):
        to_copy.add(pack.relative_to(REPO_ROOT).as_posix())
    for entry in (*references, *ignores):
        to_copy.add(entry["file"])

    for rel in sorted(to_copy):
        src = REPO_ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    pack19_rel = "lesson_packs/19-catch-the-catcher.yaml"
    pack19_path = tmp_path / pack19_rel
    original_pack19 = pack19_path.read_bytes()
    pack19_refs = [entry for entry in references if entry["file"] == pack19_rel]
    assert pack19_refs, f"no registry template for {pack19_rel}"

    mutated = pack19_path.read_text(encoding="utf-8")
    replaced = False
    for entry in pack19_refs:
        pattern, targets = _compile_template(entry["template"])
        match = pattern.search(mutated)
        assert match is not None, f"template did not match {pack19_rel}: {entry['template']!r}"
        for idx, (kind, _) in enumerate(targets, start=1):
            if kind == "unit":
                mutated = mutated[:match.start(idx)] + "99" + mutated[match.end(idx):]
                replaced = True
                break
        if replaced:
            break
    assert replaced, f"no unit placeholder found in registry templates for {pack19_rel}"
    pack19_path.write_text(mutated, encoding="utf-8")
    assert pack19_path.read_bytes() != original_pack19

    first_run = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--root", str(tmp_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first_run.returncode == 0, (
        f"first write run failed (rc={first_run.returncode}):\n"
        f"stdout:\n{first_run.stdout}\nstderr:\n{first_run.stderr}"
    )
    assert pack19_path.read_bytes() == original_pack19

    after_first = {
        p.relative_to(tmp_path).as_posix(): p.read_bytes()
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }

    second_run = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--root", str(tmp_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second_run.returncode == 0, (
        f"second write run failed (rc={second_run.returncode}):\n"
        f"stdout:\n{second_run.stdout}\nstderr:\n{second_run.stderr}"
    )
    after_second = {
        p.relative_to(tmp_path).as_posix(): p.read_bytes()
        for p in sorted(tmp_path.rglob("*"))
        if p.is_file()
    }
    assert after_second == after_first

    check_run = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--root", str(tmp_path), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_run.returncode == 0, (
        f"--check after write failed (rc={check_run.returncode}):\n"
        f"stdout:\n{check_run.stdout}\nstderr:\n{check_run.stderr}"
    )


# --- R5: saved state and routes unchanged (guards; pass at base) --------------------------------


def test_every_lesson_and_unit_route_still_answers(tmp_path):
    lessons = load_lessons(PACK_DIR)
    assert len(lessons) == 54
    assert len(UNITS) == 15
    failures: list[str] = []
    with TestClient(_offline_app(tmp_path)) as client:
        for pack_id in sorted(lessons):
            resp = client.get(f"/lesson/{pack_id}")
            if resp.status_code != 200:
                failures.append(f"GET /lesson/{pack_id} -> {resp.status_code}")

        seen_hrefs: set[str] = set()
        home = client.get("/")
        assert home.status_code == 200
        for _, href, _ in _tile_entries(home.text):
            seen_hrefs.add(href)

        for unit in UNITS:
            resp = client.get(f"/unit/{unit.id}")
            if resp.status_code != 200:
                failures.append(f"GET /unit/{unit.id} -> {resp.status_code}")
                continue
            for _, href, _ in _tile_entries(resp.text):
                seen_hrefs.add(href)

        for href in sorted(seen_hrefs):
            resp = client.get(href)
            if resp.status_code != 200:
                failures.append(f"GET {href} -> {resp.status_code}")

    assert not failures, "R5 route guard failures:\n" + "\n".join(failures)


def test_qa_era_progress_keeps_its_done_states(tmp_path):
    done_packs = {1, 2, 3, 4, 6, 7, 13, 26, 29, 40, 41, 76}
    prog = Progress(tmp_path / "progress.db")
    for pack_id in sorted(done_packs):
        prog.mark_completed(pack_id)
    prog.mark_opened(8)
    prog.close()

    failures: list[str] = []
    seen_lesson_packs: set[int] = set()
    with TestClient(_offline_app(tmp_path)) as client:
        for unit in UNITS:
            resp = client.get(f"/unit/{unit.id}")
            assert resp.status_code == 200, unit.id
            for classes, href, _ in _tile_entries(resp.text):
                match = re.fullmatch(r"/lesson/(\d+)", href)
                if not match:
                    continue
                pack_id = int(match.group(1))
                seen_lesson_packs.add(pack_id)
                is_done = "tile--done" in classes.split()
                expected_done = pack_id in done_packs
                if is_done != expected_done:
                    failures.append(
                        f"/unit/{unit.id} {href}: tile--done={is_done} != {expected_done}"
                    )

        home = client.get("/")
        assert home.status_code == 200
        done_units = {
            href
            for classes, href, _ in _tile_entries(home.text)
            if href.startswith("/unit/") and "tile--done" in classes.split()
        }
        for required_done in ("/unit/1", "/unit/3"):
            if required_done not in done_units:
                failures.append(
                    f"home {required_done} missing tile--done (done={sorted(done_units)})"
                )

    assert seen_lesson_packs == set(PINNED_LESSON_NUMBERS)
    assert not failures, "R5 progress guard failures:\n" + "\n".join(failures)
