# ABOUTME: Measures QA05, QA07 and QA10a on the shipped lesson screens in Chromium at 800x480.
# ABOUTME: Drives isolated lesson routes and rendered controls without running any radio tool.

import json
import re
import shutil
import sqlite3
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.retrieval import DAY_S
from sigint101.units import teaching_order
from tools.render.render_check import headless_chromium, render_proxy
from tools.render.render_scroll import FENCE_ENV, connect, fence, leave_page

pytestmark = pytest.mark.slow
THEMES = ("dark", "sunlight", "red-night")
SCREEN = (0, 0, 800, 480)
STATIC = Path(__file__).resolve().parents[1] / "sigint101" / "static"
SAVED_NOTICE = "Saved progress unavailable — reading in unscored mode"
SELECTORS = {
    "prev": '[data-nav="prev"]',
    "up": '[data-page-key="up"]',
    "down": '[data-page-key="down"]',
    "commit": ".btn-commit",
    "onward": '[data-nav="next"], [data-complete]',
}
OUTCOMES = (
    ("handed", "Handed to the radio."),
    ("no-repeat", "Previous send · No repeat heard; a peer may still have it."),
    ("relayed", "Relayed. No destination acknowledgement yet."),
    ("acknowledged", "The destination acknowledged it."),
    ("no-ack", "No acknowledgement from the destination."),
    ("error", "The radio reports that transmit is disabled."),
)
PAGE_KEYS = (
    '<button class="stage-page-key" type="button" data-page-key="up" '
    'aria-label="Page up" hidden>&#9650;</button>',
    '<button class="stage-page-key" type="button" data-page-key="down" '
    'aria-label="Page down" hidden>&#9660;</button>',
)


class NoGauge:
    def read(self):
        return None


def _get(client, lid, query=""):
    response = client.get(f"/lesson/{lid}{query}")
    assert response.status_code == 200, (lid, query, response.status_code)
    return response.text


def _post(client, lid, route, *, status=303, **data):
    response = client.post(f"/api/{route}?lesson_id={lid}", data=data, follow_redirects=False)
    assert response.status_code == status, (lid, route, response.status_code, response.text)
    return response


@pytest.fixture(scope="module")
def course(tmp_path_factory):
    """Render route HTML once, retaining native form states as separate documents."""
    data = tmp_path_factory.mktemp("platform-data")
    packs = load_lessons(PACK_DIR)
    lessons = {lid: packs[lid] for lid in teaching_order() if lid in packs}
    now = time.time()
    app = create_app(
        pack_dir=PACK_DIR, data_dir=data, clock=lambda: now,
        probe=lambda: RadioProbe(False, "lsusb", "layout test"),
        list_devices=lambda: (), battery_gauge=NoGauge(),
        power_notice_path=data / "power-notice",
    )
    pages = {}
    with TestClient(app) as client:
        untouched = next(lid for lid, item in lessons.items() if not item.check and lid != 10)
        progress = app.state.progress
        for lid, lesson in lessons.items():
            html = {"walk": _get(client, lid)}
            if lid == 10:
                _post(client, lid, "stage", status=200, stage="try")
                html["fsk-try"] = _get(client, lid)
            _post(client, lid, "stage", status=200, stage="predict")
            html["predict"] = _get(client, lid)
            _post(client, lid, "predict", prediction=lesson.choices[0]["key"])
            html["committed"] = _get(client, lid)
            if lesson.check:
                answer = lesson.check["answer"]
                wrong = sorted((c for c in lesson.check["choices"] if c["key"] != answer),
                               key=lambda c: len(c["label"]) + len(c["why"]), reverse=True)
                _post(client, lid, "stage", status=200, stage="check")
                html["check"] = _get(client, lid)
                if lid in (1, 8):
                    saved = progress.get_latest_check

                    def read_fault(check_lid, *, lesson=None, target_lid=lid, orig=saved):
                        if check_lid == target_lid:
                            raise sqlite3.OperationalError("layout test read fault")
                        return orig(check_lid, lesson=lesson)

                    with patch.object(progress, "get_latest_check", side_effect=read_fault):
                        html["saved-notice"] = _get(client, lid)
                    assert SAVED_NOTICE in html["saved-notice"]
                _post(client, lid, "check", choice=answer)
                html["right"] = _get(client, lid)
                # This is an isolated database. Reset just the first answer so a first miss and
                # a retry are both real route states, not a rewritten verdict.
                with sqlite3.connect(data / "progress.db") as db:
                    db.execute("DELETE FROM responses WHERE lesson_id=? AND kind='check'", (lid,))
                _post(client, lid, "check", choice=wrong[0]["key"])
                html["missed"] = _get(client, lid)
                retry = wrong[1]["key"] if len(wrong) > 1 else answer
                _post(client, lid, "check", choice=retry)
                assert progress.get_latest_check(lid)["retry"], lid
                html["retried"] = _get(client, lid)
            pages[lid] = html

        # Recall needs a fresh opening. The chosen lesson's original GET was already retained.
        source = max((item for item in lessons.values() if item.check),
                     key=lambda item: len(item.check["prompt"]))
        assert untouched != source.id
        progress.mark_completed(source.id)
        progress.enroll_recall([source.id], now=now - 2 * DAY_S)
        # Clear only the target's isolated route state, leaving the source and its due row intact.
        with sqlite3.connect(data / "progress.db") as db:
            db.execute("DELETE FROM responses WHERE lesson_id=?", (untouched,))
            db.execute("DELETE FROM stages WHERE lesson_id=?", (untouched,))
        app.state.reveal_exposed_lessons.discard(untouched)
        recall = _get(client, untouched)
    return lessons, pages, (source, recall)


# All fetches are answered here, including writes. There is no fallback to browser fetch.
# The early script also tracks timers so polling from a discarded document cannot paint a later
# document.write. Synthetic FSK rows use a made-up pair of tones, never recorded device data.
FETCH = """
function layoutFixture(mode, outcome) {
  if (!window.layoutTimers) {
    window.layoutTimers = new Set();
    const schedule = window.setTimeout.bind(window);
    const cancel = window.clearTimeout.bind(window);
    window.setTimeout = (fn, delay, ...args) => {
      const id = schedule(() => { layoutTimers.delete(id); fn(...args); }, delay);
      layoutTimers.add(id);
      return id;
    };
    window.clearTimeout = id => { layoutTimers.delete(id); cancel(id); };
  }
  [...layoutTimers].forEach(id => clearTimeout(id));
  window.layoutRequests = [];
  const unavailable = mode === 'tool'
    ? {available: false, cause: 'missing_tool',
       reason: 'The reader tool is unavailable. Check the tool and try this reading again.'}
    : {available: false, cause: 'no_radio', reason: 'Receiver unavailable'};
  const rows = Array.from({length: 12}, (_, i) => ({
    model: 'Anonymous sample', mod: 'FSK', freq_hz: 1000000, freq2_hz: 1050000,
    readings: {sample: i + 1},
  }));
  window.fetch = (input, opts) => {
    const path = new URL(input.url || input, location.href).pathname;
    const method = opts?.method || input.method || 'GET';
    layoutRequests.push([method, path]);
    let body = unavailable, status = 503;
    if (path === '/api/tuning' || path === '/api/opened' || path === '/api/stage') {
      body = {tuned: true, recorded: true};
      status = 200;
    } else if (path === '/api/replay/recordings' || path === '/api/replay/ism') {
      body = {recordings: [], state: 'idle'};
      status = 200;
    } else if (path === '/api/decode' && (mode === 'fsk' || mode === 'populated')) {
      body = {available: true, state: 'running', decodes: rows};
      status = 200;
    } else if (path === '/api/lora' && outcome) {
      // A previously observed outcome via the readback route, never a send.
      body = {...unavailable, sends: [outcome]};
    } else if (mode === 'normal' && method === 'GET' && path.startsWith('/api/')) {
      // Read-only, quiet receivers. Empty lists, not invented receptions.
      body = {available: true, state: 'running', status: 'clean', bins: [], rows: [], decodes: []};
      status = 200;
    } else if (path === '/api/rayhunter') {
      // The Orbic is polled over HTTP. Its absence is not an SDR or a missing executable.
      body = {available: false, cause: 'unavailable', status: 'off', warnings: [],
              reason: 'Rayhunter unreachable'};
    }
    return Promise.resolve(new Response(JSON.stringify(body), {
      status, headers: {'Content-Type': 'application/json'},
    }));
  };
}
"""


def _panel_order(lesson):
    """The ordered sequence of stage names rendered for `lesson` (one per screen)."""
    if getattr(lesson, "screens", ()):
        return tuple(screen.step for screen in lesson.screens)
    return lesson.stage_order


def _question_occurrence(lesson):
    """Zero-based occurrence of the `predict` question panel among `data-stage="predict"` panels."""
    if not getattr(lesson, "screens", ()):
        return 0
    seen = 0
    for screen in lesson.screens:
        if screen.step == "predict":
            if screen.kind == "question":
                return seen
            seen += 1
    return 0


def _ev(browser, expression, *, wait=False):
    reply = browser.call("Runtime.evaluate", {
        "expression": expression, "returnByValue": True, "awaitPromise": wait,
    })
    assert "exceptionDetails" not in reply, reply.get("exceptionDetails")
    return reply["result"].get("value")


@pytest.fixture(scope="module")
def browser(tmp_path_factory, course):
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    assert chromium, "Chromium is required to render the kiosk layout"
    _, pages, _ = course
    boot = pages[10]["fsk-try"].encode()

    class Assets(SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=str(STATIC.parent))

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/lesson/10":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(boot)))
                self.end_headers()
                self.wfile.write(boot)
            elif path.startswith("/static/") and (STATIC.parent / path.lstrip("/")).resolve(
            ).is_relative_to(STATIC):
                super().do_GET()
            else:
                self.send_error(404)

    alive, held = [], []
    profile = tmp_path_factory.mktemp("platform-chromium") / "profile"
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, pytest.MonkeyPatch.context() as p:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                                  daemon=True)
        thread.start()
        try:
            for name in ("NO_PROXY", "no_proxy"):
                p.setenv(name, "127.0.0.1", prepend=",")
            origin = f"http://127.0.0.1:{server.server_port}"
            with render_proxy(origin, alive) as fenced:
                p.setenv(FENCE_ENV, fenced)
                with headless_chromium(chromium, profile, alive, held) as port:
                    tab = connect(port, exit_check=False)
                    try:
                        tab.call("Page.enable")
                        tab.call("Emulation.setDeviceMetricsOverride", {
                            "width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False,
                        })
                        tab.call("Page.addScriptToEvaluateOnNewDocument", {
                            "source": FETCH + '\nlayoutFixture("fsk", null);',
                        })
                        url = fence(f"{fenced}/lesson/10")
                        nav = tab.call("Page.navigate", {"url": url})
                        assert not nav.get("errorText"), nav
                        _wait(tab, f"location.href === {json.dumps(url)} && "
                                   "document.readyState === 'complete'")
                        yield tab
                    finally:
                        left = leave_page(tab)
                        if left == "kept":
                            held.append(tab.s)
                        assert left == "blank", left
        finally:
            server.shutdown()
            thread.join(timeout=5)
            for connection in held:
                connection.close()


def _wait(browser, condition):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if _ev(browser, condition):
            return
        time.sleep(0.025)
    assert False, f"fixture did not reach {condition}"


def _open(browser, html, theme, mode="unavailable", outcome=None, *, hold=False):
    _ev(browser, FETCH + f"""
      layoutFixture({json.dumps(mode)}, {json.dumps(outcome)});
      {"(() => {" + INSTRUMENT_CONTROLS_HELPERS + "installHeldApi(true);})();" if hold else ""}
      localStorage.setItem('sigint101.theme', {json.dumps(theme)});
      document.open(); document.write({json.dumps(html)}); document.close();
    """)
    state = _ev(browser, """
      (async () => {
        while (document.readyState !== 'complete') await new Promise(requestAnimationFrame);
        await document.fonts.ready;
        await new Promise(requestAnimationFrame);
        const panels = [...document.querySelectorAll('.stage-panel')];
        const openPanels = panels.filter(p => !p.hidden);
        const visiblePanels = panels.filter(p =>
          p.getClientRects().length > 0 && getComputedStyle(p).visibility === 'visible' &&
          !p.closest('[hidden]'));
        return [document.querySelector('.app')?.dataset.theme,
                [...document.fonts].some(font => font.family.includes('PT Mono') &&
                                                  font.status === 'loaded'),
                panels.length === 0 || (openPanels.length === 1 && visiblePanels.length === 1)];
      })()
    """, wait=True)
    assert state == [theme, True, True], state


DOM = """
const $ = (s, p = document) => p.querySelector(s);
const $$ = (s, p = document) => [...p.querySelectorAll(s)];
const panel = () => $('.stage-panel:not([hidden])');
const frame = () => new Promise(requestAnimationFrame);
const edges = r => [r.left, r.top, r.right, r.bottom];
const rect = el => edges(el.getBoundingClientRect());
const w = r => r[2] - r[0], h = r => r[3] - r[1];
const view = [0, 0, innerWidth, innerHeight];
const visible = el => !!el && el.getClientRects().length > 0 &&
  getComputedStyle(el).visibility === 'visible' && !el.closest('[hidden]');
const inside = (a, b) => a[0] >= b[0] - 0.5 && a[1] >= b[1] - 0.5 &&
  a[2] <= b[2] + 0.5 && a[3] <= b[3] + 0.5;
const overlaps = (a, b) => a[0] < b[2] - 0.5 && a[2] > b[0] + 0.5 &&
  a[1] < b[3] - 0.5 && a[3] > b[1] + 0.5;
const doc = () => [document.documentElement.scrollWidth, document.documentElement.scrollHeight];
const isScroll = el => ['auto', 'scroll'].includes(getComputedStyle(el).overflowY);
const clientBox = el => {
  const [x, y] = rect(el);
  return [x + el.clientLeft, y + el.clientTop, x + el.clientLeft + el.clientWidth,
          y + el.clientTop + el.clientHeight];
};
function unclipped(el, r, allowScroll = false) {
  if (!inside(r, view)) {
    if (!allowScroll || !isReachableInsideScroller(el, r, view)) return false;
  }
  for (let a = el.parentElement; a; a = a.parentElement) {
    const cs = getComputedStyle(a);
    if (cs.display === 'contents' || cs.display === 'inline') continue;
    const b = clientBox(a);
    if (cs.overflowX !== 'visible' && (r[0] < b[0] - .5 || r[2] > b[2] + .5)) return false;
    if (cs.overflowY !== 'visible' && (r[1] < b[1] - .5 || r[3] > b[3] + .5) &&
        !(allowScroll && (isScroll(a) || isReachableInsideScroller(el, r, b)))) return false;
  }
  return true;
}
function isReachableInsideScroller(el, r, b) {
  if (r[0] < b[0] - .5 || r[2] > b[2] + .5) return false;
  for (let a = el.parentElement; a; a = a.parentElement) {
    const box = clientBox(a);
    if (isScroll(a) && a.scrollHeight > a.clientHeight + 2 && h(r) <= a.clientHeight + .5 &&
        r[1] + a.scrollTop >= box[1] - .5 &&
        r[3] + a.scrollTop <= box[1] + a.scrollHeight + .5) return true;
  }
  return false;
}
function part(el) {
  if (!visible(el)) return null;
  const box = rect(el);
  const [l, t, r, b] = box;
  const dx = Math.min(3, w(box) / 4), dy = Math.min(3, h(box) / 4);
  const points = [[(l + r)/2, (t + b)/2], [l + dx, t + dy], [r - dx, t + dy],
                  [l + dx, b - dy], [r - dx, b - dy]];
  return {box, height: h(box), width: w(box), text: el.textContent.trim(),
          hit: points.every(([x, y]) => el.contains(document.elementFromPoint(x, y))),
          fits: w(box) > 0 && h(box) > 0 && unclipped(el, box),
          disabled: el.matches(':disabled'), primary: el.classList.contains('btn--primary')};
}
function lineRects(el) {
  if (!el) return [];
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const range = document.createRange(), out = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.textContent.trim() || !visible(n.parentElement)) continue;
    range.selectNodeContents(n);
    for (const r of range.getClientRects()) {
      if (r.width > 0 && r.height > 0) out.push({box: edges(r), el: n.parentElement});
    }
  }
  return out;
}
function textFits(el, allowScroll = false) {
  const lines = lineRects(el);
  return lines.length > 0 && lines.every(l => unclipped(l.el, l.box, allowScroll));
}
function activeStage() { return panel()?.dataset.stage; }
function activeIndex() { return $$('.stage-panel').indexOf(panel()); }
function activeScreen() {
  const p = panel();
  return p?.dataset.screen ? Number(p.dataset.screen) : activeIndex() + 1;
}
async function step(direction, expected, expectedIndex = null) {
  const key = $(`[data-nav="${direction}"]`, panel());
  if (!key) {
    return {
      expected, stage: activeStage(), index: activeIndex(),
      screen: activeScreen(), missing: direction,
    };
  }
  key.click();
  const landed = () => activeStage() === expected &&
    (expectedIndex === null || activeIndex() === expectedIndex);
  for (let i = 0; i < 5 && !landed(); i++) await frame();
  await frame();
  return {expected, stage: activeStage(),
          ...(expectedIndex === null ? {} : {
            expectedIndex, index: activeIndex(), screen: activeScreen(),
          })};
}
async function seek(stage, occurrence = 0) {
  const panels = $$('.stage-panel');
  const from = activeIndex();
  let seen = 0, to = -1;
  for (let i = 0; i < panels.length; i++) {
    if (panels[i].dataset.stage === stage) {
      if (seen === occurrence) { to = i; break; }
      seen++;
    }
  }
  if (from < 0 || to < 0) return {expected: stage, stage: activeStage(), missing: 'stage'};
  const delta = Math.sign(to - from);
  for (let i = from + delta; delta && (i - to) * delta <= 0; i += delta) {
    const reached = await step(delta > 0 ? 'next' : 'prev', panels[i].dataset.stage, i);
    if (reached.expected !== reached.stage || reached.index !== i || reached.missing)
      return reached;
  }
  return {expected: stage, stage: activeStage()};
}
function choose(key) {
  const radio = $$('input[type="radio"]', panel()).find(input => input.value === key);
  if (!radio) return false;
  radio.closest('label').click();
  return radio.checked;
}
"""


def _probe(browser, body):
    return _ev(browser, f"(async () => {{ {DOM}\n{body} }})()", wait=True)


def _seek(browser, stage, occurrence=0):
    result = _probe(browser, f"return await seek({json.dumps(stage)}, {json.dumps(occurrence)});")
    assert result == {"expected": stage, "stage": stage}, result


PROMPT = r"""
function wrapRules(rules, title) {
  const matching = [];
  for (const rule of rules) {
    if (rule.cssRules) matching.push(...wrapRules(rule.cssRules, title));
    if (rule.selectorText && rule.style?.textWrap === 'wrap' && title.matches(rule.selectorText))
      matching.push(rule.selectorText);
  }
  return matching;
}
function prompts() {
  const p = panel(), title = $('.stage-panel__title', p), cs = getComputedStyle(title);
  const ps = getComputedStyle(p);
  const width = p.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight);
  const wordLines = [];
  const walker = document.createTreeWalker(title, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let spaceWidth;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    // A no-break space keeps the number and unit together for greedy wrapping.
    const words = [...node.textContent.matchAll(/[\S\u00a0]+/g)];
    let last = null;
    for (const word of words) {
      range.setStart(node, word.index);
      range.setEnd(node, word.index + word[0].length);
      const bounds = [...range.getClientRects()];
      for (const r of bounds) {
        let line = wordLines.find(line => Math.abs(line.top - r.top) < .5);
        if (!line) {
          line = {top: r.top, first: r.width, left: r.left, right: r.right};
          wordLines.push(line);
        }
        line.left = Math.min(line.left, r.left);
        line.right = Math.max(line.right, r.right);
      }
      if (last && bounds.length === 1 && Math.abs(last.top - bounds[0].top) < .5) {
        range.setStart(node, last.end);
        range.setEnd(node, word.index);
        spaceWidth ??= range.getBoundingClientRect().width;
      }
      if (bounds.length) last = {top: bounds.at(-1).top, end: word.index + word[0].length};
    }
  }
  if (spaceWidth === undefined && wordLines.length > 1) {
    const sample = document.createElement('span');
    Object.assign(sample.style, {position: 'fixed', visibility: 'hidden', whiteSpace: 'pre',
      font: cs.font, letterSpacing: cs.letterSpacing});
    sample.textContent = ' ';
    title.append(sample);
    range.selectNodeContents(sample);
    spaceWidth = range.getBoundingClientRect().width;
    sample.remove();
  }
  const underfilled = wordLines.slice(0, -1).map((line, i) =>
    line.right - line.left + spaceWidth + wordLines[i + 1].first)
    .filter(withNext => withNext <= title.clientWidth - 0.5);
  const chips = $$('.predict-chip', p);
  const labels = $$('.predict-chip__label', p);
  return {
    stage: p.dataset.stage, text: title.textContent.trim(),
    doc: doc(), viewport: [innerWidth, innerHeight], width, titleWidth: w(rect(title)),
    wrap: cs.textWrap, mode: cs.textWrapMode, style: cs.textWrapStyle,
    rules: [...document.styleSheets].flatMap(sheet => wrapRules(sheet.cssRules, title)),
    underfilled, lines: wordLines.length, promptPx: parseFloat(cs.fontSize),
    labelPx: labels.map(c => parseFloat(getComputedStyle(c).fontSize)),
    chipPx: chips.map(c => parseFloat(getComputedStyle(c).minHeight)),
    labels: labels.map(label => {
      const clone = label.cloneNode(true);
      $('.predict-chip__mark', clone)?.remove();
      return clone.textContent.trim();
    }),
    committed: !!$('.predict--committed', p),
    clips: [title, ...chips, ...$$('.verdict__why', p)].filter(el => !textFits(el, true))
      .map(el => el.className),
    skip: part($('.recall__skip', p)),
  };
}
"""


def _prompt_errors(snap, lesson, stage, answered=False):
    prompt = lesson.predict_prompt if stage == "predict" else lesson.check["prompt"]
    choices = lesson.choices if stage == "predict" else lesson.check["choices"]
    count = len(choices)
    size = (24, 21, 76 if answered else 96) if stage == "check" else (20, 19, 76)
    problems = []
    if snap["wrap"] != "wrap" or snap.get("mode", "wrap") != "wrap" or (
        snap.get("style", "auto") != "auto"
    ):
        problems.append(f"computed wrap is {snap['wrap']!r}, expected greedy wrap")
    if snap["underfilled"]:
        problems.append(f"next word fits on preceding line: {snap['underfilled']}")
    if abs(snap["width"] - snap["titleWidth"]) > 2:
        problems.append(f"prompt width {snap['titleWidth']} is not content width {snap['width']}")
    if (snap["promptPx"], snap["labelPx"], snap["chipPx"]) != (
        size[0], [size[1]] * count, [size[2]] * count,
    ):
        problems.append(f"wrong prompt/choice/chip sizes: {snap['promptPx']}, "
                        f"{snap['labelPx']}, {snap['chipPx']}")
    if snap["text"].removeprefix("☭ ").split() != prompt.split() or (
        [s.split() for s in snap["labels"]] != [c["label"].split() for c in choices]
    ):
        problems.append("render did not use the shipped prompt and choices")
    if snap["doc"] != [800, 480] or snap["viewport"] != [800, 480] or snap["clips"]:
        problems.append(f"prompt screen clips at 800x480: {snap['doc']}, {snap['clips']}")
    if stage == "check" and snap["committed"] != answered:
        problems.append("did not exercise the requested Check commit state")
    if stage == "recall" and not _touch(snap["skip"]):
        problems.append("Recall Skip does not fit")
    return problems


def _touch(part, min_height=72):
    return part is not None and part["fits"] and part["hit"] and part["height"] >= min_height


def _report_errors(errors):
    assert not errors, f"{len(errors)} violations\n" + "\n".join(errors[:12])


@pytest.mark.parametrize("theme", THEMES)
def test_qa05_prompts_wrap_greedily_at_full_width(course, browser, theme):
    lessons, pages, (source, recall) = course
    errors = []
    rules = []

    def measure(lid, stage, state, *, chosen=None, answered=False):
        _open(browser, pages[lid][state], theme)
        occ = _question_occurrence(lessons[lid]) if stage == "predict" else 0
        _seek(browser, stage, occ)
        if chosen:
            assert _probe(browser, f"return choose({json.dumps(chosen)});"), (lid, stage)
        snap = _probe(browser, PROMPT + SCROLL + """
          const prompt = prompts();
          const p = panel();
          const paging = await pageAll(p, scrollables(p));
          return {...prompt, paging};
        """)
        rules.append(set(snap["rules"]))
        errors.extend(f"{lid}:{stage}:{state}: {e}"
                      for e in _prompt_errors(snap, lessons[lid], stage, answered) + snap["paging"])

    for lid, lesson in lessons.items():
        measure(lid, "predict", "predict")
        measure(lid, "predict", "committed", answered=True)
        if lesson.check:
            measure(lid, "check", "check")
            measure(lid, "check", "check", chosen=lesson.check["choices"][0]["key"])
            for state in ("right", "missed", "retried"):
                measure(lid, "check", state, answered=True)
    _open(browser, recall, theme)
    _seek(browser, "recall")
    snap = _probe(browser, PROMPT + "return prompts();")
    errors.extend(f"recall:{source.id}: {e}" for e in _prompt_errors(snap, source, "recall"))
    if not set(snap["rules"]).intersection(*rules):
        errors.append("Predict, Check and Recall do not share a greedy wrap rule")
    _report_errors(errors)


# Measure roles from the active panel, not from the proposed footer, so a misplaced control is
# reported rather than disappearing from the reference comparison.
CONTROLS = f"const selectors = {json.dumps(SELECTORS)};" + """
function metrics() {
  const p = panel(), feet = $$('.stage-foot', p), foot = feet[0];
  const byRole = Object.fromEntries(Object.entries(selectors).map(([role, selector]) => [
    role, $$(selector, p).map(el => ({
      part: part(el), inFooter: !!foot?.contains(el),
      primary: el.classList.contains('btn--primary'), tuneNext: el.classList.contains('tune__next'),
      secondary: el.classList.contains('btn--secondary'),
      aria: el.getAttribute('aria-label'), type: el.getAttribute('type'),
      glyph: el.textContent.trim(), order: $$('*', p).indexOf(el),
    })),
  ]));
  const controls = Object.values(byRole).flat().map(c => c.part?.box).filter(Boolean);
  const statuses = $$('[data-choice-status], [data-complete-status]', p)
    .filter(el => visible(el) && el.textContent.trim()).map(el => {
      const lines = lineRects(el);
      const obstacles = [...controls, ...$$('.predict-chip, .check__result', p)
        .filter(visible).map(rect)];
      const cs = getComputedStyle(el);
      const automatic = el.parentElement === foot && getComputedStyle(foot).display === 'grid' &&
        cs.position === 'static' && cs.gridRowStart === 'auto' && cs.gridColumnStart === 'auto';
      return {text: el.textContent.trim(), role: el.getAttribute('role'), automatic,
              whole: lines.length > 0 && lines.every(l => unclipped(l.el, l.box)),
              above: controls.length > 0 && lines.every(l =>
                controls.every(c => l.box[3] <= c[1] + .5)),
              clear: lines.every(l => obstacles.every(b => !overlaps(l.box, b)))};
    });
  return {stage: activeStage(), screen: activeScreen(), screenKind: p.dataset.screenKind || null,
          panelCount: $$('.stage-panel').length,
          doc: doc(), count: feet.length, foot: foot && rect(foot), byRole,
          footerMarkup: foot?.matches('footer.stage-foot') ||
            foot?.getAttribute('class').startsWith('predict__actions stage-foot'),
          columns: foot && getComputedStyle(foot).gridTemplateColumns, statuses,
          instrument: p.classList.contains('stage-panel--instrument'),
          demoWaterfall: p.classList.contains('stage-panel--demo-waterfall'),
          controlsScreen: p.classList.contains('stage-panel--controls'),
          cuedInstrument: p.classList.contains('stage-panel--demo-waterfall') ||
            p.classList.contains('stage-panel--controls')};
}
function narration() {
  const band = $('.instrument .stage-panel__body', panel());
  const copy = band && $('.scroll-copy', band);
  if (!band || !copy) return null;
  const lines = lineRects(copy);
  const whole = line => inside(line.box, clientBox(band)) && unclipped(line.el, line.box);
  const cs = getComputedStyle(band);
  const lineHeight = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.45;
  return {view: band.clientHeight, line: lineHeight, firstWhole: lines.some(whole),
          lastWhole: !!lines.length && whole(lines.at(-1)), text: copy.textContent.trim()};
}
function cueMetrics() {
  const p = panel(), foot = $('.stage-foot', p), cue = $('.stage-foot__cue', p);
  if (!foot || !cue || !visible(cue)) return null;
  const footBox = clientBox(foot), cueBox = clientBox(cue);
  const lines = lineRects(cue);
  const tops = [];
  for (const l of lines) {
    if (!tops.some(t => Math.abs(t - l.box[1]) < 2)) tops.push(l.box[1]);
  }
  const controls = ['[data-nav="prev"]', '[data-page-key="up"]', '[data-page-key="down"]',
                    '[data-nav="next"]']
    .map(s => $(s, foot)).filter(visible).map(rect);
  return {
    inFooter: foot.contains(cue),
    hasNarration: !!$('.instrument .stage-panel__body', p),
    lines: tops.length,
    whole: lines.length > 0 &&
      lines.every(l => inside(l.box, cueBox) && inside(l.box, footBox) && unclipped(l.el, l.box)) &&
      cue.scrollHeight <= cue.clientHeight + 1 && cue.scrollWidth <= cue.clientWidth + 1,
    clear: lines.every(l => controls.every(c => !overlaps(l.box, c))),
    text: cue.textContent.trim(),
  };
}
"""


SCROLL = """
const unready = () => ({up: part($('[data-page-key="up"]', panel())),
                        down: part($('[data-page-key="down"]', panel()))});
const overflow = el => el.scrollHeight > el.clientHeight + 2;
const scrollables = p => [p, ...$$('*', p)].filter(el =>
  visible(el) && el.clientHeight > 0 && overflow(el) && isScroll(el));
function gutter(el) {
  const css = getComputedStyle(el);
  return {width: el.offsetWidth - el.clientWidth -
      parseFloat(css.borderLeftWidth) - parseFloat(css.borderRightWidth), css: css.scrollbarWidth};
}
function boxName(el) {
  return el.tagName.toLowerCase() + '.' + String(el.className).replaceAll(' ', '.');
}
function wholeOverflowContent(p) {
  return $$('*', p).filter(visible).flatMap(el => {
    const decoration = 'canvas, svg, svg *, img, .sr-only, .sr-only *, [aria-hidden="true"]';
    if (el.matches(decoration)) return [];
    const css = getComputedStyle(el);
    // Whole-line clipPath on .scroll-copy only masks a partial line, and does not remove its
    // parent's scroll range. UI ellipses are also intentional, except for required lesson copy.
    const required = el.matches('.scroll-copy, .stage-panel__body, .decoder__empty, ' +
      '.decoder__list, .stage-panel__title, .predict-chip__label, .check__result');
    const direct = [...el.childNodes].some(n =>
      n.nodeType === Node.TEXT_NODE && n.textContent.trim());
    if (!required && (!direct || css.textOverflow === 'ellipsis')) return [];
    if (!el.textContent.trim()) return [];
    if (el.clientHeight === 0 && css.display !== 'inline' && css.display !== 'contents')
      return ['unreadable zero-height ' + boxName(el)];
    if (overflow(el) && !isScroll(el) && ['hidden', 'clip'].includes(css.overflowY))
      return ['unreadable clipped ' + boxName(el)];
    if (required && !textFits(el, true)) return ['unreachable copy ' + boxName(el)];
    return [];
  });
}
function hasKey(key, pixels) {
  return !!key && key.hit && key.fits &&
    (pixels ? Math.abs(key.height - pixels) < .5 && Math.abs(key.width - pixels) < .5
      : key.height >= 72 && key.width >= 72);
}
async function pageAll(p, regions, pixels = 0) {
  const failures = [];
  if (!regions.length) return failures;
  const name = i => boxName(regions[i]);
  const max = el => el.scrollHeight - el.clientHeight;
  const keys = unready();
  if (!hasKey(keys.up, pixels) || !hasKey(keys.down, pixels)) {
    failures.push('missing, clipped or undersized page keys');
    return failures;
  }
  for (const el of regions) el.scrollTop = 0;
  await frame();
  const maxTaps = 2 + regions.reduce((n, el) => n + Math.ceil(max(el) / 10), 0);
  for (const direction of ['down', 'up']) {
    for (let taps = 0; taps < maxTaps; taps++) {
      const before = regions.map(el => el.scrollTop);
      const eligible = regions.map((el, i) => ({el, i})).filter(({el}) =>
        direction === 'down' ? max(el) - el.scrollTop > .5 : el.scrollTop > .5);
      if (!eligible.length) break;
      const {el, i} = direction === 'down' ? eligible[0] : eligible.at(-1);
      const key = $(`[data-page-key="${direction}"]`, p);
      if (!hasKey(part(key), pixels) || key.disabled)
        return [`${direction} key is not tappable for ${name(i)}`];
      const style = getComputedStyle(el);
      const line = parseFloat(style.lineHeight) || 1.45 * parseFloat(style.fontSize);
      const distance = Math.max(1, Math.floor(el.clientHeight / line) - 1) * line;
      const expected = direction === 'down' ? Math.min(max(el), before[i] + distance)
        : Math.max(0, before[i] - distance);
      key.click();
      await frame();
      await frame();
      const after = regions.map(el => el.scrollTop);
      if (Math.abs(after[i] - expected) > 1 || after.some((y, j) =>
          j !== i && Math.abs(y - before[j]) > .5))
        return [`${direction} tap did not move ${name(i)} by one step: ${before} -> ${after}, ` +
                `expected ${expected}`];
    }
    if (regions.some(el => direction === 'down' ? max(el) - el.scrollTop > 1 : el.scrollTop > 1))
      failures.push(`${direction} end is unreachable`);
  }
  return failures;
}
async function scrollAudit(p, exact = false, only = null) {
  const regions = scrollables(p);
  const failures = only ? [] : wholeOverflowContent(p);
  const active = only ? regions.filter(el => el === only) : regions;
  if (only && !active.length) failures.push('the decode list is not readable by scrolling');
  for (const el of active) {
    const actual = gutter(el);
    if (actual.css !== 'none' || actual.width !== 0)
      failures.push(`native scrollbar on ${boxName(el)}: ${JSON.stringify(actual)}`);
  }
  if (failures.length === 0) failures.push(...await pageAll(p, regions, exact ? 76 : 0));
  return {failures, count: active.length, requests: layoutRequests};
}
// Reach the final narration line with the same controls a learner uses. The inner narration can
// be moved by an ancestor scroller even when it has no scroll range itself.
async function narrationEnd() {
  const p = panel(), regions = scrollables(p);
  const button = $('[data-page-key="down"]', p);
  let end = narration();
  const bound = 2 + regions.reduce((n, el) => n + Math.ceil(el.scrollHeight / 10), 0);
  for (let i = 0; end && !end.lastWhole && i < bound; i++) {
    if (!hasKey(part(button), 0) || button.disabled) break;
    const before = regions.map(el => el.scrollTop);
    button.click();
    await frame();
    await frame();
    if (regions.every((el, j) => Math.abs(el.scrollTop - before[j]) < .5)) break;
    end = narration();
  }
  return end;
}
"""


