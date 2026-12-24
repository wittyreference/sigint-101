# ABOUTME: Render the real practice exam and full-curriculum Home at the kiosk's 800x480 size.
# ABOUTME: Exercise each theme through a fenced browser and a per-worker no-radio scratch console.

import json
import random
import shutil
import socket
import sqlite3
import threading
import time
from contextlib import closing
from itertools import combinations
from urllib.parse import urlencode

import pytest
import uvicorn
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.exam import build_exam
from sigint101.hardware import RadioProbe
from sigint101.lora import LoRaListener
from sigint101.progress import Progress
from sigint101.safety import ANTENNA_NOTICE
from sigint101.solos import SOLO_KIND, solo_is_audited
from sigint101.units import UNITS
from tests.test_gallery_qa_nav2 import (
    CAPSTONE_TITLE,
    SOLO_GOAL,
    SOLO_NOTICE,
    TOPIC_TITLES,
    _finish_practice_exam,
)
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
    data = work / "data"
    data.mkdir(mode=0o700)
    now = [time.time()]

    def no_lora(*_):
        raise OSError("render test has no LoRa link")

    app = create_app(pack_dir=PACK_DIR, data_dir=data, clock=lambda: now[0],
                     probe=lambda: RadioProbe(False, "lsusb", "render test"),
                     list_devices=lambda: (), lora_factory=lambda: LoRaListener(connect=no_lora))
    app.state.render_clock = now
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
    expected_eyebrow = (
        f"Question {position} of 35 · skipped earlier"
        if state == "last-deferred"
        else f"PRACTICE EXAM · Question {position} of 35"
    )
    assert snap["eyebrow"]["text"] == expected_eyebrow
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


EXAM_HEAD_MEASURE = r"""
const body = $('.exam__body'), head = $('.exam-sim__head');
return {...page(), body: client(body), head: client(head),
        eyebrow: part($('.stage-panel__eyebrow', head)),
        score: part($('.exam-sim__score', head))};
"""


def _check_skipped_eyebrow_fit(snap, expected_eyebrow, label):
    eyebrow, score = snap["eyebrow"], snap["score"]
    errs = []
    if eyebrow["text"] != expected_eyebrow:
        errs.append(f"{label}: eyebrow {eyebrow['text']!r} != {expected_eyebrow!r}")
    for name, item in (("eyebrow", eyebrow), ("score", score)):
        if len(item["lines"]) != 1 or not _part_fits(item, snap["head"], snap["body"]):
            errs.append(f"{label}: {name} does not fit on one line ({item!r})")
    if eyebrow["box"][2] > score["box"][0] + EPS:
        errs.append(f"{label}: eyebrow {eyebrow['box']} crosses score {score['box']}")
    if eyebrow["lines"] and score["lines"]:
        _, eye_top, _, eye_bottom = eyebrow["lines"][0]
        _, score_top, _, score_bottom = score["lines"][0]
        if max(eye_top, score_top) >= min(eye_bottom, score_bottom):
            errs.append(f"{label}: eyebrow and score not on same line ({eyebrow}, {score})")
    return errs


def test_practice_exam_skipped_earlier_cue_fits(console_browser):
    app, browser, fenced = console_browser
    question = _seed_exam(app, "T7B06", "last-deferred")
    expected_eyebrow = "Question 1 of 35 · skipped earlier"
    failures = []

    for theme in THEMES:
        _load(browser, f"{fenced}/exam/sim", theme)
        snap = _measure(browser, EXAM_HEAD_MEASURE)
        _assert_page(snap, "/exam/sim", theme)
        failures.extend(_check_skipped_eyebrow_fit(snap, expected_eyebrow, f"/exam/sim [{theme}]"))

    assert app.state.exam_store.record_sim_answer("T7B06", question.answer)
    review_path = "/exam/sim/review/T7B06"
    for theme in THEMES:
        _load(browser, f"{fenced}{review_path}", theme)
        snap = _measure(browser, EXAM_HEAD_MEASURE)
        _assert_page(snap, review_path, theme)
        failures.extend(
            _check_skipped_eyebrow_fit(snap, expected_eyebrow, f"{review_path} [{theme}]")
        )

    assert not failures, "\n".join(failures)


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
    expected = [(f"U{pos}", f"/unit/{u.id}", u.title,
                 f"0/{sum(i in app.state.lessons for i in u.lesson_ids)}")
                for pos, u in enumerate((u for u in UNITS if u.id != 2), start=1)]
    if any(solo.unit_id is None and solo_is_audited(solo, app.state.solo_audits)
           for solo in app.state.solos):
        expected.append(("CAPSTONE", "/capstone", "Solo capstone", "READY"))
    expected.extend([("EXAM", "/exam", "License exam", "Technician study"),
                     ("OPS", "/operate", "Operator mode", "The radios, no script")])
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

    actual = [_tile_copy(t) for t in tiles]
    for index, copy in enumerate(actual[9:], start=9):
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
    _check_controls(_measure(browser, """
      return ['.btn-exit', 'a[href="/bands"]', '[data-theme-toggle]'].map(s => {
        const el = $(s);
        return el && {box: edges(rect(el)), visible: visible(el), hit: hit(el, middle(rect(el)))};
      });
    """))
    assert actual == expected, actual


