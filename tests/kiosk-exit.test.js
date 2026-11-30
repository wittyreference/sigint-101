// ABOUTME: Exercises Home's two-tap Exit in the kiosk shell.
// ABOUTME: Advances a fake clock and counts form submissions without closing a browser.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const source = readFileSync(require.resolve("../sigint101/templates/base.html"), "utf8");

function homeExit({ javascript = true } = {}) {
  const formMarkup = source.match(/<form class="statusbar__exit"[^>]*>([\s\S]*?)<\/form>/)[1];
  const nativeSubmit = /<button[^>]*\btype="submit"/.test(formMarkup);
  const button = new EventTarget();
  const form = new EventTarget();
  const idle = { hidden: false };
  const armed = { hidden: true };
  let now = 1000;
  let timer;
  const submissions = [];

  // Model button activation's default action and record any extra scripted submit attempt.
  form.requestSubmit = () => submissions.push("scripted");
  form.querySelector = selector => ({
    ".btn-exit": button,
    "[data-exit-idle]": idle, "[data-exit-armed]": armed,
  })[selector];
  if (javascript) {
    for (const [, script] of source.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
      runInNewContext(script, {
        document: { querySelector: selector => selector === ".statusbar__exit" ? form : null },
        performance: { now: () => now },
        setTimeout: (fn, ms) => { timer = fn; assert.equal(ms, 3000); return 1; },
        clearTimeout: () => { timer = undefined; },
      });
    }
  }
  return {
    idle, armed, submissions,
    tap() {
      const clicked = button.dispatchEvent(new Event("click", { cancelable: true }));
      if (!clicked || !nativeSubmit) return;
      const event = new Event("submit", { cancelable: true });
      if (form.dispatchEvent(event)) submissions.push("native");
      return event;
    },
    advance(ms) { now += ms; },
    expire() { now += 3000; timer(); },
  };
}

test("Exit submits once on the first tap without JavaScript", () => {
  const exit = homeExit({ javascript: false });
  exit.tap();
  assert.deepEqual(exit.submissions, ["native"]);
});

test("Exit cancels the first submission and arming expires after three seconds", () => {
  const exit = homeExit();
  const first = exit.tap();
  assert.deepEqual(exit.submissions, []);
  assert.equal(exit.idle.hidden, true);
  assert.equal(exit.armed.hidden, false);
  assert.equal(first?.defaultPrevented, true, "The first tap must cancel the native submit");
  exit.expire();
  assert.equal(exit.idle.hidden, false);
  assert.equal(exit.armed.hidden, true);
  const afterExpiry = exit.tap();
  assert.equal(afterExpiry.defaultPrevented, true);
  assert.deepEqual(exit.submissions, []);
});

test("Exit confirming tap submits exactly once through the button's default action", () => {
  const exit = homeExit();
  exit.tap();
  exit.advance(100);
  exit.tap();
  assert.deepEqual(exit.submissions, ["native"]);
  assert.equal(exit.idle.hidden, false);
  assert.equal(exit.armed.hidden, true);
});
