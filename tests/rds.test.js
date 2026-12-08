// ABOUTME: Tests the RDS panel's pure helpers — whether a station has data, and its name-or-dash.
// ABOUTME: Uses node's built-in runner; the polling and DOM wiring are deliberately not exercised.

const test = require("node:test");
const assert = require("node:assert");
const panel = require("../sigint101/static/rds.js");

test("a station counts as having data once any identity or text arrives", () => {
  assert.equal(panel.hasData(null), false);
  assert.equal(panel.hasData({ group_count: 3 }), false);          // groups but no readable fields
  assert.equal(panel.hasData({ pi: "0x6201" }), true);
  assert.equal(panel.hasData({ ps: "YLEKLAS1" }), true);
  assert.equal(panel.hasData({ radiotext: "Finlandia" }), true);
});

test("the dial reads the station redsea is actually on, in MHz to a tenth", () => {
  // The station is set per site (SIGINT101_RDS_HZ), so the dial follows the API, not the pack.
  assert.equal(panel.mhzLabel(106500000), "106.5");
  assert.equal(panel.mhzLabel(94700000), "94.7");
  assert.equal(panel.mhzLabel(null), null);
  assert.equal(panel.mhzLabel(undefined), null);
});

test("the station name falls back to a dash before one is decoded", () => {
  assert.equal(panel.psOrDash({ ps: "YLEKLAS1" }), "YLEKLAS1");
  assert.equal(panel.psOrDash({ pi: "0x6201" }), "—");
  assert.equal(panel.psOrDash(null), "—");
});

function turnTaking() {
  assert.equal(typeof panel.createTurnTaking, "function", "export the paired display controller");
  const calls = [], painted = [], timers = new Map();
  let outstanding = 0;
  const controller = panel.createTurnTaking({
    request(mode) {
      assert.equal(outstanding++, 0, "two calls would claim the same SDR");
      return new Promise((resolve, reject) => calls.push({ mode, resolve, reject }))
        .finally(() => { outstanding--; });
    },
    schedule(fn, ms) {
      assert.ok(ms > 0, "polling must leave a delay");
      const handle = Symbol();
      timers.set(handle, fn);
      return handle;
    },
    cancel(handle) { timers.delete(handle); },
    paint(mode, body, meta) { painted.push({ mode, body, meta }); },
  });
  const tick = () => {
    assert.equal(timers.size, 1);
    const [[handle, fn]] = timers;
    timers.delete(handle);
    fn();
  };
  return { controller, calls, painted, timers, tick };
}

const settled = () => new Promise((resolve) => setImmediate(resolve));
const modes = (calls) => calls.map(({ mode }) => mode);

test("a tap and immediate tap back do not open a second SDR request", async () => {
  const { controller, calls, painted } = turnTaking();
  assert.equal(controller.mode(), "rds");
  assert.equal(controller.pending(), false);
  controller.start();
  assert.equal(controller.pending(), true);
  controller.tap("sweep");
  controller.tap("rds");
  assert.deepEqual(modes(calls), ["rds"]);
  assert.equal(controller.mode(), "rds");
  calls[0].resolve({ stale: true });
  await settled();
  assert.deepEqual(modes(calls), ["rds", "rds"]);
  assert.deepEqual(painted, []);
  calls[1].resolve({ available: true });
  await settled();
  assert.equal(controller.pending(), false);
  assert.deepEqual(modes(painted), ["rds"]);
});

test("a stale reply cannot paint and a tap cancels the scheduled poll", async () => {
  const { controller, calls, painted, timers } = turnTaking();
  controller.start();
  controller.tap("sweep");
  assert.deepEqual(modes(calls), ["rds"]);
  calls[0].resolve({ available: true });
  await settled();
  assert.deepEqual(painted, []);
  assert.deepEqual(modes(calls), ["rds", "sweep"]);
  calls[1].resolve({ available: true, rows: [] });
  await settled();
  assert.deepEqual(modes(painted), ["sweep"]);
  assert.equal(timers.size, 1);
  controller.tap("rds");
  assert.equal(timers.size, 0);
  assert.deepEqual(modes(calls), ["rds", "sweep", "rds"]);
});

test("a failed request retains its mode and retries on schedule", async () => {
  const { controller, calls, tick } = turnTaking();
  controller.start();
  calls[0].reject(new Error("sample network failure"));
  await settled();
  assert.equal(controller.mode(), "rds");
  assert.equal(controller.pending(), false);
  assert.deepEqual(modes(calls), ["rds"]);
  tick();
  assert.equal(controller.pending(), true);
  assert.deepEqual(modes(calls), ["rds", "rds"]);
});
