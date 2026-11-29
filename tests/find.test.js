// ABOUTME: Tests sigint101/static/find.js pure helpers (marks, countdown clock) and polling race
// ABOUTME: isolation so a pre-Start poll answer never overwrites the Start response.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const find = require("../sigint101/static/find.js");

test("markFor gives each of the four states a distinct word and class", () => {
  const states = ["idle", "active", "passed", "expired"];
  const marks = states.map((s) => find.markFor(s));
  const words = new Set(marks.map((m) => m.word));
  const classes = new Set(marks.map((m) => m.cls));

  assert.equal(words.size, 4);
  assert.equal(classes.size, 4);
  assert.equal(find.markFor("idle").word, "READY");
  assert.equal(find.markFor("active").word, "HUNTING");
  assert.equal(find.markFor("passed").word, "FOUND");
  assert.equal(find.markFor("expired").word, "TIME UP");
});

test("clock formats mm:ss and clamps negative or non-finite values to 00:00", () => {
  assert.equal(find.clock(900), "15:00");
  assert.equal(find.clock(65), "01:05");
  assert.equal(find.clock(59.9), "00:59");
  assert.equal(find.clock(0), "00:00");
  assert.equal(find.clock(-12), "00:00");
  assert.equal(find.clock(NaN), "00:00");
  assert.equal(find.clock(null), "00:00");
});

test("a poll answer sent before Start is dropped once Start has fired", async () => {
  const markEl = { textContent: "READY", className: "find-mark find-mark--idle" };
  const clockEl = { textContent: "00:00", hidden: false };
  const startBtn = {
    textContent: "Start",
    listeners: {},
    addEventListener(type, fn) {
      this.listeners[type] = fn;
    },
  };
  const evidenceEl = { textContent: "" };
  const screenEl = {
    dataset: { unitId: "4" },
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

  let resolveStalePoll;
  let resolveStartPost;
  const fetches = [];
  const timers = [];

  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      querySelector: (sel) => (sel === "[data-find-screen]" ? screenEl : null),
      querySelectorAll: (sel) => (sel === "[data-find-tile]" ? [] : []),
    },
    window: {},
    setTimeout: (fn) => {
      timers.push(fn);
      return timers.length;
    },
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: (url, init) => {
      const method = (init && init.method) || "GET";
      fetches.push({ url, method });
      if (method === "GET") {
        return new Promise((resolve) => {
          resolveStalePoll = resolve;
        });
      }
      return new Promise((resolve) => {
        resolveStartPost = resolve;
      });
    },
  });

  const settle = () => new Promise((r) => setImmediate(r));

  // Initial GET poll is in flight.
  assert.equal(fetches.length, 1);
  assert.equal(fetches[0].method, "GET");

  // Learner taps Start before the initial GET poll resolves.
  startBtn.listeners.click();
  assert.equal(fetches.length, 2);
  assert.equal(fetches[1].method, "POST");
  assert.equal(fetches[1].url, "/api/challenges/4/start");

  // Start POST resolves first with HUNTING (active, 900 s).
  resolveStartPost({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      state: "active",
      remaining_s: 900,
      window_s: 900,
      started_at: 1000,
      reason: null,
      latest_pass: null,
      passes: 0,
      error: null,
    }),
  });
  await settle();
  assert.equal(markEl.textContent, "HUNTING");
  assert.equal(clockEl.textContent, "15:00");
  assert.equal(startBtn.textContent, "Restart");

  // Now the stale pre-Start GET poll resolves with idle/READY — MUST be ignored!
  resolveStalePoll({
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
  });
  await settle();
  assert.equal(markEl.textContent, "HUNTING");
  assert.equal(clockEl.textContent, "15:00");
  assert.equal(startBtn.textContent, "Restart");
});

test("Start renders JSON error reason from a 500 response on the screen", async () => {
  const markEl = { textContent: "READY", className: "find-mark find-mark--idle" };
  const clockEl = { textContent: "00:00", hidden: false };
  const startBtn = {
    textContent: "Start",
    listeners: {},
    addEventListener(type, fn) {
      this.listeners[type] = fn;
    },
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
    fetch: async (_url, init) => {
      if (init && init.method === "POST") {
        return {
          ok: false,
          status: 500,
          json: async () => ({
            unit_id: 4,
            state: "idle",
            remaining_s: 0,
            error: "the live find could not be started: database is locked",
          }),
        };
      }
      return new Promise(() => {});
    },
  });

  startBtn.listeners.click();
  await new Promise((r) => setImmediate(r));
  assert.equal(
    evidenceEl.textContent,
    "the live find could not be started: database is locked"
  );
});

