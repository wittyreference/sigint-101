// ABOUTME: Tests the lesson-stage navigation rules — where a Next/Previous step lands, how each rail
// ABOUTME: pip reads, the one open post on load, and whether Complete advances or offers a retry.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const nav = require("../sigint101/static/lesson-nav.js");
const L08_PTT_LABEL = "Stopped sending, then resumed";

test("L08 navigation fixtures use the pack's ptt chip label", () => {
  const pack = readFileSync(require.resolve("../lesson_packs/08-am-vs-fm.yaml"), "utf8");
  const chip = pack.match(/^\s*- \{key: ptt, label: "([^"]+)"\}$/m);
  assert.ok(chip, "L08 must offer a ptt chip");
  assert.equal(L08_PTT_LABEL, chip[1]);
});

test("Next and Previous step one panel at a time", () => {
  assert.equal(nav.stepTo(2, 1, 6), 3);
  assert.equal(nav.stepTo(2, -1, 6), 1);
});

test("a step off either end lands nowhere", () => {
  assert.equal(nav.stepTo(0, -1, 6), -1);   // no Previous before the first stage
  assert.equal(nav.stepTo(5, 1, 6), -1);    // Next on the last stage completes instead
  assert.equal(nav.stepTo(0, 1, 0), -1);    // nothing rendered
});

test("the open stage reads active", () => {
  assert.equal(nav.pipState(2, 2, 4), "active");
});

test("every stage reached before, behind or ahead of the open one, reads done", () => {
  assert.equal(nav.pipState(0, 2, 4), "done");   // went back past it
});

test("a stage not reached yet waits", () => {
  assert.equal(nav.pipState(5, 2, 4), "ahead");
});

test("a passed predict stage with no committed call reads skipped, not done", () => {
  assert.equal(nav.pipState(2, 3, 3, 2), "skipped");
  assert.equal(nav.pipState(2, 2, 3, 2), "active");
  assert.equal(nav.pipState(1, 3, 3, 2), "done");
  assert.equal(nav.pipState(2, 3, 3, -1), "done");
});

test("revealStorageKey and read/writeRevealMark persist the lesson reveal mark", () => {
  assert.equal(nav.revealStorageKey("4"), "sigint101.revealed.4");
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => { backing.set(k, String(v)); },
  };
  assert.equal(nav.readRevealMark(storage, "4"), false);
  assert.equal(nav.writeRevealMark(storage, "4"), true);
  assert.equal(backing.get("sigint101.revealed.4"), "1");
  assert.equal(nav.readRevealMark(storage, "4"), true);
});

test("the page ignores a reveal mark written for a previous learner record", () => {
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => { backing.set(k, String(v)); },
  };
  const previous = "previous-record";
  const current = "current-record";
  assert.equal(nav.writeRevealMark(storage, "1", previous), true);
  assert.equal(nav.readRevealMark(storage, "1", previous), true);
  assert.equal(nav.readRevealMark(storage, "1", current), false);
});

test("Next and Prev walk all stages and await stage save before unhiding post-predict", async () => {
  const stages = ["frame", "demo", "predict", "observe"];
  const states = ["active", "ahead", "ahead", "ahead"];
  const pips = stages.map((name, i) => {
    const classes = new Set(["rail-pip--" + states[i]]);
    const attributes = new Map([["data-stage", name]]);
    return {
      tagName: "LI",
      getAttribute: key => attributes.get(key),
      setAttribute: (key, value) => attributes.set(key, value),
      removeAttribute: key => attributes.delete(key),
      classList: {
        contains: key => classes.has(key),
        toggle: (key, on) => on ? classes.add(key) : classes.delete(key),
      },
    };
  });
  const timeline = [];
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => {
      timeline.push("storage:" + k + "=" + v);
      backing.set(k, String(v));
    },
  };
  const focusCalls = [];
  const panels = stages.map((name, i) => {
    let _hidden = i !== 0;
    const title = { focus: options => focusCalls.push([name, _hidden, options?.preventScroll]) };
    return {
      get hidden() { return _hidden; },
      set hidden(v) {
        if (name === "observe" && _hidden && !v) timeline.push("unhide:observe");
        _hidden = v;
      },
      getAttribute: key => key === "data-stage" ? name : null,
      querySelector: selector => selector === ".stage-panel__title" ? title : null,
    };
  });
  const revealInput = { value: "" };
  const move = {};
  const navButton = direction => ({ addEventListener: (_, handler) => { move[direction] = handler; } });
  const saved = [];
  let resolveObserve;
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    localStorage: storage,
    window: { addEventListener: () => {} },
    document: {
      querySelector: s => s === ".stage"
        ? { getAttribute: key => ({ "data-lesson-id": "1", "data-reached": "0", "data-reveal-exposed": "0" }[key] ?? null) }
        : null,
      querySelectorAll: selector => ({
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [navButton("next")],
        "[data-nav='prev']": [navButton("prev")],
        "input[data-reveal-mark]": [revealInput],
      }[selector] || []),
    },
    fetch: (url, options) => {
      if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true, status: 200 });
      saved.push(options.body);
      if (options.body === "stage=observe") {
        return new Promise(resolve => { resolveObserve = () => resolve({ ok: true, status: 200 }); });
      }
      return Promise.resolve({ ok: true, status: 200 });
    },
  });
  function check(current, expected) {
    assert.equal(panels.findIndex(panel => !panel.hidden), current);
    pips.forEach((pip, i) => {
      const visible = ["active", "done", "reached", "skipped", "ahead"]
        .filter(state => pip.classList.contains("rail-pip--" + state));
      assert.deepEqual(visible, [expected[i]], stages[i]);
      assert.equal(pip.getAttribute("aria-current"), i === current ? "step" : undefined);
    });
  }
  let prevented = 0;
  move.next({ preventDefault() { prevented++; } });
  assert.equal(prevented, 1, "Next click prevents native submit when JS is active");
  check(1, ["done", "active", "ahead", "ahead"]);
  await new Promise(setImmediate);
  move.prev();
  check(0, ["active", "reached", "ahead", "ahead"]);
  await new Promise(setImmediate);
  move.next();
  await new Promise(setImmediate);
  move.next();
  check(2, ["done", "done", "active", "ahead"]);

  // Stepping across predict -> observe waits for POST /api/stage before unhiding observe.
  move.next();
  assert.equal(panels[3].hidden, true, "observe stays hidden until stage save settles");
  await new Promise(setImmediate);   // each save waits for the reply to the one before
  assert.equal(panels[3].hidden, true, "observe stays hidden while its own save is open");
  resolveObserve();
  await new Promise(setImmediate);
  check(3, ["done", "done", "skipped", "active"]);
  assert.equal(backing.get("sigint101.revealed.1"), "1");
  assert.equal(revealInput.value, "1");
  assert.deepEqual(timeline, ["storage:sigint101.revealed.1=1", "unhide:observe"],
                   "localStorage reveal mark must be written synchronously before observe unhides");
  assert.deepEqual(saved, ["stage=demo", "stage=frame", "stage=demo", "stage=predict", "stage=observe"]);
  assert.deepEqual(focusCalls, [
    ["demo", false, true], ["frame", false, true], ["demo", false, true],
    ["predict", false, true], ["observe", false, true],
  ], "each stage change focuses its visible heading with preventScroll");
});

test("Next and Prev focus the sort head only when the panel has no title", () => {
  const stages = ["demo", "try", "predict"];
  const focusCalls = [];
  const panels = stages.map((name, i) => {
    const target = kind => ({ focus: options => focusCalls.push([name, kind, options?.preventScroll]) });
    const title = name === "try" ? null : target("title");
    // Also offer the fallback on titled panels so they prove the title takes precedence.
    const head = target("sort head");
    return {
      hidden: i !== 0,
      getAttribute: key => key === "data-stage" ? name : null,
      querySelector: selector => ({ ".stage-panel__title": title, ".sort-head": head }[selector] ?? null),
    };
  });
  const pips = stages.map(name => ({
    getAttribute: key => key === "data-stage" ? name : null,
    setAttribute: () => {},
    removeAttribute: () => {},
    classList: { toggle: () => {} },
  }));
  const move = {};
  const navButton = direction => ({ addEventListener: (_, handler) => { move[direction] = handler; } });
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    document: {
      querySelector: selector => selector === ".stage"
        ? { getAttribute: key => key === "data-lesson-id" ? "5" : null }
        : null,
      querySelectorAll: selector => ({
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [navButton("next")],
        "[data-nav='prev']": [navButton("prev")],
      }[selector] || []),
    },
    fetch: () => Promise.resolve({ ok: true }),
  });

  move.next(); // Demo -> Sort
  move.next(); // Sort -> Predict
  move.prev(); // Predict -> Sort
  move.prev(); // Sort -> Demo
  assert.deepEqual(focusCalls, [
    ["try", "sort head", true], ["predict", "title", true],
    ["try", "sort head", true], ["demo", "title", true],
  ]);
});

