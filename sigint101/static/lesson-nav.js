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

  // Pure: how one rail pip reads, from its index in the stage order, the open stage's index, and
  // the furthest index reached. Every stage is reachable; none is locked.
  function pipState(i, current, furthest) {
    if (i === current) return "active";
    return i <= furthest ? "done" : "ahead";
  }

  function revealStorageKey(lessonId) {
    return "sigint101.revealed." + lessonId;
  }

  function readRevealMark(storage, lessonId) {
    if (!storage || !lessonId) return false;
    try {
      return storage.getItem(revealStorageKey(lessonId)) === "1";
    } catch (_) {
      return false;
    }
  }

  function writeRevealMark(storage, lessonId) {
    if (!storage || !lessonId) return false;
    try {
      storage.setItem(revealStorageKey(lessonId), "1");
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
  var revealExposed = !!(stageEl && stageEl.getAttribute("data-reveal-exposed") === "1");
  var exposureUnverified = !!(stageEl && stageEl.getAttribute("data-exposure-unverified") === "1");

  function syncRevealMark() {
    if (!lessonId) return false;
    var stored = readRevealMark(storage, lessonId);
    var marked = revealExposed || exposureUnverified || stored;
    if (revealExposed && !stored) writeRevealMark(storage, lessonId);
    document.querySelectorAll("input[data-reveal-mark]").forEach(function (input) {
      input.value = marked ? "1" : "";
    });
    return marked;
  }

  // The exam submit buttons live in the pinned footer, outside their form.
  document.querySelectorAll("form[data-choice-commit]").forEach(function (form) {
    var commit = Array.prototype.find.call(form.elements, function (control) {
      return control.classList.contains("btn-commit");
    });
    if (!commit) return;
    var status = commit.parentElement.querySelector("[data-choice-status]");

    function syncChoice() {
      var ready = !!form.querySelector('input[type="radio"]:checked:not(:disabled)');
      var readyText = (status.getAttribute && status.getAttribute("data-ready-text")) ||
        "Choice set. Ready to lock in.";
      commit.disabled = !ready;
      if (!exposureUnverified) {
        status.textContent = ready ? readyText : "Choose one, comrade";
      }
      return ready;
    }

    form.addEventListener("change", syncChoice);
    form.addEventListener("submit", function (event) {
      syncRevealMark();
      if (event.submitter && event.submitter.formNoValidate) return; // Practice exam Skip / Next.
      if (!syncChoice()) event.preventDefault();
    });
    if (typeof window !== "undefined" && window && window.addEventListener) {
      window.addEventListener("pageshow", function () {
        syncRevealMark();
        syncChoice();
      });
    }
    syncRevealMark();
    syncChoice();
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
    pips.forEach(function (pip, i) {
      var state = pipState(i, current, furthest);
      pip.classList.toggle("rail-pip--active", state === "active");
      pip.classList.toggle("rail-pip--done", state === "done");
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

  // The server keeps the place so a reload or a kiosk restart resumes here. Returns a promise
  // resolving to true iff the stage save succeeded.
  function remember(stage) {
    if (!lessonId) return Promise.resolve(false);
    return fetch("/api/stage?lesson_id=" + encodeURIComponent(lessonId), {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: "stage=" + encodeURIComponent(stage),
      keepalive: true
    }).then(function (response) {
      return !!(response && response.ok);
    }, function () {
      return false;
    });
  }

  function revealPanel(idx, stage, current) {
    if (isPostPredict(current, predictIndex)) {
      // Persistent reveal mark written synchronously before the panel unhides and paints,
      // whether or not the server stage save succeeded.
      writeRevealMark(storage, lessonId);
    }
    syncRevealMark();
    panels.forEach(function (p, i) { p.hidden = (i !== idx); });
    furthest = Math.max(furthest, current);
    paintRail(current);
  }

  var stepping = false;

  function show(idx) {
    if (idx < 0 || idx >= panels.length) return;
    var stage = panels[idx].getAttribute("data-stage");
    var current = order.indexOf(stage);
    var enteringReveal = isPostPredict(current, predictIndex);

    if (enteringReveal && !revealExposed) {
      if (stepping) return;
      stepping = true;
      remember(stage).then(function (ok) {
        stepping = false;
        if (ok) {
          revealExposed = true;
        } else {
          exposureUnverified = true;
          showExposureNotice("Progress unavailable — reading unscored");
        }
        revealPanel(idx, stage, current);
      });
      return;
    }

    revealPanel(idx, stage, current);
    remember(stage);
  }

  // Advance only after the server has recorded completion. Back stays available on a refusal.
  function complete(btn) {
    if (btn.disabled) return;
    var status = btn.parentElement.querySelector("[data-complete-status]");
    var next = btn.getAttribute("data-next-href") || "/";

    function failed() {
      if (status) status.textContent = "Progress couldn't be saved";
      btn.textContent = "Retry save";
      btn.disabled = false;
    }

    if (!lessonId) { failed(); return; }
    btn.disabled = true;
    if (status) status.textContent = "";
    fetch("/api/complete?lesson_id=" + encodeURIComponent(lessonId), { method: "POST" })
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
