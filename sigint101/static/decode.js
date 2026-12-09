// ABOUTME: Displays live or recorded rtl_433 rows for the ISM panel.
// ABOUTME: A mode change retires its old requests before they can paint or schedule another poll.

(function (root) {
  "use strict";

  // Under node's test runner the file is loaded for its pure formatters — the ones that turn a
  // decode into the line a learner reads — and there is no document. Export them and stop before
  // any DOM access; in the browser there is no `module`, so the panel runs instead.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      formatMHz: formatMHz, summarizeReadings: summarizeReadings, toneLabel: toneLabel,
      renderRow: renderRow,
    };
    return;
  }

  // rtl_433 reports MHz to three places; the panel keeps that resolution so a learner can see the
  // two FSK tones differ by tens of kHz.
  function formatMHz(hz) {
    return (hz / 1e6).toFixed(3);
  }

  // The sensor's actual message, as a compact line. Temperature and humidity lead when present
  // (the weather-sensor case M10 uses); otherwise whatever fields the device reported, minus the
  // identity keys that are not a reading. When opts.showField is passed (Tier A bench mode),
  // explicitly prepend `<field>: <value>` so the learner sees the exact decoded answer field on
  // screen before answering. Default (opts omitted) is byte-identical for live ISM.
  function summarizeReadings(readings, opts) {
    readings = readings || {};
    var showField = opts && opts.showField ? String(opts.showField) : "";
    var parts = [];
    var showed = false;
    if (showField && Object.prototype.hasOwnProperty.call(readings, showField) &&
        readings[showField] !== undefined && readings[showField] !== null) {
      parts.push(showField + ": " + String(readings[showField]));
      showed = true;
    }
    var summaryParts = [];
    if ("temperature_C" in readings) summaryParts.push(Number(readings.temperature_C).toFixed(1) + " °C");
    if ("humidity" in readings) summaryParts.push(readings.humidity + "% RH");
    if (!summaryParts.length) {
      Object.keys(readings).forEach(function (k) {
        if (k === "id" || k === "channel") return;   // identity, not a reading
        if (showed && k === showField) return;
        summaryParts.push(k + " " + readings[k]);
      });
    }
    return parts.concat(summaryParts).join(" · ");
  }

  // FSK rides two frequencies, so it is shown as a mark/space pair — the shape of the lesson.
  // ASK is one frequency switched on and off, so it shows a single tone.
  function toneLabel(decode) {
    if (decode.mod === "FSK" && decode.freq2_hz) {
      return formatMHz(decode.freq_hz) + " / " + formatMHz(decode.freq2_hz) + " MHz";
    }
    return formatMHz(decode.freq_hz) + " MHz";
  }

  // Also used by other course screens that show a decoded row.
  function renderRow(doc, decode, replayMark, opts) {
    var row = doc.createElement("li");
    row.className = "decoder__item decoder__item--" + (decode.mod === "FSK" ? "fsk" : "ask");
    if (replayMark) {
      row.className += " decoder__item--replay";
      row.appendChild(replayMark.content.cloneNode(true));
    }
    function append(kind, text) {
      var span = doc.createElement("span");
      span.className = "decoder__" + kind;
      span.textContent = text == null ? "" : String(text);
      row.appendChild(span);
    }
    var readings = decode.readings || {};
    if (opts && opts.showField) {
      var field = String(opts.showField);
      if (!Object.prototype.hasOwnProperty.call(readings, field) &&
          Object.prototype.hasOwnProperty.call(decode, field) &&
          decode[field] !== undefined && decode[field] !== null) {
        var copy = Object.assign({}, readings);
        copy[field] = decode[field];
        readings = copy;
      }
    }
    append("model", decode.model);
    append("mod", decode.mod);
    append("read", summarizeReadings(readings, opts));
    append("tone", toneLabel(decode));
    return row;
  }

  root.DecodePanel = { renderRow: renderRow, summarizeReadings: summarizeReadings };

  // All instrument stages on this page share one decoder and one replay.
  var panels = Array.from(document.querySelectorAll("[data-decode-panel]"));
  if (!panels.length) return;
  var keys = Array.from(document.querySelectorAll("[data-replay-toggle]"));
  var stageEl = document.querySelector(".stage") || document.querySelector("[data-lesson-id]");
  var lessonIdRaw = stageEl && stageEl.getAttribute ? stageEl.getAttribute("data-lesson-id") : null;
  var parsedLessonId = lessonIdRaw ? parseInt(lessonIdRaw, 10) : NaN;
  var lessonId = isFinite(parsedLessonId) ? parsedLessonId : null;
  var requiredStem = null;
  keys.forEach(function (key) {
    if (!requiredStem && key.getAttribute) {
      var stem = key.getAttribute("data-replay-stem");
      if (stem) requiredStem = stem;
    }
  });
  var isLesson = Boolean(requiredStem || lessonId !== null);
  var mode = "live";
  var generation = 0;
  var toggleSeq = 0;
  var busy = false;
  var recording = null;
  var ownedRunId = null;
  var ownedEntryToken = null;
  var strandedRun = null;
  var catalogueState = requiredStem ? "loading" : "ready";
  var catalogueRetryTimer = null;
  var startRefusal = "";

  class ConsoleHTTPError extends Error {
    constructor(status) {
      super("Console returned HTTP " + status + ".");
    }
  }

  function updateKeys(body) {
    keys.forEach(function (key) {
      var strip = key.closest(".tune");
      var replaying = mode === "replay";
      var dial = strip.querySelector("[data-replay-dial]");
      strip.classList.toggle("tune--replay", replaying);
      if (replaying) {
        key.disabled = busy;
        key.textContent = "Back to live";
      } else if (requiredStem && catalogueState === "loading") {
        key.disabled = true;
        key.textContent = "Checking for replay\u2026";
      } else if (requiredStem && (catalogueState === "unavailable" || catalogueState === "refused")) {
        key.disabled = true;
        key.textContent = "Replay unavailable";
      } else {
        key.disabled = busy || !recording;
        key.textContent = recording ? "Replay" : "No recording on this kit yet";
      }
      if (replaying && body) {
        dial.querySelector("[data-replay-freq]").textContent =
          body.frequency_hz ? formatMHz(body.frequency_hz) + " MHz" : "— MHz";
        dial.querySelector("[data-replay-caption]").textContent =
          body.recording ? "REPLAY · " + body.recording : "REPLAY";
      }
    });
  }

  function read(gen, path, payload) {
    var init = { cache: "no-store" };
    if (payload !== undefined) {
      init.method = "POST";
      init.headers = { "content-type": "application/json" };
      init.body = JSON.stringify(payload);
    }
    return fetch(path, init).then(async function (reply) {
      try {
        var body = await reply.json();
        return gen === generation ? { ok: reply.ok, body: body } : null;
      } catch (error) {
        if (!reply.ok) throw new ConsoleHTTPError(reply.status);
        throw error;
      }
    });
  }

  async function listRecordings() {
    // The kit's recordings belong to the page, regardless of which mode is on screen.
    var reply = await fetch("/api/replay/recordings", { cache: "no-store" });
    if (!reply.ok) throw new ConsoleHTTPError(reply.status);
    var body = await reply.json();
    recording = (body.recordings || []).find(function (item) {
      if (item.instrument !== "ism") return false;
      return requiredStem ? item.stem === requiredStem : true;
    }) || null;
    var refused = Boolean(requiredStem && (body.refused || []).some(function (item) {
      return item && item.stem === requiredStem;
    }));
    catalogueState = refused ? "refused" : "ready";
    if (catalogueRetryTimer !== null) {
      clearTimeout(catalogueRetryTimer);
      catalogueRetryTimer = null;
    }
    updateKeys();
  }

  function checkCatalogue() {
    listRecordings().catch(function () {
      if (!requiredStem) return;
      catalogueState = "unavailable";
      recording = null;
      updateKeys();
      if (catalogueRetryTimer !== null) clearTimeout(catalogueRetryTimer);
      catalogueRetryTimer = setTimeout(function () {
        catalogueRetryTimer = null;
        if (catalogueState === "unavailable") checkCatalogue();
      }, 5000);
    });
  }

  function replayNote(body) {
    if (body.reason) return body.reason;
    if (body.state === "finished") return "Replay finished · nothing decoded";
    if (body.state === "stopped") return "Replay stopped";
    return body.recording ? "Replaying recordings/" + body.recording + "…" : "Checking replay…";
  }

  function paint(body, ok) {
    var replaying = mode === "replay";
    if (replaying) updateKeys(body);
    panels.forEach(function (panel) {
      var list = panel.querySelector("[data-decode-list]");
      var empty = panel.querySelector("[data-decode-empty]");
      var badge = panel.querySelector("[data-decode-badge]");
      list.replaceChildren();
      if (!replaying && !ok) {
        DecoderPanel.showDown(panel, badge, empty, body);
        if (startRefusal) empty.prepend(startRefusal + " · ");
        return;
      }
      var mark = replaying ? panel.querySelector("[data-replay-mark]") : null;
      var rows = (body.decodes || []).slice().reverse();
      rows.forEach(function (row) { list.appendChild(renderRow(document, row, mark)); });
      DecoderPanel.showLive(badge, replaying ? { mode: "replay" } : body);
      DecoderPanel.showCommand(panel, replaying && body.command && body.input
        ? body.command + " < " + body.input : body.command);
      empty.hidden = rows.length > 0 && !(replaying ? body.reason : startRefusal);
      if (!empty.hidden) empty.textContent = replaying
        ? replayNote(body) : startRefusal || DecoderPanel.quietText(body, "nothing decoded yet");
    });
  }

  function scopedStopPayload(runId, entryToken) {
    var payload = { run_id: runId };
    if (entryToken) payload.entry_token = entryToken;
    return payload;
  }

  function recoveryStopPayload(target) {
    var payload = scopedStopPayload(target.runId, target.entryToken);
    // Restore may have registered before its reply was lost or timed out.
    if (target.entryToken) payload.recover = true;
    return payload;
  }

  function switchMode(next, refusal = "") {
    mode = next;
    startRefusal = refusal;
    if (next === "live") {
      ownedRunId = null;
      ownedEntryToken = null;
    }
    var gen = ++generation;
    updateKeys();
    paint(next === "replay" ? {} : { state: "starting" }, true);
    return gen;
  }

  function later(gen, delay) {
    setTimeout(function () {
      if (gen === generation) poll(gen);
    }, delay);
  }

  async function poll(gen) {
    var replaying = mode === "replay";
    try {
      var result = await read(gen, replaying ? "/api/replay/ism" : "/api/decode?limit=12");
      if (!result) return;
      if (replaying && isLesson) {
        var foreignRun = ownedRunId && result.body && result.body.run_id
          && result.body.run_id !== ownedRunId;
        var foreignStem = requiredStem && result.body && result.body.recording
          && result.body.recording !== requiredStem;
        if (foreignRun || foreignStem) {
          poll(switchMode("live"));
          return;
        }
      }
      // Keep a refused start visible until live polling recovers, even if another replay blocks it.
      if (!replaying && !isLesson && !startRefusal && result.body.cause === "replaying") {
        poll(switchMode("replay"));
        return;
      }
      var ok = result.ok && result.body.available !== false;
      if (!replaying && isLesson && strandedRun && !ok && result.body
          && result.body.cause === "replaying") {
        var stuck = strandedRun;
        try {
          var stopRes = await read(gen, "/api/replay/ism/stop",
            recoveryStopPayload(stuck));
          if (!stopRes) return;
          if (stopRes.ok) {
            strandedRun = null;
            poll(gen);
            return;
          }
        } catch (_) {
          if (gen !== generation) return;
        }
      }
      if (!replaying && ok) {
        startRefusal = "";
        strandedRun = null;
      }
      paint(result.body, ok);
      if (replaying) later(gen, 500);
      else later(gen, ok ? 1500 : 5000);
    } catch (_) {
      if (gen !== generation) return;
      paint({ reason: "Lost contact with the console." }, false);
      later(gen, replaying ? 500 : 5000);
    }
  }

  async function toggle() {
    if (busy || (mode === "live" && !recording)) return;
    busy = true;
    var myToggle = ++toggleSeq;
    var back = mode === "replay";
    var stopRunId = back ? ownedRunId : null;
    var stopEntryToken = back ? ownedEntryToken : null;
    var clickStamp = !back && lessonId !== null && root.ActionClock && root.ActionClock.stamp
      ? root.ActionClock.stamp() : null;
    var gen = switchMode("replay");
    try {
      if (back && isLesson && !stopRunId) {
        poll(switchMode("live"));
        return;
      }
      if (!back) {
        ownedRunId = null;
        ownedEntryToken = null;
        if (isLesson && strandedRun) {
          var recover = strandedRun;
          var recoverResult = await read(gen, "/api/replay/ism/stop",
            recoveryStopPayload(recover));
          if (!recoverResult) return;
          if (recoverResult.ok) strandedRun = null;
        }
        await listRecordings();
      }
      if (gen !== generation) return;
      if (!back && !recording) {
        poll(switchMode("live"));
        return;
      }
      var startPayload = { recording: recording.stem };
      if (lessonId !== null) {
        startPayload.lesson_id = lessonId;
        if (clickStamp) {
          startPayload.epoch = clickStamp.epoch;
          startPayload.at = clickStamp.at;
        }
      }
      var stopPayload = isLesson ? scopedStopPayload(stopRunId, stopEntryToken) : {};
      var result = await read(gen, "/api/replay/ism/" + (back ? "stop" : "start"),
        back ? stopPayload : startPayload);
      if (!result) return;
      if (back && result.ok) {
        strandedRun = null;
        poll(switchMode("live"));
        return;
      }
      if (!back && !result.ok) {
        var reason = result.body.reason;
        poll(switchMode("live", reason ? "Replay could not start · " + reason
          : "Replay could not start."));
        return;
      }
      if (!back && result.ok) {
        ownedRunId = result.body && typeof result.body.run_id === "string" && result.body.run_id
          ? result.body.run_id : null;
        ownedEntryToken = result.body && typeof result.body.entry_token === "string"
          && result.body.entry_token ? result.body.entry_token : null;
        strandedRun = null;
      }
      paint(result.body, result.ok);
      later(gen, 500);
    } catch (error) {
      if (gen !== generation) return;
      var reason = error instanceof ConsoleHTTPError ? error.message : "Lost contact with the console.";
      if (back) {
        paint({ reason: reason }, false);
        later(gen, 500);
      } else {
        // A lost reply cannot tell us whether the replay actually started.
        poll(switchMode("live", "Replay start unconfirmed · " + reason));
      }
    } finally {
      if (myToggle === toggleSeq) {
        busy = false;
        updateKeys();
      }
    }
  }

  function resetToLive(readyPromise) {
    var priorRunId = ownedRunId || (strandedRun ? strandedRun.runId : null);
    var priorToken = ownedRunId ? ownedEntryToken : (strandedRun ? strandedRun.entryToken : null);
    ++toggleSeq;
    busy = false;
    ownedRunId = null;
    ownedEntryToken = null;
    strandedRun = priorRunId ? { runId: priorRunId, entryToken: priorToken } : null;
    var gen = switchMode("live");
    (readyPromise || Promise.resolve({ ok: true })).then(async function (status) {
      if (generation !== gen) return;
      if (status && status.ok) {
        strandedRun = null;
        poll(gen);
        return;
      }
      if (strandedRun) {
        var target = strandedRun;
        try {
          var stopResult = await read(gen, "/api/replay/ism/stop",
            recoveryStopPayload(target));
          if (!stopResult) return;
          if (stopResult.ok) strandedRun = null;
        } catch (_) {
          if (generation !== gen) return;
        }
      }
      if (generation === gen) poll(gen);
    });
  }

  if (isLesson) {
    if (root.LessonTuning && typeof root.LessonTuning.onRestore === "function") {
      root.LessonTuning.onRestore(resetToLive);
    } else if (root.addEventListener) {
      root.addEventListener("pageshow", function (event) {
        if (event && event.persisted) {
          resetToLive(root.LessonTuning ? root.LessonTuning.ready : Promise.resolve());
        }
      });
    }
  }

  keys.forEach(function (key) { key.addEventListener("click", toggle); });
  if (requiredStem) updateKeys();
  checkCatalogue();

  // On a lesson page the first live poll waits for the lesson's tuning (lesson-tuning.js), so it
  // reads the lesson's frequency, not the one the rack left; past the timeout it polls anyway
  // and the page says the radios are still being tuned. The rack starts at once. A lesson page
  // always defaults to live mode and never adopts an unowned replay; the rack checks replay status
  // immediately so a replay under way shows at once.
  var tuned = root.LessonTuning ? root.LessonTuning.ready : Promise.resolve();
  var initial = generation;
  function goLive() {
    tuned.then(function () {
      if (generation === initial) poll(initial);
    });
  }
  if (isLesson) {
    goLive();
  } else {
    read(initial, "/api/replay/ism").then(function (result) {
      if (!result) return;
      if (result.body.state === "replaying") {
        var gen = switchMode("replay");
        paint(result.body, result.ok);
        later(gen, 500);
      } else {
        goLive();
      }
    }).catch(goLive);
  }
})(this);