for (const [label, failStage] of [
  ["HTTP 503", () => Promise.resolve({ ok: false, status: 503 })],
  ["network error", () => Promise.reject(new Error("offline"))],
]) {
  test("stage save failure (" + label + ") writes reveal mark before paint and survives Back + reload", async () => {
    const backing = new Map();
    const storage = {
      getItem: k => (backing.has(k) ? backing.get(k) : null),
      setItem: (k, v) => { backing.set(k, String(v)); },
    };

    function bootPage(initialStageIndex, fetchImpl) {
      const stages = ["predict", "observe", "explain"];
      const timeline = [];
      const panels = stages.map((name, i) => {
        let _hidden = i !== initialStageIndex;
        return {
          get hidden() { return _hidden; },
          set hidden(v) {
            if (name === "observe" && _hidden && !v) {
              timeline.push("unhide:observe:mark=" + storage.getItem("sigint101.revealed.7"));
            }
            _hidden = v;
          },
          getAttribute: key => key === "data-stage" ? name : null,
        };
      });
      const pips = stages.map(name => {
        const classes = new Set(["rail-pip--ahead"]);
        const attrs = new Map([["data-stage", name]]);
        return {
          getAttribute: key => attrs.get(key),
          setAttribute: (key, value) => attrs.set(key, value),
          removeAttribute: key => attrs.delete(key),
          classList: {
            contains: key => classes.has(key),
            toggle: (key, on) => on ? classes.add(key) : classes.delete(key),
          },
        };
      });
      const notice = { textContent: "", hidden: true };
      const status = { textContent: "Choose one answer", getAttribute: () => null };
      const submit = {
        disabled: true,
        classList: { contains: name => name === "btn-commit" },
        parentElement: { querySelector: s => s === "[data-choice-status]" ? status : null },
      };
      const revealInput = { value: "" };
      const radio = { checked: true };
      const formHandlers = {};
      const form = {
        elements: [submit],
        querySelector: s => {
          if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
          if (s === "input[data-reveal-mark]") return revealInput;
          return null;
        },
        addEventListener: (event, handler) => { formHandlers[event] = handler; },
      };
      const nav = {};
      const winHandlers = {};
      runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
        localStorage: storage,
        window: { addEventListener: (ev, fn) => {
          const before = winHandlers[ev];
          winHandlers[ev] = event => { if (before) before(event); fn(event); };
        } },
        document: {
          querySelector: s => s === ".stage"
            ? { getAttribute: key => ({ "data-lesson-id": "7", "data-reached": "0", "data-reveal-exposed": "0" }[key] ?? null) }
            : null,
          querySelectorAll: selector => ({
            "form[data-choice-commit]": [form],
            ".stage-panel": panels,
            ".rail-pip": pips,
            "[data-nav='next']": [{ addEventListener: (_, h) => { nav.next = h; } }],
            "[data-nav='prev']": [{ addEventListener: (_, h) => { nav.prev = h; } }],
            "[data-exposure-notice]": [notice],
            "[data-choice-status]": [status],
            "input[data-reveal-mark]": [revealInput],
          }[selector] || []),
        },
        fetch: fetchImpl,
      });
      return { panels, notice, status, revealInput, formHandlers, winHandlers, nav, timeline };
    }

    // 1. Stage save fails when stepping from predict -> observe.
    const first = bootPage(0, url => url.startsWith("/api/opened")
      ? Promise.resolve({ ok: true })
      : failStage());
    first.nav.next();
    await new Promise(setImmediate);
    assert.equal(first.panels[1].hidden, false, "learner is never blocked on failed stage save");
    assert.deepEqual(first.timeline, ["unhide:observe:mark=1"],
                     "localStorage mark must be written synchronously before observe paints");
    assert.equal(first.notice.hidden, false);
    assert.match(first.notice.textContent, /unscored/i);
    assert.equal(first.revealInput.value, "1");

    // 2. Same-document Prev back to predict keeps mark set.
    first.nav.prev();
    assert.equal(first.panels[0].hidden, false);
    assert.equal(first.revealInput.value, "1");

    // 3. Simulated Browser Back + bfcache re-entry (pageshow) keeps mark set even if input cleared.
    first.revealInput.value = "";
    first.winHandlers.pageshow();
    assert.equal(first.revealInput.value, "1");

    // 4. Full page reload after server recovers (fresh DOM with data-reveal-exposed=0).
    const reloaded = bootPage(0, () => Promise.resolve({ ok: true, status: 200 }));
    assert.equal(reloaded.revealInput.value, "1", "reload restores reveal mark from localStorage");
    reloaded.revealInput.value = "";
    reloaded.formHandlers.submit({ submitter: null, preventDefault() {} });
    assert.equal(reloaded.revealInput.value, "1", "submit re-syncs reveal mark before posting");
  });
}

for (const [failure, failSave] of [
  ["an HTTP refusal", () => Promise.resolve({ ok: false, status: 400 })],
  ["a network error", () => Promise.reject(new Error("lost connection"))],
]) {
  test("Complete stays and can retry after " + failure, async () => {
    const status = { textContent: "" };
    let click;
    const button = {
      textContent: "Complete lesson",
      parentElement: { querySelector: s => s === "[data-complete-status]" ? status : null },
      getAttribute: name => name === "data-next-href" ? "/lesson/2" : null,
      addEventListener: (event, handler) => { if (event === "click") click = handler; },
    };
    const stage = { getAttribute: name => name === "data-lesson-id" ? "1" : null };
    const doc = {
      querySelector: s => ({ ".stage": stage, "[data-complete]": button }[s] || null),
      querySelectorAll: s => s === "[data-complete]" ? [button] : [],
    };
    const page = { location: "/lesson/1" };
    const requests = [];
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
      document: doc,
      window: page,
      fetch: (url, options) => {
        if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true, status: 200 });
        requests.push([url, options.method]);
        return requests.length === 1 ? failSave() : Promise.resolve({ ok: true, status: 200 });
      },
    });

    click({ currentTarget: button });
    await new Promise(setImmediate);
    assert.equal(page.location, "/lesson/1");
    assert.equal(status.textContent, "Progress couldn't be saved");
    assert.equal(button.textContent, "Retry save");
    assert.equal(button.disabled, false);

    click({ currentTarget: button });
    await new Promise(setImmediate);
    assert.equal(page.location, "/lesson/2");
    assert.deepEqual(requests, [
      ["/api/complete?lesson_id=1", "POST"],
      ["/api/complete?lesson_id=1", "POST"],
    ]);
  });
}

test("Complete and final Next stamp the completion at the click", async () => {
  function boot(withClock, finalNext) {
    let now = 0, click;
    const requests = [];
    const button = {
      parentElement: { querySelector: () => null },
      getAttribute: name => name === "data-next-href" ? "/lesson/2" : null,
      addEventListener: (event, handler) => { if (event === "click") click = handler; },
    };
    const stage = { getAttribute: name => name === "data-lesson-id" ? "1" : null };
    const done = { hidden: false, getAttribute: () => "explain" };
    const scope = {
      location: "/lesson/1",
      document: {
        querySelector: selector => ({
          ".stage": stage,
          'meta[name="sigint101-clock"]': { getAttribute: () => "abc12345 1000" },
        })[selector] || null,
        querySelectorAll: selector => ({
          ".stage-panel": [done],
          [finalNext ? "[data-nav='next']" : "[data-complete]"]: [button],
        })[selector] || [],
      },
      performance: { timeOrigin: 0, now: () => now },
      fetch(url, options) {
        if (url.startsWith("/api/complete")) requests.push([url, options.method]);
        return Promise.resolve({ ok: true, status: 200 });
      },
    };
    scope.window = scope;
    if (withClock) {
      runInNewContext(readFileSync(require.resolve("../sigint101/static/action-clock.js"), "utf8"),
                      scope);
    }
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"),
                    scope);
    return {
      requests, scope,
      press() { now = 125; click({ currentTarget: button, preventDefault() {} }); },
    };
  }

  const legacy = boot(false, false);
  legacy.press();
  await new Promise(setImmediate);
  assert.deepEqual(legacy.requests, [["/api/complete?lesson_id=1", "POST"]]);
  assert.equal(legacy.scope.location, "/lesson/2");

  const stamped = [boot(true, false), boot(true, true)];
  for (const p of stamped) p.press();
  await new Promise(setImmediate);
  assert.ok(stamped.every(p => p.scope.location === "/lesson/2"));
  assert.deepEqual(stamped.map(p => p.requests), [
    [["/api/complete?lesson_id=1&epoch=abc12345&at=1125", "POST"]],
    [["/api/complete?lesson_id=1&epoch=abc12345&at=1125", "POST"]],
  ]);
});

// A lesson page as lesson-nav.js sees it: one stage element, Next and Prev, every fetch recorded.
function loadLesson(stageEl) {
  const requests = [];
  const handlers = {};
  const navButton = direction => ({
    addEventListener: (_, handler) => { handlers[direction] = handler; },
  });
  const panels = ["frame", "demo"].map((name, i) => ({
    hidden: i !== 0, getAttribute: key => key === "data-stage" ? name : null,
  }));
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    document: {
      querySelector: selector => selector === ".stage" ? stageEl : null,
      querySelectorAll: selector => ({
        ".stage-panel": stageEl ? panels : [],
        "[data-nav='next']": [navButton("next")],
        "[data-nav='prev']": [navButton("prev")],
      }[selector] || []),
    },
    fetch: (url, options) => { requests.push([url, options]); return Promise.resolve({ ok: true }); },
  });
  return { requests, handlers };
}

