# ABOUTME: Checks 800x480 fit of the seven-pip rail with tuning note and nudge, uncommitted and
# ABOUTME: committed predict rows, check rows before and after answer, and observe call labels.

import json
import sys
import tempfile
import time
from pathlib import Path

from render_scroll import connect, fence, leave_page

RENDER_CHECK = {
    "name": "lesson-surfaces",
    "pages": ("/lesson/8",),
    "scratch": False,
    "order": 130,
}

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

THEMES = ("dark", "sunlight", "red-night")
UNSCORED_NOTICE = "Saved progress unavailable — reading in unscored mode"
LONG_TUNE_REASON = "Band 200.0–250.0 MHz is outside this receiver's range"


def _render_committed_html() -> tuple[str, str, str]:
    """Render committed /lesson/8 and check-retry /lesson/2 HTML in isolated temp apps."""
    from fastapi.testclient import TestClient

    from sigint101.app import create_app
    from sigint101.hardware import RadioProbe

    def build(lesson_id, steps):
        with tempfile.TemporaryDirectory(prefix="sigint101-surfaces-html-") as tmp:
            app = create_app(
                pack_dir=REPO / "lesson_packs",
                data_dir=Path(tmp),
                probe=lambda: RadioProbe(False, "lsusb", "render check"),
            )
            with TestClient(app) as client:
                steps(client)
                return client.get(f"/lesson/{lesson_id}").text

    def late_and_missed_check(client):
        client.post("/api/stage?lesson_id=8", data={"stage": "observe"})
        client.post("/api/predict?lesson_id=8", data={"prediction": "ptt"},
                    follow_redirects=False)
        client.post("/api/check?lesson_id=8", data={"choice": "thin"},
                    follow_redirects=False)

    def revised_call(client):
        client.post("/api/predict?lesson_id=8", data={"prediction": "words"},
                    follow_redirects=False)
        client.post("/api/predict?lesson_id=8", data={"prediction": "ptt"},
                    follow_redirects=False)

    def longest_check_retry(client):
        # Lesson 2 carries the longest check prompt (137 chars) and longest combined miss whys
        # (gain + antenna = 222 chars). First answer contrast, then retry with gain.
        client.post("/api/predict?lesson_id=2", data={"prediction": "bright"},
                    follow_redirects=False)
        first = client.post("/api/check?lesson_id=2", data={"choice": "contrast"},
                            follow_redirects=False)
        second = client.post("/api/check?lesson_id=2", data={"choice": "gain"},
                             follow_redirects=False)
        if first.status_code != 303 or second.status_code != 303:
            raise RuntimeError(
                f"check retry fixture failed: {first.status_code}, {second.status_code}"
            )

    return (
        build(8, late_and_missed_check),
        build(8, revised_call),
        build(2, longest_check_retry),
    )


