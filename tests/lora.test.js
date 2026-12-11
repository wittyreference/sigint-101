// ABOUTME: Tests the LoRa panel's pure formatters — the SNR readout and the below-floor label.
// ABOUTME: Covers formatters, rack permit refresh, and the previous-send label in Node.

const test = require("node:test");
const assert = require("node:assert");
const panel = require("../sigint101/static/lora.js");

test("SNR reads signed, one place — a negative value is plainly below zero", () => {
  assert.equal(panel.formatSnr(-11.5), "-11.5 dB");
  assert.equal(panel.formatSnr(6.5), "+6.5 dB");
  assert.equal(panel.formatSnr(null), "— dB");
});

test("the floor label names the lesson: a below-floor packet decoded anyway", () => {
  assert.equal(panel.floorLabel({ below_floor: true }), "below floor");
  assert.equal(panel.floorLabel({ below_floor: false }), "above floor");
});

test("send outcomes display only what came back from the radio", () => {
  assert.equal(panel.sendOutcome({ status: "handed" }), "handed to the radio");
  assert.equal(panel.sendOutcome({ status: "repeated" }), "a node repeated it");
  assert.equal(panel.sendOutcome({ status: "error", reason: "NO_CHANNEL" }), "NO_CHANNEL");
  assert.equal(panel.sendOutcome({ status: "lost", reason: "connection closed" }),
    "connection closed");
});

test("unreported radio values stay unreported and default power is named", () => {
  assert.equal(panel.radioLine({}), "Radio settings not reported");
  assert.equal(panel.radioLine({ settings_read: true, region: "US", preset: null, tx_power: 0 }),
    "US · custom · frequency not reported · radio default");
});

async function rack({ sends = [], postStatus = 403, hidden = false, nodes = [] } = {}) {
  const fs = require("node:fs");
  const vm = require("node:vm");
  const radio = {}, outcome = { dataset: {} }, note = {}, repeat = {};
  const destination = { value: "" }, options = { replaceChildren(...items) { this.items = items; } };
  let request;
  let click, reloads = 0, posts = 0;
  const strip = {
    dataset: { loraSendPermit: "expired" },
    closest(selector) { return selector === "[hidden]" && hidden ? {} : null; },
    querySelector(selector) {
      return {
        "[data-lora-send]": { addEventListener: (_name, fn) => { click = fn; } },
        "[data-lora-radio]": radio, "[data-lora-outcome]": outcome,
        "[data-lora-no-repeat]": note, "[data-lora-repeat]": repeat,
        "[data-lora-destination]": destination, "[data-lora-nodes]": options,
      }[selector];
    },
  };
  const path = require.resolve("../sigint101/static/lora.js");
  vm.runInNewContext(fs.readFileSync(path, "utf8"), {
    document: { createElement: () => ({}),
                querySelectorAll: () => [{ querySelector: () => ({}) }],
                querySelector: () => strip },
    DecoderPanel: { showLive() {}, quietText() {}, showDown() {} },
    window: { location: { reload: () => { reloads++; } } },
    fetch: async (url, init) => {
      if (url === "/api/lora/send") {
        posts++;
        request = init;
        return { status: postStatus, json: async () => ({ reason: "Use Send in the LoRa rack." }) };
      }
      return { ok: true, json: async () => ({ sends, nodes }) };
    },
    setTimeout() {},
  });
  const settled = () => new Promise((resolve) => setImmediate(resolve));
  await settled();
  return {
    outcome, note, repeat, destination, options,
    request: () => request,
    async tap() { click(); await settled(); },
    counts: () => [reloads, posts],
  };
}

test("a stale permit reloads the rack once without repeating the send", async () => {
  const view = await rack();
  await view.tap();
  assert.deepEqual(view.counts(), [1, 1]);
});

test("a fresh rack labels the latest outcome as a previous send", async () => {
  const view = await rack({ sends: [{ status: "repeated" }] });
  assert.equal(view.outcome.textContent, "Previous send · a node repeated it");
  assert.equal(view.repeat.hidden, false);
  assert.equal(view.note.hidden, true);
  assert.deepEqual(view.counts(), [0, 0]);
});

test("no-repeat result does not claim nobody heard", async () => {
  const send = { status: "no-repeat" };
  const view = await rack({ sends: [send] });
  assert.deepStrictEqual(
    { outcome: panel.sendOutcome(send), previous: view.outcome.textContent },
    {
      outcome: "No repeat heard; a peer may still have it.",
      previous: "Previous send · No repeat heard; a peer may still have it.",
    },
  );
});

test("a tap in a hidden Send strip does nothing", async () => {
  const view = await rack({ hidden: true });
  await view.tap();
  assert.deepEqual(view.counts(), [0, 0]);
  assert.equal(view.outcome.textContent, undefined);
});