test("a lesson page posts its open once, when it loads", () => {
  const page = loadLesson({ getAttribute: key => key === "data-lesson-id" ? "7" : "0" });
  const opens = page.requests.filter(([url]) => url.startsWith("/api/opened"));
  assert.equal(opens.length, 1);
  const [url, options] = opens[0];
  assert.equal(url, "/api/opened?lesson_id=7");
  assert.equal(options.method, "POST");
  assert.equal(options.keepalive, true);
  page.handlers.next();
  page.handlers.prev();
  assert.equal(page.requests.filter(([u]) => u.startsWith("/api/opened")).length, 1,
               "stepping through the lesson must not post the open again");
});

test("a page with no lesson stage posts no open", () => {
  assert.deepEqual(loadLesson(null).requests, []);
});

test("a failed open post is swallowed, so the lesson still runs", async () => {
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    document: {
      querySelector: selector => selector === ".stage"
        ? { getAttribute: key => key === "data-lesson-id" ? "3" : "0" } : null,
      querySelectorAll: () => [],
    },
    fetch: () => Promise.reject(new Error("lost connection")),
  });
  await new Promise(setImmediate);
});

test("Commit follows radio selection and a submit without a choice is blocked except Skip", () => {
  const handlers = {};
  const submit = { disabled: true };
  let readyAttr = null;
  const status = { textContent: "", getAttribute: name => name === "data-ready-text" ? readyAttr : null };
  submit.parentElement = { querySelector: () => status };
  const radio = { checked: true };
  const form = {
    elements: [submit],
    querySelector: () => radio.checked ? radio : null,
    addEventListener: (event, handler) => { handlers[event] = handler; },
  };
  submit.classList = { contains: name => name === "btn-commit" };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    document: {
      querySelectorAll: selector => selector === "form[data-choice-commit]" ? [form] : [],
      querySelector: () => null,
    },
    window: { addEventListener: () => {} },
  });
  assert.equal(submit.disabled, false, "a restored selection should be ready at startup");
  assert.equal(status.textContent, "Choice set. Ready to lock in.");

  readyAttr = "Choice set. Ready to commit.";
  handlers.change();
  assert.equal(status.textContent, "Choice set. Ready to commit.");

  readyAttr = null;
  radio.checked = false;
  handlers.change();
  assert.equal(submit.disabled, true);
  assert.equal(status.textContent, "Choose one answer");
  let prevented = 0;
  const attempt = submitter => handlers.submit({ submitter, preventDefault() { prevented++; } });
  attempt(submit);
  assert.equal(prevented, 1);
  attempt({ formNoValidate: true });
  assert.equal(prevented, 1, "Skip must work without a choice");

  radio.checked = true;
  handlers.change();
  attempt(submit);
  assert.equal(prevented, 1);
  assert.equal(submit.disabled, false);
});

test("failed progress read on unrevealed lesson does not persist localStorage reveal mark", () => {
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => { backing.set(k, String(v)); },
  };
  const revealInput = { value: "" };
  const stages = ["frame", "predict", "observe"];
  const panels = stages.map((name, i) => ({
    hidden: i !== 0,
    getAttribute: key => key === "data-stage" ? name : null,
  }));
  const pips = stages.map(name => ({
    getAttribute: key => key === "data-stage" ? name : null,
    setAttribute: () => {},
    removeAttribute: () => {},
    classList: { toggle: () => {} },
  }));
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    localStorage: storage,
    window: { addEventListener: () => {} },
    document: {
      querySelector: s => s === ".stage"
        ? {
          getAttribute: key => ({
            "data-lesson-id": "9",
            "data-reached": "0",
            "data-reveal-exposed": "0",
            "data-exposure-unverified": "1",
          }[key] ?? null),
        }
        : null,
      querySelectorAll: selector => ({
        ".stage-panel": panels,
        ".rail-pip": pips,
        "input[data-reveal-mark]": [revealInput],
      }[selector] || []),
    },
    fetch: () => Promise.resolve({ ok: true, status: 200 }),
  });
  assert.equal(backing.has("sigint101.revealed.9"), false,
               "exposure_unverified alone must never write a permanent localStorage reveal mark");
  assert.equal(revealInput.value, "1", "current page still sends exposure_unverified=1");
});

test("exposed fast path unhides post-predict stages synchronously without awaiting /api/stage", async () => {
  for (const [label, attrs] of [
    ["data-reveal-exposed=1", { "data-lesson-id": "4", "data-reached": "0", "data-reveal-exposed": "1" }],
    ["data-reached past predict", { "data-lesson-id": "4", "data-reached": "2", "data-reveal-exposed": "0" }],
  ]) {
    const stages = ["try", "predict", "observe", "explain"];
    const panels = stages.map((name, i) => ({
      hidden: i !== 1, // start on predict
      getAttribute: key => key === "data-stage" ? name : null,
    }));
    const pips = stages.map(name => ({
      getAttribute: key => key === "data-stage" ? name : null,
      setAttribute: () => {},
      removeAttribute: () => {},
      classList: { toggle: () => {} },
    }));
    const nav = {};
    const saved = [], settle = [];
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
      window: { addEventListener: () => {} },
      document: {
        querySelector: s => s === ".stage" ? { getAttribute: key => attrs[key] ?? null } : null,
        querySelectorAll: selector => ({
          ".stage-panel": panels,
          ".rail-pip": pips,
          "[data-nav='next']": [{ addEventListener: (_, h) => { nav.next = h; } }],
          "[data-nav='prev']": [{ addEventListener: (_, h) => { nav.prev = h; } }],
        }[selector] || []),
      },
      fetch: (url, opts) => {
        if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true });
        saved.push(opts.body);
        return new Promise(resolve => settle.push(() => resolve({ ok: true })));
      },
    });
    nav.next();
    assert.equal(panels[2].hidden, false, label + ": observe must open synchronously");
    nav.next();
    assert.equal(panels[3].hidden, false, label + ": explain must open synchronously");
    assert.deepEqual(saved, ["stage=observe"], label + ": the next save waits for the reply");
    settle.shift()();
    await new Promise(setImmediate);
    assert.deepEqual(saved, ["stage=observe", "stage=explain"], label);
  }
});

test("pending-save edges: second Next ignored, Prev cancels pending reveal, timeout falls through", async () => {
  function bootPending(extraContext = {}) {
    const stages = ["try", "predict", "observe"];
    const panels = stages.map((name, i) => ({
      hidden: i !== 1, // start on predict
      getAttribute: key => key === "data-stage" ? name : null,
    }));
    const pips = stages.map(name => ({
      getAttribute: key => key === "data-stage" ? name : null,
      setAttribute: () => {},
      removeAttribute: () => {},
      classList: { toggle: () => {} },
    }));
    const backing = new Map();
    const storage = {
      getItem: k => (backing.has(k) ? backing.get(k) : null),
      setItem: (k, v) => { backing.set(k, String(v)); },
    };
    const status = { textContent: "Choose one answer", getAttribute: () => null };
    const notice = { textContent: "", hidden: true };
    const revealInput = { value: "" };
    const nav = {};
    const stageFetches = [];
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
      localStorage: storage,
      window: { addEventListener: () => {} },
      document: {
        querySelector: s => s === ".stage"
          ? {
            getAttribute: key => ({
              "data-lesson-id": "6",
              "data-reached": "1",
              "data-reveal-exposed": "0",
            }[key] ?? null),
          }
          : null,
        querySelectorAll: selector => ({
          ".stage-panel": panels,
          ".rail-pip": pips,
          "[data-nav='next']": [{ addEventListener: (_, h) => { nav.next = h; } }],
          "[data-nav='prev']": [{ addEventListener: (_, h) => { nav.prev = h; } }],
          "[data-choice-status]": [status],
          "[data-exposure-notice]": [notice],
          "input[data-reveal-mark]": [revealInput],
        }[selector] || []),
      },
      fetch: (url, opts) => {
        if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true });
        return new Promise((resolve, reject) => {
          stageFetches.push({ body: opts.body, signal: opts.signal, resolve, reject });
        });
      },
      ...extraContext,
    });
    return { panels, nav, status, notice, revealInput, backing, stageFetches };
  }

  // 1. Second Next during pending save is ignored; status reads "Saving…"; Prev cancels reveal.
  const aborted = [];
  class FakeAbortController {
    constructor() { this.signal = { aborted: false }; }
    abort() { this.signal.aborted = true; aborted.push(true); }
  }
  const run1 = bootPending({ AbortController: FakeAbortController });
  run1.nav.next();
  assert.equal(run1.panels[2].hidden, true);
  assert.match(run1.status.textContent, /Saving/i);
  run1.nav.next();
  assert.equal(run1.stageFetches.length, 1, "second Next during pending save must be ignored");

  // Tap Prev while observe save is pending -> lands on try immediately and cancels observe reveal.
  run1.nav.prev();
  assert.equal(run1.panels[0].hidden, false, "Prev must open try synchronously");
  assert.equal(run1.panels[2].hidden, true);
  assert.equal(aborted.length, 1, "Prev should abort the in-flight reveal save");

  // Even if the slow observe fetch resolves afterwards, try stays open (observe does not hijack).
  run1.stageFetches[0].resolve({ ok: true, status: 200 });
  await new Promise(setImmediate);
  assert.equal(run1.panels[0].hidden, false, "late observe resolve must not override Prev");
  assert.equal(run1.panels[2].hidden, true);

  // 2. Timeout when /api/stage hangs forever falls through to unscored reveal + clears stepping.
  const timers = [];
  const timeoutAborts = [];
  class TimeoutAbortController {
    constructor() { this.signal = { aborted: false }; }
    abort() { this.signal.aborted = true; timeoutAborts.push(true); }
  }
  const run2 = bootPending({
    AbortController: TimeoutAbortController,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    clearTimeout: () => {},
  });
  run2.nav.next();
  assert.equal(run2.panels[2].hidden, true);
  assert.ok(timers.length >= 1, "pending reveal save must arm a timeout");
  timers[0].fn();
  await new Promise(setImmediate);
  assert.equal(timeoutAborts.length, 1, "timeout must abort stalled fetch");
  assert.equal(run2.panels[2].hidden, false, "timeout falls through and paints observe");
  assert.equal(run2.backing.get("sigint101.revealed.6"), "1");
  assert.equal(run2.notice.hidden, false);
  assert.match(run2.notice.textContent, /unscored/i);
});