MEASURE_UNCOMMITTED = """
function measureUncommittedSurfaces(expectedTheme, longReason, unscoredNotice) {
  const app = document.querySelector('.app');
  const rail = document.querySelector('.rail');
  const steps = document.querySelector('.rail__steps');
  const gate = document.querySelector('.rail__gate');
  const tuning = document.querySelector('[data-lesson-tuning]');
  const tuningHead = document.querySelector('[data-lesson-tuning-head]');
  const tuningWhy = document.querySelector('[data-lesson-tuning-why]');
  const predict = document.querySelector('.stage-panel[data-stage="predict"]');
  const check = document.querySelector('.stage-panel[data-stage="check"]');
  if (!app || !rail || !steps || !gate || !tuning || !predict || !check) return null;

  function inViewport(r) {
    return r.width > 0 && r.height > 0 && r.left >= -0.5 && r.top >= -0.5 &&
           r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
  }
  function unclipped(el) {
    const r = el.getBoundingClientRect();
    if (!inViewport(r)) return false;
    const cs = getComputedStyle(el);
    if (cs.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) return false;
    if (cs.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1) return false;
    return true;
  }
  function noHorizontalOverlap(els) {
    const rects = els.map(el => el.getBoundingClientRect()).sort((a, b) => a.left - b.left);
    for (let i = 1; i < rects.length; i++) {
      if (rects[i - 1].right > rects[i].left + 0.5) return false;
    }
    return true;
  }
  function statusClearsControls(status, controls) {
    const s = status.getBoundingClientRect();
    return controls.every(control => {
      const c = control.getBoundingClientRect();
      return Math.min(s.right, c.right) <= Math.max(s.left, c.left) ||
             Math.min(s.bottom, c.bottom) <= Math.max(s.top, c.top);
    });
  }
  function visibleButtons(panel) {
    return [...panel.querySelectorAll('.predict__actions button')].filter(b =>
      b.getClientRects().length && getComputedStyle(b).visibility === 'visible');
  }
  function measureActionStage(panel, radioVal) {
    document.querySelectorAll('.stage-panel').forEach(p => { p.hidden = (p !== panel); });
    const radio = panel.querySelector(`input[type="radio"][value="${radioVal}"]`);
    if (radio) {
      radio.checked = true;
      radio.dispatchEvent(new Event('change', {bubbles: true}));
    }
    const chips = [...panel.querySelectorAll('.predict-chip')];
    const btns = visibleButtons(panel);
    const status = panel.querySelector('[data-choice-status]');
    const chipsFit = chips.length >= 3 && chips.every(c => unclipped(c));
    const btnsFit = btns.length >= 3 && btns.every(b =>
      unclipped(b) && b.getBoundingClientRect().height >= 72) && noHorizontalOverlap(btns);
    const statusFits = !!status && inViewport(status.getBoundingClientRect()) &&
      statusClearsControls(status, btns);
    const bottom = Math.round(Math.max(...btns.map(b => b.getBoundingClientRect().bottom)));
    let noticeFits = false;
    if (status) {
      const prevText = status.textContent;
      status.textContent = unscoredNotice;
      const chipsAfter = [...panel.querySelectorAll('.predict-chip')];
      const btnsAfter = visibleButtons(panel);
      const maxChipBottom = Math.max(...chipsAfter.map(c => c.getBoundingClientRect().bottom));
      const minActionTop = Math.min(
        status.getBoundingClientRect().top,
        ...btnsAfter.map(b => b.getBoundingClientRect().top)
      );
      noticeFits = chipsAfter.length >= 3 &&
        chipsAfter.every(c => unclipped(c)) &&
        maxChipBottom <= minActionTop + 0.5 &&
        inViewport(status.getBoundingClientRect()) &&
        btnsAfter.length >= 3 &&
        btnsAfter.every(b => unclipped(b) && b.getBoundingClientRect().height >= 72) &&
        noHorizontalOverlap(btnsAfter) && statusClearsControls(status, btnsAfter);
      status.textContent = prevText;
    }
    return {chipsFit, btnsFit, statusFits, noticeFits, bottom,
            statusText: status ? status.textContent.trim() : ''};
  }

  // 1. Seven-pip rail with tuning note + nudge ("Predict first — it sticks").
  tuningHead.textContent = 'Not retuned';
  tuningWhy.textContent = longReason;
  tuning.hidden = false;
  const pips = [...steps.querySelectorAll('.rail-pip')];
  const railRect = rail.getBoundingClientRect();
  const stepsRect = steps.getBoundingClientRect();
  const gateRect = gate.getBoundingClientRect();
  const tuningRect = tuning.getBoundingClientRect();
  const pipsWhole = pips.length === 7 && pips.every(pip => {
    const r = pip.getBoundingClientRect();
    return inViewport(r) &&
           pip.scrollWidth <= pip.clientWidth + 1 &&
           r.left >= stepsRect.left - 0.5 &&
           r.right <= stepsRect.right + 0.5 &&
           r.top >= railRect.top - 0.5 &&
           r.bottom <= railRect.bottom + 0.5;
  });
  const maxPipRight = Math.max(...pips.map(p => p.getBoundingClientRect().right));
  const railNoOverlap = pipsWhole &&
    inViewport(gateRect) &&
    gateRect.top >= railRect.top - 0.5 &&
    gateRect.bottom <= railRect.bottom + 0.5 &&
    maxPipRight <= gateRect.left + 0.5 &&
    gateRect.right <= tuningRect.left + 0.5 &&
    tuningRect.right <= railRect.right + 0.5;
  tuning.hidden = true;

  // 2. Uncommitted predict row & unanswered check row.
  const pred = measureActionStage(predict, 'ptt');
  const chk = measureActionStage(check, 'thin');

  return {
    theme: app.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    pipCount: pips.length,
    railNoOverlap,
    predictFits: pred.chipsFit && pred.btnsFit && pred.statusFits,
    predictNoticeFits: pred.noticeFits,
    predictWarnText: /not locked in/i.test(pred.statusText),
    predictBottom: pred.bottom,
    checkFits: chk.chipsFit && chk.btnsFit && chk.statusFits,
    checkNoticeFits: chk.noticeFits,
    checkBottom: chk.bottom,
  };
}
"""


