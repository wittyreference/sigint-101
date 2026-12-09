# ABOUTME: Exercises the recorded lessons, APRS worked picture, and closing lesson at the kiosk.
# ABOUTME: Uses real route responses and learner stores with a fenced browser and no radio tools.

import json
import re
from html import unescape
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.bandmap import RADIO_NOTE, build_map
from sigint101.decode import Decoder
from sigint101.events import log_event, read_events
from sigint101.hardware import RadioProbe
from sigint101.lessons import HARDWARE_BADGES, load_lessons
from tests.child_fakes import USB_BUSY, Child
from tests.test_field_card import _codes, _row_html
from tests.test_lesson_closing import STOP_CMD, _field_lesson_html
from tests.test_recording_asset import (
    LANE464_RECORDINGS,
    MISSING_RECORDING,
    RECORDING_STAGES,
    _element_text,
    _labelled_figure,
)
from tests.test_replay import _until
from tests.test_strongest_stations import _browser_value, _wait_for_render
from tests.test_strongest_stations import station_browser as station_browser
from tests.test_templates import _section

WORKED_APRS = "Worked picture · APRS rack panel"
APRS_LABELS = ("Course server runs this rack panel", "APRS", "STOPPED", "Receiver could not open",
               "Another program holds the dongle")
UNITS = {14: 5, 18: 7, 19: 7, 29: 10, 40: 11}
ANSWERS = {14: "framed", 18: "neither-row", 19: "look-closer", 29: "handheld-alone",
           40: "receiver-stopped"}
NO_POLL = re.compile(r'data-[\w-]+-panel\b|<canvas\b|data-replay-toggle|'
                     r'src="/static/(?:flock|rayhunter|flipper)\.js"|'
                     r'/api/(?:flock|rayhunter|flipper)(?:[?"/]|\b)')


def _app(path, **kwargs):
    return create_app(pack_dir=PACK_DIR, data_dir=path, recordings_dir=path / "empty",
                      probe=lambda: RadioProbe(False, "test", "no receiver"),
                      list_devices=lambda: [], **kwargs)


def _get(client, path):
    page = client.get(path)
    assert page.status_code == 200, path
    return page.text


def _stage(client, lesson_id, stage):
    saved = client.post(f"/api/stage?lesson_id={lesson_id}", json={"stage": stage})
    assert saved.status_code == 200 and saved.json()["stage"] == stage


def _complete(client, lesson_id):
    done = client.post(f"/api/complete?lesson_id={lesson_id}")
    assert done.status_code == 200 and done.json()["completed"] is True


def _answer(client, lesson_id):
    reply = client.post(f"/api/predict?lesson_id={lesson_id}",
                        data={"prediction": ANSWERS[lesson_id]}, follow_redirects=False)
    assert reply.status_code == 303 and reply.headers["location"] == f"/lesson/{lesson_id}"


def _no_credit(app):
    assert not [row for row in read_events(app.state.events_path) if row["kind"] == "reception"]
    assert app.state.progress.stamps() == []
    assert app.state.progress.replays_seen() == {}


def test_marauder_wifi_band_note():
    packs = load_lessons(PACK_DIR)
    band_map = build_map(packs)
    assert RADIO_NOTE.get("marauder-wifi") == "The Marauder board's own Wi-Fi radio."
    assert RADIO_NOTE.get("wifi-monitor") == "A Wi-Fi radio, not this one."
    assert packs[18].hardware == ["marauder-wifi"]
    assert [row.note for row in band_map.off_dial if row.lesson_id == 18] == [
        RADIO_NOTE["marauder-wifi"],
    ]


def test_marauder_wifi_badge():
    packs = load_lessons(PACK_DIR)
    assert HARDWARE_BADGES.get("marauder-wifi") == "Marauder Wi-Fi board"
    assert packs[18].hardware_badges == ["Marauder Wi-Fi board"]
    assert "The Carrier That Shifts" in packs[40].stages["predict"]