test("unlocked predict choice stays selected and noted; committed Update call disables when unchanged", () => {
  // 1. Uncommitted predict form updates unlocked-call banners and warns Next skips the call.
  const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const status = {
    textContent: "Choose one answer",
    getAttribute: k => ({
      "data-ready-text": "Not locked in — Next skips your call",
    }[k] ?? null),
  };
  submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
  const labelNode = { textContent: L08_PTT_LABEL };
  const radio = {
    checked: false,
    value: "ptt",
    closest: () => ({ querySelector: () => labelNode }),
  };
  const unlockedCall = { hidden: true };
  const unlockedLabel = { textContent: "" };
  const explainNudge = { textContent: "No prediction logged — predicting first helps it stick." };
  const handlers = {};
  const form = {
    elements: [submit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return radio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
      return null;
    },
    addEventListener: (ev, fn) => { handlers[ev] = fn; },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: () => null,
      querySelectorAll: s => ({
        "form[data-choice-commit]": [form],
        "[data-unlocked-call]": [unlockedCall],
        "[data-unlocked-call-label]": [unlockedLabel],
        "[data-explain-nudge]": [explainNudge],
      }[s] || []),
    },
  });
  radio.checked = true;
  handlers.change();
  assert.equal(submit.disabled, false);
  assert.equal(status.textContent, "Not locked in — Next skips your call");
  assert.equal(unlockedCall.hidden, false);
  assert.equal(unlockedLabel.textContent, L08_PTT_LABEL);
  assert.match(explainNudge.textContent, /not locked in/i);
  assert.match(explainNudge.textContent, /Stopped sending, then resumed/);

  // 2. Committed predict form keeps Update call disabled until a different chip is chosen.
  const updBtn = { disabled: false, classList: { contains: n => n === "btn-commit" } };
  const updStatus = { textContent: "First call stays on record", getAttribute: () => "First call stays on record" };
  updBtn.parentElement = { querySelector: s => s === "[data-choice-status]" ? updStatus : null };
  let activeVal = "ptt";
  const updHandlers = {};
  const committedForm = {
    elements: [updBtn],
    getAttribute: k => k === "data-committed-choice" ? "ptt" : null,
    querySelector: s => s === 'input[type="radio"]:checked:not(:disabled)'
      ? { checked: true, value: activeVal }
      : null,
    addEventListener: (ev, fn) => { updHandlers[ev] = fn; },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: () => null,
      querySelectorAll: s => s === "form[data-choice-commit]" ? [committedForm] : [],
    },
  });
  assert.equal(updBtn.disabled, true, "Update call must stay disabled while chip is unchanged");
  activeVal = "words";
  updHandlers.change();
  assert.equal(updBtn.disabled, false, "Update call enables once a different chip is chosen");
});

test("check form never overwrites unlocked predict notes on load, reveal, chip tap, Prev, or pageshow", async () => {
  const stages = ["predict", "observe", "explain", "check"];
  const panels = stages.map((name, i) => ({
    hidden: i !== 0,
    getAttribute: key => key === "data-stage" ? name : null,
  }));
  const pips = stages.map(name => ({
    getAttribute: key => key === "data-stage" ? name : null,
    setAttribute: () => {},
    removeAttribute: () => {},
    classList: { toggle: () => {} },
  }));
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => { backing.set(k, String(v)); },
  };
  const unlockedCall = { hidden: true };
  const unlockedLabel = { textContent: "" };
  const explainNudge = { textContent: "No prediction logged — predicting first helps it stick." };

  const predSubmit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const predStatus = {
    textContent: "Choose one answer",
    getAttribute: k => ({
      "data-ready-text": "Not locked in — Next skips your call",
      "data-exposed-ready-text": "Not locked in — call stays unscored",
    }[k] ?? null),
  };
  predSubmit.parentElement = { querySelector: s => s === "[data-choice-status]" ? predStatus : null };
  const predLabel = { textContent: L08_PTT_LABEL };
  const predRadio = {
    checked: true,
    value: "ptt",
    closest: () => ({ querySelector: () => predLabel }),
  };
  const predHandlers = {};
  const predictForm = {
    elements: [predSubmit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return predRadio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return predRadio.checked ? predRadio : null;
      return null;
    },
    addEventListener: (ev, fn) => { predHandlers[ev] = fn; },
  };

  const chkSubmit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const chkStatus = {
    textContent: "Choose one answer",
    getAttribute: k => ({
      "data-ready-text": "Choice set. Ready to commit.",
    }[k] ?? null),
  };
  chkSubmit.parentElement = { querySelector: s => s === "[data-choice-status]" ? chkStatus : null };
  const chkLabel = { textContent: "The narrow peak" };
  const chkRadio = {
    checked: false,
    value: "thin",
    closest: () => ({ querySelector: () => chkLabel }),
  };
  const chkHandlers = {};
  const checkForm = {
    elements: [chkSubmit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[type="radio"]:checked:not(:disabled)') return chkRadio.checked ? chkRadio : null;
      return null;
    },
    addEventListener: (ev, fn) => { chkHandlers[ev] = fn; },
  };

  const nav = {};
  const pageshowHandlers = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    localStorage: storage,
    window: { addEventListener: (ev, fn) => { if (ev === "pageshow") pageshowHandlers.push(fn); } },
    document: {
      querySelector: s => s === ".stage"
        ? { getAttribute: key => ({ "data-lesson-id": "8", "data-reached": "0", "data-reveal-exposed": "0" }[key] ?? null) }
        : null,
      querySelectorAll: s => ({
        "form[data-choice-commit]": [predictForm, checkForm],
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [{ addEventListener: (_, h) => { nav.next = h; } }],
        "[data-nav='prev']": [{ addEventListener: (_, h) => { nav.prev = h; } }],
        "[data-choice-status]": [predStatus, chkStatus],
        "[data-unlocked-call]": [unlockedCall],
        "[data-unlocked-call-label]": [unlockedLabel],
        "[data-explain-nudge]": [explainNudge],
      }[s] || []),
    },
    fetch: () => Promise.resolve({ ok: true, status: 200 }),
  });

  // 1. On boot with a selected predict chip and an unanswered check form, check must not clobber notes.
  assert.equal(unlockedCall.hidden, false, "unanswered check form must not hide observe unlocked-call line");
  assert.equal(unlockedLabel.textContent, L08_PTT_LABEL);
  assert.match(explainNudge.textContent, /Stopped sending, then resumed/);
  assert.match(explainNudge.textContent, /not locked in/i);
  assert.equal(predSubmit.disabled, false);
  assert.equal(chkSubmit.disabled, true);

  // 2. Stepping Next across predict -> observe -> explain -> check preserves the predict call notes.
  nav.next();
  await new Promise(setImmediate);
  assert.equal(panels[1].hidden, false);
  assert.equal(unlockedCall.hidden, false);
  assert.equal(unlockedLabel.textContent, L08_PTT_LABEL);
  assert.match(explainNudge.textContent, /Stopped sending, then resumed/);
  assert.equal(predStatus.textContent, "Not locked in — call stays unscored");

  nav.next(); // explain
  nav.next(); // check
  assert.equal(panels[3].hidden, false);

  // 3. Tapping a check chip and stepping Prev must never name the check option in observe/explain.
  chkRadio.checked = true;
  chkHandlers.change();
  assert.equal(chkSubmit.disabled, false);
  assert.equal(chkStatus.textContent, "Choice set. Ready to commit.");
  nav.prev(); // explain
  nav.prev(); // observe
  assert.equal(unlockedCall.hidden, false);
  assert.equal(unlockedLabel.textContent, L08_PTT_LABEL);
  assert.match(explainNudge.textContent, /Stopped sending, then resumed/);
  assert.doesNotMatch(explainNudge.textContent, /The narrow peak/);

  // 4. pageshow with both forms checked keeps the predict label, not the check label.
  pageshowHandlers.forEach(fn => fn());
  assert.equal(unlockedLabel.textContent, L08_PTT_LABEL);
  assert.doesNotMatch(explainNudge.textContent, /The narrow peak/);

  // 5. With no predict chip checked, tapping a check chip + Prev keeps unlocked note hidden and default nudge.
  predRadio.checked = false;
  predHandlers.change();
  chkHandlers.change();
  nav.prev();
  assert.equal(unlockedCall.hidden, true);
  assert.equal(unlockedLabel.textContent, "");
  assert.equal(explainNudge.textContent, "No prediction logged — predicting first helps it stick.");
});

