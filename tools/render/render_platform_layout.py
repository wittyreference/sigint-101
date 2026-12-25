# ABOUTME: Checks QA05 prompt wrap/sizes, QA07 fixed controls/narration/send, and QA10a paging
# ABOUTME: across every shipped lesson stage in all three themes at 800x480 via headless Chromium.

import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from render_scroll import connect, fence, leave_page

RENDER_CHECK = {
    "name": "platform-layout",
    "pages": ("/lesson/10",),
    "scratch": False,
    "order": 135,
}

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

THEMES = ("dark", "sunlight", "red-night")
OUTCOMES = (
    ("handed", "Handed to the radio."),
    ("no-repeat", "Previous send · No node repeated it. A mesh of one hears nothing."),
    ("relayed", "Relayed. No destination acknowledgment yet."),
    ("acknowledged", "The destination acknowledged it."),
    ("no-ack", "No acknowledgment from the destination."),
    ("error", "The radio reports that transmit is disabled."),
)


class _NoGauge:
    def read(self):
        return None


def _build_course_docs():
    """Render every shipped lesson's stages, Predict/Check states and a due Recall card once."""
    from fastapi.testclient import TestClient

    from sigint101.app import PACK_DIR, create_app
    from sigint101.hardware import RadioProbe
    from sigint101.lessons import load_lessons
    from sigint101.retrieval import DAY_S
    from sigint101.units import teaching_order

    packs = load_lessons(PACK_DIR)
    lessons = {lid: packs[lid] for lid in teaching_order() if lid in packs}
    now = time.time()
    docs = []
    expected_stages = []

    with tempfile.TemporaryDirectory(prefix="sigint101-platform-layout-") as tmp:
        data = Path(tmp)
        app = create_app(
            pack_dir=PACK_DIR,
            data_dir=data,
            clock=lambda: now,
            probe=lambda: RadioProbe(False, "lsusb", "render check"),
            list_devices=lambda: (),
            battery_gauge=_NoGauge(),
            power_notice_path=data / "power-notice",
        )
        with TestClient(app, base_url="http://127.0.0.1") as client:
            untouched = next(lid for lid, item in lessons.items() if not item.check and lid != 10)
            progress = app.state.progress
            for lid, lesson in lessons.items():
                order = list(lesson.stage_order)
                if lesson.screens:
                    for screen in lesson.screens:
                        expected_stages.append(f"{lid}:s{screen.number}:{screen.step}")
                else:
                    for st in order:
                        expected_stages.append(f"{lid}:{st}")
                walk_html = client.get(f"/lesson/{lid}").text
                entry = {
                    "id": lid,
                    "order": order,
                    "screenCount": len(lesson.screens),
                    "hardware": bool(lesson.needs_hardware),
                    "hasCheck": bool(lesson.check),
                    "predictChoices": len(lesson.choices),
                    "checkChoices": len(lesson.check["choices"]) if lesson.check else 0,
                    "walk": walk_html,
                }
                if lid == 10:
                    client.post(f"/api/stage?lesson_id={lid}", data={"stage": "try"})
                    entry["fskTry"] = client.get(f"/lesson/{lid}").text
                client.post(
                    f"/api/predict?lesson_id={lid}",
                    data={"prediction": lesson.choices[0]["key"]},
                    follow_redirects=False,
                )
                entry["committed"] = client.get(f"/lesson/{lid}").text
                if lesson.check:
                    answer = lesson.check["answer"]
                    wrong = sorted(
                        (c for c in lesson.check["choices"] if c["key"] != answer),
                        key=lambda c: len(c["label"]) + len(c["why"]),
                        reverse=True,
                    )
                    client.post(
                        f"/api/check?lesson_id={lid}",
                        data={"choice": wrong[0]["key"]},
                        follow_redirects=False,
                    )
                    entry["missed"] = client.get(f"/lesson/{lid}").text
                    with sqlite3.connect(data / "progress.db") as db:
                        db.execute(
                            "DELETE FROM responses WHERE lesson_id=? AND kind='check'", (lid,)
                        )
                    client.post(
                        f"/api/check?lesson_id={lid}",
                        data={"choice": answer},
                        follow_redirects=False,
                    )
                    entry["right"] = client.get(f"/lesson/{lid}").text
                docs.append(entry)

            source = max(
                (item for item in lessons.values() if item.check),
                key=lambda item: len(item.check["prompt"]),
            )
            progress.mark_completed(source.id)
            progress.enroll_recall([source.id], now=now - 2 * DAY_S)
            with sqlite3.connect(data / "progress.db") as db:
                db.execute("DELETE FROM responses WHERE lesson_id=?", (untouched,))
                db.execute("DELETE FROM stages WHERE lesson_id=?", (untouched,))
            app.state.reveal_exposed_lessons.discard(untouched)
            recall_html = client.get(f"/lesson/{untouched}").text
            recall = {
                "sourceId": source.id,
                "choices": len(source.check["choices"]),
                "html": recall_html,
            }
    return {
        "lessons": docs,
        "expectedStages": expected_stages,
        "recall": recall,
        "outcomes": OUTCOMES,
    }


