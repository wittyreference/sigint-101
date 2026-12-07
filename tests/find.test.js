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

test("F1: bench mode identifies the eligible row by model and choice value, scrolls it into the 94 px viewport before unlocking chips, and ignores distractors", async () => {
  const decodeMod = require("../sigint101/static/decode.js");
  const distractor1 = {
    ts: "2026-11-02 07:58:28",
    model: "Other-Sensor",
    mod: "ASK",
    freq_hz: 433_920_000,
    freq2_hz: null,
    snr_db: 12.0,
    readings: { id: 99999, temperature_C: 19.5, humidity: 50 },
  };
  const distractor2 = {
    ts: "2026-11-02 07:58:30",
    model: "Other-Sensor-2",
    mod: "ASK",
    freq_hz: 433_920_000,
    freq2_hz: null,
    snr_db: 14.0,
    readings: { id: 12345, temperature_C: 20.0, humidity: 55 },
  };
  const matchRow = {
    ts: "2026-11-02 07:58:35",
    model: "Acurite-Tower",
    mod: "ASK",
    freq_hz: 433_952_000,
    freq2_hz: null,
    snr_db: 30.8,
    readings: { id: 12345, channel: "A", temperature_C: 16.0, humidity: 42 },
  };

  // Virtual 94 px scroll viewport where each <li> is 44 px tall.
  const ROW_H = 44;
  const BOX_TOP = 200;
  const BOX_H = 94;
  let allowScroll = true;
  const scrollBox = {
    _scrollTop: 0,
    get scrollTop() {
      return this._scrollTop;
    },
    set scrollTop(v) {
      if (allowScroll) this._scrollTop = Math.max(0, Number(v) || 0);
    },
    getBoundingClientRect() {
      return { top: BOX_TOP, bottom: BOX_TOP + BOX_H, height: BOX_H, left: 0, right: 760 };
    },
  };

  const makeEl = (tag) => {
    const node = {
      tag,
      className: "",
      textContent: "",
      hidden: false,
      disabled: false,
      children: [],
      listeners: {},
      attrs: {},
      parentElement: null,
      appendChild(child) {
        child.parentElement = this;
        this.children.push(child);
      },
      replaceChildren() {
        this.children = [];
      },
      addEventListener(type, fn) {
        this.listeners[type] = fn;
      },
      getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
      },
      setAttribute(name, val) {
        this.attrs[name] = String(val);
      },
      closest(sel) {
        if (sel === ".bench-replay__list") return scrollBox;
        return null;
      },
      querySelector(sel) {
        if (sel === ".decoder__read") {
          return this.children.find((c) => c.className === "decoder__read") || null;
        }
        return null;
      },
      getBoundingClientRect() {
        if (this.tag === "li" && this.parentElement) {
          const idx = this.parentElement.children.indexOf(this);
          const top = BOX_TOP + idx * ROW_H - scrollBox.scrollTop;
          return { top, bottom: top + ROW_H, height: ROW_H, left: 0, right: 760 };
        }
        return { top: 0, bottom: 20, height: 20, left: 0, right: 200 };
      },
    };
    return node;
  };

  const markEl = makeEl("span");
  const clipEl = makeEl("span");
  const runBtn = makeEl("button");
  const listEl = makeEl("ul");
  listEl.parentElement = scrollBox;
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
  const choices = [
    { id: "id-12345", label: "12345" },
    { id: "id-24680", label: "24680" },
    { id: "id-54321", label: "54321" },
  ].map(({ id, label }) => {
    const btn = makeEl("button");
    btn.disabled = true;
    btn.textContent = label;
    btn.attrs["data-bench-choice"] = id;
    return btn;
  });

  let matchedInViewAtFirstUnlock = false;
  let scrollTopAtFirstUnlock = 0;
  choices.forEach((btn) => {
    let disabledState = true;
    Object.defineProperty(btn, "disabled", {
      get() {
        return disabledState;
      },
      set(val) {
        if (val === false && disabledState === true) {
          const matched = listEl.children.find((li) => li.getAttribute("data-bench-match") === "1");
          if (matched) {
            const mr = matched.getBoundingClientRect();
            const br = scrollBox.getBoundingClientRect();
            matchedInViewAtFirstUnlock = mr.top >= br.top - 1 && mr.bottom <= br.bottom + 1;
            scrollTopAtFirstUnlock = scrollBox.scrollTop;
          }
        }
        disabledState = val;
      },
    });
  });

  const benchScreen = {
    attrs: {
      "data-unit-id": "4",
      "data-display-field": "id",
      "data-match-model": "Acurite-Tower",
    },
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
    },
    querySelector(sel) {
      return {
        "[data-bench-mark]": markEl,
        "[data-bench-clip]": clipEl,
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
  const activeTimers = new Map();
  let nextTimerId = 1;
  const fireTimer = () => {
    const entries = [...activeTimers.entries()];
    assert.ok(entries.length > 0, "expected a scheduled poll timer");
    const [id, fn] = entries[entries.length - 1];
    activeTimers.delete(id);
    fn();
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      createElement: makeEl,
      querySelector: (sel) => (sel === "[data-bench-screen]" ? benchScreen : null),
      querySelectorAll: () => [],
    },
    window: { DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings } },
    DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings },
    setTimeout: (fn) => {
      const id = nextTimerId++;
      activeTimers.set(id, fn);
      return id;
    },
    clearTimeout: (id) => {
      activeTimers.delete(id);
    },
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: (url, init) => {
      const method = (init && init.method) || "GET";
      return new Promise((resolve, reject) => pending.push({ url, method, resolve, reject }));
    },
  });

  const settle = () => new Promise((r) => setImmediate(r));
  const attempt = {
    attempt_id: "att-f1",
    run_id: "run-f1",
    started_at: 1000.0,
    window_s: 900,
    tries: 0,
    passed: false,
  };
  const bodyFor = (decodes, overrides = {}) => ({
    unit_id: 4,
    mode: "bench",
    state: "finished",
    display_field: "id",
    choices: [
      { id: "id-12345", label: "12345" },
      { id: "id-24680", label: "24680" },
      { id: "id-54321", label: "54321" },
    ],
    clip_available: true,
    clip_stale: false,
    can_answer: true,
    attempt,
    decodes,
    passed_ever: false,
    pass_count: 0,
    latest_pass: null,
    practice_badge: null,
    evidence: "",
    error: null,
    save_warning: null,
    ...overrides,
  });

  // 1. Distractors alone (even one whose readings.id is 12345 under a different model) MUST NOT unlock chips.
  pending.shift().resolve({ ok: true, status: 200, json: async () => bodyFor([distractor1, distractor2]) });
  await settle();
  assert.equal(choices.every((c) => c.disabled === true), true, "distractors alone must not unlock chips");

  // 2. Eligible Acurite-Tower row below 2 distractors (y = 88..132 > 94 px) -> if scrolling cannot
  //    bring it into view, chips MUST remain disabled!
  allowScroll = false;
  fireTimer();
  pending.shift().resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([distractor1, distractor2, matchRow]),
  });
  await settle();
  assert.equal(choices.every((c) => c.disabled === true), true, "offscreen eligible row must not unlock chips");

  // 3. When scrolling works, client scrolls eligible row into the 94 px viewport BEFORE enabling chips!
  allowScroll = true;
  fireTimer();
  pending.shift().resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([distractor1, distractor2, matchRow]),
  });
  await settle();
  assert.equal(matchedInViewAtFirstUnlock, true, "eligible row must be in 94 px viewport before chips unlock");
  assert.ok(scrollTopAtFirstUnlock > 0, "scrollBox must be scrolled before chips unlock");
  assert.equal(choices.every((c) => c.disabled === false), true);

  // 4. F1a: learner scrolls back up to inspect the distractor rows (scrollTop = 0); a subsequent
  //    same-run poll MUST preserve the learner's scroll position and leave the distractors in view
  //    while keeping chips unlocked.
  scrollBox.scrollTop = 0;
  fireTimer();
  pending.shift().resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([distractor1, distractor2, matchRow]),
  });
  await settle();
  assert.equal(scrollBox.scrollTop, 0, "same-run poll must not pull learner away from distractors");
  const d1Rect = listEl.children[0].getBoundingClientRect();
  const boxRect = scrollBox.getBoundingClientRect();
  assert.equal(
    d1Rect.top >= boxRect.top - 1 && d1Rect.bottom <= boxRect.bottom + 1,
    true,
    "first distractor row must remain in view after same-run poll",
  );
  assert.equal(choices.every((c) => c.disabled === false), true, "chips must stay unlocked on same-run poll");

  // 5. C107: still scrolled to the distractor rows (scrollTop = 0), tap Re-run whose POST fails
  //    before reaching the console; the subsequent same-run poll MUST NOT move the decode list.
  runBtn.listeners.click();
  const failedStart = pending.shift();
  assert.equal(failedStart.url, "/api/challenges/4/bench/start");
  assert.equal(failedStart.method, "POST");
  failedStart.reject(new Error("network offline"));
  await settle();
  fireTimer();
  const sameRunPoll = pending.shift();
  assert.equal(sameRunPoll.url, "/api/challenges/4/bench");
  assert.equal(sameRunPoll.method, "GET");
  sameRunPoll.resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([distractor1, distractor2, matchRow]),
  });
  await settle();
  assert.equal(
    scrollBox.scrollTop,
    0,
    "failed Re-run followed by same-run poll must not scroll the decode list back to the match",
  );
  const d1AfterFailedRerun = listEl.children[0].getBoundingClientRect();
  assert.equal(
    d1AfterFailedRerun.top >= boxRect.top - 1 && d1AfterFailedRerun.bottom <= boxRect.bottom + 1,
    true,
    "first distractor row must remain in view after failed Re-run and same-run poll",
  );
  assert.equal(choices.every((c) => c.disabled === false), true, "chips must stay unlocked on same-run poll");
  assert.equal(runBtn.disabled, false, "Re-run button must recover after same-run poll");

  // 6. C107: a genuinely new run (different attempt and run IDs) still resets the reveal key
  //    and scrolls its matching row into the 94 px viewport before the chips enable.
  matchedInViewAtFirstUnlock = false;
  scrollTopAtFirstUnlock = 0;
  const attempt2 = {
    ...attempt,
    attempt_id: "att-f2",
    run_id: "run-f2",
    started_at: 1010.0,
  };
  runBtn.listeners.click();
  const newRunStart = pending.shift();
  assert.equal(newRunStart.url, "/api/challenges/4/bench/start");
  assert.equal(newRunStart.method, "POST");
  newRunStart.resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([], { state: "replaying", can_answer: false, attempt: attempt2 }),
  });
  await settle();
  assert.equal(choices.every((c) => c.disabled === true), true, "chips must disable while new run replays");
  assert.equal(scrollBox.scrollTop, 0, "scroll position starts at distractors before new run decodes");

  fireTimer();
  const newRunPoll = pending.shift();
  assert.equal(newRunPoll.url, "/api/challenges/4/bench");
  assert.equal(newRunPoll.method, "GET");
  newRunPoll.resolve({
    ok: true,
    status: 200,
    json: async () => bodyFor([distractor1, distractor2, matchRow], { attempt: attempt2 }),
  });
  await settle();
  assert.equal(
    matchedInViewAtFirstUnlock,
    true,
    "genuinely new run must reveal its matching row in the 94 px viewport before chips enable",
  );
  assert.ok(scrollTopAtFirstUnlock > 0, "scrollBox must scroll to the new run's match before chips enable");
  assert.equal(choices.every((c) => c.disabled === false), true, "chips must enable after new run reveals match");
});

