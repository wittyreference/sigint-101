// ABOUTME: Tests that idle live-find and solo screens paint their full window duration on first poll.
// ABOUTME: Uses the stubbed-document VM pattern of tests/find.test.js with no live server or radio.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const settle = () => new Promise((resolve) => setImmediate(resolve));

test("an idle live find paints its window on the first poll", async () => {
  const markEl = { textContent: "READY", className: "find-mark find-mark--idle" };
  const clockEl = { textContent: "00:00", hidden: false };
  const startBtn = {
    textContent: "Start",
    disabled: false,
    addEventListener() {},
  };
  const evidenceEl = { textContent: "" };
  const screenEl = {
    getAttribute(name) {
      return name === "data-unit-id" ? "4" : null;
    },
    querySelector(sel) {
      return {
        "[data-find-mark]": markEl,
        "[data-find-clock]": clockEl,
        "[data-find-start]": startBtn,
        "[data-find-evidence]": evidenceEl,
      }[sel] || null;
    },
  };

  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      querySelector: (sel) => (sel === "[data-find-screen]" ? screenEl : null),
      querySelectorAll: () => [],
    },
    window: {},
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        unit_id: 4,
        state: "idle",
        remaining_s: 0,
        window_s: 900,
        started_at: null,
        reason: null,
        latest_pass: null,
        passes: 0,
        error: null,
      }),
    }),
  });

  await settle();
  await settle();
  assert.equal(clockEl.textContent, "15:00");
});

test("an idle solo paints its window on the first poll", async () => {
  const huntView = { hidden: false };
  const resultView = { hidden: true };
  const markEl = { textContent: "READY", className: "solo-mark solo-mark--idle" };
  const clockEl = { textContent: "00:00" };
  const startBtn = { textContent: "Start", addEventListener() {} };
  const evidenceEl = { textContent: "" };
  const resultMarkEl = { textContent: "PASSED", className: "solo-mark solo-mark--passed" };
  const retryBtn = { textContent: "Try again", addEventListener() {} };
  const screenEl = {
    getAttribute(name) {
      return name === "data-solo-id" ? "capstone-4-9" : null;
    },
    querySelector(sel) {
      return {
        '[data-solo-view="hunt"]': huntView,
        '[data-solo-view="result"]': resultView,
        "[data-solo-mark]": markEl,
        "[data-solo-clock]": clockEl,
        "[data-solo-start]": startBtn,
        "[data-solo-evidence]": evidenceEl,
        "[data-solo-result-mark]": resultMarkEl,
        "[data-solo-retry]": retryBtn,
      }[sel] || null;
    },
  };

  runInNewContext(readFileSync(require.resolve("../sigint101/static/solo.js"), "utf8"), {
    document: {
      querySelector: (sel) => (sel === "[data-solo-screen]" ? screenEl : null),
      querySelectorAll: () => [],
    },
    window: {},
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        id: "capstone-4-9",
        state: "idle",
        remaining_s: 0,
        window_s: 2700,
        legs: [],
        reason: null,
        passed_before_date: null,
        error: null,
      }),
    }),
  });

  await settle();
  await settle();
  assert.equal(clockEl.textContent, "45:00");
});
