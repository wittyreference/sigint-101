// ABOUTME: Tests the ppm panel's one pure decision — how a measurement result reads to the learner:
// ABOUTME: the signed ppm with its resolution, or an honest refusal when no pilot was found.

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const panel = require("../sigint101/static/ppm.js");

test("a measured ppm reads with its sign and leads as ok", () => {
  const v = panel.ppmResultText({ ppm: 164.3, pilot_ratio_db: 22.0, resolution_ppm: 0.5 });
  assert.match(v.text, /\+164\.3 ppm/);
  assert.equal(v.kind, "ok");
  assert.match(v.detail, /22 dB/);
});

test("a negative ppm keeps its minus sign", () => {
  const v = panel.ppmResultText({ ppm: -2.1, pilot_ratio_db: 18 });
  assert.match(v.text, /-2\.1 ppm/);
});

// The resolution is 1/T, the width of one spectral bin for the capture's length: 6.579 ppm at the
// console's 8 s. It says how finely the capture reads, not how far the reading can be wrong, so it
// is labelled with its unit and never printed as a ± on the reading.
test("the capture's resolution reads as resolution in ppm, to one decimal, with no ± on it", () => {
  const v = panel.ppmResultText({ ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 6.579 });
  assert.match(v.detail, /resolution 6\.6 ppm/);
  assert.doesNotMatch(v.detail, /±\s*6\.(6|579)\b/);
  const longer = panel.ppmResultText({ ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 2.632 });
  assert.match(longer.detail, /resolution 2\.6 ppm/);
});

// The pilot's tolerance is ±2 Hz. At 19 000 Hz, 2 Hz is 105 ppm.
test("every reading states the pilot's tolerance: ±2 Hz, which is ±105 ppm", () => {
  const tolerancePpm = Math.round((2 / 19000) * 1e6);
  const readings = [{ ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 6.579 },
                    { ppm: -2.1, pilot_ratio_db: 18 }];
  for (const r of readings) {
    const detail = panel.ppmResultText(r).detail;
    assert.match(detail, /±2 Hz/);
    assert.match(detail, new RegExp(`±${tolerancePpm} ppm`));
    assert.doesNotMatch(detail, /\brule\b|CFR/i);
  }
});

test("a found pilot puts the tolerance clause on its own line after the resolution", () => {
  const v = panel.ppmResultText({ ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 6.579 });
  const lines = v.detail.split("\n");
  assert.equal(lines.length, 2);
  assert.match(lines[0], /resolution 6\.6 ppm$/);
  assert.equal(lines[1], "pilot tolerance ±2 Hz (±105 ppm)");
});

test("no pilot reads as an honest refusal, never a guessed number", () => {
  const v = panel.ppmResultText({ ppm: null, reason: "no 19 kHz pilot here" });
  assert.match(v.text, /no clear pilot/);
  assert.equal(v.kind, "na");
  assert.match(v.detail, /pilot/);
});

// Which station the Measure button captures. The waterfall puts data-tuned-hz on the dial only for
// a frequency the radio has confirmed; the dial's printed text is never parsed, because it can be
// a pending target the radio is not on.
test("the measure captures the frequency the radio confirmed, to the hertz", () => {
  assert.equal(panel.measureHz("91515625", "98100000"), 91515625);
});

test("with nothing confirmed the measure falls back to the panel's own station", () => {
  assert.equal(panel.measureHz(null, "98100000"), 98100000);
  assert.equal(panel.measureHz("", "98100000"), 98100000);
  assert.equal(panel.measureHz("junk", null), 98100000);
});

test("Measure keeps the full refusal and resets detail scroll on each capture update", async () => {
  let measure;
  const key = {
    addEventListener(type, handler) {
      assert.equal(type, "click");
      measure = handler;
    },
    getAttribute: name => name === "data-ppm-hz" ? "98100000" : null,
  };
  const result = {};
  // Assigning textContent on this stand-in leaves scrollTop untouched, as required to
  // distinguish the handler's reset from a browser's incidental layout reset.
  const detail = { textContent: "", scrollTop: 0 };
  const instrument = {
    querySelector: selector => selector === "[data-freq]"
      ? { getAttribute: name => name === "data-tuned-hz" ? "106500000" : null } : null,
  };
  const ppmPanel = {
    closest: selector => selector === ".instrument" ? instrument : null,
    querySelector: selector => ({
      "[data-ppm-measure]": key, "[data-ppm-result]": result, "[data-ppm-detail]": detail,
    })[selector],
  };
  const requests = [];
  let pending;
  const browser = {
    document: { querySelectorAll: selector => selector === "[data-ppm-panel]" ? [ppmPanel] : [] },
    fetch(url, options) {
      requests.push([url, options.method]);
      return new Promise((resolve, reject) => { pending = { resolve, reject }; });
    },
  };
  browser.window = browser;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/ppm.js"), "utf8"), browser);
  assert.equal(typeof measure, "function");
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const clickMeasure = () => {
    const count = requests.length;
    measure();
    assert.deepStrictEqual(requests.slice(count), [["/api/ppm/measure?hz=106500000", "POST"]]);
    assert.equal(key.disabled, true);
    assert.equal(result.className, "ppm__result");
    assert.equal(result.textContent, "measuring… (~8s)");
  };
  const finish = async (status, body) => {
    pending.resolve({ ok: status === 200, status, json: async () => body });
    await settle();
    assert.equal(key.disabled, false);
  };

  const missingTool = "cannot run rtl_fm, so the pilot cannot be captured: " +
    "[Errno 2] No such file or directory: 'rtl_fm'";
  const refusals = [
    [200, { ppm: null, pilot_ratio_db: 2.1,
      reason: "no clear 19 kHz pilot: 2.1 dB above its shoulders. Mono or too weak." }],
    [200, { ppm: null, reason: "rtl_fm sent exact zeros — no receiver noise; nothing to measure" }],
    [503, { available: false, hz: 106500000, ppm: null, reason: missingTool }],
  ];
  for (const [status, body] of refusals) {
    clickMeasure();
    await finish(status, body);
    assert.equal(result.textContent, "no clear pilot");
    assert.equal(result.className, "ppm__result ppm__result--na");
    assert.equal(detail.textContent, body.reason);
  }

  detail.scrollTop = 28;
  clickMeasure();
  await settle(); // the capture has not answered yet
  assert.equal(key.disabled, true);
  assert.equal(detail.textContent, "capturing the pilot at 106.5 MHz");
  const whileMeasuring = detail.scrollTop;
  detail.scrollTop = 19;
  await finish(200, { ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 6.579 });
  assert.equal(result.textContent, "+164.53 ppm");
  assert.equal(result.className, "ppm__result ppm__result--ok");
  assert.deepStrictEqual(detail.textContent.split("\n"), [
    "pilot 31.25 dB · resolution 6.6 ppm",
    "pilot tolerance ±2 Hz (±105 ppm)",
  ]);
  const afterSuccess = detail.scrollTop;

  clickMeasure();
  detail.scrollTop = 23;
  pending.reject(new Error("offline"));
  await settle();
  assert.equal(key.disabled, false);
  assert.equal(result.textContent, "measure failed");
  assert.equal(result.className, "ppm__result ppm__result--na");
  assert.equal(detail.textContent, "lost contact with the console");
  assert.deepStrictEqual({ whileMeasuring, afterSuccess, afterRejection: detail.scrollTop },
    { whileMeasuring: 0, afterSuccess: 0, afterRejection: 0 });
});

