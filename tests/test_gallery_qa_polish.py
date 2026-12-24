# ABOUTME: Pins the gallery QA checks for readable controls and whole figures and tiles.
# ABOUTME: Measures the shipped CSS and in-process course screens at the 800x480 kiosk size.

import json
import re
from html import unescape
from itertools import product

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.units import UNITS
from tests.test_app import _drive_sim
from tests.test_platform_layout import (
    DOM,
    THEMES,
    NoGauge,
    _check_walk,
    _ev,
    _open,
    _panel_order,
    _probe,
    _seek,
    _walk,
)
from tests.test_platform_layout import browser as browser
from tests.test_platform_layout import course as course
from tests.test_templates import _contrast, _theme_tokens
from tests.test_theme_accessibility import _all_rules, _decls_for

pytestmark = pytest.mark.slow

REVIEW = "/exam/review/T7B06?choice=B"
PRACTICE = "/exam/sim"
PRACTICE_RESULTS = "/exam/sim/results"
UNIT_SLUGS = ("baofeng", "orbic-rayhunter")


@pytest.fixture(scope="module")
def other_pages(tmp_path_factory):
    data = tmp_path_factory.mktemp("gallery-qa-data")
    app = create_app(data_dir=data, probe=lambda: RadioProbe(False, "lsusb", "layout test"),
                     list_devices=lambda: (), battery_gauge=NoGauge(),
                     power_notice_path=data / "power-notice", recordings_dir=data / "recordings")
    units = {unit.slug: unit for unit in UNITS}
    with TestClient(app) as client:
        def page(route):
            reply = client.get(route, follow_redirects=False)
            assert reply.status_code == 200, (route, reply.status_code)
            return reply.text

        routes = ("/exam", REVIEW, "/capture", "/operate/health", "/operate/ism", "/operate/meteor")
        pages = {route: page(route) for route in routes}
        practice = client.get(PRACTICE, follow_redirects=False)
        if practice.status_code == 200:
            pages[PRACTICE] = practice.text
        results_route = _drive_sim(client)
        assert results_route == PRACTICE_RESULTS, results_route
        pages[PRACTICE_RESULTS] = page(PRACTICE_RESULTS)

        unit_pages = {}
        for slug in UNIT_SLUGS:
            unit = units[slug]
            route = f"/unit/{unit.id}"
            unit_pages[route, "fresh"] = page(route)
            for lesson_id in unit.lesson_ids:
                if lesson_id in app.state.lessons:
                    app.state.progress.mark_completed(lesson_id)
            unit_pages[route, "completed"] = page(route)

        receipt = app.state.capture.store.save(b"test capture", b"{}")
        capture_with_clip = page("/capture")
        deletion = client.post("/api/capture/delete", json={"id": receipt["id"]})
        assert deletion.status_code == 200 and deletion.json()["deleted"] == receipt["id"]
    return pages, unit_pages, practice.status_code, (capture_with_clip, deletion.json())


def _report(offenders):
    assert not offenders, "\n" + "\n".join(offenders)


def _ink_contrast(first, second):
    def luminance(ink):
        srgb = [channel / 255 for channel in ink]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
        return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def _red_only(ink):
    red, green, blue = ink
    return red > max(green, blue) and abs(green - blue) <= 1


