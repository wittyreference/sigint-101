// ABOUTME: Puts the radios on the lesson's frequencies as the lesson page loads (POST /api/tuning),
// ABOUTME: without blocking the page: the panels' first polls wait for it, or for a 3 s timeout.

(function (root) {
  "use strict";

  // How long the panels wait for the restore before polling anyway. Retuning stops each moved
  // decoder, which is usually quick; a stuck tool can hold it for several seconds. The console
  // keeps that safe on its own (a poll's claim waits for the restore, and the restore never undoes
  // a newer tune), so this only decides when the panels ask and when the rail starts to speak.
  var TIMEOUT_MS = 3000;

  var script = document.currentScript;
  var lessonId = script && script.getAttribute("data-lesson-id");
  if (!lessonId) return;

  // The rail's note: hidden while all is well, so a restore that worked says nothing. It has two
  // short lines, the verdict and why, each read at a glance in the room the rail has left beside
  // "Predict first — it sticks" (about 14 characters), so no word depends on a hover.
  var note = document.querySelector("[data-lesson-tuning]");
  var head = note && note.querySelector("[data-lesson-tuning-head]");
  var why = note && note.querySelector("[data-lesson-tuning-why]");

  // A reason longer than the rail's line (the console's own words for a band it cannot take)
  // opens whole under the rail, where it wraps; a tap on it closes it, and a tap on the rail's
  // note opens it again. A reason that fits the rail opens nothing.
  var RAIL_CHARS = 14;
  var full = document.querySelector("[data-lesson-tuning-full]");
  var fullText = document.querySelector("[data-lesson-tuning-full-text]");
  var longReason = null;

  function showFull(open) {
    if (!full || !fullText) return;
    fullText.textContent = open ? longReason : "";
    full.hidden = !open;
  }

  if (full) full.addEventListener("click", function () { showFull(false); });
  if (note && note.addEventListener) {
    note.addEventListener("click", function () { if (longReason) showFull(true); });
  }

  function say(verdict, reason) {
    if (!head || !why) return;
    head.textContent = verdict;
    why.textContent = reason || "";
    note.title = reason ? verdict + " · " + reason : verdict;
    note.hidden = false;
    longReason = reason && reason.length > RAIL_CHARS ? reason : null;
    showFull(!!longReason);
  }

  function clear() {
    if (!head || !why) return;
    head.textContent = "";
    why.textContent = "";
    note.title = "";
    note.hidden = true;
    longReason = null;
    showFull(false);
  }

  // What the console's answer means for the rail, as [verdict, why], or null when every
  // receiver is on the lesson's frequency. A step the console skipped for a newer action is not
  // "done": the learner's own tune ("you retuned") or a newer lesson's restore. A refusal gives
  // the console's own reason: a band the sweep cannot take, a stale restore, or the status.
  function outcome(res) {
    return res.json().then(function (body) { return read(res, body || {}); },
                           function () { return read(res, {}); });
  }

  function read(res, body) {
    if (res.ok) {
      if (body.tuned !== false) return null;
      var skipped = body.skipped || {};
      var why = Object.keys(skipped).map(function (k) { return skipped[k]; });
      if (why.indexOf("you retuned") >= 0) return ["Tuning skipped", "you retuned"];
      if (why.indexOf("a newer lesson") >= 0) return ["Tuning skipped", "lesson changed"];
      if (why.indexOf("capturing") >= 0) {
        return [skipped.sstv === "capturing" ? "SSTV capturing" : "Capture active", "left running"];
      }
      return ["Tuning skipped", "lesson changed"];
    }
    if (body.stale) return ["Not retuned", "lesson changed"];
    var reason = body.reason || body.detail;
    return ["Not retuned", typeof reason === "string" && reason ? reason : "error " + res.status];
  }

  // Past the timeout the rail says what the console is doing, and only what the console has just
  // confirmed. The console's gate state is a read-only GET, asked again every WAIT_POLL_MS while
  // this restore is pending, and it stops once the restore answers. Each ask has a time limit
  // (STATUS_TIMEOUT_MS); an answer that is late, failed or not understood confirms nothing.
  // - A restore held up by a ppm calibration (which holds the radio for its capture) is
  //   "measuring", never "Tuning…".
  // - A restore under way is "Tuning…".
  // - Anything else is a plain wait that names no activity: before the first answer, after an
  //   unconfirmed one, and when the gate is idle while this restore's own answer is still on its
  //   way (a refused restore has finished; its answer will say why).
  var WAIT_POLL_MS = 1000;
  var STATUS_TIMEOUT_MS = 1500;
  var WAITING = "Waiting…";

  // The gate's state, or null when it cannot be confirmed in time. Resolves exactly once.
  function gateState() {
    return new Promise(function (resolve) {
      var settled = false;
      var abort = typeof AbortController === "function" ? new AbortController() : null;
      function finish(state) {
        if (settled) return;
        settled = true;
        clearTimeout(limit);
        resolve(state && typeof state === "object" ? state : null);
      }
      var limit = setTimeout(function () {
        if (abort) abort.abort();
        finish(null);
      }, STATUS_TIMEOUT_MS);
      var opts = { cache: "no-store" };
      if (abort) opts.signal = abort.signal;
      fetch("/api/tuning", opts)
        .then(function (res) { return res.ok ? res.json() : null; })
        .then(finish, function () { finish(null); });
    });
  }

  function sayWaiting(isCurrent) {
    say(WAITING);
    (function ask() {
      if (!isCurrent()) return;
      gateState().then(function (state) {
        if (!isCurrent()) return;
        if (state && state.restoring && state.waiting_on === "calibration") {
          say("Radio busy", "measuring ppm");
        } else if (state && state.restoring) {
          say("Tuning…");
        } else {
          say(WAITING);
        }
        setTimeout(ask, WAIT_POLL_MS);
      });
    })();
  }

  var latest = 0;
  var restoreListeners = [];
  var tuning = {
    ready: null,
    onRestore: function (fn) {
      if (typeof fn === "function") restoreListeners.push(fn);
    },
  };

  // One restore: the learner's action, stamped on the console's clock (action-clock.js), so a
  // request that reaches the console late is ordered by when the learner opened the lesson. The
  // page goes on as soon as it is sent; nothing here waits on the console. The panels below hold
  // their first poll on `ready`, which opens when the restore answers or, failing that, at the
  // timeout. Only the newest restore's answer is shown.
  function restore(opening) {
    var run = ++latest;
    var current = function () { return run === latest; };
    var answered = false;
    var open;
    var currentReady = new Promise(function (resolve) { open = resolve; });
    tuning.ready = currentReady;
    if (!opening) {
      restoreListeners.forEach(function (fn) { fn(currentReady); });
    }
    // The first restore is the learner's act of opening the lesson, so it is stamped at the
    // page's navigation start, however late this script ran; a later one (a bfcache show) now.
    var clock = root.ActionClock;
    var stamp = clock && (opening && clock.navigationStamp ? clock.navigationStamp() : clock.stamp());
    var url = "/api/tuning?lesson_id=" + encodeURIComponent(lessonId) +
      (stamp ? "&epoch=" + encodeURIComponent(stamp.epoch) + "&at=" + stamp.at : "");

    var timer = setTimeout(function () {
      if (!answered && current()) sayWaiting(function () { return !answered && current(); });
      open({ ok: false, timedOut: true });
    }, TIMEOUT_MS);

    fetch(url, { method: "POST", cache: "no-store" })
      .then(function (res) {
        return outcome(res).then(function (problem) {
          return { ok: Boolean(res && res.ok), problem: problem };
        });
      }, function () {
        return { ok: false, problem: ["Not retuned", "no console"] };
      })
      .then(function (result) {
        answered = true;
        clearTimeout(timer);
        if (current()) {
          if (result.problem) say(result.problem[0], result.problem[1]);
          else clear();
        }
        open({ ok: result.ok });
      });
  }

  restore(true);

  // Shown again from the back/forward cache (Back, after another lesson retuned the radios): the
  // page is as it was left, with no load to post its restore, so it posts it again. Its clock
  // still maps the browser's timeline onto the console's (both ran on while it was frozen), so
  // the stamp taken now is current, and the restore is newer than the other lesson's.
  if (root.addEventListener) {
    root.addEventListener("pageshow", function (event) {
      if (event && event.persisted) restore(false);
    });
  }

  root.LessonTuning = tuning;
})(this);
