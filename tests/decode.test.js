// ABOUTME: Tests rtl_433 row formatting and the live/replay panel's actual browser script.
// ABOUTME: Controls fetch replies so mode changes can be tested with requests still in flight.

const test = require("node:test");
const assert = require("node:assert");
const panel = require("../sigint101/static/decode.js");

test("formatMHz keeps three places so the two FSK tones read apart", () => {
  assert.equal(panel.formatMHz(433_882_000), "433.882");
  assert.equal(panel.formatMHz(433_958_000), "433.958");
});

test("a reading line leads with temperature and humidity when present", () => {
  const line = panel.summarizeReadings({ id: 252, channel: 0, temperature_C: 21.3, humidity: 45 });
  assert.equal(line, "21.3 °C · 45% RH");
});

test("with no temp/humidity it falls back to the device's own fields, minus identity", () => {
  const line = panel.summarizeReadings({ id: 7, channel: "A", code: "efefef", learn: 0 });
  // id and channel are identity, not a reading, so they are dropped.
  assert.ok(line.includes("code efefef"));
  assert.ok(line.includes("learn 0"));
  assert.ok(!line.includes("id "));
  assert.ok(!line.includes("channel"));
});

test("FSK shows both tones, ASK shows one", () => {
  assert.equal(
    panel.toneLabel({ mod: "FSK", freq_hz: 433_882_000, freq2_hz: 433_958_000 }),
    "433.882 / 433.958 MHz");
  assert.equal(
    panel.toneLabel({ mod: "ASK", freq_hz: 433_950_000, freq2_hz: null }),
    "433.950 MHz");
});

const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const turn = () => new Promise(resolve => setImmediate(resolve));
const LIVE = { available: true, decodes: [] };
const LIST = { recordings: [{ stem: "capture", instrument: "ism" }] };
const REPLAYING = { mode: "replay", replay: true, state: "replaying", recording: "capture",
  frequency_hz: 433920000, decodes: [] };

function page(lessonScoped = false) {
  const requests = [];
  const timers = [];
  const classes = new Set();
  const node = () => ({
    children: [], hidden: false, textContent: "",
    appendChild(child) { this.children.push(child); },
    prepend(text) { this.textContent = text + this.textContent; },
    replaceChildren() { this.children = []; },
    addEventListener(type, fn) { this[type] = fn; },
    setAttribute() {},
  });
  const list = node(), empty = node(), badge = node(), key = node();
  const dial = node(), freq = node(), caption = node();
  const next = node();
  const stages = ["demo", "try"].map((stage, i) => ({
    hidden: i !== 0, getAttribute: name => name === "data-stage" ? stage : null,
  }));
  const lesson = { getAttribute: name => name === "data-lesson-id" ? "10" : null,
                   dataset: { lessonId: "10" } };
  const stem = lessonScoped ? "u4-ism-bench" : null;
  key.getAttribute = name => name === "data-replay-stem" ? stem : null;
  key.dataset = stem ? { replayStem: stem } : {};
  if (lessonScoped) {
    key.disabled = true;
    key.textContent = "No recording on this kit yet";
  }
  dial.querySelector = selector => ({
    "[data-replay-freq]": freq, "[data-replay-caption]": caption,
  })[selector];
  const strip = { classList: { toggle(name, on) { on ? classes.add(name) : classes.delete(name); } },
    querySelector: selector => selector === "[data-replay-dial]" ? dial : null };
  key.closest = selector => selector === ".tune" || !lessonScoped ? strip : lesson;
  const mark = { content: { cloneNode: () => ({ textContent: "REPLAY" }) } };
  const visible = { closest: () => lessonScoped ? lesson : null, querySelector: selector => ({
    "[data-decode-list]": list, "[data-decode-empty]": empty, "[data-decode-badge]": badge,
    "[data-replay-mark]": mark,
  })[selector] };
  const codec = require("../sigint101/static/decoder-panel.js");
  const scope = {
    document: {
      querySelector: selector => lessonScoped && [".stage", "[data-lesson-id]"].includes(selector)
        ? lesson : null,
      querySelectorAll: selector => ({
        "[data-decode-panel]": [visible], "[data-replay-toggle]": [key],
        ".stage-panel": stages, "[data-nav='next']": [next],
      })[selector] || [],
      createElement: () => node(),
    },
    DecoderPanel: {
      ...codec,
      showLive(el, body) { el.textContent = codec.liveBadge(body).text; },
      showDown(_panel, el, message, body) {
        const state = codec.downState(body);
        el.textContent = state.badge;
        message.textContent = state.reason;
      },
      showCommand() {},
    },
    fetch(url, init = {}) {
      if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true });
      return new Promise((resolve, reject) => {
        requests.push({ url, method: init.method || "GET", body: init.body, resolve, reject });
      });
    },
    setTimeout(fn) { timers.push(fn); },
    clearTimeout() {},
  };
  scope.window = scope;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/decode.js"), "utf8"), scope);
  if (lessonScoped) {
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"),
                    scope);
  }
  function take(route, method = "GET") {
    const i = requests.findIndex(q => q.url.split("?")[0] === route && q.method === method);
    assert.ok(i >= 0, "missing " + method + " " + route);
    return requests.splice(i, 1)[0];
  }
  async function answer(route, body, method = "GET", ok = true) {
    take(route, method).resolve({ ok, json: async () => body });
    await turn();
  }
  async function ready() {
    await answer("/api/replay/recordings", LIST);
    await answer("/api/replay/ism", { ...REPLAYING, state: "idle" });
  }
  async function start() {
    key.click();
    await answer("/api/replay/recordings", LIST);
    await answer("/api/replay/ism/start", REPLAYING, "POST");
  }
  return { ready, start, answer, take, key, badge, list, empty, classes, timers, requests,
    next, stages };
}

