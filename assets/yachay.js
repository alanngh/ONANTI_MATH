/* ==================================================================
   YACHAY MATH — shared simulator behaviour
   ------------------------------------------------------------------
   Load after the page markup:
     <script src="../assets/yachay.js"></script>

   Provides:
     YachayMath.theme()          current theme, "light" | "dark"
     YachayMath.toggleTheme()    flip + persist + notify
     YachayMath.onTheme(fn)      run fn on every theme change
     YachayMath.collection       { name, description, folder }
     YachayMath.format(v, sig)   4-significant-figure number with real minus
     YachayMath.canvas.chart(cv) DPR-aware canvas wrapper for chart pages

   The theme is applied before first paint by the inline snippet each page
   keeps in <head> (it must run before CSS paints). This file only handles
   the toggle, listeners and header text.
   ================================================================== */
(function (global) {
  "use strict";

  var THEME_KEY = "yachay-theme";
  var listeners = [];

  function readStored(key) {
    try { return global.localStorage.getItem(key); } catch (e) { return null; }
  }
  function writeStored(key, value) {
    try { global.localStorage.setItem(key, value); } catch (e) { /* private mode */ }
  }

  function rootAttr() {
    return document.documentElement.getAttribute("data-theme");
  }

  function systemTheme() {
    return global.matchMedia && global.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark" : "light";
  }

  function theme() {
    var attr = rootAttr();
    return attr === "dark" || attr === "light" ? attr : systemTheme();
  }

  function notify() {
    var value = theme();
    for (var i = 0; i < listeners.length; i++) {
      try { listeners[i](value); } catch (e) { /* a page callback must not break the others */ }
    }
  }

  function toggleTheme() {
    var next = theme() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    writeStored(THEME_KEY, next);
    notify();
    return next;
  }

  function onTheme(fn) {
    if (typeof fn === "function") listeners.push(fn);
  }

  /* ---------------- collection label ----------------
     The folder a page sits in selects its class. The display name and
     description come from ../collections.json (one file at the repo root)
     keyed by folder name, so a course is renamed in one place. A folder's
     own _collection.json still works when a class keeps its metadata with
     it; the root dictionary wins if both name the same folder. The folder
     name is the fallback, so a missing dictionary never breaks a page.   */
  function pageFolder() {
    var path = global.location.pathname.replace(/\/[^/]*$/, "");
    var parts = path.split("/").filter(Boolean);
    return parts.length ? decodeURIComponent(parts[parts.length - 1]) : "";
  }

  function rootUrl(file) {
    var folder = pageFolder();
    return folder && !/^[a-z]:$/i.test(folder) && folder !== "YACHAY_MATH"
      ? "../" + file
      : file;
  }

  function getJSON(url) {
    if (!global.fetch) return Promise.resolve(null);
    return fetch(url, { cache: "no-store" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .catch(function () { return null; });
  }

  function collection() {
    var folder = pageFolder();
    var result = { name: "Yachay Math", description: "Collection", folder: folder };

    if (!folder || /^[a-z]:$/i.test(folder) || folder === "YACHAY_MATH") {
      result.description = "Standalone simulator";
      return result;
    }
    result.name = folder;
    result.description = "Course collection";
    return result;
  }

  function applyMeta(nameEl, subEl, info, local, dictionary) {
    var entry = dictionary[info.folder];
    var meta = {};
    if (local && typeof local === "object") {
      meta.description = local.description;
      meta.title = local.title;
    }
    if (entry && typeof entry === "object") {
      if (entry.description !== undefined) meta.description = entry.description;
      if (entry.title !== undefined) meta.title = entry.title;
    }
    var title = typeof meta.title === "string" && meta.title.trim();
    var desc = typeof meta.description === "string" && meta.description.trim();
    if (title) {
      if (nameEl) nameEl.textContent = title;
      info.name = title;
    }
    if (desc) {
      if (subEl) subEl.textContent = desc;
      info.description = desc;
    }
    return info;
  }

  function bindCollection() {
    var nameEl = document.getElementById("collectionName");
    var subEl = document.getElementById("collectionSub");
    var info = collection();

    if (nameEl) nameEl.textContent = info.name;
    if (subEl) subEl.textContent = info.description;

    if (!info.folder || info.name === "Yachay Math") return info;

    /* assets/collections.js is generated from collections.json and works on
       file://; the JSON fetch covers a page that skipped the generated file. */
    if (global.YACHAY_COLLECTIONS) {
      return applyMeta(nameEl, subEl, info, null, global.YACHAY_COLLECTIONS);
    }
    if (!global.fetch) return info;

    Promise.all([
      getJSON(rootUrl("collections.json")),
      getJSON("_collection.json")
    ]).then(function (results) {
      applyMeta(nameEl, subEl, info, results[1], results[0] || {});
    });

    return info;
  }

  /* ---------------- number formatting ---------------- */
  var MINUS = "−"; /* real minus sign, never a hyphen */

  function format(value, sig) {
    sig = sig || 4;
    if (!Number.isFinite(value)) return "—";
    if (value === 0) return "0";
    var abs = Math.abs(value);
    if (abs >= 1e5 || abs < 1e-3) {
      return value.toExponential(Math.max(1, sig - 1))
        .replace("e+", "e").replace("e-", "e" + MINUS);
    }
    return String(Number(value.toPrecision(sig))).replace("-", MINUS);
  }

  /* ---------------- canvas helper ---------------- */
  function chartCanvas(canvas) {
    var ctx = canvas.getContext("2d");
    var chart = {
      canvas: canvas,
      ctx: ctx,
      w: 0, h: 0, dpr: 1,
      fit: function () {
        var box = canvas.parentElement.getBoundingClientRect();
        var dpr = Math.min(global.devicePixelRatio || 1, 2.5);
        var w = Math.max(120, Math.round(box.width));
        var h = Math.max(120, Math.round(box.height));
        if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
          canvas.width = Math.round(w * dpr);
          canvas.height = Math.round(h * dpr);
        }
        chart.w = w; chart.h = h; chart.dpr = dpr;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return chart;
      },
      clear: function () {
        ctx.setTransform(chart.dpr, 0, 0, chart.dpr, 0, 0);
        ctx.clearRect(0, 0, chart.w, chart.h);
      }
    };
    return chart;
  }

  /* ---------------- boot ---------------- */
  function boot() {
    var button = document.getElementById("themeBtn");
    if (button) {
      button.addEventListener("click", toggleTheme);
    }
    if (global.matchMedia) {
      var mq = global.matchMedia("(prefers-color-scheme: dark)");
      var handler = function () { notify(); };
      if (mq.addEventListener) mq.addEventListener("change", handler);
      else if (mq.addListener) mq.addListener(handler);
    }
    bindCollection();
  }

  global.YachayMath = {
    theme: theme,
    toggleTheme: toggleTheme,
    onTheme: onTheme,
    collection: bindCollection,
    format: format,
    canvas: { chart: chartCanvas, lab: chartCanvas }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})(window);
