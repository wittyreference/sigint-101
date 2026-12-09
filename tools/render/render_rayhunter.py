# ABOUTME: Checks the Rayhunter lesson and rack screens at 800x480 in every theme.
# ABOUTME: Exercises real panel and navigation scripts with fenced, browser-local responses.

import json
import sys

from render_logbook import THEMES, load_page, verdict
from render_scroll import connect, leave_page

INTRO = ("frame", "demo", "try", "predict", "observe", "explain")
STAGES = {
    "/lesson/19": INTRO,
    "/lesson/65": INTRO,
    "/lesson/66": INTRO,
    "/lesson/67": INTRO,
    "/lesson/68": ("predict", "operate", "observe", "explain"),
    "/lesson/69": INTRO,
    "/operate/rayhunter": ("rack",),
    "/operate/waterfall": ("rack",),
}

RENDER_CHECK = {
    "name": "rayhunter",
    "pages": ("/lesson/19", "/lesson/65", "/lesson/66", "/lesson/67", "/lesson/68",
              "/lesson/69", "/operate/rayhunter", "/operate/waterfall"),
    "scratch": False,
    "order": 51,
}
TEXT_ONLY = {"/lesson/67", "/lesson/69"}
RECORDING_ONLY = {"/lesson/19"}
WATERFALL = "/operate/waterfall"
LIVE_STAGES = {"demo", "try", "operate", "observe", "rack"}
STATES = ("warning", "waiting", "clean", "stopped", "stopped-empty", "unavailable")

REASON = "Rayhunter unreachable at fixture-orbic:8080 (connection refused)"
HINT = "Check the Orbic's power and Wi-Fi."
FINDING = {
    "name": "Connection Release/Redirected Carrier 2G Downgrade",
    "severity": "high",
    "description": ("Synthetic connection release and redirect to an older carrier without "
                    "authentication. Recheck against ordinary events (packet 4213)."),
    "packet": 4213,
}
HISTORY = [dict(FINDING, packet=4213 - index) for index in range(14)]


def fixture():
    active = {"available": True, "recording_source": "current", "analyzed_rows": len(HISTORY)}
    retained = {"available": True, "status": "off", "recording_source": "last"}
    replies = {
        "warning": dict(active, status="warning", warnings=HISTORY),
        "waiting": dict(active, status="no-report", analyzed_rows=0, warnings=[]),
        "clean": dict(active, status="clean", warnings=[]),
        "stopped": dict(retained, analyzed_rows=len(HISTORY), warnings=HISTORY),
        "stopped-empty": dict(retained, analyzed_rows=1, warnings=[]),
        "unavailable": {"available": False, "status": "off", "warnings": [], "cause": "unavailable",
                        "reason": REASON, "next_step": HINT},
    }
    return f"const replies = {json.dumps(replies)};\n" + FIXTURE


FIXTURE = r"""
(() => {
  const nativeFetch = window.fetch.bind(window);
  const nativeTimeout = window.setTimeout.bind(window);
  const fixture = window.rayhunterFixture = {
    state: 'unavailable', reads: 0, writes: [], next: null,
  };
  let schedulingRayhunter = false;
  // Let the check drive the next response without waiting three or six seconds per state.
  // The script still schedules its own poll after rendering the response as on the kiosk.
  window.setTimeout = (callback, delay, ...args) => {
    if (schedulingRayhunter && callback.name === 'tick' && (delay === 3000 || delay === 6000)) {
      schedulingRayhunter = false;
      fixture.next = () => callback(...args);
      return 0;
    }
    return nativeTimeout(callback, delay, ...args);
  };
  const json = (body, status = 200) =>
    Promise.resolve(new Response(JSON.stringify(body), {status}));
  window.fetch = (input, init) => {
    const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
    if (path === '/api/rayhunter') {
      fixture.reads++;
      schedulingRayhunter = true;
      const reply = replies[fixture.state];
      return json(reply, reply.available ? 200 : 503);
    }
    if (['/api/opened', '/api/stage', '/api/complete'].includes(path) && init?.method === 'POST') {
      fixture.writes.push(path);
      return json({ok: true});
    }
    if (path === '/api/receptions') return json({receptions: []});
    return nativeFetch(input, init);  // DevTools and the proxy still fence the entire API.
  };
  fixture.until = async (cond) => {
    for (let i = 0; i < 40 && !cond(); i++) {
      await new Promise(resolve => nativeTimeout(resolve, 20));
    }
    return !!cond();
  };
  fixture.poll = async (state) => {
    if (!await fixture.until(() => fixture.next)) return false;
    const next = fixture.next;
    fixture.next = null;
    fixture.state = state;
    next();
    return fixture.until(() => fixture.next);
  };
})();
"""

