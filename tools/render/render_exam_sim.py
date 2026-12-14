# ABOUTME: Check the practice-exam (/exam/sim) 800x480 fit across seeded long cards and all themes.
# ABOUTME: Runs an isolated no-radio scratch console seeded with the 27 contract question states.

import json
import random
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from render_scroll import connect, fence, leave_page  # noqa: E402

from sigint101.app import PACK_DIR, create_app  # noqa: E402
from sigint101.exam import build_exam  # noqa: E402
from sigint101.hardware import RadioProbe  # noqa: E402

RENDER_CHECK = {
    "name": "exam_sim",
    "pages": ("/exam",),
    "scratch": True,
    "order": 136,
}

THEMES = ("dark", "sunlight", "red-night")
THEME_ACCENTS = {"dark": "#2ee66a", "sunlight": "#0b3d1f", "red-night": "#ff4b4b"}
EXAM_CASES = [
    (qid, state)
    for qid, states in (
        ("T2C06", ("no-skips", "with-skips")),
        ("T7B06", ("no-skips", "with-skips", "last-deferred")),
        ("T1F07", ("no-skips", "with-skips")),
        ("T2A06", ("no-skips", "with-skips")),
    )
    for state in states
]
EXAM_STATES = {
    "no-skips": (1, 0, 0, True),
    "with-skips": (12, 10, 1, True),
    "last-deferred": (1, 34, 1, False),
}

