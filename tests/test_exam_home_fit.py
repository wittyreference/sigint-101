# ABOUTME: Render the real practice exam and full-curriculum Home at the kiosk's 800x480 size.
# ABOUTME: Exercise each theme through a fenced browser and a per-worker no-radio scratch console.

import json
import random
import shutil
import socket
import threading
import time
from itertools import combinations

import pytest
import uvicorn

from sigint101.app import PACK_DIR, create_app
from sigint101.exam import build_exam
from sigint101.hardware import RadioProbe
from sigint101.solos import solo_is_audited
from sigint101.units import UNITS
from tools.render.render_check import connect, headless_chromium, leave_page, render_proxy

pytestmark = pytest.mark.slow

THEMES = {"dark": "#2ee66a", "sunlight": "#0b3d1f", "red-night": "#ff4b4b"}
VIEW = [800, 480]
SCREEN = [0, 0, *VIEW]
EPS = 0.5  # Chromium rounds client dimensions to whole pixels, but rects keep fractions.
EXAM_CASES = [
    (qid, state)
    for qid in ("T2C06", "T7B06", "T1F07", "T2A06")
    for state in ("no-skips", "with-skips")
] + [("T7B06", "last-deferred")]
EXAM_STATES = {
    "no-skips": (1, 0, 0, True),
    "with-skips": (12, 10, 1, True),
    "last-deferred": (1, 34, 1, False),
}


@pytest.fixture(scope="module")
def console_browser(tmp_path_factory):
    work = tmp_path_factory.mktemp("exam-home-fit")
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    assert chromium, "Chromium is required for the real kiosk fit checks"
    app = create_app(pack_dir=PACK_DIR, data_dir=work / "data",
                     probe=lambda: RadioProbe(False, "lsusb", "render test"))
    config = uvicorn.Config(app, host="127.0.0.1", log_level="error", ws="none")
    server = uvicorn.Server(config)
    alive, held = [], []
    with pytest.MonkeyPatch.context() as patch, socket.create_server(("127.0.0.1", 0)) as sock:
        for name in ("NO_PROXY", "no_proxy"):
            patch.setenv(name, "127.0.0.1", prepend=",")
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started, "scratch console did not start"
            with render_proxy(origin, alive) as fenced:
                patch.setenv("RENDER_FENCE", fenced)
                try:
                    with headless_chromium(chromium, work / "profile", alive, held) as port:
                        browser = connect(port, exit_check=False)
                        try:
                            browser.call("Page.enable")
                            browser.call("Emulation.setDeviceMetricsOverride", {
                                "width": 800, "height": 480,
                                "deviceScaleFactor": 1, "mobile": False,
                            })
                            yield app, browser, fenced
                        finally:
                            left = leave_page(browser)
                            if left == "kept":
                                held.append(browser.s)
                            assert left == "blank", f"scratch page did not leave for blank ({left})"
                finally:
                    for connection in held:
                        connection.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "scratch console thread did not stop"
            assert not alive, f"scratch render processes did not stop: {alive}"


def _eval(browser, expression, *, await_promise=False):
    reply = browser.call("Runtime.evaluate", {
        "expression": expression, "returnByValue": True, "awaitPromise": await_promise,
    })
    assert "exceptionDetails" not in reply, reply
    return reply["result"].get("value")


def _load(browser, url, theme):
    # The next document reads the theme on startup. The token also rules out the previous
    # document's readyState on same-URL navigations, without focusing or touching the new page.
    token = json.dumps(str(time.monotonic_ns()))
    script = browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": (
        f"localStorage.setItem('sigint101.theme', {json.dumps(theme)}); window.fitLoad = {token};"
    )})
    try:
        nav = browser.call("Page.navigate", {"url": url})
        assert not nav.get("errorText"), nav
        deadline = time.monotonic() + 10
        ready = f"window.fitLoad === {token} && document.readyState === 'complete'"
        while not _eval(browser, ready):
            assert time.monotonic() < deadline, f"page did not load: {url}"
            time.sleep(0.02)
        _eval(browser, "(async () => { await document.fonts.ready; return true; })()",
              await_promise=True)
    finally:
        browser.call("Page.removeScriptToEvaluateOnNewDocument", script)


