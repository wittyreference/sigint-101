# ABOUTME: Red-stage tests for the 800x480 gallery QA pass across exam, rack and lesson screens.
# ABOUTME: Covers Items A2-1 through A2-12 in headless Chromium and through the in-process console.

import json
import random
import re
import time
from html import unescape

import pytest
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.exam import build_exam, load_pool
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.operate import INSTRUMENTS, instrument
from sigint101.retrieval import DAY_S
from sigint101.units import teaching_order
from tests.test_platform_layout import (
    THEMES,
    NoGauge,
    _open,
    _panel_order,
    _probe,
    _seek,
)
from tests.test_platform_layout import browser as browser
from tests.test_platform_layout import course as course

NAMED_REVIEW_CARDS = (
    ("T1A01", "A"),
    ("T7B06", "B"),
    ("T0B06", "A"),
    ("T0A01", "A"),
    ("T1D07", None),
    ("T1D08", None),
    ("T1D09", None),
    ("T0B07", None),
)
OBSERVE_PREFIXES = ("Your call:", "Revised call:", "After reveal:", "Not locked in:")
SIM_LONG_QUESTIONS = ("T7B06", "T2C06", "T1F07", "T2A06")
EXPECTED_RACK_GROUPS = [
    "Spectrum",
    "Aircraft and ships",
    "Pagers and packets",
    "Surveillance cues",
    "Devices",
]

# Shared cue helper implementing Item A2-4's scroll-frame cue convention (reused in A2-1 and A2-4).
CUE_JS = r"""
function cueState(frame, pseudo) {
  if (!frame) return {drawn: false, absent: true, detail: 'missing .scroll-frame'};
  const cs = getComputedStyle(frame, pseudo);
  const content = cs.content;
  const display = cs.display;
  const visibility = cs.visibility;
  const opacity = parseFloat(cs.opacity);
  const width = parseFloat(cs.width);
  const height = parseFloat(cs.height);
  const hasContent = content !== 'none' && content !== 'normal';
  const drawn = hasContent && display !== 'none' && visibility === 'visible' &&
    opacity >= 0.3 && width >= 6 && height >= 6;
  const absent = !hasContent || display === 'none' || opacity === 0;
  return {
    drawn,
    absent,
    detail: `content=${content} display=${display} vis=${visibility} ` +
      `opacity=${Number.isFinite(opacity) ? opacity : 'NaN'} ` +
      `size=${Number.isFinite(width) ? width.toFixed(1) : 'auto'}x` +
      `${Number.isFinite(height) ? height.toFixed(1) : 'auto'}px`,
  };
}
"""

# Shared geometry helper for measuring a rendered ::after pseudo-element box.
PSEUDO_BOX_JS = r"""
function pseudoBox(host, pseudo) {
  const cs = getComputedStyle(host, pseudo);
  if (cs.position === 'absolute' || cs.position === 'fixed') {
    const cw = parseFloat(cs.width);
    const ch = parseFloat(cs.height);
    if (!Number.isFinite(cw) || !Number.isFinite(ch)) return null;
    const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    const bdrX = (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
    const bdrY = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
    const bw = cs.boxSizing === 'border-box' ? cw : cw + padX + bdrX;
    const bh = cs.boxSizing === 'border-box' ? ch : ch + padY + bdrY;
    let cb = view;
    if (cs.position === 'absolute') {
      let anc = host;
      while (anc && getComputedStyle(anc).position === 'static') {
        anc = anc.parentElement;
      }
      cb = anc ? clientBox(anc) : view;
    }
    const topV = parseFloat(cs.top);
    const bottomV = parseFloat(cs.bottom);
    const leftV = parseFloat(cs.left);
    const rightV = parseFloat(cs.right);
    const mt = parseFloat(cs.marginTop) || 0;
    const mb = parseFloat(cs.marginBottom) || 0;
    const ml = parseFloat(cs.marginLeft) || 0;
    const mr = parseFloat(cs.marginRight) || 0;
    let x;
    let y;
    if (Number.isFinite(rightV) && !Number.isFinite(leftV)) {
      x = cb[2] - rightV - mr - bw;
    } else if (Number.isFinite(leftV)) {
      x = cb[0] + leftV + ml;
    } else {
      return null;
    }
    if (Number.isFinite(bottomV) && !Number.isFinite(topV)) {
      y = cb[3] - bottomV - mb - bh;
    } else if (Number.isFinite(topV)) {
      y = cb[1] + topV + mt;
    } else {
      return null;
    }
    let box = [x, y, x + bw, y + bh];
    if (cs.transform && cs.transform !== 'none') {
      const m = new DOMMatrix(cs.transform);
      const parts = cs.transformOrigin.split(' ');
      const ox = x + (parseFloat(parts[0]) || 0);
      const oy = y + (parseFloat(parts[1]) || 0);
      const pts = [
        [box[0], box[1]], [box[2], box[1]], [box[0], box[3]], [box[2], box[3]],
      ].map(([px, py]) => {
        const pt = m.transformPoint(new DOMPoint(px - ox, py - oy));
        return [pt.x + ox, pt.y + oy];
      });
      box = [
        Math.min(...pts.map(pt => pt[0])),
        Math.min(...pts.map(pt => pt[1])),
        Math.max(...pts.map(pt => pt[0])),
        Math.max(...pts.map(pt => pt[1])),
      ];
    }
    return box;
  }
  const hide = document.createElement('style');
  hide.textContent = '[data-probe-hide-after]::after { content: none !important; }';
  document.head.appendChild(hide);
  const probe = document.createElement('span');
  const raw = cs.content;
  probe.textContent = (raw.startsWith('"') && raw.endsWith('"')) ? JSON.parse(raw) : raw;
  for (const prop of [
    'display', 'position', 'top', 'right', 'bottom', 'left',
    'flexGrow', 'flexShrink', 'flexBasis', 'alignSelf', 'order',
    'width', 'height', 'minWidth', 'minHeight', 'boxSizing',
    'marginTop', 'marginRight', 'marginBottom', 'marginLeft',
    'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'borderTop', 'borderRight', 'borderBottom', 'borderLeft',
    'fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight',
    'letterSpacing', 'textTransform', 'whiteSpace', 'transform', 'transformOrigin',
  ]) {
    probe.style[prop] = cs[prop];
  }
  host.setAttribute('data-probe-hide-after', '');
  host.appendChild(probe);
  const box = rect(probe);
  probe.remove();
  host.removeAttribute('data-probe-hide-after');
  hide.remove();
  return box;
}
"""

