// claude — one behaviour for every window of the CRM (<dialog class="z-dialog">,
// made by {% dialog %} in crm/zetom/templatetags/shell.py).
//   data-open="id"      a button or a link that opens a window (without a script the link still works)
//   data-close          closes it; so do Esc and a press outside
//   data-required="…"   on a field or a group of choices: what to say when it is empty
//   data-ask="…"        on a form: a question before it is sent; data-ask-main names the button
//   data-json           on a form: sent by fetch, the answer is {ok, error, url}; an error stays in the
//                       window, after success the page is loaded again (or the page at url is opened)
//   data-fill="{…}"     on the opener: values for the fields by name; data-action and data-about go with it,
//                       so that one window serves every row of a table
//   data-when="name:a|b" a part of a form that counts only while one of these choices is picked
//   data-action         on a choice: the address the form goes to with it
//   data-filter         a search field over the rows of its group
//   data-now            a date field that starts with the moment the window opens
// A window with something written in it asks before it closes. The main button
// says what is going on and works once.
(function () {
  "use strict";
  if (window.zDialog) return;

  function $(selector, from) { return (from || document).querySelector(selector); }
  function $$(selector, from) { return Array.from((from || document).querySelectorAll(selector)); }
  function isWindow(d) { return d && d.matches("dialog.z-dialog"); }
  function shown(el) { return el.getClientRects().length > 0; }

  // ---- open and close -------------------------------------------------------
  function written(d) {
    return $$("textarea, select, input:not([type=hidden], [type=search], [type=radio], [type=checkbox], [type=file])", d)
      .map(function (i) { return i.value; }).join("\u0000");
  }
  function dirty(d) { return d.open && !d.zBusy && d.zStart !== undefined && d.zStart !== written(d); }

  function open(d) {
    if (d.open) return;
    if (!d.zReady) prepare(d);
    keepWriting(d, true);
    say(d, "");
    $$("[data-now]", d).forEach(function (i) {
      if (i.value && i.value !== i.defaultValue) return;
      var now = new Date();
      i.defaultValue = i.value = new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    });
    d.showModal();
    d.zStart = written(d);
    var body = $(".z-dialog__body", d), title = $("h2", d);
    if (body) body.scrollTop = 0;
    // the first field; on a touch screen the title, so that the keyboard does
    // not cover the window; in a question the button that changes nothing
    var fields = $$(".z-dialog__body :is(input, select, textarea)", d).filter(function (i) { return shown(i) && !i.disabled; });
    var first = fields.filter(function (i) { return i.type !== "radio" || i.checked; })[0] || fields[0];
    var target = matchMedia("(pointer: coarse)").matches ? title : first || $(".z-dialog__foot [data-close]", d) || title;
    if (!target) return;
    if (target === title) title.tabIndex = -1;
    target.focus({ preventScroll: true });
  }

  function close(d) {
    if (d.zBusy) return;
    if (dirty(d)) askToDrop(d); else d.close();
  }

  // a question in place of the buttons: "drop" what is written here, or
  // "leave" the page with its own form unsaved
  function strip(d, name) {
    var ask = $("[data-strip=" + name + "]", d);
    if (!ask) return false;
    $(".z-dialog__foot", d).hidden = true;
    ask.hidden = false;
    $("[data-keep]", ask).focus();
    return true;
  }
  function askToDrop(d) { if (!strip(d, "drop")) d.close(); }
  function keepWriting(d, quiet) {
    var foot = $(".z-dialog__foot", d), ask = $(".z-dialog__drop:not([hidden])", d);
    if (!ask) return;
    ask.hidden = true;
    foot.hidden = false;
    if (!quiet) (d.zLast && shown(d.zLast) ? d.zLast : $("h2", d)).focus();
  }

  function prepare(d) {
    d.zReady = true;
    var pressedOutside = false;
    function outside(e) {
      var box = d.getBoundingClientRect();
      return e.target === d && (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom);
    }
    d.addEventListener("pointerdown", function (e) { pressedOutside = outside(e); });
    d.addEventListener("click", function (e) { if (pressedOutside && outside(e)) close(d); });
    d.addEventListener("cancel", function (e) {
      if (e.target !== d) return;
      e.preventDefault();
      if ($(".z-dialog__drop:not([hidden])", d)) keepWriting(d); else close(d);
    });
    d.addEventListener("focusin", function (e) { if (e.target.matches("input, select, textarea")) d.zLast = e.target; });
    d.addEventListener("close", function () {
      d.zStart = undefined;
      // refused by the server: the page behind may show an old state
      if (d.zAfter && !changedForm()) location.assign(d.zAfter);
      d.zAfter = "";
      $$("[aria-invalid=true]", d).forEach(function (i) { mark(i, ""); });
    });
  }

  // ---- fields ------------------------------------------------------------------
  function problem(i) {
    if (i.disabled || !shown(i)) return "";
    if (i.matches("fieldset, [role=group]")) return $("input:checked", i) ? "" : i.dataset.required;
    var value = i.type === "checkbox" ? i.checked : i.value.trim();
    if (!value) return i.dataset.required || "";
    var d = i.closest("dialog");
    if (i.type === "email" && !i.validity.valid) return d.dataset.badEmail;
    return "";
  }
  function mark(i, text) {
    var place = i.matches("fieldset, [role=group]") ? i : i.closest(".z-field, label, div");
    var error = $(":scope > .z-error", place);
    if (!error) {
      error = document.createElement("span");
      error.className = "z-error";
      error.id = (i.id || i.name || "group") + "-error";
      place.append(error);
    }
    error.textContent = text;
    error.hidden = !text;
    if (text) {
      i.setAttribute("aria-invalid", "true");
      i.setAttribute("aria-describedby", error.id);
    } else {
      i.removeAttribute("aria-invalid");
      i.removeAttribute("aria-describedby");
    }
  }
  function check(d) {
    var wrong = $$("[data-required], input[type=email]", d).filter(function (i) {
      var text = problem(i);
      if (text || i.getAttribute("aria-invalid")) mark(i, text);
      return text;
    });
    say(d, wrong.length > 1 ? d.dataset.badFields + " " + wrong.length : "");
    if (wrong[0]) (wrong[0].matches("fieldset, [role=group]") ? $("input", wrong[0]) || wrong[0] : wrong[0]).focus();
    return !wrong.length;
  }
  document.addEventListener("input", function (e) {
    var d = e.target.closest("dialog.z-dialog"), i = e.target.closest("[aria-invalid=true]");
    if (!d) return;
    say(d, "");  // the answer was about what stood here before
    if (i && !problem(i)) mark(i, "");
  });

  // ---- choices that change the form -----------------------------------------------
  function sync(form) {
    $$("[data-when]", form).forEach(function (part) {  // from the outside in: a part inside a switched off one has no choice
      var when = part.dataset.when.split(":");
      part.hidden = part.disabled = when[1].split("|").indexOf(new FormData(form).get(when[0])) < 0;
    });
    if (!$("[data-action]", form)) return;
    var picked = $("input[data-action]:checked, option[data-action]:checked", form);
    // by the attribute: a field named "action" hides form.action
    if (!form.dataset.usual) form.dataset.usual = form.getAttribute("action");
    form.setAttribute("action", picked ? picked.dataset.action : form.dataset.usual);
  }
  function filter(search) {
    var group = search.closest("fieldset"), words = search.value.trim().toLowerCase().split(/\s+/), none = $("[data-filter-none]", group), left = 0;
    $$("label.z-row", group).forEach(function (row) {
      var text = row.textContent.toLowerCase();
      row.hidden = !words.every(function (w) { return text.indexOf(w) >= 0; });
      if (!row.hidden) left++;
    });
    if (none) none.hidden = left > 0;
  }
  document.addEventListener("change", function (e) {
    if (e.target.matches("dialog.z-dialog :is([type=radio], select)") && e.target.form) sync(e.target.form);
  });
  document.addEventListener("input", function (e) { if (e.target.matches("dialog [data-filter]")) filter(e.target); });
  // Enter in a search looks for something, it does not send the form
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.matches("dialog.z-dialog [type=search]")) e.preventDefault();
  });
  document.addEventListener("reset", function (e) {
    if (e.target.matches("dialog.z-dialog form")) setTimeout(function () { sync(e.target); $$("[data-filter]", e.target).forEach(filter); });
  });
  // the browser may bring back a choice made before "back" or a reload
  addEventListener("pageshow", function () { $$("dialog.z-dialog form").forEach(sync); });

  // ---- the main button -----------------------------------------------------------
  function say(d, text) {
    var line = $(".z-dialog__say", d);
    if (!line) return;
    line.textContent = text;
    line.hidden = !text;
  }
  function busy(d, on) {
    var b = $(".z-dialog__foot :is([type=submit], [data-yes])", d);
    d.zBusy = on;
    d.setAttribute("aria-busy", String(on));
    if (!b) return;
    if (on) { b.dataset.name = b.textContent; b.style.minWidth = b.offsetWidth + "px"; b.textContent = b.dataset.busy || b.textContent; }
    else if (b.dataset.name) { b.textContent = b.dataset.name; b.style.minWidth = ""; }
    b.setAttribute("aria-disabled", String(on));
  }
  // before the form's own handlers: nothing goes out twice or with an empty field
  document.addEventListener("submit", function (e) {
    var d = e.target.closest("dialog.z-dialog");
    if (!d) return;
    if (d.zBusy || !check(d)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  // after them: whoever sends the form by a script stops it and calls busy()
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;
    var d = e.target.closest("dialog.z-dialog");
    if (d) {
      if (!navigator.onLine) { e.preventDefault(); say(d, d.dataset.offline); leaving = false; return; }
      if (changedForm() && !leaving) { e.preventDefault(); strip(d, "leave"); return; }
      if (e.target.matches("[data-json]")) { e.preventDefault(); send(e.target, d); return; }
      busy(d, true);
    } else if (e.target.dataset.ask && !e.target.zAsked) {
      e.preventDefault();
      question(e.target);
    }
  });
  // d is the window that waits for the answer: the form's own one or the question
  function send(form, d) {
    if (d.zBusy) return;
    say(d, "");
    busy(d, true);
    function refused(text) { busy(d, false); say(d, text); leaving = false; }
    fetch(form.getAttribute("action"), { method: "POST", body: new FormData(form), headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) {
        return r.json().then(function (answer) {
          if (!answer.ok) { refused(answer.error || d.dataset.failed); d.zAfter = answer.url; }
          else if (answer.url) location.assign(answer.url);
          else location.reload();
        }, function () { refused(d.dataset.failed); });
      }, function () { refused(d.dataset.offline); });
  }
  // The admin form of the page. Its unsaved changes are asked about here, before
  // the window locks: after "stay" in the browser's own question no event comes,
  // and the window would say "Saving…" for ever.
  var leaving = false, PAGE_FORM = "form.warn-unsaved-form, form[data-page-form]";
  function changedForm() { return $$(PAGE_FORM).some(function (f) { return f.zChanged; }); }
  document.addEventListener("input", function (e) {
    var f = e.target.form;
    if (f && f.matches(PAGE_FORM)) f.zChanged = true;
  });
  addEventListener("beforeunload", function (e) { if (leaving) e.stopImmediatePropagation(); }, true);
  // "back" in the browser shows the page as it was left
  addEventListener("pageshow", function (e) { leaving = false; if (e.persisted) $$("dialog.z-dialog[aria-busy=true]").forEach(function (d) { busy(d, false); }); });
  addEventListener("beforeunload", function (e) { if ($$("dialog.z-dialog[open]").some(dirty)) e.preventDefault(); });

  // ---- a question before a form is sent --------------------------------------------
  function question(form, then) {
    var d = $("#z-question");
    if (!d) { if (confirm(form.dataset.ask)) { if (then) then(); else { form.zAsked = true; form.requestSubmit(); } } return; }
    $("h2", d).textContent = form.dataset.ask;
    var note = $("[data-ask-note-here]", d), main = $("[data-yes]", d);
    note.textContent = form.dataset.askNote || "";
    note.parentElement.hidden = !form.dataset.askNote;
    main.textContent = form.dataset.askMain || main.dataset.usual;
    main.onclick = function () {
      if (!then && form.matches("[data-json]")) { send(form, d); return; }
      d.close();
      if (then) { then(); return; }
      form.zAsked = true;
      form.requestSubmit();
      form.zAsked = false;
    };
    open(d);
  }

  // "Delete" by a form of the page and in a list: the same question instead of a page
  document.addEventListener("click", function (e) {
    var link = e.target.closest("#submit-row a[href*='/delete/']"), form = link && $("#submit-row [data-delete-form]");
    if (!form || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    question(form);
  });
  document.addEventListener("submit", function (e) {
    var form = e.target, from = form.dataset, button = e.submitter;
    if (e.defaultPrevented || !from.deleteAsk || form.zAsked) return;
    if (!button || button.name !== "index" || new FormData(form).get("action") !== "delete_selected") return;
    var all = form.elements.select_across, picked = $$(".action-select:checked", form).length;
    if (!picked) return;
    if (all && all.value === "1") picked = ($(".action-counter ~ .all", form) || {}).textContent || picked;
    e.preventDefault();
    question({ dataset: { ask: from.deleteAsk, askMain: from.deleteMain, askNote: from.deleteCount + " " + String(picked).trim() + ". " + from.deleteNote } }, function () {
      var yes = document.createElement("input");
      yes.type = "hidden"; yes.name = "post"; yes.value = "yes";
      form.append(yes);
      form.zAsked = true;
      form.requestSubmit(button);
    });
  });
  // the requests of htmx with hx-confirm
  document.addEventListener("htmx:confirm", function (e) {
    if (!e.detail.question) return;
    e.preventDefault();
    var from = e.detail.elt.dataset;
    question({ dataset: { ask: e.detail.question, askNote: from.askNote, askMain: from.askMain } }, function () { e.detail.issueRequest(true); });
  });

  function fill(d, from) {
    var form = $("form", d), values = JSON.parse(from.fill), about = document.getElementById(d.id + "-about");
    form.reset();
    if (from.action) form.setAttribute("action", from.action);
    if (about && from.about) about.textContent = from.about;
    Object.keys(values).forEach(function (name) {
      var i = form.elements[name];
      if (i.type === "checkbox") i.checked = values[name]; else i.value = values[name];
    });
  }

  document.addEventListener("click", function (e) {
    var opener = e.target.closest("[data-open]"), d = e.target.closest("dialog.z-dialog");
    if (opener) {
      var wanted = document.getElementById(opener.dataset.open);
      if (isWindow(wanted) && !(e.ctrlKey || e.metaKey || e.shiftKey)) {
        e.preventDefault();
        var menu = opener.closest("details");
        // the window gives the focus back to what had it: the menu closes, so its name
        if (menu && !menu.contains(wanted)) { menu.open = false; $("summary", menu).focus(); }
        else opener.focus();
        if (opener.dataset.fill) fill(wanted, opener.dataset);
        open(wanted);
      }
      return;
    }
    if (!isWindow(d)) return;
    if (e.target.closest("[data-close]")) close(d);
    else if (e.target.closest("[data-keep]")) keepWriting(d);
    else if (e.target.closest("[data-leave]")) {
      if (e.detail > 1) return;  // the second press of a double click on the main button, which stood here
      keepWriting(d, true);
      leaving = true;
      $("form", d).requestSubmit();
    } else if (e.target.closest("[data-drop]")) {
      var form = $("form", d);
      if (form) form.reset();
      d.zStart = undefined;
      d.close();
    }
  });

  // a button whose question lives here waits for this script
  $$("[data-with-script]").forEach(function (b) { b.disabled = false; });

  // Unfold writes the name of a picked file into a text box of its own field,
  // which a plain "Add files" does not have
  $$(".z-pick").forEach(function (i) { i.hasChangeListener = true; });

  window.zDialog = { open: open, close: close, busy: busy, say: say, ask: question };
})();