test("a live answer released after Replay cannot paint", async () => {
  const p = page();
  await p.ready();
  const old = p.take("/api/decode");
  await p.start();
  old.resolve({ ok: true, json: async () => LIVE });
  await turn();
  assert.equal(p.badge.textContent, "REPLAY");
  assert.ok(p.classes.has("tune--replay"));
});

test("a replay answer released after Back to live cannot paint", async () => {
  const p = page();
  await p.ready();
  p.take("/api/decode");   // leave the initial live request unanswered
  await p.start();
  p.timers.shift()();
  const old = p.take("/api/replay/ism");
  p.key.click();
  assert.ok(!p.requests.some(q => q.url.startsWith("/api/decode")));
  await p.answer("/api/replay/ism/stop", { ...REPLAYING, state: "stopped" }, "POST");
  await p.answer("/api/decode", LIVE);
  old.resolve({ ok: true, json: async () => REPLAYING });
  await turn();
  assert.equal(p.badge.textContent, "LIVE");
  assert.ok(!p.classes.has("tune--replay"));
});

test("every rendered replay row carries its own REPLAY mark", async () => {
  const p = page();
  await p.ready();
  p.key.click();
  await p.answer("/api/replay/recordings", LIST);
  const row = { model: "Sensor", mod: "ASK", freq_hz: 433920000, readings: {} };
  await p.answer("/api/replay/ism/start", { ...REPLAYING, decodes: [row, row] }, "POST");
  assert.equal(p.list.children.length, 2);
  for (const item of p.list.children) {
    assert.match(item.className, /decoder__item--replay/);
    assert.equal(item.children[0].textContent, "REPLAY");
  }
});

test("a live replaying refusal follows the run started elsewhere", async () => {
  const p = page();
  await p.ready();
  await p.answer("/api/decode", { cause: "replaying", available: false }, "GET", false);
  await p.answer("/api/replay/ism", REPLAYING);
  assert.equal(p.badge.textContent, "REPLAY");
  assert.equal(p.key.textContent, "Back to live");
});

for (const state of ["finished", "idle"]) {
  test("a Replay start already " + state + " keeps checking replay status", async () => {
    const p = page();
    await p.ready();
    p.take("/api/decode");
    p.key.click();
    await p.answer("/api/replay/recordings", LIST);
    await p.answer("/api/replay/ism/start", { ...REPLAYING, state }, "POST");

    assert.equal(p.key.textContent, "Back to live");
    assert.equal(p.timers.length, 1, "the start reply needs a replay status timer");
    p.timers.shift()();
    await p.answer("/api/replay/ism", { ...REPLAYING, state });
    assert.equal(p.timers.length, 1, "the status reply needs another timer");
    p.timers.shift()();
    await p.answer("/api/replay/ism", REPLAYING);
    assert.equal(p.badge.textContent, "REPLAY");
  });
}