def _check_controls(controls):
    for control in controls:
        assert control and control["visible"] and control["hit"], ("unreachable control", control)
        assert _inside(control["box"], SCREEN), ("clipped control", control)


CONTROLS = """
const position = el => el && {
  box: edges(rect(el)), visible: visible(el), hit: hit(el, middle(rect(el))),
};
"""


def _send_controls(browser):
    return _measure(browser, CONTROLS + """
      const strip = $('[data-lora-send-permit]');
      const antenna = $('[data-safety-notice]', strip);
      const nav = $$('.stage-panel:not([hidden]) .stage-foot [data-nav]');
      return {...page(), controls: [$('.btn-back'), $('[data-lora-send]', strip),
              $('[data-lora-destination]', strip), $('[data-lora-outcome]', strip),
              ...nav.filter(visible)].map(position),
              antenna: antenna && part(antenna), sendCount: $$('[data-lora-send]').length,
              retired: $$('[data-lora-legal], a[href^="/law"]').length};
    """)


def _check_send(snap):
    assert snap["sendCount"] == 1
    assert snap["antenna"] and ANTENNA_NOTICE in snap["antenna"]["text"], (
        "missing antenna protection notice"
    )
    assert _part_fits(snap["antenna"], SCREEN), snap["antenna"]
    _check_controls(snap["controls"])


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("path", ["/operate/lora", "/lesson/28"], ids=["rack", "try"])
def test_b_send_surfaces_render_with_antenna_destination_and_outcome(console_browser, theme, path):
    app, browser, fenced = console_browser
    if path == "/lesson/28":
        app.state.progress.record_stage(28, "try", app.state.lessons[28].stage_order.index("try"))
    _load(browser, f"{fenced}{path}", theme)
    # The browser is fenced from apps' APIs. Exercise the real outcome slot using a representative
    # readback. Route-level tests separately exercise the actual radio handoff and outcome events.
    for state, label in (
        ("handed", "Handed to the radio."),
        ("no-repeat", "Previous send · No node repeated it. A mesh of one hears nothing."),
        ("relayed", "Relayed. No destination acknowledgement yet."),
        ("acknowledged", "The destination acknowledged it."),
        ("no-ack", "No acknowledgement from the destination."),
        ("error", "The radio reports that transmit is disabled."),
    ):
        _eval(browser, f"""(() => {{
          const target = document.querySelector('[data-lora-outcome]');
          target.hidden = false;
          target.textContent = {json.dumps(label)};
          target.dataset.state = {json.dumps(state)};
        }})()""")
        snap = _send_controls(browser)
        _assert_page(snap, path, theme)
        _check_send(snap)
    # Negative controls must fail the same measured geometry/antenna contract.
    _eval(browser, """document.querySelector('[data-lora-send]').style.transform =
                      'translateY(490px)'""")
    with pytest.raises(AssertionError, match="control"):
        _check_send(_send_controls(browser))
    _eval(browser, """document.querySelector('[data-lora-send]').style.transform = '';
      document.querySelector('[data-lora-send-permit] [data-safety-notice]').remove()""")
    with pytest.raises(AssertionError, match="antenna"):
        _check_send(_send_controls(browser))
    assert not snap["retired"], f"{path} renders an operating-law notice or link"


@pytest.mark.parametrize("theme", THEMES)
def test_b_capture_private_storage_delete_and_restore_render(console_browser, theme):
    app, browser, fenced = console_browser
    store = app.state.capture.store
    receipt = store.save(b"test capture", b"{}")
    clip = store.data_dir / "captures" / receipt["id"]
    assert clip.stat().st_mode & 0o777 == 0o700
    assert {p.stat().st_mode & 0o777 for p in clip.iterdir()} == {0o600}
    client = TestClient(app)
    try:
        settings = app.state.sweeper.capture_settings()
        assert client.get(f"/captures/{clip.name}/{clip.name}.sigmf-data").status_code == 404
        _load(browser, f"{fenced}/capture", theme)
        template = CONTROLS + """
          return {...page(), controls: [$('.btn-back'), $('[data-capture-start]'),
            $('[data-capture-stop]'), ...$$('.capture__clip-btn')].map(position),
            count: $$('.capture__clip').length, back: $('.btn-back').getAttribute('href'),
            retired: $$('a[href^="/law"]').length};
        """
        before = _measure(browser, template)
        _assert_page(before, "/capture", theme)
        assert before["count"] == 1 and before["back"] == "/operate/waterfall"
        # Stop is deliberately disabled when idle. Its size and visibility still matter.
        _check_controls([item for i, item in enumerate(before["controls"]) if i != 2])
        assert before["controls"][2]["visible"] and _inside(before["controls"][2]["box"], SCREEN)
        _eval(browser, "document.querySelector('.capture__clip-btn').click()")
        confirmed = _measure(browser, template)
        assert len(confirmed["controls"]) == 5
        _check_controls(confirmed["controls"][-2:])
        _eval(browser, "document.querySelector('.capture__clip-actions button:last-child').click()")
        assert store.catalog() == [receipt], "Keep must restore the list without a delete"
        assert len(_measure(browser, template)["controls"]) == 4
        response = client.post("/api/capture/delete", json={"id": receipt["id"]})
        assert response.status_code == 200 and response.json()["deleted"] == receipt["id"]
        assert not clip.exists() and store.catalog() == []
        _load(browser, f"{fenced}/capture", theme)
        assert _measure(browser, template)["count"] == 0
        _load(browser, f"{fenced}{before['back']}", theme)
        assert _eval(browser, "document.querySelector('a[href=\"/capture\"]').checkVisibility()")
        assert app.state.sweeper.capture_settings() == settings
        assert not before["retired"], "Capture still links to the operating-law page"
    finally:
        client.close()
        if clip.exists():
            store.delete(receipt["id"])


