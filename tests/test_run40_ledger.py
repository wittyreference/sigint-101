# ABOUTME: Verifies the worked pictures that close curriculum ledger gaps in lessons 13 and 61.
# ABOUTME: Keeps the live ADS-B scope distinct and checks the registry's overload show locator.

from sigint101.lessons import KNOWN_VISUALS, load_lesson_file
from tests.test_kit_manifest import ROOT
from tests.test_lesson_m9 import _lesson_page, _picture, _unit46_client
from tests.test_templates import _sections
from tests.test_term_registry import _read_registry
from tests.test_worked_examples import Markup, _get, _worked

_L61_PREDICT_MARKERS = ("146.520", "beside the", "across the room", "key-up", "handheld",
                        "nearer", "farther")


def _case_markers(*texts):
    return {marker for marker in _L61_PREDICT_MARKERS
            if any(marker in text.casefold() for text in texts)}


def test_worked_adsb_scope_is_marked_as_a_worked_picture(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 13, "try")
        worked = _worked(Markup(_sections(html, "try")[-1]).root, "adsb")
        worked_svg = worked.one(tag="svg", cls="radar__svg")
        live = _get(client, "/operate/adsb").one(attr="data-adsb-panel")
        live_svg = live.one(tag="svg", cls="radar__svg")

    assert "data-worked-picture" in worked_svg.attrs
    assert "data-worked-picture" not in live_svg.attrs


def test_l61_frame_shows_the_overload_picture(tmp_path, monkeypatch):
    lesson = load_lesson_file(ROOT / "lesson_packs/61-baofeng-with-recon.yaml")
    assert lesson.visuals == {"explain": "overload-smear"}
    assert "overload-smear" in KNOWN_VISUALS
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 61, "explain")
    _picture(html, "explain", "overload-smear", "Gain in the middle", "Gain turned up to maximum",
             "strong FM station", "one thin trace", "wide smear", "false copies")


def test_l61_frame_picture_is_not_the_predict_case(tmp_path, monkeypatch):
    lesson = load_lesson_file(ROOT / "lesson_packs/61-baofeng-with-recon.yaml")
    predict = (lesson.stages["predict"], *(choice["label"] for choice in lesson.choices))
    assert _case_markers(*predict) == set(_L61_PREDICT_MARKERS)

    with _unit46_client(tmp_path, monkeypatch) as client:
        page = _get(client, "/lesson/61")
    explain = page.one(tag="section", attr="data-stage", value="explain")
    figure = explain.one(tag="figure", attr="data-visual", value="overload-smear")
    svg = figure.one(tag="svg")
    text = (
        *(label.words() for label in svg.nodes(tag="text") if "hidden" not in label.attrs),
        svg.one(tag="title").words(),
        svg.attrs["aria-label"],
    )
    assert _case_markers(*text) == set()
    assert any("gain" in words.casefold().split() for words in text)


def test_case_markers_detect_the_round_one_picture():
    markers = _case_markers(
        "Across the room: one thin trace at 146.520 MHz",
        "Beside the SDR antenna: a wide smear and false copies",
        "Worked example: the same 146.520 MHz key-up across the room as one thin trace "
        "and beside the SDR antenna as a wide smear with false copies",
    )
    assert {"146.520", "beside the", "across the room", "key-up"} <= markers


def test_pilot_shows_overload_and_the_front_end_in_lesson_two():
    terms = _read_registry()["terms"]
    lesson = load_lesson_file(ROOT / "lesson_packs/02-gain-and-snr.yaml")
    assert terms["overload"]["show"] == {
        "kind": "example",
        "locator": {
            "anchor": lesson.screens[14].text,
            "field": "text",
            "lesson": 2,
            "stage": "explain",
        },
        "parts": [],
    }
    assert "false copies" in lesson.screens[14].text
    assert terms["front-end"]["show"] == {
        "kind": "panel:gain",
        "locator": {
            # The registry writes an ordinary space between a number and its unit.
            "anchor": lesson.screens[7].text.replace("\xa0", " "),
            "field": "text",
            "lesson": 2,
            "stage": "try",
        },
        "parts": ["recon-sdr", "ant500"],
    }