test("a refused Back to live keeps checking replay status", async () => {
  const p = page();
  await p.ready();
  p.take("/api/decode");
  await p.start();
  p.timers.shift()();
  const old = p.take("/api/replay/ism");
  p.key.click();
  const reason = "The replay could not be stopped.";
  await p.answer("/api/replay/ism/stop", { ...REPLAYING, state: "error", reason }, "POST", false);

  assert.equal(p.key.textContent, "Back to live");
  assert.equal(p.empty.textContent, reason);
  assert.equal(p.timers.length, 1, "the refused stop needs a replay status timer");
  p.timers.shift()();
  await p.answer("/api/replay/ism", { ...REPLAYING, state: "idle" });
  old.resolve({ ok: true, json: async () => REPLAYING });
  await turn();
  assert.equal(p.timers.length, 1, "only the current poll schedules the next check");
});

for (const stateFirst of [false, true]) {
  test("Back to live keeps the recording with " + (stateFirst ? "state first" : "list first"),
    async () => {
      const p = page();
      const list = () => p.answer("/api/replay/recordings", LIST);
      const state = () => p.answer("/api/replay/ism", REPLAYING);
      await (stateFirst ? state() : list());
      await (stateFirst ? list() : state());
      assert.equal(p.key.textContent, "Back to live");
      p.key.click();
      await p.answer("/api/replay/ism/stop", { ...REPLAYING, state: "stopped" }, "POST");
      await p.answer("/api/decode", LIVE);
      assert.equal(p.key.textContent, "Replay");
      assert.equal(p.key.disabled, false);
    });
}


for (const competing of [false, true]) {
  test("a refused replay start resumes live polling" + (competing ? " during another replay" : ""),
    async () => {
      const p = page();
      await p.ready();
      const old = p.take("/api/decode");
      p.key.click();
      await p.answer("/api/replay/recordings", LIST);
      const reason = competing ? "a replay is running" : "the recording changed since it was listed";
      const row = { model: "Sensor", mod: "ASK", freq_hz: 433920000, readings: {} };
      await p.answer("/api/replay/ism/start", {
        ...REPLAYING, state: competing ? "replaying" : "error", reason, decodes: [row],
      }, "POST", false);
      assert.ok(!p.classes.has("tune--replay"));
      assert.equal(p.key.textContent, "Replay");
      assert.equal(p.list.children.length, 0);
      assert.ok(p.empty.textContent.includes(reason));

      if (competing) {
        await p.answer("/api/decode", { cause: "replaying", available: false,
          reason: "The radio is busy" }, "GET", false);
        assert.ok(!p.classes.has("tune--replay"));
        assert.equal(p.badge.textContent, "UNAVAILABLE");
        assert.ok(p.empty.textContent.includes(reason));
        assert.ok(p.empty.textContent.includes("The radio is busy"));
        p.timers.shift()();
      }
      assert.ok(!p.requests.some(q => q.url.startsWith("/api/replay/ism")));
      await p.answer("/api/decode", { ...LIVE, decodes: [row] });
      old.resolve({ ok: false, json: async () => ({ cause: "replaying" }) });
      await turn();
      assert.equal(p.badge.textContent, "LIVE");
      assert.equal(p.list.children.length, 1);
      assert.ok(!p.list.children[0].className.includes("decoder__item--replay"));
      assert.ok(p.empty.hidden);
      await p.start();
      assert.equal(p.badge.textContent, "REPLAY");
      assert.ok(!p.empty.textContent.includes(reason));
    });
}

