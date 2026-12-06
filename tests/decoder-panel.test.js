// ABOUTME: Tests the shared decoder-panel states, command text, and waterfall polling.
// ABOUTME: Uses node's built-in runner with a minimal page and server for waterfall state changes.

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const { createContext, runInContext, runInNewContext } = require("node:vm");
const panel = require("../sigint101/static/decoder-panel.js");

test("a tool that died on its own reads STOPPED, never LIVE or NO RADIO", () => {
  const down = panel.downState(
    { available: false, state: "stopped", reason: "rtl_433 stopped (exit status 1)", retry_in: 3.2 },
    "NO RADIO", "no radio to decode");
  assert.equal(down.badge, "STOPPED");
  assert.ok(down.cls.includes("decoder__status--stopped"));
  assert.equal(down.reason, "rtl_433 stopped (exit status 1) · retrying in 4 s");
});

test("a stopped tool past its back-off says it is retrying now", () => {
  const down = panel.downState(
    { available: false, state: "stopped", reason: "multimon-ng stopped (killed by SIGKILL)",
      retry_in: 0 },
    "NO RADIO", "x");
  assert.equal(down.reason, "multimon-ng stopped (killed by SIGKILL) · retrying now");
});

test("an unclassified refusal keeps its reason under a neutral badge", () => {
  const down = panel.downState({ available: false, reason: "Orbic unreachable" });
  assert.equal(down.badge, "UNAVAILABLE");
  assert.ok(down.cls.includes("decoder__status--empty"));
  assert.equal(down.reason, "Orbic unreachable");
});

test("a refusal with no body has a neutral explanation", () => {
  const down = panel.downState(null);
  assert.equal(down.badge, "UNAVAILABLE");
  assert.equal(down.reason, "Receiver unavailable.");
});

test("a running tool reads LIVE only once it has settled", () => {
  assert.deepEqual(panel.liveBadge({ available: true, state: "starting" }),
    { text: "STARTING", cls: "decoder__status" });
  assert.deepEqual(panel.liveBadge({ available: true, state: "running" }),
    { text: "LIVE", cls: "decoder__status decoder__status--live" });
  assert.deepEqual(panel.liveBadge({ available: true }),
    { text: "LIVE", cls: "decoder__status decoder__status--live" });
});

test("the command text is exactly what the console sent, or nothing", () => {
  assert.equal(panel.commandText("rtl_fm -f 144390000 | multimon-ng -a AFSK1200"),
    "rtl_fm -f 144390000 | multimon-ng -a AFSK1200");
  assert.equal(panel.commandText(null), "");
  assert.equal(panel.commandText(undefined), "");
  assert.equal(panel.commandText(["rtl_433"]), "");   // only ever a string from the API
});

test("the refusal badge is decided by the API, with a neutral default", () => {
  assert.equal(panel.downState({ cause: "no_radio" }, "NO ORBIC").badge, "NO RADIO");
  assert.equal(panel.downState({ cause: "missing_tool" }, "NO RADIO").badge, "TOOL MISSING");
  assert.equal(panel.downState({ cause: "unavailable" }, "NO RADIO").badge, "UNAVAILABLE");
});

test("a quiet receiver waits until it is running to say it is listening", () => {
  assert.equal(panel.quietText({ state: "starting" }, "no messages yet"), "Checking receiver…");
  assert.equal(panel.quietText({ state: "running" }, "no messages yet"),
    "Listening · no messages yet");
});

test("the panel includes the API's next step and preserves the stopped countdown", () => {
  const missing = {
    cause: "missing_tool", reason: "satdump is not installed",
    next_step: "Run deploy/provision.sh --with-optional",
  };
  assert.equal(panel.refusalText(panel.downState(missing)),
    "satdump is not installed · Run deploy/provision.sh --with-optional");
  const stopped = { cause: "stopped", reason: "tool exited", retry_in: 1.2 };
  assert.equal(panel.refusalText(panel.downState(stopped)), "tool exited · retrying in 2 s");
});

