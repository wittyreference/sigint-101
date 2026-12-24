# ABOUTME: Guards the course voice across shipped lesson packs and rendered templates:
# ABOUTME: unit-opening "comrade" scope, "Takeaway:", hints, exam feedback, and sealed labels.

from __future__ import annotations

import ast
import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from sigint101 import exam
from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import INSTRUMENT_PANELS, load_lesson_file, parse_lesson
from sigint101.progress import Progress
from sigint101.units import UNITS
from tests.test_templates import _console, _section, _sections

ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = ROOT / "lesson_packs"

# (Repository-relative path, exact phrase, reason) for proper names and quoted official titles.
ALLOWED_BRITISH: tuple[tuple[str, str, str], ...] = ()

BRITISH_SPELLINGS = tuple(
    (re.compile(rf"\b(?:{pattern})\b", re.I), replacement)
    for pattern, replacement in (
        (r"colour(s|ed|ing|ful|blind)?", r"color\1"),
        (r"centre(s|d)?", r"center\1"),
        (r"(kilo|centi|milli)?metre(s)?", r"\1meter\2"),
        (r"labell(ed|ing)", r"label\1"),
        (r"licence(s)?", r"license\1"),
        (r"recognis(e|ed|es|ing)", r"recogniz\1"),
        (r"signall(ed|ing)", r"signal\1"),
        (r"harbour(s)?", r"harbor\1"),
        (r"aeroplane(s)?", r"airplane\1"),
        (r"behaviour(s|al)?", r"behavior\1"),
        (r"catalogu(?:e|(ed)|e(s)|(ing))", r"catalog\1\2\3"),
        (r"uncatalogued", "uncataloged"),
        (r"neighbour(s|ing|hood)?", r"neighbor\1"),
        (r"programme(s)?", r"program\1"),
        (r"cancell(ed|ing)", r"cancel\1"),
        (r"acknowledgement(s)?", r"acknowledgment\1"),
        (r"manoeuv(?:re?|er?)?(\w*)", r"maneuver\1"),
        (r"draught", "draft"),
        (r"favour(ite|s)?", r"favor\1"),
        (r"honour(s)?", r"honor\1"),
        (r"organis(e|ed|ation)", r"organiz\1"),
        (r"analys(e|ed|ing)", r"analyz\1"),
        (r"travell(ed|ing)", r"travel\1"),
        (r"modell(ed|ing)", r"model\1"),
        (r"grey", "gray"),
        (r"aluminium", "aluminum"),
        (r"defence", "defense"),
        (r"fibre", "fiber"),
        (r"litre(s)?", r"liter\1"),
        (r"optimis(e|ed|ation)", r"optimiz\1"),
        (r"synchronis(e|ed|ation)", r"synchroniz\1"),
        (r"analogue(s)?", r"analog\1"),
        (
            r"(real|minim|maxim|visual|digit|initial|normal|util|priorit|summar|author|categor|custom)"
            r"is(e|ed|es|ing|ation)(s)?",
            r"\1iz\2\3",
        ),
        (r"(arm|hum|lab|rum|vap|flav)our(s|ed|ing)?", r"\1or\2"),
        (r"(channe|leve|tunne|fue)ll(ed|ing)", r"\1l\2"),
        (r"artefact(s)?", r"artifact\1"),
        (r"offence(s)?", r"offense\1"),
        (r"practis(e|ed|ing)", r"practic\1"),
        (r"tyre(s)?", r"tire\1"),
    )
)

JINJA_MARKUP = re.compile(r"\{\#.*?\#\}|\{\{.*?\}\}|\{%.*?%\}", re.S)
TEXT_ATTRIBUTES = frozenset({"alt", "title", "aria-label", "placeholder"})

# Match comment and string tokens together so a URL or comment marker inside a string is not
# treated as a comment. Skip regex literals in the expression positions used by these scripts.
JS_TOKEN = re.compile(r"""
    //[^\n]* | /\*[\s\S]*?\*/
    | (?<=[(:,=!?&|;\[\{])\s*/(?![/*])(?:\\.| \[(?:\\.|[^\]\\\r\n])*\] |[^/\\[\r\n])+/[a-z]*
    | (?P<quoted>"(?:\\[\s\S]|[^"\\\r\n])*"|'(?:\\[\s\S]|[^'\\\r\n])*')
    | (?P<template>`) | (?P<brace>[{}])
""", re.X)
JS_TEMPLATE_EDGE = re.compile(r"\\[\s\S]|\$\{|`")