def _overlap(a, b):
    return all(min(a[i + 2], b[i + 2]) - max(a[i], b[i]) > 0.5 for i in (0, 1))


def _check_controls(facts, lesson, stage, state, reference):
    order = lesson.stage_order
    label = f"{lesson.id}:{stage}:{state}"
    errors = []

    def require(condition, message):
        if not condition:
            errors.append(f"{label}: {message}")

    require(facts["stage"] == stage and facts["doc"] == [800, 480], "stage missing or overflows")
    require(facts["count"] == 1, "expected one fixed .stage-foot")
    require(facts.get("footerMarkup"), "missing the stage's fixed footer markup")
    if facts.get("foot"):
        box = facts["foot"]
        require(abs(box[3] - box[1] - 76) <= 1 and 0 <= SCREEN[3] - box[3] <= 8,
                f"not a fixed 76px bottom row: {box}")
        require(len(facts["columns"].split()) == 4, f"not four columns: {facts['columns']}")
    screen_kind = facts.get("screenKind")
    screen_num = facts.get("screen")
    panel_count = facts.get("panelCount")
    if screen_num is not None and panel_count:
        is_first = screen_num == 1
        is_last = screen_num == panel_count
    else:
        is_first = stage == order[0]
        is_last = stage == order[-1]
    gated = (
        screen_kind in ("question", "check")
        if screen_kind is not None
        else stage in ("predict", "check")
    )
    expected = {"prev": int(not is_first), "commit": int(gated),
                "onward": 1, "up": 1, "down": 1}
    for role, nodes in facts["byRole"].items():
        require(len(nodes) == expected[role],
                f"{role}: expected {expected[role]}, found {len(nodes)}")
        for item in nodes:
            require(item["inFooter"], f"{role} lies outside the fixed footer")
            seen = item["part"]
            if role in ("up", "down"):
                glyph = {"up": "▲", "down": "▼"}[role]
                require((item["glyph"], item["type"], item["aria"]) == (
                    glyph, "button", "Page " + role,
                ), f"{role} changed its page-key hook")
                if not seen:
                    continue  # Keys stay hidden only if no content is scrollable (QA10a).
                require(abs(seen["width"] - 76) <= 1 and abs(seen["height"] - 76) <= 1,
                        f"{role} is not 76x76")
            require(_touch(seen), f"{role} is clipped, too small or fails hit testing")
            if not seen:
                continue
            box = seen["box"]
            if facts.get("foot"):
                require(not _overlap(box, (0, 0, 800, facts["foot"][1])) and
                        box[3] <= facts["foot"][3] + 0.5, f"{role} is outside the bottom row")
            # Compare min/max of each edge, not just a midpoint reference (1px total tolerance).
            low, high = reference.setdefault(role, (box[:], box[:]))
            for i, edge in enumerate(box):
                low[i] = min(low[i], edge)
                high[i] = max(high[i], edge)
            require(all(b - a <= 1 for a, b in zip(low, high, strict=True)),
                    f"{role} box moved more than 1px: {box}; range {low} to {high}")
            if role == "onward":
                cues = getattr(lesson, "cues", None) or {}
                if (stage == "demo" and cues.get("demo") and not facts["instrument"]
                        and lesson.screens[screen_num].kind == "instrument"):
                    text = "Show me"
                elif not is_last:
                    text = "Next step"
                else:
                    text = "Retry save" if state == "completion-retry" else "Complete lesson"
                require(seen["text"] == text, f"missing {text!r} onward role")
                if not is_last:
                    if gated and stage == "predict" and state != "committed":
                        require(item["primary"] or item["secondary"],
                                "Next step has no action style")
                    else:
                        require(item["primary"], "Next step is not primary")
                    if facts["instrument"]:
                        require(item["tuneNext"], "instrument Next step lost its tune__next hook")
            if role == "prev":
                require(seen["text"] == "‹ Prev", "Previous step label changed")
            if role == "commit":
                text = ("Update call" if state == "committed" else "Lock it in") if (
                    stage == "predict") else (
                    "Try another" if state in ("right", "missed", "retried") else "Commit answer")
                require(seen["text"] == text, f"missing {text!r} commit action")
    ordered = [facts["byRole"][role][0]["order"] for role in ("prev", "up", "down", "onward")
               if len(facts["byRole"][role]) == 1]
    require(ordered == sorted(ordered), "Prev, ▲, ▼ and onward are out of DOM order")
    commit, onward = (facts["byRole"][role] for role in ("commit", "onward"))
    if commit and onward:
        require(commit[0]["order"] < onward[0]["order"], "commit and onward are swapped in the DOM")
    previous = facts["byRole"]["prev"]
    if previous and previous[0]["part"]:
        edge = previous[0]["part"]["box"][2]
        neighbours = [item["part"]["box"][0] for role, nodes in facts["byRole"].items()
                      if role != "prev" for item in nodes if item["part"]]
        require(not neighbours or min(neighbours) - edge >= 23.5,
                "Prev has less than 24px clearance from its neighbouring control")
    visible_boxes = [item["part"]["box"] for nodes in facts["byRole"].values()
                     for item in nodes if item["part"]]
    require(not any(_overlap(a, b) for a, b in combinations(visible_boxes, 2)),
            "control boxes overlap")
    for status in facts["statuses"]:
        require(status["role"] == "status" and status["whole"] and status["above"] and
                status["clear"] and not status["automatic"],
                f"status not whole and separate: {status}")
    if gated or state == "completion-retry":
        require(bool(facts["statuses"]), "expected a rendered status line")
    return errors


def _stage_cue_text(lesson, stage, mode):
    cues = getattr(lesson, "cues", None) or {}
    entry = cues.get(stage)
    if isinstance(entry, dict):
        return entry.get(mode) or ""
    if mode == "picture" and isinstance(entry, str):
        return entry
    return ""


def _narration_errors(snap, lesson, stage, state=None):
    label = f"{lesson.id}:{stage}"
    facts = snap.get("facts") or {}
    if facts.get("cuedInstrument") or facts.get("demoWaterfall"):
        cue = snap.get("cue")
        if not cue:
            return [f"{label}: missing footer cue on cued instrument panel"]
        errors = []
        if cue["hasNarration"]:
            errors.append(f"{label}: cued instrument panel must not render a narration band")
        if not cue["inFooter"] or not cue["whole"] or not cue["clear"]:
            errors.append(f"{label}: cued instrument cue clipped or overlaps controls: {cue}")
        if not 1 <= cue["lines"] <= 2:
            errors.append(f"{label}: cued instrument cue wrapped to {cue['lines']} lines (max 2)")
        mode = "controls" if facts.get("controlsScreen") else "picture"
        expected = (
            ["Not", "tuned"] if lesson.id != 13 and state in ("unavailable", "tool")
            else _stage_cue_text(lesson, stage, mode).split()
        )
        if cue["text"].split() != expected:
            errors.append(
                f"{label}: cued instrument cue text {cue['text']!r} differs from {expected!r}"
            )
        return errors
    at_start, at_end = snap["start"], snap["end"]
    if not at_start or not at_end:
        return [f"{label}: missing instrument narration viewport"]
    if at_start["view"] + 0.5 < at_start["line"] or not at_start["firstWhole"]:
        return [f"{label}: instrument narration has less than one whole visible line"]
    if not at_end["lastWhole"]:
        return [f"{label}: page keys cannot reach the last complete narration line"]
    expected = lesson.stages[stage].split()
    if at_end["text"].split()[-len(expected):] != expected:
        return [f"{label}: narration did not use shipped stage text"]
    return []


def _walk(browser, order, visit):
    return _probe(browser, f"""
      const order = {json.dumps(list(order))}, visits = [], navigation = [];
      const panelIndices = [], screenNumbers = [], visibleCounts = [];
      let reached = await seek(order[0], 0);
      if (reached.missing || reached.stage !== reached.expected)
        return {{visits, navigation: [reached], panelIndices, screenNumbers, visibleCounts}};
      const countVisible = () => {{
        const openCount = $$('.stage-panel:not([hidden])').length;
        const shownCount = $$('.stage-panel').filter(visible).length;
        return openCount === shownCount ? openCount : Math.max(openCount, shownCount, 2);
      }};
      for (let i = 0; i < order.length; i++) {{
        if (i) {{
          reached = await step('next', order[i], i);
          navigation.push(reached);
          if (reached.missing || reached.stage !== reached.expected ||
              reached.index !== i || reached.screen !== i + 1) break;
          if (i === 1) {{
            navigation.push(await step('prev', order[0], 0), await step('next', order[1], 1));
          }}
        }}
        panelIndices.push(activeIndex());
        screenNumbers.push(activeScreen());
        visibleCounts.push(countVisible());
        visits.push(await (async () => {{ {visit} }})());
      }}
      return {{visits, navigation, panelIndices, screenNumbers, visibleCounts}};
    """)


def _check_walk(lesson, result):
    expected = _panel_order(lesson)
    expected_nav = []
    for i in range(1, len(expected)):
        expected_nav.append((expected[i], i))
        if i == 1:
            expected_nav.append((expected[0], 0))
            expected_nav.append((expected[1], 1))
    nav = result.get("navigation") or []
    faults = [
        f"{lesson.id}: navigation did not reach stage: {s}"
        for s in nav
        if s.get("missing") or s["stage"] != s["expected"]
        or ("expectedIndex" in s and s.get("index") != s["expectedIndex"])
        or ("screen" in s and "expectedIndex" in s and s.get("screen") != s["expectedIndex"] + 1)
    ]
    actual_nav = [(s.get("stage"), s.get("index")) for s in nav]
    if actual_nav != expected_nav:
        faults.append(
            f"{lesson.id}: walk navigation {actual_nav!r} did not match expected {expected_nav!r}"
        )
    if len(result["visits"]) != len(expected):
        faults.append(f"{lesson.id}: missing stage measurements in route walk "
                      f"({len(result['visits'])}/{len(expected)})")
    expected_indices = list(range(len(expected)))
    if result.get("panelIndices") != expected_indices:
        faults.append(
            f"{lesson.id}: walk panel indices {result.get('panelIndices')!r} "
            f"did not match {expected_indices!r}"
        )
    expected_screens = list(range(1, len(expected) + 1))
    if result.get("screenNumbers") is not None and result.get("screenNumbers") != expected_screens:
        faults.append(
            f"{lesson.id}: walk screen numbers {result.get('screenNumbers')!r} "
            f"did not match {expected_screens!r}"
        )
    if result.get("visibleCounts") != [1] * len(expected):
        faults.append(
            f"{lesson.id}: walk visible panel counts {result.get('visibleCounts')!r} not all 1"
        )
    return faults


def _qa07_visit():
    return """
      const facts = metrics();
      const start = facts.instrument && !facts.cuedInstrument ? narration() : null;
      const end = facts.instrument && !facts.cuedInstrument ? await narrationEnd() : null;
      const cue = facts.cuedInstrument ? cueMetrics() : null;
      return {facts, start, end, cue, after: metrics()};
    """


def _measure_controls(browser):
    return _probe(browser, CONTROLS + SCROLL + _qa07_visit())


def _send_errors(browser, pages, theme, lesson, reference):
    errors = []
    for state, label in OUTCOMES:
        _open(browser, pages[28]["walk"], theme, outcome={"status": state, "reason": label})
        _seek(browser, "try")
        # Exercise the existing readout with exactly the outcome strings the other fit gate uses.
        # This changes only its displayed fixture text and never taps Send or makes a write.
        snap = _probe(browser, CONTROLS + f"""
          const p = panel();
          const root = $('[data-lora-send-permit]', p);
          const outcome = $('[data-lora-outcome]', root);
          const readback = visible(outcome) && outcome.dataset.state === {json.dumps(state)};
          outcome.textContent = {json.dumps(label)};
          const els = {{
            receiver: $('[data-lora-panel]', p), narration: $('.stage-panel__body', p),
            destination: $('.lora-send__destination', root), send: $('[data-lora-send]', root),
            antenna: $('[data-safety-notice]', root), readout: $('.lora-send__readout', root),
          }};
          const parts = Object.fromEntries(
            Object.entries(els).map(([name, el]) => [name, part(el)]));
          const copy = ['narration', 'antenna', 'readout'].map(name => textFits(els[name], true));
          const input = part($('[data-lora-destination]', root));
          return {{parts, copy, input, readback, controls: metrics(), requests: layoutRequests}};
        """)
        errors.extend(_check_controls(snap["controls"], lesson, "try", state, reference))
        for key, item in snap["parts"].items():
            if not item or (key in ("destination", "send", "antenna") and
                            (not item["fits"] or not item["hit"])):
                errors.append(f"28:try:{state}: {key} clipped, missing or covered")
        boxes = {key: part["box"] for key, part in snap["parts"].items() if part}
        for a, b in combinations(boxes, 2):
            if _overlap(boxes[a], boxes[b]):
                errors.append(f"28:try:{state}: {a} overlaps {b}")
        if not all(snap["copy"]) or not snap["readback"] or not _touch(snap["input"], 1):
            errors.append(f"28:try:{state}: unreadable notice, narration, destination or readout")
        if any(path == "/api/lora/send" for _, path in snap["requests"]):
            errors.append(f"28:try:{state}: navigation requested a send")
    return errors


@pytest.mark.parametrize("theme", THEMES)
def test_qa07_controls_keep_fixed_boxes_on_every_stage(course, browser, theme):
    lessons, pages, _ = course
    reference, errors = {}, []

    def check(lesson, stage, state, snap):
        errors.extend(_check_controls(snap["facts"], lesson, stage, state, reference))
        if snap["facts"]["instrument"]:
            errors.extend(_narration_errors(snap, lesson, stage, state))
        for role in SELECTORS:
            if ([node["part"]["box"] if node["part"] else None
                 for node in snap["facts"]["byRole"][role]] !=
                [node["part"]["box"] if node["part"] else None
                 for node in snap["after"]["byRole"][role]]):
                errors.append(f"{lesson.id}:{stage}:{state}: {role} shifted while paging narration")

    def visit(lid, stage, state, *, mode="unavailable", chosen=None):
        _open(browser, pages[lid][state], theme, mode)
        occ = _question_occurrence(lessons[lid]) if stage == "predict" else 0
        _seek(browser, stage, occ)
        if chosen:
            assert _probe(browser, f"return choose({json.dumps(chosen)});"), (lid, stage)
        check(lessons[lid], stage, state, _measure_controls(browser))

    for lid, lesson in lessons.items():
        panels = _panel_order(lesson)
        _open(browser, pages[lid]["walk"], theme, "normal")
        result = _walk(browser, panels, CONTROLS + SCROLL + _qa07_visit())
        errors.extend(_check_walk(lesson, result))
        for stage, snap in zip(panels, result["visits"]):
            check(lesson, stage, "walk", snap)
        for key in PAGE_KEYS:
            if pages[lid]["walk"].count(key) != len(panels):
                errors.append(f"{lid}: page-key markup is not present verbatim on every panel")
        if lesson.needs_hardware:
            for mode in ("unavailable", "tool"):
                _open(browser, pages[lid]["walk"], theme, mode)
                result = _walk(browser, panels, CONTROLS + SCROLL + _qa07_visit())
                errors.extend(_check_walk(lesson, result))
                for stage, snap in zip(panels, result["visits"]):
                    if snap["facts"]["instrument"]:
                        check(lesson, stage, mode, snap)
        visit(lid, "predict", "predict", chosen=lesson.choices[0]["key"])
        visit(lid, "predict", "committed")
        if lesson.check:
            visit(lid, "check", "check", chosen=lesson.check["choices"][0]["key"])
            for state in ("right", "missed", "retried"):
                visit(lid, "check", state)

    _open(browser, pages[8]["saved-notice"], theme)
    _seek(browser, "check")
    snap = _measure_controls(browser)
    check(lessons[8], "check", "saved-notice", snap)
    if SAVED_NOTICE not in [s["text"] for s in snap["facts"]["statuses"]]:
        errors.append("8:check: saved-progress status lost after a read fault")

    # Completion retry uses the real click and renders the endpoint's failure message. A long
    # shipped Explain gives the page keys and status an opportunity to coexist.
    last = max((lesson for lesson in lessons.values() if lesson.stage_order[-1] == "explain"),
               key=lambda lesson: len(lesson.stages["explain"]) + len(lesson.concept))
    _open(browser, pages[last.id]["walk"], theme)
    _seek(browser, "explain")
    retry = _probe(browser, CONTROLS + """
      const button = $('[data-complete]', panel());
      button?.click();  // the fetch fixture returns a single failed save, with no live request
      await frame();
      return {ready: button?.textContent.trim() === 'Retry save',
              reached: layoutRequests.some(([method, path]) =>
                method === 'POST' && path === '/api/complete')};
    """)
    if retry != {"ready": True, "reached": True}:
        errors.append(f"{last.id}:explain: did not render the completion retry: {retry}")
    snap = _measure_controls(browser)
    check(last, "explain", "completion-retry", snap)
    if "Progress couldn't be saved" not in [s["text"] for s in snap["facts"]["statuses"]]:
        errors.append(f"{last.id}:explain: retry status did not report the failed save")
    if not all(snap["facts"]["byRole"][d] and snap["facts"]["byRole"][d][0]["part"]
               for d in ("up", "down")):
        errors.append(f"{last.id}:explain: retry status not exercised with both page keys visible")

    errors.extend(_send_errors(browser, pages, theme, lessons[28], reference))
    for mode, badge in (("normal", "LIVE"), ("unavailable", "UNAVAILABLE")):
        _open(browser, pages[65]["walk"], theme, mode)
        _seek(browser, "demo")
        snap = _measure_controls(browser)
        check(lessons[65], "demo", mode, snap)
        observed = _probe(browser, """
          const badge = $('[data-rayhunter-badge]', panel());
          return visible(badge) && badge.textContent.trim();
        """)
        if observed != badge:
            errors.append(f"65:demo:{mode}: expected Orbic state {badge!r}, got {observed!r}")
    _report_errors(errors)


def test_page_keys_sit_together_beside_prev(course, browser):
    lessons, pages, _ = course
    expected_x = {
        "prev": (18, 114), "up": (138, 214), "down": (226, 302),
        "commit": (326, 542), "onward": (566, 782),
    }
    visit = f"const selectors = {json.dumps(SELECTORS)};" + """
      const p = panel(), foot = $('.stage-foot', p), notice = $('.safety-notice', p);
      const boxes = Object.fromEntries(Object.entries(selectors).map(([role, selector]) => {
        const el = $(selector, p);
        return [role, visible(el) ? rect(el) : null];
      }));
      return {view, boxes, foot: foot && rect(foot),
              screenKind: p.dataset.screenKind || null,
              nextDisabled: $('[data-nav="next"]', p)?.matches(':disabled') ?? false,
              gap: foot && getComputedStyle(foot).columnGap,
              tracks: foot && getComputedStyle(foot).gridTemplateColumns,
              notice: visible(notice) ? rect(notice) : null,
              noticeFits: !!foot?.contains(notice) &&
                          inside(rect(notice), rect(foot)) && inside(rect(notice), view) &&
                          textFits(notice)};
    """

    def near(actual, expected):
        return all(abs(a - b) <= 1 for a, b in zip(actual, expected, strict=True))

    errors, measured, first_stage_keys, notices = [], {}, set(), set()
    for theme in THEMES:
        for lid, lesson in lessons.items():
            panels = _panel_order(lesson)
            _open(browser, pages[lid]["walk"], theme, "normal")
            result = _walk(browser, panels, visit)
            errors.extend(_check_walk(lesson, result))
            for i, (stage, snap) in enumerate(zip(panels, result["visits"])):
                label = f"{lid}:{stage}:{theme}"
                boxes = snap["boxes"]
                if snap["view"] != list(SCREEN) or snap["nextDisabled"]:
                    errors.append(f"{label}: wrong viewport or disabled Next: {snap}")
                if snap["gap"] != "24px" or snap["tracks"] != "96px 164px 216px 216px":
                    errors.append(f"{label}: action tracks {snap['tracks']}, gap {snap['gap']}")
                for role, box in boxes.items():
                    if not box:
                        gated = (
                            snap["screenKind"] in ("question", "check")
                            if snap["screenKind"] is not None
                            else stage in ("predict", "check")
                        )
                        if (role == "prev" and i > 0) or role == "onward" or (
                                role == "commit" and gated):
                            errors.append(f"{label}: missing {role}")
                        continue
                    x, y = (box[0], box[2]), (box[1], box[3])
                    measured.setdefault((stage, role), set()).add(x)
                    if i == 0 and role in ("up", "down"):
                        first_stage_keys.add((theme, role))
                    if not near(x, expected_x[role]) or not near(y, (401, 477)):
                        errors.append(f"{label}: {role} x={x}, y={y} expected "
                                      f"x={expected_x[role]}, y=(401, 477)")
                    if role in ("up", "down") and not near(
                        (box[2] - box[0], box[3] - box[1]), (76, 76)
                    ):
                        errors.append(f"{label}: {role} is not 76×76: {box}")
                if i == 0 and boxes["prev"] is not None:
                    errors.append(f"{label}: first-stage Prev slot is not empty")
                if boxes["prev"]:
                    right = boxes["prev"][2]
                    if any(box and box[0] - right < 23.5
                           for role, box in boxes.items() if role != "prev"):
                        errors.append(f"{label}: Prev has less than 24 px clearance")
                up, down = boxes["up"], boxes["down"]
                if up and down and abs(down[0] - up[2] - 12) > 1:
                    errors.append(f"{label}: page keys do not have a 12 px gap")
                if lid == 6 and (snap["notice"] or stage not in ("predict", "check")):
                    notice = snap["notice"]
                    notices.add(tuple(notice) if notice else None)
                    if not (notice and snap["noticeFits"] and near(
                            (notice[0], notice[2]), (326, 542))):
                        errors.append(f"{label}: antenna notice {notice} outside its action cell "
                                      f"in {snap['foot']}")

    assert first_stage_keys == {(theme, role) for theme in THEMES for role in ("up", "down")}, (
        f"did not exercise visible keys with an empty Prev slot in each theme: {first_stage_keys}"
    )
    assert not errors, (
        f"{len(errors)} violations\n" + "\n".join(errors[:12]) +
        f"\nObserved x ranges by stage and role: {measured}\nLesson 6 antenna boxes: {notices}"
    )


def test_first_frame_shows_a_prose_line_under_the_figure(course, browser):
    _, pages, _ = course
    errors = []
    for lid in (8, 10):
        for theme in THEMES:
            _open(browser, pages[lid]["walk"], theme)
            snap = _probe(browser, """
              const p = panel(), body = $('.stage-panel__body', p);
              const figure = body && $('figure', body);
              const copy = body && $('.scroll-copy', body);
              const reading = body && clientBox(body);
              const fragments = lineRects(copy);
              const first = fragments[0];
              const line = first ? fragments.filter(l => l.box[1] < first.box[3] &&
                                                         l.box[3] > first.box[1]) : [];
              return {stage: activeStage(), view, scrollTop: body?.scrollTop, reading,
                      figure: figure && rect(figure), line: line.map(l => l.box),
                      whole: !!figure && !!first && figure.nextElementSibling === copy &&
                             line.every(l => inside(l.box, reading) && unclipped(l.el, l.box))};
            """)
            if (snap["stage"], snap["view"], snap["scrollTop"], snap["whole"]) != (
                "frame", list(SCREEN), 0, True,
            ):
                errors.append(f"{lid}:frame:{theme}: first prose line not wholly visible: {snap}")
    _report_errors(errors)


POPULATE = """
function populate() {
  // Append anonymous geometry-only rows to every decoder's actual list, not a stand-in container.
  // The dedicated FSK check leaves this alone and exercises the shipped decoder fetch/render path.
  for (const list of $$('.stage-panel .decoder__list')) {
    const receiver = list.closest('.decoder') || list.parentElement;
    const badge = $('.decoder__status', receiver);
    if (badge) DecoderPanel.showLive(badge, {state: 'running'});
    for (const empty of $$('.decoder__empty', receiver)) empty.hidden = true;
    list.hidden = false;
    list.replaceChildren(...Array.from({length: 12}, (_, i) => {
      const row = document.createElement(list.matches('ul, ol') ? 'li' : 'div');
      row.className = 'decoder__item';
      const label = document.createElement('span');
      label.className = 'decoder__model';
      label.textContent = 'Sample ' + (i + 1);
      row.append(label);
      return row;
    }));
  }
}
"""


def _fsk_screen(browser, pages, theme):
    _open(browser, pages[10]["fsk-try"], theme, "fsk")
    _wait(browser, """(() => {
      const active = document.querySelector('.stage-panel:not([hidden])');
      const list = active?.querySelector('[data-decode-list]');
      return active?.dataset.stage === 'try' && list?.children.length === 12 &&
             list.scrollHeight > list.clientHeight + 2 && list.clientHeight > 0;
    })()""")
    # The decoder polls again in normal operation. Once the rows have landed, freeze this
    # particular fixture response so a poll cannot replace the rows halfway through a page tap.
    _ev(browser, "[...layoutTimers].forEach(id => clearTimeout(id));")


def test_qa10a_lesson_10_decode_list_pages_with_keys_and_no_native_scrollbar(course, browser):
    _, pages, _ = course
    _fsk_screen(browser, pages, "dark")
    audited = _probe(browser, SCROLL + """
      const p = panel();
      return await scrollAudit(p, true, $('[data-decode-list]', p));
    """)
    assert audited["count"] == 1, "the rendered FSK list must actually overflow"
    _report_errors(audited["failures"])
    assert {"GET /api/replay/recordings", "POST /api/tuning", "GET /api/decode"} <= {
        f"{method} {path}" for method, path in audited["requests"]
    }


def _scroll_negative_controls(browser, pages, theme):
    _fsk_screen(browser, pages, theme)
    results = _probe(browser, SCROLL + """
      const p = panel(), list = $('[data-decode-list]', p);
      const measure = () => scrollAudit(p, true, list);
      const clean = await measure();

      const original = list.style.scrollbarWidth;
      list.style.scrollbarWidth = 'auto';
      const native = await measure();
      list.style.scrollbarWidth = original;

      const down = $('[data-page-key="down"]', p), marker = document.createComment('restore key');
      down?.before(marker);
      down?.remove();
      const missing = await measure();
      if (down) marker.replaceWith(down);
      await frame();

      const swallow = event => event.stopImmediatePropagation();
      p.addEventListener('click', swallow, true);
      const inert = await measure();
      p.removeEventListener('click', swallow, true);
      return {clean, native, missing, inert};
    """)
    _report_errors(results["clean"]["failures"])
    assert any("native scrollbar" in defect for defect in results["native"]["failures"]), results
    assert any("page keys" in defect for defect in results["missing"]["failures"]), results
    assert any("did not move" in defect for defect in results["inert"]["failures"]), results


@pytest.mark.parametrize("theme", THEMES)
def test_qa10a_no_lesson_stage_box_relies_on_a_native_scrollbar(course, browser, theme):
    lessons, pages, _ = course
    errors, overflowing = [], 0
    for lid, lesson in lessons.items():
        for mode in ("populated", "unavailable"):
            _open(browser, pages[lid]["walk"], theme, mode)
            if mode == "populated":
                _probe(browser, POPULATE + """
                  [...layoutTimers].forEach(id => clearTimeout(id));
                  populate();
                  await frame();
                """)
            panels = _panel_order(lesson)
            walked = _walk(browser, panels, SCROLL + """
              const p = panel(), measured = await scrollAudit(p);
              return {stage: activeStage(), doc: doc(), count: measured.count,
                      failures: measured.failures};
            """)
            errors.extend(_check_walk(lesson, walked))
            for expected, actual in zip(panels, walked["visits"]):
                if actual["stage"] != expected or actual["doc"] != [800, 480]:
                    errors.append(f"{lid}:{mode}:{expected}: missing or overflowing stage {actual}")
                overflowing += actual["count"]
                errors.extend(f"{lid}:{expected}:{mode}: {e}" for e in actual["failures"])
    assert overflowing > 0, "no actual scrolling boxes exercised"
    _report_errors(errors)
    _scroll_negative_controls(browser, pages, theme)


@pytest.mark.parametrize("theme", THEMES)
def test_qa05_check_chips_render_at_specified_heights(course, browser, theme):
    lessons, pages, _ = course
    errors = []
    states = (
        ("check", 96, False),
        ("right", 76, False),
        ("missed", 76, True),
        ("retried", 76, True),
    )
    for lid in (1, 2, 62):
        expected_labels = [c["label"].split() for c in lessons[lid].check["choices"]]
        for state, expected_h, expect_mark in states:
            _open(browser, pages[lid][state], theme)
            _seek(browser, "check")
            snap = _probe(browser, """
              const p = panel();
              const chips = $$('.predict-chip', p).map(chip => {
                const box = rect(chip);
                const inner = clientBox(chip);
                const key = $('.predict-chip__key', chip);
                const keyBox = key ? rect(key) : null;
                const label = $('.predict-chip__label', chip);
                const mark = $('.predict-chip__mark', chip);
                const markBox = mark && visible(mark) ? rect(mark) : null;
                const labelLines = lineRects(label);
                const markLines = mark ? lineRects(mark) : [];
                const clone = label.cloneNode(true);
                $('.predict-chip__mark', clone)?.remove();
                return {
                  height: h(box),
                  fontPx: parseFloat(getComputedStyle(label).fontSize),
                  text: clone.textContent.trim(),
                  chipScrollOk: chip.scrollHeight <= chip.clientHeight + 1 &&
                                chip.scrollWidth <= chip.clientWidth + 1,
                  labelScrollOk: label.scrollHeight <= label.clientHeight + 1 &&
                                 label.scrollWidth <= label.clientWidth + 1,
                  linesInChip: labelLines.length > 0 && labelLines.every(
                    l => inside(l.box, inner) && unclipped(l.el, l.box)
                  ),
                  keyFits: !!keyBox && inside(keyBox, inner) && unclipped(key, keyBox) &&
                           labelLines.every(l => !overlaps(l.box, keyBox)),
                  isAnswer: chip.classList.contains('predict-chip--answer'),
                  markText: mark ? mark.textContent.trim() : '',
                  markFits: !mark || (!!markBox && inside(markBox, inner) &&
                            unclipped(mark, markBox) &&
                            (!keyBox || !overlaps(markBox, keyBox)) &&
                            markLines.length > 0 &&
                            markLines.every(l => inside(l.box, inner) && unclipped(l.el, l.box))),
                };
              });
              return {doc: doc(), chips};
            """)
            prefix = f"{lid}:check:{state}"
            if snap["doc"] != [800, 480]:
                errors.append(f"{prefix}: document overflow {snap['doc']}")
            if [c["text"].split() for c in snap["chips"]] != expected_labels:
                errors.append(f"{prefix}: chip labels did not match shipped check choices")
            for idx, chip in enumerate(snap["chips"]):
                if abs(chip["height"] - expected_h) > 0.5:
                    errors.append(
                        f"{prefix}: chip {idx} rendered height {chip['height']:.2f}px, "
                        f"expected {expected_h}px"
                    )
                if chip["fontPx"] != 21:
                    errors.append(f"{prefix}: chip {idx} font size {chip['fontPx']}px != 21px")
                if not chip["chipScrollOk"] or not chip["labelScrollOk"] or not chip["linesInChip"]:
                    errors.append(f"{prefix}: chip {idx} label clipped inside rendered box: {chip}")
                if not chip["keyFits"]:
                    errors.append(f"{prefix}: chip {idx} key clipped or overlaps label: {chip}")
                if chip["isAnswer"] and (not chip["markFits"] or "Answer" not in chip["markText"]):
                    errors.append(f"{prefix}: chip {idx} Answer mark missing or clipped: {chip}")
            answer_count = sum(1 for c in snap["chips"] if c["isAnswer"])
            if answer_count != (1 if expect_mark else 0):
                errors.append(
                    f"{prefix}: expected {int(expect_mark)} answer mark, got {answer_count}"
                )
    _report_errors(errors)


