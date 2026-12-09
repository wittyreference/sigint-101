// ABOUTME: Tests the lesson page's tuning restore (lesson-tuning.js): one POST on load that never
// ABOUTME: blocks the page, panels whose first poll waits for it (or its timeout), and an honest note.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const source = name => readFileSync(require.resolve(`../sigint101/static/${name}.js`), "utf8");

const RACK_HZ = 433_920_000;   // where the rack left the receivers
const HOME_HZ = 315_000_000;   // where the lesson expects them
const TIMEOUT_MS = 3000;       // how long the panels wait for the restore before polling anyway
// The room the rail leaves the note beside "Predict first — it sticks" at 800 px: about
// 14 characters of its 13 px type. Each line the script writes itself must fit there whole.
const RAIL_CHARS = 14;

// The panels whose receivers the restore retunes, each with the poll its first tick sends.
const PANELS = [
  { name: "decode", selector: "[data-decode-panel]", poll: "/api/decode" },
  { name: "aprs", selector: "[data-aprs-panel]", poll: "/api/aprs" },
  { name: "pocsag", selector: "[data-pocsag-panel]", poll: "/api/pocsag" },
  { name: "acars", selector: "[data-acars-panel]", poll: "/api/acars" },
  { name: "rds", selector: "[data-rds-panel]", poll: "/api/rds" },
  { name: "dmr", selector: "[data-dmr-panel]", poll: "/api/dmr" },
  { name: "sstv", selector: "[data-sstv-panel]", poll: "/api/sstv" },
  { name: "waterfall", selector: ".waterfall-wrap", poll: "/api/spectrum" },
];

const settle = () => new Promise(resolve => setImmediate(resolve));
const TEXT = Symbol("a plain-text body");

// An element that answers every lookup the panels make at load with another such element.
function stub() {
  const el = {
    textContent: "", className: "", innerHTML: "", hidden: false, title: "", children: [],
    classList: { contains: () => false, toggle: () => false, add() {}, remove() {} },
    style: {},
    querySelector: () => stub(),
    querySelectorAll: () => [],
    closest: () => null,
    getAttribute: () => null,
    setAttribute() {},
    addEventListener() {},
    appendChild() {},
    getContext: () => ({ fillRect() {}, drawImage() {}, clearRect() {} }),
  };
  return el;
}

// A lesson page in a fresh realm: a fake clock, a console whose retune lands when /api/tuning is
// answered, and the scripts run in page order, each in its own tag. As in a browser, a script that
// throws is reported and the next tag still runs.
// `band` puts a lesson band on the waterfall's canvas, as the lesson page's data-tune-* do.
// `clock` stands in for action-clock.js: the stamp the page puts on the learner's action.
// `gate` is what GET /api/tuning answers: the restore's state and what it waits on.
// A gate state that never answers: a status GET the console holds.
const HOLD = Symbol("held status answer");

function lessonPage({ lessonId = "7", panels = ["decode"], restore = "held", band = null,
                      clock = null, navigation = null,
                      gate = { restoring: true, waiting_on: null } } = {}) {
  let now = 0;
  let seq = 0;
  const timers = [];
  const server = { hz: RACK_HZ };
  const requests = [];
  const errors = [];
  // The note's two lines, the verdict and why, as the lesson page's rail carries them.
  const head = { textContent: "" };
  const why = { textContent: "" };
  // The full reason, shown under the rail when it is too long for the rail's line; a tap on it
  // closes it, and a tap on the rail's note opens it again.
  const full = { hidden: true, listeners: {}, addEventListener(type, fn) { this.listeners[type] = fn; } };
  const fullText = { textContent: "" };
  const note = {
    hidden: true, title: "", listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; },
    querySelector: sel => ({ "[data-lesson-tuning-head]": head,
                             "[data-lesson-tuning-why]": why })[sel] || null,
    get lines() { return [head.textContent, why.textContent]; },
  };
  let answer = null;

  const fetch = (url, opts) => {
    const method = (opts && opts.method) || "GET";
    requests.push({ url, method, hz: server.hz, at: now });
    if (url.startsWith("/api/tuning") && method === "GET") {
      const state = typeof gate === "function" ? gate() : gate;
      if (state === HOLD) return new Promise(() => {});   // an answer that never comes
      return Promise.resolve({ ok: true, status: 200, json: async () => state });
    }
    if (url.startsWith("/api/tuning")) {
      if (restore === "lost") return Promise.reject(new TypeError("Failed to fetch"));
      return new Promise(resolve => {
        answer = (status, body) => {
          if (status === 200) server.hz = HOME_HZ;
          // A body of TEXT stands for a plain-text answer (the render proxy's), which is not JSON.
          const json = body === TEXT ? async () => { throw new SyntaxError("not JSON"); }
                                     : async () => body;
          resolve({ ok: status >= 200 && status < 300, status, json });
        };
      });
    }
    // The ISM panel's replay reads (5a-2): this kit is not replaying and has no recordings, so
    // the panel goes on to its live poll.
    if (url === "/api/replay/ism") {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ state: "idle" }) });
    }
    if (url === "/api/replay/recordings") {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ recordings: [] }) });
    }
    return new Promise(() => {});   // a poll the test never needs answered
  };

  const wanted = new Set(panels.map(name => PANELS.find(p => p.name === name).selector));
  const context = {
    document: {
      currentScript: null,
      querySelector: sel => ({ "[data-lesson-tuning]": note, "[data-lesson-tuning-full]": full,
                               "[data-lesson-tuning-full-text]": fullText })[sel] || null,
      querySelectorAll: sel => {
        if (!wanted.has(sel)) return [];
        if (sel === ".waterfall-wrap") {
          const canvas = stub();
          if (band) canvas.getAttribute = key => ({ "data-tune-low": band.low,
                                                    "data-tune-high": band.high })[key] || null;
          return [{ querySelector: key => (key === "canvas.waterfall" ? canvas : stub()),
                    closest: () => null }];
        }
        return [stub()];
      },
      createElement: () => stub(),
    },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    fetch,
    setTimeout: (fn, ms) => { const id = ++seq; timers.push({ id, at: now + (ms || 0), fn }); return id; },
    clearTimeout: id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); },
    console,
    listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; },
  };
  context.window = context;
  if (clock) {
    const stamp = () => (typeof clock === "function" ? clock() : clock);
    // The opening restore is stamped at the navigation start (Codex D-139 F2); a test that gives
    // a `navigation` stamp sees it there.
    context.ActionClock = { stamp, navigationStamp: () => (navigation || stamp()) };
  }

  const run = (name, attrs = {}) => {
    context.document.currentScript = { getAttribute: key => (key in attrs ? attrs[key] : null) };
    try {
      runInNewContext(source(name), context);
    } catch (err) {
      errors.push(`${name}: ${err.message}`);
    }
    context.document.currentScript = null;
  };

  run("lesson-tuning", { "data-lesson-id": lessonId });
  run("decoder-panel");
  panels.forEach(name => run(name));

  return {
    note, full, fullText, requests, errors, server,
    // The browser shows the page again from its back/forward cache.
    pageshow: async persisted => { context.listeners.pageshow({ persisted }); await settle(); },
    polls: poll => requests.filter(r => r.url.startsWith(poll)),
    answer: async (status, body = {}) => { answer(status, body); await settle(); },
    // Move the fake clock on, firing every timer that falls due, in order.
    advance: async ms => {
      const until = now + ms;
      for (;;) {
        timers.sort((a, b) => a.at - b.at || a.id - b.id);
        const next = timers[0];
        if (!next || next.at > until) break;
        timers.shift();
        now = next.at;
        next.fn();
        await settle();
      }
      now = until;
      await settle();
    },
  };
}

