# ABOUTME: Locks the teaching, transfer questions, and term rows for five core lessons.
# ABOUTME: Walks the same pre-predict teaching and choice chips through the in-process console.

import json
from pathlib import Path

import pytest

from sigint101.app import PACK_DIR
from sigint101.lessons import load_lesson_file
from sigint101.progress import PREDICTION, PREDICTION_AFTER_REVEAL, RETIRED_ANSWER_KEYS
from tests.test_lesson_m9 import _lesson_page, _text, _unit46_client, _view

TEACHING = {
    (3, "frame"): "REF shows the power in the bin nearest that station’s frequency.",
    (3, "demo"): "The waterfall fits its colors to the range of power it measures.",
    (8, "frame"): (
        "While the transmit key is held, the AM line stays lit through every pause between words "
        "and only its brightness flickers; release the key and it goes dark."
    ),
    (8, "try"): (
        "Compare a keyed AM line with the worked picture, rows 1-3 lit, row 4 dark at release;"
    ),
    (15, "frame"): (
        "POCSAG has no encryption: the words are withheld by this console, which drops them at "
        "parse time, by design. A text row shows its character count,"
    ),
    (15, "try"): (
        "Read cap code, kind and speed. Look for “text withheld · 8 chars” or"
    ),
    (26, "frame"): (
        "The position and name reports this console decodes carry their sender's MMSI, a "
        "nine-digit ID. The console files them by that ID, joining both sentences of a name report "
        "first."
    ),
    (26, "demo"): "Position and name arrive separately but share a row, filed by MMSI.",
    (73, "demo"): (
        "the USB-C charging port, which charges the handheld's internal pack. With no cable it "
        "works from that pack."
    ),
    (73, "try"): (
        "Press the left power button once, with no cable attached. The search screen is the "
        "handheld running from its internal pack."
    ),
}

PREDICTIONS = {
    3: (
        "## Question\nTwo setups use the same receiver settings and the same station. "
        "Their pictures show much the same colors. Left: REF −50\xa0dB, base −50\xa0dB. "
        "Right: REF −70\xa0dB, base −50\xa0dB. Which one gets less power from the station?",
        [("lower-left", "The left one"), ("lower-right", "The right one"),
         ("undecided", "Can't tell")],
        "lower-right",
    ),
    8: (
        "A different airband transmitter's AM line is lit for five rows, dark for two, then lit "
        "for four. Reception stays steady whenever it sends. What did the speaker do? Lock it in.",
        [("ptt", "Stopped sending, then resumed"), ("words", "Paused between words"),
         ("faded", "The signal faded and returned")],
        "ptt",
    ),
    15: (
        "Two pages reach the console. One shows “(tone only),” the other “text withheld · 24 "
        "chars.” The tone-only page is the shorter one; the other is the longer one. "
        "Which one had words for the console to drop? Lock it in.",
        [("shorter", "The shorter one"), ("longer", "The longer one"), ("both", "Both of them")],
        "longer",
    ),
    26: (
        "The tug reported its position a second ago, the ferry ten seconds ago. A complete name "
        "report arrives with the ferry's MMSI. Which vessel does the console name? Lock it in.",
        [("tug", "The tug"), ("mmsi", "The ferry"), ("neither", "Neither one")],
        "mmsi",
    ),
    73: (
        "You charged the handheld, unplugged it and carried it to a field with no outlet. Its "
        "search screen is on. How long can it keep searching?",
        [("recon-on", "As long as the Recon stays on"),
         ("built-in-battery", "Until its charge runs out"),
         ("cable", "Only while a cable is attached")],
        "built-in-battery",
    ),
}

REVEALS = {
    3: (
        "## Read the difference\nOn the left the difference is zero.",
        "The right one gets less power from the station. Its reading fell 20\xa0dB below base.",
    ),
    8: (
        "Stopped sending, then resumed: in this example, the speaker released push-to-talk, then "
        "keyed up again.",
        "Stopped sending, then resumed: in this example, reception stayed steady, so the dark "
        "rows mark a release, not a fade or a pause.",
    ),
    15: (
        "The longer one: “text withheld · 24 chars” counts the characters the console drops.",
        "The longer one: “text withheld · 24 chars” counts the characters the console drops. "
        "“(tone only)” marks a page with no text.",
    ),
    26: (
        "The ferry. The console uses the complete name report's MMSI to update the ferry's row, "
        "even though the tug checked in more recently.",
        "The ferry: the complete name report carries the ferry's MMSI, so the console updates "
        "that row, whatever arrived last.",
    ),
    73: (
        "Until its charge runs out: the handheld runs from its own battery, whether or not the "
        "Recon is on.",
        "Until its charge runs out: with no cable attached, the handheld runs on its own battery, "
        "even after the Recon is off.",
    ),
}

STAGE_CASES = [pytest.param(*pair, id=f"{pair[0]}-{pair[1]}") for pair in TEACHING]


def _load(lesson_id):
    pack, = PACK_DIR.glob(f"{lesson_id:02d}-*.yaml")
    return load_lesson_file(pack)