def _open_stopped_decode(browser, html, theme, stopped_body):
    _ev(browser, FETCH + f"""
      (() => {{
        layoutFixture('unavailable', null);
        const baseFetch = window.fetch;
        const stoppedBody = {json.dumps(stopped_body)};
        window.fetch = (input, opts) => {{
          const path = new URL(input.url || input, location.href).pathname;
          if (path === '/api/decode') {{
            layoutRequests.push([opts?.method || input.method || 'GET', path]);
            return Promise.resolve(new Response(JSON.stringify(stoppedBody), {{
              status: 503, headers: {{'Content-Type': 'application/json'}},
            }}));
          }}
          return baseFetch(input, opts);
        }};
        localStorage.setItem('sigint101.theme', {json.dumps(theme)});
        document.open(); document.write({json.dumps(html)}); document.close();
      }})();
    """)
    state = _ev(browser, """
      (async () => {
        while (document.readyState !== 'complete') await new Promise(requestAnimationFrame);
        await document.fonts.ready;
        await new Promise(requestAnimationFrame);
        const panels = [...document.querySelectorAll('.stage-panel')];
        const openPanels = panels.filter(p => !p.hidden);
        const visiblePanels = panels.filter(p =>
          p.getClientRects().length > 0 && getComputedStyle(p).visibility === 'visible' &&
          !p.closest('[hidden]'));
        return [document.querySelector('.app')?.dataset.theme,
                [...document.fonts].some(font => font.family.includes('PT Mono') &&
                                                  font.status === 'loaded'),
                panels.length === 0 || (openPanels.length === 1 && visiblePanels.length === 1)];
      })()
    """, wait=True)
    assert state == [theme, True, True], state


@pytest.mark.parametrize("theme", THEMES)
def test_qa07_stopped_decoder_keeps_first_narration_line_in_view(course, browser, theme):
    from types import SimpleNamespace

    from sigint101.childproc import MAX_RETRY_S, TAIL_CHARS, describe_exits

    lessons, pages, _ = course
    raw_err = "usb_claim_interface error -6: " + " ".join(
        f"claim attempt {i} failed while opening receiver" for i in range(1, 9)
    )
    assert len(raw_err) > TAIL_CHARS
    reason = describe_exits(
        [(SimpleNamespace(args=["rtl_433"]), 1)],
        tail=[raw_err],
        tool="rtl_433",
    )
    stopped_body = {
        "available": False,
        "reason": reason,
        "command": None,
        "decodes": [],
        "cause": "stopped",
        "state": "stopped",
        "retry_in": MAX_RETRY_S,
    }
    _open_stopped_decode(browser, pages[10]["fsk-try"], theme, stopped_body)
    _wait(browser, """(() => {
      const p = document.querySelector('.stage-panel:not([hidden])');
      const badge = p?.querySelector('[data-decode-badge]');
      const empty = p?.querySelector('[data-decode-empty]');
      return p?.dataset.stage === 'try' &&
             badge?.textContent.trim() === 'STOPPED' &&
             empty?.textContent.includes('retrying in 30 s');
    })()""")
    _ev(browser, "[...layoutTimers].forEach(id => clearTimeout(id));")

    snap = _probe(browser, CONTROLS + SCROLL + """
      const p = panel();
      const inst = $('.instrument', p);
      const empty = $('[data-decode-empty]', p);
      const band = $('.instrument .stage-panel__body', p);
      const copy = $('.scroll-copy', band);
      const instBox = clientBox(inst);
      const bandBox = clientBox(band);
      const emptyLinesAtRest = lineRects(empty);
      const narrLinesAtRest = lineRects(copy);
      const firstNarrBox = narrLinesAtRest.length ? narrLinesAtRest[0].box : null;
      const startControls = metrics();
      const startNarration = narration();
      const regions = scrollables(p);
      const nativeScrollbars = regions.map(el => ({box: boxName(el), ...gutter(el)}))
        .filter(g => g.css !== 'none' || g.width !== 0);

      const lineVisibleIn = (line, box) =>
        inside(line.box, box) && inside(line.box, instBox) && unclipped(line.el, line.box);
      const reasonEndVisible = () => {
        const lines = lineRects(empty);
        return lines.length > 0 && lineVisibleIn(lines.at(-1), clientBox(empty));
      };
      const reasonStartVisible = () => {
        const lines = lineRects(empty);
        return lines.length > 0 && lineVisibleIn(lines[0], clientBox(empty));
      };

      let reachedReasonEnd = reasonEndVisible();
      let endNarration = startNarration;
      const down = $('[data-page-key="down"]', p);
      const up = $('[data-page-key="up"]', p);
      const bound = 4 + regions.reduce((n, el) => n + Math.ceil(el.scrollHeight / 10), 0);
      for (let i = 0; i < bound && (!reachedReasonEnd || !endNarration?.lastWhole); i++) {
        if (!hasKey(part(down), 0) || down.disabled) break;
        const before = regions.map(el => el.scrollTop);
        down.click();
        await frame();
        await frame();
        if (reasonEndVisible()) reachedReasonEnd = true;
        endNarration = narration();
        if (regions.every((el, j) => Math.abs(el.scrollTop - before[j]) < .5)) break;
      }
      const afterDownControls = metrics();

      for (let i = 0; i < bound && regions.some(el => el.scrollTop > 0.5); i++) {
        if (!hasKey(part(up), 0) || up.disabled) break;
        const before = regions.map(el => el.scrollTop);
        up.click();
        await frame();
        await frame();
        if (regions.every((el, j) => Math.abs(el.scrollTop - before[j]) < .5)) break;
      }
      const returnedTop = regions.every(el => el.scrollTop <= 0.5);
      const backToStart = reasonStartVisible() && !!narration()?.firstWhole;

      return {
        doc: doc(),
        badge: $('[data-decode-badge]', p)?.textContent.trim(),
        reasonText: empty.textContent.trim(),
        reasonLineCount: emptyLinesAtRest.length,
        instBox,
        bandBox,
        firstNarrBox,
        firstInInst: !!firstNarrBox && inside(firstNarrBox, instBox) &&
                     inside(firstNarrBox, bandBox),
        startControls,
        afterDownControls,
        startNarration,
        endNarration,
        reachedReasonEnd,
        returnedTop,
        backToStart,
        nativeScrollbars,
      };
    """)

    assert snap["doc"] == [800, 480], snap["doc"]
    assert snap["badge"] == "STOPPED", snap["badge"]
    assert reason in snap["reasonText"] and "retrying in 30 s" in snap["reasonText"], (
        snap["reasonText"]
    )
    assert snap["reasonLineCount"] >= 4, (
        f"expected 4+ line STOPPED notice, got {snap['reasonLineCount']}"
    )
    assert not snap["nativeScrollbars"], snap["nativeScrollbars"]
    assert snap["firstInInst"] and snap["startNarration"]["firstWhole"], (
        f"first narration line pushed out of instrument viewport at rest: "
        f"inst={snap['instBox']}, band={snap['bandBox']}, firstLine={snap['firstNarrBox']}, "
        f"startNarration={snap['startNarration']}"
    )
    assert snap["reachedReasonEnd"], "end of STOPPED reason is not reachable by paging"
    assert snap["endNarration"]["lastWhole"], "last narration line is not reachable by paging"
    assert snap["returnedTop"] and snap["backToStart"], (
        f"paging back up did not restore top of reason and narration: "
        f"returnedTop={snap['returnedTop']}, backToStart={snap['backToStart']}"
    )

    reference = {}
    errors = []
    errors.extend(
        _check_controls(snap["startControls"], lessons[10], "try", "stopped", reference)
    )
    errors.extend(
        _check_controls(snap["afterDownControls"], lessons[10], "try", "stopped", reference)
    )
    errors.extend(_narration_errors(
        {"start": snap["startNarration"], "end": snap["endNarration"]}, lessons[10], "try",
    ))
    _report_errors(errors)


A1_LINES = r"""
var px = value => Number(value.toFixed(2));
var pixels = box => box.map(px).join(',');

function copyClipBox(copy) {
  const box = rect(copy);
  const inset = /^inset\(([^)]+)\)$/.exec(getComputedStyle(copy).clipPath);
  if (!inset) return [-Infinity, -Infinity, Infinity, Infinity];
  const [top, right = top, bottom = top, left = right] = inset[1].split(/\s+round\s+/)[0]
    .trim().split(/\s+/);
  const length = (value, size) => parseFloat(value) * (value.endsWith('%') ? size / 100 : 1);
  return [box[0] + length(left, w(box)), box[1] + length(top, h(box)),
          box[2] - length(right, w(box)), box[3] - length(bottom, h(box))];
}

function narrationLines(band, copy) {
  const box = clientBox(band), clip = copyClipBox(copy), lines = lineRects(copy);
  const whole = [], partial = [];
  lines.forEach(({box: line, el}, index) => {
    const painted = [Math.max(clip[0], line[0]), Math.max(clip[1], line[1]),
                     Math.min(clip[2], line[2]), Math.min(clip[3], line[3])];
    if (w(painted) <= .5 || h(painted) <= .5 || !overlaps(painted, box)) return;
    if (inside(line, box) && inside(line, clip) && unclipped(el, line)) whole.push(index);
    if (line[1] < box[1] - .5) partial.push('top');
    if (line[3] > box[3] + .5) partial.push('bottom');
  });
  const lineHeight = parseFloat(getComputedStyle(band).lineHeight);
  return {whole, partial: [...new Set(partial)], count: lines.length,
          size: `${band.clientHeight}px band, ${px(lineHeight)}px line`};
}

function narrationRest(snap) {
  return snap.count > 0 && (snap.whole.length === snap.count ||
                           (snap.whole.length >= 3 && !snap.partial.length));
}

function restOffender(snap) {
  if (narrationRest(snap)) return null;
  const partLines = snap.partial.length ? `, part at ${snap.partial.join('/')}` : '';
  return `rest: ${snap.whole.length}/${snap.count} whole${partLines}; ${snap.size}`;
}
"""


A1_NARRATION = r"""
const p = panel();
if (!p.matches('.stage-panel--instrument')) return null;
if (p.matches('.stage-panel--demo-waterfall, .stage-panel--controls')) {
  const cue = $('.stage-foot__cue', p), foot = $('.stage-foot', p);
  if (!visible(cue) || !visible(foot)) return ['rest: missing footer cue'];
  if ($('.instrument .stage-panel__body', p)) return ['rest: unexpected narration band'];
  const lines = lineRects(cue), footBox = clientBox(foot), cueBox = clientBox(cue);
  const tops = [];
  for (const l of lines) {
    if (!tops.some(t => Math.abs(t - l.box[1]) < 2)) tops.push(l.box[1]);
  }
  const errors = [];
  if (!tops.length || tops.length > 2) errors.push(`cue lines ${tops.length}, expected 1-2`);
  if (lines.some(l => !inside(l.box, cueBox) || !inside(l.box, footBox) ||
                      !unclipped(l.el, l.box)) ||
      cue.scrollHeight > cue.clientHeight + 1 || cue.scrollWidth > cue.clientWidth + 1)
    errors.push('cue line clipped outside cue box or footer');
  const cueMode = p.matches('.stage-panel--controls') ? 'controls' : 'picture';
  const expectedCue = expectedCues[`${activeStage()}:${cueMode}`] || null;
  if (expectedCue && cue.textContent.trim().split(/\s+/).join(' ') !== expectedCue.join(' '))
    errors.push(`cue text ${JSON.stringify(cue.textContent.trim())} differs from expected`);
  return errors;
}
const band = $('.instrument .stage-panel__body', p), copy = band && $('.scroll-copy', band);
if (!visible(band) || !visible(copy)) return ['rest: missing narration band or copy'];

const regions = [p, ...$$('*', p)].filter(el => visible(el) && isScroll(el));
for (const el of regions) el.scrollTop = 0;
await frame();
await frame();
let snap = narrationLines(band, copy);
const errors = [restOffender(snap)].filter(Boolean);

const dial = $('.tune', p), caption = dial && $('.tune__caption', dial);
if (visible(dial) && rect(dial)[2] <= clientBox(band)[0] + .5 && caption &&
    (!visible(caption) || !inside(rect(caption), rect(dial)) ||
     caption.scrollWidth > caption.clientWidth + .5)) {
  errors.push(`caption cut: ${caption.scrollWidth}/${caption.clientWidth}px; ${snap.size}`);
}

const last = snap.count - 1;
let reachedLast = snap.whole.includes(last);
const down = $('[data-page-key="down"]', p);
const ready = () => visible(down) && !down.matches(':disabled');
const limit = 2 + Math.ceil(regions.reduce((n, el) =>
  n + Math.max(0, el.scrollHeight - el.clientHeight), 0) / 10);
for (let tap = 1; tap <= limit && ready(); tap++) {
  const before = snap.whole, top = band.scrollTop;
  const positions = regions.map(el => el.scrollTop);
  down.click();
  await frame();
  await frame();
  snap = narrationLines(band, copy);
  const move = `${px(top)}→${px(band.scrollTop)}px; ${snap.size}`;
  if (snap.partial.length)
    errors.push(`part line after tap ${tap} (${snap.partial.join('/')}): ${move}`);
  reachedLast ||= snap.whole.includes(last);
  const moved = regions.some((el, i) => Math.abs(el.scrollTop - positions[i]) > .5);
  if (!moved || (Math.abs(band.scrollTop - top) > .5 &&
                 !snap.whole.some(index => !before.includes(index)))) {
    errors.push(`empty tap ${tap}: ${move}`);
  }
  if (!moved) break;
}
if (ready()) errors.push(`down key still enabled at paging limit; ${snap.size}`);
if (!reachedLast) errors.push(`last line not reached; ${snap.size}`);
if (copy.textContent.trim().split(/\s+/).slice(-expected.length).join(' ') !== expected.join(' '))
  errors.push(`last words differ from the shipped stage text; ${snap.size}`);
return errors;
"""


def _a1_line_controls(browser):
    # A data document in the same tab keeps the console's navigation fence in place.
    script = DOM + A1_LINES + r"""
      function sample(height, lineHeight) {
        const band = document.createElement('div'), copy = document.createElement('div');
        Object.assign(band.style, {height: height + 'px', overflowY: 'auto',
          font: `18px/${lineHeight}px monospace`, whiteSpace: 'pre'});
        copy.textContent = 'First line\nSecond line\nThird line';
        band.append(copy);
        document.body.append(band);
        return {band, copy};
      }
      const fit = sample(68, 22.5), short = sample(40, 26.1);
      const measure = ({band, copy}) => narrationLines(band, copy);
      const good = measure(fit), atRest = measure(short);
      short.band.scrollTop = 13;
      const scrolled = measure(short);
      short.band.scrollTop = 0;
      const first = lineRects(short.copy)[0].box;
      short.copy.style.clipPath = `inset(0 0 ${rect(short.copy)[3] - first[3]}px 0)`;
      parent.postMessage({good, atRest, scrolled, masked: measure(short),
                          rest: [restOffender(good), restOffender(atRest)]}, '*');
    """
    html = f"<!doctype html><meta charset=utf-8><body><script>{script}</script>"
    controls = _probe(browser, f"""
      const fixture = document.createElement('iframe');
      fixture.sandbox = 'allow-scripts';
      fixture.src = 'data:text/html,' + encodeURIComponent({json.dumps(html)});
      Object.assign(fixture.style, {{position: 'fixed', inset: '0', width: '800px',
        height: '480px', border: '0', zIndex: '9999'}});
      return await new Promise(resolve => {{
        const timeout = setTimeout(() => finish({{error: 'data page did not reply'}}), 5000);
        function finish(result) {{
          clearTimeout(timeout);
          window.removeEventListener('message', receive);
          fixture.remove();
          resolve(result);
        }}
        function receive(event) {{
          if (event.source === fixture.contentWindow) finish(event.data);
        }}
        window.addEventListener('message', receive);
        document.body.append(fixture);
      }});
    """)
    assert "error" not in controls, controls
    assert (controls["good"]["count"], controls["rest"][0]) == (3, None), (
        f"68px control should fit three lines: {controls['good']}"
    )
    rest_error = controls["rest"][1] or ""
    assert controls["atRest"]["count"] == 3 and rest_error.startswith("rest:"), (
        f"40px control should report rest: {controls['atRest']}"
    )
    assert "top" in controls["scrolled"]["partial"], (
        f"13px scroll control should report a part line at top: {controls['scrolled']}"
    )
    assert ("bottom" in controls["atRest"]["partial"] and
            not controls["masked"]["partial"] and controls["masked"]["whole"] == [0]), (
        f"inset control should hide just the part line: {controls['masked']}"
    )


def _a1_walk_errors(lesson, mode, theme, walked):
    errors = [f"{lesson.id}:walk:{mode}:{theme}: {e}" for e in _check_walk(lesson, walked)]
    for stage, offenders in zip(_panel_order(lesson), walked["visits"]):
        errors.extend(f"{lesson.id}:{stage}:{mode}:{theme}: {e}" for e in offenders or ())
    return errors


@pytest.mark.parametrize("theme", THEMES)
def test_a1_instrument_narration_reads_whole_lines(course, browser, theme):
    _a1_line_controls(browser)
    lessons, pages, _ = course
    errors = []
    for lid, lesson in lessons.items():
        words = {stage: copy.split() for stage, copy in lesson.stages.items()}
        cue_map = {}
        for stage, entry in (getattr(lesson, "cues", None) or {}).items():
            if isinstance(entry, dict):
                for cmode, text in entry.items():
                    cue_map[f"{stage}:{cmode}"] = text.split()
            elif isinstance(entry, str):
                cue_map[f"{stage}:picture"] = entry.split()
        modes = ("normal", "unavailable", "tool") if lesson.needs_hardware else ("normal",)
        for mode in modes:
            mode_cues = (
                {k: ["Not", "tuned"] for k in cue_map}
                if lid != 13 and mode in ("unavailable", "tool")
                else cue_map
            )
            visit = (A1_LINES + f"const expected = {json.dumps(words)}[activeStage()];\n" +
                     f"const expectedCues = {json.dumps(mode_cues)};\n" + A1_NARRATION)
            _open(browser, pages[lid]["walk"], theme, mode)
            errors.extend(_a1_walk_errors(lesson, mode, theme,
                                          _walk(browser, _panel_order(lesson), visit)))
    assert not errors, "\n" + "\n".join(errors)


A1_REFUSAL_TEXT = """
async function wrapToLines(el, original, count) {
  const words = 'check the receiver and try again'.split(' ');
  el.textContent = original;
  for (let i = 0; i < 256 && lineRects(el).length < count; i++)
    el.textContent += ' ' + words[i % words.length];
  await frame();
  await frame();
  return lineRects(el);
}
"""


A1_DECODER_REFUSAL = """
const p = panel();
if (!p.matches('.stage-panel--instrument')) return null;
const instrument = $('.instrument', p);
const receiver = $('[data-lora-panel], [data-survey-panel]', p);
const title = receiver && $('.decoder__title', receiver);
const badge = receiver && $('.decoder__status', receiver);
const empty = receiver && $('.decoder__empty', receiver);
const band = $('.instrument .stage-panel__body', p), copy = band && $('.scroll-copy', band);
for (let i = 0; i < 8 && !badge?.matches('.decoder__status--empty'); i++) await frame();
if (!visible(badge) || !badge.matches('.decoder__status--empty') || !visible(empty))
  return [`fixture: missing refusal, badge=${badge?.textContent.trim()}, ` +
          `panel=${receiver?.clientHeight ?? 0}px`];
if (!visible(band) || !visible(copy)) return ['rest: missing narration band or copy'];

const dial = $('.tune', p), narrationFrame = band.closest('.scroll-frame');
const send = instrument.matches('.instrument--lora-send');
const split = !send && !instrument.matches('.instrument--mesh-demo');
const obstacles = {dial, narration: narrationFrame};
if (send) Object.assign(obstacles, {
  destination: $('.lora-send__destination', p), Send: $('[data-lora-send]', p),
  safety: $('[data-safety-notice]', p), readout: $('.lora-send__readout', p),
});
const errors = [], original = empty.textContent.trim();
for (const count of split ? [3, 6] : [send ? 2 : 3]) {
  const lines = await wrapToLines(empty, original, count);
  const inner = clientBox(empty), outer = clientBox(receiver), panelBox = rect(receiver);
  const style = getComputedStyle(empty), lineHeight = parseFloat(style.lineHeight);
  const cap = 3 * lineHeight + parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  const size = `${count} lines, refusal ${empty.clientHeight}/${empty.scrollHeight}px ` +
    `(client/scroll), ${px(lineHeight)}px line, panel ${h(outer)}px`;
  const require = (ok, check) => { if (!ok) errors.push(`${check}; ${size}`); };
  const fits = line => inside(line.box, inner) && inside(line.box, outer) &&
    unclipped(line.el, line.box);

  require(lines.length === count, `fixture: expected ${count} refusal lines, got ${lines.length}`);
  if (count === 6) {
    require(empty.clientHeight <= cap + .5 && isScroll(empty) &&
            empty.scrollHeight > empty.clientHeight + .5, `long refusal cap ${px(cap)}px`);
    require(lines.length > 0 && fits(lines[0]), 'first refusal line clipped');
  } else {
    require(lines.length > 0 && lines.every(fits) && empty.scrollHeight <= empty.clientHeight + .5,
            'short refusal clipped or scrolls');
    for (const [name, el] of Object.entries({title, badge}))
      require(visible(el) && inside(rect(el), outer) && textFits(el), `${name} clipped`);
    const dialPart = part(dial);
    if (!send || dial) require(dialPart?.fits && dialPart.hit, 'dial clipped or covered');
  }
  for (const [name, el] of Object.entries(obstacles)) {
    if (send && name === 'dial' && !el) continue;
    require(visible(el), `missing ${name}`);
    if (visible(el)) require(!overlaps(panelBox, rect(el)),
                             `panel [${pixels(panelBox)}] overlaps ${name} [${pixels(rect(el))}]`);
  }
  const rest = restOffender(narrationLines(band, copy));
  if (rest) require(false, rest);
}
empty.textContent = original;
return errors;
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_refusals_fit_whole(course, browser, theme):
    lessons, pages, _ = course
    errors = []
    for lid, mode in ((11, "unavailable"), (28, "unavailable"), (39, "tool"), (44, "unavailable")):
        _open(browser, pages[lid]["walk"], theme, mode)
        visit = A1_LINES + A1_REFUSAL_TEXT + A1_DECODER_REFUSAL
        errors.extend(_a1_walk_errors(lessons[lid], mode, theme,
                                      _walk(browser, _panel_order(lessons[lid]), visit)))
    assert not errors, "\n" + "\n".join(errors)


A1_NO_RADIO = """
const p = panel();
if (!p.matches('.stage-panel--instrument')) return null;
const wraps = $$('.waterfall-wrap', p).filter(visible);
if (!wraps.length) return ['fixture: missing waterfall (0px)'];

// RDS starts in decode mode. Use its shipped control to see the FM sweep refusal.
const rdsSweep = $('[data-rds-mode-toggle][data-mode="rds"]', p);
if (rdsSweep) rdsSweep.click();
const errors = [];
for (const wrap of wraps) {
  const badge = $('.badge', wrap), reason = $('[data-wf-reason]', wrap);
  const noRadio = () => visible(badge) && badge.textContent.trim() === 'NO RADIO';
  for (let i = 0; i < 8 && (!noRadio() || !visible(reason)); i++) await frame();
  if (!noRadio() || !visible(reason) || !$('span', reason)) {
    errors.push(`fixture: missing NO RADIO or visible reason; ` +
                `badge=${badge?.textContent.trim()}, waterfall=${wrap.clientHeight}px`);
    continue;
  }
  const span = $('span', reason), original = span.textContent.trim();
  const badgeBox = rect(badge), reasonBox = clientBox(reason);
  if (overlaps(reasonBox, badgeBox)) {
    errors.push(`reason box overlaps badge: top ${px(reasonBox[1])}px, ` +
                `badge bottom ${px(badgeBox[3])}px, ` +
                `overlap ${px(Math.min(reasonBox[3], badgeBox[3]) -
                              Math.max(reasonBox[1], badgeBox[1]))}px`);
  }
  const lines = await wrapToLines(span, original, 2);
  const inner = clientBox(reason), outer = clientBox(wrap);
  const labels = $$('.waterfall__axis span', wrap).filter(visible).map(rect);
  const size = `reason ${reason.clientHeight}/${reason.scrollHeight}px (client/scroll), ` +
               `waterfall ${h(outer)}px`;
  if (lines.length !== 2) errors.push(`fixture: got ${lines.length} reason lines; ${size}`);
  if (lines.some(({box}) => !inside(box, inner) || !inside(box, outer)) ||
      reason.scrollHeight > reason.clientHeight + .5)
    errors.push(`two-line reason clipped or scrolls; ${size}; ` +
                `line boxes ${lines.map(({box}) => '[' + pixels(box) + ']').join(' ')}`);
  if (lines.some(({box}) => [rect(badge), ...labels].some(label => overlaps(box, label))))
    errors.push(`reason text overlaps badge or axis label; ${size}`);
  span.textContent = original;
}
return errors;
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_no_radio_reason_clears_its_badge(course, browser, theme):
    lessons, pages, _ = course
    waterfall_packs = {1, 2, 3, 4, 6, 7, 8, 9, 12, 50, 51, 57, 58, 61}
    errors = []
    for lid, lesson in lessons.items():
        if lid not in waterfall_packs:
            continue
        _open(browser, pages[lid]["walk"], theme, "unavailable")
        visit = A1_LINES + A1_REFUSAL_TEXT + A1_NO_RADIO
        errors.extend(_a1_walk_errors(lesson, "unavailable", theme,
                                      _walk(browser, _panel_order(lesson), visit)))
    assert not errors, "\n" + "\n".join(errors)


@pytest.fixture(scope="module")
def a1_route_responses(tmp_path_factory):
    """Let the routes build their payloads with only the hardware boundaries replaced."""
    import errno
    from os import strerror
    from unittest.mock import PropertyMock

    from sigint101.hardware import RtlSdrDevice

    data = tmp_path_factory.mktemp("platform-responses")
    app = create_app(
        pack_dir=PACK_DIR, data_dir=data,
        probe=lambda: RadioProbe(False, "lsusb", "layout test"),
        list_devices=lambda: (), battery_gauge=NoGauge(),
        power_notice_path=data / "power-notice",
    )
    with TestClient(app) as client:
        sweeper = app.state.sweeper
        with patch.object(sweeper, "_spawn", side_effect=AssertionError("unexpected spawn")):
            unplugged = client.get("/api/spectrum")
            rack = client.get("/operate/waterfall")
        with (
            patch.object(sweeper, "_radio_present", return_value=True),
            patch.object(sweeper, "serial", None),
            patch.object(sweeper, "_list_devices", return_value=(RtlSdrDevice(0, ""),)),
            patch.object(sweeper, "_spawn", side_effect=FileNotFoundError(
                errno.ENOENT, strerror(errno.ENOENT), "rtl_power")),
        ):
            missing = client.get("/api/spectrum")
        # A process past its first-pass deadline produces the real stall state without a row.
        with (
            patch.object(type(sweeper), "running", new_callable=PropertyMock, return_value=True),
            patch.object(sweeper, "_started_at", 0),
            patch.object(sweeper, "_first_row_deadline", 0),
        ):
            stalled = client.get("/api/spectrum")
        listener = app.state.lora
        # Populate the readback as if there had been a previous send. Never call the send route.
        with (
            patch.object(listener, "_connect", side_effect=ConnectionRefusedError(
                errno.ECONNREFUSED, strerror(errno.ECONNREFUSED))),
            patch.object(listener, "_sends", [(None, {"status": "handed"})]),
        ):
            disconnected = client.get("/api/lora")
    return unplugged, missing, stalled, disconnected, rack


def _a1_use_route_response(browser, response):
    _ev(browser, f"""
      (() => {{
        const fallback = window.fetch, path = {json.dumps(response.request.url.path)};
        const data = {json.dumps(response.json())};
        let handed = 0;
        let waiters = [];
        window.a1ReplyCount = () => handed;
        window.awaitA1Reply = (since = 0) => {{
          if (handed > since) return Promise.resolve();
          return new Promise(resolve => waiters.push({{since, resolve}}));
        }};
        window.fetch = (input, opts) => {{
          const requested = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (requested !== path || method !== 'GET') return fallback(input, opts);
          layoutRequests.push([method, requested]);
          const resp = new Response(JSON.stringify(data), {{
            status: {response.status_code}, headers: {{'Content-Type': 'application/json'}},
          }});
          const origJson = resp.json.bind(resp);
          resp.json = () => origJson().then(value => {{
            handed += 1;
            const pending = waiters;
            waiters = [];
            for (const w of pending) {{
              if (handed > w.since) w.resolve();
              else waiters.push(w);
            }}
            return value;
          }});
          return Promise.resolve(resp);
        }};
        window.layoutRefusal = () => DecoderPanel.refusalText(DecoderPanel.downState(data));
      }})();
    """)


A1_MESSAGE_LINES = """
function intersection(a, b) {
  return [Math.max(a[0], b[0]), Math.max(a[1], b[1]),
          Math.min(a[2], b[2]), Math.min(a[3], b[3])];
}
function messageLines(box, copy = box) {
  const aperture = clientBox(box), rows = [];
  for (const {box: glyphs, el} of lineRects(copy)) {
    let clip = intersection(aperture, view);
    for (let a = el; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.display === 'inline' || cs.display === 'contents') continue;
      clip = intersection(clip, copyClipBox(a));
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const [l, t, r, b] = clientBox(a);
        clip = intersection(clip, [
          cs.overflowX === 'visible' ? -Infinity : l,
          cs.overflowY === 'visible' ? -Infinity : t,
          cs.overflowX === 'visible' ? Infinity : r,
          cs.overflowY === 'visible' ? Infinity : b,
        ]);
      }
    }
    let row = rows.find(row => Math.abs(row.y - glyphs[1]) < .5);
    if (!row) {
      row = {y: glyphs[1], whole: true, seen: false, cut: []};
      rows.push(row);
    }
    const whole = inside(glyphs, clip);
    const painted = intersection(glyphs, clip);
    row.whole &&= whole;
    row.seen ||= w(painted) > .5 && h(painted) > .5;
    if (!whole) row.cut.push(`glyphs [${pixels(glyphs)}], clip [${pixels(clip)}]px`);
  }
  rows.sort((a, b) => a.y - b.y);
  return {whole: rows.flatMap((row, i) => row.whole ? [i] : []),
          partial: rows.flatMap((row, i) => row.seen ? row.cut.map(c => `line ${i + 1} ${c}`) : []),
          count: rows.length, size: `box [${pixels(aperture)}]px, ` +
            `${box.clientHeight}/${box.scrollHeight}px (client/scroll)`};
}

function fixedNavigation() {
  const p = panel(), footer = $('.stage-foot', p);
  const back = part($('.btn-back'));
  const next = part($('[data-nav="next"], [data-complete]', p));
  const errors = [];
  for (const [name, item] of Object.entries({Back: back, Next: next}))
    if (!item?.fits || !item.hit || item.disabled)
      errors.push(`${name} not usable at [${item ? pixels(item.box) : 'missing'}]px`);
  const foot = visible(footer) && rect(footer);
  if (!foot || !unclipped(footer, foot) || foot[3] < view[3] - 8 ||
      Math.abs(h(foot) - 76) > 1 || (next && !inside(next.box, foot)))
    errors.push(`footer out of its fixed row at [${foot ? pixels(foot) : 'missing'}]px`);
  return errors;
}

async function checkMessagePages(box, check) {
  const p = panel(), errors = new Set();
  const fixed = () => fixedNavigation().forEach(error => errors.add(error));
  let snap;
  const measure = landing => {
    snap = messageLines(box);
    for (const line of snap.partial)
      errors.add(`${landing}: cut ${line}; ${snap.size}`);
    if (check) for (const error of check(snap, landing)) errors.add(error);
    fixed();
  };
  measure('rest');
  const regions = scrollables(p);
  const limit = 2 + regions.reduce((n, el) =>
    n + Math.ceil((el.scrollHeight - el.clientHeight) / 10), 0);
  const lastWhole = () => snap.whole.includes(snap.count - 1);
  const firstWhole = () => snap.whole.includes(0);
  const startedWhole = firstWhole();
  async function page(direction, reached) {
    const key = $(`[data-page-key="${direction}"]`, p);
    for (let i = 1; !reached() && i <= limit; i++) {
      if (key?.disabled || !hasKey(part(key), 0)) break;
      const before = regions.map(el => el.scrollTop);
      key.click();
      await frame();
      await frame();
      measure(`${direction} tap ${i}`);
      if (regions.every((el, j) => Math.abs(el.scrollTop - before[j]) < .5)) break;
    }
  }
  if (!startedWhole) errors.add(`first line not whole at rest; ${snap.size}`);
  await page('down', lastWhole);
  if (!lastWhole()) errors.add(`last line unreachable; ${snap.size}`);
  else if (!firstWhole()) {
    await page('up', firstWhole);
    if (!firstWhole()) errors.add(`first line unreachable on return; ${snap.size}`);
  }
  return [...errors];
}
"""


