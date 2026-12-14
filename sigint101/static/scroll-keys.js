// ABOUTME: Keyboard scrolling and tap-to-scroll paging across lesson panels and bench screens.
// ABOUTME: Keeps scroll cues updated, clips partial bottom lines, and pages every overflowing lesson box.

(function () {
  "use strict";

  // Pure: the scroll a key means, given shift state, the band's visible height, and computed
  // line-height. Returns {dy:px} for a relative move, {to:"top"|"bottom"} for a jump, or null for
  // a key we ignore. Extracted so it is testable without a DOM.
  function scrollAction(key, shiftKey, clientHeight, lineHeight) {
    var lh = (lineHeight > 0) ? lineHeight : 1.45 * 18;
    var step = 3 * lh;
    var page = Math.max(1, Math.floor((clientHeight || 0) / lh) - 1) * lh;
    switch (key) {
      case "ArrowDown": return { dy: step };
      case "ArrowUp": return { dy: -step };
      case "PageDown": return { dy: page };
      case "PageUp": return { dy: -page };
      case "Home": return { to: "top" };
      case "End": return { to: "bottom" };
      case " ": return { dy: shiftKey ? -page : page };
      default: return null;
    }
  }

  // Pure: whether a scrolling body shows its ▲/▼ page keys and which end is exhausted.
  function pageKeyState(scrollTop, clientHeight, scrollHeight) {
    var top = scrollTop || 0;
    var view = clientHeight || 0;
    var total = scrollHeight || 0;
    var room = total - view;
    var shown = view > 0 && room > 2;
    return {
      shown: shown,
      upDisabled: !shown || top <= 0.5,
      downDisabled: !shown || room - top <= 0.5
    };
  }

  // Pure: aggregate page-key visibility and direction availability across a panel's regions.
  function panelScrollState(regions) {
    var list = regions || [];
    var shown = false;
    var upDisabled = true;
    var downDisabled = true;
    for (var i = 0; i < list.length; i++) {
      var r = list[i];
      if (!r || r.visible !== true) continue;
      var s = pageKeyState(r.scrollTop, r.clientHeight, r.scrollHeight);
      if (!s.shown) continue;
      shown = true;
      if (!s.upDisabled) upDisabled = false;
      if (!s.downDisabled) downDisabled = false;
    }
    return {
      shown: shown,
      upDisabled: upDisabled,
      downDisabled: downDisabled
    };
  }

  // Pure: pick the next region and page distance in document order ("down": first, "up": last).
  function nextScrollStep(regions, direction) {
    if (direction !== "down" && direction !== "up") return null;
    var list = regions || [];
    var i, r, s, act;
    if (direction === "down") {
      for (i = 0; i < list.length; i++) {
        r = list[i];
        if (!r || r.visible !== true) continue;
        s = pageKeyState(r.scrollTop, r.clientHeight, r.scrollHeight);
        if (!s.shown || s.downDisabled) continue;
        act = scrollAction("PageDown", false, r.clientHeight, r.lineHeight);
        return { index: i, dy: act.dy };
      }
      return null;
    }
    for (i = list.length - 1; i >= 0; i--) {
      r = list[i];
      if (!r || r.visible !== true) continue;
      s = pageKeyState(r.scrollTop, r.clientHeight, r.scrollHeight);
      if (!s.shown || s.upDisabled) continue;
      act = scrollAction("PageUp", false, r.clientHeight, r.lineHeight);
      return { index: i, dy: act.dy };
    }
    return null;
  }

  // Under node's test runner the file is loaded for its pure helpers and there is no document.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      scrollAction: scrollAction,
      pageKeyState: pageKeyState,
      panelScrollState: panelScrollState,
      nextScrollStep: nextScrollStep
    };
    return;
  }

  function bandLineHeight(el) {
    if (typeof getComputedStyle === "function" && el) {
      var cs = getComputedStyle(el);
      if (cs) {
        var lh = parseFloat(cs.lineHeight);
        if (lh > 0) return lh;
        var fs = parseFloat(cs.fontSize);
        if (fs > 0) return 1.45 * fs;
      }
    }
    return 1.45 * 18;
  }

  function isVisible(el) {
    if (!el) return false;
    if (el.closest && el.closest("[hidden]")) return false;
    if (typeof getComputedStyle === "function") {
      var cs = getComputedStyle(el);
      if (cs && (cs.display === "none" || cs.visibility === "hidden")) return false;
    }
    if (el.getClientRects && el.getClientRects().length === 0) return false;
    return el.clientHeight > 0;
  }

  function isScrollableOverflow(el) {
    if (!el || typeof getComputedStyle !== "function") return false;
    var cs = getComputedStyle(el);
    return !!(cs && (cs.overflowY === "auto" || cs.overflowY === "scroll"));
  }

  function copyLines(copy) {
    var lines = [];
    if (!copy || !document.createTreeWalker || !document.createRange) return lines;
    var walker = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT);
    var range = document.createRange(), node;
    while ((node = walker.nextNode())) {
      if (typeof node.textContent === "string" && !node.textContent.trim()) continue;
      if (node.parentElement && node.parentElement.closest &&
          node.parentElement.closest("[hidden]")) continue;
      range.selectNodeContents(node);
      var rects = range.getClientRects();
      for (var i = 0; i < rects.length; i++) {
        var r = rects[i];
        if ((r.width !== undefined && r.width <= 0) ||
            (r.height !== undefined && r.height <= 0) ||
            r.bottom <= r.top) continue;
        lines.push(r);
      }
    }
    return lines;
  }

  function clipTarget(el) {
    if (!el) return null;
    if (el.querySelector) {
      var copy = el.querySelector(".scroll-copy");
      if (copy) return copy;
    }
    if (el.matches && el.matches(".waterfall__reason, .decoder__empty")) return el;
    return null;
  }

  function visualRows(lines) {
    var rows = [];
    for (var i = 0; i < lines.length; i++) {
      var r = lines[i], row = null;
      for (var j = 0; j < rows.length; j++) {
        if (Math.abs(rows[j].top - r.top) < 2) {
          row = rows[j];
          break;
        }
      }
      if (!row) {
        rows.push({ top: r.top, bottom: r.bottom });
      } else {
        if (r.top < row.top) row.top = r.top;
        if (r.bottom > row.bottom) row.bottom = r.bottom;
      }
    }
    rows.sort(function (a, b) { return a.top - b.top; });
    return rows;
  }

  function contentScrollHeight(el) {
    var raw = el.scrollHeight || 0;
    if (!el.getBoundingClientRect) return raw;
    var copy = clipTarget(el);
    if (!copy) return raw;
    var lines = copyLines(copy);
    if (!lines.length) return raw;
    var bandRect = el.getBoundingClientRect();
    var topEdge = bandRect.top + (el.clientTop || 0);
    var view = el.clientHeight || 0;
    var bottomEdge = topEdge + view;
    var maxBottom = -Infinity;
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].bottom > maxBottom) maxBottom = lines[i].bottom;
    }
    var scrollTop = el.scrollTop || 0;
    var textHeight = maxBottom - topEdge + scrollTop;
    if (maxBottom > bottomEdge + 0.5) {
      return Math.min(raw, Math.max(textHeight, scrollTop + view + 2.5));
    }
    if (scrollTop >= 2.1 && raw - view > 2) {
      return Math.min(raw, Math.max(textHeight, view + 2.1));
    }
    return Math.min(raw, textHeight);
  }

  function panelRegions(panel) {
    if (!panel || typeof panel.querySelectorAll !== "function") return [];
    var nodes = [panel].concat(Array.prototype.slice.call(panel.querySelectorAll("*")));
    var entries = [];
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (!isScrollableOverflow(el)) continue;
      var visible = isVisible(el);
      entries.push({
        el: el,
        state: {
          scrollTop: el.scrollTop || 0,
          clientHeight: el.clientHeight || 0,
          scrollHeight: visible ? contentScrollHeight(el) : (el.scrollHeight || 0),
          lineHeight: bandLineHeight(el),
          visible: visible
        }
      });
    }
    return entries;
  }

  function setToggle(el, attr, on) {
    if (!el || typeof el.toggleAttribute !== "function") return;
    if (typeof el.hasAttribute === "function" && el.hasAttribute(attr) === !!on) return;
    el.toggleAttribute(attr, !!on);
  }

  var lastClip = typeof WeakMap !== "undefined" ? new WeakMap() : null;

  // Clip at the boundary of any line that crosses the top or bottom edge. The inner copy keeps its
  // layout and scroll range, so every visible line reads whole across every page tap.
  function trimPartialLine(band, copy) {
    var clip = "";
    if (band.clientHeight > 0 && document.createTreeWalker && document.createRange) {
      var bandRect = band.getBoundingClientRect();
      var topEdge = bandRect.top + (band.clientTop || 0);
      var bottomEdge = topEdge + band.clientHeight;
      var topCutoff = topEdge;
      var bottomCutoff = bottomEdge;
      var rows = visualRows(copyLines(copy));
      for (var i = 0; i < rows.length; i++) {
        var row = rows[i];
        if (row.top < topEdge - 0.5 && row.bottom > topEdge) {
          topCutoff = Math.max(topCutoff, row.bottom);
        }
        if (row.top < bottomEdge && row.bottom > bottomEdge + 0.5) {
          bottomCutoff = Math.min(bottomCutoff, row.top);
        }
      }
      if (topCutoff > topEdge || bottomCutoff < bottomEdge) {
        var copyRect = copy.getBoundingClientRect();
        var clipTop = topCutoff > topEdge ? Math.max(0, topCutoff - copyRect.top) : 0;
        var clipBottom = bottomCutoff < bottomEdge ? Math.max(0, copyRect.bottom - bottomCutoff) : 0;
        clip = "inset(" + (clipTop > 0 ? clipTop + "px" : "0") + " 0 " +
          (clipBottom > 0 ? clipBottom + "px" : "0") + " 0)";
      }
    }
    if (!copy.style) return;
    if (lastClip) {
      if (lastClip.get(copy) === clip && (clip === "" ? !copy.style.clipPath : !!copy.style.clipPath)) {
        return;
      }
      lastClip.set(copy, clip);
    }
    if (copy.style.clipPath !== clip) copy.style.clipPath = clip;
  }

  function trimRegion(el) {
    var copy = clipTarget(el);
    if (copy) trimPartialLine(el, copy);
  }

  function scrollByWholeLines(target, direction, dy, lineHeight) {
    var copy = clipTarget(target);
    if (!copy || copy !== target || !target.getBoundingClientRect) {
      if (target && target.scrollBy) target.scrollBy(0, dy);
      return;
    }
    var view = target.clientHeight || 0;
    var maxScroll = Math.max(0, (target.scrollHeight || 0) - view);
    var curTop = target.scrollTop || 0;
    var bandRect = target.getBoundingClientRect();
    var topEdge = bandRect.top + (target.clientTop || 0);
    var rows = visualRows(copyLines(copy));
    var firstWhole = -1;
    for (var i = 0; i < rows.length; i++) {
      var top = rows[i].top - topEdge + curTop;
      var bottom = rows[i].bottom - topEdge + curTop;
      rows[i] = { top: top, bottom: bottom };
      if (firstWhole < 0 && top >= curTop - 0.5 && bottom <= curTop + view + 0.5) {
        firstWhole = i;
      }
    }
    if (firstWhole >= 0 && rows.length) {
      var lh = lineHeight > 0 ? lineHeight : bandLineHeight(target);
      var stepLines = Math.max(1, Math.floor(view / lh) - 1);
      if (direction === "down") {
        var nextIdx = Math.min(rows.length - 1, firstWhole + stepLines);
        var nextTop = Math.min(maxScroll, Math.floor(rows[nextIdx].top));
        if (nextTop > curTop + 0.5) {
          target.scrollTop = nextTop;
          return;
        }
      } else if (direction === "up") {
        var prevIdx = Math.max(0, firstWhole - stepLines);
        var prevTop = prevIdx === 0 ? 0 : Math.floor(rows[prevIdx].top);
        if (prevTop < curTop - 0.5) {
          target.scrollTop = prevTop;
          return;
        }
      }
    }
    if (target.scrollBy) target.scrollBy(0, dy);
  }

  // A tile grid scrolls on its own; bring the current unit or lesson into view when the page opens.
  var tileGrid = document.querySelector && document.querySelector(".tiles");
  var activeTile = tileGrid && tileGrid.querySelector(".tile--active");
  if (activeTile) activeTile.scrollIntoView({ block: "center", inline: "nearest" });

  // Scroll-frame cues and whole-line clipping only; lesson page keys are owned by each .stage-panel.
  document.querySelectorAll(".scroll-frame").forEach(function (frame) {
    var band = frame && frame.firstElementChild;
    if (!band) return;
    var copy = band.querySelector ? band.querySelector(".scroll-copy") : null;
    function refresh() {
      var room = band.scrollHeight - band.clientHeight;
      var tolerance = copy ? 0.5 : 2;
      var scrollable = band.clientHeight > 0 && room > tolerance;
      var more = scrollable && room - band.scrollTop > tolerance;
      setToggle(frame, "data-scrollable", scrollable);
      setToggle(frame, "data-more-below", more);
      if (copy) trimPartialLine(band, copy);
    }
    if (band.addEventListener) band.addEventListener("scroll", refresh, { passive: true });
    if (typeof ResizeObserver !== "undefined") {
      var observer = new ResizeObserver(refresh);
      observer.observe(band);
      if (copy) observer.observe(copy);
    }
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(refresh);
    refresh();
  });

  // One owner per lesson .stage-panel for its ▲/▼ page keys across every overflowing region.
  var wiredPanels = typeof WeakSet !== "undefined" ? new WeakSet() : null;
  var wiredPanelList = wiredPanels ? null : [];

  function wirePanel(panel) {
    if (!panel || typeof panel.querySelector !== "function" ||
        typeof panel.querySelectorAll !== "function") return;
    if (panel.matches && !panel.matches(".stage-panel")) return;
    if (wiredPanels) {
      if (wiredPanels.has(panel)) return;
      wiredPanels.add(panel);
    } else {
      if (wiredPanelList.indexOf(panel) >= 0) return;
      wiredPanelList.push(panel);
    }
    var upKey = panel.querySelector('[data-page-key="up"]');
    var downKey = panel.querySelector('[data-page-key="down"]');
    if (!upKey && !downKey) return;

    var watchedScroll = typeof WeakSet !== "undefined" ? new WeakSet() : null;
    var watchedList = watchedScroll ? null : [];
    var resizeObserver = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(refreshKeys)
      : null;

    function watchElement(el) {
      if (!el) return;
      if (watchedScroll) {
        if (watchedScroll.has(el)) return;
        watchedScroll.add(el);
      } else {
        if (watchedList.indexOf(el) >= 0) return;
        watchedList.push(el);
      }
      if (el.addEventListener) el.addEventListener("scroll", refreshKeys, { passive: true });
      if (resizeObserver) resizeObserver.observe(el);
    }

    function syncKey(key, hidden, disabled) {
      if (!key) return;
      if (key.hidden !== hidden) key.hidden = hidden;
      if (key.disabled !== disabled) key.disabled = disabled;
    }

    var mutObserver = null;

    function refreshKeys() {
      var entries = panelRegions(panel);
      var states = [];
      for (var i = 0; i < entries.length; i++) {
        watchElement(entries[i].el);
        if (entries[i].state.visible) trimRegion(entries[i].el);
        states.push(entries[i].state);
      }
      var state = panelScrollState(states);
      syncKey(upKey, !state.shown, state.upDisabled);
      syncKey(downKey, !state.shown, state.downDisabled);
      if (mutObserver && mutObserver.takeRecords) mutObserver.takeRecords();
    }

    function page(direction) {
      var entries = panelRegions(panel);
      var states = entries.map(function (e) { return e.state; });
      var step = nextScrollStep(states, direction);
      if (!step) return;
      var target = entries[step.index].el;
      scrollByWholeLines(target, direction, step.dy, entries[step.index].state.lineHeight);
      trimRegion(target);
      refreshKeys();
    }

    if (upKey && upKey.addEventListener) {
      upKey.addEventListener("click", function () { page("up"); });
    }
    if (downKey && downKey.addEventListener) {
      downKey.addEventListener("click", function () { page("down"); });
    }
    if (resizeObserver) resizeObserver.observe(panel);
    if (typeof MutationObserver !== "undefined") {
      mutObserver = new MutationObserver(function (records) {
        var relevant = false;
        for (var i = 0; i < records.length; i++) {
          var rec = records[i];
          if (rec.type === "attributes" && (rec.target === upKey || rec.target === downKey)) {
            continue;
          }
          relevant = true;
          break;
        }
        if (relevant) refreshKeys();
      });
      mutObserver.observe(panel, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ["hidden", "class", "style"]
      });
    }
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(refreshKeys);
    refreshKeys();
  }

  document.querySelectorAll(".stage-panel").forEach(wirePanel);

  var stageHost = document.querySelector && document.querySelector(".stage");
  if (stageHost && typeof MutationObserver !== "undefined") {
    var stageObserver = new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var added = records[i].addedNodes || [];
        for (var j = 0; j < added.length; j++) {
          wirePanel(added[j]);
        }
      }
    });
    stageObserver.observe(stageHost, { childList: true });
  }

  function keyDirection(key, shiftKey) {
    if (key === "ArrowUp" || key === "PageUp" || key === "Home") return "up";
    if (key === "ArrowDown" || key === "PageDown" || key === "End") return "down";
    if (key === " ") return shiftKey ? "up" : "down";
    return null;
  }

  // The one visible, actually-overflowing scroll region in play on this screen.
  function region(direction) {
    var panel = document.querySelector && document.querySelector(".stage-panel:not([hidden])");
    if (panel && typeof panel.querySelectorAll === "function") {
      var entries = panelRegions(panel);
      var states = entries.map(function (e) { return e.state; });
      var step = nextScrollStep(states, direction || "down");
      if (step) return entries[step.index].el;
      return null;
    }
    if (!document.querySelector) return null;
    var exam = document.querySelector(".exam__body");
    if (exam && exam.scrollHeight - exam.clientHeight > 2) return exam;
    var tiles = document.querySelector(".tiles");
    if (tiles && tiles.scrollHeight - tiles.clientHeight > 2) return tiles;
    var picker = document.querySelector(".rack__picker");
    if (picker && picker.scrollHeight - picker.clientHeight > 2) return picker;
    var bandmap = document.querySelector(".bandmap__entries");
    if (bandmap && bandmap.scrollHeight - bandmap.clientHeight > 2) return bandmap;
    var field = document.querySelector(".field__entries");
    if (field && field.scrollHeight - field.clientHeight > 2) return field;
    var result = document.querySelector(".solo-result__reading");
    if (result && result.scrollHeight - result.clientHeight > 2) return result;
    return null;
  }

  document.addEventListener("keydown", function (ev) {
    var ae = document.activeElement;
    // Let the tap chips (a lesson's prediction, an exam's choice) keep arrow selection, and a
    // focused button keep Space, when focused.
    var chip = ae && (ae.name === "prediction" || ae.name === "choice");
    if (chip && (ev.key === "ArrowUp" || ev.key === "ArrowDown")) return;
    if (ev.key === " " && ae && /^(BUTTON|A|INPUT)$/.test(ae.tagName)) return;
    if (!scrollAction(ev.key, ev.shiftKey, 0)) return;   // not one of our keys
    var band = region(keyDirection(ev.key, ev.shiftKey));
    if (!band) return;
    var act = scrollAction(ev.key, ev.shiftKey, band.clientHeight, bandLineHeight(band));
    if (act.to === "top") band.scrollTo(0, 0);
    else if (act.to === "bottom") band.scrollTo(0, band.scrollHeight);
    else band.scrollBy(0, act.dy);
    trimRegion(band);
    ev.preventDefault();
  });
})();