MEASURE_COMMITTED = """
function measureCommittedSurfaces(expectedTheme, expectedPrefix) {
  const app = document.querySelector('.app');
  const predict = document.querySelector('.stage-panel[data-stage="predict"]');
  const observe = document.querySelector('.stage-panel[data-stage="observe"]');
  const check = document.querySelector('.stage-panel[data-stage="check"]');
  if (!app || !predict || !observe) return null;

  function inViewport(r) {
    return r.width > 0 && r.height > 0 && r.left >= -0.5 && r.top >= -0.5 &&
           r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
  }
  function unclipped(el) {
    const r = el.getBoundingClientRect();
    if (!inViewport(r)) return false;
    const cs = getComputedStyle(el);
    if (cs.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) return false;
    if (cs.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1) return false;
    return true;
  }
  function noHorizontalOverlap(els) {
    const rects = els.map(el => el.getBoundingClientRect()).sort((a, b) => a.left - b.left);
    for (let i = 1; i < rects.length; i++) {
      if (rects[i - 1].right > rects[i].left + 0.5) return false;
    }
    return true;
  }
  function statusClearsControls(status, controls) {
    const s = status.getBoundingClientRect();
    return controls.every(control => {
      const c = control.getBoundingClientRect();
      return Math.min(s.right, c.right) <= Math.max(s.left, c.left) ||
             Math.min(s.bottom, c.bottom) <= Math.max(s.top, c.top);
    });
  }

  // 1. Committed predict row (Prev, note, Update call, Next step).
  document.querySelectorAll('.stage-panel').forEach(p => { p.hidden = (p !== predict); });
  const predBtns = [...predict.querySelectorAll('.predict__actions button')].filter(b =>
    b.getClientRects().length && getComputedStyle(b).visibility === 'visible');
  const predNote = predict.querySelector('.predict__committed-note');
  const predChips = [...predict.querySelectorAll('.predict-chip')];
  const committedPredictFits = predChips.length >= 3 &&
    predChips.every(c => unclipped(c)) &&
    predBtns.length === 3 &&
    predBtns.every(b => unclipped(b) && b.getBoundingClientRect().height >= 72) &&
    !!predNote && inViewport(predNote.getBoundingClientRect()) &&
    noHorizontalOverlap(predBtns) && statusClearsControls(predNote, predBtns);
  const committedPredictBottom = Math.round(
    Math.max(...predBtns.map(b => b.getBoundingClientRect().bottom))
  );

  // 2. Hardware observe call label (no ellipsis truncation, no title/eyebrow overlap).
  document.querySelectorAll('.stage-panel').forEach(p => { p.hidden = (p !== observe); });
  const callEl = observe.querySelector('.observe-call');
  const titleEl = observe.querySelector('.stage-panel__title');
  const eyebrowEl = observe.querySelector('.stage-panel__eyebrow');
  const observeCallFits = !!callEl && !!titleEl && !!eyebrowEl &&
    callEl.textContent.includes(expectedPrefix) &&
    callEl.textContent.includes('They released push-to-talk') &&
    inViewport(callEl.getBoundingClientRect()) &&
    callEl.scrollWidth <= callEl.clientWidth + 1 &&
    noHorizontalOverlap([titleEl, callEl, eyebrowEl]);

  // 3. Answered check (wrong answer showing both whys + note + Try another + Complete lesson).
  let answeredCheckFits = true;
  let answeredCheckBottom = 0;
  if (check && check.querySelector('.check__result')) {
    document.querySelectorAll('.stage-panel').forEach(p => { p.hidden = (p !== check); });
    const chkBtns = [...check.querySelectorAll('.predict__actions button')].filter(b =>
      b.getClientRects().length && getComputedStyle(b).visibility === 'visible');
    const chkChips = [...check.querySelectorAll('.predict-chip')];
    const chkRadios = [...check.querySelectorAll('input[type="radio"]')];
    const result = check.querySelector('.check__result');
    const note = check.querySelector('.predict__committed-note');
    const minBtnTop = Math.min(...chkBtns.map(b => b.getBoundingClientRect().top));
    answeredCheckFits = chkChips.length >= 3 &&
      chkRadios.length === chkChips.length &&
      chkRadios.every(r => !r.disabled) &&
      chkChips.every(c => unclipped(c)) &&
      !!result && unclipped(result) &&
      result.getBoundingClientRect().bottom <= minBtnTop + 0.5 &&
      !!note && inViewport(note.getBoundingClientRect()) &&
      note.textContent.includes('First answer stays on record.') &&
      chkBtns.length === 3 &&
      chkBtns.every(b => unclipped(b) && b.getBoundingClientRect().height >= 72) &&
      noHorizontalOverlap(chkBtns) && statusClearsControls(note, chkBtns);
    answeredCheckBottom = Math.round(
      Math.max(...chkBtns.map(b => b.getBoundingClientRect().bottom))
    );
  }

  return {
    theme: app.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    committedPredictFits,
    committedPredictBottom,
    observeCallFits,
    answeredCheckFits,
    answeredCheckBottom,
  };
}
"""