test("successful reveal save and Prev cancel clear Saving… on a page opened after a failed progress read", async () => {
  const NOTICE = "Saved progress unavailable — reading in unscored mode";

  function bootAfterFailedRead() {
    const stages = ["try", "predict", "observe"];
    const panels = stages.map((name, i) => ({
      hidden: i !== 1, // start on predict
      getAttribute: key => key === "data-stage" ? name : null,
    }));
    const pips = stages.map(name => ({
      getAttribute: key => key === "data-stage" ? name : null,
      setAttribute: () => {},
      removeAttribute: () => {},
      classList: { toggle: () => {} },
    }));
    const backing = new Map();
    const storage = {
      getItem: k => (backing.has(k) ? backing.get(k) : null),
      setItem: (k, v) => { backing.set(k, String(v)); },
    };
    const predStatus = { textContent: NOTICE, getAttribute: () => null };
    const chkStatus = { textContent: NOTICE, getAttribute: () => null };
    const predSubmit = {
      disabled: true,
      classList: { contains: n => n === "btn-commit" },
      parentElement: { querySelector: s => s === "[data-choice-status]" ? predStatus : null },
    };
    const chkSubmit = {
      disabled: true,
      classList: { contains: n => n === "btn-commit" },
      parentElement: { querySelector: s => s === "[data-choice-status]" ? chkStatus : null },
    };
    const predForm = {
      elements: [predSubmit],
      getAttribute: () => null,
      querySelector: s => s === 'input[name="prediction"]' ? { checked: false } : null,
      addEventListener: () => {},
    };
    const chkForm = {
      elements: [chkSubmit],
      getAttribute: () => null,
      querySelector: () => null,
      addEventListener: () => {},
    };
    const nav = {};
    const pendingFetches = [];
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
      localStorage: storage,
      window: { addEventListener: () => {} },
      document: {
        querySelector: s => s === ".stage"
          ? {
            getAttribute: key => ({
              "data-lesson-id": "8",
              "data-reached": "1",
              "data-reveal-exposed": "0",
              "data-exposure-unverified": "1",
            }[key] ?? null),
          }
          : null,
        querySelectorAll: s => ({
          "form[data-choice-commit]": [predForm, chkForm],
          ".stage-panel": panels,
          ".rail-pip": pips,
          "[data-nav='next']": [{ addEventListener: (_, h) => { nav.next = h; } }],
          "[data-nav='prev']": [{ addEventListener: (_, h) => { nav.prev = h; } }],
          "[data-choice-status]": [predStatus, chkStatus],
        }[s] || []),
      },
      fetch: (url, opts) => {
        if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true, status: 200 });
        return new Promise(resolve => { pendingFetches.push({ body: opts.body, resolve }); });
      },
    });
    return { panels, nav, predStatus, chkStatus, pendingFetches };
  }

  // 1. Successful reveal save clears "Saving…" and restores the pre-save notice.
  const okRun = bootAfterFailedRead();
  assert.equal(okRun.predStatus.textContent, NOTICE);
  assert.equal(okRun.chkStatus.textContent, NOTICE);
  okRun.nav.next();
  assert.equal(okRun.predStatus.textContent, "Saving…");
  assert.equal(okRun.chkStatus.textContent, "Saving…");
  okRun.pendingFetches[0].resolve({ ok: true, status: 200 });
  await new Promise(setImmediate);
  assert.equal(okRun.panels[2].hidden, false);
  assert.notEqual(okRun.predStatus.textContent, "Saving…");
  assert.notEqual(okRun.chkStatus.textContent, "Saving…");
  assert.equal(okRun.predStatus.textContent, NOTICE);
  assert.equal(okRun.chkStatus.textContent, NOTICE);

  // 2. Cancelling a pending reveal save with Prev also clears "Saving…".
  const cancelRun = bootAfterFailedRead();
  cancelRun.nav.next();
  assert.equal(cancelRun.predStatus.textContent, "Saving…");
  cancelRun.nav.prev();
  assert.equal(cancelRun.panels[0].hidden, false);
  assert.notEqual(cancelRun.predStatus.textContent, "Saving…");
  assert.notEqual(cancelRun.chkStatus.textContent, "Saving…");
  assert.equal(cancelRun.predStatus.textContent, NOTICE);
  assert.equal(cancelRun.chkStatus.textContent, NOTICE);
});

test("the furthest stage, when not open, reads reached without a check", () => {
  assert.equal(nav.pipState(4, 2, 4), "reached");
  assert.equal(nav.pipState(3, 2, 4), "done");
  assert.equal(nav.pipState(3, 2, 3, 3), "reached");
  assert.equal(nav.pipState(2, 3, 3, 2), "skipped");
});

test("the explain nudge says to step back to Predict", () => {
  const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const status = {
    textContent: "Choose one answer",
    getAttribute: k => ({
      "data-ready-text": "Not locked in — Next skips your call",
    }[k] ?? null),
  };
  submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
  const labelNode = { textContent: L08_PTT_LABEL };
  const radio = {
    checked: false,
    value: "ptt",
    closest: () => ({ querySelector: () => labelNode }),
  };
  const unlockedCall = { hidden: true };
  const unlockedLabel = { textContent: "" };
  const explainNudge = { textContent: "No prediction logged — predicting first helps it stick." };
  const handlers = {};
  const form = {
    elements: [submit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return radio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
      return null;
    },
    addEventListener: (ev, fn) => { handlers[ev] = fn; },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: () => null,
      querySelectorAll: s => ({
        "form[data-choice-commit]": [form],
        "[data-unlocked-call]": [unlockedCall],
        "[data-unlocked-call-label]": [unlockedLabel],
        "[data-explain-nudge]": [explainNudge],
      }[s] || []),
    },
  });
  radio.checked = true;
  handlers.change();
  assert.equal(
    explainNudge.textContent,
    `Not locked in (${L08_PTT_LABEL}): step back to Predict to lock it in.`,
  );
  assert.ok(!explainNudge.textContent.includes("tap Prev"));
});

test("split demo panels step frame -> demo -> demo -> try and back with the rail staying on demo", async () => {
  const railStages = ["frame", "demo", "try"];
  const panelStages = ["frame", "demo", "demo", "try"];
  const pips = railStages.map((name, i) => {
    const classes = new Set(["rail-pip--" + (i === 0 ? "active" : "ahead")]);
    const attributes = new Map([["data-stage", name]]);
    if (i === 0) attributes.set("aria-current", "step");
    return {
      tagName: "LI",
      getAttribute: key => attributes.get(key),
      setAttribute: (key, value) => attributes.set(key, value),
      removeAttribute: key => attributes.delete(key),
      classList: {
        contains: key => classes.has(key),
        toggle: (key, on) => on ? classes.add(key) : classes.delete(key),
      },
    };
  });
  const focusCalls = [];
  const panels = panelStages.map((name, i) => {
    const title = { focus: options => focusCalls.push([i, name, options?.preventScroll]) };
    return {
      hidden: i !== 0,
      getAttribute: key => key === "data-stage" ? name : null,
      querySelector: selector => selector === ".stage-panel__title" ? title : null,
    };
  });
  const move = {};
  const navButton = direction => ({ addEventListener: (_, handler) => { move[direction] = handler; } });
  const saved = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: s => s === ".stage"
        ? { getAttribute: key => ({ "data-lesson-id": "1", "data-reached": "0", "data-reveal-exposed": "0" }[key] ?? null) }
        : null,
      querySelectorAll: selector => ({
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [navButton("next")],
        "[data-nav='prev']": [navButton("prev")],
      }[selector] || []),
    },
    fetch: (url, options) => {
      if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true, status: 200 });
      saved.push(options.body);
      return Promise.resolve({ ok: true, status: 200 });
    },
  });

  function check(openIdx, activeStage, expectedStates) {
    assert.equal(panels.findIndex(p => !p.hidden), openIdx);
    assert.equal(panels.filter(p => !p.hidden).length, 1);
    pips.forEach((pip, i) => {
      const visible = ["active", "done", "reached", "skipped", "ahead"]
        .filter(state => pip.classList.contains("rail-pip--" + state));
      assert.deepEqual(visible, [expectedStates[i]], railStages[i]);
      assert.equal(pip.getAttribute("aria-current"), railStages[i] === activeStage ? "step" : undefined);
    });
  }

  move.next();
  check(1, "demo", ["done", "active", "ahead"]);
  await new Promise(setImmediate);
  move.next();
  check(2, "demo", ["done", "active", "ahead"]);
  await new Promise(setImmediate);
  move.next();
  check(3, "try", ["done", "done", "active"]);
  await new Promise(setImmediate);
  move.prev();
  check(2, "demo", ["done", "active", "reached"]);
  await new Promise(setImmediate);
  move.prev();
  check(1, "demo", ["done", "active", "reached"]);
  await new Promise(setImmediate);
  move.prev();
  check(0, "frame", ["active", "done", "reached"]);

  await new Promise(setImmediate);   // each save waits for the reply to the one before
  assert.deepEqual(saved, [
    "stage=demo", "stage=try", "stage=demo", "stage=frame",
  ]);
  assert.deepEqual(focusCalls, [
    [1, "demo", true], [2, "demo", true], [3, "try", true],
    [2, "demo", true], [1, "demo", true], [0, "frame", true],
  ]);
});

