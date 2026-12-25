# ABOUTME: Checks the five decode lessons (13, 24, 25, 27, 28) at 800x480 in all three themes.
# ABOUTME: Verifies Back, Next/Commit, Complete, worked and live panels fit, on every short screen.

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from render_logbook import load_page, verdict  # noqa: E402
from render_scroll import connect, leave_page  # noqa: E402

THEMES = ("dark", "sunlight", "red-night")
RENDER_STAGES = {
    "/lesson/13": ("frame", "demo", "try", "predict", "observe", "explain"),
    "/lesson/24": ("frame", "demo", "try", "predict", "observe", "explain"),
    "/lesson/25": ("frame", "demo", "try", "predict", "observe", "explain"),
    "/lesson/27": ("frame", "demo", "try", "predict", "observe", "explain"),
    "/lesson/28": ("frame", "demo", "try", "predict", "observe", "explain"),
}

RENDER_CHECK = {
    "name": "decode-lessons",
    "pages": ("/lesson/13", "/lesson/24", "/lesson/25", "/lesson/27", "/lesson/28"),
    "scratch": False,
    "order": 140,
}

EXPECTED_PANELS = {
    ("/lesson/13", "demo"): ("[data-adsb-worked-example]",),
    ("/lesson/13", "try"): ("[data-adsb-worked-example]",),
    ("/lesson/13", "observe"): ("[data-adsb-worked-example]",),
    ("/lesson/24", "demo"): ("[data-apt-recording-panel]",),
    ("/lesson/24", "try"): ("[data-apt-recording-panel]",),
    ("/lesson/24", "observe"): ("[data-apt-recording-panel]",),
    ("/lesson/25", "demo"): ("[data-sstv-worked-example]",),
    ("/lesson/25", "try"): ("[data-sstv-panel]",),
    ("/lesson/25", "observe"): ("[data-sstv-panel]",),
    ("/lesson/27", "demo"): ("[data-dmr-worked-example]",),
    ("/lesson/27", "try"): ("[data-dmr-panel]",),
    ("/lesson/27", "observe"): ("[data-dmr-panel]",),
    ("/lesson/28", "demo"): ("[data-lora-panel]", "[data-mesh-worked-example]"),
    ("/lesson/28", "try"): ("[data-lora-panel]", "[data-lora-send]", ".lora-send__readout"),
    ("/lesson/28", "observe"): ("[data-lora-panel]",),
}

FORBIDDEN_PANELS = {
    ("/lesson/13", "demo"): ("[data-adsb-panel]",),
    ("/lesson/13", "try"): ("[data-adsb-panel]",),
    ("/lesson/13", "observe"): ("[data-adsb-panel]",),
    ("/lesson/25", "demo"): ("[data-sstv-panel]",),
    ("/lesson/25", "try"): ("[data-sstv-worked-example]",),
    ("/lesson/25", "observe"): ("[data-sstv-worked-example]",),
    ("/lesson/27", "demo"): ("[data-dmr-panel]",),
    ("/lesson/27", "try"): ("[data-dmr-worked-example]",),
    ("/lesson/27", "observe"): ("[data-dmr-worked-example]",),
    ("/lesson/28", "try"): ("[data-mesh-worked-example]",),
    ("/lesson/28", "observe"): ("[data-mesh-worked-example]",),
}

PANEL_PARTS = {
    "[data-adsb-worked-example]": (".decoder__head", ".radar__scope",
                                    "[data-worked-picture]", "[data-adsb-legend]"),
    "[data-dmr-worked-example]": (".decoder__head", ".worked-dmr__item"),
    "[data-sstv-worked-example]": (".decoder__head", ".worked-sstv__body"),
    "[data-mesh-worked-example]": (".decoder__head", ".worked-mesh__row", ".worked-mesh__cap"),
}

# What a short screen may leave out: it shows a legend only where the learner needs one.
OPTIONAL_ON_SHORT_SCREENS = ("[data-adsb-legend]",)