def _strings_by_field(value, field=""):
    if isinstance(value, str):
        yield field, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _strings_by_field(child, f"{field}.{key}" if field else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _strings_by_field(child, f"{field}[{index}]")


class _TemplateText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.strings = []

    def handle_data(self, data):
        self.strings.append((self.getpos()[0], data))

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in TEXT_ATTRIBUTES and value:
                self.strings.append((f"{self.getpos()[0]} @{name}", value))


def _js_strings(source, start=0, *, interpolation=False):
    depth = 0
    while token := JS_TOKEN.search(source, start):
        start = token.end()
        if token["quoted"]:
            yield token.start() + 1, token[0][1:-1]
        elif token["template"]:
            literal_start = start
            while edge := JS_TEMPLATE_EDGE.search(source, start):
                start = edge.end()
                if edge[0].startswith("\\"):
                    continue
                yield literal_start, source[literal_start:edge.start()]
                if edge[0] != "${":
                    break
                start = yield from _js_strings(source, start, interpolation=True)
                literal_start = start
        elif interpolation and token["brace"]:
            if token[0] == "}" and depth == 0:
                return start
            depth += 1 if token[0] == "{" else -1
    return len(source)


def _python_strings(source):
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    docstrings = set()
    for node in nodes:
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node) is not None:
                docstrings.add(node.body[0].value)
    for node in nodes:
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node not in docstrings
        ):
            yield node.lineno, node.value


def _spelling_surfaces():
    for path in sorted(PACK_DIR.glob("*.yaml")):
        yield path, _strings_by_field(yaml.safe_load(path.read_text(encoding="utf-8")))
    for path in sorted((ROOT / "sigint101/templates").rglob("*")):
        if path.is_file():
            parser = _TemplateText()
            source = JINJA_MARKUP.sub(lambda m: "\n" * m[0].count("\n"),
                                      path.read_text(encoding="utf-8"))
            parser.feed(source)
            parser.close()
            yield path, parser.strings
    for path in sorted((ROOT / "sigint101/static").glob("*.js")):
        source = path.read_text(encoding="utf-8")
        yield path, [(source.count("\n", 0, start) + 1, value)
                     for start, value in _js_strings(source)]
    for name in ("docs/quickstart.md", "LEGAL-NOTICE.md"):
        path = ROOT / name
        yield path, [(1, path.read_text(encoding="utf-8"))]
    path = ROOT / "docs/curriculum/term_registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    yield path, [(field, value) for field, value in _strings_by_field(registry)
                 if field.rsplit(".", 1)[-1] == "anchor"]
    for name in ("solos", "challenges", "units", "bandmap"):
        path = ROOT / f"sigint101/{name}.py"
        yield path, _python_strings(path.read_text(encoding="utf-8"))


def test_learner_text_uses_us_spelling():
    hits = []
    for path, strings in _spelling_surfaces():
        relative = path.relative_to(ROOT).as_posix()
        for location, value in strings:
            for allowed_path, phrase, _reason in ALLOWED_BRITISH:
                if relative == allowed_path:
                    value = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)",
                                   lambda m: re.sub(r"[^\n]", " ", m[0]), value)
            for pattern, replacement in BRITISH_SPELLINGS:
                for match in pattern.finditer(value):
                    word = match[0]
                    us = match.expand(replacement).lower()
                    if word.isupper():
                        us = us.upper()
                    elif word[0].isupper():
                        us = us.capitalize()
                    at = location
                    if isinstance(location, int):
                        at += value.count("\n", 0, match.start())
                    hits.append(f"{relative}:{at}: {word} -> {us}")
    assert not hits, "British spelling in learner text:\n" + "\n".join(hits)


def test_user_messages_use_us_spelling():
    messages = (
        ("capture.py", "Capture start was canceled", "Capture start was cancelled", 3),
        ("meteor.py", "SatDump launch was canceled.", "SatDump launch was cancelled.", 1),
        ("receiver_lifecycle.py", "receiver start was canceled", "receiver start was cancelled", 5),
        ("replay.py", "receiver start was canceled", "receiver start was cancelled", 1),
        ("spectrum.py", '_hz(center, "center")', '_hz(center, "centre")', 1),
        ("ais.py", "Restricted maneuverability", "Restricted manoeuverability", 1),
        ("ais.py", "Constrained by her draft", "Constrained by her draught", 1),
    )
    problems = []
    for name, us, british, count in messages:
        path = ROOT / "sigint101" / name
        source = path.read_text(encoding="utf-8")
        found = source.count(us)
        if found != count or british in source:
            problems.append(f"{path.relative_to(ROOT)}: expected {count} of {us!r}, found {found}; "
                            f"{british!r} occurs {source.count(british)} time(s)")
    assert not problems, "Expected US-only user messages:\n" + "\n".join(problems)

