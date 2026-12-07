// ABOUTME: Tests the NCVEC diagram dialog script — focus on open, Escape close, focus return.
// ABOUTME: Loads exam-figure.js in a vm context with a minimal fake DOM and drives its functions.

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(
  require.resolve("../sigint101/static/exam-figure.js"),
  "utf8",
);

function createFigureContext({ withFigure = true, figureId = "figure-T-1" } = {}) {
  const focusLog = [];
  let focused = null;

  const opener = {
    href: `#${figureId}`,
    focus() {
      focused = opener;
      focusLog.push("opener");
    },
  };
  const closeKey = {
    href: "#",
    focus() {
      focused = closeKey;
      focusLog.push("close");
    },
  };
  const location = {
    hash: "",
    addEventListener() {},
  };
  const figure = {
    id: figureId,
    classList: { contains: (name) => name === "exam-figure" },
    getAttribute: (name) => (name === "role" ? "dialog" : name === "id" ? figureId : null),
    matches: (sel) =>
      sel === ".exam-figure" ||
      (sel === ".exam-figure:target" && location.hash === `#${figureId}`),
    querySelector: (sel) => (sel.includes("exam-figure__close") ? closeKey : null),
  };

  function isOpen() {
    return withFigure && location.hash === `#${figureId}`;
  }

  const document = {
    addEventListener() {},
    getElementById(id) {
      if (withFigure && id === figureId) return figure;
      return null;
    },
    querySelector(sel) {
      if (!withFigure) return null;
      if (sel === ".exam-figure:target") return isOpen() ? figure : null;
      if (sel === ".exam-figure:target .exam-figure__close") return isOpen() ? closeKey : null;
      if (sel === `#${figureId}`) return figure;
      if (sel === `#${figureId} .exam-figure__close`) return closeKey;
      if (sel === ".exam-figure") return figure;
      if (sel === ".exam-figure__close") return closeKey;
      if (
        sel === `a[href="#${figureId}"]` ||
        sel === `a[href='#${figureId}']` ||
        sel === `[href="#${figureId}"]` ||
        sel === `[href='#${figureId}']` ||
        sel === `.exam-figure__open[href="#${figureId}"]` ||
        sel === `.exam-figure__open[href='#${figureId}']` ||
        sel === `a.exam-figure__open[href="#${figureId}"]` ||
        sel === `a.exam-figure__open[href='#${figureId}']` ||
        sel === ".exam-figure__open"
      ) {
        return opener;
      }
      return null;
    },
  };

  const window = {
    location,
    document,
    addEventListener() {},
  };

  const ctx = vm.createContext({ window, document, location });
  vm.runInContext(SOURCE, ctx);
  return {
    ctx,
    location,
    opener,
    closeKey,
    figure,
    focusLog,
    get focused() {
      return focused;
    },
  };
}

test("hash naming a figure focuses its Close key", () => {
  const env = createFigureContext();
  env.location.hash = "#figure-T-1";
  env.ctx.examFigureSync();
  assert.equal(env.focused, env.closeKey);
  assert.deepEqual(env.focusLog, ["close"]);
});

test("Escape while a figure is open closes it and prevents the default", () => {
  const env = createFigureContext();
  env.location.hash = "#figure-T-1";
  env.ctx.examFigureSync();

  let enterPrevented = 0;
  env.ctx.examFigureKeydown({
    key: "Enter",
    preventDefault() {
      enterPrevented++;
    },
  });
  assert.equal(enterPrevented, 0);
  assert.equal(env.location.hash, "#figure-T-1");

  let escPrevented = 0;
  env.ctx.examFigureKeydown({
    key: "Escape",
    preventDefault() {
      escPrevented++;
    },
  });
  assert.equal(escPrevented, 1);
  assert.equal(env.location.hash, "");
});

test("closing a figure returns focus to its opener", () => {
  const env = createFigureContext();
  env.location.hash = "#figure-T-1";
  env.ctx.examFigureSync();
  assert.equal(env.focused, env.closeKey);

  env.location.hash = "";
  env.ctx.examFigureSync();
  assert.equal(env.focused, env.opener);
  assert.deepEqual(env.focusLog, ["close", "opener"]);

  // Already closed: another sync must not move focus again.
  env.ctx.examFigureSync();
  assert.deepEqual(env.focusLog, ["close", "opener"]);
});

test("Escape with no figure open does nothing", () => {
  const closed = createFigureContext({ withFigure: true });
  let prevented = 0;
  closed.ctx.examFigureKeydown({
    key: "Escape",
    preventDefault() {
      prevented++;
    },
  });
  assert.equal(prevented, 0);
  assert.equal(closed.location.hash, "");
  assert.deepEqual(closed.focusLog, []);

  closed.location.hash = "#other";
  closed.ctx.examFigureKeydown({
    key: "Escape",
    preventDefault() {
      prevented++;
    },
  });
  assert.equal(prevented, 0);
  assert.equal(closed.location.hash, "#other");
  assert.deepEqual(closed.focusLog, []);

  const bare = createFigureContext({ withFigure: false });
  bare.ctx.examFigureKeydown({
    key: "Escape",
    preventDefault() {
      prevented++;
    },
  });
  assert.equal(prevented, 0);
  assert.equal(bare.location.hash, "");
  assert.deepEqual(bare.focusLog, []);
});
