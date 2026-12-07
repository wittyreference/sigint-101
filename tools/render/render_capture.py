# ABOUTME: Checks Capture and its Waterfall key at 800x480 in the three kiosk themes.
# ABOUTME: Feeds fixture status to the browser while the shared proxy fences the console.

import json
import sys

from render_logbook import THEMES, load_page, verdict
from render_scroll import connect, leave_page

RENDER_CHECK = {
    "name": "capture",
    "pages": ("/capture", "/operate/waterfall"),
    "scratch": False,
    "order": 131,
}

FIVE_CLIPS = [
    {"id": f"c-20261202t172401z-{'1' * 32}", "bytes": 4_700_000},
    {"id": f"c-20261202t172501z-{'2' * 32}", "bytes": 4_800_000},
    {"id": f"c-20261202t172601z-{'3' * 32}", "bytes": 4_850_000},
    {"id": f"c-20261202t172701z-{'4' * 32}", "bytes": 4_900_000},
    {"id": f"c-20261202t172801z-{'5' * 32}", "bytes": 5_000_000},
]
FULL_QUOTA_REASON = "Capture storage is full: 25 MB capture quota"
FULL_QUOTA_REFUSAL = f"{FULL_QUOTA_REASON} Delete a saved clip to make room."

STUB = r"""
(() => {
  const original = window.fetch;
  window.fetch = (address, options) => {
    const path = new URL(address, location.href).pathname;
    if (path.startsWith('/api/capture')) {
      const clips = JSON.parse(sessionStorage.getItem('capture-fixture-clips') || '[]');
      const state = sessionStorage.getItem('capture-fixture-state');
      const lastSaved = clips.length ? clips[clips.length - 1]
        : (state === 'saved' ? {} : null);
      if (path === '/api/capture/delete' && clips.length) {
        return new Promise(() => {});
      }
      if (path === '/api/capture/start' && clips.length) {
        return Promise.resolve(new Response(JSON.stringify({
          state: 'idle',
          confirmed: {hz: 433921017, gain: '19.7'},
          tune: {hz: 433921017, gain: '19.7'},
          last_saved: lastSaved,
          reason: 'Capture storage is full: 25 MB capture quota',
          clips,
        }), {status: 507, headers: {'content-type': 'application/json'}}));
      }
      return Promise.resolve(new Response(JSON.stringify({
        state,
        confirmed: {hz: 433921017, gain: '19.7'},
        tune: {hz: 433921017, gain: '19.7'},
        last_saved: lastSaved,
        reason: sessionStorage.getItem('capture-fixture-reason'),
        clips,
      }), {headers: {'content-type': 'application/json'}}));
    }
    return original(address, options);
  };
})()
"""

