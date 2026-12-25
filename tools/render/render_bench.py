# ABOUTME: C87 render check for Tier A bench challenges at 800x480 across all three kiosk themes.
# ABOUTME: Uses checked-in rtl_433 text, browser-local stubs, and isolated scratch HTML fixtures.

import json
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(REPO) not in sys.path:
    sys.path.insert(1, str(REPO))

from render_logbook import THEMES, load_page, verdict  # noqa: E402
from render_scroll import connect, leave_page  # noqa: E402

RENDER_CHECK = {
    "name": "bench",
    "pages": ("/unit/4", "/unit/4/bench", "/logbook"),
    "scratch": False,
    "order": 135,
}

from sigint101.app import create_app  # noqa: E402
from sigint101.challenges import BENCH_KIND  # noqa: E402
from sigint101.decode import parse_decode_line  # noqa: E402
from sigint101.hardware import RadioProbe  # noqa: E402
from sigint101.progress import Progress  # noqa: E402
from sigint101.stamps import mint  # noqa: E402

FIXTURE = REPO / "tests" / "fixtures" / "rtl_433" / "acurite-tower-repeats.txt"
STEM = "u4-ism-bench"
DIGEST = "b" * 64
LONG_PASSED_EVIDENCE = "Practice passed in 2 tries · 2026-11-28 12:00:00 UTC"
SAVE_WARNING = "Practice saved, but the event log could not be written."

STUB = r"""
((rows, longPassed, saveWarning) => {
  const originalFetch = window.fetch;
  const originalSetTimeout = window.setTimeout;
  window.setTimeout = (fn, delay, ...args) =>
    originalSetTimeout(fn, delay >= 500 ? 40 : delay, ...args);
  window.__benchState = 'missing';
  window.__benchFirstEnable = null;
  if (typeof HTMLButtonElement !== 'undefined') {
    const origDisabled = Object.getOwnPropertyDescriptor(HTMLButtonElement.prototype, 'disabled');
    if (origDisabled && origDisabled.set && origDisabled.get) {
      Object.defineProperty(HTMLButtonElement.prototype, 'disabled', {
        configurable: true,
        enumerable: origDisabled.enumerable,
        get() { return origDisabled.get.call(this); },
        set(val) {
          const wasDisabled = origDisabled.get.call(this);
          origDisabled.set.call(this, val);
          if (!window.__benchFirstEnable && wasDisabled && !val &&
              this.hasAttribute && this.hasAttribute('data-bench-choice')) {
            const listBox = document.querySelector('.bench-replay__list');
            const matchRow = listBox?.querySelector('[data-bench-match="1"]');
            const readSpan = matchRow?.querySelector('.decoder__read');
            const replayBadge = matchRow?.querySelector('.logbook-mark--replay');
            const lb = listBox?.getBoundingClientRect();
            const mr = matchRow?.getBoundingClientRect();
            const rr = readSpan?.getBoundingClientRect();
            const br = replayBadge?.getBoundingClientRect();
            const inBox = (r) => !!lb && !!r && r.height > 0 &&
              r.top >= lb.top - 2 && r.bottom <= lb.bottom + 2;
            const badgePx = replayBadge ? parseFloat(getComputedStyle(replayBadge).fontSize) : 0;
            window.__benchFirstEnable = {
              scrollTop: listBox ? listBox.scrollTop : 0,
              listScrolls: !!listBox && listBox.scrollHeight > listBox.clientHeight,
              valueInView: !!matchRow && inBox(mr) && inBox(rr) &&
                matchRow.textContent.includes('Acurite-Tower') &&
                (readSpan?.textContent || '').includes('id: 12345'),
              replayInView: !!replayBadge && inBox(br) && badgePx >= 18,
              replayBadgePx: badgePx,
            };
          }
        },
      });
    }
  }
  const reply = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), {
    status, headers: {'content-type': 'application/json'}
  }));
  const attempt = {
    attempt_id: 'att-render-1',
    run_id: 'run-render-1',
    started_at: 1000.0,
    window_s: 900,
    tries: 0,
    passed: false,
  };
  const base = {
    unit_id: 4,
    mode: 'bench',
    prompt: 'Run the 433 MHz clip. Which sensor ID decoded from the burst?',
    display_field: 'id',
    choices: [
      {id: 'id-12345', label: '12345'},
      {id: 'id-24680', label: '24680'},
      {id: 'id-54321', label: '54321'},
    ],
    clip_stale: false,
    passed_ever: false,
    pass_count: 0,
    latest_pass: null,
    practice_badge: null,
    error: null,
    save_warning: null,
  };
  function currentBody() {
    if (window.__benchState === 'missing') {
      return {
        ...base,
        state: 'idle',
        clip_available: false,
        can_answer: false,
        attempt: null,
        decodes: [],
        evidence: 'The bench recording is missing.',
      };
    }
    if (window.__benchState === 'decoded') {
      return {
        ...base,
        state: 'finished',
        clip_available: true,
        can_answer: true,
        attempt,
        decodes: rows,
        evidence: '',
      };
    }
    if (window.__benchState === 'passed') {
      return {
        ...base,
        state: 'passed',
        clip_available: true,
        can_answer: false,
        attempt: {...attempt, tries: 2, passed: true},
        decodes: rows,
        passed_ever: true,
        pass_count: 1,
        latest_pass: {tries: 2, passed_at: 1795867200},
        practice_badge: 'PRACTICE',
        evidence: longPassed,
        save_warning: null,
      };
    }
    return {
      ...base,
      state: 'passed',
      clip_available: true,
      can_answer: false,
      attempt: {...attempt, tries: 2, passed: true},
      decodes: rows,
      passed_ever: true,
      pass_count: 1,
      latest_pass: {tries: 2, passed_at: 1795867200},
      practice_badge: 'PRACTICE',
      evidence: longPassed,
      save_warning: saveWarning,
    };
  }
  window.fetch = (address, options) => {
    const path = new URL(address, location.href).pathname;
    if (path === '/api/challenges/4/bench') return reply(currentBody());
    if (path === '/api/challenges/4/bench/start') {
      window.__benchState = 'decoded';
      return reply(currentBody());
    }
    if (path === '/api/challenges/4/bench/answer') {
      window.__benchState = 'passed_warn';
      return reply(currentBody());
    }
    if (path.startsWith('/api/') || (options?.method && options.method !== 'GET')) {
      return reply({available: false}, 503);
    }
    return originalFetch(address, options);
  };
})(%s, %s, %s)
"""