test("the waterfall follows each refusal and redraws the last measured pass on recovery", async () => {
  const badge = {};
  const content = {
    ownerDocument: { createElement: tag => ({ tag }) },
    get textContent() { return this.text + this.children.map(child => child.textContent).join(""); },
    set textContent(value) { this.text = value; this.children = []; },
    appendChild(child) { this.children.push(child); },
  };
  const reason = { firstElementChild: content };
  const live = {
    freq_low: 88e6, freq_high: 108e6,
    rows: [{ ts: 1, freq_low: 88e6, freq_high: 108e6, dbm: [-80, -40] }],
  };
  const replies = [
    [200, live],
    [503, { cause: "missing_tool", reason: "rtl_power missing", next_step: "Run deploy/provision.sh" }],
    [503, { cause: "stopped", reason: "sweep stopped", retry_in: 1.2 }],
    [200, live],
  ];
  let painted = 0;
  const canvas = {
    getContext: () => ({ fillRect() {}, drawImage() { painted++; } }),
    getAttribute: () => null,
    closest: () => null,
    addEventListener() {},
  };
  const wraps = [{ querySelector: key => ({
    "canvas.waterfall": canvas, ".badge": badge, "[data-wf-reason]": reason,
  })[key], closest: () => null }];
  const scheduled = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/waterfall.js"), "utf8"), {
    document: { querySelectorAll: key => key === ".waterfall-wrap" ? wraps : [],
                querySelector: () => null },
    window: { DecoderPanel: panel },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    setTimeout: next => scheduled.push(next),
    fetch: async () => {
      const [status, body] = replies.shift();
      return { status, json: async () => body };
    },
  });
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const poll = async () => {
    assert.equal(scheduled.length, 1);
    scheduled.shift()();
    await settle();
  };

  assert.equal(badge.textContent, "checking");
  await settle();
  assert.equal(painted, 1);
  await poll();
  assert.equal(badge.textContent, "TOOL MISSING");
  assert.equal(reason.firstElementChild.textContent, "rtl_power missing · Run deploy/provision.sh");
  assert.deepEqual(content.children, [
    { tag: "code", className: "refusal-command", textContent: "deploy/provision.sh" },
  ]);
  await poll();
  assert.equal(badge.textContent, "STOPPED");
  assert.equal(reason.firstElementChild.textContent, "sweep stopped · retrying in 2 s");
  await poll();
  assert.equal(badge.textContent, "live · 1");
  assert.equal(reason.hidden, true);
  assert.equal(painted, 2);
});

test("replay is never badged LIVE or STARTING", () => {
  const expected = { text: "REPLAY", cls: "decoder__status decoder__status--replay" };
  assert.deepStrictEqual(panel.liveBadge({ mode: "replay", state: "starting" }), expected);
  assert.deepStrictEqual(panel.liveBadge({ replay: true, state: "running" }), expected);
});

function sweepElement(tag, className = "", attrs = {}, children = []) {
  const attributes = new Map(Object.entries(attrs));
  const listeners = [];
  const classes = () => new Set(el.className.split(/\s+/).filter(Boolean));
  const el = {
    tagName: tag.toUpperCase(), className, children, textContent: "", disabled: false,
    hasAttribute: name => attributes.has(name),
    getAttribute: name => attributes.get(name) ?? null,
    setAttribute: (name, value) => attributes.set(name, String(value)),
    removeAttribute: name => attributes.delete(name),
    get hidden() { return this.hasAttribute("hidden"); },
    set hidden(value) { if (value) this.setAttribute("hidden", ""); else this.removeAttribute("hidden"); },
    set innerHTML(_) { this.children.length = 0; },
    classList: {
      contains: name => classes().has(name),
      add(name) { el.className = [...classes().add(name)].join(" "); },
      remove(name) { el.className = [...classes()].filter(cls => cls !== name).join(" "); },
      toggle(name) {
        const open = !this.contains(name);
        if (open) this.add(name); else this.remove(name);
        return open;
      },
    },
    matches(selector) {
      const type = selector.match(/^\w+/);
      return (!type || tag === type[0]) &&
        [...selector.matchAll(/\.([\w-]+)/g)].every(m => this.classList.contains(m[1])) &&
        [...selector.matchAll(/\[([\w-]+)\]/g)].every(m => this.hasAttribute(m[1]));
    },
    closest(selector) {
      return this.matches(selector) ? this : this.parentElement?.closest(selector) ?? null;
    },
    querySelectorAll(selector) {
      return this.children.flatMap(child =>
        (child.matches(selector) ? [child] : []).concat(child.querySelectorAll(selector)));
    },
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; },
    appendChild(child) { this.children.push(child); child.parentElement = this; },
    addEventListener(type, handler) { if (type === "click") listeners.push(handler); },
    click(clientX = 0) {
      if (this.disabled) return;
      let bubbles = true;
      const event = { target: this, clientX, stopPropagation() { bubbles = false; } };
      for (let node = this; node && bubbles; node = node.parentElement) node.dispatchClick(event);
    },
    dispatchClick(event) { listeners.forEach(handler => handler(event)); },
  };
  children.forEach(child => { child.parentElement = el; });
  return el;
}