@pytest.mark.parametrize("lesson_id", LANE464_RECORDINGS)
def test_recorded_lesson_route_shows_honest_state_without_live_panel(tmp_path, lesson_id):
    path = f"/lesson/{lesson_id}"
    unit_path = f"/unit/{UNITS[lesson_id]}"
    spec = LANE464_RECORDINGS[lesson_id][2]
    for attempt in ("submit", "skip"):
        with TestClient(_app(tmp_path / attempt)) as client:
            assert f'href="{unit_path}"' in _get(client, "/")
            assert f'href="{path}"' in _get(client, unit_path)
            html = _get(client, path)
            active = {}
            for stage in ("demo", "try"):
                _stage(client, lesson_id, stage)
                active[stage] = _section(_get(client, path), stage)

            # Inspect all three real rendered sections before Predict can expose any answer.
            for stage in RECORDING_STAGES:
                section = active.get(stage, _section(html, stage))
                figure = _labelled_figure(section, spec["caption"])
                text = _element_text(figure)
                assert MISSING_RECORDING in text, stage
                assert all(label in text for label in spec["labels"]), stage
                assert not any(node.tag == "img" for node in figure.descendants()), stage
                assert 'data-nav="prev"' in section and 'data-nav="next"' in section
            assert not NO_POLL.search(html)
            _stage(client, lesson_id, "predict")
            predict = _section(_get(client, path), "predict")
            assert "Recording shown earlier" in predict and "<figure" not in predict

            if attempt == "submit":
                _answer(client, lesson_id)
                assert client.app.state.progress.get_correct(lesson_id) is True
            else:
                assert client.app.state.progress.get_prediction(lesson_id) is None
            _stage(client, lesson_id, "observe")
            _stage(client, lesson_id, "explain")
            explain = _section(_get(client, path), "explain")
            assert "Complete lesson" in explain and "data-complete" in explain
            _complete(client, lesson_id)
            _no_credit(client.app)


def _busy_decoder():
    return Decoder(radio_present=lambda: True, which=lambda name: name,
                   spawn=lambda argv: Child(argv, code=1, said=USB_BUSY))


def _known_open_failure(client):
    client.get("/api/decode")  # The first poll can be ahead of the child's exit diagnosis.
    watch = client.app.state.decoder.watch
    _until(lambda: "Failed to open rtlsdr device" in (watch.reason or ""))
    return client.get("/api/decode")


def test_l14_worked_busy_panel_is_not_live_and_l40_field_path_is_intact(tmp_path):
    with TestClient(_app(tmp_path / "absent")) as client:
        assert 'href="/lesson/14"' in _get(client, "/unit/5")
        _get(client, "/lesson/14")
        _stage(client, 14, "demo")
        html = _get(client, "/lesson/14")
        demo = _section(html, "demo")
        worked = _labelled_figure(demo, WORKED_APRS)
        assert all(label in _element_text(worked) for label in APRS_LABELS)
        assert "data-aprs-panel" not in demo and "LIVE" not in _element_text(worked)
        for stage in ("try", "observe"):
            assert "data-aprs-panel" in _section(html, stage)

        assert 'href="/lesson/40"' in _get(client, "/unit/11")
        assert "STOPPED with an error" in _section(_get(client, "/lesson/40"), "predict")
        _answer(client, 40)
        assert client.app.state.progress.get_correct(40) is True
        assert _codes(_row_html(_get(client, "/field"), "ism")) == []
        operate = _section(_get(client, "/lesson/40"), "operate")
        box = _field_lesson_html(operate)
        assert _codes(box) == []
        assert "no command on record" in unescape(box).lower()
        assert "run it once in the rack first" in unescape(box).lower()
        _complete(client, 40)

    with TestClient(_app(tmp_path / "busy", decoder_factory=_busy_decoder)) as client:
        rack = _get(client, "/operate/ism")
        assert "data-decode-panel" in rack and "data-decode-badge" in rack
        # Only the child boundary supplies the failed open. The rack takes its normal API path.
        refused = _known_open_failure(client)
        assert refused.status_code == 503
        state = refused.json()
        assert state["state"] == state["cause"] == "stopped"
        assert state["available"] is False and not state["decodes"]
        assert "Failed to open rtlsdr device" in state["reason"]

        command = "rtl_433 -F json"
        log_event(client.app.state.events_path, "decode_start",
                  {"command": command, "command_from": "process"})
        field_commands = _codes(_row_html(_get(client, "/field"), "ism"))
        _get(client, "/lesson/40")
        _stage(client, 40, "operate")
        operate = _section(_get(client, "/lesson/40"), "operate")
        assert _codes(_field_lesson_html(operate)) == field_commands == [command]
        assert operate.index('data-field-lesson="ism"') < operate.index(STOP_CMD)
        _complete(client, 40)


# The browser's API stays fenced. Relay ordinary progress actions through the in-process client
# and record attempted reads even when the fence would reject them.
BROWSER_BRIDGE = r"""
(() => {
  const realFetch = window.fetch.bind(window);
  const writes = ['/api/opened', '/api/tuning', '/api/stage', '/api/complete'];
  const bridge = window.lane464 = {ready: [], pending: {}, requested: []};
  let serial = 0;
  window.fetch = (input, init = {}) => {
    const url = new URL(input.url || input, location.href);
    if (!url.pathname.startsWith('/api/')) return realFetch(input, init);
    const method = init.method || input.method || 'GET';
    bridge.requested.push([method, url.pathname]);
    if (method !== 'POST' || !writes.includes(url.pathname)) {
      return Promise.reject(new Error('No live API in the kiosk test'));
    }
    const id = ++serial;
    bridge.ready.push({id, path: url.pathname + url.search, body: init.body || ''});
    return new Promise(resolve => { bridge.pending[id] = resolve; });
  };
  window.addEventListener('submit', event => {
    const form = event.target;
    const url = new URL(form.action, location.href);
    if (event.defaultPrevented || url.pathname !== '/api/predict') return;
    event.preventDefault();
    const data = new URLSearchParams(new FormData(form, event.submitter));
    bridge.ready.push({id: ++serial, path: url.pathname + url.search,
                       body: data.toString(), navigate: true});
  });
})();
"""

