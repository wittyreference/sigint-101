# ABOUTME: Renders Unit 4 and 6 worked pictures and the paired FM/RDS view at kiosk size.
# ABOUTME: Uses a fenced browser, in-process HTML, and a synthetic fetch boundary.

import json
from contextlib import contextmanager
from itertools import product

import pytest

from tests.test_lesson_m9 import _lesson_page, _put_unit46_pulse_pair, _unit46_client
from tests.test_lesson_m12 import NONDEFAULT_FM_HZ
from tests.test_strongest_stations import _browser_value, _wait_for_render
from tests.test_strongest_stations import station_browser as station_browser

pytestmark = pytest.mark.slow
THEMES = ("dark", "sunlight", "red-night")
PICTURES = [
    (8, "frame", "am-fm-rows", False),
    (9, "frame", "ook-burst-gap", False),
    (9, "explain", "ook-pulse-time", True),
    (9, "explain", "ook-pulse-time", False),
    (10, "frame", "fsk-bin-width", False),
    (10, "explain", "fsk-bin-width", False),
    (11, "frame", "lora-dechirp", False),
    (12, "frame", "phase-clock-hand", False),
    (21, "demo", "mixer-difference", False),
    (22, "demo", "iq-clock-window", False),
    (23, "demo", "nyquist-foldback", False),
]
PAIRED = [*product(("demo", "try", "observe"), ("rds", "sweep")),
          ("try", "missing-decoder"), ("observe", "held"), ("observe", "station-change")]
RADIOTEXT = ("Test text for the kiosk display. " * 2)[:64]
OTHER_FM_HZ = 88_100_000  # Existing band-edge test value from tests/test_rds.py.


def _fetch_stub(theme, scenario):
    station = NONDEFAULT_FM_HZ
    low, step = station - 200_000, 25_000
    spectrum = {
        "available": True, "center": station, "freq_low": low, "freq_high": low + step * 16,
        "bin_size": step, "stale": None, "command": "rtl_power", "gain": None,
        "rows": [{
            "ts": "synthetic-row", "freq_low": low, "freq_high": low + step * 16, "freq_step": step,
            "dbm": [-88] * 5 + [-38] * 6 + [-88] * 5,
            "floor_db": -88, "peak_db": -38, "peak_hz": station, "snr_db": 50,
        }],
    }
    missing = scenario == "missing-decoder"
    rds = {"available": not missing, "freq_hz": station, "state": "running",
           "command": "redsea", "station": {"ps": "TEST FM", "radiotext": RADIOTEXT,
                                            "prog_type": "Test", "group_count": 1}}
    if missing:
        rds.update(reason="redsea is not installed.", station=None, cause="missing_tool")
    return """
    (() => {
      localStorage.setItem('sigint101.theme', %s);
      window.unit46 = {rds: 0, sweep: 0, draws: 0, clears: 0, newStation: false};
      for (const method of ['drawImage', 'putImageData', 'clearRect', 'fillRect']) {
        const original = CanvasRenderingContext2D.prototype[method];
        CanvasRenderingContext2D.prototype[method] = function (...args) {
          if (this.canvas.closest('[data-rds-waterfall]')) {
            if (['clearRect', 'fillRect'].includes(method) && args[0] === 0 && args[1] === 0 &&
                args[2] >= this.canvas.width && args[3] >= this.canvas.height) {
              window.unit46.clears++;
            } else if (method !== 'clearRect') {
              window.unit46.draws++;
            }
          }
          return original.apply(this, args);
        };
      }
      for (const size of ['width', 'height']) {
        const prop = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, size);
        Object.defineProperty(HTMLCanvasElement.prototype, size, {...prop, set(value) {
          if (this.closest('[data-rds-waterfall]')) window.unit46.clears++;
          prop.set.call(this, value);
        }});
      }
      window.fetch = async (input, init) => {
        const path = new URL(input.url || input, location.href).pathname;
        let status = 200, body = { tuned: true, opened: true };
        if (path === '/api/spectrum' && (init?.method || input.method || 'GET') === 'GET') {
          window.unit46.sweep++;
          body = %s;
        } else if (path === '/api/rds') {
          window.unit46.rds++;
          body = %s;
          if (window.unit46.newStation) {
            body.freq_hz = %s;
            body.station.radiotext = 'Second test station';
          }
          if (!body.available) status = 503;
        }
        return new Response(JSON.stringify(body), { status,
          headers: { 'content-type': 'application/json' } });
      };
    })();
    """ % (json.dumps(theme), json.dumps(spectrum), json.dumps(rds), OTHER_FM_HZ)


