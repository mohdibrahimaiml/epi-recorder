// Signed in or signed out: the right side of the header, on every page.
// There is one account, at cloud.epilabs.org, in a cookie that no script can read.
// This page only asks the cloud whether this browser is signed in. The answer is
// yes or no, never who it is. Without an answer the page says "Sign in".
(function () {
  "use strict";

  var CLOUD = "https://cloud.epilabs.org";

  function show(signedIn) {
    document.querySelectorAll("[data-when]").forEach(function (el) {
      el.hidden = (el.getAttribute("data-when") === "in") !== signedIn;
    });
  }

  function ask() {
    var stop = new AbortController();
    var late = setTimeout(function () { stop.abort(); }, 2500);
    fetch(CLOUD + "/auth/session", { credentials: "include", cache: "no-store", signal: stop.signal })
      .then(function (r) { return r.json(); })
      .then(function (j) { show(j.signed_in === true); })
      .catch(function () { show(false); })
      .then(function () { clearTimeout(late); });
  }

  function signOut() {
    fetch(CLOUD + "/auth/logout", { method: "POST", credentials: "include" })
      .then(function (r) {
        if (!r.ok) throw new Error(String(r.status));
        show(false);
        var said = document.getElementById("nav-said");
        if (!said) return;
        said.textContent = "You are signed out";
        setTimeout(function () { said.textContent = ""; }, 5000);
      })
      // Then the cloud does it on its own page, and says so.
      .catch(function () { location.href = CLOUD + "/auth/logout"; });
  }

  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-sign-out]")) signOut();
  });
  // Back from the account, where somebody may have signed in or out.
  window.addEventListener("pageshow", function (e) { if (e.persisted) ask(); });
  ask();
})();
