// ABOUTME: Lists live LoRa receptions on the console by polling /api/lora (M11's lesson).
// ABOUTME: On 503 it shows the reason and never invents a packet — absence is an honest answer.

(function () {
  "use strict";

  var SETTINGS_UNREPORTED = "Settings not reported";

  // Under node's test runner the file is loaded for its pure formatters and there is no document.
  // Export them and stop before any DOM access; in the browser there is no `module`, so it runs.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { formatSnr, floorLabel, sendOutcome, radioLine, settingsReadout };
    return;
  }

  // SNR to one place, always signed, so a learner reads -11.2 as plainly below zero.
  function formatSnr(snrDb) {
    if (snrDb === null || snrDb === undefined) return "— dB";
    var s = Number(snrDb).toFixed(1);
    return (snrDb > 0 ? "+" + s : s) + " dB";
  }

  // The lesson in two words: a negative SNR was decoded below the noise floor. Pure, node-tested.
  function floorLabel(packet) {
    return packet.below_floor ? "below floor" : "above floor";
  }

  function sendOutcome(send) {
    if (send.status === "handed") return "handed to the radio";
    if (send.status === "repeated") return "a node repeated it";
    if (send.status === "no-repeat") return "No repeat heard; a peer may still have it.";
    if (send.status === "acknowledged") return "The destination acknowledged it.";
    if (send.status === "relayed") return "Relayed. No destination acknowledgment yet.";
    if (send.status === "no-ack") return "No acknowledgment from the destination.";
    return send.reason || "";
  }

  function radioLine(radio) {
    if (!radio || !radio.settings_read) return "Radio settings not reported";
    var power = radio.tx_power === 0 ? "radio default" :
      radio.tx_power == null ? "power not reported" : radio.tx_power + " dBm";
    var frequency = radio.freq_hz == null ? "frequency not reported" :
      radio.freq_hz / 1000000 + " MHz";
    return [radio.region, radio.preset == null ? "custom" : radio.preset, frequency, power]
      .filter(function (part) { return part != null; }).join(" · ");
  }

  function settingsReadout(radio) {
    if (!radio || radio.settings_read !== true) return SETTINGS_UNREPORTED;
    var override = radio.override_frequency_mhz, offset = radio.frequency_offset_mhz;
    if (radio.use_preset === false || (Number.isFinite(override) && override > 0) ||
        (Number.isFinite(offset) && offset !== 0)) return "Custom tuning";
    var region = typeof radio.region === "string" ? radio.region.trim() : "";
    if (radio.use_preset !== true || override !== 0 || offset !== 0 || !region || region === "UNSET" ||
        typeof radio.preset !== "string" || !radio.preset ||
        !Number.isInteger(radio.channel_num) || radio.channel_num < 0) return SETTINGS_UNREPORTED;
    var preset = radio.preset.toLowerCase().split("_").map(function (word) {
      return word.charAt(0).toUpperCase() + word.slice(1);
    }).join(" ");
    var slot = radio.channel_num === 0 ? "Auto" : "Slot " + radio.channel_num;
    return region + " · " + preset + " · " + slot;
  }

  // Every instrument stage of a LoRa lesson carries the same panel (one radio), so all are driven.
  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-lora-panel]"));
  if (!panels.length) return;

  var POLL_MS = 1500;      // packets arrive only when a node transmits; no need to spin
  var RETRY_MS = 5000;     // when meshtasticd is away, poll gently until it returns
  var stopped = false;
  var sendStrip = document.querySelector("[data-lora-send-permit]");
  var sendBtn = sendStrip ? sendStrip.querySelector("[data-lora-send]") : null;
  var listedNodes = "";
  var sendNumber = 0;
  var currentSend = null;

  function setSendStyle(available) {
    if (sendBtn) {
      sendBtn.className = available ? "tune-btn btn--primary" : "tune-btn btn--secondary";
    }
  }

  function showOutcome(send, previous) {
    var outcome = sendStrip.querySelector("[data-lora-outcome]");
    outcome.textContent = (previous ? "Previous send · " : "") + sendOutcome(send);
    outcome.dataset.state = send.status;
    outcome.hidden = false;
    sendStrip.querySelector("[data-lora-no-repeat]").hidden = send.status !== "no-repeat";
    sendStrip.querySelector("[data-lora-repeat]").hidden = send.status !== "repeated";
  }

  function showSendState(body) {
    if (!sendStrip) return;
    sendStrip.querySelector("[data-lora-radio]").textContent = radioLine(body.radio);
    var nodes = body.nodes || [];
    var nodeList = JSON.stringify(nodes);
    if (nodeList !== listedNodes) {
      sendStrip.querySelector("[data-lora-nodes]").replaceChildren(...nodes.map(function (id) {
        var option = document.createElement("option");
        option.value = id;
        return option;
      }));
      listedNodes = nodeList;
    }
    var sends = body.sends || [];
    var send = sendNumber === 0 ? sends[sends.length - 1] :
      sends.find(function (row) {
        return currentSend && row.packet_id === currentSend.packet_id &&
          row.text === currentSend.text;
      });
    if (send) showOutcome(send, sendNumber === 0);
  }

  if (sendStrip && sendBtn) {
    sendBtn.addEventListener("click", function () {
      if (sendStrip.closest("[hidden]")) return;
      var tap = ++sendNumber;
      var destination = sendStrip.querySelector("[data-lora-destination]").value.trim() || "^all";
      currentSend = null;
      showOutcome({ status: "pending", reason: "Sending…" });
      fetch("/api/lora/send", {
        method: "POST",
        headers: { "X-LoRa-Send": sendStrip.dataset.loraSendPermit, "Content-Type": "application/json" },
        body: JSON.stringify({ destination: destination })
      }).then(function (response) {
        if (response.status === 403) {
          if (tap === sendNumber) window.location.reload();
          return null;
        }
        return response.json();
      }).then(function (body) {
        if (!body || tap !== sendNumber) return;
        currentSend = body.send || null;
        showOutcome(currentSend || { status: "error", reason: body.reason });
      }).catch(function () {
        if (tap === sendNumber) {
          showOutcome({ status: "error", reason: "Lost contact with the console." });
        }
      });
    });
  }

  function esc(value) {
    var div = document.createElement("div");
    div.textContent = value == null ? "" : String(value);
    return div.innerHTML;
  }

  function unavailableText(panel) {
    var text = panel.parentElement && panel.parentElement.getAttribute("data-lora-unavailable-text");
    return typeof text === "string" ? text : "";
  }

  function setSettings(panel, text) {
    var readout = panel.parentElement.querySelector("[data-lora-settings]");
    if (readout) readout.textContent = text;
  }

  function render(panel, body) {
    var list = panel.querySelector("[data-lora-list]");
    var empty = panel.querySelector("[data-lora-empty]");
    var badge = panel.querySelector("[data-lora-badge]");
    var packets = (body.packets || []).slice().reverse();   // newest first
    if (unavailableText(panel)) setSettings(panel, settingsReadout(body.radio));
    list.innerHTML = "";
    packets.forEach(function (p) {
      var li = document.createElement("li");
      li.className = "decoder__item" + (p.below_floor ? " decoder__item--floor" : "");
      li.innerHTML =
        '<span class="decoder__model">' + esc(p.from_id) + "</span>" +
        '<span class="decoder__mod">' + esc(formatSnr(p.snr_db)) + "</span>" +
        '<span class="decoder__read">' + esc(p.summary) + "</span>" +
        '<span class="decoder__tone">' + esc(floorLabel(p)) + "</span>";
      list.appendChild(li);
    });
    DecoderPanel.showLive(badge, body);
    if (empty) {
      empty.hidden = packets.length > 0;
      if (!packets.length) empty.textContent = DecoderPanel.quietText(body, "no packets yet");
    }
  }

  function showEmpty(panel, body, status) {
    var list = panel.querySelector("[data-lora-list]");
    var empty = panel.querySelector("[data-lora-empty]");
    var badge = panel.querySelector("[data-lora-badge]");
    if (list) list.innerHTML = "";
    var unavailable = unavailableText(panel);
    if (unavailable) setSettings(panel, SETTINGS_UNREPORTED);
    var refusal = body;
    if (!body) {
      refusal = { reason: unavailable && status != null ? "Could not read LoRa (HTTP " + status + ")." :
        "Lost contact with the console." };
    } else if (unavailable) {
      refusal = { cause: body.cause || "unavailable", reason: unavailable };
    }
    DecoderPanel.showDown(panel, badge, empty, refusal);
  }

  function tick() {
    fetch("/api/lora?limit=12", { cache: "no-store" })
      .then(function (r) {
        return r.json().then(function (b) { return { ok: r.ok, body: b }; },
                             function () { return { status: r.status, body: null }; });
      })
      .then(function (res) {
        if (res.body) showSendState(res.body);
        var waiting = !res.ok || !res.body || res.body.available === false;
        setSendStyle(!waiting);
        if (waiting) {
          panels.forEach(function (p) { showEmpty(p, res.body, res.status); });
        } else {
          panels.forEach(function (p) { render(p, res.body); });
        }
        if (!stopped) setTimeout(tick, waiting ? RETRY_MS : POLL_MS);
      })
      .catch(function () {
        if (stopped) return;
        setSendStyle(false);
        panels.forEach(function (p) { showEmpty(p); });
        setTimeout(tick, RETRY_MS);
      });
  }

  tick();
})();