# Shared hanging-indent helper (used by Test 1(e) guard and Test 10 practice-exam check).
HANGING_INDENT_JS = r"""
function wrappedLineLefts(label) {
  const rects = lineRects(label);
  const lines = [];
  for (const item of rects) {
    let line = lines.find(l => Math.abs(l.top - item.box[1]) < 2);
    if (!line) {
      line = {top: item.box[1], left: item.box[0]};
      lines.push(line);
    } else {
      line.left = Math.min(line.left, item.box[0]);
    }
  }
  lines.sort((a, b) => a.top - b.top);
  return lines;
}
function hangingIndentOffenders(chips) {
  const issues = [];
  let wrappedCount = 0;
  for (let i = 0; i < chips.length; i++) {
    const label = $('.predict-chip__label', chips[i]);
    if (!label) {
      issues.push(`chip[${i}]-missing-label (0px)`);
      continue;
    }
    const lines = wrappedLineLefts(label);
    if (lines.length < 2) continue;
    wrappedCount++;
    const firstLeft = lines[0].left;
    for (let li = 1; li < lines.length; li++) {
      const delta = Math.abs(lines[li].left - firstLeft);
      if (delta > 1.0) {
        issues.push(
          `chip[${i}]-line-${li}-indent (delta=${delta.toFixed(1)}px ` +
          `line0=${firstLeft.toFixed(1)}px line${li}=${lines[li].left.toFixed(1)}px)`
        );
      }
    }
  }
  return {issues, wrappedCount};
}
"""

REVIEW_CARD_JS = CUE_JS + HANGING_INDENT_JS + r"""
function overflowPx(box, frameBox) {
  return Math.max(
    frameBox[0] - box[0],
    frameBox[1] - box[1],
    box[2] - frameBox[2],
    box[3] - frameBox[3],
  );
}
function scrollingAncestors(el) {
  const out = [];
  for (let a = el && el.parentElement; a; a = a.parentElement) {
    if (isScroll(a)) out.push(a);
  }
  return out;
}
function questionCheck(question, phase) {
  const issues = [];
  if (!question || !visible(question)) {
    return [`${phase}-question-missing (0px)`];
  }
  const qBox = rect(question);
  if (!inside(qBox, view)) {
    issues.push(`${phase}-question-offscreen (overflow=${overflowPx(qBox, view).toFixed(1)}px)`);
  }
  for (const anc of scrollingAncestors(question)) {
    const aBox = clientBox(anc);
    if (!inside(qBox, aBox)) {
      issues.push(
        `${phase}-question-clipped-by-scroller (overflow=${overflowPx(qBox, aBox).toFixed(1)}px)`
      );
    }
  }
  if (!unclipped(question, qBox)) {
    issues.push(`${phase}-question-clipped (top=${qBox[1].toFixed(1)}px)`);
  }
  return issues;
}
async function inspectReviewCard(checkAllFourFit, checkHanging, checkScrollKeys = false) {
  const issues = [];
  const question = $('h1.exam__question');
  const chips = $$('.exam-chip');
  const note = $('.exam-note');
  if (!chips.length) return ['missing-exam-chips (0px)'];
  const scroller = scrollingAncestors(chips[0])[0] || null;
  if (!scroller) return ['missing-choices-scroller (0px)'];
  const sBox = clientBox(scroller);

  // (a) T1A01: all four .exam-chip boxes fit inside scroller and screen at scrollTop 0.
  if (checkAllFourFit) {
    if (chips.length !== 4) {
      issues.push(`chip-count=${chips.length} (0px)`);
    }
    if (scroller.scrollTop > 0.5) {
      issues.push(`initial-scrollTop (${scroller.scrollTop.toFixed(1)}px)`);
    }
    for (let i = 0; i < chips.length; i++) {
      const cBox = rect(chips[i]);
      if (!inside(cBox, sBox)) {
        issues.push(
          `chip[${i}]-outside-scroller (overflow=${overflowPx(cBox, sBox).toFixed(1)}px)`
        );
      }
      if (!inside(cBox, view)) {
        issues.push(
          `chip[${i}]-outside-screen (overflow=${overflowPx(cBox, view).toFixed(1)}px)`
        );
      }
    }
  }

  // (b) Question wholly inside screen and every scrolling ancestor at load.
  issues.push(...questionCheck(question, 'load'));

  // (c) Any chip or note outside scroller client box at load requires [data-more-below] + cue.
  const tracked = note ? [...chips, note] : chips;
  let maxOut = 0;
  for (const el of tracked) {
    const out = overflowPx(rect(el), sBox);
    if (out > maxOut) maxOut = out;
  }
  if (maxOut > 0.5) {
    const frameEl = scroller.parentElement && scroller.parentElement.matches('.scroll-frame')
      ? scroller.parentElement : null;
    if (!frameEl) {
      issues.push(`more-below-missing-scroll-frame (overflow=${maxOut.toFixed(1)}px)`);
    } else {
      if (!frameEl.hasAttribute('data-more-below')) {
        issues.push(`missing-data-more-below (overflow=${maxOut.toFixed(1)}px)`);
      }
      const cue = cueState(frameEl, '::after');
      if (!cue.drawn) {
        issues.push(`missing-more-below-cue (overflow=${maxOut.toFixed(1)}px ${cue.detail})`);
      }
    }
  }

  // (e) Guard: wrapped chip labels keep hanging indent.
  if (checkHanging) {
    issues.push(...hangingIndentOffenders(chips).issues);
  }

  if (checkScrollKeys) {
    if (!scroller.matches('.exam__scroll') ||
        !scroller.parentElement || !scroller.parentElement.matches('.scroll-frame')) {
      issues.push('scroller-not-exam__scroll');
    }
    const body = $('.exam__body');
    if (body && isScroll(body)) {
      issues.push('exam__body-still-scrolls');
    }
    if (scroller.scrollHeight - scroller.clientHeight > 2) {
      document.dispatchEvent(new KeyboardEvent('keydown', {
        key: 'PageDown',
        bubbles: true,
        cancelable: true,
      }));
      await frame();
      if (!(scroller.scrollTop > 0)) {
        issues.push('pagedown-did-not-scroll');
      }
    }
  }

  // (d) Scroll scroller to its end: question stays visible; last chip and note inside scroller.
  scroller.scrollTop = scroller.scrollHeight;
  scroller.dispatchEvent(new Event('scroll'));
  await frame();
  await frame();
  const sBoxEnd = clientBox(scroller);
  issues.push(...questionCheck(question, 'scrolled'));
  const lastChip = chips.at(-1);
  if (lastChip) {
    const lBox = rect(lastChip);
    if (!inside(lBox, sBoxEnd)) {
      issues.push(
        `scrolled-last-chip-outside-scroller (overflow=${overflowPx(lBox, sBoxEnd).toFixed(1)}px)`
      );
    }
  }
  if (note) {
    const nBox = rect(note);
    if (!inside(nBox, sBoxEnd)) {
      issues.push(
        `scrolled-note-outside-scroller (overflow=${overflowPx(nBox, sBoxEnd).toFixed(1)}px)`
      );
    }
  }
  return issues;
}
"""


def _first_wrong_letter(question) -> str:
    return next(letter for letter in sorted(question.options) if letter != question.answer)


def _seed_sim_question(app, qid: str):
    """Seed a 35-question practice exam with `qid` as question 1 (mirrors test_exam_home_fit)."""
    pool, store = app.state.exam_pool, app.state.exam_store
    question = pool.get(qid)
    assert question is not None, qid
    others = [q for q in build_exam(pool, rng=random.Random(306)) if q.group != question.group]
    sheet = [qid, *(q.id for q in others)]
    assert len(sheet) == 35
    store.start_sim(sheet)
    return question