CONTROL_COLOURS = r"""
// Convert CSSOM colours to sRGB without rounding the alpha or the composited ink.
const swatch = document.createElement('span');
swatch.hidden = true;
document.body.append(swatch);
const colours = new Map();
function rgba(css) {
  if (!colours.has(css)) {
    const srgb = /^(rgba?\(|color\(srgb )(.+)\)$/;
    let match = css.match(srgb);
    if (!match) {
      swatch.style.color = `color(from ${css} srgb r g b / alpha)`;
      match = getComputedStyle(swatch).color.match(srgb);
    }
    const [r, g, b, a = 1] = match[2].split(/[ ,/]+/).map(Number);
    const scale = match[1].startsWith('rgb') ? 1 : 255;
    colours.set(css, [r * scale, g * scale, b * scale, a]);
  }
  return colours.get(css);
}
const app = $('.app');
const appBackground = rgba(getComputedStyle(app).backgroundColor).slice(0, 3);
const composite = ([r, g, b, alpha], background) =>
  [r, g, b].map((channel, i) => channel * alpha + background[i] * (1 - alpha));

function coloursFor(el, style) {
  let opacity = 1;
  const layers = [];
  for (let ancestor = el; ancestor; ancestor = ancestor.parentElement) {
    const ancestorStyle = getComputedStyle(ancestor);
    opacity *= Number(ancestorStyle.opacity);
    if (layers.at(-1)?.[3] !== 1) layers.push(rgba(ancestorStyle.backgroundColor));
  }
  // The CRT overlay is below .content and can only darken the unfilled background.
  const background = layers.reduceRight((under, layer) => composite(layer, under), appBackground);
  const [r, g, b, alpha] = rgba(style.color);
  return {background, ink: composite([r, g, b, alpha * opacity], background)};
}
"""

