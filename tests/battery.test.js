// ABOUTME: Tests the status bar's battery refresh — what a /api/battery answer draws on the gauge.
// ABOUTME: Exercises both the pure view and the browser polling loop with a fake clock.

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const b = require("../sigint101/static/battery.js");

// A real /api/battery answer from the reference Recon on charge (2026-11-03).
const REAL = { present: true, percent: 92, voltage: 12.328, current_a: 0.114,
               charging: true, low: false };

test("a reading draws its percent, its fill, its volts and the bolt", () => {
  assert.deepEqual(b.batteryView(REAL), {
    text: "92%", width: 92, low: false, charging: true, title: "Battery 12.33 V",
  });
});

test("a discharging, low pack drops the bolt and takes the low style", () => {
  const v = b.batteryView({ present: true, percent: 11, voltage: 9.4, current_a: -0.6,
                            charging: false, low: true });
  assert.equal(v.charging, false);
  assert.equal(v.low, true);
  assert.equal(v.text, "11%");
});

test("no reading is a dash and an empty gauge, never a number", () => {
  const blank = { text: "—", width: 0, low: false, charging: false, title: "Battery" };
  assert.deepEqual(b.batteryView({ present: false, reason: "battery daemon unreachable" }), blank);
  assert.deepEqual(b.batteryView(null), blank);      // the console itself did not answer
  assert.deepEqual(b.batteryView({ present: true }), blank);   // a reading with no percent
});

const measured = { ...REAL, percent: 84, voltage: 12.0, charging: false };
const turn = () => new Promise(resolve => setImmediate(resolve));

function batteryPage(initial) {
  const view = b.batteryView(initial);
  const value = { textContent: view.text };
  const fill = { style: { width: view.width + "%" } };
  const bolt = { hidden: !view.charging };
  const attrs = new Map([["title", view.title]]);
  const gauge = {
    dataset: {},
    classList: { toggle() {} },
    get title() { return attrs.get("title"); },
    set title(next) { attrs.set("title", next); },
    setAttribute: (name, value) => attrs.set(name, String(value)),
    getAttribute: name => attrs.get(name) ?? null,
    removeAttribute: name => attrs.delete(name),
    querySelector: selector => ({
      ".readout__value": value, ".batt__fill": fill, ".batt__bolt": bolt,
    })[selector],
  };
  const listeners = new Map();
  const requests = [];
  const timers = new Map();
  let now = 0, timerId = 0;
  let reply = () => ({ ok: true, json: async () => measured });
  function schedule(fn, delay, repeat) {
    timers.set(++timerId, { due: now + delay, fn, delay, repeat });
    return timerId;
  }
  const scope = {
    document: {
      readyState: "complete",
      querySelector: selector => selector === ".readout--batt" ? gauge : null,
    },
    addEventListener: (name, fn) => {
      const callbacks = listeners.get(name) || [];
      listeners.set(name, [...callbacks, fn]);
    },
    setTimeout: (fn, delay) => schedule(fn, delay, false),
    setInterval: (fn, delay) => schedule(fn, delay, true),
    clearTimeout: id => timers.delete(id),
    clearInterval: id => timers.delete(id),
    async fetch(url, init) {
      requests.push([now, url, init?.method || "GET"]);
      return reply();
    },
  };
  scope.window = scope;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/battery.js"), "utf8"), scope);
  return {
    requests, timers,
    display: () => [value.textContent, fill.style.width, attrs.get("title")],
    stale: () => attrs.get("data-battery-stale") ?? gauge.dataset.batteryStale,
    reply: body => { reply = () => ({ ok: true, json: async () => body }); },
    fail: fn => { reply = fn; },
    show: persisted => {
      for (const fn of listeners.get("pageshow") || []) fn({ persisted });
    },
    async advance(ms) {
      const target = now + ms;
      while (timers.size) {
        const [id, next] = [...timers].sort((a, b) => a[1].due - b[1].due)[0];
        if (next.due > target) break;
        now = next.due;
        if (next.repeat) next.due += next.delay;
        else timers.delete(id);
        next.fn();
        await turn();
      }
      now = target;
    },
  };
}