A1_WATERFALL_REFUSAL = """
const p = panel(), errors = [];
if (!p.matches('.stage-panel--instrument')) return null;
const rdsSweep = $('[data-rds-mode-toggle][data-mode="rds"]', p);
const before = a1ReplyCount();
if (rdsSweep && useRdsSweep) rdsSweep.click();
const wraps = $$('.waterfall-wrap', p).filter(visible);
if (!wraps.length && (!rdsSweep || useRdsSweep))
  return ['missing waterfall (0px)'];
if (wraps.length) {
  await awaitA1Reply(rdsSweep && useRdsSweep ? before : 0);
  await frame();
  await frame();
}
for (const wrap of wraps) {
  const reason = $('[data-wf-reason]', wrap), badge = $('.badge', wrap);
  const ready = visible(reason) && reason.textContent.trim() === layoutRefusal() &&
    visible(badge) && badge.textContent.trim() === expectedBadge;
  if (!ready) {
    errors.push(`production refusal missing: ${badge?.textContent.trim()}, ${h(rect(wrap))}px row`);
    continue;
  }
  const check = () => overlaps(rect(reason), rect(badge)) ? [
    `badge [${pixels(rect(badge))}]px overlaps reason [${pixels(rect(reason))}]px`,
  ] : [];
  errors.push(...await checkMessagePages(reason, check));
}
return errors;
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_real_waterfall_refusals_fit(course, browser, theme, a1_route_responses):
    lessons, pages, _ = course
    unplugged, missing, _, _, _ = a1_route_responses
    errors = []
    for mode, response, badge in (("unplugged", unplugged, "NO RADIO"),
                                  ("missing-tool", missing, "TOOL MISSING")):
        for lid, lesson in lessons.items():
            html = pages[lid]["walk"]
            rds = lid == 12
            if "data-wf-restart" not in html and not rds:
                continue
            _open(browser, html, theme, "normal")
            _a1_use_route_response(browser, response)
            visit = (A1_LINES + SCROLL + A1_MESSAGE_LINES +
                     f"const useRdsSweep = {json.dumps(rds)};\n"
                     f"const expectedBadge = {json.dumps(badge)};\n" + A1_WATERFALL_REFUSAL)
            errors.extend(_a1_walk_errors(lesson, mode, theme,
                                          _walk(browser, _panel_order(lesson), visit)))
    assert not errors, "\n" + "\n".join(errors)


@pytest.mark.parametrize("theme", THEMES)
def test_a1_real_lora_refusal_pages_whole_on_l28_try(course, browser, theme, a1_route_responses):
    _, pages, _ = course
    _, _, _, response, _ = a1_route_responses
    _open(browser, pages[28]["walk"], theme, "normal")
    _a1_use_route_response(browser, response)
    _seek(browser, "try")
    errors = _probe(browser, A1_LINES + SCROLL + A1_MESSAGE_LINES + """
      const p = panel(), message = $('[data-lora-panel] .decoder__empty', p);
      const outcome = $('[data-lora-outcome]', p);
      const ready = () => visible(message) && message.textContent.trim() === layoutRefusal() &&
        outcome?.dataset.state === 'handed';
      const deadline = performance.now() + 3000;
      while (!ready() && performance.now() < deadline) await frame();
      if (!ready())
        return [`production refusal or previous send missing (${message?.clientHeight}px)`];
      const band = $('.instrument .stage-panel__body', p), copy = $('.scroll-copy', band);
      const check = (snap, landing) => {
        const errors = [];
        if (!snap.whole.includes(snap.count - 1) && snap.whole.length !== 2)
          errors.push(`${landing}: ${snap.whole.length} whole lines while paging; ${snap.size}`);
        const send = part($('[data-lora-send]', p));
        if (!send?.fits || !send.hit || send.disabled)
          errors.push(`Send not usable at [${send ? pixels(send.box) : 'missing'}]px`);
        const readout = part($('.lora-send__readout', p));
        if (!readout?.fits || !textFits(outcome))
          errors.push(`previous-send readout clipped at [${readout ?
            pixels(readout.box) : 'missing'}]px`);
        const narration = messageLines(band, copy);
        if (narration.whole.length < 3 || narration.partial.length)
          errors.push(`narration: ${narration.whole.length} whole lines, ` +
                      `${narration.partial.join(', ')}; ${narration.size}`);
        return errors;
      };
      return await checkMessagePages(message, check);
    """)
    assert not errors, "\n" + "\n".join(f"28:try:connection-refused:{theme}: {e}" for e in errors)


A1_STALLED_WATERFALL = """
const p = panel(), errors = [];
if (!p.matches('.stage-panel--instrument')) return null;
for (const wrap of $$('.waterfall-wrap', p).filter(visible)) {
  if (wrap.matches('[data-rds-waterfall]')) continue;
  const key = $('[data-wf-restart]', wrap);
  const badge = $('.badge', wrap);
  const ready = () => visible(key) && badge?.textContent.trim().toUpperCase() === 'STALLED';
  const deadline = performance.now() + 2000;
  while (!ready() && performance.now() < deadline) await frame();
  const target = part(key);
  if (!ready() || !target?.hit || !target.fits || target.disabled || target.width < 75.5 ||
      Math.abs(target.height - 76) > .5) {
    errors.push(`Restart sweep target [${target ? pixels(target.box) : 'missing'}]px ` +
                `on ${h(rect(wrap))}px row; badge ${badge?.textContent.trim()}`);
  }
  const labels = $$('.waterfall__axis span', wrap).filter(visible);
  if (labels.length !== 3 || labels.some(label => !label.textContent.trim()))
    errors.push(`missing frequency labels on ${h(rect(wrap))}px row`);
  for (const label of labels) {
    const box = rect(label);
    if (target && overlaps(box, target.box))
      errors.push(`axis ${label.textContent.trim()} [${pixels(box)}]px intersects ` +
                  `Restart sweep [${pixels(target.box)}]px`);
  }
}
return errors;
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_stalled_sweep_keeps_axis_labels_clear(course, browser, theme, a1_route_responses):
    lessons, pages, _ = course
    _, _, stalled, _, _ = a1_route_responses
    errors = []
    for lid, lesson in lessons.items():
        html = pages[lid]["walk"]
        if "data-wf-reason" not in html:
            continue
        _open(browser, html, theme, "normal")
        _a1_use_route_response(browser, stalled)
        walked = _walk(browser, _panel_order(lesson), A1_LINES + A1_STALLED_WATERFALL)
        errors.extend(_a1_walk_errors(lesson, "stalled", theme, walked))
    assert not errors, "\n" + "\n".join(errors)


@pytest.mark.parametrize("theme", THEMES)
def test_a1_rack_no_radio_reason_unchanged(browser, theme, a1_route_responses):
    unplugged, _, _, _, rack = a1_route_responses
    _open(browser, rack.text, theme, "normal")
    _a1_use_route_response(browser, unplugged)
    snap = _probe(browser, """
      const reason = $('.waterfall__reason'), badge = $('.waterfall-wrap .badge');
      const ready = () => visible(reason) && reason.textContent.trim() === layoutRefusal() &&
        visible(badge) && badge.textContent.trim() === 'NO RADIO';
      const deadline = performance.now() + 2000;
      while (!ready() && performance.now() < deadline) await frame();
      if (!ready()) return {badge: badge?.textContent.trim(), width: reason?.clientWidth ?? 0};
      return {reason: rect(reason), lineHeight: parseFloat(getComputedStyle(reason).lineHeight),
              wrap: rect($('.waterfall-wrap')), waterfall: rect($('.waterfall')),
              tune: rect($('.rack__tune'))};
    """)
    errors = []
    if "reason" not in snap:
        errors.append(f"production refusal missing: {snap.get('badge')}, {snap['width']}px box")
    else:
        for name, expected in (("reason", [197, 122, 769, 326.25]),
                               ("wrap", [184, 85, 782, 355.25]),
                               ("waterfall", [187, 88, 779, 352.25]),
                               ("tune", [184, 363.25, 782, 435.25])):
            if any(abs(a - b) > 1 for a, b in zip(snap[name], expected, strict=True)):
                errors.append(f"{name} {snap[name]}px, expected {expected}px")
        if abs(snap["lineHeight"] - 23.4) > 0.1:
            errors.append(f"reason line height {snap['lineHeight']}px, expected 23.4px")
    assert not errors, "\n" + "\n".join(
        f"rack:waterfall:unplugged:{theme}: {e}" for e in errors
    )


@pytest.fixture(scope="module")
def a1_lora_quiet_response(tmp_path_factory):
    """Build the production /api/lora response for a reachable daemon with no packets yet."""
    class ConnectedInterface:
        def __init__(self):
            self.isConnected = threading.Event()
            self.isConnected.set()

        def close(self):
            self.isConnected.clear()

    data = tmp_path_factory.mktemp("platform-lora-quiet")
    app = create_app(
        pack_dir=PACK_DIR, data_dir=data,
        probe=lambda: RadioProbe(False, "lsusb", "layout test"),
        list_devices=lambda: (), battery_gauge=NoGauge(),
        power_notice_path=data / "power-notice",
    )
    with TestClient(app) as client:
        listener = app.state.lora
        with (
            patch.object(listener, "_connect", side_effect=lambda *_: ConnectedInterface()),
            patch.object(listener, "_sends", [(None, {"status": "handed"})]),
        ):
            quiet = client.get("/api/lora")
    assert quiet.status_code == 200, (quiet.status_code, quiet.text)
    body = quiet.json()
    assert body.get("available") is True and body.get("packets") == [], body
    return quiet


A1_LORA_RECOVERY_REFUSAL = r"""
const p = panel(), message = $('[data-lora-panel] .decoder__empty', p);
const badge = $('[data-lora-panel] [data-lora-badge]', p);
const outcome = $('[data-lora-outcome]', p);
const ready = () => visible(message) && message.textContent.trim() === layoutRefusal() &&
  badge?.matches('.decoder__status--empty') && outcome?.dataset.state === 'handed';
const deadline = performance.now() + 3000;
while (!ready() && performance.now() < deadline) await frame();
if (!ready()) {
  return {ok: false, kind: 'refusal-missing', px: 0,
    detail: `badge=${badge?.textContent.trim()}, text=${message?.textContent.trim()}`};
}
await frame();
await frame();
if (pageDown) {
  const down = $('[data-page-key="down"]', p);
  if (!visible(down) || down.disabled) {
    return {ok: false, kind: 'page-down-unavailable', px: 0,
      detail: `hidden=${down?.hidden}, disabled=${down?.disabled}`};
  }
  const before = message.scrollTop;
  down.click();
  await frame();
  await frame();
  if (message.scrollTop <= before + 0.5) {
    return {ok: false, kind: 'page-down-noop', px: 0,
      detail: `scrollTop stayed ${px(before)}->${px(message.scrollTop)}px`};
  }
}
return {ok: true, refusalText: message.textContent.trim(), scrollTop: px(message.scrollTop)};
"""


A1_LORA_RECOVERY_CHECK = r"""
const expectedListening = DecoderPanel.quietText(quietBody, 'no packets yet');
const p = panel(), message = $('[data-lora-panel] .decoder__empty', p);
const badge = $('[data-lora-panel] [data-lora-badge]', p);
const recovered = () => visible(message) && badge?.matches('.decoder__status--live') &&
  badge.textContent.trim() === 'LIVE' && message.textContent.trim() === expectedListening;
const deadline = performance.now() + 8000;
while (!recovered() && performance.now() < deadline) await frame();
if (!recovered()) {
  return {
    listeningText: message?.textContent.trim() ?? '',
    offenders: [{kind: 'recovery-missing', px: 0,
      detail: `badge=${badge?.textContent.trim()}, text=${message?.textContent.trim()}`}],
  };
}
await frame();
await frame();

const offenders = [];
const lines = messageLines(message);
if (lines.count === 0) {
  offenders.push({kind: 'listening-line-missing', px: 0, detail: lines.size});
} else if (lines.whole.length !== lines.count || lines.partial.length) {
  const aperture = clientBox(message);
  let maxCut = 0;
  const cuts = [];
  for (const {box: glyphs, el} of lineRects(message)) {
    let clip = intersection(aperture, view);
    for (let a = el; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.display === 'inline' || cs.display === 'contents') continue;
      clip = intersection(clip, copyClipBox(a));
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const [l, t, r, b] = clientBox(a);
        clip = intersection(clip, [
          cs.overflowX === 'visible' ? -Infinity : l,
          cs.overflowY === 'visible' ? -Infinity : t,
          cs.overflowX === 'visible' ? Infinity : r,
          cs.overflowY === 'visible' ? Infinity : b,
        ]);
      }
    }
    const cut = Math.max(0, clip[0] - glyphs[0], clip[1] - glyphs[1],
                         glyphs[2] - clip[2], glyphs[3] - clip[3]);
    if (cut > 0.5) {
      maxCut = Math.max(maxCut, cut);
      cuts.push(`glyphs [${pixels(glyphs)}] vs clip [${pixels(clip)}]px`);
    }
  }
  offenders.push({
    kind: 'listening-line-cut',
    px: px(maxCut),
    detail: `${lines.whole.length}/${lines.count} whole; ` +
            `${cuts.join('; ') || lines.partial.join('; ')}; ${lines.size}`,
  });
}

if (message.scrollHeight > message.clientHeight + 0.5) {
  offenders.push({
    kind: 'listening-message-overflows',
    px: px(message.scrollHeight - message.clientHeight),
    detail: `${message.clientHeight}/${message.scrollHeight}px`,
  });
}
const up = $('[data-page-key="up"]', p), down = $('[data-page-key="down"]', p);
const otherRegions = scrollables(p).filter(el => el !== message);
let expectShown = false, expectUpDisabled = true, expectDownDisabled = true;
for (const r of otherRegions) {
  const room = r.scrollHeight - r.clientHeight;
  if (r.clientHeight > 0 && room > 2) {
    expectShown = true;
    if (r.scrollTop > 0.5) expectUpDisabled = false;
    if (room - r.scrollTop > 0.5) expectDownDisabled = false;
  }
}
for (const [name, key, expectDisabled] of [
  ['up', up, expectUpDisabled],
  ['down', down, expectDownDisabled],
]) {
  if (!key) {
    offenders.push({kind: `page-key-${name}-missing`, px: 0, detail: 'missing button'});
    continue;
  }
  const shown = visible(key) && !key.hidden;
  if (shown !== expectShown || key.hidden !== !expectShown || key.disabled !== expectDisabled) {
    offenders.push({
      kind: `page-key-${name}-state`,
      px: shown ? px(h(rect(key))) : 0,
      detail: `hidden=${key.hidden} visible=${visible(key)} disabled=${key.disabled}, ` +
              `expected shown=${expectShown} disabled=${expectDisabled}`,
    });
  }
}

for (const el of $$('*')) {
  const inlineClip = el.style.clipPath;
  if (!inlineClip || inlineClip === 'none') continue;
  const region = el.matches('.scroll-copy') ? el.parentElement : el;
  const currentRegion = !!region && visible(region) && isScroll(region) &&
    region.scrollHeight > region.clientHeight + 0.5;
  if (!currentRegion) {
    const r = rect(el), c = copyClipBox(el);
    const boxCut = Math.max(0, c[0] - r[0], c[1] - r[1], r[2] - c[2], r[3] - c[3]);
    const parsed = Math.max(0, ...[...inlineClip.matchAll(/(-?\d+(?:\.\d+)?)px/g)]
      .map(m => Math.abs(parseFloat(m[1]))));
    const maskPx = px(Number.isFinite(boxCut) && boxCut > 0 ? boxCut : parsed);
    const cs = getComputedStyle(el);
    offenders.push({
      kind: 'stale-inline-clip-path',
      px: maskPx,
      detail: `${boxName(el)} clipPath=${JSON.stringify(inlineClip)} ` +
              `overflowY=${cs.overflowY} ${el.clientHeight}/${el.scrollHeight}px`,
    });
  }
}
return {listeningText: message.textContent.trim(), offenders};
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_lora_recovery_leaves_no_stale_mask_on_l28_try(
    course, browser, theme, a1_route_responses, a1_lora_quiet_response,
):
    _, pages, _ = course
    _, _, _, refusal, _ = a1_route_responses
    quiet_body = a1_lora_quiet_response.json()
    offenders = []
    for case, page_down in (("rest", False), ("after-page-down", True)):
        _open(browser, pages[28]["walk"], theme, "normal")
        _a1_use_route_response(browser, refusal)
        _seek(browser, "try")
        before = _probe(
            browser,
            A1_LINES + SCROLL + A1_MESSAGE_LINES +
            f"const pageDown = {json.dumps(page_down)};\n" +
            A1_LORA_RECOVERY_REFUSAL,
        )
        if not before["ok"]:
            offenders.append((case, theme, before["kind"], before["px"], before["detail"]))
            continue
        _a1_use_route_response(browser, a1_lora_quiet_response)
        after = _probe(
            browser,
            A1_LINES + SCROLL + A1_MESSAGE_LINES +
            f"const quietBody = {json.dumps(quiet_body)};\n" +
            A1_LORA_RECOVERY_CHECK,
        )
        for item in after["offenders"]:
            offenders.append((case, theme, item["kind"], item["px"], item["detail"]))
    assert not offenders, "\n" + "\n".join(
        f"{case}:{theme}:{kind}:{cut_px}px ({detail})"
        for case, theme, kind, cut_px, detail in offenders
    )


@pytest.fixture(scope="module")
def a1_adsb_refusal_responses(tmp_path_factory):
    """Build production /api/adsb refusals with only hardware and OS boundaries replaced."""
    import errno
    import io
    from os import strerror

    import sigint101.receiver_socket as receiver_socket
    from sigint101.hardware import DUMP1090, RtlSdrDevice

    class OccupiedSocket:
        def setsockopt(self, *args):
            pass

        def bind(self, address):
            raise OSError(errno.EADDRINUSE, strerror(errno.EADDRINUSE))

        def close(self):
            pass

    class DeadDump1090:
        def __init__(self, args, said):
            self.args = list(args)
            self.stdout = iter(())
            self.stderr = io.StringIO(said)

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

        def terminate(self):
            pass

        def kill(self):
            pass

    data = tmp_path_factory.mktemp("platform-adsb-refusals")
    app = create_app(
        pack_dir=PACK_DIR, data_dir=data,
        probe=lambda: RadioProbe(False, "lsusb", "layout test"),
        list_devices=lambda: (), battery_gauge=NoGauge(),
        power_notice_path=data / "power-notice",
    )
    with TestClient(app) as client:
        decoder = app.state.adsb
        decoder.watch.clock = lambda: 1000.0
        with (
            patch.object(decoder, "_which", return_value=f"/usr/bin/{DUMP1090}"),
            patch.object(decoder, "_radio_present", return_value=True),
            patch.object(decoder, "serial", None),
            patch.object(decoder, "_list_devices", return_value=(RtlSdrDevice(0, ""),)),
            patch.object(receiver_socket.socket, "socket", return_value=OccupiedSocket()),
        ):
            port_occupied = client.get("/api/adsb")
        with (
            patch.object(decoder, "_which", return_value=f"/usr/bin/{DUMP1090}"),
            patch.object(decoder, "_radio_present", return_value=True),
            patch.object(decoder, "serial", None),
            patch.object(decoder, "_list_devices", return_value=(RtlSdrDevice(0, ""),)),
            patch.object(
                decoder, "_spawn",
                side_effect=lambda *_: DeadDump1090(
                    [DUMP1090], "usb_claim_interface error -6\n",
                ),
            ),
        ):
            client.get("/api/adsb")
            assert decoder._run is not None
            assert decoder._run.complete.wait(3) and decoder._run.diagnosed.wait(3)
            stopped = client.get("/api/adsb")
    assert port_occupied.status_code == 503, (port_occupied.status_code, port_occupied.text)
    port_body = port_occupied.json()
    assert (
        port_body.get("available") is False
        and port_body.get("cause") == "unavailable"
        and port_body.get("next_step") == "Free the port, then retry ADS-B."
    ), port_body
    assert stopped.status_code == 503, (stopped.status_code, stopped.text)
    stopped_body = stopped.json()
    assert (
        stopped_body.get("available") is False
        and stopped_body.get("cause") == "stopped"
        and stopped_body.get("state") == "stopped"
        and (stopped_body.get("retry_in") or 0) > 0
    ), stopped_body
    return port_occupied, stopped


A1_ADSB_REFUSAL_PAGING = r"""
const p = panel();
const box = $('[data-adsb-panel] .decoder__empty', p);
const badge = $('[data-adsb-panel] [data-adsb-badge]', p);
const ready = () => visible(box) && box.textContent.trim() === layoutRefusal() &&
  visible(badge) && badge.textContent.trim() === expectedBadge &&
  badge.matches(expectedBadgeSelector);
const deadline = performance.now() + 4000;
while (!ready() && performance.now() < deadline) await frame();
if (!ready()) {
  return {
    text: box?.textContent.trim() ?? '',
    offenders: [{
      kind: 'refusal-missing',
      px: 0,
      detail: `badge=${badge?.textContent.trim()}, text=${box?.textContent.trim()}`,
    }],
  };
}
await frame();
await frame();

function effectiveClip(el) {
  let clip = intersection(clientBox(box), view);
  for (let a = el; a; a = a.parentElement) {
    const cs = getComputedStyle(a);
    if (cs.display === 'inline' || cs.display === 'contents') continue;
    clip = intersection(clip, copyClipBox(a));
    if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
      const [l, t, r, b] = clientBox(a);
      clip = intersection(clip, [
        cs.overflowX === 'visible' ? -Infinity : l,
        cs.overflowY === 'visible' ? -Infinity : t,
        cs.overflowX === 'visible' ? Infinity : r,
        cs.overflowY === 'visible' ? Infinity : b,
      ]);
    }
  }
  return clip;
}

function lineRows() {
  const rows = [];
  for (const {box: glyphs, el} of lineRects(box)) {
    const clip = effectiveClip(el);
    let row = rows.find(r => Math.abs(r.y - glyphs[1]) < 0.5);
    if (!row) {
      row = {y: glyphs[1], seen: false, maxCut: 0, cuts: []};
      rows.push(row);
    }
    const painted = intersection(glyphs, clip);
    row.seen ||= w(painted) > 0.5 && h(painted) > 0.5;
    const cut = Math.max(0, clip[0] - glyphs[0], clip[1] - glyphs[1],
                         glyphs[2] - clip[2], glyphs[3] - clip[3]);
    if (cut > 0.5) {
      row.maxCut = Math.max(row.maxCut, cut);
      row.cuts.push(`glyphs [${pixels(glyphs)}] vs clip [${pixels(clip)}]px`);
    }
  }
  rows.sort((a, b) => a.y - b.y);
  return rows;
}

const offenders = [];
let snap;
function measure(landing) {
  snap = messageLines(box);
  if (!snap.partial.length) return;
  const rows = lineRows();
  let added = false;
  rows.forEach((row, i) => {
    if (row.seen && row.maxCut > 0.5) {
      added = true;
      offenders.push({
        kind: `${landing}-line-${i + 1}-cut`,
        px: px(row.maxCut),
        detail: `${row.cuts.join('; ')}; ${snap.size}`,
      });
    }
  });
  if (!added) {
    offenders.push({
      kind: `${landing}-line-cut`,
      px: 0,
      detail: `${snap.partial.join('; ')}; ${snap.size}`,
    });
  }
}