def _solo_fit(browser, url, back, theme, *, payload=None, result=False):
    path = url.split("/", 3)[-1]
    _load(browser, url, theme)
    if payload is not None:
        # The existing render hook receives real app payloads while browser API calls stay fenced.
        _eval(browser, f"window.__soloRenderApply({json.dumps(payload)})")
    snap = _measure(browser, CONTROLS + """
      const pane = $('[data-solo-view]:not([hidden])');
      return {...page(), back: $('.btn-back').getAttribute('href'),
        view: pane?.dataset.soloView, backControl: position($('.btn-back')),
        actions: pane ? $$('button, a.btn', pane).filter(visible).map(position) : [],
        law: $$('[data-solo-call-choice], [data-solo-legal-prompt], a[href^="/law"]').length};
    """)
    _assert_page(snap, f"/{path}", theme)
    assert snap["back"] == back
    assert snap["view"] == ("result" if result else "hunt"), snap
    assert snap["actions"], "no reachable solo action"
    _check_controls([snap["backControl"], *snap["actions"]])
    return snap


SOLO_RACK_HINT = "No hint: pick the instrument. Back returns here; the clock runs."
SOLO_FIT_CASES = (
    ("u4-solo", "/unit/4/solo", "/unit/4"),
    ("u5-solo", "/unit/5/solo", "/unit/5"),
    ("u8-solo", "/unit/8/solo", "/unit/8"),
    ("u9-solo", "/unit/9/solo", "/unit/9"),
    ("capstone-4-9", "/capstone", "/"),
)


def test_solo_rack_hint_fits_at_load(console_browser):
    _app, browser, fenced = console_browser
    failures = []
    for _solo_id, path, back in SOLO_FIT_CASES:
        url = f"{fenced}{path}"
        for theme in THEMES:
            snap = _solo_fit(browser, url, back, theme)
            hint = _measure(browser, """
              const el = $('[data-solo-view="hunt"] [data-solo-rack-hint]');
              return el ? part(el) : null;
            """)
            if not hint:
                failures.append(f"{path} [{theme}]: missing [data-solo-rack-hint]")
                continue
            if hint["text"] != SOLO_RACK_HINT:
                failures.append(
                    f"{path} [{theme}]: hint text {hint['text']!r} != {SOLO_RACK_HINT!r}"
                )
            if not _part_fits(hint, SCREEN):
                failures.append(f"{path} [{theme}]: hint outside screen ({hint!r})")
            controls = [snap["backControl"], *snap["actions"]]
            for line in hint["lines"]:
                for ctrl in controls:
                    if _overlap(line, ctrl["box"]):
                        failures.append(
                            f"{path} [{theme}]: hint line {line} overlaps control {ctrl['box']}"
                        )
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("solo_id,path,back", [
    ("u4-solo", "/unit/4/solo", "/unit/4"),
    ("u5-solo", "/unit/5/solo", "/unit/5"),
    ("u8-solo", "/unit/8/solo", "/unit/8"),
    ("u9-solo", "/unit/9/solo", "/unit/9"),
    ("capstone-4-9", "/capstone", "/"),
], ids=["u4", "u5", "u8", "u9", "capstone"])
def test_b_solo_fit_from_hunt_to_live_reception_result(console_browser, solo_id, path, back,
                                                       monkeypatch):
    app, browser, fenced = console_browser
    client = TestClient(app)
    progress = app.state.progress
    url = f"{fenced}{path}"
    api = f"/api/solos/{solo_id}"
    solo = next(s for s in app.state.solos if s.id == solo_id)
    clock = app.state.render_clock
    try:
        idle = client.get(api).json()
        assert idle["state"] == "idle"
        for theme in THEMES:
            _solo_fit(browser, url, back, theme)
        active = client.post(f"{api}/start").json()
        assert active["state"] == "active" and active["remaining_s"] > 0
        for theme in THEMES:
            _solo_fit(browser, url, back, theme)
        for leg in active["legs"]:
            assert not {"heard", "evidence", "legal_prompt", "why_options"} & leg.keys()
        clock[0] += active["window_s"] + 1
        assert client.get(api).json()["state"] == "expired"
        for theme in THEMES:
            _solo_fit(browser, url, back, theme)

        def unreadable(*_args, **_kwargs):
            raise sqlite3.OperationalError("scratch store read failed")

        with monkeypatch.context() as patch:
            patch.setattr(progress, "attempt", unreadable)
            failure = client.get(api)
            assert failure.status_code == 503 and failure.json()["state"] == "unreadable"
            for theme in THEMES:
                _solo_fit(browser, url, back, theme)

        active = client.post(f"{api}/start").json()
        for i, leg in enumerate(solo.legs, 1):
            # This is a scratch saved-pass fixture for Result, not proof of an air reception.
            assert progress.record_attempt_pass(
                SOLO_KIND, solo_id, active["started_at"], leg.slot,
                {"passed_at": clock[0] + 0.25, "instrument": leg.instrument,
                 "digest": f"scratch-{solo_id}-{leg.slot}",
                 "provenance": {"source": "live", "tool": leg.instrument}},
                attempt_id=active["attempt_id"],
            )
            body = client.get(api).json()
            assert sum(item["passed"] for item in body["legs"]) == i
            if i < len(solo.legs):
                assert body["remaining_s"] > 0
                # A partial capstone must stay huntable and still hide unearned details.
                for pending in body["legs"][i:]:
                    assert "heard" not in pending and "evidence" not in pending
            else:
                assert body["state"] == "passed", "reception still requires a legal call to pass"
            assert all(not {"legal_prompt", "why_options", "call_result"} & item.keys()
                       for item in body["legs"]), "the post-reception API still includes a law quiz"
            for theme in THEMES:
                finished = i == len(solo.legs)
                snap = _solo_fit(browser, url, back, theme, payload=body, result=finished)
                assert not snap["law"]
                if finished and len(solo.legs) > 1:
                    result = _measure(browser, CONTROLS + """
                      const reading = $('[data-solo-result-reading]');
                      const last = $$('[data-solo-result-leg]', reading).at(-1);
                      reading.scrollTop = reading.scrollHeight;
                      return {count: $$('[data-solo-result-leg]', reading).length,
                              last: part(last.querySelector('[data-solo-result-heard]')),
                              frame: client(reading), back: position($('.btn-back'))};
                    """)
                    assert result["count"] == len(solo.legs)
                    assert _part_fits(result["last"], result["frame"], SCREEN), result
                    assert result["back"] == snap["backControl"], "Back moved with the result"
    finally:
        client.close()