class _SitePages:
    def __init__(self, app, client, tmp_path_factory):
        self.app = app
        self.client = client
        self._tmp_path_factory = tmp_path_factory
        self._cache: dict[str, str] = {}
        self._sim_cache: dict[str, str] = {}
        self._missed_recall: tuple[int, int, str] | None = None

    def get(self, route: str) -> str:
        if route not in self._cache:
            reply = self.client.get(route)
            assert reply.status_code == 200, (route, reply.status_code)
            self._cache[route] = reply.text
        return self._cache[route]

    def exam_sim_html(self, qid: str) -> str:
        if qid not in self._sim_cache:
            _seed_sim_question(self.app, qid)
            reply = self.client.get("/exam/sim")
            assert reply.status_code == 200, (qid, reply.status_code)
            self._sim_cache[qid] = reply.text
        return self._sim_cache[qid]

    def missed_recall_html(self) -> tuple[int, int, str]:
        if self._missed_recall is None:
            data = self._tmp_path_factory.mktemp("gallery-qa-recall")
            now = time.time()
            app = create_app(
                pack_dir=PACK_DIR,
                data_dir=data,
                clock=lambda: now,
                probe=lambda: RadioProbe(False, "lsusb", "gallery qa recall"),
                list_devices=lambda: (),
                battery_gauge=NoGauge(),
                power_notice_path=data / "power-notice",
                recordings_dir=data / "recordings",
            )
            packs = load_lessons(PACK_DIR)
            ordered = [packs[lid] for lid in teaching_order() if lid in packs]
            source = next(item for item in ordered if item.check)
            target = next(item for item in ordered if item.id != source.id)
            wrong_key = next(
                c["key"] for c in source.check["choices"] if c["key"] != source.check["answer"]
            )
            with TestClient(app) as client:
                chk = client.post(
                    f"/api/check?lesson_id={source.id}",
                    data={"choice": source.check["answer"]},
                    follow_redirects=False,
                )
                assert chk.status_code == 303, chk.status_code
                progress = app.state.progress
                progress.mark_completed(source.id)
                progress.enroll_recall([source.id], now=now - 2 * DAY_S)
                before = client.get(f"/lesson/{target.id}")
                assert before.status_code == 200
                assert 'data-stage="recall"' in before.text
                post = client.post(
                    f"/api/recall?lesson_id={target.id}&source={source.id}&card=1",
                    data={"choice": wrong_key},
                    follow_redirects=False,
                )
                assert post.status_code == 303, (post.status_code, post.text)
                after = client.get(post.headers["location"])
                assert after.status_code == 200
                assert "predict--committed" in after.text
                assert "predict-chip--answer" in after.text
                self._missed_recall = (target.id, source.id, after.text)
        return self._missed_recall


@pytest.fixture(scope="module")
def site_pages(tmp_path_factory):
    """Render non-lesson routes once through a no-radio scratch console."""
    data = tmp_path_factory.mktemp("gallery-qa-rack-data")
    now = time.time()
    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=data,
        clock=lambda: now,
        probe=lambda: RadioProbe(False, "lsusb", "gallery qa test"),
        list_devices=lambda: (),
        battery_gauge=NoGauge(),
        power_notice_path=data / "power-notice",
        recordings_dir=data / "recordings",
    )
    with TestClient(app) as client:
        yield _SitePages(app, client, tmp_path_factory)


# --- Item A2-1: Exam Trainer review cards fit or cue, and keep the question in view -------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_exam_review_cards_fit_or_cue(site_pages, browser, theme):
    pool = load_pool()
    offenders = []
    for qid, explicit_choice in NAMED_REVIEW_CARDS:
        question = pool.get(qid)
        assert question is not None, qid
        choice = explicit_choice or _first_wrong_letter(question)
        route = f"/exam/review/{qid}?choice={choice}"
        _open(browser, site_pages.get(route), theme, mode="normal")
        issues = _probe(
            browser,
            REVIEW_CARD_JS + f"return await inspectReviewCard({json.dumps(qid == 'T1A01')}, true);",
        )
        offenders.extend(f"{route}:{theme}:{issue}" for issue in issues)
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


@pytest.mark.slow
def test_a2_every_review_card_keeps_question_and_cue(site_pages, browser):
    pool = load_pool()
    checked = 0
    offending_ids = []
    offenders = []
    for question in pool.questions:
        checked += 1
        choice = _first_wrong_letter(question)
        route = f"/exam/review/{question.id}?choice={choice}"
        _open(browser, site_pages.get(route), "dark", mode="normal")
        issues = _probe(
            browser,
            REVIEW_CARD_JS + "return await inspectReviewCard(false, false, true);",
        )
        if issues:
            offending_ids.append(question.id)
            offenders.extend(f"{question.id}:dark:{issue}" for issue in issues)
    assert not offenders, (
        f"checked {checked} review cards; {len(offending_ids)} cards failed "
        f"({len(offenders)} checks):\n" + "\n".join(offenders)
    )