MEASURE = r"""
(() => {
  const within = (el) => {
    const r = el?.getBoundingClientRect();
    return !!r && r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 &&
           r.right <= innerWidth && r.bottom <= innerHeight &&
           el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
  };
  const pick = (selector) => document.querySelector(selector);
  const control = (selector, minHeight = 64, maxHeight = 80) => {
    const el = pick(selector);
    const height = el?.getBoundingClientRect().height || 0;
    return within(el) && height >= minHeight && height <= maxHeight;
  };
  const disjoint = (els) => {
    const boxes = els.filter(el => el && el.getClientRects().length)
      .map(el => el.getBoundingClientRect());
    return boxes.every((a, i) => boxes.slice(i + 1).every(b =>
      a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
  };
  const oneLine = (row) => {
    const meta = row.querySelector('.capture__clip-meta');
    if (!within(row) || !within(meta)) return false;
    const range = document.createRange();
    range.selectNodeContents(meta);
    return range.getClientRects().length === 1;
  };
  const boxSize = (el) => {
    const r = el?.getBoundingClientRect();
    return r ? [Number(r.width.toFixed(1)), Number(r.height.toFixed(1))] : [0, 0];
  };
  const law = pick('.capture__law');
  const bar = pick('.statusbar');
  const barRect = bar.getBoundingClientRect();
  const fitsBar = el => {
    if (!within(el)) return false;
    const box = el.getBoundingClientRect();
    return box.left >= barRect.left && box.top >= barRect.top &&
      box.right <= barRect.right && box.bottom <= barRect.bottom;
  };
  const siblingsFit = parent => {
    const shown = [...parent.children].filter(el => el.getClientRects().length);
    if (!shown.every(fitsBar)) return false;
    const boxes = shown.map(el => el.getBoundingClientRect());
    return boxes.every((a, i) => boxes.slice(i + 1).every(b =>
      a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
  };
  const status = pick('[data-capture-state]');
  const saved = pick('[data-capture-saved]');
  const list = pick('[data-capture-clips]');
  const clipRows = [...(list?.children || [])];
  const visibleRows = clipRows.filter(row => row.getClientRects().length);
  const confirmRow = clipRows.find(row => row.querySelector('.capture__clip-confirm'));
  const confirmButtons = confirmRow ? [...confirmRow.querySelectorAll('button')] : [];
  const confirmDelete = confirmButtons.find(b => b.textContent.trim() === 'Delete');
  const confirmKeep = confirmButtons.find(b => b.textContent.trim() === 'Keep');
  return {
    theme: pick('.app').dataset.theme,
    width: document.documentElement.scrollWidth,
    height: document.documentElement.scrollHeight,
    back: control('.btn-back', 53, 56),
    capture: law ? {
      record: control('[data-capture-start]'),
      stop: control('[data-capture-stop]'),
      law: within(law) && parseFloat(getComputedStyle(law).fontSize) >= 18 &&
        law.textContent.includes('2511(1)(a)') && law.textContent.includes('605(a)') &&
        law.getAttribute('href').startsWith('/law'),
      lawHeight: boxSize(law)[1],
      state: status.textContent,
      status: within(status),
      discard: pick('[data-capture-stop]').textContent === 'Stop and discard',
      noOverlap: disjoint([
        pick('[data-capture-tune]'),
        saved,
        status,
        pick('.capture__actions'),
        list,
        law,
      ]) && disjoint(visibleRows),
      clips: {
        count: clipRows.length,
        inView: visibleRows.length === clipRows.length && visibleRows.every(within),
        oneLine: clipRows.filter(r => r !== confirmRow).every(oneLine),
        savedVisible: !!saved && !saved.hidden && within(saved),
      },
      confirm: confirmRow ? {
        inView: within(confirmRow),
        meta: within(confirmRow.querySelector('.capture__clip-meta')),
        prompt: within(confirmRow.querySelector('.capture__clip-confirm')),
        deleteInView: within(confirmDelete),
        deleteWidth: boxSize(confirmDelete)[0],
        deleteHeight: boxSize(confirmDelete)[1],
        keepInView: within(confirmKeep),
        keepWidth: boxSize(confirmKeep)[0],
        keepHeight: boxSize(confirmKeep)[1],
        noOverlap: disjoint([
          confirmRow.querySelector('.capture__clip-copy')
            || confirmRow.querySelector('.capture__clip-confirm'),
          confirmRow.querySelector('.capture__clip-actions'),
        ]) && disjoint(confirmButtons),
      } : null,
    } : null,
    entry: control('a.capture-link', 53, 56),
    header: barRect.width === 800 && barRect.height === 56 && within(bar) &&
      siblingsFit(bar) && siblingsFit(pick('.statusbar__status')) &&
      siblingsFit(pick('.statusbar__readouts')) &&
      ['.btn-back', 'a.capture-link', 'a[href="/logbook"]', 'a[href="/field"]', '.btn-theme']
        .every(selector => control('.statusbar ' + selector, 53, 56) &&
          fitsBar(pick('.statusbar ' + selector))),
  };
})()
"""


def _wait_measure(browser, ready):
    measure = browser.ev(MEASURE)
    for _ in range(5):
        if ready(measure):
            return measure
        browser.call("Runtime.evaluate", {
            "expression": "new Promise(resolve => setTimeout(resolve, 200))",
            "awaitPromise": True,
        })
        measure = browser.ev(MEASURE)
    return measure


