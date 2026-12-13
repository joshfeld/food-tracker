/* Food Tracker — small progressive-enhancement helpers. Loaded on every page. */
(function () {
  "use strict";

  /* ---------- Searchable food/recipe picker ([data-combo]) ---------- */
  function initCombo(combo) {
    if (combo.dataset.ready) return;
    combo.dataset.ready = "1";

    var hidden = combo.querySelector('input[type="hidden"]');
    var input = combo.querySelector(".combo-input");
    var list = combo.querySelector(".combo-list");
    var empty = combo.querySelector(".combo-empty");
    var opts = Array.prototype.slice.call(combo.querySelectorAll(".combo-opt"));
    var heads = Array.prototype.slice.call(combo.querySelectorAll(".combo-head"));
    var active = -1;

    function open() { list.hidden = false; input.setAttribute("aria-expanded", "true"); }
    function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); setActive(-1); }
    function visibleOpts() { return opts.filter(function (o) { return !o.hidden; }); }

    function setActive(i) {
      var vis = visibleOpts();
      opts.forEach(function (o) { o.classList.remove("active"); });
      active = i;
      if (i >= 0 && i < vis.length) {
        vis[i].classList.add("active");
        vis[i].scrollIntoView({ block: "nearest" });
      }
    }

    function filter() {
      var q = input.value.trim().toLowerCase();
      opts.forEach(function (o) {
        o.hidden = !!q && o.textContent.toLowerCase().indexOf(q) === -1;
      });
      // hide a group heading when none of its options are visible
      heads.forEach(function (head) {
        var anyVisible = false, node = head.nextElementSibling;
        while (node && !node.classList.contains("combo-head")) {
          if (node.classList.contains("combo-opt") && !node.hidden) anyVisible = true;
          node = node.nextElementSibling;
        }
        head.hidden = !anyVisible;
      });
      empty.hidden = visibleOpts().length > 0;
      setActive(-1);
    }

    // Recipe picks load "leave out" ingredient checkboxes into the form's [data-omit-slot]
    var form = combo.closest("form");
    var omitSlot = form ? form.querySelector("[data-omit-slot]") : null;
    function loadOmitFields(value) {
      if (!omitSlot) return;
      var m = /^r:(\d+)$/.exec(value || "");
      if (m && window.htmx) {
        window.htmx.ajax("GET", "/recipes/" + m[1] + "/omit-fields", { target: omitSlot, swap: "innerHTML" });
      } else {
        omitSlot.replaceChildren();
      }
    }

    function choose(opt) {
      var value = opt.getAttribute("data-value");
      var changed = value !== hidden.value;
      hidden.value = value;
      input.value = opt.getAttribute("data-label") || opt.textContent.trim();
      close();
      if (changed) loadOmitFields(value);
    }

    input.addEventListener("focus", function () { filter(); open(); });
    input.addEventListener("input", function () { hidden.value = ""; loadOmitFields(""); filter(); open(); });

    input.addEventListener("keydown", function (e) {
      var vis = visibleOpts();
      if (e.key === "ArrowDown") { e.preventDefault(); open(); setActive(Math.min(active + 1, vis.length - 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
      else if (e.key === "Enter") {
        if (!list.hidden && active >= 0 && active < vis.length) { e.preventDefault(); choose(vis[active]); }
        else if (!hidden.value) { e.preventDefault(); }
      } else if (e.key === "Escape") { close(); }
    });

    // mousedown (not click) so it fires before the input's blur
    list.addEventListener("mousedown", function (e) {
      var opt = e.target.closest(".combo-opt");
      if (opt) { e.preventDefault(); choose(opt); }
    });

    input.addEventListener("blur", function () { setTimeout(close, 100); });

    if (form) {
      form.addEventListener("submit", function (e) {
        if (!hidden.value) { e.preventDefault(); input.focus(); open(); }
      });
    }

    // Focus the search box when its "Add to …" disclosure opens
    var details = combo.closest("details");
    if (details) {
      details.addEventListener("toggle", function () {
        if (details.open) input.focus();
      });
    }
  }

  /* ---------- Rescale macros when serving grams change (form[data-rescale]) ---------- */
  function initRescale(form) {
    if (form.dataset.ready) return;
    form.dataset.ready = "1";

    var gramsInput = form.querySelector('input[name="serving_grams"]');
    if (!gramsInput) return;
    var macroFields = ["kcal_per_serving", "fat_per_serving", "carbs_per_serving", "protein_per_serving", "sugar_per_serving"];
    var prev = parseFloat(gramsInput.value);

    gramsInput.addEventListener("change", function () {
      var next = parseFloat(gramsInput.value);
      if (!isFinite(next) || next <= 0 || !isFinite(prev) || prev <= 0 || next === prev) {
        prev = next;
        return;
      }
      if (!confirm("Rescale all macros from a " + prev + " g serving to a " + next + " g serving?")) {
        prev = next;
        return;
      }
      var ratio = next / prev;
      macroFields.forEach(function (name) {
        var el = form.querySelector('input[name="' + name + '"]');
        if (!el) return;
        var v = parseFloat(el.value);
        if (isFinite(v)) el.value = (v * ratio).toFixed(1).replace(/\.0$/, "");
      });
      prev = next;
    });
  }

  /* ---------- Weight chart crosshair + tooltip ([data-chart]) ---------- */
  function initChart(fig) {
    if (fig.dataset.ready) return;
    fig.dataset.ready = "1";

    var svg = fig.querySelector("svg");
    var line = fig.querySelector(".chart-crosshair");
    var tip = fig.querySelector(".chart-tooltip");
    var dataEl = fig.querySelector("[data-chart-points]");
    var points = dataEl ? JSON.parse(dataEl.textContent) : [];
    if (!svg || !points.length) return;
    var viewW = svg.viewBox.baseVal.width;
    var current = -1;

    function nearest(x) {
      var best = 0, bestD = Infinity;
      for (var i = 0; i < points.length; i++) {
        var d = Math.abs(points[i].x - x);
        if (d < bestD) { bestD = d; best = i; }
      }
      return best;
    }

    function show(i) {
      current = i;
      var p = points[i];
      line.setAttribute("x1", p.x);
      line.setAttribute("x2", p.x);
      line.setAttribute("visibility", "visible");

      // Labels are data: build with textContent, never innerHTML
      tip.replaceChildren();
      var head = document.createElement("div");
      head.className = "tt-date";
      head.textContent = p.label;
      tip.appendChild(head);
      p.rows.forEach(function (r) {
        var row = document.createElement("div");
        row.className = "tt-row";
        var key = document.createElement("i");
        key.className = "tt-key tt-key--" + r.key;
        var val = document.createElement("strong");
        val.textContent = r.value;
        var name = document.createElement("span");
        name.textContent = r.name;
        row.append(key, val, name);
        tip.appendChild(row);
      });
      tip.hidden = false;

      var rect = svg.getBoundingClientRect();
      var px = p.x / viewW * rect.width;
      var left = px + 12;
      if (left + tip.offsetWidth > rect.width) left = px - 12 - tip.offsetWidth;
      tip.style.left = Math.max(0, left) + "px";
    }

    function hide() {
      current = -1;
      line.setAttribute("visibility", "hidden");
      tip.hidden = true;
    }

    svg.addEventListener("pointermove", function (e) {
      var rect = svg.getBoundingClientRect();
      show(nearest((e.clientX - rect.left) / rect.width * viewW));
    });
    svg.addEventListener("pointerleave", hide);
    svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      var start = current < 0 ? points.length - 1 : current;
      show(Math.min(points.length - 1, Math.max(0, start + (e.key === "ArrowRight" ? 1 : -1))));
    });
  }

  /* ---------- Plan form: unit labels + live pace check (form[data-plan-form]) ---------- */
  function initPlanForm(form) {
    if (form.dataset.ready) return;
    form.dataset.ready = "1";

    var KG_PER_LB = 0.45359237, CM_PER_IN = 2.54;
    var maxPct = parseFloat(form.dataset.maxWeeklyPct) || 1;
    var unitSel = form.querySelector('[name="unit"]');
    var out = form.querySelector("[data-plan-check]");
    var f = function (name) { return form.querySelector('[name="' + name + '"]'); };
    var unit = unitSel.value;

    // Switching units converts what's already typed
    unitSel.addEventListener("change", function () {
      var next = unitSel.value;
      if (next === unit) return;
      var wFactor = next === "kg" ? KG_PER_LB : 1 / KG_PER_LB;
      var hFactor = next === "kg" ? CM_PER_IN : 1 / CM_PER_IN;
      ["current_weight", "goal_weight"].forEach(function (n) {
        var v = parseFloat(f(n).value);
        if (isFinite(v)) f(n).value = (v * wFactor).toFixed(1);
      });
      var h = parseFloat(f("height").value);
      if (isFinite(h)) f("height").value = (h * hFactor).toFixed(1);
      if (form.dataset.currentWeight) form.dataset.currentWeight = (parseFloat(form.dataset.currentWeight) * wFactor).toFixed(1);
      form.querySelectorAll("[data-unit-weight]").forEach(function (el) { el.textContent = next; });
      form.querySelectorAll("[data-unit-height]").forEach(function (el) { el.textContent = next === "kg" ? "cm" : "in"; });
      unit = next;
      check();
    });

    function fmtDate(d) {
      return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
    }

    function check() {
      var w = parseFloat(f("current_weight").value) || parseFloat(form.dataset.currentWeight);
      var g = parseFloat(f("goal_weight").value);
      var date = f("goal_date").value ? new Date(f("goal_date").value + "T00:00:00") : null;
      var today = new Date(); today.setHours(0, 0, 0, 0);
      if (!isFinite(w) || !isFinite(g) || !date || g >= w || date <= today) { out.hidden = true; return; }

      var breaks = f("diet_breaks").checked;
      var every = parseInt(f("diet_break_every_weeks").value, 10) || 3;
      var share = breaks ? every / (every + 1) : 1; // fraction of weeks in deficit
      var weeks = (date - today) / 864e5 / 7;
      var pct = (1 - Math.pow(g / w, 1 / Math.max(weeks * share, 1))) * 100;
      var perWeek = w * pct / 100;
      // Earliest finish at a given weekly pace, with breaks stretching the calendar
      function dateAt(p) {
        var deficitWeeks = Math.log(g / w) / Math.log(1 - p / 100);
        return new Date(today.getTime() + deficitWeeks / share * 7 * 864e5);
      }

      var text = "That's about " + perWeek.toFixed(1) + " " + unit + " (" + pct.toFixed(2) + "% of your weight) a week";
      if (breaks) text += " in dieting weeks";
      text += ". ";
      if (pct > maxPct) {
        text += "That's faster than the 1% a week that protects muscle, so the plan will cap your pace. At 1% you'd arrive around "
          + fmtDate(dateAt(maxPct)) + "; at 0.75%, around " + fmtDate(dateAt(0.75)) + ".";
      } else if (pct >= 0.5) {
        text += "A comfortable pace in the recommended 0.5–1% range.";
      } else {
        text += "A gentle pace; anything up to 1% a week is fine.";
      }
      out.textContent = text;
      out.classList.toggle("is-warn", pct > maxPct);
      out.hidden = false;
    }

    ["current_weight", "goal_weight", "goal_date", "diet_breaks", "diet_break_every_weeks"].forEach(function (n) {
      f(n).addEventListener("input", check);
      f(n).addEventListener("change", check);
    });
    check();
  }

  function init(root) {
    root.querySelectorAll("[data-combo]").forEach(initCombo);
    root.querySelectorAll("form[data-rescale]").forEach(initRescale);
    root.querySelectorAll("[data-chart]").forEach(initChart);
    root.querySelectorAll("form[data-plan-form]").forEach(initPlanForm);
  }

  document.addEventListener("DOMContentLoaded", function () { init(document); });
  document.addEventListener("htmx:load", function (e) { init(e.target); });
})();