@pytest.mark.slow
def test_a2_review_scroll_cue_clears_note_text(site_pages, browser):
    route = "/exam/review/T2A10?choice=A"
    html = site_pages.get(route)
    offenders = []
    for theme in THEMES:
        _open(browser, html, theme, mode="normal")
        issues = _probe(
            browser,
            CUE_JS + PSEUDO_BOX_JS + r"""
            await frame();
            await frame();
            const out = [];
            const scroller = $('.exam__scroll');
            const frameEl = scroller && scroller.parentElement &&
              scroller.parentElement.matches('.scroll-frame')
              ? scroller.parentElement : null;
            if (!scroller || !frameEl) {
              return ['missing-exam-scroll-or-frame (0px)'];
            }
            if (scroller.scrollTop > 0.5) {
              out.push(`initial-scrollTop (${scroller.scrollTop.toFixed(1)}px)`);
            }
            const note = $('.exam-note', scroller);
            if (!note) {
              out.push('missing-exam-note (0px)');
            }
            const overflow = scroller.scrollHeight - scroller.clientHeight;
            const hasMore = frameEl.hasAttribute('data-more-below');
            const cue = cueState(frameEl, '::after');
            if (overflow > 2) {
              if (!hasMore) {
                out.push(`missing-data-more-below (overflow=${overflow.toFixed(1)}px)`);
              }
              if (!cue.drawn) {
                out.push(
                  `missing-more-below-cue (overflow=${overflow.toFixed(1)}px ${cue.detail})`
                );
              }
            }
            if (hasMore && cue.drawn) {
              const cueBox = pseudoBox(frameEl, '::after');
              if (!cueBox) {
                out.push(`unmeasurable-more-below-cue (${cue.detail})`);
                return out;
              }
              const sBox = clientBox(scroller);
              const targets = [];
              const chips = $$('.exam-chip', scroller);
              chips.forEach((el, idx) => targets.push([`exam-chip[${idx}]`, el]));
              if (note) targets.push(['exam-note', note]);
              for (const [kind, el] of targets) {
                const lines = lineRects(el);
                for (let i = 0; i < lines.length; i++) {
                  const b = lines[i].box;
                  const clipped = [
                    Math.max(b[0], sBox[0]),
                    Math.max(b[1], sBox[1]),
                    Math.min(b[2], sBox[2]),
                    Math.min(b[3], sBox[3]),
                  ];
                  if (clipped[2] <= clipped[0] || clipped[3] <= clipped[1]) continue;
                  const ox = Math.min(cueBox[2], clipped[2]) - Math.max(cueBox[0], clipped[0]);
                  const oy = Math.min(cueBox[3], clipped[3]) - Math.max(cueBox[1], clipped[1]);
                  if (ox > 1.0 && oy > 1.0) {
                    out.push(
                      `cue-overlaps-${kind}[${i}] ` +
                      `(overlap=${ox.toFixed(1)}x${oy.toFixed(1)}px ` +
                      `cue=[${cueBox.map(v => v.toFixed(1)).join(',')}] ` +
                      `line=[${clipped.map(v => v.toFixed(1)).join(',')}])`
                    );
                  }
                }
              }
            }
            return out;
            """,
        )
        offenders.extend(f"{route}:{theme}:{issue}" for issue in issues)
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-2: observe call chip is never cut --------------------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_observe_call_chip_never_cut(course, browser, theme):
    lessons, pages, _ = course
    offenders = []
    checked = 0
    for lid, lesson in lessons.items():
        if "observe" not in lesson.stage_order or "observe-call" not in pages[lid]["committed"]:
            continue
        checked += 1
        _open(browser, pages[lid]["committed"], theme)
        observe_count = _panel_order(lesson).count("observe")
        labels = [c["label"] for c in lesson.choices]
        for occ in range(observe_count):
            _seek(browser, "observe", occ)
            issues = _probe(
                browser,
                f"""
                const p = panel();
                const chip = $('.observe-call', p);
                if (!chip) return ['missing-observe-call (0px)'];
                const title = $('.stage-panel__title', p);
                const eyebrow = $('.stage-panel__eyebrow', p);
                const pBox = rect(p);
                const prefixes = {json.dumps(OBSERVE_PREFIXES)};
                const labels = {json.dumps(labels)};
                const out = [];
                for (const prefix of prefixes) {{
                  for (const label of labels) {{
                    const b = document.createElement('b');
                    b.textContent = label;
                    chip.replaceChildren(document.createTextNode(prefix + ' '), b);
                    chip.hidden = false;
                    await frame();
                    await frame();
                    const cut = chip.scrollWidth - chip.clientWidth;
                    const cBox = rect(chip);
                    const tag = `${{prefix}} ${{label}}`;
                    if (cut > 0.5) {{
                      out.push(`observe-call-cut[${{tag}}] (cut=${{cut.toFixed(1)}}px ` +
                        `scroll=${{chip.scrollWidth}}px client=${{chip.clientWidth}}px)`);
                    }}
                    if (!inside(cBox, pBox)) {{
                      const over = Math.max(
                        pBox[0] - cBox[0], pBox[1] - cBox[1], cBox[2] - pBox[2], cBox[3] - pBox[3]
                      );
                      out.push(
                        `observe-call-outside-panel[${{tag}}] (overflow=${{over.toFixed(1)}}px)`
                      );
                    }}
                    if (title && visible(title) && !title.matches('.sr-only') &&
                        overlaps(cBox, rect(title))) {{
                      out.push(`observe-call-overlaps-title[${{tag}}]`);
                    }}
                    if (eyebrow && visible(eyebrow) && overlaps(cBox, rect(eyebrow))) {{
                      out.push(`observe-call-overlaps-eyebrow[${{tag}}]`);
                    }}
                  }}
                }}
                return out;
                """,
            )
            offenders.extend(f"/lesson/{lid}:observe#{occ}:{theme}:{issue}" for issue in issues)
    assert checked > 0, "no lessons with an observe-call chip were found"
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-3: Operator mode title stays one line and Capture moves to the picker --------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_rack_title_one_line_and_capture_in_picker(site_pages, browser, theme):
    offenders = []
    for inst in INSTRUMENTS:
        for suffix in ("", "?back=/capstone"):
            route = f"/operate/{inst.key}{suffix}"
            _open(browser, site_pages.get(route), theme, mode="unavailable")
            issues = _probe(
                browser,
                r"""
                const out = [];
                const bar = $('.statusbar');
                const title = $('.statusbar__title');
                if (!bar || !title || !visible(title)) {
                  out.push('missing-statusbar-title (0px)');
                } else {
                  const lines = lineRects(title);
                  if (lines.length !== 1) {
                    const tBox = rect(title);
                    out.push(
                      `title-wrapped (lines=${lines.length} ` +
                      `size=${w(tBox).toFixed(1)}x${h(tBox).toFixed(1)}px)`
                    );
                  }
                  const tBox = rect(title);
                  const controls = $$('.statusbar a, .statusbar button, .statusbar__status')
                    .filter(el => visible(el) && !el.contains(title) && !title.contains(el));
                  for (const ctrl of controls) {
                    const cBox = rect(ctrl);
                    if (overlaps(tBox, cBox)) {
                      const ox = Math.min(tBox[2], cBox[2]) - Math.max(tBox[0], cBox[0]);
                      const oy = Math.min(tBox[3], cBox[3]) - Math.max(tBox[1], cBox[1]);
                      out.push(
                        `title-overlaps-${ctrl.className || ctrl.tagName} ` +
                        `(overlap=${ox.toFixed(1)}x${oy.toFixed(1)}px)`
                      );
                    }
                  }
                }
                if ($('.statusbar a[href="/capture"]')) {
                  out.push('capture-still-in-statusbar (0px)');
                }
                const capLinks = $$('a[href="/capture"]');
                if (capLinks.length !== 1) {
                  out.push(`capture-link-count=${capLinks.length} (0px)`);
                } else {
                  const cap = capLinks[0];
                  const picker = $('.rack__picker');
                  const firstGroup = picker ? $('.rack__group', picker) : null;
                  const heading = firstGroup
                    ? $('.rack__group-title', firstGroup)?.textContent.trim()
                    : null;
                  if (!picker || !picker.contains(cap)) {
                    out.push('capture-outside-picker (0px)');
                  } else if (!firstGroup || heading !== 'Spectrum' || !firstGroup.contains(cap)) {
                    out.push(`capture-wrong-group (heading=${heading})`);
                  } else {
                    const firstInst = $('a[href^="/operate/"]', firstGroup);
                    if (!firstInst || !(cap.compareDocumentPosition(firstInst) &
                        Node.DOCUMENT_POSITION_FOLLOWING)) {
                      out.push('capture-not-before-first-instrument-pick (0px)');
                    }
                  }
                  const capH = h(rect(cap));
                  if (capH < 72 - 0.5) {
                    out.push(`capture-pick-too-short (height=${capH.toFixed(1)}px)`);
                  }
                }
                return out;
                """,
            )
            offenders.extend(f"{route}:{theme}:{issue}" for issue in issues)
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-4: rack picker scrolls only as needed and draws above/below cues -------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_rack_picker_scrolls_to_the_pick_and_draws_cues(site_pages, browser, theme):
    offenders = []
    for inst in INSTRUMENTS:
        route = f"/operate/{inst.key}"
        _open(browser, site_pages.get(route), theme, mode="unavailable")
        issues = _probe(
            browser,
            CUE_JS + r"""
            await frame();
            await frame();
            const out = [];
            const chooser = $('.rack__chooser');
            const picker = $('.rack__picker');
            const pick = picker ? $('.rack__pick--on', picker) : null;
            if (!chooser || !picker || !pick) {
              return ['missing-picker-elements (0px)'];
            }

            // (a) Active pick wholly inside picker client box, scrolled no further than needed.
            const pBox = clientBox(picker);
            const pickBox = rect(pick);
            if (!inside(pickBox, pBox)) {
              const over = Math.max(
                pBox[0] - pickBox[0], pBox[1] - pickBox[1],
                pickBox[2] - pBox[2], pickBox[3] - pBox[3]
              );
              out.push(`active-pick-outside-picker (overflow=${over.toFixed(1)}px)`);
            }
            const bottomGap = pBox[3] - pickBox[3];
            if (picker.scrollTop > 0.5 && Math.abs(bottomGap) > 2.0) {
              out.push(
                `picker-overscrolled (scrollTop=${picker.scrollTop.toFixed(1)}px ` +
                `bottomGap=${bottomGap.toFixed(1)}px)`
              );
            }

            // (b) Cues at top, middle, and bottom of the picker.
            const maxScroll = picker.scrollHeight - picker.clientHeight;
            if (maxScroll <= 2) {
              out.push(`picker-not-scrollable (room=${maxScroll.toFixed(1)}px)`);
              return out;
            }

            // Top (scrollTop = 0)
            picker.scrollTop = 0;
            picker.dispatchEvent(new Event('scroll'));
            await frame();
            await frame();
            if (!chooser.hasAttribute('data-more-below')) {
              out.push(`top-missing-data-more-below (room=${maxScroll.toFixed(1)}px)`);
            }
            const topAfter = cueState(chooser, '::after');
            if (!topAfter.drawn) {
              out.push(`top-missing-below-cue (${topAfter.detail})`);
            }
            const topBefore = cueState(chooser, '::before');
            if (chooser.hasAttribute('data-more-above') || !topBefore.absent) {
              out.push(`top-unexpected-above-cue (${topBefore.detail})`);
            }

            // Middle
            picker.scrollTop = Math.round(maxScroll / 2);
            picker.dispatchEvent(new Event('scroll'));
            await frame();
            await frame();
            if (!chooser.hasAttribute('data-more-above')) {
              out.push(
                `middle-missing-data-more-above (scrollTop=${picker.scrollTop.toFixed(1)}px)`
              );
            }
            const midBefore = cueState(chooser, '::before');
            if (!midBefore.drawn) {
              out.push(`middle-missing-above-cue (${midBefore.detail})`);
            }
            const midAfter = cueState(chooser, '::after');
            if (!midAfter.drawn) {
              out.push(`middle-missing-below-cue (${midAfter.detail})`);
            }

            // Bottom
            picker.scrollTop = picker.scrollHeight;
            picker.dispatchEvent(new Event('scroll'));
            await frame();
            await frame();
            if (!chooser.hasAttribute('data-more-above')) {
              out.push(`end-missing-data-more-above (scrollTop=${picker.scrollTop.toFixed(1)}px)`);
            }
            const endBefore = cueState(chooser, '::before');
            if (!endBefore.drawn) {
              out.push(`end-missing-above-cue (${endBefore.detail})`);
            }
            const endAfter = cueState(chooser, '::after');
            if (chooser.hasAttribute('data-more-below') || !endAfter.absent) {
              out.push(`end-unexpected-below-cue (${endAfter.detail})`);
            }
            return out;
            """,
        )
        offenders.extend(f"{route}:{theme}:{issue}" for issue in issues)
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-5: rail gate clears the last pip ---------------------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_rail_gate_clears_the_last_pip(course, browser, theme):
    lessons, pages, _ = course
    offenders = []
    for lid, lesson in lessons.items():
        _open(browser, pages[lid]["walk"], theme)
        seen_counts: dict[str, int] = {}
        predict_at = lesson.stage_order.index("predict")
        for stage in _panel_order(lesson):
            occ = seen_counts.get(stage, 0)
            seen_counts[stage] = occ + 1
            _seek(browser, stage, occ)
            # A lesson with a screen list takes "Predict first" away once the question is behind.
            gone = bool(lesson.screens) and lesson.stage_order.index(stage) > predict_at
            issues = _probe(
                browser,
                f"const gone = {json.dumps(gone)};\n"
                r"""
                const out = [];
                const rail = $('.rail');
                const gate = $('.rail__gate', rail);
                const pips = $$('.rail-pip', rail);
                if (!rail || !gate || !pips.length || (!gone && !visible(gate))) {
                  return ['missing-rail-or-gate (0px)'];
                }
                if (gone) {
                  if (visible(gate)) out.push('gate-shown-after-the-question (0px)');
                } else {
                  const rBox = clientBox(rail);
                  const gBox = rect(gate);
                  if (!inside(gBox, rBox)) {
                    const over = Math.max(
                      rBox[0] - gBox[0], rBox[1] - gBox[1], gBox[2] - rBox[2], gBox[3] - rBox[3]
                    );
                    out.push(`gate-outside-rail (overflow=${over.toFixed(1)}px)`);
                  }
                  if (!inside(gBox, view)) {
                    const over = Math.max(
                      view[0] - gBox[0], view[1] - gBox[1], gBox[2] - view[2], gBox[3] - view[3]
                    );
                    out.push(`gate-outside-screen (overflow=${over.toFixed(1)}px)`);
                  }
                  const lastBox = rect(pips.at(-1));
                  const gap = gBox[0] - lastBox[2];
                  if (gap < 16 - 0.5) {
                    out.push(`gate-gap-too-small (gap=${gap.toFixed(1)}px)`);
                  }
                }
                const boxes = pips.map(rect);
                for (let i = 0; i < pips.length; i++) {
                  const cut = pips[i].scrollWidth - pips[i].clientWidth;
                  if (cut > 0.5) {
                    out.push(
                      `pip-clipped[${pips[i].dataset.stage}] (cut=${cut.toFixed(1)}px)`
                    );
                  }
                  for (let j = i + 1; j < pips.length; j++) {
                    if (overlaps(boxes[i], boxes[j])) {
                      out.push(
                        `pips-overlap[${pips[i].dataset.stage},${pips[j].dataset.stage}]`
                      );
                    }
                  }
                }
                return out;
                """,
            )
            offenders.extend(f"/lesson/{lid}#{stage}:{theme}:{issue}" for issue in issues)
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-6: tight primary keys draw no blinking cursor block --------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_tight_primary_keys_draw_no_caret(site_pages, course, browser, theme):
    lessons, pages, _ = course
    offenders = []
    check_js = r"""
    function lineCount(el) {
      const tops = [];
      for (const item of lineRects(el)) {
        if (!tops.some(t => Math.abs(t - item.box[1]) < 2)) tops.push(item.box[1]);
      }
      return tops.length;
    }
    const keys = $$('.ppm__measure, .prov__capture, .btn--primary').filter(visible);
    const out = [];
    let matched = 0;
    for (const key of keys) {
      const lines = lineCount(key);
      const tight = key.matches('.ppm__measure, .prov__capture') || lines >= 2;
      if (!tight) continue;
      matched++;
      const cs = getComputedStyle(key, '::after');
      if (cs.content !== 'none' && cs.display !== 'none') {
        out.push(
          `caret-drawn[${key.textContent.trim().replace(/\s+/g, ' ')}] ` +
          `(lines=${lines} content=${cs.content} display=${cs.display} ` +
          `width=${w(rect(key)).toFixed(1)}px)`
        );
      }
    }
    return {out, matched};
    """

    for route in ("/operate/clock", "/operate/health"):
        _open(browser, site_pages.get(route), theme, mode="unavailable")
        res = _probe(browser, check_js)
        if res["matched"] == 0:
            offenders.append(f"{route}:{theme}:missing-tight-key (0px)")
        offenders.extend(f"{route}:{theme}:{issue}" for issue in res["out"])

    for lid, lesson in lessons.items():
        html = pages[lid]["walk"]
        if "ppm__measure" not in html and "prov__capture" not in html:
            continue
        _open(browser, html, theme)
        seen_counts: dict[str, int] = {}
        for stage in _panel_order(lesson):
            occ = seen_counts.get(stage, 0)
            seen_counts[stage] = occ + 1
            _seek(browser, stage, occ)
            res = _probe(browser, check_js)
            offenders.extend(f"/lesson/{lid}#{stage}:{theme}:{issue}" for issue in res["out"])

    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-7: answer marks sit inside their chips ---------------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_answer_marks_sit_inside_their_chips(course, browser, theme):
    lessons, pages, _ = course
    offenders = []
    checked = 0
    for lid, lesson in lessons.items():
        if not lesson.check:
            continue
        checked += 1
        _open(browser, pages[lid]["missed"], theme)
        _seek(browser, "check")
        issues = _probe(
            browser,
            f"""
            const p = panel();
            const chip = $('.predict-chip--answer', p);
            const mark = chip ? $('.predict-chip__mark', chip) : null;
            const label = chip ? $('.predict-chip__label', chip) : null;
            if (!chip || !mark || !label || !visible(mark)) {{
              return ['missing-answer-chip-or-mark (0px)'];
            }}
            const out = [];
            const chipBox = rect(chip);
            const chipH = h(chipBox);
            if (Math.abs(chipH - 76) > 0.5) {{
              out.push(`chip-height-changed (height=${{chipH.toFixed(1)}}px)`);
            }}
            const cBox = clientBox(chip);
            const mBox = rect(mark);
            const insets = [
              ['left', mBox[0] - cBox[0]],
              ['top', mBox[1] - cBox[1]],
              ['right', cBox[2] - mBox[2]],
              ['bottom', cBox[3] - mBox[3]],
            ];
            for (const [side, px] of insets) {{
              if (px < 3.95) {{
                out.push(`mark-inset-${{side}} (${{px.toFixed(1)}}px)`);
              }}
            }}
            const textLines = [];
            const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
            const range = document.createRange();
            for (let n = walker.nextNode(); n; n = walker.nextNode()) {{
              if (mark.contains(n) || !n.textContent.trim()) continue;
              range.selectNodeContents(n);
              for (const r of range.getClientRects()) {{
                if (r.width <= 0 || r.height <= 0) continue;
                let line = textLines.find(l => Math.abs(l.top - r.top) < 2);
                if (!line) {{
                  line = {{top: r.top, bottom: r.bottom}};
                  textLines.push(line);
                }} else {{
                  line.top = Math.min(line.top, r.top);
                  line.bottom = Math.max(line.bottom, r.bottom);
                }}
              }}
            }}
            if (textLines.length === 1) {{
              const gap = mBox[1] - textLines[0].bottom;
              if (gap < 3.95) {{
                out.push(`mark-gap-below-one-line-label (gap=${{gap.toFixed(1)}}px)`);
              }}
            }}
            if ({json.dumps(lid == 1)}) {{
              const result = $('.check__result', p);
              const foot = $('.stage-foot', p);
              if (!result || !foot) {{
                out.push('lesson1-missing-result-or-foot (0px)');
              }} else {{
                const resClient = clientBox(result);
                const whyLines = $$('.verdict__why', result).flatMap(el => lineRects(el));
                if (!whyLines.length) {{
                  out.push('lesson1-missing-verdict-why (0px)');
                }}
                for (let i = 0; i < whyLines.length; i++) {{
                  const b = whyLines[i].box;
                  if (!inside(b, resClient)) {{
                    const over = Math.max(
                      resClient[0] - b[0], resClient[1] - b[1],
                      b[2] - resClient[2], b[3] - resClient[3]
                    );
                    out.push(
                      `lesson1-verdict-line[${{i}}]-outside-result ` +
                      `(overflow=${{over.toFixed(1)}}px)`
                    );
                  }}
                }}
                const rBox = rect(result);
                const fBox = rect(foot);
                if (rBox[3] > fBox[1] + 0.5) {{
                  out.push(
                    `lesson1-result-overlaps-foot (overlap=${{(rBox[3] - fBox[1]).toFixed(1)}}px)`
                  );
                }}
              }}
            }}
            return out;
            """,
        )
        offenders.extend(f"/lesson/{lid}:{theme}:{issue}" for issue in issues)
    assert checked > 0, "no lessons with a check were found"
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-8: missed check and missed recall fill the answer, not the wrong pick --------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_missed_check_fills_the_answer_not_the_wrong_pick(site_pages, course, browser, theme):
    lessons, pages, _ = course
    offenders = []
    check_js = r"""
    function resolveColour(varName) {
      const probe = document.createElement('span');
      probe.style.backgroundColor = `var(${varName})`;
      probe.style.color = `var(${varName})`;
      probe.style.display = 'none';
      $('.app').append(probe);
      const cs = getComputedStyle(probe);
      const out = {bg: cs.backgroundColor, fg: cs.color};
      probe.remove();
      return out;
    }
    const p = panel();
    const selBg = resolveColour('--sel-bg').bg;
    const okBg = resolveColour('--ok').bg;
    const selInk = resolveColour('--sel-ink').fg;
    const chips = $$('.predict-chip', p);
    const wrongChip = chips.find(
      c => c.querySelector('input:checked') && !c.classList.contains('predict-chip--answer')
    );
    const ansChip = $('.predict-chip--answer', p);
    const out = [];
    if (!wrongChip) {
      out.push('missing-checked-wrong-chip (0px)');
    } else {
      const wStyle = getComputedStyle(wrongChip);
      if (wStyle.borderTopStyle !== 'dashed') {
        out.push(`wrong-chip-border-not-dashed (borderTopStyle=${wStyle.borderTopStyle})`);
      }
      if (wStyle.backgroundColor === selBg) {
        out.push(`wrong-chip-filled-with-sel-bg (bg=${wStyle.backgroundColor})`);
      }
      const wAfter = getComputedStyle(wrongChip, '::after');
      if (!wAfter.content.includes('\u2717')) {
        out.push(`wrong-chip-missing-cross (after=${wAfter.content})`);
      }
    }
    if (!ansChip) {
      out.push('missing-answer-chip (0px)');
    } else {
      const aStyle = getComputedStyle(ansChip);
      if (aStyle.backgroundColor !== okBg) {
        out.push(
          `answer-chip-bg-not-ok (bg=${aStyle.backgroundColor} expected=${okBg})`
        );
      }
      const aLabel = $('.predict-chip__label', ansChip);
      const aLabelColor = aLabel ? getComputedStyle(aLabel).color : null;
      if (aLabelColor !== selInk) {
        out.push(`answer-label-ink-not-sel-ink (color=${aLabelColor} expected=${selInk})`);
      }
      const aMark = $('.predict-chip__mark', ansChip);
      const aAfter = getComputedStyle(ansChip, '::after');
      const hasCheck = (aMark && visible(aMark) && aMark.textContent.includes('\u2713')) ||
        (aAfter.content.includes('\u2713') && aAfter.display !== 'none' &&
         aAfter.visibility === 'visible');
      if (!hasCheck) {
        out.push(`answer-chip-missing-checkmark (after=${aAfter.content})`);
      }
    }
    return out;
    """

    for lid, lesson in lessons.items():
        if not lesson.check:
            continue
        _open(browser, pages[lid]["missed"], theme)
        _seek(browser, "check")
        issues = _probe(browser, check_js)
        offenders.extend(f"/lesson/{lid}#check:{theme}:{issue}" for issue in issues)

    target_id, source_id, recall_html = site_pages.missed_recall_html()
    _open(browser, recall_html, theme)
    recall_issues = _probe(browser, check_js)
    offenders.extend(
        f"/lesson/{target_id}#recall(src={source_id}):{theme}:{issue}"
        for issue in recall_issues
    )
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


