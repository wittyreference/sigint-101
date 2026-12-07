# ABOUTME: Checks the lesson waterfall's station dial and hidden sheet in rendered HTML.
# ABOUTME: Checks the station sheet and surrounding touch targets in a fenced kiosk render.

import json
import shutil
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from itertools import product
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from tests.test_instrument_panels_fit import _LayoutHTML, _one
from tests.test_templates import _console, _css_decl, _intro_lesson, _px
from tools.render.render_check import headless_chromium, render_proxy
from tools.render.render_scroll import FENCE_ENV, connect, leave_page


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


STATIC = Path(__file__).resolve().parents[1] / "sigint101" / "static"
PICKER_CASES = list(product(("try", "observe"), ("dark", "sunlight", "red-night"),
                            ("three", "empty")))
STATION_LABELS = ["100.900 MHz · +31 dB", "100.400 MHz · +24 dB", "101.300 MHz · +19 dB"]
VIEWPORT = (800, 480)


@pytest.fixture(scope="module")
def station_browser(tmp_path_factory):
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    assert chromium, "Chromium is required for the station sheet kiosk render"
    pages = {}

    class Assets(SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=str(STATIC.parent))

        def log_message(self, *args):
            pass

        def send_head(self):
            if self.path in pages:
                html = pages[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                return BytesIO(html)
            path = unquote(urlsplit(self.path).path)
            asset = (STATIC.parent / path.lstrip("/")).resolve()
            if path.startswith("/static/") and asset.is_relative_to(STATIC) and asset.is_file():
                return super().send_head()
            self.send_error(404)
            return None

    alive, held = [], []
    profile = tmp_path_factory.mktemp("station-render") / "profile"
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server,
        pytest.MonkeyPatch.context() as env,
    ):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            for name in ("NO_PROXY", "no_proxy"):
                env.setenv(name, "127.0.0.1", prepend=",")
            origin = f"http://127.0.0.1:{server.server_port}"
            with render_proxy(origin, alive) as fenced:
                env.setenv(FENCE_ENV, fenced)
                try:
                    with headless_chromium(chromium, profile, alive, held) as port:
                        browser = connect(port, exit_check=False)
                        try:
                            browser.call("Page.enable")
                            browser.call("Emulation.setDeviceMetricsOverride", {
                                "width": VIEWPORT[0], "height": VIEWPORT[1],
                                "deviceScaleFactor": 1, "mobile": False,
                            })
                            yield browser, fenced, pages
                        finally:
                            left = leave_page(browser)
                            if left == "kept":
                                held.append(browser.s)
                            assert left == "blank", f"station render could not leave ({left})"
                finally:
                    for connection in held:
                        connection.close()
            assert not alive, f"station render processes did not stop: {alive}"
        finally:
            server.shutdown()
            thread.join(timeout=5)
            assert not thread.is_alive(), "station fixture asset server did not stop"


def _browser_value(browser, expression):
    reply = browser.call("Runtime.evaluate", {
        "expression": expression, "returnByValue": True, "awaitPromise": True,
    })
    assert "exceptionDetails" not in reply, reply
    return reply["result"].get("value")


def _wait_for_render(browser, expression, condition, description):
    deadline = time.monotonic() + 8
    value = _browser_value(browser, expression)
    while not condition(value) and time.monotonic() < deadline:
        time.sleep(0.025)
        value = _browser_value(browser, expression)
    assert condition(value), f"{description}: {value}"
    return value


def _spectrum_reply(population):
    # Measured-bin-shaped synthetic data for the fetch boundary, not recorded stations.
    low, high, step, floor = 100_000_000, 102_000_000, 25_000, -92
    levels = [floor] * 80
    if population == "three":
        for index, level in ((16, -68), (36, -61), (52, -73)):
            levels[index] = level
    peak = max(levels)
    return {
        "available": True, "stale": None, "freq_low": low, "freq_high": high,
        "bin_size": 31_250, "center": 101_000_000, "gain": None, "command": "rtl_power",
        "rows": [{
            "ts": "1", "freq_low": low, "freq_high": high, "freq_step": step, "dbm": levels,
            "floor_db": floor, "peak_db": peak, "peak_hz": low + levels.index(peak) * step,
            "snr_db": peak - floor,
        }],
    }


