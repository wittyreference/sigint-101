// ABOUTME: Tests the shared keyboard-scroll helper — which scroll a key means at a given band size.
// ABOUTME: Includes a keydown check for the operator picker and its overflow threshold.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const k = require("../sigint101/static/scroll-keys.js");

test("arrows move three lines at the band's line height", () => {
  assert.deepEqual(k.scrollAction("ArrowDown", false, 400, 26.125), { dy: 78.375 });
  assert.deepEqual(k.scrollAction("ArrowUp", false, 400, 21), { dy: -63 });
});

test("PageUp, PageDown and Space move by the whole visible lines minus one", () => {
  // 400px at 24.5px per line shows 16 whole lines. Leave one for context.
  assert.equal(k.scrollAction("PageDown", false, 400, 24.5).dy, 367.5);
  assert.equal(k.scrollAction("PageUp", false, 400, 24.5).dy, -367.5);
  assert.equal(k.scrollAction(" ", false, 400, 24.5).dy, 367.5);
  assert.equal(k.scrollAction(" ", true, 400, 24.5).dy, -367.5);
});

test("Home and End jump to the ends", () => {
  assert.deepEqual(k.scrollAction("Home", false, 400), { to: "top" });
  assert.deepEqual(k.scrollAction("End", false, 400), { to: "bottom" });
});

test("a page never shrinks below one line on a short band", () => {
  assert.equal(k.scrollAction("PageDown", false, 50, 26).dy, 26);
  assert.equal(k.scrollAction("PageDown", false, 0, 26).dy, 26);
});

test("keys we do not own are ignored", () => {
  assert.equal(k.scrollAction("Enter", false, 400), null);
  assert.equal(k.scrollAction("a", false, 400), null);
  assert.equal(k.scrollAction("Tab", false, 400), null);
});

test("page-key state follows real overflow and disables only the exhausted direction", () => {
  let fits;
  assert.doesNotThrow(() => { fits = k.pageKeyState(0, 200, 200); });
  assert.equal(fits.shown, false);
  assert.equal(k.pageKeyState(0, 200, 202).shown, false);
  assert.deepEqual(k.pageKeyState(0, 200, 203), {
    shown: true, upDisabled: true, downDisabled: false,
  });
  assert.deepEqual(k.pageKeyState(50, 200, 300), {
    shown: true, upDisabled: false, downDisabled: false,
  });
  assert.deepEqual(k.pageKeyState(100, 200, 300), {
    shown: true, upDisabled: false, downDisabled: true,
  });
});

test("operator keys scroll the instrument picker when it overflows", () => {
  let onKey;
  let prevented = 0;
  const moves = [];
  const picker = {
    scrollHeight: 1320,
    clientHeight: 394,
    style: { lineHeight: "25.5px" },
    scrollBy: (x, y) => moves.push(["by", x, y]),
    scrollTo: (x, y) => moves.push(["to", x, y]),
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"), {
    getComputedStyle: el => el.style,
    document: {
      querySelectorAll: () => [],
      querySelector: s => s === ".rack__picker" ? picker : null,
      addEventListener: (event, handler) => { if (event === "keydown") onKey = handler; },
    },
  });

  function key(key) {
    onKey({ key, preventDefault: () => { prevented++; } });
  }

  for (const name of ["ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End"]) key(name);
  assert.deepEqual(moves, [
    ["by", 0, 76.5], ["by", 0, -76.5], ["by", 0, 357], ["by", 0, -357],
    ["to", 0, 0], ["to", 0, 1320],
  ]);
  assert.equal(prevented, 6);

  picker.scrollHeight = 396;   // The other regions ignore overflow of two pixels or less.
  key("ArrowDown");
  assert.equal(moves.length, 6);
  assert.equal(prevented, 6);
});

