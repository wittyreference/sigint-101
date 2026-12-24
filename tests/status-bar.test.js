// ABOUTME: Tests updates to the kiosk's global radio and PPM labels from the hardware API.
// ABOUTME: A lost connection or an unrecognised radio state leaves the radio unknown.

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

test("the bar refreshes from the real hardware endpoint and clears an unconfirmed radio state", async () => {
  const ppm = { textContent: "PPM —" };
  const radio = { textContent: "RADIO —" };
  const battery = { before() {} };
  const nodes = { "[data-status-ppm]": ppm, "[data-status-radio]": radio,
                  ".readout--batt": battery };
  const calls = [];
  let nextPoll;
  let answer = { state: "present", ppm: null };
  const source = fs.readFileSync(
    require.resolve("../sigint101/static/status-bar.js"), "utf8");
  vm.runInNewContext(source, {
    document: { querySelector: (selector) => nodes[selector] || null },
    window: {},
    fetch: async (url) => {
      calls.push(url);
      if (!answer) throw new Error("connection lost");
      return { ok: true, json: async () => answer };
    },
    setTimeout: (fn) => { nextPoll = fn; },
  });

  const settled = () => new Promise((resolve) => setImmediate(resolve));
  await settled();
  assert.equal(radio.textContent, "RADIO");
  assert.equal(ppm.textContent, "PPM —");
  answer = { state: "busy", ppm: 0 };
  nextPoll();
  await settled();
  assert.equal(radio.textContent, "RADIO BUSY");
  assert.equal(ppm.textContent, "PPM +0");
  answer = { state: "absent", ppm: -12.5 };
  nextPoll();
  await settled();
  assert.equal(radio.textContent, "NO RADIO");
  assert.equal(ppm.textContent, "PPM -12.5");
  answer = null;
  nextPoll();
  await settled();
  assert.equal(radio.textContent, "RADIO —");
  assert.equal(ppm.textContent, "PPM -12.5");
  assert.deepEqual(calls, Array(4).fill("/api/hardware"));
});

test("data-hide-snr keeps a created or recreated SNR readout hidden while hardware still polls", async () => {
  const source = fs.readFileSync(
    require.resolve("../sigint101/static/status-bar.js"), "utf8");

  for (const hideSnr of [true, false]) {
    const ppm = { textContent: "PPM —", hidden: true };
    const radio = { textContent: "RADIO —" };
    let inserted = null;
    const battery = { before(el) { inserted = el; } };
    const readouts = {
      hasAttribute: (name) => hideSnr && name === "data-hide-snr",
    };
    const nodes = {
      "[data-status-ppm]": ppm,
      "[data-status-radio]": radio,
      ".readout--batt": battery,
      ".statusbar__readouts": readouts,
    };
    const calls = [];
    const win = {};
    vm.runInNewContext(source, {
      document: {
        querySelector: (selector) => nodes[selector] || null,
        createElement: (tag) => ({
          tagName: tag.toUpperCase(),
          className: "",
          title: "",
          textContent: "",
          hidden: false,
          remove() { if (inserted === this) inserted = null; },
        }),
      },
      window: win,
      fetch: async (url) => {
        calls.push(url);
        return { ok: true, json: async () => ({ state: "present", ppm: 14.2 }) };
      },
      setTimeout: () => {},
    });

    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(calls, ["/api/hardware"]);
    assert.equal(radio.textContent, "RADIO");

    win.StatusBar.setSnr(18.5);
    assert.ok(inserted, "setSnr must insert the SNR readout element");
    assert.equal(inserted.textContent, "SNR 18.5 dB");
    assert.equal(inserted.hidden, hideSnr, `hideSnr=${hideSnr} on first setSnr`);

    win.StatusBar.setSnr(null);
    assert.equal(inserted, null, "setSnr(null) removes the SNR readout");

    win.StatusBar.setSnr(22.3);
    assert.ok(inserted, "setSnr recreates the SNR readout after removal");
    assert.equal(inserted.textContent, "SNR 22.3 dB");
    assert.equal(inserted.hidden, hideSnr, `hideSnr=${hideSnr} after recreate`);
  }
});
