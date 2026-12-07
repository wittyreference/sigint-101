# ABOUTME: Pins the 800x480 instrument layout rules for the provenance, PPM and tune panels.
# ABOUTME: Checks dimensions, text wrapping and type without measuring a rendered page.

import io
import re
import struct
import textwrap
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import NamedTuple

import pytest

from sigint101 import ppm
from sigint101.lessons import load_lessons
from sigint101.operate import INSTRUMENTS, instrument
from tests.test_templates import (
    REAL_PACKS,
    SCREEN_HEIGHT_PX,
    _console,
    _css_decl,
    _css_rules,
    _decls,
    _render,
    _section,
    _selectors,
    _status,
)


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


@dataclass
class _Element:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    text: str = ""

    @property
    def classes(self):
        return self.attrs.get("class", "").split()

    def descendants(self):
        for child in self.children:
            yield child
            yield from child.descendants()


class _LayoutHTML(HTMLParser):
    """Keep the nesting and boolean attributes of the rendered instrument."""

    def __init__(self, html):
        super().__init__()
        self.root = _Element("")
        self.stack = [self.root]
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        node = _Element(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in {"br", "hr", "img", "input", "link", "meta"}:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].text += data


def _one(elements, cls):
    found = [el for el in elements if cls in el.classes]
    assert len(found) == 1, (cls, len(found))
    return found[0]


def _length(value, font_px=None):
    if value.startswith("var("):
        value = _css_decl(".app", value[4:-1])
    if value == "0":
        return 0
    amount, unit = re.fullmatch(r"([\d.]+)(px|em)", value).groups()
    return float(amount) * (font_px if unit == "em" else 1)


def _px_decl(selector, prop):
    return _length(_css_decl(selector, prop).split()[0])


def _box_values(value):
    parts = [_length(part) for part in value.split()]
    if len(parts) == 1:
        return parts * 4
    if len(parts) == 2:
        return parts * 2
    if len(parts) == 3:
        return [*parts, parts[1]]
    return parts


def _restart_style(row, wrap, key):
    """Cascade the class rules for a resting key, including a matching row :has() override."""
    matches = []
    for selectors, body in _css_rules():
        for selector in _selectors(selectors):
            match = re.fullmatch(
                r"(?:(\.[\w-]+)(?::has\(([^()]*)\))?\s+(>\s*)?)?"
                r"(\.[\w-]+)(\[hidden\])?", selector,
            )
            if not match:
                continue
            ancestor, has, direct, target, hidden = match.groups()
            if target[1:] not in key.classes or (hidden and "hidden" not in key.attrs):
                continue
            if ancestor:
                containers = [wrap] if direct else [wrap, row]
                containers = [el for el in containers if ancestor[1:] in el.classes]
                if has:
                    containers = [
                        el for el in containers
                        if any(part[1:] in child.classes for part in _selectors(has)
                               for child in el.descendants())
                    ]
                if not containers:
                    continue
            matches.append((1 + bool(ancestor) + bool(has) + bool(hidden), body))
    style = {}
    for _, body in sorted(matches, key=lambda rule: rule[0]):
        style.update(_decls(body))
    return style


def _rack_row_size(command_lines):
    pad_top, pad_right, pad_bottom, pad_left = _box_values(_css_decl(".rack", "padding"))
    width = (800 - pad_left - pad_right - _px_decl(".rack", "gap")
             - _px_decl(".rack__chooser", "width"))
    tune_height = max(_px_decl(".rack__tune .tune-btn", "height"),
                      _px_decl(".rack__tune .tune__dial", "min-height"))
    body_line_height = float(_css_decl("body", "line-height"))
    log_height = (_px_decl(".rack__log", "font-size") * body_line_height
                  + _px_decl(".rack__log", "padding-top") + _px_decl(".rack__log", "border-top"))
    command_height = 0
    if command_lines:
        top, _, bottom, _ = _box_values(_css_decl(".cmdstrip", "padding"))
        command_height = (
            command_lines * _px_decl(".cmdstrip", "font-size")
            * float(_css_decl(".cmdstrip", "line-height")) + top + bottom
            + 2 * _px_decl(".cmdstrip", "border")
        )
    gaps = (2 + bool(command_lines)) * _px_decl(".rack__bench", "gap")
    height = (SCREEN_HEIGHT_PX - _px_decl(".statusbar", "height") - pad_top - pad_bottom
              - tune_height - log_height - command_height - gaps)
    return width, height