@contextmanager
def _render_case(station_browser, html, stage, theme, scenario):
    browser, fenced, pages = station_browser
    path = f"/unit46/{len(pages)}-{stage}-{theme}-{scenario}"
    url = fenced + path
    pages[path] = html.encode("utf-8")
    browser.call("Network.enable")
    browser.call("Network.setBlockedURLs", {
        "urls": ["*/static/fonts/*", "*/static/apt/*", "*/static/exam/*",
                 "*.ico", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.sigmf-data"],
    })
    script = browser.call("Page.addScriptToEvaluateOnNewDocument",
                          {"source": _fetch_stub(theme, scenario)})
    scope = (
        "const panel = document.querySelector("
        + json.dumps(f'section.stage-panel[data-stage="{stage}"]:not([hidden])') + ");"
    )
    try:
        nav = browser.call("Page.navigate", {"url": url})
        assert not nav.get("errorText"), nav
        _wait_for_render(browser, f"""(() => {{
          {scope}
          return location.href === {json.dumps(url)} && document.readyState === 'complete' &&
            !!panel?.checkVisibility() &&
            document.documentElement.dataset.theme === {json.dumps(theme)};
        }})()""", bool, f"{stage} did not render in {theme}")
        yield browser, scope
    finally:
        browser.call("Page.removeScriptToEvaluateOnNewDocument",
                     {"identifier": script["identifier"]})


GEOMETRY = """
const visible = el => !!el && el.checkVisibility({
  checkOpacity: true, checkVisibilityCSS: true,
});
const inside = (a, b) => a.left >= b.left - 1 && a.right <= b.right + 1 &&
  a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
const viewport = {left: 0, top: 0, right: innerWidth, bottom: innerHeight};
function tappable(el) {
  if (!visible(el) || el.disabled || el.closest('[inert]')) return false;
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint((r.left+r.right)/2, (r.top+r.bottom)/2);
  return r.width > 0 && r.height > 0 && inside(r, viewport) && !!hit && el.contains(hit);
}
const actions = () => [...document.querySelectorAll('.btn-back'), ...panel.querySelectorAll(
  '[data-nav="prev"], [data-nav="next"], [data-complete], [data-rds-mode-toggle]'
)].filter(visible).map(el => ({label: el.textContent.trim(), tappable: tappable(el)}));
"""


def _assert_actions(browser, scope, stage):
    actions = _browser_value(browser, f"""(() => {{ {scope} {GEOMETRY} return actions(); }})()""")
    assert actions and all(action["tappable"] for action in actions), actions
    labels = [action["label"] for action in actions]
    assert any("Next" in label or label == "Complete lesson" for label in labels), labels
    if stage != "frame":
        assert any("Prev" in label for label in labels), labels


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize(("lesson", "stage", "visual", "recorded"), PICTURES,
                         ids=[f"l{lid}-{stage}-{visual}-{'replay' if rec else 'worked'}"
                              for lid, stage, visual, rec in PICTURES])
def test_worked_picture_fits_at_kiosk_size(station_browser, tmp_path, monkeypatch,
                                         lesson, stage, visual, recorded, theme):
    if recorded:
        _put_unit46_pulse_pair(tmp_path / "recordings")
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, lesson, stage)
    with _render_case(station_browser, html, stage, theme, "picture") as (browser, scope):
        result = _browser_value(browser, f"""(async () => {{
          await document.fonts.ready;
          {scope}
          {GEOMETRY}
          const picture = panel.querySelector({json.dumps(f'figure[data-visual="{visual}"]')});
          if (!picture) return {{picture: false}};
          const frame = picture.closest('.scroll-frame');
          const fits = el => {{
            const rect = el.getBoundingClientRect();
            const bounds = frame?.getBoundingClientRect();
            return visible(el) && rect.width > 0 && rect.height > 0 &&
              (inside(rect, viewport) || (bounds && rect.left >= bounds.left - 1 &&
                rect.right <= bounds.right + 1 && rect.top >= bounds.top - 1 &&
                rect.bottom <= bounds.top + frame.scrollHeight + 1));
          }};
          const labels = [...picture.querySelectorAll('svg text')];
          return {{picture: true, fits: fits(picture), labels: labels.length && labels.every(fits),
            replay: !!picture.querySelector('[data-pulse-replay]'),
            unavailable: !!picture.querySelector('[data-pulse-unavailable]'),
            worked: !!picture.querySelector('[data-pulse-worked]')}};
        }})()""")
        assert result["picture"], f"{visual} is missing from {stage}"
        assert result["fits"] and result["labels"], result
        if visual == "ook-pulse-time":
            assert result["worked"] and result["replay"] == recorded
            assert result["unavailable"] != recorded
        _assert_actions(browser, scope, stage)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize(("stage", "scenario"), PAIRED)
