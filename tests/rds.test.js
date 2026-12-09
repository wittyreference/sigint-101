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

const { readFileSync } = require("node:fs");
const vm = require("node:vm");

const NONDEFAULT_FM_HZ = 107_900_000; // Valid US FM edge channel (47 CFR 73.201)

function makeRdsLessonPage(stationHz = NONDEFAULT_FM_HZ) {
  let now = 0;
  let timerSeq = 0;
  const timers = [];
  const draws = [];
  const fetches = [];
  let tuningAnswer = null;

  function makeEl(tag = "div") {
    const attrs = new Map();
    const listeners = new Map();
    const el = {
      tagName: tag.toUpperCase(),
      textContent: "",
      _innerHTML: "",
      className: "",
      title: "",
      hidden: false,
      children: [],
      firstElementChild: null,
      parentElement: null,
      get innerHTML() { return this._innerHTML; },
      set innerHTML(v) {
        this._innerHTML = String(v);
        this.textContent = String(v).replace(/<[^>]*>/g, "");
        this.children = [];
      },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      click() {
        for (const fn of listeners.get("click") || []) fn({});
      },
      appendChild(child) {
        child.parentElement = this;
        this.children.push(child);
        if (!this.firstElementChild) this.firstElementChild = child;
        return child;
      },
      querySelector() { return null; },
      querySelectorAll() { return []; },
      closest() { return null; },
    };
    return el;
  }

  const mhz = (stationHz / 1e6).toFixed(1);
  const lowMhz = ((stationHz - 200_000) / 1e6).toFixed(1);
  const highMhz = ((stationHz + 200_000) / 1e6).toFixed(1);

  const instrument = makeEl("div");
  const wfWrap = makeEl("div");
  wfWrap.setAttribute("data-rds-waterfall", "");
  const canvas = makeEl("canvas");
  canvas.width = 760;
  canvas.height = 200;
  canvas.getContext = () => ({
    fillStyle: "",
    fillRect(x, y, w, h) {
      if (x === 0 && y === 0 && w >= canvas.width && h >= canvas.height) return;
      draws.push({ op: "fillRect", x, y, w, h });
    },
    drawImage() { draws.push({ op: "drawImage" }); },
  });
  const wfBadge = makeEl("span");
  wfBadge.className = "badge badge--sample";
  wfBadge.textContent = "FM SWEEP";
  const wfAxis = makeEl("div");
  const axisSpans = [lowMhz + " MHz", mhz + " MHz", highMhz + " MHz"].map((txt) => {
    const sp = makeEl("span");
    sp.textContent = txt;
    wfAxis.appendChild(sp);
    return sp;
  });
  wfAxis.querySelectorAll = (sel) => (sel === "span" ? axisSpans : []);
  const wfReason = makeEl("div");
  wfReason.hidden = true;
  wfReason.appendChild(makeEl("span"));
  wfWrap.querySelector = (sel) => ({
    "canvas.waterfall": canvas,
    "[data-rds-wf-badge]": wfBadge,
    ".badge": wfBadge,
    ".waterfall__axis": wfAxis,
    "[data-wf-reason]": wfReason,
  })[sel] || null;

  const rdsPanel = makeEl("div");
  const rdsBadge = makeEl("span");
  rdsBadge.className = "decoder__status";
  rdsBadge.textContent = "WAITING";
  const rdsCard = makeEl("div");
  rdsCard.hidden = true;
  const rdsEmpty = makeEl("p");
  rdsPanel.querySelector = (sel) => ({
    "[data-rds-badge]": rdsBadge,
    "[data-rds-card]": rdsCard,
    "[data-rds-empty]": rdsEmpty,
  })[sel] || null;
  rdsPanel.closest = (sel) => (sel === ".instrument" ? instrument : null);

  const dial = makeEl("div");
  dial.innerHTML = mhz + "<span>MHz</span>";
  instrument.querySelector = (sel) => (sel === "[data-rds-freq]" ? dial : null);

  const toggle = makeEl("button");
  toggle.setAttribute("data-mode", "rds");
  toggle.setAttribute("aria-pressed", "false");
  toggle.textContent = "Sweep FM";

  const context = vm.createContext({
    document: {
      currentScript: null,
      querySelector: (sel) => ({ "[data-rds-freq]": dial })[sel] || null,
      querySelectorAll: (sel) => ({
        "[data-rds-panel]": [rdsPanel],
        "[data-rds-mode-toggle]": [toggle],
        "[data-rds-waterfall]": [wfWrap],
        ".waterfall-wrap": [wfWrap],
      })[sel] || [],
      createElement: (tag) => makeEl(tag),
    },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    setTimeout: (fn, ms) => {
      const id = ++timerSeq;
      timers.push({ id, at: now + (ms || 0), fn });
      return id;
    },
    clearTimeout: (id) => {
      const idx = timers.findIndex((t) => t.id === id);
      if (idx >= 0) timers.splice(idx, 1);
    },
    console,
    fetch: (url, opts) => {
      const method = (opts && opts.method) || "GET";
      if (url.startsWith("/api/tuning") && method === "POST") {
        fetches.push({ url, method });
        return new Promise((resolve) => {
          tuningAnswer = (status, body) => resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => body,
          });
        });
      }
      return new Promise((resolve, reject) => {
        fetches.push({
          url,
          method,
          answer: (status, body) => resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => body,
          }),
          reject,
        });
      });
    },
  });
  context.window = context;

  const loadScript = (name, attrs = {}) => {
    context.document.currentScript = {
      getAttribute: (k) => (k in attrs ? attrs[k] : null),
    };
    const src = readFileSync(require.resolve(`../sigint101/static/${name}.js`), "utf8");
    vm.runInContext(src, context, { filename: `${name}.js` });
    context.document.currentScript = null;
  };

  loadScript("lesson-tuning", { "data-lesson-id": "12" });
  loadScript("decoder-panel");
  loadScript("waterfall");
  loadScript("rds");

  return {
    toggle,
    wfBadge,
    rdsBadge,
    dial,
    axisLabels: () => wfAxis.children.map((span) => span.textContent),
    draws,
    fetches,
    spectrumCalls: () => fetches.filter((f) => f.url.startsWith("/api/spectrum")),
    rdsCalls: () => fetches.filter((f) => f.url.startsWith("/api/rds")),
    confirmTuning: async (body = { tuned: true, lesson_id: 12 }) => {
      tuningAnswer(200, body);
      await settled();
    },
    advance: async (ms) => {
      const until = now + ms;
      for (;;) {
        timers.sort((a, b) => a.at - b.at || a.id - b.id);
        const next = timers[0];
        if (!next || next.at > until) break;
        timers.shift();
        now = next.at;
        next.fn();
        await settled();
      }
      now = until;
      await settled();
    },
  };
}

