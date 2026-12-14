// ABOUTME: The rack's own wiring: the picked instrument posted as the rack's place, the step key,
// ABOUTME: a decoder's override through /api/<decoder>/tune, and the log line from /api/receptions.

(function () {
  "use strict";

  // A step as the server renders it: kHz below a megahertz, MHz from there, no trailing zeros.
  function formatStep(hz) {
    return hz >= 1e6 ? String(hz / 1e6) + " MHz" : String(hz / 1e3) + " kHz";
  }

  function parseSteps(text) {
    return String(text || "").split(",").map(function (s) { return parseInt(s, 10); })
      .filter(function (n) { return isFinite(n) && n > 0; });
  }

  // The step after `current` in the instrument's list, wrapping to the first.
  function nextStep(steps, current) {
    var i = steps.indexOf(current);
    return i === -1 ? steps[0] : steps[(i + 1) % steps.length];
  }

  function formatDecoderMHz(hz, pager) {
    return (hz / 1e6).toFixed(pager ? 4 : 3);
  }

  // What the decoder dial's caption says: the pager shows framing only wherever it is tuned (the
  // decoder withholds the words; this only says so), any other decoder its band — with the short
  // note whenever the confirmed frequency sits outside that usual band.
  function tuneCaption(strip, note) {
    if (strip.textWithheld) {
      return note ? "framing only · text withheld · " + note : "framing only · text withheld";
    }
    return note || strip.bandName;
  }

  // What the dial caption shows when settled: a refusal keeps any active out-of-usual-band note
  // appended so the learner still sees the radio is outside its usual band after a hardware-edge
  // refusal.
  function decoderCaption(strip, note, refusal) {
    if (refusal) {
      return note ? refusal + " · " + note : refusal;
    }
    return tuneCaption(strip, note);
  }

  // Gathers +/- taps on a decoder's dial into one retune at a time, counted from the frequency
  // the console last confirmed. A tool restarts on every retune, so a burst of taps costs one.
  //   opts.current()   -> the confirmed frequency
  //   opts.stepHz()    -> the step, read at each tap (the step key changes it)
  //   opts.send(hz)    -> Promise of {tuned, freq_hz} or {tuned: false, reason}
  //   opts.onPending(hz), opts.onResult(res)
  function makeStepper(opts) {
    var steps = 0;
    var timer = null;
    var busy = false;
    // The stamp of the newest tap still to go out (opts.stamp, the action clock): the learner
    // acted then, however long the debounce or a request in flight holds it back.
    var tapped = null;

    function target() {
      return opts.current() + steps * opts.stepHz();
    }

    function arm() {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(flush, opts.delayMs);
      opts.onPending(target());
    }

    function flush() {
      timer = null;
      if (busy) return;               // sent once the request in flight settles
      if (!steps) { opts.onPending(null); return; }
      var hz = target();
      var stamp = tapped;
      steps = 0;
      tapped = null;
      busy = true;
      opts.send(hz, stamp).then(function (res) {
        busy = false;
        opts.onResult(res);
        if (steps) arm();
        else opts.onPending(null);
      });
    }

    return {
      step: function (n) { steps += n; tapped = opts.stamp ? opts.stamp() : null; arm(); },
    };
  }

  function pad2(n) {
    return (n < 10 ? "0" : "") + n;
  }

  // Where a reception was heard: one frequency, both channels of a two-channel decoder, or
  // nothing for a radio that picks its own channel.
  function freqLabel(freq) {
    if (typeof freq === "number") return (freq / 1e6).toFixed(3) + " MHz";
    if (Array.isArray(freq) && freq.length) {
      return freq.map(function (hz) { return (hz / 1e6).toFixed(3); }).join("/") + " MHz";
    }
    return "";
  }

  function receptionLine(event) {
    var d = new Date(event.ts * 1000);
    var when = pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
    var p = event.payload || {};
    return [when, p.tool, freqLabel(p.freq_hz), p.summary]
      .filter(function (part) { return part; }).join(" · ");
  }

  function logQuery(instrument) {
    return "/api/receptions?limit=1" + (instrument ? "&instrument=" + instrument : "");
  }

  function logText(body) {
    if (body.error) return body.error;
    var newest = (body.receptions || [])[0];
    return newest ? receptionLine(newest) : "no receptions logged yet";
  }

  // The post that retunes a decoder. A tune is a learner action, so it carries the stamp of the
  // tap (action-clock.js, taken at the tap): the console refuses one tapped before the newest
  // lesson opened, and a lesson's restore skips a decoder the learner tuned after it.
  function decoderTuneRequest(api, hz, stamp) {
    var body = { freq_hz: hz };
    if (stamp) { body.epoch = stamp.epoch; body.at = stamp.at; }
    return {
      url: "/api/" + api + "/tune",
      init: { method: "POST", cache: "no-store", headers: { "content-type": "application/json" },
              body: JSON.stringify(body) },
    };
  }

  // The post that remembers a picked instrument as the rack's place. keepalive lets it finish
  // after the tap has navigated away to the instrument's page.
  function placeRequest(key) {
    return {
      url: "/api/rack/place",
      init: {
        method: "POST", cache: "no-store", keepalive: true,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ instrument: key }),
      },
    };
  }

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      formatStep: formatStep, parseSteps: parseSteps, nextStep: nextStep,
      formatDecoderMHz: formatDecoderMHz, tuneCaption: tuneCaption,
      decoderCaption: decoderCaption, makeStepper: makeStepper,
      freqLabel: freqLabel, receptionLine: receptionLine, logQuery: logQuery, logText: logText,
      placeRequest: placeRequest, decoderTuneRequest: decoderTuneRequest,
    };
    return;
  }

  var bench = document.querySelector(".rack__bench");
  if (!bench) return;

  var TUNE_DELAY_MS = 450;   // taps closer together than this become one retune
  var LOG_POLL_MS = 3000;

  // The picker scrolls on its own; keep the instrument on the bench in view when the page opens.
  var picker = document.querySelector(".rack__picker");
  var current = picker && picker.querySelector(".rack__pick--on");
  if (current) current.scrollIntoView({ block: "nearest", inline: "nearest" });
  var chooser = picker && picker.parentElement;
  if (chooser) {
    var updateAbove = function () {
      chooser.toggleAttribute("data-more-above", picker.scrollTop > 0.5);
    };
    picker.addEventListener("scroll", updateAbove, { passive: true });
    updateAbove();
  }

  // ---- The rack's place: a pick, not a page view, is what /operate reopens on ----------------
  if (picker) {
    picker.addEventListener("click", function (event) {
      var pick = event.target && event.target.closest && event.target.closest("[data-rack-pick]");
      if (!pick) return;
      var request = placeRequest(pick.getAttribute("data-rack-pick"));
      // A lost post leaves the place where it was; the tap still opens the instrument.
      fetch(request.url, request.init).catch(function () {});
    });
  }

  // ---- The step key: rewrites the strip's data-step-hz, which the +/- keys read at each tap ----
  var stepKey = bench.querySelector("[data-step-cycle]");
  var strip = bench.querySelector("[data-tune-strip], [data-decoder-tune]");
  if (stepKey && strip) {
    var steps = parseSteps(stepKey.getAttribute("data-steps"));
    var label = stepKey.querySelector("[data-step-label]");
    stepKey.addEventListener("click", function () {
      var next = nextStep(steps, parseInt(strip.getAttribute("data-step-hz"), 10));
      strip.setAttribute("data-step-hz", String(next));
      if (label) label.textContent = formatStep(next);
    });
  }

  // ---- A decoder's frequency override ----------------------------------------------------------
  var tuneStrip = bench.querySelector("[data-decoder-tune]");
  if (tuneStrip) {
    var api = tuneStrip.getAttribute("data-decoder-tune");
    var freqEl = tuneStrip.querySelector("[data-decoder-freq]");
    var caption = tuneStrip.querySelector("[data-tune-caption]");
    var pager = tuneStrip.hasAttribute("data-text-withheld");
    var info = {
      bandName: caption ? caption.getAttribute("data-band-name") : "",
      textWithheld: pager,
    };
    var confirmed = parseInt(tuneStrip.getAttribute("data-freq-hz"), 10);
    var bandNote = caption ? (caption.getAttribute("data-band-note") || null) : null;
    var refusal = null;

    var showDial = function (hz, pending) {
      if (freqEl) {
        freqEl.innerHTML = formatDecoderMHz(hz, pager) + "<span>MHz</span>";
        freqEl.classList.toggle("tune__freq--pending", !!pending);
      }
    };
    var showCaption = function (text, warn) {
      if (caption) {
        caption.textContent = text;
        caption.title = text;
        caption.classList.toggle("tune__caption--warn", !!warn);
      }
    };

    var stepper = makeStepper({
      delayMs: TUNE_DELAY_MS,
      current: function () { return confirmed; },
      stepHz: function () { return parseInt(tuneStrip.getAttribute("data-step-hz"), 10) || 0; },
      stamp: function () { return window.ActionClock ? window.ActionClock.stamp() : null; },
      send: function (hz, stamp) {
        var request = decoderTuneRequest(api, hz, stamp);
        return fetch(request.url, request.init).then(function (res) { return res.json(); })
          .catch(function (err) {
            return { tuned: false, reason: "lost contact with the console: " + err.message };
          });
      },
      onPending: function (hz) {
        if (hz === null) {
          showDial(confirmed, false);
          showCaption(decoderCaption(info, bandNote, refusal), !!bandNote);
        } else {
          showDial(hz, true);
          showCaption("tuning to " + formatDecoderMHz(hz, pager) + " MHz…", false);
        }
      },
      onResult: function (res) {
        if (res.tuned) {
          confirmed = res.freq_hz;
          bandNote = res.out_of_band ? (res.note || null) : null;
          refusal = null;
        } else {
          refusal = "not tuned: " + (res.reason || "refused");
        }
      },
    });

    tuneStrip.querySelectorAll("[data-tune-step]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        refusal = null;
        stepper.step(parseInt(btn.getAttribute("data-tune-step"), 10) || 0);
      });
    });
  }

  // ---- The reception log: the newest reception, logged with its provenance -----------------
  var log = bench.querySelector("[data-rack-log]");
  if (log) {
    var line = log.querySelector("[data-rack-log-line]");
    var query = logQuery(log.getAttribute("data-instrument"));
    var poll = function () {
      fetch(query, { cache: "no-store" })
        .then(function (res) { return res.json(); })
        .then(function (body) {
          var text = logText(body);
          line.textContent = text;
          line.title = text;
        })
        .catch(function () { line.textContent = "lost contact with the console"; })
        .then(function () { setTimeout(poll, LOG_POLL_MS); });
    };
    poll();
  }
})();