test("a slow restore never blocks the page: the script returns at once and taps keep running", async () => {
  // A real realm with real timers. The console takes 200 ms to answer /api/tuning. A synchronous
  // request is modelled as a browser runs one: the page's only thread waits inside send() until the
  // console answers, and nothing else (a tap, a timer) runs until then.
  const SLOW_MS = 200;
  const events = [];
  class BlockingXHR {
    open(method, url, async) { this.async = async !== false; }
    send() {
      if (this.async) { setTimeout(() => events.push("restore answered"), SLOW_MS); return; }
      const until = Date.now() + SLOW_MS;
      while (Date.now() < until) { /* the page is frozen */ }
      events.push("restore answered");
    }
  }
  const context = {
    document: { currentScript: { getAttribute: key => (key === "data-lesson-id" ? "7" : null) },
                querySelector: () => null },
    XMLHttpRequest: BlockingXHR,
    fetch: () => new Promise(resolve => setTimeout(() => {
      events.push("restore answered");
      resolve({ ok: true, status: 200, json: async () => ({ tuned: true }) });
    }, SLOW_MS)),
    setTimeout, clearTimeout, console,
  };
  context.window = context;

  setTimeout(() => events.push("tap handled"), 0);   // the learner taps as the page loads
  runInNewContext(source("lesson-tuning"), context);
  events.push("script returned");
  await new Promise(resolve => setTimeout(resolve, SLOW_MS + 100));

  assert.deepEqual(events, ["script returned", "tap handled", "restore answered"],
                   "the page must keep handling taps while the console restores the tuning");
});

for (const panel of PANELS) {
  test(`the ${panel.name} panel's first poll waits for the restore and finds the lesson's frequency`,
       async () => {
    const page = lessonPage({ panels: [panel.name] });
    await page.advance(1000);
    assert.deepEqual(page.polls(panel.poll), [],
                     "a panel must not poll while its receiver may still be on the rack's frequency");
    await page.answer(200, { tuned: true, lesson_id: 7 });
    const [first] = page.polls(panel.poll);
    assert.ok(first, "the panel polls once the restore answers, without waiting out the timeout");
    assert.equal(first.hz, HOME_HZ);
    assert.equal(page.note.hidden, true, "a restore that worked leaves nothing to say");
  });
}

test("the page posts its tuning once, as an asynchronous POST naming the lesson", async () => {
  const page = lessonPage({ lessonId: "7", panels: ["decode", "aprs"] });
  const posts = page.requests.filter(r => r.url.startsWith("/api/tuning"));
  assert.deepEqual(posts.map(r => [r.method, r.url]), [["POST", "/api/tuning?lesson_id=7"]]);
  assert.deepEqual(page.errors, []);
});

test("a restore still running at the timeout: the panels poll anyway and the rail says so", async () => {
  const page = lessonPage({ panels: ["decode", "waterfall"] });
  await page.advance(TIMEOUT_MS - 1);
  assert.deepEqual(page.polls("/api/decode"), []);
  assert.equal(page.note.hidden, true);

  await page.advance(1);
  // The panels ask now (the console holds their claims until the restore is done), and the rail
  // says the radios are still being tuned, in words that fit it whole.
  assert.equal(page.polls("/api/decode").length, 1);
  assert.equal(page.polls("/api/spectrum").length, 1);
  assert.equal(page.note.hidden, false);
  const [verdict, reason] = page.note.lines;
  assert.match(verdict, /^tuning/i);
  assert.ok(verdict.length <= RAIL_CHARS, `"${verdict}" does not fit the rail`);
  assert.equal(reason, "");

  await page.answer(200, { tuned: true, lesson_id: 7 });
  assert.equal(page.note.hidden, true, "once the radios are on the lesson's frequencies, the note goes");
  assert.equal(page.polls("/api/decode").length, 1, "a late answer does not start a second poll loop");
});

