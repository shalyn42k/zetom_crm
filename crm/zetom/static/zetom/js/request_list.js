// claude — the list of requests: filters go by themselves, a press anywhere on
// a row opens the request, several requests go to the trash in one window
// (static/js/dialog.js). Without this file the links and the form still work.
(function () {
  "use strict";
  var page = document.querySelector(".rl"), tools = page.querySelector("[data-tools]");
  function all(selector) { return Array.from(page.querySelectorAll(selector)); }

  // the card leads back to the list as it was left
  try { sessionStorage.setItem("zetom-requests", location.pathname + location.search); } catch (e) { /* private mode */ }

  // empty fields stay out of the address
  tools.addEventListener("submit", function () {
    var empty = Array.from(tools.elements).filter(function (i) { return i.name && !i.value; });
    empty.forEach(function (i) { i.disabled = true; });
    setTimeout(function () { empty.forEach(function (i) { i.disabled = false; }); });
  });
  tools.addEventListener("change", function (e) { if (e.target.matches("select")) tools.requestSubmit(); });
  // the cross of the search field
  tools.addEventListener("search", function (e) { if (!e.target.value && e.target.defaultValue) tools.requestSubmit(); }, true);

  var select = page.querySelector("[data-select]"), bar = page.querySelector("[data-picked]"), picking = false;
  function picked() { return all(".rl-pick input:checked"); }
  function count() {
    var n = picked().length;
    bar.querySelector("[data-count]").textContent = n;
    bar.querySelector("[data-trash]").disabled = !n;
  }
  function pick(on) {
    picking = on;
    select.hidden = on;
    bar.hidden = !on;
    all(".rl-pick").forEach(function (label) { label.hidden = !on; label.firstElementChild.checked = false; });
    count();
  }
  if (select) {
    pick(false);
    select.addEventListener("click", function () { pick(true); bar.querySelector("[data-stop]").focus(); });
    bar.querySelector("[data-stop]").addEventListener("click", function () { pick(false); select.focus(); });
    bar.querySelector("[data-all]").addEventListener("click", function () {
      all(".rl-pick input").forEach(function (box) { box.checked = true; });
      count();
    });
    page.addEventListener("change", function (e) { if (e.target.closest(".rl-pick")) count(); });
    // before the window opens: what it is about
    bar.querySelector("[data-trash]").addEventListener("click", function () {
      var names = document.querySelector("#rl-trash [data-names]");
      names.replaceChildren.apply(names, picked().map(function (box) {
        var row = box.closest("tr"), line = document.createElement("li"), text = document.createElement("div"), code = document.createElement("small"), id = document.createElement("input");
        text.textContent = row.querySelector(".z-link").textContent;
        code.textContent = row.querySelector(".rl-num").textContent;
        id.type = "hidden"; id.name = "_selected_action"; id.value = box.value;
        text.append(code);
        line.append(text, id);
        return line;
      }));
    });
  }

  page.addEventListener("click", function (e) {
    var row = e.target.closest("[data-row]");
    if (!row || e.target.closest("a, label, button") || String(getSelection())) return;
    if (picking) row.querySelector(".rl-pick input").click();
    else if (e.ctrlKey || e.metaKey) open(row.querySelector(".z-link").href);
    else location.assign(row.querySelector(".z-link").href);
  });
})();