test("F2: a poll fired while Start or Answer POST is in flight cannot repaint older state after POST settles", async () => {
  const decodeMod = require("../sigint101/static/decode.js");
  const matchRow = {
    ts: "2026-11-02 07:58:35",
    model: "Acurite-Tower",
    mod: "ASK",
    freq_hz: 433_952_000,
    freq2_hz: null,
    snr_db: 30.8,
    readings: { id: 12345, channel: "A", temperature_C: 16.0, humidity: 42 },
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
      return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
    },
    setAttribute(name, val) {
      this.attrs[name] = String(val);
    },
    querySelector(sel) {
      if (sel === ".decoder__read") {
        return this.children.find((c) => c.className === "decoder__read") || null;
      }
      return null;
    },
  });

  const markEl = makeEl("span");
  const clipEl = makeEl("span");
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
  const choices = [
    { id: "id-12345", label: "12345" },
    { id: "id-24680", label: "24680" },
    { id: "id-54321", label: "54321" },
  ].map(({ id, label }) => {
    const btn = makeEl("button");
    btn.disabled = true;
    btn.textContent = label;
    btn.attrs["data-bench-choice"] = id;
    return btn;
  });

  const benchScreen = {
    attrs: {
      "data-unit-id": "4",
      "data-display-field": "id",
      "data-match-model": "Acurite-Tower",
    },
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
    },
    querySelector(sel) {
      return {
        "[data-bench-mark]": markEl,
        "[data-bench-clip]": clipEl,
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
  const activeTimers = new Map();
  let nextTimerId = 1;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      createElement: makeEl,
      querySelector: (sel) => (sel === "[data-bench-screen]" ? benchScreen : null),
      querySelectorAll: () => [],
    },
    window: { DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings } },
    DecodePanel: { renderRow: decodeMod.renderRow, summarizeReadings: decodeMod.summarizeReadings },
    setTimeout: (fn) => {
      const id = nextTimerId++;
      activeTimers.set(id, fn);
      return id;
    },
    clearTimeout: (id) => {
      activeTimers.delete(id);
    },
    setInterval: () => 1,
    clearInterval: () => {},
    fetch: (url, init) => {
      const method = (init && init.method) || "GET";
      return new Promise((resolve) => pending.push({ url, method, resolve }));
    },
  });

  const settle = () => new Promise((r) => setImmediate(r));
  const take = (path, method = "GET") => {
    const idx = pending.findIndex((p) => p.url === path && p.method === method);
    return idx >= 0 ? pending.splice(idx, 1)[0] : null;
  };
  const fireAllTimers = () => {
    const fns = [...activeTimers.values()];
    activeTimers.clear();
    fns.forEach((fn) => fn());
  };

  const base = {
    unit_id: 4,
    mode: "bench",
    display_field: "id",
    choices: [
      { id: "id-12345", label: "12345" },
      { id: "id-24680", label: "24680" },
      { id: "id-54321", label: "54321" },
    ],
    clip_available: true,
    clip_stale: false,
    passed_ever: false,
    pass_count: 0,
    latest_pass: null,
    practice_badge: null,
    evidence: "",
    error: null,
    save_warning: null,
  };
  const attempt1 = {
    attempt_id: "att-1",
    run_id: "run-1",
    started_at: 1000.0,
    window_s: 900,
    tries: 0,
    passed: false,
  };
  const attempt2 = {
    attempt_id: "att-2",
    run_id: "run-2",
    started_at: 1005.0,
    window_s: 900,
    tries: 0,
    passed: false,
  };

  // Initial poll completes cleanly -> schedules next poll timer.
  const initGet = take("/api/challenges/4/bench", "GET");
  assert.ok(initGet);
  initGet.resolve({
    ok: true,
    status: 200,
    json: async () => ({ ...base, state: "idle", can_answer: false, attempt: null, decodes: [] }),
  });
  await settle();

  // Case A: Click Run clip (Start POST in flight), then fire the scheduled poll timer mid-POST.
  const scheduledBeforeStart = [...activeTimers.values()];
  runBtn.listeners.click();
  const startPost = take("/api/challenges/4/bench/start", "POST");
  assert.ok(startPost);
  // Even if the previously queued timer callback runs while Start POST is pending:
  scheduledBeforeStart.forEach((fn) => fn());
  const midStartGet = take("/api/challenges/4/bench", "GET");

  // Resolve Start POST first with decoded rows & attempt1.
  startPost.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      ...base,
      state: "finished",
      can_answer: true,
      attempt: attempt1,
      decodes: [matchRow],
    }),
  });
  await settle();
  assert.equal(choices.every((c) => c.disabled === false), true);

  // If a mid-Start GET was launched, resolving it with older idle state MUST NOT undo Start!
  if (midStartGet) {
    midStartGet.resolve({
      ok: true,
      status: 200,
      json: async () => ({ ...base, state: "idle", can_answer: false, attempt: null, decodes: [] }),
    });
    await settle();
  }
  assert.equal(choices.every((c) => c.disabled === false), true, "mid-Start GET undid Start");
  assert.equal(listEl.children.length, 1, "mid-Start GET cleared decoded row");

  // Case B: Click Answer POST (correct choice -> PRACTICE + save_warning), fire timer mid-POST.
  const scheduledBeforeAnswer = [...activeTimers.values()];
  assert.ok(scheduledBeforeAnswer.length > 0, "polling must resume after Start settles");
  choices[0].listeners.click();
  const ansPost = take("/api/challenges/4/bench/answer", "POST");
  assert.ok(ansPost);
  scheduledBeforeAnswer.forEach((fn) => fn());
  const midAnsGet = take("/api/challenges/4/bench", "GET");

  ansPost.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      ...base,
      state: "passed",
      can_answer: false,
      attempt: { ...attempt1, tries: 1, passed: true },
      decodes: [matchRow],
      passed_ever: true,
      pass_count: 1,
      latest_pass: { tries: 1, passed_at: 1010.0 },
      practice_badge: "PRACTICE",
      evidence: "Practice passed in 1 try",
      save_warning: "Practice saved, but the event log could not be written.",
    }),
  });
  await settle();
  assert.equal(markEl.textContent, "PRACTICE");
  assert.equal(choices.every((c) => c.disabled === true), true);

  // If a mid-Answer GET was launched, resolving it with older READY/answerable state MUST NOT
  // repaint READY or re-enable chips!
  if (midAnsGet) {
    midAnsGet.resolve({
      ok: true,
      status: 200,
      json: async () => ({
        ...base,
        state: "finished",
        can_answer: true,
        attempt: attempt1,
        decodes: [matchRow],
      }),
    });
    await settle();
  }
  assert.equal(markEl.textContent, "PRACTICE", "mid-Answer GET overwrote PRACTICE with READY");
  assert.equal(choices.every((c) => c.disabled === true), true, "mid-Answer GET re-enabled chips");
  assert.equal(evidenceEl.textContent, "Practice saved, but the event log could not be written.");

  // Confirm polling resumes after Answer settles.
  fireAllTimers();
  const resumedGet = take("/api/challenges/4/bench", "GET");
  assert.ok(resumedGet, "polling must resume after Answer settles");
  resumedGet.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      ...base,
      state: "finished",
      can_answer: true,
      attempt: attempt2,
      decodes: [matchRow],
      passed_ever: true,
      pass_count: 1,
    }),
  });
  await settle();
  assert.equal(markEl.textContent, "PRACTICE");
});