test("a restore held up by a calibration says the radio is busy measuring, not tuning", async () => {
  // The EM's ruling: past the timeout the rail asks the console's read-only gate state, and a
  // restore waiting on a ppm calibration is shown as that, never as "Tuning…".
  const page = lessonPage({ panels: ["decode"], gate: { restoring: true, waiting_on: "calibration" } });
  await page.advance(TIMEOUT_MS);
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["Radio busy", "measuring ppm"]);
  for (const line of page.note.lines) assert.ok(line.length <= RAIL_CHARS, line);
  assert.deepEqual(page.requests.filter(r => r.method === "GET" && r.url === "/api/tuning")
                     .map(r => r.url), ["/api/tuning"]);
  await page.answer(200, { tuned: true, lesson_id: 7 });
  assert.equal(page.note.hidden, true);
});

test("the rail keeps the waiting reason current until the restore answers", async () => {
  // Codex D-139 F4: the rail read the gate's state once, so it still said "measuring ppm" after
  // the calibration had ended and the restore was tuning. It now asks again while the restore is
  // pending, and stops once it answers.
  let state = { restoring: true, waiting_on: "calibration" };
  const page = lessonPage({ panels: ["decode"], gate: () => state });
  await page.advance(TIMEOUT_MS);
  assert.deepEqual(page.note.lines, ["Radio busy", "measuring ppm"]);
  state = { restoring: true, waiting_on: null };          // the calibration ends
  await page.advance(1000);
  assert.deepEqual(page.note.lines, ["Tuning…", ""]);
  await page.answer(200, { tuned: true, lesson_id: 7 });
  assert.equal(page.note.hidden, true);
  const asked = page.requests.filter(r => r.method === "GET").length;
  await page.advance(5000);
  assert.equal(page.requests.filter(r => r.method === "GET").length, asked,
               "the rail kept asking after the restore answered");
});

test("the opening restore is stamped at the navigation start, a bfcache show stamped afresh", async () => {
  // Codex D-139 F2.
  let at = 3000;
  const page = lessonPage({ panels: ["decode"], navigation: { epoch: "5eed", at: 994 },
                            clock: () => ({ epoch: "5eed", at }) });
  await page.answer(200, { tuned: true, lesson_id: 7 });
  at = 9000;
  await page.pageshow(true);
  assert.deepEqual(page.requests.filter(r => r.method === "POST").map(r => r.url),
                   ["/api/tuning?lesson_id=7&epoch=5eed&at=994",
                    "/api/tuning?lesson_id=7&epoch=5eed&at=9000"]);
});

test("a restore still tuning past the timeout says so once the console confirms it", async () => {
  const page = lessonPage({ panels: ["decode"], gate: { restoring: true, waiting_on: null } });
  await page.advance(TIMEOUT_MS);
  assert.deepEqual(page.note.lines, ["Tuning…", ""]);
});

test("a refused restore says the radios were not retuned, with the reason, and the panels poll", async () => {
  const page = lessonPage({ panels: ["decode"] });
  await page.answer(503, { detail: "rtl_433 did not stop" });
  assert.equal(page.note.hidden, false);
  // The verdict and the reason each get a line of their own, so neither is cut to make room.
  assert.deepEqual(page.note.lines, ["Not retuned", "rtl_433 did not stop"]);
  const [first] = page.polls("/api/decode");
  assert.ok(first, "a refusal opens the panels at once");
  assert.equal(first.hz, RACK_HZ, "the panel reads where the receiver really is");
});

test("a lost console says the radios were not retuned, and the panels still poll", async () => {
  const page = lessonPage({ panels: ["decode"], restore: "lost" });
  await settle();
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["Not retuned", "no console"]);
  assert.equal(page.polls("/api/decode").length, 1);
});

test("a refusal without a reason of its own still fits the rail, verdict and status", async () => {
  const page = lessonPage({ panels: ["decode"] });
  await page.answer(500, null);
  assert.deepEqual(page.note.lines, ["Not retuned", "error 500"]);
  for (const line of page.note.lines) {
    assert.ok(line.length <= RAIL_CHARS, `"${line}" does not fit the rail`);
  }
});

test("on a lesson page the restore sets the band, so the waterfall posts no band tune of its own",
     async () => {
  // A band tune of the page's own could be refused behind an earlier lesson's stuck restore and
  // leave the sweep off the band in silence; the restore sets it in order, under the same lock.
  const page = lessonPage({ panels: ["waterfall"], band: { low: "432920000", high: "434920000" } });
  await page.answer(200, { tuned: true, lesson_id: 7 });
  assert.deepEqual(page.requests.filter(r => r.url === "/api/tune"), []);
  assert.equal(page.polls("/api/spectrum").length, 1);
});

test("a waterfall with a band and no lesson restore still tunes to the band itself", async () => {
  const page = lessonPage({ lessonId: null, panels: ["waterfall"],
                            band: { low: "432920000", high: "434920000" } });
  await settle();
  const tunes = page.requests.filter(r => r.url === "/api/tune");
  assert.deepEqual(tunes.map(r => r.method), ["POST"]);
});