EXAM_SIM_MEASURE = r"""
function measureExamSim(qid, state, expectedTheme, expected) {
  const EPS = 0.5;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const rect = (el) => el.getBoundingClientRect();
  const edges = (r) => [r.left, r.top, r.right, r.bottom];
  const client = (el) => {
    const {left, top} = rect(el);
    const x = left + el.clientLeft, y = top + el.clientTop;
    return [x, y, x + el.clientWidth, y + el.clientHeight];
  };
  const clean = (t) => t.trim().replace(/\s+/g, ' ');
  const words = (el) => clean(el.textContent);
  const visible = (el) => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const middle = (r) => [(r.left + r.right) / 2, (r.top + r.bottom) / 2];
  const hit = (el, [x, y]) => el.contains(document.elementFromPoint(x, y));
  const inside = (box, frame) => (
    box[2] > box[0] && box[3] > box[1] &&
    frame[0] - EPS <= box[0] && frame[1] - EPS <= box[1] &&
    box[2] <= frame[2] + EPS && box[3] <= frame[3] + EPS
  );
  const overlap = (a, b) => (
    Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > EPS &&
    Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > EPS
  );
  function unclipped(el, lines) {
    for (let node = el; node; node = node.parentElement) {
      const {overflowX, overflowY, display} = getComputedStyle(node);
      if (display === 'inline' || (overflowX === 'visible' && overflowY === 'visible')) continue;
      const [left, top, right, bottom] = client(node);
      if (lines.some(r =>
        (overflowX !== 'visible' && (r.left < left - EPS || r.right > right + EPS)) ||
        (overflowY !== 'visible' && (r.top < top - EPS || r.bottom > bottom + EPS))
      )) return false;
    }
    return true;
  }
  function part(el) {
    if (!el) return null;
    const style = getComputedStyle(el);
    const range = document.createRange();
    range.selectNodeContents(el);
    const lines = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
    const inkHit = unclipped(el, lines) && lines.every(r => {
      const inset = Math.min(2, r.width / 4);
      const [x, y] = middle(r);
      return [r.left + inset, x, r.right - inset].every(sample => hit(el, [sample, y]));
    });
    return {
      box: edges(rect(el)),
      text: words(el),
      lines: lines.map(edges),
      visible: visible(el) && style.webkitTextFillColor !== 'rgba(0, 0, 0, 0)',
      font: parseFloat(style.fontSize),
      inkHit,
    };
  }
  const partFits = (p, ...frames) => (
    Boolean(p) && p.visible && p.lines.length > 0 && p.inkHit &&
    frames.every(frame => [p.box, ...p.lines].every(b => inside(b, frame)))
  );

  const app = $('.app');
  const doc = document.documentElement;
  const body = $('.exam__body');
  const head = $('.exam-sim__head');
  const form = $('#exam-answer');
  if (!app || !body || !head || !form) return null;

  // Snapshot the unchosen load state before any focus, tap, or scroll.
  const screen = [0, 0, innerWidth, innerHeight];
  const bodyBox = client(body);
  const headBox = client(head);
  const bodyScrollTop = body.scrollTop;
  const bodyScrollLeft = body.scrollLeft;
  const docScrolled = (
    document.scrollingElement.scrollLeft !== 0 ||
    document.scrollingElement.scrollTop !== 0 ||
    scrollX !== 0 || scrollY !== 0
  );
  const path = location.pathname + location.search + location.hash;
  const themeOk = (
    app.dataset.theme === expectedTheme &&
    doc.dataset.theme === expectedTheme &&
    getComputedStyle(app).getPropertyValue('--accent').trim() === expected.accent
  );
  const formOk = (
    form.getAttribute('action') === `/api/exam/sim/answer?question_id=${qid}` &&
    form.getAttribute('method') === 'post' &&
    document.activeElement === document.body
  );

  const eyebrow = part($('.stage-panel__eyebrow', head));
  const score = part($('.exam-sim__score', head));
  const headSingleRow = (
    Boolean(eyebrow && score) &&
    eyebrow.text === expected.eyebrow &&
    score.text === expected.score &&
    eyebrow.lines.length === 1 && score.lines.length === 1 &&
    partFits(eyebrow, headBox, bodyBox) &&
    partFits(score, headBox, bodyBox) &&
    eyebrow.box[2] <= score.box[0] + EPS &&
    Math.max(eyebrow.lines[0][1], score.lines[0][1]) <
      Math.min(eyebrow.lines[0][3], score.lines[0][3])
  );

  const prompt = part($('.exam__question'));
  const promptOk = (
    Boolean(prompt) &&
    prompt.text === expected.prompt &&
    prompt.font >= 18 &&
    partFits(prompt, bodyBox)
  );

  const chipEls = $$('.exam-chip', form);
  const choices = chipEls.map(chip => {
    const radio = $('input', chip);
    return {
      el: chip,
      box: edges(rect(chip)),
      visible: visible(chip),
      hit: hit(chip, middle(rect(chip))),
      radio: radio ? [radio.type, radio.name, radio.value, radio.disabled, radio.checked] : null,
      key: part($('.predict-chip__key', chip)),
      label: part($('.predict-chip__label', chip)),
    };
  });

  const letters = ['A', 'B', 'C', 'D'];
  const mappingOk = (
    choices.length === 4 &&
    choices.every((c, i) => {
      const letter = letters[i];
      return (
        c.radio &&
        c.radio[0] === 'radio' && c.radio[1] === 'choice' &&
        c.radio[2] === letter && !c.radio[3] && !c.radio[4] &&
        c.key && c.key.text === letter &&
        c.label && c.label.text === expected.options[letter]
      );
    })
  );

  let chipsOverlap = false;
  for (let i = 0; i < choices.length; i++) {
    for (let j = i + 1; j < choices.length; j++) {
      if (overlap(choices[i].box, choices[j].box)) chipsOverlap = true;
    }
  }

  const choiceKeysVisible = (
    choices.length === 4 &&
    choices.every(c => (
      partFits(c.key, c.box, bodyBox) &&
      c.label && !c.label.lines.some(line => overlap(c.key.box, line))
    ))
  );
  const choiceTextVisible = (
    choices.length === 4 &&
    choices.every(c => (
      c.label && c.label.font >= 18 &&
      partFits(c.label, c.box, bodyBox) &&
      c.key && !c.label.lines.some(line => overlap(c.key.box, line))
    ))
  );

  const choicesFitInBody = (
    themeOk && formOk && promptOk && mappingOk && !docScrolled &&
    !chipsOverlap && choices.length === 4 &&
    choices.every(c => (
      c.visible && c.hit && c.box[3] - c.box[1] >= 72 && inside(c.box, bodyBox)
    ))
  );

  const cdBottom = choices.length >= 4
    ? Math.max(choices[2].box[3], choices[3].box[3])
    : 0;

  const backEl = $('a.btn-back');
  const back = part(backEl);
  const backOk = (
    Boolean(backEl && back) &&
    backEl.getAttribute('href') === '/exam' &&
    back.text === 'Exam' &&
    back.visible && hit(backEl, middle(rect(backEl))) && inside(back.box, screen)
  );

  const diagramEl = $('.exam-figure__open');
  let diagramOk = true;
  if (expected.figure) {
    const diagram = part(diagramEl);
    diagramOk = (
      Boolean(diagramEl && diagram) &&
      diagramEl.getAttribute('href') === `#figure-${expected.figure}` &&
      diagram.text === `Show diagram ${expected.figure}` &&
      hit(diagramEl, middle(rect(diagramEl))) &&
      partFits(diagram, screen, bodyBox)
    );
  } else {
    diagramOk = diagramEl === null;
  }

  const footBtns = $$('.exam__foot button');
  const expectedBtns = expected.canSkip ? ['Skip', 'Commit answer'] : ['Commit answer'];
  const hint = part($('.exam__foot .predict__hint'));
  let footFits = (
    backOk && diagramOk &&
    Boolean(hint) && hint.text === 'Choose one answer' && partFits(hint, screen) &&
    footBtns.length === expectedBtns.length &&
    footBtns.every((btn, i) => {
      const p = part(btn);
      const r = rect(btn);
      return (
        p && p.text === expectedBtns[i] &&
        hit(btn, middle(r)) && partFits(p, screen) &&
        r.bottom - r.top >= 72 &&
        btn.getAttribute('form') === 'exam-answer' &&
        btn.getAttribute('type') === 'submit'
      );
    })
  );
  if (footFits) {
    const commitBtn = footBtns[footBtns.length - 1];
    if (!commitBtn.matches(':disabled') || commitBtn.getAttribute('formaction') !== null) {
      footFits = false;
    }
    if (expected.canSkip) {
      const skipBtn = footBtns[0];
      if (skipBtn.matches(':disabled') || !skipBtn.hasAttribute('formnovalidate') ||
          skipBtn.getAttribute('formaction') !== `/api/exam/sim/skip?question_id=${qid}`) {
        footFits = false;
      }
    }
  }

  // Only after the unchosen snapshot fits, tap the first choice and verify Commit enables without
  // submitting or scrolling.
  if (choicesFitInBody && footFits && bodyScrollTop === 0 && bodyScrollLeft === 0) {
    let submitted = 0;
    const onSubmit = (ev) => { submitted += 1; ev.preventDefault(); };
    document.addEventListener('submit', onSubmit, true);
    choices[0].el.click();
    document.removeEventListener('submit', onSubmit, true);
    const commitBtn = $('.btn-commit');
    const commitPart = part(commitBtn);
    const afterHint = words($('.exam__foot .predict__hint'));
    const checked = $('#exam-answer input:checked');
    const afterDocScrolled = (
      document.scrollingElement.scrollLeft !== 0 ||
      document.scrollingElement.scrollTop !== 0 ||
      scrollX !== 0 || scrollY !== 0
    );
    if (submitted !== 0 || !checked || checked.value !== 'A' ||
        !commitBtn || commitBtn.matches(':disabled') ||
        !hit(commitBtn, middle(rect(commitBtn))) || !partFits(commitPart, screen) ||
        afterHint !== 'Choice set. Ready to commit.' ||
        body.scrollTop !== 0 || body.scrollLeft !== 0 || afterDocScrolled) {
      footFits = false;
    }
  }

  return {
    qid,
    state,
    theme: app.dataset.theme,
    path,
    doc: [doc.scrollWidth, doc.scrollHeight],
    viewport: [innerWidth, innerHeight],
    choicesFitInBody,
    bodyBottom: bodyBox[3],
    cdBottom,
    headSingleRow,
    footFits,
    choiceKeysVisible,
    choiceTextVisible,
    bodyScrollTop,
    bodyScrollLeft,
  };
}
"""


