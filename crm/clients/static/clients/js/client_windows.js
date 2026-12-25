// claude — what the windows on the client pages need besides the common
// behaviour (static/js/dialog.js):
//   data-search-url      on a search field: rows of choices in [data-found-here] of its fieldset
//   data-suggest-url     the same before anything is typed, by what the form already holds
//   data-when="name:v"   a fieldset that counts only while that choice is picked
//   data-action          on a choice: the address the form goes to with it
//   data-nip-lookup      a button: company data by NIP from the VAT register
(function () {
  "use strict";
  var LONG = 8;  // as many rows as the server gives at once

  // ---- choices that change the form ---------------------------------------
  function sync(form) {
    form.querySelectorAll("[data-when]").forEach(function (part) {
      var when = part.dataset.when.split(":"), on = new FormData(form).get(when[0]) === when[1];
      part.hidden = part.disabled = !on;
    });
    var picked = form.querySelector("input[data-action]");
    if (!picked) return;
    if (!form.dataset.usual) form.dataset.usual = form.action;
    form.action = picked.checked ? picked.dataset.action : form.dataset.usual;
  }
  document.addEventListener("change", function (e) {
    var form = e.target.form;
    if (e.target.type !== "radio" || !form || !form.closest("dialog.z-dialog")) return;
    sync(form);
    if (e.target.name === "request") {
      var id = e.target.value.split(":");
      form.elements.req_type.value = id[1] ? id[0] : "";
      form.elements.req_pk.value = id[1] || "";
    }
    if (e.target.name === "kind") forget(form);  // a company can take a request only
  });
  // the browser may bring back a choice made before "back" or a reload
  addEventListener("pageshow", function () { document.querySelectorAll("dialog.z-dialog form").forEach(sync); });
  document.addEventListener("reset", function (e) {
    var form = e.target;
    setTimeout(function () { sync(form); forget(form); });
  });

  // ---- search ----------------------------------------------------------------
  function forget(form) {
    form.querySelectorAll("[data-search-url]").forEach(function (search) {
      search.zAsked = (search.zAsked || 0) + 1;
      search.zLoaded = false;
      if (search.zHint) found(search).innerHTML = search.zHint;  // our own words from the page
      if (search.dataset.suggestUrl && search.getClientRects().length) load(search);
    });
    if (form.elements.req_pk) form.elements.req_pk.value = form.elements.req_type.value = "";
    var none = form.querySelector("[name=request][value='']");
    if (none) none.checked = true;
  }
  function found(search) { return search.closest("fieldset").querySelector("[data-found-here]"); }

  function row(item, list) {
    var label = document.createElement("label"), input = document.createElement("input");
    var text = document.createElement("span"), about = document.createElement("small");
    label.className = "z-row";
    input.type = "radio";
    input.name = list.dataset.name;
    input.value = item.type ? item.type + ":" + item.pk : item.id;
    text.textContent = item.type ? list.dataset[item.type] + " #" + item.pk + " " + item.label : item.name;
    about.textContent = [item.match, item.company, item.nip && "NIP " + item.nip, item.email, item.phone].filter(Boolean).join(" · ");
    if (about.textContent) text.append(about);
    label.append(input, text);
    return label;
  }
  function line(text) {
    var p = document.createElement("p");
    p.className = "z-row";
    p.textContent = text;
    return p;
  }

  function load(search) {
    var form = search.form, list = found(search), q = search.value.trim(), url = search.dataset.searchUrl;
    var data = new FormData(form), mine = search.zAsked = (search.zAsked || 0) + 1, asked = { q: q };
    if (data.get("kind")) asked.kind = data.get("kind");
    if (!q && search.dataset.suggestUrl) {
      url = search.dataset.suggestUrl;
      ["phone", "email", "nip"].forEach(function (name) { asked[name] = data.get(name) || ""; });
      asked.name = data.get("name") || [data.get("first_name"), data.get("last_name")].filter(Boolean).join(" ");
    }
    search.zHint = search.zHint || list.innerHTML;
    search.zLoaded = true;
    fetch(url + "?" + new URLSearchParams(asked), { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (mine !== search.zAsked) return;  // an answer to what was typed before
        var items = d.results || (d.suggested || []).concat(d.recent || []);
        list.replaceChildren.apply(list, items.map(function (item) { return row(item, list); }));
        if (!items.length) list.append(line(list.dataset.nobody));
        else if (d.results && items.length >= LONG) list.append(line(list.dataset.more));
        list.scrollTop = 0;
        var more = search.closest("details");
        if (more && !q) more.scrollIntoView({ block: "nearest" });
      })
      .catch(function () {
        if (mine !== search.zAsked) return;
        var d = search.closest("dialog");
        search.zLoaded = false;
        zDialog.say(d, d.dataset.offline);
      });
  }
  document.addEventListener("focusin", function (e) {
    if (e.target.matches("dialog [data-search-url]") && !e.target.zLoaded) load(e.target);
  });
  document.addEventListener("toggle", function (e) {
    var search = e.target.matches("dialog details[open]") && e.target.querySelector("[data-suggest-url]");
    if (search) load(search);
  }, true);
  document.addEventListener("input", function (e) {
    var search = e.target;
    if (!search.matches("dialog [data-search-url]")) return;
    clearTimeout(search.zTimer);
    search.zTimer = setTimeout(function () { load(search); }, 200);
  });

  // ---- company data by NIP ------------------------------------------------------
  function lookup(button) {
    var form = button.form, field = form.elements.nip, note = form.querySelector("[data-nip-note]");
    if (button.disabled) return;
    button.disabled = true;
    function tell(text, wrong) {
      button.disabled = false;
      note.textContent = text;
      note.className = wrong ? "z-error" : "z-hint";
    }
    fetch(button.dataset.nipLookup + "?nip=" + encodeURIComponent(field.value), { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { tell(d.error, true); return; }
        ["nip", "name", "regon"].forEach(function (name) { if (d[name]) form.elements[name].value = d[name]; });
        // the address only where nothing is written yet
        ["street", "post_code", "city", "country"].forEach(function (name) {
          var i = form.elements[name];
          if (i && !i.value && d[name]) i.value = d[name];
        });
        tell([d.name, d.address, d.status_vat && "VAT: " + d.status_vat].filter(Boolean).join(" · "));
      })
      .catch(function () { tell(form.closest("dialog").dataset.offline, true); });
  }
  document.addEventListener("click", function (e) {
    var button = e.target.closest("[data-nip-lookup]");
    if (button) lookup(button);
  });

  // Enter in a search picks the first row, in the NIP asks the register; neither sends the form
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || !e.target.matches("dialog input")) return;
    if (e.target.matches("[data-search-url]")) {
      e.preventDefault();
      var first = found(e.target).querySelector("input");
      if (first) first.click(), first.focus();
    } else if (e.target.name === "nip") {
      var button = e.target.form.querySelector("[data-nip-lookup]");
      if (button) { e.preventDefault(); lookup(button); }
    }
  });
})();
