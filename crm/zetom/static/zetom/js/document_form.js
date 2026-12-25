// claude — the screen of an offer, order or application
// (templates/admin/zetom/shared/document_change_form.html): the sheet follows
// the form, items are one line each, dialogs open, "save first" is minded.
// Nothing is stored here: the page is the ordinary admin form, and without
// this script every field is visible and "Save" works.
(function () {
  "use strict";

  var root = document.querySelector("[data-document]");
  if (!root) return;
  var form = document.getElementById(root.dataset.form);
  function $(selector, from) { return (from || root).querySelector(selector); }
  function $$(selector, from) { return Array.from((from || root).querySelectorAll(selector)); }
  function on(list, type, handler) { list.forEach(function (el) { el.addEventListener(type, handler); }); }

  // ---- numbers: the same rules as templatetags/oferta_format.py ----------
  function parse(text) {
    var value = String(text || "").replace(/\s|zł/g, "");
    if (value.includes(",")) value = value.replace(/\./g, "").replace(",", ".");
    else if (/^\d{1,3}(\.\d{3})+$/.test(value)) value = value.replace(/\./g, "");
    return /^\d+(\.\d+)?$/.test(value) ? parseFloat(value) : NaN;
  }
  function money(n) {
    var parts = (Math.round(n * 100) / 100).toFixed(2).split(".");
    return parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ".") + "," + parts[1];
  }
  function amount(text) { return parse(text) || 0; }

  // ---- the sheet: fit to its pane, enlarge ---------------------------------
  var A4 = 794;
  var preview = $("[data-de-preview]"), paper = $(".de-paper", preview), enlarged = document.getElementById("doc-sheet");
  function fit(pane, zoom) {
    if (!pane.clientWidth) return;
    var width = (pane.clientWidth - 24) / A4;
    pane.style.setProperty("--sheet-zoom", zoom || Math.min(1.25, width));
    return zoom || Math.min(1.25, width);
  }
  new ResizeObserver(function () { fit(preview); }).observe(preview);
  var big = $("[data-sheet-here]"), zoom;
  function showSheet() { big.append(paper); enlarged.showModal(); zoom = fit(big); }
  enlarged.addEventListener("close", function () { preview.append(paper); });
  on($$("[data-zoom]"), "click", function () {
    zoom = fit(big, Math.min(2, Math.max(0.4, zoom * (this.dataset.zoom === "1" ? 1.25 : 0.8))));
  });

  // ---- dialogs and menus ------------------------------------------------------
  document.addEventListener("click", function (e) {
    var opener = e.target.closest("[data-open]");
    if (opener) {
      if (opener.dataset.open === "doc-sheet") showSheet();
      else document.getElementById(opener.dataset.open).showModal();
    }
    var closer = e.target.closest("[data-close]");
    if (closer) closer.closest("dialog").close();
    document.querySelectorAll(".z-menu[open]").forEach(function (menu) { if (!menu.contains(e.target)) menu.open = false; });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    document.querySelectorAll(".z-menu[open]").forEach(function (menu) { menu.open = false; $("summary", menu).focus(); });
  });
  on($$("form[data-ask]"), "submit", function (e) { if (!confirm(this.dataset.ask)) e.preventDefault(); });
  on($$("form[data-once]"), "submit", function (e) {
    var button = $("[type=submit]", this);
    if (button.disabled) { e.preventDefault(); return; }
    button.disabled = true;
    button.textContent = this.dataset.once;
  });

  // picked files go at once; without a script the form has its own button
  on($$("[data-upload] [type=file]"), "change", function () { if (this.files.length) this.form.requestSubmit(); });

  if (!form) return;

  // ---- saved or not --------------------------------------------------------------
  function snapshot() {
    var parts = [];
    new FormData(form).forEach(function (value, key) {
      if (!/^(csrfmiddlewaretoken|_open_send|items-\d+-position)$/.test(key)) parts.push(key + "=" + value);
    });
    return parts.join("&");
  }
  var refused = !!$("[data-errors], .errornote"), initial;  // a refused save is not saved
  function changed() { return refused || snapshot() !== initial; }
  function save() { form.requestSubmit($("[data-save]", document)); }
  var unsaved = $("[data-unsaved]");
  on(Array.from(document.querySelectorAll("[data-needs-saved]")), "click", needSaved);
  on(Array.from(document.querySelectorAll("form[data-needs-saved]")), "submit", needSaved);
  function needSaved(e) {
    if (!changed()) return;
    e.preventDefault();
    e.stopPropagation();
    unsaved.hidden = false;
    unsaved.scrollIntoView({ block: "center" });
  }

  // "Send to client" sends the saved version: with unsaved edits it saves
  // first, the server answers with #send and the window opens then.
  var sendDialog = document.getElementById("doc-send");
  on(Array.from(document.querySelectorAll("[data-send]")), "click", function () {
    if (!changed()) { sendDialog.showModal(); return; }
    $("[data-send-after]").value = "1";
    save();
  });
  if (location.hash === "#send") {
    history.replaceState(null, "", location.pathname + location.search);
    if (sendDialog) sendDialog.showModal();
  }

  // "Save and ask": with unsaved edits the choice travels inside the admin
  // form and the server asks right after saving (OfertaVerificationMixin).
  var ask = $("form[data-ask-verification]");
  if (ask) ask.addEventListener("submit", function (e) {
    var picked = $$("[name=reviewer_ids]:checked", ask);
    $("[data-nobody]", ask).hidden = picked.length > 0;
    if (!picked.length) { e.preventDefault(); return; }
    if (!changed()) return;
    e.preventDefault();
    $$("[data-asked]", form).forEach(function (el) { el.remove(); });
    function carry(name, value) {
      var input = document.createElement("input");
      input.type = "hidden"; input.name = name; input.value = value; input.dataset.asked = "";
      form.append(input);
    }
    carry("_ask_verification", "1");
    carry("ask_note", $("[name=note]", ask).value);
    picked.forEach(function (box) { carry("ask_reviewer_ids", box.value); });
    ask.closest("dialog").close();
    save();
  });

  // ---- fields -> facts and sheet ----------------------------------------------------
  function field(name) { return form.elements[name]; }
  function shown(name) {
    var input = field(name);
    if (!input) return "";
    if (input.tagName === "SELECT") return input.value ? input.selectedOptions[0].text : "";
    return input.value.trim();
  }
  function showFacts() {
    $$("[data-out]").forEach(function (el) {
      el.textContent = el.dataset.out.split("|").map(function (group) {
        return group.split(" ").map(shown).filter(Boolean).join(" ");
      }).filter(Boolean).join(", ") || "—";
    });
  }
  function showSheetFields() {
    $$("[data-de-field]", paper).forEach(function (target) {
      var name = target.dataset.deField, input = field(name), text;
      if (!input) return;
      if (target.dataset.deMap) text = JSON.parse(target.dataset.deMap)[input.value] || "";
      else if (name === "extra_costs") text = input.value.trim() ? money(amount(input.value)) : "";
      else text = shown(name);
      target.textContent = text || target.dataset.deEmpty || "";
      target.classList.toggle("de-empty", !text);
    });
  }

  function openAround(el) {
    for (var d = el.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    var item = el.closest("[data-item]");
    if (item) openItem(item);
  }
  function goTo(el) { openAround(el); el.focus({ preventScroll: true }); el.scrollIntoView({ block: "center" }); }

  // ---- items ---------------------------------------------------------------------------
  var box = $("[data-items]"), list = box && $("[data-list]", box), prefix = box && box.dataset.items;
  function items() { return $$("[data-item]", list).filter(function (item) { return !removed(item); }); }
  function part(item, name) { return $('[name$="-' + name + '"]', item); }
  function removed(item) { var tick = part(item, "DELETE"); return !!tick && tick.checked; }
  function blank(item) {
    return ["name", "details", "norm", "unit_price"].every(function (name) { return !part(item, name).value.trim(); });
  }
  function isNew(item) { return !part(item, "id").value; }
  function openItem(item) {
    $$("[data-item]", list).forEach(function (other) {
      if (other !== item && !$("[data-open-item]", other).hidden && isNew(other) && blank(other) && items().length > 1) drop(other);
      var open = other === item;
      $("[data-open-item]", other).hidden = !open;
      $("[data-line]", other).hidden = open || removed(other);
    });
    grow();
  }
  function edit(item, name) { openItem(item); var input = part(item, name || "name"); input.focus(); if (input.select) input.select(); }
  function drop(item) { var tick = part(item, "DELETE"); if (tick) tick.checked = true; item.hidden = true; }
  function say(text) { $("[data-say]", box).textContent = text || ""; }
  function newItem(after, values) {
    var total = field(prefix + "-TOTAL_FORMS"), holder = document.createElement("div");
    holder.innerHTML = $("[data-new]", box).innerHTML.replace(/__prefix__/g, total.value);
    var item = holder.firstElementChild;
    total.value = +total.value + 1;
    if (after) after.after(item); else list.append(item);
    Object.keys(values || {}).forEach(function (name) { part(item, name).value = values[name]; });
    dress(item);
    return item;
  }
  // a second empty item is not made: the cursor goes to the one there is
  function add(after) {
    var empty = items().find(function (item) { return isNew(item) && blank(item); });
    say("");
    edit(empty || newItem(after));
    refresh();
  }
  function dress(item) {
    $("[data-tools]", item).hidden = false;
    var tick = $("[data-remove-tick]", item);
    if (tick) tick.hidden = true;
  }
  function remove(item) {
    drop(item);
    if (!isNew(item) || !blank(item)) offerUndo(item).focus();
    refresh();
  }
  function offerUndo(item) {
    var bar = document.createElement("div"), text = document.createElement("span"), undo = document.createElement("button");
    bar.className = "it-gone";
    text.textContent = words.removed + " " + (part(item, "name").value.trim() || "…");
    undo.type = "button"; undo.className = "z-btn"; undo.textContent = words.undo;
    undo.addEventListener("click", function () {
      part(item, "DELETE").checked = false; item.hidden = false; bar.remove(); openItem(null); refresh();
      $("[data-do=edit]", item).focus();
    });
    bar.append(text, undo);
    item.after(bar);
    return undo;
  }
  function move(item, step) {
    var all = items(), other = all[all.indexOf(item) + step];
    if (!other) return;
    if (step < 0) other.before(item); else other.after(item);
    refresh();
    item.scrollIntoView({ block: "nearest" });
  }
  // The order is written only when it differs from the stored one, so an
  // untouched offer stays untouched and keeps its verification.
  function writeOrder() {
    var live = items().filter(function (item) { return !(isNew(item) && blank(item)); });
    var last = -1, key = 0, fine = live.every(function (item) {
      // new items are stored in the order of their form numbers: items-N-name
      var number = +part(item, "name").name.split("-").slice(-2)[0];
      var position = +part(item, "position").value || 0, id = +part(item, "id").value || 1e12 + number;
      var follows = position > last || (position === last && id > key);
      last = position; key = id;
      return follows;
    });
    if (!fine) live.forEach(function (item, i) { part(item, "position").value = i + 1; });
  }
  function grow() {
    $$("textarea", list).forEach(function (area) {
      if (area.offsetParent) { area.style.height = "auto"; area.style.height = area.scrollHeight + 2 + "px"; }
    });
  }
  function show(item, name, text) { $$('[data-show="' + name + '"]', item).forEach(function (el) { el.textContent = text; }); }

  function showItems() {
    var body = $("[data-de-items-body]", paper), extra = $(".of-extra", body), sum = 0, printed = 0;
    $$("tr:not(.of-extra)", body).forEach(function (row) { row.remove(); });
    items().forEach(function (item, i, all) {
      var get = function (name) { return part(item, name).value.trim(); };
      var quantity = parseInt(get("quantity"), 10) || 0, total = amount(get("unit_price")) * quantity;
      $("[data-no]", item).textContent = i + 1 + ".";
      show(item, "name", get("name") || words.unnamed);
      show(item, "more", [get("details"), get("norm")].filter(Boolean).join(", "));
      show(item, "short", (get("quantity") || "…") + " × " + (get("unit_price") || "…"));
      show(item, "quantity", get("quantity") || "…");
      show(item, "unit_price", get("unit_price") || "…");
      show(item, "total", get("unit_price") ? money(total) : "");
      $("[data-do=up]", item).disabled = i === 0;
      $("[data-do=down]", item).disabled = i === all.length - 1;
      if (!get("name")) return;
      sum += total;
      printed += 1;
      var row = document.createElement("tr");
      row.dataset.go = part(item, "name").id;
      row.innerHTML = '<td class="c-lp"></td><td><div class="of-item"></div><div class="of-item-details"></div><div class="of-item-norm"></div></td><td class="c-num"></td><td class="c-num"></td>';
      row.cells[0].textContent = printed + ".";
      [["name", ".of-item"], ["details", ".of-item-details"], ["norm", ".of-item-norm"]].forEach(function (pair) {
        var el = $(pair[1], row);
        if (get(pair[0])) el.textContent = get(pair[0]); else el.remove();
      });
      row.cells[2].textContent = quantity;
      row.cells[3].textContent = money(total);
      body.insertBefore(row, extra);
    });
    $("[data-de-extra-lp]", body).textContent = printed + 1 + ".";
    var net = sum + amount(field("extra_costs").value), vat = Math.round(net * (parseInt(field("vat_rate").value, 10) || 0)) / 100;
    var sums = { items: sum, net: net, vat: vat, gross: net + vat };
    $$("[data-sum]").forEach(function (el) { el.textContent = money(sums[el.dataset.sum]); });
    $$("[data-de-total]", paper).forEach(function (el) { el.textContent = money(net); });
    $("[data-vat]", box).textContent = field("vat_rate").value;
    $("[data-count]", box).textContent = printed;
  }

  function showMissing() {
    var note = $("[data-missing]"), missing = [];
    if (!note) return;
    function need(input, label) { missing.push([input, label]); }
    items().forEach(function (item, i) {
      if (isNew(item) && blank(item)) return;
      if (!part(item, "unit_price").value.trim()) need(part(item, "unit_price"), words.price + " " + (i + 1));
    });
    if (!items().some(function (item) { return part(item, "name").value.trim(); })) need($("[data-add]", box), words.items);
    ["inquiry_date", "completion_term", "subject"].forEach(function (name) {
      var input = field(name), label = $('label[for="' + input.id + '"]', form);
      if (!input.value.trim()) need(input, label.textContent.trim());
    });
    var place = $("[data-missing-text]", note);
    place.textContent = missing.length ? note.dataset.missing + " " : note.dataset.complete;
    missing.forEach(function (pair, i) {
      var link = document.createElement("a");
      link.href = "#" + pair[0].id;
      link.textContent = pair[1];
      link.addEventListener("click", function (e) { e.preventDefault(); goTo(pair[0]); });
      place.append(link, i < missing.length - 1 ? ", " : ".");
    });
  }

  function refresh() {
    showFacts();
    showSheetFields();
    if (box) { showItems(); showMissing(); grow(); }
  }

  var words = JSON.parse(document.getElementById("doc-words").textContent);

  if (box) {
    $("[data-add]", box).id = "doc-add-item";
    $("[data-add]", box).hidden = $("[data-help]", box).hidden = false;
    $("[data-add]", box).addEventListener("click", function () { add(); });
    $$("[data-item]", list).forEach(function (item) {
      dress(item);
      if (removed(item)) { item.hidden = true; offerUndo(item); }  // after a refused save
    });
    openItem(null);
    list.addEventListener("click", function (e) {
      var item = e.target.closest("[data-item]"), button = e.target.closest("[data-do]");
      if (!item) return;
      say("");
      if (!button) {
        if (e.target.closest("[data-line]") && !String(getSelection())) {
          var place = e.target.closest("[data-to]");
          edit(item, place && place.dataset.to);
        }
        return;
      }
      var act = button.dataset.do;
      if (act === "edit") edit(item);
      else if (act === "done") { openItem(null); refresh(); if (item.hidden) $("[data-add]", box).focus(); else $("[data-do=edit]", item).focus(); }
      else if (act === "remove") remove(item);
      else if (act === "copy") {
        var values = {};
        ["name", "details", "norm", "quantity", "unit_price"].forEach(function (name) { values[name] = part(item, name).value; });
        var copy = newItem(item, values);
        part(copy, "position").value = part(item, "position").value;
        edit(copy); refresh();
      } else move(item, act === "up" ? -1 : 1);
    });
    list.addEventListener("keydown", function (e) {
      var item = e.target.closest("[data-item]"), name = (e.target.name || "").replace(/^.*-/, "");
      if (!item || !name) return;
      if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault(); move(item, e.key === "ArrowUp" ? -1 : 1); e.target.focus();
      } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing && name !== "details") {
        e.preventDefault();
        if (name === "name") { if (e.target.value.trim()) edit(item, "quantity"); else say(words.name_first); }
        else if (name === "quantity") edit(item, "unit_price");
        else if (name === "unit_price") { var all = items(), next = all[all.indexOf(item) + 1]; if (next) edit(next); else add(item); }
      }
    });
    // from a spreadsheet: name, quantity, price; or name, details, standard, quantity, price
    list.addEventListener("paste", function (e) {
      var item = e.target.closest("[data-item]"), text = e.clipboardData.getData("text"), last = item, count = 0;
      if (!/-name$/.test(e.target.name || "") || !text.includes("\t")) return;
      e.preventDefault();
      text.replace(/\r/g, "").split("\n").forEach(function (line) {
        var c = line.split("\t").map(function (cell) { return cell.trim(); });
        if (!c[0]) return;
        last = newItem(last, c.length >= 5
          ? { name: c[0], details: c[1], norm: c[2], quantity: c[3], unit_price: c[4] }
          : { name: c[0], quantity: c[1] || "1", unit_price: c[2] || "" });
        count += 1;
      });
      if (isNew(item) && blank(item)) drop(item);
      openItem(null); refresh();
      say(words.pasted + " " + count);
    });
  }

  // months for "completion date": the sheet is in Polish, the button in the user's language
  var months = $("[data-months]");
  if (months) {
    var now = new Date();
    [1, 2, 3].forEach(function (n) {
      var month = new Date(now.getFullYear(), now.getMonth() + n, 1), button = document.createElement("button");
      button.type = "button"; button.className = "z-btn z-btn--plain";
      button.textContent = month.toLocaleDateString(document.documentElement.lang || "en", { month: "long", year: "numeric" });
      button.addEventListener("click", function () {
        field("completion_term").value = month.toLocaleDateString("pl", { month: "long" }) + " " + month.getFullYear() + " r.";
        refresh();
      });
      months.append(button);
    });
    months.hidden = false;
  }

  // ---- dates: typed as on the sheet, or picked in the browser's calendar ---------
  $$("[data-date]", form).forEach(function (input) {
    var row = document.createElement("div"), native = document.createElement("input"), button = document.createElement("button");
    row.className = "doc-date";
    native.type = "date"; native.tabIndex = -1; native.setAttribute("aria-hidden", "true");
    button.type = "button"; button.className = "z-quiet"; button.textContent = words.calendar;
    input.replaceWith(row);
    row.append(input, button, native);
    button.addEventListener("click", function () {
      var date = input.value.trim().match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})$/);
      native.value = date ? date[3] + "-" + date[2].padStart(2, "0") + "-" + date[1].padStart(2, "0") : "";
      if (native.showPicker) native.showPicker(); else input.focus();
    });
    native.addEventListener("change", function () {
      if (!native.value) return;
      input.value = native.value.split("-").reverse().join(".");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  // ---- where the new client data is from ---------------------------------------------------
  var client = $("[data-client-fields]"), source = $("[data-source]"), before = {};
  var clientNames = client.dataset.clientFields.split(",");
  clientNames.forEach(function (name) { before[name] = field(name).defaultValue; });
  // after a refused save the page can no longer tell what was stored: the
  // server says whether the client data differ
  var differs = client.dataset.changed === "1";
  function showSource() {
    source.hidden = !differs && clientNames.every(function (name) { return field(name).value.trim() === before[name].trim(); });
  }
  showSource();

  form.addEventListener("submit", function (e) {
    if (!source.hidden && !$("#source-channel").value) {
      e.preventDefault();
      $("[data-source-error]").hidden = false;
      $("[data-send-after]").value = "";
      $$("[data-asked]", form).forEach(function (el) { el.remove(); });
      goTo($("#source-channel"));
      return;
    }
    if (box) writeOrder();
  });

  // ---- sheet <-> form ------------------------------------------------------------------------
  paper.addEventListener("click", function (e) {
    var place = e.target.closest("[data-go], [data-de-field]"), target;
    if (!place) return;
    target = place.dataset.go ? document.getElementById(place.dataset.go) : field(place.dataset.deField);
    if (!target) return;
    if (enlarged.open) enlarged.close();
    goTo(target);
  });
  form.addEventListener("focusin", function (e) {
    var item = e.target.closest("[data-item]"), place;
    $$(".is-edited", paper).forEach(function (el) { el.classList.remove("is-edited"); });
    place = item ? $('[data-go="' + part(item, "name").id + '"]', paper) : e.target.name && $('[data-de-field="' + e.target.name + '"]', paper);
    if (place) place.classList.add("is-edited");
  });
  on($$("[data-errors] a"), "click", function (e) {
    var target = document.getElementById(this.hash.slice(1));
    if (target) { e.preventDefault(); goTo(target); }
  });

  form.addEventListener("input", function () { unsaved.hidden = true; showSource(); refresh(); });
  form.addEventListener("change", function () { showSource(); refresh(); });
  addEventListener("resize", grow);
  refresh();
  initial = snapshot();
  var wrong = $("[aria-invalid=true]", form);
  if (wrong) { openAround(wrong); $("[data-errors]").focus(); }
})();