test("scroll cues follow real overflow, scroll position and a stage becoming visible", () => {
  const attrs = new Map();
  const clips = {};
  const lines = [{ top: 68, bottom: 86 }, { top: 94, bottom: 112 }];
  const copy = { style: clips, getBoundingClientRect: () => ({ bottom: 190 }) };
  const handlers = {};
  const band = {
    clientHeight: 100, clientTop: 0, scrollHeight: 190, scrollTop: 0,
    getBoundingClientRect: () => ({ top: 0 }),
    querySelector: () => copy,
    addEventListener: (event, handler) => { handlers[event] = handler; },
  };
  const frame = {
    firstElementChild: band,
    toggleAttribute: (name, on) => { attrs.set(name, on); },
  };
  let resize;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"), {
    document: {
      querySelectorAll: () => [frame],
      addEventListener() {},
      createTreeWalker: () => {
        let remaining = 1;
        return { nextNode: () => remaining-- > 0 ? {} : null };
      },
      createRange: () => ({
        selectNodeContents() {},
        getClientRects: () => lines.map(({ top, bottom }) => ({
          top: top - band.scrollTop, bottom: bottom - band.scrollTop,
        })),
      }),
    },
    NodeFilter: { SHOW_TEXT: 4 },
    ResizeObserver: class {
      constructor(fn) { resize = fn; }
      observe() {}
    },
  });

  assert.equal(attrs.get("data-more-below"), true);
  assert.equal(clips.clipPath, "inset(0 0 96px 0)");
  band.scrollTop = 90;
  handlers.scroll();
  assert.equal(attrs.get("data-more-below"), false);
  assert.equal(clips.clipPath, "");
  band.clientHeight = 0;
  resize();
  assert.equal(attrs.get("data-scrollable"), false);
  band.clientHeight = 100;
  band.scrollTop = 0;
  lines[1] = { top: 79, bottom: 97 };
  resize();
  assert.equal(attrs.get("data-more-below"), true);
  assert.equal(clips.clipPath, "", "a whole line at the edge stays visible");
  band.scrollHeight = 101;
  lines[1] = { top: 83, bottom: 101 };
  resize();
  assert.equal(attrs.get("data-more-below"), true);
  assert.equal(clips.clipPath, "inset(0 0 107px 0)", "even one clipped pixel hides the line");
  band.scrollHeight = 100;
  lines[1].bottom = 98;
  resize();
  assert.equal(attrs.get("data-scrollable"), false);
  assert.equal(attrs.get("data-more-below"), false);
});

test("opening a tile grid centres the active tile within view before refreshing cues", () => {
  const events = [];
  const active = { scrollIntoView: options => events.push(["scroll", options.block, options.inline]) };
  const tiles = {
    clientHeight: 400, clientTop: 0, scrollHeight: 600, scrollTop: 0,
    querySelector: sel => sel === ".tile--active" ? active : null,
    addEventListener() {},
  };
  const frame = {
    firstElementChild: tiles,
    toggleAttribute: (name, on) => { events.push(["attr", name, on]); },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"), {
    document: {
      querySelector: sel => sel === ".tiles" ? tiles : null,
      querySelectorAll: sel => sel === ".scroll-frame" ? [frame] : [],
      addEventListener() {},
    },
  });
  assert.deepEqual(events[0], ["scroll", "center", "nearest"]);
  assert.ok(events.some(e => e[0] === "attr"), "scroll-frame cues still refreshed");
});

for (const [label, selector] of [
  ["/field command list", ".field__entries"],
  ["capstone Result reading region", ".solo-result__reading"],
]) test(`keys scroll the ${label} when it overflows`, () => {
  let onKey;
  let prevented = 0;
  const moves = [];
  const entries = {
    scrollHeight: 1120,
    clientHeight: 360,
    style: { lineHeight: "22.5px" },
    scrollBy: (x, y) => moves.push(["by", x, y]),
    scrollTo: (x, y) => moves.push(["to", x, y]),
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"), {
    getComputedStyle: el => el.style,
    document: {
      querySelectorAll: () => [],
      querySelector: s => s === selector ? entries : null,
      addEventListener: (event, handler) => { if (event === "keydown") onKey = handler; },
    },
  });

  onKey({ key: "ArrowDown", preventDefault: () => { prevented++; } });
  onKey({ key: "PageDown", preventDefault: () => { prevented++; } });
  onKey({ key: "End", preventDefault: () => { prevented++; } });
  assert.deepEqual(moves, [["by", 0, 67.5], ["by", 0, 337.5], ["to", 0, 1120]]);
  assert.equal(prevented, 3);

  entries.scrollHeight = 362;   // <= 2 px overflow is ignored
  onKey({ key: "ArrowDown", preventDefault: () => { prevented++; } });
  assert.equal(moves.length, 3);
  assert.equal(prevented, 3);
});

