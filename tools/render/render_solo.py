# ABOUTME: Check Tier C solo unit tiles, Hunt/Step A/Step B/Result views, and rack Back at 800x480.
# ABOUTME: Runs an isolated no-radio scratch console seeded with shipped solos and local audits.

import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import uvicorn

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from render_scroll import connect, fence, leave_page  # noqa: E402

from sigint101.app import PACK_DIR, create_app  # noqa: E402
from sigint101.challenges import rack_label  # noqa: E402
from sigint101.hardware import RadioProbe  # noqa: E402
from sigint101.solos import SOLOS, Solo, SoloAuditRecord, score_legal_call  # noqa: E402

RENDER_CHECK = {
    "name": "solo",
    "pages": (
        "/",
        "/unit/4",
        "/unit/5",
        "/unit/8",
        "/unit/9",
        "/operate/ism?back=/unit/4/solo",
        "/operate/ism?back=/capstone",
    ),
    "scratch": True,
    "order": 130,
}

THEMES = ("dark", "sunlight", "red-night")


def _render_solo_fixture():
    """Return every shipped solo wrapped with render-only audit records (never shipped)."""
    by_id = {item.id: item for item in SOLOS}
    for required in ("u4-solo", "u5-solo", "u8-solo", "u9-solo", "capstone-4-9"):
        if required not in by_id:
            raise RuntimeError(f"SOLOS does not define {required!r}")
    audits = {
        leg.audit_id: SoloAuditRecord(
            audit_id=leg.audit_id,
            solo_id=solo.id,
            slot=leg.slot,
            author="render-author",
            evaluator="render-evaluator",
            verdict="pass",
            date="2026-11-29",
            item_revision=leg.item_revision,
        )
        for solo in SOLOS
        for leg in solo.legs
    }
    return SOLOS, audits


TILE_MEASURE = r"""
function measureSoloTile(expectedTheme) {
  const app = document.querySelector('.app');
  const tiles = document.querySelector('.tiles');
  const soloTile = document.querySelector('[data-solo-tile]');
  const mark = soloTile && soloTile.querySelector('[data-solo-mark]');
  const clk = soloTile && soloTile.querySelector('[data-solo-clock]');
  const ui = window.SoloUI;
  if (!app || !tiles || !soloTile || !mark || !clk || !ui) return null;

  const states = ['idle', 'active', 'reception_passed', 'passed', 'call_missed', 'expired'];
  const seenText = new Set();
  const seenShape = new Set();
  let clipped = 0;
  let maxDocW = document.documentElement.scrollWidth;
  let maxDocH = document.documentElement.scrollHeight;

  for (const st of states) {
    const m = ui.markFor(st);
    mark.textContent = m.word;
    mark.className = m.cls;
    clk.hidden = (st !== 'active');
    clk.textContent = st === 'active' ? ui.clock(875) : '00:00';

    const cs = getComputedStyle(mark);
    seenText.add(mark.textContent.trim());
    seenShape.add([cs.borderTopStyle, cs.borderTopWidth, cs.backgroundColor].join('|'));

    maxDocW = Math.max(maxDocW, document.documentElement.scrollWidth);
    maxDocH = Math.max(maxDocH, document.documentElement.scrollHeight);

    for (const t of document.querySelectorAll('.tile')) {
      const meta = t.querySelector('.tile__meta');
      if (!meta) continue;
      if (meta.getBoundingClientRect().bottom - t.getBoundingClientRect().bottom > 1) {
        clipped += 1;
      }
    }
  }

  return {
    theme: app.dataset.theme,
    doc: [maxDocW, maxDocH],
    overflowY: getComputedStyle(tiles).overflowY,
    tilesWithClippedMeta: clipped,
    distinctMarks: seenText.size === 6 && seenShape.size === 6,
  };
}
"""