test("F5: bench tile and screen keep PRACTICE credit while showing NO CLIP when clip is removed after pass", async () => {
  const decodeMod = require("../sigint101/static/decode.js");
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
      return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
    },
    setAttribute(name, val) {
      this.attrs[name] = String(val);
    },
  });

  const tileMark = makeEl("span");
  const tileClip = makeEl("span");
  tileClip.hidden = true;
  const benchTile = {
    attrs: { "data-unit-id": "4" },
    getAttribute(name) {
      return this.attrs[name] || null;
    },
    querySelector(sel) {
      return { "[data-bench-mark]": tileMark, "[data-bench-clip]": tileClip }[sel] || null;
    },
  };

  const pending = [];
  const timers = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/find.js"), "utf8"), {
    document: {
      createElement: makeEl,
      querySelector: () => null,
      querySelectorAll: (sel) => (sel === "[data-bench-tile]" ? [benchTile] : []),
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
    fetch: (url) => new Promise((resolve) => pending.push({ url, resolve })),
  });
  const settle = () => new Promise((r) => setImmediate(r));

  // Earned PRACTICE + clip removed -> tile keeps PRACTICE AND shows NO CLIP!
  pending.shift().resolve({
    ok: true,
    status: 200,
    json: async () => ({
      state: "passed",
      clip_available: false,
      passed_ever: true,
      practice_badge: "PRACTICE",
    }),
  });
  await settle();
  assert.equal(tileMark.textContent, "PRACTICE");
  assert.equal(tileClip.hidden, false, "remove-after-pass must reveal NO CLIP availability mark");
  assert.equal(tileClip.textContent, "NO CLIP");

  // Fresh missing clip (never passed) -> NO CLIP on primary mark, secondary mark hidden (no duplicate).
  timers.pop()();
  pending.shift().resolve({
    ok: true,
    status: 200,
    json: async () => ({
      state: "idle",
      clip_available: false,
      passed_ever: false,
      practice_badge: null,
    }),
  });
  await settle();
  assert.equal(tileMark.textContent, "NO CLIP");
  assert.equal(tileClip.hidden, true, "fresh NO CLIP must not duplicate NO CLIP badge");
});

test("an unreadable response presents verified evidence separately from current status", () => {
  const line = find.evidenceLine({
    state: "unreadable",
    error: "the live find state could not be read",
    latest_pass: { instrument: "ism", tool: "rtl_433", passed_at: 1010 },
  });
  assert.match(line, /^Found before: ISM · rtl_433/);
  assert.equal(find.markFor("unreadable").word, "UNREADABLE");
});