MEASURE_TILE = r"""
function measureBenchTile(theme, html, passedMissingHtml) {
  function countClipped(root) {
    return [...root.querySelectorAll('.tile')].filter(tile => {
      const tr = tile.getBoundingClientRect();
      const meta = tile.querySelector('.tile__meta');
      if (!meta) return false;
      const mr = meta.getBoundingClientRect();
      return mr.bottom > tr.bottom + 1 || meta.scrollWidth > meta.clientWidth + 1;
    }).length;
  }
  const fragment = new DOMParser().parseFromString(html, 'text/html').querySelector('.tiles');
  const current = document.querySelector('.tiles');
  if (!fragment || !current) return null;
  current.replaceWith(fragment);
  const back = document.querySelector('.btn-back')?.getBoundingClientRect();
  const bench = fragment.querySelector('[data-bench-tile]');
  const mark = bench?.querySelector('[data-bench-mark]');
  const tiles = [...fragment.querySelectorAll('.tile')];
  let clipped = countClipped(fragment);
  fragment.scrollTop = fragment.scrollHeight;
  const last = tiles[tiles.length - 1]?.getBoundingClientRect();
  const scrolls = fragment.scrollHeight > fragment.clientHeight &&
    fragment.scrollTop > 0 &&
    !!last && last.bottom <= fragment.getBoundingClientRect().bottom + 1;
  const tileName = bench?.querySelector('.tile__name')?.textContent?.trim() || '';
  const markText = mark?.textContent?.trim() || '';

  // F5: also verify remove-after-pass tile shows BOTH PRACTICE and NO CLIP without clipping.
  let passedMissingFits = false;
  if (passedMissingHtml) {
    const pmFrag = new DOMParser().parseFromString(passedMissingHtml, 'text/html')
      .querySelector('.tiles');
    if (pmFrag) {
      fragment.replaceWith(pmFrag);
      const pmTile = pmFrag.querySelector('[data-bench-tile]');
      const pmMark = pmTile?.querySelector('[data-bench-mark]');
      const pmClip = pmTile?.querySelector('[data-bench-clip]');
      const pmClipped = countClipped(pmFrag);
      clipped += pmClipped;
      passedMissingFits = !!pmTile &&
        pmMark?.textContent?.trim() === 'PRACTICE' &&
        !!pmClip && !pmClip.hidden &&
        getComputedStyle(pmClip).display !== 'none' &&
        pmClip.textContent.trim() === 'NO CLIP' &&
        pmClipped === 0;
    }
  }
  return {
    theme: document.querySelector('.app').dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    back: !!back && back.height >= 72 && back.top >= 0 && back.bottom <= innerHeight,
    hasBenchTile: !!bench,
    tileName,
    markText,
    passedMissingFits,
    scrolls,
    tilesWithClippedMeta: clipped,
  };
}
"""