GEOMETRY = r"""
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const edges = (r) => [r.left, r.top, r.right, r.bottom];
const rect = (el) => el.getBoundingClientRect();
const client = (el) => {
  const {left, top} = rect(el);
  const x = left + el.clientLeft, y = top + el.clientTop;
  return [x, y, x + el.clientWidth, y + el.clientHeight];
};
const coords = (el) => [el.scrollLeft, el.scrollTop];
const clean = (text) => text.trim().replace(/\s+/g, ' ');
const words = (el) => clean(el.textContent);
const visible = (el) => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
const middle = (r) => [(r.left + r.right) / 2, (r.top + r.bottom) / 2];
const hit = (el, [x, y]) => el.contains(document.elementFromPoint(x, y));
function unclipped(el, lines) {
  for (let node = el; node; node = node.parentElement) {
    const {overflowX, overflowY, display} = getComputedStyle(node);
    if (display === 'inline' || (overflowX === 'visible' && overflowY === 'visible')) continue;
    const [left, top, right, bottom] = client(node);
    if (lines.some(r => (overflowX !== 'visible' && (r.left < left - 0.5 || r.right > right + 0.5))
      || (overflowY !== 'visible' && (r.top < top - 0.5 || r.bottom > bottom + 0.5)))) return false;
  }
  return true;
}
function part(el) {
  const style = getComputedStyle(el);
  const range = document.createRange();
  range.selectNodeContents(el);
  const lines = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
  // Sample both ends of each text run as well as its center, catching clipping and
  // covering elements that a plain element rectangle would miss.
  const inkHit = unclipped(el, lines) && lines.every(r => {
    const inset = Math.min(2, r.width / 4); // Stay off a shared edge after hit-test rounding.
    const [x, y] = middle(r);
    return [r.left + inset, x, r.right - inset].every(sample => hit(el, [sample, y]));
  });
  return {box: edges(rect(el)), text: words(el), lines: lines.map(edges),
          visible: visible(el) && style.webkitTextFillColor !== 'rgba(0, 0, 0, 0)',
          font: parseFloat(style.fontSize), inkHit};
}
function page() {
  const app = $('.app'), doc = document.documentElement;
  return {path: location.pathname + location.search + location.hash,
          theme: [app.dataset.theme, doc.dataset.theme],
          accent: getComputedStyle(app).getPropertyValue('--accent').trim(),
          viewport: [innerWidth, innerHeight], doc: [doc.scrollWidth, doc.scrollHeight],
          docScroll: [...coords(document.scrollingElement), scrollX, scrollY]};
}
function control(el) {
  if (!el) return null;
  return {...part(el), href: el.getAttribute('href'), action: el.getAttribute('formaction'),
          disabled: el.matches(':disabled'), hit: hit(el, middle(rect(el))),
          form: el.getAttribute('form'), method: el.getAttribute('type'),
          noValidate: el.hasAttribute('formnovalidate')};
}
"""


def _measure(browser, js):
    return _eval(browser, f"(() => {{ {GEOMETRY}\n{js} }})()")


def _inside(box, frame):
    left, top, right, bottom = box
    return (right > left and bottom > top and frame[0] - EPS <= left
            and frame[1] - EPS <= top and right <= frame[2] + EPS and bottom <= frame[3] + EPS)


def _overlap(a, b):
    return (min(a[2], b[2]) - max(a[0], b[0]) > EPS
            and min(a[3], b[3]) - max(a[1], b[1]) > EPS)


def _part_fits(part, *frames):
    return (part["visible"] and part["lines"] and part["inkHit"]
            and all(_inside(box, frame) for frame in frames
                    for box in [part["box"], *part["lines"]]))


def _assert_page(snapshot, path, theme):
    assert snapshot["path"] == path
    assert snapshot["theme"] == [theme, theme] and snapshot["accent"] == THEMES[theme]
    assert snapshot["viewport"] == snapshot["doc"] == VIEW
    assert snapshot["docScroll"] == [0, 0, 0, 0]


def _seed_exam(app, qid, state):
    pool, store = app.state.exam_pool, app.state.exam_store
    question = pool.get(qid)
    position, answered, skipped, _ = EXAM_STATES[state]
    # Move only the selected group's entry; the sheet still has one question per Element 2 group.
    others = [q for q in build_exam(pool, rng=random.Random(306)) if q.group != question.group]
    sheet = [q.id for q in others]
    sheet.insert(position - 1, qid)
    assert len(sheet) == 35
    store.start_sim(sheet)
    if state == "last-deferred":
        store.skip_sim_question(qid)
    for earlier in others[:answered]:
        assert store.record_sim_answer(earlier.id, earlier.answer)
    if state == "with-skips":
        store.skip_sim_question(others[answered].id)
    assert len(store.sim()["skipped"]) == skipped
    return question


EXAM_LOAD = r"""
const body = $('.exam__body'), head = $('.exam-sim__head'), form = $('#exam-answer');
return {...page(), body: client(body), scroll: coords(body),
        unfocused: document.activeElement === document.body,
        form: [form.getAttribute('action'), form.getAttribute('method')],
        head: client(head), eyebrow: part($('.stage-panel__eyebrow', head)),
        score: part($('.exam-sim__score', head)), prompt: part($('.exam__question')),
        choices: $$('.exam-chip', form).map(chip => {
          const radio = $('input', chip);
          return {box: edges(rect(chip)), visible: visible(chip), tap: middle(rect(chip)),
                  hit: hit(chip, middle(rect(chip))),
                  radio: [radio.type, radio.name, radio.value, radio.disabled, radio.checked],
                  key: part($('.predict-chip__key', chip)),
                  label: part($('.predict-chip__label', chip))};
        }),
        back: control($('a.btn-back')), diagram: control($('.exam-figure__open')),
        footer: $$('.exam__foot button').map(control), hint: part($('.exam__foot .predict__hint'))};
"""


