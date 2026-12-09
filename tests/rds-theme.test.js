// ABOUTME: Exercises the paired Lesson 12 waterfall through its DOM and fetch boundaries.
// ABOUTME: Models just the canvas operations needed to inspect held pixels without a browser.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");

function element(children = {}) {
  const el = new EventTarget();
  const attrs = new Map();
  return Object.assign(el, {
    observers: [],
    querySelector: (sel) => children[sel] || null,
    closest: () => null,
    setAttribute(name, value) {
      attrs.set(name, String(value));
      for (const { callback, attributeFilter } of el.observers) {
        if (attributeFilter.includes(name)) {
          queueMicrotask(() => callback([{ target: el, attributeName: name }]));
        }
      }
    },
    getAttribute: (name) => attrs.get(name) ?? null,
    click: () => el.dispatchEvent(new Event("click")),
  });
}

function raster() {
  const canvas = { width: 760, height: 12 };
  let pixels = Array.from({ length: canvas.height }, () => []);
  const ctx = {
    fillStyle: "",
    fillRect(x, y, w, h) {
      const rgb = this.fillStyle[0] === "#"
        ? this.fillStyle.slice(1).match(/../g).map((n) => parseInt(n, 16))
        : this.fillStyle.match(/\d+/g).map(Number);
      for (let dy = y; dy < Math.min(y + h, canvas.height); dy++) {
        for (let dx = x; dx < Math.min(x + w, canvas.width); dx++) pixels[dy][dx] = rgb;
      }
    },
    drawImage(source, x, y) {
      assert.equal(source, canvas);
      assert.equal(x, 0);
      pixels = pixels.map((row, i) => (i < y ? row : pixels[i - y]).slice());
    },
  };
  canvas.getContext = () => ctx;
  return { canvas, pixels: () => pixels };
}

const settled = () => new Promise((resolve) => setImmediate(resolve));

test("a held FM sweep repaints in red-night without changing the reading or requests", async () => {
  const { canvas, pixels } = raster();
  const app = element();
  app.setAttribute("data-theme", "sunlight");
  const badge = element();
  const wrap = element({ "canvas.waterfall": canvas, "[data-rds-wf-badge]": badge });
  wrap.setAttribute("data-rds-waterfall", "");
  const panel = element();
  const toggle = element();
  const dial = { textContent: "107.9 MHz" };
  const requests = new Map();
  const timers = new Set();
  const center = 107_900_000;
  const replies = {
    "/api/tuning": { tuned: true },
    "/api/rds": { available: true, freq_hz: center, station: { ps: "TEST FM" } },
    "/api/spectrum": {
      available: true, center, freq_low: center - 25_000, freq_high: center + 25_000,
      rows: [{ ts: "first", dbm: [null, -88, -38] }, { ts: "second", dbm: [-38, null, -88] }],
    },
  };
  const context = vm.createContext({
    document: {
      currentScript: element(),
      querySelector: (sel) => ({ ".app": app, "[data-rds-freq]": dial })[sel] || null,
      querySelectorAll: (sel) => ({
        ".waterfall-wrap": [wrap], "[data-rds-waterfall]": [wrap],
        "[data-rds-panel]": [panel], "[data-rds-mode-toggle]": [toggle],
      })[sel] || [],
    },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(target, { attributeFilter }) {
        target.observers.push({ callback: this.callback, attributeFilter });
      }
    },
    getComputedStyle: () => ({ getPropertyValue(property) {
      const night = app.getAttribute("data-theme") === "red-night";
      if (property === "--wf-bg") return night ? "#050000" : "#0a1016";
      if (property === "--wf-ramp" && night) return "#1a0000 #5c0000 #a01010 #e02020 #ff5050";
      return "";
    } }),
    setTimeout(fn) { timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    async fetch(url, opts) {
      const path = url.split("?")[0];
      const key = `${opts?.method || "GET"} ${path}`;
      requests.set(key, (requests.get(key) || 0) + 1);
      return { ok: true, json: async () => replies[path] };
    },
  });
  context.window = context;
  context.document.currentScript.setAttribute("data-lesson-id", "12");
  for (const script of ["lesson-tuning", "decoder-panel", "waterfall", "rds"]) {
    const src = readFileSync(require.resolve(`../sigint101/static/${script}.js`), "utf8");
    vm.runInContext(src, context, { filename: `${script}.js` });
  }
  await settled();
  toggle.click();
  await settled();
  toggle.click();
  await settled();

  const heldState = () => [badge.textContent, badge.className, toggle.getAttribute("data-mode"),
    toggle.getAttribute("aria-pressed"), toggle.textContent, dial.textContent];
  const held = heldState();
  assert.deepEqual(held, ["HELD", "badge badge--sample", "rds", "false", "Sweep FM", "107.9 MHz"]);
  assert.deepEqual(pixels()[0][2], [0, 0, 60], "the held measured floor starts blue in sunlight");
  const counts = new Map(requests);
  assert.deepEqual(counts, new Map([["POST /api/tuning", 1], ["GET /api/rds", 2],
    ["GET /api/spectrum", 1]]));
  const poll = [...timers];

  app.setAttribute("data-theme", "red-night");
  await settled();

  assert.deepEqual(requests, counts, "a theme change must not make a radio request");
  assert.deepEqual([...timers], poll, "the existing RDS poll must stay scheduled");
  assert.deepEqual(heldState(), held);
  const floor = [26, 0, 0], peak = [255, 80, 80], empty = [5, 0, 0];
  assert.deepEqual(pixels(), [
    ...Array(4).fill([peak, empty, floor]),
    ...Array(4).fill([empty, floor, peak]),
    ...Array(4).fill([empty, empty, empty]),
  ], "red-night must recolour both held rows and the empty band in place");
});