MEASURE_SCREEN = r"""
async function measureBenchScreen(theme, longPassed, saveWarning) {
  const wait = (ms) => new Promise(resolve => setTimeout(resolve, ms));
  const waitFor = async (pred, tries = 40) => {
    for (let i = 0; i < tries; i++) {
      if (pred()) return true;
      await wait(25);
    }
    return pred();
  };
  const luminance = (rgb) => {
    const ch = rgb.match(/[\d.]+/g).slice(0, 3).map(Number).map(v => {
      const s = v / 255;
      return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return ch[0] * 0.2126 + ch[1] * 0.7152 + ch[2] * 0.0722;
  };
  const contrast = (ink, paper) => {
    const lv = [luminance(ink), luminance(paper)].sort((a, b) => b - a);
    return (lv[0] + 0.05) / (lv[1] + 0.05);
  };
  const screen = document.querySelector('[data-bench-screen]');
  const back = document.querySelector('.btn-back')?.getBoundingClientRect();
  const runBtn = screen?.querySelector('[data-bench-run]');
  const listBox = screen?.querySelector('.bench-replay__list');
  const mark = screen?.querySelector('[data-bench-mark]');
  const evidence = screen?.querySelector('[data-bench-evidence]');
  const choices = [...(screen?.querySelectorAll('[data-bench-choice]') || [])];
  if (!screen || !runBtn || !listBox || !mark || !evidence || choices.length !== 3) return null;

  // 1. Missing-clip state: require NO CLIP reached, Run clip disabled, all 3 chips disabled.
  const reachedMissing = await waitFor(() => mark.textContent.trim() === 'NO CLIP');
  const missingRunDisabled = runBtn.disabled === true;
  const missingChipsDisabled = choices.every(c => c.disabled === true);

  // 2. F1 + F1b: Populated scrolling-decode state with 2 distractors above Acurite-Tower.
  //    Require the geometry captured synchronously inside the chips' disabled setter at the
  //    exact moment of first enable — before any polling tick or checker scroll.
  window.__benchState = 'decoded';
  const reachedDecoded = await waitFor(() => choices.every(c => c.disabled === false));
  const fe = window.__benchFirstEnable;
  const firstEnableCaptured = !!fe;
  const listScrolls = !!fe && fe.listScrolls === true;
  const scrolledIntoView = !!fe && fe.scrollTop > 0;
  const replayBadgePx = fe ? fe.replayBadgePx : 0;
  const decodedValueVisible = !!fe && fe.valueInView === true;
  const replayMarkInView = !!fe && fe.replayInView === true;
  const chipsEnabledAfterDecode = reachedDecoded && firstEnableCaptured &&
    decodedValueVisible && replayMarkInView && choices.every(c => c.disabled === false);

  // F1a: scroll back to the distractors (scrollTop = 0) and confirm a subsequent same-run
  // poll preserves the learner's scroll position and keeps the chips unlocked.
  listBox.scrollTop = 0;
  await wait(140);
  const learnerScrollPreserved = listBox.scrollTop === 0 &&
    choices.every(c => c.disabled === false);

  const runRect = runBtn.getBoundingClientRect();
  const chipRects = choices.map(c => c.getBoundingClientRect());
  const screenRect = screen.getBoundingClientRect();
  const controlsFit = runRect.bottom <= screenRect.bottom + 1 &&
    chipRects.every(r => r.bottom <= screenRect.bottom + 1 && r.bottom <= innerHeight) &&
    runRect.right <= innerWidth &&
    chipRects.every(r => r.right <= innerWidth);

  // 3. Passed state (exact longest passed text) and passed + exact save_warning state.
  window.__benchState = 'passed';
  const reachedPassed = await waitFor(
    () => mark.textContent.trim() === 'PRACTICE' && evidence.textContent.trim() === longPassed
  );
  const evRectPass = evidence.getBoundingClientRect();
  const evidenceFits = reachedPassed &&
    evRectPass.bottom <= screenRect.bottom + 1 &&
    evRectPass.bottom <= innerHeight &&
    evidence.scrollWidth <= evidence.clientWidth + 1;

  window.__benchState = 'passed_warn';
  const reachedWarning = await waitFor(
    () => mark.textContent.trim() === 'PRACTICE' && evidence.textContent.trim() === saveWarning
  );
  const evRectWarn = evidence.getBoundingClientRect();
  const warningFits = reachedWarning &&
    evRectWarn.bottom <= screenRect.bottom + 1 &&
    evRectWarn.bottom <= innerHeight &&
    evidence.scrollWidth <= evidence.clientWidth + 1;
  const markStyle = getComputedStyle(mark);
  const bg = getComputedStyle(document.querySelector('.app')).backgroundColor;
  return {
    theme: document.querySelector('.app').dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    back: !!back && back.height >= 72 && back.top >= 0 && back.bottom <= innerHeight,
    reachedMissing,
    missingRunDisabled,
    missingChipsDisabled,
    reachedDecoded,
    firstEnableCaptured,
    listScrolls,
    scrolledIntoView,
    replayBadgePx,
    replayMarkInView,
    decodedValueVisible,
    chipsEnabledAfterDecode,
    learnerScrollPreserved,
    runHeight: Math.round(runRect.height),
    minChipHeight: Math.round(Math.min(...chipRects.map(r => r.height))),
    controlsFit,
    reachedPassed,
    reachedWarning,
    practiceHollow: markStyle.backgroundColor === 'rgba(0, 0, 0, 0)',
    practiceBorderStyle: markStyle.borderTopStyle,
    practiceContrast: contrast(markStyle.color, bg),
    evidenceFits,
    warningFits,
  };
}
"""