def _assert_exam_controls(snap, question, can_skip):
    back = snap["back"]
    assert back and back["href"] == "/exam" and back["text"] == "Exam"
    assert back["visible"] and back["hit"] and _inside(back["box"], SCREEN), back
    if question.figure:
        diagram = snap["diagram"]
        assert diagram and diagram["href"] == f"#figure-{question.figure}"
        assert diagram["text"] == f"Show diagram {question.figure}"
        assert diagram["hit"] and _part_fits(diagram, SCREEN, snap["body"]), diagram
    else:
        assert snap["diagram"] is None
    buttons = snap["footer"]
    assert [button["text"] for button in buttons] == (
        ["Skip", "Commit answer"] if can_skip else ["Commit answer"])
    assert snap["hint"]["text"] == "Choose one answer" and _part_fits(snap["hint"], SCREEN)
    for button in buttons:
        assert button["hit"] and _part_fits(button, SCREEN), button
        assert button["box"][3] - button["box"][1] >= 72, button
        assert (button["form"], button["method"]) == ("exam-answer", "submit")
    commit = buttons[-1]
    assert commit["disabled"] and commit["action"] is None
    if can_skip:
        skip = buttons[0]
        assert not skip["disabled"] and skip["noValidate"]
        assert skip["action"] == f"/api/exam/sim/skip?question_id={question.id}"


def _assert_exam_geometry(snap):
    body, choices = snap["body"], snap["choices"]
    outside = {c["key"]["text"]: c["box"] for c in choices if not _inside(c["box"], body)}
    assert not outside, (f"choice rectangles outside reading body {body} at load "
                         f"(left, top, right, bottom): {outside}")
    assert not any(_overlap(a["box"], b["box"]) for a, b in combinations(choices, 2)), choices
    for c in choices:
        assert c["visible"] and c["hit"] and c["box"][3] - c["box"][1] >= 72, c
        assert c["label"]["font"] >= 18, c
        for piece in (c["key"], c["label"]):
            assert _part_fits(piece, c["box"], body), (piece, c["box"], body)
        assert not any(_overlap(c["key"]["box"], line) for line in c["label"]["lines"]), c
    assert snap["prompt"]["font"] >= 18 and _part_fits(snap["prompt"], body), snap["prompt"]
    eyebrow, score = snap["eyebrow"], snap["score"]
    for part in (eyebrow, score):
        assert len(part["lines"]) == 1 and _part_fits(part, snap["head"], body), part
    assert eyebrow["box"][2] <= score["box"][0] + EPS, (eyebrow, score)
    _, eye_top, _, eye_bottom = eyebrow["lines"][0]
    _, score_top, _, score_bottom = score["lines"][0]
    assert max(eye_top, score_top) < min(eye_bottom, score_bottom), (eyebrow, score)