SOLO_UNREADABLE_CAUSES = (
    (sqlite3.OperationalError, "scratch store read failed"),
    (sqlite3.DatabaseError, "database disk image is malformed"),
)

SOLO_UNREADABLE_MEASURE = CONTROLS + r"""
const pane = $('[data-solo-view="hunt"]');
const ev = pane && $('[data-solo-evidence]', pane);
const hint = pane && $('[data-solo-rack-hint]', pane);
const start = pane && $('[data-solo-start]', pane);
const back = $('.btn-back');
let evInfo = null;
if (ev) {
  const range = document.createRange();
  range.selectNodeContents(ev);
  const lines = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
  const clipAncestors = [];
  for (let node = ev.parentElement; node; node = node.parentElement) {
    const {overflowX, overflowY, display} = getComputedStyle(node);
    if (display === 'inline' || (overflowX === 'visible' && overflowY === 'visible')) continue;
    const box = client(node);
    const [left, top, right, bottom] = box;
    const clippedX = overflowX !== 'visible' && lines.some(
      r => r.left < left - 0.5 || r.right > right + 0.5,
    );
    const clippedY = overflowY !== 'visible' && lines.some(
      r => r.top < top - 0.5 || r.bottom > bottom + 0.5,
    );
    if (clippedX || clippedY) {
      clipAncestors.push({tag: node.tagName.toLowerCase(), cls: node.className, client: box});
    }
  }
  evInfo = {
    ...part(ev),
    clientWidth: ev.clientWidth,
    clientHeight: ev.clientHeight,
    scrollWidth: ev.scrollWidth,
    scrollHeight: ev.scrollHeight,
    unclipped: unclipped(ev, lines),
    clipAncestors,
  };
}
const huntBottom = pane
  ? Math.max(...[pane, ...$$('*', pane).filter(visible)].map(el => rect(el).bottom))
  : null;
return {
  ev: evInfo,
  hint: hint ? part(hint) : null,
  start: position(start),
  back: position(back),
  huntBottom,
};
"""


