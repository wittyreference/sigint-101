// ABOUTME: Exercises receiver buttons, hunt state, Capture copy, and refusal text in Node.
// ABOUTME: Drives the shipped panel scripts with local document and fetch stand-ins.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const find = require("../sigint101/static/find.js");
const solo = require("../sigint101/static/solo.js");
const decoder = require("../sigint101/static/decoder-panel.js");

const SOLO_NOTICE = "No RTL-\u2060SDR attached: the timer still runs.";
const settle = () => new Promise(resolve => setImmediate(resolve));
const reply = (body, ok = true) => ({ ok, status: ok ? 200 : 503, json: async () => body });

function run(script, browser) {
  const path = require.resolve(`../sigint101/static/${script}.js`);
  runInNewContext(readFileSync(path, "utf8"), browser);
}

function query(nodes) {
  return { querySelector: selector => nodes[selector] || null };
}

function button(className) {
  return {
    className, disabled: false,
    addEventListener(type, handler) { this[`on${type}`] = handler; },
  };
}

function timers() {
  const queued = [];
  return {
    queued,
    setTimeout: (poll, delay) => queued.push({ poll, delay }),
    async next() {
      assert.equal(queued.length, 1, "expected one scheduled poll");
      queued.shift().poll();
      await settle();
    },
  };
}

test("Meteor drops the primary style while the radio is missing", async () => {
  const listen = button("btn btn--primary meteor__listen");
  const badge = {}, phase = {}, note = {}, gallery = {}, empty = {};
  const panel = query({
    "[data-meteor-listen]": listen, "[data-meteor-badge]": badge,
    "[data-meteor-phase]": phase, "[data-meteor-note]": note,
    "[data-meteor-passes]": gallery, "[data-meteor-empty]": empty,
  });
  const window = {};
  let body = {
    state: "idle", available: false, cause: "no_radio", passes: [],
    message: "No RTL-\u2060SDR on the USB bus.", next_step: "Plug in the RTL-\u2060SDR.",
  };
  run("meteor", {
    document: { querySelectorAll: selector => selector === "[data-meteor-panel]" ? [panel] : [] },
    window, fetch: async () => reply(body), setTimeout() {},
  });
  await settle();
  await window.__meteorRefresh();
  const unavailable = [listen.className, listen.disabled, badge.textContent, note.textContent];
  body = { state: "idle", available: true, reason: "Ready to listen", passes: [] };
  await window.__meteorRefresh();
  assert.equal(listen.className, "btn btn--primary meteor__listen");
  assert.deepEqual(unavailable, ["btn btn--secondary meteor__listen", false, "NO RADIO",
    "No RTL-\u2060SDR on the USB bus · Plug in the RTL-\u2060SDR."],
    "no-radio Meteor should keep Listen enabled, secondary, and show a clean refusal");
});

