# ABOUTME: Guards the no-radio mixer example and its separate Predict case.
# ABOUTME: Exercises the worked mixer diagram through the lesson route.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_m9 import _lesson_page, _picture, _unit46_client

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "21-mixing-downconversion.yaml"


def test_m21_mixer_example_prepares_a_distinct_prediction_case():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro" and lesson.stage_order == REQUIRED_STAGES["intro"]
    assert not lesson.needs_hardware and not lesson.requires_tx and not lesson.panels
    number = r"\b\d+\.\d+\b"
    attempt, predict = (set(re.findall(number, lesson.stages[s])) for s in ("try", "predict"))
    assert predict == {"100.0", "100.1", "0.1"}
    assert attempt == {"90.0", "90.2", "0.2"}
    assert not attempt & predict
    assert getattr(lesson, "visuals", {}) == {"demo": "mixer-difference"}


def test_m21_renders_mixer_inputs_and_unsigned_difference(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 21, "demo")
    _picture(html, "demo", "mixer-difference", "LO", "90.0 MHz", "0.2 MHz", "above", "below")
