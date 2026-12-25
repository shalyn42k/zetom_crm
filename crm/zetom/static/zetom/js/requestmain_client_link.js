// claude — the client base on the card of a request: search and link, create,
// edit. The windows are ordinary ones (_dialogs.html, dialog.js); here their
// forms are sent, and after success the page is loaded again with a message.
// Addresses and words come from data- attributes of #client-card.
(function () {
  "use strict";

  function getCsrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  function postJson(url, data) {
    var fd = new FormData();
    Object.keys(data || {}).forEach(function (k) { fd.append(k, data[k]); });
    fd.append("csrfmiddlewaretoken", getCsrf());
    return fetch(url, { method: "POST", body: fd });
  }

  // translated words come from data-t-* on #client-card (_client.html)
  function t(key, fallback) {
    var card = document.getElementById("client-card");
    return (card && card.dataset[key]) || fallback;
  }

  // claude — escapes quotes too: the result also goes inside attribute
  // values (value="…", href="…"), where textContent→innerHTML escaping
  // (only &, <, >) is not enough.
  var HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function escapeHtml(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (c) {
      return HTML_ESCAPES[c];
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var card = document.getElementById("client-card");
    if (!card) return;
    var linkDialog = document.getElementById("rm-link"), editDialog = document.getElementById("rm-edit");

    function address(kind, pk) { return card.dataset[kind + "Url"].replace("/0/", "/" + pk + "/"); }

    // the form of a window goes by fetch; a refusal leaves the window and the text
    function send(dialog, url, data) {
      zDialog.busy(dialog, true);
      postJson(url, data)
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.ok) { location.reload(); return; }
          zDialog.busy(dialog, false);
          zDialog.say(dialog, d.error || t("tError", "Error."));
        })
        .catch(function () { zDialog.busy(dialog, false); zDialog.say(dialog, t("tNoAnswer", "Error.")); });
    }

    // ---- link or create ------------------------------------------------------
    if (linkDialog) {
      var form = linkDialog.querySelector("form"), found = form.querySelector("[data-found-here]");
      var search = form.querySelector("[type=search]"), legend = form.querySelector("legend");
      var suggested = found.innerHTML, suggestedName = legend.textContent, timer, asked = 0;

      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var pk = form.querySelector("[name=client]:checked").value, company = pk.indexOf("company-") ? "" : pk.slice(8);
        if (company) pk = "new";
        send(linkDialog, pk === "new" ? card.dataset.createUrl : address("link", pk), company ? { company_id: company } : {});
      });

      var more = form.querySelector("[data-more]"), narrow = form.querySelector("[data-narrow]");
      var hint = document.getElementById("rm-link-hint"), hintText = hint.textContent, words = found.dataset;
      var people, companies, next, shown;

      var show = function (html, name) {
        found.innerHTML = html; legend.textContent = name; found.scrollTop = 0;
        more.hidden = narrow.hidden = true; hint.textContent = hintText;
      };
      var row = function (value, name, lines) {
        return '<label class="z-row"><input type="radio" name="client" value="' + escapeHtml(value) + '"><span>' + escapeHtml(name) +
          lines.filter(Boolean).map(function (l) { return "<small>" + escapeHtml(l) + "</small>"; }).join("") + "</span></label>";
      };
      var line = function (parts) { return parts.filter(Boolean).join(" · "); };
      var personRow = function (p, c) {
        if (shown[p.id]) return "";  // a person of two companies is one row
        shown[p.id] = true;
        return row(p.id, line([[p.first_name, p.last_name].filter(Boolean).join(" ") || p.email || p.phone, c && c.name]), [
          line([c && c.nip && "NIP " + c.nip, c && c.city, p.phone, p.email]),
          p.linked ? words.linked : p.requests
            ? words.requests.replace("{n}", p.requests).replace("{d}", p.last.split("-").reverse().join(".")) : words.noRequests
        ]);
      };
      var group = function (name, rows) { return rows ? '<p class="z-row">' + escapeHtml(name) + "</p>" + rows : ""; };

      // one page of answers; `offset` 0 starts the list anew
      function load(q, offset) {
        var mine = ++asked;
        fetch(search.dataset.searchUrl + "&q=" + encodeURIComponent(q) + "&offset=" + offset)
          .then(function (r) { if (!r.ok) throw r; return r.json(); })
          .then(function (d) {
            if (mine !== asked) return;  // an answer to what was typed before
            if (d.short) { show(suggested, suggestedName); hint.textContent = hint.dataset.short; return; }
            if (!offset) { people = companies = ""; shown = {}; }
            var picked = form.querySelector("[name=client]:checked"), top = found.scrollTop;
            d.companies.forEach(function (c) {
              c.people.forEach(function (p) { people += personRow(p, c); });
              if (!words.newHere) {
                if (!c.people.length) companies += '<p class="z-row">' + escapeHtml(c.name + ": " + words.noPeople) + "</p>";
              } else companies += row("company-" + c.id, c.name, [line([c.nip && "NIP " + c.nip, c.city]), words.newHere]);
            });
            d.people.forEach(function (p) { people += personRow(p); });
            show(group(words.people, people) + group(words.companies, companies) || '<p class="z-row">' + escapeHtml(words.nobody) + "</p>",
              legend.dataset.found.replace("{p}", d.found.people).replace("{c}", d.found.companies));
            next = offset + 20;
            more.hidden = !d.more;
            narrow.hidden = d.more || !d.capped;
            if (!offset) return;
            found.scrollTop = top;
            form.querySelectorAll("[name=client]").forEach(function (i) { if (picked && i.value === picked.value) i.checked = true; });
          })
          .catch(function () { if (mine === asked) zDialog.say(linkDialog, t("tNoAnswer", "Error.")); });
      }
      search.addEventListener("input", function () {
        clearTimeout(timer);
        asked++;
        var q = search.value.trim();
        if (!q) { show(suggested, suggestedName); return; }
        timer = setTimeout(function () { load(q, 0); }, 200);
      });
      more.addEventListener("click", function () { load(search.value.trim(), next); });
      // Enter in the search does not link: the first match is only picked
      search.addEventListener("keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        var first = found.querySelector("input");
        if (first) { first.checked = true; first.focus(); }
      });
    }

    // ---- edit ------------------------------------------------------------------
    if (!editDialog) return;
    card.addEventListener("click", function (e) {
      var edit = e.target.closest(".js-edit-client");
      if (!edit) return;
      var refused = function (d) { zDialog.open(editDialog); zDialog.say(editDialog, (d && d.error) || t("tError", "Error.")); };
      fetch(address("edit", edit.dataset.client))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d.ok) { refused(d); return; }
          editDialog.querySelectorAll(".z-field input").forEach(function (i) { i.value = d[i.name]; });
          var company = editDialog.querySelector("[data-company]");
          company.textContent = [d.company_name, d.company_nip && "NIP " + d.company_nip].filter(Boolean).join(" · ");
          company.parentElement.hidden = !company.textContent;
          editDialog.dataset.client = d.pk;
          zDialog.open(editDialog);
        })
        .catch(function () { refused(); });
    });
    editDialog.querySelector("form").addEventListener("submit", function (e) {
      e.preventDefault();
      var data = {};
      editDialog.querySelectorAll(".z-field input").forEach(function (i) { data[i.name] = i.value; });
      send(editDialog, address("save", editDialog.dataset.client), data);
    });
  });

  // ---- a document for the staff: its kind goes with the picked row ----------------
  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-pick-document]")) return;
    e.target.elements.kind.value = e.target.querySelector("[name=document_id]:checked").dataset.kind;
  });
})();
