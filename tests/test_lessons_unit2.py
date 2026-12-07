# ABOUTME: Retains coverage for teaching stages and prediction chips in a no-radio theory pack.
# ABOUTME: Uses the receiver front-end lesson without depending on the retired Unit 2 pack.

from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lessons
from sigint101.units import unit_for_lesson

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"


def test_technical_intro_needs_no_radio_and_keeps_keyboard_free_prediction():
    lesson = load_lessons(PACK_DIR)[20]
    assert unit_for_lesson(lesson.id).id == 6
    assert lesson.type == "intro"
    assert all(lesson.stages[stage].strip() for stage in REQUIRED_STAGES["intro"])
    assert lesson.hardware == [] and lesson.panels == []
    assert lesson.needs_hardware is False and lesson.requires_tx is False
    assert lesson.choices and all(chip["key"] and chip["label"] for chip in lesson.choices)
    assert lesson.is_correct("quiet-first")
