// ABOUTME: Lesson-stage navigation: the open posted once shown (POST /api/opened), Next and Previous
// ABOUTME: between panels, durable reveal-exposure tracking (server + localStorage), and Complete.

(function () {
  "use strict";

  // Pure: the panel index a step of `delta` from `cur` lands on among `count` panels, or -1 when it
  // would fall off either end (no Previous before the first stage; Next on the last completes).
  function stepTo(cur, delta, count) {
    var to = cur + delta;
    return (to >= 0 && to < count) ? to : -1;
  }

  // Pure: how one rail pip reads, from its index in the stage order, the open stage's index,
  // the furthest index reached, and an optional skipped index (predict stepped past without a
  // committed call). Every stage is reachable; none is locked.
  function pipState(i, current, furthest, skippedIndex) {
    if (i === current) return "active";
    if (i < furthest) {
      return (typeof skippedIndex === "number" && skippedIndex >= 0 && i === skippedIndex)
        ? "skipped"
        : "done";
    }
    if (i === furthest) return "reached";
    return "ahead";
  }

  function revealStorageKey(lessonId) {
    return "sigint101.revealed." + lessonId;
  }

  function readRevealMark(storage, lessonId, recordId) {
    if (!storage || !lessonId) return false;
    var expected = recordId ? String(recordId) : "1";
    try {
      return storage.getItem(revealStorageKey(lessonId)) === expected;
    } catch (_) {
      return false;
    }
  }

  function writeRevealMark(storage, lessonId, recordId) {
    if (!storage || !lessonId) return false;
    var value = recordId ? String(recordId) : "1";
    try {
      storage.setItem(revealStorageKey(lessonId), value);
      return true;
    } catch (_) {
      return false;
    }
  }

  function isPostPredict(idx, predictIndex) {
    return predictIndex >= 0 && idx > predictIndex;
  }

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      stepTo: stepTo,
      pipState: pipState,
      revealStorageKey: revealStorageKey,
      readRevealMark: readRevealMark,
      writeRevealMark: writeRevealMark,
      isPostPredict: isPostPredict
    };
    return;
  }

  var storage = null;
  try {
    if (typeof localStorage !== "undefined" && localStorage) storage = localStorage;
    else if (typeof window !== "undefined" && window && window.localStorage) {
      storage = window.localStorage;
    }
  } catch (_) {
    storage = null;
  }

  var stageEl = document.querySelector(".stage");
  var lessonId = stageEl ? stageEl.getAttribute("data-lesson-id") : null;
  var recordId = stageEl ? stageEl.getAttribute("data-record-id") : null;
  var revealExposed = !!(stageEl && stageEl.getAttribute("data-reveal-exposed") === "1");
  var exposureUnverified = !!(stageEl && stageEl.getAttribute("data-exposure-unverified") === "1");
  var predictionCommitted = !!(stageEl && stageEl.getAttribute("data-prediction-committed") === "1");
  var SAVE_TIMEOUT_MS = 3000;
  var choiceSyncers = [];
  var leaving = false;   // an answer or a finished lesson was sent: the server moves on by itself

  function syncRevealMark() {
    if (!lessonId) return false;
    var stored = readRevealMark(storage, lessonId, recordId);
    var marked = revealExposed || exposureUnverified || stored;
    if (revealExposed && !stored) writeRevealMark(storage, lessonId, recordId);
    document.querySelectorAll("input[data-reveal-mark]").forEach(function (input) {
      input.value = marked ? "1" : "";
    });
    return marked;
  }

  function radioLabel(radio) {
    if (!radio || !radio.closest) return "";
    var chip = radio.closest(".predict-chip");
    var labelEl = chip && chip.querySelector ? chip.querySelector(".predict-chip__label") : null;
    return labelEl && labelEl.textContent ? labelEl.textContent.trim() : "";
  }

  function syncUnlockedNotes(label) {
    document.querySelectorAll("[data-unlocked-call]").forEach(function (el) {
      el.hidden = !label;
    });
    document.querySelectorAll("[data-unlocked-call-label]").forEach(function (el) {
      el.textContent = label || "";
    });
    document.querySelectorAll("[data-observe-heading]").forEach(function (el) {
      el.textContent = label ? "Check your call" : "Observe";
    });
    document.querySelectorAll("[data-explain-nudge]").forEach(function (el) {
      el.textContent = label
        ? "Not locked in (" + label + "): step back to Predict to lock it in."
        : "No prediction logged — predicting first helps it stick.";
    });
  }

  // The exam submit buttons live in the pinned footer, outside their form.
  document.querySelectorAll("form[data-choice-commit]").forEach(function (form) {
    var commit = Array.prototype.find.call(form.elements, function (control) {
      return control.classList.contains("btn-commit");
    });
    if (!commit) return;
    var status = commit.parentElement.querySelector("[data-choice-status]");
    var committedChoice = form.getAttribute ? form.getAttribute("data-committed-choice") : null;
    var isPredictForm = !!(form.querySelector && form.querySelector('input[name="prediction"]'));
    var hasServerNotice = !!(status && status.getAttribute &&
      status.getAttribute("data-server-notice") === "1");

    function syncChoice(fromChange) {
      var checked = form.querySelector('input[type="radio"]:checked:not(:disabled)');
      var ready = !!checked;
      var readyText = (status.getAttribute && status.getAttribute("data-ready-text")) ||
        "Choice set. Ready to lock in.";
      var exposedReadyText = (status.getAttribute && status.getAttribute("data-exposed-ready-text")) ||
        readyText;
      if (fromChange && !exposureUnverified) hasServerNotice = false;
      if (committedChoice) {
        var changed = ready && checked.value !== committedChoice;
        commit.disabled = !changed;
      } else {
        commit.disabled = !ready;
        if (isPredictForm) {
          var label = ready ? radioLabel(checked) : "";
          syncUnlockedNotes(label);
        }
      }
      if (!exposureUnverified && !hasServerNotice) {
        var activeReady = (revealExposed && !committedChoice) ? exposedReadyText : readyText;
        status.textContent = ready ? activeReady : "Choose one answer";
      }
      return !commit.disabled;
    }

    choiceSyncers.push(function () { syncChoice(false); });
    form.addEventListener("change", function () { syncChoice(true); });
    form.addEventListener("submit", function (event) {
      syncRevealMark();
      if (event.submitter && event.submitter.formNoValidate) return; // Practice exam Skip / Next.
      if (!syncChoice(false)) event.preventDefault();
      else leaving = true;
    });
    if (typeof window !== "undefined" && window && window.addEventListener) {
      window.addEventListener("pageshow", function () {
        syncRevealMark();
        syncChoice(false);
      });
    }
    syncRevealMark();
    syncChoice(false);
  });

  if (!stageEl) return;
  // The lesson records that it was opened from here, once, now the page is shown: the GET that
  // served it writes nothing, so a render check or a prefetch never marks a lesson opened.
  if (lessonId) {
    fetch("/api/opened?lesson_id=" + encodeURIComponent(lessonId), {
      method: "POST",
      keepalive: true
    }).catch(function () { /* only the opened mark is lost; the lesson still runs */ });
  }
  var panels = Array.prototype.slice.call(document.querySelectorAll(".stage-panel"));
  var pips = Array.prototype.slice.call(document.querySelectorAll(".rail-pip"));
  var railGate = document.querySelector(".rail__gate");
  var usesScreens = panels.some(function (p) {
    return !!(p.getAttribute && p.getAttribute("data-screen"));
  });
  var order = pips.map(function (p) { return p.getAttribute("data-stage"); });
  var furthest = parseInt(stageEl.getAttribute("data-reached"), 10) || 0;
  var predictIndex = order.indexOf("predict");
  if (predictIndex < 0) {
    var rawPredictIdx = parseInt(stageEl.getAttribute("data-predict-index"), 10);
    if (!isNaN(rawPredictIdx)) predictIndex = rawPredictIdx;
  }
  if (isPostPredict(furthest, predictIndex)) revealExposed = true;
  syncRevealMark();

  function openIndex() {
    return panels.findIndex(function (p) { return !p.hidden; });
  }

  function paintRail(current) {
    var skippedIndex = predictionCommitted ? -1 : predictIndex;
    pips.forEach(function (pip, i) {
      var state = pipState(i, current, furthest, skippedIndex);
      pip.classList.toggle("rail-pip--active", state === "active");
      pip.classList.toggle("rail-pip--done", state === "done");
      pip.classList.toggle("rail-pip--skipped", state === "skipped");
      pip.classList.toggle("rail-pip--reached", state === "reached");
      pip.classList.toggle("rail-pip--ahead", state === "ahead");
      if (state === "active") pip.setAttribute("aria-current", "step");
      else pip.removeAttribute("aria-current");
    });
  }

  function showExposureNotice(text) {
    document.querySelectorAll("[data-exposure-notice]").forEach(function (el) {
      el.textContent = text;
      el.hidden = false;
    });
    document.querySelectorAll("[data-choice-status]").forEach(function (el) {
      el.textContent = text;
    });
  }

  // The server keeps the place so a reload or a kiosk restart resumes here. It keeps the last one
  // it was told, so one save is out at a time and the next tells only the newest place, with how
  // far the learner went if that is further on. A place that could not be saved goes with the
  // next step.
  var PLACE_NOTICE = "Place not saved — trying again with the next step";
  var place = null;                 // the step shown
  var unsaved = false;              // the server hasn't been told of it yet
  var savedFurthest = furthest;
  var inFlight = false;
  var firstLook = null;             // the save a reveal waits for: {start, cancel}
  var firstLookOver = false;

  function showPlaceNotice(on) {
    if (exposureUnverified) return;   // that notice stays
    document.querySelectorAll("[data-exposure-notice]").forEach(function (el) {
      if (on) el.textContent = PLACE_NOTICE;
      if (on || el.textContent === PLACE_NOTICE) el.hidden = !on;
    });
  }

  function newController() {
    return typeof AbortController !== "undefined" ? new AbortController() : null;
  }

  function postStage(stage, controller) {
    var further = furthest > savedFurthest && furthest > order.indexOf(stage);
    var fetchOpts = {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: "stage=" + encodeURIComponent(stage) +
        (further ? "&furthest=" + encodeURIComponent(order[furthest]) : ""),
      keepalive: true
    };
    if (controller && controller.signal) fetchOpts.signal = controller.signal;
    return fetch("/api/stage?lesson_id=" + encodeURIComponent(lessonId), fetchOpts);
  }

  // Sends one save and calls done(ok) once: recorded, refused, or no answer in time. Returns a
  // function that gives it up.
  function send(stage, controller, done) {
    var told = Math.max(furthest, order.indexOf(stage));
    var over = false;
    var timer = null;
    function settle(ok) {
      if (over) return;
      over = true;
      if (timer !== null && typeof clearTimeout === "function") clearTimeout(timer);
      inFlight = false;
      if (ok) savedFurthest = Math.max(savedFurthest, told);
      done(ok);
    }
    function giveUp() {
      if (controller && !over) {
        try { controller.abort(); } catch (_) { /* ignore */ }
      }
      settle(false);
    }
    inFlight = true;
    if (typeof setTimeout === "function") timer = setTimeout(giveUp, SAVE_TIMEOUT_MS);
    postStage(stage, controller).then(function (response) {
      settle(!!(response && response.ok));
    }, function () {
      settle(false);
    });
    return giveUp;
  }

  function savePlace() {
    if (inFlight || !unsaved || leaving) return;
    var sent = place;
    unsaved = false;
    send(sent, newController(), function (ok) {
      if (!ok) unsaved = true;
      showPlaceNotice(!ok);
      if (firstLook && !leaving) firstLook.start();
      else if (ok || place !== sent) savePlace();
    });
  }

  function remember(stage) {
    if (!lessonId) return;
    place = stage;
    unsaved = true;
    savePlace();
  }

  // Resolves to true iff the server has recorded the stage, within SAVE_TIMEOUT_MS from now.
  function saveFirstLook(stage) {
    if (!lessonId) return Promise.resolve(false);
    return new Promise(function (resolve) {
      var giveUp = null;
      var timer = null;
      function end(ok) {
        if (!firstLook) return;
        firstLook = null;
        if (timer !== null && typeof clearTimeout === "function") clearTimeout(timer);
        if (giveUp) giveUp();
        resolve(ok);
      }
      firstLook = {
        start: function () { giveUp = send(stage, newController(), end); },
        cancel: function () { end(false); }
      };
      if (typeof setTimeout === "function") timer = setTimeout(firstLook.cancel, SAVE_TIMEOUT_MS);
      if (!inFlight) firstLook.start();
    });
  }

  if (typeof window !== "undefined" && window && window.addEventListener) {
    window.addEventListener("pagehide", function () {
      if (!unsaved || leaving) return;
      unsaved = false;
      postStage(place, null).catch(function () { /* the page is gone */ });
    });
    window.addEventListener("pageshow", function (event) {
      leaving = false;
      // A page kept in memory shows its old step again.
      var shown = panels[openIndex()];
      if (event && event.persisted && shown) remember(shown.getAttribute("data-stage"));
    });
  }

  function revealPanel(idx, stage, current) {
    if (isPostPredict(current, predictIndex)) {
      // Persistent reveal mark written synchronously before the panel unhides and paints,
      // whether or not the server stage save succeeded.
      writeRevealMark(storage, lessonId, recordId);
    }
    syncRevealMark();
    panels.forEach(function (p, i) {
      var hide = (i !== idx);
      p.hidden = hide;
      if (hide && p.querySelectorAll) {
        p.querySelectorAll("[data-stations-sheet]").forEach(function (sheet) {
          sheet.hidden = true;
        });
        p.querySelectorAll("[data-stations-open]").forEach(function (btn) {
          btn.setAttribute("aria-expanded", "false");
        });
      }
    });
    furthest = Math.max(furthest, current);
    paintRail(current);
    if (railGate && usesScreens) {
      railGate.hidden = isPostPredict(current, predictIndex);
    }
    choiceSyncers.forEach(function (fn) { fn(); });
    var panel = panels[idx];
    var heading = panel && panel.querySelector
      ? (panel.querySelector(".stage-panel__title") || panel.querySelector(".sort-head"))
      : null;
    if (heading && heading.focus) heading.focus({ preventScroll: true });
  }

  var stepping = false;
  var stepToken = 0;
  var savedStatuses = [];

  function setSavingStatus() {
    savedStatuses = [];
    document.querySelectorAll("[data-choice-status]").forEach(function (el) {
      savedStatuses.push({ el: el, text: el.textContent });
      el.textContent = "Saving…";
    });
  }

  function restoreSavingStatus() {
    savedStatuses.forEach(function (entry) {
      if (entry.el.textContent === "Saving…") {
        entry.el.textContent = entry.text;
      }
    });
    savedStatuses = [];
  }

  function show(idx) {
    if (idx < 0 || idx >= panels.length) return;
    var curIdx = openIndex();
    var fromStage = curIdx >= 0 ? panels[curIdx].getAttribute("data-stage") : null;
    var stage = panels[idx].getAttribute("data-stage");
    var sameStage = stage === fromStage;
    var current = order.indexOf(stage);
    var enteringReveal = !sameStage && isPostPredict(current, predictIndex);

    if (enteringReveal && !revealExposed && !firstLookOver) {
      if (stepping || leaving) return;
      stepping = true;
      var myToken = ++stepToken;
      setSavingStatus();
      saveFirstLook(stage)
        .then(function (ok) {
          if (myToken !== stepToken) return;
          stepping = false;
          firstLookOver = true;
          place = stage;
          unsaved = !ok;
          if (ok) {
            revealExposed = true;
            restoreSavingStatus();
            showPlaceNotice(false);
          } else {
            savedStatuses = [];
            exposureUnverified = true;
            showExposureNotice("Progress unavailable — reading unscored");
          }
          revealPanel(idx, stage, current);
        });
      return;
    }

    var cancelled = stepping;
    if (stepping) {
      stepToken++;
      stepping = false;
      if (firstLook) firstLook.cancel();
      restoreSavingStatus();
    }
    revealPanel(idx, stage, current);
    // A cancelled reveal may have reached the server all the same.
    if (!sameStage || cancelled) remember(stage);
  }

  // Advance only after the server has recorded completion. Back stays available on a refusal.
  function complete(btn) {
    if (btn.disabled) return;
    var status = btn.parentElement.querySelector("[data-complete-status]");
    var next = btn.getAttribute("data-next-href") || "/";

    function failed() {
      leaving = false;
      savePlace();
      if (status) status.textContent = "Progress couldn't be saved";
      btn.textContent = "Retry save";
      btn.disabled = false;
    }

    if (!lessonId) { failed(); return; }
    btn.disabled = true;
    leaving = true;
    if (status) status.textContent = "";
    var clock = typeof window !== "undefined" && window ? window.ActionClock : null;
    var stamp = clock && clock.stamp ? clock.stamp() : null;
    var url = "/api/complete?lesson_id=" + encodeURIComponent(lessonId) +
      (stamp ? "&epoch=" + encodeURIComponent(stamp.epoch) + "&at=" + stamp.at : "");
    fetch(url, { method: "POST" })
      .then(function (response) {
        if (!response.ok) { failed(); return; }
        btn.disabled = false;
        window.location = next;
      }, failed);
  }

  document.querySelectorAll("[data-nav='next']").forEach(function (btn) {
    btn.addEventListener("click", function (event) {
      if (event && event.preventDefault) event.preventDefault();
      var cur = openIndex();
      var to = stepTo(cur, 1, panels.length);
      if (to > -1) show(to);
      else if (cur === panels.length - 1) complete(btn);   // last stage: Next finishes the lesson
    });
  });
  document.querySelectorAll("[data-nav='prev']").forEach(function (btn) {
    btn.addEventListener("click", function () {
      show(stepTo(openIndex(), -1, panels.length));
    });
  });
  document.querySelectorAll("[data-complete]").forEach(function (btn) {
    btn.addEventListener("click", function () { complete(btn); });
  });
})();