measure('rest');
if (snap.count === 0) {
  offenders.push({kind: 'refusal-lines-missing', px: 0, detail: snap.size});
} else {
  if (!snap.whole.includes(0)) {
    offenders.push({kind: 'rest-first-line-not-whole', px: 0, detail: snap.size});
  }
  const regions = scrollables(p);
  const limit = 2 + regions.reduce((n, el) =>
    n + Math.ceil((el.scrollHeight - el.clientHeight) / 10), 0);
  const lastWhole = () => snap.whole.includes(snap.count - 1);
  const down = $('[data-page-key="down"]', p);
  for (let tap = 1; !lastWhole() && tap <= limit; tap++) {
    if (!down || down.disabled || !hasKey(part(down), 0)) break;
    const before = regions.map(el => el.scrollTop);
    down.click();
    await frame();
    await frame();
    measure(`down-tap-${tap}`);
    if (regions.every((el, j) => Math.abs(el.scrollTop - before[j]) < 0.5)) break;
  }
  if (!lastWhole()) {
    const lastRow = lineRows().at(-1);
    const remaining = Math.max(0, box.scrollHeight - box.clientHeight - box.scrollTop);
    const shortPx = lastRow && lastRow.maxCut > 0 ? lastRow.maxCut : remaining;
    offenders.push({
      kind: 'last-line-unreachable',
      px: px(shortPx),
      detail: `whole=${JSON.stringify(snap.whole)}/${snap.count}; ` +
              `scrollTop=${px(box.scrollTop)}; ${snap.size}`,
    });
  }
}
return {text: box.textContent.trim(), offenders};
"""


@pytest.mark.parametrize("theme", THEMES)
def test_a1_adsb_refusal_pages_whole_on_l52(
    course, browser, theme, a1_adsb_refusal_responses,
):
    _, pages, _ = course
    port_occupied, stopped = a1_adsb_refusal_responses
    cases = (
        ("port-occupied", port_occupied, "UNAVAILABLE", ".decoder__status--empty"),
        ("stopped", stopped, "STOPPED", ".decoder__status--stopped"),
    )
    offenders = []
    for case, response, badge, badge_selector in cases:
        _open(browser, pages[52]["walk"], theme, "normal")
        _a1_use_route_response(browser, response)
        for mode in ("operate", "observe"):
            _seek(browser, mode)
            result = _probe(
                browser,
                A1_LINES + SCROLL + A1_MESSAGE_LINES +
                f"const expectedBadge = {json.dumps(badge)};\n" +
                f"const expectedBadgeSelector = {json.dumps(badge_selector)};\n" +
                A1_ADSB_REFUSAL_PAGING,
            )
            for item in result["offenders"]:
                offenders.append(
                    (case, mode, theme, item["kind"], item["px"], item["detail"])
                )
    assert not offenders, "\n" + "\n".join(
        f"{case}:{mode}:{theme}:{kind}:{cut_px}px ({detail})"
        for case, mode, theme, kind, cut_px, detail in offenders
    )


DEMO_WATERFALL_CHECK = r"""
function checkDemoWaterfallPanel(expectedState) {
  const p = panel(), errors = [];
  if (!p || p.dataset.stage !== 'demo' || !p.matches('.stage-panel--instrument') ||
      !p.matches('.stage-panel--demo-waterfall')) {
    return ['active panel is not the demo waterfall panel'];
  }
  if (doc()[0] !== 800 || doc()[1] !== 480) errors.push(`document overflow ${doc()}`);
  if ($('.stage-panel__eyebrow', p)) errors.push('unexpected eyebrow on demo waterfall');
  if ($('.tune', p)) errors.push('unexpected tune box on demo waterfall');
  if ($('.instrument .stage-panel__body', p)) errors.push('unexpected narration on demo waterfall');
  const title = $('h1.stage-panel__title.sr-only[tabindex="-1"]', p);
  if (!title || !title.textContent.trim())
    errors.push('missing or empty sr-only focusable heading on demo waterfall');

  const wrap = $('.waterfall-wrap', p);
  if (!visible(wrap)) return [...errors, 'missing visible waterfall-wrap'];
  const wrapBox = rect(wrap), wrapInner = clientBox(wrap);
  const wrapW = w(wrapBox), wrapH = h(wrapBox);
  if (wrapH < 270) errors.push(`waterfall height ${px(wrapH)}px < 270px`);
  if (Math.abs(wrapH - 276) > 1.5 || Math.abs(wrapW - 764) > 1.5)
    errors.push(`waterfall box ${px(wrapW)}x${px(wrapH)}px, expected 764x276px`);

  const canvas = $('canvas.waterfall', wrap);
  if (!visible(canvas)) {
    errors.push('waterfall canvas is not visible');
  } else {
    if (canvas.hasAttribute('data-tune'))
      errors.push('demo waterfall canvas must not carry data-tune');
    const canvasBox = rect(canvas);
    if (!inside(canvasBox, wrapInner) ||
        Math.abs(w(canvasBox) - w(wrapInner)) > 1.5 ||
        Math.abs(h(canvasBox) + 68 - h(wrapInner)) > 1.5) {
      errors.push(`canvas [${pixels(canvasBox)}]px should leave a 68px band in ` +
                  `[${pixels(wrapInner)}]px`);
    }
  }

  const foot = $('.stage-foot', p), footBox = foot && clientBox(foot);
  const prev = part($('[data-nav="prev"]', p)), next = part($('[data-nav="next"]', p));
  const up = part($('[data-page-key="up"]', p)), down = part($('[data-page-key="down"]', p));
  if (!prev?.fits || !prev.hit || prev.text !== '‹ Prev')
    errors.push(`Prev key broken: ${JSON.stringify(prev)}`);
  if (!next?.fits || !next.hit || !next.primary || next.text !== 'Next step')
    errors.push(`Next step key broken: ${JSON.stringify(next)}`);

  const cue = $('.stage-foot__cue', p);
  if (!visible(cue) || !foot?.contains(cue)) {
    errors.push('missing footer cue');
  } else {
    const cueBox = clientBox(cue);
    const cueLines = lineRects(cue);
    const tops = [];
    for (const l of cueLines) {
      if (!tops.some(t => Math.abs(t - l.box[1]) < 2)) tops.push(l.box[1]);
    }
    if (!tops.length || tops.length > 2)
      errors.push(`cue wrapped to ${tops.length} lines (max 2)`);
    if (cueLines.some(l => !inside(l.box, cueBox) || !inside(l.box, footBox) ||
                           !unclipped(l.el, l.box)) ||
        cue.scrollHeight > cue.clientHeight + 1 || cue.scrollWidth > cue.clientWidth + 1)
      errors.push('cue text clipped outside cue box or footer');
    if (prev && cueLines.some(l => overlaps(l.box, prev.box)))
      errors.push('cue overlaps Prev');
    if (next && cueLines.some(l => overlaps(l.box, next.box)))
      errors.push('cue overlaps Next step');
    if (up && cueLines.some(l => overlaps(l.box, up.box)))
      errors.push('cue overlaps Page up');
    if (down && cueLines.some(l => overlaps(l.box, down.box)))
      errors.push('cue overlaps Page down');
  }

  const badge = $('.badge', wrap), cmd = $('[data-command]', wrap);
  const restart = $('[data-wf-restart]', wrap), reason = $('[data-wf-reason]', wrap);
  const axis = $('.waterfall__axis', wrap);
  const items = [];
  const track = (name, el, {checkText = true} = {}) => {
    if (!visible(el)) return;
    const box = rect(el);
    if (!inside(box, wrapInner))
      errors.push(`${name} [${pixels(box)}]px spills outside waterfall [${pixels(wrapInner)}]px`);
    if (checkText && el.textContent.trim() && !textFits(el, false))
      errors.push(`${name} text clipped`);
    items.push([name, box]);
  };
  track('badge', badge);
  track('cmdstrip', cmd, {checkText: false});
  track('restart', restart);
  track('reason', reason);
  track('axis', axis);

  if (!visible(badge)) errors.push('badge is not visible');
  const badgeText = badge?.textContent.trim().toUpperCase() || '';
  if (expectedState === 'no-radio') {
    if (badgeText !== 'NO RADIO')
      errors.push(`expected NO RADIO badge, got ${badge?.textContent.trim()}`);
    if (!visible(reason)) errors.push('no-radio reason hidden');
    if (visible(cmd)) errors.push('no-radio command strip unexpectedly visible');
  } else if (expectedState === 'waiting') {
    if (badgeText !== 'WAITING')
      errors.push(`expected WAITING badge, got ${badge?.textContent.trim()}`);
  } else if (expectedState === 'live') {
    if (!badgeText.startsWith('LIVE'))
      errors.push(`expected LIVE badge, got ${badge?.textContent.trim()}`);
    if (!visible(cmd)) errors.push('live command strip hidden');
    if (visible(reason)) errors.push('live reason unexpectedly visible');
    const labels = $$('.waterfall__axis span', wrap).filter(visible);
    if (labels.length !== 3) errors.push(`expected 3 live axis labels, got ${labels.length}`);
  } else if (expectedState === 'stalled') {
    if (badgeText !== 'STALLED')
      errors.push(`expected STALLED badge, got ${badge?.textContent.trim()}`);
    if (visible(cmd)) errors.push('stalled command strip unexpectedly visible');
    const target = part(restart);
    if (!target?.fits || !target.hit || target.disabled || Math.abs(target.height - 76) > .5)
      errors.push(`Restart sweep target broken: ${JSON.stringify(target)}`);
    const labels = $$('.waterfall__axis span', wrap).filter(visible);
    if (labels.length !== 3) errors.push(`expected 3 stalled axis labels, got ${labels.length}`);
  }

  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      if (overlaps(items[i][1], items[j][1]))
        errors.push(`${items[i][0]} overlaps ${items[j][0]}`);
    }
  }
  return errors;
}
"""


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_1_demo_split_panels_and_waterfall_height(
    course, browser, theme, a1_route_responses,
):
    lessons, pages, _ = course
    unplugged, _, stalled, _, _ = a1_route_responses
    live_sweep = {
        "freq_low": 87_500_000, "freq_high": 108_000_000,
        "center": 97_750_000, "bin_size": 125_000,
    }
    live_command = (
        "rtl_power -f 87.5M:108M:125k -i 1 -g 10.0 -d 0 "
        "-c 20% -w hann /var/lib/sigint101/fm-band-sweep.csv"
    )
    live_body = {
        **live_sweep, "available": True, "command": live_command, "gain": 10.0,
        "rows": [{
            **live_sweep, "ts": 1, "dbm": [-109.9, -99.9],
            "floor_db": -109.9, "peak_db": -99.9, "snr_db": 10.0,
        }],
    }
    cases = (
        ("no-radio", unplugged.status_code, unplugged.json(), "NO RADIO"),
        ("waiting", 200, {**live_body, "rows": [], "stale": "waiting"}, "WAITING"),
        ("live", 200, live_body, "LIVE"),
        ("stalled", stalled.status_code, stalled.json(), "STALLED"),
    )
    expected_demo_words = lessons[1].screens[7].text.split()
    errors = []
    for state, status_code, body, expected_badge in cases:
        _open(browser, pages[1]["walk"], theme, "normal")
        _ev(browser, f"""
          (() => {{
            const fallback = window.fetch;
            const data = {json.dumps(body)};
            window.fetch = (input, opts) => {{
              const path = new URL(input.url || input, location.href).pathname;
              const method = opts?.method || input.method || 'GET';
              if (path === '/api/spectrum' && method === 'GET') {{
                return Promise.resolve(new Response(JSON.stringify(data), {{
                  status: {status_code}, headers: {{'Content-Type': 'application/json'}},
                }}));
              }}
              return fallback(input, opts);
            }};
          }})();
        """)
        _seek(browser, "demo", 3)
        text_errors = _probe(browser, A1_LINES + f"""
          const expectedWords = {json.dumps(expected_demo_words)};
          const p = panel(), out = [];
          if (!p || p.dataset.stage !== 'demo' || p.matches('.stage-panel--instrument'))
            out.push('first demo panel is not a plain text panel');
          const title = $('.stage-panel__title', p);
          if (title?.textContent.trim() !== 'Black lines and dim seams')
            out.push(`unexpected demo text heading: ${{title?.textContent.trim()}}`);
          const next = part($('[data-nav="next"]', p));
          if (!next?.fits || !next.hit || !next.primary || next.text !== 'Show me')
            out.push(`Show me key broken: ${{JSON.stringify(next)}}`);
          const copy = $('.scroll-copy', p), body = $('.stage-panel__body', p);
          if (!visible(copy) || !textFits(copy, false) || body.scrollHeight > body.clientHeight + 1)
            out.push('demo text panel clipped or overflows');
          if (!$('[data-exposure-notice]', p))
            out.push('demo text panel missing exposure notice slot');
          if (copy) {{
            const clone = copy.cloneNode(true);
            clone.querySelectorAll('[data-exposure-notice]').forEach(el => el.remove());
            clone.querySelectorAll('br').forEach(br => br.replaceWith(' '));
            const unseen = $$('p', copy).filter(el =>
              !el.matches('[data-exposure-notice]') && !visible(el));
            if (unseen.length) out.push(`${{unseen.length}} demo paragraphs are not visible`);
            const gotWords = clone.textContent.trim().split(/\\s+/).filter(Boolean);
            if (gotWords.join(' ') !== expectedWords.join(' '))
              out.push(`demo words mismatch: got ${{JSON.stringify(gotWords.join(' '))}}`);
          }}
          if ($('canvas', p)) out.push('demo text panel must not contain a canvas');
          return out;
        """)
        errors.extend(f"1:demo-text:{state}:{theme}: {e}" for e in text_errors)

        _seek(browser, "demo", 4)
        result = _probe(browser, A1_LINES + DEMO_WATERFALL_CHECK + f"""
          const badge = $('.waterfall-wrap .badge', panel());
          const deadline = performance.now() + 2500;
          while (!(badge?.textContent.trim().toUpperCase() || '').startsWith(
                     {json.dumps(expected_badge)}) &&
                 performance.now() < deadline) await frame();
          await frame();
          const base = checkDemoWaterfallPanel({json.dumps(state)});
          const cmdErrors = [];
          if ({json.dumps(state)} === 'live') {{
            const wrap = $('.waterfall-wrap', panel());
            const cmd = $('[data-command]', wrap);
            if (!visible(cmd)) {{
              cmdErrors.push('live command strip not visible before open');
            }} else {{
              if (!part(cmd)?.hit) cmdErrors.push('live command strip cannot be tapped');
              if (!visible($('[data-command-text]', cmd)))
                cmdErrors.push('closed command strip hides its command');
              cmd.click();
              await frame();
              const wrapInner = clientBox(wrap);
              const text = $('[data-command-text]', cmd)?.textContent ?? '';
              if (!cmd.classList.contains('cmdstrip--open') ||
                  cmd.getAttribute('aria-expanded') !== 'true')
                cmdErrors.push('command strip did not open');
              if (!visible(cmd) || !inside(rect(cmd), wrapInner))
                cmdErrors.push('opened command strip spills outside waterfall');
              if (text !== {json.dumps(live_command)})
                cmdErrors.push(`command strip text mismatch: ${{JSON.stringify(text)}}`);
              if (!textFits(cmd, true) || cmd.scrollWidth > cmd.clientWidth + 1 ||
                  cmd.scrollHeight > cmd.clientHeight + 1)
                cmdErrors.push('opened command strip clipped its command');
              cmd.click();
              await frame();
              if (cmd.classList.contains('cmdstrip--open') ||
                  cmd.getAttribute('aria-expanded') !== 'false')
                cmdErrors.push('command strip did not close');
            }}
          }}
          const cue = $('.stage-foot__cue', panel());
          let overlongErrors = [];
          let clippedOwnBoxErrors = [];
          if (cue) {{
            const original = cue.textContent;
            const sample = {json.dumps(_stage_cue_text(lessons[1], "demo", "picture"))};
            cue.textContent = sample + ' ' + sample + ' ' + sample;
            await frame();
            overlongErrors = checkDemoWaterfallPanel({json.dumps(state)});
            cue.textContent = original;
            await frame();
            cue.style.maxHeight = '20px';
            cue.style.overflow = 'hidden';
            await frame();
            clippedOwnBoxErrors = checkDemoWaterfallPanel({json.dumps(state)});
            cue.style.maxHeight = '';
            cue.style.overflow = '';
          }}
          return {{base, cmdErrors, overlongErrors, clippedOwnBoxErrors}};
        """)
        errors.extend(f"1:demo-waterfall:{state}:{theme}: {e}" for e in result["base"])
        errors.extend(f"1:demo-waterfall:{state}:{theme}: {e}" for e in result["cmdErrors"])
        if not any("cue" in e for e in result["overlongErrors"]):
            errors.append(
                f"1:demo-waterfall:{state}:{theme}: overlong cue negative control did not fail"
            )
        if not any("cue" in e for e in result["clippedOwnBoxErrors"]):
            errors.append(
                f"1:demo-waterfall:{state}:{theme}: clipped cue-box negative control did not fail"
            )
    _report_errors(errors)


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_1_demo_waterfall_long_reason_hides_cue_and_keeps_keys_hittable(
    course, browser, theme,
):
    _, pages, _ = course
    long_reason = " ".join(
        f"Receiver check step {i}: confirm the USB cable is seated and no other program holds it."
        for i in range(1, 16)
    )
    _open(browser, pages[1]["walk"], theme, "normal")
    _ev(browser, f"""
      (() => {{
        const fallback = window.fetch;
        const body = {{available: false, cause: 'no_radio', reason: {json.dumps(long_reason)}}};
        window.fetch = (input, opts) => {{
          const path = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (path === '/api/spectrum' && method === 'GET') {{
            return Promise.resolve(new Response(JSON.stringify(body), {{
              status: 503, headers: {{'Content-Type': 'application/json'}},
            }}));
          }}
          return fallback(input, opts);
        }};
      }})();
    """)
    _seek(browser, "demo", 4)
    errors = _probe(browser, A1_LINES + SCROLL + """
      const p = panel(), errors = [];
      const reason = $('[data-wf-reason]', p);
      const up = $('[data-page-key="up"]', p), down = $('[data-page-key="down"]', p);
      const ready = () => visible(reason) && reason.scrollHeight > reason.clientHeight + 2 &&
        visible(up) && visible(down);
      const deadline = performance.now() + 2500;
      while (!ready() && performance.now() < deadline) await frame();
      await frame();
      if (!ready()) return ['long reason did not overflow or show page keys'];
      if (doc()[0] !== 800 || doc()[1] !== 480) errors.push(`doc overflow ${doc()}`);

      const keys = [
        ['prev', $('[data-nav="prev"]', p)],
        ['up', up],
        ['down', down],
        ['next', $('[data-nav="next"]', p)],
      ];
      const boxes = [];
      for (const [name, el] of keys) {
        const info = part(el);
        if (!info || !info.fits || !info.hit || info.height < 72 || info.width < 72)
          errors.push(`${name} key failed hit/fit: ${JSON.stringify(info)}`);
        else
          boxes.push([name, info.box]);
      }
      for (let i = 0; i < boxes.length; i++) {
        for (let j = i + 1; j < boxes.length; j++) {
          if (overlaps(boxes[i][1], boxes[j][1]))
            errors.push(`${boxes[i][0]} overlaps ${boxes[j][0]}`);
        }
      }
      const cue = $('.stage-foot__cue', p);
      if (visible(cue)) {
        errors.push('cue remained visible while page keys were shown');
        const cueBox = rect(cue);
        for (const [name, box] of boxes) {
          if (overlaps(cueBox, box)) errors.push(`cue overlaps ${name}`);
        }
      }
      const before = reason.scrollTop;
      down.click();
      await frame();
      await frame();
      if (reason.scrollTop <= before) errors.push('Page down did not scroll long reason');
      up.click();
      await frame();
      await frame();
      if (reason.scrollTop !== before) errors.push('Page up did not scroll back');
      return errors;
    """)
    _report_errors([f"1:demo-waterfall:long-reason:{theme}: {e}" for e in errors])


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_1_demo_waterfall_refused_restart_shows_reason_until_next_poll(
    course, browser, theme, a1_route_responses,
):
    lessons, pages, _ = course
    _, _, stalled, _, _ = a1_route_responses
    resting_cue = _stage_cue_text(lessons[1], "demo", "picture")
    long_refusal = (
        "another program holds the RTL-SDR on this kit and could not be stopped in time "
        "to restart the FM sweep"
    )
    live_sweep = {
        "freq_low": 87_500_000, "freq_high": 108_000_000,
        "center": 97_750_000, "bin_size": 125_000,
    }
    live_body = {
        **live_sweep, "available": True, "command": "rtl_power -f 87.5M:108M:125k -i 1",
        "gain": 10.0, "stale": None,
        "rows": [{
            **live_sweep, "ts": 999, "dbm": [-109.9, -99.9],
            "floor_db": -109.9, "peak_db": -99.9, "snr_db": 10.0,
        }],
    }
    refusals = (
        ("refused-503", {"kind": "http503", "reason": long_refusal},
         f"not restarted: {long_refusal}", True),
        ("no-answer", {"kind": "reject", "message": "Failed to fetch"},
         "not restarted: lost contact with the console: Failed to fetch", False),
    )
    # The receiver may recover after a refused restart, or stay stalled.
    cases = [(f"{name}-then-{after}", after, *rest)
             for name, *rest in refusals for after in ("live", "stalled")]
    errors = []
    for case_name, after, restart_mode, expected_note, expect_over_two_lines in cases:
        _open(browser, pages[1]["walk"], theme, "normal")
        _ev(browser, f"""
          (() => {{
            const fallback = window.fetch;
            // Polls answer at once until __hold is set; then each waits for __answer.
            window.__hold = false;
            window.__held = null;
            const stalledBody = {json.dumps(stalled.json())};
            const liveBody = {json.dumps(live_body)};
            const restartMode = {json.dumps(restart_mode)};
            window.fetch = (input, opts) => {{
              const path = new URL(input.url || input, location.href).pathname;
              const method = opts?.method || input.method || 'GET';
              if (path === '/api/spectrum' && method === 'GET') {{
                const reply = body => new Response(JSON.stringify(body), {{
                  status: 200, headers: {{'Content-Type': 'application/json'}},
                }});
                if (!window.__hold) return Promise.resolve(reply(stalledBody));
                return new Promise(resolve => {{
                  window.__held = state => {{
                    window.__held = null;
                    resolve(reply(state === 'live' ? liveBody : stalledBody));
                  }};
                }});
              }}
              if (path === '/api/spectrum/restart' && method === 'POST') {{
                if (restartMode.kind === 'reject') {{
                  return Promise.reject(new TypeError(restartMode.message));
                }}
                return Promise.resolve(new Response(
                  JSON.stringify({{restarted: false, reason: restartMode.reason}}),
                  {{status: 503, headers: {{'Content-Type': 'application/json'}}}},
                ));
              }}
              return fallback(input, opts);
            }};
          }})();
        """)
        _seek(browser, "demo", 4)
        case_errors = _probe(browser, A1_LINES + f"""
          const p = panel(), out = [];
          const badge = $('.waterfall-wrap .badge', p);
          const restart = $('[data-wf-restart]', p);
          const cue = $('.stage-foot__cue', p);
          const foot = $('.stage-foot', p);
          const wrap = $('.waterfall-wrap', p);
          const deadline = performance.now() + 2500;
          while (!(visible(restart) && !restart.disabled &&
                   badge?.textContent.trim().toUpperCase() === 'STALLED') &&
                 performance.now() < deadline) await frame();
          await frame();
          if (!visible(restart) || restart.disabled)
            return ['stalled Restart sweep button did not appear'];
          if (cue?.textContent.trim() !== {json.dumps(resting_cue)})
            out.push(`resting cue mismatch: ${{JSON.stringify(cue?.textContent.trim())}}`);

          const heldPoll = async () => {{
            const until = performance.now() + 4000;
            while (!window.__held && performance.now() < until) await frame();
            if (!window.__held) throw new Error('the page sent no further poll');
          }};
          window.__hold = true;
          await heldPoll();

          if (!part(restart)?.hit) out.push('Restart sweep cannot be tapped');
          restart.click();
          const noteDeadline = performance.now() + 2500;
          while (cue?.textContent.trim() !== {json.dumps(expected_note)} &&
                 performance.now() < noteDeadline) await frame();
          await frame();
          if (!visible(cue) || cue.textContent.trim() !== {json.dumps(expected_note)}) {{
            out.push(`restart refusal note missing: ${{JSON.stringify(cue?.textContent.trim())}}`);
            return out;
          }}
          if (doc()[0] !== 800 || doc()[1] !== 480)
            out.push(`doc overflow with restart note: ${{doc()}}`);
          const cueBox = clientBox(cue), footBox = clientBox(foot);
          const lines = lineRects(cue);
          const tops = [];
          for (const l of lines) {{
            if (!tops.some(t => Math.abs(t - l.box[1]) < 2)) tops.push(l.box[1]);
          }}
          if ({json.dumps(expect_over_two_lines)} && tops.length <= 2)
            out.push(`expected >2-line note for wrap check, got ${{tops.length}} lines`);
          if (!lines.length ||
              lines.some(l => !inside(l.box, cueBox) || !inside(l.box, footBox) ||
                              !unclipped(l.el, l.box)) ||
              cue.scrollHeight > cue.clientHeight + 1 || cue.scrollWidth > cue.clientWidth + 1)
            out.push(`restart refusal note clipped: ${{cue.clientHeight}}/${{cue.scrollHeight}}px`);
          const prev = part($('[data-nav="prev"]', p)), next = part($('[data-nav="next"]', p));
          if (!prev?.fits || !prev.hit)
            out.push(`Prev broken with note: ${{JSON.stringify(prev)}}`);
          if (!next?.fits || !next.hit)
            out.push(`Next broken with note: ${{JSON.stringify(next)}}`);
          if (prev && lines.some(l => overlaps(l.box, prev.box))) out.push('note overlaps Prev');
          if (next && lines.some(l => overlaps(l.box, next.box))) out.push('note overlaps Next');
          if (overlaps(rect(cue), rect(wrap))) out.push('note overlaps waterfall');

          // It stays while nothing newer is known, and when a poll from before the tap answers.
          const noteStands = when => {{
            if (cue.textContent.trim() !== {json.dumps(expected_note)})
              out.push(`refusal note vanished ${{when}}`);
          }};
          const readUntil = performance.now() + 300;
          while (performance.now() < readUntil) await frame();
          noteStands('before any poll answered');
          window.__held('stalled');
          await heldPoll();
          noteStands('with a poll sent before the tap');

          // The first answer from after the tap clears it, whatever the receiver does.
          window.__held({json.dumps(after)});
          await heldPoll();
          await frame();
          const badgeText = badge?.textContent.trim().toUpperCase() || '';
          if (!badgeText.startsWith({json.dumps(after.upper())}))
            out.push(`expected {after} after the refusal, got ${{badgeText}}`);
          if (cue.textContent.trim() !== {json.dumps(resting_cue)})
            out.push(`refusal note did not clear: ${{JSON.stringify(cue.textContent.trim())}}`);
          const wrapH = h(rect(wrap));
          if (Math.abs(wrapH - 276) > 1.5)
            out.push(`waterfall height did not return to 276px: ${{px(wrapH)}}px`);
          return out;
        """)
        errors.extend(f"1:demo-waterfall:{case_name}:{theme}: {e}" for e in case_errors)
    _report_errors(errors)


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_1_demo_panels_show_unscored_notice_after_failed_predict_save(
    course, browser, theme,
):
    _, pages, _ = course
    live_sweep = {
        "freq_low": 87_500_000, "freq_high": 108_000_000,
        "center": 97_750_000, "bin_size": 125_000,
    }
    live_body = {
        **live_sweep, "available": True, "command": "rtl_power -f 87.5M:108M:125k -i 1",
        "gain": 10.0, "stale": None,
        "rows": [{
            **live_sweep, "ts": 1, "dbm": [-109.9, -99.9],
            "floor_db": -109.9, "peak_db": -99.9, "snr_db": 10.0,
        }],
    }
    errors = []

    # Client-side failed save at Predict, then back to both demo panels.
    _open(browser, pages[1]["walk"], theme, "normal")
    _ev(browser, f"""
      (() => {{
        const fallback = window.fetch;
        window.__failStageSave = false;
        const liveBody = {json.dumps(live_body)};
        window.fetch = (input, opts) => {{
          const path = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (path === '/api/spectrum' && method === 'GET') {{
            return Promise.resolve(new Response(JSON.stringify(liveBody), {{
              status: 200, headers: {{'Content-Type': 'application/json'}},
            }}));
          }}
          if (path === '/api/stage' && method === 'POST' && window.__failStageSave) {{
            return Promise.resolve(new Response(JSON.stringify({{ok: false}}), {{
              status: 503, headers: {{'Content-Type': 'application/json'}},
            }}));
          }}
          return fallback(input, opts);
        }};
      }})();
    """)
    _seek(browser, "predict")
    _ev(browser, "window.__failStageSave = true;")
    advanced = _probe(browser, "return await step('next', 'observe');")
    assert advanced == {"expected": "observe", "stage": "observe"}, advanced

    def check_both_demo_panels(label, expected_text):
        _seek(browser, "demo", 4)
        wf_errors = _probe(browser, A1_LINES + f"""
          const p = panel(), out = [];
          const badge = $('.waterfall-wrap .badge', p);
          const deadline = performance.now() + 2500;
          while (!(badge?.textContent.trim().toUpperCase() || '').startsWith('LIVE') &&
                 performance.now() < deadline) await frame();
          await frame();
          if (doc()[0] !== 800 || doc()[1] !== 480) out.push(`doc overflow ${{doc()}}`);
          const notice = $('[data-exposure-notice]', p);
          if (!visible(notice) || notice.textContent.trim() !== {json.dumps(expected_text)}) {{
            const got = JSON.stringify(notice?.textContent.trim());
            out.push(`waterfall panel notice missing: ${{got}}`);
          }} else {{
            if (!textFits(notice, false)) out.push('waterfall notice text clipped');
            const nBox = rect(notice);
            for (const [name, el] of [
              ['waterfall', $('.waterfall-wrap', p)],
              ['canvas', $('canvas.waterfall', p)],
              ['badge', badge],
              ['cmdstrip', $('[data-command]', p)],
              ['axis', $('.waterfall__axis', p)],
              ['footer', $('.stage-foot', p)],
              ['prev', $('[data-nav="prev"]', p)],
              ['next', $('[data-nav="next"]', p)],
              ['cue', $('.stage-foot__cue', p)],
            ]) {{
              if (visible(el) && overlaps(nBox, rect(el)))
                out.push(`notice overlaps ${{name}}`);
            }}
          }}
          for (const [name, sel] of [
            ['prev', '[data-nav="prev"]'], ['next', '[data-nav="next"]'],
          ]) {{
            const info = part($(sel, p));
            if (!info?.fits || !info.hit) out.push(`${{name}} broken: ${{JSON.stringify(info)}}`);
          }}
          if (!visible($('canvas.waterfall', p))) out.push('canvas not visible');
          if (!visible(badge)) out.push('badge not visible');
          return out;
        """)
        errors.extend(f"{label}:demo-waterfall:{theme}: {e}" for e in wf_errors)

        _seek(browser, "demo", 3)
        words_errors = _probe(browser, A1_LINES + f"""
          const p = panel(), out = [];
          if (doc()[0] !== 800 || doc()[1] !== 480) out.push(`doc overflow ${{doc()}}`);
          const notice = $('[data-exposure-notice]', p);
          if (!visible(notice) || notice.textContent.trim() !== {json.dumps(expected_text)}) {{
            out.push(`words panel notice missing: ${{JSON.stringify(notice?.textContent.trim())}}`);
          }} else if (!textFits(notice, false)) {{
            out.push('words notice text clipped');
          }}
          for (const [name, sel] of [
            ['prev', '[data-nav="prev"]'], ['next', '[data-nav="next"]'],
          ]) {{
            const info = part($(sel, p));
            if (!info?.fits || !info.hit) out.push(`${{name}} broken: ${{JSON.stringify(info)}}`);
          }}
          return out;
        """)
        errors.extend(f"{label}:demo-words:{theme}: {e}" for e in words_errors)

    check_both_demo_panels("failed-predict-save", "Progress unavailable — reading unscored")

    # Server-rendered progress_notice also reaches both demo panels.
    _open(browser, pages[1]["saved-notice"], theme, "normal")
    _ev(browser, f"""
      (() => {{
        const fallback = window.fetch;
        const liveBody = {json.dumps(live_body)};
        window.fetch = (input, opts) => {{
          const path = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (path === '/api/spectrum' && method === 'GET') {{
            return Promise.resolve(new Response(JSON.stringify(liveBody), {{
              status: 200, headers: {{'Content-Type': 'application/json'}},
            }}));
          }}
          return fallback(input, opts);
        }};
      }})();
    """)
    check_both_demo_panels("server-progress-notice", SAVED_NOTICE)
    _report_errors(errors)


def test_lesson_2_status_snr_toggles_between_words_and_waterfall_without_poll(course, browser):
    _, pages, _ = course
    live_sweep = {
        "freq_low": 87_500_000, "freq_high": 108_000_000,
        "center": 97_750_000, "bin_size": 125_000,
    }
    live_body = {
        **live_sweep, "available": True, "command": "rtl_power -f 87.5M:108M:125k -i 1",
        "gain": 10.0, "stale": None,
        "rows": [{
            **live_sweep, "ts": 1, "dbm": [-109.9, -99.9],
            "floor_db": -109.9, "peak_db": -99.9, "snr_db": 10.0,
        }],
    }
    _open(browser, pages[2]["walk"], "dark", "normal")
    _ev(browser, f"""
      (() => {{
        const fallback = window.fetch;
        window.__spectrumRequested = 0;
        window.__heldSpectrum = [];
        const liveBody = {json.dumps(live_body)};
        window.fetch = (input, opts) => {{
          const path = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (path === '/api/spectrum' && method === 'GET') {{
            window.__spectrumRequested += 1;
            if (window.__spectrumRequested === 1) {{
              return Promise.resolve(new Response(JSON.stringify(liveBody), {{
                status: 200, headers: {{'Content-Type': 'application/json'}},
              }}));
            }}
            // Hold subsequent polls in flight so no timer poll can fire while stepping, while
            // still counting every request the page sends.
            return new Promise(resolve => window.__heldSpectrum.push(resolve));
          }}
          return fallback(input, opts);
        }};
      }})();
    """)
    _seek(browser, "demo", 1)
    result = _probe(browser, """
      const snrText = () => {
        const readout = $('.readout--snr');
        return visible(readout) ? readout.textContent.trim() : null;
      };
      // Wait for poll #1 to paint SNR and poll #2 to be in flight (so the poll timer is parked).
      while (window.__heldSpectrum.length < 1) await frame();
      await frame();
      const requestsBefore = window.__spectrumRequested;
      const initialSnr = snrText();

      await step('prev', 'demo', 4);
      await frame();
      const wordsSnr = snrText();

      await step('next', 'demo', 5);
      await frame();
      const returnedSnr = snrText();

      return {
        initialSnr, wordsSnr, returnedSnr,
        requestsBefore, requestsAfter: window.__spectrumRequested,
      };
    """)
    assert result["initialSnr"] == "SNR 10.0 dB", result
    assert result["wordsSnr"] is None, result
    assert result["returnedSnr"] == "SNR 10.0 dB", result
    assert result["requestsAfter"] == result["requestsBefore"], result


def test_walk_check_rejects_non_moving_walk_and_multiple_visible_panels(course):
    lessons, _, _ = course
    m1 = lessons[1]
    panels = _panel_order(m1)
    assert len(panels) == 18

    # Right number of visits and valid panelIndices/visibleCounts, no navigation moves at all:
    # must fail specifically for walk navigation, not missing indices or counts.
    stuck = {
        "visits": [{} for _ in panels],
        "navigation": [],
        "panelIndices": list(range(len(panels))),
        "screenNumbers": list(range(1, len(panels) + 1)),
        "visibleCounts": [1] * len(panels),
    }
    stuck_faults = _check_walk(m1, stuck)
    assert len(stuck_faults) == 1 and "walk navigation" in stuck_faults[0], stuck_faults

    # Right number of visits, but panelIndices repeats panel 1 instead of advancing to panel 2.
    valid_nav = [
        {"expected": panels[i], "stage": panels[i], "expectedIndex": i,
         "index": i, "screen": i + 1}
        for i in (1, 0, *range(1, len(panels)))
    ]
    repeated = {
        "visits": [{} for _ in panels],
        "navigation": valid_nav,
        "panelIndices": [0, 1, 1, *range(3, 18)],
        "screenNumbers": [1, 2, 2, *range(4, 19)],
        "visibleCounts": [1] * len(panels),
    }
    assert _check_walk(m1, repeated), "a walk that did not move onto panel 2 must fail"

    two_visible = {
        "visits": [{} for _ in panels],
        "navigation": valid_nav,
        "panelIndices": list(range(len(panels))),
        "screenNumbers": list(range(1, len(panels) + 1)),
        "visibleCounts": [1, 2] + [1] * 16,
    }
    assert _check_walk(m1, two_visible), "a walk with two visible panels must fail"

    good = {
        "visits": [{} for _ in panels],
        "navigation": valid_nav,
        "panelIndices": list(range(len(panels))),
        "screenNumbers": list(range(1, len(panels) + 1)),
        "visibleCounts": [1] * len(panels),
    }
    assert _check_walk(m1, good) == []


def test_platform_layout_render_measure_fails_when_second_demo_panel_missing(course, browser):
    import re
    import sys

    render_dir = str(Path(__file__).resolve().parents[1] / "tools" / "render")
    if render_dir not in sys.path:
        sys.path.insert(0, render_dir)
    import render_platform_layout

    _, pages, (source, recall) = course
    docs = render_platform_layout._build_course_docs()
    m1_entry = next(entry for entry in docs["lessons"] if entry["id"] == 1)
    m1_expected = [
        item for item in docs["expectedStages"] if item.startswith("1:")
    ]
    assert "1:s8:demo" in m1_expected and "1:s9:demo" in m1_expected, m1_expected

    def run_measure(walk_html):
        payload = {
            "lessons": [{**m1_entry, "walk": walk_html}],
            "expectedStages": m1_expected,
            "recall": {
                "sourceId": source.id,
                "choices": len(source.check["choices"]),
                "html": recall,
            },
            "outcomes": render_platform_layout.OUTCOMES,
        }
        _open(browser, pages[10]["fsk-try"], "dark", "normal")
        return _ev(
            browser,
            f"window.__platformDocs = {json.dumps(payload)};\n"
            f"{render_platform_layout.MEASURE}\n"
            "measurePlatformLayout('dark');",
            wait=True,
        )

    intact = run_measure(m1_entry["walk"])
    assert render_platform_layout._check_measures("dark", intact), intact

    stripped_walk = re.sub(
        r'<section[^>]*stage-panel--demo-waterfall[^>]*>.*?</section>',
        "",
        m1_entry["walk"],
        count=1,
        flags=re.S,
    )
    assert stripped_walk != m1_entry["walk"]
    broken = run_measure(stripped_walk)
    assert "1:s9:demo" in broken["missingStages"], broken
    assert not render_platform_layout._check_measures("dark", broken), broken


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_58_all_screens_fit_800x480_without_scrolling_except_instruments(
    course, browser, theme, tmp_path
):
    lessons, pages, _ = course
    m58 = lessons[58]
    assert len(m58.screens) == 18

    _open(browser, pages[58]["walk"], theme, "normal")
    # Hold /api/stage and /api/spectrum replies so the test never races the page.
    _ev(browser, """
      (() => {
        const fallback = window.fetch;
        window.__heldStage = [];
        window.__stagePosts = [];
        window.__stageAborted = 0;
        window.fetch = (input, opts) => {
          const path = new URL(input.url || input, location.href).pathname;
          const method = opts?.method || input.method || 'GET';
          if (path === '/api/stage' && method === 'POST') {
            window.__stagePosts.push(opts?.body || '');
            const entry = {body: opts?.body || '', aborted: false, resolve: null};
            if (opts?.signal) {
              opts.signal.addEventListener('abort', () => {
                entry.aborted = true;
                window.__stageAborted += 1;
              });
            }
            return new Promise(resolve => {
              entry.resolve = () => resolve(new Response(
                JSON.stringify({recorded: true}),
                {status: 200, headers: {'Content-Type': 'application/json'}},
              ));
              window.__heldStage.push(entry);
            });
          }
          if (path === '/api/spectrum' && method === 'GET') {
            return new Promise(() => {});
          }
          return fallback(input, opts);
        };
      })();
    """)

    expected = [(s.number, s.step, s.kind) for s in m58.screens]
    expected_posts = [
        "stage=operate", "stage=observe", "stage=explain", "stage=check",
        "stage=explain", "stage=observe", "stage=operate", "stage=predict",
    ]
    errors = _probe(browser, CONTROLS + SCROLL + f"""
      const expected = {json.dumps(expected)};
      const expectedPosts = {json.dumps(expected_posts)};
      const errors = [];
      const answerOneHeld = (wantStage, prevScreen, mustWait) => {{
        if (wantStage === null) {{
          if (window.__heldStage.length !== 0)
            errors.push(`same-step move posted unexpectedly: ${{window.__heldStage.length}}`);
          return;
        }}
        if (window.__heldStage.length !== 1) {{
          const n = window.__heldStage.length;
          errors.push(`expected 1 held save for ${{wantStage}}, got ${{n}}`);
          return;
        }}
        if (mustWait && Number(panel()?.dataset.screen) !== prevScreen) {{
          errors.push(`reveal advanced before ${{wantStage}} reply arrived`);
        }}
        const entry = window.__heldStage.shift();
        if (entry.body !== `stage=${{wantStage}}`)
          errors.push(`expected stage=${{wantStage}}, got ${{entry.body}}`);
        if (entry.aborted)
          errors.push(`stage=${{wantStage}} timed out before reply was answered`);
        entry.resolve();
      }};
      const checkExposureVerified = num => {{
        for (const el of $$('[data-exposure-notice]')) {{
          if (visible(el) || el.textContent.trim()) {{
            const txt = JSON.stringify(el.textContent);
            errors.push(`screen ${{num}}: unexpected exposure notice ${{txt}}`);
          }}
        }}
        for (const el of $$('[data-choice-status]')) {{
          if (el.textContent.toLowerCase().includes('unavailable'))
            errors.push(`screen ${{num}}: unscored status ${{JSON.stringify(el.textContent)}}`);
        }}
      }};
      const checkScreen = async (num, stepName, kind) => {{
        const openPanels = $$('.stage-panel:not([hidden])');
        const visPanels = $$('.stage-panel').filter(visible);
        if (openPanels.length !== 1 || visPanels.length !== 1) {{
          const counts = `${{openPanels.length}}/${{visPanels.length}}`;
          errors.push(`screen ${{num}}: expected 1 visible panel, got ${{counts}}`);
          return;
        }}
        const p = openPanels[0];
        if (Number(p.dataset.screen) !== num || p.dataset.stage !== stepName ||
            p.dataset.screenKind !== kind) {{
          const got = `${{p.dataset.screen}}, ${{p.dataset.stage}}, ${{p.dataset.screenKind}}`;
          errors.push(`screen ${{num}}: got (${{got}})`);
        }}
        if (doc()[0] !== 800 || doc()[1] !== 480)
          errors.push(`screen ${{num}}: doc overflow ${{doc()}}`);

        const gate = $('.rail__gate');
        const wantGate = num <= 5;
        if (visible(gate) !== wantGate)
          errors.push(
            `screen ${{num}}: Predict first visible=${{visible(gate)}}, expected ${{wantGate}}`
          );

        if (kind !== 'question' && kind !== 'check' && kind !== 'instrument') {{
          const eye = $('.stage-panel__eyebrow', p);
          const gotEye = visible(eye) ? eye.textContent.trim().replace(/\\s+/g, ' ') : null;
          if (gotEye !== `Screen ${{num}} of 18`)
            errors.push(`screen ${{num}}: eyebrow=${{JSON.stringify(gotEye)}}`);
        }}
        if (kind === 'check') {{
          const doneBtn = $('[data-complete]', p);
          const href = doneBtn?.getAttribute('data-next-href');
          if (href !== '/lesson/59') {{
            const got = JSON.stringify(href);
            errors.push(`screen ${{num}}: Complete leads to ${{got}}, expected /lesson/59`);
          }}
        }}

        // Non-instrument screens must fit without scrolling at 800x480.
        if (kind !== 'instrument') {{
          const scrollers = scrollables(p);
          if (scrollers.length)
            errors.push(`screen ${{num}} (${{kind}}): unexpectedly scrolls`);
          for (const dir of ['up', 'down']) {{
            if (visible($(`[data-page-key="${{dir}}"]`, p)))
              errors.push(`screen ${{num}}: page key ${{dir}} shown on non-scrolling screen`);
          }}
          const textSel = '.stage-panel__title, .scroll-copy, .predict-chip__label, .verdict__line';
          for (const el of $$(textSel, p)) {{
            if (visible(el) && !textFits(el, false))
              errors.push(`screen ${{num}}: clipped ${{el.className}}`);
          }}
        }}

        // Every visible button/chip key must be >= 72px tall, hittable, and non-overlapping.
        const interactive = [
          ...$$('.stage-foot button, .predict-chip', p).filter(visible),
        ];
        const boxes = [];
        for (const el of interactive) {{
          const info = part(el);
          if (!info || !info.fits || !info.hit || info.height < 72) {{
            const label = el.textContent.trim();
            errors.push(`screen ${{num}}: key ${{label}} failed: ${{JSON.stringify(info)}}`);
          }} else {{
            boxes.push([el.textContent.trim(), info.box]);
          }}
        }}
        for (let i = 0; i < boxes.length; i++) {{
          for (let j = i + 1; j < boxes.length; j++) {{
            if (overlaps(boxes[i][1], boxes[j][1]))
              errors.push(`screen ${{num}}: ${{boxes[i][0]}} overlaps ${{boxes[j][0]}}`);
          }}
        }}
        checkExposureVerified(num);
      }};

      await checkScreen(...expected[0]);
      for (let i = 1; i < expected.length; i++) {{
        const prev = expected[i - 1];
        const curr = expected[i];
        const nextBtn = $('[data-nav="next"]', panel());
        if (!nextBtn) {{ errors.push(`screen ${{i}}: missing Next`); break; }}
        nextBtn.click();
        answerOneHeld(curr[1] !== prev[1] ? curr[1] : null, prev[0],
                      prev[1] === 'predict' && curr[1] === 'operate');
        for (let t = 0; t < 10 && Number(panel()?.dataset.screen) !== curr[0]; t++) {{
          await frame();
        }}
        await frame();
        await checkScreen(...curr);
      }}
      // Walk back to verify Prev reaches Screen 1 and restores Predict first at Screen 5.
      for (let i = expected.length - 2; i >= 0; i--) {{
        const prev = expected[i + 1];
        const curr = expected[i];
        const prevBtn = $('[data-nav="prev"]', panel());
        if (!prevBtn) {{ errors.push(`screen ${{i + 2}}: missing Prev`); break; }}
        prevBtn.click();
        answerOneHeld(curr[1] !== prev[1] ? curr[1] : null, prev[0], false);
        for (let t = 0; t < 10 && Number(panel()?.dataset.screen) !== curr[0]; t++) {{
          await frame();
        }}
        await frame();
        if (Number(panel()?.dataset.screen) !== curr[0])
          errors.push(`back to screen ${{curr[0]}}: landed on ${{panel()?.dataset.screen}}`);
        checkExposureVerified(curr[0]);
      }}
      const gotPosts = JSON.stringify(window.__stagePosts);
      const wantPosts = JSON.stringify(expectedPosts);
      if (gotPosts !== wantPosts) {{
        errors.push(`stage posts=${{gotPosts}}, expected ${{wantPosts}}`);
      }}
      if (window.__stageAborted !== 0)
        errors.push(`stage save timed out ${{window.__stageAborted}} time(s)`);
      if (window.__heldStage.length !== 0)
        errors.push(`unanswered held stage replies: ${{window.__heldStage.length}}`);
      return errors;
    """)
    _report_errors([f"58:{theme}: {e}" for e in errors])

    # Native 400 refusal on unknown predict key: opens Screen 5 with server notice kept on load.
    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=tmp_path / f"refusal-{theme}",
        probe=lambda: RadioProbe(False, "lsusb", "layout test"),
        list_devices=lambda: (),
        battery_gauge=NoGauge(),
        power_notice_path=tmp_path / f"pn-{theme}",
    )
    with TestClient(app) as client:
        bad = client.post(
            "/api/predict?lesson_id=58",
            data={"prediction": "retired-old-key"},
            headers={"accept": "text/html"},
            follow_redirects=False,
        )
        assert bad.status_code == 400
    _open(browser, bad.text, theme, "normal")
    refusal_errors = _probe(browser, CONTROLS + """
      const p = panel(), out = [];
      if (Number(p?.dataset.screen) !== 5 || p?.dataset.screenKind !== 'question')
        out.push(`refusal opened screen ${p?.dataset.screen} (${p?.dataset.screenKind})`);
      const st = $('[data-choice-status]', p);
      if (!visible(st) || !st.textContent.toLowerCase().includes('no longer offered'))
        out.push(`refusal notice overwritten or hidden: ${JSON.stringify(st?.textContent)}`);
      if (st && !textFits(st, false)) out.push('refusal notice clipped');
      const chips = $$('.predict-chip', p).filter(visible).map(rect);
      const btns = $$('.stage-foot button', p).filter(visible).map(rect);
      for (const line of lineRects(st)) {
        if ([...chips, ...btns].some(b => overlaps(line.box, b)))
          out.push('refusal notice overlaps chip or button');
      }
      return out;
    """)
    _report_errors([f"58:refusal:{theme}: {e}" for e in refusal_errors])


PAINTED = """
function isPaintedElement(el) {
  if (!el || el.nodeType !== 1) return false;
  if (getComputedStyle(el).visibility !== 'visible') return false;
  for (let a = el; a && a.nodeType === 1; a = a.parentElement) {
    if (a.hidden) return false;
    const cs = getComputedStyle(a);
    if (cs.display === 'none') return false;
    if (parseFloat(cs.opacity) <= 0) return false;
    if (cs.clip === 'rect(0px, 0px, 0px, 0px)') return false;
    if (cs.clipPath && cs.clipPath.includes('inset(50%)')) return false;
    const box = a.getBoundingClientRect();
    if (cs.overflow === 'hidden' && box.width <= 1 && box.height <= 1) return false;
  }
  return true;
}
function paintedSnapshot() {
  const stage = $('.stage');
  const active = panel();
  const scroller = active ? $('.stage-panel__body', active) : null;
  const savedScroll = scroller ? scroller.scrollTop : 0;
  const walker = document.createTreeWalker(stage, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  const activeChunks = [];
  const outsideChunks = [];
  const nonChipChunks = [];
  const titleChunks = [], copyChunks = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const raw = node.textContent;
    if (!raw || !raw.trim()) continue;
    const el = node.parentElement;
    if (!isPaintedElement(el)) continue;
    const nodeScroller = el.closest('.stage-panel__body');
    const canScroll = nodeScroller && nodeScroller.scrollHeight > nodeScroller.clientHeight + 2;
    range.selectNodeContents(node);
    const initialRects = [...range.getClientRects()].filter(r => r.width > 0.5 && r.height > 0.5);
    if (!initialRects.length) continue;
    let painted = true;
    for (let idx = 0; idx < initialRects.length; idx++) {
      let r = [...range.getClientRects()].filter(x => x.width > 0.5 && x.height > 0.5)[idx];
      if (!r) { painted = false; break; }
      if (canScroll) {
        const sbox = nodeScroller.getBoundingClientRect();
        if (r.top < sbox.top + 1 || r.bottom > sbox.bottom - 1) {
          nodeScroller.scrollTop += r.top - sbox.top - 4;
          nodeScroller.dispatchEvent(new Event('scroll'));
          r = [...range.getClientRects()].filter(x => x.width > 0.5 && x.height > 0.5)[idx];
        }
      }
      if (!r || r.left < -0.5 || r.right > innerWidth + 0.5 ||
          r.top < -0.5 || r.bottom > innerHeight + 0.5) {
        painted = false;
        break;
      }
      const cx = Math.min(r.right - 0.5, Math.max(r.left + 0.5, (r.left + r.right) / 2));
      const cy = Math.min(r.bottom - 0.5, Math.max(r.top + 0.5, (r.top + r.bottom) / 2));
      // Passive plot labels ignore pointer events. Hit-test their painted bounds in place.
      const passive = el.matches(".worked-adsb .radar__plane-label, .waterfall__axis > *");
      const previous = el.style.pointerEvents;
      if (passive) el.style.pointerEvents = "auto";
      const hit = document.elementFromPoint(cx, cy);
      if (passive) el.style.pointerEvents = previous;
      if (!hit || (hit !== el && !el.contains(hit))) {
        painted = false;
        break;
      }
    }
    if (!painted) continue;
    const text = raw.replace(/\\s+/g, ' ').trim();
    if (active && active.contains(el)) {
      activeChunks.push(text);
      if (!el.closest('.predict-chips')) nonChipChunks.push(text);
      if (el.closest('.stage-panel__title')) titleChunks.push(text);
      if (el.closest('.scroll-copy')) copyChunks.push(text);
    } else {
      const owner = el.closest('.stage-panel')?.dataset.screen || '?';
      outsideChunks.push(`s${owner}:${text}`);
    }
  }
  if (scroller) {
    scroller.scrollTop = savedScroll;
    scroller.dispatchEvent(new Event('scroll'));
  }
  return {
    screen: active ? Number(active.dataset.screen) : null,
    step: active ? active.dataset.stage : null,
    kind: active ? active.dataset.screenKind : null,
    text: activeChunks.join(' ').replace(/\\s+/g, ' ').trim(),
    nonChipText: nonChipChunks.join(' ').replace(/\\s+/g, ' ').trim(),
    title: titleChunks.join(' '),
    copy: copyChunks.join(' '),
    outside: outsideChunks,
  };
}
"""


@pytest.mark.parametrize("lesson_id,right_key,wrong_key", [
    pytest.param(1, "earlier", "appeared", id="lesson_1"),
    pytest.param(2, "rises", "stays", id="lesson_2"),
    pytest.param(3, "lower-right", "lower-left", id="lesson_3"),
    pytest.param(4, "bigger", "same", id="lesson_4"),
    pytest.param(13, "nothing", "query", id="lesson_13"),
    pytest.param(57, "many-stations", "nearest", id="lesson_57"),
    pytest.param(58, "narrower", "wider", id="lesson_58"),
])
def test_pilot_and_58_painted_text_walk(
    course, browser, tmp_path, lesson_id, right_key, wrong_key
):
    lessons, _, _ = course
    lesson = lessons[lesson_id]
    screens = [
        {
            "number": s.number,
            "step": s.step,
            "kind": s.kind,
            "heading": " ".join(s.heading.split()),
            "text": " ".join(s.text.split()),
            "visual_heading": (
                s.kind not in ("question", "check")
                and not (s.mode is not None and s.kind == "instrument")
            ),
        }
        for s in lesson.screens
    ]
    question_num = next(s["number"] for s in screens if s["kind"] == "question")
    result_num = next(s["number"] for s in screens if s["kind"] == "result")
    takeaway_num = next(s["number"] for s in screens if s["kind"] == "takeaway")
    labels = {c["key"]: c["label"] for c in lesson.choices}
    answer_label = labels[lesson.answer[0]]
    verdict = " ".join(lesson.verdict.split())
    concept = " ".join(lesson.concept.split())
    nudge = "No prediction logged — predicting first helps it stick."

    def render_state(mode):
        data = tmp_path / f"walk-{lesson_id}-{mode}"
        app = create_app(
            pack_dir=PACK_DIR,
            data_dir=data,
            probe=lambda: RadioProbe(False, "lsusb", "painted walk"),
            list_devices=lambda: (),
            battery_gauge=NoGauge(),
            power_notice_path=data / "power-notice",
        )
        with TestClient(app) as client:
            if mode == "right":
                r = client.post(
                    f"/api/predict?lesson_id={lesson_id}",
                    data={"prediction": right_key},
                    follow_redirects=False,
                )
                assert r.status_code == 303
            elif mode == "wrong":
                r = client.post(
                    f"/api/predict?lesson_id={lesson_id}",
                    data={"prediction": wrong_key},
                    follow_redirects=False,
                )
                assert r.status_code == 303
            if mode in ("right", "wrong"):
                client.post(
                    f"/api/stage?lesson_id={lesson_id}",
                    data={"stage": lesson.stage_order[0]},
                )
            return client.get(f"/lesson/{lesson_id}").text

    def walk_and_collect(html):
        _ev(browser, f"localStorage.removeItem('sigint101.revealed.{lesson_id}');")
        _open(browser, html, "dark", "normal", hold=True)
        _ev(browser, """
          (() => {
            const fallback = window.fetch;
            window.__heldStage = [];
            window.__stagePosts = [];
            window.__stageAborted = 0;
            window.fetch = (input, opts) => {
              const path = new URL(input.url || input, location.href).pathname;
              const method = opts?.method || input.method || 'GET';
              if (path === '/api/stage' && method === 'POST') {
                window.__stagePosts.push(opts?.body || '');
                const entry = {body: opts?.body || '', aborted: false, resolve: null};
                if (opts?.signal) {
                  opts.signal.addEventListener('abort', () => {
                    entry.aborted = true;
                    window.__stageAborted += 1;
                  });
                }
                return new Promise(resolve => {
                  entry.resolve = () => resolve(new Response(
                    JSON.stringify({recorded: true}),
                    {status: 200, headers: {'Content-Type': 'application/json'}},
                  ));
                  window.__heldStage.push(entry);
                });
              }
              if (path === '/api/spectrum' && method === 'GET') {
                return new Promise(() => {});
              }
              return fallback(input, opts);
            };
          })();
        """)
        return _probe(browser, PAINTED + f"""
          const total = {len(screens)};
          const snaps = [];
          const errors = [];
          // If saved state opened past Screen 1 (e.g. saved predict opens on Question), rewind
          // to Screen 1 first so the forward walk covers every screen 1..N in order.
          while (Number(panel()?.dataset.screen) > 1) {{
            const prevBtn = $('[data-nav="prev"]', panel());
            if (!prevBtn) {{ errors.push('cannot rewind to Screen 1'); break; }}
            const target = Number(panel().dataset.screen) - 1;
            prevBtn.click();
            while (window.__heldStage.length) window.__heldStage.shift().resolve();
            for (let t = 0; t < 10 && Number(panel()?.dataset.screen) !== target; t++) {{
              await frame();
            }}
            await frame();
            if (Number(panel()?.dataset.screen) !== target) {{
              errors.push(`Prev did not reach screen ${{target}}`);
              break;
            }}
          }}
          const rewindPosts = window.__stagePosts;
          window.__stagePosts = [];
          window.__stageAborted = 0;
          snaps.push(paintedSnapshot());
          for (let i = 1; i < total; i++) {{
            const prevStep = panel()?.dataset.stage;
            const nextBtn = $('[data-nav="next"]', panel());
            if (!nextBtn) {{ errors.push(`missing Next at step ${{i}}`); break; }}
            nextBtn.click();
            if (window.__heldStage.length > 1)
              errors.push(`step ${{i}}: held ${{window.__heldStage.length}} replies at once`);
            while (window.__heldStage.length) {{
              const entry = window.__heldStage.shift();
              if (entry.aborted) errors.push(`step ${{i}}: ${{entry.body}} timed out`);
              entry.resolve();
            }}
            for (let t = 0; t < 10 && Number(panel()?.dataset.screen) !== i + 1; t++) {{
              await frame();
            }}
            await frame();
            snaps.push(paintedSnapshot());
          }}
          return {{
            snaps,
            errors,
            posts: window.__stagePosts,
            rewindPosts,
            aborted: window.__stageAborted,
            exposureVisible: $$('[data-exposure-notice]').filter(visible).length,
          }};
        """)

    # Expected forward step transitions for a lesson's screen list.
    expected_forward_posts = [
        f"stage={screens[i]['step']}"
        for i in range(1, len(screens))
        if screens[i]["step"] != screens[i - 1]["step"]
    ]

    for mode in ("skipped", "right", "wrong"):
        res = walk_and_collect(render_state(mode))
        assert not res["errors"], (lesson_id, mode, res["errors"])
        assert res["aborted"] == 0, (lesson_id, mode)
        assert res["exposureVisible"] == 0, (lesson_id, mode)
        assert res["posts"] == expected_forward_posts, (lesson_id, mode, res["posts"])
        # Every mode opens within the first step, so walking back to screen 1 saves nothing.
        assert res["rewindPosts"] == [], (lesson_id, mode, res["rewindPosts"])
        snaps = res["snaps"]
        assert len(snaps) == len(screens), (lesson_id, mode, len(snaps))

        expected_result = (
            f"Your call: {labels[right_key]} · In fact: {answer_label}"
            if mode == "right"
            else (
                f"Your call: {labels[wrong_key]} · In fact: {answer_label}"
                if mode == "wrong"
                else None
            )
        )

        for snap, spec in zip(snaps, screens):
            num = spec["number"]
            painted = snap["text"]
            assert snap["screen"] == num, (lesson_id, mode, snap)
            assert not snap["outside"], (
                f"L{lesson_id} {mode} s{num}: leaked text from another panel: {snap['outside']}"
            )
            if lesson_id == 13 and num <= question_num:
                assert "12,350" not in painted
                if num < question_num:
                    assert not re.search(r"\bB\b", painted)
            if spec["visual_heading"]:
                assert spec["heading"] in painted, (
                    f"L{lesson_id} {mode} s{num}: heading {spec['heading']!r} not painted"
                )
            assert spec["text"] in painted, (
                f"L{lesson_id} {mode} s{num}: full text not painted"
            )
            # Title and copy hold their own words and no others.
            if spec["kind"] in ("question", "check"):
                assert snap["title"] == f"☭ {spec['text']}", (lesson_id, mode, num, snap["title"])
            elif spec["kind"] != "instrument":
                note = nudge if mode == "skipped" else expected_result
                copy = f"{note} {spec['text']}" if num == result_num else spec["text"]
                if spec["step"] == "observe" and mode != "skipped":
                    key = right_key if mode == "right" else wrong_key
                    copy = f"Your call: {labels[key]} {copy}"
                assert snap["title"] == spec["heading"], (lesson_id, mode, num, snap["title"])
                assert snap["copy"] == copy, (lesson_id, mode, num, snap["copy"])
            # Nothing of another screen's text or distinct heading is painted.
            for other in screens:
                if other["number"] == num:
                    continue
                assert other["text"] not in painted, (
                    f"L{lesson_id} {mode} s{num}: painted other screen s{other['number']} text"
                )
                if (
                    other["visual_heading"]
                    and other["heading"] != spec["heading"]
                    and other["heading"].lower() not in spec["text"].lower()
                ):
                    assert other["heading"] not in painted, (
                        f"L{lesson_id} {mode} s{num}: painted other heading {other['heading']!r}"
                    )

            # Before the question is left: answer label and verdict appear nowhere.
            if mode == "skipped" and num < question_num:
                assert answer_label.lower() not in painted.lower(), (
                    f"L{lesson_id} s{num}: answer label {answer_label!r} appeared before question"
                )
                assert verdict.lower() not in painted.lower(), (
                    f"L{lesson_id} s{num}: verdict appeared before question"
                )
                assert "in fact:" not in painted.lower(), (
                    f"L{lesson_id} s{num}: 'In fact:' appeared before question"
                )
            if mode == "skipped" and num == question_num:
                assert verdict.lower() not in painted.lower(), (
                    f"L{lesson_id} s{num}: verdict appeared on question screen"
                )
                assert "in fact:" not in painted.lower(), (
                    f"L{lesson_id} s{num}: 'In fact:' appeared on question screen"
                )
                if lesson_id == 58:
                    assert answer_label.lower() not in snap["nonChipText"].lower(), (
                        f"L58 s{num}: answer label appeared outside choice chips"
                    )

            # Result line or no-prediction note stands once and only on first What happened.
            if num == result_num:
                if mode == "skipped":
                    assert painted.count(nudge) == 1, (lesson_id, mode, num, painted)
                    assert "In fact:" not in painted, (lesson_id, mode, num)
                else:
                    assert painted.count(expected_result) == 1, (
                        f"L{lesson_id} {mode} s{num}: missing {expected_result!r} in {painted!r}"
                    )
                    assert nudge not in painted, (lesson_id, mode, num)
            else:
                assert "In fact:" not in painted, (lesson_id, mode, num)
                assert nudge not in painted, (lesson_id, mode, num)
                if expected_result:
                    assert expected_result not in painted, (lesson_id, mode, num)

            # Takeaway only on its own screen.
            if num == takeaway_num:
                assert painted.count(concept) == 1, (lesson_id, mode, num)
            else:
                assert concept not in painted, (
                    f"L{lesson_id} {mode} s{num}: takeaway leaked onto s{num}"
                )


SAID = """
const said = el => visible(el) ? el.textContent.trim() : null;
"""


def test_lesson_58_refusals_and_failed_saves_in_browser(browser, tmp_path):
    """Learner-side browser proof of check/stage/predict refusals and failed-save notices."""
    import sigint101.app as app_mod

    def make_client(name):
        data = tmp_path / name
        app = create_app(
            pack_dir=PACK_DIR,
            data_dir=data,
            probe=lambda: RadioProbe(False, "lsusb", "browser refusal"),
            list_devices=lambda: (),
            battery_gauge=NoGauge(),
            power_notice_path=data / "power-notice",
        )
        return TestClient(app, raise_server_exceptions=False)

    # 1. Refused check key on a fresh record writes no browser reveal mark and opens Screen 1.
    with make_client("fresh-check-400") as client:
        bad_chk = client.post(
            "/api/check?lesson_id=58",
            data={"choice": "retired-check-key"},
            headers={"accept": "text/html"},
            follow_redirects=False,
        )
        assert bad_chk.status_code == 400
        _ev(browser, "localStorage.removeItem('sigint101.revealed.58');")
        _open(browser, bad_chk.text, "dark", "normal")
        snap = _probe(browser, SAID + """
          const p = panel();
          const mark = $('input[data-reveal-mark]');
          return {
            screen: Number(p?.dataset.screen),
            reached: $('.stage')?.dataset.reached,
            exposed: $('.stage')?.dataset.revealExposed,
            markVal: mark ? mark.value : null,
            stored: localStorage.getItem('sigint101.revealed.58'),
            visibleExposure: $$('[data-exposure-notice]').filter(visible).map(e => e.textContent),
          };
        """)
        assert snap == {
            "screen": 1,
            "reached": "0",
            "exposed": "0",
            "markVal": "",
            "stored": None,
            "visibleExposure": [],
        }, snap
        # Fresh prediction afterwards carrying the page's reveal mark is still scored fresh.
        fresh = client.post(
            "/api/predict?lesson_id=58",
            data={"prediction": "narrower", "exposure_unverified": snap["markVal"]},
            follow_redirects=False,
        )
        assert fresh.status_code == 303
        latest = client.app.state.progress.get_latest_prediction(58)
        assert latest["has_fresh"] is True and latest["after_reveal"] is False

    # 2. Refused /api/stage with unknown prediction opens Screen 5, leaves store clear.
    with make_client("stage-400") as client:
        bad_stage = client.post(
            "/api/stage?lesson_id=58&redirect=1",
            data={"stage": "operate", "prediction": "retired-old-key"},
            headers={"accept": "text/html"},
            follow_redirects=False,
        )
        assert bad_stage.status_code == 400
        _ev(browser, "localStorage.removeItem('sigint101.revealed.58');")
        _open(browser, bad_stage.text, "dark", "normal")
        res = _probe(browser, SAID + """
          const p = panel();
          const st = $('[data-choice-status]', p);
          const before = said(st);
          window.dispatchEvent(new Event('pageshow'));
          const afterPageshow = said(st);
          const stored = localStorage.getItem('sigint101.revealed.58');
          const markVal = $('input[data-reveal-mark]')?.value;
          choose('narrower');
          const afterPick = said(st);
          return {
            screen: Number(p?.dataset.screen),
            before, afterPageshow, afterPick, stored, markVal,
          };
        """)
        assert res["screen"] == 5, res
        assert "no longer offered" in res["before"].lower(), res
        assert res["afterPageshow"] == res["before"], res
        assert "no longer offered" not in res["afterPick"].lower(), res
        assert res["stored"] is None and res["markVal"] == "", res

    # 3. Refused check key when record already reached check opens Screen 18 and clears on pick.
    with make_client("reached-check-400") as client:
        client.post("/api/stage?lesson_id=58", data={"stage": "check"})
        bad_chk2 = client.post(
            "/api/check?lesson_id=58",
            data={"choice": "retired-check-key"},
            headers={"accept": "text/html"},
            follow_redirects=False,
        )
        assert bad_chk2.status_code == 400
        _open(browser, bad_chk2.text, "dark", "normal")
        res = _probe(browser, SAID + """
          const p = panel();
          const st = $('[data-choice-status]', p);
          const before = said(st);
          window.dispatchEvent(new Event('pageshow'));
          const afterPageshow = said(st);
          choose('forty');
          const afterPick = said(st);
          return {screen: Number(p?.dataset.screen), before, afterPageshow, afterPick};
        """)
        assert res["screen"] == 18, res
        assert "no longer offered" in res["before"].lower(), res
        assert res["afterPageshow"] == res["before"], res
        assert "no longer offered" not in res["afterPick"].lower(), res

    # 4. Failed saves keep chosen chip (predict 503) and keep server notice across script load
    # and pageshow on predict and check, answered and not.
    def db_boom(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    def log_boom(*_args, **_kwargs):
        raise OSError("disk full")

    with make_client("failed-saves") as client:
        # 4a. Unanswered predict 503 keeps chosen non-first chip ('same') and notice.
        with patch.object(client.app.state.progress, "record_prediction", side_effect=db_boom):
            r_pred_503 = client.post(
                "/api/predict?lesson_id=58",
                data={"prediction": "same"},
                follow_redirects=False,
            )
        assert r_pred_503.status_code == 503
        _open(browser, r_pred_503.text, "dark", "normal")
        s4a = _probe(browser, SAID + """
          const p = panel();
          window.dispatchEvent(new Event('pageshow'));
          return {
            screen: Number(p?.dataset.screen),
            checked: $('input[name="prediction"]:checked', p)?.value,
            disabled: $('.btn-commit', p)?.disabled,
            status: said($('[data-choice-status]', p)),
          };
        """)
        assert s4a["screen"] == 5 and s4a["checked"] == "same" and s4a["disabled"] is False, s4a
        assert "Saved progress unavailable" in s4a["status"], s4a

        # 4b. Answered predict 500 (event log write failure, exposure_unverified=0) keeps notice.
        with patch.object(app_mod, "log_event", side_effect=log_boom):
            r_pred_500 = client.post(
                "/api/predict?lesson_id=58",
                data={"prediction": "narrower"},
                follow_redirects=False,
            )
        assert r_pred_500.status_code == 500
        _open(browser, r_pred_500.text, "dark", "normal")
        s4b = _probe(browser, SAID + """
          const p = panel();
          window.dispatchEvent(new Event('pageshow'));
          return {
            screen: Number(p?.dataset.screen),
            committed: $('form', p)?.dataset.committedChoice,
            otherForm: $$('[data-choice-status]').filter(el => !p.contains(el))
              .map(el => el.textContent.trim()),
            status: said($('[data-choice-status]', p)),
          };
        """)
        assert s4b["screen"] == 5 and s4b["committed"] == "narrower", s4b
        assert "event log could not be written" in s4b["status"], s4b
        assert s4b["otherForm"] == ["Choose one answer"], s4b

        # 4c. Unanswered check 503 keeps notice.
        with patch.object(client.app.state.progress, "record_check", side_effect=db_boom):
            r_chk_503 = client.post(
                "/api/check?lesson_id=58",
                data={"choice": "forty"},
                follow_redirects=False,
            )
        assert r_chk_503.status_code == 503
        _open(browser, r_chk_503.text, "dark", "normal")
        s4c = _probe(browser, SAID + """
          const p = panel();
          window.dispatchEvent(new Event('pageshow'));
          return {
            screen: Number(p?.dataset.screen),
            status: said($('[data-choice-status]', p)),
          };
        """)
        assert s4c["screen"] == 18 and "Answer not saved — try again" in s4c["status"], s4c

        # 4d. Answered check 500 (event log write failure, exposure_unverified=0) keeps notice.
        with patch.object(app_mod, "log_event", side_effect=log_boom):
            r_chk_500 = client.post(
                "/api/check?lesson_id=58",
                data={"choice": "forty"},
                follow_redirects=False,
            )
        assert r_chk_500.status_code == 500
        _open(browser, r_chk_500.text, "dark", "normal")
        s4d = _probe(browser, SAID + """
          const p = panel();
          window.dispatchEvent(new Event('pageshow'));
          return {
            screen: Number(p?.dataset.screen),
            committed: $('form', p)?.dataset.committedChoice,
            otherForm: $$('[data-choice-status]').filter(el => !p.contains(el))
              .map(el => el.textContent.trim()),
            status: said($('[data-choice-status]', p)),
          };
        """)
        assert s4d["screen"] == 18 and s4d["committed"] == "forty", s4d
        assert "event log could not be written" in s4d["status"], s4d
        assert s4d["otherForm"] == ["First call stays on record"], s4d


def test_platform_layout_render_measure_walks_lesson_58_by_screen_number(course, browser):
    import re
    import sys

    render_dir = str(Path(__file__).resolve().parents[1] / "tools" / "render")
    if render_dir not in sys.path:
        sys.path.insert(0, render_dir)
    import render_platform_layout

    _, pages, (source, recall) = course
    docs = render_platform_layout._build_course_docs()
    m58_entry = next(entry for entry in docs["lessons"] if entry["id"] == 58)
    m58_expected = [item for item in docs["expectedStages"] if item.startswith("58:")]
    assert len(m58_expected) == 18, m58_expected

    def run_measure(walk_html):
        payload = {
            "lessons": [{**m58_entry, "walk": walk_html}],
            "expectedStages": m58_expected,
            "recall": {
                "sourceId": source.id,
                "choices": len(source.check["choices"]),
                "html": recall,
            },
            "outcomes": render_platform_layout.OUTCOMES,
        }
        _open(browser, pages[10]["fsk-try"], "dark", "normal")
        return _ev(
            browser,
            f"window.__platformDocs = {json.dumps(payload)};\n"
            f"{render_platform_layout.MEASURE}\n"
            "measurePlatformLayout('dark');",
            wait=True,
        )

    intact = run_measure(m58_entry["walk"])
    assert render_platform_layout._check_measures("dark", intact), intact

    stripped_walk = re.sub(
        r'<section[^>]*data-screen="10"[^>]*>.*?</section>',
        "",
        m58_entry["walk"],
        count=1,
        flags=re.S,
    )
    assert stripped_walk != m58_entry["walk"]
    broken = run_measure(stripped_walk)
    assert broken["missingStages"], broken
    assert not render_platform_layout._check_measures("dark", broken), broken


INSTRUMENT_CONTROLS_HELPERS = r"""
var px = value => Number(value.toFixed(2));
var pixels = box => box.map(px).join(',');

