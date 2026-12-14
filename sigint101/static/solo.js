// ABOUTME: Drives Tier C solo unit tiles and the Hunt -> Result screen.
// ABOUTME: Reuses LiveFind.clock, keeps its 5-state mark map, and enforces leak-free pre-pass copy.

(function () {
  "use strict";

  var MARKS = {
    idle: { word: "READY", cls: "solo-mark solo-mark--idle" },
    active: { word: "HUNTING", cls: "solo-mark solo-mark--active" },
    passed: { word: "PASSED", cls: "solo-mark solo-mark--passed" },
    expired: { word: "TIME UP", cls: "solo-mark solo-mark--expired" },
    unreadable: { word: "UNREADABLE", cls: "solo-mark solo-mark--unreadable" },
  };

  var START_LABELS = {
    idle: "Start",
    active: "Restart",
    passed: "Try again",
    expired: "Start again",
  };

  function markFor(state) {
    return MARKS[state] || MARKS.idle;
  }

  function startLabel(state) {
    return START_LABELS[state] || START_LABELS.idle;
  }

  function clock(remainingSeconds) {
    if (typeof window !== "undefined" && window.LiveFind && typeof window.LiveFind.clock === "function") {
      return window.LiveFind.clock(remainingSeconds);
    }
    var raw = Number(remainingSeconds);
    var secs = !isFinite(raw) || raw <= 0 ? 0 : Math.floor(raw);
    var mins = Math.floor(secs / 60);
    var rem = secs % 60;
    return (mins < 10 ? "0" : "") + mins + ":" + (rem < 10 ? "0" : "") + rem;
  }

  function huntEvidenceLine(body) {
    if (!body || typeof body !== "object") return "";
    if (body.error) return String(body.error);
    if (body.reason === "clock_moved") return "The clock changed. Start again.";
    if (body.notice) return String(body.notice);
    if (body.passed_before_date) return "Passed before \u00b7 " + String(body.passed_before_date);
    return "";
  }

  function renderResultLeg(container, leg, summaryMark) {
    var heardEl = container.querySelector("[data-solo-result-heard]");
    if (heardEl) heardEl.textContent = leg && leg.evidence ? leg.evidence : "";
    if (summaryMark) {
      if (leg && leg.passed) {
        summaryMark.className = "solo-part-mark solo-part-mark--ok";
        summaryMark.textContent = leg.band_label + "\nHEARD";
      } else {
        summaryMark.className = "solo-part-mark";
        summaryMark.textContent = "";
      }
    }
  }

  var api = {
    markFor: markFor,
    startLabel: startLabel,
    clock: clock,
    huntEvidenceLine: huntEvidenceLine,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof window !== "undefined") {
    window.SoloUI = api;
  }
  if (typeof document === "undefined") {
    return;
  }

  function bindTile(el) {
    var soloId = el.getAttribute("data-solo-id");
    if (!soloId) return;
    var markEl = el.querySelector("[data-solo-mark]");
    var clockEl = el.querySelector("[data-solo-clock]");
    var currentState = "idle";
    var remaining = 0;

    function render(body) {
      if (!body || typeof body !== "object") return;
      currentState = body.state || "idle";
      remaining = Math.max(0, Number(body.remaining_s) || 0);
      var mark = markFor(currentState);
      if (markEl) {
        markEl.textContent = mark.word;
        markEl.className = mark.cls;
      }
      if (clockEl) {
        clockEl.textContent = clock(remaining);
        clockEl.hidden = currentState !== "active";
      }
    }

    function schedule() {
      setTimeout(poll, 2000);
    }

    function poll() {
      fetch("/api/solos/" + encodeURIComponent(soloId))
        .then(function (resp) { return resp && resp.ok ? resp.json() : null; })
        .then(function (body) { if (body) render(body); })
        .catch(function () { /* keep last state */ })
        .finally(schedule);
    }

    setInterval(function () {
      if (currentState !== "active") return;
      remaining = Math.max(0, remaining - 1);
      if (clockEl) clockEl.textContent = clock(remaining);
    }, 1000);

    poll();
  }

  function bindScreen(el) {
    var soloId = el.getAttribute("data-solo-id");
    if (!soloId) return;

    var views = {
      hunt: el.querySelector('[data-solo-view="hunt"]'),
      result: el.querySelector('[data-solo-view="result"]'),
    };
    var markEl = el.querySelector("[data-solo-mark]");
    var clockEl = el.querySelector("[data-solo-clock]");
    var startBtn = el.querySelector("[data-solo-start]");
    var evidenceEl = el.querySelector("[data-solo-evidence]");
    var resultMarkEl = el.querySelector("[data-solo-result-mark]");
    var resultReading = el.querySelector("[data-solo-result-reading]");
    var retryBtn = el.querySelector("[data-solo-retry]");

    var generation = 0;
    var currentState = "idle";
    var remaining = 0;

    function showView(name) {
      Object.keys(views).forEach(function (k) {
        if (views[k]) views[k].hidden = (k !== name);
      });
    }

    function render(body) {
      if (!body || typeof body !== "object") return;
      currentState = body.state || "idle";
      remaining = Math.max(0, Number(currentState === "idle" ? body.window_s : body.remaining_s) || 0);

      var mark = markFor(currentState);
      if (markEl) {
        markEl.textContent = mark.word;
        markEl.className = mark.cls;
      }
      if (clockEl) clockEl.textContent = clock(remaining);
      if (startBtn) {
        startBtn.textContent = startLabel(currentState);
        startBtn.className = "btn " + (currentState === "active" ? "btn--secondary" : "btn--primary") + " solo-hunt__start";
      }
      if (evidenceEl) evidenceEl.textContent = huntEvidenceLine(body);

      if (Array.isArray(body.legs)) {
        body.legs.forEach(function (leg) {
          var tag = el.querySelector('[data-solo-leg-tag="' + leg.slot + '"]');
          if (tag) {
            tag.textContent = leg.passed ? "HEARD" : "HUNT";
          }
        });
      }

      if (currentState === "passed") {
        var enteringResult = resultReading && views.result.hidden;
        if (resultMarkEl) {
          resultMarkEl.textContent = mark.word;
          resultMarkEl.className = mark.cls;
        }
        if (resultReading && Array.isArray(body.legs)) {
          body.legs.forEach(function (leg) {
            var card = el.querySelector('[data-solo-result-leg="' + leg.slot + '"]');
            var summary = el.querySelector('[data-solo-result-summary="' + leg.slot + '"]');
            if (card) renderResultLeg(card, leg, summary);
          });
        } else if (views.result && Array.isArray(body.legs) && body.legs.length) {
          renderResultLeg(views.result, body.legs[0]);
        }
        showView("result");
        if (enteringResult) resultReading.scrollTop = 0;
        // The cards can grow without resizing the visible band when opening straight into Result.
        if (resultReading) resultReading.dispatchEvent(new Event("scroll"));
        return;
      }

      showView("hunt");
    }

    function doStart() {
      generation += 1;
      var postGen = generation;
      fetch("/api/solos/" + encodeURIComponent(soloId) + "/start", { method: "POST" })
        .then(function (resp) {
          if (!resp) return null;
          return resp.json().catch(function () { return null; });
        })
        .then(function (body) {
          if (postGen !== generation) return;
          if (body) render(body);
        })
        .catch(function () { /* next poll refreshes */ });
    }

    if (startBtn) startBtn.addEventListener("click", doStart);
    if (retryBtn) retryBtn.addEventListener("click", doStart);

    function schedulePoll() {
      setTimeout(poll, 2000);
    }

    function poll() {
      var myGen = generation;
      fetch("/api/solos/" + encodeURIComponent(soloId))
        .then(function (resp) { return resp && resp.ok ? resp.json() : null; })
        .then(function (body) {
          if (myGen !== generation) return;
          if (body) render(body);
        })
        .catch(function () { /* keep last state */ })
        .finally(schedulePoll);
    }

    setInterval(function () {
      if (currentState !== "active") return;
      remaining = Math.max(0, remaining - 1);
      if (clockEl) clockEl.textContent = clock(remaining);
    }, 1000);

    // Expose deterministic state setter for headless render checks without mutating the console.
    window.__soloRenderApply = function (body) {
      render(body);
    };

    poll();
  }

  var screen = document.querySelector("[data-solo-screen]");
  if (screen) bindScreen(screen);

  var tiles = document.querySelectorAll("[data-solo-tile]");
  for (var j = 0; j < tiles.length; j += 1) {
    bindTile(tiles[j]);
  }
})();