MEASURE_CHECK_RETRY = """
function measureCheckRetry(expectedTheme) {
  const app = document.querySelector('.app');
  const check = document.querySelector('.stage-panel[data-stage="check"]');
  if (!app || !check) return null;
  document.querySelectorAll('.stage-panel').forEach(p => { p.hidden = (p !== check); });

  function inViewport(r) {
    return r.width > 0 && r.height > 0 && r.left >= -0.5 && r.top >= -0.5 &&
           r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
  }
  function unclipped(el) {
    const r = el.getBoundingClientRect();
    if (!inViewport(r)) return false;
    const cs = getComputedStyle(el);
    if (cs.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) return false;
    if (cs.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1) return false;
    return true;
  }
  function noHorizontalOverlap(els) {
    const rects = els.map(el => el.getBoundingClientRect()).sort((a, b) => a.left - b.left);
    for (let i = 1; i < rects.length; i++) {
      if (rects[i - 1].right > rects[i].left + 0.5) return false;
    }
    return true;
  }
  function statusClearsControls(status, controls) {
    const s = status.getBoundingClientRect();
    return controls.every(control => {
      const c = control.getBoundingClientRect();
      return Math.min(s.right, c.right) <= Math.max(s.left, c.left) ||
             Math.min(s.bottom, c.bottom) <= Math.max(s.top, c.top);
    });
  }

  const chips = [...check.querySelectorAll('.predict-chip')];
  const radios = [...check.querySelectorAll('input[type="radio"]')];
  const result = check.querySelector('.check__result');
  const note = check.querySelector('.predict__committed-note');
  const btns = [...check.querySelectorAll('.predict__actions button')].filter(b =>
    b.getClientRects().length && getComputedStyle(b).visibility === 'visible');
  const tryBtn = check.querySelector('button.btn-commit');
  const allEnabled = radios.length >= 3 && radios.every(r => !r.disabled);
  const tryInitiallyDisabled = !!tryBtn && tryBtn.disabled === true;
  let tryEnablesOnPick = false;
  const otherRadio = radios.find(r => !r.checked);
  if (otherRadio && tryBtn) {
    otherRadio.checked = true;
    otherRadio.dispatchEvent(new Event('change', {bubbles: true}));
    tryEnablesOnPick = tryBtn.disabled === false;
  }
  const minBtnTop = btns.length ? Math.min(...btns.map(b => b.getBoundingClientRect().top)) : 0;
  const checkRetryFits = chips.length >= 3 &&
    allEnabled &&
    tryInitiallyDisabled &&
    tryEnablesOnPick &&
    chips.every(c => unclipped(c)) &&
    !!result && unclipped(result) &&
    result.getBoundingClientRect().bottom <= minBtnTop + 0.5 &&
    !!note && inViewport(note.getBoundingClientRect()) &&
    note.textContent.includes('First answer stays on record.') &&
    btns.length === 3 &&
    btns.every(b => unclipped(b) && b.getBoundingClientRect().height >= 72) &&
    noHorizontalOverlap(btns) && statusClearsControls(note, btns);
  const checkRetryBottom = btns.length
    ? Math.round(Math.max(...btns.map(b => b.getBoundingClientRect().bottom)))
    : 999;

  return {
    theme: app.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    checkRetryFits,
    checkRetryBottom,
  };
}
"""


