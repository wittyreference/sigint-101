// ABOUTME: Drives the M4 ppm panel — the Measure button captures a station's 19 kHz stereo pilot
// ABOUTME: via /api/ppm/measure and shows the sampling clock's error, or an honest "no pilot".

(function () {
  "use strict";

  // Loaded in node only for its pure helpers — the frequency to measure and the result text — with
  // no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { ppmResultText: ppmResultText, measureHz: measureHz };
    return;
  }

  // The station to measure: the frequency the radio is confirmed on (the dial's data-tuned-hz, set
  // by the waterfall only once the server confirms a span), else the panel's own station. The
  // dial's printed text is never read, since before confirmation it is only the lesson's target.
  function measureHz(tunedAttr, fallbackAttr) {
    var tuned = parseInt(tunedAttr, 10);
    if (isFinite(tuned) && tuned > 0) return tuned;
    var fallback = parseInt(fallbackAttr, 10);
    return isFinite(fallback) && fallback > 0 ? fallback : 98100000;
  }

  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-ppm-panel]"));
  if (!panels.length) return;

  var HARDWARE_MS = 5000;
  var measureButtons = [];
  var views = panels.map(function (panel) {
    return {
      result: panel.querySelector("[data-ppm-result]"),
      detail: panel.querySelector("[data-ppm-detail]"),
    };
  });

  function showAll(text, className, detailText) {
    views.forEach(function (view) {
      if (view.result) {
        view.result.textContent = text;
        view.result.className = className;
      }
      if (view.detail) {
        view.detail.textContent = detailText;
        view.detail.scrollTop = 0;
      }
    });
  }

  function setButtonsDisabled(disabled) {
    measureButtons.forEach(function (entry) { entry.btn.disabled = disabled; });
  }

  panels.forEach(function (panel) {
    var btn = panel.querySelector("[data-ppm-measure]");
    if (!btn) return;
    measureButtons.push({ btn: btn, initialClass: btn.className });

    btn.addEventListener("click", function () {
      // Measure the station the learner has tuned to — a strong stereo one carries the pilot.
      var instrument = panel.closest(".instrument");
      var freqEl = instrument && instrument.querySelector("[data-freq]");
      var hz = measureHz(freqEl && freqEl.getAttribute("data-tuned-hz"),
                         btn.getAttribute("data-ppm-hz"));
      setButtonsDisabled(true);
      showAll("measuring… (~8s)", "ppm__result",
              "capturing the pilot at " + (hz / 1e6).toFixed(1) + " MHz");
      fetch("/api/ppm/measure?hz=" + hz, { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (body) {
          var v = ppmResultText(body);
          showAll(v.text, "ppm__result ppm__result--" + v.kind, v.detail);
        })
        .catch(function () {
          showAll("measure failed", "ppm__result ppm__result--na",
                  "lost contact with the console");
        })
        .then(function () { setButtonsDisabled(false); });
    });
  });

  function pollHardware() {
    fetch("/api/hardware", { cache: "no-store" })
      .then(function (r) { return r && r.ok ? r.json() : null; })
      .then(function (body) {
        if (!body || typeof body !== "object") return;
        var absent = body.state === "absent";
        measureButtons.forEach(function (entry) {
          entry.btn.className = absent ? "btn btn--secondary ppm__measure" : entry.initialClass;
        });
      })
      .catch(function () {})
      .then(function () {
        if (typeof setTimeout === "function") setTimeout(pollHardware, HARDWARE_MS);
      });
  }

  if (measureButtons.length) pollHardware();

  // How a measurement reads to the learner: the signed ppm with its resolution when the pilot was
  // found, or an honest "no clear pilot" with the reason when it was not — never a guessed figure.
  // The resolution is the width of one spectral bin for the capture's length, not the reading's
  // error, so it is named and never written as a ±. The reference has a tolerance of its own:
  // the pilot sits at 19 kHz ±2 Hz, and 2 Hz in 19 000 Hz is ±105 ppm.
  function ppmResultText(r) {
    r = r || {};
    if (r.ppm === null || r.ppm === undefined) {
      return { text: "no clear pilot", kind: "na",
               detail: r.reason || "no 19 kHz pilot to measure against" };
    }
    var sign = r.ppm > 0 ? "+" : "";
    var res = (typeof r.resolution_ppm === "number" && isFinite(r.resolution_ppm))
      ? " · resolution " + r.resolution_ppm.toFixed(1) + " ppm" : "";
    return { text: sign + r.ppm + " ppm", kind: "ok",
             detail: "pilot " + (r.pilot_ratio_db === undefined ? "?" : r.pilot_ratio_db) +
                     " dB" + res + "\npilot tolerance ±2 Hz (±105 ppm)" };
  }
})();