test("a successful empty live poll clears the refusal and lets Replay follow another run", async () => {
  const p = page();
  await p.ready();
  p.take("/api/decode");
  p.key.click();
  await p.answer("/api/replay/recordings", LIST);
  const reason = "The recording changed.";
  await p.answer("/api/replay/ism/start", { reason }, "POST", false);
  assert.match(p.empty.textContent, /The recording changed/);

  await p.answer("/api/decode", { available: false, reason: "Radio busy" }, "GET", false);
  assert.match(p.empty.textContent, /The recording changed/);
  p.timers.shift()();
  await p.answer("/api/decode", LIVE);
  assert.equal(p.empty.textContent, "Listening · nothing decoded yet");

  p.timers.shift()();
  await p.answer("/api/decode", { cause: "replaying", available: false }, "GET", false);
  await p.answer("/api/replay/ism", REPLAYING);
  assert.equal(p.badge.textContent, "REPLAY");
  assert.equal(p.key.textContent, "Back to live");
});

for (const recordingList of [false, true]) {
  for (const nonJson of [false, true]) {
    const step = recordingList ? "recording list" : "start POST";
    const failure = nonJson ? "plain-text 502" : "rejected fetch";
    test("Replay returns to live after a " + failure + " on the " + step, async () => {
      const p = page();
      await p.ready();
      p.take("/api/decode");
      p.key.click();
      const list = "/api/replay/recordings";
      if (!recordingList) await p.answer(list, LIST);
      const request = recordingList ? p.take(list) : p.take("/api/replay/ism/start", "POST");
      if (nonJson) {
        request.resolve({ ok: false, status: 502, json: async () => {
          throw new SyntaxError("Bad Gateway");
        } });
      } else {
        request.reject(new TypeError("Failed to fetch"));
      }
      await turn();

      assert.ok(!p.classes.has("tune--replay"));
      assert.equal(p.key.textContent, "Replay");
      assert.equal(p.key.disabled, false);
      assert.match(p.empty.textContent, /Replay start unconfirmed/);
      assert.ok(p.empty.textContent.includes(nonJson ? "HTTP 502" : "Lost contact with the console."));
      assert.ok(!p.requests.some(q => q.method === "POST"));
      await p.answer("/api/decode", LIVE);
      assert.equal(p.badge.textContent, "LIVE");
      p.timers.shift()();
      await p.answer("/api/decode", LIVE);
    });
  }
}

test("a lost Back to live reply resumes checking the replay", async () => {
  const p = page();
  await p.ready();
  p.take("/api/decode");
  await p.start();
  p.timers.shift()(); // Put the old replay status request in flight.
  const old = p.take("/api/replay/ism");
  p.key.click();
  p.take("/api/replay/ism/stop", "POST").reject(new TypeError("Failed to fetch"));
  await turn();

  assert.match(p.empty.textContent, /Lost contact with the console/);
  assert.equal(p.key.textContent, "Back to live");
  assert.equal(p.timers.length, 1);
  p.timers.shift()();
  await p.answer("/api/replay/ism", REPLAYING);
  old.resolve({ ok: true, json: async () => ({ ...REPLAYING, state: "stopped" }) });
  await turn();
  assert.equal(p.badge.textContent, "REPLAY");
});

const catalogue = { recordings: [
  { stem: "fixture", instrument: "ism" },
  { stem: "u4-ism-bench", instrument: "ism" },
] };

async function lessonCatalogue(p, body = catalogue, ok = true) {
  await p.answer("/api/replay/recordings", body, "GET", ok);
  if (p.requests.some(req => req.url === "/api/replay/ism")) {
    await p.answer("/api/replay/ism", { ...REPLAYING, state: "idle" });
  }
}

test("the lesson key says Checking for replay until the catalogue answers", async () => {
  const p = page(true);
  assert.equal(p.key.disabled, true);
  assert.equal(p.key.textContent, "Checking for replay…");
  await lessonCatalogue(p);
  assert.equal(p.key.textContent, "Replay");
  assert.equal(p.key.disabled, false);
});

