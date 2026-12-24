# ABOUTME: Checks rendered HTML lines and SVG labels against their kiosk boxes at 800x480.
# ABOUTME: Walks the shipped course in Chromium and exercises live text through local fetch replies.

import json
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.operate import INSTRUMENTS
from tests.test_platform_layout import (
    DOM,
    SCREEN,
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

pytestmark = pytest.mark.slow
FIGURE_LESSONS = (18, 19, 29)
FIGURE_STAGES = ("demo", "try", "observe")
FIGURE = '.gallery--recording[data-stage-visual="recording"]'
ABSENT = "No recording on this kit yet"

MEASURE = r"""
function measureTextFit(root, panelBox = null) {
  const issues = [], truncated = [];
  const css = new Map();
  const style = el => {
    if (!css.has(el)) css.set(el, getComputedStyle(el));
    return css.get(el);
  };
  function shown(el) {
    // The course's screen-reader-only legends have line boxes, but CSS clips them to zero area.
    if (style(el).visibility !== 'visible' ||
        el.closest('.sr-only, defs, symbol, clipPath, mask, pattern, template')) return false;
    while (style(el).display === 'contents') el = el.parentElement;
    return el.checkVisibility({checkOpacity: true, contentVisibilityAuto: true});
  }
  const part = el => el.localName + (el.id ? '#' + CSS.escape(el.id) :
    (el.classList[0] ? '.' + CSS.escape(el.classList[0]) : ''));
  const path = el => [el.parentElement?.parentElement, el.parentElement, el]
    .filter(Boolean).map(part).join(' > ');
  const words = text => text.trim().replace(/\s+/g, ' ').slice(0, 40);
  const sides = ['Left', 'Top', 'Right', 'Bottom'];
  const border = (cs, side) => parseFloat(cs['border' + side + 'Width']) || 0;
  const paddingBox = el => rect(el).map((v, i) =>
    v + (i < 2 ? 1 : -1) * border(style(el), sides[i]));
  const record = (el, text, spill, reason) => ({element: path(el), text: words(text),
    px: Object.fromEntries(sides.flatMap((side, i) => spill[i] > 0
      ? [[side.toLowerCase(), Number(spill[i].toFixed(2))]] : [])), reason});
  const emptySpill = () => [0, 0, 0, 0];
  const vertical = (el, scale) => Math.max(0.5, scale * parseFloat(style(el).fontSize));
  function compare(spill, line, box, axis, tolerance) {
    const low = box[axis] - line[axis], high = line[axis + 2] - box[axis + 2];
    if (low > tolerance) spill[axis] = Math.max(spill[axis], low);
    if (high > tolerance) spill[axis + 2] = Math.max(spill[axis + 2], high);
  }

  // Each axis stops independently at the first clipping edge, drawn border, or scroller.
  // A scroller owns its off-screen lines, even when an outer box clips the viewport.
  function boundary(el, axis) {
    const overflow = axis ? 'overflowY' : 'overflowX';
    let ellipsis = null;
    for (let a = el; a; a = a.parentElement) {
      const cs = style(a);
      if (cs.display === 'contents') continue;
      if (cs.display !== 'inline') {
        if (cs.textOverflow === 'ellipsis' && a.scrollWidth > a.clientWidth) ellipsis ??= a;
        if (['auto', 'scroll'].includes(cs[overflow])) break;
        if (['hidden', 'clip'].includes(cs[overflow])) return {box: a, ellipsis};
      }
      if (border(cs, sides[axis]) || border(cs, sides[axis + 2])) {
        return {box: a, ellipsis};
      }
    }
    return {box: null, ellipsis};
  }

  const cut = new Set();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const el = node.parentElement, text = node.textContent;
    if (!text.trim() || el.closest('svg, script, style') || !shown(el)) continue;
    range.selectNodeContents(node);
    const lines = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
    if (!lines.length) continue;
    const bounds = [boundary(el, 0), boundary(el, 1)];
    const recording = el.closest('.gallery--recording');
    const outer = recording || panelBox;
    const ellipsis = bounds[0].ellipsis;
    if (ellipsis && !cut.has(ellipsis)) {
      cut.add(ellipsis);
      const overflow = [0, 0, ellipsis.scrollWidth - ellipsis.clientWidth, 0];
      const item = record(ellipsis, ellipsis.textContent, overflow, 'ellipsis');
      truncated.push(item);
      if (recording) issues.push(item);
    }
    if (ellipsis && !recording) continue;
    for (const line of lines.map(edges)) {
      const spill = emptySpill();
      for (const axis of [0, 1]) {
        const tolerance = axis ? vertical(el, 0.2) : 1.5;
        const box = bounds[axis].box;
        if (box) compare(spill, line, paddingBox(box), axis, tolerance);
        // A badge can fit its own border while the outer panel still cuts it off.
        if (outer) compare(spill, line, paddingBox(outer), axis, tolerance);
      }
      if (spill.some(Boolean)) issues.push(record(el, text, spill, 'line'));
    }
  }

  function svgBounds(el) {
    const b = el.getBBox(), matrix = el.getScreenCTM();
    if (!matrix || !b.width || !b.height) return null;
    const points = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height],
      [b.x + b.width, b.y + b.height]].map(([x, y]) => new DOMPoint(x, y).matrixTransform(matrix));
    const x = points.map(p => p.x), y = points.map(p => p.y);
    return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
  }
  const area = b => w(b) * h(b);
  const plates = new Map();
  const drawn = el => shown(el) && (style(el).fill !== 'none' || style(el).stroke !== 'none');
  for (const label of root.querySelectorAll('svg text')) {
    if (!label.textContent.trim() || !drawn(label)) continue;
    const box = svgBounds(label);
    if (!box) continue;
    const svg = label.ownerSVGElement, svgBox = rect(svg);
    if (!plates.has(svg)) {
      plates.set(svg, [...svg.querySelectorAll('rect')]
        .filter(r => r.ownerSVGElement === svg && drawn(r)).map(rect)
        .filter(b => area(b) > 0 && area(b) < 0.85 * area(svgBox))
        .sort((a, b) => area(a) - area(b)));
    }
    const x = (box[0] + box[2]) / 2, y = (box[1] + box[3]) / 2;
    const holder = plates.get(svg).find(b => b[0] <= x && x <= b[2] && b[1] <= y && y <= b[3]);
    const spill = emptySpill();
    for (const axis of [0, 1]) {
      const tolerance = axis ? vertical(label, 0.25) : 1.5;
      compare(spill, box, holder || svgBox, axis, tolerance);
      const outer = label.closest('.gallery--recording') || panelBox;
      if (outer) compare(spill, box, paddingBox(outer), axis, tolerance);
    }
    if (spill.some(Boolean)) issues.push(record(label, label.textContent, spill, 'svg label'));
  }
  return {issues, truncated};
}
"""


def _controls(browser):
    assert _ev(browser, "[0, 0, innerWidth, innerHeight]") == list(SCREEN), "kiosk viewport"
    box = ('<div style="width:120px;overflow:hidden;border:1px solid;{extra}">'
           '<span style="white-space:nowrap;font:18px monospace">{text}</span></div>')
    svg = ('<svg viewBox="0 0 200 40" width="200"><rect width="190" height="30"/> '
           '<text x="{x}" y="20" font-size="13" font-family="monospace">{text}</text></svg>')
    # The label fits the SVG and its centre is inside the drawn plate, but its right edge isn't.
    plate_spill = ('<svg viewBox="0 0 200 40" width="200">'
                   '<rect x="20" width="80" height="30"/>'
                   '<text x="55" y="20" font-size="13" font-family="monospace">'
                   'MMMMMMMM</text></svg>')
    clip_axes = (("x", "width:80px", "M" * 30), ("y", "height:8px", "One line"))
    controls = (
        ("HTML spill", box.format(extra="", text="M" * 30), [1, 0]),
        ("SVG spill", svg.format(x=150, text="M" * 20), [1, 0]),
        ("drawn plate spill", plate_spill, [1, 0]),
        *((f"borderless {kind} {axis}",
           f'<div style="{size};overflow-{axis}:{kind};white-space:nowrap;font:18px monospace">'
           f'{label}</div>', [1, 0])
          for kind in ("hidden", "clip") for axis, size, label in clip_axes),
        ("HTML and SVG fit", box.format(extra="", text="Fits") + svg.format(x=20, text="Fits"),
         [0, 0]),
        ("intentional ellipsis", box.format(extra="text-overflow:ellipsis", text="M" * 30), [0, 1]),
        ("scrolling text", '<div style="height:120px;overflow-y:auto;border:1px solid">'
         + "<div>One line</div>" * 20 + "</div>", [0, 0]),
    )
    # Remove only one boundary at a time. Each isolated spill must disappear only with its rule.
    mutations = (
        ("drawn plate", "holder || svgBox", "svgBox", ("drawn plate spill",)),
        ("HTML hidden", "['hidden', 'clip'].includes", "['clip'].includes",
         ("borderless hidden x", "borderless hidden y")),
        ("HTML clip", "['hidden', 'clip'].includes", "['hidden'].includes",
         ("borderless clip x", "borderless clip y")),
    )
    variants = [("full rule", MEASURE, ())]
    for name, original, replacement, ignored in mutations:
        assert MEASURE.count(original) == 1, f"cannot isolate {name} rule"
        variants.append((f"without {name}", MEASURE.replace(original, replacement), ignored))
    detectors = ",".join(f"(() => {{ {code} return measureTextFit; }})()"
                         for _, code, _ in variants)
    # A sandboxed data document needs no server and keeps the top-level tab on the render fence.
    data_url = "data:text/html," + quote(f"""<!doctype html><body><script>
      {DOM}
      const measurements = [{detectors}].map(measure =>
        {json.dumps([html for _, html, _ in controls])}.map(html => {{
          document.body.innerHTML = html;
          return measure(document.body);
        }}));
      parent.postMessage(measurements, '*');
    </script>""", safe="")
    results = _ev(browser, f"""new Promise(resolve => {{
      const test = document.createElement('iframe');
      test.sandbox = 'allow-scripts';
      test.width = innerWidth;
      test.height = innerHeight;
      const listen = event => {{
        if (event.source !== test.contentWindow) return;
        removeEventListener('message', listen);
        test.remove();
        resolve(event.data);
      }};
      addEventListener('message', listen);
      test.src = {json.dumps(data_url)};
      document.body.appendChild(test);
    }})""", wait=True)
    for (rule, _, ignored), measurements in zip(variants, results, strict=True):
        for (name, _, expected), result in zip(controls, measurements, strict=True):
            expected = [0, 0] if name in ignored else expected
            assert [len(result["issues"]), len(result["truncated"])] == expected, (
                f"{rule}, {name}: expected {expected} offenders/truncations, got {result}")


def _describe(route, stage, theme, issue, state=""):
    pixels = ", ".join(f"{edge} {px:.2f}px" for edge, px in issue["px"].items())
    return (f"{route} {stage} {theme}{' [' + state + ']' if state else ''} | "
            f"{issue['element']} | {issue['text']!r} | {issue['reason']}: {pixels}")


def test_recorded_figure_panels_fit(course, browser):
    _controls(browser)
    _, pages, _ = course
    offenders = []
    for theme in THEMES:
        for lid in FIGURE_LESSONS:
            _open(browser, pages[lid]["walk"], theme)
            for stage in FIGURE_STAGES:
                _seek(browser, stage)
                result = _probe(browser, MEASURE + f"""
                  const figure = $({json.dumps(FIGURE)}, panel());
                  if (!visible(figure)) return null;
                  const head = $('.decoder__head', figure);
                  const absent = $('.gallery__frame > .decoder__empty', figure);
                  const required = ['.decoder__title', '.decoder__status', 'figcaption',
                    '.gallery__frame > div.gallery__cap'].map(s => lineRects($(s, figure)).length);
                  const measured = measureTextFit(figure);
                  const under = head && lineRects(absent).map(l => rect(head)[3] - l.box[1]);
                  return {{required, under, absent: absent?.textContent.trim(),
                    badge: $('.decoder__status', figure)?.textContent.trim(), ...measured}};
                """)
                assert (result and all(result["required"]) and result["under"]
                        and result["absent"] == ABSENT and result["badge"] == "RECORDING"), (
                    f"/lesson/{lid} {stage} {theme}: recorded-figure absent state not rendered")
                issues = result["issues"]
                issues.extend({"element": "figure.gallery__frame > div.decoder__empty",
                               "text": ABSENT, "reason": "overlaps panel head", "px": {"top": px}}
                              for px in result["under"] if px > 0)
                offenders.extend(_describe(f"/lesson/{lid}", stage, theme, issue)
                                 for issue in issues)
    assert not offenders, "Recorded-figure text outside its box:\n" + "\n".join(offenders)


@pytest.fixture(scope="module")
def other_pages(tmp_path_factory):
    data = tmp_path_factory.mktemp("text-fit-data")
    app = create_app(data_dir=data, probe=lambda: RadioProbe(False, "lsusb", "layout test"),
                     list_devices=lambda: (), battery_gauge=NoGauge(),
                     power_notice_path=data / "power-notice", recordings_dir=data / "recordings")
    with TestClient(app) as client:
        pages = {}
        for route in ["/bands", *(f"/operate/{inst.key}" for inst in INSTRUMENTS)]:
            reply = client.get(route)
            assert reply.status_code == 200, (route, reply.status_code)
            pages[route] = reply.text
        return pages


WALK = MEASURE + r"""
const issues = measureTextFit(document.body).issues;
const states = [
  ['STOPPED', '--stopped'], ['NO RADIO', '--empty'], ['TOOL MISSING', '--empty'],
  ['UNAVAILABLE', '--empty'], ['REPLAY', '--replay'], ['STARTING', ''], ['LIVE', '--live'],
];
for (const head of $$('.decoder:not(.gallery--recording) > .decoder__head', panel())) {
  const badge = $('.decoder__status', head);
  if (!visible(badge)) continue;
  const oldText = badge.textContent, oldClass = badge.className;
  for (const [text, suffix] of states) {
    badge.textContent = text;
    badge.className = 'decoder__status' + (suffix ? ' decoder__status' + suffix : '');
    issues.push(...measureTextFit(head, head.parentElement).issues.map(issue => ({
      ...issue, state: 'badge ' + text,
    })));
  }
  badge.textContent = oldText;
  badge.className = oldClass;
}
return issues;
"""


CALLSIGNS = ("ZZZZN001", "ZZZZE001", "ZZZZS001", "ZZZZW001")
RADIOTEXT = "W" * 64
# A rack replay accepts the full 63-character stem allowed by replay.py, unlike a lesson replay.
RACK_STEM = "r" * 63
LIVE_HOOKS = ("data-adsb-panel", "data-rds-panel", "data-gain-value", "data-replay-toggle")

LIVE_FETCH = r"""
(function (sample) {
  const offline = window.fetch;
  const planes = sample.callsigns.map((callsign, i) => ({
    callsign, bearing_deg: i * 90, range_nm: 50,
  }));
  const sweep = {freq_low: 87500000, freq_high: 108000000, center: 97750000, bin_size: 125000};
  const replay = {available: true, state: 'running', recording: sample.stem,
    frequency_hz: 433920000, decodes: []};
  const floorDb = sample.floor ?? -109.9, peakDb = -99.9;
  const replies = {
    'GET /api/adsb': {available: true, state: 'running', receiver_located: true, aircraft: planes},
    'GET /api/rds': {available: true, state: 'running', freq_hz: 97750000,
      station: {ps: 'TEST FM', radiotext: sample.radiotext}},
    'GET /api/spectrum': {...sweep, available: true, command: 'Layout sample', gain: sample.db,
      rows: [{...sweep, ts: 1, dbm: [floorDb, peakDb], floor_db: floorDb, peak_db: peakDb,
        snr_db: peakDb - floorDb}]},
    'GET /api/replay/recordings': {recordings: [{stem: sample.stem, instrument: 'ism'}]},
    'POST /api/replay/ism/start': replay,
    'GET /api/replay/ism': replay,
  };
  window.fetch = (input, options) => {
    const path = new URL(input.url || input, location.href).pathname;
    const method = options?.method || input.method || 'GET';
    const body = replies[method + ' ' + path];
    // The platform fixture handles every other request locally, including writes.
    return body ? Promise.resolve(Response.json(body)) : offline(input, options);
  };
})
"""


GAIN_METER = r"""
const p = panel();
const meter = $('[data-gain-meter]', p);
if (!meter) return null;
const compact = p.matches('.stage-panel--controls');
const band = $('[data-gain-gap]', meter);
const reading = $('[data-gain-gap-v]', meter);
const peak = $('[data-gain-peak]', meter), floor = $('[data-gain-floor]', meter);
for (let i = 0; i < 45 && reading.textContent.trim() !== sample.snr; i++) await frame();
await frame();
const readingBox = reading.parentElement;
const labelBoxes = el => lineRects(el).map(line => line.box);
const meterBox = rect(meter), callout = rect(readingBox);
const lines = labelBoxes(readingBox);
if (compact) {
  const peakLines = labelBoxes(peak), floorLines = labelBoxes(floor);
  const allBoxes = [...peakLines, ...lines, ...floorLines];
  const noOverlap = allBoxes.every((a, i) =>
    allBoxes.slice(i + 1).every(b => !overlaps(a, b)));
  return {
    compact: true,
    values: ['peak', 'floor', 'gap'].map(name =>
      $(`[data-gain-${name}-v]`, meter).textContent.trim()),
    visible: [reading, peak, floor].every(visible),
    fits: inside(callout, meterBox) && lines.length > 0 && lines.every(line =>
      inside(line, callout) && inside(line, meterBox) && unclipped(readingBox, line)) &&
      [...peakLines, ...floorLines].every(line => inside(line, meterBox)),
    clear: noOverlap,
  };
}
const markY = el => rect(el)[1] + parseFloat(getComputedStyle(el, '::before').top);
const [peakY, floorY] = [markY(peak), markY(floor)];
const bandBox = rect(band);
return {
  compact: false,
  values: ['peak', 'floor', 'gap'].map(name =>
    $(`[data-gain-${name}-v]`, meter).textContent.trim()),
  visible: [band, reading, peak, floor].every(visible),
  trackH: h(rect($('.gain-meter__track', meter))),
  marks: [peakY, floorY],
  edges: [bandBox[1], bandBox[3]],
  fits: inside(callout, meterBox) && lines.length === 2 && lines.every(line =>
    inside(line, callout) && unclipped(readingBox, line)),
  clear: [...labelBoxes(peak), ...labelBoxes(floor)].every(line => !overlaps(line, callout)),
};
"""


@pytest.mark.parametrize("snr", [10.0, 1.0])
def test_gain_meter_band_matches_readings(course, browser, snr):
    lessons, pages, _ = course
    floor = -99.9 - snr
    payload = json.dumps(dict(callsigns=CALLSIGNS, radiotext=RADIOTEXT, stem=RACK_STEM,
                              db=snr, floor=floor, snr=f"{snr:.1f} dB"))
    script = f"<script>{LIVE_FETCH}({payload});</script>"
    visit = f"const sample = {payload};\n" + GAIN_METER
    faults = []
    for theme in THEMES:
        for lid in (2, 7):
            lesson = lessons[lid]
            panels = _panel_order(lesson)
            _open(browser, pages[lid]["walk"].replace("<head>", "<head>" + script, 1), theme)
            result = _walk(browser, panels, visit)
            assert not (navigation := _check_walk(lesson, result)), navigation
            hits = set()
            for stage, sample in zip(panels, result["visits"], strict=True):
                if sample is None:
                    continue
                hits.add(stage)
                at = f"/lesson/{lid} {stage} {theme}, {snr:.1f} dB"
                assert sample["visible"] and sample["values"] == [
                    "-99.9 dB", f"{floor:.1f} dB", f"{snr:.1f} dB"], (at, sample)
                if not sample["compact"]:
                    peak_y, floor_y = sample["marks"]
                    assert floor_y - peak_y == pytest.approx(
                        snr / 60 * sample["trackH"], abs=1
                    ), at
                    if sample["edges"] != pytest.approx(sample["marks"], abs=1):
                        faults.append(f'{at}: band edges {sample["edges"]} '
                                      f'miss marks {sample["marks"]}')
                if not sample["fits"] or not sample["clear"]:
                    faults.append(f'{at}: SNR fits its box={sample["fits"]}, '
                                  f'clear={sample["clear"]}')
            assert hits == {"demo", "try", "observe"}, (lid, theme, hits)
    assert not faults, "Gain meter:\n" + "\n".join(faults)


LIVE_VISIT = r"""
const scope = panel() || document.body;
const text = el => visible(el) ? el.textContent.trim() : '';
const checks = {};
const radar = $('[data-adsb-panel]', scope);
if (radar) {
  checks.adsb = () => {
    const xy = [['50%', '5%'], ['95%', '50%'], ['50%', '95%'], ['5%', '50%']];
    const labels = $$('.radar__plane-label', radar);
    return labels.length === 4 && labels.every((el, i) => text(el) === sample.callsigns[i] &&
      el.style.left === xy[i][0] && el.style.top === xy[i][1]);
  };
}
if ($('[data-rds-panel]', scope)) {
  checks.rds = () => text($('[data-rds-rt]', scope)) === sample.radiotext;
}
const gain = $('[data-gain-value]', scope);
if (gain) {
  const db = sample.db.toFixed(1) + ' dB';
  const floorDb = sample.floor ?? -109.9;
  const snrDb = (-99.9 - floorDb).toFixed(1) + ' dB';
  checks.gain = () => text(gain) === db && text($('.readout--snr')) === 'SNR ' + snrDb;
  if ($('[data-gain-meter]', scope)) {
    checks.meter = () => text($('[data-gain-peak-v]', scope)) === '-99.9 dB' &&
      text($('[data-gain-floor-v]', scope)) === floorDb.toFixed(1) + ' dB' &&
      text($('[data-gain-gap-v]', scope)) === snrDb;
  }
}
const replayKey = $('[data-replay-toggle]', scope);
if (replayKey) {
  const caption = $('[data-replay-caption]', scope);
  checks.replay = () => text(caption) === 'REPLAY · ' + sample.stem;
  for (let i = 0; i < 45 && replayKey.disabled && !checks.replay(); i++) await frame();
  if (text(replayKey) === 'Replay' && !replayKey.disabled) replayKey.click();
}
const missing = () => Object.keys(checks).filter(name => !checks[name]());
for (let i = 0; i < 45 && missing().length; i++) await frame();
return {checks: Object.keys(checks), missing: missing(),
  issues: Object.keys(checks).length ? measureTextFit(document.body).issues : []};
"""


def _live_text(browser, lessons, pages, other_pages, theme, offenders):
    observed = set()
    lesson_pages = ((f"/lesson/{lid}", pages[lid]["walk"], lesson)
                    for lid, lesson in lessons.items())
    rack_pages = ((route, html, None) for route, html in other_pages.items())
    for route, html, lesson in (*lesson_pages, *rack_pages):
        if not any(hook in html for hook in LIVE_HOOKS):
            continue
        stems = [ref[6:] for ref in (lesson.recordings.values() if lesson else ())
                 if ref.startswith("sigmf:")]
        stem = max(stems, key=len, default=RACK_STEM)
        levels = (-99.9, -199.9) if "data-gain-value" in html else (-99.9,)
        for db in levels:
            floor = -99.9 - abs(db)
            payload = json.dumps(
                dict(callsigns=CALLSIGNS, radiotext=RADIOTEXT, stem=stem, db=db, floor=floor)
            )
            script = f"<script>{LIVE_FETCH}({payload});</script>"
            _open(browser, html.replace("<head>", "<head>" + script, 1), theme)
            visit = MEASURE + f"const sample = {payload};\n" + LIVE_VISIT
            if lesson:
                panels = _panel_order(lesson)
                result = _walk(browser, panels, visit)
                assert not (faults := _check_walk(lesson, result)), faults
                stage_results = zip(panels, result["visits"])
            else:
                stage_results = [("operate", _probe(browser, visit))]
            for stage, result in stage_results:
                assert not result["missing"], (route, stage, theme, db, result["missing"])
                observed.update(result["checks"])
                state = f"live {db} dB" if "gain" in result["checks"] else "live"
                offenders.extend(_describe(route, stage, theme, issue, state)
                                 for issue in result["issues"])
    assert observed == {"adsb", "rds", "gain", "meter", "replay"}, (theme, observed)


def test_no_text_outside_its_box(course, browser, other_pages):
    _controls(browser)
    lessons, pages, _ = course
    offenders = []
    for theme in THEMES:
        for lid, lesson in lessons.items():
            panels = _panel_order(lesson)
            _open(browser, pages[lid]["walk"], theme)
            result = _walk(browser, panels, WALK)
            assert not (faults := _check_walk(lesson, result)), faults
            for stage, issues in zip(panels, result["visits"]):
                offenders.extend(_describe(f"/lesson/{lid}", stage, theme, issue,
                                           issue.get("state", "")) for issue in issues)
        for route, html in other_pages.items():
            _open(browser, html, theme)
            result = _probe(browser, MEASURE + "return measureTextFit(document.body);")
            stage = "bands" if route == "/bands" else "operate"
            offenders.extend(_describe(route, stage, theme, issue) for issue in result["issues"])
        _live_text(browser, lessons, pages, other_pages, theme, offenders)
    assert not offenders, "Rendered text outside its box:\n" + "\n".join(offenders)