def test_paired_rds_view_fits_at_kiosk_size(station_browser, tmp_path, monkeypatch,
                                          stage, scenario, theme):
    monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 12, stage)
    with _render_case(station_browser, html, stage, theme, scenario) as (browser, scope):
        toggle = "panel.querySelector('[data-rds-mode-toggle]')"
        assert _browser_value(browser, f"(() => {{ {scope} return !!{toggle}; }})()"), (
            "the paired display has no mode toggle")
        card = "panel.querySelector('[data-rds-card]')"
        text = "panel.querySelector('[data-rds-rt]')?.textContent"
        if scenario != "missing-decoder":
            _wait_for_render(
                browser, f"(() => {{ {scope} return {text}; }})()",
                lambda value: value == RADIOTEXT, "the complete RadioText did not load",
            )
        else:
            _wait_for_render(browser, f"""(() => {{
              {scope} return panel.querySelector('[data-rds-empty]')?.textContent;
            }})()""", lambda value: "redsea is not installed" in (value or ""),
                             "the missing decoder did not explain the empty card")

        if scenario in ("sweep", "held", "station-change"):
            _browser_value(browser, f"(() => {{ {scope} {toggle}.click(); }})()")
            first_draws = _wait_for_render(
                browser, "window.unit46.draws", lambda value: value > 0,
                "the first FM sweep row did not paint",
            )
            _wait_for_render(browser, f"""(() => {{
              {scope} return {toggle}.dataset.mode === 'sweep' && window.unit46.sweep >= 2;
            }})()""", bool, "sweep mode did not request and re-poll the recent rows")
            assert _browser_value(browser, f"""(() => {{
              {scope} return {toggle}.textContent.trim();
            }})()""") == "Decode RDS"
            assert _browser_value(browser, f"""(() => {{
              {scope} return panel.querySelector('[data-rds-panel]').textContent.includes('PAUSED');
            }})()""")
            # A one-row reply repeats the same timestamp, so one row is drawn across both polls.
            assert _browser_value(browser, "window.unit46.draws") == first_draws
        if scenario == "held":
            _browser_value(browser, f"(() => {{ {scope} {toggle}.click(); }})()")
            _wait_for_render(browser, f"""(() => {{
              {scope} return {toggle}.dataset.mode === 'rds' &&
                panel.querySelector('[data-rds-waterfall]').textContent.includes('HELD');
            }})()""", bool, "the waterfall did not hold its last reading")
        if scenario == "station-change":
            old_clears = _browser_value(browser, "window.unit46.clears")
            _browser_value(browser, f"""(() => {{
              {scope} window.unit46.newStation = true; {toggle}.click();
            }})()""")
            _wait_for_render(browser, f"(() => {{ {scope} return {text}; }})()",
                             lambda value: value == "Second test station",
                             "the other station's text did not arrive")
            assert _browser_value(browser, "window.unit46.clears") > old_clears
            assert _browser_value(browser, f"""(() => {{
              {scope}
              return !panel.querySelector('[data-rds-waterfall]').textContent.includes('HELD');
            }})()"""), "another station's spectrum was still marked held"

        geometry = _browser_value(browser, f"""(async () => {{
          await document.fonts.ready;
          {scope} {GEOMETRY}
          const card = {card};
          const row = panel.querySelector('.instrument__row--rds');
          const waterfall = panel.querySelector('[data-rds-waterfall]');
          const rds = panel.querySelector('[data-rds-panel]');
          if (!row || !waterfall || !rds) return null;
          const rowBox = row.getBoundingClientRect(),
            rasterBox = waterfall.getBoundingClientRect(), rdsBox = rds.getBoundingClientRect();
          return {{
            fits: inside(rowBox, viewport) && inside(rasterBox, rowBox) && inside(rdsBox, rowBox),
            beside: rasterBox.right <= rdsBox.left + 1,
            card: !visible(card) || inside(card.getBoundingClientRect(), rdsBox),
            toggle: tappable({toggle}) &&
              {toggle}.getBoundingClientRect().height >= parseFloat(
                getComputedStyle({toggle}).getPropertyValue('--touch')),
          }};
        }})()""")
        assert geometry and all(geometry.values()), geometry
        _assert_actions(browser, scope, stage)