def _seed_exam(app, qid: str, state: str):
    pool, store = app.state.exam_pool, app.state.exam_store
    question = pool.get(qid)
    position, answered, skipped, _ = EXAM_STATES[state]
    others = [q for q in build_exam(pool, rng=random.Random(306)) if q.group != question.group]
    sheet = [q.id for q in others]
    sheet.insert(position - 1, qid)
    store.start_sim(sheet)
    if state == "last-deferred":
        store.skip_sim_question(qid)
    for earlier in others[:answered]:
        store.record_sim_answer(earlier.id, earlier.answer)
    if state == "with-skips":
        store.skip_sim_question(others[answered].id)
    return question


def _run_server(data_dir: Path):
    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=data_dir,
        probe=lambda: RadioProbe(False, "lsusb", "render check"),
    )
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", log_level="error", ws="none")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not server.started:
        listener.close()
        raise RuntimeError("scratch exam-sim console did not start")
    return server, thread, listener, base, app


def _stop_server(server, thread, listener):
    server.should_exit = True
    thread.join(timeout=5)
    listener.close()


def load_page(browser, url: str):
    # Mark the current document so same-URL navigations (/exam/sim -> /exam/sim) wait for the new
    # document rather than reading the previous card's complete readyState.
    browser.ev("window.__examSimPrev = true")
    nav = browser.call("Page.navigate", {"url": fence(url)})
    if nav.get("errorText"):
        raise RuntimeError(nav["errorText"])
    for _ in range(100):
        if browser.ev("document.readyState") == "complete" and not browser.ev(
            "Boolean(window.__examSimPrev)"
        ):
            browser.call(
                "Runtime.evaluate",
                {"expression": "document.fonts.ready", "awaitPromise": True},
            )
            return
        time.sleep(0.05)
    raise RuntimeError("page did not finish loading")