def _render_missed_check_choices(tmp_path, lesson_ids):
    packs = load_lessons(PACK_DIR)
    now = time.time()
    rendered = []
    for lid in lesson_ids:
        lesson = packs[lid]
        assert lesson.check is not None, lid
        wrong_choices = [
            choice
            for choice in lesson.check["choices"]
            if choice["key"] != lesson.check["answer"]
        ]
        assert wrong_choices, lid
        for choice in wrong_choices:
            data = tmp_path / f"check-{lid}-{choice['key']}"
            data.mkdir()
            app = create_app(
                pack_dir=PACK_DIR,
                data_dir=data,
                clock=lambda: now,
                probe=lambda: RadioProbe(False, "lsusb", "gallery qa check cross"),
                list_devices=lambda: (),
                battery_gauge=NoGauge(),
                power_notice_path=data / "power-notice",
                recordings_dir=data / "recordings",
            )
            with TestClient(app) as client:
                pred = client.post(
                    f"/api/predict?lesson_id={lid}",
                    data={"prediction": lesson.choices[0]["key"]},
                    follow_redirects=False,
                )
                assert pred.status_code == 303, (lid, pred.status_code)
                stg = client.post(
                    f"/api/stage?lesson_id={lid}",
                    data={"stage": "check"},
                    follow_redirects=False,
                )
                assert stg.status_code == 200, (lid, stg.status_code)
                chk = client.post(
                    f"/api/check?lesson_id={lid}",
                    data={"choice": choice["key"]},
                    follow_redirects=False,
                )
                assert chk.status_code == 303, (lid, choice["key"], chk.status_code)
                page = client.get(f"/lesson/{lid}")
                assert page.status_code == 200, (lid, choice["key"], page.status_code)
                assert "predict--committed" in page.text
                assert "predict-chip--answer" in page.text
                rendered.append((lid, choice["key"], choice["label"], page.text))
    return rendered