const SWEEP_LOW = 88e6;
const SWEEP_HIGH = 108e6;
const SWEEP_OLD = "rtl_power -f 88000000:108000000:50000 -i 1 -d 0";
const SWEEP_REPLACEMENT = "rtl_power -f 88000000:108000000:50000 -i 1 -d 1";

function spectrumReply(stale = null, command = SWEEP_OLD, latest = 1) {
  return [200, {
    available: true, stale, command, freq_low: SWEEP_LOW, freq_high: SWEEP_HIGH, bin_size: 50000,
    rows: [{ ts: latest, freq_low: SWEEP_LOW, freq_high: SWEEP_HIGH, dbm: [-80, -40] }],
  }];
}

async function sweepBrowser(rack = false) {
  // The same hierarchy as the Lesson 4 Try and rack waterfall templates. The rack command is
  // a sibling of the row in its own scope, not a button inside the waterfall.
  const canvas = sweepElement("canvas", "waterfall", { "data-tune": "" });
  canvas.getContext = () => ({ fillRect() {}, drawImage() {} });
  canvas.getBoundingClientRect = () => ({ left: 18, width: 434 });
  const badge = sweepElement("span", "badge badge--sample");
  badge.textContent = "CHECKING";
  const reason = sweepElement("div", "waterfall__reason", { "data-wf-reason": "" },
    [sweepElement("span")]);
  reason.firstElementChild = reason.children[0];
  reason.firstElementChild.textContent = "Checking receiver…";
  const axis = sweepElement("div", "waterfall__axis", { "aria-hidden": "true" });
  const code = sweepElement("code", "", { "data-command-text": "" });
  const command = sweepElement(rack ? "div" : "button",
    rack ? "cmdstrip cmdstrip--rack" : "cmdstrip cmdstrip--sweep",
    rack ? { "data-command": "", hidden: "" } :
      { type: "button", "data-command": "", hidden: "", "aria-expanded": "false" }, [code]);
  const restart = sweepElement("button", "btn waterfall__restart",
    { type: "button", "data-wf-restart": "", hidden: "" });
  restart.textContent = "Restart sweep";
  const wrap = sweepElement("div", "waterfall-wrap",
    {}, [canvas, badge, ...(rack ? [] : [command]), restart, reason, axis]);
  const row = sweepElement("div", rack ? "instrument__row rack__row" : "instrument__row", {},
    [wrap, ...(rack ? [] : [sweepElement("aside", "ppm-panel", { "data-ppm-panel": "" })])]);
  const tuneStrip = sweepElement("div", "tune", { "data-tune-strip": "", "data-step-hz": "100000" },
    [sweepElement("div", "tune__freq", { "data-freq": "" })]);
  const instrument = sweepElement(rack ? "section" : "div", rack ? "rack__bench instrument" : "instrument",
    rack ? { "data-command-scope": "" } : {}, rack ? [row, tuneStrip, command] : [row, tuneStrip]);
  const document = sweepElement("main", "", {}, [instrument]);
  document.createElement = tag => sweepElement(tag);

  let pollReply = spectrumReply();
  let resolveRestart;
  let timerId = 0;
  const timers = new Map();
  const requests = [];
  const response = (status, body) => ({ ok: status === 200, status, json: async () => body });
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const browser = {
    document,
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    setTimeout(fn, ms) { timers.set(++timerId, { fn, ms }); return timerId; },
    clearTimeout: id => timers.delete(id),
    fetch(url, options = {}) {
      const path = url.split("?")[0];
      requests.push({ path, method: options.method || "GET" });
      if (path === "/api/spectrum") {
        const reply = pollReply;
        pollReply = undefined;
        return Promise.resolve(response(...reply));
      }
      if (path === "/api/tune") {
        const { center } = JSON.parse(options.body);
        return Promise.resolve(response(200, { low: SWEEP_LOW, high: SWEEP_HIGH, center, bin_size: 50000 }));
      }
      if (path === "/api/spectrum/restart") {
        return new Promise(resolve => { resolveRestart = resolve; });
      }
      throw new Error("unexpected fixture request: " + url);
    },
  };
  browser.window = browser;
  const context = createContext(browser);
  // Neither script sees module or exports, so both wire their browser handlers.
  for (const file of ["decoder-panel.js", "waterfall.js"]) {
    runInContext(readFileSync(require.resolve("../sigint101/static/" + file), "utf8"), context);
  }
  await settle();   // finish setup and the first live poll before counting taps

  function takeTimer(...delays) {
    const entry = [...timers].find(([, timer]) => delays.includes(timer.ms));
    if (!entry) return null;
    timers.delete(entry[0]);
    return entry[1].fn;
  }

  return {
    canvas, badge, axis, restart, command, code,
    posts(path) { return requests.filter(req => req.path === path && req.method === "POST").length; },
    async poll(reply) {
      assert.equal(pollReply, undefined);
      pollReply = reply;
      const next = takeTimer(900, 5000);
      assert.ok(next, "a spectrum poll should be scheduled independently of tuning");
      next();
      await settle();
      assert.equal(pollReply, undefined);
    },
    async flushTunes() {
      let next;
      while ((next = takeTimer(450))) {
        next();
        await settle();
      }
    },
    async finishRestart(status = 200) {
      assert.ok(resolveRestart, "restart POST must be outstanding");
      resolveRestart(response(status, status === 200
        ? { restarted: true, stalled_for_s: 20, error: null }
        : { restarted: false, state: "resuming",
            reason: "the sweep is not stalled (resuming); nothing was changed" }));
      resolveRestart = null;
      await settle();
    },
  };
}