CONTROLS = CONTROL_COLOURS + r"""
await frame();
// This is the disabled state meteor.js sets while listening.
const listen = $('[data-meteor-listen]');
if (listen) listen.disabled = true;
const controls = [];
for (const el of $$('button, a.btn').filter(visible)) {
  const box = rect(el);
  if (!w(box) || !h(box) || !unclipped(el, box)) continue;
  const disabled = el.disabled || el.getAttribute('aria-disabled') === 'true';
  const secondary = el.matches('.btn--secondary, .btn--prev, .exam__sim-link, .exam__skip');
  if (!disabled && !secondary) continue;
  const style = getComputedStyle(el);
  const after = getComputedStyle(el, '::after');
  controls.push({
    label: `.${[...el.classList].join('.')} ${JSON.stringify(el.textContent.trim())}`,
    disabled: !!disabled,
    commit: el.matches('.btn-commit'),
    capture: el.matches('.prov__capture'),
    replay: el.matches('[data-replay-toggle]'),
    meteor: el.matches('[data-meteor-listen]'),
    border: style.borderTopStyle,
    bordered: [style.borderTopWidth, style.borderRightWidth,
               style.borderBottomWidth, style.borderLeftWidth].some(width => parseFloat(width) > 0),
    cursor: el.matches('.btn--primary') && after.visibility !== 'hidden' &&
      after.display !== 'none' && after.content !== 'none',
    ...coloursFor(el, style),
  });
}
swatch.remove();
return controls;
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a3_disabled_controls_read_and_differ(course, browser, other_pages, theme):
    _, lesson_pages, _ = course
    pages, _, _, _ = other_pages
    screens = [
        ("/lesson/1", ("demo", 0), lesson_pages[1]["walk"]),
        ("/lesson/1", ("demo", 1), lesson_pages[1]["walk"]),
        ("/lesson/1", "predict", lesson_pages[1]["walk"]),
        ("/lesson/10", "demo", lesson_pages[10]["walk"]),
        ("/lesson/10", "try", lesson_pages[10]["walk"]),
        ("/lesson/10", "observe", lesson_pages[10]["walk"]),
        ("/exam", "question", pages["/exam"]),
        ("/capture", "load", pages["/capture"]),
        ("/operate/health", "load", pages["/operate/health"]),
        ("/operate/ism", "load", pages["/operate/ism"]),
        ("/operate/meteor", "load", pages["/operate/meteor"]),
    ]
    offenders, disabled_inks, enabled_inks = [], [], []
    for route, stage_spec, html in screens:
        stage, occ = stage_spec if isinstance(stage_spec, tuple) else (stage_spec, 0)
        _open(browser, html, theme)
        if route.startswith("/lesson/"):
            _seek(browser, stage, occ)
        controls = _probe(browser, CONTROLS)
        disabled = [control for control in controls if control["disabled"]]
        enabled = [control for control in controls if not control["disabled"]]
        at = f"{route}:{stage}:{theme}"

        if stage in ("predict", "question"):
            if not any(control["commit"] for control in disabled):
                offenders.append(f"{at}: fixture lacks a visible disabled .btn-commit")
            if not enabled:
                offenders.append(f"{at}: fixture lacks a visible enabled secondary control")
        if route == "/capture" and not disabled:
            offenders.append(f"{at}: fixture lacks a visible disabled button")
        if route == "/operate/health" and not any(control["capture"] for control in disabled):
            offenders.append(f"{at}: fixture lacks a visible disabled .prov__capture")
        if route in ("/lesson/10", "/operate/ism") and not any(c["replay"] for c in disabled):
            offenders.append(f"{at}: fixture lacks a visible disabled [data-replay-toggle]")
        if route == "/operate/meteor" and not any(c["meteor"] for c in disabled):
            offenders.append(f"{at}: fixture lacks a visible disabled [data-meteor-listen]")

        for control in disabled:
            ink = control["ink"]
            ratio = _ink_contrast(ink, control["background"])
            label = f"{at}: {control['label']}"
            disabled_inks.append((label, ink))
            if ratio < 3:
                offenders.append(f"{label}: label contrast {ratio:.2f}:1 < 3:1")
            if control["bordered"] and control["border"] != "dashed":
                offenders.append(f"{label}: {control['border']} border, expected dashed "
                                 f"(label contrast {ratio:.2f}:1)")
            if control["cursor"]:
                offenders.append(f"{label}: visible ::after cursor (label contrast {ratio:.2f}:1)")
            if theme == "red-night" and not _red_only(ink):
                rgb = ", ".join(f"{channel:.1f}" for channel in ink)
                offenders.append(f"{label}: rgb({rgb}) is not red only ({ratio:.2f}:1)")
        enabled_inks.extend((f"{at}: {control['label']}", control["ink"]) for control in enabled)

    for (disabled, disabled_ink), (enabled, enabled_ink) in product(disabled_inks, enabled_inks):
        ratio = _ink_contrast(disabled_ink, enabled_ink)
        if ratio < 1.5:
            offenders.append(f"{disabled}: disabled vs enabled ink {ratio:.2f}:1 < 1.5:1 "
                             f"({enabled})")
    _report(offenders)


def test_a3_no_disabled_rule_dims_by_opacity():
    offenders = []
    for selector, body in _all_rules():
        if ":disabled" not in selector:
            continue
        # Check each declaration, including one overridden later in the same rule.
        for declaration in body.split(";"):
            opacity = _decls_for(".control", f".control {{{declaration}}}").get("opacity")
            if opacity is None:
                continue
            value = opacity.removesuffix("!important").strip()
            try:
                number = float(value.rstrip("%")) / (100 if value.endswith("%") else 1)
            except ValueError:
                number = None
            if number != 1:
                offenders.append(f"app.css: {selector}: opacity {opacity}, expected 1")
    _report(offenders)


def test_a3_red_night_secondary_tiers_reach_six_to_one():
    tokens = _theme_tokens("red-night")
    offenders = []
    for tier in ("--fg-dim", "--fg-mute"):
        ink = tokens[tier]
        red, green, blue = bytes.fromhex(ink.removeprefix("#"))
        if not red > green == blue:
            offenders.append(f"app.css:red-night: {tier} {ink} is not red only")
        for surface in ("--bg", "--surface", "--surface-2", "--surface-3"):
            ratio = _contrast(ink, tokens[surface])
            if ratio < 6:
                offenders.append(f"app.css:red-night: {tier} on {surface}: {ratio:.2f}:1 < 6:1")
    _report(offenders)


BOXES = """
const px = n => `${n.toFixed(2)}px`;
const overflow = (box, bounds) => Math.max(0, bounds[0] - box[0], bounds[1] - box[1],
                                           box[2] - bounds[2], box[3] - bounds[3]);
const boxDistance = (a, b) => Math.hypot(Math.max(0, a[0] - b[2], b[0] - a[2]),
                                         Math.max(0, a[1] - b[3], b[1] - a[3]));