MEASURE = r"""
function box(el) {
  if (!el) return null;
  const {left, top, right, bottom, width, height} = el.getBoundingClientRect();
  return {left, top, right, bottom, width, height};
}
function visible(bounds) {
  return !!bounds && bounds.width > 0 && bounds.height > 0 &&
    bounds.left >= 0 && bounds.top >= 0 && bounds.right <= innerWidth &&
    bounds.bottom <= innerHeight;
}
function clipped(el, b) {
  const style = getComputedStyle(el);
  if (style.visibility !== 'visible' ||
      (style.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) ||
      (style.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1)) return true;
  for (let p = el.parentElement; p; p = p.parentElement) {
    const {overflowX, overflowY} = getComputedStyle(p);
    const r = box(p), left = r.left + p.clientLeft, top = r.top + p.clientTop;
    if (overflowX !== 'visible' && (b.left < left - 0.5 || b.right > left + p.clientWidth + 0.5) ||
        overflowY !== 'visible' && (b.top < top - 0.5 || b.bottom > top + p.clientHeight + 0.5)) {
      return true;
    }
  }
  return false;
}
function fits(el) {
  const b = box(el);
  return visible(b) && !clipped(el, b);
}
function control(el, name) {
  const b = box(el);
  const target = visible(b) &&
    document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
  return {name, width: 0, height: 0, ...b, inView: !!target && el.contains(target) && !el.disabled,
          clipped: !b || clipped(el, b)};
}
function overlap(controls) {
  return controls.some((a, i) => controls.slice(i + 1).some(b =>
    a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
}
function openStage() {
  return document.querySelector('.stage-panel:not([hidden])');
}
function scrollDistance(el) {
  if (!el) return 0;
  el.scrollTop = el.scrollHeight;
  const moved = el.scrollTop;
  el.scrollTop = 0;
  return moved;
}
async function measureRayhunter(theme, stage, state) {
  const fixture = window.rayhunterFixture;
  const polled = state === 'static' || await fixture.poll(state);
  const section = openStage() || document.querySelector('.rack');
  const back = control(document.querySelector('a.btn-back'), 'Back');
  const prev = section?.querySelector('[data-nav="prev"]');
  const next = section?.querySelector('[data-nav="next"]');
  const complete = section?.querySelector('[data-complete]');
  const primary = [back];
  // Measure Prev on every non-opening lesson stage, even if the DOM lost the button.
  const nonOpening = section?.matches('.stage-panel') &&
    section !== document.querySelector('.stage-panel');
  if (prev || nonOpening) {
    primary.push(control(prev, 'Prev'));
  }
  if (next) primary.push(control(next, 'Next step'));
  if (complete) primary.push(control(complete, 'Complete lesson'));
  const controls = primary.slice();
  let controlsOverlap = overlap(primary);
  const chips = [...(section?.querySelectorAll('.predict-chip') || [])];
  if (stage === 'predict') {
    const chipControls = chips.map(chip =>
      control(chip, chip.querySelector('.predict-chip__key')?.textContent || '?'));
    controls.push(...chipControls);
    const selected = chips.map(chip => chip.querySelector('input').checked);
    const commit = section?.querySelector('.btn-commit');
    let enabledForEveryChip = chips.length > 0;
    for (const chip of chips) {
      chip.click();
      const lock = control(commit, 'Lock it in');
      enabledForEveryChip &&= lock.inView && !lock.clipped && lock.width >= 72 && lock.height >= 72;
      controlsOverlap ||= overlap([...primary, ...chipControls, lock]);
    }
    const lock = control(commit, 'Lock it in');
    lock.inView &&= enabledForEveryChip;
    controls.push(lock);
    chips.forEach((chip, i) => {
      const radio = chip.querySelector('input');
      radio.checked = selected[i];
      radio.dispatchEvent(new Event('change', {bubbles: true}));
    });
  } else if (stage === 'rack') {
    const picker = section?.querySelector('.rack__picker');
    const at = picker?.scrollTop;
    for (const pick of picker?.querySelectorAll('[data-rack-pick]') || []) {
      pick.scrollIntoView({block: 'center'});
      const touch = control(pick, pick.querySelector('.rack__pick-detail').textContent);
      controls.push(touch);
      controlsOverlap ||= overlap([back, touch]);
    }
    if (picker) picker.scrollTop = at;
  }
  const panel = section?.querySelector('[data-rayhunter-panel]');
  const head = panel?.querySelector('[data-rayhunter-badge]');
  const line = panel?.querySelector('[data-rayhunter-line]');
  const source = panel?.querySelector('[data-rayhunter-source]');
  const empty = panel?.querySelector('[data-rayhunter-empty]');
  const list = panel?.querySelector('[data-rayhunter-list]');
  const first = list?.querySelector('li');
  const cells = {name: '.decoder__model', severity: '.decoder__mod',
                 description: '.decoder__read', packet: '.decoder__tone'};
  const px = el => el ? parseFloat(getComputedStyle(el).fontSize) : 0;
  const warningPx = Object.fromEntries(Object.entries(cells).map(([key, css]) =>
    [key, px(first?.querySelector(css))]));
  const firstWarningFits = fits(first) &&
    Object.values(cells).every(css => fits(first?.querySelector(css)));
  const text = el => el?.hidden ? '' : el?.textContent.trim() || '';
  const reading = section?.querySelector('.stage-panel__body');
  const readingOverflow = reading ? Math.max(0, reading.scrollHeight - reading.clientHeight) : 0;
  return {
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    theme: document.querySelector('.app')?.dataset.theme,
    stage: section?.dataset.stage || (section?.matches('.rack') ? 'rack' : ''),
    state, panel: !!panel, waterfall: !!section?.querySelector('canvas.waterfall'),
    warningPx, statePx: Math.min(px(head), px(line)), sourcePx: px(source),
    firstWarningFits, refusalFits: fits(empty), controlsOverlap, controls,
    details: {
      viewport: [innerWidth, innerHeight, devicePixelRatio],
      polled, reads: fixture.reads, badge: text(head), line: text(line),
      empty: text(empty), source: text(source), count: list?.children.length || 0,
      badgeStyle: head?.className || '',
      warning: first ? Object.values(cells).map(css => text(first.querySelector(css))) : [],
      warningBounds: box(first), listBounds: box(list), refusalBounds: box(empty),
      historyScroll: scrollDistance(list), readingOverflow, readingScroll: scrollDistance(reading),
      narrationFits: !panel || fits(section.querySelector('.stage-panel__body')) ||
        !(section.matches('.stage-panel--instrument')),
    },
  };
}
"""

