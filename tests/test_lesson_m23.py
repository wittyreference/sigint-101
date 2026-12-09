# ABOUTME: Distinguishes I/Q aliasing from a real-stream mirror and a mixer image.
# ABOUTME: Pins the worked and predicted fold-back cases and renders the signed window.

import re
from pathlib import Path

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m9 import _lesson_page, _picture, _unit46_client

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "23-every-pixel.yaml"


def test_m23_defines_foldback_without_using_the_answer_chips():
    lesson = load_lesson_file(PACK)
    demo = lesson.stages["demo"]
    assert "2.4 MSPS giving a 2.4 MHz slice" in demo
    assert "fold-back, or aliasing: a mirror in a single real stream, a wrap in I/Q." in demo
    assert "It is not a mixer image." in demo
    assert not re.search(r"\b(?:ghost|wrong|spot)\b", demo, re.I)
    assert getattr(lesson, "visuals", {}) == {"demo": "nyquist-foldback"}


def test_m23_uses_a_different_signed_offset_and_rate_in_predict():
    lesson = load_lesson_file(PACK)
    attempt, predict, explain = (lesson.stages[s] for s in ("try", "predict", "explain"))
    assert "at 2.4 MSPS, a tone 1.3 MHz above centre can land 1.1 MHz below centre" in attempt
    assert "sample at 2.0 MSPS" in predict and "1.1 MHz above centre" in predict
    assert "2.4 MSPS" not in predict and "1.3 MHz above" not in predict
    assert "2.0 MSPS, 1.1 MHz above centre aliases to 0.9 MHz below centre" in explain


def test_m23_renders_a_signed_window_and_a_separate_real_mirror(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 23, "demo")
    _picture(html, "demo", "nyquist-foldback", "2.4 MSPS", "1.2 MHz", "1.3 MHz",
             "1.1 MHz", "real", "mirror")
