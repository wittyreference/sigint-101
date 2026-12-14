// ABOUTME: Binds the Capture screen to the confirmed Waterfall tune and finite run status.
// ABOUTME: Fences stale replies and sends only deliberate Record, Stop or confirmed Delete requests.
(() => {
  "use strict";
  const panel = document.querySelector("[data-capture]");
  if (!panel) return;

  const find = (slot) => panel.querySelector(`[data-capture-${slot}]`);
  const record = find("start");
  const stop = find("stop");
  const clipsList = find("clips");
  const confirmPrompt = "Delete this clip? It can't be undone.";
  const messages = {
    idle: "Ready to record",
    starting: "Opening the radio…",
    recording: "Recording…",
    saving: "Saving…",
    saved: "Capture saved",
    stopped: "Capture stopped",
    error: "Capture failed",
  };
  let status = JSON.parse(document.querySelector("#capture-status").textContent);
  let generation = 0;
  let pending = null;
  let polling = false;
  let refusal = null;
  let confirming = null;

  function clipTime(id) {
    const match = /^c-(\d{4})(\d{2})(\d{2})t(\d{2})(\d{2})(\d{2})z-/.exec(String(id || ""));
    return match ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}:${match[6]} UTC` : String(id || "");
  }

  function clipSize(bytes) {
    return `${(Number(bytes || 0) / 1000000).toFixed(1)} MB`;
  }

  function makeButton(label, className, onClick, disabled) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = className;
    btn.textContent = label;
    btn.disabled = !!disabled;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function paintClips() {
    if (!clipsList) return;
    const clips = Array.isArray(status.clips) ? status.clips : [];
    if (confirming && !clips.some((clip) => clip.id === confirming)) confirming = null;
    clipsList.hidden = clips.length === 0;
    const rows = clips.map((clip) => {
      const row = document.createElement("li");
      const meta = document.createElement("span");
      meta.className = "capture__clip-meta";
      meta.textContent = `${clipTime(clip.id)} · ${clipSize(clip.bytes)}`;
      if (confirming === clip.id) {
        row.className = "capture__clip capture__clip--confirm";
        const copy = document.createElement("span");
        copy.className = "capture__clip-copy";
        const prompt = document.createElement("span");
        prompt.className = "capture__clip-confirm";
        prompt.textContent = confirmPrompt;
        copy.append(meta, prompt);
        const buttons = document.createElement("span");
        buttons.className = "capture__clip-actions";
        buttons.append(
          makeButton("Delete", "capture__clip-btn capture__clip-btn--confirm",
            () => remove(clip.id), pending === "delete"),
          makeButton("Keep", "capture__clip-btn", () => {
            confirming = null;
            paint();
          }, pending === "delete"),
        );
        row.append(copy, buttons);
      } else {
        row.className = "capture__clip";
        const del = makeButton("Delete", "capture__clip-btn", () => {
          confirming = clip.id;
          paint();
        }, pending === "delete");
        row.append(meta, del);
      }
      return row;
    });
    clipsList.replaceChildren(...rows);
  }

  function paint() {
    const busy = ["starting", "recording", "saving"].includes(status.state);
    const tune = busy ? status.tune : status.confirmed;
    find("tune").textContent = tune
      ? `${(tune.hz / 1000000).toFixed(6)} MHz · ${tune.gain == null ? "Auto" : tune.gain + " dB"}`
      : "Waterfall tune unavailable";
    const ready = status.confirmed?.hz >= 300000000 && status.confirmed?.hz <= 928000000;
    const message = pending === "start" ? "Requesting capture…"
      : pending === "stop" ? "Requesting stop…"
      : pending === "delete" ? "Deleting clip…"
      : refusal || status.reason || (!ready && !busy ? "Tune the Waterfall to 300–928 MHz: Capture records the sensor bands rtl_433 decodes."
        : status.finishing ? "Finishing save…" : messages[status.state]);
    find("state").textContent = message;
    const saved = find("saved");
    saved.hidden = !status.last_saved;
    saved.textContent = status.last_saved ? "Last saved clip · private SigMF pair" : "";
    record.disabled = !!pending || busy || !ready;
    stop.disabled = pending === "stop" || status.finishing || (!busy && pending !== "start");
    stop.textContent = status.state === "saving" && !status.finishing ? "Stop and discard" : "Stop";
    paintClips();
  }

  async function refresh() {
    if (pending || polling || document.hidden) return;
    const epoch = generation;
    polling = true;
    try {
      const response = await fetch("/api/capture", {signal: AbortSignal.timeout(2000)});
      if (!response.ok) throw new Error("Capture status unavailable");
      const body = await response.json();
      if (generation === epoch) {
        if (body.run_id !== status.run_id || body.state !== status.state) refusal = null;
        status = body;
        paint();
      }
    } catch (_) {
      if (generation === epoch && !refusal) {
        find("state").textContent = "Capture status unavailable";
      }
    } finally {
      polling = false;
    }
  }

  async function send(action) {
    const epoch = ++generation;
    const options = {method: "POST", signal: AbortSignal.timeout(20000)};
    if (action === "start") {
      options.headers = {"Content-Type": "application/json"};
      options.body = JSON.stringify(status.confirmed);
    }
    pending = action;
    refusal = null;
    paint();
    try {
      const response = await fetch(`/api/capture/${action}`, options);
      const body = await response.json();
      if (generation !== epoch) return;
      status = body;
      if (!response.ok) {
        refusal = body.reason || "Capture request refused";
        if (action === "start" && refusal.startsWith("Capture storage is full")) {
          refusal += " Delete a saved clip to make room.";
        }
      }
    } catch (_) {
      if (generation === epoch) refusal = "Capture request did not return a result";
    } finally {
      if (generation === epoch) {
        pending = null;
        paint();
      }
    }
  }

  async function remove(clipId) {
    if (pending === "delete") return;
    const epoch = ++generation;
    pending = "delete";
    refusal = null;
    paint();
    try {
      const response = await fetch("/api/capture/delete", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({id: clipId}),
        signal: AbortSignal.timeout(20000),
      });
      const body = await response.json();
      if (generation !== epoch) return;
      const nextClips = Array.isArray(body.clips) ? body.clips
        : response.ok ? [] : status.clips;
      const lastSaved = body.deleted && status.last_saved?.id === body.deleted
        ? null : status.last_saved;
      status = {...status, clips: nextClips, last_saved: lastSaved};
      if (!response.ok) refusal = body.reason || "Delete request refused";
    } catch (_) {
      if (generation === epoch) refusal = "Delete request did not return a result";
    } finally {
      if (generation === epoch) {
        confirming = null;
        pending = null;
        paint();
      }
    }
  }

  record.addEventListener("click", () => send("start"));
  stop.addEventListener("click", () => send("stop"));
  window.addEventListener("pageshow", () => refresh());
  paint();
  setInterval(refresh, 500);
})();