test("lesson 58 walks all 11 screens both ways, saving each step once with no early reveal", async () => {
  const railStages = ["predict", "operate", "observe", "explain", "check"];
  const screenSpecs = [
    [1, "predict"], [2, "predict"], [3, "predict"], [4, "predict"],
    [5, "operate"], [6, "observe"],
    [7, "explain"], [8, "explain"], [9, "explain"], [10, "explain"],
    [11, "check"],
  ];
  const pips = railStages.map((name, i) => {
    const classes = new Set(["rail-pip--" + (i === 0 ? "active" : "ahead")]);
    const attrs = new Map([["data-stage", name]]);
    if (i === 0) attrs.set("aria-current", "step");
    return {
      tagName: "LI",
      getAttribute: key => attrs.get(key),
      setAttribute: (key, value) => attrs.set(key, value),
      removeAttribute: key => attrs.delete(key),
      classList: {
        contains: key => classes.has(key),
        toggle: (key, on) => on ? classes.add(key) : classes.delete(key),
      },
    };
  });
  const railGate = { hidden: false };
  const backing = new Map();
  const storage = {
    getItem: k => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => { backing.set(k, String(v)); },
  };
  const revealInput = { value: "" };
  const panels = screenSpecs.map(([num, stage], i) => ({
    hidden: i !== 0,
    getAttribute: key => ({
      "data-stage": stage,
      "data-screen": String(num),
    }[key] ?? null),
    querySelector: () => ({ focus: () => {} }),
  }));
  const move = {};
  const navButton = dir => ({ addEventListener: (_, fn) => { move[dir] = fn; } });
  const pending = [];
  const posted = [];
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    localStorage: storage,
    window: { addEventListener: () => {} },
    document: {
      querySelector: s => ({
        ".stage": {
          getAttribute: key => ({
            "data-lesson-id": "58",
            "data-reached": "0",
            "data-reveal-exposed": "0",
          }[key] ?? null),
        },
        ".rail__gate": railGate,
      }[s] || null),
      querySelectorAll: s => ({
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [navButton("next")],
        "[data-nav='prev']": [navButton("prev")],
        "input[data-reveal-mark]": [revealInput],
      }[s] || []),
    },
    fetch: (url, opts) => {
      if (url.startsWith("/api/opened")) return Promise.resolve({ ok: true, status: 200 });
      posted.push(opts.body);
      if (opts.body === "stage=operate" && posted.length === 1) {
        return new Promise(resolve => { pending.push(() => resolve({ ok: true, status: 200 })); });
      }
      return Promise.resolve({ ok: true, status: 200 });
    },
  });

  function snapshot() {
    const visible = panels.filter(p => !p.hidden);
    assert.equal(visible.length, 1, "exactly one screen must be visible");
    return [Number(visible[0].getAttribute("data-screen")), visible[0].getAttribute("data-stage")];
  }

  // Forward: Screens 1 -> 2 -> 3 -> 4 stay in predict, post nothing, mark no reveal.
  assert.deepEqual(snapshot(), [1, "predict"]);
  for (const wantNum of [2, 3, 4]) {
    const beforePosts = posted.length;
    move.next();
    assert.deepEqual(snapshot(), [wantNum, "predict"]);
    assert.equal(posted.length, beforePosts, "opening screens must not post /api/stage");
    assert.equal(backing.has("sigint101.revealed.58"), false);
    assert.equal(revealInput.value, "");
    assert.equal(railGate.hidden, false);
  }

  // Screen 4 -> 5 leaves predict: awaits stage=operate, writes reveal mark, hides Predict first.
  move.next();
  assert.deepEqual(snapshot(), [4, "predict"], "operate stays hidden until save settles");
  assert.deepEqual(posted, ["stage=operate"]);
  pending.shift()();
  await new Promise(setImmediate);
  assert.deepEqual(snapshot(), [5, "operate"]);
  assert.equal(backing.get("sigint101.revealed.58"), "1");
  assert.equal(revealInput.value, "1");
  assert.equal(railGate.hidden, true);

  // Screens 5 -> 6 -> 7 -> 8 -> 9 -> 10 -> 11: explain saved once on entry, not on 8/9/10.
  const forwardExpected = [
    [6, "observe", ["stage=operate", "stage=observe"]],
    [7, "explain", ["stage=operate", "stage=observe", "stage=explain"]],
    [8, "explain", ["stage=operate", "stage=observe", "stage=explain"]],
    [9, "explain", ["stage=operate", "stage=observe", "stage=explain"]],
    [10, "explain", ["stage=operate", "stage=observe", "stage=explain"]],
    [11, "check", ["stage=operate", "stage=observe", "stage=explain", "stage=check"]],
  ];
  for (const [wantNum, wantStage, wantPosts] of forwardExpected) {
    move.next();
    assert.deepEqual(snapshot(), [wantNum, wantStage]);
    await new Promise(setImmediate);   // each save waits for the reply to the one before
    assert.deepEqual(posted, wantPosts);
    assert.equal(railGate.hidden, true);
  }

  // Backward: 11 -> 10 -> ... -> 1: each step saved once, Predict first returns at 4..1.
  const basePosts = posted.slice();
  const backExpected = [
    [10, "explain", true, [...basePosts, "stage=explain"]],
    [9, "explain", true, [...basePosts, "stage=explain"]],
    [8, "explain", true, [...basePosts, "stage=explain"]],
    [7, "explain", true, [...basePosts, "stage=explain"]],
    [6, "observe", true, [...basePosts, "stage=explain", "stage=observe"]],
    [5, "operate", true, [...basePosts, "stage=explain", "stage=observe", "stage=operate"]],
    [4, "predict", false, [...basePosts, "stage=explain", "stage=observe", "stage=operate", "stage=predict"]],
    [3, "predict", false, [...basePosts, "stage=explain", "stage=observe", "stage=operate", "stage=predict"]],
    [2, "predict", false, [...basePosts, "stage=explain", "stage=observe", "stage=operate", "stage=predict"]],
    [1, "predict", false, [...basePosts, "stage=explain", "stage=observe", "stage=operate", "stage=predict"]],
  ];
  for (const [wantNum, wantStage, gateHidden, wantPosts] of backExpected) {
    move.prev();
    assert.deepEqual(snapshot(), [wantNum, wantStage]);
    assert.equal(railGate.hidden, gateHidden, `rail__gate at screen ${wantNum}`);
    await new Promise(setImmediate);
    assert.deepEqual(posted, wantPosts);
  }
});

test("predict selection survives Previous and Next before and after reveal", async () => {
  const railStages = ["predict", "operate"];
  const screenSpecs = [[1, "predict"], [2, "predict"], [3, "operate"]];
  const panels = screenSpecs.map(([num, stage], i) => ({
    hidden: i !== 1, // start on question (Screen 2)
    getAttribute: k => ({ "data-stage": stage, "data-screen": String(num) }[k] ?? null),
    querySelector: () => null,
  }));
  const pips = railStages.map(name => ({
    getAttribute: k => k === "data-stage" ? name : null,
    setAttribute: () => {},
    removeAttribute: () => {},
    classList: { toggle: () => {} },
  }));
  const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const status = {
    textContent: "Choose one answer",
    getAttribute: k => ({
      "data-ready-text": "Not locked in — Next step skips your call",
      "data-exposed-ready-text": "Not locked in — call stays unscored",
    }[k] ?? null),
  };
  submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
  const labelNode = { textContent: "Much narrower trace" };
  const radio = {
    checked: false,
    value: "narrower",
    closest: () => ({ querySelector: () => labelNode }),
  };
  const formHandlers = {};
  const form = {
    elements: [submit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return radio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
      return null;
    },
    addEventListener: (ev, fn) => { formHandlers[ev] = fn; },
  };
  const move = {};
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: s => s === ".stage"
        ? { getAttribute: k => ({ "data-lesson-id": "58", "data-reached": "0", "data-reveal-exposed": "0" }[k] ?? null) }
        : null,
      querySelectorAll: s => ({
        "form[data-choice-commit]": [form],
        ".stage-panel": panels,
        ".rail-pip": pips,
        "[data-nav='next']": [{ addEventListener: (_, fn) => { move.next = fn; } }],
        "[data-nav='prev']": [{ addEventListener: (_, fn) => { move.prev = fn; } }],
      }[s] || []),
    },
    fetch: () => Promise.resolve({ ok: true, status: 200 }),
  });

  radio.checked = true;
  formHandlers.change();
  assert.equal(submit.disabled, false);

  // Prev to opening screen and Next back to question preserves selection and pre-reveal status.
  move.prev();
  assert.equal(panels[0].hidden, false);
  move.next();
  assert.equal(panels[1].hidden, false);
  assert.equal(radio.checked, true);
  assert.equal(submit.disabled, false);
  assert.equal(status.textContent, "Not locked in — Next step skips your call");

  // Next past question (reveal) and Prev back keeps selection and updates status to unscored.
  move.next();
  await new Promise(setImmediate);
  assert.equal(panels[2].hidden, false);
  move.prev();
  assert.equal(panels[1].hidden, false);
  assert.equal(radio.checked, true);
  assert.equal(submit.disabled, false);
  assert.equal(status.textContent, "Not locked in — call stays unscored");
});