const regionState = (scrollTop, clientHeight, scrollHeight, lineHeight, visible = true) =>
  ({ scrollTop, clientHeight, scrollHeight, lineHeight, visible });

test("QA10a panelScrollState aggregates visibility and both exhausted directions", () => {
  assert.equal(typeof k.panelScrollState, "function");
  const hidden = regionState(20, 100, 300, 20, false);
  const fitting = regionState(0, 100, 102, 20);
  const zero = regionState(0, 0, 400, 20);
  const start = regionState(0.5, 100, 300, 20);
  const end = regionState(199.5, 100, 300, 20);
  for (const regions of [[], [hidden, fitting, zero]]) {
    assert.deepEqual(k.panelScrollState(regions), {
      shown: false, upDisabled: true, downDisabled: true,
    });
  }
  assert.deepEqual(k.panelScrollState([hidden, start]), {
    shown: true, upDisabled: true, downDisabled: false,
  });
  assert.deepEqual(k.panelScrollState([fitting, end]), {
    shown: true, upDisabled: false, downDisabled: true,
  });
  assert.deepEqual(k.panelScrollState([start, end]), {
    shown: true, upDisabled: false, downDisabled: false,
  });
});

test("QA10a nextScrollStep pages the first available region down and the last up", () => {
  assert.equal(typeof k.nextScrollStep, "function");
  const hidden = regionState(20, 100, 300, 20, false);
  const first = regionState(20, 120, 340, 20);
  const last = regionState(40, 150, 370, 25);
  const fitting = regionState(0, 100, 102, 20);
  const regions = [hidden, first, fitting, last];
  assert.deepEqual(k.nextScrollStep(regions, "down"), { index: 1, dy: 100 });
  assert.deepEqual(k.nextScrollStep(regions, "up"), { index: 3, dy: -125 });
  first.scrollTop = 220;
  last.scrollTop = 0;
  assert.deepEqual(k.nextScrollStep(regions, "down"), { index: 3, dy: 125 });
  assert.deepEqual(k.nextScrollStep(regions, "up"), { index: 1, dy: -100 });
  assert.equal(k.nextScrollStep(regions, "left"), null);
  assert.equal(k.nextScrollStep([hidden, first, fitting], "down"), null);
  assert.equal(k.nextScrollStep([hidden, last, fitting], "up"), null);
  assert.equal(k.nextScrollStep([], "down"), null);
});

