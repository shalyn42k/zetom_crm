// claude — the linked clients of a request: link, create, edit, unlink by fetch,
// without a reload. The windows are ordinary ones (_dialogs.html, dialog.js);
// here their forms are caught and the answer is put on the card.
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

  // claude — translated UI strings come from data-t-* on #client-card
  // (rendered with {% trans %} in client_card.html); the English literal is
  // only a fallback for a card rendered without them.
  function t(key, fallback) {
    var card = document.getElementById("client-card");
    return (card && card.dataset[key]) || fallback;
  }

  function showStatus(el, msg, ok) {
    if (!el) return;
    el.textContent = msg;
    el.className = "rm-link-status " + (ok ? "ok" : "err");
    el.hidden = false;
    setTimeout(function () { el.hidden = true; }, 3000);
  }

  // claude — same markup as the server-rendered rows in client_card.html.
  function initials(label) {
    return (label || "").split(/\s+/).filter(Boolean).slice(0, 2)
      .map(function (w) { return w.charAt(0).toUpperCase(); }).join("");
  }

  function contactLine(email, phone) {
    return [email, phone].filter(Boolean).join(" \u00b7 ");
  }

  // claude — the server filled the request's empty "Client information"
  // fields from the linked client; mirror that in the open form (only where
  // the input is still empty, so nothing typed gets overwritten).
  function applyFilled(filled) {
    Object.keys(filled || {}).forEach(function (name) {
      var input = document.getElementById("id_" + name);
      if (input && !input.value) {
        input.value = filled[name];
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  }

  function buildLinkedRow(cl, card) {
    // claude — was a hard-coded "/admin/clients/client/…": a 404 whenever
    // ADMIN_URL is set to anything but the default (as it must be in prod).
    var clientUrl = card.dataset.clientChangeUrl.replace("/0/", "/" + cl.pk + "/");
    var row = document.createElement("div");
    row.className = "rm-linked-row";
    row.dataset.clientPk = cl.pk;
    row.innerHTML =
      '<span class="rm-linked-ava" aria-hidden="true">' + escapeHtml(initials(cl.label)) + "</span>" +
      '<div class="rm-linked-body">' +
        '<a class="rm-linked-name" href="' + escapeHtml(clientUrl) + '" target="_blank" rel="noopener">' + escapeHtml(cl.label) + "</a>" +
        '<div class="rm-linked-sub">' +
          '<span class="rm-linked-contact">' + escapeHtml(contactLine(cl.email, cl.phone)) + "</span>" +
          '<span class="rm-linked-nip mono">' + (cl.nip ? "NIP " + escapeHtml(cl.nip) : "") + "</span>" +
        "</div>" +
      "</div>" +
      '<div class="rm-linked-actions">' +
        ("canEdit" in card.dataset ? '<button type="button" class="rm-tbtn js-edit-client" data-client="' + escapeHtml(cl.pk) + '">' + escapeHtml(t("tEdit", "Edit")) + "</button>" : "") +
        '<button type="button" class="rm-tbtn rm-tbtn--danger js-unlink-client" data-client="' + escapeHtml(cl.pk) + '">' + escapeHtml(t("tUnlink", "Unlink")) + "</button>" +
      "</div>";
    return row;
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
    if (!card || !card.dataset.pk) return;
    var list = document.getElementById("rm-linked-list"), empty = document.getElementById("rm-linked-empty");
    var status = document.getElementById("rm-link-status");
    var linkDialog = document.getElementById("rm-link"), editDialog = document.getElementById("rm-edit");

    function address(kind, pk) { return card.dataset[kind + "Url"].replace("/0/", "/" + pk + "/"); }

    // the form of a window goes by fetch; a refusal leaves the window and the text
    function send(dialog, url, data, done) {
      zDialog.busy(dialog, true);
      postJson(url, data)
        .then(function (r) { return r.json(); })
        .then(function (d) {
          zDialog.busy(dialog, false);
          if (!d.ok) { zDialog.say(dialog, d.error || t("tError", "Error.")); return; }
          dialog.close();
          done(d);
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
        send(linkDialog, pk === "new" ? card.dataset.createUrl : address("link", pk), company ? { company_id: company } : {}, function (d) {
          applyFilled(d.filled);
          var old = list.querySelector('[data-client-pk="' + d.pk + '"]');
          if (!old) list.insertBefore(buildLinkedRow(d, card), empty);
          empty.hidden = true;
          form.reset();  // "new client" left picked would create the person twice
          asked++;
          show(suggested, suggestedName);
          showStatus(status, pk === "new" ? t("tCreatedLinked", "Created and linked.") : old ? t("tAlreadyLinked", "Already linked.") : t("tLinked", "Linked."), true);
        });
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

    list.addEventListener("click", function (e) {
      var edit = e.target.closest(".js-edit-client"), unlink = e.target.closest(".js-unlink-client");

      // ---- edit ---------------------------------------------------------------
      if (edit && editDialog) {
        var pk = edit.dataset.client;
        fetch(address("edit", pk))
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (!d.ok) { showStatus(status, d.error || t("tErrorLoading", "Error."), false); return; }
            editDialog.querySelectorAll(".z-field input").forEach(function (i) { i.value = d[i.name]; });
            var company = editDialog.querySelector("[data-company]");
            company.textContent = [d.company_name, d.company_nip && "NIP " + d.company_nip].filter(Boolean).join(" · ");
            company.parentElement.hidden = !company.textContent;
            editDialog.dataset.client = pk;
            zDialog.open(editDialog);
          })
          .catch(function () { showStatus(status, t("tErrorLoading", "Error."), false); });
      }

      // ---- unlink --------------------------------------------------------------
      if (unlink) {
        var gone = unlink.closest(".rm-linked-row");
        zDialog.ask({ dataset: { ask: t("tUnlinkConfirm", "Unlink?"), askNote: t("tUnlinkNote", ""), askMain: t("tUnlink", "Unlink") } }, function () {
          postJson(address("unlink", unlink.dataset.client))
            .then(function (r) { return r.json(); })
            .then(function (d) {
              if (!d.ok) { showStatus(status, d.error || t("tError", "Error."), false); return; }
              gone.remove();
              empty.hidden = !!list.querySelector(".rm-linked-row");
              showStatus(status, t("tUnlinked", "Unlinked."), true);
            })
            .catch(function () { showStatus(status, t("tError", "Error."), false); });
        });
      }
    });

    if (editDialog) editDialog.querySelector("form").addEventListener("submit", function (e) {
      e.preventDefault();
      var data = {}, pk = editDialog.dataset.client;
      editDialog.querySelectorAll(".z-field input").forEach(function (i) { data[i.name] = i.value; });
      send(editDialog, address("save", pk), data, function (d) {
        var row = list.querySelector('[data-client-pk="' + pk + '"]');
        row.querySelector(".rm-linked-name").textContent = d.label;
        row.querySelector(".rm-linked-nip").textContent = d.nip ? "NIP " + d.nip : "";
        row.querySelector(".rm-linked-contact").textContent = contactLine(d.email, d.phone);
        // the person goes into the open form too; the company of the request is its own
        ["first_name", "last_name", "email", "phone"].forEach(function (name) {
          var input = document.getElementById("id_" + name);
          if (input) input.value = d[name] || "";
        });
        showStatus(status, t("tClientUpdated", "Client updated."), true);
      });
    });
  });

  // ---- a document for the staff: its kind goes with the picked row ----------------
  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-pick-document]")) return;
    e.target.elements.kind.value = e.target.querySelector("[name=document_id]:checked").dataset.kind;
  });
})();