test("lesson Replay selects its named stem and failure leaves Next usable", async () => {
  const rack = page();
  await rack.ready();
  rack.key.click();
  await rack.answer("/api/replay/recordings", LIST);
  const unscoped = rack.take("/api/replay/ism/start", "POST");
  assert.deepStrictEqual(JSON.parse(unscoped.body), { recording: "capture" });
  unscoped.resolve({ ok: true, json: async () => REPLAYING });

  const p = page(true);
  await lessonCatalogue(p);
  assert.equal(p.key.textContent, "Replay");
  assert.equal(p.key.disabled, false);
  p.key.click();
  if (p.requests.some(req => req.url === "/api/replay/recordings")) {
    await p.answer("/api/replay/recordings", catalogue);
  }
  const start = p.take("/api/replay/ism/start", "POST");
  assert.deepStrictEqual(JSON.parse(start.body), { recording: "u4-ism-bench", lesson_id: 10 });
  start.resolve({ ok: false, status: 503, json: async () => ({
    state: "error", reason: "rtl_433 is unavailable",
  }) });
  await turn();
  assert.ok(!p.classes.has("tune--replay"));
  assert.match(p.empty.textContent, /rtl_433/);
  assert.ok(!p.next.disabled);
  p.next.click({ preventDefault() {} });
  const stage = p.take("/api/stage", "POST");
  assert.equal(stage.body, "stage=try");
  stage.resolve({ ok: true });
  await turn();
  assert.deepStrictEqual(p.stages.map(panel => panel.hidden), [true, false]);
});

test("a catalogue missing the lesson stem never substitutes another recording", async () => {
  const p = page(true);
  await lessonCatalogue(p, { recordings: [catalogue.recordings[0]] });
  assert.equal(p.key.textContent, "No recording on this kit yet");
  assert.equal(p.key.disabled, true);
  p.key.click();
  assert.ok(!p.requests.some(req => req.url === "/api/replay/ism/start"));
});

test("a failed lesson catalogue is unavailable, not missing", async () => {
  const p = page(true);
  await lessonCatalogue(p, { reason: "temporarily unavailable" }, false);
  assert.equal(p.key.textContent, "Replay unavailable");
  assert.equal(p.key.disabled, true);
});

for (const overlap of ["on load", "after a live refusal"]) {
  test("a lesson does not adopt a rack replay " + overlap, async () => {
    const p = page(true);
    const rack = { ...REPLAYING, recording: "u4-ism-bench" };
    if (overlap === "on load") {
      await p.answer("/api/replay/recordings", catalogue);
      if (p.requests.some(req => req.url === "/api/replay/ism")) {
        await p.answer("/api/replay/ism", rack);
      }
    } else {
      await lessonCatalogue(p);
      await p.answer("/api/decode", { cause: "replaying", available: false }, "GET", false);
      if (p.requests.some(req => req.url === "/api/replay/ism")) {
        await p.answer("/api/replay/ism", rack);
      }
    }
    assert.ok(!p.classes.has("tune--replay"));
    assert.notEqual(p.key.textContent, "Back to live");
    assert.notEqual(p.badge.textContent, "REPLAY");
    assert.ok(!p.requests.some(req => req.url === "/api/replay/ism/stop"));
  });
}

test("summarizeReadings and renderRow opt in to showField while default stays byte-identical", () => {
  const fixtureLine = readFileSync(
    require.resolve("../tests/fixtures/rtl_433/acurite-tower-repeats.txt"),
    "utf8",
  ).trim().split("\n")[0];
  const raw = JSON.parse(fixtureLine.slice(fixtureLine.indexOf("{")));
  const readings = {
    id: raw.id,
    channel: raw.channel,
    temperature_C: raw.temperature_C,
    humidity: raw.humidity,
  };
  // Default live ISM summary stays byte-identical (no id/channel).
  assert.equal(panel.summarizeReadings(readings), "16.0 °C · 42% RH");
  // Opt-in showField renders the exact field and value from the real fixture.
  const withId = panel.summarizeReadings(readings, { showField: "id" });
  assert.equal(withId, "id: 12345 · 16.0 °C · 42% RH");

  const makeEl = (tag) => ({
    tag,
    className: "",
    textContent: "",
    children: [],
    appendChild(child) {
      this.children.push(child);
    },
  });
  const doc = { createElement: makeEl };
  const mark = { content: { cloneNode: () => ({ textContent: "REPLAY", className: "logbook-mark logbook-mark--replay" }) } };
  const decode = {
    model: raw.model,
    mod: raw.mod,
    freq_hz: Math.round(raw.freq * 1e6),
    freq2_hz: null,
    readings,
  };
  const liveRow = panel.renderRow(doc, decode, null);
  const liveRead = liveRow.children.find((c) => c.className === "decoder__read");
  assert.equal(liveRead.textContent, "16.0 °C · 42% RH");

  const benchRow = panel.renderRow(doc, decode, mark, { showField: "id" });
  const benchRead = benchRow.children.find((c) => c.className === "decoder__read");
  assert.equal(benchRead.textContent, "id: 12345 · 16.0 °C · 42% RH");
  assert.equal(benchRow.children[0].textContent, "REPLAY");
});

