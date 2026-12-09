// ABOUTME: Keeps the status bar's battery gauge live — polls /api/battery every 30 s and redraws it.
// ABOUTME: No reading (or no answer) draws the dash and an empty gauge, never a remembered number.

(function () {
  "use strict";

  var POLL_MS = 30000;
  var RETRY_FIRST_MS = 1000;
  var RETRY_ABSENT_MS = 5000;
  var STALE_SUFFIX = " \u00b7 Last reading";

  // Pure: what an /api/battery answer draws. Null (the console did not answer) and an absent
  // reading both draw "unknown", the same as the server-rendered bar does.
  function batteryView(data) {
    if (!data || !data.present || typeof data.percent !== "number") {
      return { text: "—", width: 0, low: false, charging: false, title: "Battery" };
    }
    return {
      text: data.percent + "%",
      width: data.percent,
      low: !!data.low,
      charging: !!data.charging,
      title: typeof data.voltage === "number" ? "Battery " + data.voltage.toFixed(2) + " V"
                                              : "Battery",
    };
  }

  // Under node's test runner the file is loaded for its pure helper and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { batteryView: batteryView };
    return;
  }

  var gauge = document.querySelector(".readout--batt");
  if (!gauge) return;

  var valueEl = gauge.querySelector(".readout__value");
  var initialText = valueEl && valueEl.textContent ? valueEl.textContent.trim() : "";
  var hasKnown = /^\d+%$/.test(initialText);
  var lastTitle = gauge.getAttribute("title") || "Battery";
  var stale = false;
  var consecutiveFailures = 0;
  var timer = null;
  var requestSeq = 0;

  function draw(view) {
    gauge.classList.toggle("batt--low", view.low);
    gauge.setAttribute("title", view.title);
    var fill = gauge.querySelector(".batt__fill");
    if (fill) fill.style.width = view.width + "%";
    var bolt = gauge.querySelector(".batt__bolt");
    if (bolt) bolt.hidden = !view.charging;
    var value = gauge.querySelector(".readout__value");
    if (value) value.textContent = view.text;
  }

  function clearStale() {
    stale = false;
    gauge.removeAttribute("data-battery-stale");
    if (gauge.dataset) delete gauge.dataset.batteryStale;
  }

  function markStale() {
    stale = true;
    gauge.setAttribute("data-battery-stale", "1");
    gauge.setAttribute("title", lastTitle + STALE_SUFFIX);
  }

  function schedule(delay) {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    timer = setTimeout(poll, delay);
  }

  function handleFailure(seq) {
    if (seq !== requestSeq) return;
    var firstFailure = consecutiveFailures === 0;
    consecutiveFailures += 1;
    if (hasKnown && !stale) {
      markStale();
      schedule(RETRY_FIRST_MS);
      return;
    }
    hasKnown = false;
    lastTitle = "Battery";
    clearStale();
    draw(batteryView(null));
    schedule(firstFailure ? RETRY_FIRST_MS : RETRY_ABSENT_MS);
  }

  function handleReply(seq, data) {
    if (seq !== requestSeq) return;
    if (data && typeof data === "object" && data.present === true &&
        typeof data.percent === "number" && isFinite(data.percent)) {
      var view = batteryView(data);
      consecutiveFailures = 0;
      hasKnown = true;
      lastTitle = view.title;
      clearStale();
      draw(view);
      schedule(POLL_MS);
      return;
    }
    if (data && typeof data === "object" && data.present === false) {
      consecutiveFailures = 0;
      hasKnown = false;
      lastTitle = "Battery";
      clearStale();
      draw(batteryView(data));
      schedule(RETRY_ABSENT_MS);
      return;
    }
    handleFailure(seq);
  }

  function poll() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    var seq = ++requestSeq;
    fetch("/api/battery", { cache: "no-store" })
      .then(function (r) { return r && r.ok ? r.json() : null; })
      .then(function (data) {
        if (data === null) handleFailure(seq);
        else handleReply(seq, data);
      })
      .catch(function () { handleFailure(seq); });
  }

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("pageshow", function (event) {
      if (event && event.persisted) poll();
    });
  }

  poll();
})();