def verdict(ok: bool, label: str, measures: dict) -> bool:
    print(label, json.dumps(measures))
    print(f"VERDICT: {'PASS' if ok else 'FAIL'} - {label}")
    return not ok


def _exam_sim_ok(measure: dict, qid: str, state: str, theme: str) -> bool:
    body_bottom = measure.get("bodyBottom")
    cd_bottom = measure.get("cdBottom")
    return (
        measure.get("qid") == qid
        and measure.get("state") == state
        and measure.get("theme") == theme
        and measure.get("path") == "/exam/sim"
        and measure.get("doc") == [800, 480]
        and measure.get("viewport") == [800, 480]
        and measure.get("choicesFitInBody") is True
        and isinstance(body_bottom, (int, float))
        and isinstance(cd_bottom, (int, float))
        and 0 < cd_bottom <= body_bottom + 0.5
        and measure.get("headSingleRow") is True
        and measure.get("footFits") is True
        and measure.get("choiceKeysVisible") is True
        and measure.get("choiceTextVisible") is True
        and measure.get("bodyScrollTop") == 0
        and measure.get("bodyScrollLeft") == 0
    )


def main(_console=None):
    browser = connect()
    failed = False
    try:
        browser.call("Page.enable")
        browser.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False},
        )
        with tempfile.TemporaryDirectory(prefix="sigint101-exam-sim-render-") as tmp:
            server, thread, listener, base, app = _run_server(Path(tmp))
            try:
                load_page(browser, f"{base}/")
                for theme in THEMES:
                    browser.ev(
                        f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})"
                    )
                    for qid, state in EXAM_CASES:
                        question = _seed_exam(app, qid, state)
                        position, answered, skipped, can_skip = EXAM_STATES[state]
                        score = f"{answered} right of {answered} answered · pass 26"
                        if skipped:
                            score += f" · {skipped} skipped"
                        expected = {
                            "accent": THEME_ACCENTS[theme],
                            "eyebrow": (
                                f"Question {position} of 35 · skipped earlier"
                                if state == "last-deferred"
                                else f"PRACTICE EXAM · Question {position} of 35"
                            ),
                            "score": score,
                            "prompt": question.question,
                            "options": dict(question.options),
                            "figure": question.figure,
                            "canSkip": can_skip,
                        }
                        load_page(browser, f"{base}/exam/sim")
                        args = ", ".join(map(json.dumps, (qid, state, theme)))
                        expected_json = json.dumps(expected)
                        measure = (
                            browser.ev(
                                f"{EXAM_SIM_MEASURE}\nmeasureExamSim({args}, {expected_json})"
                            )
                            or {}
                        )
                        failed |= verdict(
                            _exam_sim_ok(measure, qid, state, theme),
                            f"exam sim {qid} {state} {theme}",
                            measure,
                        )
            finally:
                _stop_server(server, thread, listener)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
