// ABOUTME: Tests the capture panel's request ordering and confirmed status display.
// ABOUTME: Holds browser replies independently so the tests use no clock or radio.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const tune = { hz: 433921017, gain: "19.7" };
const idle = { state: "idle", confirmed: tune };
const recording = { state: "recording", run_id: "run", confirmed: tune, tune };
const settled = () => new Promise(resolve => setImmediate(resolve));

function element(tag = "div") {
  let text = "";
  return {
    tagName: tag.toUpperCase(),
    children: [],
    dataset: {},
    hidden: false,
    disabled: false,
    get firstChild() { return this.children[0] || null; },
    get textContent() {
      return text + this.children.map(child => child.textContent).join("");
    },
    set textContent(value) { text = String(value ?? ""); this.children.length = 0; },
    append(...children) {
      this.children.push(...children.map(child =>
        typeof child === "string" ? { textContent: child } : child));
    },
    appendChild(child) { this.append(child); return child; },
    removeChild(child) { this.children.splice(this.children.indexOf(child), 1); },
    replaceChildren(...children) { this.textContent = ""; this.append(...children); },
    setAttribute(name, value) { this[name] = String(value); },
    addEventListener(type, listener) { this[`on${type}`] = listener; },
    tap() {
      assert.equal(this.disabled, false);
      assert.equal(typeof this.onclick, "function", "the button needs a click handler");
      return this.onclick({ target: this, currentTarget: this, preventDefault() {} });
    },
  };
}

function view(initial = idle) {
  const nodes = {
    start: element("button"), stop: element("button"), state: element("p"),
    tune: element("p"), saved: element("p"), clips: element("ul"),
  };
  const waiting = [];
  const timers = [];
  const confirms = [];
  const confirm = message => { confirms.push(message); return false; };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/capture.js"), "utf8"), {
    document: {
      hidden: false,
      createElement: element,
      createTextNode: textContent => ({ textContent }),
      querySelector(selector) {
        return selector === "#capture-status" ? { textContent: JSON.stringify(initial) }
          : { querySelector: attr => nodes[attr.slice("[data-capture-".length, -1)] };
      },
    },
    window: { addEventListener() {}, confirm },
    confirm,
    AbortSignal,
    fetch(url, options = {}) {
      return new Promise(resolve => waiting.push({
        url, options,
        reply: (body, ok = true, status = ok ? 200 : 409) =>
          resolve({ ok, status, json: async () => body }),
      }));
    },
    setInterval(listener) { timers.push(listener); },
  });
  return { nodes, waiting, confirms, poll: timers[0], next: () => waiting.shift() };
}

test("opening capture sends only a read and Record posts the exact dial confirmation", async () => {
  const p = view();
  assert.equal(p.waiting.length, 0);
  p.poll();
  const status = p.next();
  assert.equal(status.url, "/api/capture");
  assert.equal(status.options.method, undefined);
  status.reply(idle);
  await settled();
  assert.equal(p.nodes.state.textContent, "Ready to record");
  p.nodes.start.tap();
  const start = p.next();
  assert.equal(start.url, "/api/capture/start");
  assert.equal(start.options.method, "POST");
  assert.deepEqual(JSON.parse(start.options.body), tune);
  start.reply(recording);
  await settled();
  assert.equal(p.nodes.state.textContent, "Recording…");
});

test("Stop during an opening fences both the late Start reply and an older poll", async () => {
  const p = view();
  p.poll();
  const poll = p.next();
  p.nodes.start.tap();
  const start = p.next();
  assert.equal(p.nodes.stop.disabled, false);
  p.nodes.stop.tap();
  const stop = p.next();
  assert.equal(stop.url, "/api/capture/stop");
  stop.reply({ ...recording, state: "stopped" });
  start.reply(recording);
  poll.reply(idle);
  await settled();
  assert.equal(p.nodes.state.textContent, "Capture stopped");
});

