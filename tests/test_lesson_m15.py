# ABOUTME: Tests the M15 POCSAG pack and route as a six-stage framing-only lesson —
# ABOUTME: id 15, every stage non-empty, string choices, the POCSAG instrument, the pager band.

import json
import re
import subprocess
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
    assert key == "longer" and label == "The longer one"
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
        assert label == "The longer one"
        assert escape(
            "The longer one: “text withheld · 24 chars” counts the characters the console drops.",
            quote=False,
        ) in reveal.text
        assert "The Envelope Only" in reveal.text
        assert not _STATUTES.search(reveal.text)


def test_m15_predict_scores_the_page_with_a_visible_character_count():
    lesson = load_lesson_file(PACK)
    for text in (*lesson.stages.values(), lesson.verdict):
        assert not re.search(r"\blength\s+0\b|\btone-only page shows 0\b", text, re.I)
    predict = lesson.stages["predict"]
    assert "One shows “(tone only),” the other “text withheld · 24 chars.”" in predict
    assert "Which one had words for the console to drop?" in predict
    assert lesson.answer == ("longer",)


def test_m15_teaches_the_panel_summary_labels():
    panel = PACK.parents[1] / "sigint101" / "static" / "pocsag.js"
    result = subprocess.run(
        ["env", "--default-signal=HUP", "node", "-e", """
            const { summary } = require(process.argv[1]);
            const summaries = [8, 24].map(length =>
              summary({ kind: "alpha", length, text_withheld: true })
            );
            summaries.push(summary({ kind: "tone", length: 0, text_withheld: false }));
            console.log(JSON.stringify(summaries));
        """, str(panel)],
        check=True, capture_output=True, encoding="utf-8",
    )
    example, predicted, tone = json.loads(result.stdout)
    assert all((example, predicted, tone))
    lesson = load_lesson_file(PACK)
    for stage in ("frame", "try", "predict", "explain", "verdict"):
        text = lesson.verdict if stage == "verdict" else lesson.stages[stage]
        count = example if stage in ("frame", "try") else predicted
        assert re.search(f"“{re.escape(count)}[,.]?”(?![,.])", text), (
            f"{stage} must quote the panel's text summary")
        assert re.search(f"“{re.escape(tone)}[,.]?”(?![,.])", text), (
            f"{stage} must quote the panel's tone summary")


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