WORDS = {
    "warning": ("LIVE", "Warning · look closer", "", "", len(HISTORY)),
    "waiting": ("CONNECTED", "Recording · waiting for analysis", "", "", 0),
    "clean": ("LIVE", "Recording · no warning yet", "No warnings in this report", "", 0),
    "stopped": ("CONNECTED", "Not recording", "", "Last recording", len(HISTORY)),
    "stopped-empty": ("CONNECTED", "Not recording", "", "", 0),
    "unavailable": ("UNAVAILABLE", "", f"{REASON} · {HINT}", "", 0),
}


def failures(page, theme, stage, state, measurement):
    panel = state != "static"
    errors = []
    if (measurement.get("doc"), measurement.get("theme"), measurement.get("stage"),
        measurement.get("state"), measurement.get("panel"), measurement.get("waterfall")) != (
            [800, 480], theme, stage, state, panel, page == WATERFALL):
        errors.append("missing stage, state or panel, or page overflows 800x480")
    controls = measurement.get("controls", [])
    required = {"Back"}
    if stage == "rack":
        required.update(("Tower clues", "Band sweep"))
    else:
        required.add("Complete lesson" if stage == "explain" else "Next step")
        if stage == "predict":
            chips = ("A", "B") if page in RECORDING_ONLY else ("A", "B", "C")
            required.update((*chips, "Lock it in"))
    if not required <= {control["name"] for control in controls}:
        errors.append("missing touch controls")
    for control in controls:
        if (min(control["width"], control["height"]) < 72
                or not control["inView"] or control["clipped"]):
            errors.append(f"{control['name']} is undersized, clipped or not hittable")
    if measurement.get("controlsOverlap"):
        errors.append("touch controls overlap")
    if panel and (measurement.get("statePx", 0) < 18 or measurement.get("sourcePx", 0) < 18):
        errors.append("state or source text is under 18 px")
    if state in {"warning", "stopped"}:
        sizes = measurement.get("warningPx", {})
        if any(sizes.get(field, 0) < 18 for field in ("name", "severity", "description", "packet")):
            errors.append("warning text is under 18 px")
        if not measurement.get("firstWarningFits"):
            errors.append("first warning is clipped")
    if state == "unavailable" and not measurement.get("refusalFits"):
        errors.append("refusal is clipped")
    if (details := measurement.get("details")) is not None:
        if details["viewport"] != [800, 480, 1] or not details["polled"]:
            errors.append("wrong viewport scale or fixture poll did not finish")
        if panel:
            shown = tuple(details[key] for key in ("badge", "line", "empty", "source", "count"))
            if shown != WORDS[state]:
                errors.append("panel words or warning count do not match this response")
            if (state in {"waiting", "stopped", "stopped-empty"}
                    and details["badgeStyle"] != "decoder__status"):
                errors.append("CONNECTED must use the neutral badge")
            if state in {"warning", "stopped"} and (
                details["warning"] != [FINDING["name"], FINDING["severity"],
                                       FINDING["description"], f"pkt {FINDING['packet']}"]
                or details["historyScroll"] <= 0
            ):
                errors.append("warning cues are missing or history cannot scroll")
            if not details["narrationFits"]:
                errors.append("live narration is clipped")
        elif page in TEXT_ONLY | RECORDING_ONLY | {WATERFALL} and details["reads"]:
            errors.append("a text-only or recording lesson or the waterfall polled Rayhunter")
        if details["readingOverflow"] > 1 and details["readingScroll"] <= 0:
            errors.append("reading body cannot scroll")
    return errors