test("a saved result replaces the refusal for a run that had been busy", async () => {
  const p = view();
  p.nodes.start.tap();
  p.next().reply({ ...recording, reason: "A capture is already in progress" }, false);
  await settled();
  assert.equal(p.nodes.state.textContent, "A capture is already in progress");
  p.poll();
  p.next().reply({ ...recording, state: "saved", last_saved: { id: "clip" } });
  await settled();
  assert.equal(p.nodes.state.textContent, "Capture saved");
  assert.equal(p.nodes.saved.hidden, false);
});

test("a save can be discarded until the commit is admitted", () => {
  const state = { ...recording, state: "saving" };
  const saving = view(state).nodes;
  assert.equal(saving.stop.textContent, "Stop and discard");
  assert.equal(saving.stop.disabled, false);
  const committing = view({ ...state, finishing: true }).nodes;
  assert.equal(committing.state.textContent, "Finishing save…");
  assert.equal(committing.stop.disabled, true);
});

const clipA = { id: `c-20261202t012345z-${"a".repeat(32)}`, bytes: 1048576 };
const clipB = { id: `c-20261202t172801z-${"b".repeat(32)}`, bytes: 2097152 };
const clipC = { id: `c-20261202t215036z-${"c".repeat(32)}`, bytes: 3145728 };
const withClips = { ...idle, clips: [clipA, clipB] };
const question = "Delete this clip? It can't be undone.";

function button(node, label) {
  if (node.hidden) return undefined;
  if (node.tagName === "BUTTON" && node.textContent.trim() === label) return node;
  for (const child of node.children || []) {
    const found = button(child, label);
    if (found) return found;
  }
}

function tap(node, label) {
  const control = button(node, label);
  assert.ok(control, `expected a visible ${label} button`);
  control.tap();
}

function rows(panel, count) {
  const list = panel.nodes.clips;
  assert.equal(list.children.length, count, "expected one list row per clip");
  assert.ok(list.children.every(row => row.tagName === "LI"));
  return list.children;
}

function textParts(node) {
  return [node.textContent, ...(node.children || []).flatMap(textParts)];
}

function assertTime(row, clip) {
  const stamp = /c-(\d{4})(\d{2})(\d{2})t(\d{2})(\d{2})/.exec(clip.id);
  assert.ok(stamp, "expected a timestamp in the clip id");
  const [year, month, day, hour, minute] = stamp.slice(1).map(Number);
  const local = new Date(Date.UTC(year, month - 1, day, hour, minute));
  const candidates = [[hour, minute], [local.getHours(), local.getMinutes()]];
  const parts = textParts(row);
  const matches = candidates.some(([h, m]) => {
    const mm = String(m).padStart(2, "0");
    const time = new RegExp(`(?<!\\d)0?(?:${h}|${h % 12 || 12}):${mm}(?!\\d)`);
    return parts.some(part => time.test(part));
  });
  assert.ok(matches, `expected the clip time in ${JSON.stringify(row.textContent)}`);
}

test("saved clips render one row each with a Delete button, and a status without clips empties the list", async () => {
  const p = view(withClips);
  assert.equal(p.waiting.length, 0);
  const [first, second] = rows(p, 2);
  for (const row of [first, second]) assert.ok(button(row, "Delete"));
  assertTime(first, clipA);
  assertTime(second, clipB);
  const firstSize = /\b(?:1[, .]?048[, .]?576|1[, .]?024(?:[.,]\d+)?\s*Ki?B|1(?:[.,]\d+)?\s*Mi?B)\b/i;
  const secondSize = /\b(?:2[, .]?097[, .]?152|2[, .]?048(?:[.,]\d+)?\s*Ki?B|2(?:[.,]\d+)?\s*Mi?B)\b/i;
  assert.ok(textParts(first).some(part => firstSize.test(part)), "expected the first clip size");
  assert.ok(textParts(second).some(part => secondSize.test(part)), "expected the second clip size");

  p.poll();
  const request = p.next();
  assert.ok(request, "expected the usual capture status poll");
  assert.equal(request.url, "/api/capture");
  request.reply(idle);
  await settled();
  rows(p, 0);
});

