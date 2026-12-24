# ABOUTME: Renders the touch-console Jinja templates (base/console/home) with sample
# ABOUTME: contexts and asserts the shell, the keyboard-free predict gate, and the seal.

import dataclasses
import math
import re
from html import unescape
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader, select_autoescape

from sigint101 import exam
from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons, parse_lesson
from sigint101.operate import INSTRUMENTS, instrument
from sigint101.safety import ANTENNA_NOTICE
from sigint101.units import UNITS as CURRICULUM_UNITS

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "sigint101" / "templates"


# --- sample data --------------------------------------------------------------
# Distinctive markers per stage so "absent before commit / present after" can be
# asserted on the stage body rather than its name (names show in the rail always).


def _consolidation_lesson():
    """A four-stage drill: predict is the gate, operate/observe/explain are sealed."""
    return parse_lesson(
        {
            "id": 1,
            "slug": "gain-snr",
            "title": "Gain and SNR",
            "concept": "the gap over the noise floor is the signal, not the peak",
            "panels": ["ppm", "gain"],
            "hardware": ["rtl-sdr"],
            "stages": {
                "predict": "Turn the gain up. What happens to the gap over the floor?",
                "operate": "OPERATE_BODY_marker turn the gain and watch the gap",
                "observe": "OBSERVE_BODY_marker the station blooms, the floor climbs too",
                "explain": "EXPLAIN_BODY_marker SNR is the gap; past a point gain lifts both",
            },
        }
    )


def _intro_lesson():
    """A six-stage first exposure: frame/demo/try precede the predict gate."""
    return parse_lesson(
        {
            "id": 2,
            "slug": "see-the-invisible",
            "title": "See the Invisible",
            "type": "intro",
            "concept": "a radio turns invisible RF into something you can read",
            "panels": ["ppm"],
            "hardware": ["rtlsdr"],
            "stages": {
                "frame": "FRAME_BODY_marker the air is full of signals you cannot see",
                "demo": "DEMO_BODY_marker watch the loudest FM station bloom",
                "try": "TRY_BODY_marker now tune it yourself with the big buttons",
                "predict": "Where on the dial will the next station appear?",
                "observe": "OBSERVE_INTRO_marker a second carrier rises a few MHz up",
                "explain": "EXPLAIN_INTRO_marker each bright column is one station",
            },
        }
    )


CHOICES = [
    {"key": "a", "label": "The gap grows — the station pulls away from the floor"},
    {"key": "b", "label": "The gap holds — station and floor rise together"},
    {"key": "c", "label": "The gap shrinks past a point — both max out"},
]

# Tile dicts shaped as the home route builds them (no locks, D16): each carries its own
# link target and aggregate lesson progress.
UNITS = [
    {"code": "U1", "name": "Instrument", "glyph": "waterfall", "href": "/unit/1",
     "lessons_total": 4, "lessons_done": 1, "status": "active"},
    {"code": "U3", "name": "Antennas", "glyph": "antenna", "href": "/unit/3",
     "lessons_total": 2, "lessons_done": 0, "status": ""},
    {"code": "U4", "name": "Modulation", "glyph": "wave", "href": "/unit/4",
     "lessons_total": 5, "lessons_done": 0, "status": ""},
    {"code": "U5", "name": "Decode", "glyph": "decode", "href": "/unit/5",
     "lessons_total": 4, "lessons_done": 0, "status": ""},
    {"code": "U6", "name": "Under the Hood", "glyph": "gear", "href": "/unit/6",
     "lessons_total": 2, "lessons_done": 0, "status": ""},
]


def _status(**overrides):
    """Status-bar context shared by every screen."""
    data = {
        "theme": "dark",
        "title": "Gain and SNR",
        "back_href": "/unit/1",
        "back_label": "Unit 1",
        "ppm_value": 164,
        "snr_db": 14,
        "battery_pct": 82,
        "battery_charging": False,
    }
    data.update(overrides)
    return data


def test_status_bar_shows_unknown_battery_and_omits_unmeasured_snr():
    # A default of 100% read as a full battery on every screen. The unused SNR readout
    # looked like a second, empty battery, so give that space back when there is no reading.
    ctx = _status()
    del ctx["battery_pct"], ctx["snr_db"]
    html = _render("base.html", **ctx)
    batt = re.search(r'readout--batt.*?readout__value">(.*?)</span>', html, re.S).group(1)
    assert "100%" not in html
    assert batt == "&mdash;"
    assert "readout--snr" not in html


def test_status_bar_shows_a_real_battery_reading_when_one_is_given():
    html = _render("base.html", **_status(battery_pct=82, snr_db=14))
    assert "82%" in html
    assert "14 dB" in html


def test_the_waterfall_canvas_is_scaled_without_smoothing():
    # The canvas holds one pixel per rtl_power bin; the browser stretches it to the panel width.
    # Smoothed scaling would blend neighbouring bins into colours no bin measured, i.e. invented
    # signal, so the stretch must be nearest-neighbour.
    css = (TEMPLATES_DIR.parent / "static" / "app.css").read_text()
    rule = re.search(r"\n\.waterfall \{(.*?)\}", css, re.S).group(1)
    assert "image-rendering: pixelated" in rule


APP_CSS = TEMPLATES_DIR.parent / "static" / "app.css"
THEMES = ("dark", "sunlight", "red-night")


def _css_rule(selector):
    """The body of the first top-level rule for exactly this selector in app.css."""
    css = APP_CSS.read_text()
    match = re.search(r"\n" + re.escape(selector) + r" \{(.*?)\}", css, re.S)
    assert match, f"no {selector} rule in app.css"
    return match.group(1)


def _theme_tokens(theme):
    """Every custom property a theme defines, merged across its .app[data-theme] blocks."""
    css = APP_CSS.read_text()
    tokens = {}
    block_re = r'\.app\[data-theme="' + re.escape(theme) + r'"\] \{(.*?)\}'
    for block in re.findall(block_re, css, re.S):
        tokens.update(dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block)))
    return tokens