function installHeldApi(holdStage = false) {
  const fallback = window.fetch;
  const held = {stage: [], spectrum: [], tune: [], gain: [], restart: [], ppm: [], prov: []};
  window.__heldApi = held;
  window.__failStageSave = false;
  window.fetch = (input, opts) => {
    const url = new URL(input.url || input, location.href);
    const path = url.pathname;
    const method = (opts?.method || input.method || 'GET').toUpperCase();
    const enqueue = (bucket) => new Promise(resolve => {
      held[bucket].push({
        url: url.pathname + url.search,
        body: opts?.body || null,
        answer(status, payload) {
          resolve(new Response(JSON.stringify(payload), {
            status,
            headers: {'Content-Type': 'application/json'},
          }));
        },
      });
    });
    if (holdStage && path === "/api/stage") return enqueue("stage");
    if (path === '/api/spectrum' && method === 'GET') return enqueue('spectrum');
    if (path === '/api/tune' && method === 'POST') return enqueue('tune');
    if (path === '/api/gain' && method === 'POST') return enqueue('gain');
    if (path === '/api/spectrum/restart' && method === 'POST') return enqueue('restart');
    if (path === '/api/ppm/measure' && method === 'POST') return enqueue('ppm');
    if (path === '/api/provenance' && method === 'GET') return enqueue('prov');
    if (path === '/api/stage' && method === 'POST' && window.__failStageSave) {
      return Promise.resolve(new Response(JSON.stringify({ok: false}), {
        status: 503,
        headers: {'Content-Type': 'application/json'},
      }));
    }
    return fallback(input, opts);
  };
}

async function waitForBucket(name, count = 1) {
  const deadline = performance.now() + 6500;
  while ((window.__heldApi[name]?.length || 0) < count && performance.now() < deadline) {
    await frame();
  }
  return window.__heldApi[name]?.length || 0;
}

async function answerNext(name, status, payload) {
  await waitForBucket(name, 1);
  const item = window.__heldApi[name].shift();
  if (!item) return null;
  item.answer(status, payload);
  await frame();
  await frame();
  return item;
}

function emptyRgb(canvas) {
  const colour = getComputedStyle(canvas).getPropertyValue('--wf-bg').trim() || '#05080b';
  const probe = document.createElement('canvas');
  probe.width = 1;
  probe.height = 1;
  const ctx = probe.getContext('2d');
  ctx.fillStyle = colour;
  ctx.fillRect(0, 0, 1, 1);
  return [...ctx.getImageData(0, 0, 1, 1).data.slice(0, 3)];
}

function countNonBgPixels(canvas, rows = 4) {
  const bg = emptyRgb(canvas);
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  const height = Math.min(rows, canvas.height);
  const data = ctx.getImageData(0, 0, canvas.width, height).data;
  let diff = 0;
  for (let i = 0; i < data.length; i += 4) {
    if (Math.abs(data[i] - bg[0]) > 2 ||
        Math.abs(data[i + 1] - bg[1]) > 2 ||
        Math.abs(data[i + 2] - bg[2]) > 2) {
      diff++;
    }
  }
  return diff;
}

function tapCenter(el, out, label) {
  const box = rect(el);
  const cx = (box[0] + box[2]) / 2, cy = (box[1] + box[3]) / 2;
  const hit = document.elementFromPoint(cx, cy);
  if (!el.contains(hit)) {
    out.push(`${label}: centre (${px(cx)},${px(cy)}) hit ${hit?.tagName}.${hit?.className}`);
  }
  el.dispatchEvent(
    new MouseEvent('click', {bubbles: true, cancelable: true, clientX: cx, clientY: cy})
  );
}

function checkNoScrollExcept(p, allowReasonScroll = false) {
  const errors = [];
  if (doc()[0] !== 800 || doc()[1] !== 480) {
    errors.push(`document size ${doc().join('x')}, expected 800x480`);
  }
  if (p.scrollHeight > p.clientHeight + 1 || p.scrollWidth > p.clientWidth + 1) {
    errors.push(`panel scrolls: ${p.scrollWidth}x${p.scrollHeight} > ` +
                `${p.clientWidth}x${p.clientHeight}`);
  }
  const inst = $('.instrument', p);
  if (inst && (inst.scrollHeight > inst.clientHeight + 1 ||
               inst.scrollWidth > inst.clientWidth + 1)) {
    errors.push(`.instrument scrolls: ${inst.scrollWidth}x${inst.scrollHeight} > ` +
                `${inst.clientWidth}x${inst.clientHeight}`);
  }
  for (const el of $$('*', p)) {
    if (!visible(el) || el.matches('.sr-only, .sr-only *, canvas, svg, svg *')) continue;
    const cs = getComputedStyle(el);
    if (!['auto', 'scroll'].includes(cs.overflowY)) continue;
    const scrolls = el.scrollHeight > el.clientHeight + 1;
    if (el.matches('[data-wf-reason]')) {
      if (allowReasonScroll && !scrolls) errors.push('long reason did not scroll');
      if (!allowReasonScroll && scrolls) errors.push('short reason unexpectedly scrolled');
    } else if (scrolls) {
      errors.push(`unexpected vertical scroll on ${el.tagName}.${el.className}: ` +
                  `${el.scrollHeight}/${el.clientHeight}`);
    }
  }
  return errors;
}