MEASURE = r"""
function box(el) {
  if (!el) return null;
  const {left, top, right, bottom, width, height} = el.getBoundingClientRect();
  return {left, top, right, bottom, width, height};
}
function visible(bounds) {
  return !!bounds && bounds.width > 0 && bounds.height > 0 &&
    bounds.left >= 0 && bounds.top >= 0 && bounds.right <= innerWidth + 0.5 &&
    bounds.bottom <= innerHeight + 0.5;
}
function clipped(el, b) {
  const style = getComputedStyle(el);
  if (style.visibility !== 'visible' ||
      (style.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) ||
      (style.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1)) {
    return true;
  }
  for (let p = el.parentElement; p; p = p.parentElement) {
    const {overflowX, overflowY} = getComputedStyle(p);
    const r = box(p), left = r.left + p.clientLeft, top = r.top + p.clientTop;
    const xOut = b.left < left - 0.5 || b.right > left + p.clientWidth + 0.5;
    const yOut = b.top < top - 0.5 || b.bottom > top + p.clientHeight + 0.5;
    if ((overflowX !== 'visible' && xOut) || (overflowY !== 'visible' && yOut)) {
      return true;
    }
  }
  return false;
}
function control(el, name) {
  const b = box(el);
  const target = visible(b) &&
    document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
  return {
    name,
    width: b ? Math.round(b.width) : 0,
    height: b ? Math.round(b.height) : 0,
    left: b ? Math.round(b.left) : -1,
    top: b ? Math.round(b.top) : -1,
    right: b ? Math.round(b.right) : -1,
    bottom: b ? Math.round(b.bottom) : -1,
    inView: !!target && el.contains(target) && !el.disabled,
    clipped: !b || clipped(el, b),
  };
}
function overlap(items) {
  return items.some((a, i) => items.slice(i + 1).some(b =>
    a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
}
function scrollDistance(el) {
  // Only what the learner can scroll counts: a script moves hidden overflow too.
  if (!el || !['auto', 'scroll'].includes(getComputedStyle(el).overflowY)) return 0;
  el.scrollTop = el.scrollHeight;
  const moved = el.scrollTop;
  el.scrollTop = 0;
  return moved;
}
function drawn(text, body) {
  // The text itself is measured, not the element around it: that one can lack a box, or cut.
  const range = document.createRange();
  range.selectNodeContents(text);
  const t = box(range);
  if (!t.width || !t.height) return false;
  if (getComputedStyle(text.parentElement).visibility !== 'visible') return false;
  let inBody = true;
  for (let p = text.parentElement; p; p = p.parentElement) {
    const {opacity, display, overflowX, overflowY} = getComputedStyle(p);
    if (opacity === '0') return false;
    if (p === body) inBody = false;   // the body may scroll, and its own place is measured apart
    if (!inBody || display === 'contents') continue;
    const r = box(p), cuts = ['hidden', 'clip'];
    if (cuts.includes(overflowX) && (t.left < r.left - 1 || t.right > r.right + 1)) return false;
    if (cuts.includes(overflowY) && (t.top < r.top - 1 || t.bottom > r.bottom + 1)) return false;
  }
  return true;
}
function wordsShown(body) {
  // Every piece of text has to be drawn, but for what the page itself marks hidden.
  const walk = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  const written = [];
  while (walk.nextNode()) {
    const text = walk.currentNode;
    if (text.data.trim() && !text.parentElement.closest('[hidden]')) written.push(text);
  }
  return written.length > 0 && written.every(text => drawn(text, body));
}
function showScreen(stage, screen) {
  const all = [...document.querySelectorAll('.stage-panel')];
  const section = all.filter(p => p.dataset.stage === stage)[screen];
  all.forEach(p => { p.hidden = p !== section; });
}
function measureDecodeStage(stage, screen, stepSelectors, forbiddenSelectors, panelParts,
                            optionalParts) {
  const all = [...document.querySelectorAll('.stage-panel')];
  const section = all.filter(p => p.dataset.stage === stage)[screen];
  if (!section || section.hidden) return {err: 'missing stage panel'};
  // A step is one screen, or several short ones of which each has a kind.
  const kind = section.dataset.screenKind || null;
  const expectedSelectors = kind && kind !== 'instrument' ? [] : stepSelectors;
  section.hidden = false;

  const back = control(document.querySelector('a.btn-back'), 'Back');
  const prev = section.querySelector('[data-nav="prev"]');
  const next = section.querySelector('[data-nav="next"]');
  const complete = section.querySelector('[data-complete]');
  const primary = [back];
  const nonOpening = section !== document.querySelector('.stage-panel');
  if (prev || nonOpening) primary.push(control(prev, 'Prev'));
  if (next) primary.push(control(next, 'Next step'));
  if (complete) primary.push(control(complete, 'Complete lesson'));
  const controls = primary.slice();
  let controlsOverlap = overlap(primary);

  if (stage === 'predict' && (!kind || kind === 'question')) {
    const chips = [...section.querySelectorAll('.predict-chip')];
    const chipControls = chips.map(chip =>
      control(chip, chip.querySelector('.predict-chip__key')?.textContent?.trim() || '?'));
    controls.push(...chipControls);
    const selected = chips.map(chip => chip.querySelector('input').checked);
    const commit = section.querySelector('.btn-commit');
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
  }

  const panels = expectedSelectors.map(selector => {
    const el = section.querySelector(selector);
    const b = box(el);
    const partSelectors = panelParts[selector] || [];
    const partsOk = !!el && partSelectors.every(partSel => {
      const matches = [...el.querySelectorAll(partSel)];
      if (!matches.length) return !!kind && optionalParts.includes(partSel);
      return matches.every(node => {
        const pb = box(node);
        return visible(pb) && !clipped(node, pb);
      });
    });
    return {
      selector,
      present: !!el,
      fits: !!el && visible(b) && !clipped(el, b) && partsOk,
      partsOk,
      bounds: b ? [
        Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom),
      ] : null,
      left: b ? b.left : -1,
      top: b ? b.top : -1,
      right: b ? b.right : -1,
      bottom: b ? b.bottom : -1,
    };
  });
  const panelsOverlap = panels.every(p => p.present) && overlap(panels);
  const forbiddenFound = forbiddenSelectors.filter(selector => !!section.querySelector(selector));

  // A short instrument screen says what to look for in one line in the footer.
  const body = section.querySelector('.stage-panel__body') ||
    (kind === 'instrument' ? section.querySelector('.stage-foot__cue') : null);
  const bodyBox = box(body);
  const readingShown = !!body && visible(bodyBox) && wordsShown(body);
  const readingOverflow = body ? Math.max(0, body.scrollHeight - body.clientHeight) : 0;
  const readingScroll = scrollDistance(body);
  const instrument = section.matches('.stage-panel--instrument');
  const narrationFits = !instrument || (!!body && visible(bodyBox) && !clipped(body, bodyBox));

  return {
    viewport: [innerWidth, innerHeight],
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    theme: document.querySelector('.app')?.dataset.theme,
    stage: section.dataset.stage,
    kind,
    last: section === all[all.length - 1],
    controls,
    controlsOverlap,
    panels,
    panelsOverlap,
    forbiddenFound,
    narrationFits,
    readingShown,
    readingOverflow,
    readingScroll,
  };
}
"""


