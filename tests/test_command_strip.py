# ABOUTME: Tests the console markup for the command strip (R12) on every process-backed panel.
# ABOUTME: The strip starts empty and hidden; only the live route's `command` ever fills it.

import re

import pytest

from sigint101.lessons import parse_lesson
from tests.test_templates import APP_CSS, _console, _css_decl, _css_rule, _font_px, _section

# Panel name -> the data attribute its panel carries. Each runs a real process the strip names.
PANELS = {
    "decode": "data-decode-panel", "rds": "data-rds-panel", "adsb": "data-adsb-panel",
    "aprs": "data-aprs-panel", "pocsag": "data-pocsag-panel", "acars": "data-acars-panel",
    "ais": "data-ais-panel", "dmr": "data-dmr-panel",
    "sstv": "data-sstv-panel", "flock": "data-flock-panel",
}


def _lesson(panel):
    return parse_lesson({
        "id": 40, "slug": panel, "title": "t", "type": "intro", "concept": "c",
        "panels": [panel], "hardware": ["rtl-sdr"],
        "stages": {"frame": "f", "demo": "DEMO", "try": "t", "predict": "p", "observe": "o",
                   "explain": "e"},
    })


def _panel_markup(html, attr):
    """The markup of the one decoder panel carrying `attr`, up to the tune strip after it."""
    start = html.index(attr)
    return html[start:html.index('class="tune', start)]


@pytest.mark.parametrize("panel", sorted(PANELS))
def test_every_process_panel_carries_an_empty_hidden_command_strip(panel):
    html = _console(lesson=_lesson(panel), current_stage="demo", tuned_hz=144_390_000)
    markup = _panel_markup(html, PANELS[panel])
    strip = re.search(r"<button[^>]*data-command[^>]*>.*?</button>", markup, re.S)
    assert strip, f"no command strip in the {panel} panel"
    tag = strip.group(0)
    assert " hidden" in tag.split(">", 1)[0]          # nothing runs until the route says so
    # Never a hardcoded command: the text element is empty until the live route fills it.
    assert re.search(r"<code[^>]*data-command-text[^>]*></code>", tag)


def test_the_strip_helper_loads_before_the_panels_that_use_it():
    html = _console(lesson=_lesson("aprs"), current_stage="demo", tuned_hz=144_390_000)
    helper = html.index('src="/static/decoder-panel.js"')
    for panel in PANELS:
        assert helper < html.index(f'src="/static/{panel}.js"')


def _waterfall_markup(stage):
    """Only the contents of the waterfall box, not a sibling row after its closing tag."""
    wrap = re.search(r'<div\b[^>]*class="waterfall-wrap"[^>]*>', stage)
    assert wrap, "no waterfall box in the instrument stage"
    markup = stage[wrap.end():]
    depth = 1
    for tag in re.finditer(r"</?div\b[^>]*>", markup):
        depth += -1 if tag[0].startswith("</") else 1
        if depth == 0:
            return markup[:tag.start()]
    raise AssertionError("the waterfall box has no closing tag")


def test_the_waterfall_instrument_leaves_a_command_hook():
    # The button lets decoder-panel.js toggle only the strip, leaving canvas taps for tuning.
    # Nothing shows until /api/spectrum supplies the command.
    html = _console(lesson=parse_lesson({
        "id": 41, "slug": "wf", "title": "t", "type": "intro", "concept": "c",
        "panels": [], "hardware": ["rtl-sdr"],
        "stages": {"frame": "f", "demo": "DEMO", "try": "t", "predict": "p", "observe": "o",
                   "explain": "e"},
    }), current_stage="demo")
    markup = _waterfall_markup(_section(html, "demo"))
    strip = re.search(r"<button\b[^>]*\bcmdstrip--sweep\b[^>]*>.*?</button>", markup, re.S)
    assert strip, "no sweep command button inside the waterfall box"
    tag = strip[0].split(">", 1)[0]
    assert re.search(r"\sdata-command(?=[\s=]|$)", tag)
    assert re.search(r"\shidden(?=[\s=]|$)", tag)
    assert re.search(r"<code\b[^>]*\sdata-command-text(?=[\s=>])[^>]*></code>", strip[0])
    assert _css_decl(".cmdstrip--sweep", "position") == "absolute"
    assert _css_decl(".cmdstrip--sweep", "white-space") == "nowrap"
    assert _css_decl(".cmdstrip--sweep", "text-overflow") == "ellipsis"


def test_the_strip_text_meets_the_font_floor():
    # Decoder and rack strips keep the body-text floor. Only the sweep preview is compact chrome.
    assert _font_px(_css_rule(".cmdstrip")) >= 18
    assert "font-size" not in _css_rule(".cmdstrip--rack")
    assert _css_decl(".cmdstrip--sweep", "font-size") == "15px"


def test_the_sweep_strip_hides_while_restart_sweep_is_shown():
    # waterfall.js uses the key's hidden attribute as the source of truth, even while pending.
    selector = ".waterfall-wrap:has([data-wf-restart]:not([hidden])) .cmdstrip--sweep"
    assert _css_decl(selector, "display") == "none"


def test_a_lesson_strip_opens_over_its_whole_panel():
    # The one-line strip in the head is a preview; the panel it sits in (124 px tall, the full
    # width) is the tap target, and the whole command opens over that panel rather than growing
    # the head, so the panel keeps its height and Next stays where it is.
    assert "position: relative" in _css_rule(".decoder")
    opened = _css_rule(".cmdstrip--open")
    assert "position: absolute" in opened and "inset: 0" in opened
    assert "white-space: normal" in opened
    js = (APP_CSS.parent / "decoder-panel.js").read_text()
    assert 'closest(".decoder")' in js