const words = el => el.textContent.trim().replace(/\\s+/g, ' ');
const quoted = el => JSON.stringify(words(el));
"""


CAPTURE_DELETE_KEYS = BOXES + CONTROL_COLOURS + r"""
const clip = $('.capture__clip-btn');
if (!part(clip)?.hit || clip.disabled || words(clip) !== 'Delete') {
  return {offenders: ['saved clip has no tappable Delete key'], keys: []};
}
clip.click();
const selector = '.capture__clip--confirm .capture__clip-btn';
const enabled = $$(selector);
if (enabled.map(words).join('/') !== 'Delete/Keep' ||
    enabled.some(key => key.disabled || !part(key)?.hit)) {
  return {offenders: ['confirmation row lacks tappable Delete and Keep keys'], keys: []};
}
const enabledBoxes = enabled.map(rect);
// Hold the browser's POST and release it with the response from the in-process route.
const fetchFixture = window.fetch;
let request, release;
window.fetch = (input, opts) => {
  if (input === '/api/capture/delete' && opts.method === 'POST') {
    request = JSON.parse(opts.body);
    return new Promise(resolve => { release = resolve; });
  }
  return fetchFixture(input, opts);
};

const offenders = [], keys = [];
try {
  enabled[0].click();
  await frame();
  const pending = $$(selector);
  if (request?.id !== deletion.deleted || pending.map(words).join('/') !== 'Delete/Keep' ||
      pending.some(key => !key.disabled)) {
    offenders.push('confirmed POST did not leave both Delete and Keep disabled while pending');
  } else {
    const secondary = getComputedStyle(app).getPropertyValue('--fg-dim').trim();
    const secondaryInk = rgba(secondary).slice(0, 3);
    for (const [index, key] of pending.entries()) {
      const box = rect(key), bounds = clientBox(key), before = enabledBoxes[index];
      const label = `.capture__clip-btn ${quoted(key)} (${px(w(box))} by ${px(h(box))})`;
      const lines = lineRects(key);
      if (!lines.length) offenders.push(`${label}: no visible label text`);
      for (const {box: line, el} of lines) {
        const spill = overflow(line, bounds);
        const [left, top, right, bottom] = line;
        const clipped = !unclipped(el, line) || [left + .5, right - .5].some(x =>
          [top + .5, bottom - .5].some(y => !key.contains(document.elementFromPoint(x, y))));
        if (spill > .5 || clipped) {
          offenders.push(`${label}: ${px(w(line))} by ${px(h(line))} label clipped ` +
                         `(${px(spill)} outside key padding box)`);
        }
      }
      if (w(box) < 71.5 || h(box) < 71.5 ||
          Math.abs(w(box) - w(before)) > .5 || Math.abs(h(box) - h(before)) > .5) {
        offenders.push(`${label}: expected enabled size ${px(w(before))} by ${px(h(before))} ` +
                       'and at least 72px on each side');
      }
      const style = getComputedStyle(key);
      if (Number(style.opacity) !== 1) {
        offenders.push(`${label}: opacity ${style.opacity}, expected 1`);
      }
      if (style.borderTopStyle !== 'dashed' || style.borderTopWidth !== '2px') {
        offenders.push(`${label}: ${style.borderTopWidth} ${style.borderTopStyle} border, ` +
                       'expected 2px dashed');
      }
      keys.push({label, secondaryInk, ...coloursFor(key, style)});
    }
  }
} finally {
  window.fetch = fetchFixture;
  if (release) {
    release(new Response(JSON.stringify(deletion)));
    await frame();
  }
  swatch.remove();
}
return {offenders, keys};
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a3_pending_clip_delete_keys_fit_and_read(browser, other_pages, theme):
    _, _, _, (html, deletion) = other_pages
    _open(browser, html, theme)
    result = _probe(browser, f"const deletion = {json.dumps(deletion)};\n" + CAPTURE_DELETE_KEYS)
    offenders = result["offenders"]
    for key in result["keys"]:
        label = key["label"]
        ink = key["ink"]
        ratio = _ink_contrast(ink, key["background"])
        if ratio < 3:
            offenders.append(f"{label}: label contrast {ratio:.2f}:1 < 3:1")
        tier_ratio = _ink_contrast(ink, key["secondaryInk"])
        if tier_ratio < 1.5:
            offenders.append(f"{label}: disabled vs enabled ink {tier_ratio:.2f}:1 < 1.5:1")
        if theme == "red-night" and not _red_only(ink):
            rgb = ", ".join(f"{channel:.1f}" for channel in ink)
            offenders.append(f"{label}: rgb({rgb}) is not red only")
    _report([f"/capture:delete pending:{theme}: {issue}" for issue in offenders])


