# ABOUTME: Tests the M15 POCSAG pack and route as a six-stage framing-only lesson —
# ABOUTME: id 15, every stage non-empty, string choices, the POCSAG instrument, the pager band.

import re
from html import escape
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.pocsag import DEFAULT_POCSAG_HZ

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "15-pocsag.yaml"
_STATUTES = re.compile(r"\b(?:18|47)\s+U\.?\s*S\.?\s*C\.?|\b(?:2510|2511)\s*\(", re.I)
_TECHNICAL_ANSWER = re.compile(
    r"\b(?:drops?|discards?|withholds?|hides?|omits?|strips?|filters?|"
    r"(?:framing|envelope)\s+only|(?:only|just)\s+(?:the\s+)?(?:framing|envelope)|"
    r"(?:does(?:n['’]t|\s+not)|never)\s+(?:show|keep|display))\b",
    re.I,
)
_DISPLAY_ANSWER = re.compile(r"\b(?:console|display|panel|software|parser|app)\b", re.I)


def test_m15_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 15
    assert lesson.slug == "pocsag"


def test_m15_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m15_needs_a_radio_and_does_not_transmit():
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m15_uses_the_pocsag_instrument_not_the_waterfall():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_pocsag is True
    assert lesson.panels == ["pocsag"]


def test_m15_tunes_to_the_pager_band():
    lesson = load_lesson_file(PACK)
    assert lesson.tune is not None, "M15 must name the pager band"
    assert 928_000_000 <= lesson.tune["center_hz"] <= 932_000_000


def test_m15_explains_payload_withholding_without_statutes():
    lesson = load_lesson_file(PACK)
    explain = lesson.stages["explain"]
    assert not _STATUTES.search(" ".join((lesson.concept, *lesson.stages.values(),
                                         lesson.verdict))), explain
    assert _TECHNICAL_ANSWER.search(explain), explain
    assert re.search(r"\b(?:characters?|length)\b", explain, re.I), explain


def test_m15_titles_the_lesson_the_envelope_only():
    assert load_lesson_file(PACK).title == "The Envelope Only"


def test_m15_scores_the_framing_display_not_a_legal_answer():
    lesson = load_lesson_file(PACK)
    labels = {choice["key"]: choice["label"] for choice in lesson.choices}
    assert "law" not in labels, "the retired law chip must not be offered or scored"
    [key] = lesson.answer
    label = labels[key]
    assert _TECHNICAL_ANSWER.search(label) or _DISPLAY_ANSWER.search(label), label
    assert _TECHNICAL_ANSWER.search(lesson.verdict), lesson.verdict


def test_m15_route_predicts_and_reveals_why_the_row_has_no_words(tmp_path):
    app = create_app(
        pack_dir=PACK.parent, data_dir=tmp_path, list_devices=lambda: (),
        probe=lambda: RadioProbe(False, "test", "no radio"),
    )
    with TestClient(app) as client:
        first = client.get("/lesson/15")
        assert first.status_code == 200
        assert 'data-stage="predict" hidden' in first.text
        assert 'data-stage="explain" hidden' in first.text
        assert "data-pocsag-list" in first.text
        assert "framing only, text withheld" in first.text
        assert 'class="waterfall"' not in first.text
        lesson = app.state.lessons[15]
        [key] = lesson.answer
        call = client.post("/api/predict?lesson_id=15", data={"prediction": key},
                           follow_redirects=False)
        assert call.status_code == 303
        step = client.post("/api/stage?lesson_id=15", data={"stage": "explain"})
        assert step.status_code == 200 and step.json()["recorded"] is True
        reveal = client.get("/lesson/15")
        assert reveal.status_code == 200
        assert 'data-stage="explain" hidden' not in reveal.text
        label = next(choice["label"] for choice in lesson.choices if choice["key"] == key)
        assert f'value="{escape(key)}"' in first.text
        assert re.search(r'class="verdict__line">[^\n]+<b>' + re.escape(escape(label))
                         + r"</b>\s*</div>", reveal.text)
        assert app.state.progress.get_prediction(15) == key
        assert app.state.progress.get_correct(15) is True
        assert _TECHNICAL_ANSWER.search(label) or _DISPLAY_ANSWER.search(label), (
            f"the reveal still answers {label!r}"
        )
        assert "The Envelope Only" in reveal.text
        assert not _STATUTES.search(reveal.text)


def test_m15_dial_reads_the_channel_the_decoder_listens_on():
    # The dial shows the pack's band; the decoder runs DEFAULT_POCSAG_HZ. They must agree.
    assert load_lesson_file(PACK).tune["center_hz"] == DEFAULT_POCSAG_HZ


def test_m15_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M15 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"