// QA10a VM harness DOM contract: document/Element querySelector(All), matches, closest, contains,
// firstElementChild, parentElement, children, classList.contains, attribute get/set/remove/toggle,
// dataset, hidden/disabled, style, event registration/dispatch, dimensions, client rects,
// scrollTop/scrollBy/scrollTo, document.activeElement, createTreeWalker/createRange, and fonts.ready.
// Globals: window, document, NodeFilter, getComputedStyle, ResizeObserver, MutationObserver,
// request/cancelAnimationFrame, queueMicrotask, and the VM's normal JS built-ins.
function lessonKeys({ listRows = 0, narrationRows = 16, secondFrame = false } = {}) {
  const observers = [], queued = new Map(), moves = [], keyWrites = [], cueWrites = [];
  let nextTask = 0, mutationBatches = 0;
  const queue = fn => { queued.set(++nextTask, fn); return nextTask; };
  function mutation(target, type, attributeName = null) {
    for (const sub of observers) {
      if (sub.target !== target && !(sub.options.subtree && sub.target.contains(target))) continue;
      if (!sub.options[type]) continue;
      if (attributeName && sub.options.attributeFilter &&
          !sub.options.attributeFilter.includes(attributeName)) continue;
      sub.pending.push({ target, type, attributeName, addedNodes: type === "childList"
        ? target.children.slice(-1) : [], removedNodes: [] });
    }
  }

  class El {
    constructor(name, attrs = {}, style = {}, height = 120, line = 20) {
      this.name = name;
      this.tagName = name === "document" ? "#DOCUMENT" : "DIV";
      this.attrs = new Map(Object.entries(attrs));
      this.dataset = {};
      for (const [key, val] of this.attrs) {
        if (key.startsWith("data-")) this.dataset[key.slice(5).replace(/-([a-z])/g,
          (_, c) => c.toUpperCase())] = val;
      }
      this.style = new Proxy({ overflowY: "visible", lineHeight: line + "px",
        display: "block", visibility: "visible", ...style }, {
        set: (styles, key, value) => { styles[key] = value; mutation(this, "attributes", "style");
          return true; },
      });
      this.height = height;
      this.line = line;
      this.clientTop = 0;
      this.top = 0;
      this.children = [];
      this.events = new Map();
      this.classList = { contains: cls => (this.getAttribute("class") || "").split(" ")
        .includes(cls) };
    }
    get firstElementChild() { return this.children[0] || null; }
    get hidden() { return this.hasAttribute("hidden"); }
    set hidden(value) { this.toggleAttribute("hidden", value); }
    get disabled() { return this.hasAttribute("disabled"); }
    set disabled(value) { this.toggleAttribute("disabled", value); }
    get clientHeight() { return this.closest("[hidden]") ? 0 : this.height; }
    get clientWidth() { return this.clientHeight ? 300 : 0; }
    get scrollHeight() {
      return this.closest("[hidden]") ? 0 : Math.max(this.clientHeight,
        this.children.length * this.line);
    }
    get scrollTop() { return this.top; }
    set scrollTop(value) {
      moves.push([this.name, value - this.top]);
      const next = Math.max(0, Math.min(this.scrollHeight - this.clientHeight, value));
      if (next !== this.top) { this.top = next; this.dispatchEvent({ type: "scroll" }); }
    }
    scrollBy(x, y) { this.scrollTop += typeof x === "object" ? x.top : y; }
    scrollTo(x, y) { this.scrollTop = typeof x === "object" ? x.top : y; }
    getBoundingClientRect() {
      return { top: 0, left: 0, bottom: this.clientHeight, right: this.clientWidth,
        width: this.clientWidth, height: this.clientHeight };
    }
    getClientRects() { return this.clientHeight ? [this.getBoundingClientRect()] : []; }
    getAttribute(attr) { return this.attrs.get(attr) ?? null; }
    hasAttribute(attr) { return this.attrs.has(attr); }
    setAttribute(attr, value) {
      if (this.hasAttribute("data-page-key")) keyWrites.push([this.name, attr, value]);
      if (this.classList.contains("scroll-frame")) cueWrites.push([this.name, attr, value]);
      this.attrs.set(attr, String(value));
      mutation(this, "attributes", attr);
    }
    removeAttribute(attr) {
      if (this.hasAttribute("data-page-key")) keyWrites.push([this.name, attr, false]);
      if (this.classList.contains("scroll-frame")) cueWrites.push([this.name, attr, false]);
      if (this.attrs.delete(attr)) mutation(this, "attributes", attr);
    }
    toggleAttribute(attr, force = !this.hasAttribute(attr)) {
      if (force) this.setAttribute(attr, "");
      else this.removeAttribute(attr);
      return force;
    }
    addEventListener(type, fn) {
      if (!this.events.has(type)) this.events.set(type, []);
      this.events.get(type).push(fn);
    }
    dispatchEvent(event) { for (const fn of this.events.get(event.type) || []) fn(event); }
    appendChild(child) { child.parentElement = this; this.children.push(child);
      mutation(this, "childList"); return child; }
    contains(other) { return this === other || this.children.some(el => el.contains(other)); }
    matches(selector) {
      return selector.split(",").some(part => {
        let ok = true;
        const rest = part.trim().replace(/:not\(([^)]+)\)/g, (_, not) => {
          ok &&= !this.matches(not);
          return "";
        }).replace(/\[([\w-]+)(?:=["']?([^"'\]]+)["']?)?\]/g, (_, key, val) => {
          ok &&= this.hasAttribute(key) && (val === undefined || this.getAttribute(key) === val);
          return "";
        }).replace(/\.([\w-]+)/g, (_, cls) => {
          ok &&= this.classList.contains(cls);
          return "";
        });
        return ok && (!rest || rest === "*" || this.tagName.toLowerCase() === rest);
      });
    }
    closest(selector) {
      return this.matches(selector) ? this : this.parentElement?.closest(selector) || null;
    }
    querySelectorAll(selector) {
      return this.children.flatMap(child =>
        [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  }

  const add = (parent, ...args) => parent.appendChild(new El(...args));
  const document = new El("document");
  document.activeElement = null;
  document.fonts = { ready: { then: queue } };
  document.createTreeWalker = () => ({ nextNode: () => null });
  document.createRange = () => ({ selectNodeContents() {}, getClientRects: () => [] });
  const panel = add(document, "panel", { class: "stage-panel" });
  panel.tagName = "SECTION";
  const list = add(panel, "list", { class: "decoder__list", "data-decode-list": "" },
    { overflowY: "auto" });
  list.tagName = "UL";
  const frame = add(panel, "frame", { class: "scroll-frame" });
  const narration = add(frame, "narration", { class: "stage-panel__body" },
    { overflowY: "auto" }, 144, 24);
  if (secondFrame) {
    const quiet = add(panel, "second frame", { class: "scroll-frame" });
    add(quiet, "nonoverflowing band", { class: "stage-panel__body" }, { overflowY: "auto" });
  }
  const foot = add(panel, "foot", { class: "stage-foot" });
  const key = direction => {
    const button = add(foot, direction, { "data-page-key": direction, hidden: "" });
    button.tagName = "BUTTON";
    return button;
  };
  const up = key("up"), down = key("down");
  const append = (el, count) => {
    for (let i = 0; i < count; i++) add(el, "row", {}, {}, el.line);
  };
  append(list, listRows);
  append(narration, narrationRows);
  const context = {
    document, NodeFilter: { SHOW_TEXT: 4 },
    getComputedStyle: el => ({ ...el.style, display: el.hidden ? "none" : el.style.display }),
    ResizeObserver: class {
      observe() {}
    },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(target, options) { observers.push({ target, options, pending: [], observer: this }); }
      disconnect() {
        for (const sub of observers.filter(s => s.observer === this)) sub.options = {};
      }
    },
    requestAnimationFrame: queue, cancelAnimationFrame: id => queued.delete(id),
    queueMicrotask: queue,
  };
  context.window = context;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"),
    context);
  function settle() {
    for (let tick = 0; tick < 20; tick++) {
      const dirty = observers.filter(sub => sub.pending.length);
      if (!dirty.length && !queued.size) return;
      for (const sub of dirty) {
        mutationBatches++;
        sub.observer.callback(sub.pending.splice(0), sub.observer);
      }
      const batch = [...queued.values()];
      queued.clear();
      for (const callback of batch) callback(tick);
    }
    assert.fail("mutation refresh did not go quiet after its own key and cue writes");
  }
  function tap(button) {
    assert.ok(!button.hidden && !button.disabled, button.name + " is not available to tap");
    button.dispatchEvent({ type: "click" });
    settle();
  }
  return { document, panel, list, narration, moves, keyWrites, cueWrites, up, down, tap, settle,
    appendDecode: count => append(list, count), batches: () => mutationBatches,
    addOutside: cls => {
      const outside = add(document, cls, { class: cls }, { overflowY: "auto" });
      append(outside, 16);
      return outside;
    },
  };
}