MEASURE = r"""
async function measurePlatformLayout(expectedTheme) {
  const payload = window.__platformDocs;
  if (!payload) return null;
  localStorage.setItem('sigint101.theme', expectedTheme);

  const iframe = document.createElement('iframe');
  Object.assign(iframe.style, {
    position: 'fixed', left: '0', top: '0', width: '800px', height: '480px',
    border: '0', zIndex: '99999', background: '#000',
  });
  document.body.appendChild(iframe);

  const fetchShim = (mode, outcome) => `<script>
    (function () {
      const mode = ${JSON.stringify(mode)};
      const outcome = ${JSON.stringify(outcome)};
      const rows = Array.from({length: 12}, (_, i) => ({
        model: 'Anonymous sample', mod: 'FSK', freq_hz: 1000000, freq2_hz: 1050000,
        readings: {sample: i + 1},
      }));
      const unavailable = {available: false, cause: 'no_radio', reason: 'Receiver unavailable'};
      window.fetch = (input, opts) => {
        const path = new URL(input.url || input, location.href).pathname;
        const method = opts?.method || input.method || 'GET';
        let body = unavailable, status = 503;
        if (path === '/api/tuning' || path === '/api/opened' || path === '/api/stage') {
          body = {tuned: true, recorded: true}; status = 200;
        } else if (path === '/api/replay/recordings' || path === '/api/replay/ism') {
          body = {recordings: [], state: 'idle'}; status = 200;
        } else if (path === '/api/decode' && mode === 'fsk') {
          body = {available: true, state: 'running', decodes: rows}; status = 200;
        } else if (path === '/api/lora' && outcome) {
          body = {...unavailable, sends: [outcome]};
        } else if (mode === 'normal' && method === 'GET' && path.startsWith('/api/')) {
          body = {
            available: true, state: 'running', status: 'clean', bins: [], rows: [], decodes: [],
          };
          status = 200;
        }
        return Promise.resolve(new Response(JSON.stringify(body), {
          status, headers: {'Content-Type': 'application/json'},
        }));
      };
    })();
  </scr` + `ipt>`;

  async function loadDoc(html, mode = 'normal', outcome = null, keepScripts = false) {
    const win = iframe.contentWindow;
    const doc = iframe.contentDocument;
    const shim = fetchShim(mode, outcome);
    const cleaned = keepScripts ? html : html.replace(
      /<script\s+src="\/static\/(?!status-bar\.js|scroll-keys\.js)[^"]*"><\/script>/g,
      ''
    );
    const injected = cleaned.includes('<head>')
      ? cleaned.replace('<head>', '<head>\n' + shim)
      : shim + cleaned;
    doc.open();
    doc.write(injected);
    doc.close();
    while (doc.readyState !== 'complete') await new Promise(r => setTimeout(r, 5));
    await doc.fonts.ready;
    await Promise.resolve();
    return {win, doc};
  }
  const parser = new DOMParser();

  const edges = r => [r.left, r.top, r.right, r.bottom];
  const rect = el => edges(el.getBoundingClientRect());
  const w = r => r[2] - r[0], h = r => r[3] - r[1];
  const overlaps = (a, b) => a[0] < b[2] - 0.5 && a[2] > b[0] + 0.5 &&
    a[1] < b[3] - 0.5 && a[3] > b[1] + 0.5;
  const visible = (win, el) => !!el && el.getClientRects().length > 0 &&
    win.getComputedStyle(el).visibility === 'visible' && !el.closest('[hidden]');
  const isScroll = (win, el) => ['auto', 'scroll'].includes(win.getComputedStyle(el).overflowY);
  const clientBox = el => {
    const [x, y] = rect(el);
    return [x + el.clientLeft, y + el.clientTop, x + el.clientLeft + el.clientWidth,
            y + el.clientTop + el.clientHeight];
  };
  const inside = (a, b) => a[0] >= b[0] - 0.5 && a[1] >= b[1] - 0.5 &&
    a[2] <= b[2] + 0.5 && a[3] <= b[3] + 0.5;

  function lineRects(win, doc, el) {
    const walker = doc.createTreeWalker(el, win.NodeFilter.SHOW_TEXT);
    const range = doc.createRange(), out = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim() || !visible(win, n.parentElement)) continue;
      range.selectNodeContents(n);
      for (const r of range.getClientRects()) {
        if (r.width > 0 && r.height > 0) out.push(edges(r));
      }
    }
    return out;
  }

  function checkPrompt(win, doc, panel, stage, choiceCount, answered) {
    const title = panel.querySelector('.stage-panel__title');
    if (!title) return {greedy: false, sizes: false};
    const cs = win.getComputedStyle(title);
    const ps = win.getComputedStyle(panel);
    const contentW = panel.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight);
    const greedy = cs.textWrap === 'wrap' &&
      (cs.textWrapMode === undefined || cs.textWrapMode === 'wrap') &&
      (cs.textWrapStyle === undefined || cs.textWrapStyle === 'auto') &&
      Math.abs(w(rect(title)) - contentW) <= 2;
    const chips = [...panel.querySelectorAll('.predict-chip')];
    const labels = [...panel.querySelectorAll('.predict-chip__label')];
    const want = stage === 'check'
      ? [24, 21, answered ? 76 : 96]
      : [20, 19, 76];
    const chipFits = c => {
      const box = rect(c);
      const inner = clientBox(c);
      const label = c.querySelector('.predict-chip__label');
      const lines = label ? lineRects(win, doc, label) : [];
      const heightOk = stage === 'check'
        ? Math.abs(h(box) - want[2]) <= 0.5
        : h(box) >= want[2] - 0.5;
      return heightOk &&
        c.scrollHeight <= c.clientHeight + 1 &&
        c.scrollWidth <= c.clientWidth + 1 &&
        lines.length > 0 &&
        lines.every(line => inside(line, inner));
    };
    const sizes = parseFloat(cs.fontSize) === want[0] &&
      labels.length === choiceCount &&
      labels.every(l => parseFloat(win.getComputedStyle(l).fontSize) === want[1]) &&
      chips.length === choiceCount &&
      chips.every(chipFits);
    return {greedy, sizes};
  }

  const refBoxes = {};
  let maxDrift = 0;
  let greedyPrompts = true;
  let checkSizes = true;
  let statusOverlap = false;
  let sendOverlap = false;
  let narrationWholeLine = true;
  let nativeScrollbar = false;
  let pageKeysPresent = true;
  let pageKeysWork = true;
  let maxDocW = 800, maxDocH = 480;
  const seenStages = new Set();

  function trackRole(role, el, win) {
    if (!visible(win, el)) return null;
    const box = rect(el);
    if (!refBoxes[role]) refBoxes[role] = {low: box.slice(), high: box.slice()};
    const ref = refBoxes[role];
    for (let i = 0; i < 4; i++) {
      ref.low[i] = Math.min(ref.low[i], box[i]);
      ref.high[i] = Math.max(ref.high[i], box[i]);
      maxDrift = Math.max(maxDrift, ref.high[i] - ref.low[i]);
    }
    return box;
  }

  async function auditPanel(win, doc, panel) {
    maxDocW = Math.max(maxDocW, doc.documentElement.scrollWidth);
    maxDocH = Math.max(maxDocH, doc.documentElement.scrollHeight);
    const foot = panel.querySelector('.stage-foot');
    if (!foot) {
      pageKeysPresent = false;
      return;
    }
    const selectors = {
      prev: '[data-nav="prev"]',
      up: '[data-page-key="up"]',
      down: '[data-page-key="down"]',
      commit: '.btn-commit',
      onward: '[data-nav="next"], [data-complete]',
    };
    const controls = [];
    for (const [role, sel] of Object.entries(selectors)) {
      const el = panel.querySelector(sel);
      if (el) {
        const box = trackRole(role, el, win);
        if (box) controls.push(box);
      }
    }
    const obstacles = [
      ...controls,
      ...[...panel.querySelectorAll('.predict-chip, .check__result')]
        .filter(el => visible(win, el)).map(rect),
    ];
    for (const st of panel.querySelectorAll('[data-choice-status], [data-complete-status]')) {
      if (!visible(win, st) || !st.textContent.trim()) continue;
      const lines = lineRects(win, doc, st);
      if (!lines.length || lines.some(l =>
          controls.some(c => l[3] > c[1] + 0.5) || obstacles.some(b => overlaps(l, b)))) {
        statusOverlap = true;
      }
    }
    if (panel.classList.contains('stage-panel--instrument')) {
      if (panel.classList.contains('stage-panel--demo-waterfall') ||
          panel.classList.contains('stage-panel--controls')) {
        const cue = panel.querySelector('.stage-foot__cue');
        const lines = cue ? lineRects(win, doc, cue) : [];
        const tops = [];
        for (const l of lines) {
          if (!tops.some(t => Math.abs(t - l[1]) < 2)) tops.push(l[1]);
        }
        const footBox = clientBox(foot);
        const cueBox = cue ? clientBox(cue) : null;
        if (!cue || !visible(win, cue) || !tops.length || tops.length > 2 ||
            cue.scrollHeight > cue.clientHeight + 1 || cue.scrollWidth > cue.clientWidth + 1 ||
            lines.some(l => !inside(l, cueBox) || !inside(l, footBox) ||
                            controls.some(c => overlaps(l, c)))) {
          narrationWholeLine = false;
        }
      } else {
        const band = panel.querySelector('.instrument .stage-panel__body');
        const copy = band?.querySelector('.scroll-copy');
        if (!band || !copy) {
          narrationWholeLine = false;
        } else {
          const cs = win.getComputedStyle(band);
          const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.45;
          const lines = lineRects(win, doc, copy);
          const box = clientBox(band);
          const inst = panel.querySelector('.instrument');
          const instBox = inst ? clientBox(inst) : [0, 0, 800, 480];
          if (band.clientHeight + 0.5 < lh ||
              !lines.some(l => inside(l, box) && inside(l, instBox))) {
            narrationWholeLine = false;
          }
        }
      }
    }
    const regions = [panel, ...panel.querySelectorAll('*')].filter(el =>
      visible(win, el) && el.clientHeight > 0 && el.scrollHeight > el.clientHeight + 2 &&
      isScroll(win, el));
    for (const el of regions) {
      const cs = win.getComputedStyle(el);
      const gutterW = el.offsetWidth - el.clientWidth -
        parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth);
      if (cs.scrollbarWidth !== 'none' || gutterW !== 0) nativeScrollbar = true;
    }
    if (regions.length) {
      const up = panel.querySelector('[data-page-key="up"]');
      const down = panel.querySelector('[data-page-key="down"]');
      if (!visible(win, up) || !visible(win, down)) {
        pageKeysPresent = false;
      } else {
        const first = regions[0];
        first.scrollTop = 0;
        await Promise.resolve();
        const before = first.scrollTop;
        down.click();
        await Promise.resolve();
        if (first.scrollTop <= before) pageKeysWork = false;
        up.click();
        await Promise.resolve();
        if (first.scrollTop !== before) pageKeysWork = false;
      }
    }
  }

  try {
    for (const lesson of payload.lessons) {
      const {win, doc} = await loadDoc(lesson.walk, 'normal');
      const panels = [...doc.querySelectorAll('.stage-panel')];
      let prevScreenNum = 0;
      for (const target of panels) {
        const stage = target.dataset.stage;
        const screenNum = target.dataset.screen ? Number(target.dataset.screen) : null;
        const kind = target.dataset.screenKind || null;
        panels.forEach(p => { p.hidden = (p !== target); });
        await Promise.resolve();
        if (screenNum !== null) {
          if (screenNum !== prevScreenNum + 1) continue;
          prevScreenNum = screenNum;
          seenStages.add(`${lesson.id}:s${screenNum}:${stage}`);
        } else {
          seenStages.add(`${lesson.id}:${stage}`);
        }
        const isPrompt = kind !== null
          ? (kind === 'question' || kind === 'check')
          : (stage === 'predict' || stage === 'check');
        if (isPrompt) {
          const count = stage === 'check' ? lesson.checkChoices : lesson.predictChoices;
          const pr = checkPrompt(win, doc, target, stage, count, false);
          if (!pr.greedy) greedyPrompts = false;
          if (!pr.sizes) checkSizes = false;
        }
        await auditPanel(win, doc, target);
      }

      const stageWrap = doc.querySelector('.stage');
      for (const [docKey, stage, answered, count] of [
        ['committed', 'predict', true, lesson.predictChoices],
        ...(lesson.hasCheck ? [
          ['missed', 'check', true, lesson.checkChoices],
          ['right', 'check', true, lesson.checkChoices],
        ] : []),
      ]) {
        const parsed = parser.parseFromString(lesson[docKey], 'text/html');
        const nextPanel = stage === 'predict'
          ? (parsed.querySelector('.stage-panel[data-screen-kind="question"]') ||
             parsed.querySelector('.stage-panel[data-stage="predict"]'))
          : parsed.querySelector(`.stage-panel[data-stage="${stage}"]`);
        if (!nextPanel || !stageWrap) continue;
        const imported = doc.importNode(nextPanel, true);
        imported.hidden = false;
        stageWrap.replaceChildren(imported);
        await Promise.resolve();
        const pr = checkPrompt(win, doc, imported, stage, count, answered);
        if (!pr.greedy) greedyPrompts = false;
        if (!pr.sizes) checkSizes = false;
        await auditPanel(win, doc, imported);
      }

      if (lesson.id === 10 && lesson.fskTry) {
        const res = await loadDoc(lesson.fskTry, 'fsk', null, true);
        for (let i = 0; i < 40; i++) {
          const list = res.doc.querySelector('.stage-panel:not([hidden]) [data-decode-list]');
          if (list && list.children.length >= 12) break;
          await new Promise(r => setTimeout(r, 25));
        }
        await Promise.resolve();
        const active = res.doc.querySelector('.stage-panel:not([hidden])');
        if (active) await auditPanel(res.win, res.doc, active);
      }

      if (lesson.id === 28) {
        const res = await loadDoc(lesson.walk, 'unavailable', null, false);
        const panels = [...res.doc.querySelectorAll('.stage-panel')];
        const target = panels.find(p => p.dataset.stage === 'try');
        if (target) {
          panels.forEach(p => { p.hidden = (p !== target); });
          await Promise.resolve();
          const root = target.querySelector('[data-lora-send-permit]');
          const out = root?.querySelector('[data-lora-outcome]');
          for (const [state, label] of payload.outcomes) {
            if (out) {
              out.hidden = false;
              out.dataset.state = state;
              out.textContent = label;
            }
            const boxes = [
              target.querySelector('[data-lora-panel]'),
              target.querySelector('.stage-panel__body'),
              root?.querySelector('.lora-send__destination'),
              root?.querySelector('[data-lora-send]'),
              root?.querySelector('[data-safety-notice]'),
              root?.querySelector('.lora-send__readout'),
            ].map(el => visible(res.win, el) ? rect(el) : null);
            if (boxes.some(b => !b)) sendOverlap = true;
            for (let i = 0; i < boxes.length; i++) {
              for (let j = i + 1; j < boxes.length; j++) {
                if (boxes[i] && boxes[j] && overlaps(boxes[i], boxes[j])) sendOverlap = true;
              }
            }
          }
        } else {
          sendOverlap = true;
        }
      }
    }

    const rec = await loadDoc(payload.recall.html, 'unavailable');
    const recallPanel = rec.doc.querySelector('.stage-panel[data-stage="recall"]');
    if (recallPanel) {
      const pr = checkPrompt(
        rec.win, rec.doc, recallPanel, 'recall', payload.recall.choices, false
      );
      if (!pr.greedy) greedyPrompts = false;
      if (!pr.sizes) checkSizes = false;
    } else {
      greedyPrompts = false;
    }
  } finally {
    iframe.remove();
  }

  const missingStages = payload.expectedStages.filter(id => !seenStages.has(id));
  return {
    theme: expectedTheme,
    doc: [maxDocW, maxDocH],
    greedyPrompts,
    checkSizes,
    controlDriftPx: Math.round(maxDrift * 100) / 100,
    statusOverlap,
    sendOverlap,
    narrationWholeLine,
    nativeScrollbar,
    pageKeysPresent,
    pageKeysWork,
    missingStages,
  };
}
"""


