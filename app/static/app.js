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

    function choose(opt) {
      hidden.value = opt.getAttribute("data-value");
      input.value = opt.getAttribute("data-label") || opt.textContent.trim();
      close();
    }

    input.addEventListener("focus", function () { filter(); open(); });
    input.addEventListener("input", function () { hidden.value = ""; filter(); open(); });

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

    var form = combo.closest("form");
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

  function init(root) {
    root.querySelectorAll("[data-combo]").forEach(initCombo);
    root.querySelectorAll("form[data-rescale]").forEach(initRescale);
  }

  document.addEventListener("DOMContentLoaded", function () { init(document); });
  document.addEventListener("htmx:load", function (e) { init(e.target); });
})();