const known = ["84%", "84%", "Battery 12.00 V"];
const unknown = ["—", "0%", "Battery"];

test("the header fetches and paints a reading immediately", async () => {
  const p = batteryPage(null);
  assert.deepStrictEqual(p.display(), unknown);
  await turn();
  assert.deepStrictEqual(p.requests, [[0, "/api/battery", "GET"]]);
  assert.deepStrictEqual(p.display(), known);
});

for (const [kind, fail] of [
  ["a rejected refresh", () => { throw new TypeError("Lost connection"); }],
  ["an HTTP 503", () => ({ ok: false, status: 503, json: async () => ({}) })],
]) {
  test("the header keeps one marked last reading after " + kind, async () => {
    const p = batteryPage(measured);
    await turn();
    assert.deepStrictEqual(p.display(), known);
    p.fail(fail);
    await p.advance(30000);
    assert.deepStrictEqual(p.display(), ["84%", "84%", "Battery 12.00 V · Last reading"]);
    assert.strictEqual(p.stale(), "1");

    const failed = p.requests.length;
    p.reply(measured);
    await p.advance(999);
    assert.strictEqual(p.requests.length, failed);
    await p.advance(1);
    assert.deepStrictEqual(p.requests.at(-1), [31000, "/api/battery", "GET"]);
    assert.deepStrictEqual(p.display(), known);
    assert.strictEqual(p.stale(), undefined);

    p.fail(fail);
    await p.advance(30000);
    assert.strictEqual(p.stale(), "1");
    await p.advance(1000);
    assert.deepStrictEqual(p.display(), unknown);
    assert.strictEqual(p.stale(), undefined);
    const unknownCount = p.requests.length;
    p.reply({ ...measured, percent: 0 });
    await p.advance(4999);
    assert.strictEqual(p.requests.length, unknownCount);
    await p.advance(1);
    assert.deepStrictEqual(p.display(), ["0%", "0%", "Battery 12.00 V"]);

    p.reply({ present: false });
    await p.advance(30000);
    assert.deepStrictEqual(p.display(), unknown);
    assert.strictEqual(p.stale(), undefined);
    const absent = p.requests.length;
    p.reply(measured);
    await p.advance(4999);
    assert.strictEqual(p.requests.length, absent);
    await p.advance(1);
    assert.strictEqual(p.requests.length, absent + 1);
    assert.deepStrictEqual(p.display(), known);
  });
}

test("a persisted pageshow revalidates before the periodic tick", async () => {
  const p = batteryPage(measured);
  await turn();
  await p.advance(100);
  const before = p.requests.length;
  p.reply({ ...measured, percent: 0 });
  p.show(false);
  await turn();
  assert.strictEqual(p.requests.length, before, "ordinary pageshow must not duplicate the GET");
  p.show(true);
  await turn();
  assert.strictEqual(p.requests.length, before + 1);
  assert.deepStrictEqual(p.requests.at(-1), [100, "/api/battery", "GET"]);
  assert.deepStrictEqual(p.display(), ["0%", "0%", "Battery 12.00 V"]);
  assert.strictEqual(p.timers.size, 1, "persisted pageshow must not duplicate the poll");
});