HOME_MEASURE = r"""
function measureSoloHome(expectedTheme) {
  const app = document.querySelector('.app');
  const tiles = document.querySelector('.tiles');
  const soloTile = document.querySelector('[data-solo-tile][data-solo-id="capstone-4-9"]');
  const mark = soloTile && soloTile.querySelector('[data-solo-mark]');
  const clk = soloTile && soloTile.querySelector('[data-solo-clock]');
  const ui = window.SoloUI;
  if (!app || !tiles || !soloTile || !mark || !clk || !ui) return null;

  const clientBox = (el) => {
    const r = el.getBoundingClientRect();
    const x = r.left + el.clientLeft;
    const y = r.top + el.clientTop;
    return [x, y, x + el.clientWidth, y + el.clientHeight];
  };
  const insideBox = (r, box) => (
    r.width > 0 && r.height > 0 &&
    r.left >= box[0] - 0.5 && r.top >= box[1] - 0.5 &&
    r.right <= box[2] + 0.5 && r.bottom <= box[3] + 0.5
  );
  const screenBox = [0, 0, innerWidth, innerHeight];
  const tileVisibleIn = (tileEl, gridBox) => {
    if (!tileEl.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const tr = tileEl.getBoundingClientRect();
    if (tr.height < 72 || !insideBox(tr, gridBox) || !insideBox(tr, screenBox)) return false;
    const tileClient = clientBox(tileEl);
    for (const sel of ['.tile__name', '.tile__meta']) {
      const part = tileEl.querySelector(sel);
      if (!part || !part.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) {
        return false;
      }
      const pr = part.getBoundingClientRect();
      if (!insideBox(pr, tileClient) || !insideBox(pr, gridBox) || !insideBox(pr, screenBox)) {
        return false;
      }
      const range = document.createRange();
      range.selectNodeContents(part);
      const lines = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
      if (!lines.length || !lines.every(r => insideBox(r, tileClient) && insideBox(r, gridBox))) {
        return false;
      }
    }
    return true;
  };

  // Snapshot the initial load geometry before any state toggle or scroll: rows 1-3 (U1-U9, U1
  // active) must sit wholly inside the visible grid client box without scrolling.
  const allTiles = [...tiles.querySelectorAll('.tile')];
  const loadGridBox = clientBox(tiles);
  let firstThreeRowsWhole = (
    tiles.scrollTop === 0 && tiles.scrollLeft === 0 &&
    allTiles.length >= 9 &&
    allTiles[0].classList.contains('tile--active')
  );
  const firstThreeRowBottoms = [];
  if (firstThreeRowsWhole) {
    for (let i = 0; i < 9; i++) {
      const t = allTiles[i];
      const code = t.querySelector('.tile__code');
      const name = t.querySelector('.tile__name');
      const meta = t.querySelector('.tile__meta');
      if (!code || code.textContent.trim() !== `U${i + 1}` ||
          t.getAttribute('href') !== `/unit/${i + 1}` ||
          !name || !name.textContent.trim() || !meta || !meta.textContent.trim() ||
          !tileVisibleIn(t, loadGridBox)) {
        firstThreeRowsWhole = false;
        break;
      }
    }
  }
  if (firstThreeRowsWhole) {
    for (const start of [0, 3, 6]) {
      const row = allTiles.slice(start, start + 3).map(t => t.getBoundingClientRect());
      if (!row.every(r => Math.abs(r.top - row[0].top) <= 0.5)) firstThreeRowsWhole = false;
      if (row[0].right > row[1].left + 0.5 || row[1].right > row[2].left + 0.5) {
        firstThreeRowsWhole = false;
      }
      firstThreeRowBottoms.push(Math.max(...row.map(r => r.bottom)));
      if (start > 0 && firstThreeRowBottoms[firstThreeRowBottoms.length - 2] > row[0].top + 0.5) {
        firstThreeRowsWhole = false;
      }
    }
  }

  const states = ['idle', 'active', 'reception_passed', 'passed', 'call_missed', 'expired'];
  const seenText = new Set();
  const seenShape = new Set();
  let clipped = 0;
  let maxDocW = document.documentElement.scrollWidth;
  let maxDocH = document.documentElement.scrollHeight;

  for (const st of states) {
    const m = ui.markFor(st);
    mark.textContent = m.word;
    mark.className = m.cls;
    clk.hidden = (st !== 'active');
    clk.textContent = st === 'active' ? ui.clock(2675) : '00:00';

    const cs = getComputedStyle(mark);
    seenText.add(mark.textContent.trim());
    seenShape.add([cs.borderTopStyle, cs.borderTopWidth, cs.backgroundColor].join('|'));

    maxDocW = Math.max(maxDocW, document.documentElement.scrollWidth);
    maxDocH = Math.max(maxDocH, document.documentElement.scrollHeight);

    for (const t of document.querySelectorAll('.tile')) {
      const meta = t.querySelector('.tile__meta');
      if (!meta) continue;
      if (meta.getBoundingClientRect().bottom - t.getBoundingClientRect().bottom > 1) {
        clipped += 1;
      }
    }
  }

  // Every tile after row 3 (remaining units, audited Capstone, and EXAM then OPS last) must be
  // reachable wholly inside the grid's visible client box on scroll. Put the scroll back after.
  const kids = tiles.children;
  const exam = kids[kids.length - 2];
  const ops = kids[kids.length - 1];
  let trackTilesLastReachable = false;
  if (exam && ops && exam.matches('a.tile.tile--track[href="/exam"]') &&
      ops.matches('a.tile.tile--track[href="/operate"]')) {
    const before = tiles.scrollTop;
    let restReachable = true;
    for (const target of allTiles.slice(9)) {
      tiles.scrollTop += target.getBoundingClientRect().top - clientBox(tiles)[1];
      if (!target.getAttribute('href') || !tileVisibleIn(target, clientBox(tiles))) {
        restReachable = false;
        break;
      }
    }
    tiles.scrollTop = tiles.scrollHeight;
    const endBox = clientBox(tiles);
    trackTilesLastReachable = (
      restReachable && tileVisibleIn(exam, endBox) && tileVisibleIn(ops, endBox)
    );
    tiles.scrollTop = before;
  }
  return {
    theme: app.dataset.theme,
    doc: [maxDocW, maxDocH],
    overflowY: getComputedStyle(tiles).overflowY,
    tilesWithClippedMeta: clipped,
    distinctMarks: seenText.size === 6 && seenShape.size === 6,
    capstoneHref: soloTile.getAttribute('href'),
    trackTilesLastReachable,
    firstThreeRowsWhole,
    firstThreeRowBottoms,
  };
}
"""