# Shipped unit-opening frames are required. Planned hand-over openers join them as packs load.
# Lesson 40 opens Field without a frame.
SHIPPED_UNIT_OPENING_FRAMES = frozenset({6, 8, 17, 20, 24, 28, 29})
UNIT_OPENING_FRAMES = SHIPPED_UNIT_OPENING_FRAMES | frozenset({41, 49, 65, 73})

# Pilot takeaways have their own screen. Other lessons use an inline label.
TAKEAWAY_STAGES = (
    (1, "explain"),
    (2, "explain"),
    (3, "explain"),
    (4, "explain"),
    (6, "explain"),
    (7, "explain"),
    (8, "explain"),
    (9, "explain"),
    (10, "explain"),
    (11, "explain"),
    (12, "explain"),
    (13, "explain"),
    (14, "explain"),
    (15, "explain"),
    (16, "explain"),
    (17, "explain"),
    (18, "explain"),
    (19, "explain"),
    (24, "explain"),
    (25, "explain"),
    (26, "explain"),
    (27, "explain"),
    (28, "explain"),
    (29, "explain"),
    (39, "explain"),
)

COMRADE_RE = re.compile(r"comrade", re.IGNORECASE)
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
CYRILLIC_ENTITY_RE = re.compile(
    r"&#(?:102[4-9]|10[3-9]\d|11\d\d|12[0-7]\d|x0*4[0-9a-fA-F]{2});",
    re.IGNORECASE,
)
DAY = 86_400


def _load_all_packs() -> dict:
    """Load every shipped YAML pack via the course's single-pack loader."""
    lessons = {}
    for path in sorted(PACK_DIR.glob("*.yaml")):
        lesson = load_lesson_file(path)
        lessons[lesson.id] = lesson
    return lessons


def _learner_texts(lesson):
    """Yield (field_label, text) for every learner-visible prose field on a Lesson."""
    yield ("title", lesson.title)
    yield ("concept", lesson.concept)
    for stage, body in lesson.stages.items():
        yield (f"stage:{stage}", body)
    if lesson.verdict:
        yield ("verdict", lesson.verdict)
    for choice in lesson.choices:
        yield (f"choice:{choice['key']}", choice["label"])
    if lesson.check:
        yield ("check.prompt", lesson.check["prompt"])
        for choice in lesson.check["choices"]:
            yield (f"check.choice:{choice['key']}.label", choice["label"])
            yield (f"check.choice:{choice['key']}.why", choice["why"])
    if lesson.sort:
        for card in lesson.sort:
            yield (f"sort:{card['key']}.text", card["text"])
            yield (f"sort:{card['key']}.why", card["why"])
    if lesson.band_map:
        yield ("band_map.note", lesson.band_map["note"])


def _normalise_space(text: str) -> str:
    return " ".join(text.split())


def _choice_status_text(html: str) -> str:
    match = re.search(r"<span[^>]*\bdata-choice-status\b[^>]*>(.*?)</span>", html, re.S)
    assert match, "expected a [data-choice-status] status span"
    return _normalise_space(unescape(match.group(1)))


def _exam_result_text(html: str) -> str:
    match = re.search(r'<p class="exam-result">(.*?)</p>', html, re.S)
    assert match, 'expected <p class="exam-result"> on exam review page'
    without_refs = re.sub(r'<span class="exam-refs">.*?</span>', "", match.group(1), flags=re.S)
    return _normalise_space(unescape(without_refs))


def _hardware_lesson(panel: str | None):
    name = panel or "waterfall"
    return parse_lesson(
        {
            "id": 99,
            "slug": f"sealed-{name}",
            "title": "Sealed panel check",
            "concept": "test concept",
            "hardware": ["rtl-sdr"],
            "panels": [panel] if panel else [],
            "stages": {
                "predict": "What will appear on the instrument?",
                "operate": "Operate the instrument.",
                "observe": "Observe the output.",
                "explain": "Explain what happened.",
            },
        }
    )