def load_page(browser, url):
    nav = browser.call("Page.navigate", {"url": fence(url)})
    if nav.get("errorText"):
        raise RuntimeError(nav["errorText"])
    for _ in range(25):
        if browser.ev("document.readyState") == "complete":
            browser.call(
                "Runtime.evaluate",
                {"expression": "document.fonts.ready", "awaitPromise": True},
            )
            return
        time.sleep(0.2)
    raise RuntimeError("page did not finish loading")


def verdict(ok, label, measures):
    print(label, json.dumps(measures))
    print(f"VERDICT: {'PASS' if ok else 'FAIL'} - {label}")
    return not ok


def _check_measures(theme, measures):
    return (
        isinstance(measures, dict)
        and measures.get("theme") == theme
        and measures.get("doc") == [800, 480]
        and measures.get("greedyPrompts") is True
        and measures.get("checkSizes") is True
        and isinstance(measures.get("controlDriftPx"), (int, float))
        and measures["controlDriftPx"] <= 1.0
        and measures.get("statusOverlap") is False
        and measures.get("sendOverlap") is False
        and measures.get("narrationWholeLine") is True
        and measures.get("nativeScrollbar") is False
        and measures.get("pageKeysPresent") is True
        and measures.get("pageKeysWork") is True
        and measures.get("missingStages") == []
    )


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False},
        )
        lesson_url = f"{console}/lesson/10"
        load_page(browser, lesson_url)
        if browser.ev("!!document.querySelector('.stage-panel')"):
            docs = _build_course_docs()
            browser.ev(f"window.__platformDocs = {json.dumps(docs)};")

        failed = False
        for theme in THEMES:
            reply = browser.call(
                "Runtime.evaluate",
                {
                    "expression": f"{MEASURE}\nmeasurePlatformLayout({json.dumps(theme)})",
                    "returnByValue": True,
                    "awaitPromise": True,
                },
                t=120,
            )
            measures = (reply.get("result") or {}).get("value") or {}
            ok = _check_measures(theme, measures)
            failed |= verdict(ok, f"platform-layout {theme}", measures)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