WORKED_SCOPE = BOXES + r"""
const worked = $$('.worked-adsb', panel()).filter(visible);
if (worked.length !== 1) return [`expected one visible .worked-adsb, found ${worked.length}`];
const scope = worked[0], bounds = clientBox(scope);
const offenders = [];
const plot = $('.radar__plot', scope);
if (visible(plot)) {
  const box = rect(plot), shortSide = Math.min(w(box), h(box));
  if (shortSide < 108) offenders.push(`.radar__plot shorter side ${px(shortSide)} < 108px`);
} else {
  offenders.push('.radar__plot is missing or hidden');
}

const ring = $$('.radar__grid circle', scope).filter(visible)
  .sort((a, b) => b.r.baseVal.value - a.r.baseVal.value)[0];
const labels = $$('.radar__compass, .radar__plane-label, .radar__ring-label', scope)
  .filter(visible);
for (const [index, label] of labels.entries()) {
  for (const other of labels.slice(index + 1)) {
    const gap = boxDistance(rect(label), rect(other));
    if (gap < 2) offenders.push(`${quoted(label)} to ${quoted(other)}: ${px(gap)} < 2px`);
  }
}
if (ring) {
  const ringBox = rect(ring), radius = w(ringBox) / 2;
  const center = [(ringBox[0] + ringBox[2]) / 2, (ringBox[1] + ringBox[3]) / 2];
  const style = getComputedStyle(ring);
  const scale = style.vectorEffect === 'non-scaling-stroke' ? 1 : radius / ring.r.baseVal.value;
  const stroke = style.stroke === 'none' ? 0 : parseFloat(style.strokeWidth) * scale;
  if (stroke < 1) offenders.push(`.radar__grid outer ring stroke ${px(stroke)} < 1px`);

  const innerEdge = radius - stroke / 2, outerEdge = radius + stroke / 2;
  for (const label of labels) {
    const [left, top, right, bottom] = rect(label);
    const [cx, cy] = center;
    const nearest = boxDistance([cx, cy, cx, cy], [left, top, right, bottom]);
    const farthest = Math.hypot(Math.max(Math.abs(left - cx), Math.abs(right - cx)),
                                Math.max(Math.abs(top - cy), Math.abs(bottom - cy)));
    if (label.matches('.radar__plane-label') && farthest >= innerEdge) {
      offenders.push(`.radar__plane-label ${quoted(label)}: far corner ${px(farthest)} ` +
                     `at or beyond inner edge ${px(innerEdge)}`);
    }
    if (nearest < outerEdge && farthest > innerEdge) {
      offenders.push(`${label.getAttribute('class')} ${quoted(label)}: spans radii ` +
                     `${px(nearest)} to ${px(farthest)}, crossing outer ring ` +
                     `${px(innerEdge)} to ${px(outerEdge)}`);
    }
  }
} else {
  offenders.push('.radar__grid has no visible outer ring');
}

const ringLabels = labels.filter(el => el.matches('.radar__ring-label'));
if (ringLabels.length !== 1) {
  offenders.push(`expected one visible .radar__ring-label, found ${ringLabels.length}`);
}
for (const label of ringLabels) {
  const text = words(label);
  if (!/\d/.test(text) || !/\bnm\b/i.test(text)) {
    offenders.push(`.radar__ring-label ${quoted(label)}: expected a distance in nm`);
  }
  const spill = overflow(rect(label), bounds);
  if (spill > 0) {
    offenders.push(`.radar__ring-label ${quoted(label)}: ${px(spill)} outside panel`);
  }
}

const expected = activeStage() === 'observe' ? ['A 8,000 ft', 'B 12,350 ft'] : ['A 8,000 ft'];
const planes = labels.filter(el => el.matches('.radar__plane-label')).map(el => words(el));
if (JSON.stringify(planes) !== JSON.stringify(expected)) offenders.push(planes);
if ($$('.radar__plane', scope).filter(visible).length !== expected.length)
  offenders.push('wrong number of visible dots');
return offenders;
"""