SCREEN_MEASURE = r"""
function measureSoloScreen(expectedTheme, payloads) {
  const app = document.querySelector('.app');
  const back = document.querySelector('.btn-back');
  const screen = document.querySelector('[data-solo-screen]');
  const apply = window.__soloRenderApply;
  const ui = window.SoloUI;
  if (!app || !back || !screen || !apply || !ui) return null;

  function inViewport(el) {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 &&
           r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
  }
  function unclipped(el) {
    if (!inViewport(el)) return false;
    const cs = getComputedStyle(el);
    if (cs.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 1) return false;
    return true;
  }
  function fontPx(el) {
    return Math.round(parseFloat(getComputedStyle(el).fontSize) || 0);
  }
  function hasGlow(el) {
    const sh = getComputedStyle(el).textShadow || 'none';
    return sh !== 'none';
  }
  function readingScrollWorks(reading) {
    const frame = reading.parentElement;
    const scrollbar = getComputedStyle(reading, '::-webkit-scrollbar');
    const hasGutter = scrollbar.width === '16px' &&
      reading.offsetWidth - reading.clientWidth === 16;
    const cueVisible = frame.hasAttribute('data-more-below');
    let lastTop = reading.scrollTop;
    const keysWork = ['ArrowDown', 'PageDown', 'End'].every(key => {
      const event = new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true});
      document.body.dispatchEvent(event);
      const moved = reading.scrollTop > lastTop;
      lastTop = reading.scrollTop;
      return event.defaultPrevented && moved;
    });
    const reachedEnd = lastTop >= reading.scrollHeight - reading.clientHeight - 1;
    reading.scrollTop = 0;
    return hasGutter && cueVisible && keysWork && reachedEnd;
  }

  let maxDocW = document.documentElement.scrollWidth;
  let maxDocH = document.documentElement.scrollHeight;
  function trackDoc() {
    maxDocW = Math.max(maxDocW, document.documentElement.scrollWidth);
    maxDocH = Math.max(maxDocH, document.documentElement.scrollHeight);
  }

  // 1. Hunt states (idle, active, expired)
  const huntView = screen.querySelector('[data-solo-view="hunt"]');
  const bandEl = screen.querySelector('[data-solo-band]');
  const clueEl = screen.querySelector('[data-solo-clue]');
  const hwEl = screen.querySelector('[data-solo-hw]');
  const legEls = [...screen.querySelectorAll('[data-solo-leg]')];
  const legBandEls = [...screen.querySelectorAll('.solo-leg__band')];
  const legTagEls = [...screen.querySelectorAll('.solo-leg__tag')];
  const legClueEls = [...screen.querySelectorAll('.solo-leg__clue')];
  const legNoteEls = [...screen.querySelectorAll('[data-solo-leg] [data-solo-hw]')];
  const markEl = screen.querySelector('[data-solo-mark]');
  const clkEl = screen.querySelector('[data-solo-clock]');
  const startBtn = screen.querySelector('[data-solo-start]');
  const rackBtn = screen.querySelector('[data-solo-rack]');
  const evEl = screen.querySelector('[data-solo-evidence]');
  let huntFits = true;
  let huntNotesFit = legNoteEls.length === legEls.length;
  let huntBottom = 0;
  let huntKeyHeights = [];
  const briefEls = legEls.length
    ? [...legEls, ...legBandEls, ...legTagEls, ...legClueEls]
    : (hwEl ? [bandEl, clueEl, hwEl] : [bandEl, clueEl]);
  if (!briefEls.length || briefEls.some(e => !e)) return null;
  const huntEls = [...briefEls, markEl, clkEl, startBtn, rackBtn, evEl];
  for (const st of ['idle', 'active', 'expired']) {
    apply(payloads[st]);
    trackDoc();
    if (huntView.hidden || huntView.scrollHeight > huntView.clientHeight + 1) huntFits = false;
    if (!huntEls.every(inViewport)) {
      huntFits = false;
    }
    if (legEls.length && !legClueEls.every(unclipped)) {
      huntFits = false;
    }
    huntNotesFit &&= legEls.every((card, i) => {
      const note = card.querySelector('[data-solo-hw]');
      return note && unclipped(note) && note.textContent === payloads[st].legs[i].hardware_note;
    });
    huntBottom = Math.max(huntBottom, evEl.getBoundingClientRect().bottom);
    huntKeyHeights = [startBtn, rackBtn].map(e => Math.round(e.getBoundingClientRect().height));
  }
  const huntGlow = legEls.length
    ? [...legBandEls, ...legClueEls, ...legNoteEls].some(hasGlow)
    : (hasGlow(bandEl) || hasGlow(clueEl));

  // 2. Step A
  apply(payloads.reception_passed, { step: 'a' });
  trackDoc();
  const viewA = screen.querySelector('[data-solo-view="call-a"]');
  const heardEl = screen.querySelector('[data-solo-heard]');
  const promptEl = screen.querySelector('[data-solo-legal-prompt]');
  const choiceBtns = [...screen.querySelectorAll('[data-solo-call-choice]')];
  const stepAFits = (
    !viewA.hidden &&
    viewA.scrollHeight <= viewA.clientHeight + 1 &&
    inViewport(heardEl) && unclipped(promptEl) &&
    choiceBtns.length === 3 && choiceBtns.every(inViewport)
  );
  const stepAHeights = choiceBtns.map(e => Math.round(e.getBoundingClientRect().height));
  const stepAGlow = hasGlow(promptEl);

  // 3. Step B (longest 3 why chips + Change call beside Submit call in one 74 px foot row)
  const callSlot = ui.activeCallLeg(payloads.reception_passed).slot;
  const passedCall = payloads.passed.legs.find(l => l.slot === callSlot).call_result;
  apply(payloads.reception_passed, {
    step: 'b', call: passedCall.call, whyKey: passedCall.why_key,
  });
  trackDoc();
  const viewB = screen.querySelector('[data-solo-view="call-b"]');
  const pickedEl = screen.querySelector('[data-solo-picked-call]');
  const whyChips = [...screen.querySelectorAll('.solo-why-chip')];
  const changeBtn = screen.querySelector('[data-solo-change-call]');
  const submitBtn = screen.querySelector('[data-solo-submit]');
  const cr = changeBtn.getBoundingClientRect();
  const sr = submitBtn.getBoundingClientRect();
  const footSameRow = Math.abs(cr.top - sr.top) <= 2 && cr.right < sr.left;
  const stepBFits = (
    !viewB.hidden &&
    viewB.scrollHeight <= viewB.clientHeight + 1 &&
    inViewport(pickedEl) &&
    whyChips.length === 3 && whyChips.every(unclipped) &&
    inViewport(changeBtn) && inViewport(submitBtn) &&
    footSameRow
  );
  const stepBChipHeights = whyChips.map(e => Math.round(e.getBoundingClientRect().height));
  const stepBFootHeights = [Math.round(cr.height), Math.round(sr.height)];
  const stepBBottom = Math.round(Math.max(cr.bottom, sr.bottom));

  // 4. Result (PASSED and MISSED)
  const viewRes = screen.querySelector('[data-solo-view="result"]');
  const reading = screen.querySelector('[data-solo-result-reading]');
  const resMark = screen.querySelector('[data-solo-result-mark]');
  const resHeard = screen.querySelector('[data-solo-result-heard]');
  const partRx = screen.querySelector('[data-solo-part-rx]');
  const partLaw = screen.querySelector('[data-solo-part-law]');
  const fbEl = screen.querySelector('[data-solo-feedback]');
  const citeEl = screen.querySelector('[data-solo-cite]');
  const summary = [...viewRes.querySelectorAll('.solo-result__head [data-solo-result-summary]')];
  const retryBtn = screen.querySelector('[data-solo-retry]');
  const lawBtn = screen.querySelector('[data-solo-law]');
  let resultFits = true;
  let resultReadingFits = Boolean(reading);
  let resultLegsMatch = Boolean(reading);
  let resultSummaryFits = Boolean(reading);
  let resultScrollWorks = Boolean(reading);
  let resultReadingPx = [];
  let resultHeights = [];
  const partShapes = new Set();
  for (const st of ['passed', 'call_missed']) {
    apply(payloads[st]);
    trackDoc();
    if (viewRes.hidden || viewRes.scrollHeight > viewRes.clientHeight + 1) resultFits = false;
    if (![resMark, partRx, retryBtn, lawBtn].every(inViewport)) {
      resultFits = false;
    }
    if (reading) {
      const cards = [...reading.querySelectorAll('[data-solo-result-leg]')];
      const actualLegs = payloads[st].legs;
      const rect = reading.getBoundingClientRect();
      resultSummaryFits &&= summary.length === actualLegs.length && summary.every((mark, i) => {
        const leg = actualLegs[i];
        const result = leg.call_result;
        const outcome = result.legal_passed ? 'RIGHT' :
          (result.call_correct && !result.why_correct ? 'WHY MISSED' : 'CALL MISSED');
        return mark.dataset.soloResultSummary === String(leg.slot) &&
          mark.textContent === leg.band_label + '\n' + outcome &&
          unclipped(mark) && mark.getBoundingClientRect().bottom <= rect.top;
      });
      resultLegsMatch &&= cards.length === actualLegs.length && cards.every((card, i) => {
        const leg = actualLegs[i];
        const result = leg.call_result;
        const mark = card.querySelector('[data-solo-part-law]');
        const call = card.querySelector('[data-solo-result-call]');
        const whyMissed = result.call_correct && !result.why_correct;
        const expectedMark = result.legal_passed ? 'LEGAL CALL: RIGHT' :
          (whyMissed ? 'CALL RIGHT · WHY MISSED' : 'LEGAL CALL: MISSED');
        const expectedCite = result.cite ? 'Authority: ' + result.cite : '';
        const cs = getComputedStyle(mark);
        partShapes.add([cs.borderTopStyle, cs.borderTopWidth, cs.backgroundColor].join('|'));
        return card.dataset.soloResultLeg === String(leg.slot) &&
          card.querySelector('h2').textContent === leg.band_label &&
          call.textContent === 'Your call: ' + ui.callLabel(result.call) &&
          mark.textContent === expectedMark &&
          card.querySelector('[data-solo-result-heard]').textContent === (leg.evidence || '') &&
          card.querySelector('[data-solo-feedback]').textContent === result.feedback &&
          card.querySelector('[data-solo-cite]').textContent === expectedCite;
      });
      const overflow = reading.scrollHeight - reading.clientHeight;
      resultReadingFits &&= inViewport(reading) && reading.clientHeight >= 72 &&
        rect.top >= resMark.getBoundingClientRect().bottom &&
        rect.bottom <= retryBtn.getBoundingClientRect().top &&
        reading.scrollWidth <= reading.clientWidth + 1 &&
        ['auto', 'scroll'].includes(getComputedStyle(reading).overflowY);
      resultScrollWorks &&= readingScrollWorks(reading);
      if (overflow > 1 && cards.length) {
        reading.scrollTop = reading.scrollHeight;
        resultReadingFits &&= reading.scrollTop >= overflow - 1 &&
          cards.at(-1).getBoundingClientRect().bottom <= rect.bottom + 1 &&
          [back, retryBtn, lawBtn].every(inViewport);
        reading.scrollTop = 0;
      }
      resultReadingPx = [reading.clientHeight, reading.scrollHeight];
    } else {
      if (![resHeard, partLaw].every(inViewport) || !unclipped(fbEl) || !unclipped(citeEl)) {
        resultFits = false;
      }
      const csLaw = getComputedStyle(partLaw);
      partShapes.add(
        [partLaw.textContent.trim(), csLaw.borderTopStyle, csLaw.backgroundColor].join('|')
      );
    }
    resultHeights = [retryBtn, lawBtn].map(e => Math.round(e.getBoundingClientRect().height));
  }

  const backRect = back.getBoundingClientRect();
  const briefFonts = legEls.length
    ? [...legBandEls, ...legTagEls, ...legClueEls, ...legNoteEls].map(fontPx)
    : [fontPx(bandEl), fontPx(clueEl), ...(hwEl ? [fontPx(hwEl)] : [])];
  return {
    theme: app.dataset.theme,
    doc: [maxDocW, maxDocH],
    back: inViewport(back) && backRect.height >= 72,
    huntFits,
    huntNotesFit,
    huntCluePx: legClueEls.length ? Math.min(...legClueEls.map(fontPx)) : null,
    huntBottom: Math.ceil(huntBottom),
    huntKeyHeights,
    stepAFits,
    stepAHeights,
    stepBFits,
    footSameRow,
    stepBChipHeights,
    stepBFootHeights,
    stepBBottom,
    resultFits,
    resultReadingFits,
    resultLegsMatch,
    resultSummaryFits,
    resultScrollWorks,
    resultReadingPx,
    resultHeights,
    distinctResultParts: partShapes.size === 2,
    promptGlow: huntGlow || stepAGlow,
    minFontPx: Math.min(
      ...briefFonts,
      fontPx(evEl), fontPx(heardEl), fontPx(promptEl),
      fontPx(pickedEl), ...whyChips.map(fontPx), fontPx(fbEl), fontPx(citeEl),
    ),
  };
}
function measureCapstoneScreen(expectedTheme, slot, payloads) {
  return measureSoloScreen(expectedTheme, payloads);
}
"""