SHEET_GEOMETRY = r"""
const visible = (el) => !!el && el.checkVisibility({
  checkOpacity: true, checkVisibilityCSS: true,
}) && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
const box = (r) => [r.left, r.top, r.right, r.bottom];
const name = (el) => el ? el.tagName.toLowerCase() + '.' + [...el.classList].join('.') : null;
function clippedBy(el, r) {
  const clips = [];
  for (let a = el.parentElement; a; a = a.parentElement) {
    const {overflowX, overflowY, display} = getComputedStyle(a);
    if (display === 'inline' || display === 'contents') continue;
    const bounds = a.getBoundingClientRect();
    const x = bounds.left + a.clientLeft, y = bounds.top + a.clientTop;
    const right = x + a.clientWidth, bottom = y + a.clientHeight;
    // Client dimensions are integers but bounding rect edges can have subpixel fractions.
    if ((overflowX !== 'visible' && (r.left < x - 0.5 || r.right > right + 0.5)) ||
        (overflowY !== 'visible' && (r.top < y - 0.5 || r.bottom > bottom + 0.5))) {
      clips.push({ancestor: name(a), box: [x, y, right, bottom]});
    }
  }
  return clips;
}
function measure(el, hitTest = false) {
  if (!el) return null;
  const r = el.getBoundingClientRect();
  const seen = visible(el);
  const hits = [];
  if (seen && hitTest) {
    const dx = Math.min(3, r.width / 4), dy = Math.min(3, r.height / 4);
    for (const [x, y] of [
      [r.left + r.width / 2, r.top + r.height / 2],
      [r.left + dx, r.top + dy], [r.right - dx, r.top + dy],
      [r.left + dx, r.bottom - dy], [r.right - dx, r.bottom - dy],
    ]) {
      const top = document.elementFromPoint(x, y);
      hits.push({point: [x, y], target: name(top), hitsControl: el.contains(top)});
    }
  }
  return {box: box(r), height: r.height, visible: seen, text: el.textContent.trim(),
          clips: seen ? clippedBy(el, r) : [], hits,
          disabled: el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true'};
}
const sheet = panel.querySelector('[data-stations-sheet]');
const rows = [...(sheet?.querySelectorAll('button.stations__row') || [])];
const controls = {
  Next: panel.querySelector('[data-nav="next"].tune__next'),
  '+': panel.querySelector('[data-tune-step="1"]'),
  '-': panel.querySelector('[data-tune-step="-1"]'),
  Cancel: sheet?.querySelector('[data-stations-cancel]'),
  // The persistent Back is outside the stage, in the visible stage's own app header.
  Back: panel.closest('.app').querySelector('.statusbar .btn-back'),
};
return {
  theme: panel.closest('.app').dataset.theme, viewport: [window.innerWidth, window.innerHeight],
  sheet: measure(sheet), rowCount: rows.length,
  rows: rows.filter(visible).map(r => measure(r, true)),
  empty: measure(sheet?.querySelector('[data-stations-empty]')),
  controls: Object.fromEntries(
    Object.entries(controls).map(([key, el]) => [key, measure(el, true)])
  ),
};
"""


def _fits(part):
    if not part or not part["visible"] or part["clips"]:
        return False
    left, top, right, bottom = part["box"]
    return 0 <= left < right <= VIEWPORT[0] and 0 <= top < bottom <= VIEWPORT[1]


def _overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


@pytest.mark.slow
@pytest.mark.parametrize(("stage", "theme", "population"), PICKER_CASES,
                         ids=["-".join(case) for case in PICKER_CASES])