def test_a3_worked_scope_is_large_and_labelled(course, browser):
    _, pages, _ = course
    _open(browser, pages[13]["walk"], "dark")
    offenders = []
    for stage in ("demo", "try", "observe"):
        _seek(browser, stage, 1)
        offenders.extend(f"/lesson/13:{stage}:dark: {issue}"
                         for issue in _probe(browser, WORKED_SCOPE))
    _report(offenders)


NYQUIST = BOXES + r"""
const svg = $('[data-visual="nyquist-foldback"] svg', panel());
if (!visible(svg)) return ['nyquist-foldback: SVG is missing or hidden'];
const texts = $$('text', svg);
const title = texts.find(el => words(el).startsWith('Signed I/Q window'));
const arc = $$('path', svg).find(el => getComputedStyle(el).strokeDasharray !== 'none');
const offenders = [];

function screenStroke(el) {
  const style = getComputedStyle(el), matrix = el.getScreenCTM();
  const scale = style.vectorEffect === 'non-scaling-stroke' ? 1 : Math.hypot(matrix.a, matrix.b);
  return style.stroke === 'none' ? 0 : parseFloat(style.strokeWidth) * scale;
}

if (title && arc && visible(title) && visible(arc)) {
  const titleBox = rect(title), matrix = arc.getScreenCTM(), length = arc.getTotalLength();
  const required = screenStroke(arc) / 2 + 1;
  let closest = Infinity;
  // Include the endpoint even when the total length is not a multiple of two.
  for (let d = 0; d <= length + 2; d += 2) {
    const {x, y} = arc.getPointAtLength(Math.min(d, length)).matrixTransform(matrix);
    closest = Math.min(closest, boxDistance([x, y, x, y], titleBox));
  }
  if (closest < required) {
    offenders.push(`dashed arc to ${quoted(title)}: ${px(closest)} < ${px(required)} clearance`);
  }
} else {
  offenders.push('nyquist-foldback: missing visible Signed I/Q window title or dashed arc');
}

const lines = $$('line', svg).filter(visible).map((line, index) => {
  const half = screenStroke(line) / 2;
  const bounds = rect(line).map((edge, i) => edge + (i < 2 ? -half : half));
  return {index, bounds};
});
function checkOverlap(label, a, b) {
  const width = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  const height = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  if (width > 0 && height > 0) offenders.push(`${label}: overlap ${px(width)} by ${px(height)}`);
}
const visibleTexts = texts.filter(visible), bounds = rect(svg);
for (const [index, text] of visibleTexts.entries()) {
  const box = rect(text), spill = overflow(box, bounds);
  if (spill > 0) offenders.push(`${quoted(text)}: ${px(spill)} outside SVG`);
  for (const line of lines) {
    checkOverlap(`${quoted(text)} vs line ${line.index + 1}`, box, line.bounds);
  }
  for (const other of visibleTexts.slice(index + 1)) {
    checkOverlap(`${quoted(text)} vs ${quoted(other)}`, box, rect(other));
  }
}
return offenders;
"""


def test_a3_nyquist_figure_clears_title_and_axis(course, browser):
    _, pages, _ = course
    _open(browser, pages[23]["walk"], "dark")
    _seek(browser, "demo")
    _report([f"/lesson/23:demo:dark: {issue}" for issue in _probe(browser, NYQUIST)])


def test_a3_phase_figure_labels_flips_not_bits(course):
    _, pages, _ = course
    at = '/lesson/12:frame:HTML: [data-visual="phase-clock-hand"]'
    figure = re.search(r'<figure\b[^>]*data-visual="phase-clock-hand"[^>]*>(.*?)</figure>',
                       pages[12]["walk"], re.S)
    assert figure, f"{at} is missing"
    labels = [unescape(re.sub(r"<[^>]+>", "", text)).strip()
              for text in re.findall(r"<text\b[^>]*>(.*?)</text>", figure[1], re.S)]
    offenders = [f"{at}: absolute-bit label {label!r}"
                 for label in labels if re.search(r"\bbits?\b", label, re.I)]
    for angle in ("0°", "180°"):
        if angle not in labels:
            offenders.append(f"{at}: missing exact angle label {angle!r}")
    if not any("flip" in label.lower() for label in labels):
        offenders.append(f"{at}: no 'flip' caption")
    _report(offenders)


