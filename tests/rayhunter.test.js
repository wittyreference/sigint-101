// ABOUTME: Tests Rayhunter's state helpers and browser polling across lesson and rack panels.
// ABOUTME: A small DOM and queued fetch/timers run the real browser scripts without any receiver.

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const panel = require("../sigint101/static/rayhunter.js");

test("the line text names the recording state", () => {
  assert.equal(panel.lineText("clean"), "Recording · no warning yet");
  assert.equal(panel.lineText("warning"), "Warning · look closer");
  assert.equal(panel.lineText("off"), "Not recording");
  assert.equal(panel.lineText(undefined), "—");
});

test("the line class carries the state by more than colour", () => {
  assert.equal(panel.lineClass("clean"), "rayhunter__line rayhunter__line--clean");
  assert.equal(panel.lineClass("warning"), "rayhunter__line rayhunter__line--warning");
  assert.equal(panel.lineClass("off"), "rayhunter__line");
  assert.equal(panel.lineClass(undefined), "rayhunter__line");
});

test("recording with no analysis report yet reads as recording, never as clean", () => {
  // No report has been read to call clean, so the line says so and stays out of the green.
  assert.equal(panel.lineText("no-report"), "Recording · waiting for analysis");
  assert.equal(panel.lineClass("no-report"), "rayhunter__line");
});

function element() {
  let markup = "";
  const children = [];
  const esc = value => String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  const decoded = html => html.replace(/<[^>]*>/g, "").replace(/&gt;/g, ">")
    .replace(/&lt;/g, "<").replace(/&amp;/g, "&");
  const el = {
    hidden: false, className: "", children,
    classList: {
      contains: cls => el.className.split(/\s+/).includes(cls),
      add: cls => { if (!el.classList.contains(cls)) el.className += " " + cls; },
      remove: cls => { el.className = el.className.split(/\s+/).filter(x => x !== cls).join(" "); },
      toggle: cls => {
        const add = !el.classList.contains(cls);
        el.classList[add ? "add" : "remove"](cls);
        return add;
      },
    },
    appendChild: node => children.push(node),
    get innerHTML() { return markup + children.map(child => child.innerHTML).join(""); },
    set innerHTML(value) { markup = String(value); children.length = 0; },
    get textContent() { return decoded(markup) + children.map(child => child.textContent).join(""); },
    set textContent(value) { el.innerHTML = esc(value); },
  };
  return el;
}

function browserPanels({rack = false, count = rack ? 1 : 3} = {}) {
  const panels = Array.from({length: count}, () => {
    const hooks = Object.fromEntries(["badge", "line", "empty", "list", "source"]
      .map(name => [name, element()]));
    const command = element();
    const commandText = element();
    command.querySelector = name => name === "[data-command-text]" ? commandText : null;
    const scope = {querySelector: name => name === "[data-command]" ? command : null};
    const node = {
      ...hooks,
      closest: name => rack && name === "[data-command-scope]" ? scope : null,
      querySelector: name => hooks[name.slice("[data-rayhunter-".length, -1)] || null,
    };
    hooks.badge.textContent = "CHECKING";
    hooks.line.hidden = hooks.source.hidden = true;
    return node;
  });
  const calls = [], timers = [], pending = [];
  const context = vm.createContext({
    document: {
      querySelectorAll: css => css === "[data-rayhunter-panel]" ? panels : [],
      createElement: element,
    },
    fetch: (url, options) => {
      calls.push([url, options.method || "GET", options.cache]);
      return new Promise(resolve => pending.push(resolve));
    },
    setTimeout: (callback, delay) => timers.push({callback, delay}),
  });
  for (const name of ["decoder-panel.js", "rayhunter.js"]) {
    const source = fs.readFileSync(path.join(__dirname, "../sigint101/static", name), "utf8");
    vm.runInContext(source, context, {filename: name});
  }
  let polls = 0;
  async function respond(body, ok = true) {
    if (polls) {
      assert.equal(timers.length, 1);
      timers.shift().callback();
    }
    polls++;
    assert.deepEqual(calls, Array.from({length: polls}, () =>
      ["/api/rayhunter?limit=20", "GET", "no-store"]));
    assert.equal(timers.length, 0, "do not schedule the next poll before the response");
    assert.equal(pending.length, 1, "one GET serves all panels");
    let finishJson;
    pending.shift()({ok, json: () => new Promise(resolve => { finishJson = resolve; })});
    await new Promise(setImmediate);
    assert.equal(timers.length, 0, "wait for the response body before scheduling");
    finishJson(body);
    await new Promise(setImmediate);
    assert.deepEqual(timers.map(timer => timer.delay), [ok ? 3000 : 6000]);
  }
  return {panels, respond, calls, timers};
}