@pytest.mark.parametrize("lesson_id,stage", STAGE_CASES)
def test_added_teaching_precedes_predict(lesson_id, stage):
    lesson = _load(lesson_id)
    assert TEACHING[lesson_id, stage] in lesson.stages[stage]
    assert lesson.stage_order.index(stage) < lesson.stage_order.index("predict")


@pytest.mark.parametrize("lesson_id", PREDICTIONS)
def test_new_predict_case(lesson_id):
    lesson = _load(lesson_id)
    stem, choices, answer = PREDICTIONS[lesson_id]
    assert lesson.stages["predict"] == stem
    assert [(chip["key"], chip["label"]) for chip in lesson.choices] == choices
    assert lesson.answer == (answer,)
    if lesson_id == 8:
        assert not any((lesson_id, kind, key) in RETIRED_ANSWER_KEYS
                       for kind in (PREDICTION, PREDICTION_AFTER_REVEAL) for key, _ in choices)


@pytest.mark.parametrize("lesson_id", REVEALS)
def test_explain_and_verdict_follow_the_new_case(lesson_id):
    lesson = _load(lesson_id)
    opening, verdict = REVEALS[lesson_id]
    assert lesson.stages["explain"].startswith(opening)
    assert lesson.verdict == verdict


def _locator(anchor, lesson, stage):
    return {"anchor": anchor, "field": "text", "lesson": lesson, "stage": stage}


def _show(kind, locator, *parts):
    return {"kind": kind, "locator": locator, "parts": list(parts)}


REGISTRY_TERMS = {
    "reference-level": {
        "show": _show("panel:provenance", _locator(
            "Tap Capture baseline. No REF? Use −43 dB from the example.", 3, "try"),
                      "recon-sdr", "ant500"),
    },
    "detector-battery": {
        "define": _locator("charges the handheld's internal pack", 73, "demo"),
        "introduce": _locator("internal pack", 73, "demo"),
        "show": _show("panel:detector-display",
                      _locator("running from its internal pack", 73, "try"), "flock-handheld"),
    },
    "mmsi": {
        "define": _locator("a nine-digit ID", 26, "frame"),
        "introduce": _locator("sender's MMSI", 26, "frame"),
        "show": _show("panel:ais", _locator("the nine-digit MMSI", 26, "try"),
                      "recon-sdr", "ant500"),
    },
}


@pytest.mark.parametrize("row_id", [*REGISTRY_TERMS, "items-uses"])
def test_registry_rows(row_id):
    path = Path(__file__).resolve().parents[1] / "docs" / "curriculum" / "term_registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    if row_id == "items-uses":
        for item, terms in {
            "8.predict": ["am", "transmit-key"], "15.predict": ["pager-framing"]
        }.items():
            assert registry["items"][item]["uses"] == terms, item
        return
    terms = registry["terms"]
    assert row_id in terms, f"missing registry term {row_id}"
    for field, expected in REGISTRY_TERMS[row_id].items():
        assert terms[row_id].get(field) == expected, f"{row_id}.{field}"


@pytest.mark.parametrize("lesson_id,stage", STAGE_CASES)
def test_routes_render_added_teaching(tmp_path, monkeypatch, lesson_id, stage):
    route = f"/lesson/{lesson_id}"
    _, choices, answer = PREDICTIONS[lesson_id]
    with _unit46_client(tmp_path, monkeypatch) as client:
        page = client.get(route)
        assert page.status_code == 200
        order = client.app.state.lessons[lesson_id].stage_order
        reached_teaching = False
        for index, current in enumerate(order):
            html = page.text if index == 0 else _lesson_page(client, lesson_id, current)
            view = _view(html, current)
            assert any(el.attrs.get("data-stage") == current and "hidden" not in el.attrs
                       for el in view.descendants())
            if current == stage:
                assert TEACHING[lesson_id, stage] in _text(view)
                reached_teaching = True
            if current == "predict":
                assert reached_teaching, f"{stage} was not shown before predict"
                labels = [el.text.strip() for el in view.descendants()
                          if "predict-chip__label" in el.classes]
                assert labels == [label for _, label in choices]
                break
        else:
            pytest.fail(f"no predict stage for lesson {lesson_id}")

        call = client.post(f"/api/predict?lesson_id={lesson_id}", data={"prediction": answer},
                           follow_redirects=False)
        assert call.status_code == 303 and call.headers["location"] == route
        assert client.app.state.progress.get_correct(lesson_id) is True
        for current in order[order.index("predict") + 1:order.index("explain") + 1]:
            html = _lesson_page(client, lesson_id, current)
        explain = _view(html, "explain")
        assert REVEALS[lesson_id][0].split("\n")[-1] in _text(explain)
        for current in order[order.index("explain") + 1:]:
            html = _lesson_page(client, lesson_id, current)
        final = _view(html, order[-1])
        assert any("data-complete" in el.attrs for el in final.descendants())
        complete = client.post(f"/api/complete?lesson_id={lesson_id}")
        assert complete.status_code == 200
        assert complete.json() == {"completed": True, "lesson": lesson_id}
