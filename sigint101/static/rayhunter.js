// ABOUTME: Shows the Orbic Rayhunter recording line + heuristic findings by polling /api/rayhunter
// ABOUTME: (M19). On 503 it shows the reason; a quiet line never proves no catcher — red = look closer.

(function () {
  "use strict";

  // The console names the report state, without relying on the Orbic's display colours.
  function lineText(status) {
    if (status === "clean") return "Recording · no warning yet";
    if (status === "warning") return "Warning · look closer";
    if (status === "no-report") return "Recording · waiting for analysis";
    if (status === "off") return "Not recording";
    return "—";
  }

  function lineClass(status) {
    var base = "rayhunter__line";
    if (status === "clean") return base + " rayhunter__line--clean";
    if (status === "warning") return base + " rayhunter__line--warning";
    return base;
  }

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { lineText: lineText, lineClass: lineClass };
    return;
  }

  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-rayhunter-panel]"));
  if (!panels.length) return;

  var POLL_MS = 3000;      // Rayhunter analyses continuously; a steady poll keeps the line current
  var RETRY_MS = 6000;     // when the Orbic is away, poll gently until it returns
  var stopped = false;

  function esc(value) {
    var div = document.createElement("div");
    div.textContent = value == null ? "" : String(value);
    return div.innerHTML;
  }

  function render(panel, body) {
    var line = panel.querySelector("[data-rayhunter-line]");
    var list = panel.querySelector("[data-rayhunter-list]");
    var empty = panel.querySelector("[data-rayhunter-empty]");
    var badge = panel.querySelector("[data-rayhunter-badge]");
    var source = panel.querySelector("[data-rayhunter-source]");
    var status = body.status || "off";
    var warnings = body.warnings || [];
    if (line) { line.hidden = false; line.textContent = lineText(status); line.className = lineClass(status); }
    if (list) {
      list.innerHTML = "";
      warnings.forEach(function (w) {
        var li = document.createElement("li");
        li.className = "decoder__item";
        li.innerHTML =
          '<span class="decoder__model">' + esc(w.name) + "</span>" +
          '<span class="decoder__mod">' + esc(w.severity) + "</span>" +
          '<span class="decoder__read">' + esc(w.description) + "</span>" +
          '<span class="decoder__tone">' + esc(w.packet == null ? "" : "pkt " + w.packet) + "</span>";
        list.appendChild(li);
      });
    }
    if (status === "clean" || status === "warning") {
      DecoderPanel.showLive(badge, body);
    } else if (badge) {
      badge.textContent = "CONNECTED";
      badge.className = "decoder__status";
    }
    if (source) {
      source.hidden = !(status === "off" && body.recording_source === "last" && warnings.length);
      source.textContent = source.hidden ? "" : "Last recording";
    }
    if (empty) {
      empty.hidden = status !== "clean" || warnings.length > 0;
      empty.textContent = empty.hidden ? "" : "No warnings in this report";
    }
  }

  function showEmpty(panel, body) {
    var line = panel.querySelector("[data-rayhunter-line]");
    var list = panel.querySelector("[data-rayhunter-list]");
    var empty = panel.querySelector("[data-rayhunter-empty]");
    var badge = panel.querySelector("[data-rayhunter-badge]");
    var source = panel.querySelector("[data-rayhunter-source]");
    if (line) { line.hidden = true; line.textContent = ""; line.className = lineClass(); }
    if (source) { source.hidden = true; source.textContent = ""; }
    if (list) list.innerHTML = "";
    DecoderPanel.showDown(panel, badge, empty, body);
  }

  function tick() {
    fetch("/api/rayhunter?limit=20", { cache: "no-store" })
      .then(function (r) { return r.json().then(function (b) { return { ok: r.ok, body: b }; }); })
      .then(function (res) {
        var waiting = false;
        if (!res.ok || res.body.available === false) {
          panels.forEach(function (p) { showEmpty(p, res.body); });
          waiting = true;
        } else {
          panels.forEach(function (p) { render(p, res.body); });
        }
        if (!stopped) setTimeout(tick, waiting ? RETRY_MS : POLL_MS);
      })
      .catch(function () {
        if (stopped) return;
        panels.forEach(function (p) { showEmpty(p, { reason: "Lost contact with the console." }); });
        setTimeout(tick, RETRY_MS);
      });
  }

  tick();
})();