function checkPaintedBox(name, el, container,
                         {minW = 0, minH = 0, checkText = true, hit = false} = {}) {
  const errors = [];
  if (!visible(el)) return [`${name}: not visible`];
  const box = rect(el);
  if (minW && w(box) < minW - 0.5) {
    errors.push(`${name}: width ${px(w(box))}px < ${minW}px`);
  }
  if (minH && h(box) < minH - 0.5) {
    errors.push(`${name}: height ${px(h(box))}px < ${minH}px`);
  }
  if (container && !inside(box, container)) {
    errors.push(`${name}: [${pixels(box)}] spills outside [${pixels(container)}]`);
  }
  if (hit) {
    const info = part(el);
    if (!info?.hit || !info.fits) {
      errors.push(`${name}: not hittable (${JSON.stringify(info)})`);
    }
  }
  if (checkText && el.textContent.trim()) {
    const cs = getComputedStyle(el);
    const clipX = ['hidden', 'clip'].includes(cs.overflowX);
    const clipY = ['hidden', 'clip'].includes(cs.overflowY);
    if ((clipX && el.scrollWidth > el.clientWidth + 1) ||
        (clipY && el.scrollHeight > el.clientHeight + 1)) {
      errors.push(`${name}: text clipped (${el.scrollWidth}x${el.scrollHeight} > ` +
                  `${el.clientWidth}x${el.clientHeight})`);
    }
    const ownInner = clientBox(el);
    const lines = lineRects(el);
    if (!lines.length) {
      errors.push(`${name}: no painted text lines`);
    } else if (lines.some(l => !inside(l.box, ownInner) || !unclipped(l.el, l.box))) {
      errors.push(`${name}: painted text clipped outside box`);
    }
  }
  return errors;
}

function checkNoPairOverlap(namedBoxes) {
  const errors = [];
  for (let i = 0; i < namedBoxes.length; i++) {
    for (let j = i + 1; j < namedBoxes.length; j++) {
      if (overlaps(namedBoxes[i][1], namedBoxes[j][1])) {
        errors.push(`${namedBoxes[i][0]} overlaps ${namedBoxes[j][0]}`);
      }
    }
  }
  return errors;
}
"""


def _fixture_sweep_rows(name):
    """Parse real rtl_power fixture rows from tests/fixtures/rtl_power/."""
    from sigint101.spectrum import merge_chunks, parse_line

    path = Path(__file__).resolve().parent / "fixtures" / "rtl_power" / name
    by_ts = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        chunk = parse_line(line)
        if chunk is not None:
            by_ts.setdefault(chunk.ts, []).append(chunk)
    return [merge_chunks(chunks).as_dict() for chunks in by_ts.values()]


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_02_every_screen_and_controls_states_fit_800x480(
    course, browser, theme, a1_route_responses,
):
    from tests.test_strongest_stations import STATION_LABELS, _spectrum_reply

    lessons, pages, _ = course
    m2 = lessons[2]
    assert len(m2.screens) == 17, f"expected 17 screens on lesson 2, got {len(m2.screens)}"
    unplugged, _, stalled, _, _ = a1_route_responses
    long_reason = " ".join(
        f"Receiver check step {i}: confirm the USB cable is seated and no other program holds it."
        for i in range(1, 16)
    )
    adsb_row = _fixture_sweep_rows("adsb-1089-1091-31k.csv")[0]
    fm_rows = _fixture_sweep_rows("fm-88-108-125k.csv")
    long_sweep = {
        "freq_low": int(adsb_row["freq_low"]),
        "freq_high": int(adsb_row["freq_high"]),
        "center": int((adsb_row["freq_low"] + adsb_row["freq_high"]) // 2),
        "bin_size": int(adsb_row["freq_step"]),
    }
    live_cmd = "rtl_power -f 1089M:1091M:31250 -i 1 -g 44.5 -d 0 /tmp/sweep.csv"
    live_body = {
        **long_sweep,
        "available": True,
        "command": live_cmd,
        "gain": 44.5,
        "stale": None,
        "rows": [adsb_row],
    }
    three_stations_body = {
        **_spectrum_reply("three"),
        "command": "rtl_power -f 100M:102M:25k -i 1 -g 40.2 -d 0 /tmp/sweep.csv",
        "gain": 40.2,
    }
    fm_body = {
        "freq_low": int(fm_rows[0]["freq_low"]),
        "freq_high": int(fm_rows[0]["freq_high"]),
        "center": int((fm_rows[0]["freq_low"] + fm_rows[0]["freq_high"]) // 2),
        "bin_size": int(fm_rows[0]["freq_step"]),
        "available": True,
        "command": "rtl_power -f 88M:108M:125k -i 1 -g 40.2 -d 0 /tmp/sweep.csv",
        "gain": 40.2,
        "stale": None,
        "rows": [fm_rows[0]],
    }
    waiting_body = {**live_body, "rows": [], "stale": "waiting"}
    stalled_body = {
        **stalled.json(),
        **long_sweep,
        "gain": 44.5,
        "rows": [adsb_row],
    }

    errors = []

    # 1. Walk every screen of lesson 2 (committed state so observe-call is visible too) and
    #    verify non-instrument screens never scroll, clip or shrink keys below 72x72 px.
    for variant_name, html in (("walk", pages[2]["walk"]), ("committed", pages[2]["committed"])):
        _open(browser, html, theme, "normal")
        _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
        await_poll = _probe(
            browser,
            INSTRUMENT_CONTROLS_HELPERS + f"""
            const got = await answerNext('spectrum', 200, {json.dumps(live_body)});
            return !!got;
            """,
        )
        assert await_poll, f"lesson 2 did not poll /api/spectrum ({variant_name}, {theme})"

        screen_errors = _probe(
            browser,
            INSTRUMENT_CONTROLS_HELPERS + """
            const panels = $$('.stage-panel');
            const out = [];
            for (const target of panels) {
              panels.forEach(p => { p.hidden = (p !== target); });
              await frame();
              await frame();
              const num = Number(target.dataset.screen);
              const tag = `s${num}:${target.dataset.stage}`;
              for (const err of checkNoScrollExcept(target, false)) {
                out.push(`${tag}: ${err}`);
              }
              const pBox = clientBox(target);
              for (const btn of $$('button', target).filter(visible)) {
                if (btn.matches('[data-command]')) continue;
                for (const err of checkPaintedBox(
                  `${tag} key ${btn.textContent.trim()}`, btn, pBox,
                  {minW: 72, minH: 72, hit: true}
                )) out.push(err);
              }
              if (target.matches('.stage-panel--demo-waterfall')) {
                const row = $('.instrument__row', target);
                const rowBox = rect(row);
                if (Math.abs(w(rowBox) - 764) > 2 || Math.abs(h(rowBox) - 276) > 2) {
                  out.push(`${tag}: picture row ${px(w(rowBox))}x${px(h(rowBox))} != 764x276`);
                }
                const canvas = $('canvas.waterfall', target);
                if (canvas?.hasAttribute('data-tune')) {
                  out.push(`${tag}: picture canvas must not carry data-tune`);
                }
                const meter = $('[data-gain-meter]', target);
                for (const err of checkPaintedBox(`${tag} gain-meter`, meter, pBox,
                                                  {checkText: false})) out.push(err);
              }
              if (target.matches('.stage-panel--controls')) {
                const wrap = $('.waterfall-wrap', target);
                const wrapH = h(rect(wrap));
                if (wrapH < 150 - 0.5) {
                  out.push(`${tag}: waterfall height ${px(wrapH)}px < 150px`);
                }
              }
            }
            return out;
            """,
        )
        errors.extend(f"2:{variant_name}:{theme}: {e}" for e in screen_errors)

    # 2. Exercise demo picture (s6), try controls (s8), and observe controls (s13 with committed
    #    call) across all required states with held replies (zero polling races).
    state_cases = (
        ("demo-pic", pages[2]["walk"], 6, False),
        ("try-controls", pages[2]["walk"], 8, True),
        ("observe-controls", pages[2]["committed"], 13, True),
    )
    for label, html, screen_num, is_controls in state_cases:
        _open(browser, html, theme, "normal")
        _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
        res = _probe(
            browser,
            A1_LINES + INSTRUMENT_CONTROLS_HELPERS + f"""
            const screenNum = {screen_num};
            const isControls = {json.dumps(is_controls)};
            const stationLabels = {json.dumps(STATION_LABELS)};
            const threeStations = {json.dumps(three_stations_body)};
            const fmBody = {json.dumps(fm_body)};
            const panels = $$('.stage-panel');
            const target = panels.find(p => Number(p.dataset.screen) === screenNum);
            if (!target) return [`missing screen ${{screenNum}}`];
            panels.forEach(p => {{ p.hidden = (p !== target); }});
            await frame();

            const out = [];
            const pBox = clientBox(target);
            const wrap = $('.waterfall-wrap', target);
            const canvas = $('canvas.waterfall', wrap);
            const badge = $('.badge', wrap);
            const reason = $('[data-wf-reason]', wrap);
            const restart = $('[data-wf-restart]', wrap);
            const cmd = $('[data-command]', wrap);
            const cue = $('.stage-foot__cue', target);
            const foot = $('.stage-foot', target);
            const restingCue = cue?.textContent.trim() || '';

            const checkCommon = (state, allowReasonScroll = false, hasTopNotice = false) => {{
              for (const err of checkNoScrollExcept(target, allowReasonScroll)) {{
                out.push(`${{state}}: ${{err}}`);
              }}
              const wfH = h(rect(wrap));
              const minWf = isControls ? (hasTopNotice ? 110 : 150) : (hasTopNotice ? 220 : 270);
              if (wfH < minWf - 0.5) {{
                out.push(`${{state}}: waterfall ${{px(wfH)}}px < ${{minWf}}px`);
              }}
              const wrapInner = clientBox(wrap);
              const items = [];
              for (const [name, el, checkText] of [
                ['badge', badge, true], ['cmd', cmd, false], ['restart', restart, true],
                ['reason', reason, !allowReasonScroll], ['axis', $('.waterfall__axis', wrap), true],
              ]) {{
                if (!visible(el)) continue;
                const box = rect(el);
                if (!inside(box, wrapInner)) out.push(`${{state}}: ${{name}} outside waterfall`);
                if (checkText && el.textContent.trim() && !textFits(el, false)) {{
                  out.push(`${{state}}: ${{name}} text clipped`);
                }}
                items.push([name, box]);
              }}
              for (const err of checkNoPairOverlap(items)) out.push(`${{state}}: ${{err}}`);
              for (const btn of $$('button', target).filter(visible)) {{
                if (btn.matches('[data-command]')) continue;
                for (const err of checkPaintedBox(
                  `${{state}} key ${{btn.textContent.trim()}}`, btn, pBox,
                  {{minW: 72, minH: 72, hit: true}}
                )) out.push(err);
              }}
            }};

            // (a) No radio — short reason
            await answerNext('spectrum', {unplugged.status_code}, {json.dumps(unplugged.json())});
            if (badge.textContent.trim().toUpperCase() !== 'NO RADIO') {{
              out.push(`no-radio-short: badge ${{badge.textContent.trim()}}`);
            }}
            checkCommon('no-radio-short', false);

            // (b) No radio — long reason (only reason scrolls; page keys show and work; cue hides)
            await answerNext('spectrum', 503, {{
              available: false, cause: 'no_radio', reason: {json.dumps(long_reason)},
            }});
            checkCommon('no-radio-long', true);
            const up = $('[data-page-key="up"]', target);
            const down = $('[data-page-key="down"]', target);
            if (!visible(up) || !visible(down)) out.push('no-radio-long: page keys hidden');
            if (visible(cue)) out.push('no-radio-long: cue visible beside page keys');
            const beforeTop = reason.scrollTop;
            tapCenter(down, out, 'no-radio-long down');
            await frame();
            if (!(reason.scrollTop > beforeTop)) {{
              out.push('no-radio-long: Page down did not scroll');
            }}
            tapCenter(up, out, 'no-radio-long up');
            await frame();

            // (c) Waiting
            await answerNext('spectrum', 200, {json.dumps(waiting_body)});
            if (badge.textContent.trim().toUpperCase() !== 'WAITING') {{
              out.push(`waiting: badge ${{badge.textContent.trim()}}`);
            }}
            if (!visible(cue) || cue.textContent.trim() !== restingCue) {{
              out.push(`waiting: expected resting cue, got ${{cue?.textContent.trim()}}`);
            }}
            const emptyNote = $('[data-gain-empty]', target);
            if (!visible(emptyNote) || !emptyNote.textContent.toLowerCase().includes('waiting')) {{
              out.push(`waiting: meter missing waiting state (${{emptyNote?.textContent.trim()}})`);
            }}
            checkCommon('waiting', false);

            // (d) Live — fixture sweep row painted on canvas, PEAK/FLOOR/SNR label + value painted
            await answerNext('spectrum', 200, {json.dumps(live_body)});
            if (!badge.textContent.trim().toUpperCase().startsWith('LIVE')) {{
              out.push(`live: badge ${{badge.textContent.trim()}}`);
            }}
            checkCommon('live', false);
            if (!visible(cue) || cue.textContent.trim() !== restingCue) {{
              out.push(`live: expected resting cue, got ${{cue?.textContent.trim()}}`);
            }}
            if (countNonBgPixels(canvas, 4) === 0) {{
              out.push('live: waterfall canvas has no painted sweep row');
            }}
            const gainVal = $('[data-gain-value]', target);
            if (!visible(gainVal) || gainVal.textContent.trim() !== '44.5 dB') {{
              out.push(`live: gain value ${{gainVal?.textContent.trim()}}`);
            }}
            for (const [n, sel, expectedText] of [
              ['gain-val', '[data-gain-value]', null],
              ['peak-label', '[data-gain-peak] .gain-meter__tag', 'PEAK'],
              ['peak-val', '[data-gain-peak-v]', null],
              ['floor-label', '[data-gain-floor] .gain-meter__tag', 'FLOOR'],
              ['floor-val', '[data-gain-floor-v]', null],
              ['snr-label', '[data-gain-reading] .gain-meter__gap-label', 'SNR'],
              ['snr-val', '[data-gain-gap-v]', null],
            ]) {{
              const el = $(sel, target);
              for (const err of checkPaintedBox(`live ${{n}}`, el, pBox)) out.push(err);
              if (expectedText && el?.textContent.trim() !== expectedText) {{
                const got = el?.textContent.trim();
                out.push(`live ${{n}}: expected ${{expectedText}}, got ${{got}}`);
              }}
            }}
            // Also verify Unicode minus "−100.0 dB" fits whole without clipping.
            const peakV = $('[data-gain-peak-v]', target);
            const floorV = $('[data-gain-floor-v]', target);
            const origPeak = peakV.textContent, origFloor = floorV.textContent;
            peakV.textContent = '−100.0 dB';
            floorV.textContent = '−100.0 dB';
            await frame();
            for (const err of checkPaintedBox('live unicode-peak', peakV, pBox)) out.push(err);
            for (const err of checkPaintedBox('live unicode-floor', floorV, pBox)) out.push(err);
            peakV.textContent = origPeak;
            floorV.textContent = origFloor;
            await frame();

            if (isControls) {{
              const freqEl = $('[data-freq]', target);
              const freqTxt = freqEl?.textContent.replace(/\\s+/g, '').trim();
              if (!visible(freqEl) || freqTxt !== '1090.000MHz' ||
                  freqEl.getAttribute('data-tuned-hz') !== '1090000000') {{
                out.push(`live: confirmed freq ${{freqTxt}}`);
              }}
              for (const err of checkPaintedBox('live dial-freq', freqEl, pBox)) out.push(err);

              // Gain stepper: accepted then refused by tapping real -/+ Gain keys.
              const gainDown = $('[data-gain-step="-1"]', target);
              const gainUp = $('[data-gain-step="1"]', target);
              tapCenter(gainDown, out, 'gain-accept down');
              const gainOkReq = await answerNext('gain', 200, {{set: true, gain: 40.2}});
              if (!gainOkReq) out.push('gain-accept: /api/gain was not sent');
              if (gainVal.textContent.trim() !== '40.2 dB' ||
                  gainVal.classList.contains('gain-meter__value--pending')) {{
                out.push(`gain-accept: value ${{gainVal.textContent.trim()}}`);
              }}
              if (cue.textContent.trim() !== restingCue) {{
                out.push(`gain-accept: cue changed to ${{cue.textContent.trim()}}`);
              }}

              tapCenter(gainUp, out, 'gain-refuse up');
              const gainBadReq = await answerNext('gain', 503, {{
                set: false, reason: 'tuner busy',
              }});
              if (!gainBadReq) out.push('gain-refuse: /api/gain was not sent');
              if (gainVal.textContent.trim() !== '40.2 dB' ||
                  gainVal.classList.contains('gain-meter__value--pending')) {{
                out.push(`gain-refuse: value ${{gainVal.textContent.trim()}}`);
              }}
              if (!visible(cue) || cue.textContent.trim() !== 'gain not set: tuner busy') {{
                const got = cue?.textContent.trim();
                out.push(`gain-refuse: expected 'gain not set: tuner busy', got ${{got}}`);
              }}
              for (const err of checkPaintedBox('gain-refuse cue', cue, clientBox(foot))) {{
                out.push(err);
              }}
              checkCommon('gain-refuse', false);

              // Refused gain stays across a subsequent spectrum poll, then clears on Gain tap.
              await answerNext('spectrum', 200, threeStations);
              if (cue.textContent.trim() !== 'gain not set: tuner busy') {{
                out.push(`gain-refuse-after-poll: caption ${{cue.textContent.trim()}}`);
              }}
              tapCenter(gainDown, out, 'gain-clear down');
              await frame();
              if (cue.textContent.trim() !== restingCue) {{
                out.push(`gain-clear-on-gain: caption did not clear: ${{cue.textContent.trim()}}`);
              }}
              await answerNext('gain', 503, {{set: false, reason: 'tuner locked'}});
              if (cue.textContent.trim() !== 'gain not set: tuner locked') {{
                out.push(`gain-refuse-2: caption ${{cue.textContent.trim()}}`);
              }}

              // Next tap on Freq also clears refused gain caption (and exercises tuning).
              tapCenter($('[data-tune-step="1"]', target), out, 'tune-step +1');
              await frame();
              if (!visible(cue) || !cue.textContent.toLowerCase().includes('tuning to')) {{
                out.push(`tuning: caption missing 'tuning to': ${{cue?.textContent.trim()}}`);
              }}
              for (const err of checkPaintedBox('tuning cue', cue, clientBox(foot))) out.push(err);
              checkCommon('tuning', false);

              // Hold an in-flight old-span spectrum poll while /api/tune confirms a new span.
              await waitForBucket('spectrum', 1);
              const latePoll = window.__heldApi.spectrum.shift();
              const command = $('[data-command]', target);
              const barSnr = () => $('.readout--snr');
              if (!visible(command)) out.push('live: the command is not shown');
              if (!visible(barSnr())) out.push('live: the bar shows no SNR');
              const tuneReq = await answerNext('tune', 200, {{
                ok: true, low: 100_100_000, high: 102_100_000,
                bin_size: 25_000, center: 101_100_000,
              }});
              if (!tuneReq) out.push('tuning: /api/tune was not sent');
              if (freqEl.textContent.replace(/\\s+/g, '').trim() !== '101.100MHz' ||
                  freqEl.getAttribute('data-tuned-hz') !== '101100000') {{
                out.push(`tuning: confirmed freq did not update: ${{freqEl.textContent.trim()}}`);
              }}
              if (cue.textContent.trim() !== restingCue) {{
                out.push(`tuning: cue did not reset: ${{cue.textContent.trim()}}`);
              }}
              // Immediately after confirmed retune: canvas empty, new axis, badge WAITING,
              // PEAK/FLOOR/SNR hidden/empty.
              if (countNonBgPixels(canvas, canvas.height) !== 0) {{
                out.push('retune-reset: old sweep rows still painted on canvas');
              }}
              const axisLabels = $$('.waterfall__axis span', wrap).map(el => el.textContent.trim());
              if (axisLabels.join('|') !== '100.1 MHz|101.1 MHz|102.1 MHz') {{
                out.push(`retune-reset: axis ${{axisLabels.join('|')}}`);
              }}
              if (badge.textContent.trim().toUpperCase() !== 'WAITING') {{
                out.push(`retune-reset: badge ${{badge.textContent.trim()}}`);
              }}
              for (const [n, sel] of [
                ['peak', '[data-gain-peak]'], ['floor', '[data-gain-floor]'],
                ['snr', '[data-gain-reading]'],
              ]) {{
                if (visible($(sel, target))) out.push(`retune-reset: ${{n}} still visible`);
              }}

              if (visible(command)) out.push('retune-reset: the old command still shown');
              if (visible(barSnr())) out.push('retune-reset: the bar still shows the old SNR');

              // Late reply for the old span draws nothing.
              latePoll.answer(200, threeStations);
              await frame();
              await frame();
              if (countNonBgPixels(canvas, canvas.height) !== 0) {{
                out.push('retune-late: late old-span reply painted on canvas');
              }}
              if (badge.textContent.trim().toUpperCase() !== 'WAITING') {{
                out.push(`retune-late: badge changed to ${{badge.textContent.trim()}}`);
              }}

              // Tap on the empty waterfall counts by the confirmed new span (25% -> 100.600 MHz).
              const cBox = rect(canvas);
              const tapX = cBox[0] + w(cBox) * 0.25;
              const tapY = (cBox[1] + cBox[3]) / 2;
              canvas.dispatchEvent(new MouseEvent('click', {{
                bubbles: true, clientX: tapX, clientY: tapY,
              }}));
              const canvasTune = await answerNext('tune', 200, {{
                ok: true, low: 99_600_000, high: 101_600_000,
                bin_size: 25_000, center: 100_600_000,
              }});
              const canvasBody = canvasTune ? JSON.parse(canvasTune.body) : null;
              if (!canvasBody || Math.abs(canvasBody.center - 100_600_000) > 10_000) {{
                out.push(`retune-tap: expected ~100600000, got ${{canvasBody?.center}}`);
              }}

              // A retune away from a stalled sweep: its command and its Restart key go with it.
              await answerNext('spectrum', 200, {{
                ...threeStations, freq_low: 99_600_000, freq_high: 101_600_000,
                center: 100_600_000, stale: 'stalled', rows: [],
              }});
              const restart = $('[data-wf-restart]', wrap);
              if (!visible(restart)) out.push('stalled: Restart sweep is not shown');
              tapCenter($('[data-tune-step="1"]', target), out, 'tune-step from stalled');
              const fromStalled = await answerNext('tune', 200, {{
                ok: true, low: 100_600_000, high: 102_600_000,
                bin_size: 25_000, center: 101_600_000,
              }});
              if (!fromStalled) out.push('stalled: /api/tune was not sent');
              if (visible(restart)) out.push('retune-reset: Restart sweep still shown');
              if (badge.textContent.trim().toUpperCase() !== 'WAITING') {{
                out.push(`retune-reset: badge from stalled ${{badge.textContent.trim()}}`);
              }}

              // Stations sheet: 3 measured stations, covers waterfall + controls-row (no key
              // under it can be tapped), tap one station and tune to it.
              await answerNext('spectrum', 200, threeStations);
              if (countNonBgPixels(canvas, 4) === 0) {{
                out.push('stations-setup: 3-station sweep did not paint canvas');
              }}
              const openStations = $('[data-stations-open]', target);
              const controlsRow = $('.controls-row', target);
              tapCenter(openStations, out, 'stations open');
              await frame();
              const sheet = $('[data-stations-sheet]', target);
              if (!visible(sheet) || visible(wrap) || visible(controlsRow)) {{
                out.push('stations: sheet did not cover waterfall and controls row');
              }}
              for (const under of [
                $('[data-tune-step="-1"]', target), $('[data-tune-step="1"]', target),
                openStations, gainDown, gainUp,
              ]) {{
                if (visible(under)) {{
                  const txt = under.textContent.trim();
                  out.push(`stations: key under sheet still visible (${{txt}})`);
                }}
              }}
              const stationBtns = $$('button.stations__row', sheet).filter(visible);
              const gotStations = stationBtns.map(b => b.textContent.trim());
              if (stationBtns.length !== 3 ||
                  gotStations.join('|') !== stationLabels.join('|')) {{
                out.push(`stations: expected 3 measured stations, got ${{gotStations}}`);
              }}
              for (const sBtn of stationBtns) {{
                for (const err of checkPaintedBox(
                  `station ${{sBtn.textContent.trim()}}`, sBtn, pBox,
                  {{minW: 72, minH: 72, hit: true}}
                )) out.push(err);
              }}
              // Tap the second measured station (100.400 MHz) and confirm it tunes.
              tapCenter(stationBtns[1], out, 'station pick');
              await frame();
              if (visible(sheet) || !visible(wrap) || !visible(controlsRow)) {{
                out.push('stations: picking a station did not close sheet and show instrument');
              }}
              const pickTune = await answerNext('tune', 200, {{
                ok: true, low: 99_400_000, high: 101_400_000,
                bin_size: 25_000, center: 100_400_000,
              }});
              const pickBody = pickTune ? JSON.parse(pickTune.body) : null;
              if (!pickBody || pickBody.center !== 100_400_000) {{
                out.push(`stations: expected tune to 100400000, got ${{pickBody?.center}}`);
              }}
              if (freqEl.getAttribute('data-tuned-hz') !== '100400000') {{
                const tuned = freqEl.getAttribute('data-tuned-hz');
                out.push(`stations: dial did not tune to 100400000 (${{tuned}})`);
              }}

              // Leaving via Prev closes the open station sheet; returning shows the instrument
              // and next opening lists the stations measured then.
              await answerNext('spectrum', 200, threeStations);
              tapCenter(openStations, out, 'stations reopen before prev');
              await frame();
              if (!visible(sheet)) out.push('stations-nav: sheet did not open');
              tapCenter($('[data-nav="prev"]', target), out, 'stations nav prev');
              await frame();
              if (sheet.hidden !== true ||
                  openStations.getAttribute('aria-expanded') !== 'false') {{
                out.push('stations-nav: Prev did not close the open station sheet');
              }}
              await answerNext('spectrum', 200, fmBody);
              tapCenter($('[data-nav="next"]', panel()), out, 'stations return next');
              await frame();
              if (panel() !== target) {{
                out.push('stations-nav: Next did not return to controls screen');
              }}
              if (visible(sheet) || !visible(wrap) || !visible(controlsRow)) {{
                out.push('stations-nav: returning did not show instrument with sheet closed');
              }}
              tapCenter(openStations, out, 'stations open after fm poll');
              await frame();
              const nextLabels = $$('button.stations__row', sheet).filter(visible)
                .map(b => b.textContent.trim());
              if (!nextLabels.length || nextLabels.some(l => stationLabels.includes(l))) {{
                out.push(`stations-nav: next opening stale (${{nextLabels}})`);
              }}
              // Leaving via Next also closes the open station sheet.
              tapCenter($('[data-nav="next"]', target), out, 'stations nav next');
              await frame();
              if (sheet.hidden !== true ||
                  openStations.getAttribute('aria-expanded') !== 'false') {{
                out.push('stations-nav: Next did not close the open station sheet');
              }}
              tapCenter($('[data-nav="prev"]', panel()), out, 'stations return prev');
              await frame();
              if (panel() !== target || visible(sheet) || !visible(wrap)) {{
                out.push('stations-nav: Prev back did not show instrument with sheet closed');
              }}

              // (f) Refused tune — tap - Freq, answer 400, verify "refused" visible whole.
              tapCenter($('[data-tune-step="-1"]', target), out, 'refused-tune -1');
              await answerNext('tune', 400, {{reason: 'refused by bench'}});
              if (!visible(cue) || !cue.textContent.toLowerCase().includes('refused')) {{
                out.push(`refused: caption missing 'refused': ${{cue?.textContent.trim()}}`);
              }}
              for (const err of checkPaintedBox('refused cue', cue, clientBox(foot))) out.push(err);
              checkCommon('refused', false);
            }}

            // (g) Stalled — Restart sweep visible (>= 72x72px, hittable), axis clear.
            await answerNext('spectrum', 200, {json.dumps(stalled_body)});
            if (badge.textContent.trim().toUpperCase() !== 'STALLED') {{
              out.push(`stalled: badge ${{badge.textContent.trim()}}`);
            }}
            if (!visible(restart)) out.push('stalled: Restart sweep hidden');
            checkCommon('stalled', false);

            // Refused restart stands until next poll, then clears on the first poll after tap.
            if (isControls) {{
              tapCenter(restart, out, 'stalled restart');
              await answerNext('restart', 503, {{reason: 'refused while busy'}});
              if (!cue.textContent.toLowerCase().includes('refused while busy')) {{
                out.push(`stalled-refused: caption ${{cue.textContent.trim()}}`);
              }}
              await answerNext('spectrum', 200, {json.dumps(stalled_body)});
              if (cue.textContent.toLowerCase().includes('refused while busy') ||
                  cue.textContent.toLowerCase().includes('not restarted')) {{
                out.push('stalled-refused: refusal did not clear on next poll');
              }}
            }}

            return out;
            """,
        )
        errors.extend(f"2:{label}:{theme}: {e}" for e in res)

    # 3. Observe controls with unscored notice on top (both client-side failed stage save past
    #    Predict and server-rendered notice alongside a locked call): waterfall >= 110 px, no
    #    scroll, nothing cut.
    from tests.test_templates import _console

    _open(browser, pages[2]["predict"], theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    notice_res = _probe(
        browser,
        A1_LINES + INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(live_body)});
        window.__failStageSave = true;
        const out = [];
        for (const num of [11, 12, 13]) {{
          tapCenter($('[data-nav="next"]', panel()), out, 'next');
          for (let i = 0; i < 15 && Number(panel()?.dataset.screen) !== num; i++) await frame();
          if (Number(panel()?.dataset.screen) !== num) return [`did not reach s${{num}}`];
        }}
        await frame();
        const target = panel();
        const pBox = clientBox(target);
        const notice = $('[data-exposure-notice]', target);
        for (const err of checkPaintedBox('unscored-notice', notice, pBox)) out.push(err);
        if (!notice?.textContent.includes('unscored')) {{
          out.push(`unscored-notice text: ${{notice?.textContent.trim()}}`);
        }}
        const wfH = h(rect($('.waterfall-wrap', target)));
        if (wfH < 110 - 0.5) out.push(`notice waterfall ${{px(wfH)}}px < 110px`);
        for (const err of checkNoScrollExcept(target, false)) out.push(`notice: ${{err}}`);
        for (const btn of $$('button', target).filter(visible)) {{
          if (btn.matches('[data-command]')) continue;
          for (const err of checkPaintedBox(
            `notice key ${{btn.textContent.trim()}}`, btn, pBox,
            {{minW: 72, minH: 72, hit: true}}
          )) out.push(err);
        }}
        return out;
        """,
    )
    errors.extend(f"2:observe-notice:{theme}: {e}" for e in notice_res)

    locked_notice_html = _console(
        lesson=m2, current_stage="observe", open_screen=13,
        predict_choices=m2.choices, prediction_committed=True, committed_choice="rises",
        progress_notice=SAVED_NOTICE,
    )
    _open(browser, locked_notice_html, theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    locked_notice_res = _probe(
        browser,
        A1_LINES + INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(live_body)});
        const target = panel();
        const out = [];
        const pBox = clientBox(target);
        const call = $('.observe-call', target);
        const notice = $('[data-exposure-notice]', target);
        for (const err of checkPaintedBox('observe-call', call, pBox)) out.push(err);
        for (const err of checkPaintedBox('locked-notice', notice, pBox)) out.push(err);
        const wfH = h(rect($('.waterfall-wrap', target)));
        if (wfH < 110 - 0.5) out.push(`notice+call waterfall ${{px(wfH)}}px < 110px`);
        for (const err of checkNoScrollExcept(target, false)) out.push(`notice+call: ${{err}}`);
        for (const btn of $$('button', target).filter(visible)) {{
          if (btn.matches('[data-command]')) continue;
          for (const err of checkPaintedBox(
            `notice+call key ${{btn.textContent.trim()}}`, btn, pBox,
            {{minW: 72, minH: 72, hit: true}}
          )) out.push(err);
        }}
        return out;
        """,
    )
    errors.extend(f"2:observe-locked-notice:{theme}: {e}" for e in locked_notice_res)

    # 4. On a legacy lesson (lesson 6 Try), leaving with Prev/Next also closes the station sheet.
    _open(browser, pages[6]["walk"], theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    legacy_res = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(three_stations_body)});
        await seek('try');
        const out = [];
        const tryPanel = panel();
        const openBtn = $('[data-stations-open]', tryPanel);
        const sheet = $('[data-stations-sheet]', tryPanel);
        tapCenter(openBtn, out, 'legacy stations open');
        await frame();
        if (!visible(sheet)) out.push('legacy: station sheet did not open');
        tapCenter($('[data-nav="prev"]', tryPanel), out, 'legacy prev');
        await frame();
        if (sheet.hidden !== true || openBtn.getAttribute('aria-expanded') !== 'false') {{
          out.push('legacy: Prev did not close station sheet');
        }}
        tapCenter($('[data-nav="next"]', panel()), out, 'legacy return next');
        await frame();
        if (visible(sheet) || !visible($('.waterfall-wrap', tryPanel))) {{
          out.push('legacy: returning did not show instrument with sheet closed');
        }}
        return out;
        """,
    )
    errors.extend(f"6:legacy-stations:{theme}: {e}" for e in legacy_res)

    _report_errors(errors)


