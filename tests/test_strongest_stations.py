# ABOUTME: Checks the lesson waterfall's station dial and hidden sheet in rendered HTML.
# ABOUTME: Pins the station row touch size without exercising browser click wiring.

import pytest

from tests.test_instrument_panels_fit import _LayoutHTML, _one
from tests.test_templates import _console, _css_decl, _intro_lesson, _px


def _instrument(stage):
    html = _console(lesson=_intro_lesson(), current_stage=stage,
                    prediction_committed=stage == "observe")
    panel = next((node for node in _LayoutHTML(html).root.descendants()
                  if node.tag == "section" and node.attrs.get("data-stage") == stage), None)
    assert panel is not None, f"no {stage} lesson stage"
    return _one(panel.descendants(), "instrument")


def _text(node):
    return " ".join(" ".join([node.text, *(child.text for child in node.descendants())]).split())


@pytest.mark.parametrize("stage", ["try", "observe"])
def test_waterfall_dial_offers_stations_but_stays_fixed_in_demo(stage):
    demo = _instrument("demo")
    assert "tune--fixed" in _one(demo.descendants(), "tune").classes
    demo_dial = _one(demo.descendants(), "tune__dial")
    assert demo_dial.tag != "button"
    assert _text(_one(demo_dial.descendants(), "tune__caption")) == "Watch the waterfall"

    dial = _one(_instrument(stage).descendants(), "tune__dial")
    assert dial.tag == "button", f"the {stage} waterfall dial must be a button"
    assert _text(_one(dial.descendants(), "tune__caption")) == "Tap: stations"


@pytest.mark.parametrize("stage", ["try", "observe"])
def test_waterfall_carries_a_hidden_station_sheet(stage):
    instrument = _instrument(stage)
    empty_line = "No strong station in view"
    sheets = [node for node in instrument.descendants()
              if "hidden" in node.attrs and empty_line in _text(node)]
    assert sheets, f"no hidden station sheet with an empty message on {stage}"
    assert any(key.tag == "button" and _text(key) == "Cancel"
               for sheet in sheets for key in sheet.descendants()), "no Cancel key in the sheet"


def test_station_rows_use_the_76_pixel_touch_size():
    # The entries are populated by the client, so check the stylesheet's row hook here.
    sizes = [_css_decl(".stations__row", prop) for prop in ("height", "min-height")]
    assert "var(--touch)" in sizes, "station rows need a full touch-height rule in app.css"
    assert _px(_css_decl(".app", "--touch")) >= 76