test("the restore carries the learner's action stamp, so the console orders it by that", () => {
  const page = lessonPage({ clock: { epoch: "5eed", at: 1234.5 } });
  const posts = page.requests.filter(r => r.url.startsWith("/api/tuning"));
  assert.deepEqual(posts.map(r => r.url), ["/api/tuning?lesson_id=7&epoch=5eed&at=1234.5"]);
});

test("a band the console refuses says so with the validator's own reason", async () => {
  const page = lessonPage({ panels: ["decode"] });
  const reason = "the span is narrower than one 125 kHz bin";
  await page.answer(422, { tuned: false, lesson_id: 7, reason });
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["Not retuned", reason]);
});

test("a reason too long for the rail is shown whole under it, closed and reopened by a tap", async () => {
  // Codex D-132 F6: the rail gave the validator's reason 195 of the 410 px it needs, and the
  // ellipsis hid its useful end. A long reason opens whole under the rail, where it wraps.
  const page = lessonPage({ panels: ["decode"] });
  const reason = "span 100000 Hz is narrower than one 125000 Hz bin";
  await page.answer(422, { tuned: false, lesson_id: 7, reason });
  assert.equal(page.full.hidden, false);
  assert.equal(page.fullText.textContent, reason);
  page.full.listeners.click();
  assert.equal(page.full.hidden, true, "a tap on the reason closes it");
  assert.equal(page.note.hidden, false, "the rail still says it was not retuned");
  page.note.listeners.click();
  assert.equal(page.full.hidden, false, "a tap on the rail's note opens it again");
});

test("a reason that fits the rail opens nothing under it", async () => {
  for (const [status, body] of [[503, { reason: "no console" }], [405, TEXT],
                                [200, { tuned: false, skipped: { sweeper: "you retuned" } }]]) {
    const page = lessonPage({ panels: ["decode"] });
    await page.answer(status, body);
    assert.equal(page.note.hidden, false);
    assert.equal(page.full.hidden, true, `${status} opened the reason under the rail`);
  }
});

test("a restore that skipped a receiver for the learner's own tune says so, not done", async () => {
  const page = lessonPage({ panels: ["decode"] });
  await page.answer(200, { tuned: false, lesson_id: 7, skipped: { sweeper: "you retuned" } });
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["Tuning skipped", "you retuned"]);
  for (const line of page.note.lines) assert.ok(line.length <= RAIL_CHARS, line);
});

test("a restore that left an SSTV capture running says so on the rail without blocking", async () => {
  const page = lessonPage({ panels: ["sstv"] });
  await page.answer(200, { tuned: false, lesson_id: 25, skipped: { sstv: "capturing" } });
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["SSTV capturing", "left running"]);
  for (const line of page.note.lines) assert.ok(line.length <= RAIL_CHARS, line);
  assert.equal(page.full.hidden, true, "short rail lines open no overlay over the lesson");
  assert.equal(page.polls("/api/sstv").length, 1, "the lesson still polls without blocking");
});

test("a restore overtaken by a newer lesson says the lesson changed", async () => {
  const page = lessonPage({ panels: ["decode"] });
  await page.answer(200, { tuned: false, lesson_id: 7, skipped: { decoder: "a newer lesson" } });
  assert.deepEqual(page.note.lines, ["Tuning skipped", "lesson changed"]);
});

test("a restore refused as stale says the lesson changed", async () => {
  const page = lessonPage({ panels: ["decode"] });
  await page.answer(409, { tuned: false, lesson_id: 7, stale: true,
                           reason: "a newer lesson was opened" });
  assert.deepEqual(page.note.lines, ["Not retuned", "lesson changed"]);
});

test("under the render proxy the refused restore says so and the panels poll at once", async () => {
  // tools/render/render_proxy.py answers every POST with a plain-text 405, so on a render check
  // the restore never runs. The rail must say so, and no panel may wait out the timeout for it.
  const page = lessonPage({ panels: ["decode", "waterfall"] });
  await page.answer(405, TEXT);
  assert.equal(page.note.hidden, false);
  assert.deepEqual(page.note.lines, ["Not retuned", "error 405"]);
  assert.equal(page.polls("/api/decode").length, 1);
  assert.equal(page.polls("/api/spectrum").length, 1);
});

test("a page shown again from the back/forward cache posts its restore again, stamped now", async () => {
  // Review round 5: Back restored lesson A from the bfcache with no restore at all, so the
  // receivers stayed where lesson B left them. The page's clock still maps the browser's timeline
  // onto the console's (both ran on while it was frozen), so a stamp taken now is current, and
  // the restore is not stale against B's.
  let at = 1000;
  const page = lessonPage({ panels: ["decode"], clock: () => ({ epoch: "5eed", at }) });
  await page.answer(200, { tuned: true, lesson_id: 7 });
  at = 9000;                                   // the learner went to B and came Back
  await page.pageshow(false);                  // an ordinary load posts nothing more
  assert.equal(page.requests.filter(r => r.method === "POST").length, 1);
  await page.pageshow(true);
  const posts = page.requests.filter(r => r.method === "POST").map(r => r.url);
  assert.deepEqual(posts, ["/api/tuning?lesson_id=7&epoch=5eed&at=1000",
                           "/api/tuning?lesson_id=7&epoch=5eed&at=9000"]);
  await page.answer(409, { tuned: false, stale: true, reason: "a newer lesson was opened" });
  assert.deepEqual(page.note.lines, ["Not retuned", "lesson changed"],
                   "the second restore's answer is shown");
});