test("QA10a only the lesson panel owns and moves its page keys, not its scroll frames", () => {
  const h = lessonKeys({ listRows: 16, secondFrame: true });
  assert.equal(h.up.events.get("click")?.length, 1, "the up key must have one owner");
  assert.equal(h.down.events.get("click")?.length, 1, "the down key must have one owner");
  h.settle();
  // Run the band's scroll listeners separately so the frame's cue refresh can be checked
  // independently of the lesson panel owner, which is free to refresh the keys.
  for (const listener of h.narration.events.get("scroll") || []) {
    const cueCount = h.cueWrites.length;
    const keyCount = h.keyWrites.length;
    listener({ type: "scroll", target: h.narration });
    if (h.cueWrites.length !== cueCount) {
      assert.equal(h.keyWrites.length, keyCount, "the scroll-frame cue must not write lesson keys");
    }
    assert.deepEqual(h.moves, []);
  }
  h.tap(h.down);
  h.tap(h.up);
  assert.deepEqual(h.moves, [["list", 100], ["list", -100]]);
});

test("QA10a appended decode rows refresh lesson keys without a resize", () => {
  const h = lessonKeys({ narrationRows: 0 });
  h.settle();
  assert.equal(h.down.hidden, true);
  const height = h.list.clientHeight;
  h.appendDecode(16);
  h.settle();
  assert.equal(h.list.clientHeight, height);
  assert.equal(h.down.hidden, false, "overflow after append must show the keys");
  assert.equal(h.down.disabled, false);
  assert.equal(h.up.disabled, true);
});