MEASURE_LOGBOOK = r"""
function measureBenchLogbook(theme, html) {
  const fragment = new DOMParser().parseFromString(html, 'text/html').querySelector('.logbook');
  const current = document.querySelector('.logbook');
  if (!fragment || !current) return null;
  current.replaceWith(fragment);
  const app = document.querySelector('.app');
  const back = document.querySelector('.btn-back[href="/operate"]')?.getBoundingClientRect();
  const list = fragment.querySelector('.logbook__entries');
  const benchRow = list?.querySelector('[data-logbook-bench="4"]');
  const stamp = fragment.querySelector('.logbook-mark--stamp');
  const replay = fragment.querySelector('.logbook-mark--replay');
  const practice = benchRow?.querySelector('.logbook-mark--practice');
  if (!app || !list || !benchRow || !stamp || !replay || !practice) return null;
  const luminance = (rgb) => {
    const ch = rgb.match(/[\d.]+/g).slice(0, 3).map(Number).map(v => {
      const s = v / 255;
      return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return ch[0] * 0.2126 + ch[1] * 0.7152 + ch[2] * 0.0722;
  };
  const contrast = (ink, paper) => {
    const lv = [luminance(ink), luminance(paper)].sort((a, b) => b - a);
    return (lv[0] + 0.05) / (lv[1] + 0.05);
  };
  const sStyle = getComputedStyle(stamp);
  const rStyle = getComputedStyle(replay);
  const pStyle = getComputedStyle(practice);
  const paper = getComputedStyle(benchRow).backgroundColor === 'rgba(0, 0, 0, 0)'
    ? getComputedStyle(app).backgroundColor
    : getComputedStyle(benchRow).backgroundColor;
  list.scrollTop = list.scrollHeight;
  const br = benchRow.getBoundingClientRect();
  return {
    theme: app.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    back: !!back && back.height >= 72 && back.top >= 0 && back.bottom <= innerHeight,
    scrolls: list.scrollHeight > list.clientHeight && list.scrollTop > 0 &&
             br.bottom <= list.getBoundingClientRect().bottom + 1,
    hasPracticeRow: benchRow.textContent.includes('PRACTICE') &&
                    benchRow.textContent.includes('Bench (replay)'),
    distinctMarks: stamp.textContent === 'STAMP' &&
                   replay.textContent === 'REPLAY' &&
                   practice.textContent === 'PRACTICE' &&
                   sStyle.backgroundColor !== 'rgba(0, 0, 0, 0)' &&
                   rStyle.backgroundColor === 'rgba(0, 0, 0, 0)' &&
                   pStyle.backgroundColor === 'rgba(0, 0, 0, 0)' &&
                   rStyle.borderTopStyle === 'solid' &&
                   pStyle.borderTopStyle === 'dashed' &&
                   sStyle.borderRadius !== pStyle.borderRadius,
    practiceFontPx: parseFloat(pStyle.fontSize),
    practiceContrast: contrast(pStyle.color, paper),
  };
}
"""