ACTIVE = 'section.stage-panel:not([hidden])'
THEMES = ("dark", "sunlight", "red-night")
STATUS_READS = {"/api/battery", "/api/power", "/api/hardware", "/api/provenance"}


def _navigate(browser, origin, pages, client, path):
    pages[path] = _get(client, path).encode()
    url = origin + path
    reply = browser.call("Page.navigate", {"url": url})
    assert not reply.get("errorText"), reply
    _wait_for_render(browser, "[location.href, document.readyState]",
                     lambda view: view == [url, "complete"], f"navigate to {path}")


def _drain(browser, client):
    actions = _browser_value(browser, "window.lane464.ready.splice(0)")
    replies = []
    for action in actions:
        saved = client.post(action["path"], content=action["body"], follow_redirects=False,
                            headers={"content-type": "application/x-www-form-urlencoded"})
        if not action.get("navigate"):
            status = saved.status_code
            result = json.dumps(saved.text)
            content_type = json.dumps(saved.headers.get("content-type", "application/json"))
            target = f"window.lane464.pending[{action['id']}]"
            _browser_value(browser, f"""
                {target}(new Response({result}, {{
                    status: {status}, headers: {{'content-type': {content_type}}}
                }}))
            """)
        replies.append((action["path"], saved))
    return replies


def _current(browser):
    return _browser_value(browser, f"document.querySelector({json.dumps(ACTIVE)})?.dataset.stage")


def _click(browser, selector):
    clicked = _browser_value(browser, f"""(() => {{
      const stage = document.querySelector({json.dumps(ACTIVE)});
      const target = stage?.querySelector({json.dumps(selector)});
      if (!target || target.disabled) return false;
      target.click();
      return true;
    }})()""")
    assert clicked, (_current(browser), selector)


def _step(browser, client, direction, destination):
    _click(browser, f'[data-nav="{direction}"]')
    saves = [reply for path, reply in _drain(browser, client) if path.startswith("/api/stage?")]
    assert [save.status_code for save in saves] == [200]
    assert saves[0].json()["stage"] == destination
    _wait_for_render(browser, f"document.querySelector({json.dumps(ACTIVE)})?.dataset.stage",
                     lambda stage: stage == destination, f"{direction} to {destination}")


MEASURE = r"""
(() => {
  const stage = document.querySelector('section.stage-panel:not([hidden])');
  const root = document.documentElement;
  const bounds = el => el?.getBoundingClientRect().toJSON();
  const inView = b => !!b && b.width > 0 && b.height > 0 && b.left >= 0 && b.top >= 0 &&
      b.right <= innerWidth + .5 && b.bottom <= innerHeight + .5;
  const selectors = '[data-nav], [data-complete], .btn-commit, .predict-chip';
  const controls = [...stage.querySelectorAll(selectors)].filter(el => el.checkVisibility());
  const back = document.querySelector('a.btn-back');
  const body = stage.querySelector('.stage-panel__body');
  const reading = ['frame','explain'].includes(stage.dataset.stage);
  const initial = controls.map(bounds);
  const scroll = body ? body.scrollHeight - body.clientHeight : 0;
  let moved = 0;
  if (reading && scroll > 1) {
    body.scrollTop = body.scrollHeight;
    moved = body.scrollTop;
  }
  const pinned = controls.every((el, i) => initial[i].top === bounds(el).top);
  if (body) body.scrollTop = 0;
  const figures = [...stage.querySelectorAll('figure')].filter(el => el.checkVisibility());
  return {
    viewport: [innerWidth, innerHeight], doc: [root.scrollWidth, root.scrollHeight],
    theme: root.dataset.theme, back: inView(bounds(back)),
    controls: controls.map(el => ({name: el.innerText.trim(), fits: inView(bounds(el))})),
    narrationFits: inView(bounds(body)), figureFits: figures.every(el => inView(bounds(el))),
    narrationScroll: scroll, readingOverflow: body ? getComputedStyle(body).overflowY : null,
    moved, pinned,
  };
})()
"""