test("tapping sweep before start queues the mode without opening an SDR request", async () => {
  const { controller, calls } = turnTaking();
  controller.tap("sweep");
  assert.equal(controller.mode(), "sweep");
  assert.equal(controller.pending(), false);
  assert.deepEqual(modes(calls), [], "tapping before start must wait for readiness");
  controller.start();
  assert.equal(controller.pending(), true);
  assert.deepEqual(modes(calls), ["sweep"], "start must honour the queued sweep tap");
});

test("tapping Sweep FM on Lesson 12 waits for lesson tuning before reading spectrum", async () => {
  const page = makeRdsLessonPage(NONDEFAULT_FM_HZ);
  assert.deepEqual(page.spectrumCalls(), []);
  assert.deepEqual(page.rdsCalls(), []);

  page.toggle.click();
  await page.advance(500);

  assert.equal(page.toggle.getAttribute("data-mode"), "sweep", "tap is queued, not refused");
  assert.deepEqual(page.spectrumCalls(), [], "no spectrum read may go out before tuning confirms");
  assert.deepEqual(page.rdsCalls(), [], "no RDS read may go out before tuning confirms");
  assert.equal(page.draws.length, 0, "nothing is painted while tuning is pending");
  assert.ok(!/live/i.test(page.wfBadge.textContent) && !page.wfBadge.className.includes("badge--live"),
    `waterfall must not be labelled live before tuning confirms: ${page.wfBadge.textContent}`);

  await page.confirmTuning();
  assert.equal(page.spectrumCalls().length, 1, "queued Sweep FM read starts once tuning confirms");
  assert.deepEqual(page.rdsCalls(), []);
});