test("a page that names no lesson posts nothing and its panels poll at once", async () => {
  const page = lessonPage({ lessonId: null, panels: ["decode", "waterfall"] });
  await settle();
  assert.deepEqual(page.requests.filter(r => r.url.startsWith("/api/tuning")), []);
  assert.equal(page.polls("/api/decode").length, 1);
  assert.equal(page.polls("/api/spectrum").length, 1);
});

// --- round 7 (Codex D-146 F2): the rail names only an activity the console has just confirmed --

test("a held status answer stops naming the calibration, and the rail asks again", async () => {
  // Codex D-146 F2, probe 1: one status GET was held after the calibration ended. The rail sent no
  // further request and still said "measuring ppm". Each status request now has a time limit; an
  // unconfirmed status clears the activity, and the rail asks again.
  let state = { restoring: true, waiting_on: "calibration" };
  const page = lessonPage({ panels: ["decode"], gate: () => state });
  await page.advance(TIMEOUT_MS);
  assert.deepEqual(page.note.lines, ["Radio busy", "measuring ppm"]);
  state = HOLD;                                   // the next answer never comes
  await page.advance(1000 + 2000);
  assert.notDeepEqual(page.note.lines, ["Radio busy", "measuring ppm"],
                      "the rail still named a calibration it could no longer confirm");
  assert.ok(!/^tuning/i.test(page.note.lines[0]), "the rail named tuning it had not confirmed");
  assert.equal(page.note.hidden, false, "the rail went quiet while the restore was pending");
  const asked = page.requests.filter(r => r.method === "GET").length;
  state = { restoring: true, waiting_on: null };  // the console answers again: it is tuning
  await page.advance(2000);
  assert.ok(page.requests.filter(r => r.method === "GET").length > asked,
            "the rail stopped asking after one held answer");
  assert.deepEqual(page.note.lines, ["Tuning…", ""]);
});

test("an idle gate with the restore's answer still in flight shows no activity", async () => {
  // Codex D-146 F2, probe 2: the console had finished a refused restore and reported idle while the
  // POST's answer was still on its way, and the rail kept saying "Tuning…".
  const page = lessonPage({ panels: ["decode"], gate: { restoring: false, waiting_on: null } });
  await page.advance(TIMEOUT_MS);
  assert.equal(page.note.hidden, false);
  assert.ok(!/^tuning/i.test(page.note.lines[0]), `the rail said "${page.note.lines[0]}"`);
  assert.notDeepEqual(page.note.lines, ["Radio busy", "measuring ppm"]);
  for (const line of page.note.lines) assert.ok(line.length <= RAIL_CHARS, line);
  await page.advance(2000);
  assert.ok(!/^tuning/i.test(page.note.lines[0]), "a later poll of the idle gate said tuning");
  await page.answer(503, { reason: "rtl_433 did not stop" });
  assert.deepEqual(page.note.lines.slice(0, 1), ["Not retuned"]);
});

test("before the console has confirmed anything, the rail names no activity", async () => {
  const page = lessonPage({ panels: ["decode"], gate: () => HOLD });
  await page.advance(TIMEOUT_MS);
  assert.equal(page.note.hidden, false);
  assert.ok(!/^tuning/i.test(page.note.lines[0]), `the rail said "${page.note.lines[0]}"`);
  assert.notDeepEqual(page.note.lines, ["Radio busy", "measuring ppm"]);
});

test("the ISM panel's replay status read does not wait for the lesson's tuning", async () => {
  // Merging 5a-2 (replay): only the first live poll waits for the restore, because it claims the
  // radio. The replay status read is read-only, so a replay under way shows at once.
  const page = lessonPage({ panels: ["decode"] });
  assert.equal(page.polls("/api/replay/ism").length, 1, "the replay read waited for the tuning");
  assert.equal(page.polls("/api/decode").length, 0, "the live poll did not wait for the tuning");
  await page.answer(200, { tuned: true, lesson_id: 7 });
  assert.equal(page.polls("/api/decode").length, 1);
});