UNIT_TILES = BOXES + r"""
const grid = $('.tiles'), tiles = grid ? $$('.tile', grid) : [];
if (!tiles.length) return ['.tiles: no tiles rendered'];
const gridBounds = clientBox(grid), gridBottom = gridBounds[3];
const offenders = [];
const gridOverflow = grid.scrollHeight - grid.clientHeight;
if (gridOverflow > 1) {
  offenders.push(`.tiles: ${px(gridOverflow)} vertical overflow ` +
                 `(${grid.scrollHeight}px scroll / ${grid.clientHeight}px client)`);
}
if (grid.scrollTop || grid.scrollLeft) {
  offenders.push(`.tiles: scrolled ${px(grid.scrollLeft)} x ${px(grid.scrollTop)} at load`);
}
for (const tile of tiles) {
  const name = $('.tile__name', tile)?.textContent.trim() || tile.getAttribute('href');
  const tileBox = rect(tile), bottom = tileBox[3];
  const tileSpill = overflow(tileBox, gridBounds);
  if (bottom - gridBottom > 0.5) {
    offenders.push(`.tile ${JSON.stringify(name)}: ${px(bottom - gridBottom)} below grid at load`);
  } else if (tileSpill > 0.5) {
    offenders.push(`.tile ${JSON.stringify(name)}: ${px(tileSpill)} outside grid at load`);
  }
  const bounds = clientBox(tile);
  for (const part of $$('.tile__name, .tile__needs, .tile__bar, .tile__meta', tile)) {
    const spill = overflow(rect(part), bounds);
    if (spill > 0.5) {
      const element = `.tile ${JSON.stringify(name)} .${part.classList[0]}`;
      offenders.push(`${element}: ${px(spill)} outside tile`);
    }
  }
  for (const badge of $$('.tile__need', tile)) {
    const badgeBounds = clientBox(badge), lines = lineRects(badge);
    const label = `.tile ${JSON.stringify(name)} .tile__need ${quoted(badge)}`;
    const spill = Math.max(0, ...lines.map(({box}) => overflow(box, badgeBounds)));
    if (!lines.length) offenders.push(`${label}: no visible label text`);
    if (spill > 0.5) offenders.push(`${label}: ${px(spill)} outside its badge`);
  }
}
return offenders;
"""


def test_a3_two_row_unit_pages_fit_at_load(browser, other_pages):
    _, unit_pages, _, _ = other_pages
    offenders = []
    for ((route, state), html), theme in product(unit_pages.items(), THEMES):
        _open(browser, html, theme)
        offenders.extend(f"{route}:{state}:{theme}: {issue}"
                         for issue in _probe(browser, UNIT_TILES))
    _report(offenders)


GAIN_KEYS = BOXES + r"""
const keys = $$('.gain-meter__btn', panel()).filter(visible);
const offenders = [];
for (const key of keys) {
  const box = rect(key), bounds = clientBox(key);
  const name = `.gain-meter__btn ${quoted(key)} (${px(w(box))} by ${px(h(box))})`;
  const labels = $$('*', key).filter(el => visible(el) && el.textContent.trim() === 'Gain');
  const labelFits = labels.some(label => {
    const lines = lineRects(label);
    return lines.length > 0 && lines.every(({box}) => inside(box, bounds)) &&
      label.scrollWidth <= label.clientWidth + 0.5;
  });
  if (!labels.length) {
    offenders.push(`${name}: missing visible 'Gain' label`);
  } else if (!labelFits) {
    const details = labels.map(label => {
      const spill = Math.max(0, ...lineRects(label).map(({box}) => overflow(box, bounds)));
      return `${px(spill)} outside key, scroll ${label.scrollWidth}px / ${label.clientWidth}px`;
    });
    offenders.push(`${name}: 'Gain' clipped (${details.join('; ')})`);
  }
  const glyph = Number(key.dataset.gainStep) < 0 ? '−' : '+';
  if (!words(key).includes(glyph)) offenders.push(`${name}: missing glyph ${glyph}`);
  if (Math.abs(w(box) - 72) > 0.5 || Math.abs(h(box) - 72) > 0.5) {
    offenders.push(`${name}: expected 72px by 72px`);
  }
}
return {stage: activeStage(), count: keys.length, offenders};
"""