@pytest.mark.slow
def test_a2_missed_check_cross_clears_the_label_text(tmp_path, browser):
    cases = _render_missed_check_choices(tmp_path, (3, 62))
    offenders = []
    for theme in THEMES:
        for lid, choice_key, choice_label, html in cases:
            _open(browser, html, theme)
            _seek(browser, "check")
            issues = _probe(
                browser,
                PSEUDO_BOX_JS + r"""
                const p = panel();
                const chips = $$('.predict-chip', p);
                const wrongChip = chips.find(
                  c => c.querySelector('input:checked') &&
                    !c.classList.contains('predict-chip--answer')
                );
                if (!wrongChip) {
                  return ['missing-checked-wrong-chip (0px)'];
                }
                const out = [];
                for (const chip of chips) {
                  const chipH = h(rect(chip));
                  if (Math.abs(chipH - 76) > 0.5) {
                    const txt = $('.predict-chip__label', chip)?.textContent.trim() || '';
                    out.push(`chip-height-changed[${txt}] (height=${chipH.toFixed(1)}px)`);
                  }
                }
                const wAfter = getComputedStyle(wrongChip, '::after');
                const hasCross = wAfter.content.includes('\u2717') &&
                  wAfter.display !== 'none' &&
                  wAfter.visibility === 'visible' &&
                  parseFloat(wAfter.opacity) > 0;
                if (!hasCross) {
                  out.push(`wrong-chip-missing-cross (after=${wAfter.content})`);
                  return out;
                }
                const crossBox = pseudoBox(wrongChip, '::after');
                if (!crossBox) {
                  out.push(`unmeasurable-wrong-chip-cross (after=${wAfter.content})`);
                  return out;
                }
                const label = $('.predict-chip__label', wrongChip);
                if (!label) {
                  out.push('wrong-chip-missing-label (0px)');
                  return out;
                }
                const range = document.createRange();
                range.selectNodeContents(label);
                const textRects = [...range.getClientRects()]
                  .filter(r => r.width > 0 && r.height > 0)
                  .map(edges);
                if (!textRects.length) {
                  out.push('wrong-chip-empty-label (0px)');
                  return out;
                }
                for (let i = 0; i < textRects.length; i++) {
                  const tBox = textRects[i];
                  const ox = Math.min(crossBox[2], tBox[2]) - Math.max(crossBox[0], tBox[0]);
                  const oy = Math.min(crossBox[3], tBox[3]) - Math.max(crossBox[1], tBox[1]);
                  if (ox > 1.0 && oy > 1.0) {
                    out.push(
                      `cross-overlaps-label-line[${i}] ` +
                      `(overlap=${ox.toFixed(1)}x${oy.toFixed(1)}px ` +
                      `cross=[${crossBox.map(v => v.toFixed(1)).join(',')}] ` +
                      `line=[${tBox.map(v => v.toFixed(1)).join(',')}])`
                    );
                  }
                }
                return out;
                """,
            )
            offenders.extend(
                f"/lesson/{lid}#check({choice_key}={choice_label!r}):{theme}:{issue}"
                for issue in issues
            )
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-10: practice-exam choices hang under their text ------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_practice_exam_choices_hang_under_their_text(site_pages, browser, theme):
    offenders = []
    for qid in SIM_LONG_QUESTIONS:
        html = site_pages.exam_sim_html(qid)
        _open(browser, html, theme, mode="normal")
        res = _probe(
            browser,
            HANGING_INDENT_JS + r"""
            const chips = $$('.exam-chip');
            if (!chips.length) return {issues: ['missing-exam-chips (0px)'], wrappedCount: 0};
            return hangingIndentOffenders(chips);
            """,
        )
        if res["wrappedCount"] == 0:
            offenders.append(f"/exam/sim#{qid}:{theme}:no-wrapped-choice-to-check (0px)")
        offenders.extend(f"/exam/sim#{qid}:{theme}:{issue}" for issue in res["issues"])
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-9: APT recording alt and caption read month first ----------------------------------


