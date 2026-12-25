// claude — companies and people from the client base while a NIP or a company
// is typed in "Client details" (_dialogs.html, address clients:lookup). On a
// wide screen they stand in the right column in place of the client's words, on
// a narrow one under the field: they never cover a field or leave the window.
(function () {
  "use strict";
  var panel = document.querySelector("[data-hints]");
  if (!panel) return;
  var form = panel.closest("form"), column = panel.parentElement, body = panel.closest(".z-dialog__body");
  var list = panel.querySelector("[role=listbox]"), little = form.querySelector("[data-hints-little]");
  var done = form.querySelector("[data-hints-done]"), undo = done.querySelector("button"), words = panel.dataset;
  var wide = matchMedia("(min-width: 861px)");
  var FIELDS = ["company_nip", "company_name", "first_name", "last_name", "phone", "email", "address"];
  var inputs = [form.elements.company_nip, form.elements.company_name];
  var MOST = 60, input = null, rows = [], at = -1, timer, asked = 0, pressing = false, before = null, known = now(), first = known;

  function digitsOf(text) {
    var bare = text.replace(/[\s().+-]/g, "").replace(/^(PL(?=\d)|00)/i, "");
    return /^\d+$/.test(bare) ? bare : "";
  }
  // the same limits as in services_lookup.py
  function enough(text) { var digits = digitsOf(text); return digits ? digits.length > 2 : text.length > 1; }

  function hide() {
    clearTimeout(timer);
    asked++;
    panel.hidden = true;
    column.classList.remove("is-hinting");
    at = -1;
    inputs.forEach(function (i) { i.setAttribute("aria-expanded", "false"); i.removeAttribute("aria-activedescendant"); });
  }
  function tell() {
    var on = inputs.indexOf(document.activeElement) >= 0 && !enough(document.activeElement.value.trim());
    if (on && wide.matches) form.querySelector(".z-nip-row").append(little);
    else if (on) document.activeElement.closest(".z-field").append(little);
    little.hidden = !on;
  }

  function add(parent, tag, text) { var e = document.createElement(tag); e.textContent = text; parent.append(e); return e; }
  // the found part is underlined; the text goes in as text, never as HTML
  function name(parent, text, q) {
    var b = add(parent, "b", ""), from = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1;
    if (from < 0) { b.textContent = text; return; }
    b.append(text.slice(0, from));
    add(b, "mark", text.slice(from, from + q.length));
    b.append(text.slice(from + q.length));
  }
  function row(title, line, values, q, under) {
    if (rows.length >= MOST) return;
    var e = add(list, "div", "");
    e.id = "rm-hint-" + rows.length;
    e.className = under ? "z-hints__person" : "";
    e.setAttribute("role", "option");
    e.setAttribute("aria-selected", "false");
    name(e, title, q);
    if (line) add(e, "small", line);
    rows.push(values);
  }
  function person(p, company, q) {
    var full = [p.first_name, p.last_name].filter(Boolean).join(" "), ways = [p.phone, p.email].filter(Boolean).join(" · ");
    row(full || ways, full ? ways : "", Object.assign({ first_name: p.first_name, last_name: p.last_name, phone: p.phone, email: p.email }, company), q, !!company);
  }

  function place() {
    if (wide.matches) column.append(panel); else input.closest(".z-field").append(panel);
    column.classList.toggle("is-hinting", wide.matches);
    panel.classList.toggle("z-hints--under", !wide.matches);
  }
  function show(d, q) {
    var first = panel.hidden;
    list.textContent = "";
    rows = [];
    at = -1;
    d.companies.forEach(function (c) {
      var values = { company_name: c.name, company_nip: c.nip, address: c.address };
      row(c.name, [c.nip && "NIP " + c.nip, c.city].filter(Boolean).join(" · "), values, q);
      c.people.forEach(function (p) { person(p, values, q); });
    });
    d.people.forEach(function (p) { person(p, null, q); });
    if (!rows.length) add(list, "p", words.nobody);
    else if (d.capped || rows.length === MOST) add(list, "p", words.more);
    place();
    panel.hidden = false;
    list.scrollTop = 0;
    inputs.forEach(function (i) { i.setAttribute("aria-expanded", String(i === input)); i.removeAttribute("aria-activedescendant"); });
    if (wide.matches || !first) return;
    // under the field: scroll the window so that the field and the list are seen
    var low = body.getBoundingClientRect(), field = input.closest(".z-field").getBoundingClientRect();
    if (panel.getBoundingClientRect().bottom > low.bottom) body.scrollTop += field.top - low.top - 8;
  }
  function ask() {
    var q = input.value.trim();
    clearTimeout(timer);
    if (!enough(q)) { hide(); return; }
    var mine = ++asked;
    timer = setTimeout(function () {
      fetch(words.url + "?q=" + encodeURIComponent(q))
        .then(function (r) { if (!r.ok) throw r; return r.json(); })
        .then(function (d) {
          if (mine !== asked || document.activeElement !== input) return;  // an answer to what was typed before
          if (d.short) hide(); else show(d, digitsOf(q) ? "" : q);
        })
        .catch(function () { if (mine === asked) hide(); });  // the details can always be written by hand
    }, 200);
  }

  function mark(n) {
    at = n;
    Array.from(list.querySelectorAll("[role=option]")).forEach(function (e, i) {
      e.setAttribute("aria-selected", String(i === n));
      if (i !== n) return;
      input.setAttribute("aria-activedescendant", e.id);
      if (e.offsetTop < list.scrollTop) list.scrollTop = e.offsetTop;
      else if (e.offsetTop + e.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = e.offsetTop + e.offsetHeight - list.clientHeight;
    });
  }
  function set(field, value) {
    field.value = value;
    field.dispatchEvent(new Event("input", { bubbles: true }));  // an error under it goes away
  }
  // Another company or person comes whole: what the base does not have is
  // emptied, so that the NIP or the phone of the one before does not stay.
  // `known` is what the request had before the search was typed over it.
  function now() { var values = {}; FIELDS.forEach(function (key) { values[key] = form.elements[key].value.trim(); }); return values; }
  function differs(values, keys) {
    return keys.some(function (key) { return known[key] && values[key] && known[key].toLowerCase() !== values[key].toLowerCase(); });
  }
  function whole(picked) {
    var values = Object.assign({}, picked), sameNip = known.company_nip && picked.company_nip === known.company_nip;
    var company = !sameNip && differs(picked, ["company_nip", "company_name"]);
    var person = company || differs(picked, ["first_name", "last_name"]);
    FIELDS.forEach(function (key) {
      if (values[key]) return;
      if (key in values && (/^company|^address/.test(key) ? company : person)) values[key] = "";
      else if (input === form.elements[key]) values[key] = known[key];  // the search, not a value
      else delete values[key];
    });
    return values;
  }
  function take(picked) {
    var changed = [], emptied = [], values = whole(picked);
    hide();
    // "Undo" goes back to what was there before the first pick
    var again = !done.hidden && !undo.hidden;
    if (!again) { before = {}; first = known; }
    FIELDS.forEach(function (key) {
      var field = form.elements[key], value = values[key];
      if (!again) before[key] = field.value;
      if (value === undefined || field.value === value) return;
      set(field, value);
      (value ? changed : emptied).push(form.querySelector('label[for="' + field.id + '"]').textContent.trim());
    });
    known = now();
    done.hidden = false;
    done.querySelector("span").textContent = [
      changed.length && words.filled + " " + changed.join(", ") + ".",
      emptied.length && words.emptied + " " + emptied.join(", ") + "."
    ].filter(Boolean).join(" ") || words.same;
    undo.hidden = !again && !changed.length && !emptied.length;
  }
  undo.addEventListener("click", function () {
    FIELDS.forEach(function (key) { if (form.elements[key].value !== before[key]) set(form.elements[key], before[key]); });
    known = first;
    done.hidden = true;
    inputs[0].focus();
  });

  inputs.forEach(function (i) {
    i.setAttribute("role", "combobox");
    i.setAttribute("aria-autocomplete", "list");
    i.setAttribute("aria-controls", list.id);
    i.setAttribute("aria-expanded", "false");
    i.autocomplete = "off";
    i.addEventListener("focus", tell);
    i.addEventListener("input", function (e) {
      if (!e.isTrusted) return;  // filled in from a row
      input = i;
      tell();
      ask();
    });
    i.addEventListener("keydown", function (e) {
      if (e.isComposing) return;
      if (panel.hidden) {
        if (e.key === "ArrowDown") { e.preventDefault(); input = i; ask(); }
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        var step = e.key === "ArrowDown" ? 1 : at < 0 ? 0 : -1;
        if (rows.length) mark((at + step + rows.length) % rows.length);
      } else if (e.key === "Enter" && rows.length) {
        e.preventDefault();
        take(rows[Math.max(0, at)]);
      } else if (e.key === "Escape") {
        e.preventDefault();  // closes the list, not the window
        hide();
      }
    });
    i.addEventListener("blur", function leave() {
      setTimeout(function () {
        if (inputs.indexOf(document.activeElement) >= 0) { if (document.activeElement !== input) hide(); return; }
        // not while a button is held: the list would move it away from the finger
        if (pressing) { leave(); return; }
        hide();
        tell();
      }, 150);
    });
  });
  document.addEventListener("pointerdown", function () { pressing = true; }, true);
  ["pointerup", "pointercancel"].forEach(function (type) { document.addEventListener(type, function () { pressing = false; }, true); });
  panel.addEventListener("mousedown", function (e) { e.preventDefault(); });  // the cursor stays in the field
  list.addEventListener("click", function (e) {
    var option = e.target.closest("[role=option]");
    if (option) take(rows[Array.from(list.querySelectorAll("[role=option]")).indexOf(option)]);
  });
  wide.addEventListener("change", function () { if (!panel.hidden) place(); });
  panel.closest("dialog").addEventListener("close", function () { hide(); done.hidden = true; });
})();