def test_comrade_appears_only_in_registered_unit_opening_frames():
    registered_openers = {u.lesson_ids[0] for u in UNITS}
    assert UNIT_OPENING_FRAMES <= registered_openers, (
        f"unit-opening frames without a registered unit: "
        f"{sorted(UNIT_OPENING_FRAMES - registered_openers)}"
    )
    lessons = _load_all_packs()
    disallowed = []
    kept = set()

    for lesson_id, lesson in sorted(lessons.items()):
        for field, text in _learner_texts(lesson):
            if not COMRADE_RE.search(text):
                continue
            if lesson_id in UNIT_OPENING_FRAMES and field == "stage:frame":
                kept.add(lesson_id)
            else:
                disallowed.append((lesson_id, field))

    assert not disallowed, f"'comrade' outside the unit-opening frames: {disallowed}"
    loaded_openers = UNIT_OPENING_FRAMES & set(lessons)
    assert SHIPPED_UNIT_OPENING_FRAMES <= loaded_openers, (
        f"shipped unit-opening frames not loaded: "
        f"{sorted(SHIPPED_UNIT_OPENING_FRAMES - loaded_openers)}"
    )
    assert kept == loaded_openers, (
        f"unit-opening frames missing 'comrade': {sorted(loaded_openers - kept)}"
    )


def test_carry_this_out_the_door_is_replaced_with_takeaway():
    lessons = _load_all_packs()
    leftover = []
    for lesson_id, lesson in sorted(lessons.items()):
        for field, text in _learner_texts(lesson):
            if "carry this out the door" in _normalise_space(text).lower():
                leftover.append((lesson_id, field))

    missing_takeaway = []
    for lesson_id, stage in TAKEAWAY_STAGES:
        if lesson_id in (1, 2, 3, 4, 13):
            lesson = lessons[lesson_id]
            assert [(s.heading, s.text) for s in lesson.screens
                    if s.step == stage and s.kind == "takeaway"] == [("Takeaway", lesson.concept)]
            continue
        body = _normalise_space(lessons[lesson_id].stages[stage])
        if "Takeaway:" not in body:
            missing_takeaway.append((lesson_id, stage))

    assert not leftover, f"'Carry this out the door' remains in loaded packs: {leftover}"
    assert not missing_takeaway, f"'Takeaway:' missing from stages: {missing_takeaway}"


def test_baofeng_opening_and_takeaways_are_registered():
    assert 57 not in UNIT_OPENING_FRAMES
    lessons = _load_all_packs()
    unit14_ids = (57, 58, 59, 60, 61, 62)
    missing = [lid for lid in unit14_ids if lid not in lessons]
    assert not missing, f"Unit 14 packs missing from {PACK_DIR}: {missing}"

    for lid in unit14_ids:
        lesson = lessons[lid]
        comrade_fields = [
            field for field, text in _learner_texts(lesson) if COMRADE_RE.search(text)
        ]
        assert comrade_fields == [], f"lesson {lid} uses 'comrade' in {comrade_fields}"
        if lid in (57, 58):
            assert [(s.heading, s.text) for s in lesson.screens if s.kind == "takeaway"] == [
                ("Takeaway", lesson.concept)
            ]
            assert lesson.concept.endswith(".") and len(lesson.concept.split()) <= 25
            continue

        explain = _normalise_space(lesson.stages["explain"])
        assert explain.count("Takeaway:") == 1, (
            f"lesson {lid} explain must carry exactly one 'Takeaway:' line"
        )
        prefix, _, closing = explain.partition("Takeaway:")
        assert prefix.strip().endswith((".", "!", "?")), (
            f"lesson {lid} explain must precede 'Takeaway:' with complete prose"
        )
        closing_words = closing.strip().split()
        assert 1 <= len(closing_words) <= 25 and closing.strip().endswith("."), (
            f"lesson {lid} explain must end with a concise closing 'Takeaway:' line: {closing!r}"
        )