def _collect_solo_evidence_offenders(path, cause, theme, expected_error, snap):
    offenders = []
    ev = snap["ev"]
    if not ev or not ev["visible"]:
        offenders.append((path, cause, theme, "evidence-hidden", 0))
    else:
        if ev["text"] != expected_error:
            offenders.append((path, cause, theme, f"evidence-text:{ev['text']!r}", 0))
        if ev["scrollHeight"] - ev["clientHeight"] > 1:
            offenders.append((
                path, cause, theme, "evidence-vertical-clip",
                f"{ev['clientHeight']} of {ev['scrollHeight']} px",
            ))
        if ev["scrollWidth"] - ev["clientWidth"] > 1:
            offenders.append((
                path, cause, theme, "evidence-horizontal-clip",
                f"{ev['clientWidth']} of {ev['scrollWidth']} px",
            ))
        outside = [line for line in ev["lines"] if not _inside(line, ev["box"])]
        if not ev["lines"]:
            offenders.append((path, cause, theme, "evidence-no-lines", 0))
        elif outside:
            overhang = round(
                max(
                    max(
                        0.0,
                        line[3] - ev["box"][3],
                        line[2] - ev["box"][2],
                        ev["box"][0] - line[0],
                        ev["box"][1] - line[1],
                    )
                    for line in outside
                ),
                1,
            )
            offenders.append((path, cause, theme, "evidence-line-outside-box", overhang))
        if ev["clipAncestors"]:
            anc_overhang = round(
                max(
                    max(
                        0.0,
                        line[3] - anc["client"][3],
                        line[2] - anc["client"][2],
                        anc["client"][0] - line[0],
                        anc["client"][1] - line[1],
                    )
                    for anc in ev["clipAncestors"]
                    for line in ev["lines"]
                ),
                1,
            )
            offenders.append((path, cause, theme, "evidence-clipping-ancestor", anc_overhang))
        if not ev["unclipped"] and not ev["clipAncestors"] and not outside:
            offenders.append((
                path, cause, theme, "evidence-clipped",
                ev["scrollHeight"] - ev["clientHeight"],
            ))
        if not _inside(ev["box"], SCREEN):
            offenders.append((
                path, cause, theme, "evidence-outside-screen", round(ev["box"][3], 1),
            ))
        if ev["unclipped"] and not ev["inkHit"]:
            offenders.append((path, cause, theme, "evidence-covered", round(ev["box"][3], 1)))

    hint = snap["hint"]
    if (
        not hint
        or not hint["visible"]
        or hint["text"] != SOLO_RACK_HINT
        or not _part_fits(hint, SCREEN)
    ):
        offenders.append((path, cause, theme, "rack-hint", round(hint["box"][3], 1) if hint else 0))

    if snap["huntBottom"] is None or snap["huntBottom"] > VIEW[1] + EPS:
        offenders.append((path, cause, theme, "hunt-bottom", round(snap["huntBottom"] or 0, 1)))

    for name in ("back", "start"):
        ctrl = snap[name]
        if not ctrl or not ctrl["visible"] or not ctrl["hit"] or not _inside(ctrl["box"], SCREEN):
            offenders.append((
                path, cause, theme, f"{name}-hit",
                round(ctrl["box"][3], 1) if ctrl else 0,
            ))
    return offenders


@pytest.mark.parametrize("theme", THEMES)
def test_b_solo_evidence_reads_whole_when_store_unreadable(console_browser, theme, monkeypatch):
    from tests.test_gallery_qa_nav import SOLO_ROUTES

    app, browser, fenced = console_browser
    progress = app.state.progress
    back_by_path = {path: back for _solo_id, path, back in SOLO_FIT_CASES}
    assert set(SOLO_ROUTES) <= back_by_path.keys()

    offenders = []
    for exc_cls, message in SOLO_UNREADABLE_CAUSES:
        cause = f"{exc_cls.__name__}: {message}"
        expected_error = f"the solo state could not be read: {message}"

        def unreadable(*_args, _exc_cls=exc_cls, _message=message, **_kwargs):
            raise _exc_cls(_message)

        with monkeypatch.context() as patch:
            patch.setattr(progress, "attempt", unreadable)
            for path in SOLO_ROUTES:
                url = f"{fenced}{path}"
                _solo_fit(browser, url, back_by_path[path], theme)
                snap = _measure(browser, SOLO_UNREADABLE_MEASURE)
                offenders.extend(
                    _collect_solo_evidence_offenders(path, cause, theme, expected_error, snap)
                )

    assert not offenders, (
        "unreadable solo evidence clipping/layout offenders (route, cause, theme, kind, px): "
        + "; ".join(repr(item) for item in offenders)
    )


SOLO_GOAL_MEASURE = """
const hunt = $('[data-solo-view="hunt"]');
const measure = (selector, root) => {
  const el = $(selector, root);
  return el && {...part(el), overflow: el.scrollHeight - el.clientHeight};
};
const hint = $('[data-solo-rack-hint]', hunt), clock = $('[data-solo-clock]', hunt);
return {
  title: measure('.statusbar__title'), readouts: edges(rect($('.statusbar__readouts'))),
  goal: measure('[data-solo-goal]', hunt), hint: measure('[data-solo-rack-hint]', hunt),
  notice: measure('[data-solo-evidence]', hunt), clock: edges(rect(clock)),
  sameFooter: Boolean(hint?.closest('.solo-hunt__footer')?.contains(clock)),
  rack: edges(rect($('[data-solo-rack]', hunt))),
  themeKey: edges(rect($('[data-theme-toggle]'))),
  bottom: Math.max(...[hunt, ...$$('*', hunt).filter(visible)].map(el => rect(el).bottom)),
  overflow: hunt.scrollHeight - hunt.clientHeight,
};
"""