def failures(page, theme, stage, measurement):
    if not isinstance(measurement, dict) or not measurement:
        return ["missing measurement"]
    if measurement.get("err"):
        return [measurement["err"]]
    errors = []
    if measurement.get("viewport") != [800, 480]:
        errors.append(f"viewport {measurement.get('viewport')} != [800, 480]")
    if measurement.get("doc") != [800, 480]:
        errors.append(f"document overflows 800x480: {measurement.get('doc')}")
    if measurement.get("theme") != theme:
        errors.append(f"theme {measurement.get('theme')!r} != {theme!r}")
    if measurement.get("stage") != stage:
        errors.append(f"stage {measurement.get('stage')!r} != {stage!r}")

    controls = measurement.get("controls", [])
    kind = measurement.get("kind")   # None: the step is one screen and holds everything itself
    required = {"Back"}
    if stage != "frame":
        required.add("Prev")
    ends = stage == "explain" and (not kind or measurement.get("last"))
    required.add("Complete lesson" if ends else "Next step")
    if stage == "predict" and kind in (None, "question"):
        required.update(("A", "B", "C", "Lock it in"))
    if not required <= {item["name"] for item in controls}:
        errors.append(f"missing controls: {sorted(required - {item['name'] for item in controls})}")
    for item in controls:
        minimum = 60 if item["name"] in ("A", "B", "C") else 72
        if min(item["width"], item["height"]) < minimum or not item["inView"] or item["clipped"]:
            errors.append(f"control {item['name']} undersized, clipped or not hittable")
    if measurement.get("controlsOverlap"):
        errors.append("controls overlap")

    expected = EXPECTED_PANELS.get((page, stage), ()) if kind in (None, "instrument") else ()
    panels = measurement.get("panels", [])
    if len(panels) != len(expected):
        errors.append("panel measurement count mismatch")
    for panel in panels:
        if not panel.get("present") or not panel.get("fits"):
            errors.append(f"panel {panel.get('selector')} missing, clipped or out of bounds")
    if measurement.get("panelsOverlap"):
        errors.append("panels overlap")
    if measurement.get("forbiddenFound"):
        errors.append(f"forbidden panel present: {measurement['forbiddenFound']}")

    if not measurement.get("narrationFits"):
        errors.append("instrument narration clipped or hidden")
    reads = kind != "instrument" if kind else stage in ("frame", "explain")
    if reads and kind != "question" and not measurement.get("readingShown"):
        errors.append("nothing to read: the text is missing or out of sight")
    if (reads
            and measurement.get("readingOverflow", 0) > 1
            and measurement.get("readingScroll", 0) <= 0):
        errors.append("reading body overflows without scrolling")
    return errors