test("QA10a the mutation observer settles after refreshing its own keys and cues", () => {
  const h = lessonKeys({ narrationRows: 0 });
  h.settle();
  const before = h.batches();
  h.appendDecode(16);
  h.settle();
  assert.ok(h.batches() > before, "a decode-only mutation must reach an observer");
  assert.equal(h.down.hidden, false);
  const stamp = [h.batches(), h.keyWrites.length];
  h.settle();
  assert.deepEqual([h.batches(), h.keyWrites.length], stamp);
});

test("QA10a page taps traverse decoder then narration, and reverse on the way up", () => {
  const h = lessonKeys({ listRows: 16 });
  h.settle();
  h.tap(h.down);
  assert.deepEqual(h.moves, [["list", 100]], "document order starts with the decoder");
  for (let i = 0; i < 3; i++) h.tap(h.down);
  assert.equal(h.list.scrollTop, 200);
  assert.equal(h.narration.scrollTop, 240);
  assert.equal(h.down.disabled, true);
  assert.deepEqual(h.moves.map(([name]) => name),
    ["list", "list", "narration", "narration"]);
  for (let i = 0; i < 4; i++) h.tap(h.up);
  assert.deepEqual(h.moves.slice(4).map(([name]) => name),
    ["narration", "narration", "list", "list"]);
  assert.deepEqual([h.list.scrollTop, h.narration.scrollTop], [0, 0]);
  assert.equal(h.up.disabled, true);
});

test("QA10a lesson ArrowDown, PageDown and End follow the picked region; rack still scrolls", () => {
  const h = lessonKeys({ listRows: 28 });
  h.settle();
  let prevented = 0;
  function press(key) {
    h.document.dispatchEvent({ type: "keydown", key, preventDefault: () => { prevented++; } });
    h.settle();
  }
  for (const key of ["ArrowDown", "PageDown", "End"]) press(key);
  assert.deepEqual(h.moves.slice(0, 2), [["list", 60], ["list", 100]]);
  assert.equal(h.list.scrollTop, 440, "End must reach the selected list's end");
  assert.equal(h.narration.scrollTop, 0);
  press("ArrowDown");
  assert.deepEqual(h.moves.at(-1), ["narration", 72]);
  h.panel.hidden = true;
  const outside = ["exam__body", "exam__scroll", "tiles", "rack__picker", "bandmap__entries",
    "field__entries", "solo-result__reading"];
  for (const cls of outside) {
    const region = h.addOutside(cls);
    press("PageDown");
    assert.deepEqual(h.moves.at(-1), [cls, 100]);
    assert.equal(region.scrollTop, 100);
    region.hidden = true;
  }
  assert.equal(prevented, 4 + outside.length);
});

