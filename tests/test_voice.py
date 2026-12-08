# ABOUTME: Guards the course voice across shipped lesson packs and rendered templates:
# ABOUTME: unit-opening "comrade" scope, "Takeaway:", hints, exam feedback, and sealed labels.

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101 import exam
from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import INSTRUMENT_PANELS, load_lesson_file, parse_lesson
from sigint101.progress import Progress
from sigint101.units import UNITS
from tests.test_templates import _console, _section

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"

# Shipped unit-opening frames are required. Planned hand-over openers join them as packs load.
# Lesson 40 opens Field without a frame.
SHIPPED_UNIT_OPENING_FRAMES = frozenset({1, 6, 8, 13, 17, 20, 24, 28, 29})
UNIT_OPENING_FRAMES = SHIPPED_UNIT_OPENING_FRAMES | frozenset({41, 49, 57, 65, 73})

# Every (lesson_id, stage) pair that carried "Carry this out the door:" at main 3bc94ce,
# except lesson 1: its explain was rewritten by C2 as an answer-first text with no takeaway line
# and is pinned exactly by
# tests/test_lesson_m1.py::test_m1_explain_and_verdict_answer_first_on_the_three_axes.
TAKEAWAY_STAGES = (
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


def test_comrade_appears_only_in_the_ten_unit_opening_frames():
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
        body = _normalise_space(lessons[lesson_id].stages[stage])
        if "Takeaway:" not in body:
            missing_takeaway.append((lesson_id, stage))

    assert not leftover, f"'Carry this out the door' remains in loaded packs: {leftover}"
    assert not missing_takeaway, f"'Takeaway:' missing from stages: {missing_takeaway}"


def test_baofeng_opening_and_takeaways_are_registered():
    assert 57 in UNIT_OPENING_FRAMES
    lessons = _load_all_packs()
    unit14_ids = (57, 58, 59, 60, 61, 62)
    missing = [lid for lid in unit14_ids if lid not in lessons]
    assert not missing, f"Unit 14 packs missing from {PACK_DIR}: {missing}"

    for lid in unit14_ids:
        lesson = lessons[lid]
        comrade_fields = [
            field for field, text in _learner_texts(lesson) if COMRADE_RE.search(text)
        ]
        if lid == 57:
            assert comrade_fields == ["stage:frame"], (
                f"lesson 57 must use 'comrade' only in frame, got {comrade_fields}"
            )
        else:
            assert comrade_fields == [], (
                f"lesson {lid} must not use 'comrade', got {comrade_fields}"
            )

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
            section = _section(lesson_resp.text, stage)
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