test("Delete asks to confirm in the page and sends nothing until confirmed", async () => {
  const p = view(withClips);
  const [first] = rows(p, 2);
  tap(first, "Delete");
  await settled();

  const [confirming, untouched] = rows(p, 2);
  assert.ok(confirming.textContent.includes(question));
  assert.ok(button(confirming, "Delete") && button(confirming, "Keep"));
  assert.ok(button(untouched, "Delete") && !button(untouched, "Keep"));
  assert.deepEqual(p.confirms, []);
  assert.deepEqual(p.waiting, []);

  p.poll();
  const request = p.next();
  assert.ok(request, "expected a capture status poll while confirming");
  assert.equal(request.url, "/api/capture");
  request.reply(withClips);
  await settled();
  const [afterPoll] = rows(p, 2);
  assert.ok(afterPoll.textContent.includes(question) && button(afterPoll, "Keep"));
  assert.deepEqual(p.waiting, []);
});

test("Keep cancels the delete and sends nothing", async () => {
  const p = view(withClips);
  const [first] = rows(p, 2);
  tap(first, "Delete");
  const [confirming] = rows(p, 2);
  tap(confirming, "Keep");
  await settled();

  const [kept, other] = rows(p, 2);
  assert.ok(button(kept, "Delete") && button(other, "Delete"));
  assert.ok(!button(kept, "Keep") && !kept.textContent.includes(question));
  assertTime(kept, clipA);
  assert.deepEqual(p.waiting, []);
});

function confirmSecond(p) {
  const [, second] = rows(p, 2);
  tap(second, "Delete");
  assert.deepEqual(p.waiting, []);
  const [, confirming] = rows(p, 2);
  tap(confirming, "Delete");
  assert.equal(p.waiting.length, 1);
  const request = p.next();
  assert.ok(request, "expected the confirmed delete request");
  assert.equal(request.url, "/api/capture/delete");
  assert.equal(request.options.method, "POST");
  assert.equal(typeof request.options.body, "string");
  assert.doesNotThrow(() => JSON.parse(request.options.body));
  assert.deepEqual(JSON.parse(request.options.body), { id: clipB.id });
  return request;
}

test("confirming sends one delete for that clip and takes the list from the reply", async () => {
  const p = view(withClips);
  confirmSecond(p).reply({ deleted: clipB.id, clips: [clipC] });
  await settled();

  const [remaining] = rows(p, 1);
  assertTime(remaining, clipC);
  assert.ok(button(remaining, "Delete"));
  assert.deepEqual(p.waiting, []);
});

test("a refused delete shows its reason and keeps the listed clips", async () => {
  const p = view(withClips);
  const reason = "Capture storage is busy";
  confirmSecond(p).reply({ deleted: null, reason, clips: [clipA, clipB] }, false, 503);
  await settled();

  assert.ok(p.nodes.state.textContent.includes(reason));
  const [first, second] = rows(p, 2);
  assertTime(first, clipA);
  assertTime(second, clipB);
  assert.ok(button(first, "Delete") && button(second, "Delete"));
  assert.deepEqual(p.waiting, []);
});

test("a full-store Record refusal points the learner at Delete", async () => {
  for (const detail of ["25 MB capture quota", "keep 64 MiB free"]) {
    const p = view(withClips);
    p.nodes.start.tap();
    const request = p.next();
    assert.ok(request, "expected a record request");
    assert.equal(request.url, "/api/capture/start");
    const reason = `Capture storage is full: ${detail}`;
    request.reply({ ...withClips, reason }, false, 507);
    await settled();

    assert.equal(p.nodes.state.textContent, `${reason} Delete a saved clip to make room.`);
    for (const row of rows(p, 2)) assert.ok(button(row, "Delete"));
  }
});

