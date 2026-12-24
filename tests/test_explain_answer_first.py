# ABOUTME: Guards the answer-first rule (R6): a lesson's explain opens by naming its keyed
# ABOUTME: predict chip label in the first sentence so the reveal answers the question up front.

import re
from pathlib import Path

import pytest

from sigint101.lessons import load_lesson_file, load_lessons
from tests.test_lesson_m65 import ORBIC_PACKS

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"

# Lessons 2 and 3 are waived because their explains open on a paraphrase of the chip.
ANSWER_FIRST_LESSONS = (1, 4, 6)

_SENTENCE_BREAK = re.compile(r"(?<=[.?!])\s+")


def _first_sentence(text: str) -> str:
    # A screen's heading is no sentence of the explain.
    words = "\n".join(line for line in text.splitlines() if not line.startswith("## "))
    collapsed = " ".join(words.split())
    return _SENTENCE_BREAK.split(collapsed, maxsplit=1)[0]


@pytest.mark.parametrize("lesson_id", ANSWER_FIRST_LESSONS)
def test_explain_first_sentence_names_the_key_chip(lesson_id):
    lesson = load_lessons(PACK_DIR)[lesson_id]
    labels = {choice["key"]: choice["label"] for choice in lesson.choices}
    key_labels = [labels[key] for key in lesson.answer]
    assert key_labels, f"lesson {lesson_id} must key a predict chip"
    first = _first_sentence(lesson.stages["explain"])
    assert any(label.lower() in first.lower() for label in key_labels), (
        f"lesson {lesson_id} explain must name its keyed chip {key_labels!r} "
        f"in the first sentence; got {first!r}"
    )


@pytest.mark.parametrize("lesson_id", ORBIC_PACKS)
def test_orbic_explains_name_the_key_chip_first(lesson_id):
    path = ORBIC_PACKS[lesson_id]
    assert path.is_file(), f"missing pack {path.name}"
    lesson = load_lesson_file(path)
    assert len(lesson.answer) == 1
    key_label = next((c["label"] for c in lesson.choices if c["key"] == lesson.answer[0]), None)
    assert key_label
    assert key_label.casefold() in _first_sentence(lesson.stages["explain"]).casefold()