test("a wrong-centre spectrum reply is rejected without painting or labelling live", async () => {
  const page = makeRdsLessonPage(NONDEFAULT_FM_HZ);
  page.toggle.click();
  await page.confirmTuning();

  const wrongIsm = page.spectrumCalls()[0];
  assert.ok(wrongIsm, "expected initial spectrum poll after tuning confirmed");
  wrongIsm.answer(200, {
    available: true,
    center: 433_920_000,
    freq_low: 432_920_000,
    freq_high: 434_920_000,
    bin_size: 25_000,
    stale: null,
    rows: [{ ts: "ism-1", freq_low: 432_920_000, freq_high: 434_920_000, freq_step: 25_000,
             dbm: [-88, -32, -88] }],
  });
  await settled();

  assert.equal(page.draws.length, 0, "wrong-centre ISM reply must not paint");
  assert.ok(!/live/i.test(page.wfBadge.textContent) && !page.wfBadge.className.includes("badge--live"),
    `wrong-centre reply must not label waterfall live: ${page.wfBadge.textContent}`);
  assert.match(page.dial.textContent, /107\.9/, "wrong-centre reply must not overwrite the FM dial");

  await page.advance(1000);
  const wrongFmBand = page.spectrumCalls()[1];
  assert.ok(wrongFmBand, "panel retries spectrum after rejecting wrong centre");
  wrongFmBand.answer(200, {
    available: true,
    center: 98_000_000,
    freq_low: 88_000_000,
    freq_high: 108_000_000,
    bin_size: 125_000,
    stale: null,
    rows: [{ ts: "fm-full-1", freq_low: 88_000_000, freq_high: 108_000_000, freq_step: 125_000,
             dbm: [-88, -40, -88] }],
  });
  await settled();

  assert.equal(page.draws.length, 0, "full-band FM reply off the requested channel must not paint");
  assert.ok(!/live/i.test(page.wfBadge.textContent) && !page.wfBadge.className.includes("badge--live"),
    `off-channel FM reply must not label waterfall live: ${page.wfBadge.textContent}`);
  assert.match(page.dial.textContent, /107\.9/);

  await page.advance(1000);
  const rightFm = page.spectrumCalls()[2];
  assert.ok(rightFm, "panel polls again until the requested FM channel arrives");
  rightFm.answer(200, {
    available: true,
    center: NONDEFAULT_FM_HZ,
    freq_low: NONDEFAULT_FM_HZ - 200_000,
    freq_high: NONDEFAULT_FM_HZ + 200_000,
    bin_size: 25_000,
    stale: null,
    rows: [{ ts: "fm-1079-1", freq_low: NONDEFAULT_FM_HZ - 200_000,
             freq_high: NONDEFAULT_FM_HZ + 200_000, freq_step: 25_000,
             dbm: [-88, -36, -88] }],
  });
  await settled();

  assert.ok(page.draws.length > 0, "confirmed FM channel reply paints the waterfall");
  assert.ok(/live/i.test(page.wfBadge.textContent) && page.wfBadge.className.includes("badge--live"),
    `confirmed FM channel reply labels waterfall live: ${page.wfBadge.textContent}`);
});

test("a wrong-centre reply leaves all Sweep FM axis labels unchanged", async () => {
  const page = makeRdsLessonPage(NONDEFAULT_FM_HZ);
  page.toggle.click();
  await page.confirmTuning();
  const labels = page.axisLabels();
  assert.deepEqual(labels, ["107.7 MHz", "107.9 MHz", "108.1 MHz"]);

  page.spectrumCalls()[0].answer(200, {
    available: true,
    center: 88_100_000,
    freq_low: 87_900_000,
    freq_high: 88_300_000,
    bin_size: 25_000,
    rows: [],
  });
  await settled();

  assert.deepEqual(page.axisLabels(), labels, "an off-channel reply must not relabel the axis");
});

test("one Sweep FM tap survives the three-second ready window and a tuning 503", async () => {
  const page = makeRdsLessonPage(NONDEFAULT_FM_HZ);
  page.toggle.click();
  await page.advance(2999);
  assert.equal(page.toggle.getAttribute("data-mode"), "sweep", "the tap stays queued");
  assert.equal(page.spectrumCalls().length, 0, "no spectrum request before the ready deadline");
  assert.equal(page.draws.length, 0);
  assert.ok(!page.wfBadge.className.includes("badge--live"));

  await page.advance(1);
  assert.equal(page.spectrumCalls().length, 1, "the ready deadline starts the queued poll");
  page.spectrumCalls()[0].answer(503, {
    available: false, cause: "unavailable", reason: "tuning the radios for this lesson", rows: [],
  });
  await settled();
  assert.equal(page.toggle.getAttribute("data-mode"), "sweep", "503 must retain the selected mode");
  assert.equal(page.draws.length, 0, "503 must not paint any sweep rows");
  assert.ok(!page.wfBadge.className.includes("badge--live"));
  assert.match(page.wfBadge.title, /tuning the radios/);

  await page.confirmTuning();
  await page.advance(5000);
  assert.equal(page.spectrumCalls().length, 2, "the same tap retries after the restore finishes");
  assert.deepEqual(page.rdsCalls(), [], "recovery does not fall back to RDS");
  const low = NONDEFAULT_FM_HZ - 25_000;
  const high = NONDEFAULT_FM_HZ + 25_000;
  page.spectrumCalls()[1].answer(200, {
    available: true,
    center: NONDEFAULT_FM_HZ,
    freq_low: low,
    freq_high: high,
    bin_size: 25_000,
    stale: null,
    rows: [{ ts: "first-fm-row", freq_low: low, freq_high: high, freq_step: 25_000,
             dbm: [-88, -36, -88] }],
  });
  await settled();

  assert.match(page.dial.textContent, /107\.9/);
  assert.ok(page.draws.length > 0, "the requested station paints without another tap");
  assert.match(page.wfBadge.textContent, /live/i);
  assert.ok(page.wfBadge.className.includes("badge--live"));
});