test("confirming a clip keeps that clip's time and size visible beside the question", async () => {
  const p = view(withClips);
  const [, second] = rows(p, 2);
  tap(second, "Delete");
  await settled();

  const [untouched, confirming] = rows(p, 2);
  assert.ok(confirming.textContent.includes(question));
  assertTime(confirming, clipB);
  const secondSize = /\b(?:2[, .]?097[, .]?152|2[, .]?048(?:[.,]\d+)?\s*Ki?B|2(?:[.,]\d+)?\s*Mi?B)\b/i;
  assert.ok(textParts(confirming).some(part => secondSize.test(part)),
    "expected clipB's size in its confirm row");
  assert.ok(button(confirming, "Delete") && button(confirming, "Keep"));
  assertTime(untouched, clipA);
  assert.deepEqual(p.waiting, []);
});

test("two clips saved 20 s apart in one minute show different labels in the list and in the confirm row", async () => {
  const p = view({ ...idle, clips: [
    { id: `c-20261202t172801z-${"a".repeat(32)}`, bytes: 4_500_000 },
    { id: `c-20261202t172821z-${"b".repeat(32)}`, bytes: 4_500_000 },
  ] });

  function clipLabel(row) {
    const children = row.children;
    const meta = [...children, ...children.flatMap(child => child.children || [])]
      .find(child => child.className === "capture__clip-meta");
    assert.ok(meta, "expected a clip label in the row");
    return meta.textContent;
  }

  const [first, second] = rows(p, 2);
  const firstLabel = clipLabel(first);
  const secondLabel = clipLabel(second);
  assert.notEqual(firstLabel, secondLabel,
    `expected different list labels, got ${JSON.stringify(firstLabel)} and ${JSON.stringify(secondLabel)}`);
  assert.match(firstLabel, /\b17:28:01 UTC\b/);
  assert.match(secondLabel, /\b17:28:21 UTC\b/);

  tap(second, "Delete");
  await settled();

  const [untouched, confirming] = rows(p, 2);
  assert.ok(textParts(confirming).includes(question), "expected the delete question in the second row");
  const untouchedLabel = clipLabel(untouched);
  const confirmLabel = clipLabel(confirming);
  assert.notEqual(untouchedLabel, confirmLabel,
    `expected different labels during confirmation, got ${JSON.stringify(untouchedLabel)} and ${JSON.stringify(confirmLabel)}`);
  assert.match(untouchedLabel, /\b17:28:01 UTC\b/);
  assert.match(confirmLabel, /\b17:28:21 UTC\b/);
  assert.deepEqual(p.waiting, []);
});

test("while a confirmed delete is pending, its controls disable and a second tap sends no second POST", async () => {
  const p = view(withClips);
  const [, second] = rows(p, 2);
  tap(second, "Delete");
  const [, confirming] = rows(p, 2);
  tap(confirming, "Delete");

  const deleteRequests = () => p.waiting.filter(req => req.url === "/api/capture/delete").length;
  assert.equal(deleteRequests(), 1);
  const [, pendingRow] = rows(p, 2);
  const confirmDelete = button(pendingRow, "Delete");
  const keep = button(pendingRow, "Keep");
  assert.ok(confirmDelete && keep);
  assert.equal(confirmDelete.disabled, true);
  assert.equal(keep.disabled, true);
  confirmDelete.onclick({
    target: confirmDelete,
    currentTarget: confirmDelete,
    preventDefault() {},
  });
  assert.equal(deleteRequests(), 1);

  p.next().reply({ deleted: clipB.id, clips: [clipA] });
  await settled();
  const [remaining] = rows(p, 1);
  assertTime(remaining, clipA);
  assert.deepEqual(p.waiting, []);
});