test("lesson Replay stamps the start POST when ActionClock is present", async () => {
  const requests = [];
  const node = () => ({
    children: [], hidden: false, textContent: "",
    appendChild(child) { this.children.push(child); },
    prepend(text) { this.textContent = text + this.textContent; },
    replaceChildren() { this.children = []; },
    addEventListener(type, fn) { this[type] = fn; },
    setAttribute() {},
  });
  const list = node(), empty = node(), badge = node(), key = node();
  const dial = node(), freq = node(), caption = node();
  const lesson = { getAttribute: name => name === "data-lesson-id" ? "10" : null };
  key.getAttribute = name => name === "data-replay-stem" ? "u4-ism-bench" : null;
  dial.querySelector = s => ({ "[data-replay-freq]": freq, "[data-replay-caption]": caption })[s];
  const strip = { classList: { toggle() {} }, querySelector: s => s === "[data-replay-dial]" ? dial : null };
  key.closest = s => s === ".tune" ? strip : lesson;
  const mark = { content: { cloneNode: () => ({ textContent: "REPLAY" }) } };
  const panelEl = { querySelector: s => ({
    "[data-decode-list]": list, "[data-decode-empty]": empty, "[data-decode-badge]": badge,
    "[data-replay-mark]": mark,
  })[s] };
  const codec = require("../sigint101/static/decoder-panel.js");
  const scope = {
    document: {
      querySelector: s => [".stage", "[data-lesson-id]"].includes(s) ? lesson : null,
      querySelectorAll: s => ({ "[data-decode-panel]": [panelEl], "[data-replay-toggle]": [key] })[s] || [],
      createElement: () => node(),
    },
    DecoderPanel: {
      ...codec,
      showLive(el, body) { el.textContent = codec.liveBadge(body).text; },
      showDown(_p, el, msg, body) { const st = codec.downState(body); el.textContent = st.badge; msg.textContent = st.reason; },
      showCommand() {},
    },
    ActionClock: { stamp: () => ({ epoch: "5eed", at: 1234.5 }) },
    fetch(url, init = {}) {
      return new Promise((resolve, reject) => {
        requests.push({ url, method: init.method || "GET", body: init.body, resolve, reject });
      });
    },
    setTimeout() {},
    clearTimeout() {},
  };
  scope.window = scope;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/decode.js"), "utf8"), scope);
  const take = (route, method = "GET") => {
    const idx = requests.findIndex(q => q.url.split("?")[0] === route && q.method === method);
    assert.ok(idx >= 0, "missing " + method + " " + route);
    return requests.splice(idx, 1)[0];
  };
  take("/api/replay/recordings").resolve({ ok: true, json: async () => catalogue });
  await turn();
  key.click();
  take("/api/replay/recordings").resolve({ ok: true, json: async () => catalogue });
  await turn();
  const start = take("/api/replay/ism/start", "POST");
  assert.deepStrictEqual(JSON.parse(start.body), {
    recording: "u4-ism-bench", lesson_id: 10, epoch: "5eed", at: 1234.5,
  });
});

