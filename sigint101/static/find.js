// ABOUTME: Drives the Tier B live-find unit tile and challenge screen via /api/challenges/<n>.
// ABOUTME: Polls every 2 s, ticks the countdown each second, and drops stale pre-Start polls.

(function () {
  "use strict";

  var MARKS = {
    idle: { word: "READY", cls: "find-mark find-mark--idle" },
    active: { word: "HUNTING", cls: "find-mark find-mark--active" },
    passed: { word: "FOUND", cls: "find-mark find-mark--passed" },
    expired: { word: "TIME UP", cls: "find-mark find-mark--expired" },
    unreadable: { word: "UNREADABLE", cls: "find-mark find-mark--unreadable" },
  };

  var START_LABELS = {
    idle: "Start",
    active: "Restart",
    passed: "Try again",
    expired: "Start again",
    unreadable: "Unavailable",
  };

  var INSTRUMENT_LABELS = {
    ism: "ISM",
    rds: "RDS",
    lora: "LoRa",
    adsb: "ADS-B",
    aprs: "APRS",
    pager: "POCSAG",
    acars: "ACARS",
    ais: "AIS",
    dmr: "DMR/P25",
  };

  function markFor(state) {
    return MARKS[state] || MARKS.unreadable;
  }

  function startLabel(state) {
    return START_LABELS[state] || START_LABELS.idle;
  }

  function clock(remainingSeconds) {
    var raw = Number(remainingSeconds);
    var secs = !isFinite(raw) || raw <= 0 ? 0 : Math.floor(raw);
    var mins = Math.floor(secs / 60);
    var rem = secs % 60;
    return (mins < 10 ? "0" : "") + mins + ":" + (rem < 10 ? "0" : "") + rem;
  }

  function formatFreq(freqHz) {
    if (Array.isArray(freqHz)) {
      var parts = freqHz
        .filter(function (hz) { return typeof hz === "number" && hz > 0; })
        .map(function (hz) { return Number((hz / 1e6).toFixed(3)).toString(); });
      return parts.length ? parts.join(" / ") + " MHz" : "";
    }
    if (typeof freqHz === "number" && isFinite(freqHz) && freqHz > 0) {
      return Number((freqHz / 1e6).toFixed(3)).toString() + " MHz";
    }
    return "";
  }

  function formatUtc(ts) {
    if (typeof ts !== "number" || !isFinite(ts)) return "";
    var d = new Date(ts * 1000);
    if (isNaN(d.getTime())) return "";
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return (
      d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()) +
      " " + pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + ":" + pad(d.getUTCSeconds()) +
      " UTC"
    );
  }

  function passParts(latest) {
    var inst = INSTRUMENT_LABELS[latest.instrument] || String(latest.instrument || "").toUpperCase();
    var parts = [inst];
    if (latest.tool) parts.push(String(latest.tool));
    var freq = formatFreq(latest.freq_hz);
    if (freq) parts.push(freq);
    var when = formatUtc(latest.passed_at);
    if (when) parts.push(when);
    return parts.join(" · ");
  }

  function evidenceLine(body) {
    if (!body || typeof body !== "object") return "";
    if (body.state === "unreadable" && body.latest_pass) {
      return "Found before: " + passParts(body.latest_pass);
    }
    if (body.error) return String(body.error);
    if (body.state === "passed" && body.latest_pass) {
      return "Found: " + passParts(body.latest_pass);
    }
    if (body.reason === "clock_moved") {
      return "The clock changed. Start again.";
    }
    if (body.notice) {
      return String(body.notice);
    }
    if (body.latest_pass) {
      return "Found before: " + passParts(body.latest_pass);
    }
    return "";
  }

  function benchMarkFor(body) {
    if (!body || typeof body !== "object") {
      return { word: "UNREADABLE", cls: "bench-mark bench-mark--unreadable" };
    }
    if (body.state === "unreadable") {
      return { word: "UNREADABLE", cls: "bench-mark bench-mark--unreadable" };
    }
    if (body.passed_ever || body.practice_badge === "PRACTICE" || body.state === "passed") {
      return { word: "PRACTICE", cls: "bench-mark bench-mark--passed" };
    }
    if (body.clip_available === false) {
      return { word: "NO CLIP", cls: "bench-mark bench-mark--no_clip" };
    }
    if (body.state === "replaying") {
      return { word: "REPLAYING", cls: "bench-mark bench-mark--replaying" };
    }
    return { word: "READY", cls: "bench-mark bench-mark--idle" };
  }

  function benchEvidenceLine(body) {
    if (!body || typeof body !== "object") return "";
    if (body.save_warning) return String(body.save_warning);
    if (body.error) return String(body.error);
    if (body.evidence) return String(body.evidence);
    return "";
  }

  function benchAnswerPayload(choiceId, body) {
    var attempt = body && body.attempt;
    if (!attempt) return null;
    return {
      choice: choiceId,
      attempt_id: attempt.attempt_id,
      run_id: attempt.run_id,
      started_at: attempt.started_at,
    };
  }

  var api = {
    markFor: markFor,
    startLabel: startLabel,
    clock: clock,
    evidenceLine: evidenceLine,
    benchMarkFor: benchMarkFor,
    benchEvidenceLine: benchEvidenceLine,
    benchAnswerPayload: benchAnswerPayload,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof window !== "undefined") {
    window.LiveFind = api;
  }
  if (typeof document === "undefined") {
    return;
  }

  function bindWidget(el, isScreen) {
    var unitId = el.getAttribute("data-unit-id");
    if (!unitId) return;
    var markEl = el.querySelector("[data-find-mark]");
    var clockEl = el.querySelector("[data-find-clock]");
    var startBtn = isScreen ? el.querySelector("[data-find-start]") : null;
    var evidenceEl = isScreen ? el.querySelector("[data-find-evidence]") : null;

    var generation = 0;
    var currentState = "idle";
    var remaining = 0;

    function render(body) {
      if (!body || typeof body !== "object") return;
      currentState = body.state || "idle";
      remaining = Math.max(0, Number(currentState === "idle" ? body.window_s : body.remaining_s) || 0);
      var mark = markFor(currentState);
      if (markEl) {
        markEl.textContent = mark.word;
        markEl.className = mark.cls;
      }
      if (clockEl) {
        clockEl.textContent = clock(remaining);
        if (!isScreen) {
          clockEl.hidden = currentState !== "active";
        }
      }
      if (startBtn) {
        startBtn.textContent = startLabel(currentState);
        startBtn.className = "btn " + (currentState === "active" ? "btn--secondary" : "btn--primary") + " find-screen__start";
        startBtn.disabled = currentState === "unreadable";
      }
      if (evidenceEl) {
        evidenceEl.textContent = evidenceLine(body);
      }
    }

    function schedulePoll() {
      setTimeout(poll, 2000);
    }

    function poll() {
      var myGen = generation;
      fetch("/api/challenges/" + unitId)
        .then(function (resp) {
          if (!resp) return null;
          if (!resp.ok && resp.status !== 503 && resp.status !== 500) return null;
          return resp.json().catch(function () { return null; });
        })
        .then(function (body) {
          if (myGen !== generation) return;
          if (body && body.state) render(body);
        })
        .catch(function () { /* keep last known state until next poll */ })
        .finally(schedulePoll);
    }

    if (startBtn) {
      startBtn.addEventListener("click", function () {
        generation += 1;
        var postGen = generation;
        fetch("/api/challenges/" + unitId + "/start", { method: "POST" })
          .then(function (resp) {
            if (!resp) return null;
            return resp.json().catch(function () { return null; });
          })
          .then(function (body) {
            if (postGen !== generation) return;
            if (body) render(body);
          })
          .catch(function () { /* next poll will refresh */ });
      });
    }

    setInterval(function () {
      if (currentState !== "active") return;
      remaining = Math.max(0, remaining - 1);
      if (clockEl) {
        clockEl.textContent = clock(remaining);
      }
    }, 1000);

    poll();
  }

  function _nodeText(el) {
    if (!el) return "";
    if (el.children && el.children.length) {
      var parts = [];
      for (var idx = 0; idx < el.children.length; idx += 1) {
        parts.push(_nodeText(el.children[idx]));
      }
      return parts.join(" ");
    }
    return el.textContent ? String(el.textContent) : "";
  }

  function _benchClipMissingHidden(body, mark) {
    if (!body || typeof body !== "object") return true;
    if (body.clip_available !== false) return true;
    if (body.state === "unreadable") return true;
    return Boolean(mark && mark.word === "NO CLIP");
  }

  function _benchRowValue(row, field) {
    if (!row || typeof row !== "object" || !field) return undefined;
    var readings = row.readings;
    if (readings && typeof readings === "object" && Object.prototype.hasOwnProperty.call(readings, field)) {
      return readings[field];
    }
    if (Object.prototype.hasOwnProperty.call(row, field)) {
      return row[field];
    }
    return undefined;
  }

  function _benchChoiceLabels(body, choiceBtns) {
    var labels = [];
    if (body && Array.isArray(body.choices)) {
      for (var i = 0; i < body.choices.length; i += 1) {
        var lbl = body.choices[i] && body.choices[i].label;
        if (lbl !== undefined && lbl !== null && String(lbl).trim()) {
          labels.push(String(lbl).trim());
        }
      }
    }
    if (!labels.length && choiceBtns) {
      for (var j = 0; j < choiceBtns.length; j += 1) {
        var txt = choiceBtns[j] && choiceBtns[j].textContent ? String(choiceBtns[j].textContent).trim() : "";
        if (txt) labels.push(txt);
      }
    }
    return labels;
  }

  function _benchEligibleValue(row, displayField, matchModel, choiceLabels) {
    if (!row || typeof row !== "object" || !displayField) return null;
    if (matchModel && row.model !== matchModel) return null;
    var val = _benchRowValue(row, displayField);
    if (val === undefined || val === null) return null;
    var strVal = String(val);
    if (choiceLabels.length && choiceLabels.indexOf(strVal) === -1) return null;
    return strVal;
  }

  function _ensureRowInViewport(scrollBox, rowEl) {
    if (!scrollBox || !rowEl) return true;
    if (typeof scrollBox.getBoundingClientRect !== "function" ||
        typeof rowEl.getBoundingClientRect !== "function") {
      return true;
    }
    var box = scrollBox.getBoundingClientRect();
    var row = rowEl.getBoundingClientRect();
    if (!box || !row || box.height <= 0 || row.height <= 0) return true;
    if (row.top < box.top - 1 || row.bottom > box.bottom + 1) {
      var delta = row.bottom > box.bottom ? (row.bottom - box.bottom) : (row.top - box.top);
      scrollBox.scrollTop = Math.max(0, (scrollBox.scrollTop || 0) + delta);
      row = rowEl.getBoundingClientRect();
    }
    return row.top >= box.top - 1 && row.bottom <= box.bottom + 1;
  }

  function bindBenchTile(el) {
    var unitId = el.getAttribute("data-unit-id");
    if (!unitId) return;
    var markEl = el.querySelector("[data-bench-mark]");
    var clipEl = el.querySelector("[data-bench-clip]");
    var generation = 0;

    function poll() {
      var myGen = generation;
      fetch("/api/challenges/" + unitId + "/bench")
        .then(function (resp) {
          if (!resp) return null;
          if (!resp.ok && resp.status !== 503) return null;
          return resp.json().catch(function () { return null; });
        })
        .then(function (body) {
          if (myGen !== generation || !body || !markEl) return;
          var mark = benchMarkFor(body);
          markEl.textContent = mark.word;
          markEl.className = mark.cls;
          if (clipEl) {
            clipEl.textContent = "NO CLIP";
            clipEl.hidden = _benchClipMissingHidden(body, mark);
          }
        })
        .catch(function () {})
        .finally(function () { setTimeout(poll, 2000); });
    }

    poll();
  }

  function bindBenchScreen(el) {
    var unitId = el.getAttribute("data-unit-id");
    if (!unitId) return;
    var defaultDisplayField = el.getAttribute("data-display-field") || "";
    var matchModel = el.getAttribute("data-match-model") || "";
    var markEl = el.querySelector("[data-bench-mark]");
    var clipEl = el.querySelector("[data-bench-clip]");
    var runBtn = el.querySelector("[data-bench-run]");
    var listEl = el.querySelector("[data-bench-list]");
    var scrollBox = listEl && listEl.closest
      ? (listEl.closest(".bench-replay__list") || listEl.parentElement)
      : (listEl ? listEl.parentElement : null);
    var emptyEl = el.querySelector("[data-bench-empty]");
    var evidenceEl = el.querySelector("[data-bench-evidence]");
    var replayMark = el.querySelector("[data-replay-mark]");
    var choiceBtns = Array.prototype.slice.call(el.querySelectorAll("[data-bench-choice]") || []);

    var generation = 0;
    var latestBody = null;
    var busy = false;
    var currentState = "idle";
    var stickyFeedback = null;
    var pollTimer = null;
    var revealedRunKey = null;

    function clearPollTimer() {
      if (pollTimer !== null) {
        clearTimeout(pollTimer);
        pollTimer = null;
      }
    }

    function render(body) {
      if (!body || typeof body !== "object") return;
      latestBody = body;
      currentState = body.state || "idle";
      var attemptId = body.attempt ? body.attempt.attempt_id : null;
      var runId = body.attempt ? (body.attempt.run_id || "") : "";
      var runKey = attemptId ? (String(attemptId) + "|" + String(runId)) : null;
      if (!runKey || (revealedRunKey !== null && revealedRunKey !== runKey)) {
        revealedRunKey = null;
      }
      var tries = body.attempt && typeof body.attempt.tries === "number" ? body.attempt.tries : 0;
      if (stickyFeedback && stickyFeedback.attemptId !== attemptId) {
        stickyFeedback = null;
      }
      if (body.save_warning) {
        stickyFeedback = { attemptId: attemptId, tries: tries, kind: "warning", text: String(body.save_warning) };
      } else if (body.state === "passed") {
        if (stickyFeedback && stickyFeedback.kind === "miss") stickyFeedback = null;
      } else if (body.evidence && body.can_answer && !body.error) {
        stickyFeedback = { attemptId: attemptId, tries: tries, kind: "miss", text: String(body.evidence) };
      } else if (stickyFeedback && stickyFeedback.kind === "miss" && stickyFeedback.tries !== tries) {
        stickyFeedback = null;
      }
      var displayField = body.display_field || defaultDisplayField;
      var choiceLabels = _benchChoiceLabels(body, choiceBtns);
      var mark = benchMarkFor(body);
      if (markEl) {
        markEl.textContent = mark.word;
        markEl.className = mark.cls;
      }
      if (clipEl) {
        clipEl.textContent = "NO CLIP";
        clipEl.hidden = _benchClipMissingHidden(body, mark);
      }
      if (runBtn) {
        runBtn.textContent = body.attempt && !body.clip_stale ? "Re-run clip" : "Run clip";
        runBtn.disabled = busy || !body.clip_available || currentState === "unreadable";
      }

      // Render owned decoded rows with opt-in showField, identify the eligible decoded row
      // explicitly, bring it into the 94 px viewport once per run before enabling the three
      // chips, and preserve the learner's scroll position on later same-run polls (F1a).
      var savedScrollTop = scrollBox ? (scrollBox.scrollTop || 0) : 0;
      var rows = Array.isArray(body.decodes) ? body.decodes : [];
      var matchedLi = null;
      if (listEl) {
        listEl.replaceChildren();
        var renderer = (typeof window !== "undefined" && window.DecodePanel && window.DecodePanel.renderRow)
          ? window.DecodePanel.renderRow
          : (typeof DecodePanel !== "undefined" && DecodePanel.renderRow ? DecodePanel.renderRow : null);
        for (var i = 0; i < rows.length; i += 1) {
          if (renderer) {
            var li = renderer(document, rows[i], replayMark, { showField: displayField });
            listEl.appendChild(li);
            var eligibleVal = _benchEligibleValue(rows[i], displayField, matchModel, choiceLabels);
            if (eligibleVal !== null) {
              var readEl = li.querySelector ? li.querySelector(".decoder__read") : null;
              var targetText = _nodeText(readEl || li);
              if (targetText.indexOf(displayField + ": " + eligibleVal) !== -1) {
                if (li.setAttribute) li.setAttribute("data-bench-match", "1");
                matchedLi = li;
              }
            }
          }
        }
      }
      if (scrollBox) {
        scrollBox.scrollTop = savedScrollTop;
      }
      if (emptyEl) {
        emptyEl.hidden = rows.length > 0;
        if (!emptyEl.hidden) {
          emptyEl.textContent = !body.clip_available
            ? "Bench recording is missing."
            : body.clip_stale
              ? "Clip changed on disk — run the clip again."
              : currentState === "replaying"
                ? "Decoding recorded clip…"
                : "Run the clip to decode a sensor burst.";
        }
      }
      var eligibleVisible = false;
      var canReveal = Boolean(
        !busy &&
        body.can_answer === true &&
        !body.clip_stale &&
        body.attempt &&
        rows.length > 0 &&
        matchedLi
      );
      if (canReveal) {
        if (runKey && revealedRunKey === runKey) {
          eligibleVisible = true;
        } else if (_ensureRowInViewport(scrollBox, matchedLi)) {
          revealedRunKey = runKey;
          eligibleVisible = true;
        }
      }
      var allowAnswer = Boolean(canReveal && eligibleVisible);
      for (var c = 0; c < choiceBtns.length; c += 1) {
        choiceBtns[c].disabled = !allowAnswer;
      }
      if (evidenceEl) {
        var line = benchEvidenceLine(body);
        if (!body.save_warning && !body.error && stickyFeedback && stickyFeedback.attemptId === attemptId) {
          if (stickyFeedback.kind === "warning" || !line) {
            line = stickyFeedback.text;
          }
        }
        evidenceEl.textContent = line;
      }
    }

    function schedulePoll() {
      clearPollTimer();
      if (busy) return;
      pollTimer = setTimeout(poll, currentState === "replaying" ? 500 : 2000);
    }

    function poll() {
      pollTimer = null;
      if (busy) return;
      var myGen = generation;
      fetch("/api/challenges/" + unitId + "/bench")
        .then(function (resp) {
          if (!resp) return null;
          if (!resp.ok && resp.status !== 503 && resp.status !== 409) return null;
          return resp.json().catch(function () { return null; });
        })
        .then(function (body) {
          if (busy || myGen !== generation) return;
          if (body && body.state) render(body);
        })
        .catch(function () {})
        .finally(function () {
          if (!busy && myGen === generation) schedulePoll();
        });
    }

    if (runBtn) {
      runBtn.addEventListener("click", function () {
        if (busy) return;
        clearPollTimer();
        stickyFeedback = null;
        generation += 1;
        var postGen = generation;
        busy = true;
        runBtn.disabled = true;
        fetch("/api/challenges/" + unitId + "/bench/start", { method: "POST" })
          .then(function (resp) {
            if (!resp) return null;
            return resp.json().catch(function () { return null; });
          })
          .then(function (body) {
            if (postGen !== generation) return;
            generation += 1;
            busy = false;
            if (body) render(body);
            schedulePoll();
          })
          .catch(function () {
            if (postGen === generation) {
              generation += 1;
              busy = false;
              schedulePoll();
            }
          });
      });
    }

    choiceBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (busy || btn.disabled) return;
        var choiceId = btn.getAttribute("data-bench-choice");
        var payload = benchAnswerPayload(choiceId, latestBody);
        if (!choiceId || !payload) return;
        clearPollTimer();
        generation += 1;
        var postGen = generation;
        busy = true;
        fetch("/api/challenges/" + unitId + "/bench/answer", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(payload),
        })
          .then(function (resp) {
            if (!resp) return null;
            return resp.json().catch(function () { return null; });
          })
          .then(function (body) {
            if (postGen !== generation) return;
            generation += 1;
            busy = false;
            if (body) render(body);
            schedulePoll();
          })
          .catch(function () {
            if (postGen === generation) {
              generation += 1;
              busy = false;
              schedulePoll();
            }
          });
      });
    });

    poll();
  }

  var screen = document.querySelector("[data-find-screen]");
  if (screen) bindWidget(screen, true);

  var benchScreen = document.querySelector("[data-bench-screen]");
  if (benchScreen) bindBenchScreen(benchScreen);

  var tiles = document.querySelectorAll("[data-find-tile]");
  for (var i = 0; i < tiles.length; i += 1) {
    bindWidget(tiles[i], false);
  }

  var benchTiles = document.querySelectorAll("[data-bench-tile]");
  for (var j = 0; j < benchTiles.length; j += 1) {
    bindBenchTile(benchTiles[j]);
  }
})();