test("server refusal notice on data-choice-status is not overwritten by syncChoice on load", () => {
  const NOTICE = "That answer is no longer offered — choose one of the options shown.";
  const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const status = {
    textContent: NOTICE,
    getAttribute: k => ({
      "data-server-notice": "1",
      "data-ready-text": "Not locked in — Next step skips your call",
    }[k] ?? null),
  };
  submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
  const radio = { checked: false, value: "narrower", closest: () => ({ querySelector: () => ({ textContent: "Much narrower trace" }) }) };
  const handlers = {};
  const pageshowHandlers = [];
  const form = {
    elements: [submit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return radio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
      return null;
    },
    addEventListener: (ev, fn) => { handlers[ev] = fn; },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: (ev, fn) => { if (ev === "pageshow") pageshowHandlers.push(fn); } },
    document: {
      querySelector: () => null,
      querySelectorAll: s => s === "form[data-choice-commit]" ? [form] : [],
    },
  });

  // On load and pageshow, the server notice must remain intact.
  assert.equal(status.textContent, NOTICE);
  assert.equal(submit.disabled, true);
  pageshowHandlers.forEach(fn => fn());
  assert.equal(status.textContent, NOTICE);

  // Choosing a current radio chip replaces the notice with ready text and enables commit.
  radio.checked = true;
  handlers.change();
  assert.equal(submit.disabled, false);
  assert.equal(status.textContent, "Not locked in — Next step skips your call");
});

test("server notice survives load and pageshow on predict and check, answered and not, and clears on chip pick", () => {
  const REFUSAL = "That answer is no longer offered — choose one of the options shown.";
  const SAVE_FAIL = "Saved progress unavailable — reading in unscored mode";

  for (const kind of ["predict", "check"]) {
    for (const answered of [false, true]) {
      for (const isFailure of [false, true]) {
        const noticeText = isFailure ? SAVE_FAIL : REFUSAL;
        const readyText = answered
          ? (kind === "predict" ? "First call stays on record" : "First answer stays on record.")
          : (kind === "predict"
            ? "Not locked in — Next step skips your call"
            : "Choice set. Ready to commit.");
        const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
        const status = {
          textContent: noticeText,
          getAttribute: k => ({
            "data-server-notice": "1",
            "data-ready-text": readyText,
          }[k] ?? null),
        };
        submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
        let checkedVal = answered ? "first" : (isFailure && kind === "predict" ? "second" : null);
        const makeRadio = val => ({
          value: val,
          closest: () => ({ querySelector: () => ({ textContent: "Choice " + val }) }),
        });
        const handlers = {};
        const pageshowHandlers = [];
        const form = {
          elements: [submit],
          getAttribute: k => (k === "data-committed-choice" && answered) ? "first" : null,
          querySelector: s => {
            if (s === 'input[name="prediction"]') return kind === "predict" ? makeRadio("first") : null;
            if (s === 'input[type="radio"]:checked:not(:disabled)') {
              return checkedVal ? makeRadio(checkedVal) : null;
            }
            return null;
          },
          addEventListener: (ev, fn) => { handlers[ev] = fn; },
        };
        runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
          window: { addEventListener: (ev, fn) => { if (ev === "pageshow") pageshowHandlers.push(fn); } },
          document: {
            querySelector: s => s === ".stage"
              ? {
                getAttribute: k => ({
                  "data-lesson-id": "58",
                  "data-reached": "0",
                  "data-reveal-exposed": "0",
                  "data-exposure-unverified": isFailure ? "1" : "0",
                }[k] ?? null),
              }
              : null,
            querySelectorAll: s => ({
              "form[data-choice-commit]": [form],
            }[s] || []),
          },
          fetch: () => Promise.resolve({ ok: true, status: 200 }),
        });

        // Notice survives initial script run and bfcache pageshow in all four states.
        const tag = `${kind}/${answered ? "answered" : "unanswered"}/${isFailure ? "503" : "400"}`;
        assert.equal(status.textContent, noticeText, `${tag}: load overwrote server notice`);
        pageshowHandlers.forEach(fn => fn());
        assert.equal(status.textContent, noticeText, `${tag}: pageshow overwrote server notice`);
        if (isFailure && kind === "predict" && !answered) {
          assert.equal(submit.disabled, false, "failed predict save keeps chosen chip ready");
        }

        // Picking a chip clears a 400 refusal notice; a 503 exposure-unverified notice stays.
        checkedVal = "second";
        handlers.change();
        assert.equal(submit.disabled, false, `${tag}: picking a chip enables commit`);
        if (isFailure) {
          assert.equal(status.textContent, SAVE_FAIL, `${tag}: 503 notice stays`);
        } else {
          assert.equal(status.textContent, readyText, `${tag}: 400 refusal clears on chip pick`);
        }
      }
    }
  }
});

test("split observe updates only data-observe-heading and leaves authored headings alone", () => {
  const usualHeading = { textContent: "Observe" };
  const authoredHeading = { textContent: "Look closely" };
  const submit = { disabled: true, classList: { contains: n => n === "btn-commit" } };
  const status = { textContent: "Choose one answer", getAttribute: () => null };
  submit.parentElement = { querySelector: s => s === "[data-choice-status]" ? status : null };
  const radio = {
    checked: false,
    value: "a",
    closest: () => ({ querySelector: () => ({ textContent: "Alpha" }) }),
  };
  const handlers = {};
  const form = {
    elements: [submit],
    getAttribute: () => null,
    querySelector: s => {
      if (s === 'input[name="prediction"]') return radio;
      if (s === 'input[type="radio"]:checked:not(:disabled)') return radio.checked ? radio : null;
      return null;
    },
    addEventListener: (ev, fn) => { handlers[ev] = fn; },
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    window: { addEventListener: () => {} },
    document: {
      querySelector: () => null,
      querySelectorAll: s => ({
        "form[data-choice-commit]": [form],
        "[data-observe-heading]": [usualHeading],
      }[s] || []),
    },
  });

  radio.checked = true;
  handlers.change();
  assert.equal(usualHeading.textContent, "Check your call");
  assert.equal(authoredHeading.textContent, "Look closely");
});

test("leaving a screen via Prev or Next closes any open station sheet on every lesson", () => {
  for (const usesScreens of [false, true]) {
    const sheet = { hidden: false };
    let expanded = "true";
    const openBtn = {
      setAttribute: (k, v) => { if (k === "aria-expanded") expanded = String(v); },
      getAttribute: (k) => k === "aria-expanded" ? expanded : null,
    };
    const makePanel = (stage, screen, hasSheet) => ({
      hidden: stage !== "try",
      getAttribute: (k) => {
        if (k === "data-stage") return stage;
        if (k === "data-screen" && usesScreens) return String(screen);
        return null;
      },
      querySelector: () => null,
      querySelectorAll: (s) => {
        if (!hasSheet) return [];
        if (s === "[data-stations-sheet]") return [sheet];
        if (s === "[data-stations-open]") return [openBtn];
        return [];
      },
    });
    const panels = [
      makePanel("demo", 1, false),
      makePanel("try", 2, true),
      makePanel("predict", 3, false),
    ];
    const pips = ["demo", "try", "predict"].map((name) => ({
      getAttribute: (k) => k === "data-stage" ? name : null,
      classList: { toggle: () => {} },
      setAttribute: () => {},
      removeAttribute: () => {},
    }));
    const navHandlers = {};
    const makeBtn = (dir) => ({
      addEventListener: (ev, fn) => { if (ev === "click") navHandlers[dir] = fn; },
    });
    const stageEl = {
      getAttribute: (k) => ({
        "data-lesson-id": "2",
        "data-reached": "1",
        "data-predict-index": "2",
        "data-prediction-committed": "0",
        "data-reveal-exposed": "0",
      }[k] ?? null),
    };
    runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
      window: { addEventListener: () => {} },
      document: {
        querySelector: (s) => s === ".stage" ? stageEl : null,
        querySelectorAll: (s) => ({
          ".stage-panel": panels,
          ".rail-pip": pips,
          "[data-nav='next']": [makeBtn("next")],
          "[data-nav='prev']": [makeBtn("prev")],
        }[s] || []),
      },
      fetch: () => Promise.resolve({ ok: true, status: 200 }),
    });

    // Leaving via Prev closes the sheet.
    navHandlers.prev();
    assert.equal(panels[0].hidden, false);
    assert.equal(sheet.hidden, true, `usesScreens=${usesScreens}: Prev must close station sheet`);
    assert.equal(expanded, "false", `usesScreens=${usesScreens}: Prev must reset aria-expanded`);

    // Coming back, opening again, and leaving via Next also closes the sheet.
    navHandlers.next();
    assert.equal(panels[1].hidden, false);
    sheet.hidden = false;
    expanded = "true";
    navHandlers.next({ preventDefault() {} });
    assert.equal(panels[2].hidden, false);
    assert.equal(sheet.hidden, true, `usesScreens=${usesScreens}: Next must close station sheet`);
    assert.equal(expanded, "false", `usesScreens=${usesScreens}: Next must reset aria-expanded`);
  }
});