function narrationKeys({ height, padTop, line, count, padBottom }) {
  class El {
    constructor(className, attrs = {}, styles = {}, clientHeight = 76) {
      this.classList = { contains: name => className.split(" ").includes(name) };
      this.attrs = new Map(Object.entries(attrs));
      this.styles = { overflowY: "visible", lineHeight: line + "px", visibility: "visible",
        paddingTop: "0px", paddingBottom: "0px", ...styles };
      this.style = {};
      this.clientHeight = clientHeight;
      this.clientWidth = 300;
      this.clientTop = 0;
      this.children = [];
      this.listeners = new Map();
    }
    get firstElementChild() { return this.children[0] || null; }
    hasAttribute(name) { return this.attrs.has(name); }
    toggleAttribute(name, on) {
      if (on) this.attrs.set(name, "");
      else this.attrs.delete(name);
    }
    get hidden() { return this.hasAttribute("hidden"); }
    set hidden(on) { this.toggleAttribute("hidden", on); }
    get disabled() { return this.hasAttribute("disabled"); }
    set disabled(on) { this.toggleAttribute("disabled", on); }
    matches(selector) {
      if (selector === "*") return true;
      if (selector === "[hidden]") return this.hidden;
      const key = /^\[data-page-key="(up|down)"\]$/.exec(selector);
      if (key) return this.attrs.get("data-page-key") === key[1];
      return selector.startsWith(".") && this.classList.contains(selector.slice(1));
    }
    closest(selector) {
      return this.matches(selector) ? this : this.parentElement?.closest(selector) || null;
    }
    querySelectorAll(selector) {
      return this.children.flatMap(child => [
        ...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector),
      ]);
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    append(child) { child.parentElement = this; this.children.push(child); return child; }
    addEventListener(type, callback) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(callback);
    }
    dispatch(type) {
      for (const listener of this.listeners.get(type) || []) listener({ type, target: this });
    }
    getBoundingClientRect() { return verticalRect(0, this.clientHeight); }
    getClientRects() { return this.hidden ? [] : [this.getBoundingClientRect()]; }
  }

  const verticalRect = (top, bottom) => ({ top, bottom, height: bottom - top,
    left: 0, right: 300, width: 300 });
  const document = new El("");
  const panel = document.append(new El("stage-panel stage-panel--instrument"));
  const frame = panel.append(new El("scroll-frame"));
  const band = frame.append(new El("stage-panel__body", {}, { overflowY: "auto" }, height));
  const copy = band.append(new El("scroll-copy", {}, { paddingTop: `${padTop}px` }));
  const footer = panel.append(new El("stage-foot"));
  footer.append(new El("stage-page-key", { "data-page-key": "up", hidden: "" }));
  const down = footer.append(new El("stage-page-key", { "data-page-key": "down", hidden: "" }));
  const padding = () => padBottom + (parseFloat(copy.style.paddingBottom) || 0);
  const total = () => padTop + count * line + padding();
  let scrollTop = 0;
  Object.defineProperties(band, {
    scrollHeight: { get: total },
    scrollTop: {
      get: () => scrollTop,
      set: value => {
        const next = Math.max(0, Math.min(total() - band.clientHeight, value));
        if (next === scrollTop) return;
        scrollTop = next;
        band.dispatch("scroll");
      },
    },
  });
  band.scrollTo = (x, y) => { band.scrollTop = typeof x === "object" ? x.top : y; };
  band.scrollBy = (x, y) => { band.scrollTop += typeof x === "object" ? x.top : y; };
  copy.getBoundingClientRect = () => verticalRect(-scrollTop, total() - scrollTop);

  const nodes = Array.from({ length: count }, (_, i) => ({ i, textContent: `Line ${i + 1}`,
    parentElement: copy, nodeType: 3 }));
  copy.childNodes = nodes;
  copy.textContent = nodes.map(node => node.textContent).join("\n");
  function lineRect(i) {
    return verticalRect(padTop + i * line - scrollTop, padTop + (i + 1) * line - scrollTop);
  }
  document.createTreeWalker = root => {
    let i = 0;
    return { nextNode: () => root === copy ? nodes[i++] || null : null };
  };
  document.createRange = () => {
    let selected;
    return {
      selectNodeContents: node => { selected = node; },
      getClientRects: () => selected === copy ? nodes.map(node => lineRect(node.i))
        : [lineRect(selected.i)],
    };
  };
  const frames = [];
  const context = {
    document, NodeFilter: { SHOW_TEXT: 4 }, requestAnimationFrame: fn => frames.push(fn),
    getComputedStyle: el => ({ ...el.styles, ...el.style,
      display: el.hidden ? "none" : "block",
      ...(el === copy ? { paddingBottom: `${padding()}px` } : {}) }),
  };
  context.window = context;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/scroll-keys.js"), "utf8"),
    context);

  function displayedLines() {
    const inset = /^inset\(([^)]+)\)$/.exec(copy.style.clipPath || "");
    const [top, , bottom = top] = inset ? inset[1].trim().split(/\s+/) : ["0", "0", "0"];
    const edge = copy.getBoundingClientRect();
    const length = value => parseFloat(value) * (value.endsWith("%") ? edge.height / 100 : 1);
    const whole = [], partial = [];
    for (let i = 0; i < count; i++) {
      const r = lineRect(i);
      const clipTop = edge.top + length(top), clipBottom = edge.bottom - length(bottom);
      const shownTop = Math.max(0, clipTop, r.top);
      const shownBottom = Math.min(height, clipBottom, r.bottom);
      if (shownBottom - shownTop <= 0.5) continue;
      if (r.top < -0.5 || r.bottom > height + 0.5) {
        partial.push(`line ${i + 1} at ${r.top.toFixed(2)}–${r.bottom.toFixed(2)}px`);
      }
      if (r.top >= shownTop - 0.5 && r.bottom <= shownBottom + 0.5) whole.push(i + 1);
    }
    return { whole, partial };
  }

  const off = () => down.hidden || down.disabled;
  function settle() {
    for (let i = 0; i < 2; i++) for (const fn of frames.splice(0)) fn();
  }
  settle();
  return { band, displayedLines, off, tap: () => { down.dispatch("click"); settle(); } };
}

