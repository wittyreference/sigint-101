# ABOUTME: Pins the 800x480 instrument layout rules for the provenance, PPM and tune panels.
# ABOUTME: Checks dimensions, text wrapping and type without measuring a rendered page.

import pytest

from tests.test_templates import _css_decl


@pytest.mark.parametrize("panel", [".prov-panel", ".ppm-panel"])
def test_panel_leaves_room_for_text_beside_the_key(panel):
    assert _css_decl(panel, "flex") == "0 0 320px"
    assert _css_decl(panel, "grid-template-columns") == "minmax(0, 1fr) 96px"


def test_provenance_verdict_uses_the_compact_font_size():
    assert _css_decl(".prov__verdict", "font-size") == "16px"


def test_provenance_metadata_can_wrap():
    assert _css_decl(".prov__meta", "flex-wrap") == "wrap"
    assert _css_decl(".prov__meta", "white-space") == "normal"


def test_ppm_detail_preserves_the_line_break():
    assert _css_decl(".ppm__detail", "white-space") == "pre-line"


def test_tune_dial_stretches_to_the_height_of_the_keys():
    assert _css_decl(".tune__dial", "align-self") == "stretch"
    assert _css_decl(".tune__dial", "min-height") == "var(--touch)"


def test_tune_frequency_digits_have_room_within_the_dial():
    assert _css_decl(".tune__freq", "font-size") == "26px"
    assert _css_decl(".tune__freq", "line-height") == "1.15"


def test_tune_keys_use_the_monospace_font():
    assert _css_decl(".tune-btn", "font-family") == "var(--font-mono)"


@pytest.mark.parametrize("clock", [".find-screen__clock", ".solo-hunt__clock"])
def test_instrument_clocks_use_the_dials_line_height(clock):
    assert _css_decl(clock, "line-height") == "1.15"