test("Send uses the radio's node list and accepts a typed node id", async () => {
  const view = await rack({ nodes: ["!0000007c"], postStatus: 200 });
  await view.tap();
  assert.deepEqual(JSON.parse(view.request().body), { destination: "^all" });
  assert.equal(view.options.items[0].value, "!0000007c");
  for (const destination of [view.options.items[0].value, "!0000007d"]) {
    view.destination.value = " " + destination + " ";
    await view.tap();
    assert.deepEqual(JSON.parse(view.request().body), { destination });
    assert.equal(view.request().headers["X-LoRa-Send"], "expired");
  }
});

test("direct send outcomes describe the acknowledgement without a broadcast claim", () => {
  assert.equal(panel.sendOutcome({ status: "acknowledged" }), "The destination acknowledged it.");
  assert.equal(panel.sendOutcome({ status: "no-ack" }), "No acknowledgment from the destination.");
});

// Synthetic readback, not the reference Recon's hand-over slot or a channel centre.
const explicitSlot = {
  settings_read: true, region: "US", preset: "LONG_TURBO", use_preset: true,
  channel_num: 3, override_frequency_mhz: 0, frequency_offset_mhz: 0,
  channel_name: "Synthetic chat group",
};
const unreported = "Settings not reported";

test("settings readout names the configured explicit slot only", () => {
  assert.equal(typeof panel.settingsReadout, "function", "settingsReadout must be exported");
  assert.equal(panel.settingsReadout(explicitSlot), "US · Long Turbo · Slot 3");
});

test("settings readout names configured Auto and never guesses a slot", () => {
  assert.equal(typeof panel.settingsReadout, "function", "settingsReadout must be exported");
  const radio = { ...explicitSlot, channel_num: 0 };
  assert.equal(panel.settingsReadout(radio), "US · Long Turbo · Auto");
});

test("settings readout names custom tuning without echoing a tuning value", () => {
  assert.equal(typeof panel.settingsReadout, "function", "settingsReadout must be exported");
  for (const overrides of [
    { use_preset: false, preset: null },
    { override_frequency_mhz: Number.EPSILON },
    { frequency_offset_mhz: Number.EPSILON },
    { frequency_offset_mhz: -Number.EPSILON },
  ]) {
    assert.equal(panel.settingsReadout({ ...explicitSlot, ...overrides }), "Custom tuning",
      JSON.stringify(overrides));
  }
});

test("settings readout leaves incomplete or unreadable settings unreported", () => {
  assert.equal(typeof panel.settingsReadout, "function", "settingsReadout must be exported");
  const radios = [null, {}, ...[
    { settings_read: false }, { region: "UNSET" }, { preset: null },
    { channel_num: null }, { channel_num: -1 },
    { override_frequency_mhz: null }, { frequency_offset_mhz: null },
  ].map((overrides) => ({ ...explicitSlot, ...overrides }))];
  for (const radio of radios) {
    assert.equal(panel.settingsReadout(radio), unreported, JSON.stringify(radio));
  }
});

const unavailableText = "LoRa unavailable. Continue with the example.";
const initialReadout = "Previous settings";

function pollView(stage, mark) {
  const settings = { textContent: initialReadout };
  const list = {
    rows: [],
    set innerHTML(html) { if (html === "") this.rows = []; },
    appendChild(row) { this.rows.push(row); },
  };
  const empty = {}, badge = {};
  const scope = {
    getAttribute: (name) => name === "data-lora-unavailable-text" && mark ? unavailableText : null,
    querySelector: (selector) => ({
      "[data-lora-panel]": instrument, "[data-lora-settings]": mark ? settings : null,
    })[selector] || null,
  };
  const instrument = {
    parentElement: mark === null ? null : scope,
    querySelector: (selector) => ({
      "[data-lora-list]": list, "[data-lora-empty]": empty, "[data-lora-badge]": badge,
    })[selector] || null,
  };
  return { stage, settings, list, empty, badge, instrument };
}

async function pollLesson(responses) {
  const fs = require("node:fs");
  const vm = require("node:vm");
  const live = ["demo", "try", "observe"].map((stage) => pollView(stage, true));
  const legacy = [pollView("no parent", null), pollView("unmarked parent", false)];
  const views = [...live, ...legacy];
  const timers = [], requests = [];
  const settled = () => new Promise((resolve) => setImmediate(resolve));
  const path = require.resolve("../sigint101/static/lora.js");
  vm.runInNewContext(fs.readFileSync(path, "utf8"), {
    document: {
      createElement: (tag) => tag === "li" ? {} : ({
        get innerHTML() {
          return this.textContent.replaceAll("&", "&amp;").replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;");
        },
      }),
      querySelectorAll: (selector) => selector === "[data-lora-panel]"
        ? views.map((view) => view.instrument) : [],
      querySelector: () => null,
    },
    DecoderPanel: {
      showLive(badge, body) { badge.live = body; },
      quietText(_body, text) { return text; },
      showDown(instrument, badge, empty, body) {
        views.find((view) => view.instrument === instrument).down = body;
        badge.live = null;
        empty.textContent = body.reason;
        empty.hidden = false;
      },
    },
    async fetch(url) {
      requests.push(url);
      return responses[requests.length - 1]();
    },
    setTimeout(fn) { timers.push(fn); },
  });
  await settled();
  return {
    live, legacy, views,
    async tick() {
      assert.equal(timers.length, 1, "there is one next LoRa poll");
      timers.shift()();
      await settled();
      assert.match(requests.at(-1), /^\/api\/lora(?:\?|$)/);
    },
  };
}

