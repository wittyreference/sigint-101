// ABOUTME: Tests the Tier C solo UI helpers and two-step call state machine (sigint101/static/solo.js).
// ABOUTME: Covers solo marks, leak-free pre-pass line, Step A/Step B transitions, and error handling.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

// Load LiveFind first so solo.js can reuse LiveFind.clock just as the browser does.
global.window = global.window || {};
global.window.LiveFind = require("../sigint101/static/find.js");
const solo = require("../sigint101/static/solo.js");

test("solo mark map covers all six solo states with distinct labels and classes", () => {
  const states = ["idle", "active", "reception_passed", "passed", "call_missed", "expired"];
  const words = new Set();
  const classes = new Set();
  for (const st of states) {
    const m = solo.markFor(st);
    assert.ok(m.word && m.cls);
    words.add(m.word);
    classes.add(m.cls);
  }
  assert.equal(words.size, 6);
  assert.equal(classes.size, 6);
  assert.equal(solo.markFor("reception_passed").word, "CALL");
  assert.equal(solo.markFor("passed").word, "PASSED");
  assert.equal(solo.markFor("call_missed").word, "MISSED");
});

test("huntEvidenceLine never leaks instrument, tool, or frequency before pass", () => {
  assert.equal(
    solo.huntEvidenceLine({ state: "active", passed_before_date: "2026-11-28", error: null }),
    "Passed before · 2026-11-28",
  );
  assert.equal(
    solo.huntEvidenceLine({ state: "expired", reason: "clock_moved", passed_before_date: "2026-11-28" }),
    "The clock changed. Start again.",
  );
  assert.equal(
    solo.huntEvidenceLine({ state: "active", error: "the solo start could not be logged" }),
    "the solo start could not be logged",
  );
  assert.equal(solo.huntEvidenceLine({ state: "idle", passed_before_date: null }), "");
});

test("two-step call state transitions enforce Step A -> Step B -> Change call and Submit gating", () => {
  let ui = solo.initialCallState();
  assert.equal(ui.step, "a");
  assert.equal(ui.call, null);
  assert.equal(ui.whyKey, null);
  assert.equal(solo.canSubmitCall(ui), false);

  // Pick a call on Step A -> moves to Step B, Submit still disabled until a why chip is picked.
  ui = solo.stepTransition(ui, { type: "pick_call", call: "legal" });
  assert.equal(ui.step, "b");
  assert.equal(ui.call, "legal");
  assert.equal(ui.whyKey, null);
  assert.equal(solo.canSubmitCall(ui), false);

  // Pick a why chip -> Submit enabled.
  ui = solo.stepTransition(ui, { type: "pick_why", whyKey: "readily-accessible" });
  assert.equal(ui.step, "b");
  assert.equal(ui.whyKey, "readily-accessible");
  assert.equal(solo.canSubmitCall(ui), true);

  // Change call -> returns to Step A and clears whyKey.
  ui = solo.stepTransition(ui, { type: "change_call" });
  assert.equal(ui.step, "a");
  assert.equal(ui.call, null);
  assert.equal(ui.whyKey, null);
  assert.equal(solo.canSubmitCall(ui), false);
});

test("solo reuses LiveFind.clock for countdown formatting", () => {
  assert.equal(solo.clock(875), "14:35");
  assert.equal(solo.clock(0), "00:00");
  assert.equal(solo.clock(-5), "00:00");
});

test("multi-leg capstone helpers pick the pending uncalled leg and prioritize a missed result", () => {
  const body = {
    legs: [
      { slot: 0, passed: true, called: true, call_result: { legal_passed: true } },
      { slot: 1, passed: true, called: false },
      { slot: 2, passed: false, called: false },
    ],
  };
  assert.equal(solo.activeCallLeg(body).slot, 1);

  const missedBody = {
    legs: [
      { slot: 0, passed: true, called: true, call_result: { legal_passed: true } },
      { slot: 1, passed: true, called: true, call_result: { legal_passed: false } },
      { slot: 2, passed: true, called: true, call_result: { legal_passed: true } },
    ],
  };
  assert.equal(solo.latestResultLeg(missedBody).slot, 1);

  const passedBody = {
    legs: [
      { slot: 0, passed: true, called: true, call_result: { legal_passed: true } },
      { slot: 1, passed: true, called: true, call_result: { legal_passed: true } },
      { slot: 2, passed: true, called: true, call_result: { legal_passed: true } },
    ],
  };
  assert.equal(solo.latestResultLeg(passedBody).slot, 2);
});