class _Rect(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float

    def contains(self, other):
        return (self.left <= other.left <= other.right <= self.right
                and self.top <= other.top <= other.bottom <= self.bottom)

    def overlaps(self, other):
        return (max(self.left, other.left) < min(self.right, other.right)
                and max(self.top, other.top) < min(self.bottom, other.bottom))


def _stalled_rects(row, panel, size):
    wrap = _one(row.children, "waterfall-wrap")
    side_classes = {cls for el in row.children for cls in el.classes} & {"prov-panel", "ppm-panel"}
    assert side_classes == ({panel} if panel else set())
    row_overrides = ".rack__row" if "rack__row" in row.classes else ".instrument__row"
    pad_top, pad_right, pad_bottom, pad_left = _box_values(
        _css_decl(row_overrides, "padding") or _css_decl(".instrument__row", "padding") or "0")
    width, height = size
    width -= pad_left + pad_right
    height -= pad_top + pad_bottom
    if panel:
        side = _one(row.children, panel)
        assert side.tag == "aside"
        panel_width = _length(_css_decl("." + panel, "flex").split()[-1])
        assert panel_width == 320
        gap = _css_decl(row_overrides, "gap") or _css_decl(".instrument__row", "gap")
        width -= panel_width + _length(gap.split()[-1])

    canvas = _one(wrap.children, "waterfall")
    badge = _one(wrap.children, "badge")
    key = _one(wrap.children, "waterfall__restart")
    axis = _one(wrap.children, "waterfall__axis")
    assert canvas.tag == "canvas" and "data-tune" in canvas.attrs
    assert key.tag == "button" and {"data-wf-restart", "hidden"} <= key.attrs.keys()
    assert key.text.strip() == "Restart sweep"

    # Model the DOM after a live span has supplied axis labels and the next poll stalls.
    badge.text = "STALLED"
    badge.attrs["class"] = "badge badge--na"
    del key.attrs["hidden"]
    labels = ("88.0 MHz", "98.0 MHz", "108.0 MHz")
    axis.children = [_Element("span", text=label) for label in labels]

    border = _px_decl(".waterfall-wrap", "border")
    inside = _Rect(border, border, width - border, height - border)
    line_height = float(_css_decl("body", "line-height"))

    def text_box(text, font, tracking, pad, edge, leading):
        top, right, bottom, left = _box_values(pad)
        # PT Mono's advance is about 0.6em. Keep the tracking and both rims in the box.
        return (len(text) * (0.6 * font + _length(tracking, font)) + left + right + 2 * edge,
                font * leading + top + bottom + 2 * edge)

    badge_w, badge_h = text_box(
        badge.text, _px_decl(".badge", "font-size"), _css_decl(".badge", "letter-spacing"),
        _css_decl(".badge", "padding"),
        _length(next(_decls(body)["border"].split()[0] for sel, body in _css_rules()
                     if ".badge--na" in _selectors(sel))),
        line_height,
    )
    badge_x = inside.left + _px_decl(".badge", "left")
    badge_y = inside.top + _px_decl(".badge", "top")
    badge_rect = _Rect(badge_x, badge_y, badge_x + badge_w, badge_y + badge_h)

    restart = _restart_style(row, wrap, key)
    assert restart["position"] == "absolute" and restart.get("display") != "none"
    key_w, key_h = text_box(
        key.text.strip(), _px_decl("body", "font-size"), restart["letter-spacing"],
        restart["padding"], _length(restart["border"].split()[0]), line_height,
    )
    key_h = max(key_h, _length(restart["min-height"]))
    key_right = inside.right - _length(restart["right"])
    key_y = inside.top + _length(restart["top"])
    key_rect = _Rect(key_right - key_w, key_y, key_right, key_y + key_h)

    axis_top, _, axis_bottom, _ = _box_values(_css_decl(".waterfall__axis", "padding"))
    axis_h = (axis_top + axis_bottom
              + max(_px_decl(".waterfall__axis", "font-size") * line_height
                    for label in axis.children if label.text))
    axis_y = inside.bottom - _px_decl(".waterfall__axis", "bottom")
    axis_rect = _Rect(inside.left + _px_decl(".waterfall__axis", "left"), axis_y - axis_h,
                      inside.right - _px_decl(".waterfall__axis", "right"), axis_y)
    return restart["top"], inside, badge_rect, key_rect, axis_rect


def _assert_stalled_fit(rects, where):
    _, inside, badge, key, axis = rects
    assert inside.contains(badge), (where, "STALLED badge clipped", badge, inside)
    assert inside.contains(key), (where, "Restart sweep key clipped", key, inside)
    touch_height = _px_decl(".app", "--touch")
    assert key.bottom - key.top >= touch_height, (where, "Restart sweep key too short", key)
    assert not badge.overlaps(axis), (where, "STALLED badge covers labelled axis", badge, axis)
    assert not key.overlaps(axis), (where, "Restart sweep covers labelled axis", key, axis)
    assert not badge.overlaps(key), (where, "STALLED badge and Restart sweep overlap", badge, key)


def _operate_row(key):
    html = _render("operate.html", **_status(), instruments=INSTRUMENTS, inst=instrument(key),
                   freq_hz=98_000_000, flock_tool="tcpdump", text_withheld=False)
    return _one(_LayoutHTML(html).root.descendants(), "rack__row")


@pytest.mark.parametrize(("view", "panel"), [("health", "prov-panel"), ("clock", "ppm-panel")],
                         ids=["health", "clock"])
def test_stalled_side_panel_rack_keeps_badge_and_restart_clear(view, panel):
    wide = _stalled_rects(_operate_row("waterfall"), None, _rack_row_size(command_lines=2))
    assert wide[0] == "8px"
    _assert_stalled_fit(wide, "/operate/waterfall")

    lesson_html = _console(lesson=load_lessons(REAL_PACKS)[4], current_stage="try")
    lesson_row = _one(_LayoutHTML(_section(lesson_html, "try")).root.descendants(),
                      "instrument__row")
    _, right, _, left = _box_values(_css_decl(".stage-panel", "padding"))
    lesson = _stalled_rects(lesson_row, "ppm-panel",
                            (800 - left - right, _px_decl(".instrument__row", "height")))
    assert lesson[0] == "8px"
    _assert_stalled_fit(lesson, "/lesson/4 Try")

    for command_lines in (2, 0):
        rack = _stalled_rects(_operate_row(view), panel, _rack_row_size(command_lines))
        _assert_stalled_fit(rack, f"/operate/{view}, {command_lines} command lines")


def test_ppm_detail_has_a_bounded_scroll_row_in_the_lesson():
    assert _css_decl(".instrument__row", "height") == "120px"
    assert _css_decl(".ppm__detail", "white-space") == "pre-line"
    rows = _css_decl(".ppm-panel", "grid-template-rows")
    detail = (_css_decl(".ppm__detail", "min-height"), _css_decl(".ppm__detail", "overflow-y"))
    assert (rows.replace(", ", ",") if rows else rows, *detail) == (
        "auto auto auto minmax(0,1fr)", "0", "auto")


@pytest.mark.parametrize("sample", [1000, 0], ids=["below-threshold", "exact-zeros"])
def test_ppm_ordinary_refusal_fits_the_lesson_detail(sample):
    def capture(*, seconds, **_):
        return io.BytesIO(struct.pack("<h", sample) * int(ppm.DEMOD_RATE * seconds))

    result = ppm.measure_pilot_ppm(hz=106_500_000, seconds=2.0, capture=capture, temp=None)
    assert result["ppm"] is None
    reason = result["reason"]
    if sample:
        assert reason.startswith(("no 19 kHz pilot", "no clear 19 kHz pilot"))
        assert all(word in reason.lower() for word in ("shoulders", "mono", "weak"))
        assert result["pilot_ratio_db"] < ppm.MIN_PILOT_DB
    else:
        assert all(word in reason for word in ("exact zeros", "noise"))

    lines = textwrap.wrap(reason, width=24)
    assert len(lines) <= 4, f"200 px detail needs {len(lines)} lines: {lines}"
    if sample:
        ratio = result["pilot_ratio_db"]
        assert reason == (
            f"no clear 19 kHz pilot: {ratio:.1f} dB above its shoulders. Mono or too weak."
        )
    else:
        assert reason == "rtl_fm sent exact zeros — no receiver noise; nothing to measure"