function dashedBatteryPage(initialReply) {
  const view = b.batteryView(null);
  const value = { textContent: view.text };
  const fill = { style: { width: view.width + "%" } };
  const bolt = { hidden: !view.charging };
  const attrs = new Map([["title", view.title]]);
  const gauge = {
    dataset: {},
    classList: { toggle() {} },
    get title() { return attrs.get("title"); },
    set title(next) { attrs.set("title", next); },
    setAttribute: (name, val) => attrs.set(name, String(val)),
    getAttribute: name => attrs.get(name) ?? null,
    removeAttribute: name => attrs.delete(name),
    querySelector: selector => ({
      ".readout__value": value, ".batt__fill": fill, ".batt__bolt": bolt,
    })[selector],
  };
  const requests = [];
  const timers = new Map();
  let now = 0, timerId = 0;
  let reply = initialReply;
  function schedule(fn, delay, repeat) {
    timers.set(++timerId, { due: now + delay, fn, delay, repeat });
    return timerId;
  }
  const scope = {
    document: {
      readyState: "complete",
      querySelector: selector => selector === ".readout--batt" ? gauge : null,
    },
    addEventListener() {},
    setTimeout: (fn, delay) => schedule(fn, delay, false),
    setInterval: (fn, delay) => schedule(fn, delay, true),
    clearTimeout: id => timers.delete(id),
    clearInterval: id => timers.delete(id),
    async fetch(url, init) {
      requests.push([now, url, init?.method || "GET"]);
      return reply();
    },
  };
  scope.window = scope;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/battery.js"), "utf8"), scope);
  return {
    requests, timers,
    display: () => [value.textContent, fill.style.width, attrs.get("title")],
    stale: () => attrs.get("data-battery-stale") ?? gauge.dataset.batteryStale,
    reply: body => { reply = () => ({ ok: true, json: async () => body }); },
    fail: fn => { reply = fn; },
    async advance(ms) {
      const target = now + ms;
      while (timers.size) {
        const [id, next] = [...timers].sort((a, b) => a[1].due - b[1].due)[0];
        if (next.due > target) break;
        now = next.due;
        if (next.repeat) next.due += next.delay;
        else timers.delete(id);
        next.fn();
        await turn();
      }
      now = target;
    },
  };
}

for (const [kind, fail] of [
  ["a rejected arrival poll", () => { throw new TypeError("Lost connection"); }],
  ["an HTTP 503 arrival poll", () => ({ ok: false, status: 503, json: async () => ({}) })],
]) {
  test("an initially dashed header retries at 1000 ms then 5000 ms after " + kind, async () => {
    const p = dashedBatteryPage(fail);
    await turn();
    assert.deepStrictEqual(p.requests, [[0, "/api/battery", "GET"]]);
    assert.deepStrictEqual(p.display(), unknown);
    assert.strictEqual(p.stale(), undefined);

    // First failure retries after 1000 ms.
    await p.advance(999);
    assert.strictEqual(p.requests.length, 1);
    await p.advance(1);
    assert.deepStrictEqual(p.requests.at(-1), [1000, "/api/battery", "GET"]);
    assert.deepStrictEqual(p.display(), unknown);
    assert.strictEqual(p.stale(), undefined);

    // Continued failure backs off to 5000 ms.
    await p.advance(4999);
    assert.strictEqual(p.requests.length, 2);
    await p.advance(1);
    assert.deepStrictEqual(p.requests.at(-1), [6000, "/api/battery", "GET"]);

    // Confirmed absence (valid present: false) keeps the 5000 ms schedule.
    p.reply({ present: false });
    await p.advance(5000);
    assert.deepStrictEqual(p.requests.at(-1), [11000, "/api/battery", "GET"]);
    assert.deepStrictEqual(p.display(), unknown);
    await p.advance(4999);
    assert.strictEqual(p.requests.length, 4);
    p.reply(measured);
    await p.advance(1);
    assert.deepStrictEqual(p.requests.at(-1), [16000, "/api/battery", "GET"]);
    assert.deepStrictEqual(p.display(), known);

    // Measured reading keeps the 30000 ms schedule.
    await p.advance(29999);
    assert.strictEqual(p.requests.length, 5);
    await p.advance(1);
    assert.deepStrictEqual(p.requests.at(-1), [46000, "/api/battery", "GET"]);
  });
}