RACK_MEASURE = r"""
function measureSoloRack(expectedTheme) {
  const app = document.querySelector('.app');
  const back = document.querySelector('.btn-back');
  const title = document.querySelector('.statusbar__title');
  const rdsPick = document.querySelector('[data-rack-pick="rds"]');
  if (!app || !back || !title || !rdsPick) return null;
  const br = back.getBoundingClientRect();
  const tr = title.getBoundingClientRect();
  const backOk = br.width > 0 && br.height >= 72 && br.left >= 0 && br.top >= 0 &&
                 br.right <= innerWidth + 0.5 && br.bottom <= innerHeight + 0.5;
  const titleUnclipped = tr.width > 0 && tr.height > 0 &&
                         title.scrollWidth <= title.clientWidth + 1;
  return {
    theme: app.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
    back: backOk,
    backHref: back.getAttribute('href'),
    backLabel: (back.querySelector('.btn-back__label') || back).textContent.trim(),
    rdsPickHref: rdsPick.getAttribute('href'),
    titleUnclipped,
  };
}
function measureCapstoneRack(expectedTheme) {
  return measureSoloRack(expectedTheme);
}
"""


_SAMPLE_EVIDENCE = {
    "ism": "ISM · rtl_433 · 433.92 MHz · 2026-11-28 12:02:11 UTC",
    "acars": "ACARS · acarsdec · 131.55 MHz · 2026-11-29 12:02:11 UTC",
    "sstv": "SSTV · sstv · 437.55 MHz · 2026-11-30 12:02:11 UTC",
    "lora": "LoRa · meshtasticd · localhost:4403 · 2026-11-29 12:02:11 UTC",
}


