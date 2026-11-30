/* Academic CV site: theme toggle, publication filter/search, BibTeX copy. */
(function () {
  "use strict";

  /* ---------- Colour theme ---------- */
  var root = document.documentElement;
  var toggle = document.getElementById("theme-toggle");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var next = root.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-bs-theme", next);
      try { localStorage.setItem("theme", next); } catch (e) {}
    });
  }

  /* ---------- Close the mobile menu after picking a section ---------- */
  var nav = document.getElementById("section-nav");
  if (nav && window.bootstrap) {
    nav.addEventListener("click", function (event) {
      if (event.target.closest(".nav-link") && nav.classList.contains("show")) {
        bootstrap.Collapse.getOrCreateInstance(nav).hide();
      }
    });
  }

  /* ---------- Publications: filter by type + search (per section) ---------- */
  Array.prototype.forEach.call(document.querySelectorAll(".pub-toolbar"), function (toolbar) {
    var section = toolbar.closest("section");
    var filters = Array.prototype.slice.call(section.querySelectorAll(".pub-filter"));
    var search = section.querySelector(".pub-search-input");
    var status = section.querySelector(".pub-status");
    var empty = section.querySelector(".pub-empty");
    var pubs = Array.prototype.slice.call(section.querySelectorAll(".pub"));
    var years = Array.prototype.slice.call(section.querySelectorAll(".pub-year"));
    var activeType = "all";

    function apply() {
      var terms = (search ? search.value : "").toLowerCase().split(/\s+/).filter(Boolean);
      var shown = 0;
      pubs.forEach(function (pub) {
        var typeOk = activeType === "all" || pub.dataset.type === activeType;
        var text = pub.dataset.search;
        var textOk = terms.every(function (t) { return text.indexOf(t) !== -1; });
        pub.hidden = !(typeOk && textOk);
        if (!pub.hidden) shown++;
      });
      years.forEach(function (year) {
        var visible = year.querySelectorAll(".pub:not([hidden])").length;
        year.hidden = visible === 0;
        var count = year.querySelector(".pub-year-count");
        if (count) count.textContent = visible;
      });
      if (empty) empty.hidden = shown !== 0;
      if (status) {
        status.textContent = shown === pubs.length ? ""
          : "Showing " + shown + " of " + pubs.length + " publications";
      }
    }

    filters.forEach(function (button) {
      button.addEventListener("click", function () {
        activeType = button.dataset.filter;
        filters.forEach(function (b) {
          var on = b === button;
          b.classList.toggle("active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
        apply();
      });
    });
    if (search) search.addEventListener("input", apply);
  });

  /* ---------- Copy BibTeX ---------- */
  document.addEventListener("click", function (event) {
    var button = event.target.closest(".pub-copy");
    if (!button) return;
    var source = document.querySelector(button.dataset.copy);
    if (!source) return;
    var flash = function (label) {
      button.textContent = label;
      setTimeout(function () { button.textContent = "Copy"; }, 2000);
    };
    // Clipboard API unavailable (non-secure context) or refused: select the text for a manual copy.
    var selectText = function () {
      var range = document.createRange();
      range.selectNodeContents(source);
      var selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      flash("Press Ctrl+C");
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(source.textContent).then(function () { flash("Copied"); }, selectText);
    } else {
      selectText();
    }
  });
})();