def step_failures(page, stage, measurements):
    """What a whole step lacks: its screens, the one with the instrument, the one that asks."""
    if not measurements:
        return ["missing stage panel"]
    kinds = [measurement.get("kind") for measurement in measurements]
    if None in kinds:
        return []
    errors = []
    if (page, stage) in EXPECTED_PANELS and "instrument" not in kinds:
        errors.append("no instrument screen")
    if stage == "predict" and "question" not in kinds:
        errors.append("no question screen")
    return errors


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False},
        )
        load_page(browser, f"{console}/lesson/13")
        failed = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")
            for page, stages in RENDER_STAGES.items():
                load_page(browser, f"{console}{page}")
                for stage in stages:
                    expected = list(EXPECTED_PANELS.get((page, stage), ()))
                    forbidden = list(FORBIDDEN_PANELS.get((page, stage), ()))
                    label = f"decode-lessons {theme} {page} {stage}"
                    count = browser.ev(
                        f"document.querySelectorAll('.stage-panel[data-stage=\"{stage}\"]').length"
                    )
                    measurements = []
                    for screen in range(count or 0):
                        args = ", ".join(json.dumps(arg) for arg in (
                            stage, screen, expected, forbidden, PANEL_PARTS,
                            OPTIONAL_ON_SHORT_SCREENS))
                        # Shown first and measured in a call of its own: the page's scripts put
                        # things on a screen when it is shown (lesson 13's second aircraft).
                        browser.ev(f"{MEASURE}\nshowScreen({json.dumps(stage)}, {screen})")
                        measurement = browser.ev(f"{MEASURE}\nmeasureDecodeStage({args})") or {}
                        measurements.append(measurement)
                        errors = failures(page, theme, stage, measurement)
                        if errors:
                            measurement["failures"] = errors
                        name = f"{label} screen {screen + 1}" if count > 1 else label
                        failed |= verdict(not errors, name, measurement)
                    errors = step_failures(page, stage, measurements)
                    if errors:
                        failed |= verdict(False, label, {"failures": errors})
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