def _capture_ok(measure, theme, expected, *, discard=False):
    capture = measure["capture"]
    return (
        measure["theme"] == theme
        and measure["width"] == 800
        and measure["height"] == 480
        and measure["back"]
        and all(capture[key] for key in ("record", "stop", "law", "status", "noOverlap"))
        and capture["lawHeight"] >= 64
        and capture["state"] == expected
        and capture["discard"] == discard
    )


def _five_clips_ok(measure, theme, expected, *, confirming=False):
    if not _capture_ok(measure, theme, expected):
        return False
    capture = measure["capture"]
    clips = capture["clips"]
    if not (clips["count"] == 5 and clips["inView"] and clips["oneLine"]
            and clips["savedVisible"]):
        return False
    confirm = capture["confirm"]
    if not confirming:
        return confirm is None
    return (
        confirm is not None
        and confirm["inView"]
        and confirm["meta"]
        and confirm["prompt"]
        and confirm["noOverlap"]
        and confirm["deleteInView"]
        and confirm["deleteWidth"] >= 64
        and confirm["deleteHeight"] >= 64
        and confirm["keepInView"]
        and confirm["keepWidth"] >= 64
        and confirm["keepHeight"] >= 64
    )


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride", {
            "width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False,
        })
        browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": STUB})
        load_page(browser, f"{console}/operate/waterfall")
        failures = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")
            load_page(browser, f"{console}/operate/waterfall")
            rack = browser.ev(MEASURE)
            screens = {}
            browser.ev(f"sessionStorage.setItem('capture-fixture-clips', {json.dumps('[]')})")
            for state, expected, reason in (
                ("idle", "Ready to record", ""),
                ("recording", "Recording…", ""),
                ("saving", "Saving…", ""),
                ("saved", "Capture saved", ""),
                ("error", "no RTL-SDR on the USB bus", "no RTL-SDR on the USB bus"),
                ("error", FULL_QUOTA_REASON, FULL_QUOTA_REASON),
                ("error", "Capture storage is full: keep 64 MiB free",
                 "Capture storage is full: keep 64 MiB free"),
            ):
                browser.ev(f"sessionStorage.setItem('capture-fixture-state', {json.dumps(state)})")
                browser.ev(
                    f"sessionStorage.setItem('capture-fixture-reason', {json.dumps(reason)})")
                load_page(browser, f"{console}/capture")
                screens[expected] = _wait_measure(
                    browser, lambda m, exp=expected: m["capture"]["state"] == exp)

            browser.ev(f"sessionStorage.setItem('capture-fixture-state', {json.dumps('idle')})")
            browser.ev(f"sessionStorage.setItem('capture-fixture-reason', {json.dumps('')})")
            browser.ev(
                "sessionStorage.setItem('capture-fixture-clips', "
                f"{json.dumps(json.dumps(FIVE_CLIPS))})")
            load_page(browser, f"{console}/capture")
            five_idle = _wait_measure(
                browser,
                lambda m: m["capture"]["state"] == "Ready to record"
                and m["capture"]["clips"]["count"] == 5,
            )
            browser.ev("document.querySelector('[data-capture-start]').click()")
            five_refused = _wait_measure(
                browser, lambda m: m["capture"]["state"] == FULL_QUOTA_REFUSAL)
            browser.ev("document.querySelector('[data-capture-clips] li button').click()")
            five_confirm = _wait_measure(
                browser, lambda m: m["capture"]["confirm"] is not None)
            five_clips = {
                "idle": five_idle,
                "refused": five_refused,
                "confirm": five_confirm,
            }

            ok = (rack["theme"] == theme and rack["width"] == 800 and rack["height"] == 480
                  and rack["back"] and rack["entry"] and rack["header"])
            for expected, measure in screens.items():
                ok &= _capture_ok(measure, theme, expected, discard=(expected == "Saving…"))
            ok &= _five_clips_ok(five_idle, theme, "Ready to record")
            ok &= _five_clips_ok(five_refused, theme, FULL_QUOTA_REFUSAL)
            ok &= _five_clips_ok(five_confirm, theme, FULL_QUOTA_REFUSAL, confirming=True)
            failures |= verdict(
                ok, f"capture {theme}",
                {"rack": rack, "capture": screens, "five_clips": five_clips},
            )
        return int(failures)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