test("unreadable state renders UNREADABLE from markFor and 503 poll without resetting to READY", async () => {
  const mark = find.markFor("unreadable");
  assert.equal(mark.word, "UNREADABLE");
  assert.equal(mark.cls, "find-mark find-mark--unreadable");
  assert.equal(find.startLabel("unreadable"), "Unavailable");

  const markEl = { textContent: "FOUND", className: "find-mark find-mark--passed" };
  const clockEl = { textContent: "00:00", hidden: false };
  const startBtn = {
    textContent: "Try again",
    disabled: false,
    addEventListener() {},
  };
  const evidenceEl = { textContent: "Found: LoRa" };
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
      ok: false,
      status: 503,
      json: async () => ({
        unit_id: 4,
        state: "unreadable",
        remaining_s: 0,
        passes: null,
        error: "the live find state could not be read: progress store quarantined",
      }),
    }),
  });

  await new Promise((r) => setImmediate(r));
  assert.equal(markEl.textContent, "UNREADABLE");
  assert.equal(markEl.className, "find-mark find-mark--unreadable");
  assert.equal(startBtn.textContent, "Unavailable");
  assert.equal(startBtn.disabled, true);
  assert.equal(
    evidenceEl.textContent,
    "the live find state could not be read: progress store quarantined"
  );
});

