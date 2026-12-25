// claude — the dashboard and the day page. Everything here is already on the
// page and works by links and forms; the script fits the columns to the screen,
// switches the charts and the months in place and helps in the windows.
(function () {
  "use strict";
  var stage = document.querySelector(".db-stage");
  if (!stage) return;
  function $(s, from) { return (from || document).querySelector(s); }
  function $$(s, from) { return Array.from((from || document).querySelectorAll(s)); }
  function remember(name, value) { document.cookie = name + "=" + value + ";path=/;max-age=31536000;samesite=lax"; }

  // ---- as many rows as fit the screen; the rest is on the day page ----------------
  var columns = $(".db-columns");
  function show(most) {
    var used = 1;
    $$(".db-todo", columns).forEach(function (table) {
      var rows = $$("tbody tr", table), count = $("[data-count]", table.closest(".z-card"));
      rows.forEach(function (r, i) { r.hidden = i >= most; });
      var shown = Math.min(rows.length, most), total = +count.dataset.total;
      count.textContent = shown === total ? total : shown + " " + count.dataset.of + " " + total;
      used = Math.max(used, shown);
    });
    columns.style.setProperty("--rows", used);
  }
  function fit() {
    if (!columns) return;
    stage.style.minHeight = "";
    var wide = innerWidth > 1240, height = innerHeight - 16;
    if (!wide) { show(2); return; }
    for (var most = 6; most > 0; most--) {
      show(most);
      if (stage.getBoundingClientRect().bottom + scrollY <= height) break;
    }
    fill();
  }
  function fill() {
    if (!stage.matches(".db-stage--desk") || innerWidth <= 1240) return;
    stage.style.minHeight = Math.max(0, Math.floor(innerHeight - 17 - stage.getBoundingClientRect().top - scrollY)) + "px";
  }

  // ---- charts ------------------------------------------------------------------------
  var FIRST = innerWidth >= 1700 ? 10 : 7, from = 0;
  function people() {
    var list = $(".db-people"), button = $("[data-people]");
    if (!list || !button) return;
    FIRST = innerWidth >= 1700 ? 10 : 7;
    var rows = $$("li", list);
    if (from >= rows.length) from = 0;
    rows.forEach(function (r, i) { r.hidden = i < from || i >= from + FIRST; });
    list.style.setProperty("--shown", Math.min(rows.length - from, FIRST) || 1);
    var left = rows.length - from - FIRST;
    button.hidden = rows.length <= FIRST;
    button.textContent = left > 0 ? button.dataset.next + " " + left : button.dataset.first;
  }
  function chart(key, focus) {
    $$("[data-chart]").forEach(function (t) {
      var on = t.dataset.chart === key;
      t.setAttribute("aria-selected", on);
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
      $("#db-chart-" + t.dataset.chart).hidden = !on;
      $("[data-list-of=" + t.dataset.chart + "]").hidden = !on;
    });
    remember("zt_chart", key);
    if (innerWidth > 1240 && stage.getBoundingClientRect().bottom + scrollY > innerHeight - 16) fit();
  }
  stage.addEventListener("click", function (e) {
    var tab = e.target.closest("[data-chart]");
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (tab) { e.preventDefault(); chart(tab.dataset.chart, true); }
    if (e.target.closest("[data-people]")) { from += FIRST; people(); }
    var arrow = e.target.closest("[data-to]");
    if (arrow) { e.preventDefault(); month(arrow.dataset.to, arrow); }
  });
  stage.addEventListener("keydown", function (e) {
    var tab = e.target.closest("[data-chart]"), step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!tab) return;
    if (e.key === " ") { e.preventDefault(); tab.click(); }
    if (!step) return;
    e.preventDefault();
    var all = $$("[data-chart]");
    chart(all[(all.indexOf(tab) + step + all.length) % all.length].dataset.chart, true);
  });
  // what opens, by the pointer or the focus
  var tip = document.createElement("div");
  tip.className = "db-tip"; tip.hidden = true; tip.setAttribute("aria-hidden", "true");
  stage.append(tip);
  function hint(e) {
    var a = e.target.closest("[data-tip]");
    tip.hidden = !a;
    if (!a) return;
    tip.textContent = a.dataset.tip;
    var box = a.getBoundingClientRect(), own = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(innerWidth - own.width - 8, box.left + box.width / 2 - own.width / 2)) + "px";
    tip.style.top = (box.top > own.height + 8 ? box.top - own.height - 6 : box.bottom + 6) + "px";
  }
  function noHint() { tip.hidden = true; }
  stage.addEventListener("mouseover", hint);
  stage.addEventListener("mouseleave", noHint);
  stage.addEventListener("focusin", hint);
  stage.addEventListener("focusout", noHint);
  addEventListener("scroll", noHint, true);

  // ---- the month -----------------------------------------------------------------------
  var asked = 0;
  function month(key, link) {
    var card = $(".db-month"), mine = ++asked, day = card.dataset.day;
    var forward = link && link.matches(":last-child");
    fetch(card.dataset.url + "?month=" + key + (day ? "&day=" + day : ""))
      .then(function (r) { if (!r.ok || r.redirected) throw r; return r.text(); })
      .then(function (html) {
        if (mine !== asked) return;
        var fresh = new DOMParser().parseFromString(html, "text/html").querySelector(".db-month");
        card.replaceWith(fresh);
        fill();
        var focus = link ? $$("[data-to]", fresh)[forward ? $$("[data-to]", fresh).length - 1 : 0] : $("[data-entries]", fresh);
        if (focus) focus.focus();
      })
      .catch(function () { if (link) location.assign(link.href); else location.reload(); });
  }
  stage.addEventListener("change", function (e) {
    if (!e.target.matches("[data-entries]")) return;
    remember("zt_entries", e.target.checked ? "1" : "0");
    month($(".db-month").dataset.month);
  });

  // ---- windows -----------------------------------------------------------------------------
  stage.addEventListener("click", function (e) {
    var b = e.target.closest("[data-in-days]");
    if (!b) return;
    var field = $("#db-move-when"), clock = (field.value || "T09:00").slice(-5), day = new Date();
    day.setDate(day.getDate() + +b.dataset.inDays);
    function two(n) { return ("0" + n).slice(-2); }
    field.value = day.getFullYear() + "-" + two(day.getMonth() + 1) + "-" + two(day.getDate()) + "T" + clock;
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });

  var part = $("[data-requests]");
  if (part) {
    var search = $("[type=search]", part), place = $("[data-found]", part), none = $("[data-no-request]", part), timer, turn = 0;
    var form = search.form;
    var load = function () {
      var mine = ++turn;
      fetch(part.dataset.requests + "?q=" + encodeURIComponent(search.value.trim()))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (mine !== turn) return;
          var picked = $("input:checked", place);
          place.textContent = "";
          d.requests.forEach(function (r) {
            var row = document.createElement("label"), input = document.createElement("input"), text = document.createElement("span"), code = document.createElement("small");
            row.className = "z-row";
            input.type = "radio"; input.name = "request"; input.value = r.id;
            input.checked = !!picked && picked.value === String(r.id);
            text.textContent = r.name; code.textContent = r.code;
            text.append(code); row.append(input, text); place.append(row);
          });
          if (d.requests.length) return;
          var empty = document.createElement("p");
          empty.className = "z-row"; empty.textContent = part.dataset.none;
          place.append(empty);
        })
        .catch(function () { if (mine === turn) zDialog.say(form.closest("dialog"), form.closest("dialog").dataset.offline); });
    };
    // a reminder is always about a request, a task may be about none
    var kind = function () {
      var task = new FormData(form).get("kind") === "task", radio = none && $("input", none);
      if (!none) return;
      none.hidden = !task;
      if (!task) radio.checked = false;
      else if (!$("input:checked", part)) radio.checked = true;
    };
    search.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(load, 200); });
    form.addEventListener("change", function (e) { if (e.target.name === "kind") kind(); });
    form.addEventListener("reset", function () { setTimeout(function () { kind(); load(); }); });
    document.addEventListener("click", function (e) { if (e.target.closest("[data-open=db-add]") && !place.children.length) load(); });
    kind();
  }

  people();
  fit();
  if (document.fonts) document.fonts.ready.then(fit);
  var later;
  addEventListener("resize", function () { clearTimeout(later); later = setTimeout(function () { people(); fit(); }, 120); });
})();