def _no_radio():
    return RadioProbe(False, "lsusb", "render check")


def fixture_rows():
    """Return 2 distractors above the real parsed Acurite-Tower row so it starts offscreen."""
    parsed = None
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        row = parse_decode_line(line.partition(" ")[2])
        if row and row.model == "Acurite-Tower":
            parsed = row.as_dict()
            break
    if parsed is None:
        raise RuntimeError("bench render fixture missing Acurite-Tower row")
    distractor_1 = {
        "ts": "2026-11-02 07:58:28",
        "model": "Other-Sensor",
        "mod": "ASK",
        "freq_hz": 433_920_000,
        "freq2_hz": None,
        "snr_db": 14.0,
        "readings": {"id": 99999, "temperature_C": 19.5, "humidity": 50},
    }
    distractor_2 = {
        "ts": "2026-11-02 07:58:31",
        "model": "Other-Sensor-2",
        "mod": "ASK",
        "freq_hz": 433_920_000,
        "freq2_hz": None,
        "snr_db": 16.0,
        "readings": {"id": 77777, "temperature_C": 21.0, "humidity": 44},
    }
    return [distractor_1, distractor_2, parsed]


def missing_clip_unit_html(base_dir):
    """Render /unit/4 from an isolated app with an explicitly empty recordings_dir (Codex F6)."""
    base = Path(base_dir)
    data_dir = base / "unit_data"
    empty_recordings = base / "empty_recordings"
    data_dir.mkdir(parents=True, exist_ok=True)
    empty_recordings.mkdir(parents=True, exist_ok=True)
    app = create_app(data_dir=data_dir, recordings_dir=empty_recordings, probe=_no_radio)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        return client.get("/unit/4").text


def passed_missing_clip_unit_html(base_dir):
    """Render /unit/4 after an earned PRACTICE pass with the clip absent (F5)."""
    base = Path(base_dir)
    data_dir = base / "unit_passed_data"
    empty_recordings = base / "empty_recordings_passed"
    data_dir.mkdir(parents=True, exist_ok=True)
    empty_recordings.mkdir(parents=True, exist_ok=True)
    prog = Progress(data_dir / "progress.db")
    try:
        prog.stage_attempt(
            BENCH_KIND,
            4,
            1_795_867_200.0,
            900,
            extra={
                "replay_run_id": "run-render-tile-pass",
                "recording": STEM,
                "digest": DIGEST,
                "recording_identity": '{"data":[1],"meta":[2],"root":[3]}',
                "tries": 0,
            },
        )
        aid = prog.attempt(BENCH_KIND, 4)["attempt"]["attempt_id"]
        prog.record_attempt_pass(
            BENCH_KIND,
            4,
            1_795_867_200.0,
            None,
            {
                "passed_at": 1_795_867_210.0,
                "window_s": 900,
                "recording": STEM,
                "digest": DIGEST,
                "answer_field": "id",
                "choice": "id-12345",
            },
            attempt_id=aid,
            tries_from_attempt=True,
        )
    finally:
        prog.close()
    app = create_app(data_dir=data_dir, recordings_dir=empty_recordings, probe=_no_radio)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        return client.get("/unit/4").text


def logbook_bench_html(base_dir):
    """Render /logbook from an isolated app seeded with STAMP, REPLAY, and PRACTICE rows."""
    data_dir = Path(base_dir) / "logbook_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    rows = fixture_rows()
    stamp = mint({
        "kind": "reception",
        "ts": 1_795_867_200.0,
        "payload": {
            "instrument": "ism",
            "tool": "rtl_433",
            "command": "rtl_433 -d 0",
            "freq_hz": 433_920_000,
            "radio": {"kind": "rtl-sdr", "index": 0, "serial": None},
            "item": rows[-1],
        },
    })
    prog = Progress(data_dir / "progress.db")
    try:
        prog.record_stamps([stamp])
        prog.record_replay_seen("ism", recording=STEM, digest=DIGEST, ts=1_795_867_201.0)
        prog.stage_attempt(
            BENCH_KIND,
            4,
            1_795_867_200.0,
            900,
            extra={
                "replay_run_id": "run-render-logbook",
                "recording": STEM,
                "digest": DIGEST,
                "recording_identity": '{"data":[1],"meta":[2],"root":[3]}',
                "tries": 0,
            },
        )
        aid = prog.attempt(BENCH_KIND, 4)["attempt"]["attempt_id"]
        prog.record_attempt_pass(
            BENCH_KIND,
            4,
            1_795_867_200.0,
            None,
            {
                "passed_at": 1_795_867_210.0,
                "window_s": 900,
                "recording": STEM,
                "digest": DIGEST,
                "answer_field": "id",
                "choice": "id-12345",
            },
            attempt_id=aid,
            tries_from_attempt=True,
        )
    finally:
        prog.close()
    app = create_app(data_dir=data_dir, probe=_no_radio)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        return client.get("/logbook").text