test("persisted pageshow in lesson replay reruns tuning and returns to live after entry readiness",
     async () => {
  let now = 0;
  let seq = 0;
  const timers = [];
  const requests = [];
  const classes = new Set();
  const node = () => ({
    children: [], hidden: false, textContent: "", className: "",
    appendChild(child) { this.children.push(child); },
    prepend(text) { this.textContent = text + this.textContent; },
    replaceChildren() { this.children = []; },
    addEventListener(type, fn) { this[type] = fn; },
    setAttribute() {},
  });
  const list = node(), empty = node(), badge = node(), key = node();
  const dial = node(), freq = node(), caption = node();
  const lessonEl = {
    getAttribute: name => name === "data-lesson-id" ? "10" : null,
    dataset: { lessonId: "10" },
  };
  key.getAttribute = name => name === "data-replay-stem" ? "u4-ism-bench" : null;
  key.disabled = true;
  key.textContent = "Checking for replay…";
  dial.querySelector = sel => ({
    "[data-replay-freq]": freq, "[data-replay-caption]": caption,
  })[sel];
  const strip = {
    classList: { toggle(name, on) { on ? classes.add(name) : classes.delete(name); } },
    querySelector: sel => sel === "[data-replay-dial]" ? dial : null,
  };
  key.closest = sel => sel === ".tune" ? strip : lessonEl;
  const mark = { content: { cloneNode: () => ({ textContent: "REPLAY" }) } };
  const panelEl = {
    closest: sel => ([".stage", "[data-lesson-id]"].includes(sel) ? lessonEl : null),
    querySelector: sel => ({
      "[data-decode-list]": list, "[data-decode-empty]": empty,
      "[data-decode-badge]": badge, "[data-replay-mark]": mark,
    })[sel] || null,
  };

  let tuningAnswer = null;
  const pending = [];
  const fetch = (url, opts = {}) => {
    const method = opts.method || "GET";
    requests.push({ url, method, body: opts.body });
    if (url.startsWith("/api/tuning") && method === "POST") {
      return new Promise(resolve => {
        tuningAnswer = (status, body) => resolve({
          ok: status >= 200 && status < 300, status, json: async () => body,
        });
      });
    }
    return new Promise((resolve, reject) => {
      pending.push({ url, method, body: opts.body, resolve, reject });
    });
  };
  const take = (route, method = "GET") => {
    const idx = pending.findIndex(q => q.url.split("?")[0] === route && q.method === method);
    assert.ok(idx >= 0, `missing ${method} ${route}`);
    return pending.splice(idx, 1)[0];
  };
  const answerReq = async (route, body, method = "GET", ok = true) => {
    take(route, method).resolve({ ok, status: ok ? 200 : 503, json: async () => body });
    await settle();
  };

  const listeners = new Map();
  const context = {
    document: {
      currentScript: null,
      querySelector: sel => ([".stage", "[data-lesson-id]"].includes(sel) ? lessonEl : null),
      querySelectorAll: sel => ({
        "[data-decode-panel]": [panelEl],
        "[data-replay-toggle]": [key],
      })[sel] || [],
      createElement: () => node(),
    },
    fetch,
    setTimeout: (fn, ms) => { const id = ++seq; timers.push({ id, at: now + (ms || 0), fn }); return id; },
    clearTimeout: id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); },
    console,
    addEventListener(type, fn) {
      const listFns = listeners.get(type) || [];
      listeners.set(type, [...listFns, fn]);
    },
  };
  context.window = context;
  let clockAt = 1000;
  context.ActionClock = {
    stamp: () => ({ epoch: "5eed", at: clockAt }),
    navigationStamp: () => ({ epoch: "5eed", at: 900 }),
  };

  const run = (name, attrs = {}) => {
    context.document.currentScript = { getAttribute: k => (k in attrs ? attrs[k] : null) };
    runInNewContext(source(name), context);
    context.document.currentScript = null;
  };
  run("lesson-tuning", { "data-lesson-id": "10" });
  run("decoder-panel");
  run("decode");

  const catalogue = { recordings: [{ stem: "u4-ism-bench", instrument: "ism" }], refused: [] };
  await answerReq("/api/replay/recordings", catalogue);
  tuningAnswer(200, { tuned: true, lesson_id: 10 });
  await settle();
  await answerReq("/api/decode", { available: true, state: "running", decodes: [] });

  // Start lesson replay.
  key.click();
  await answerReq("/api/replay/recordings", catalogue);
  await answerReq("/api/replay/ism/start", {
    mode: "replay", replay: true, state: "replaying", recording: "u4-ism-bench",
    run_id: "run-m10-1", frequency_hz: 433920000, decodes: [],
  }, "POST");
  assert.equal(badge.textContent, "REPLAY");
  assert.equal(key.textContent, "Back to live");
  assert.ok(classes.has("tune--replay"));

  // Leave lesson and restore through bfcache (persisted pageshow).
  clockAt = 5000;
  const beforeRestore = requests.length;
  for (const fn of listeners.get("pageshow") || []) fn({ persisted: true });
  await settle();

  const tuningPosts = requests.slice(beforeRestore).filter(
    r => r.method === "POST" && r.url.startsWith("/api/tuning?lesson_id=10"),
  );
  assert.equal(tuningPosts.length, 1, "persisted pageshow must rerun /api/tuning");
  assert.notEqual(badge.textContent, "REPLAY", "old REPLAY badge must drop on persisted pageshow");
  assert.notEqual(key.textContent, "Back to live", "old Back to live label must drop");
  assert.ok(!classes.has("tune--replay"), "old replay strip state must drop");

  // Even if the frozen 500 ms replay timer fires before tuning answers, no panel read runs yet.
  while (timers.length) {
    timers.sort((a, b) => a.at - b.at || a.id - b.id);
    if (timers[0].at > now + 600) break;
    const next = timers.shift();
    now = next.at;
    next.fn();
    await settle();
  }
  const panelReadsBeforeReady = requests.slice(beforeRestore).filter(
    r => r.url.startsWith("/api/decode") || r.url.startsWith("/api/replay/ism"),
  );
  assert.deepEqual(panelReadsBeforeReady, [],
                   "no replay or live panel read may fire before entry readiness");

  // Once entry tuning answers, the next panel read is live (/api/decode).
  tuningAnswer(200, { tuned: true, lesson_id: 10 });
  await settle();
  const afterReady = requests.slice(beforeRestore).filter(
    r => r.url.startsWith("/api/decode") || r.url.startsWith("/api/replay/ism"),
  );
  assert.equal(afterReady.length, 1, "expected one panel read after entry readiness");
  assert.ok(afterReady[0].url.startsWith("/api/decode"),
            `expected live /api/decode read, got ${afterReady[0].url}`);
  await answerReq("/api/decode", { available: true, state: "running", decodes: [] });
  assert.equal(badge.textContent, "LIVE");
});

