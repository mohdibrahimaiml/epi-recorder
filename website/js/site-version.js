/* Single source for the release version shown on the public site.
 * tests/test_website_version.py fails if this drifts from pyproject.toml. */
(function () {
  "use strict";
  var VERSION = "v4.12.12";
  window.EPI_SITE_VERSION = VERSION;
  function apply() {
    var nodes = document.querySelectorAll("[data-epi-version]");
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = VERSION;
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", apply);
  } else {
    apply();
  }
})();