def _contrast(fg, bg):
    """WCAG 2 contrast ratio between two #rrggbb colours."""
    def luminance(hex_colour):
        channels = [int(hex_colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    hi, lo = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _font_px(rule):
    return int(re.search(r"font-size:\s*(\d+)px", rule).group(1))


def test_the_no_radio_reason_is_page_text_over_the_canvas_not_canvas_pixels():
    # Text drawn into the canvas is squashed with the bitmap (~7 px tall on the panel), so the
    # reason rides in a DOM slot over the canvas instead; the canvas holds only real bins.
    html = _console(prediction_committed=True, current_stage="operate")
    wrap = re.search(r'class="waterfall-wrap">(.*?)</div>\s*</div>', html, re.S).group(1)
    assert "data-wf-reason" in wrap


def test_the_no_radio_reason_is_large_and_readable_in_every_theme():
    rule = _css_rule(".waterfall__reason")
    assert _font_px(rule) >= 18
    assert "var(--wf-ink)" in rule
    for theme in THEMES:
        tokens = _theme_tokens(theme)
        assert _contrast(tokens["--wf-ink"], tokens["--wf-bg"]) >= 4.5, theme


def test_the_waterfall_axis_reads_on_the_dark_band_in_every_theme():
    # The axis labels ride the waterfall, which stays dark in every theme. In sunlight the page's
    # dark-green ink measured about 2.1:1 there, so the axis takes the waterfall's own ink tokens.
    assert "var(--wf-axis)" in _css_rule(".waterfall__axis")
    assert "var(--wf-ink)" in _css_rule(".waterfall__axis b")
    for theme in THEMES:
        tokens = _theme_tokens(theme)
        for ink in ("--wf-axis", "--wf-ink"):
            assert _contrast(tokens[ink], tokens["--wf-bg"]) >= 4.5, (theme, ink)


def test_honest_empty_states_are_large_and_readable_in_every_theme():
    # "listening…" / "no radio" is the honest state a learner sees most: read it at a glance.
    for selector in (".decoder__empty", ".gain-meter__empty"):
        rule = _css_rule(selector)
        assert _font_px(rule) >= 18, selector
        assert "var(--fg-dim)" in rule, selector
    for theme in THEMES:
        tokens = _theme_tokens(theme)
        assert _contrast(tokens["--fg-dim"], tokens["--surface"]) >= 4.5, theme


def _hex_rgb(colour):
    return tuple(int(colour.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def test_red_night_paints_the_waterfall_from_a_red_only_ramp():
    # Red-night keeps night vision: the waterfall's levels are shades of red alone, never the
    # blue-to-yellow rainbow. Each stop has no more green or blue than a dim red tint.
    stops = _theme_tokens("red-night")["--wf-ramp"].split()
    assert len(stops) >= 2
    for stop in stops:
        r, g, b = _hex_rgb(stop)
        assert g == b and g <= r * 0.35, stop
    # Brighter is stronger: the ramp climbs from floor to peak.
    assert _hex_rgb(stops[-1])[0] > _hex_rgb(stops[0])[0]


def test_the_other_themes_keep_the_conventional_waterfall_map():
    assert "--wf-ramp" not in _theme_tokens("dark")
    assert "--wf-ramp" not in _theme_tokens("sunlight")


def _apt_lesson():
    return parse_lesson({
        "id": 24, "slug": "apt", "title": "APT", "type": "intro", "concept": "c",
        "panels": ["apt"], "hardware": ["rtl-sdr"],
        "stages": {"frame": "f", "demo": "d", "try": "t", "predict": "p", "observe": "o",
                   "explain": "e"},
    })


def test_a_decoded_picture_is_re_inked_red_in_red_night():
    # A decoded weather picture or SSTV frame is full colour; red-night maps its brightness onto red
    # alone with an SVG colour matrix (the technique the exam figures use), so no other hue shows.
    html = _console(lesson=_apt_lesson(), current_stage="demo")
    matrix = re.search(r'<filter id="gallery-ink-red"[^>]*>\s*<feColorMatrix type="matrix" '
                       r'values="([^"]+)"', html)
    assert matrix, "no red-night filter for the decoded picture"
    rows = [matrix.group(1).split()[i:i + 5] for i in range(0, 20, 5)]
    assert all(float(v) == 0 for v in rows[1] + rows[2])   # nothing reaches green or blue
    assert html.count('id="gallery-ink-red"') == 1
    css = APP_CSS.read_text()
    assert re.search(r'\.app\[data-theme="red-night"\] \.gallery__img \{[^}]*'
                     r'filter: url\(#gallery-ink-red\)', css)


def _env():
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def _render(name, **ctx):
    return _env().get_template(name).render(**ctx)


def _console(lesson=None, **ctx):
    """Render console.html with sensible console defaults the test can override."""
    base = _status()
    base.update(
        lesson=lesson or _consolidation_lesson(),
        current_stage="predict",
        prediction_committed=False,
        predict_choices=CHOICES,
        committed_choice=None,
        commit_url="/lesson/1/commit",
        tuned_hz=100_300_000,
        step_hz=100_000,
    )
    base.update(ctx)
    return _render("console.html", **base)


def _eyebrow_for(html, stage):
    """The eyebrow text of one stage's panel (the first eyebrow after its section opens).

    Anchored on the panel's <section>: the rail's pips carry data-stage too.
    """
    m = re.search(
        r'<section[^>]*data-stage="' + re.escape(stage) + r'".*?stage-panel__eyebrow">(.*?)</div>',
        html,
        re.S,
    )
    return m.group(1) if m else ""


# --- the shell (base.html) ----------------------------------------------------


def test_base_renders_the_persistent_status_bar():
    html = _render("base.html", **_status())
    assert "statusbar" in html
    # Back is always visible in the shell.
    assert "btn-back" in html
    assert "readout--ppm" in html
    assert "data-status-radio" in html
    assert "/static/status-bar.js" in html
    assert "readout--snr" in html and "SNR" in html
    assert "readout--batt" in html
    assert "btn-theme" in html


def test_base_ppm_is_a_quiet_label_with_the_measured_sign():
    for value, label in ((None, "PPM —"), (0, "PPM +0"), (12, "PPM +12"), (-12.5, "PPM -12.5")):
        html = _render("base.html", **_status(ppm_value=value))
        span = re.search(r'<span class="readout readout--ppm"[^>]*>(.*?)</span>', html)
        assert span and span.group(1) == label
        assert "chip--ppm" not in html and "PPM RAW" not in html
    css = (TEMPLATES_DIR.parent / "static" / "app.css").read_text()
    style = re.search(r"\.readout--ppm\s*\{([^}]+)\}", css).group(1)
    assert "color: var(--fg-mute)" in style
    assert "border" not in style and "background" not in style and "cursor" not in style


def test_base_carries_the_selected_theme_onto_the_app_root():
    assert 'data-theme="red-night"' in _render("base.html", **_status(theme="red-night"))
    assert 'data-theme="sunlight"' in _render("base.html", **_status(theme="sunlight"))


# --- the console shell + instrument -------------------------------------------


def test_console_shows_the_status_bar_and_back():
    html = _console()
    assert "statusbar" in html
    assert "btn-back" in html


def test_console_has_a_waterfall_canvas_and_big_tune_controls():
    # The instrument shows on the hands-on stages; render one that is visible.
    html = _console(prediction_committed=True, current_stage="operate")
    assert "<canvas" in html
    assert "waterfall" in html
    # tap-to-tune plus big +/- controls.
    assert "tune-btn" in html
    assert "data-tune" in html  # tap-to-tune hook on the canvas/scale


def test_console_waterfall_sample_is_labelled_not_live():
    # The RF invariant: a placeholder render must never pass as real signal.
    html = _console(prediction_committed=True, current_stage="operate")
    assert "SAMPLE" in html


# --- the keyboard-free predict gate -------------------------------------------


def test_predict_gate_offers_choice_chips_not_a_text_box():
    html = _console()
    assert "predict-chips" in html
    assert "predict-chip" in html
    # Every choice label the context passed is rendered as a tappable chip.
    for choice in CHOICES:
        assert choice["label"] in html


def test_predict_gate_is_keyboard_free():
    # No on-screen-keyboard affordance anywhere on the lesson screen.
    html = _console()
    assert 'type="text"' not in html
    assert 'type="search"' not in html
    assert "<textarea" not in html
    assert "contenteditable" not in html


def test_predict_commit_is_a_single_tap_control():
    html = _console()
    assert "btn-commit" in html
    assert 'name="prediction"' in html  # radio-style selection, keyboard-free


def test_uncommitted_predict_has_one_primary_action():
    lesson = _intro_lesson()
    next_styles, primary_actions = {}, {}
    for state, context in (
        ("unselected", {}),
        ("selected", {"unlocked_choice": "b"}),
        ("committed", {"prediction_committed": True, "committed_choice": "b"}),
    ):
        panel = _section(_console(lesson=lesson, **context), "predict")
        selected = re.findall(r'<input\b[^>]*name="prediction"[^>]*value="([^"]+)"[^>]*\bchecked\b',
                              panel)
        assert selected == ([] if state == "unselected" else ["b"]), state
        buttons = re.findall(r'<button\b([^>]*)>([^<]+)</button>', panel)
        next_index, (attrs, label) = next(
            (i, button) for i, button in enumerate(buttons) if 'data-nav="next"' in button[0]
        )
        assert label == "Next step" and not re.search(r"\bdisabled\b", attrs), state
        assert unescape(re.search(r'\bformaction="([^"]+)"', attrs)[1]) == (
            f"/api/stage?lesson_id={lesson.id}&redirect=1"
        ), state
        assert 'formmethod="post"' in attrs and "formnovalidate" in attrs, state
        assert f'value="{lesson.sealed_stages[0]}"' in attrs, state
        next_styles[state] = set(re.search(r'\bclass="([^"]+)"', attrs)[1].split()) & {
            "btn--primary", "btn--secondary",
        }
        primary_actions[state] = [
            text for attrs, text in buttons
            if "btn--primary" in re.search(r'\bclass="([^"]+)"', attrs)[1].split()
        ]

        if state != "committed":
            commit_index, (attrs, label) = next(
                (i, button) for i, button in enumerate(buttons) if "btn-commit" in button[0]
            )
            assert label == "Lock it in" and commit_index < next_index, state
            classes = set(re.search(r'\bclass="([^"]+)"', attrs)[1].split())
            assert {"btn", "btn--primary", "btn-commit"} <= classes, state
            assert "btn--secondary" not in classes, state

    assert next_styles == {
        "unselected": {"btn--secondary"}, "selected": {"btn--secondary"},
        "committed": {"btn--primary"},
    }
    assert primary_actions == {
        "unselected": ["Lock it in"], "selected": ["Lock it in"], "committed": ["Next step"],
    }


# --- commit-before-reveal (both pack shapes) ----------------------------------


def test_consolidation_renders_post_predict_stages_hidden_until_stepped():
    first = _console(prediction_committed=False)
    assert "OPERATE_BODY_marker" in first
    assert "OBSERVE_BODY_marker" in first
    assert "EXPLAIN_BODY_marker" in first
    assert 'data-stage="operate" hidden' in first
    assert 'data-stage="observe" hidden' in first
    assert 'data-stage="explain" hidden' in first
    # predict itself is active and offers Next step beside Lock it in.
    assert "What happens to the gap" in first
    assert 'data-nav="next"' in _section(first, "predict")


def test_consolidation_reveal_appears_once_committed():
    revealed = _console(
        prediction_committed=True, current_stage="observe", committed_choice="b"
    )
    assert "OPERATE_BODY_marker" in revealed
    assert "OBSERVE_BODY_marker" in revealed
    assert "EXPLAIN_BODY_marker" in revealed


def test_intro_renders_all_stages_before_commit_with_post_predict_hidden():
    lesson = _intro_lesson()
    first = _console(lesson=lesson, current_stage="demo", prediction_committed=False)
    # frame/demo/try precede predict, and observe/explain render hidden until stepped.
    assert "FRAME_BODY_marker" in first
    assert "DEMO_BODY_marker" in first
    assert "TRY_BODY_marker" in first
    assert "OBSERVE_INTRO_marker" in first
    assert "EXPLAIN_INTRO_marker" in first
    assert 'data-stage="observe" hidden' in first
    assert 'data-stage="explain" hidden' in first


def test_intro_reveal_appears_once_committed():
    lesson = _intro_lesson()
    revealed = _console(
        lesson=lesson, current_stage="observe", prediction_committed=True
    )
    assert "OBSERVE_INTRO_marker" in revealed
    assert "EXPLAIN_INTRO_marker" in revealed


def test_a_post_predict_stage_requested_without_a_commit_opens_directly():
    opened = _console(current_stage="observe", prediction_committed=False)
    assert "OBSERVE_BODY_marker" in opened
    assert re.search(r'<section class="stage-panel[^"]*" data-stage="observe">', opened)
    assert re.search(r'<section class="stage-panel[^"]*" data-stage="predict"[^>]* hidden>', opened)


def test_rail_steps_has_no_min_width_zero_so_tuning_note_cannot_crush_pips():
    css = APP_CSS.read_text(encoding="utf-8")
    match = re.search(r"\.rail__steps\s*\{([^}]*)\}", css, re.S)
    assert match, ".rail__steps rule missing"
    assert "min-width: 0" not in match.group(1)


def test_dead_lockout_exceptions_and_unused_resume_parameter_are_removed():
    import inspect

    from sigint101 import app as app_mod
    from sigint101 import lessons as lessons_mod
    from sigint101 import progress as progress_mod

    assert not hasattr(lessons_mod, "RevealLockedError")
    assert not hasattr(progress_mod, "PredictionAlreadyCommitted")
    assert "committed" not in inspect.signature(app_mod._resume_stage).parameters


# --- the explain verdict (a scored predict gate) ------------------------------


def _scored_lesson(**overrides):
    data = {
        "id": 1, "slug": "gain-snr", "title": "Gain and SNR", "type": "intro",
        "concept": "the gap over the noise floor is the signal",
        "hardware": [],
        "stages": {"frame": "f", "demo": "d", "try": "t",
                   "predict": "Turn the gain up. What happens to the gap over the floor?",
                   "observe": "o", "explain": "EXPLAIN_SCORED_marker"},
        "choices": CHOICES,
        "answer": ["b", "c"],
        "verdict": "VERDICT_marker the gap holds, then shrinks at the top.",
    }
    data.update(overrides)
    return parse_lesson(data)


def _verdict_block(html):
    m = re.search(r'data-stage="explain".*?(<div class="verdict.*?</div>\s*</div>)', html, re.S)
    return m.group(1) if m else ""


def test_explain_header_sets_your_call_beside_what_the_radio_does():
    # A predict about the instrument (a radio lesson) reveals what the radio does, without
    # repeating the lesson's one-line verdict sentence (the explain body already says why).
    html = _console(lesson=_scored_lesson(hardware=["rtl-sdr"]), prediction_committed=True,
                    current_stage="explain", committed_choice="a")
    block = _verdict_block(html)
    assert f"Your call: <b>{CHOICES[0]['label']}</b>" in block
    assert (f"In fact: <b>{CHOICES[1]['label']} or {CHOICES[2]['label']}</b>"
            in block)
    assert "What the radio does" not in block
    assert "VERDICT_marker" not in block
    assert "verdict__why" not in block
    # The header rides at the top of the explain's scrolling body, so a long eyebrow can never
    # squeeze the reading itself to nothing on the fixed 800x480 panel.
    assert re.search(r'<div class="stage-panel__body">\s*<div class="scroll-copy">\s*'
                     r'<div class="verdict', html)
    assert "EXPLAIN_SCORED_marker" in html


@pytest.mark.parametrize("lesson", [
    _scored_lesson(),                                            # no radio: theory
    _scored_lesson(hardware=["rtl-sdr"], predict_kind="knowledge"),  # a radio lesson's fact
])
def test_a_knowledge_predict_reveals_in_fact(lesson):
    # A predict about what is true (the law, what a detection proves) is not something the radio
    # does, so its reveal reads "In fact".
    block = _verdict_block(_console(lesson=lesson, prediction_committed=True,
                                    current_stage="explain", committed_choice="a"))
    assert f"Your call: <b>{CHOICES[0]['label']}</b>" in block
    assert f"In fact: <b>{CHOICES[1]['label']} or {CHOICES[2]['label']}</b>" in block
    assert "What the radio does" not in block


@pytest.mark.parametrize("choice", ["a", "c"])
def test_the_predict_reveal_never_scores_the_guess(choice):
    # A predict is a guess made before the teaching, so the reveal reads it as a call, not a
    # result: no RIGHT/MISSED tag and no hit/miss styling, whichever chip was committed. The
    # stored `correct` is item-analysis data for the author, never shown to the learner.
    block = _verdict_block(_console(lesson=_scored_lesson(), prediction_committed=True,
                                    current_stage="explain", committed_choice=choice))
    assert block
    for score_word in ("RIGHT", "MISSED", "Answer:", "verdict--hit", "verdict--miss",
                       "verdict__tag"):
        assert score_word not in block


def test_the_verdict_is_omitted_without_a_commit_and_explain_nudges():
    html = _console(lesson=_scored_lesson(), prediction_committed=False)
    assert "VERDICT_marker" not in html
    assert 'class="verdict' not in html
    assert "Your call:" not in html
    explain = _section(html, "explain")
    assert "No prediction logged" in explain


def test_an_unscored_lesson_renders_no_verdict_header():
    html = _console(lesson=_intro_lesson(), prediction_committed=True,
                    current_stage="explain", committed_choice="a")
    assert 'class="verdict' not in html


# --- no-hardware (knowledge) lessons: no radio chrome -------------------------


def _text_lesson():
    """A no-RF theory lesson: the intro shape, but no hardware or panels."""
    return parse_lesson({
        "id": 20, "slug": "the-chain", "title": "The Chain", "type": "intro",
        "concept": "trace a signal through the receiver",
        "panels": [], "hardware": [],
        "stages": {
            "frame": "FRAME_TEXT_marker the receiver chain",
            "demo": "DEMO_TEXT_marker walk a scenario",
            "try": "TRY_TEXT_marker follow each stage",
            "predict": "Where is weak-signal gain set?",
            "observe": "OBSERVE_TEXT_marker reflect",
            "explain": "EXPLAIN_TEXT_marker the chain",
        },
    })


def test_a_no_hardware_lesson_renders_no_radio_chrome():
    # A lesson with no hardware must not draw a waterfall on its demo/try/observe
    # stages, nor the frozen radio frame on predict — there is no radio to show.
    html = _console(lesson=_text_lesson(), current_stage="demo")
    assert "<canvas" not in html
    assert "SIGNAL HIDDEN" not in html
    # The stage body still renders as plain text, and the keyboard-free predict chips still work.
    assert "DEMO_TEXT_marker" in html
    assert "predict-chip" in html


def test_a_hardware_lesson_still_renders_the_radio():
    # The guard is scoped to no-hardware lessons: a radio lesson keeps its waterfall + frozen frame.
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "<canvas" in html
    assert "SIGNAL HIDDEN" in html


def test_frozen_waterfall_omits_axis_without_planned_bounds():
    # Controls: a text lesson and a replacement-panel lesson never render a frozen waterfall.
    text_predict = _section(
        _console(lesson=_text_lesson(), current_stage="predict", prediction_committed=False),
        "predict",
    )
    assert "waterfall-wrap--frozen" not in text_predict
    assert "SIGNAL HIDDEN" not in text_predict

    decode_predict = _section(
        _console(
            lesson=_decode_intro_lesson(),
            current_stage="predict",
            prediction_committed=False,
            tuned_hz=433_920_000,
        ),
        "predict",
    )
    assert "waterfall-wrap--frozen" not in decode_predict
    assert "READS HIDDEN" in decode_predict

    # Without valid planned_sweep bounds (omitted or None), the sealed waterfall keeps its
    # signal-free placeholder and omits the axis element altogether.
    for extra in ({}, {"planned_sweep": None}):
        html = _console(
            lesson=_consolidation_lesson(),
            current_stage="predict",
            prediction_committed=False,
            **extra,
        )
        predict = _section(html, "predict")
        assert "waterfall-wrap--frozen" in predict
        assert "SIGNAL HIDDEN" in predict
        assert "Predict first" in predict
        assert "<canvas" not in predict
        assert "waterfall__axis" not in predict, (
            f"frozen waterfall must omit axis when planned_sweep is unavailable ({extra!r})"
        )


def test_stage_headings_match_hardware_vs_no_hardware_lessons():
    hw = _console(lesson=_intro_lesson(), prediction_committed=True, committed_choice="a")
    assert ">Watch it happen</h1>" in _section(hw, "demo")
    assert ">Your turn</h1>" in _section(hw, "try")
    assert ">Observe</h1>" in _section(hw, "observe")
    assert ">What happened</h1>" in _section(hw, "explain")

    no_hw = _console(lesson=_text_lesson(), prediction_committed=True, committed_choice="a")
    assert ">The idea</h1>" in _section(no_hw, "demo")
    assert "Watch it happen" not in no_hw
    assert ">Think it through</h1>" in _section(no_hw, "try")
    assert "Your turn" not in no_hw
    assert ">Check your call</h1>" in _section(no_hw, "observe")
    assert ">Why it holds</h1>" in _section(no_hw, "explain")


def test_operate_headings_cover_text_instrument_and_field():
    pack_dir = TEMPLATES_DIR.parent.parent / "lesson_packs"
    shipped = load_lessons(pack_dir)

    def _operate_h1(lesson, **ctx):
        choices = lesson.choices or CHOICES
        html = _console(
            lesson=lesson,
            current_stage="operate",
            prediction_committed=True,
            predict_choices=choices,
            committed_choice=choices[0]["key"],
            flock_tool="tcpdump",
            **ctx,
        )
        section = _section(html, "operate")
        assert section, f"missing operate section for lesson {lesson.id} ({lesson.slug})"
        opening = section.split(">", 1)[0]
        assert not re.search(r"\bhidden\b", opening), (
            f"operate section is hidden for lesson {lesson.id} ({lesson.slug})"
        )
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", section, re.S)
        assert heading, f"missing <h1> in operate section for lesson {lesson.id} ({lesson.slug})"
        return " ".join(unescape(heading.group(1)).split())

    instrument_control = _consolidation_lesson()
    text_control = dataclasses.replace(
        instrument_control, hardware=[], panels=[], field_instrument=None,
    )
    assert not text_control.needs_hardware and text_control.field_instrument is None
    assert "operate" in text_control.stage_order

    assert 40 in shipped, "expected shipped field lesson 40"
    lesson_40 = shipped[40]
    assert lesson_40.field_instrument == "ism" and not lesson_40.needs_hardware

    minimal_field_row = {
        "key": "ism",
        "label": "ISM decoder",
        "tool": "",
        "state_label": "",
        "state": "",
        "command": None,
    }

    cases = [
        ("fixture:instrument-consolidation", instrument_control, {}, "Operate the radio"),
        ("fixture:text-consolidation", text_control, {}, "Try it in hand"),
        (
            "shipped:40:with-field-row",
            lesson_40,
            {
                "field_row": minimal_field_row,
                "field_lesson_prompt": "Run the sensor command in Terminal.",
            },
            "Operate the radio",
        ),
        ("shipped:40:without-field-row", lesson_40, {"field_row": None}, "Operate the radio"),
    ]
    for lesson_id, lesson in sorted(shipped.items()):
        if "operate" not in lesson.stage_order:
            continue
        if (
            lesson.needs_hardware
            and not lesson.field_instrument
            and "rtl-sdr" not in lesson.hardware
        ):
            expected = "Operate the kit"
        elif lesson.needs_hardware or lesson.field_instrument:
            expected = "Operate the radio"
        else:
            expected = "Try it in hand"
        cases.append((f"shipped:{lesson_id}:{lesson.slug}", lesson, {}, expected))

    mismatches = []
    text_checked = 0
    instrument_checked = 0
    kit_checked = 0
    field_checked = 0
    for label, lesson, ctx, expected in cases:
        actual = _operate_h1(lesson, **ctx)
        if expected == "Try it in hand":
            text_checked += 1
        elif expected == "Operate the kit":
            kit_checked += 1
        elif lesson.field_instrument:
            field_checked += 1
        else:
            instrument_checked += 1
        if actual != expected:
            mismatches.append((label, lesson.title, actual, expected))

    assert text_checked >= 1 and instrument_checked >= 1 and kit_checked >= 2 and field_checked >= 2
    assert not mismatches, f"operate heading mismatches: {mismatches}"


@pytest.mark.parametrize("hardware", [["rtl-sdr"], []], ids=["hardware", "no-hardware"])
def test_observe_shows_the_learners_sealed_call_without_revealing_the_answer(hardware):
    lesson = _scored_lesson(hardware=hardware)
    html = _console(lesson=lesson, prediction_committed=True,
                    current_stage="observe", committed_choice="a")
    obs = _section(html, "observe")
    assert 'class="observe-call' in obs
    assert f"Your call: <b>{CHOICES[0]['label']}</b>" in obs
    # Observe reminds the learner of their own call without leaking the answer early.
    for reveal in (CHOICES[1]["label"], CHOICES[2]["label"], "What the radio does", "In fact"):
        assert reveal not in obs


def test_predict_gate_uses_lock_verb_consistently():
    uncommitted = _console(lesson=_scored_lesson(hardware=["rtl-sdr"]), prediction_committed=False,
                           current_stage="predict")
    assert '<span class="rail__gate">Predict first &mdash; it sticks</span>' in uncommitted
    predict = _section(uncommitted, "predict")
    assert ">Lock it in</button>" in predict
    assert "Commit prediction" not in predict
    assert 'data-ready-text="Not locked in — Next step skips your call"' in predict
    assert 'data-nav="next"' in predict

    opened = _console(lesson=_scored_lesson(hardware=["rtl-sdr"]), prediction_committed=True,
                      current_stage="predict", committed_choice="a")
    predict_open = _section(opened, "predict")
    assert "First call stays on record" in predict_open
    assert ">Update call</button>" in predict_open
    assert 'data-nav="next"' in predict_open
    assert "Locked in" not in predict_open
    assert "Prediction committed" not in predict_open


def test_exam_trainer_and_practice_exam_are_named_apart():
    home = _render("home.html", title="SIGINT 101", tiles=[], exit_to_desktop=True,
                   exam_disabled=False)
    assert "Technician study" in home
    assert "Technician practice" not in home
    q = exam.Question(id="T0A01", subelement="T0", group="T0A", fcc_refs=(),
                      question="Q?", options={"A": "a", "B": "b", "C": "c", "D": "d"},
                      answer="A", figure=None)
    trainer = _render("exam.html", title="Exam Trainer", back_href="/", back_label="Home",
                      question=q, reviewed=False)
    assert "EXAM TRAINER" in trainer
    assert ">Practice exam</a>" in trainer
    assert 'data-ready-text="Choice set. Ready to commit."' in trainer


def _section(html, stage):
    """One stage panel's whole <section>, by its data-stage."""
    m = re.search(r'<section[^>]*data-stage="' + re.escape(stage) + r'".*?</section>', html, re.S)
    return m.group(0) if m else ""


def _sections(html, stage):
    """Every stage panel's whole <section>, in DOM order, for a given data-stage."""
    return re.findall(
        r'<section[^>]*data-stage="' + re.escape(stage) + r'".*?</section>', html, re.S
    )


@pytest.mark.parametrize("lesson_fn", [_intro_lesson, _text_lesson])
def test_every_eyebrow_is_the_step_and_stage_only(lesson_fn):
    # The eyebrow once reprinted the whole concept in 13px caps on frame and explain, squeezing the
    # L11-L28 bodies to 7-82px (UX S0-2). It now reads "Step n of 6 · STAGE" on every stage, radio
    # lesson or not.
    lesson = lesson_fn()
    html = _console(lesson=lesson, current_stage="frame", prediction_committed=True)
    for n, stage in enumerate(lesson.stage_order, start=1):
        eyebrow = " ".join(_eyebrow_for(html, stage).split())
        assert eyebrow == f"Step {n} of {len(lesson.stage_order)} &middot; {stage.upper()}"


def test_the_concept_never_shows_in_frame_or_eyebrows_and_lives_once_in_explain():
    # On most lessons the concept states the predict answer, so frame and every eyebrow stay free
    # of it, and it appears once inside the explain takeaway.
    lesson = _intro_lesson()
    html = _console(lesson=lesson, current_stage="frame", prediction_committed=False)
    assert lesson.concept not in _section(html, "frame")
    for stage in lesson.stage_order:
        assert lesson.concept not in _eyebrow_for(html, stage)
    assert html.count(lesson.concept) == 1
    assert lesson.concept in _section(html, "explain")


def test_the_explain_stage_carries_the_concept_once_inside_its_scrolling_body():
    # After the reveal the concept is the lesson's takeaway: once, in the explain body that scrolls
    # (the Complete button stays pinned in the footer), after the explanation it sums up.
    lesson = _intro_lesson()
    html = _console(lesson=lesson, current_stage="explain", prediction_committed=True)
    assert html.count(lesson.concept) == 1
    explain = _section(html, "explain")
    body = re.search(r'<div class="stage-panel__body">(.*?)</div>', explain, re.S).group(1)
    assert body.index("EXPLAIN_INTRO_marker") < body.index(lesson.concept)
    assert "stage-foot" in explain and "data-complete" in explain


def test_every_stage_but_the_first_offers_a_previous_step():
    lesson = _intro_lesson()
    html = _console(lesson=lesson, current_stage="frame", prediction_committed=True)
    for stage in lesson.stage_order:
        assert ('data-nav="prev"' in _section(html, stage)) == (stage != "frame"), stage


def test_a_committed_predict_screen_keeps_chips_interactive_beside_next_step():
    # Going back to predict after the commit keeps chips interactive for updating beside Next step.
    html = _console(lesson=_intro_lesson(), current_stage="predict", prediction_committed=True,
                    committed_choice="a")
    predict = _section(html, "predict")
    assert 'data-nav="next"' in predict
    assert "btn-commit" in predict
    assert ">Update call</button>" in predict
    assert "disabled" not in re.search(r'<fieldset class="predict-chips">.*?</fieldset>',
                                       predict, re.S).group(0)


def test_only_a_radio_lessons_hands_on_stages_are_instrument_panels():
    # The instrument layout (title and eyebrow on one row, narration band under the radio) applies
    # to the stages that draw the radio, and to nothing else.
    html = _console(lesson=_intro_lesson(), current_stage="frame", prediction_committed=True)
    for stage in ("demo", "try", "observe"):
        assert "stage-panel--instrument" in _section(html, stage).split(">", 1)[0]
    for stage in ("frame", "predict", "explain"):
        assert "stage-panel--instrument" not in _section(html, stage).split(">", 1)[0]
    theory = _console(lesson=_text_lesson(), current_stage="demo")
    assert "stage-panel--instrument" not in theory


def _gain_intro_lesson():
    """An intro lesson that declares the gain panel; its demo stage is an unsealed instrument."""
    return parse_lesson({
        "id": 2, "slug": "gain", "title": "Turn It Up", "type": "intro",
        "concept": "SNR is the gap over the noise floor, not the peak",
        "panels": ["gain"], "hardware": ["rtlsdr"],
        "stages": {"frame": "f", "demo": "DEMO watch the gap", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_gain_lesson_shows_the_gain_meter_beside_the_waterfall():
    # A lesson that declares the gain panel draws the SNR level meter on its instrument stages,
    # with the hooks waterfall.js drives live.
    html = _console(lesson=_gain_intro_lesson(), current_stage="demo")
    assert "gain-meter" in html
    assert "data-gain-gap" in html and "data-gain-floor" in html


def test_demo_keeps_the_live_readings_and_reserves_radio_controls_for_try():
    html = _console(lesson=_gain_intro_lesson(), current_stage="demo")
    demo = _section(html, "demo")
    assert "data-tune-step" not in demo
    assert "data-gain-step" not in demo
    assert not re.search(r"<canvas[^>]* data-tune(?=\s|>)", demo)
    assert "Tap to tune" not in demo
    assert 'class="waterfall"' in demo and "data-gain-value" in demo

    # M2's Try asks the learner to step the gain and watch how the gap changes.
    try_stage = _section(html, "try")
    assert re.search(r"<canvas[^>]* data-tune(?=\s|>)", try_stage)
    assert 'data-tune-step="-1"' in try_stage and 'data-tune-step="1"' in try_stage
    assert 'data-gain-step="-1"' in try_stage and 'data-gain-step="1"' in try_stage
    assert re.search(r"data-gain-value[^>]*>&mdash;<", try_stage)


def test_the_gain_stepper_buttons_are_full_touch_targets():
    rule = _css_rule(".gain-meter .gain-meter__btn")
    assert re.search(r"width:\s*72px", rule) and re.search(r"height:\s*72px", rule)


def test_a_lesson_without_the_gain_panel_has_no_gain_meter():
    # The intro fixture declares only the ppm panel, so its instrument stage draws no gain meter.
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "gain-meter" not in html


def _decode_intro_lesson():
    """An intro lesson whose instrument is the rtl_433 decoder (M10's), tuned to the ISM band."""
    return parse_lesson({
        "id": 10, "slug": "fsk", "title": "The Carrier That Shifts", "type": "intro",
        "concept": "FSK rides two frequencies you read with a decoder, not the eye",
        "panels": ["decode"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 433_920_000, "span_hz": 600_000},
        "stages": {"frame": "f", "demo": "DEMO watch the decoder", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_decode_lesson_shows_the_decoder_not_a_waterfall():
    # The decode instrument replaces the waterfall: the panel decode.js fills is there, and no
    # waterfall canvas is drawn on the instrument stage.
    html = _console(lesson=_decode_intro_lesson(), current_stage="demo",
                    tuned_hz=433_920_000, tune_band={"low_hz": 433_620_000,
                                                      "high_hz": 434_220_000,
                                                      "center_hz": 433_920_000,
                                                      "step_hz": 100_000})
    assert "data-decode-panel" in html
    assert "data-decode-list" in html
    assert "rtl_433" in html
    assert "433.920" in html                 # the ISM band it listens on
    assert "canvas class=\"waterfall\"" not in html


def test_a_waterfall_lesson_has_no_decoder_panel():
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "data-decode-panel" not in html


def test_a_decode_lessons_predict_frame_seals_the_decoder():
    # The frozen predict frame on a decode lesson shows the sealed decoder, never a waterfall.
    html = _console(lesson=_decode_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=433_920_000)
    assert "READS HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _lora_intro_lesson():
    """An intro lesson whose instrument is the LoRa radio (M11's), reading meshtasticd."""
    return parse_lesson({
        "id": 11, "slug": "lora", "title": "Below the Noise Floor", "type": "intro",
        "concept": "LoRa's chirp spreads a signal so it decodes below the noise floor",
        "panels": ["lora"], "hardware": ["lora"],
        "stages": {"frame": "f", "demo": "DEMO watch a packet land", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_lora_lesson_shows_the_lora_panel_not_a_waterfall():
    html = _console(lesson=_lora_intro_lesson(), current_stage="demo")
    assert "data-lora-panel" in html
    assert "data-lora-list" in html
    assert "meshtastic" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-decode-panel" not in html


def test_a_lora_lessons_predict_frame_seals_the_lora_panel():
    html = _console(lesson=_lora_intro_lesson(), current_stage="predict",
                    prediction_committed=False)
    assert "PACKETS HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _rds_intro_lesson():
    """An intro lesson whose instrument is the RDS decoder (M12's), tuned to an FM station."""
    return parse_lesson({
        "id": 12, "slug": "rds", "title": "The Hidden Text", "type": "intro",
        "concept": "RDS rides data on a subcarrier the waterfall never shows",
        "panels": ["rds"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 96_000_000, "span_hz": 400_000},
        "stages": {"frame": "f", "demo": "DEMO watch the text appear", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_an_rds_lesson_shows_the_waterfall_beside_the_station_card():
    html = _console(lesson=_rds_intro_lesson(), current_stage="demo", tuned_hz=96_000_000)
    assert "data-rds-panel" in html
    assert "data-rds-ps" in html
    assert "redsea" in html
    assert "96.0" in html                    # the FM station it decodes
    assert "data-rds-waterfall" in html
    assert "data-rds-mode-toggle" in html
    assert "canvas class=\"waterfall\"" in html


def test_an_rds_lessons_predict_frame_seals_the_station():
    html = _console(lesson=_rds_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=96_000_000)
    assert "STATION DATA HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _adsb_intro_lesson(lesson_id=13):
    """An intro lesson whose instrument is the ADS-B radar (M13's), on 1090 MHz."""
    return parse_lesson({
        "id": lesson_id, "slug": "adsb", "title": "The Sky Talks", "type": "intro",
        "concept": "aircraft broadcast their identity and position in the clear on 1090 MHz",
        "panels": ["adsb"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 1_090_000_000, "span_hz": 2_000_000},
        "stages": {"frame": "f", "demo": "DEMO watch a contact appear", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_an_adsb_lesson_shows_the_radar_scope_not_a_waterfall():
    html = _console(lesson=_adsb_intro_lesson(40), current_stage="demo", tuned_hz=1_090_000_000)
    assert "data-adsb-panel" in html
    assert "data-adsb-dots" in html
    assert "dump1090" in html
    assert "1090" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-rds-panel" not in html


def test_an_adsb_lessons_predict_frame_seals_the_scope():
    html = _console(lesson=_adsb_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=1_090_000_000)
    assert "SKY HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _aprs_intro_lesson():
    """An intro lesson whose instrument is the APRS decoder (M14's), on the 2m packet channel."""
    return parse_lesson({
        "id": 14, "slug": "aprs", "title": "The Return Address", "type": "intro",
        "concept": "APRS rides AX.25: a framed packet with a callsign, path and position",
        "panels": ["aprs"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 144_390_000, "span_hz": 200_000},
        "stages": {"frame": "f", "demo": "DEMO watch the roster fill", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_an_aprs_lesson_shows_the_roster_not_a_waterfall():
    html = _console(lesson=_aprs_intro_lesson(), current_stage="demo", tuned_hz=144_390_000)
    assert "data-aprs-panel" in html
    assert "data-aprs-list" in html
    assert "multimon-ng" in html
    assert "144.390" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-adsb-panel" not in html


def test_an_aprs_lessons_predict_frame_seals_the_roster():
    html = _console(lesson=_aprs_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=144_390_000)
    assert "ROSTER HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _pocsag_intro_lesson():
    """An intro lesson whose instrument is the POCSAG decoder (M15's), on the pager band."""
    return parse_lesson({
        "id": 15, "slug": "pocsag", "title": "Not Meant for You", "type": "intro",
        "concept": "POCSAG sends pager messages in the clear, addressed to one cap code",
        "panels": ["pocsag"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 929_612_500, "span_hz": 200_000},
        "stages": {"frame": "f", "demo": "DEMO watch the pages arrive", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_pocsag_lesson_shows_the_page_log_not_a_waterfall():
    html = _console(lesson=_pocsag_intro_lesson(), current_stage="demo", tuned_hz=929_612_500)
    assert "data-pocsag-panel" in html
    assert "data-pocsag-list" in html
    assert "multimon-ng" in html
    assert "929.6125" in html
    # MC's call for M15: framing live, text hidden; the instrument says so on its dial.
    assert "text withheld" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-aprs-panel" not in html


def test_a_pocsag_lessons_predict_frame_seals_the_log():
    html = _console(lesson=_pocsag_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=929_612_500)
    assert "PAGES HIDDEN" in html
    assert "POCSAG on 929.6125 MHz" in html
    assert "waterfall-wrap--frozen" not in html


def _sstv_intro_lesson(lesson_id=25):
    """An intro lesson whose instrument is the SSTV decoder (M25's), on the ISS downlink."""
    return parse_lesson({
        "id": lesson_id, "slug": "sstv", "title": "A Picture in the Air", "type": "intro",
        "concept": "SSTV paints a picture in pitch",
        "panels": ["sstv"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 437_550_000, "span_hz": 200_000},
        "stages": {"frame": "f", "demo": "d", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_an_sstv_lesson_names_the_frequency_its_pack_tunes():
    # The ISS SSTV downlink moved to 437.550 MHz in 2026; the dial and the waiting note read the
    # pack's band rather than a frequency baked into the template.
    demo = _console(lesson=_sstv_intro_lesson(40), current_stage="demo", tuned_hz=437_550_000)
    assert "data-sstv-panel" in demo
    assert "437.550" in demo
    assert "145.8" not in demo
    sealed = _console(lesson=_sstv_intro_lesson(40), current_stage="predict",
                      prediction_committed=False, tuned_hz=437_550_000)
    assert "SSTV on 437.550 MHz" in sealed


def _acars_intro_lesson():
    """An intro lesson whose instrument is the ACARS decoder (M16's), on the VHF ACARS channel."""
    return parse_lesson({
        "id": 16, "slug": "acars", "title": "What the Aircraft Says", "type": "intro",
        "concept": "ACARS is the airlines' VHF text link: typed messages, mostly in the clear",
        "panels": ["acars"], "hardware": ["rtl-sdr"],
        "tune": {"center_hz": 131_550_000, "span_hz": 200_000},
        "stages": {"frame": "f", "demo": "DEMO watch the messages arrive", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_an_acars_lesson_shows_the_message_log_not_a_waterfall():
    html = _console(lesson=_acars_intro_lesson(), current_stage="demo", tuned_hz=131_550_000)
    assert "data-acars-panel" in html
    assert "data-acars-list" in html
    assert "acarsdec" in html
    assert "131.550" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-pocsag-panel" not in html


def test_an_acars_lessons_predict_frame_seals_the_log():
    html = _console(lesson=_acars_intro_lesson(), current_stage="predict",
                    prediction_committed=False, tuned_hz=131_550_000)
    assert "MESSAGES HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _flock_intro_lesson():
    """An intro lesson whose instrument is the Flock detector (M18's), on wlan1 monitor mode."""
    return parse_lesson({
        "id": 18, "slug": "flock-detector", "title": "The Camera's Fingerprint", "type": "intro",
        "concept": "A Flock ALPR camera leaks a WiFi fingerprint; a monitor radio recognises it",
        "panels": ["flock"], "hardware": ["wifi-monitor"],
        "stages": {"frame": "f", "demo": "DEMO watch the detections arrive", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_flock_lesson_shows_the_detections_list_not_a_waterfall():
    html = _console(lesson=_flock_intro_lesson(), current_stage="demo")
    assert "data-flock-panel" in html
    assert "data-flock-list" in html
    assert "Flock detector" in html
    assert "canvas class=\"waterfall\"" not in html
    assert "data-acars-panel" not in html


def test_a_flock_lessons_predict_frame_seals_the_list():
    html = _console(lesson=_flock_intro_lesson(), current_stage="predict",
                    prediction_committed=False)
    assert "DEVICES HIDDEN" in html
    assert "waterfall-wrap--frozen" not in html


def _flipper_intro_lesson():
    """An intro lesson whose instrument is the attached Flipper (M29's), read over its USB CLI."""
    return parse_lesson({
        "id": 29, "slug": "meet-flipper", "title": "Meet the Flipper", "type": "intro",
        "concept": "plugged into the nomad the Flipper gains a bench, not radios",
        "panels": ["flipper"], "hardware": ["flipper"],
        "stages": {"frame": "f", "demo": "DEMO watch the device answer", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_flipper_lesson_shows_the_device_panel_not_a_waterfall():
    html = _console(lesson=_flipper_intro_lesson(), current_stage="demo")
    demo = _section(html, "demo")
    assert "data-flipper-panel" in demo
    assert "canvas class=\"waterfall\"" not in html
    # The honest states every panel has: a badge that is not LIVE until the device answers, the
    # device card hidden, and the empty line at the readable size, never a device line up front.
    assert re.search(r"data-flipper-badge[^>]*>CHECKING<", demo)
    assert re.search(r"<div[^>]*data-flipper-card[^>]*\shidden", demo)
    assert re.search(r'class="decoder__empty" data-flipper-empty', demo)
    # Back a step rides the fixed dial beside Next, as on every other panel's stages.
    assert 'data-nav="prev"' in demo and 'data-nav="next"' in demo


def test_a_flipper_lessons_predict_frame_seals_the_device():
    html = _console(lesson=_flipper_intro_lesson(), current_stage="predict",
                    prediction_committed=False)
    assert "DEVICE HIDDEN" in html
    assert "data-flipper-panel" not in _section(html, "predict")
    assert "waterfall-wrap--frozen" not in html


def test_the_flipper_panel_is_the_shared_macro_not_lesson_markup():
    # The rack draws the same panel a lesson does, so its markup lives once, in _panels.html.
    assert "{% macro flipper() %}" in (TEMPLATES_DIR / "_panels.html").read_text()
    console = (TEMPLATES_DIR / "console.html").read_text()
    assert "{{ panels.flipper() }}" in console
    assert "data-flipper-panel" not in console


def test_the_flipper_device_card_reads_at_the_body_text_floor():
    for selector in (".flipper__line", ".flipper__radio"):
        assert _font_px(_css_rule(selector)) >= 18, selector
    # The card is a flex column, which would beat the UA [hidden] rule and show an empty card.
    assert "display: none" in _css_rule(".flipper[hidden]")


def _provenance_lesson():
    """An intro lesson that declares the provenance panel (M3's, deaf-vs-empty)."""
    return parse_lesson({
        "id": 3, "slug": "baseline", "title": "Know Your Instrument", "type": "intro",
        "concept": "a deaf radio looks like a quiet band; only a baseline catches it",
        "panels": ["provenance"], "hardware": ["rtlsdr"],
        "stages": {"frame": "f", "demo": "DEMO watch the baseline", "try": "t",
                   "predict": "p", "observe": "o", "explain": "e"},
    })


def test_a_provenance_lesson_shows_the_provenance_panel():
    html = _console(lesson=_provenance_lesson(), current_stage="demo")
    assert "prov-panel" in html
    assert "data-prov-verdict" in html and "Capture baseline" in html


def test_a_lesson_without_provenance_has_no_provenance_panel():
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "prov-panel" not in html


def test_a_ppm_lesson_shows_the_ppm_panel():
    # The intro fixture declares the ppm panel (M4's), so its instrument stage draws it.
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "ppm-panel" in html
    assert "Measure ppm" in html and "data-ppm-measure" in html


def test_a_lesson_without_ppm_has_no_ppm_panel():
    # The gain fixture declares only the gain panel, so there is no ppm panel on its stages.
    html = _console(lesson=_gain_intro_lesson(), current_stage="demo")
    assert "ppm-panel" not in html


# --- per-lesson tune band -----------------------------------------------------


def _tuned_lesson():
    """A hardware consolidation lesson that declares its own band (OOK at 433.92 MHz)."""
    return parse_lesson({
        "id": 9, "slug": "ook", "title": "On-Off Keying",
        "concept": "a carrier switched fully on and off is the simplest code of all",
        "hardware": ["rtlsdr"],
        "tune": {"center_hz": 433_920_000, "span_hz": 2_000_000, "step_hz": 20_000},
        "stages": {
            "predict": "Does the carrier vanish between pulses, or just dim?",
            "operate": "OP tune to the band and key the remote",
            "observe": "OB the line blinks fully out between pulses",
            "explain": "EX that full on/off is on-off keying",
        },
    })


def test_a_tuned_lesson_points_the_instrument_dial_at_its_band():
    lesson = _tuned_lesson()
    html = _console(lesson=lesson, current_stage="operate", prediction_committed=True,
                    tuned_hz=lesson.tune["center_hz"], step_hz=lesson.tune["step_hz"],
                    tune_band=lesson.tune)
    assert "433.920" in html                       # the dial reads the band centre
    assert "20 kHz" in html                         # the pack's finer tune step
    # The live waterfall carries the band edges so the console can retune the sweep to it.
    assert 'data-tune-low="432920000"' in html
    assert 'data-tune-high="434920000"' in html


def test_an_untuned_lesson_carries_no_band_to_retune_to():
    # The FM-band lessons declare no band; the console must emit no retune edges for them.
    html = _console(lesson=_consolidation_lesson(), current_stage="operate",
                    prediction_committed=True)
    assert "data-tune-low" not in html


def _live_instrument(html):
    """The live (operate) instrument's markup: its waterfall wrap and tune strip."""
    return re.search(r'<section class="stage-panel[^"]*" data-stage="operate".*?'
                     r'<div class="instrument(?: instrument--gain)?">(.*?)'
                     r'<div class="scroll-frame">\s*<div class="stage-panel__body">', html,
                     re.S).group(1)


def test_a_tuned_lesson_names_its_bin_size_and_step_for_the_live_tune():
    lesson = parse_lesson({
        "id": 6, "slug": "res", "title": "Res", "concept": "c", "hardware": ["rtlsdr"],
        "tune": {"center_hz": 1_090_000_000, "span_hz": 2_000_000, "step_hz": 1_000_000,
                 "bin_hz": 31_250},
        "stages": {"predict": "p", "operate": "o", "observe": "ob", "explain": "e"},
    })
    html = _live_instrument(_console(
        lesson=lesson, current_stage="operate", prediction_committed=True,
        tuned_hz=lesson.tune["center_hz"], step_hz=lesson.tune["step_hz"],
        tune_band=lesson.tune))
    assert 'data-tune-bin="31250"' in html
    assert 'data-step-hz="1000000"' in html


def test_the_tune_strip_steps_by_the_default_when_a_lesson_names_none():
    html = _live_instrument(_console(lesson=_consolidation_lesson(), current_stage="operate",
                                     prediction_committed=True))
    assert 'data-step-hz="100000"' in html
    assert "data-tune-bin" not in html


def test_the_dial_is_not_shown_as_tuned_until_the_radio_confirms_it():
    # The readout only reads as tuned once the server has confirmed a span; until then it is the
    # lesson's target, marked pending, so a dead radio never looks tuned.
    html = _live_instrument(_console(current_stage="operate", prediction_committed=True))
    assert "tune__freq--pending" in html


def test_the_instrument_axis_never_labels_a_span_nobody_tuned():
    # The default sweep is 88-108 MHz; an axis drawn as dial +/- 1.3 MHz labelled a span that was
    # never swept. Until the radio reports its span the axis carries no numbers.
    html = _live_instrument(_console(lesson=_consolidation_lesson(), current_stage="operate",
                                     prediction_committed=True))
    axis = re.search(r'class="waterfall__axis"[^>]*>(.*?)</div>', html, re.S).group(1)
    assert not re.search(r"\d", axis)


def test_a_tuned_lesson_axis_starts_on_its_own_band_edges():
    lesson = _tuned_lesson()
    html = _live_instrument(_console(
        lesson=lesson, current_stage="operate", prediction_committed=True,
        tuned_hz=lesson.tune["center_hz"], step_hz=lesson.tune["step_hz"],
        tune_band=lesson.tune))
    axis = re.search(r'class="waterfall__axis"[^>]*>(.*?)</div>', html, re.S).group(1)
    assert "432.9" in axis and "434.9" in axis


# --- the home / tile screen ---------------------------------------------------


def test_home_renders_unit_tiles_with_the_status_bar():
    html = _render(
        "home.html",
        **_status(title="SIGINT 101", back_href="/", back_label="Home"),
        tiles=UNITS,
    )
    assert "statusbar" in html
    assert "tile" in html
    for unit in UNITS:
        assert unit["name"] in html
        assert unit["code"] in html


def test_home_tiles_show_lesson_progress():
    html = _render("home.html", **_status(), tiles=UNITS)
    # "1/4" style progress for the active unit.
    assert "1/4" in html


EXAM_TILE_GLYPH = "M12 3l9 9-9 9-9-9z"
OPS_TILE_GLYPH = "M3 20V11M8 20V5M13 20v-8M18 20V8M2 20h20"


def _grid_tiles(html):
    """The tiles of the page's .tiles grid, in order, each as (opening tag, inner markup)."""
    start = re.search(r'<div class="tiles(?: [^"]*)?"[^>]*>', html)
    assert start, "the page has a .tiles grid"
    depth = 1
    for tag in re.finditer(r"<(/?)div\b[^>]*>", html[start.end():]):
        depth += -1 if tag.group(1) else 1
        if not depth:
            grid = html[start.end():start.end() + tag.start()]
            return re.findall(r"(<a\b[^>]*>)(.*?)</a>", grid, re.S)
    raise AssertionError("the .tiles grid is never closed")


def _tile_words(inner, part):
    """The words a learner reads in a tile's tile__<part> element, or None without one."""
    found = re.search(rf'<(\w+) class="tile__{part}">(.*?)</\1>', inner, re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", "", found.group(2))).split()) if found else None


@pytest.mark.parametrize("exam_disabled, exam_sub", [
    pytest.param(False, "Technician study", id="trainer-on"),
    pytest.param(True, "Trainer disabled", id="trainer-refused"),
])
def test_home_ends_its_tile_grid_with_the_exam_then_the_operator_tile(exam_disabled, exam_sub):
    # The owner's note [22] replaces the 2026-11-02 call ("Bars side by side"): Licence exam and
    # Operator mode are the last two tiles of the home grid, coded EXAM and OPS, each with its own
    # glyph and its subtitle where a unit's progress bar goes. The route's tile list holds only the
    # units (rendered here as UNITS), so the two tiles come from the templates.
    html = _render("home.html", **_status(), tiles=UNITS, exam_disabled=exam_disabled)
    tiles = _grid_tiles(html)
    hrefs = [re.search(r'\bhref="([^"]*)"', tag).group(1) for tag, _ in tiles]
    assert hrefs == [unit["href"] for unit in UNITS] + ["/exam", "/operate"]
    (exam_tag, exam_tile), (ops_tag, ops_tile) = tiles[-2:]
    assert exam_tag == '<a class="tile tile--track" href="/exam">'
    assert ops_tag == '<a class="tile tile--track" href="/operate">'
    for inner, code, name, sub, glyph in (
        (exam_tile, "EXAM", "License exam", exam_sub, EXAM_TILE_GLYPH),
        (ops_tile, "OPS", "Operator mode", "The radios, no script", OPS_TILE_GLYPH),
    ):
        assert _tile_words(inner, "code") == code
        assert _tile_words(inner, "name") == name
        assert _tile_words(inner, "sub") == sub
        assert re.search(r'<svg class="tile__glyph"[^>]*>\s*<path d="' + re.escape(glyph) + '"',
                         inner), f"the {code} tile keeps its glyph"
        # A unit tile's order, with the subtitle in the progress bar's place.
        order = [inner.index(f"tile__{part}") for part in ("code", "glyph", "name", "sub")]
        assert order == sorted(order)
        assert "tile__bar" not in inner


def test_the_track_tiles_replace_the_home_tracks_row_and_stay_off_unit_pages():
    html = _render("home.html", **_status(), tiles=UNITS)
    assert "home-tracks" not in html and "exam-cta" not in html
    assert _rule_heads_naming(".home-tracks") == []
    # Unit pages share the tile grid; the two tracks are home's alone.
    lessons = [{"code": "L1", "name": "Gain and SNR", "glyph": "waterfall", "href": "/lesson/1",
                "lessons_total": 1, "lessons_done": 0, "status": "active"}]
    unit = _render("unit.html", **_status(), unit={"title": "Instrument"}, tiles=lessons)
    hrefs = [re.search(r'\bhref="([^"]*)"', tag).group(1) for tag, _ in _grid_tiles(unit)]
    assert hrefs == ["/lesson/1"]
    assert "tile--track" not in unit
    assert 'href="/exam"' not in unit and 'href="/operate"' not in unit


def test_base_console_and_home_templates_render_with_canvas_or_statusbar():
    for html in (_render("base.html", **_status()), _console(),
                 _render("home.html", **_status(), tiles=UNITS)):
        assert "<canvas" in html or "statusbar" in html


# --- scored practice exam (sim card + results) --------------------------------


def _exam_ctx(**over):
    ctx = _status()
    ctx.update(over)
    return ctx


def test_exam_sim_card_shows_progress_and_running_score():
    q = exam.load_pool().get("T1A01")
    html = _render("exam_sim.html", **_exam_ctx(
        title="Practice Exam", back_href="/exam", back_label="Exam",
        question=q, reviewed=False, position=3, total=35, score=2, answered=2, pass_mark=26))
    assert "Question 3 of 35" in html
    assert "2 right of 2 answered" in html
    assert html.count('name="choice"') == 4
    assert "/api/exam/sim/answer" in html
    assert "exam-reveal" not in html          # commit-before-reveal on the sim too


@pytest.mark.parametrize("skipped, score_line", [
    pytest.param(0, "2 right of 2 answered · pass 26", id="no-skips"),
    pytest.param(1, "2 right of 2 answered · pass 26 · 1 skipped", id="one-skipped"),
])
def test_exam_sim_reads_the_count_and_the_score_in_one_eyebrow_row(skipped, score_line):
    # D11: one eyebrow row opens the card, the question count on the left and the running score
    # on the right, in place of the separate "Score so far" row, so the choices get its height.
    q = exam.load_pool().get("T1A01")
    html = _render("exam_sim.html", **_exam_ctx(
        title="Practice Exam", back_href="/exam", back_label="Exam", question=q, reviewed=False,
        position=3, total=35, score=2, answered=2, pass_mark=26, skipped=skipped,
        can_skip=bool(skipped)))
    row = re.search(
        r'<div class="exam__body">\s*<div class="exam-sim__head">\s*'
        r'<div class="stage-panel__eyebrow">([^<]*)</div>\s*'
        r'<(div|span) class="exam-sim__score">(.*?)</\2>\s*</div>', html, re.S)
    assert row, "the card opens on one .exam-sim__head row: the eyebrow, then the score"
    assert " ".join(unescape(row[1]).split()) == "PRACTICE EXAM · Question 3 of 35"
    assert " ".join(unescape(row[3]).split()) == score_line
    assert html.count("exam-sim__score") == 1
    assert "Score so far" not in html and "pass at 26/35" not in html


def test_exam_sim_eyebrow_row_sets_the_score_at_13px_and_the_choices_at_18px():
    # The score takes the eyebrow's 13 px, count left and score right; the choice labels go from
    # the predict chips' 19 px to 18 px.
    assert _css_decl(".exam-sim__head", "display") == "flex"
    assert _css_decl(".exam-sim__head", "justify-content") == "space-between"
    assert _css_decl(".stage-panel__eyebrow", "font-size") == "13px"
    assert _css_decl(".exam-sim__score", "font-size") == "13px"
    assert _css_decl(".exam-chip .predict-chip__label", "font-size") == "18px"


def test_exam_sim_review_reveals_the_answer_and_points_to_results_on_the_last():
    q = exam.load_pool().get("T1A01")
    html = _render("exam_sim.html", **_exam_ctx(
        title="Practice Exam", back_href="/exam", back_label="Exam",
        question=q, reviewed=True, chosen=q.answer, correct=True,
        position=35, total=35, score=34, answered=35, pass_mark=26,
        next_href="/exam/sim/results", last=True))
    assert "exam-chip--correct" in html
    assert 'href="/exam/sim/results"' in html
    assert "See results" in html


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
def test_a_figure_question_shows_its_diagram_behind_a_tap(template):
    # T6C02 refers to Figure T-1: the card offers a tap that opens the real diagram full-screen
    # (no JavaScript: a :target overlay), and never the old "not shown here yet" apology.
    q = exam.load_pool().get("T6C02")
    html = _render(template, **_exam_ctx(
        title="Exam", back_href="/", back_label="Home", question=q, reviewed=False,
        position=1, total=35, score=0, answered=0, pass_mark=26))
    assert 'href="#figure-T-1"' in html
    assert 'id="figure-T-1"' in html
    assert 'src="/static/exam/T-1.jpg"' in html
    assert "not shown here yet" not in html


def _pinned(html, button):
    """True when `button` sits in the exam's pinned footer, after the scrolling body that holds
    the question and the chips — so a long question can never push it off the 800x480 screen."""
    body = html.index('class="exam__body"')
    foot = html.index('class="exam__foot')
    return body < html.index('class="exam__question"') < foot and html.index(button) > foot


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
def test_exam_card_pins_commit_below_a_scrolling_body(template):
    q = exam.load_pool().get("T1D01")
    html = _render(template, **_exam_ctx(
        title="Exam", back_href="/", back_label="Home", question=q, reviewed=False,
        position=1, total=35, score=0, answered=0, pass_mark=26))
    assert _pinned(html, "Commit answer")
    assert html.index('name="choice"') < html.index('class="exam__foot')
    # Commit lives outside the form's markup, so it names the form it submits.
    assert 'form="exam-answer"' in html and 'id="exam-answer"' in html


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
def test_exam_review_pins_next_below_a_scrolling_body(template):
    q = exam.load_pool().get("T1D01")
    html = _render(template, **_exam_ctx(
        title="Exam", back_href="/", back_label="Home", question=q, reviewed=True,
        chosen="A", correct=False, position=1, total=35, score=0, answered=1, pass_mark=26,
        next_href="/exam/sim", last=False))
    assert _pinned(html, "exam-reveal")
    assert 'class="exam__question"' in html          # the question is never dropped on review


def test_exam_study_card_offers_the_practice_exam_from_its_footer():
    q = exam.load_pool().get("T1A01")
    html = _render("exam.html", **_exam_ctx(
        title="Exam", back_href="/", back_label="Home", question=q, reviewed=False))
    assert _pinned(html, 'href="/exam/sim"')


def test_exam_sim_card_offers_skip_while_another_question_waits():
    q = exam.load_pool().get("T1A01")
    html = _render("exam_sim.html", **_exam_ctx(
        title="Practice Exam", back_href="/exam", back_label="Exam", question=q, reviewed=False,
        position=4, total=35, score=1, answered=2, pass_mark=26, skipped=1, can_skip=True))
    # Skip submits the same form to the skip endpoint, without needing a choice tapped first.
    assert 'formaction="/api/exam/sim/skip?question_id=T1A01"' in html
    assert "formnovalidate" in html
    assert _pinned(html, ">Skip<")
    assert "1 skipped" in html


def test_exam_sim_card_has_no_skip_on_the_last_question_left():
    q = exam.load_pool().get("T1A01")
    html = _render("exam_sim.html", **_exam_ctx(
        title="Practice Exam", back_href="/exam", back_label="Exam", question=q, reviewed=False,
        position=1, total=35, score=30, answered=34, pass_mark=26, skipped=1, can_skip=False))
    assert "/api/exam/sim/skip" not in html


def test_a_question_without_a_figure_offers_no_diagram():
    q = exam.load_pool().get("T1A01")
    html = _render("exam.html", **_exam_ctx(
        title="Exam", back_href="/", back_label="Home", question=q, reviewed=False))
    assert "exam-figure" not in html


def test_exam_results_shows_verdict_passline_and_subelement_breakdown():
    result = exam.ExamResult(total=35, correct=30, passed=True, detail=())
    breakdown = [{"subelement": "T1", "correct": 6, "total": 6},
                 {"subelement": "T5", "correct": 2, "total": 4}]
    html = _render("exam_results.html", **_exam_ctx(
        title="Practice Exam", back_href="/", back_label="Home",
        result=result, pass_mark=26, total=35, pct=86, pass_pct=74, breakdown=breakdown))
    assert "exam-results--pass" in html and "PASS" in html
    assert "30 of 35 correct" in html
    assert "Pass mark: 26 of 35 (74%)" in html
    assert "By topic" in html
    assert "By subelement" not in html
    assert "T1" in html and "6/6" in html
    assert "exam-results__row--weak" in html      # T5 was 2/4, flagged for study


def test_exam_results_not_passed_reads_not_yet():
    result = exam.ExamResult(total=35, correct=20, passed=False, detail=())
    html = _render("exam_results.html", **_exam_ctx(
        title="Practice Exam", back_href="/", back_label="Home",
        result=result, pass_mark=26, total=35, pct=57, pass_pct=74, breakdown=[]))
    assert "exam-results--fail" in html
    assert "NOT YET" in html


def test_exam_results_eyebrow_gets_its_emblem_only_from_css():
    result = exam.ExamResult(total=exam.EXAM_SIZE, correct=30, passed=True, detail=())
    html = _render("exam_results.html", **_exam_ctx(
        title="Practice Exam", back_href="/", back_label="Home", result=result,
        pass_mark=exam.PASS_MARK, total=exam.EXAM_SIZE, pct=round(100 * 30 / exam.EXAM_SIZE),
        pass_pct=round(100 * exam.PASS_MARK / exam.EXAM_SIZE), breakdown=[]))
    eyebrow = re.search(r'<div class="stage-panel__eyebrow">([^<]*)</div>', html)
    assert eyebrow, "exam results eyebrow missing"
    assert _css_decl(".stage-panel__eyebrow::before", "content") == r'"\262D "'
    assert unescape(eyebrow[1]).strip() == "PRACTICE EXAM · RESULTS", eyebrow[1]


def test_capstone_start_sits_after_the_rack_link(tmp_path):
    app = create_app(
        pack_dir=PACK_DIR, data_dir=tmp_path, list_devices=lambda: (),
        probe=lambda: RadioProbe(False, "lsusb", "template test"),
        power_notice_path=tmp_path / "power-notice",
    )
    with TestClient(app) as client:
        unit = client.get("/unit/4/solo")
        capstone = client.get("/capstone")
    assert unit.status_code == capstone.status_code == 200

    row = r'<div class="solo-hunt__row">\s*<div class="solo-hunt__status">.*?</div>(.*?)</div>'
    rack = r'<a\b[^>]*\bdata-solo-rack\b[^>]*>Open the rack</a>'
    start = r'<button\b[^>]*\bdata-solo-start\b[^>]*>Start</button>'
    unit_row = re.search(row, unit.text, re.S)
    assert unit_row and re.fullmatch(start, unit_row[1].strip()), "unit Start row changed"
    assert re.search(r'<div class="solo-hunt__actions">\s*' + rack + r'\s*</div>', unit.text)
    capstone_row = re.search(row, capstone.text, re.S)
    assert capstone_row, "Capstone hunt row missing"
    assert re.fullmatch(rack + r"\s*" + start, capstone_row[1].strip()), capstone_row[1].strip()


# --- opted-in lesson decoder panels in a refusal --------------------------------
# A refusal's end (the cause, the remedy, the countdown) is what a learner acts on, and a long
# refusal runs past the two lines the fixed 124 px panel holds. In a lesson, panels that opt into
# .decoder--fits-refusal grow for a refusal up to a cap of lines and scroll past them. These read
# the stylesheet and templates; the render at 800x480 is what proves the layout.

DECODER_PANEL_JS = TEMPLATES_DIR.parent / "static" / "decoder-panel.js"
PANELS_HTML = TEMPLATES_DIR / "_panels.html"
FITS_REFUSAL = "decoder--fits-refusal"
REFUSAL_RULE_PREFIX = ".stage-panel--instrument .instrument > .decoder--fits-refusal:has("
REFUSAL_HIDE_SELECTOR = (
    ".decoder:has(> .decoder__head > :is(.decoder__status--empty, .decoder__status--stopped)) "
    "> :not(.decoder__head, .decoder__empty)"
)
OPTED_IN_PANEL_MACROS = frozenset({
    "flock", "decode", "rds", "aprs", "pocsag", "acars", "ais", "dmr", "apt", "sstv", "flipper",
    "survey", "rayhunter",
})
OPTED_OUT_PANEL_MACROS = frozenset({"adsb", "lora"})
# The lines of message the fixed panel shows when no rule lets it grow (measured at 800x480).
FIXED_PANEL_MESSAGE_LINES = 2
# The panel head's height at 800x480 (title, 13 px badge, padding, rule), measured in the render
# (41.84375 px in Chromium): not one CSS value, so it is held here and pinned to the badge size
# below. 124 px less the 6 px border, this head, the message's 20 px padding and two 26.1 px lines
# leaves 3.96 px a third line does not fit.
DECODER_HEAD_PX = 41.84
DECODER_BADGE_FONT_SIZE = "13px"
# The lowest the lesson's Prev and Next keys may sit while a four-line refusal grows the panel:
# 416.24 px by exact CSS arithmetic (416.22 px rendered in Chromium due to Blink 1/64 px line-height
# rounding on 18 * 1.45).
KEYS_BOTTOM_LIMIT_PX = 416.24
SCREEN_HEIGHT_PX = 480
CONSOLE_HTML = TEMPLATES_DIR / "console.html"


def _css_rules(css=None):
    """Every top-level (selector, body) in app.css whose selector is on one line."""
    css = APP_CSS.read_text() if css is None else css
    return re.findall(r"\n([^\n{}]+) \{([^{}]*)\}", css)


def _css_decl(selector, prop, css=None):
    """The value of `prop` in any top-level rule for exactly this selector, else None."""
    for sel, body in _css_rules(css):
        if sel == selector:
            m = re.search(r"(?:^|[;\s])" + re.escape(prop) + r":\s*([^;]+);", body)
            if m:
                return m.group(1).strip()
    return None


def test_lora_send_key_draws_as_primary():
    expected = {
        (".tune-btn.btn--primary", "background"): "var(--accent)",
        (".tune-btn.btn--primary", "color"): "var(--accent-ink)",
        (".tune-btn.btn--primary", "border-color"): "var(--accent)",
        (".tune-btn.btn--primary::after", "content"): "none",
    }
    assert {key: _css_decl(*key) for key in expected} == expected


def test_link_buttons_have_no_underline():
    selectors = (".btn", ".btn-back")
    assert {s: _css_decl(s, "text-decoration") for s in selectors} == dict.fromkeys(
        selectors, "none"
    )


def test_no_clip_bench_badge_border_uses_a_defined_token():
    selector = ".bench-mark--no_clip"
    css = APP_CSS.read_text()
    tokens = set(re.findall(r"var\(\s*(--[\w-]+)", _css_rule(selector)))
    defined = set(re.findall(r"(?:^|[;{])\s*(--[\w-]+)\s*:", css, re.M))
    assert (_css_decl(selector, "border", css), tokens - defined) == (
        "2px dotted var(--border-strong)", set()
    )


def _px(value):
    return float(re.fullmatch(r"([\d.]+)px", value.split()[0]).group(1))


def _refusal_rules(css=None):
    """The lesson Flock panel's refusal rules: (panel rule, message rule), each (selector, body)
    or None."""
    panel = message = None
    for sel, body in _css_rules(css):
        if FITS_REFUSAL not in sel:
            continue
        if sel.endswith("> .decoder__empty"):
            message = (sel, body)
        else:
            panel = (sel, body)
    return panel, message


def _rule_heads_naming(name, css=None):
    """(selector list, depth) for every rule in app.css whose selector names `name`, nested or
    not. Comments and strings are blanked first, then braces are counted; depth 0 is top level."""
    css = APP_CSS.read_text() if css is None else css
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    css = re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", '""', css)
    found, depth, start = [], 0, 0
    for i, ch in enumerate(css):
        if ch == "{":
            head = " ".join(css[start:i].split())
            if name in head:
                found.append((head, depth))
            depth, start = depth + 1, i + 1
        elif ch in "};":
            depth, start = depth - (ch == "}"), i + 1
    return found


def _selectors(head):
    """A selector list split at its top-level commas (not those inside :is(...) or :has(...))."""
    parts, depth, cur = [], 0, ""
    for ch in head:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return parts + [cur.strip()]


def _decls(body):
    """A rule body's declarations as {property: value}, comments dropped. The last declaration
    counts with or without its semicolon (CSS needs none there, and Chrome applies it); a part
    with no colon is kept under its own text, so it can never pass as nothing."""
    decls = {}
    for part in re.sub(r"/\*.*?\*/", " ", body, flags=re.S).split(";"):
        prop, colon, value = part.partition(":")
        if part.strip():
            decls[prop.strip() if colon else part.strip()] = value.strip()
    return decls


def refusal_lines_shown(css=None):
    """How many lines of a refusal lesson 18's Flock panel shows: the cap in its refusal rule, no
    limit (inf) if the panel grows uncapped, or the fixed panel's lines if it does not grow."""
    panel, message = _refusal_rules(css)
    if panel is None or _decls(panel[1]).get("height") != "auto":
        return FIXED_PANEL_MESSAGE_LINES
    cap = message and re.fullmatch(r"calc\((\d+)lh \+ 20px\)",
                                   _decls(message[1]).get("max-height", ""))
    return int(cap.group(1)) if cap else math.inf


def test_only_a_refusal_grows_the_lesson_flock_panel():
    panel, message = _refusal_rules()
    assert panel is not None and message is not None, "no refusal rule for the lesson Flock panel"
    # Lessons only: EVERY rule that names the class, at any depth and in any selector list, is the
    # lesson's refusal rule, so the rack's panel (.rack__panel > .decoder) and explain stay out of
    # it whatever order the rules are in. A rule inside @media or another at-rule fails too.
    heads = _rule_heads_naming(FITS_REFUSAL)
    for head, depth in heads:
        assert depth == 0, f"nested in an at-rule: {head}"
        for sel in _selectors(head):
            assert sel.startswith(REFUSAL_RULE_PREFIX), sel
    assert len(heads) == 2, heads      # the panel rule and the message rule, nothing else
    # Exactly the badges a refusal gets (decoder-panel.js downState), never a live or starting one.
    js = DECODER_PANEL_JS.read_text()
    down = re.search(r"function downState\(.*?\n  \}\n", js, re.S).group(0)
    live = re.search(r"function liveBadge\(.*?\n  \}\n", js, re.S).group(0)
    refusal_badges = set(re.findall(r"decoder__status--[\w-]+", down))
    live_badges = set(re.findall(r"decoder__status(?:--[\w-]+)?", live))
    named = re.search(r":is\(([^)]*)\)", panel[0]).group(1)
    badges = {b.strip().lstrip(".") for b in named.split(",")}
    assert badges == refusal_badges, (badges, refusal_badges)
    assert not badges & live_badges, badges
    # At its size at rest for a short refusal, so only a long one changes anything.
    decls = _decls(panel[1])
    assert decls.get("height") == "auto", panel[1]
    assert decls.get("min-height") == _css_decl(".decoder", "height"), panel[1]
    # Exactly the approved macros opt in, including Rayhunter; adsb (radar) and lora stay out.
    html = PANELS_HTML.read_text()
    macros = dict(re.findall(r"\{% macro (\w+)\([^)]*\) %\}(.*?)\{% endmacro %\}", html, re.S))
    opted_in = set()
    for name, body in macros.items():
        root = re.search(r"<div\b[^>]*>", body)
        if root and re.search(r'class="[^"]*\b' + re.escape(FITS_REFUSAL) + r'\b', root.group(0)):
            opted_in.add(name)
    assert 'rayhunter' in opted_in, 'the Rayhunter panel opts into refusal growth'
    assert opted_in == OPTED_IN_PANEL_MACROS
    assert not (opted_in & OPTED_OUT_PANEL_MACROS)
    assert OPTED_OUT_PANEL_MACROS <= set(macros)


def test_a_grown_refusal_keeps_the_lesson_keys_and_complete_on_screen():
    # Pin the badge size DECODER_HEAD_PX was measured at so a badge change cannot silently pass.
    assert _css_decl(".decoder__status", "font-size") == DECODER_BADGE_FONT_SIZE
    lines = refusal_lines_shown()
    assert lines != math.inf, "the refusal rule lets the panel grow without a cap"
    bar = _px(_css_decl(".app", "--bar-h"))
    rail = _px(_css_decl(".app", "--rail-h"))
    touch = _px(_css_decl(".app", "--touch"))
    pad = _px(_css_decl(".stage-panel", "padding"))
    title = _px(_css_decl(".stage-panel__title", "font-size")) * float(
        _css_decl(".stage-panel__title", "line-height"))
    row_gap = _px(_css_decl(".stage-panel--instrument", "row-gap"))
    gap = _px(_css_decl(".instrument", "gap"))
    panel_h = _px(_css_decl(".decoder", "height"))
    border = 2 * _px(_css_decl(".decoder", "border"))
    msg_pad = 2 * _px(_css_decl(".decoder__empty", "padding"))
    line_height = float(_css_decl("body", "line-height"))
    msg_line = _px(_css_decl(".decoder__empty", "font-size")) * line_height
    narr_line = _px(_css_decl(".stage-panel__body", "font-size")) * line_height
    panel_top = bar + rail + pad + title + row_gap                    # 158 px at 800x480
    band = SCREEN_HEIGHT_PX - pad - panel_top - panel_h - 2 * gap - touch   # the narration: 90
    spare = panel_h - border - DECODER_HEAD_PX - msg_pad - 2 * msg_line
    grown = panel_h if lines <= 2 else panel_h + (msg_line - spare) + (lines - 3) * msg_line
    keys_bottom = panel_top + grown + gap + touch
    assert round(keys_bottom, 2) <= KEYS_BOTTOM_LIMIT_PX, keys_bottom
    assert round(band - (grown - panel_h), 2) >= round(narr_line, 2), "no narration line left"
    # The figure holds only if the refusal rules add nothing but the growth and the cap: a padding
    # or margin there would move the keys without changing the line count above.
    panel, message = _refusal_rules()
    if panel is not None:
        assert _decls(panel[1]) == {"height": "auto",
                                    "min-height": _css_decl(".decoder", "height")}, panel[1]
    if message is not None:
        assert set(_decls(message[1])) == {"max-height", "overflow-y"}, message[1]


# --- lesson 39's Wi-Fi census in the fixed panel ----------------------------------------------
# M39's observe asks the learner to compare channels, so the census has to show more than one row
# at a time in the fixed 124 px panel. Measured at 800x480 before the fix: a 76 px list window and
# 61 px rows (a label line over a summary line), so one row and a sliver were in view.

def _survey_list_classes():
    """The classes on the survey macro's census list."""
    html = PANELS_HTML.read_text()
    body = re.search(r"\{% macro survey\([^)]*\) %\}(.*?)\{% endmacro %\}", html, re.S).group(1)
    ul = re.search(r"<ul\b[^>]*\bdata-survey-list\b[^>]*>", body).group(0)
    return re.search(r'class="([^"]*)"', ul).group(1).split()


def survey_census_rows_in_view(css=None):
    """Whole census rows the lesson's survey list shows at 800x480, by CSS arithmetic: the panel
    less its border and head, over one row's padding, grid lines, row gap and rule."""
    decls = {}
    for sel, body in _css_rules(css):
        if sel == ".decoder__item":
            decls.update(_decls(body))
    for cls in _survey_list_classes():
        for sel, body in _css_rules(css):
            if sel in (f".{cls} > .decoder__item", f".{cls} .decoder__item"):
                decls.update(_decls(body))
    lines = len(re.findall(r'"[^"]*"', decls["grid-template-areas"]))
    pad_y = _px(decls["padding"])
    row_gap = _px(decls.get("row-gap") or decls["gap"])
    line = _px(decls["font-size"]) * float(_css_decl("body", "line-height", css))
    rule = _px(decls["border-bottom"])
    row = 2 * pad_y + lines * line + (lines - 1) * row_gap + rule
    window = (_px(_css_decl(".decoder", "height", css))
              - 2 * _px(_css_decl(".decoder", "border", css)) - DECODER_HEAD_PX)
    return math.floor(window / row)


def test_the_lesson_survey_census_shows_at_least_two_whole_rows():
    # DECODER_HEAD_PX was measured with this badge size; a change to it must re-measure.
    assert _css_decl(".decoder__status", "font-size") == DECODER_BADGE_FONT_SIZE
    assert survey_census_rows_in_view() >= 2


def _census_decls(suffix, css=None):
    """Declarations of every top-level census-list rule whose selector ends with `suffix`."""
    decls = {}
    for sel, body in _css_rules(css):
        for part in _selectors(sel):
            if part.startswith(".decoder__list--census") and part.endswith(suffix):
                decls.update(_decls(body))
    return decls


def test_a_census_row_stays_one_line_whatever_the_ssid_lengths():
    # The row count above holds only while a row is one line. A busy 2.4 GHz channel's SSIDs can
    # run to 32 characters each; the column holds about 54, so a wrapped summary would show one
    # row again. Nothing in a row wraps: the SSID names shrink with an ellipsis, and the "+N",
    # hidden and open counts beside them never shrink. survey.js puts them in these two spans.
    row = _census_decls("> .decoder__item")
    assert row.get("white-space") == "nowrap", row
    read = _census_decls(".decoder__read")
    assert read.get("display") == "flex" and read.get("min-width") == "0", read
    names = _census_decls(".census__names")
    assert names.get("overflow") == "hidden" and names.get("text-overflow") == "ellipsis", names
    assert names.get("min-width") == "0", names
    tail = _census_decls(".census__tail")
    assert tail.get("flex") == "none" or tail.get("flex-shrink") == "0", tail


def test_radar_and_gallery_panels_match_the_refusal_hide_rule():
    # app.css hides every direct child of .decoder except head and empty during a refusal. That is
    # what collapses the gallery frame on apt/sstv and gives the radar its full height on adsb.
    assert _css_decl(REFUSAL_HIDE_SELECTOR, "display") == "none"
    html = PANELS_HTML.read_text()
    macros = dict(re.findall(r"\{% macro (\w+)\([^)]*\) %\}(.*?)\{% endmacro %\}", html, re.S))
    for name, expected_children in (
        ("adsb", ("radar__scope", "radar__count")),
        ("apt", ("gallery__frame",)),
        ("sstv", ("gallery__frame",)),
    ):
        body = macros[name]
        # The root element is a .decoder, and each target child sits at depth 1 inside it.
        root_match = re.search(r'<div class="([^"]*)"', body)
        assert root_match and "decoder" in root_match.group(1).split(), (name, body)
        inner = body[root_match.end():]
        depth = 0
        direct_classes = []
        for tag in re.finditer(r"<(/?)(div|figure|ul|aside|p|section)\b([^>]*)>", inner):
            closing, _elem, attrs = tag.groups()
            if closing:
                depth -= 1
                if depth < 0:
                    break
            else:
                if depth == 0:
                    cls = re.search(r'class="([^"]*)"', attrs)
                    if cls:
                        direct_classes.extend(cls.group(1).split())
                depth += 1
        for child_cls in expected_children:
            assert child_cls in direct_classes, (name, child_cls, direct_classes)
    # Explain holds Complete lesson (468 px, measured in the render, not computed here). What keeps
    # the rules off it is their .stage-panel--instrument prefix (test above) and that console.html
    # gives that class only to the stages in its INSTRUMENT list, which explain is not in.
    html = CONSOLE_HTML.read_text()
    instrument = re.search(r"\{% set INSTRUMENT = \[([^\]]*)\] %\}", html).group(1)
    assert "'explain'" not in instrument, instrument
    gives = re.findall(r"\{% if ([^%]*) %\} stage-panel--instrument\{% endif %\}", html)
    assert gives == [
        "stage in INSTRUMENT and lesson.needs_hardware "
        "and (not screen or screen.kind == 'instrument')"
    ], gives
    picture_sections = re.findall(
        r'<section class="stage-panel stage-panel--instrument '
        r'stage-panel--demo-waterfall" data-stage="\{\{ stage \}\}"',
        html,
    )
    controls_sections = re.findall(
        r'<section class="stage-panel stage-panel--instrument '
        r'stage-panel--controls\b',
        html,
    )
    assert len(picture_sections) == 1
    assert len(controls_sections) == 1
    assert html.count("stage-panel--instrument") == (
        len(gives) + len(picture_sections) + len(controls_sections)
    )


def test_a_refusal_past_the_cap_scrolls_and_is_never_clipped():
    panel, message = _refusal_rules()
    assert panel is not None and message is not None, "no refusal rule for the lesson Flock panel"
    message_decls, panel_decls = _decls(message[1]), _decls(panel[1])
    assert re.fullmatch(r"calc\(\d+lh \+ 20px\)", message_decls.get("max-height", "")), message[1]
    # auto, not scroll: a scroll track on every refusal would look as if something scrolled.
    assert message_decls.get("overflow-y") == "auto", message[1]
    # The panel itself (overflow: hidden at rest) always holds the whole capped box.
    assert not {"max-height", "overflow", "overflow-y"} & set(panel_decls), panel[1]


# --- C24: the Restart sweep key ----------------------------------------------------------------
# The owner's ruling: a Restart sweep key on every live waterfall, shown only while it says
# STALLED (waterfall.js decides), and hidden until then. It rides the waterfall macro, so every
# lesson and rack view that draws a live waterfall carries one per waterfall, and nothing else does.

REAL_PACKS = TEMPLATES_DIR.parent.parent / "lesson_packs"
_OTHER_INSTRUMENTS = ("uses_decoder", "uses_lora", "uses_rds", "uses_adsb", "uses_aprs",
                      "uses_pocsag", "uses_acars", "uses_ais", "uses_dmr", "uses_apt", "uses_sstv",
                      "uses_flock", "uses_rayhunter", "uses_flipper", "uses_survey")
_RESTART_KEY = re.compile(r"<button[^>]*data-wf-restart[^>]*>([^<]*)</button>")


def _check_restart_keys(html, where):
    """One hidden Restart sweep key per live waterfall, between its badge and its reason slot."""
    wraps = re.findall(r'class="waterfall-wrap">(.*?)</div>\s*</div>', html, re.S)
    assert wraps, f"{where}: no live waterfall"
    keys = _RESTART_KEY.findall(html)
    assert len(keys) == len(wraps), f"{where}: {len(keys)} keys for {len(wraps)} waterfalls"
    for wrap in wraps:
        key = _RESTART_KEY.search(wrap)
        assert key, f"{where}: a waterfall without its key"
        assert key.group(1).strip() == "Restart sweep"
        assert " hidden" in key.group(0) and 'type="button"' in key.group(0)
        assert wrap.index("badge") < key.start() < wrap.index("data-wf-reason")


@pytest.mark.slow
def test_every_live_waterfall_carries_one_hidden_restart_sweep_key():
    lessons = load_lessons(REAL_PACKS)
    waterfall_lessons = [lid for lid, lesson in lessons.items() if lesson.needs_hardware
                         and not any(getattr(lesson, flag) for flag in _OTHER_INSTRUMENTS)]
    assert sorted(waterfall_lessons, key=int) == [1, 2, 3, 4, 6, 7, 8, 9, 50, 51, 57, 58, 61]
    for lid, lesson in lessons.items():
        committed = _console(lesson=lesson, prediction_committed=True, current_stage="explain")
        gate = _console(lesson=lesson, current_stage="predict")
        if lid in waterfall_lessons:
            _check_restart_keys(committed, f"lesson {lid}")
            _check_restart_keys(gate, f"lesson {lid} before the commit")
        else:
            assert "data-wf-restart" not in committed + gate, f"lesson {lid}"
    for key in ("waterfall", "clock", "health"):
        html = _render("operate.html", **_status(), instruments=INSTRUMENTS, inst=instrument(key),
                       freq_hz=98_000_000, flock_tool="tcpdump", text_withheld=False)
        _check_restart_keys(html, f"rack {key}")
    for inst in INSTRUMENTS:
        if inst.api != "spectrum":
            html = _render("operate.html", **_status(), instruments=INSTRUMENTS, inst=inst,
                           freq_hz=98_000_000, flock_tool="tcpdump", text_withheld=False)
            assert "data-wf-restart" not in html, f"rack {inst.key}"


def test_the_restart_key_stays_hidden_until_waterfall_js_shows_it():
    # The key is a house key (.btn), whose display: inline-flex beats the hidden attribute: without
    # its own [hidden] rule it would show on every waterfall, stalled or not.
    assert re.search(r"display:\s*none", _css_rule(".waterfall__restart[hidden]"))
    assert re.search(r"position:\s*absolute", _css_rule(".waterfall__restart"))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))


@pytest.mark.parametrize("stage", ["explain", "check"])
def test_completion_has_a_body_size_status_beside_save_and_keeps_back(stage):
    lesson = _intro_lesson() if stage == "explain" else load_lessons(REAL_PACKS)[1]
    html = _console(
        lesson=lesson, current_stage=stage, prediction_committed=True,
        check_feedback={"correct": True, "chosen": {"label": "A", "why": "It fits."}},
    )
    panel = _section(html, stage)
    action_class = "stage-foot" if stage == "explain" else "predict__actions"
    row = re.search(r'class="' + action_class + r'\b[^"]*">(.*?)(?:</footer>|</div>)',
                    panel, re.S).group(1)
    status = re.search(r"<span\b([^>]*)>(.*?)</span>", row, re.S)
    assert status and 'role="status"' in status[1] and "data-complete-status" in status[1]
    if stage == "explain":
        assert status[2].strip() == ""
        assert 'class="predict__hint"' in status[1]
        assert _css_decl(".predict__hint", "font-size") == "18px"
    else:
        assert status[2].strip() == "First answer stays on record."
        assert 'class="predict__committed-note"' in status[1]
        assert _css_decl(".predict__committed-note", "font-size") == "18px"
    assert re.search(r"<button[^>]*\bdata-complete\s[^>]*>Complete lesson</button>", row)
    assert 'class="btn-back"' in html


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
def test_exam_eyebrow_gets_its_emblem_only_from_css(template):
    q = exam.load_pool().get("T1A01")
    html = _render(template, **_exam_ctx(
        question=q, reviewed=False, position=1, total=35, score=0, answered=0, pass_mark=26,
    ))
    eyebrow = re.search(r'class="stage-panel__eyebrow">([^<]+)</div>', html)[1]
    assert eyebrow.startswith("EXAM" if template == "exam.html" else "PRACTICE EXAM")
    assert "\u262d" not in eyebrow and "&#9773;" not in eyebrow
    assert _css_decl(".stage-panel__eyebrow::before", "content") == r'"\262D "'


def test_active_tile_cursor_stays_with_the_left_aligned_code():
    assert _css_decl(".tile--active .tile__head::before", "content") is None
    marker = ".tile--active .tile__code::before"
    assert _css_decl(marker, "content") == r'"\25B6"'
    assert _css_decl(marker, "animation").startswith("blink ")


def test_unit_grid_has_no_three_pixel_padding_overflow_without_shrinking_tiles():
    # Unit 4 originally measured 417px in a 414px region with 14px insets and a 66px bar.
    # Take the taller bar out of those insets so the tiles themselves keep their size.
    initial_inset = _px(_css_decl(".tiles", "padding"))
    top = _px(_css_decl(".content > .tiles:last-child", "padding-top"))
    bottom = _px(_css_decl(".content > .tiles:last-child", "padding-bottom"))
    view = 480 - _px(_css_decl(".app", "--bar-h"))
    assert 417 - 2 * initial_inset + top + bottom <= view
    assert _css_decl(".tiles", "overflow-y") == "auto"
    assert _css_decl(".tiles", "grid-auto-rows") == "max-content"
    assert _decls(_css_rule(".tile"))["min-height"] == "124px"


@pytest.mark.parametrize("form", ["predict", "check", "exam.html", "exam_sim.html"])
def test_choice_commit_has_a_themed_gate_without_native_popup(form):
    if form in ("predict", "check"):
        lesson = load_lessons(REAL_PACKS)[1]
        whole = _console(lesson=lesson, current_stage=form, prediction_committed=form == "check")
        html = _section(whole, form)
    else:
        q = exam.load_pool().get("T1A01")
        whole = html = _render(form, **_exam_ctx(question=q, reviewed=False, can_skip=True))
    assert '/static/lesson-nav.js' in whole
    assert re.search(r"<form[^>]*\bnovalidate\b[^>]*>", html)
    assert re.search(r"<form[^>]*\bdata-choice-commit\b[^>]*>", html)
    assert re.search(r'<input type="radio"[^>]*\brequired\b[^>]*>', html)
    assert re.search(r'<button[^>]*\bbtn-commit\b[^>]*\bdisabled\b[^>]*>', html)
    assert re.search(r'<span[^>]*role="status"[^>]*>Choose one answer</span>', html)


def test_receiver_macros_start_checking_and_adsb_count_is_hidden():
    html = _console(lesson=_intro_lesson(), current_stage="demo")
    assert "Checking receiver…" in html
    assert "SAMPLE &middot; NOT LIVE" not in html
    rack = _render("operate.html", **_status(), inst=instrument("adsb"),
                   instruments=INSTRUMENTS)
    assert "Checking receiver…" in rack
    assert re.search(r'<div class="radar__count" hidden>', rack)


def test_shared_refusal_badge_reads_on_every_theme_including_the_waterfall():
    selector = ".badge--na, .decoder__status--empty, .decoder__status--stopped"
    rule = _decls(_css_rule(selector))
    ink = re.fullmatch(r"var\((--[a-z-]+)\)", rule["color"])[1]
    paper = re.fullmatch(r"var\((--[a-z-]+)\)", rule["background"])[1]
    for theme in THEMES:
        tokens = _theme_tokens(theme)
        assert _contrast(tokens[ink], tokens[paper]) >= 4.5, theme


def test_status_bar_controls_get_the_full_touch_height_inside_the_bar():
    bar = _css_rule(".statusbar")
    assert _decls(bar)["align-items"] == "stretch"
    assert _px(_css_decl(".app", "--bar-h")) - _px(_decls(bar)["border-bottom"]) >= 72
    for control in (".btn-back", ".btn-theme", ".btn-exit"):
        assert not re.search(rf"{control}::(?:after|before)\s*\{{", APP_CSS.read_text())
    header = _render("base.html", **_status(exit_to_desktop=True))
    assert re.search(r'<button class="btn-back btn-exit" type="submit"', header)
    assert re.search(r'data-exit-armed hidden>Tap again<br>to exit<', header)


@pytest.mark.parametrize("stage", ["predict", "check"])
def test_lesson_gates_recover_the_header_height_without_shrinking_touch_targets(stage):
    header_and_rail = sum(_px(_css_decl(".app", token)) for token in ("--bar-h", "--rail-h"))
    stage_rule = _decls(_css_rule(f'.stage-panel[data-stage="{stage}"]'))
    assert header_and_rail > 66 + 40
    assert header_and_rail + _px(stage_rule["padding-top"]) + _px(stage_rule["padding-bottom"]) <= (
        66 + 40 + 2 * 6
    )
    assert _px(_css_decl(".app", "--touch")) >= 72


def test_rack_picker_selection_uses_the_filled_home_tile_palette():
    for prop in ("background", "border-color", "color"):
        assert _css_decl(".rack__pick--on", prop) == _css_decl(".tile--active", prop)
    assert _css_decl(".rack__pick--on .rack__pick-tool", "color") == "inherit"


def test_scroll_cue_frames_wrap_home_lesson_text_and_operator_picker():
    home = _render("home.html", **_status(), tiles=UNITS)
    home = re.sub(r"<!--.*?-->", "", home, flags=re.S)
    assert re.search(r'class="scroll-frame home-grid">\s*<[^>]*class="tiles"', home)
    lesson = _console(lesson=_intro_lesson(), current_stage="demo")
    for stage in ("frame", "demo"):
        assert re.search(r'class="scroll-frame">\s*<div class="stage-panel__body">\s*'
                         r'<p class="scroll-copy">', _section(lesson, stage))
    rack = _render("operate.html", **_status(), inst=instrument("adsb"), instruments=INSTRUMENTS)
    assert re.search(r'class="scroll-frame rack__chooser">\s*<nav class="rack__picker"', rack)
    assert _px(_css_decl(".home-grid .tile", "min-height")) < _px(
        _decls(_css_rule(".tile"))["min-height"])


def test_stage_reading_body_uses_the_available_width_at_18px():
    selector = ".stage-panel__body"
    for prop, expected in (("font-size", "18px"), ("max-width", "none"), ("padding-right", "8px")):
        assert _css_decl(selector, prop) == expected, prop
    assert (_css_decl(selector, "line-height") or _css_decl("body", "line-height")) == "1.45"


def test_scroll_frames_no_longer_draw_a_down_arrow_box():
    for head, _ in _rule_heads_naming("data-more-below"):
        assert not re.search(r"\.scroll-frame\s*\[data-more-below\]\s*::?after\b", head), head


def test_stage_footer_buttons_neither_shrink_nor_wrap():
    assert _css_decl(".stage-foot > .btn", "flex") == "none"
    assert _css_decl(".stage-foot > .btn", "white-space") == "nowrap"


def _lesson_css_decls():
    """CSS declaration pins, including split selector lists such as predict and check."""
    css = re.sub(r"/\*.*?\*/", "", APP_CSS.read_text(), flags=re.S).replace("'", '"')
    rules = {}
    for head, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        head = re.sub(r"\s*>\s*", " > ", " ".join(head.split()))
        for selector in _selectors(head):
            rules.setdefault(selector, {}).update(_decls(body))
    return rules


def _stage_layout_decls(rules, stage, part=None, *, scrolling=False):
    """Read the stage's layout pins from common or stage-scoped selectors."""
    attr = f'[data-stage="{stage}"]'
    applicable = {".stage-panel", ".stage-panel" + attr, attr}
    decls = dict(rules.get(part, {}))
    for selector, rule in rules.items():
        parent = selector
        if part:
            suffix = " " + part
            if not parent.endswith(suffix):
                continue
            parent = parent[:-len(suffix)].removesuffix(" >")
        if scrolling:
            parent = re.sub(r":has\((?: > )?\.scroll-frame\)", "", parent)
        for condition in re.finditer(r":(not|is|where)\(([^()]*)\)", parent):
            matches = bool(applicable.intersection(_selectors(condition[2])))
            if matches == (condition[1] == "not"):
                break
        else:
            parent = re.sub(r":(?:not|is|where)\([^()]*\)", "", parent)
            if parent in applicable:
                decls.update(rule)
    return decls


def test_text_stage_eyebrow_shares_the_title_row_in_css():
    rules = _lesson_css_decls()
    for stage in ("frame", "explain", "demo", "try", "operate", "observe"):
        # The no-radio text stages have neither the instrument nor the card-sort class.
        assert _stage_layout_decls(rules, stage, scrolling=True).get("display") == "grid", stage
        for part, col in (("title", "1"), ("eyebrow", "2")):
            decls = _stage_layout_decls(rules, stage, ".stage-panel__" + part, scrolling=True)
            assert (decls.get("grid-row"), decls.get("grid-column")) == ("1", col), (stage, part)
            assert decls.get("display") != "none", (stage, part)


def test_predict_and_check_hide_the_step_eyebrow_in_css():
    rules = _lesson_css_decls()
    html = _console(lesson=load_lessons(REAL_PACKS)[1], current_stage="predict")
    for stage in ("predict", "check"):
        assert _eyebrow_for(html, stage), f"{stage} eyebrow markup must remain"
        decls = _stage_layout_decls(rules, stage, ".stage-panel__eyebrow")
        assert decls.get("display") == "none", stage


def test_page_keys_fit_between_stage_actions_and_stay_out_of_occupied_footers():
    """QA10a: page keys coexist with the antenna notice in an occupied footer."""
    lessons = load_lessons(REAL_PACKS)

    def footer(lesson_id, stage, safety_notice=None):
        lesson = lessons[lesson_id]
        html = _console(lesson=lesson, current_stage=stage, safety_notice=safety_notice)
        panel = _section(html, stage)
        match = re.search(r'<footer class="stage-foot\b[^>]*>.*?</footer>', panel, re.S)
        assert match, (lesson_id, stage)
        return match[0]

    for stage in ("frame", "explain"):
        antenna = footer(6, stage, safety_notice=ANTENNA_NOTICE)
        assert "data-safety-notice" in antenna
        assert 'data-page-key="up"' in antenna, stage
        assert 'data-page-key="down"' in antenna, stage

    rules = _lesson_css_decls()
    for lesson_id, stage in ((1, "explain"), (17, "demo")):
        plain = footer(lesson_id, stage)
        keys = list(re.finditer(r'<button\b([^>]*\bdata-page-key="(up|down)"[^>]*)>(.*?)</button>',
                                plain, re.S))
        assert [key[2] for key in keys] == ["up", "down"], (lesson_id, stage)
        next_key = re.search(r'<button\b([^>]*\bdata-nav="next"[^>]*)>(.*?)</button>', plain, re.S)
        assert next_key and 'btn--primary' in next_key[1] and next_key[2].strip() == "Next step"
        assert 0 <= plain.find('data-nav="prev"') < keys[0].start()
        assert keys[1].end() < next_key.start()
        for key, glyph in zip(keys, ("▲", "▼"), strict=True):
            assert unescape(re.sub(r"<[^>]*>", "", key[3])).strip() == glyph
            class_attr = re.search(r'\bclass="([^"]*)"', key[1])
            classes = {"." + name for name in class_attr[1].split()} if class_attr else set()
            hooks = {"[data-page-key]", f'[data-page-key="{key[2]}"]'}
            selectors = classes | hooks | {cls + hook for cls in classes for hook in hooks}
            sizing = {}
            for selector, decls in rules.items():
                if selector.rsplit(" ", 1)[-1] in selectors:
                    sizing.update(decls)
            for props in (("width", "inline-size", "min-width", "min-inline-size"),
                          ("height", "block-size", "min-height", "min-block-size")):
                size = next((sizing[prop] for prop in props if prop in sizing), None)
                if size == "var(--touch)":
                    size = _css_decl(".app", "--touch")
                assert size == "76px", (key[2], props[0], size)


def test_every_lesson_stage_title_accepts_programmatic_focus():
    lesson = load_lessons(REAL_PACKS)[1]  # Has text, instrument, predict and check titles.
    html = _console(lesson=lesson, current_stage="frame")
    for stage in lesson.stage_order:
        panels = _sections(html, stage)
        assert panels, stage
        for panel in panels:
            heading = re.search(
                r'<h1\b[^>]*\bclass="[^"]*\bstage-panel__title\b[^"]*"[^>]*>', panel
            )
            assert heading and 'tabindex="-1"' in heading[0], stage


def test_every_real_lesson_stage_has_a_programmatic_focus_target():
    for lesson in load_lessons(REAL_PACKS).values():
        html = _console(lesson=lesson, current_stage=lesson.stage_order[0],
                        predict_choices=lesson.choices)
        for stage in lesson.stage_order:
            tag, cls = ("div", "sort-head") if stage == "try" and lesson.sort else (
                "h1", "stage-panel__title")
            panels = _sections(html, stage)
            assert panels, f"lesson {lesson.id} {stage}: missing section"
            for panel in panels:
                target = re.search(rf'<{tag}\b[^>]*\sclass="[^"]*\b{cls}\b[^"]*"[^>]*>', panel)
                assert target and re.search(r'\stabindex="-1"', target[0]), (
                    f"lesson {lesson.id} {stage}: {tag}.{cls} needs tabindex=-1"
                )


def test_cued_demo_renders_two_sibling_panels_for_lesson_1_and_one_for_lesson_2():
    packs = load_lessons(REAL_PACKS)
    m1_html = _console(lesson=packs[1], current_stage="demo")
    m1_demos = _sections(m1_html, "demo")
    assert len(m1_demos) == 2, f"lesson 1 demo should render 2 panels, got {len(m1_demos)}"
    text_panel, wf_panel = m1_demos

    # Text panel comes first, open when current_stage is demo, not an instrument panel.
    assert not re.search(r"<section\b[^>]*\bhidden\b", text_panel)
    assert "stage-panel--instrument" not in text_panel.split(">", 1)[0]
    assert ">What you are about to see</h1>" in text_panel
    assert "Screen 2 of 9" in text_panel
    assert "<canvas" not in text_panel
    text_notice = re.search(
        r'<p\b[^>]*\bclass="exposure-notice"[^>]*\bdata-exposure-notice\b[^>]*>(.*?)</p>',
        text_panel, re.S,
    )
    assert text_notice and "hidden" in text_notice[0] and text_notice[1] == ""
    copy_match = re.search(r'<div class="scroll-copy">(.*?)</div>', text_panel, re.S)
    assert copy_match, "words panel missing .scroll-copy"
    body_without_notice = re.sub(
        r'<p\b[^>]*\bdata-exposure-notice\b[^>]*>.*?</p>', "", copy_match[1], flags=re.S
    )
    paragraphs = re.findall(r"<p>(.*?)</p>", body_without_notice, re.S)
    rendered_demo = "\n\n".join(
        "\n".join(unescape(line).strip() for line in re.split(r"<br\s*/?>", para))
        for para in paragraphs
    )
    assert rendered_demo == packs[1].stages["demo"].strip()
    assert "Within a row, color shows power: dark is weak, red is strong." in rendered_demo
    assert "brighter means more power" not in rendered_demo
    assert "<br>" in text_panel
    assert 'data-nav="prev"' in text_panel
    assert re.search(
        r'<button[^>]*class="[^"]*\bbtn--primary\b[^"]*"[^>]*data-nav="next"[^>]*>Show me</button>',
        text_panel,
    )

    # Waterfall panel comes second, hidden on load, instrument classes + its own,
    # no eyebrow, no tune box, no narration, non-empty hidden heading, no data-tune on canvas.
    assert re.search(r"<section\b[^>]*\bhidden\b", wf_panel)
    wf_opening = wf_panel.split(">", 1)[0]
    assert "stage-panel--instrument" in wf_opening
    assert "stage-panel--demo-waterfall" in wf_opening
    wf_heading = re.search(
        r'<h1\b[^>]*class="[^"]*\bstage-panel__title\b[^"]*\bsr-only\b[^"]*"[^>]*'
        r'tabindex="-1"[^>]*>(.*?)</h1>',
        wf_panel, re.S,
    )
    assert wf_heading and unescape(wf_heading[1]).strip() == "Watch it happen"
    wf_notice = re.search(
        r'<p\b[^>]*\bclass="exposure-notice"[^>]*\bdata-exposure-notice\b[^>]*>(.*?)</p>',
        wf_panel, re.S,
    )
    assert wf_notice and "hidden" in wf_notice[0] and wf_notice[1] == ""
    assert "stage-panel__eyebrow" not in wf_panel
    assert "tune__dial" not in wf_panel
    assert "data-freq" not in wf_panel
    assert "data-tune-step" not in wf_panel
    assert "data-stations-open" not in wf_panel
    assert "stage-panel__body" not in wf_panel
    canvas_tag = re.search(r'<canvas\b[^>]*\bclass="waterfall"[^>]*>', wf_panel)
    assert canvas_tag, "waterfall panel missing canvas.waterfall"
    assert not re.search(r"\bdata-tune(?=\s|>|/)", canvas_tag[0])
    assert 'data-nav="prev"' in wf_panel
    wf_foot = re.search(r'<footer\b[^>]*\bclass="stage-foot"[^>]*>', wf_panel)
    assert wf_foot and "data-tune-strip" in wf_foot[0]
    assert 'data-step-hz="100000"' in wf_foot[0]
    wf_cue = re.search(
        r'<p\b[^>]*\bclass="stage-foot__cue"[^>]*\bdata-tune-caption\b[^>]*>(.*?)</p>',
        wf_panel, re.S,
    )
    assert wf_cue and unescape(wf_cue[1]).strip() == (
        "Watch the top edge. A new row arrives about once a second."
    )
    assert re.search(
        r'<button[^>]*class="[^"]*\bbtn--primary\b[^"]*"[^>]*'
        r'data-nav="next"[^>]*>Next step</button>',
        wf_panel,
    )

    # The demo waterfall strip is the first strip on the page and carries the lesson's step_hz.
    custom_html = _console(lesson=packs[1], current_stage="demo", step_hz=500000)
    first_strip = re.search(r"<[a-z]+\b[^>]*\bdata-tune-strip\b[^>]*>", custom_html)
    assert first_strip and 'data-step-hz="500000"' in first_strip[0]

    # Server progress_notice reaches both demo panels unhidden.
    notice_text = "Saved progress unavailable — reading in unscored mode"
    noticed_demos = _sections(
        _console(lesson=packs[1], current_stage="demo", progress_notice=notice_text), "demo"
    )
    assert len(noticed_demos) == 2
    for panel in noticed_demos:
        slot = re.search(
            r'<p\b[^>]*\bclass="exposure-notice"[^>]*\bdata-exposure-notice\b[^>]*>(.*?)</p>',
            panel, re.S,
        )
        assert slot and "hidden" not in slot[0] and unescape(slot[1]) == notice_text

    # Only one demo waterfall on the page, and the 7-step progress rail is unchanged.
    assert (text_panel + wf_panel).count('class="waterfall"') == 1
    assert len(re.findall(r'class="rail-pip\b', m1_html)) == 7

    # Lesson 3 has no cue: renders a single demo panel unchanged.
    m3_html = _console(lesson=packs[3], current_stage="demo")
    m3_demos = _sections(m3_html, "demo")
    assert len(m3_demos) == 1
    assert "stage-panel--demo-waterfall" not in m3_demos[0]
    assert ">Watch it happen</h1>" in m3_demos[0]
    assert ">Show me</button>" not in m3_demos[0]


def test_every_lesson_load_has_exactly_one_visible_stage_panel():
    for lesson in load_lessons(REAL_PACKS).values():
        for stage in lesson.stage_order:
            html = _console(lesson=lesson, current_stage=stage, predict_choices=lesson.choices)
            openings = re.findall(
                r'<section\b[^>]*\bclass="[^"]*\bstage-panel\b[^"]*"[^>]*>', html
            )
            visible = [tag for tag in openings if not re.search(r"\bhidden\b", tag)]
            assert len(visible) == 1, (
                f"lesson {lesson.id} at {stage!r}: expected 1 visible panel, got {len(visible)}"
            )


def test_cued_demo_hides_cue_when_page_keys_are_shown_in_css():
    assert _css_decl(
        ".stage-foot:has(> [data-page-key]:not([hidden])) > .stage-foot__cue", "display"
    ) == "none"


def test_adsb_labels_live_outside_the_scaled_svg_with_a_css_pixel_floor():
    html = _render("operate.html", **_status(), inst=instrument("adsb"), instruments=INSTRUMENTS)
    plot = re.search(r'<div class="radar__plot">\s*(<svg.*?</svg>)(.*?)</div>', html, re.S)
    assert plot
    assert "<text " not in plot[1]
    assert all(f">{point}<" in plot[2] for point in "NESW")
    assert "data-adsb-labels" in html
    for label in (".radar__compass", ".radar__plane-label", ".radar__ring-label"):
        assert _px(_css_decl(label, "font-size")) >= 13


def test_refusals_centre_the_message_and_keep_a_command_whole():
    condition = (".decoder:has(> .decoder__head > "
                 ":is(.decoder__status--empty, .decoder__status--stopped))")
    assert _css_decl(condition + " > :not(.decoder__head, .decoder__empty)", "display") == "none"
    assert _css_decl(condition + " > .decoder__empty", "margin-block") == "auto"
    assert _css_decl(condition + " > .decoder__empty", "overflow-y") == "auto"
    assert _css_decl(".refusal-command", "white-space") == "nowrap"


@pytest.mark.slow
def test_lesson_instrument_captions_leave_activity_to_the_status_badge():
    caption_pattern = re.compile(r'<(div|span) class="tune__caption"[^>]*>(.*?)</\1>', re.S)
    activity = re.compile(r"\b(?:decoding|listening|sweeping)\b", re.I)
    instrument_stages = ("demo", "try", "operate", "observe")
    claims = []
    for lid, lesson in load_lessons(REAL_PACKS).items():
        if not lesson.needs_hardware:
            continue
        html = _console(lesson=lesson, prediction_committed=True, current_stage="explain")
        captions = []
        has_live_stage = False
        for stage in lesson.stage_order:
            if stage not in instrument_stages:
                continue
            for section in _sections(html, stage):
                stage_captions = [caption for _, caption in caption_pattern.findall(section)]
                figure = lesson.stage_figure(stage)
                if lesson.uses_stage_recording and figure and figure.get("kind") == "recording":
                    assert not stage_captions, (
                        f"lesson {lid} {stage} shows a recording and must not carry a dial caption"
                    )
                    continue
                has_live_stage = True
                if "tune__dial" in section:
                    assert stage_captions, f"lesson {lid} {stage} has a dial but no dial caption"
                captions.extend(stage_captions)
        if has_live_stage:
            assert captions, f"lesson {lid} has an instrument but no dial caption"
        for caption in sorted(set(captions)):
            if activity.search(re.sub(r"<[^>]*>", "", caption)):
                claims.append(f"lesson {lid}: {caption}")
    assert not claims, "\n".join(claims)


@pytest.mark.parametrize("key", ["waterfall", "aprs"])
def test_operator_adjust_keys_name_the_quantity_on_the_key(key):
    html = _render("operate.html", **_status(), inst=instrument(key), instruments=INSTRUMENTS,
                   freq_hz=144_390_000)
    pairs = {"tune": "Freq", "gain": "Gain"} if key == "waterfall" else {"tune": "Freq"}
    for control, label in pairs.items():
        for direction in (-1, 1):
            hook = f'data-{control}-step="{direction}"'
            button = re.search(rf'<button[^>]*{hook}[^>]*>(.*?)</button>', html, re.S)
            assert button and f">{label}<" in button[1]


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
@pytest.mark.parametrize("reviewed", [False, True])
def test_exam_body_has_the_more_below_cue_in_study_and_practice(template, reviewed):
    html = _render(template, **_exam_ctx(
        question=exam.load_pool().get("T0A01"), reviewed=reviewed,
        position=1, total=35, score=0, answered=0, pass_mark=26))
    assert re.search(r'<div class="scroll-frame">\s*<div class="exam__body">', html)
    assert 'src="/static/scroll-keys.js"' in html


@pytest.mark.parametrize(("lesson_id", "instrument_key", "control"), [
    (3, "health", "data-prov-capture"),
    (4, "clock", "data-ppm-measure"),
])
def test_lesson_next_is_primary_beside_a_secondary_instrument_action(
    lesson_id, instrument_key, control,
):
    lesson = load_lessons(REAL_PACKS)[lesson_id]
    demo = _section(_console(lesson=lesson, current_stage="demo"), "demo")
    keys = re.findall(r'<button[^>]*class="[^"]*btn--primary[^"]*"[^>]*>', demo)
    assert len(keys) == 1 and 'data-nav="next"' in keys[0]
    assert re.search(rf'<button class="[^"]*btn--secondary[^"]*"[^>]*{control}', demo)
    rack = _render("operate.html", **_status(), inst=instrument(instrument_key),
                   instruments=INSTRUMENTS, freq_hz=98_100_000)
    assert re.search(rf'<button class="[^"]*btn--primary[^"]*"[^>]*{control}', rack)


EXPECTED_UNIT_GLYPHS = (
    "waterfall", "antenna", "wave", "decode", "gear", "counter-surv", "images", "mesh", "flipper",
    "field", "cardputer", "portapack", "baofeng", "orbic", "flockyou",
)


def test_tilegrid_renders_distinct_monochrome_glyphs_for_all_registered_units():
    names = (*EXPECTED_UNIT_GLYPHS, "__unknown__")
    tiles = [
        {"code": f"U{n}", "name": name, "glyph": name, "href": f"/unit/{n}",
         "lessons_total": 0, "lessons_done": 0, "status": ""}
        for n, name in enumerate(names, start=1)
    ]
    html = _render("home.html", **_status(), tiles=tiles)
    unit_tiles = [inner for tag, inner in _grid_tiles(html) if 'href="/unit/' in tag]
    assert len(unit_tiles) == len(names)

    glyphs = {}
    for name, inner in zip(names, unit_tiles, strict=True):
        svgs = re.findall(r'<svg class="tile__glyph"[^>]*>.*?</svg>', inner, re.S)
        assert len(svgs) == 1, f"{name} needs one tile glyph"
        svg = ElementTree.fromstring(svgs[0])
        assert svg.get("viewBox") == "0 0 24 24", name
        assert svg.get("aria-hidden") == "true", name
        for node in svg.iter():
            assert {"stroke", "fill", "style"}.isdisjoint(node.attrib), name
        glyphs[name] = ElementTree.canonicalize(svgs[0], strip_text=True)

    fallback = glyphs.pop("__unknown__")
    fallback_names = [name for name, svg in glyphs.items() if svg == fallback]
    assert not fallback_names, f"unit glyphs use the fallback circle: {fallback_names}"
    assert len(set(glyphs.values())) == len(EXPECTED_UNIT_GLYPHS)
    assert [u.glyph for u in CURRICULUM_UNITS] == list(EXPECTED_UNIT_GLYPHS)


def test_split_lesson_58_renders_11_screens_with_eyebrows_controls_result_and_takeaway():
    m58 = load_lessons(REAL_PACKS)[58]
    html = _console(
        lesson=m58,
        current_stage="predict",
        open_screen=1,
        prediction_committed=True,
        committed_choice="narrower",
        predict_choices=m58.choices,
        progress_notice="Saved progress unavailable — reading in unscored mode",
    )
    sections = re.findall(r'<section\b[^>]*class="[^"]*\bstage-panel\b[^"]*"[^>]*>.*?</section>',
                          html, re.S)
    assert len(sections) == 11

    for idx, section in enumerate(sections, start=1):
        opening = section.split(">", 1)[0]
        assert f'data-screen="{idx}"' in opening
        eyebrow = re.search(r'<div class="stage-panel__eyebrow">(.*?)</div>', section, re.S)
        assert eyebrow and " ".join(eyebrow.group(1).split()) == f"Screen {idx} of 11"
        # Prev is missing only on Screen 1; present on Screens 2..11 (including Question screen 4).
        if idx == 1:
            assert 'data-nav="prev"' not in section
        else:
            assert 'data-nav="prev"' in section
        # Complete lesson and its status stand only on the last screen (Screen 11).
        if idx == 11:
            assert "data-complete" in section
            assert "data-complete-status" in section
        else:
            assert "data-complete" not in section
            assert "data-complete-status" not in section

    # Opening screens (1..3): Next is type="button", not a form submit.
    for idx in (1, 2, 3):
        next_btn = re.search(r'<button\b[^>]*data-nav="next"[^>]*>', sections[idx - 1])
        assert next_btn and 'type="button"' in next_btn[0]
        assert "formaction=" not in next_btn[0]

    # Question screen (4): keeps Lock it in submit and native formaction Next step.
    q_panel = sections[3]
    assert 'data-screen-kind="question"' in q_panel.split(">", 1)[0]
    assert 'action="/lesson/1/commit"' in q_panel
    assert 'formaction="/api/stage?lesson_id=58&amp;redirect=1"' in q_panel

    # Result and notices stand once on Screen 7; takeaway concept stands only on Screen 10.
    explain_panels = sections[6:10]
    assert len(explain_panels) == 4
    assert 'class="verdict"' in explain_panels[0]
    assert "data-exposure-notice" in explain_panels[0]
    assert m58.concept not in explain_panels[0]
    for later in explain_panels[1:]:
        assert 'class="verdict"' not in later
        assert "data-explain-nudge" not in later
        assert "data-exposure-notice" not in later
    assert m58.concept not in explain_panels[1]
    assert m58.concept not in explain_panels[2]
    assert m58.concept in explain_panels[3]
    assert ">Takeaway</h1>" in explain_panels[3]
    assert html.count(m58.concept) == 1


def test_split_lesson_without_check_puts_complete_only_on_takeaway():
    lesson = parse_lesson({
        "id": 98,
        "slug": "split-no-check",
        "title": "Split Without Check",
        "type": "consolidation",
        "concept": "TAKEAWAY_ONLY_LAST",
        "hardware": [],
        "stages": {
            "predict": "## Warmup\nRead first.\n\n## Question\nPick one?",
            "operate": "Try it.",
            "observe": "Note it.",
            "explain": "First explain part.\n\n## Details\nSecond explain part.",
        },
        "choices": [{"key": "a", "label": "Alpha"}, {"key": "b", "label": "Beta"}],
        "answer": ["a"],
        "verdict": "Alpha holds.",
    })
    html = _console(lesson=lesson, current_stage="predict", open_screen=1,
                    predict_choices=lesson.choices)
    sections = re.findall(r'<section\b[^>]*class="[^"]*\bstage-panel\b[^"]*"[^>]*>.*?</section>',
                          html, re.S)
    assert len(sections) == 7
    for idx, section in enumerate(sections, start=1):
        if idx == 7:
            assert 'data-screen-kind="takeaway"' in section.split(">", 1)[0]
            assert "data-complete" in section
            assert "data-complete-status" in section
        else:
            assert "data-complete" not in section
            assert "data-complete-status" not in section


def test_split_observe_keeps_authored_headings_and_only_usual_heading_turns_into_check_your_call():
    lesson = parse_lesson({
        "id": 99,
        "slug": "split-observe-headings",
        "title": "Split Observe Headings",
        "type": "consolidation",
        "concept": "Check authored observe headings.",
        "hardware": [],
        "stages": {
            "predict": "## Warmup\nContext.\n\n## Question\nPick one?",
            "operate": "Try it.",
            "observe": (
                "First observe line with usual heading.\n\n"
                "## Look closely\n"
                "Second observe line with authored heading.\n\n"
                "## Observe\n"
                "Third observe line with authored Observe heading."
            ),
            "explain": "Because alpha.",
        },
        "choices": [{"key": "a", "label": "Alpha"}, {"key": "b", "label": "Beta"}],
        "answer": ["a"],
        "verdict": "Alpha holds.",
    })

    def observe_h1s(**kwargs):
        html = _console(lesson=lesson, current_stage="observe", predict_choices=lesson.choices,
                        **kwargs)
        panels = re.findall(
            r'<section\b[^>]*data-stage="observe"[^>]*>.*?</section>', html, re.S
        )
        assert len(panels) == 3
        return [re.search(r'<h1\b[^>]*>.*?</h1>', p, re.S).group(0) for p in panels]

    # Uncommitted, no unlocked choice: only the usual-heading screen carries data-observe-heading.
    plain = observe_h1s(prediction_committed=False)
    assert "data-observe-heading" in plain[0] and ">Observe</h1>" in plain[0]
    assert "data-observe-heading" not in plain[1] and ">Look closely</h1>" in plain[1]
    assert "data-observe-heading" not in plain[2] and ">Observe</h1>" in plain[2]

    # Unlocked choice: only the usual-heading screen turns into "Check your call".
    unlocked = observe_h1s(prediction_committed=False, unlocked_choice="a")
    assert "data-observe-heading" in unlocked[0] and ">Check your call</h1>" in unlocked[0]
    assert "data-observe-heading" not in unlocked[1] and ">Look closely</h1>" in unlocked[1]
    assert "data-observe-heading" not in unlocked[2] and ">Observe</h1>" in unlocked[2]

    # Committed choice: only the usual-heading screen turns into "Check your call".
    committed = observe_h1s(prediction_committed=True, committed_choice="a")
    assert "data-observe-heading" not in committed[0] and ">Check your call</h1>" in committed[0]
    assert "data-observe-heading" not in committed[1] and ">Look closely</h1>" in committed[1]
    assert "data-observe-heading" not in committed[2] and ">Observe</h1>" in committed[2]


def test_refusal_notice_stands_only_on_its_own_form_while_failed_save_stays_in_notices():
    m58 = load_lessons(REAL_PACKS)[58]
    refusal = "That answer is no longer offered — choose one of the options shown."

    # Refused predict key: appears once, only on the predict question form.
    pred_html = _console(
        lesson=m58, current_stage="predict", open_screen=4,
        predict_choices=m58.choices, predict_notice=refusal,
    )
    assert pred_html.count(refusal) == 1
    q_sec = re.search(
        r'<section\b[^>]*data-screen-kind="question"[^>]*>.*?</section>', pred_html, re.S
    ).group(0)
    chk_sec = re.search(
        r'<section\b[^>]*data-screen-kind="check"[^>]*>.*?</section>', pred_html, re.S
    ).group(0)
    assert refusal in q_sec and 'data-server-notice="1"' in q_sec
    assert refusal not in chk_sec and 'data-server-notice="1"' not in chk_sec
    for exp in re.findall(r'<[^>]*data-exposure-notice[^>]*>.*?</[^>]+>', pred_html, re.S):
        assert refusal not in exp and "hidden" in exp

    # Refused check key: appears once, only on the check form.
    chk_html = _console(
        lesson=m58, current_stage="check", open_screen=11,
        predict_choices=m58.choices, check_notice=refusal,
    )
    assert chk_html.count(refusal) == 1
    q_sec2 = re.search(
        r'<section\b[^>]*data-screen-kind="question"[^>]*>.*?</section>', chk_html, re.S
    ).group(0)
    chk_sec2 = re.search(
        r'<section\b[^>]*data-screen-kind="check"[^>]*>.*?</section>', chk_html, re.S
    ).group(0)
    assert refusal in chk_sec2 and 'data-server-notice="1"' in chk_sec2
    assert refusal not in q_sec2 and 'data-server-notice="1"' not in q_sec2
    for exp in re.findall(r'<[^>]*data-exposure-notice[^>]*>.*?</[^>]+>', chk_html, re.S):
        assert refusal not in exp and "hidden" in exp

    # Failed save notice (progress_notice): still stands in exposure notices and form statuses.
    failed = "Saved progress unavailable — reading in unscored mode"
    fail_html = _console(
        lesson=m58, current_stage="predict", open_screen=4,
        predict_choices=m58.choices, progress_notice=failed,
    )
    assert fail_html.count(failed) > 1
    assert any(failed in exp for exp in re.findall(
        r'<[^>]*data-exposure-notice[^>]*>.*?</[^>]+>', fail_html, re.S
    ))


def _by_screen(html: str) -> dict[int, str]:
    found = {}
    for match in re.finditer(
        r'<section\b[^>]*\bdata-screen="(\d+)"[^>]*>.*?</section>', html, re.S
    ):
        found[int(match.group(1))] = match.group(0)
    return found


def test_lesson_02_renders_all_fifteen_screens_with_picture_controls_and_single_box():
    m2 = load_lessons(REAL_PACKS)[2]
    html = _console(
        lesson=m2, current_stage="frame", open_screen=1,
        predict_choices=m2.choices, step_hz=250000,
    )
    screens = _by_screen(html)
    assert sorted(screens) == list(range(1, 16)), sorted(screens)

    # Demo text (screen 4) and demo picture with non-interactive gain meter (screen 5).
    demo_text = screens[4]
    assert "stage-panel--instrument" not in demo_text.split(">", 1)[0]
    assert ">What you are about to see</h1>" in demo_text
    assert ">Show me</button>" in demo_text

    demo_pic = screens[5]
    pic_open = demo_pic.split(">", 1)[0]
    assert "stage-panel--instrument" in pic_open and "stage-panel--demo-waterfall" in pic_open
    assert "stage-panel__eyebrow" not in demo_pic
    assert "stage-panel__body" not in demo_pic
    assert re.search(r'<h1\b[^>]*\bsr-only\b[^>]*tabindex="-1"[^>]*>Watch it happen</h1>', demo_pic)
    assert demo_pic.count('class="instrument"') == 1
    pic_canvas = re.search(r'<canvas\b[^>]*\bclass="waterfall"[^>]*>', demo_pic)
    assert pic_canvas and not re.search(r"\bdata-tune(?=\s|>|/)", pic_canvas[0])
    assert "data-gain-meter" in demo_pic
    assert "data-gain-step" not in demo_pic
    assert "data-tune-step" not in demo_pic
    assert m2.cues["demo"]["picture"] in unescape(demo_pic)

    # Try controls (screen 7) and Observe controls (screen 10): one .instrument holds waterfall,
    # tuner (- / dial+Stations / +), gain panel (with keys), and stations sheet as direct child.
    for screen_num, stage_name in ((7, "try"), (10, "observe")):
        sec = screens[screen_num]
        sec_open = sec.split(">", 1)[0]
        assert f'data-stage="{stage_name}"' in sec_open
        assert "stage-panel--instrument" in sec_open and "stage-panel--controls" in sec_open
        assert "stage-panel__eyebrow" not in sec
        assert "stage-panel__body" not in sec
        assert re.search(r'<h1\b[^>]*\bsr-only\b[^>]*tabindex="-1"[^>]*>', sec)
        assert sec.count('class="instrument"') == 1
        inst_body = sec.split('<div class="instrument">', 1)[1].split('<footer', 1)[0]
        canvas = re.search(r'<canvas\b[^>]*\bclass="waterfall"[^>]*>', inst_body)
        assert canvas and re.search(r"\bdata-tune(?=\s|>|/)", canvas[0])
        assert 'data-command' in inst_body
        assert 'data-tune-step="-1"' in inst_body and 'data-tune-step="1"' in inst_body
        assert 'data-stations-open' in inst_body and 'data-freq' in inst_body
        assert 'data-gain-meter' in inst_body
        assert 'data-gain-step="-1"' in inst_body and 'data-gain-step="1"' in inst_body
        assert 'data-stations-sheet' in inst_body
        # Stations sheet must be a direct child of .instrument alongside .controls-row.
        assert re.search(r'<div class="stations" data-stations-sheet hidden\b', inst_body)
        foot = re.search(r'<footer\b[^>]*\bclass="stage-foot"[^>]*>.*?</footer>', sec, re.S)
        assert foot and 'data-tune-strip' in foot[0]
        cue_slot = re.search(
            r'<p\b[^>]*\bclass="stage-foot__cue"[^>]*\bdata-tune-caption\b[^>]*>(.*?)</p>',
            foot[0], re.S,
        )
        assert cue_slot and unescape(cue_slot[1]).strip() == m2.cues[stage_name]["controls"]

    # Every [data-tune-strip] on the page carries the lesson's step size (including the first).
    strips = re.findall(r"<[a-z]+\b[^>]*\bdata-tune-strip\b[^>]*>", html)
    assert len(strips) >= 5, strips
    assert all('data-step-hz="250000"' in tag for tag in strips), strips

    # Observe screens (9 text, 10 controls): both carry the call; only screen 9 carries
    # data-observe-heading so lesson-nav.js overwrites only that heading.
    assert "data-observe-heading" in screens[9]
    assert "data-observe-heading" not in screens[10]
    assert html.count("data-observe-heading") == 1
    assert "data-unlocked-call" in screens[9] and "data-unlocked-call" in screens[10]

    committed_html = _console(
        lesson=m2, current_stage="observe", open_screen=9,
        predict_choices=m2.choices, prediction_committed=True, committed_choice="rises",
    )
    committed_screens = _by_screen(committed_html)
    assert "Your call: <b>Rises with it</b>" in committed_screens[9]
    assert "Your call: <b>Rises with it</b>" in committed_screens[10]
    assert "data-observe-heading" not in committed_html


def test_picture_and_controls_screens_support_ppm_provenance_and_worked_scope_13():
    from sigint101.lessons import parse_lesson

    base = {
        "id": 91,
        "slug": "synthetic-controls",
        "title": "Synthetic",
        "type": "intro",
        "concept": "Test concept.",
        "hardware": ["rtl-sdr"],
        "stages": {
            "frame": "Frame text.",
            "demo": "Demo text.",
            "try": "Try text.",
            "predict": "Which?",
            "observe": "Observe text.",
            "explain": "Explain text.",
        },
        "choices": [{"key": "a", "label": "Alpha"}, {"key": "b", "label": "Beta"}],
    }
    for panel_name, hook in (("ppm", "data-ppm-panel"), ("provenance", "data-prov-panel")):
        lesson = parse_lesson({
            **base,
            "panels": [panel_name],
            "cues": {"try": {"controls": "Tune and read the panel."}},
        })
        html = _console(lesson=lesson, current_stage="try", predict_choices=lesson.choices)
        controls = [
            s for s in _sections(html, "try") if "stage-panel--controls" in s.split(">", 1)[0]
        ]
        assert len(controls) == 1, panel_name
        inst_body = controls[0].split('<div class="instrument">', 1)[1].split('<footer', 1)[0]
        assert 'class="waterfall"' in inst_body
        assert "data-freq" in inst_body
        assert hook in inst_body
        assert "data-stations-sheet" in inst_body

    # Lesson 13 worked scope on a picture screen keeps its WORKED EXAMPLE label.
    l13 = parse_lesson({
        **base,
        "id": 13,
        "panels": ["adsb"],
        "cues": {"demo": {"picture": "Plane A sits on the scope."}},
    })
    l13_html = _console(lesson=l13, current_stage="demo", predict_choices=l13.choices)
    pic = [
        s for s in _sections(l13_html, "demo")
        if "stage-panel--demo-waterfall" in s.split(">", 1)[0]
    ]
    assert len(pic) == 1
    assert "data-adsb-worked-example" in pic[0]
    assert "WORKED EXAMPLE" in pic[0]
    assert "stage-panel__eyebrow" not in pic[0]
    assert "Plane A sits on the scope." in pic[0]


_BASELINE_OTHER_LESSON_HASHES = {
    1: "a9e1396e6102577dfe782719a547a3af80e3bf9bf471772bf830bfc881e3fe80",
    3: "56efc720b3ff2611926e303b772c55727d539a3054426f0066cb79993babb6bc",
    4: "fd26706dd8bd56ec4d1551f1c58fdf7731e273e089c28e00fb58e87e876a4ba4",
    6: "186d9a0ad999d68ec66db70acfeb3ff4f8da9ff59c066e5fc83b6630ec9d1a0d",
    7: "b1dfd440fffc024cd7f3c7492ef3b031efa75d7dc721148af94b0081c2d828fe",
    8: "33978e190fbd994ebace27b80e0269c6eb18698d127f31e8be1114a0cb2c3cc7",
    9: "3e3d384f1ec28eca5343c99b1f604a0653e4c80c2b187d81f035fb8f0d9b72ef",
    10: "7c391fd7971b934ab6f968a17f2ba16f43dcd12449167a66b080f59e16dd12ff",
    11: "78979259bea8c871f85e43d8ca70e8453a376fa101c6fce9d390013a3d58924b",
    12: "ccf9ab71f703f18d87c6c4ac9d9a6a7a811214cbe0bc442019ede8873867f4c7",
    13: "dfb8128c4f1583c694ed17e587989c6aebbafa4543f92755adcc1f799c6222aa",
    14: "b0305daaa6981e1650e11687206f333604053915f4dcda7c86b9fe0b843031e6",
    15: "090ade99ec4e7a445b869c6bc8806ab5faff9c7822cef75d5d3d1e475f99bfb3",
    16: "d6fd18b0113a077b10a5b22b1be1809acc66b070c38cc2832c4a0186c4781b45",
    17: "e8634b40b42f5197fd95bcee5a7ba1c446708835b799a62106ea65a22d35fe04",
    18: "059d3b90b78b36eff40545baf75135f7186e1ce360f80f92e95f820d9ff89836",
    19: "3c21bd8f59efdef722dc16c7aa6cad45660e5349de2d212735d57025c2ba0ef2",
    20: "f0c5c9dfe73e83c6985a51bc756ef0e3599396bd44eaf62b3c0b62630fef4a81",
    21: "09378c2e0b9c7c93261f73c82d8493e88fccf03f34b420942bf271490d5d3e5b",
    22: "9a4e6e63db63ff92ebeb098575ca0b17de67b40a527ce72089305f1e0262d559",
    23: "ee56b5429dbc3a2f6bc38ab25fc7838d7eb71909dbc669725bb85a3c09c7bff6",
    24: "25979183fd707ceeb52131dfb9a7385c52937bf63097d29cd4c8d94f4fa74269",
    25: "099fdb6f191527f5e63f94f6d9a777526c1b94e02aea6d591a8df6af89dbb62c",
    26: "5efb1ce9318ef9eefad1c24cb84ef4c0eef41e1e4c077d4789036fb61a6879a6",
    27: "cf41a08fbfe7ec52cd1231792c630cb5ff52abdc75aa304fe70e724aa10bf086",
    28: "a52da7c367d83bea17ae9d4b8cafb9e0a2ac5f3e40facdd7467f3edb920c646e",
    29: "0af636c74bd927acff9b14ba4d34460c84c2c273b738d915f8921af7117f9b78",
    39: "86a4c95bf46660083a3375a51a3883ea05fd60bc74b09a2f538cc70afc7e5a42",
    40: "e2bbd48c0404c138471ea4f40f104ab1daaea4b98e537cb98300ca3cc6915dd9",
    41: "6b8f10abc6badc9883682b4263c9d4e9116d9d8291f340de2c36c2777e8c9c5c",
    43: "086d32c459cdbcb9fecc86d64bd90469f46e6b8cf77b30940263dafa4d861dda",
    44: "c5b1562715a0dcc9a607de9ac20c705e5f38a49a181addcd0b23a68230cc7709",
    49: "c21a04c9374961ec648fef371ef89c84372931f7b4efa1baae629128e96ccd6b",
    50: "f96af7303711b85b967457e547fe3b8b26249f82e3d93c3b890ab06c92e7f1d2",
    51: "9c820cab5045e45d0e7665c46370fd38bf377ce6b667aa62c0efabae22db7af6",
    52: "235bdb41b5069735be6be75c566c994b3383f296b6a53394a136ff0fcb8166c2",
    53: "38c5074712837ff17cd6dec648e1b08d5c616bbb3fb2a5fa03406c5375be786c",
    54: "0b5afc3f3dd3a0bc326ea2cb1d7657af85acc590ba016db9a9d0396f2ee35484",
    57: "52f70b403eaef9d82b59a5e1f2f1c46c54b006cb1f1fc3b721d08116e0b3d9c9",
    58: "7920d03d28443d0e31a0309b0d598288ab674f25d975aaa9d529d8a32e7be5ea",
    59: "ecf2f850c5851c974557c0fb17695f2edd13c47ec55c88a7d50605f369150545",
    60: "43803d7cc030129ebeea157399bd5ea76217f133ab06639bf9faad374b702703",
    61: "79284ce68ac2da33800cddb2097182a207d07bfe0568af6ffef7cf323992386e",
    62: "c4a05754ba9130b77a1d853a0d4c7a313f53354a1ed5f74c837dea906f0505f7",
    65: "f917e99db3c421f4b71c65aa1664d6d01fc1511e7c7fb214fb4f5b16a043976b",
    66: "99b7cc268319189cdf01516e1b0b56a263b199ee1e99ca384ed50849bc7ec6b5",
    67: "5296898541ccf4fc62fe0be3efe611c009c1bd05491604d3a4d356b241b75ca1",
    68: "9099b83ce18218002b4e2db65edecd2e6ffb9cc1f4830ef9af0a70fdb381ffbf",
    69: "026fe9c7301dc51265bce0bc7ceaee8a6e32b3c1c7c4c60f79061b37dc877fbd",
    73: "d93cc4e7cff27b412f056654f55d122864326213246a7656a60034b380c73bc4",
    74: "206b996a996887a17af9d9f42aa912df4c983293e5d5502e506b593523f76a3d",
    75: "6dfc1de7e1f8f9dd081cdf4a20a8ee74c10e2b24460a577fbf654b0cd38eaaba",
    76: "eb1b6669f699b3ad3cfea81f81c2e85c9ccecad8a72141ec5141200c892077fa",
}


def test_all_other_lessons_render_byte_for_byte_unchanged():
    import hashlib

    packs = load_lessons(REAL_PACKS)
    changed = []
    for lid, expected_hash in sorted(_BASELINE_OTHER_LESSON_HASHES.items()):
        lesson = packs[lid]
        html = _console(
            lesson=lesson,
            current_stage=lesson.stage_order[0],
            predict_choices=lesson.choices,
        )
        got = hashlib.sha256(html.encode("utf-8")).hexdigest()
        if got != expected_hash:
            changed.append((lid, expected_hash[:12], got[:12]))
    assert not changed, f"lessons other than 02 changed HTML: {changed}"