test("persisted pageshow in replay recovers the page's own run when tuning POST fails, without an unscoped stop",
  async () => {
    const node = () => ({ textContent: "", hidden: false, className: "", children: [],
      replaceChildren() { this.children = []; },
      appendChild(c) { this.children.push(c); },
      prepend(t) { this.textContent = t + this.textContent; },
    });
    const badge = node();
    const list = node();
    const empty = node();
    const freq = node();
    const caption = node();
    const classes = new Set();
    const strip = {
      classList: { toggle: (n, on) => (on ? classes.add(n) : classes.delete(n)) },
      querySelector: sel => (sel === "[data-replay-dial]" ? {
        querySelector: s => (s === "[data-replay-freq]" ? freq : caption),
      } : null),
    };
    const key = {
      disabled: true, textContent: "Checking for replay\u2026",
      getAttribute: k => (k === "data-replay-stem" ? "u4-ism-bench" : null),
      closest: () => strip,
      addEventListener(type, fn) { if (type === "click") this._click = fn; },
      click() { if (this._click) this._click(); },
    };
    const panelEl = {
      closest: () => null,
      querySelector: sel => ({
        "[data-decode-list]": list,
        "[data-decode-empty]": empty,
        "[data-decode-badge]": badge,
        "[data-replay-mark]": { content: { cloneNode: () => node() } },
      })[sel] || null,
    };
    const lessonEl = { getAttribute: k => (k === "data-lesson-id" ? "10" : null) };

    const pending = [];
    const requests = [];
    const timers = [];
    let now = 0;
    let seq = 0;
    let tuningResolve = null;
    let tuningReject = null;
    const fetch = (url, opts = {}) => {
      const method = opts.method || "GET";
      requests.push({ url, method, body: opts.body });
      if (method === "POST" && url.startsWith("/api/tuning?")) {
        return new Promise((resolve, reject) => {
          tuningResolve = (status, body) => resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => body,
          });
          tuningReject = reject;
        });
      }
      return new Promise((resolve, reject) => {
        pending.push({ url, method, body: opts.body, resolve, reject });
      });
    };
    const take = (route, method = "GET") => {
      const idx = pending.findIndex(q => q.url.split("?")[0] === route && q.method === method);
      assert.ok(idx >= 0, `missing ${method} ${route}`);
      return pending.splice(idx, 1)[0];
    };
    const answerReq = async (route, body, method = "GET", ok = true) => {
      take(route, method).resolve({ ok, status: ok ? 200 : 503, json: async () => body });
      await settle();
    };

    const listeners = new Map();
    const context = {
      document: {
        currentScript: null,
        querySelector: sel => ([".stage", "[data-lesson-id]"].includes(sel) ? lessonEl : null),
        querySelectorAll: sel => ({
          "[data-decode-panel]": [panelEl],
          "[data-replay-toggle]": [key],
        })[sel] || [],
        createElement: () => node(),
      },
      fetch,
      setTimeout: (fn, ms) => { const id = ++seq; timers.push({ id, at: now + (ms || 0), fn }); return id; },
      clearTimeout: id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); },
      console,
      addEventListener(type, fn) {
        const listFns = listeners.get(type) || [];
        listeners.set(type, [...listFns, fn]);
      },
    };
    context.window = context;
    let clockAt = 1000;
    context.ActionClock = {
      stamp: () => ({ epoch: "5eed", at: clockAt }),
      navigationStamp: () => ({ epoch: "5eed", at: 900 }),
    };

    const run = (name, attrs = {}) => {
      context.document.currentScript = { getAttribute: k => (k in attrs ? attrs[k] : null) };
      runInNewContext(source(name), context);
      context.document.currentScript = null;
    };
    run("lesson-tuning", { "data-lesson-id": "10" });
    run("decoder-panel");
    run("decode");

    const catalogue = { recordings: [{ stem: "u4-ism-bench", instrument: "ism" }], refused: [] };
    await answerReq("/api/replay/recordings", catalogue);
    tuningResolve(200, { tuned: true, lesson_id: 10 });
    await settle();
    await answerReq("/api/decode", { available: true, state: "running", decodes: [] });

    // Start M10 replay.
    key.click();
    await answerReq("/api/replay/recordings", catalogue);
    await answerReq("/api/replay/ism/start", {
      mode: "replay", replay: true, state: "replaying", recording: "u4-ism-bench",
      run_id: "run-m10-1", entry_token: "5eed:1:10:1000", frequency_hz: 433920000, decodes: [],
    }, "POST");
    assert.equal(badge.textContent, "REPLAY");
    assert.equal(key.textContent, "Back to live");

    // Leave for Home and return via bfcache; the restore POST fails with a network error.
    clockAt = 5000;
    const beforeFail = requests.length;
    for (const fn of listeners.get("pageshow") || []) fn({ persisted: true });
    await settle();
    assert.notEqual(badge.textContent, "REPLAY");
    assert.notEqual(key.textContent, "Back to live");
    assert.ok(!classes.has("tune--replay"));

    tuningReject(new Error("network down"));
    await settle();

    // Recovery must stop ONLY the page's own run_id (never an unscoped stop).
    const stop1 = take("/api/replay/ism/stop", "POST");
    const stop1Body = JSON.parse(stop1.body);
    assert.equal(stop1Body.run_id, "run-m10-1");
    assert.equal(stop1Body.entry_token, "5eed:1:10:1000");
    stop1.resolve({ ok: true, status: 200, json: async () => ({ state: "stopped" }) });
    await settle();

    await answerReq("/api/decode", { available: true, state: "running", decodes: [] });
    assert.equal(badge.textContent, "LIVE");
    assert.equal(key.textContent, "Replay");

    // A retry works cleanly and starts a new run.
    clockAt = 6000;
    key.click();
    await answerReq("/api/replay/recordings", catalogue);
    await answerReq("/api/replay/ism/start", {
      mode: "replay", replay: true, state: "replaying", recording: "u4-ism-bench",
      run_id: "run-m10-2", entry_token: "5eed:1:10:6000", frequency_hz: 433920000, decodes: [],
    }, "POST");
    assert.equal(badge.textContent, "REPLAY");
    assert.equal(key.textContent, "Back to live");

    // Repeat with an HTTP 503 failure on the restore POST: still recovers run-m10-2 only.
    clockAt = 7000;
    for (const fn of listeners.get("pageshow") || []) fn({ persisted: true });
    await settle();
    tuningResolve(503, { reason: "console busy" });
    await settle();

    const stop2 = take("/api/replay/ism/stop", "POST");
    const stop2Body = JSON.parse(stop2.body);
    assert.equal(stop2Body.run_id, "run-m10-2");
    assert.equal(stop2Body.entry_token, "5eed:1:10:6000");
    stop2.resolve({ ok: true, status: 200, json: async () => ({ state: "stopped" }) });
    await settle();
    await answerReq("/api/decode", { available: true, state: "running", decodes: [] });
    assert.equal(badge.textContent, "LIVE");
    assert.equal(key.textContent, "Replay");

    const allStops = requests.slice(beforeFail).filter(r => r.url === "/api/replay/ism/stop");
    assert.ok(allStops.length >= 2);
    for (const req of allStops) {
      const body = JSON.parse(req.body || "{}");
      assert.ok(typeof body.run_id === "string" && body.run_id.length > 0,
                `lesson sent unscoped stop: ${req.body}`);
    }
  });