test("A1 page taps leave no part line, the last page included", () => {
  const offenders = [];
  for (const sample of [
    { height: 150, padTop: 4, line: 24, count: 16, padBottom: 4 },
    { height: 40, padTop: 0, line: 26.1, count: 3, padBottom: 0 },
  ]) {
    const h = narrationKeys(sample);
    const label = `${sample.height}px band, ${sample.line}px lines`;
    const limit = 2 + Math.ceil((h.band.scrollHeight - h.band.clientHeight) / 10);
    let shown = h.displayedLines();
    for (let i = 1; !h.off() && i <= limit; i++) {
      const before = shown.whole;
      h.tap();
      shown = h.displayedLines();
      const position = `${label}, tap ${i} at ${h.band.scrollTop.toFixed(2)}px`;
      if (shown.partial.length) offenders.push(`${position}: part ${shown.partial.join(", ")}`);
      if (!shown.whole.some(line => !before.includes(line))) offenders.push(`${position}: empty tap`);
    }
    if (!h.off()) offenders.push(`${label}: down key still on after ${limit} taps`);
    if (!shown.whole.includes(sample.count)) offenders.push(`${label}: last line not whole`);
  }
  assert.equal(offenders.length, 0, offenders.join("\n"));
});

test("A1 the down key stays off when only padding lies below the text", () => {
  const offenders = [];
  for (const count of [6, 7]) {
    const h = narrationKeys({ height: 150, padTop: 4, line: 24, count, padBottom: 6 });
    const room = h.band.scrollHeight - h.band.clientHeight;
    const whole = h.displayedLines().whole.length;
    if (count === 6 && whole !== count)
      offenders.push(`150px band, 6 × 24px lines, ${room}px room: ${whole} lines whole`);
    if (h.off() !== (count === 6))
      offenders.push(`150px band, ${count} × 24px lines, ${room}px room: ` +
        `down key ${h.off() ? "off" : "enabled"}`);
  }
  assert.equal(offenders.length, 0, offenders.join("\n"));
});