def _base_leg_dict(leg) -> dict:
    return {
        "slot": leg.slot,
        "band_label": leg.band_label,
        "clue": leg.clue,
        "hardware_note": leg.hardware_note,
        "passed": False,
        "called": False,
    }


def _heard_leg_dict(leg) -> dict:
    return {
        **_base_leg_dict(leg),
        "passed": True,
        "evidence": _SAMPLE_EVIDENCE.get(
            leg.instrument, f"{rack_label(leg.instrument)} · 2026-11-29 12:02:11 UTC"
        ),
        "legal_prompt": leg.legal_prompt,
        "why_options": [{"key": o.key, "label": o.label} for o in leg.why_options],
    }


def _capstone_result_leg(leg, *, passed: bool) -> dict:
    # Use actual score combinations and stress each card with its longest available feedback.
    scores = [
        score_legal_call(leg, call, option.key)
        for option in leg.why_options
        for call in ("legal", "illegal", "not_sure")
    ]
    result = max(
        (score for score in scores if score["legal_passed"] == passed),
        key=lambda score: len(score["feedback"]),
    )
    return {**_heard_leg_dict(leg), "called": True, "call_result": result}


def _screen_payloads(solo: Solo, leg_index: int = 0) -> dict:
    leg = solo.legs[leg_index]
    base_legs = [_base_leg_dict(item) for item in solo.legs]
    heard_leg = _heard_leg_dict(leg)
    opt_ok = next((o for o in leg.why_options if "legal" in o.supports), leg.why_options[0])
    distractors = [o for o in leg.why_options if o.key != opt_ok.key]
    opt_miss = max(distractors or [opt_ok], key=lambda o: len(o.feedback))

    reception_legs = [
        (
            heard_leg
            if i == leg_index
            else ({**item, "passed": True, "called": True} if i < leg_index else item)
        )
        for i, item in enumerate(base_legs)
    ]
    passed_legs = [
        (
            {
                **heard_leg,
                "called": True,
                "call_result": {
                    "call": "legal", "why_key": opt_ok.key,
                    "call_correct": True, "why_correct": True, "legal_passed": True,
                    "feedback": opt_ok.feedback, "cite": opt_ok.cite,
                    "law_section": opt_ok.law_section, "item_revision": leg.item_revision,
                },
            }
            if i == leg_index
            else {**item, "passed": True, "called": True}
        )
        for i, item in enumerate(base_legs)
    ]
    missed_legs = [
        (
            {
                **heard_leg,
                "called": True,
                "call_result": {
                    "call": "legal", "why_key": opt_miss.key,
                    "call_correct": True, "why_correct": False, "legal_passed": False,
                    "feedback": opt_miss.feedback, "cite": opt_miss.cite,
                    "law_section": opt_miss.law_section, "item_revision": leg.item_revision,
                },
            }
            if i == leg_index
            else {**item, "passed": True, "called": True}
        )
        for i, item in enumerate(base_legs)
    ]
    active_legs = base_legs
    if len(solo.legs) > 1:
        passed_legs = [_capstone_result_leg(item, passed=True) for item in solo.legs]
        missed_legs = [
            _capstone_result_leg(item, passed=i == leg_index)
            for i, item in enumerate(solo.legs)
        ]
        active_legs = [
            item if i == leg_index else {**item, "passed": True, "called": True}
            for i, item in enumerate(base_legs)
        ]
    rem_active = max(0, solo.window_s - 25)
    return {
        "idle": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "idle", "window_s": solo.window_s, "started_at": None, "remaining_s": 0,
            "reason": None, "error": None, "passed_before_date": "2026-11-28",
            "legs": base_legs,
        },
        "active": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "active", "window_s": solo.window_s, "started_at": 1_764_330_000.0,
            "remaining_s": rem_active, "reason": None, "error": None,
            "passed_before_date": "2026-11-28", "legs": active_legs,
        },
        "expired": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "expired", "window_s": solo.window_s, "started_at": 1_764_330_000.0,
            "remaining_s": 0, "reason": "clock_moved", "error": None,
            "passed_before_date": None, "legs": base_legs,
        },
        "reception_passed": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "reception_passed", "window_s": solo.window_s,
            "started_at": 1_764_330_000.0, "remaining_s": 0, "reason": None, "error": None,
            "passed_before_date": None, "legs": reception_legs,
        },
        "passed": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "passed", "window_s": solo.window_s, "started_at": 1_764_330_000.0,
            "remaining_s": 0, "reason": None, "error": None,
            "passed_before_date": "2026-11-28", "legs": passed_legs,
        },
        "call_missed": {
            "id": solo.id, "unit_id": solo.unit_id, "title": solo.title,
            "state": "call_missed", "window_s": solo.window_s, "started_at": 1_764_330_000.0,
            "remaining_s": 0, "reason": None, "error": None,
            "passed_before_date": None, "legs": missed_legs,
        },
    }


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _run_server(data_dir: Path, clock_fn):
    solos, audits = _render_solo_fixture()
    port = _free_port()
    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=data_dir,
        clock=clock_fn,
        probe=lambda: RadioProbe(False, "lsusb", "render check"),
        solos=solos,
        solo_audits=audits,
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(40):
        try:
            with urlopen(f"{base}/", timeout=1):
                return server, thread, base, solos
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("scratch solo console did not start")