def test_open_station_sheet_keeps_tune_controls_tappable(station_browser, stage, theme, population):
    browser, fenced, pages = station_browser
    path = f"/lesson/2?case={stage}-{theme}-{population}"
    url = fenced + path
    pages[path] = _console(lesson=_intro_lesson(), current_stage=stage, theme=theme,
                           prediction_committed=stage == "observe").encode()
    body = _spectrum_reply(population)
    script = browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": f"""
      (() => {{
        const fetchPage = window.fetch.bind(window);
        window.fetch = (input, init) => {{
          const path = new URL(input.url || input, location.href).pathname;
          if (path === '/api/spectrum' && (init?.method || input.method || 'GET') === 'GET') {{
            return Promise.resolve(new Response(JSON.stringify({json.dumps(body)}), {{
              status: 200, headers: {{'content-type': 'application/json'}},
            }}));
          }}
          return fetchPage(input, init);
        }};
      }})();
    """})
    selector = json.dumps(f'section.stage-panel[data-stage="{stage}"]:not([hidden])')
    scope = f"const panel = document.querySelector({selector});"
    try:
        nav = browser.call("Page.navigate", {"url": url})
        assert not nav.get("errorText"), nav
        _wait_for_render(browser, f"""(() => {{
          {scope}
          return location.href === {json.dumps(url)} && document.readyState === 'complete' &&
                 !!panel?.checkVisibility() &&
                 !!panel.querySelector('[data-freq][data-tuned-hz="{body["center"]}"]');
        }})()""", bool, f"{stage} did not load and consume the fixture spectrum")

        dial = _browser_value(browser, f"""(async () => {{
          await document.fonts.ready;
          {scope}
          const dial = panel.querySelector('[data-stations-open]');
          const r = dial.getBoundingClientRect();
          const x = r.left + r.width / 2, y = r.top + r.height / 2;
          const fonts = [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family);
          return {{x, y, hit: dial.contains(document.elementFromPoint(x, y)),
                   css: [...document.styleSheets].some(s => s.href?.endsWith('/static/app.css')),
                   fonts}};
        }})()""")
        assert dial["css"] and {"PT Mono", "Russo One"} <= set(dial["fonts"]), dial
        assert dial["hit"], f"the active dial could not be tapped: {dial}"
        pointer = {"x": dial["x"], "y": dial["y"], "button": "left", "clickCount": 1}
        for event in ("mousePressed", "mouseReleased"):
            browser.call("Input.dispatchMouseEvent", {"type": event, **pointer})

        expected = STATION_LABELS if population == "three" else []
        facts = _wait_for_render(browser, f"""(async () => {{
          await document.fonts.ready;
          {scope}
          {SHEET_GEOMETRY}
        }})()""", lambda d: bool(d["sheet"] and d["sheet"]["visible"]) and
            [row["text"] for row in d["rows"]] == expected and
            d["empty"]["visible"] == (population == "empty"),
            "the dial did not open the expected picker content")
    finally:
        browser.call("Page.removeScriptToEvaluateOnNewDocument", script)

    assert facts["viewport"] == list(VIEWPORT) and facts["theme"] == theme, facts
    assert _fits(facts["sheet"]), f"the open sheet does not fit: {facts}"
    overlaps = [key for key in ("Next", "+", "-")
                if facts["controls"][key] and _overlap(facts["sheet"]["box"],
                                                      facts["controls"][key]["box"])]
    assert not overlaps, f"open station sheet covers {', '.join(overlaps)}: {facts}"
    if population == "three":
        assert len(facts["rows"]) == 3 and all(row["height"] >= 76 for row in facts["rows"]), facts
    else:
        assert not facts["rows"] and _fits(facts["empty"]), facts
        assert facts["empty"]["text"] == "No strong station in view", facts

    controls = {**facts["controls"], **{row["text"]: row for row in facts["rows"]}}
    for label, part in controls.items():
        assert _fits(part), f"{label} is clipped with the sheet open: {facts}"
        assert not part["disabled"] and len(part["hits"]) == 5 and all(
            hit["hitsControl"] for hit in part["hits"]
        ), f"{label} cannot be tapped with the sheet open: {facts}"