ADVANCE = """document.querySelector('.stage-panel:not([hidden]) [data-nav="next"]')?.click()"""
REWIND = """(() => {
  for (let i = 0; i < 8; i++) {
    const prev = document.querySelector('.stage-panel:not([hidden]) [data-nav="prev"]');
    if (!prev) return;
    prev.click();
  }
})()"""
COMPLETE = """(async () => {
  const button = document.querySelector('.stage-panel:not([hidden]) [data-complete]');
  if (!button) return false;
  button.dataset.nextHref = '#fixture-complete';
  button.click();
  return await window.rayhunterFixture.until(() => location.hash === '#fixture-complete') &&
    window.rayhunterFixture.writes.includes('/api/complete');
})()"""


def evaluate(browser, expression):
    result = browser.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True,
                                                "returnByValue": True})
    return result.get("result", {}).get("value")


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride",
                     {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False})
        browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": fixture()})
        load_page(browser, f"{console}{WATERFALL}")
        failed = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")
            for page, stages in STAGES.items():
                load_page(browser, f"{console}{page}")
                if stages != ("rack",):
                    browser.ev(REWIND)
                for index, stage in enumerate(stages):
                    if index:
                        browser.ev(ADVANCE)
                    live = (stage in LIVE_STAGES
                            and page not in TEXT_ONLY | RECORDING_ONLY | {WATERFALL})
                    for state in STATES if live else ("static",):
                        args = ", ".join(json.dumps(arg) for arg in (theme, stage, state))
                        label = f"rayhunter {theme} {page} {stage} {state}"
                        expression = f"{MEASURE}\nmeasureRayhunter({args})"
                        measurement = evaluate(browser, expression) or {}
                        errors = failures(page, theme, stage, state, measurement)
                        if errors:
                            measurement["failures"] = errors
                        failed |= verdict(not errors, label, measurement)
                if stages[-1] == "explain":
                    completed = evaluate(browser, COMPLETE)
                    # A DevTools fixture without a DOM only supplies measurement replies.
                    if completed is not None:
                        label = f"rayhunter {theme} {page} completion"
                        failed |= verdict(completed is True, label, {})
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