def _tile_ok(m, theme):
    return (
        m.get("theme") == theme
        and m.get("doc") == [800, 480]
        and m.get("back") is True
        and m.get("hasBenchTile") is True
        and m.get("tileName") == "Bench (replay)"
        and m.get("markText") == "NO CLIP"
        and m.get("passedMissingFits") is True
        and m.get("scrolls") is True
        and m.get("tilesWithClippedMeta") == 0
    )


def _screen_ok(m, theme):
    return (
        m.get("theme") == theme
        and m.get("doc") == [800, 480]
        and m.get("back") is True
        and m.get("reachedMissing") is True
        and m.get("missingRunDisabled") is True
        and m.get("missingChipsDisabled") is True
        and m.get("reachedDecoded") is True
        and m.get("firstEnableCaptured") is True
        and m.get("listScrolls") is True
        and m.get("scrolledIntoView") is True
        and (m.get("replayBadgePx") or 0) >= 18
        and m.get("replayMarkInView") is True
        and m.get("decodedValueVisible") is True
        and m.get("chipsEnabledAfterDecode") is True
        and m.get("learnerScrollPreserved") is True
        and 72 <= (m.get("runHeight") or 0) <= 84
        and 72 <= (m.get("minChipHeight") or 0) <= 84
        and m.get("controlsFit") is True
        and m.get("reachedPassed") is True
        and m.get("reachedWarning") is True
        and m.get("practiceHollow") is True
        and m.get("practiceBorderStyle") == "dashed"
        and (m.get("practiceContrast") or 0) >= 4.5
        and m.get("evidenceFits") is True
        and m.get("warningFits") is True
    )


def _logbook_ok(m, theme):
    return (
        m.get("theme") == theme
        and m.get("doc") == [800, 480]
        and m.get("back") is True
        and m.get("scrolls") is True
        and m.get("hasPracticeRow") is True
        and m.get("distinctMarks") is True
        and (m.get("practiceFontPx") or 0) >= 18
        and (m.get("practiceContrast") or 0) >= 4.5
    )


def main(console):
    rows = fixture_rows()
    with tempfile.TemporaryDirectory(prefix="sigint101-bench-render-") as tmp:
        unit_html = missing_clip_unit_html(tmp)
        passed_missing_html = passed_missing_clip_unit_html(tmp)
        book_html = logbook_bench_html(tmp)

    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": STUB % (
                    json.dumps(rows),
                    json.dumps(LONG_PASSED_EVIDENCE),
                    json.dumps(SAVE_WARNING),
                ),
            },
        )
        browser.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False},
        )
        load_page(browser, f"{console}/unit/4")
        failed = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")

            load_page(browser, f"{console}/unit/4")
            tile_m = browser.ev(
                f"{MEASURE_TILE}\nmeasureBenchTile("
                f"{json.dumps(theme)}, {json.dumps(unit_html)}, "
                f"{json.dumps(passed_missing_html)})"
            ) or {}
            failed |= verdict(_tile_ok(tile_m, theme), f"bench tile {theme}", tile_m)

            load_page(browser, f"{console}/unit/4/bench")
            screen_ans = browser.call(
                "Runtime.evaluate",
                {
                    "expression": (
                        f"{MEASURE_SCREEN}\nmeasureBenchScreen("
                        f"{json.dumps(theme)}, {json.dumps(LONG_PASSED_EVIDENCE)}, "
                        f"{json.dumps(SAVE_WARNING)})"
                    ),
                    "awaitPromise": True,
                    "returnByValue": True,
                },
            )
            screen_m = screen_ans.get("result", {}).get("value") or {}
            failed |= verdict(_screen_ok(screen_m, theme), f"bench screen {theme}", screen_m)

            load_page(browser, f"{console}/logbook")
            book_m = browser.ev(
                f"{MEASURE_LOGBOOK}\n"
                f"measureBenchLogbook({json.dumps(theme)}, {json.dumps(book_html)})"
            ) or {}
            failed |= verdict(_logbook_ok(book_m, theme), f"bench logbook {theme}", book_m)

        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