def test_a2_apt_caption_reads_month_day(site_pages):
    html = site_pages.get("/lesson/24")
    demo_match = re.search(
        r'<section\b[^>]*\sdata-stage="demo"[^>]*>(.*?)</section>',
        html,
        re.S,
    )
    assert demo_match is not None, "lesson 24 must render a demo stage"
    demo = demo_match.group(1)

    img_match = re.search(
        r'<img\b[^>]*\ssrc="/static/apt/noaa19-apt-2021-06-18\.jpg"[^>]*>', demo
    )
    assert img_match is not None, "lesson 24 demo must include the NOAA-19 recording image"
    alt_match = re.search(r'\salt="([^"]+)"', img_match.group(0))
    assert alt_match is not None, "NOAA-19 recording image must have alt text"
    alt_text = " ".join(unescape(alt_match.group(1)).split())

    cap_match = re.search(r'<figcaption\b[^>]*class="gallery__cap"[^>]*>(.*?)</figcaption>',
                          demo, re.S)
    assert cap_match is not None, "lesson 24 demo must render figcaption.gallery__cap"
    cap_text = " ".join(unescape(cap_match.group(1)).split())

    assert alt_text == "Recorded NOAA-19 APT weather image from June 18, 2021"
    assert cap_text == "RECORDING · NOAA-19 · Jun 18, 2021 01:14 UTC · public domain (NOAA)"
    for forbidden in ("18 Jun", "18 June"):
        assert forbidden not in alt_text
        assert forbidden not in cap_text


