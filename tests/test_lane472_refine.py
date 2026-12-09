# ABOUTME: Locks the teaching, transfer questions, and term rows for seven core lessons.
# ABOUTME: Walks the same pre-predict teaching and choice chips through the in-process console.

import json
from pathlib import Path

import pytest

from sigint101.app import PACK_DIR
from sigint101.lessons import load_lesson_file
from sigint101.progress import PREDICTION, PREDICTION_AFTER_REVEAL, RETIRED_ANSWER_KEYS
from tests.test_lesson_m9 import _lesson_page, _text, _unit46_client, _view

TEACHING = {
    (3, "frame"): (
        "The waterfall repaints its colours to whatever noise arrives, so a quiet band and a deaf "
        "receiver draw the same plain floor."
    ),
    (3, "demo"): "No waterfall shows this.",
    (8, "frame"): (
        "While the transmit key is held, the AM line stays lit through every pause between words "
        "and only its brightness flickers; release the key and it goes dark."
    ),
    (8, "try"): (
        "Compare a keyed AM line with the worked picture, rows 1-3 lit, row 4 dark at release;"
    ),
    (15, "frame"): (
        "POCSAG has no encryption: the words are withheld by this console, which drops them at "
        "parse time, by design. Length counts the characters a page carried; a tone-only page "
        "shows 0."
    ),
    (15, "try"): "Read a row — cap code, kind, length, speed; a tone-only page shows 0.",
    (26, "frame"): (
        "Every message opens with its sender's MMSI, a nine-digit ID, and the console files each "
        "message under it."
    ),
    (26, "demo"): "Position and name arrive separately but share a row, filed by MMSI.",
    (39, "frame"): (
        "It reads only each one's envelope, the network's name and place, never the letter inside: "
        "what devices send. A network is open when it has no password; the panel still shows only "
        "its envelope, never its traffic."
    ),
    (25, "frame"): (
        "A decoder reads each picture's VIS header, a short code that opens it and names its "
        "format; without it, the decoder cannot say how to read the lines."
    ),
    (25, "demo"): (
        "The worked strip marks the VIS header that opens a picture and names its format."
    ),
    (25, "try"): "watch the gallery build and name its mode.",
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
        "Two receivers paint the same plain noise floor on an empty FM stretch. On the left one, "
        "your known station still reads at its baseline. On the right one it has sunk into the "
        "noise. Which receiver is deaf?",
        [("left", "The left one"), ("right", "The right one"), ("unknown", "Can't tell")],
        "right",
    ),
    8: (
        "A different airband transmitter's AM line is lit for five rows, dark for two, then lit "
        "for four more. What did the speaker do? Lock it in.",
        [("ptt", "Stopped sending, then resumed"), ("words", "Paused between words"),
         ("faded", "The signal faded and returned")],
        "ptt",
    ),
    15: (
        "Two pages reach the console: one shows length 0, the other length 24. Which one had words "
        "for the console to drop? Lock it in.",
        [("shorter", "The shorter one"), ("longer", "The longer one"), ("both", "Both of them")],
        "longer",
    ),
    25: (
        "You tune in 40 seconds after a picture began. The tones are clear and each line syncs, "
        "but the gallery stays empty. When will it paint a picture? Lock it in.",
        [("next-header", "When the next one begins"), ("line-sync", "As soon as a line syncs"),
         ("gain", "After you raise the gain")],
        "next-header",
    ),
    26: (
        "The tug reported its position a second ago; the ferry reported ten seconds ago. A name "
        "sentence now arrives carrying the ferry's MMSI. Which vessel does the console name? "
        "Lock it in.",
        [("tug", "The tug"), ("mmsi", "The ferry"), ("neither", "Neither one")],
        "mmsi",
    ),
    39: (
        "One row reads: channel 6, 3 access points, 1 open. Which of these can that row tell you? "
        "Lock it in.",
        [("letters", "What guests sent on the open one"), ("crowding", "How crowded the air is"),
         ("joiners", "Who has joined the open one")],
        "crowding",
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
        "The right one: the waterfalls match, but its known station sank into the noise.",
        "The right one: the waterfalls match, but its known station sank below its baseline. REF "
        "against base is the evidence.",
    ),
    8: (
        "Stopped sending, then resumed: the speaker released push-to-talk, then keyed up again.",
        "Stopped sending, then resumed: an AM carrier holds through pauses between words, so, in "
        "this example, dark rows mean a release.",
    ),
    15: (
        "The longer one: length 0 is a tone-only page, which rings the pager and carries no text, "
        "so nothing was dropped.",
        "The longer one: length 0 is a tone-only page with no text; the 24-character page's words "
        "were dropped, so rows show framing only.",
    ),
    25: (
        "When the next one begins. The VIS header opens each picture and names the mode once; join "
        "late and the decoder has no format to read the lines with, so it waits for a fresh start.",
        "When the next one begins: only the VIS header names the format, and a late joiner has "
        "already missed it.",
    ),
    26: (
        "The ferry. Every AIS message opens with the sender's MMSI, so the console files the name "
        "under the ferry's row, not the newest.",
        "The ferry: the name sentence carries the ferry's MMSI, so the console files it under "
        "that row, whatever arrived last.",
    ),
    39: (
        "How crowded the air is: a row counts access points on one band and channel, and never "
        "shows what people send.",
        "How crowded the air is: a row counts access points per band and channel; it never shows "
        "what people send.",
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
    "deaf": {
        "show": _show("panel:provenance", _locator("No waterfall shows this", 3, "demo"),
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
    "wifi-metadata": {
        "define": _locator("It reads only each one's envelope", 39, "frame"),
        "introduce": _locator("Wi-Fi access points", 39, "frame"),
        "show": _show("panel:survey", _locator("up to two names", 39, "demo"), "recon-wifi"),
    },
    "wifi-open": {
        "define": _locator("when it has no password", 39, "frame"),
        "introduce": _locator("A network is open", 39, "frame"),
        "show": _show("panel:survey", _locator("Are any access points open", 39, "try"),
                      "recon-wifi"),
    },
    "vis-header": {
        "aliases": ["VIS header"],
        "define": _locator("a short code that opens it and names its format", 25, "frame"),
        "introduce": _locator("VIS header", 25, "frame"),
        "show": _show("panel:sstv", _locator("name its mode", 25, "try"), "recon-sdr", "ant500"),
    },
}


@pytest.mark.parametrize("row_id", [*REGISTRY_TERMS, "items-uses"])
def test_registry_rows(row_id):
    path = Path(__file__).resolve().parents[1] / "docs" / "curriculum" / "term_registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    if row_id == "items-uses":
        for item, terms in {"8.predict": ["am", "ptt"], "15.predict": ["pager-framing"],
                            "25.predict": ["sstv", "decoder", "vis-header"]}.items():
            assert registry["items"][item]["uses"] == terms, item
        return
    terms = registry["terms"]
    assert row_id in terms, f"missing registry term {row_id}"
    for field, expected in REGISTRY_TERMS[row_id].items():
        assert terms[row_id].get(field) == expected, f"{row_id}.{field}"
    if row_id == "vis-header":
        assert list(terms).index(row_id) < list(terms).index("waterfall")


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
        assert REVEALS[lesson_id][0] in _text(explain)
        for current in order[order.index("explain") + 1:]:
            html = _lesson_page(client, lesson_id, current)
        final = _view(html, order[-1])
        assert any("data-complete" in el.attrs for el in final.descendants())
        complete = client.post(f"/api/complete?lesson_id={lesson_id}")
        assert complete.status_code == 200
        assert complete.json() == {"completed": True, "lesson": lesson_id}