def test_a3_lesson_gain_keys_carry_a_label(course, browser):
    lessons, pages, _ = course
    offenders = []
    gain_lessons = [lid for lid, html in pages.items() if "gain-meter__btn" in html["walk"]]
    assert gain_lessons, "lesson walk HTML has no .gain-meter__btn"
    for lid in gain_lessons:
        _open(browser, pages[lid]["walk"], "dark")
        result = _walk(browser, _panel_order(lessons[lid]), GAIN_KEYS)
        offenders.extend(f"/lesson/{lid}:walk:dark: {issue}"
                         for issue in _check_walk(lessons[lid], result))
        if not any(visit["count"] for visit in result["visits"]):
            offenders.append(f"/lesson/{lid}:walk:dark: no visible .gain-meter__btn")
        for visit in result["visits"]:
            offenders.extend(f"/lesson/{lid}:{visit['stage']}:dark: {issue}"
                             for issue in visit["offenders"])
    _report(offenders)


EYEBROWS = BOXES + r"""
const offenders = [];
const eyebrows = $$('.stage-panel__eyebrow').filter(visible);
if (!eyebrows.length) offenders.push('no visible .stage-panel__eyebrow');
for (const eyebrow of eyebrows) {
  const content = getComputedStyle(eyebrow, '::before').content;
  if (content === 'none') continue;
  const name = `.stage-panel__eyebrow ${quoted(eyebrow)}`;
  const [glyph] = Array.from(content.slice(1, -1));
  const walker = document.createTreeWalker(eyebrow, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node && !node.textContent.trim()) node = walker.nextNode();
  if (!node || !glyph) {
    offenders.push(`${name}: missing glyph or text`);
    continue;
  }
  const start = node.textContent.search(/\S/);
  const length = node.textContent.codePointAt(start) > 0xffff ? 2 : 1;
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, start + length);

  const style = getComputedStyle(eyebrow);
  const probe = document.createElement('span');
  Object.assign(probe.style, {position: 'absolute', visibility: 'hidden', whiteSpace: 'pre',
                              font: style.font, letterSpacing: style.letterSpacing});
  probe.textContent = glyph;
  document.body.append(probe);
  const glyphWidth = w(rect(probe));
  probe.remove();
  const contentLeft = rect(eyebrow)[0] + parseFloat(style.borderLeftWidth) +
    parseFloat(style.paddingLeft);
  const gap = range.getBoundingClientRect().left - (contentLeft + glyphWidth);
  if (gap < 4 || gap > 16) offenders.push(`${name}: glyph gap ${px(gap)}, expected 4–16px`);
}
return {offenders, recall: $('.recall__skip')?.getAttribute('href').split('?')[0]};
"""


def test_a3_eyebrow_glyph_clears_its_text(course, browser, other_pages):
    _, lesson_pages, (_, recall_html) = course
    pages, _, practice_status, _ = other_pages
    screens = [("/exam", "question", pages["/exam"]), (REVIEW, "review", pages[REVIEW])]
    if practice_status == 200:
        screens.append((PRACTICE, "question 1", pages[PRACTICE]))
    screens.extend([
        (PRACTICE_RESULTS, "results", pages[PRACTICE_RESULTS]),
        ("/lesson/<recall target>", "recall", recall_html),
        ("/lesson/1", "frame", lesson_pages[1]["walk"]),
        ("/lesson/13", "demo", lesson_pages[13]["walk"]),
    ])
    offenders = []
    for route, stage, html in screens:
        _open(browser, html, "dark")
        if route.startswith("/lesson/"):
            _seek(browser, stage)
        result = _ev(browser, f"(() => {{ {DOM}\n{EYEBROWS} }})()")
        actual_route = result.get("recall", route) if stage == "recall" else route
        offenders.extend(f"{actual_route}:{stage}:dark: {issue}" for issue in result["offenders"])
    _report(offenders)
