// ABOUTME: Tests the Tier C solo UI helpers (sigint101/static/solo.js).
// ABOUTME: Covers solo marks, leak-free pre-pass line, the countdown and failed reads.

const test = require("node:test");
const assert = require("node:assert/strict");

// Load LiveFind first so solo.js can reuse LiveFind.clock just as the browser does.
global.window = global.window || {};
global.window.LiveFind = require("../sigint101/static/find.js");
const solo = require("../sigint101/static/solo.js");

test("solo mark map covers idle, active, passed, expired and unreadable states with distinct labels and classes", () => {
  const states = ["idle", "active", "passed", "expired", "unreadable"];
  const words = new Set();
  const classes = new Set();
  for (const st of states) {
    const m = solo.markFor(st);
    assert.ok(m.word && m.cls);
    words.add(m.word);
    classes.add(m.cls);
  }
  assert.equal(words.size, 5);
  assert.equal(classes.size, 5);
  assert.equal(solo.markFor("passed").word, "PASSED");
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

test("solo reuses LiveFind.clock for countdown formatting", () => {
  assert.equal(solo.clock(875), "14:35");
  assert.equal(solo.clock(0), "00:00");
  assert.equal(solo.clock(-5), "00:00");
});
