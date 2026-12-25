// claude — the card of a request: small things around its windows. The windows
// themselves are static/js/dialog.js, the client base requestmain_client_link.js.
(function () {
  "use strict";
  // refused data: the window opens again with what was typed
  var wrong = document.querySelector("dialog [data-open-now]");
  if (wrong) zDialog.open(wrong.closest("dialog"));

  // back to the list as it was left: the same page, search and filters
  var back = document.querySelector(".zs-back"), list = "";
  try { list = sessionStorage.getItem("zetom-requests") || ""; } catch (e) { /* private mode */ }
  if (back && list.split("?")[0] === back.pathname) back.href = list;

  // a document or an entry is made once, however many times the button is
  // pressed; the button is switched off after the form has gone
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || !e.target.matches("[data-once]")) return;
    var button = e.target.querySelector("[type=submit]");
    setTimeout(function () { button.disabled = true; });
  });
  addEventListener("pageshow", function (e) {
    if (e.persisted) document.querySelectorAll("[data-once] [type=submit]").forEach(function (b) { b.disabled = false; });
  });

  document.addEventListener("change", function (e) {
    if (e.target.matches("[data-upload] [type=file]") && e.target.files.length) e.target.form.requestSubmit();
  });
})();