test("persisted pageshow timeout hands off only the exact run after restore registration", async () => {
  const badge = stub();
  const lesson = { getAttribute: () => "10" };
  const handlers = {};
  const timers = new Map();
  const requests = [];
  const token = "5eed:1:10:1100";
  const runId = "lesson-replay";
  let timerSeq = 0, restoreCount = 0, epochBoundary = 1000, replaying = false;
  const key = {
    textContent: "", disabled: true,
    getAttribute: name => name === "data-replay-stem" ? "u4-ism-bench" : null,
    closest: () => stub(),
    addEventListener: (_, fn) => { handlers.click = fn; },
  };
  const list = { replaceChildren() {} };
  const panel = {
    closest: () => null,
    querySelector: sel => ({
      "[data-decode-badge]": badge, "[data-decode-list]": list, "[data-decode-empty]": stub(),
    })[sel] || null,
  };
  const result = (status, body) => Promise.resolve({
    ok: status === 200, status, json: async () => body,
  });
  const context = {
    document: {
      currentScript: null, createElement: () => stub(),
      querySelector: sel => [".stage", "[data-lesson-id]"].includes(sel) ? lesson : null,
      querySelectorAll: sel => ({
        "[data-replay-toggle]": [key], "[data-decode-panel]": [panel],
      })[sel] || [],
    },
    ActionClock: {
      stamp: () => ({ epoch: "5eed", at: replaying ? 1200 : 1100 }),
      navigationStamp: () => ({ epoch: "5eed", at: 1000 }),
    },
    addEventListener: (name, fn) => { handlers[name] = fn; },
    setTimeout: (fn, ms) => { timers.set(++timerSeq, { fn, ms }); return timerSeq; },
    clearTimeout: id => timers.delete(id),
    fetch(url, opts = {}) {
      const body = opts.body ? JSON.parse(opts.body) : null;
      requests.push({ url, body });
      if (url.startsWith("/api/tuning?")) {
        if (++restoreCount === 1) return result(200, { tuned: true, lesson_id: 10 });
        epochBoundary = Number(new URL(url, "http://console").searchParams.get("at"));
        return new Promise(() => {}); // Registered, but held before the server's replay step.
      }
      if (url.startsWith("/api/decode")) {
        return replaying
          ? result(503, { cause: "replaying", available: false })
          : result(200, { available: true, state: "running", decodes: [] });
      }
      if (url === "/api/replay/recordings") {
        return result(200, { recordings: [{ stem: "u4-ism-bench", instrument: "ism" }] });
      }
      if (url === "/api/replay/ism/start") {
        replaying = true;
        return result(200, {
          state: "replaying", mode: "replay", recording: "u4-ism-bench",
          run_id: runId, entry_token: token, decodes: [],
        });
      }
      if (url === "/api/replay/ism/stop") {
        if (epochBoundary > 1100 &&
            !(body.recover && body.run_id === runId && body.entry_token === token)) {
          return result(409, { reason: "a newer lesson was opened" });
        }
        replaying = false;
        return result(200, { state: "stopped" });
      }
      return result(404, {});
    },
  };
  context.window = context;
  context.document.currentScript = { getAttribute: () => "10" };
  runInNewContext(source("lesson-tuning"), context);
  context.document.currentScript = null;
  runInNewContext(source("decoder-panel"), context);
  runInNewContext(source("decode"), context);
  await settle();
  handlers.click();
  await settle();
  assert.equal(key.textContent, "Back to live");

  const before = requests.length;
  handlers.pageshow({ persisted: true });
  assert.equal(epochBoundary, 1200);
  assert.equal(requests.slice(before).filter(r => r.url.includes("/stop")).length, 0);
  for (const [id, timer] of timers) {
    if (timer.ms === TIMEOUT_MS) {
      timers.delete(id);
      timer.fn();
    }
  }
  await settle();

  assert.equal(replaying, false, "the registered timeout stranded the page's own replay");
  assert.deepEqual(requests.slice(before).filter(r => r.url === "/api/replay/ism/stop").map(r => r.body),
                   [{ run_id: runId, entry_token: token, recover: true }]);
  assert.equal(badge.textContent, "LIVE");
  assert.equal(key.textContent, "Replay");
});