def _solo_goal_offenders(snap, fit, *, capstone, active):
    offenders = []
    expected = {"hint": (SOLO_RACK_HINT, 1)}
    if capstone:
        expected["title"] = (CAPSTONE_TITLE, 1)
        if snap["goal"]:
            offenders.append("single-band goal in the Capstone")
    else:
        expected["goal"] = (SOLO_GOAL, 1)
    if active:
        expected["notice"] = (SOLO_NOTICE, 2 if capstone else 1)
    elif snap["notice"] and snap["notice"]["text"]:
        offenders.append(f"idle evidence {snap['notice']['text']!r}")

    controls = [item["box"] for item in [fit["backControl"], *fit["actions"]]]
    controls += [snap["themeKey"]]
    ink = []
    for name, (text, max_lines) in expected.items():
        item = snap[name]
        if not item or item["text"] != text:
            offenders.append(f"{name}: {item['text'] if item else 'missing'!r}")
            continue
        lines = item["lines"]
        if not _part_fits(item, SCREEN) or not 1 <= len(lines) <= max_lines:
            offenders.append(f"{name} clipped or wrapped: {item!r}")
        if any(_overlap(line, button) for line in lines for button in controls):
            offenders.append(f"{name} overlaps a control")
        ink.extend((name, line) for line in lines)

    for (name, first), (other, second) in combinations(ink, 2):
        if name != other and _overlap(first, second):
            offenders.append(f"{name} overlaps {other}")
    if capstone:
        if not snap["sameFooter"] or not snap["hint"] or any(
            line[2] > snap["clock"][0] + EPS for line in snap["hint"]["lines"]
        ):
            offenders.append("hint is not beside the Capstone clock")
        if snap["title"] and any(
            line[2] > snap["readouts"][0] + EPS for line in snap["title"]["lines"]
        ):
            offenders.append("Capstone title overlaps the readouts")
    if active and snap["notice"]:
        notice = snap["notice"]
        if notice["overflow"] > 1 or any(
            not _inside(line, notice["box"]) or (capstone and line[2] > snap["rack"][0] + EPS)
            for line in notice["lines"]
        ):
            offenders.append(f"notice overflows its slot: {notice!r}")
    if snap["bottom"] > VIEW[1] + EPS or snap["overflow"] > 1:
        offenders.append(
            f"hunt bottom {snap['bottom']:.1f}px, scroll overflow {snap['overflow']}px"
        )
    return offenders


def _apply_live_find_start(browser, api, body):
    # Let find.js handle Start using the TestClient response while the browser stays fenced.
    _eval(browser, f"""(async () => {{
      const fetch = window.fetch;
      const body = {json.dumps(body)};
      try {{
        window.fetch = (url, options) =>
          url === {json.dumps(f'{api}/start')} && options?.method === 'POST'
            ? Promise.resolve({{ok: true, status: 200, json: async () => body}})
            : fetch(url, options);
        document.querySelector('[data-find-start]')?.click();
        await new Promise(resolve => setTimeout(resolve, 0));
      }} finally {{
        window.fetch = fetch;
      }}
    }})()""", await_promise=True)


def _live_find_offenders(browser, path, theme, body):
    snap = _measure(browser, """
      const screen = $('[data-find-screen]');
      const measure = selector => {
        const el = $(selector, screen);
        return el && {...part(el), overflow: el.scrollHeight - el.clientHeight};
      };
      const elements = [screen, ...$$('*', screen)].filter(visible);
      return {...page(),
        prompt: measure('[data-find-prompt]'), notice: measure('[data-find-evidence]'),
        start: control($('[data-find-start]', screen)),
        links: $$("a[href^='/operate/']", screen).map(control),
        bottom: Math.max(...elements.map(el => rect(el).bottom)),
      };
    """)
    _assert_page(snap, path, theme)
    active = body["state"] == "active"
    offenders = []
    start, links = snap["start"], snap["links"]
    if not start or start["disabled"] or start["text"] != ("Restart" if active else "Start"):
        offenders.append(f"start control: {start!r}")
    if len(links) != len(body["allowed"]):
        offenders.append(f"rack link count: {len(links)}")
    controls = [control for control in [start, *links] if control]
    for control in controls:
        if not control["visible"] or not control["hit"] or not _inside(control["box"], SCREEN):
            offenders.append(f"unreachable control: {control!r}")

    lines = {}
    for name, text in (("prompt", body["prompt"]), ("notice", SOLO_NOTICE if active else "")):
        item = snap[name]
        actual = item["text"] if item else ""
        if actual != text:
            offenders.append(f"{name}: {actual!r} != {text!r}")
        if not actual:
            continue
        lines[name] = item["lines"]
        if (item["overflow"] > 1 or not _part_fits(item, SCREEN)
                or any(not _inside(line, item["box"]) for line in lines[name])):
            offenders.append(f"{name} clipped: {item!r}")
        if any(_overlap(line, ctrl["box"]) for line in lines[name] for ctrl in controls):
            offenders.append(f"{name} overlaps a control")
    if any(_overlap(prompt, notice) for prompt in lines.get("prompt", ())
           for notice in lines.get("notice", ())):
        offenders.append("prompt overlaps notice")
    if snap["bottom"] > VIEW[1] + EPS:
        offenders.append(f"screen bottom {snap['bottom']:.1f}px")
    return offenders


