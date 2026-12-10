# ABOUTME: Verifies the worked pictures that close curriculum ledger gaps in lessons 13 and 61.
# ABOUTME: Keeps the live ADS-B scope distinct and checks the registry's overload show locator.

from sigint101.lessons import KNOWN_VISUALS, load_lesson_file
from tests.test_kit_manifest import ROOT
from tests.test_lesson_m9 import _lesson_page, _picture, _unit46_client
from tests.test_templates import _section
from tests.test_term_registry import _read_registry
from tests.test_worked_examples import Markup, _get, _worked


def test_worked_adsb_scope_is_marked_as_a_worked_picture(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 13, "try")
        worked = _worked(Markup(_section(html, "try")).root, "adsb")
        worked_svg = worked.one(tag="svg", cls="radar__svg")
        live = _get(client, "/operate/adsb").one(attr="data-adsb-panel")
        live_svg = live.one(tag="svg", cls="radar__svg")

    assert "data-worked-picture" in worked_svg.attrs
    assert "data-worked-picture" not in live_svg.attrs


def test_l61_frame_shows_the_overload_picture(tmp_path, monkeypatch):
    lesson = load_lesson_file(ROOT / "lesson_packs/61-baofeng-with-recon.yaml")
    assert lesson.visuals == {"frame": "overload-smear"}
    assert "overload-smear" in KNOWN_VISUALS
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 61, "frame")
    _picture(html, "frame", "overload-smear", "Across the room", "Beside the SDR antenna",
             "146.520 MHz", "one thin trace", "wide smear", "false copies")


def test_overload_show_is_the_l61_picture():
    terms = _read_registry()["terms"]
    assert terms["overload"]["show"] == {
        "kind": "worked_picture",
        "locator": {
            "anchor": "wide smears across a sweep",
            "field": "text",
            "lesson": 61,
            "stage": "frame",
        },
        "parts": [],
    }
    assert terms["front-end"]["show"] is None