test("a lesson sweep forgets expansion on stall without losing deliberate taps or the rack command", async () => {
  const expansion = ui => [ui.command.classList.contains("cmdstrip--open"),
    ui.command.getAttribute("aria-expanded")];
  const closed = [false, "false"];
  const open = [true, "true"];
  const shouldClose = [];
  const remember = (step, ui) => shouldClose.push([step, expansion(ui)]);
  const show = (ui, expected) => {
    assert.equal(ui.command.hidden, false);
    assert.equal(ui.code.textContent, expected);
  };
  const assertLive = ui => {
    assert.match(ui.badge.textContent, /^live · [1-9]/);
    assert.equal(ui.axis.children.length, 3);
    assert.equal(ui.restart.hidden, true);
  };
  const stall = async ui => {
    await ui.poll(spectrumReply("stalled"));
    assert.equal(ui.badge.textContent, "stalled");
    assert.equal(ui.restart.hidden, false);
    assert.equal(ui.restart.disabled, false);
    assert.equal(ui.code.textContent, SWEEP_OLD);
  };
  const press = ui => {
    ui.restart.click();
    assert.equal(ui.posts("/api/spectrum/restart"), 1);
    assert.equal(ui.restart.hidden, false);
    assert.equal(ui.restart.disabled, true);
    assert.equal(ui.restart.getAttribute("aria-busy"), "true");
  };
  const recovered = (ui, badge, command) => {
    assert.match(ui.badge.textContent, badge);
    assert.equal(ui.restart.hidden, true);
    show(ui, command);
  };

  const lesson = await sweepBrowser();
  assertLive(lesson);
  show(lesson, SWEEP_OLD);
  assert.deepStrictEqual(expansion(lesson), closed);
  const tunes = lesson.posts("/api/tune");
  lesson.command.click();
  assert.deepStrictEqual(expansion(lesson), open);
  await lesson.flushTunes();
  assert.equal(lesson.posts("/api/tune"), tunes, "opening the command must not tune");
  lesson.command.click();
  assert.deepStrictEqual(expansion(lesson), closed);
  await lesson.flushTunes();
  assert.equal(lesson.posts("/api/tune"), tunes, "closing the command must not tune");
  lesson.command.click();
  assert.deepStrictEqual(expansion(lesson), open);
  await stall(lesson);
  remember("stalled (key shown)", lesson);
  press(lesson);
  remember("restart POST pending", lesson);
  await lesson.finishRestart();
  await lesson.poll(spectrumReply("restarting", SWEEP_REPLACEMENT));
  recovered(lesson, /^restarting$/, SWEEP_REPLACEMENT);
  assert.equal(lesson.restart.disabled, false);
  assert.equal(lesson.restart.getAttribute("aria-busy"), null);
  remember("first restarting poll", lesson);
  assert.equal(lesson.posts("/api/tune"), tunes, "strip and Restart sweep presses must not tune");
  // Directly exercise the canvas handler here. Browser hit-testing is a separate render check.
  lesson.canvas.click(230);
  assert.equal(lesson.posts("/api/tune"), tunes, "tune waits for the debounce");
  await lesson.flushTunes();
  assert.equal(lesson.posts("/api/tune"), tunes + 1);

  // Exercise voluntary reopening even on the red baseline, after recording the stale expansion.
  if (expansion(lesson)[0]) lesson.command.click();
  lesson.command.click();
  assert.deepStrictEqual(expansion(lesson), open);
  await lesson.poll(spectrumReply("restarting", SWEEP_REPLACEMENT));
  recovered(lesson, /^restarting$/, SWEEP_REPLACEMENT);
  assert.deepStrictEqual(expansion(lesson), open, "a repeated restarting poll must not close a deliberate tap");
  assert.equal(lesson.posts("/api/spectrum/restart"), 1);

  const openLesson = async () => {
    const ui = await sweepBrowser();
    assertLive(ui);
    show(ui, SWEEP_OLD);
    ui.command.click();
    assert.deepStrictEqual(expansion(ui), open);
    return ui;
  };
  const resuming = await openLesson();
  await stall(resuming);
  await resuming.poll(spectrumReply("resuming", SWEEP_OLD, 2));
  recovered(resuming, /^resuming$/, SWEEP_OLD);
  remember("self-recovery without pressing Restart sweep", resuming);

  const quickRestart = await openLesson();
  await stall(quickRestart);
  press(quickRestart);
  await quickRestart.finishRestart();
  await quickRestart.poll(spectrumReply(null, SWEEP_REPLACEMENT, 2));
  recovered(quickRestart, /^live · /, SWEEP_REPLACEMENT);
  remember("successful restart straight to live", quickRestart);

  const race = await openLesson();
  await stall(race);
  press(race);
  await race.poll(spectrumReply("resuming", SWEEP_OLD, 2)); // poll wins the race with the POST
  recovered(race, /^resuming$/, SWEEP_OLD);
  remember("resuming before restart 409 arrives", race);
  await race.finishRestart(409);
  assert.equal(race.posts("/api/spectrum/restart"), 1);
  recovered(race, /^resuming$/, SWEEP_OLD);
  remember("restart 409 after resuming", race);

  const stopped = await openLesson();
  await stopped.poll([503, { available: false, state: "stopped", cause: "stopped",
    command: null, reason: "sweep stopped", rows: [] }]);
  assert.equal(stopped.badge.textContent, "STOPPED");
  assert.equal(stopped.command.hidden, true);
  assert.equal(stopped.code.textContent, "");
  assert.equal(stopped.command.title, "");
  assert.deepStrictEqual(expansion(stopped), closed);
  await stopped.poll(spectrumReply());
  recovered(stopped, /^live · /, SWEEP_OLD);
  assert.deepStrictEqual(expansion(stopped), closed);

  const rack = await sweepBrowser(true);
  const rackShows = expected => {
    assert.equal(rack.command.tagName, "DIV");
    rack.command.click();
    show(rack, expected);
    assert.deepStrictEqual(expansion(rack), [false, null]);
  };
  rackShows(SWEEP_OLD);
  await stall(rack);
  rackShows(SWEEP_OLD);
  press(rack);
  await rack.finishRestart();
  await rack.poll(spectrumReply("restarting", SWEEP_REPLACEMENT));
  recovered(rack, /^restarting$/, SWEEP_REPLACEMENT);
  rackShows(SWEEP_REPLACEMENT);

  // Check the saved states last so every transition and the controls also run on the red baseline.
  assert.deepStrictEqual(shouldClose, shouldClose.map(([step]) => [step, closed]),
    "the lesson strip must lose its open class and aria-expanded on stall and stay collapsed on recovery");
});