test("LoRa Send drops the primary style while LoRa is unavailable", async () => {
  const send = button("tune-btn btn--primary");
  const outcome = { dataset: {} };
  const strip = {
    ...query({
      "[data-lora-send]": send, "[data-lora-radio]": {}, "[data-lora-outcome]": outcome,
      "[data-lora-no-repeat]": {}, "[data-lora-repeat]": {},
      "[data-lora-destination]": { value: "" }, "[data-lora-nodes]": { replaceChildren() {} },
    }),
    dataset: { loraSendPermit: "" }, closest: () => null,
  };
  const panel = query({ "[data-lora-list]": {}, "[data-lora-badge]": {}, "[data-lora-empty]": {} });
  const schedule = timers();
  const unavailable = { available: false, reason: "no LoRa radio" };
  const available = { available: true, packets: [] };
  let poll = () => reply(unavailable, false);
  const posts = [];
  run("lora", {
    document: {
      createElement: () => ({}),
      querySelectorAll(selector) {
        return { "[data-lora-panel]": [panel], "[data-lora-send]": [send] }[selector] || [];
      },
      ...query({ "[data-lora-send-permit]": strip, "[data-lora-send]": send }),
    },
    DecoderPanel: { showLive() {}, quietText() {}, showDown() {} },
    window: {},
    fetch: async (url, options) => {
      if (url === "/api/lora/send") {
        posts.push(options.method);
        return reply(unavailable, false);
      }
      return poll();
    },
    setTimeout: schedule.setTimeout,
  });
  await settle();
  const secondary = "tune-btn btn--secondary", primary = "tune-btn btn--primary";
  const failures = [];
  const check = (state, expected) => {
    if (send.className !== expected || send.disabled) {
      failures.push(`${state}: ${send.className}, disabled=${send.disabled}`);
    }
  };
  check("HTTP refusal", secondary);
  send.onclick();
  await settle();
  assert.deepEqual(posts, ["POST"]);
  assert.equal(outcome.textContent, unavailable.reason);

  for (const [state, answer, style] of [
    ["available", () => reply(available), primary],
    ["unavailable body", () => reply(unavailable), secondary],
    ["available again", () => reply(available), primary],
    ["no body", () => reply(null), secondary],
    ["recovered", () => reply(available), primary],
    ["lost poll", () => { throw new Error("lost contact"); }, secondary],
  ]) {
    poll = answer;
    await schedule.next();
    check(state, style);
  }
  assert.deepEqual(failures, [], `wrong LoRa Send style: ${failures.join("; ")}`);
});

test("Measure drops the primary style while the radio is absent", async () => {
  const primary = "btn btn--primary ppm__measure", secondary = "btn btn--secondary ppm__measure";
  const rack = button(primary), lesson = button(secondary);
  const panels = [rack, lesson].map(measure => query({
    "[data-ppm-measure]": measure, "[data-ppm-result]": {}, "[data-ppm-detail]": {},
  }));
  const schedule = timers();
  const requests = [];
  let answer;
  const pending = new Promise(resolve => { answer = resolve; });
  run("ppm", {
    document: { querySelectorAll: selector => selector === "[data-ppm-panel]" ? panels : [] },
    fetch: (url, options) => {
      requests.push([url, options?.cache]);
      return requests.length === 1 ? pending : Promise.resolve(reply({ state: "present" }));
    },
    setTimeout: schedule.setTimeout,
  });
  assert.equal(schedule.queued.length, 0, "hardware polling waits for an answer");
  answer(reply({ state: "absent", present: false }));
  await settle();
  assert.equal(rack.className, secondary, "the rack Measure key is still primary with no radio");
  assert.equal(lesson.className, secondary);
  assert.equal(rack.disabled, false);
  assert.equal(lesson.disabled, false);
  assert.equal(schedule.queued[0]?.delay, 5000);
  await schedule.next();
  assert.equal(rack.className, primary);
  assert.equal(lesson.className, secondary);
  assert.equal(schedule.queued[0]?.delay, 5000);
  assert.deepEqual(requests, [["/api/hardware", "no-store"], ["/api/hardware", "no-store"]]);
});

test("the solo evidence line shows the no-radio notice", () => {
  const active = { state: "active", notice: SOLO_NOTICE, passed_before_date: "previous pass" };
  assert.equal(solo.huntEvidenceLine({ ...active, error: "Unreadable state" }), "Unreadable state");
  assert.equal(solo.huntEvidenceLine({ ...active, reason: "clock_moved" }),
    "The clock changed. Start again.");
  assert.equal(solo.huntEvidenceLine({ state: "active", notice: SOLO_NOTICE }), SOLO_NOTICE);
  assert.equal(solo.huntEvidenceLine(active), SOLO_NOTICE);
});

test("the live find evidence line shows the no-radio notice", () => {
  const active = { state: "active", notice: SOLO_NOTICE, latest_pass: { instrument: "ism" } };
  assert.equal(find.evidenceLine({ ...active, error: "Unreadable state" }), "Unreadable state");
  assert.equal(find.evidenceLine({ ...active, reason: "clock_moved" }),
    "The clock changed. Start again.");
  assert.equal(find.evidenceLine({ state: "active" }), "");
  assert.equal(find.evidenceLine({ ...active, notice: null }), "Found before: ISM");
  assert.equal(find.evidenceLine({ state: "active", notice: SOLO_NOTICE }), SOLO_NOTICE,
    "the running Live find should show the no-radio notice");
  assert.equal(find.evidenceLine(active), SOLO_NOTICE);
});