test("a ppm measurement reaches every ppm panel on the page, including read-only picture screens", async () => {
  function makePanel(interactive) {
    let onClick = null;
    const key = interactive ? {
      disabled: false,
      className: "btn btn--secondary ppm__measure",
      addEventListener(type, handler) {
        if (type === "click") onClick = handler;
      },
      getAttribute: name => name === "data-ppm-hz" ? "98100000" : null,
    } : null;
    const result = { textContent: "measured —", className: "ppm__result" };
    const detail = { textContent: interactive ? "tune strong, then tap" : "", scrollTop: 12 };
    const instrument = {
      querySelector: selector => selector === "[data-freq]"
        ? { getAttribute: name => name === "data-tuned-hz" ? "106500000" : null } : null,
    };
    const el = {
      closest: selector => selector === ".instrument" ? instrument : null,
      querySelector: selector => ({
        "[data-ppm-measure]": key,
        "[data-ppm-result]": result,
        "[data-ppm-detail]": detail,
      })[selector] || null,
    };
    return { el, key, result, detail, click: () => onClick() };
  }

  const picture = makePanel(false);
  const tryPanel = makePanel(true);
  const observePanel = makePanel(true);
  const all = [picture, tryPanel, observePanel];
  let pending;
  const browser = {
    document: {
      querySelectorAll: selector => selector === "[data-ppm-panel]" ? all.map(p => p.el) : [],
    },
    fetch(url, options) {
      if (url === "/api/hardware") {
        return Promise.resolve({ ok: true, json: async () => ({ state: "present" }) });
      }
      assert.equal(url, "/api/ppm/measure?hz=106500000");
      assert.equal(options.method, "POST");
      return new Promise((resolve, reject) => { pending = { resolve, reject }; });
    },
  };
  browser.window = browser;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/ppm.js"), "utf8"), browser);
  const settle = () => new Promise(resolve => setImmediate(resolve));

  // Tapping Measure on try updates every panel while in flight and disables every Measure button.
  tryPanel.click();
  for (const p of all) {
    assert.equal(p.result.textContent, "measuring… (~8s)");
    assert.equal(p.result.className, "ppm__result");
    assert.equal(p.detail.textContent, "capturing the pilot at 106.5 MHz");
    assert.equal(p.detail.scrollTop, 0);
  }
  assert.equal(tryPanel.key.disabled, true);
  assert.equal(observePanel.key.disabled, true);

  // Success reaches the read-only picture panel and the observe controls panel alike.
  pending.resolve({
    ok: true, status: 200,
    json: async () => ({ ppm: 164.53, pilot_ratio_db: 31.25, resolution_ppm: 6.579 }),
  });
  await settle();
  for (const p of all) {
    assert.equal(p.result.textContent, "+164.53 ppm");
    assert.equal(p.result.className, "ppm__result ppm__result--ok");
    assert.deepStrictEqual(p.detail.textContent.split("\n"), [
      "pilot 31.25 dB · resolution 6.6 ppm",
      "pilot tolerance ±2 Hz (±105 ppm)",
    ]);
  }
  assert.equal(tryPanel.key.disabled, false);
  assert.equal(observePanel.key.disabled, false);

  // Refusal reaches every panel too.
  observePanel.click();
  pending.resolve({
    ok: true, status: 200,
    json: async () => ({ ppm: null, reason: "no clear 19 kHz pilot" }),
  });
  await settle();
  for (const p of all) {
    assert.equal(p.result.textContent, "no clear pilot");
    assert.equal(p.result.className, "ppm__result ppm__result--na");
    assert.equal(p.detail.textContent, "no clear 19 kHz pilot");
  }

  // Network error reaches every panel too.
  tryPanel.click();
  pending.reject(new Error("offline"));
  await settle();
  for (const p of all) {
    assert.equal(p.result.textContent, "measure failed");
    assert.equal(p.result.className, "ppm__result ppm__result--na");
    assert.equal(p.detail.textContent, "lost contact with the console");
  }
});