def test_held_fm_sweep_repaints_on_the_red_night_theme_key_at_kiosk_size(
    station_browser, tmp_path, monkeypatch,
):
    monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 12, "try")
    with _render_case(station_browser, html, "try", "sunlight", "held-theme") as (browser, scope):
        _wait_for_render(browser, f"""(() => {{
          {scope} return panel.querySelector('[data-rds-rt]')?.textContent;
        }})()""", lambda value: value == RADIOTEXT, "the initial station did not load")
        _browser_value(browser, f"""(() => {{
          {scope}
          const fetchReply = window.fetch;
          const requests = window.unit46.requests = {{}};
          window.fetch = (input, init) => {{
            const path = new URL(input.url || input, location.href).pathname;
            const key = (init?.method || input.method || 'GET') + ' ' + path;
            requests[key] = (requests[key] || 0) + 1;
            // Keep the next RDS reply pending so its normal poll cannot race the theme check.
            if (path === '/api/rds' && window.unit46.holdRds) return new Promise(() => {{}});
            return fetchReply(input, init);
          }};
          panel.querySelector('[data-rds-mode-toggle]').click();
        }})()""")
        _wait_for_render(browser, "window.unit46.draws", lambda value: value > 0,
                         "the FM sweep row did not paint")
        result = _browser_value(browser, f"""(async () => {{
          {scope} {GEOMETRY}
          const toggle = panel.querySelector('[data-rds-mode-toggle]');
          const wf = panel.querySelector('[data-rds-waterfall]');
          const canvas = wf.querySelector('canvas');
          const ctx = canvas.getContext('2d');
          const themeKey = document.querySelector('[data-theme-toggle]');
          const snapshot = () => {{
            const {{data}} = ctx.getImageData(0, 0, canvas.width, canvas.height);
            let blue = 0;
            for (let i = 0; i < data.length; i += 4) {{
              if (data[i + 2] > data[i]) blue++;
            }}
            const pixel = (x, y) => {{
              const i = 4 * (y * canvas.width + x);
              return Array.from(data.slice(i, i + 3));
            }};
            return {{blue, floor: pixel(0, 0), peak: pixel(5, 0),
              empty: pixel(0, canvas.height - 1), size: [canvas.width, canvas.height],
              badge: wf.querySelector('[data-rds-wf-badge]').textContent.trim(),
              toggle: [toggle.dataset.mode, toggle.getAttribute('aria-pressed'),
                toggle.textContent.trim()],
              dial: panel.querySelector('[data-rds-freq]').textContent.trim(),
              text: panel.querySelector('[data-rds-rt]').textContent,
              requests: {{...window.unit46.requests}}}};
          }};
          window.unit46.holdRds = true;
          toggle.click();
          const sunlight = snapshot();
          const themeKeyFits = tappable(themeKey);
          themeKey.click();
          await new Promise(resolve => requestAnimationFrame(resolve));
          return {{sunlight, night: snapshot(), themeKeyFits, viewport: [innerWidth, innerHeight],
            theme: document.querySelector('.app').dataset.theme}};
        }})()""")
        assert result["viewport"] == [800, 480] and result["themeKeyFits"]
        assert result["theme"] == "red-night"
        sunlight, night = result["sunlight"], result["night"]
        assert sunlight["floor"] == [0, 0, 60] and sunlight["blue"] > 0
        assert sunlight["badge"] == "HELD"
        assert sunlight["toggle"] == ["rds", "false", "Sweep FM"]
        assert sunlight["text"] == RADIOTEXT
        assert sunlight["requests"]["GET /api/spectrum"] >= 1
        assert sunlight["requests"]["GET /api/rds"] >= 1
        for key in ("size", "badge", "toggle", "dial", "text", "requests"):
            assert night[key] == sunlight[key], key
        assert night["blue"] == 0, "sunlight pixels remain in the held sweep after red-night"
        assert (night["floor"], night["peak"], night["empty"]) == (
            [26, 0, 0], [255, 80, 80], [5, 0, 0],
        )