def _assert_tap_enables_commit(browser, app, choice):
    before = app.state.exam_store.sim()
    _eval(browser, "window.fitSubmissions = 0; document.addEventListener('submit', "
                   "() => window.fitSubmissions++, true)")
    x, y = choice["tap"]
    browser.call("Input.dispatchTouchEvent",
                 {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    after = _measure(browser, """
      return {...page(), choice: $('#exam-answer input:checked')?.value,
              commit: control($('.btn-commit')), submitted: window.fitSubmissions,
              hint: words($('.exam__foot .predict__hint')), scroll: coords($('.exam__body'))};
    """)
    assert after["path"] == "/exam/sim" and after["submitted"] == 0
    assert app.state.exam_store.sim() == before
    assert after["choice"] == choice["radio"][2] and not after["commit"]["disabled"], after
    assert after["commit"]["hit"] and _part_fits(after["commit"], SCREEN), after["commit"]
    assert after["hint"] == "Choice set. Ready to commit."
    assert after["scroll"] == [0, 0] and after["docScroll"] == [0, 0, 0, 0], after


@pytest.mark.parametrize("qid,state", EXAM_CASES, ids=["-".join(case) for case in EXAM_CASES])
@pytest.mark.parametrize("theme", THEMES)
def test_practice_exam_long_choices_fit_at_load(console_browser, theme, qid, state):
    app, browser, fenced = console_browser
    question = _seed_exam(app, qid, state)
    _load(browser, f"{fenced}/exam/sim", theme)
    snap = _measure(browser, EXAM_LOAD)
    _assert_page(snap, "/exam/sim", theme)
    position, answered, skipped, can_skip = EXAM_STATES[state]
    assert snap["form"] == [f"/api/exam/sim/answer?question_id={qid}", "post"]
    assert snap["prompt"]["text"] == question.question
    assert snap["eyebrow"]["text"] == f"PRACTICE EXAM · Question {position} of 35"
    score = f"{answered} right of {answered} answered · pass 26"
    assert snap["score"]["text"] == score + (f" · {skipped} skipped" if skipped else "")
    assert [(c["radio"], c["key"]["text"], c["label"]["text"]) for c in snap["choices"]] == [
        (["radio", "choice", letter, False, False], letter, question.options[letter])
        for letter in "ABCD"
    ]
    assert snap["unfocused"] and snap["scroll"] == [0, 0]
    _assert_exam_controls(snap, question, can_skip)
    _assert_exam_geometry(snap)
    _assert_tap_enables_commit(browser, app, snap["choices"][0])


HOME_MEASURE = r"""
const grid = $('.home-grid .tiles');
const tiles = $$('.tile', grid);
const tile = (el) => {
  const meta = $('.tile__meta', el);
  return {box: edges(rect(el)), client: client(el), visible: visible(el),
          code: words($('.tile__code', el)), href: el.getAttribute('href'),
          active: el.matches('.tile--active'), name: part($('.tile__name', el)),
          meta: {...part(meta), text: clean(meta.innerText)}}; // Exclude the idle Capstone clock.
};
"""


def _tile_copy(tile):
    return tile["code"], tile["href"], tile["name"]["text"], tile["meta"]["text"]


def _tile_fits(tile, grid):
    return (tile["visible"] and _inside(tile["box"], grid) and _inside(tile["box"], SCREEN)
            and all(_part_fits(tile[key], tile["client"], grid, SCREEN)
                    for key in ("name", "meta")))


@pytest.mark.parametrize("theme", THEMES)
def test_home_shows_three_whole_rows_then_scrolls_to_every_remaining_tile(console_browser, theme):
    app, browser, fenced = console_browser
    _load(browser, f"{fenced}/", theme)
    snap = _measure(browser, HOME_MEASURE + """
      return {...page(), grid: client(grid), scroll: coords(grid),
              overflowY: getComputedStyle(grid).overflowY, tiles: tiles.map(tile)};
    """)
    _assert_page(snap, "/", theme)
    assert snap["scroll"] == [0, 0] and snap["overflowY"] in ("auto", "scroll")
    grid, tiles = snap["grid"], snap["tiles"]
    expected = [(f"U{u.id}", f"/unit/{u.id}", u.title,
                 f"0/{sum(i in app.state.lessons for i in u.lesson_ids)}") for u in UNITS]
    if any(solo.unit_id is None and solo_is_audited(solo, app.state.solo_audits)
           for solo in app.state.solos):
        expected.append(("CAPSTONE", "/capstone", "Solo capstone", "READY"))
    expected.extend([("EXAM", "/exam", "Licence exam", "Technician study"),
                     ("OPS", "/operate", "Operator mode", "The radios, no script")])
    assert [_tile_copy(t) for t in tiles] == expected
    assert [t["code"] for t in tiles if t["active"]] == ["U1"]
    assert all(t["box"][3] - t["box"][1] >= 72 for t in tiles), tiles
    for start in (0, 3, 6):
        row = [t["box"] for t in tiles[start:start + 3]]
        assert all(abs(box[1] - row[0][1]) <= EPS for box in row), row
        assert all(a[2] <= b[0] + EPS for a, b in zip(row, row[1:])), row
        if start:
            assert max(t["box"][3] for t in tiles[start - 3:start]) <= row[0][1] + EPS, row
    assert not any(_inside(t["box"], grid) for t in tiles[9:]), "a fourth row fits at load"
    clipped_at_load = {t["code"]: t["box"] for t in tiles[:9] if not _tile_fits(t, grid)}
    first_three_rows_whole = not clipped_at_load

    for index, copy in enumerate(expected[9:], start=9):
        reached = _measure(browser, HOME_MEASURE + f"""
          const target = tiles[{index}];
          grid.scrollTop += rect(target).top - client(grid)[1];
          return {{tile: tile(target), grid: client(grid), scroll: coords(grid), ...page()}};
        """)
        assert reached["scroll"][1] > 0 and reached["docScroll"] == [0, 0, 0, 0], reached
        assert _tile_copy(reached["tile"]) == copy
        assert _tile_fits(reached["tile"], reached["grid"]), reached

    assert first_three_rows_whole, (f"Home grid client box {grid} at load clipped these tiles "
                                    f"(left, top, right, bottom): {clipped_at_load}")
