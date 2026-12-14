// ABOUTME: Shared by every decoder panel: the badge and line for a tool that stopped, and the strip
// ABOUTME: showing the exact command the console runs. A dead tool reads STOPPED, never LIVE.

(function (root) {
  "use strict";

  // Only the API knows what caused a refusal. A missing or unknown cause is unavailable.
  function downState(body) {
    body = body || {};
    var reason = body.reason || "Receiver unavailable.";
    if (body.cause === "stopped" || body.state === "stopped") {
      var retry = typeof body.retry_in === "number" && body.retry_in > 0
        ? "retrying in " + Math.ceil(body.retry_in) + " s" : "retrying now";
      return { badge: "STOPPED", cls: "decoder__status decoder__status--stopped",
               reason: reason + " · " + retry };
    }
    var badge = body.cause === "no_radio" ? "NO RADIO" :
      (body.cause === "missing_tool" ? "TOOL MISSING" : "UNAVAILABLE");
    return { badge: badge, cls: "decoder__status decoder__status--empty",
             reason: reason, message: body.message, nextStep: body.next_step };
  }

  function trimStop(text) {
    return typeof text === "string" && text.endsWith(".") ? text.slice(0, -1) : text;
  }

  function refusalText(down) {
    var text = down.message || down.reason;
    return down.nextStep ? trimStop(text) + " · " + down.nextStep : text;
  }

  function renderRefusal(el, down) {
    if (!down.nextStep || !down.nextStep.startsWith("Run ")) {
      el.textContent = refusalText(down);
      return;
    }
    el.textContent = trimStop(down.message || down.reason) + " · Run ";
    var command = el.ownerDocument.createElement("code");
    command.className = "refusal-command";
    command.textContent = down.nextStep.slice(4);
    el.appendChild(command);
  }

  function quietText(body, detail) {
    return body.state === "starting" ? "Checking receiver…" : "Listening · " + detail;
  }

  // The badge for an answering tool. A fresh one reads STARTING until it has held on a moment —
  // a tool retried on a busy dongle dies a few hundred ms in, and must not flash LIVE first.
  function liveBadge(body) {
    if (body && (body.mode === "replay" || body.replay === true)) {
      return { text: "REPLAY", cls: "decoder__status decoder__status--replay" };
    }
    if (body && body.state === "starting") {
      return { text: "STARTING", cls: "decoder__status" };
    }
    return { text: "LIVE", cls: "decoder__status decoder__status--live" };
  }

  // The command line as the API sent it — a string read off the running process — or nothing.
  // Never rebuilt here: the strip shows only what the console reports it is running.
  function commandText(command) {
    return typeof command === "string" ? command : "";
  }

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { downState: downState, liveBadge: liveBadge, commandText: commandText,
                       refusalText: refusalText, renderRefusal: renderRefusal, quietText: quietText };
    return;
  }

  function showLive(badge, body) {
    if (!badge) return;
    var live = liveBadge(body);
    badge.textContent = live.text;
    badge.className = live.cls;
  }

  // Fill a panel's command strip, or hide it when nothing runs. The full line also rides in the
  // title so it survives truncation; a tap on the panel opens the strip to show it whole. In the
  // rack the strip sits under the panel rather than in its head, inside the [data-command-scope]
  // that holds both, and shows its whole line there; a lesson has no such scope, and its panel's
  // own strip is the one filled.
  function showCommand(panel, command) {
    var scope = panel.closest("[data-command-scope]") || panel;
    var strip = scope.querySelector("[data-command]");
    if (!strip) return;
    var text = commandText(command);
    var code = strip.querySelector("[data-command-text]");
    if (code && code.textContent !== text) code.textContent = text;
    strip.title = text;
    strip.hidden = !text;
    if (!text && strip.classList.contains("cmdstrip--open")) toggle(strip);
  }

  // Collapse an open lesson sweep strip without clearing its text or hiding it. The rack's
  // non-button strip is left alone.
  function collapseCommand(panel) {
    if (!panel) return;
    var scope = panel.closest("[data-command-scope]") || panel;
    var strip = scope.querySelector("button.cmdstrip--sweep[data-command]");
    if (!strip) return;
    if (strip.classList.contains("cmdstrip--open") ||
        strip.getAttribute("aria-expanded") === "true") {
      strip.classList.remove("cmdstrip--open");
      strip.setAttribute("aria-expanded", "false");
    }
  }

  // Open the strip to its whole line over the panel, or close it back to one line.
  function toggle(strip) {
    var open = strip.classList.toggle("cmdstrip--open");
    strip.setAttribute("aria-expanded", open ? "true" : "false");
  }

  // Badge and empty line for a refused poll, through downState.
  function showDown(panel, badge, empty, body) {
    var down = downState(body);
    if (badge) { badge.textContent = down.badge; badge.className = down.cls; }
    if (empty) { empty.hidden = false; renderRefusal(empty, down); }
    showCommand(panel, null);
  }

  // A lesson's decoder strip is a one-line preview in its panel's head; the touch target that opens
  // it is the whole panel (124 px by the full width), not the strip row alone. On the waterfall the
  // sweep strip is not inside a .decoder, so only the button itself opens and closes it — leaving
  // taps on the waterfall canvas free to tune. Nothing running, nothing to open.
  function wire(strip) {
    var panel = strip.closest(".decoder") || strip;
    panel.addEventListener("click", function (ev) {
      if (panel === strip) ev.stopPropagation();
      if (!strip.hidden) toggle(strip);
    });
  }

  // Only the button strips take a tap (the lesson decoders and the sweep); the rack's shows its
  // whole line as plain text under the panel.
  Array.prototype.forEach.call(document.querySelectorAll("button[data-command]"), wire);

  root.DecoderPanel = { showCommand: showCommand, collapseCommand: collapseCommand,
                        showDown: showDown, showLive: showLive,
                        downState: downState, refusalText: refusalText, renderRefusal: renderRefusal,
                        quietText: quietText };
})(this);