const finding = {name: "Synthetic rule", severity: "high",
  description: "Synthetic <finding>", packet: 5};

function isBlank(el) {
  return el.hidden || el.textContent === "";
}

function assertPanel(p, badge, line, warnings, empty, source = "") {
  assert.equal(p.badge.textContent, badge);
  assert.equal(p.badge.classList.contains("decoder__status--live"), badge === "LIVE");
  assert.equal(p.line.hidden, false);
  assert.equal(p.line.textContent, line);
  assert.equal(p.list.children.length, warnings);
  if (warnings) {
    assert.equal(p.list.children[0].textContent,
      "Synthetic rulehighSynthetic <finding>pkt 5");
    assert.match(p.list.children[0].innerHTML, /&lt;finding&gt;/);
  }
  if (empty) {
    assert.equal(p.empty.hidden, false);
    assert.equal(p.empty.textContent, empty);
  } else {
    assert.ok(isBlank(p.empty), "suppress the previous findings summary");
  }
  if (source) {
    assert.equal(p.source.hidden, false);
    assert.equal(p.source.textContent, source);
  } else {
    assert.ok(isBlank(p.source), "suppress the previous recording label");
  }
}

test("waiting is connected until an analyzed row arrives", async () => {
  const {panels, respond} = browserPanels();
  const current = {available: true, recording_source: "current", warnings: []};
  await respond({...current, status: "no-report", analyzed_rows: 0});
  for (const p of panels) {
    assert.deepEqual([p.badge.textContent, p.line.textContent],
      ["CONNECTED", "Recording · waiting for analysis"]);
    assertPanel(p, "CONNECTED", "Recording · waiting for analysis", 0, "");
    assert.equal(p.line.className, "rayhunter__line");
  }
  await respond({...current, status: "clean", analyzed_rows: 1});
  for (const p of panels) {
    assertPanel(p, "LIVE", "Recording · no warning yet", 0, "No warnings in this report");
    assert.ok(p.line.classList.contains("rayhunter__line--clean"));
  }
  await respond({...current, status: "warning", analyzed_rows: 1, warnings: [finding]});
  for (const p of panels) {
    assertPanel(p, "LIVE", "Warning · look closer", 1, "");
    assert.ok(p.line.classList.contains("rayhunter__line--warning"));
  }
  await respond({...current, status: "no-report", analyzed_rows: 0});
  for (const p of panels) assertPanel(p, "CONNECTED", "Recording · waiting for analysis", 0, "");
  const textOnly = browserPanels({count: 0});
  assert.deepEqual(textOnly.calls, []);
  assert.deepEqual(textOnly.timers, []);
});

test("stopped findings are labelled and cleared when unavailable", async () => {
  const {panels: [rack], respond} = browserPanels({rack: true});
  const last = {available: true, status: "off", recording_source: "last", analyzed_rows: 1};
  const stoppedWithWarning = {...last, warnings: [finding]};
  await respond(stoppedWithWarning);
  assertPanel(rack, "CONNECTED", "Not recording", 1, "", "Last recording");
  assert.equal(rack.line.className, "rayhunter__line");
  await respond({...last, warnings: []});
  assertPanel(rack, "CONNECTED", "Not recording", 0, "");
  await respond({...last, recording_source: null, analyzed_rows: 0, warnings: []});
  assertPanel(rack, "CONNECTED", "Not recording", 0, "");
  await respond(stoppedWithWarning);
  assertPanel(rack, "CONNECTED", "Not recording", 1, "", "Last recording");
  const reason = "Rayhunter answered, but its analysis report could not be read";
  const next_step = "Check the Orbic's power and Wi-Fi.";
  await respond({available: false, status: "off", cause: "unavailable",
    warnings: [], reason, next_step}, false);
  assert.equal(rack.badge.textContent, "UNAVAILABLE");
  assert.ok(rack.badge.classList.contains("decoder__status--empty"));
  assert.ok(isBlank(rack.line));
  assert.ok(isBlank(rack.source));
  assert.equal(rack.list.children.length, 0);
  assert.equal(rack.empty.hidden, false);
  assert.equal(rack.empty.textContent, reason + " · " + next_step);
  await respond(stoppedWithWarning);
  assertPanel(rack, "CONNECTED", "Not recording", 1, "", "Last recording");
});