# --- Item A2-11: Flock dial spells Wi-Fi and rack group titles never break at a hyphen ----------


def test_a2_flock_dial_spells_wi_fi(site_pages):
    html = site_pages.get("/operate/flock")
    cap_match = re.search(r'<div class="tune__caption"[^>]*>(.*?)</div>', html, re.S)
    assert cap_match is not None, "/operate/flock must render a .tune__caption"
    caption = " ".join(unescape(cap_match.group(1)).split())
    assert caption == "Wi-Fi · monitor mode, receive-only"
    assert "WiFi" not in html


@pytest.mark.slow
@pytest.mark.parametrize("theme", THEMES)
def test_a2_rack_group_titles_never_break_at_a_hyphen(site_pages, browser, theme):
    route = "/operate/flock"
    _open(browser, site_pages.get(route), theme, mode="unavailable")
    res = _probe(
        browser,
        r"""
        function renderedLinesText(el) {
          const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
          const range = document.createRange();
          const lines = [];
          for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const text = node.textContent;
            for (let i = 0; i < text.length; i++) {
              if (/\s/.test(text[i])) continue;
              range.setStart(node, i);
              range.setEnd(node, i + 1);
              const r = range.getBoundingClientRect();
              if (r.width <= 0 || r.height <= 0) continue;
              let line = lines.find(l => Math.abs(l.top - r.top) < 2);
              if (!line) {
                line = {top: r.top, chars: []};
                lines.push(line);
              }
              line.chars.push({ch: text[i], left: r.left});
            }
          }
          lines.sort((a, b) => a.top - b.top);
          return lines.map(l => l.chars.sort((a, b) => a.left - b.left).map(c => c.ch).join(''));
        }
        const headings = $$('.rack__group-title');
        return headings.map(hEl => ({
          text: hEl.textContent.trim(),
          width: w(rect(hEl)),
          lines: renderedLinesText(hEl),
        }));
        """,
    )
    offenders = []
    actual_titles = [entry["text"] for entry in res]
    if actual_titles != EXPECTED_RACK_GROUPS:
        offenders.append(
            f"{route}:{theme}:group-titles-mismatch "
            f"(actual={actual_titles!r} expected={EXPECTED_RACK_GROUPS!r})"
        )
    for entry in res:
        lines = entry["lines"]
        for i in range(len(lines) - 1):
            if lines[i].endswith("-") and re.match(r"^[A-Za-z]", lines[i + 1]):
                offenders.append(
                    f"{route}:{theme}:hyphen-break[{entry['text']}] "
                    f"({lines[i]!r}/{lines[i + 1]!r} width={entry['width']:.1f}px)"
                )
    assert not offenders, f"{len(offenders)} offenders:\n" + "\n".join(offenders)


# --- Item A2-12: pager instrument reads POCSAG everywhere ---------------------------------------


def test_a2_pager_instrument_reads_pocsag_everywhere(site_pages):
    errors = []
    pager = instrument("pager")
    if pager is None or pager.label != "POCSAG":
        errors.append(f"instrument('pager').label={pager.label if pager else None!r}")

    bands = site_pages.get("/bands")
    pager_row = re.search(r'data-lesson-id="15"[^>]*>.*?</a>', bands, re.S)
    if pager_row is None or "POCSAG" not in unescape(pager_row.group(0)):
        errors.append("/bands: lesson 15 row does not show 'POCSAG'")
    if "Pager framing" in bands:
        errors.append("/bands: contains 'Pager framing'")

    logbook = site_pages.get("/logbook")
    lb_row = re.search(r'data-logbook-instrument="pager"[^>]*>.*?</li>', logbook, re.S)
    if lb_row is None or "<strong>POCSAG</strong>" not in lb_row.group(0):
        errors.append("/logbook: pager entry does not show 'POCSAG'")
    if "Pager framing" in logbook:
        errors.append("/logbook: contains 'Pager framing'")

    field = site_pages.get("/field")
    f_row = re.search(r'data-field-instrument="pager"[^>]*>.*?</li>', field, re.S)
    if f_row is None or "<strong>POCSAG</strong>" not in f_row.group(0):
        errors.append("/field: pager entry does not show 'POCSAG'")
    if "Pager framing" in field:
        errors.append("/field: contains 'Pager framing'")

    operate_pager = site_pages.get("/operate/pager")
    pick = re.search(r'href="/operate/pager"[^>]*>.*?</a>', operate_pager, re.S)
    if pick is None or '<span class="rack__pick-label">POCSAG</span>' not in pick.group(0):
        errors.append("/operate/pager: picker entry does not show 'POCSAG'")
    if "Pager framing" in operate_pager:
        errors.append("/operate/pager: contains 'Pager framing'")

    assert not errors, "Pager instrument name inconsistencies:\n" + "\n".join(errors)