def _stop_server(server, thread):
    server.should_exit = True
    thread.join(timeout=5)


def load_page(browser, url):
    # Through the render proxy, never the console itself (render_scroll.fence).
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


def _heights_ok(heights, lo=72, hi=80) -> bool:
    return bool(heights) and all(lo <= h <= hi for h in heights)


def _screen_measures_ok(screen: dict, theme: str) -> bool:
    return (
        screen.get("theme") == theme
        and screen.get("doc") == [800, 480]
        and screen.get("back") is True
        and screen.get("huntFits") is True
        and _heights_ok(screen.get("huntKeyHeights"))
        and screen.get("stepAFits") is True
        and _heights_ok(screen.get("stepAHeights"))
        and screen.get("stepBFits") is True
        and screen.get("footSameRow") is True
        and _heights_ok(screen.get("stepBChipHeights"), lo=72, hi=84)
        and _heights_ok(screen.get("stepBFootHeights"))
        and screen.get("resultFits") is True
        and _heights_ok(screen.get("resultHeights"))
        and screen.get("distinctResultParts") is True
        and screen.get("promptGlow") is False
        and screen.get("minFontPx", 0) >= 18
    )


def main(_console=None):
    browser = connect()
    failed = False
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride",
                     {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False})
        with tempfile.TemporaryDirectory(prefix="sigint101-solo-render-") as tmp:
            server, thread, base, solos = _run_server(Path(tmp), lambda: 1_764_330_000.0)
            unit_solos = [s for s in solos if s.unit_id is not None]
            capstones = [s for s in solos if s.unit_id is None]
            unit_payloads = {solo.id: json.dumps(_screen_payloads(solo, 0)) for solo in unit_solos}
            capstone_payloads = {
                (cap.id, leg.slot): json.dumps(_screen_payloads(cap, idx))
                for cap in capstones
                for idx, leg in enumerate(cap.legs)
            }
            try:
                load_page(browser, f"{base}/")
                for theme in THEMES:
                    browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")

                    for solo in unit_solos:
                        unit_tag = f"u{solo.unit_id}"
                        load_page(browser, f"{base}/unit/{solo.unit_id}")
                        tile = (
                            browser.ev(f"{TILE_MEASURE}\nmeasureSoloTile({json.dumps(theme)})")
                            or {}
                        )
                        tile_ok = (
                            tile.get("theme") == theme
                            and tile.get("doc") == [800, 480]
                            and tile.get("overflowY") in ("auto", "scroll")
                            and tile.get("tilesWithClippedMeta") == 0
                            and tile.get("distinctMarks") is True
                        )
                        failed |= verdict(tile_ok, f"solo tile {unit_tag} {theme}", tile)

                        load_page(browser, f"{base}/unit/{solo.unit_id}/solo")
                        screen = browser.ev(
                            f"{SCREEN_MEASURE}\nmeasureSoloScreen("
                            f"{json.dumps(theme)}, {unit_payloads[solo.id]})"
                        ) or {}
                        failed |= verdict(
                            _screen_measures_ok(screen, theme),
                            f"solo screen {unit_tag} {theme}",
                            screen,
                        )

                    for cap in capstones:
                        load_page(browser, f"{base}/")
                        home = (
                            browser.ev(f"{HOME_MEASURE}\nmeasureSoloHome({json.dumps(theme)})")
                            or {}
                        )
                        home_ok = (
                            home.get("theme") == theme
                            and home.get("doc") == [800, 480]
                            and home.get("overflowY") in ("auto", "scroll")
                            and home.get("tilesWithClippedMeta") == 0
                            and home.get("distinctMarks") is True
                            and home.get("capstoneHref") == "/capstone"
                            and home.get("trackTilesLastReachable") is True
                            and home.get("firstThreeRowsWhole") is True
                        )
                        failed |= verdict(home_ok, f"solo home capstone {theme}", home)

                        load_page(browser, f"{base}/capstone")
                        for leg in cap.legs:
                            cap_screen = browser.ev(
                                f"{SCREEN_MEASURE}\nmeasureCapstoneScreen("
                                f"{json.dumps(theme)}, {leg.slot}, "
                                f"{capstone_payloads[(cap.id, leg.slot)]})"
                            ) or {}
                            failed |= verdict(
                                _screen_measures_ok(cap_screen, theme)
                                and cap_screen.get("huntNotesFit") is True
                                and cap_screen.get("huntCluePx") == 20
                                and 0 < cap_screen.get("huntBottom", 0) <= 480
                                and cap_screen.get("resultReadingFits") is True
                                and cap_screen.get("resultLegsMatch") is True
                                and cap_screen.get("resultSummaryFits") is True
                                and cap_screen.get("resultScrollWorks") is True,
                                f"solo capstone leg{leg.slot} {theme}",
                                cap_screen,
                            )

                    load_page(browser, f"{base}/operate/ism?back=/unit/4/solo")
                    rack = browser.ev(
                        f"{RACK_MEASURE}\nmeasureSoloRack({json.dumps(theme)})"
                    ) or {}
                    rack_ok = (
                        rack.get("theme") == theme
                        and rack.get("doc") == [800, 480]
                        and rack.get("back") is True
                        and rack.get("backHref") == "/unit/4/solo"
                        and rack.get("backLabel") == "Solo"
                        and rack.get("rdsPickHref") == "/operate/rds?back=/unit/4/solo"
                        and rack.get("titleUnclipped") is True
                    )
                    failed |= verdict(rack_ok, f"solo rack {theme}", rack)

                    load_page(browser, f"{base}/operate/ism?back=/capstone")
                    cap_rack = browser.ev(
                        f"{RACK_MEASURE}\nmeasureCapstoneRack({json.dumps(theme)})"
                    ) or {}
                    cap_rack_ok = (
                        cap_rack.get("theme") == theme
                        and cap_rack.get("doc") == [800, 480]
                        and cap_rack.get("back") is True
                        and cap_rack.get("backHref") == "/capstone"
                        and cap_rack.get("backLabel") == "Capstone"
                        and cap_rack.get("rdsPickHref") == "/operate/rds?back=/capstone"
                        and cap_rack.get("titleUnclipped") is True
                    )
                    failed |= verdict(cap_rack_ok, f"solo capstone rack {theme}", cap_rack)
            finally:
                _stop_server(server, thread)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