test("lesson Back to live sends its started run_id and never stops a foreign run", async () => {
  const p = page(true);
  await lessonCatalogue(p);
  p.take("/api/decode");
  p.key.click();
  await p.answer("/api/replay/recordings", catalogue);
  const start = p.take("/api/replay/ism/start", "POST");
  start.resolve({ ok: true, json: async () => ({
    ...REPLAYING, recording: "u4-ism-bench", run_id: "run-m10-1",
  }) });
  await turn();
  assert.equal(p.badge.textContent, "REPLAY");
  assert.equal(p.key.textContent, "Back to live");

  // Back to live must target only the run_id this lesson started, never an unscoped {}.
  p.key.click();
  const stop = p.take("/api/replay/ism/stop", "POST");
  assert.deepStrictEqual(JSON.parse(stop.body), { run_id: "run-m10-1" });
  stop.resolve({ ok: true, json: async () => ({ ...REPLAYING, state: "stopped" }) });
  await turn();
  await p.answer("/api/decode", LIVE);
  assert.equal(p.badge.textContent, "LIVE");

  // Start again and simulate a poll returning a different rack stem/run_id: drop back to live
  // without sending an unscoped stop.
  p.key.click();
  await p.answer("/api/replay/recordings", catalogue);
  await p.answer("/api/replay/ism/start", {
    ...REPLAYING, recording: "u4-ism-bench", run_id: "run-m10-2",
  }, "POST");
  while (p.timers.length) p.timers.shift()();
  await p.answer("/api/replay/ism", {
    ...REPLAYING, recording: "capture", run_id: "run-rack-9",
  });
  assert.ok(!p.classes.has("tune--replay"));
  assert.notEqual(p.badge.textContent, "REPLAY");
  assert.notEqual(p.key.textContent, "Back to live");
  assert.ok(!p.requests.some(q => q.url === "/api/replay/ism/stop"));
});

test("a refused lesson stem shows Replay unavailable while absent and rack keep their labels",
  async () => {
    const refusedLesson = page(true);
    await lessonCatalogue(refusedLesson, {
      recordings: [],
      refused: [{ stem: "u4-ism-bench", reason: "the .sigmf-data file is missing" }],
    });
    assert.equal(refusedLesson.key.textContent, "Replay unavailable");
    assert.equal(refusedLesson.key.disabled, true);
    refusedLesson.key.click();
    assert.ok(!refusedLesson.requests.some(req => req.url === "/api/replay/ism/start"));

    const absentLesson = page(true);
    await lessonCatalogue(absentLesson, { recordings: [], refused: [] });
    assert.equal(absentLesson.key.textContent, "No recording on this kit yet");
    assert.equal(absentLesson.key.disabled, true);

    const presentLesson = page(true);
    await lessonCatalogue(presentLesson, {
      recordings: [{ stem: "u4-ism-bench", instrument: "ism" }],
      refused: [],
    });
    assert.equal(presentLesson.key.textContent, "Replay");
    assert.equal(presentLesson.key.disabled, false);

    const rack = page(false);
    await rack.answer("/api/replay/recordings", {
      recordings: [],
      refused: [{ stem: "u4-ism-bench", reason: "the .sigmf-data file is missing" }],
    });
    await rack.answer("/api/replay/ism", { ...REPLAYING, state: "idle" });
    assert.equal(rack.key.textContent, "No recording on this kit yet");
    assert.equal(rack.key.disabled, true);
  });

test("lesson Back to live carries the start entry_token alongside run_id and never sends an unscoped stop",
  async () => {
    const p = page(true);
    await lessonCatalogue(p);
    p.take("/api/decode");
    p.key.click();
    await p.answer("/api/replay/recordings", catalogue);
    const start = p.take("/api/replay/ism/start", "POST");
    start.resolve({ ok: true, json: async () => ({
      ...REPLAYING, recording: "u4-ism-bench", run_id: "run-m10-tok",
      entry_token: "5eed:1:10:1100",
    }) });
    await turn();
    assert.equal(p.badge.textContent, "REPLAY");
    assert.equal(p.key.textContent, "Back to live");

    p.key.click();
    const stop = p.take("/api/replay/ism/stop", "POST");
    assert.deepStrictEqual(JSON.parse(stop.body), {
      run_id: "run-m10-tok", entry_token: "5eed:1:10:1100",
    });
    stop.resolve({ ok: true, json: async () => ({ ...REPLAYING, state: "stopped" }) });
    await turn();
    await p.answer("/api/decode", LIVE);
    assert.equal(p.badge.textContent, "LIVE");
  });