def test_rendered_choice_hints_and_exam_feedback_use_plain_voice_without_comrade(tmp_path):
    lessons = _load_all_packs()
    pool = exam.load_pool()
    problems = []

    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=tmp_path / "course",
        probe=lambda: RadioProbe(present=False, reason="test"),
    )
    with TestClient(app) as client:
        # Lesson 2 carries both predict and check stages and is not a unit-opening frame.
        lesson_resp = client.get("/lesson/2")
        assert lesson_resp.status_code == 200
        for stage in ("predict", "check"):
            section = _sections(lesson_resp.text, stage)[-1]
            hint = _choice_status_text(section)
            if hint != "Choose one answer":
                problems.append(f"lesson {stage} hint={hint!r}")
        if COMRADE_RE.search(lesson_resp.text):
            problems.append("lesson 2 page still contains 'comrade'")

        exam_resp = client.get("/exam")
        assert exam_resp.status_code == 200
        exam_hint = _choice_status_text(exam_resp.text)
        if exam_hint != "Choose one answer":
            problems.append(f"exam hint={exam_hint!r}")
        if COMRADE_RE.search(exam_resp.text):
            problems.append("exam page still contains 'comrade'")

        q = pool.get("T1A01")
        exam_post = client.post(
            "/api/exam/answer?question_id=T1A01",
            data={"choice": q.answer},
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert exam_post.status_code == 303
        exam_review = client.get(exam_post.headers["location"])
        assert exam_review.status_code == 200
        exam_feedback = _exam_result_text(exam_review.text)
        if exam_feedback != "Correct.":
            problems.append(f"exam correct feedback={exam_feedback!r}")
        if COMRADE_RE.search(exam_review.text):
            problems.append("exam review page still contains 'comrade'")

        sim_resp = client.get("/exam/sim")
        assert sim_resp.status_code == 200
        sim_hint = _choice_status_text(sim_resp.text)
        if sim_hint != "Choose one answer":
            problems.append(f"exam_sim hint={sim_hint!r}")
        if COMRADE_RE.search(sim_resp.text):
            problems.append("exam_sim page still contains 'comrade'")

        qid_match = re.search(r"question_id=(T\w+)", sim_resp.text)
        assert qid_match, "expected question_id on /exam/sim"
        sim_q = pool.get(qid_match.group(1))
        sim_post = client.post(
            f"/api/exam/sim/answer?question_id={sim_q.id}",
            data={"choice": sim_q.answer},
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert sim_post.status_code == 303
        sim_review = client.get(sim_post.headers["location"])
        assert sim_review.status_code == 200
        sim_feedback = _exam_result_text(sim_review.text)
        if sim_feedback != "Correct.":
            problems.append(f"exam_sim correct feedback={sim_feedback!r}")
        if COMRADE_RE.search(sim_review.text):
            problems.append("exam_sim review page still contains 'comrade'")

    # Recall page: complete lesson 2 (has a check), enrol it by opening lesson 3, then step 1 day.
    recall_dir = tmp_path / "recall"
    prog = Progress(recall_dir / "progress.db")
    try:
        prog.record_check(2, lessons[2].check["answer"], correct=True)
        prog.mark_completed(2)
    finally:
        prog.close()

    now = [1_700_000_000.0]
    recall_app = create_app(
        pack_dir=PACK_DIR,
        data_dir=recall_dir,
        probe=lambda: RadioProbe(present=False, reason="test"),
        clock=lambda: now[0],
    )
    with TestClient(recall_app) as recall_client:
        assert recall_client.get("/lesson/3").status_code == 200
        now[0] += DAY
        recall_resp = recall_client.get("/lesson/3")
        assert recall_resp.status_code == 200
        assert 'data-stage="recall"' in recall_resp.text
        recall_hint = _choice_status_text(recall_resp.text)
        if recall_hint != "Choose one answer":
            problems.append(f"recall hint={recall_hint!r}")
        if COMRADE_RE.search(recall_resp.text):
            problems.append("recall page still contains 'comrade'")

    assert not problems, "; ".join(problems)


def test_every_sealed_panel_label_reads_predict_first_with_no_cyrillic():
    panels = (*INSTRUMENT_PANELS, None)
    assert len(panels) == 16
    problems = []

    for panel in panels:
        name = panel or "waterfall"
        html = _console(
            lesson=_hardware_lesson(panel),
            current_stage="predict",
            prediction_committed=False,
            flock_tool="tcpdump",
        )
        predict = _section(html, "predict")
        sealed = re.search(r'<div class="(?:decoder|waterfall)__sealed">(.*?)</div>', predict, re.S)
        assert sealed, f"no sealed panel rendered for {name}"
        sealed_html = sealed.group(1)

        small = re.search(r"<small>(.*?)</small>", sealed_html, re.S)
        assert small, f"no <small> label in sealed panel for {name}"
        raw_label = small.group(1)
        decoded_label = _normalise_space(unescape(raw_label))

        if decoded_label != "Predict first":
            problems.append(f"{name}: label={decoded_label!r}")
        if CYRILLIC_RE.search(sealed_html) or CYRILLIC_RE.search(unescape(sealed_html)):
            problems.append(f"{name}: Cyrillic character in sealed panel")
        if CYRILLIC_ENTITY_RE.search(sealed_html):
            problems.append(f"{name}: Cyrillic HTML entity in sealed panel")

    assert not problems, "; ".join(problems)
