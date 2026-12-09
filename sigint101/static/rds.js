// ABOUTME: Fills the RDS station card and paired FM waterfall by taking turns on one SDR (M12).
// ABOUTME: On 503 it shows the reason and never invents a station — absence is an honest answer.

(function () {
  "use strict";

  var POLL_MS = 1500;      // RDS trickles in a few bits per group; a steady poll is plenty
  var SWEEP_MS = 900;      // rtl_power reports ~once a second
  var RETRY_MS = 5000;     // when the radio is away, poll gently until it returns

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  // Export them and stop before any DOM access; in the browser there is no `module`, so it runs.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      hasData: hasData,
      psOrDash: psOrDash,
      mhzLabel: mhzLabel,
      parseMhzHz: parseMhzHz,
      sweepCenterHz: sweepCenterHz,
      matchesRequestedBand: matchesRequestedBand,
      createTurnTaking: createTurnTaking,
    };
    return;
  }

  // The station has shown something worth revealing once any group carried identity or text.
  function hasData(station) {
    if (!station) return false;
    return !!(station.ps || station.pi || station.radiotext || station.prog_type);
  }

  function psOrDash(station) {
    return (station && station.ps) ? station.ps : "—";
  }

  // The station redsea is on, as the dial shows it (MHz, one decimal). The station is set per site
  // at provisioning, so the dial follows what the API reports rather than the pack's default.
  function mhzLabel(hz) {
    if (hz == null || isNaN(hz)) return null;
    return (hz / 1e6).toFixed(1);
  }

  // Parse a dial or axis MHz label (such as "107.9MHz") into Hz, or null when absent/unreadable.
  function parseMhzHz(text) {
    if (text == null) return null;
    var m = /(\d+(?:\.\d+)?)/.exec(String(text));
    if (!m) return null;
    var mhz = parseFloat(m[1]);
    if (!isFinite(mhz) || mhz <= 0) return null;
    return Math.round(mhz * 1e6);
  }

  // The centre frequency a /api/spectrum reply describes, in Hz, or null when unreadable.
  function sweepCenterHz(body) {
    if (!body || typeof body !== "object") return null;
    if (typeof body.center === "number" && isFinite(body.center)) {
      return Math.round(body.center);
    }
    if (typeof body.freq_low === "number" && typeof body.freq_high === "number"
        && isFinite(body.freq_low) && isFinite(body.freq_high)) {
      return Math.round((body.freq_low + body.freq_high) / 2);
    }
    return null;
  }

  // True only when a /api/spectrum reply's centre matches the requested FM station.
  function matchesRequestedBand(body, requestedHz) {
    var center = sweepCenterHz(body);
    if (center === null) return false;
    if (typeof requestedHz !== "number" || !isFinite(requestedHz)) return false;
    return center === Math.round(requestedHz);
  }

  // Single-SDR turn-taking controller shared by the RDS card and its paired FM waterfall.
  // At most one request is ever outstanding; tapping before start() or while in flight queues
  // only the latest requested mode and retires any in-flight reply via a generation counter.
  function createTurnTaking(opts) {
    var request = opts.request;
    var schedule = opts.schedule;
    var cancel = opts.cancel;
    var paint = opts.paint;
    var onError = opts.onError;
    var pollMs = opts.pollMs || POLL_MS;
    var sweepMs = opts.sweepMs || SWEEP_MS;
    var retryMs = opts.retryMs || RETRY_MS;

    var currentMode = "rds";
    var generation = 0;
    var started = false;
    var inFlight = false;
    var timer = null;

    function clearTimer() {
      if (timer !== null) {
        cancel(timer);
        timer = null;
      }
    }

    function delayFor(reqMode, body) {
      var unavailable = body && (body.ok === false || body.available === false
        || (body.body && body.body.available === false));
      if (unavailable) return retryMs;
      return reqMode === "sweep" ? sweepMs : pollMs;
    }

    function dispatch() {
      if (inFlight) return;
      clearTimer();
      inFlight = true;
      var reqMode = currentMode;
      var reqGen = generation;
      var promise;
      try {
        promise = Promise.resolve(request(reqMode));
      } catch (err) {
        promise = Promise.reject(err);
      }
      promise.then(function (body) {
        inFlight = false;
        if (reqGen !== generation) {
          dispatch();
          return;
        }
        paint(reqMode, body, { generation: reqGen });
        if (reqGen === generation && !inFlight) {
          timer = schedule(function () {
            timer = null;
            dispatch();
          }, delayFor(reqMode, body));
        }
      }, function (err) {
        inFlight = false;
        if (reqGen !== generation) {
          dispatch();
          return;
        }
        if (typeof onError === "function") onError(reqMode, err, { generation: reqGen });
        if (reqGen === generation && !inFlight) {
          timer = schedule(function () {
            timer = null;
            dispatch();
          }, retryMs);
        }
      });
    }

    return {
      start: function () {
        if (started) return;
        started = true;
        dispatch();
      },
      tap: function (nextMode) {
        clearTimer();
        generation += 1;
        currentMode = nextMode;
        if (started && !inFlight) dispatch();
      },
      mode: function () { return currentMode; },
      pending: function () { return inFlight; },
    };
  }

  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-rds-panel]"));
  if (!panels.length) return;

  var toggles = Array.prototype.slice.call(document.querySelectorAll("[data-rds-mode-toggle]"));
  var waterfalls = Array.prototype.slice.call(document.querySelectorAll("[data-rds-waterfall]"))
    .map(function (wrap) {
      var canvas = wrap.querySelector("canvas.waterfall");
      if (!canvas) return null;
      return {
        wrap: wrap,
        canvas: canvas,
        ctx: canvas.getContext("2d", { willReadFrequently: true }),
        badge: wrap.querySelector("[data-rds-wf-badge]") || wrap.querySelector(".badge"),
        axis: wrap.querySelector(".waterfall__axis"),
        reason: wrap.querySelector("[data-wf-reason]"),
        floorDbm: null,
        ceilDbm: null,
        rows: [],
        sized: false,
      };
    }).filter(Boolean);

  var WF_BG = "#05080b";
  var ROW_H = 4;
  var seen = new Set();
  var wfSpan = null;
  var wfStationHz = null;
  var hasWfRows = false;

  function readInitialRequestedHz() {
    for (var i = 0; i < panels.length; i++) {
      var instrument = panels[i].closest ? panels[i].closest(".instrument") : null;
      var dial = instrument && instrument.querySelector("[data-rds-freq]");
      var hz = dial ? parseMhzHz(dial.textContent) : null;
      if (hz !== null) return hz;
    }
    var anyDial = document.querySelector && document.querySelector("[data-rds-freq]");
    if (anyDial) {
      var dialHz = parseMhzHz(anyDial.textContent);
      if (dialHz !== null) return dialHz;
    }
    for (var j = 0; j < waterfalls.length; j++) {
      var axis = waterfalls[j].axis;
      var spans = axis && axis.querySelectorAll ? axis.querySelectorAll("span") : [];
      if (spans.length >= 3) {
        var midHz = parseMhzHz(spans[1].textContent);
        if (midHz !== null) return midHz;
      }
    }
    return null;
  }

  var requestedHz = readInitialRequestedHz();

  function set(panel, sel, value) {
    var el = panel.querySelector(sel);
    if (el) el.textContent = (value == null || value === "") ? "—" : String(value);
  }

  function emptyColour(wf) {
    return getComputedStyle(wf.canvas).getPropertyValue("--wf-bg").trim() || WF_BG;
  }

  function themeRamp(wf) {
    var helpers = window.WaterfallHelpers;
    if (!helpers || !helpers.parseRamp) return null;
    return helpers.parseRamp(getComputedStyle(wf.canvas).getPropertyValue("--wf-ramp"));
  }

  function drawAxis(wf, body) {
    if (!wf.axis) return;
    var helpers = window.WaterfallHelpers;
    var fmt = helpers && helpers.formatMHz
      ? helpers.formatMHz
      : function (hz) { return (hz / 1e6).toFixed(1) + " MHz"; };
    var mid = (body.freq_low + body.freq_high) / 2;
    wf.axis.innerHTML = "";
    [body.freq_low, mid, body.freq_high].forEach(function (hz) {
      var el = document.createElement("span");
      el.textContent = fmt(hz);
      wf.axis.appendChild(el);
    });
  }

  function drawRow(wf, row) {
    var helpers = window.WaterfallHelpers;
    var bins = row && row.dbm ? row.dbm.length : 0;
    if (!bins || !helpers) return;
    var empty = emptyColour(wf);
    if (!wf.sized || wf.canvas.width !== bins) {
      wf.canvas.width = bins;
      wf.sized = true;
      wf.rows.length = 0;
      wf.ctx.fillStyle = empty;
      wf.ctx.fillRect(0, 0, wf.canvas.width, wf.canvas.height);
    }
    var bounds = helpers.rowBounds(row.dbm);
    if (!bounds) return;
    wf.floorDbm = wf.floorDbm === null ? bounds.lo : wf.floorDbm * 0.8 + bounds.lo * 0.2;
    wf.ceilDbm = wf.ceilDbm === null ? bounds.hi : wf.ceilDbm * 0.8 + bounds.hi * 0.2;
    // Retain only the visible bins and the scale each row was painted with.
    var band = { dbm: row.dbm, floor: wf.floorDbm, range: Math.max(wf.ceilDbm - wf.floorDbm, 1) };
    wf.rows.unshift(band);
    if (wf.rows.length > Math.ceil(wf.canvas.height / ROW_H)) wf.rows.pop();
    wf.ctx.drawImage(wf.canvas, 0, ROW_H);
    paintRow(wf, band, 0, themeRamp(wf), empty);
  }

  function paintRow(wf, band, y, ramp, empty) {
    var helpers = window.WaterfallHelpers;
    for (var i = 0; i < band.dbm.length; i++) {
      wf.ctx.fillStyle = helpers.binColour(band.dbm[i], band.floor, band.range, ramp, empty);
      wf.ctx.fillRect(i, y, 1, ROW_H);
    }
  }

  // The held sweep cannot wait for a poll to change palette. Repaint its measured rows in place.
  function repaintForTheme() {
    waterfalls.forEach(function (wf) {
      var empty = emptyColour(wf);
      var ramp = themeRamp(wf);
      wf.ctx.fillStyle = empty;
      wf.ctx.fillRect(0, 0, wf.canvas.width, wf.canvas.height);
      wf.rows.forEach(function (band, i) { paintRow(wf, band, i * ROW_H, ramp, empty); });
    });
  }
  var appRoot = waterfalls.length && document.querySelector(".app");
  if (appRoot && window.MutationObserver) {
    new MutationObserver(repaintForTheme).observe(appRoot,
      { attributes: true, attributeFilter: ["data-theme"] });
  }

  function showWfReason(wf, down) {
    if (!wf.reason) return;
    wf.reason.hidden = !down;
    if (down) DecoderPanel.renderRefusal(wf.reason.firstElementChild, down);
    else wf.reason.firstElementChild.textContent = "";
  }

  function setWfBadge(text, kind, title) {
    waterfalls.forEach(function (wf) {
      if (!wf.badge) return;
      wf.badge.textContent = text;
      wf.badge.className = "badge badge--" + (kind || "sample");
      wf.badge.title = title || "";
    });
  }

  function clearWaterfalls(badgeText) {
    seen.clear();
    wfSpan = null;
    wfStationHz = null;
    hasWfRows = false;
    waterfalls.forEach(function (wf) {
      wf.floorDbm = null;
      wf.ceilDbm = null;
      wf.rows.length = 0;
      wf.sized = false;
      wf.ctx.fillStyle = emptyColour(wf);
      wf.ctx.fillRect(0, 0, wf.canvas.width, wf.canvas.height);
      showWfReason(wf, null);
    });
    setWfBadge(badgeText || "FM SWEEP", "sample", "");
  }

  function setToggleUI(mode) {
    var sweeping = mode === "sweep";
    toggles.forEach(function (btn) {
      btn.setAttribute("data-mode", mode);
      btn.setAttribute("aria-pressed", sweeping ? "true" : "false");
      btn.textContent = sweeping ? "Decode RDS" : "Sweep FM";
    });
  }

  function enterSweepUI() {
    setToggleUI("sweep");
    panels.forEach(function (panel) {
      var badge = panel.querySelector("[data-rds-badge]");
      if (badge) {
        badge.textContent = "PAUSED";
        badge.className = "decoder__status";
      }
    });
    waterfalls.forEach(function (wf) { showWfReason(wf, null); });
  }

  function enterRdsUI() {
    setToggleUI("rds");
    if (hasWfRows) {
      setWfBadge("HELD", "sample", "Holding the last FM sweep while RDS decodes");
    }
  }

  function updateDials(freqHz) {
    var mhz = mhzLabel(freqHz);
    if (!mhz) return;
    panels.forEach(function (panel) {
      var instrument = panel.closest(".instrument");
      var dial = instrument && instrument.querySelector("[data-rds-freq]");
      if (dial) dial.innerHTML = mhz + "<span>MHz</span>";
    });
  }

  function renderRds(panel, body) {
    var station = body.station || {};
    var card = panel.querySelector("[data-rds-card]");
    var empty = panel.querySelector("[data-rds-empty]");
    var badge = panel.querySelector("[data-rds-badge]");
    DecoderPanel.showLive(badge, body);
    DecoderPanel.showCommand(panel, body.command);
    updateDials(body.freq_hz);
    if (hasData(station)) {
      set(panel, "[data-rds-ps]", psOrDash(station));
      set(panel, "[data-rds-pi]", station.pi);
      set(panel, "[data-rds-pty]", station.prog_type);
      set(panel, "[data-rds-count]", station.group_count || 0);
      var rt = panel.querySelector("[data-rds-rt]");
      if (rt) rt.textContent = station.radiotext || "";
      if (card) card.hidden = false;
      if (empty) empty.hidden = true;
    } else {
      if (card) card.hidden = true;
      if (empty) {
        empty.hidden = false;
        empty.textContent = DecoderPanel.quietText(body, "no RDS decoded yet");
      }
    }
  }

  function showRdsEmpty(panel, body) {
    var card = panel.querySelector("[data-rds-card]");
    var empty = panel.querySelector("[data-rds-empty]");
    var badge = panel.querySelector("[data-rds-badge]");
    if (card) card.hidden = true;
    DecoderPanel.showDown(panel, badge, empty, body);
  }

  function renderSweep(res) {
    if (!res.ok || res.body.available === false) {
      var down = DecoderPanel.downState(res.body);
      waterfalls.forEach(function (wf) { showWfReason(wf, down); });
      setWfBadge(down.badge, "na", DecoderPanel.refusalText(down));
      return;
    }
    var body = res.body;
    waterfalls.forEach(function (wf) { showWfReason(wf, null); });
    if (!matchesRequestedBand(body, requestedHz)) {
      var want = mhzLabel(requestedHz);
      setWfBadge(
        "WAITING",
        "sample",
        want ? "waiting for the FM sweep on " + want + " MHz" : "waiting for the FM sweep band"
      );
      return;
    }
    var center = sweepCenterHz(body);
    var spanKey = body.freq_low + ":" + body.freq_high;
    if ((wfStationHz !== null && center !== wfStationHz)
        || (wfSpan !== null && spanKey !== wfSpan)) {
      clearWaterfalls("FM SWEEP");
    }
    if (wfSpan !== spanKey) {
      waterfalls.forEach(function (wf) { drawAxis(wf, body); });
      wfSpan = spanKey;
    }
    wfStationHz = center;
    updateDials(center);
    var helpers = window.WaterfallHelpers;
    var rows = body.rows || [];
    var fresh = helpers && helpers.drawRows ? helpers.drawRows(rows, seen) : rows;
    fresh.forEach(function (row) {
      if (row && row.ts !== undefined) seen.add(row.ts);
      waterfalls.forEach(function (wf) { drawRow(wf, row); });
      hasWfRows = true;
    });
    if (helpers && helpers.sweepBadge) {
      var badge = helpers.sweepBadge(body, seen.size);
      setWfBadge(badge.text, badge.kind, badge.title);
    } else {
      setWfBadge(seen.size ? "LIVE" : "WAITING", seen.size ? "live" : "sample", "");
    }
  }

  var controller = createTurnTaking({
    request: function (mode) {
      var url = mode === "sweep" ? "/api/spectrum?limit=40" : "/api/rds";
      return fetch(url, { cache: "no-store" })
        .then(function (r) {
          return r.json().then(function (b) { return { ok: r.ok, body: b }; });
        });
    },
    schedule: function (fn, ms) { return setTimeout(fn, ms); },
    cancel: function (handle) { clearTimeout(handle); },
    paint: function (mode, res) {
      if (mode === "sweep") {
        renderSweep(res);
        return;
      }
      if (!res.ok || res.body.available === false) {
        panels.forEach(function (p) { showRdsEmpty(p, res.body); });
        return;
      }
      if (typeof res.body.freq_hz === "number" && isFinite(res.body.freq_hz)) {
        requestedHz = Math.round(res.body.freq_hz);
      }
      if (wfStationHz !== null && res.body.freq_hz != null && res.body.freq_hz !== wfStationHz) {
        clearWaterfalls("FM SWEEP");
      }
      panels.forEach(function (p) { renderRds(p, res.body); });
    },
    onError: function (mode) {
      var errBody = { reason: "Lost contact with the console." };
      if (mode === "sweep") {
        renderSweep({ ok: false, body: errBody });
      } else {
        panels.forEach(function (p) { showRdsEmpty(p, errBody); });
      }
    },
  });

  toggles.forEach(function (btn) {
    btn.addEventListener("click", function () {
      var next = controller.mode() === "rds" ? "sweep" : "rds";
      if (next === "sweep") enterSweepUI();
      else enterRdsUI();
      controller.tap(next);
    });
  });

  // On a lesson page the first poll waits for the lesson's tuning (lesson-tuning.js), so it
  // reads the lesson's frequency, not the one the rack left; past the timeout it polls anyway
  // and the page says the radios are still being tuned. The rack starts at once.
  if (window.LessonTuning) window.LessonTuning.ready.then(function () { controller.start(); });
  else controller.start();
})();