def load_page(browser, url):
    nav = browser.call("Page.navigate", {"url": fence(url)})
    if nav.get("errorText"):
        raise RuntimeError(nav["errorText"])
    for _ in range(25):
        if browser.ev("document.readyState") == "complete":
            browser.call("Runtime.evaluate", {"expression": "document.fonts.ready",
                                              "awaitPromise": True})
            return
        time.sleep(0.2)
    raise RuntimeError("page did not finish loading")


def verdict(ok, label, measures):
    print(label, json.dumps(measures))
    print(f"VERDICT: {'PASS' if ok else 'FAIL'} - {label}")
    return not ok


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride",
                     {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False})
        lesson_url = f"{console}/lesson/8"
        load_page(browser, lesson_url)
        late_html, revised_html, check_retry_html = _render_committed_html()

        failed = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")
            load_page(browser, lesson_url)
            uncomm = browser.ev(
                f"{MEASURE_UNCOMMITTED}\nmeasureUncommittedSurfaces({json.dumps(theme)}, "
                f"{json.dumps(LONG_TUNE_REASON)}, {json.dumps(UNSCORED_NOTICE)})"
            ) or {}
            uncomm_ok = (
                uncomm.get("theme") == theme
                and uncomm.get("doc") == [800, 480]
                and uncomm.get("pipCount") == 7
                and uncomm.get("railNoOverlap") is True
                and uncomm.get("predictFits") is True
                and uncomm.get("predictNoticeFits") is True
                and uncomm.get("predictWarnText") is True
                and uncomm.get("predictBottom", 999) <= 480
                and uncomm.get("checkFits") is True
                and uncomm.get("checkNoticeFits") is True
                and uncomm.get("checkBottom", 999) <= 480
            )
            failed |= verdict(uncomm_ok, f"lesson-surfaces-uncommitted {theme}", uncomm)

            for tag, html, prefix in (
                ("late", late_html, "After reveal:"),
                ("revised", revised_html, "Revised call:"),
            ):
                browser.ev(
                    f"document.open(); document.write({json.dumps(html)}); document.close();"
                )
                browser.call("Runtime.evaluate", {"expression": "document.fonts.ready",
                                                  "awaitPromise": True})
                comm = browser.ev(
                    f"{MEASURE_COMMITTED}\nmeasureCommittedSurfaces({json.dumps(theme)}, "
                    f"{json.dumps(prefix)})"
                ) or {}
                comm_ok = (
                    comm.get("theme") == theme
                    and comm.get("doc") == [800, 480]
                    and comm.get("committedPredictFits") is True
                    and comm.get("committedPredictBottom", 999) <= 480
                    and comm.get("observeCallFits") is True
                    and comm.get("answeredCheckFits") is True
                    and comm.get("answeredCheckBottom", 999) <= 480
                )
                failed |= verdict(comm_ok, f"lesson-surfaces-{tag} {theme}", comm)

            browser.ev(
                f"document.open(); document.write({json.dumps(check_retry_html)});"
                " document.close();"
            )
            browser.call("Runtime.evaluate", {"expression": "document.fonts.ready",
                                              "awaitPromise": True})
            retry = browser.ev(
                f"{MEASURE_CHECK_RETRY}\nmeasureCheckRetry({json.dumps(theme)})"
            ) or {}
            retry_ok = (
                retry.get("theme") == theme
                and retry.get("doc") == [800, 480]
                and retry.get("checkRetryFits") is True
                and retry.get("checkRetryBottom", 999) <= 480
            )
            failed |= verdict(retry_ok, f"lesson-surfaces-check-retry {theme}", retry)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