// A lesson page whose saves stay open until the test answers them.
function savePage(reached = 5, stages = ["frame", "demo", "try", "predict", "observe", "explain"]) {
  const pips = stages.map(name => ({
    getAttribute: key => key === "data-stage" ? name : null,
    setAttribute: () => {}, removeAttribute: () => {},
    classList: { toggle: () => {} },
  }));
  const panels = stages.map((name, i) => ({
    hidden: i !== 0,
    getAttribute: key => key === "data-stage" ? name : null,
    querySelector: () => null,
  }));
  const notice = { textContent: "", hidden: true };
  const chip = { checked: true, value: "a", closest: () => null };
  const commit = { classList: { contains: n => n === "btn-commit" },
                   parentElement: { querySelector: () => ({ textContent: "" }) } };
  const onForm = {};
  const form = { elements: [commit], querySelector: () => chip,
                 addEventListener: (name, handler) => { onForm[name] = handler; } };
  const move = {}, onWindow = {}, posts = [], completes = [];
  const button = way => ({ disabled: false, textContent: "", getAttribute: () => null,
    parentElement: { querySelector: () => null },
    addEventListener: (_, handler) => { move[way] = handler; } });
  const stage = {
    "data-lesson-id": "1", "data-reached": String(reached),
    "data-reveal-exposed": reached > 3 ? "1" : "0",
  };
  runInNewContext(readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8"), {
    setTimeout, clearTimeout, AbortController,
    window: { addEventListener: (name, handler) => {
      (onWindow[name] = onWindow[name] || []).push(handler);
    } },
    document: {
      querySelector: s => s === ".stage" ? { getAttribute: key => stage[key] ?? null } : null,
      querySelectorAll: s => ({
        ".stage-panel": panels, ".rail-pip": pips, "[data-exposure-notice]": [notice],
        "form[data-choice-commit]": [form], "[data-complete]": [button("complete")],
        "[data-nav='next']": [button("next")], "[data-nav='prev']": [button("prev")],
      }[s] || []),
    },
    fetch: (url, options) => {
      if (url.startsWith("/api/complete")) return new Promise(resolve => completes.push(async ok => {
        resolve({ ok }); await new Promise(setImmediate);
      }));
      if (!url.startsWith("/api/stage")) return Promise.resolve({ ok: true });
      return new Promise((resolve, reject) => posts.push({
        body: options.body, keepalive: options.keepalive,
        answer: async ok => { resolve({ ok }); await new Promise(setImmediate); },
        drop: async () => { reject(new Error("offline")); await new Promise(setImmediate); },
      }));
    },
  });
  return { move, posts, notice, completes, sent: () => posts.map(p => p.body.replace(/stage=|furthest=/g, "")),
           fire: (name, event = {}) => (onWindow[name] || []).forEach(fn => fn(event)),
           submit: () => onForm.submit({ preventDefault() {} }),
           open: () => stages[panels.findIndex(p => !p.hidden)] };
}

test("one save is out at a time, and the next one tells the newest place and how far it went", async () => {
  const page = savePage(0);
  page.move.next(); page.move.next(); page.move.prev();
  assert.equal(page.open(), "demo", "the lesson itself never waits for these saves");
  assert.deepEqual(page.sent(), ["demo"]);
  await page.posts[0].answer(true);
  assert.deepEqual(page.sent(), ["demo", "demo&try"]);
  await page.posts[1].answer(true);
  assert.equal(page.posts.length, 2, "nothing is left to save");
  assert.equal(page.notice.hidden, true);
});

for (const how of ["refused", "dropped"]) {
  test("a " + how + " save is said, and the next step saves the place again", async () => {
    const page = savePage();
    page.move.next();
    await (how === "refused" ? page.posts[0].answer(false) : page.posts[0].drop());
    assert.equal(page.notice.hidden, false);
    assert.equal(page.notice.textContent, "Place not saved — trying again with the next step");
    page.move.next();
    assert.deepEqual(page.sent(), ["demo", "try"]);
    await page.posts[1].answer(true);
    assert.equal(page.notice.hidden, true, "the notice goes once the place is saved");
  });
}

test("a failed save delays neither the first look past Predict nor the steps after it", async () => {
  const page = savePage(0);
  page.move.next();
  await page.posts[0].answer(false);
  page.move.next(); page.move.next();
  await page.posts[1].answer(false);
  await page.posts[2].answer(false);
  assert.equal(page.open(), "predict");
  page.move.next();
  assert.deepEqual(page.sent(), ["demo", "try", "predict", "observe"], "its own save goes at once");
  assert.equal(page.open(), "predict", "the reveal waits for its own save");
  await page.posts[3].answer(false);
  assert.equal(page.open(), "observe");
  assert.equal(page.notice.textContent, "Progress unavailable — reading unscored");
  page.move.next();
  assert.equal(page.open(), "explain", "only the first look waits");
  assert.equal(page.sent()[4], "explain");
});

test("Previous during the first look saves the place the learner stayed at", async () => {
  const page = savePage(0, ["demo", "predict", "observe"]);
  page.move.next();
  await page.posts[0].answer(true);
  page.move.next(); page.move.prev();
  assert.equal(page.open(), "demo");
  assert.deepEqual(page.sent(), ["predict", "observe", "demo"]);
});

test("leaving the page saves the newest place once, and a page shown again saves what it shows", async () => {
  const page = savePage(0);
  page.move.next(); page.move.next();
  assert.deepEqual(page.sent(), ["demo"]);
  page.fire("pagehide");
  assert.deepEqual(page.sent(), ["demo", "try"]);
  assert.ok(page.posts.every(p => p.keepalive));
  await page.posts[0].answer(false);
  page.fire("pageshow", { persisted: true });
  assert.deepEqual(page.sent(), ["demo", "try", "try"]);
});

test("a place is not saved over an answer that was just sent", async () => {
  const page = savePage();
  page.move.next();
  await page.posts[0].answer(false);
  page.submit();
  page.fire("pagehide");
  assert.deepEqual(page.sent(), ["demo"], "the server moves on by itself after an answer");
});

test("a save answered after the answer was sent is followed by no other", async () => {
  const page = savePage();
  page.move.next(); page.move.next();
  page.submit();
  await page.posts[0].answer(true);
  page.fire("pagehide");
  assert.deepEqual(page.sent(), ["demo"], "the place from before the answer stays unsaid");
});

test("a page shown again saves its step also when the learner never left it", () => {
  const page = savePage();
  page.fire("pageshow", { persisted: false });
  assert.deepEqual(page.sent(), [], "a page loaded for the first time saves nothing");
  page.submit();
  page.fire("pagehide");
  page.fire("pageshow", { persisted: true });
  assert.deepEqual(page.sent(), ["frame"]);
});

test("nothing is saved behind a Complete on its way, and a refused one lets the place go out", async () => {
  const page = savePage();
  page.move.next(); page.move.next();
  page.move.complete();
  await page.posts[0].answer(true);
  assert.deepEqual(page.sent(), ["demo"]);
  await page.completes[0](false);
  assert.deepEqual(page.sent(), ["demo", "try"], "the learner is still here");
});

test("Next while an answer is on its way starts no first look", () => {
  const page = savePage(0, ["predict", "observe"]);
  page.submit();
  page.move.next();
  assert.deepEqual(page.sent(), []);
  assert.equal(page.open(), "predict", "the answer brings the next screen itself");
});

test("a saved first look takes the place notice away", async () => {
  const page = savePage(0, ["demo", "predict", "observe"]);
  page.move.next();
  await page.posts[0].answer(false);
  assert.equal(page.notice.hidden, false);
  page.move.next();
  await page.posts[1].answer(true);
  assert.equal(page.open(), "observe");
  assert.equal(page.notice.hidden, true);
});