test("a running hunt's Restart is not primary", async () => {
  const failures = [];
  for (const { script, attr, id, keyClass } of [
    { script: "solo", attr: "solo-id", id: "u4-solo", keyClass: "solo-hunt__start" },
    { script: "find", attr: "unit-id", id: "4", keyClass: "find-screen__start" },
  ]) {
    const start = button(`btn btn--primary ${keyClass}`);
    const screen = {
      ...query({
        [`[data-${script}-start]`]: start, [`[data-${script}-mark]`]: {},
        [`[data-${script}-clock]`]: {}, [`[data-${script}-evidence]`]: {},
      }),
      getAttribute: name => name === `data-${attr}` ? id : null,
    };
    const schedule = timers();
    let state = "active";
    run(script, {
      document: { ...query({ [`[data-${script}-screen]`]: screen }), querySelectorAll: () => [] },
      window: { LiveFind: find },
      fetch: async () => reply({ state, window_s: 900, remaining_s: 900, legs: [] }),
      setTimeout: schedule.setTimeout, setInterval() {},
    });
    await settle();
    assert.equal(start.textContent, "Restart");
    assert.equal(start.disabled, false);
    if (start.className !== `btn btn--secondary ${keyClass}`) {
      failures.push(`${script}: ${start.className}`);
    }
    state = "idle";
    await schedule.next();
    assert.equal(start.textContent, "Start");
    assert.equal(start.className, `btn btn--primary ${keyClass}`);
  }
  assert.deepEqual(failures, [], `active Restart still primary: ${failures.join("; ")}`);
});

test("Capture says why it needs 300-928 MHz", async () => {
  const idle = { state: "idle", confirmed: { hz: 98000000, gain: null } };
  const record = button("btn"), state = {}, tune = {};
  const panel = query({
    "[data-capture-start]": record, "[data-capture-stop]": button("btn"),
    "[data-capture-state]": state, "[data-capture-tune]": tune, "[data-capture-saved]": {},
    "[data-capture-clips]": { replaceChildren() {} },
  });
  let tick;
  const urls = [];
  run("capture", {
    document: query({ "[data-capture]": panel, "#capture-status": { textContent: JSON.stringify(idle) } }),
    window: { addEventListener() {} }, AbortSignal,
    fetch: async url => { urls.push(url); return reply(idle); },
    setInterval: listener => { tick = listener; },
  });
  await tick();
  assert.deepEqual(urls, ["/api/capture"]);
  assert.equal(record.disabled, true);
  assert.equal(state.textContent,
    "Tune the Waterfall to 300–928 MHz: Capture records the sensor bands rtl_433 decodes.");
});

test("a refusal joins its next step without a doubled stop", () => {
  const message = "No RTL-SDR on the USB bus.";
  const plain = decoder.refusalText({ message, nextStep: "Plug in the RTL-SDR." });
  const target = {
    ownerDocument: { createElement: tag => ({ tag }) },
    get textContent() { return this.text + this.children.map(child => child.textContent).join(""); },
    set textContent(value) { this.text = value; this.children = []; },
    appendChild(child) { this.children.push(child); },
  };
  decoder.renderRefusal(target, { message: "SatDump is not installed.", nextStep: "Run deploy/provision.sh" });
  assert.deepEqual(target.children.map(child => [child.tag, child.textContent]),
    [["code", "deploy/provision.sh"]]);
  assert.equal(decoder.refusalText({ message }), message);
  assert.deepEqual([plain, target.textContent], [
    "No RTL-SDR on the USB bus · Plug in the RTL-SDR.",
    "SatDump is not installed · Run deploy/provision.sh",
  ], "plain and formatted refusals should omit the full stop before the separator");
});