def _measure(browser, lesson_id, stage, theme):
    measured = _browser_value(browser, MEASURE)
    context = (lesson_id, stage, theme, measured)
    assert measured["viewport"] == measured["doc"] == [800, 480], context
    assert measured["theme"] == theme and measured["back"], context
    assert measured["controls"], context
    assert all(control["fits"] for control in measured["controls"]), context
    if stage != "predict":
        assert measured["narrationFits"] and measured["figureFits"], context
    if stage in ("frame", "explain"):
        assert measured["pinned"], context
        if measured["narrationScroll"] > 1:
            assert measured["readingOverflow"] in ("auto", "scroll"), context
            assert measured["moved"] > 0, context
    if stage in RECORDING_STAGES and lesson_id != 40:
        assert measured["narrationScroll"] <= 1, context


@pytest.mark.slow
@pytest.mark.parametrize("lesson_id", UNITS)
def test_lane464_offline_stage_walk_at_800x480(station_browser, tmp_path, lesson_id):
    browser, origin, pages = station_browser
    path = f"/lesson/{lesson_id}"
    for theme in THEMES:
        with TestClient(_app(tmp_path / theme)) as client:
            _get(client, "/")
            _get(client, f"/unit/{UNITS[lesson_id]}")
            _get(client, path)
            if lesson_id != 40:
                _stage(client, lesson_id, "demo")
            init = browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": (
                f"localStorage.setItem('sigint101.theme', {json.dumps(theme)});\n" + BROWSER_BRIDGE
            )})
            try:
                _navigate(browser, origin, pages, client, path)
                text = _browser_value(browser,
                                      f"document.querySelector({json.dumps(ACTIVE)})?.innerText")
                if lesson_id in LANE464_RECORDINGS:
                    spec = LANE464_RECORDINGS[lesson_id][2]
                    assert MISSING_RECORDING in (text or ""), (lesson_id, "missing state")
                    assert spec["caption"] in text
                    assert all(label in text for label in spec["labels"])
                elif lesson_id == 14:
                    assert WORKED_APRS in (text or ""), "L14 Demo lacks the worked APRS picture"
                    assert all(label in text for label in APRS_LABELS)
                else:
                    assert "STOPPED with an error" in (text or ""), "L40 lacks the transfer choice"

                _drain(browser, client)
                if lesson_id != 40:
                    _measure(browser, lesson_id, "demo", theme)
                    _step(browser, client, "prev", "frame")
                    _measure(browser, lesson_id, "frame", theme)
                    _step(browser, client, "next", "demo")
                    _step(browser, client, "next", "try")
                    _measure(browser, lesson_id, "try", theme)
                    _step(browser, client, "next", "predict")
                _measure(browser, lesson_id, "predict", theme)
                next_stage = "operate" if lesson_id == 40 else "observe"
                calls = _browser_value(browser, "window.lane464.requested.slice()")
                if theme == "sunlight":
                    key = ANSWERS[lesson_id]
                    _click(browser, f'.predict-chip:has(input[value="{key}"])')
                    _click(browser, ".btn-commit")
                    replies = [reply for post, reply in _drain(browser, client)
                               if post.startswith("/api/predict?")]
                    assert len(replies) == 1 and replies[0].status_code == 303
                    _navigate(browser, origin, pages, client, replies[0].headers["location"])
                    assert _current(browser) == next_stage
                    assert client.app.state.progress.get_correct(lesson_id) is True
                else:
                    _step(browser, client, "next", next_stage)
                    assert client.app.state.progress.get_prediction(lesson_id) is None
                _measure(browser, lesson_id, next_stage, theme)
                if lesson_id == 40:
                    assert _browser_value(browser, "document.querySelector("
                                          "'[data-field-lesson=ism]')?.checkVisibility()")
                    _step(browser, client, "next", "observe")
                    _measure(browser, lesson_id, "observe", theme)
                _step(browser, client, "next", "explain")
                _measure(browser, lesson_id, "explain", theme)
                calls += _browser_value(browser, "window.lane464.requested.slice()")
                if lesson_id in LANE464_RECORDINGS:
                    assert not [(method, target) for method, target in calls
                                if method == "GET" and target not in STATUS_READS]
                destination = _browser_value(browser, "(document.querySelector("
                    "'section:not([hidden]) [data-complete]')?.dataset.nextHref || '/')")
                pages[destination] = _get(client, destination).encode()
                _click(browser, "[data-complete]")
                result = [reply for post, reply in _drain(browser, client)
                          if urlsplit(post).path == "/api/complete"]
                assert len(result) == 1 and result[0].status_code == 200
                assert result[0].json()["completed"] is True
                _wait_for_render(browser, "location.href", lambda url: url == origin + destination,
                                 "completion leaves the lesson")
                if lesson_id in LANE464_RECORDINGS:
                    _no_credit(client.app)
            finally:
                browser.call("Page.removeScriptToEvaluateOnNewDocument", init)