function jsonResponse(status, body) {
  return () => ({ ok: status >= 200 && status < 300, status, json: async () => body });
}

const fresh = { from_id: "fixture-sender", snr_db: -2, summary: "fresh test phrase", below_floor: true };
const unrelated = { from_id: "fixture-other", snr_db: 3, summary: "unrelated text", below_floor: false };
const encrypted = { from_id: "fixture-opaque", snr_db: 1, summary: "encrypted packet", below_floor: false };
const receiving = jsonResponse(200, { available: true, radio: explicitSlot,
  packets: [unrelated, encrypted, fresh] });

function assertRow(row, packet, snr, floor) {
  assert.ok(row, `missing row for ${packet.from_id}`);
  for (const [field, value] of Object.entries({
    model: packet.from_id, mod: snr, read: packet.summary, tone: floor,
  })) {
    assert.ok(row.innerHTML.includes(`<span class="decoder__${field}">${value}</span>`),
      `${packet.from_id} lost its ${field} field`);
  }
}

function assertReceiving(view) {
  assert.equal(view.badge.live?.available, true, view.stage);
  assert.equal(view.empty.hidden, true, view.stage);
  assert.equal(view.list.rows.length, 3, view.stage);
  assertRow(view.list.rows[0], fresh, "-2.0 dB", "below floor");
  assertRow(view.list.rows[1], encrypted, "+1.0 dB", "above floor");
  assertRow(view.list.rows[2], unrelated, "+3.0 dB", "above floor");
}

test("a quiet or receiving poll updates every Lesson 44 dial and uses the shared rows", async () => {
  const quiet = jsonResponse(200, { available: true, radio: explicitSlot, packets: [] });
  const view = await pollLesson([quiet, receiving]);
  for (const stage of view.views) {
    assert.equal(stage.empty.textContent, "no packets yet", stage.stage);
    assert.equal(stage.empty.hidden, false, stage.stage);
    assert.equal(stage.list.rows.length, 0, stage.stage);
  }
  const quietDials = view.live.map((stage) => stage.settings.textContent);
  await view.tick();
  view.views.forEach(assertReceiving);
  for (const stage of view.live) {
    assert.equal(stage.settings.textContent, "US · Long Turbo · Slot 3",
      `${stage.stage} dial must show the live configured settings`);
  }
  assert.deepEqual(quietDials, Array(3).fill("US · Long Turbo · Slot 3"));
});

async function assertFailureAndRecovery(fail, scopedReason, legacyReason, legacyBody = null) {
  const view = await pollLesson([receiving, fail, receiving]);
  view.views.forEach(assertReceiving);
  await view.tick();
  for (const stage of view.legacy) {
    if (legacyBody) assert.strictEqual(stage.down, legacyBody, stage.stage);
    assert.equal(stage.down?.reason, legacyReason, stage.stage);
  }
  for (const stage of view.views) assert.equal(stage.list.rows.length, 0, stage.stage);
  for (const stage of view.live) {
    assert.equal(stage.down?.reason, scopedReason, `${stage.stage} must show the scoped failure`);
    assert.equal(stage.settings.textContent, unreported, `${stage.stage} must clear stale settings`);
  }
  await view.tick();
  view.views.forEach(assertReceiving);
  for (const stage of view.live) {
    assert.equal(stage.settings.textContent, "US · Long Turbo · Slot 3", stage.stage);
  }
}

test("a JSON 503 clears and resets Lesson 44 before recovery but keeps the legacy body", async () => {
  const body = { available: false, reason: "Receiver refused the connection.", packets: [] };
  await assertFailureAndRecovery(jsonResponse(503, body), unavailableText, body.reason, body);
});

test("available false clears and resets every Lesson 44 stage before recovery", async () => {
  const body = { available: false, reason: "Receiver not ready.", packets: [] };
  await assertFailureAndRecovery(jsonResponse(200, body), unavailableText, body.reason, body);
});

test("an HTML 502 clears and resets Lesson 44 and reports the HTTP status before recovery", async () => {
  const proxyError = () => ({ ok: false, status: 502, async json() {
    throw new SyntaxError("HTML cannot be parsed as JSON");
  } });
  await assertFailureAndRecovery(proxyError, "Could not read LoRa (HTTP 502).",
    "Lost contact with the console.");
});

test("a fetch rejection clears and resets every Lesson 44 stage before recovery", async () => {
  const offline = () => { throw new Error("connection interrupted"); };
  await assertFailureAndRecovery(offline, "Lost contact with the console.",
    "Lost contact with the console.");
});