@pytest.mark.parametrize("theme", THEMES)
def test_solo_goal_title_and_notice_fit(console_browser, theme, tmp_path):
    app, browser, fenced = console_browser
    offenders = []
    # The other browser cases can leave completed attempts in the module's console.
    previous = app.state.progress
    with (
        closing(Progress(tmp_path / "progress.db")) as progress,
        closing(TestClient(app)) as client,
    ):
        app.state.progress = progress
        try:
            for solo_id, path, back in SOLO_FIT_CASES:
                response = client.get(f"/api/solos/{solo_id}")
                assert response.status_code == 200
                idle = response.json()
                assert idle["state"] == "idle"
                active = dict(idle, state="active", remaining_s=900, notice=SOLO_NOTICE)
                for state, payload in (("idle", None), ("active", active)):
                    fit = _solo_fit(browser, f"{fenced}{path}", back, theme, payload=payload)
                    snap = _measure(browser, SOLO_GOAL_MEASURE)
                    for problem in _solo_goal_offenders(
                        snap, fit, capstone=path == "/capstone", active=state == "active",
                    ):
                        offenders.append(f"{path} ({state}): {problem}")

            for unit in (4, 5):
                api, path = f"/api/challenges/{unit}", f"/unit/{unit}/challenge"
                response = client.get(api)
                assert response.status_code == 200 and response.json()["state"] == "idle"
                idle = response.json()
                _load(browser, f"{fenced}{path}", theme)
                offenders.extend(f"{path} (idle): {problem}" for problem in
                                 _live_find_offenders(browser, path, theme, idle))

                response = client.post(f"{api}/start")
                assert response.status_code == 200
                active = response.json()
                assert active["state"] == "active" and active["remaining_s"] == 900
                _apply_live_find_start(browser, api, active)
                offenders.extend(f"{path} (active): {problem}" for problem in
                                 _live_find_offenders(browser, path, theme, active))
        finally:
            app.state.progress = previous
    assert not offenders, "; ".join(offenders)


@pytest.mark.parametrize("theme", THEMES)
def test_lesson_tune_keys_fit_with_freq_labels(console_browser, theme):
    app, browser, fenced = console_browser
    offenders = []
    for lesson_id, stage in ((2, "try"), (7, "observe")):
        path = f"/lesson/{lesson_id}"
        index = app.state.lessons[lesson_id].stage_order.index(stage)
        app.state.progress.record_stage(lesson_id, stage, index)
        _load(browser, f"{fenced}{path}", theme)
        if lesson_id == 2:
            # The first Try page gives instructions. The controls follow in the same step.
            assert _measure(browser, """
              const next = $('.stage-panel:not([hidden]) [data-nav="next"]');
              if (!control(next).hit) return false;
              next.click();
              return true;
            """)
        snap = _measure(browser, """
          const stage = $('section.stage-panel:not([hidden])');
          return {...page(), stage: stage.dataset.stage,
            keys: $$('button[data-tune-step]', stage).filter(visible).map(key => {
              const label = $('.rack__adjust-label', key);
              return {...control(key), step: key.dataset.tuneStep, label: label && part(label)};
            })};
        """)
        _assert_page(snap, path, theme)
        assert snap["stage"] == stage
        assert [key["step"] for key in snap["keys"]] == ["-1", "1"]
        for key in snap["keys"]:
            box = key["box"]
            if not (72 - EPS <= box[3] - box[1] <= 80 + EPS and key["hit"]
                    and _part_fits(key, SCREEN, box)):
                offenders.append(f"{path} {stage} {key['step']}: key clipped or outside 72–80px")
            label = key["label"]
            if not label or label["text"] != "Freq" or not _part_fits(label, SCREEN, box):
                offenders.append(f"{path} {stage} {key['step']}: Freq label missing or clipped")
    assert not offenders, "; ".join(offenders)


