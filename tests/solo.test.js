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

test("capstone Result shows the saved call, mark and chosen reason feedback on every leg", () => {
  const legs = [
    { slot: 0, call_result: { call: "legal", legal_passed: true,
      call_correct: true, why_correct: true, feedback: "Open sensor framing." } },
    { slot: 1, call_result: { call: "not_sure", legal_passed: false,
      call_correct: true, why_correct: false, feedback: "That reason concerns disclosure." } },
    { slot: 2, call_result: { call: "illegal", legal_passed: false,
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
  const result = { hidden: true };
  const reading = { scrollTop: 120 };
  const fields = {
    '[data-solo-view="result"]': result,
    "[data-solo-result-reading]": reading,
    ...Object.fromEntries(cards.map((card, slot) => [`[data-solo-result-leg="${slot}"]`, card])),
  };
  const screen = {
    getAttribute: () => "capstone-4-9",
    querySelector: selector => fields[selector],
    querySelectorAll: () => [],
  };
  const window = {};
  runInNewContext(readFileSync(require.resolve("../sigint101/static/solo.js"), "utf8"), {
    document: { querySelector: () => screen, querySelectorAll: () => [] },
    window, fetch: () => Promise.resolve(null), setInterval: () => {}, setTimeout: () => {},
  });

  const body = { state: "call_missed", attempt_id: 1, legs };
  window.__soloRenderApply(body);

  assert.equal(result.hidden, false);
  assert.deepEqual(cards.map(card => card.call.textContent), [
    "Your call: Legal to listen", "Your call: Not sure", "Your call: Not legal",
  ]);
  assert.deepEqual(cards.map(card => card.mark.textContent), [
    "LEGAL CALL: RIGHT", "CALL RIGHT · WHY MISSED", "LEGAL CALL: MISSED",
  ]);
  assert.deepEqual(cards.map(card => card.feedback.textContent),
    legs.map(leg => leg.call_result.feedback));
  assert.equal(reading.scrollTop, 0);
  reading.scrollTop = 120;
  window.__soloRenderApply(body);
  assert.equal(reading.scrollTop, 120);
});
