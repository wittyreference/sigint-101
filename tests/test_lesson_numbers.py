# ABOUTME: Guards learner-facing lesson references against leaking internal lesson ids.
# ABOUTME: Reads titles and prose from loaded packs and checks the send-refusal copy.

import re
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons
from sigint101.safety import _SEND_REQUIRED

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
NUMBERED_LESSON = re.compile(r"\bLessons?\s+\d+", re.IGNORECASE)

# LEGAL chain B owns these two pointers. Exempt just the existing phrase at each location.
DEFERRED_POINTERS = {
    (11, "explain"): "Lesson 05 covers the bandwidth.",
    (28, "frame"): "(Lesson 05)",
}


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(PACK_DIR)


def _learner_text(lesson):
    yield "title", lesson.title
    yield "concept", lesson.concept
    yield from lesson.stages.items()
    yield "verdict", lesson.verdict
    for chip in lesson.choices:
        yield f"chip {chip['key']} label", chip["label"]
    if lesson.check:
        yield "check prompt", lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            yield f"check {choice['key']} label", choice["label"]
            yield f"check {choice['key']} why", choice["why"]
    for card in lesson.sort or ():
        yield f"sort {card['key']} text", card["text"]
        yield f"sort {card['key']} why", card["why"]


def test_no_learner_text_names_a_lesson_by_number(lessons):
    references = []
    for lesson in lessons.values():
        for location, prose in _learner_text(lesson):
            deferred = DEFERRED_POINTERS.get((lesson.id, location))
            if deferred:
                prose = prose.replace(deferred, "", 1)
            references.extend(
                (lesson.slug, location, match.group()) for match in NUMBERED_LESSON.finditer(prose)
            )
    assert references == []


def _names_title(prose, title):
    return any(f'"{title}{mark}"' in prose for mark in ("", ",", "."))


@pytest.mark.parametrize("lesson_id, target_id, locations", [
    pytest.param(16, 13, ("concept", "frame"), id="16-13"),
    pytest.param(26, 13, ("concept", "frame"), id="26-13"),
    pytest.param(28, 11, ("concept", "frame", "explain"), id="28-11"),
    pytest.param(40, 10, ("predict",), id="40-10"),
])
def test_lessons_are_named_by_title(lessons, lesson_id, target_id, locations):
    lesson = lessons[lesson_id]
    title = lessons[target_id].title
    prose = {"concept": lesson.concept, **lesson.stages}
    assert [location for location in locations if not _names_title(prose[location], title)] == [], (
        f'{lesson.slug} must name "{title}"'
    )


def test_send_refusal_names_the_mesh_lesson_by_title(lessons):
    assert f'"{lessons[28].title}"' in _SEND_REQUIRED
    assert re.search(r"\bLesson\s+\d", _SEND_REQUIRED, re.IGNORECASE) is None