function capstoneResult({ initiallyHidden = true } = {}) {
  const legs = [
    { slot: 0, band_label: "420–450 MHz", call_result: { call: "legal", legal_passed: true,
      call_correct: true, why_correct: true, feedback: "Open sensor framing." } },
    { slot: 1, band_label: "117.975–137 MHz", call_result: { call: "not_sure", legal_passed: false,
      call_correct: true, why_correct: false, feedback: "That reason concerns disclosure." } },
    { slot: 2, band_label: "902–928 MHz", call_result: { call: "illegal", legal_passed: false,
      call_correct: false, why_correct: false, feedback: "That reason needs a different call." } },
  ];
  const cards = legs.map(() => {
    const call = {}, mark = {}, feedback = {};
    const fields = {
      "[data-solo-result-call]": call,
      "[data-solo-part-law]": mark,
      "[data-solo-feedback]": feedback,
    };
    return { call, mark, feedback, querySelector: selector => fields[selector] };
  });
  const marks = legs.map(() => ({}));
  const result = { hidden: initiallyHidden };
  const scrollEvents = [];
  const reading = {
    scrollTop: initiallyHidden ? 120 : 0,
    dispatchEvent: event => scrollEvents.push({
      type: event.type, hidden: result.hidden, cards: cards.map(card => card.feedback.textContent),
    }),
  };
  const fields = {
    '[data-solo-view="result"]': result,
    "[data-solo-result-reading]": reading,
    ...Object.fromEntries(cards.map((card, slot) => [`[data-solo-result-leg="${slot}"]`, card])),
    ...Object.fromEntries(marks.map((mark, slot) => [`[data-solo-result-summary="${slot}"]`, mark])),
  };
  const screen = {
    getAttribute: () => "capstone-4-9",
    querySelector: selector => fields[selector],
    querySelectorAll: () => [],
  };
  const window = {};
  runInNewContext(readFileSync(require.resolve("../sigint101/static/solo.js"), "utf8"), {
    document: { querySelector: () => screen, querySelectorAll: () => [] },
    window, Event, fetch: () => Promise.resolve(null), setInterval: () => {}, setTimeout: () => {},
  });

  const body = { state: "call_missed", attempt_id: 1, legs };
  return { body, cards, marks, result, reading, scrollEvents, apply: window.__soloRenderApply };
}

test("capstone Result shows the saved call, mark and chosen reason feedback on every leg", () => {
  const { body, cards, result, reading, apply } = capstoneResult();
  apply(body);

  assert.equal(result.hidden, false);
  assert.deepEqual(cards.map(card => card.call.textContent), [
    "Your call: Legal to listen", "Your call: Not sure", "Your call: Not legal",
  ]);
  assert.deepEqual(cards.map(card => card.mark.textContent), [
    "LEGAL CALL: RIGHT", "CALL RIGHT · WHY MISSED", "LEGAL CALL: MISSED",
  ]);
  assert.deepEqual(cards.map(card => card.feedback.textContent),
    body.legs.map(leg => leg.call_result.feedback));
  assert.equal(reading.scrollTop, 0);
  reading.scrollTop = 120;
  apply(body);
  assert.equal(reading.scrollTop, 120);
});

test("opening straight into capstone Result refreshes scroll cues after filling its cards", () => {
  const { body, scrollEvents, apply } = capstoneResult({ initiallyHidden: false });
  apply(body);
  assert.deepEqual(scrollEvents, [{
    type: "scroll", hidden: false, cards: body.legs.map(leg => leg.call_result.feedback),
  }]);
});

test("the capstone Result head identifies each band's outcome before scrolling", () => {
  const { body, marks, apply } = capstoneResult();
  apply(body);
  assert.deepEqual(marks.map(mark => mark.textContent), [
    "420–450 MHz\nRIGHT", "117.975–137 MHz\nWHY MISSED", "902–928 MHz\nCALL MISSED",
  ]);
  assert.deepEqual(marks.map(mark => mark.className), [
    "solo-part-mark solo-part-mark--ok",
    "solo-part-mark solo-part-mark--miss",
    "solo-part-mark solo-part-mark--miss",
  ]);
});

test("capstone Result clears a previously scored leg's marks when its result is absent", () => {
  const { body, cards, marks, apply } = capstoneResult();
  apply(body);
  const legs = body.legs.map((leg, i) => i === 1 ? { ...leg, call_result: null } : leg);
  apply({ ...body, state: "active", attempt_id: 2 });
  apply({ ...body, attempt_id: 2, legs });
  assert.equal(cards[1].mark.textContent, "");
  assert.equal(cards[1].mark.className, "solo-part-mark");
  assert.equal(marks[1].textContent, "");
  assert.equal(marks[1].className, "solo-part-mark");
  assert.equal(cards[0].mark.textContent, "LEGAL CALL: RIGHT");
});