def test_observe_heading_follows_a_tapped_unlocked_answer(console_browser, tmp_path):
    app, browser, fenced = console_browser
    lesson = next((item for item in app.state.lessons.values()
                   if not item.needs_hardware and not item.panels and item.choices
                   and "predict" in item.stage_order and "observe" in item.sealed_stages), None)
    assert lesson is not None, "expected a no-hardware lesson with Predict and Observe"
    path = f"/lesson/{lesson.id}"
    choice = lesson.choices[0]

    def tap(selector):
        target = _measure(browser, f"""
          const stage = $('section.stage-panel:not([hidden])');
          return control($({json.dumps(selector)}, stage));
        """)
        _check_controls([target])
        left, top, right, bottom = target["box"]
        browser.call("Input.dispatchTouchEvent", {
            "type": "touchStart", "touchPoints": [{"x": (left + right) / 2,
                                                   "y": (top + bottom) / 2}],
        })
        browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    offenders = []
    previous, store_id = app.state.progress, app.state.store_id
    try:
        for case in ("no call", "tapped unlocked answer", "server-selected answer"):
            preselected = case == "server-selected answer"
            with closing(Progress(tmp_path / f"{case}.db")) as progress:
                app.state.progress = progress
                app.state.store_id = progress.ensure_store_id()
                start = "observe" if preselected else "predict"
                progress.record_stage(lesson.id, start, lesson.stage_order.index(start))
                url = f"{path}?{urlencode({'unlocked': choice['key']})}" if preselected else path
                _load(browser, f"{fenced}{url}", "dark")

                if not preselected:
                    # The fence blocks API writes. Acknowledge stage saves so navigation takes its
                    # normal success path while the real lesson script still handles every tap.
                    _eval(browser, f"""(() => {{
                      const fetch = window.fetch;
                      window.fetch = (url, options) =>
                        url === '/api/stage?lesson_id={lesson.id}' && options?.method === 'POST'
                          ? Promise.resolve({{ok: true}}) : fetch(url, options);
                    }})()""")
                    selected = "document.querySelector('input[name=prediction]:checked')?.value"
                    start_panel = "document.querySelector('.stage-panel:not([hidden])')"
                    assert _eval(browser, selected) is None, case
                    if case == "tapped unlocked answer":
                        tap("label.predict-chip")
                        assert _eval(browser, selected) == choice["key"]
                    for stage in lesson.sealed_stages:
                        tap('[data-nav="next"]')
                        deadline = time.monotonic() + 5
                        while _eval(browser, f"{start_panel}.dataset.stage") != stage:
                            assert time.monotonic() < deadline, f"{path} did not reach {stage}"
                            time.sleep(0.02)
                        if stage == "observe":
                            break

                snap = _measure(browser, """
                  const panel = $('section.stage-panel[data-stage="observe"]:not([hidden])');
                  const heading = panel && $('.stage-panel__title', panel);
                  const note = panel && $('[data-unlocked-call]', panel);
                  return {...page(), heading: heading && visible(heading) ? words(heading) : null,
                          note: note && visible(note) ? words(note) : null};
                """)
                _assert_page(snap, url, "dark")
                expected = ("Observe", None) if case == "no call" else (
                    "Check your call", f"Not locked in: {choice['label']}",
                )
                actual = snap["heading"], snap["note"]
                if actual != expected:
                    offenders.append(f"{path} ({case}): heading and note {actual!r}, "
                                     f"expected {expected!r}")
    finally:
        app.state.progress, app.state.store_id = previous, store_id

    assert not offenders, "; ".join(offenders)


EXAM_RESULTS_MEASURE = """
const results = $('.exam-results');
const heading = $('.exam-results__breakdown-title', results);
return {...page(), scroll: results.scrollTop, overflow: results.scrollHeight - results.clientHeight,
  heading: part(heading), name: $('[data-topic-name]', heading)?.textContent ?? null,
  chips: $$('.exam-results__breakdown li', results).map(el => ({
    ...part(el), code: el.dataset.topic ?? null, tap: middle(rect(el)),
    hit: hit(el, middle(rect(el))), dashed: getComputedStyle(el).borderTopStyle === 'dashed',
  })),
  actions: $$('.exam-results__actions button, .exam-results__actions a', results).map(control)};
"""


def _text_fits_one_line(piece):
    # Chrome returns separate text runs for the heading's text and span and for a chip's code
    # and score. Runs sharing the same vertical band occupy one rendered line.
    return (_part_fits(piece, SCREEN) and
            max(line[1] for line in piece["lines"]) < min(line[3] for line in piece["lines"]))


@pytest.mark.parametrize("theme", THEMES)
def test_practice_exam_results_fit_and_name_a_tapped_topic(console_browser, theme):
    app, browser, fenced = console_browser
    _finish_practice_exam(app, misses=3)
    before = app.state.exam_store.sim()
    path = "/exam/sim/results"
    _load(browser, f"{fenced}{path}", theme)
    loaded = _measure(browser, EXAM_RESULTS_MEASURE)
    _assert_page(loaded, path, theme)
    assert loaded["scroll"] == 0 and loaded["overflow"] <= 2
    chips, actions = loaded["chips"], loaded["actions"]
    assert len(chips) == 10 and any(chip["dashed"] for chip in chips)
    assert len({round(chip["box"][1], 2) for chip in chips}) == 2
    assert all(chip["hit"] and _text_fits_one_line(chip) for chip in chips), chips
    assert [action["text"] for action in actions] == ["Retake", "Back to units"]
    _check_controls(actions)
    assert ([chip["code"] for chip in chips], loaded["name"]) == (
        list(TOPIC_TITLES), " · tap a topic for its name",
    ), "practice-exam results are missing tappable topic names"
    assert loaded["heading"]["text"] == "By topic · tap a topic for its name"
    assert _text_fits_one_line(loaded["heading"]), loaded["heading"]

    for chip in chips:
        x, y = chip["tap"]
        browser.call("Input.dispatchTouchEvent", {
            "type": "touchStart", "touchPoints": [{"x": x, "y": y}],
        })
        browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        tapped = _measure(browser, EXAM_RESULTS_MEASURE)
        _assert_page(tapped, path, theme)
        code = chip["code"]
        heading = tapped["heading"]
        assert heading["text"] == f"By topic · {code} {TOPIC_TITLES[code]}"
        assert _text_fits_one_line(heading), heading
        assert [item["box"] for item in tapped["chips"]] == [item["box"] for item in chips]
        assert [item["box"] for item in tapped["actions"]] == [item["box"] for item in actions]
        assert tapped["scroll"] == 0 and tapped["overflow"] <= 2
        assert app.state.exam_store.sim() == before
