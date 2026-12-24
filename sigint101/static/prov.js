// ABOUTME: Drives the M3 provenance panel by polling /api/provenance for the radio's own account
// ABOUTME: and the reference-vs-baseline verdict; the Capture button records a baseline sample.

(function () {
  "use strict";

  // Under node's test runner the file is loaded only for its pure decisions — the verdict map and
  // its display lines — and there is no document. Export them and stop before any DOM access, the
  // same guard waterfall.js uses.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { provenanceVerdict: provenanceVerdict, verdictLines: verdictLines,
      powerLabel: powerLabel };
    return;
  }

  function powerLabel(throttled) {
    if (throttled === null || throttled === undefined) return "—";
    if (throttled.ok) return "OK";
    var flags = Array.isArray(throttled.flags) ? throttled.flags : [];
    var underVoltage = flags.some(function (f) {
      return f === "under-voltage now" || f === "under-voltage since boot";
    });
    return underVoltage ? "⚠ sag" : "⚠ hot";
  }

  // Every instrument stage of an M3 lesson carries its own provenance panel (demo/try/observe), so
  // like the waterfall we drive them ALL from the one poll — the hidden stages stay in step and are
  // already correct when the learner steps to them.
  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-prov-panel]"));
  if (!panels.length) return;

  var POLL_MS = 1500;
  var stopped = false;

  function fmtDb(v) { return (v === null || v === undefined) ? "—" : v.toFixed(1) + " dB"; }

  function renderPanel(panel, p, b) {
    var sel = function (s) { return panel.querySelector(s); };
    var v = provenanceVerdict(p, b);
    var verdict = sel("[data-prov-verdict]");
    verdict.textContent = verdictLines(v.text).join("\n");
    verdict.className = "prov__verdict prov__verdict--" + v.kind;
    var frequency = sel("[data-prov-frequency]");
    if (frequency) frequency.textContent = Number.isFinite(p.ref_hz)
      ? (p.ref_hz / 1e6) + "\u00a0MHz" : "—";
    sel("[data-prov-ref]").textContent = fmtDb(p.ref_db);
    sel("[data-prov-base]").textContent = b.has_baseline ? fmtDb(b.baseline_ref_db) : "—";
    sel("[data-prov-gain]").textContent = (p.gain === null || p.gain === undefined) ? "auto" : p.gain;
    sel("[data-prov-temp]").textContent = (p.soc_temp_c === null || p.soc_temp_c === undefined)
      ? "—" : Math.round(p.soc_temp_c) + "°C";
    sel("[data-prov-power]").textContent = powerLabel(p.throttled);
    var capture = sel("[data-prov-capture]");
    if (capture) capture.disabled = !(p.ref_db !== null && p.ref_db !== undefined);
  }

  function render(body) {
    var p = body.provenance || {};
    var b = body.baseline || {};
    panels.forEach(function (panel) { renderPanel(panel, p, b); });
  }

  function tick() {
    if (stopped) return;
    fetch("/api/provenance", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(render)
      .catch(function () {
        panels.forEach(function (panel) {
          var verdict = panel.querySelector("[data-prov-verdict]");
          verdict.textContent = "NO CONSOLE";
          verdict.className = "prov__verdict prov__verdict--na";
        });
      })
      .then(function () { if (!stopped) setTimeout(tick, POLL_MS); });
  }

  panels.forEach(function (panel) {
    var capture = panel.querySelector("[data-prov-capture]");
    if (!capture) return;
    capture.addEventListener("click", function () {
      fetch("/api/provenance/baseline", { method: "POST" })
        .then(function () { tick(); })
        .catch(function () { tick(); });
    });
  });

  tick();

  // The one decision the panel makes about what the learner sees. A deaf radio and a quiet band
  // draw the same waterfall, so only this reference-vs-baseline verdict tells them apart — stated
  // by word and glyph, with "no reference" / "no baseline" admitted plainly rather than guessed.
  function provenanceVerdict(p, b) {
    p = p || {};
    b = b || {};
    // Only the reference reading speaks for the radio; the Pi's own chip temperature reads with no
    // radio attached. No reading (radio unplugged, sweep off the FM band, the first poll before a
    // sweep row) leaves nothing to judge, so no baseline state can turn it into a verdict.
    var hasRef = p.ref_db !== null && p.ref_db !== undefined;
    if (!hasRef) return { text: "NO REFERENCE — can't tell", kind: "na" };
    // A baseline counts only for the set-up it was taken under (serial, gain, reference, bin,
    // span), so samples set aside from other set-ups leave this one without a baseline of its own.
    if (!b.has_baseline && b.n_set_aside > 0) {
      return { text: "NO BASELINE — this set-up", kind: "na" };
    }
    if (!b.has_baseline) return { text: "NO BASELINE — capture one", kind: "na" };
    // The verdict names what it checked, one station's level against its baseline: a reference
    // that holds may have lost up to 6 dB, and one past that has dropped, not proved a deaf radio.
    if (b.degraded) return { text: "▼ REFERENCE DROPPED", kind: "bad" };
    return { text: "✓ REFERENCE HOLDS", kind: "ok" };
  }

  // Split a "HEAD — reason" verdict so the headline sits on line one and the reason on its own
  // line in the narrow provenance panel; verdicts without an em-dash stay on one line.
  function verdictLines(text) {
    if (typeof text !== "string") return [""];
    var sep = text.indexOf("—");
    if (sep === -1) return [text];
    return [text.slice(0, sep).trim(), text.slice(sep + 1).trim()];
  }
})();