test("bench mode renders decoded showField before chips enable, sends exact payload, keeps chips unlocked on wrong tap, shows PRACTICE + save_warning, and drops stale polls", async () => {
  const decodeMod = require("../sigint101/static/decode.js");
  const fixtureLine = readFileSync(
    require.resolve("../tests/fixtures/rtl_433/acurite-tower-repeats.txt"),
    "utf8",
  ).trim().split("\n")[0];
  const raw = JSON.parse(fixtureLine.slice(fixtureLine.indexOf("{")));
  const decodedRow = {
    ts: raw.time,
    model: raw.model,
    mod: raw.mod,
    freq_hz: Math.round(raw.freq * 1e6),
    freq2_hz: null,
    snr_db: raw.snr,
    readings: {
      id: raw.id,
      channel: raw.channel,
      temperature_C: raw.temperature_C,
      humidity: raw.humidity,
    },
  };

  const makeEl = (tag) => ({
    tag,
    className: "",
    textContent: "",
    hidden: false,
    disabled: false,
    children: [],
    listeners: {},
    attrs: {},
    appendChild(child) {
      this.children.push(child);
    },
    replaceChildren() {
      this.children = [];
    },
    addEventListener(type, fn) {
      this.listeners[type] = fn;
    },
    getAttribute(name) {
      return this.attrs[name] || null;
    },
  });

  const markEl = makeEl("span");
  const runBtn = makeEl("button");
  const listEl = makeEl("ul");
  const emptyEl = makeEl("p");
  const evidenceEl = makeEl("p");
  const replayMark = {
    content: {
      cloneNode: () => ({
        className: "logbook-mark logbook-mark--replay",
        textContent: "REPLAY",
      }),
    },
  };
  const choices = ["id-12345", "id-24680", "id-54321"].map((cid) => {
    const btn = makeEl("button");
    btn.disabled = true;
    btn.attrs["data-bench-choice"] = cid;
    return btn;
  });

  // Track order: decoded value must already be painted inside listEl when any chip unlocks.
  let valueVisibleBeforeUnlock = false;
  choices.forEach((btn) => {
    let disabledState = true;
    Object.defineProperty(btn, "disabled", {
      get() {
        return disabledState;
      },
      set(val) {
        if (val === false && disabledState === true) {
          const allText = listEl.children
            .map((li) => li.children.map((c) => c.textContent).join(" "))
            .join("\n");
          valueVisibleBeforeUnlock = allText.includes("id: 12345");
        }
        disabledState = val;
      },
    });
  });

  const benchScreen = {
    attrs: { "data-unit-id": "4", "data-display-field": "id" },
    getAttribute(name) {
      return this.attrs[name] || null;
    },
    querySelector(sel) {
      return {
        "[data-bench-mark]": markEl,
        "[data-bench-run]": runBtn,
        "[data-bench-list]": listEl,
        "[data-bench-empty]": emptyEl,
        "[data-bench-evidence]": evidenceEl,
        "[data-replay-mark]": replayMark,
      }[sel] || null;
    },
    querySelectorAll(sel) {
      return sel === "[data-bench-choice]" ? choices : [];
    },
  };

  const pending = [];
  const fetches = [];
  const timers = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      createElement: makeEl,
      querySelector: (sel) => (sel === "[data-bench-screen]" ? benchScreen : null),
      querySelectorAll: () => [],
    },
    window: { DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings } },
    DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings },
    setTimeout: (fn) => {
      timers.push(fn);
      return timers.length;
    },
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: (url, init) => {
      const method = (init && init.method) || "GET";
      const entry = { url, method, body: init && init.body ? JSON.parse(init.body) : null };
      fetches.push(entry);
      return new Promise((resolve) => {
        pending.push({ ...entry, resolve });
      });
    },
  });

  const settle = () => new Promise((r) => setImmediate(r));
  const take = (path, method = "GET") => {
    const idx = pending.findIndex((p) => p.url === path && p.method === method);
    assert.ok(idx >= 0, `missing ${method} ${path}`);
    return pending.splice(idx, 1)[0];
  };

  // Initial GET poll stays in flight while learner taps Run clip.
  const staleGet = take("/api/challenges/4/bench", "GET");
  runBtn.listeners.click();
  const startReq = take("/api/challenges/4/bench/start", "POST");

  const attempt = {
    attempt_id: "att-1",
    run_id: "run-1",
    started_at: 1000.5,
    window_s: 900,
    tries: 0,
    passed: false,
  };
  startReq.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      mode: "bench",
      state: "finished",
      display_field: "id",
      clip_available: true,
      clip_stale: false,
      can_answer: true,
      attempt,
      decodes: [decodedRow],
      passed_ever: false,
      pass_count: 0,
      latest_pass: null,
      practice_badge: null,
      evidence: "",
      error: null,
      save_warning: null,
    }),
  });
  await settle();

  assert.equal(valueVisibleBeforeUnlock, true, "id: 12345 must be visible before chips unlock");
  assert.equal(choices.every((c) => c.disabled === false), true);
  assert.equal(emptyEl.hidden, true);

  // Stale pre-Start GET resolves with idle & empty rows — MUST be dropped!
  staleGet.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      mode: "bench",
      state: "idle",
      display_field: "id",
      clip_available: true,
      clip_stale: false,
      can_answer: false,
      attempt: null,
      decodes: [],
      passed_ever: false,
      pass_count: 0,
      latest_pass: null,
      practice_badge: null,
      evidence: "",
      error: null,
      save_warning: null,
    }),
  });
  await settle();
  assert.equal(choices.every((c) => c.disabled === false), true, "stale poll disabled chips");
  assert.equal(listEl.children.length, 1, "stale poll cleared decoded rows");

  // Tap wrong choice -> sends exact { choice, attempt_id, run_id, started_at } and keeps chips unlocked.
  choices[1].listeners.click();
  const wrongReq = take("/api/challenges/4/bench/answer", "POST");
  assert.deepEqual(wrongReq.body, {
    choice: "id-24680",
    attempt_id: "att-1",
    run_id: "run-1",
    started_at: 1000.5,
  });
  wrongReq.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      mode: "bench",
      state: "finished",
      display_field: "id",
      clip_available: true,
      clip_stale: false,
      can_answer: true,
      attempt: { ...attempt, tries: 1 },
      decodes: [decodedRow],
      passed_ever: false,
      pass_count: 0,
      latest_pass: null,
      practice_badge: null,
      evidence: "Not quite — check the decoded row and try again.",
      error: null,
      save_warning: null,
    }),
  });
  await settle();
  assert.equal(choices.every((c) => c.disabled === false), true, "wrong tap must not lock chips");
  assert.match(evidenceEl.textContent, /Not quite/);

  // Tap right choice -> saved pass with save_warning displays PRACTICE + save_warning!
  choices[0].listeners.click();
  const rightReq = take("/api/challenges/4/bench/answer", "POST");
  assert.deepEqual(rightReq.body, {
    choice: "id-12345",
    attempt_id: "att-1",
    run_id: "run-1",
    started_at: 1000.5,
  });
  rightReq.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      mode: "bench",
      state: "passed",
      display_field: "id",
      clip_available: true,
      clip_stale: false,
      can_answer: false,
      attempt: { ...attempt, tries: 2, passed: true },
      decodes: [decodedRow],
      passed_ever: true,
      pass_count: 1,
      latest_pass: { tries: 2, passed_at: 1010.0 },
      practice_badge: "PRACTICE",
      evidence: "Practice passed in 2 tries",
      error: null,
      save_warning: "Practice saved, but the event log could not be written.",
    }),
  });
  await settle();
  assert.equal(markEl.textContent, "PRACTICE");
  assert.match(markEl.className, /bench-mark--passed/);
  assert.equal(evidenceEl.textContent, "Practice saved, but the event log could not be written.");
  assert.equal(choices.every((c) => c.disabled === true), true);

  // A subsequent GET poll for the same passed attempt (where save_warning is null) must keep
  // showing the save_warning until the learner starts a fresh clip run.
  assert.equal(timers.length > 0, true);
  timers.pop()();
  const afterPassPoll = take("/api/challenges/4/bench", "GET");
  afterPassPoll.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      unit_id: 4,
      mode: "bench",
      state: "passed",
      display_field: "id",
      clip_available: true,
      clip_stale: false,
      can_answer: false,
      attempt: { ...attempt, tries: 2, passed: true },
      decodes: [decodedRow],
      passed_ever: true,
      pass_count: 1,
      latest_pass: { tries: 2, passed_at: 1010.0 },
      practice_badge: "PRACTICE",
      evidence: "Practice passed in 2 tries",
      error: null,
      save_warning: null,
    }),
  });
  await settle();
  assert.equal(
    evidenceEl.textContent,
    "Practice saved, but the event log could not be written.",
    "subsequent GET poll must not wipe save_warning on the same attempt",
  );
});