@pytest.mark.parametrize("theme", THEMES)
def test_controls_screen_without_panel_and_with_ppm_or_provenance_fit_800x480(
    browser, theme,
):
    from sigint101.lessons import parse_lesson
    from tests.test_templates import _console

    base = {
        "id": 92,
        "slug": "synthetic-controls-fit",
        "title": "Synthetic Controls",
        "type": "intro",
        "concept": "Synthetic test.",
        "hardware": ["rtl-sdr"],
        "stages": {
            "frame": "Frame.",
            "demo": "Demo.",
            "try": "Try.",
            "predict": "Which?",
            "observe": "Observe.",
            "explain": "Explain.",
        },
        "choices": [{"key": "a", "label": "Alpha choice"}, {"key": "b", "label": "Beta choice"}],
    }
    adsb_row = _fixture_sweep_rows("adsb-1089-1091-31k.csv")[0]
    sweep = {
        "freq_low": int(adsb_row["freq_low"]),
        "freq_high": int(adsb_row["freq_high"]),
        "center": int((adsb_row["freq_low"] + adsb_row["freq_high"]) // 2),
        "bin_size": int(adsb_row["freq_step"]),
    }
    live_body = {
        **sweep,
        "available": True,
        "command": "rtl_power -f 1089M:1091M:31250 -i 1",
        "gain": 49.6,
        "stale": None,
        "rows": [adsb_row],
    }
    errors = []

    # 1. No panel: waterfall must be >= 190 px on both try and observe (with committed call).
    plain_lesson = parse_lesson({
        **base,
        "panels": [],
        "cues": {
            "try": {"controls": "Tap a stripe and read the dial."},
            "observe": {"controls": "Check the third stripe."},
        },
    })
    plain_html = _console(
        lesson=plain_lesson, current_stage="try", predict_choices=plain_lesson.choices,
        prediction_committed=True, committed_choice="a",
    )
    _open(browser, plain_html, theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    plain_res = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(live_body)});
        const out = [];
        for (const target of $$('.stage-panel--controls')) {{
          $$('.stage-panel').forEach(p => {{ p.hidden = (p !== target); }});
          await frame();
          const tag = `plain:${{target.dataset.stage}}`;
          for (const err of checkNoScrollExcept(target, false)) out.push(`${{tag}}: ${{err}}`);
          const wfH = h(rect($('.waterfall-wrap', target)));
          if (wfH < 190 - 0.5) out.push(`${{tag}}: waterfall ${{px(wfH)}}px < 190px`);
          const pBox = clientBox(target);
          for (const err of checkPaintedBox(`${{tag}} freq`, $('[data-freq]', target), pBox)) {{
            out.push(err);
          }}
          for (const btn of $$('button', target).filter(visible)) {{
            if (btn.matches('[data-command]')) continue;
            for (const err of checkPaintedBox(
              `${{tag}} key ${{btn.textContent.trim()}}`, btn, pBox,
              {{minW: 72, minH: 72, hit: true}}
            )) out.push(err);
          }}
        }}
        return out;
        """,
    )
    errors.extend(f"no-panel:{theme}: {e}" for e in plain_res)

    # 2. PPM panel: picture screen has values only (no Measure ppm), controls screen has painted
    #    Measure key (>=72x72), signed+valued result, waterfall >= 150px (and >= 110px w/ notice).
    ppm_lesson = parse_lesson({
        **base,
        "id": 93,
        "panels": ["ppm"],
        "cues": {
            "demo": {"picture": "Read the clock panel."},
            "try": {"controls": "Tune strong, then tap Measure ppm."},
            "observe": {"controls": "Compare clock error on a strong signal."},
        },
    })
    ppm_html = _console(
        lesson=ppm_lesson, current_stage="try", predict_choices=ppm_lesson.choices,
        prediction_committed=True, committed_choice="a",
    )
    _open(browser, ppm_html, theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    ppm_res = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(live_body)});
        const out = [];

        // Picture screen: values only, no Measure ppm button.
        const pic = $('.stage-panel--demo-waterfall');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== pic); }});
        await frame();
        const picBox = clientBox(pic);
        if ($('[data-ppm-measure]', pic)) out.push('ppm-pic: Measure ppm button must be absent');
        if ($('[data-prov-capture]', pic)) out.push('ppm-pic: Capture button must be absent');
        if ($('[data-gain-step]', pic)) out.push('ppm-pic: gain keys must be absent');
        for (const err of checkNoScrollExcept(pic, false)) out.push(`ppm-pic: ${{err}}`);
        for (const err of checkPaintedBox('ppm-pic result', $('[data-ppm-result]', pic), picBox)) {{
          out.push(err);
        }}

        // Controls screens (try without call, observe with locked call).
        for (const target of $$('.stage-panel--controls')) {{
          $$('.stage-panel').forEach(p => {{ p.hidden = (p !== target); }});
          await frame();
          const tag = `ppm:${{target.dataset.stage}}`;
          const pBox = clientBox(target);
          const wfH = h(rect($('.waterfall-wrap', target)));
          if (wfH < 150 - 0.5) out.push(`${{tag}}: waterfall ${{px(wfH)}}px < 150px`);
          for (const btn of $$('button', target).filter(visible)) {{
            if (btn.matches('[data-command]')) continue;
            for (const err of checkPaintedBox(
              `${{tag}} key ${{btn.textContent.trim()}}`, btn, pBox,
              {{minW: 72, minH: 72, hit: true}}
            )) out.push(err);
          }}
        }}

        const target = $('.stage-panel--controls[data-stage="try"]');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== target); }});
        await frame();
        const pBox = clientBox(target);
        const measureBtn = $('[data-ppm-measure]', target);
        for (const err of checkPaintedBox(
          'ppm Measure key', measureBtn, pBox, {{minW: 72, minH: 72, hit: true}}
        )) out.push(err);

        tapCenter(measureBtn, out, 'ppm measure +');
        const req1 = await answerNext('ppm', 200, {{
          ppm: 12.3, pilot_ratio_db: 24.5, resolution_ppm: 1.2,
        }});
        if (!req1 || !req1.url.includes('hz=1090000000')) {{
          out.push(`ppm measured wrong hz: ${{req1?.url}}`);
        }}
        const resultEl = $('[data-ppm-result]', target);
        const detailEl = $('[data-ppm-detail]', target);
        if (resultEl.textContent.trim() !== '+12.3 ppm') {{
          out.push(`ppm ok result must carry sign and value: got ${{resultEl.textContent.trim()}}`);
        }}
        for (const err of checkPaintedBox('ppm ok result', resultEl, pBox)) out.push(err);
        for (const err of checkPaintedBox('ppm ok detail', detailEl, pBox)) out.push(err);
        if (detailEl.scrollHeight > detailEl.clientHeight + 1) {{
          out.push(`ppm ok detail scrolls ${{detailEl.scrollHeight}}/${{detailEl.clientHeight}}`);
        }}

        tapCenter(measureBtn, out, 'ppm measure -');
        await answerNext('ppm', 200, {{
          ppm: -4.5, pilot_ratio_db: 21.0, resolution_ppm: 1.2,
        }});
        if (resultEl.textContent.trim() !== '-4.5 ppm') {{
          const got = resultEl.textContent.trim();
          out.push(`ppm neg result must carry sign and value: got ${{got}}`);
        }}
        for (const err of checkPaintedBox('ppm neg result', resultEl, pBox)) out.push(err);

        tapCenter(measureBtn, out, 'ppm measure refusal');
        await answerNext('ppm', 200, {{
          ppm: null,
          reason: 'no clear 19 kHz pilot: 2.1 dB above its shoulders. Mono or too weak.',
        }});
        for (const err of checkPaintedBox('ppm refusal result', resultEl, pBox)) out.push(err);
        for (const err of checkPaintedBox('ppm refusal detail', detailEl, pBox)) out.push(err);
        if (detailEl.scrollHeight > detailEl.clientHeight + 1) {{
          out.push(
            `ppm refusal detail scrolls ${{detailEl.scrollHeight}}/${{detailEl.clientHeight}}`
          );
        }}
        for (const err of checkNoScrollExcept(target, false)) out.push(err);

        // The longest ordinary refusal, beside the learner's locked call.
        const observe = $('.stage-panel--controls[data-stage="observe"]');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== observe); }});
        await frame();
        tapCenter($('[data-ppm-measure]', observe), out, 'ppm measure stalled');
        await answerNext('ppm', 200, {{
          ppm: null,
          reason: 'rtl_fm stalled after 1.2 s of the 8 s capture and was stopped' +
            ' — a stall is not a measurement',
        }});
        const stalledDetail = $('[data-ppm-detail]', observe);
        if (!visible($('.observe-call', observe))) out.push('ppm stalled: no locked call shown');
        for (const err of checkPaintedBox(
          'ppm stalled detail', stalledDetail, clientBox(observe)
        )) out.push(err);
        if (!stalledDetail.textContent.includes('a stall is not a measurement') ||
            stalledDetail.scrollHeight > stalledDetail.clientHeight + 1) {{
          out.push(`ppm stalled detail is cut: ${{stalledDetail.textContent.trim()}}`);
        }}
        const stalledH = h(rect($('.waterfall-wrap', observe)));
        if (stalledH < 110 - 0.5) out.push(`ppm stalled: waterfall ${{px(stalledH)}}px < 110px`);
        for (const err of checkNoScrollExcept(observe, false)) out.push(`ppm stalled: ${{err}}`);
        return out;
        """,
    )
    errors.extend(f"ppm:{theme}: {e}" for e in ppm_res)

    # 3. Provenance panel: picture screen has values only (no Capture baseline), controls screen
    #    has waterfall >= 150 px (both try and observe with locked call), keys >= 72x72.
    prov_lesson = parse_lesson({
        **base,
        "id": 94,
        "panels": ["provenance"],
        "cues": {
            "demo": {"picture": "Read the provenance values."},
            "try": {"controls": "Capture a baseline, then check REF."},
            "observe": {"controls": "Check REF against the baseline."},
        },
    })
    prov_html = _console(
        lesson=prov_lesson, current_stage="try", predict_choices=prov_lesson.choices,
        prediction_committed=True, committed_choice="a",
    )
    _open(browser, prov_html, theme, "normal")
    _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")
    prov_res = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + f"""
        await answerNext('spectrum', 200, {json.dumps(live_body)});
        await answerNext('prov', 200, {{
          provenance: {{ref_db: -100.0, gain: 49.6, soc_temp_c: 65, throttled: {{ok: true}}}},
          baseline: {{has_baseline: true, baseline_ref_db: -100.0, degraded: false}},
        }});
        const out = [];

        // Picture screen: values only, no Capture baseline button, live values still populated.
        const pic = $('.stage-panel--demo-waterfall');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== pic); }});
        await frame();
        const picBox = clientBox(pic);
        if ($('[data-prov-capture]', pic)) out.push('prov-pic: Capture baseline must be absent');
        if ($('[data-ppm-measure]', pic)) out.push('prov-pic: Measure ppm must be absent');
        if ($('[data-gain-step]', pic)) out.push('prov-pic: gain keys must be absent');
        for (const err of checkNoScrollExcept(pic, false)) out.push(`prov-pic: ${{err}}`);
        for (const [name, sel] of [
          ['verdict', '[data-prov-verdict]'], ['ref', '.prov__ref'], ['meta', '.prov__meta'],
        ]) {{
          for (const err of checkPaintedBox(`prov-pic ${{name}}`, $(sel, pic), picBox)) {{
            out.push(err);
          }}
        }}
        const picRef = $('[data-prov-ref]', pic)?.textContent.trim();
        if (picRef !== '-100.0 dB') {{
          out.push(`prov-pic: live ref not populated (${{picRef}})`);
        }}

        for (const target of $$('.stage-panel--controls')) {{
          $$('.stage-panel').forEach(p => {{ p.hidden = (p !== target); }});
          await frame();
          const tag = `prov:${{target.dataset.stage}}`;
          const pBox = clientBox(target);
          const wfH = h(rect($('.waterfall-wrap', target)));
          if (wfH < 150 - 0.5) out.push(`${{tag}}: waterfall ${{px(wfH)}}px < 150px`);
          for (const err of checkNoScrollExcept(target, false)) out.push(`${{tag}}: ${{err}}`);
          for (const [name, sel] of [
            ['verdict', '[data-prov-verdict]'], ['ref', '.prov__ref'], ['meta', '.prov__meta'],
          ]) {{
            for (const err of checkPaintedBox(`${{tag}} ${{name}}`, $(sel, target), pBox)) {{
              out.push(err);
            }}
          }}
          for (const btn of $$('button', target).filter(visible)) {{
            if (btn.matches('[data-command]')) continue;
            for (const err of checkPaintedBox(
              `${{tag}} key ${{btn.textContent.trim()}}`, btn, pBox,
              {{minW: 72, minH: 72, hit: true}}
            )) out.push(err);
          }}
        }}
        return out;
        """,
    )
    errors.extend(f"prov:{theme}: {e}" for e in prov_res)

    _report_errors(errors)


def test_platform_layout_render_measure_walks_lesson_2_by_screen_number(course, browser):
    import re
    import sys

    render_dir = str(Path(__file__).resolve().parents[1] / "tools" / "render")
    if render_dir not in sys.path:
        sys.path.insert(0, render_dir)
    import render_platform_layout

    _, pages, (source, recall) = course
    docs = render_platform_layout._build_course_docs()
    m2_entry = next(entry for entry in docs["lessons"] if entry["id"] == 2)
    m2_expected = [item for item in docs["expectedStages"] if item.startswith("2:")]
    assert m2_expected == [
        "2:s1:frame",
        "2:s2:frame",
        "2:s3:frame",
        "2:s4:frame",
        "2:s5:demo",
        "2:s6:demo",
        "2:s7:try",
        "2:s8:try",
        "2:s9:predict",
        "2:s10:predict",
        "2:s11:observe",
        "2:s12:observe",
        "2:s13:observe",
        "2:s14:explain",
        "2:s15:explain",
        "2:s16:explain",
        "2:s17:check",
    ], m2_expected

    def run_measure(walk_html):
        payload = {
            "lessons": [{**m2_entry, "walk": walk_html}],
            "expectedStages": m2_expected,
            "recall": {
                "sourceId": source.id,
                "choices": len(source.check["choices"]),
                "html": recall,
            },
            "outcomes": render_platform_layout.OUTCOMES,
        }
        _open(browser, pages[10]["fsk-try"], "dark", "normal")
        return _ev(
            browser,
            f"window.__platformDocs = {json.dumps(payload)};\n"
            f"{render_platform_layout.MEASURE}\n"
            "measurePlatformLayout('dark');",
            wait=True,
        )

    intact = run_measure(m2_entry["walk"])
    assert render_platform_layout._check_measures("dark", intact), intact

    stripped_walk = re.sub(
        r'<section[^>]*data-screen="8"[^>]*>.*?</section>',
        "",
        m2_entry["walk"],
        count=1,
        flags=re.S,
    )
    assert stripped_walk != m2_entry["walk"]
    broken = run_measure(stripped_walk)
    assert "2:s8:try" in broken["missingStages"], broken
    assert not render_platform_layout._check_measures("dark", broken), broken


@pytest.mark.parametrize("theme", THEMES)
def test_status_bar_hides_unintroduced_readouts_and_keeps_settings_across_screens(
    course, browser, theme
):
    from sigint101.lessons import parse_lesson
    from tests.test_templates import _console

    _, pages, _ = course
    sweep = {
        "freq_low": 99_600_000, "freq_high": 101_600_000,
        "center": 100_600_000, "bin_size": 25_000,
    }
    rounding_row_1 = {
        **sweep, "freq_step": 25_000, "ts": "1",
        "dbm": [-11.86, 16.36], "floor_db": -11.86, "peak_db": 16.36, "snr_db": 28.22,
    }
    rounding_row_2 = {
        **sweep, "freq_step": 25_000, "ts": "2",
        "dbm": [-11.86, 16.86], "floor_db": -11.86, "peak_db": 16.86, "snr_db": 28.72,
    }
    body_1 = {
        **sweep, "available": True, "command": "rtl_power -f 99.6M:101.6M:25k -i 1",
        "gain": 28.0, "stale": None, "rows": [rounding_row_1],
    }
    body_2 = {**body_1, "rows": [rounding_row_1, rounding_row_2]}

    errors = []

    def open_with_held_hw(html):
        # Hold /api/hardware from page load (before status-bar.js runs its initial poll) so
        # the test answers the first poll deterministically with zero 5 s timer wait.
        hw_hook = (
            "<script>(function(){const fb=window.fetch;window.__hwHeld=[];"
            "window.fetch=(i,o)=>{const p=new URL(i.url||i,location.href).pathname;"
            "if(p==='/api/hardware')return new Promise(r=>window.__hwHeld.push("
            "(st,b)=>r(new Response(JSON.stringify(b),{status:st,"
            "headers:{'Content-Type':'application/json'}}))));return fb(i,o);};})();</script>"
        )
        _open(browser, html.replace("<head>", "<head>" + hw_hook, 1), theme, "normal")
        _ev(browser, f"(() => {{ {DOM}\n{INSTRUMENT_CONTROLS_HELPERS}\ninstallHeldApi(); }})();")

    answer_hw = """
        const answerHw = async (status, payload) => {
          while (!window.__hwHeld.length) await frame();
          window.__hwHeld.shift()(status, payload);
          await frame();
          await frame();
        };
    """

    # 1. Lesson 1 (screen lesson, pos 1): PPM and SNR are hidden in the bar, while /api/hardware
    #    still polls and updates RADIO.
    open_with_held_hw(pages[1]["walk"])
    _seek(browser, "demo", 4)
    l1_errs = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + answer_hw + f"""
        const out = [];
        await answerHw(200, {{state: 'present', ppm: 14.2}});
        await answerNext('spectrum', 200, {json.dumps(body_1)});
        const radio = $('[data-status-radio]');
        const ppm = $('[data-status-ppm]');
        const snr = $('.readout--snr');
        if (!visible(radio) || radio.textContent.trim() !== 'RADIO') {{
          out.push(`l1: RADIO did not update (${{radio?.textContent.trim()}})`);
        }}
        if (!ppm) out.push('l1: [data-status-ppm] removed from DOM');
        else if (visible(ppm)) out.push('l1: PPM readout is visible on lesson 1');
        if (visible(snr)) out.push(`l1: SNR readout is visible on lesson 1 (${{snr.textContent}})`);
        return out;
        """,
    )
    errors.extend(f"l1:{theme}: {e}" for e in l1_errs)

    # 2. Lesson 2 (screen lesson, pos 2): PPM stays hidden while RADIO polls, SNR is visible and
    #    matches shown PEAK - shown FLOOR on both meter and bar, and settings stay across screens.
    open_with_held_hw(pages[2]["walk"])
    _seek(browser, "demo", 1)
    l2_errs = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + answer_hw + f"""
        const out = [];
        await answerHw(200, {{state: 'present', ppm: 14.2}});
        await answerNext('spectrum', 200, {json.dumps(body_1)});
        const radio = $('[data-status-radio]');
        const ppm = $('[data-status-ppm]');
        const snr = $('.readout--snr');
        if (!visible(radio) || radio.textContent.trim() !== 'RADIO') {{
          out.push(`l2: RADIO did not update (${{radio?.textContent.trim()}})`);
        }}
        if (!ppm) out.push('l2: [data-status-ppm] removed from DOM');
        else if (visible(ppm)) out.push('l2: PPM readout is visible on lesson 2');
        if (!visible(snr) || snr.textContent.trim() !== 'SNR 28.3 dB') {{
          out.push(`l2 sweep 1: expected bar 'SNR 28.3 dB', got ${{snr?.textContent.trim()}}`);
        }}
        const pic = panel();
        const peak1 = $('[data-gain-peak-v]', pic).textContent.trim();
        const floor1 = $('[data-gain-floor-v]', pic).textContent.trim();
        const gap1 = $('[data-gain-gap-v]', pic).textContent.trim();
        if (peak1 !== '16.4 dB' || floor1 !== '-11.9 dB' || gap1 !== '28.3 dB') {{
          out.push(`l2 sweep 1 meter: ${{peak1}} / ${{floor1}} / ${{gap1}}`);
        }}

        // Second sweep eases peak to 16.46 -> 16.5; meter and bar both show 28.4 dB.
        await answerNext('spectrum', 200, {json.dumps(body_2)});
        const peak2 = $('[data-gain-peak-v]', pic).textContent.trim();
        const floor2 = $('[data-gain-floor-v]', pic).textContent.trim();
        const gap2 = $('[data-gain-gap-v]', pic).textContent.trim();
        if (peak2 !== '16.5 dB' || floor2 !== '-11.9 dB' || gap2 !== '28.4 dB') {{
          out.push(`l2 sweep 2 meter: ${{peak2}} / ${{floor2}} / ${{gap2}}`);
        }}
        const snr2 = $('.readout--snr');
        if (!visible(snr2) || snr2.textContent.trim() !== 'SNR 28.4 dB') {{
          out.push(`l2 sweep 2: expected bar 'SNR 28.4 dB', got ${{snr2?.textContent.trim()}}`);
        }}

        // Set gain and frequency on try controls; verify observe controls and demo picture keep
        // them without scrolling .instrument.
        const tryCtrl = $('.stage-panel--controls[data-stage="try"]');
        const obsCtrl = $('.stage-panel--controls[data-stage="observe"]');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== tryCtrl); }});
        await frame();
        tapCenter($('[data-gain-step="1"]', tryCtrl), out, 'l2 try gain +');
        await answerNext('gain', 200, {{set: true, gain: 33.8}});
        tapCenter($('[data-tune-step="1"]', tryCtrl), out, 'l2 try freq +');
        await answerNext('tune', 200, {{
          ok: true, low: 99_700_000, high: 101_700_000, bin_size: 25_000, center: 100_700_000,
        }});
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== obsCtrl); }});
        await frame();
        const obsGain = $('[data-gain-value]', obsCtrl).textContent.trim();
        const obsFreq = $('[data-freq]', obsCtrl).getAttribute('data-tuned-hz');
        const picGain = $('[data-gain-value]', pic).textContent.trim();
        if (obsGain !== '33.8 dB' || picGain !== '33.8 dB') {{
          out.push(`l2 gain stay: obs=${{obsGain}}, pic=${{picGain}}`);
        }}
        if (obsFreq !== '100700000') {{
          out.push(`l2 freq stay: obs=${{obsFreq}}`);
        }}
        for (const err of checkNoScrollExcept(obsCtrl, false)) out.push(`l2 obs: ${{err}}`);
        return out;
        """,
    )
    errors.extend(f"l2:{theme}: {e}" for e in l2_errs)

    # 3. PPM result on a multi-screen controls lesson (id 4, pos 4 >= 4): PPM is visible in the bar,
    #    and measuring on try reaches demo picture and observe controls alike.
    ppm_lesson = parse_lesson({
        "id": 4,
        "slug": "ppm-stay",
        "title": "Clock Error",
        "concept": "Every clock drifts.",
        "type": "intro",
        "hardware": ["rtl-sdr"],
        "panels": ["ppm"],
        "stages": {
            "frame": "## Setup\nRead the clock.",
            "demo": "## Watch\nWatch the clock.",
            "try": "## Try\nMeasure once.",
            "predict": "Does it drift?",
            "observe": "## Check\nCheck again.",
            "explain": "## Why\nCrystals drift.\n\n## Takeaway\nMeasure it.",
        },
        "cues": {
            "demo": {"picture": "Read the clock panel."},
            "try": {"controls": "Tune strong, then tap Measure ppm."},
            "observe": {"controls": "Compare clock error on a strong signal."},
        },
        "choices": [{"key": "a", "label": "Yes"}, {"key": "b", "label": "No"}],
    })
    ppm_html = _console(
        lesson=ppm_lesson, current_stage="try", predict_choices=ppm_lesson.choices,
        prediction_committed=True, committed_choice="a",
        bar_hide_ppm=False, bar_hide_snr=False,
    )
    open_with_held_hw(ppm_html)
    ppm_errs = _probe(
        browser,
        INSTRUMENT_CONTROLS_HELPERS + answer_hw + f"""
        const out = [];
        await answerHw(200, {{state: 'present', ppm: 12.3}});
        await answerNext('spectrum', 200, {json.dumps(body_1)});
        if (!visible($('[data-status-ppm]'))) out.push('l4: PPM readout not visible in bar');
        const tryCtrl = $('.stage-panel--controls[data-stage="try"]');
        const pic = $('.stage-panel--demo-waterfall');
        const obsCtrl = $('.stage-panel--controls[data-stage="observe"]');
        $$('.stage-panel').forEach(p => {{ p.hidden = (p !== tryCtrl); }});
        await frame();
        tapCenter($('[data-ppm-measure]', tryCtrl), out, 'l4 ppm measure');
        await answerNext('ppm', 200, {{
          ppm: 12.3, pilot_ratio_db: 24.5, resolution_ppm: 1.2,
        }});
        for (const [label, target] of [['pic', pic], ['obs', obsCtrl]]) {{
          $$('.stage-panel').forEach(p => {{ p.hidden = (p !== target); }});
          await frame();
          const res = $('[data-ppm-result]', target);
          const det = $('[data-ppm-detail]', target);
          if (res.textContent.trim() !== '+12.3 ppm') {{
            out.push(`l4 ${{label}}: expected '+12.3 ppm', got ${{res.textContent.trim()}}`);
          }}
          if (!det.textContent.includes('pilot 24.5 dB')) {{
            out.push(`l4 ${{label}}: detail missing pilot (${{det.textContent.trim()}})`);
          }}
          for (const err of checkPaintedBox(`l4 ${{label}} res`, res, clientBox(target))) {{
            out.push(err);
          }}
          for (const err of checkNoScrollExcept(target, false)) out.push(`l4 ${{label}}: ${{err}}`);
        }}
        return out;
        """,
    )
    errors.extend(f"l4:{theme}: {e}" for e in ppm_errs)
    assert not errors, "\n" + "\n".join(errors)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("lid", [1, 2, 3, 4, 13, 57, 58])
def test_pilot_painted_walk_in_receiver_states(course, browser, theme, lid, a1_route_responses):
    lessons, pages, _ = course
    unplugged, missing, stalled, _, _ = a1_route_responses
    row = _fixture_sweep_rows("fm-88-108-125k.csv")[0]
    live = dict(available=True, freq_low=row["freq_low"], freq_high=row["freq_high"],
                center=(row["freq_low"] + row["freq_high"]) // 2, bin_size=row["freq_step"],
                rows=[row], command="rtl_power -f 88M:108M:125k -i 1", gain=40.2, stale=None)
    for badge, status, body in (
        ("LIVE", 200, live),
        ("WAITING", 200, dict(live, rows=[], stale="waiting",
                              freq_low=162275000, freq_high=162675000, center=162475000)),
        ("RESUMING", 200, dict(live, stale="resuming")),
        ("RESTARTING", 200, dict(live, stale="restarting")),
        ("UNAVAILABLE", 503, dict(available=False, reason="Receiver unavailable.")),
        ("STOPPED", 503, dict(available=False, cause="stopped", reason="Sweep stopped.")),
        ("STALLED", stalled.status_code, stalled.json()),
        ("NO RADIO", unplugged.status_code, unplugged.json()),
        ("TOOL MISSING", missing.status_code, missing.json()),
    ):
        _open(browser, pages[lid]["walk"], theme, "normal", hold=True)
        screens = lessons[lid].screens
        result = _probe(browser, PAINTED + INSTRUMENT_CONTROLS_HELPERS + f"""
          const out = [], snaps = [];
          if ({lid} !== 13 && !await answerNext('spectrum', {status}, {json.dumps(body)}))
            out.push("no spectrum poll");
          if ({lid} === 3) await answerNext('prov', 200, {{
            provenance: {{ref_hz:106500000, ref_db:-100, gain:49.6, soc_temp_c:65}},
            baseline: {{has_baseline:true, baseline_ref_db:-100, degraded:false}},
          }});
          const steps = {json.dumps(_panel_order(lessons[lid]))};
          for (let i = 0; i < steps.length; i++) {{
            if (i) {{
              tapCenter($('[data-nav="next"]', panel()), out, 'Next');
              if (steps[i] !== steps[i-1]) {{
                const save = await answerNext('stage', 200, {{recorded: true}});
                if (!save || save.body !== 'stage=' + steps[i]) out.push('wrong stage save');
              }}
              await frame();
            }}
            const p = panel(), num = activeScreen();
            if (num !== i+1) {{ out.push('stuck at ' + num); break; }}
            for (const err of checkNoScrollExcept(p, false)) out.push(num + ': ' + err);
            for (const el of $$('button, label', p).filter(visible)) {{
              for (const err of checkPaintedBox(el.tagName, el, clientBox(p),
                     {{hit:true, checkText: !el.matches('[data-command]')}}))
                out.push(num + ': ' + err);
            }}
            const snap = paintedSnapshot();
            if (snap.outside.length) out.push(num + ': leaked ' + snap.outside);
            if ({lid} !== 13 && p.matches('.stage-panel--instrument') &&
                !snap.text.toUpperCase().includes({json.dumps(badge)}))
              out.push(num + ': ' + snap.text);
            const cue = $('.stage-foot__cue', p);
            if (visible(cue)) {{
              out.push(...checkPaintedBox('cue', cue, clientBox(p)));
              if (new Set(lineRects(cue).map(l => Math.round(l.box[1]))).size > 2)
                out.push('long cue ' + num);
            }}
            const wrap = $('.stage-panel--demo-waterfall .waterfall-wrap', p);
            if (visible(wrap)) {{
              const canvas = rect($('canvas', wrap)), axis = rect($('.waterfall__axis', wrap));
              const band = [canvas[0], canvas[3], canvas[2], axis[1]];
              const badge = $('.badge', wrap), cmd = $('[data-command]', wrap);
              out.push(...checkPaintedBox('badge', badge, band));
              if (visible(cmd)) {{
                out.push(...checkPaintedBox('strip', cmd, band, {{hit:true, checkText:false}}));
                if (overlaps(rect(cmd), rect(badge))) out.push('strip covers badge');
                tapCenter(cmd, out, 'open command');
                await frame();
                out.push(...checkPaintedBox('command', cmd, clientBox(wrap), {{hit:true}}));
                if (cmd.scrollHeight > cmd.clientHeight + 1) out.push('command scrolls');
                tapCenter(cmd, out, 'close command');
                await frame();
              }} else if ({json.dumps(badge)} === 'LIVE') out.push('missing command');
              const reason = $('[data-wf-reason]', wrap);
              if (visible(reason) && overlaps(rect(reason), rect(badge)))
                out.push('reason overlap');
            }}
            const ref = $('.prov__ref', p);
            if (visible(ref)) {{
              out.push(...checkPaintedBox('reference', ref, clientBox($('.prov-panel', p))));
              if (!snap.text.includes('REF 106.5 MHz') || !snap.text.includes('-100.0 dB'))
                out.push('reference ' + snap.text);
            }}
            const plot = $('.worked-adsb .radar__plot', p);
            if (visible(plot)) {{
              const labels = $$('.radar__plane-label', plot).filter(visible);
              const dots = $$('.radar__plane', plot).filter(visible);
              const [x,y,r,b] = rect(plot), mx = (x+r)/2, my = (y+b)/2;
              if (dots.length !== labels.length) out.push('report count');
              labels.forEach((el,j) => {{
                const a = rect(el), d = rect(dots[j]);
                if (j ? a[2]+2 > d[0] || d[2] >= mx || Math.min(a[1],d[1]) <= my
                      : d[2]+2 > a[0] || d[0] <= mx || Math.max(a[3],d[3]) >= my)
                  out.push('report gap or quadrant ' + [a,d]);
                // A line joins each dot to its label, so the label isn't taken for the plane.
                const line = $$('.radar__lead', plot)[j];
                const l = line ? rect(line) : [0,0,0,0];
                const gaps = j ? [d[0]-l[2], l[0]-a[2]] : [l[0]-d[2], a[0]-l[2]];
                if (gaps.some(gap => gap < 0 || gap > 8) || Math.abs(l[1] - (d[1]+d[3])/2) > 1)
                  out.push('report line ' + gaps);
                for (const other of [...dots,...labels,...$$('.radar__compass',plot)])
                  if (el !== other && overlaps(a,rect(other))) out.push('report collision');
                out.push(...checkPaintedBox('report', el, clientBox($('.radar__scope',p))));
              }});
            }}
            if (visible($('.decoder__sealed',p)) && !snap.text.includes('dump1090 · 1090 MHz'))
              out.push('sealed scope ' + snap.text);
            if ({lid} === 58 && {json.dumps(badge)} === 'WAITING' &&
                visible($('canvas.waterfall',p))) {{
              for (const hz of ['162.275','162.475','162.675'])
                if (!snap.text.includes(hz + ' MHz')) out.push('narrow axis ' + snap.text);
            }}
            snaps.push(snap.text);
          }}
          return {{out, snaps}};
        """)
        assert not result["out"], (badge, result["out"])
        for screen, text in zip(screens, result["snaps"], strict=True):
            expected = " ".join(screen.text.split())
            if screen.kind in ("text", "result", "takeaway"):
                assert " ".join(screen.heading.split()) in text, (badge, screen.number, text)
            if lid == 13 and screen.kind == "instrument":
                assert "WORKED EXAMPLE" in text and "A 8,000 ft" in text
                assert ("B 12,350 ft" in text) == (screen.step == "observe")
            if lid != 13 and screen.kind == "instrument" and status == 503:
                assert "Not tuned" in text, (badge, screen.number, text)
                reason = body.get("message") or body["reason"]
                assert reason.removesuffix(".") in text, (badge, screen.number, text)
                if body.get("next_step"):
                    assert body["next_step"] in text, (badge, screen.number, text)
            else:
                assert expected in text, (badge, screen.number, text)
            if screen.kind in ("question", "check"):
                options = lessons[lid].choices if screen.kind == "question" else (
                    lessons[lid].check["choices"])
                for choice in options:
                    assert " ".join(choice["label"].split()) in text
