// Status page: probes EPI Cloud from the browser, keeps the last 30 checks
// for each service on this device only, and reloads every 60 seconds.
(function () {
  "use strict";
  var CLOUD = "https://cloud.epilabs.org";
  var HISTORY_KEY = "epi-status-history";
  var PROBES = [
    { id: "api", name: "EPI Cloud (API)", url: CLOUD + "/health" },
    { id: "auth", name: "Sign-in", url: CLOUD + "/auth/session", credentials: "include" },
    { id: "witness", name: "Outside witness", url: CLOUD + "/.well-known/epi-witness-key.json" }
  ];

  function history() {
    try {
      var h = JSON.parse(localStorage.getItem(HISTORY_KEY) || "{}");
      return h && typeof h === "object" ? h : {};
    } catch (e) { return {}; }
  }

  function remember(id, ok) {
    var h = history(), list = Array.isArray(h[id]) ? h[id] : [];
    list.push(ok ? 1 : 0);
    h[id] = list.slice(-30);
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify(h)); } catch (e) {}
    paintHistory();
  }

  function paintHistory() {
    var box = document.getElementById("uptime-history");
    if (!box) return;
    var h = history();
    box.textContent = "";
    PROBES.forEach(function (probe) {
      var row = document.createElement("div");
      row.className = "status-history-row";
      var name = document.createElement("span");
      name.className = "status-history-name";
      name.textContent = probe.name;
      var bars = document.createElement("span");
      bars.className = "status-bars";
      bars.setAttribute("role", "img");
      bars.setAttribute("aria-label", probe.name + ": last 30 checks from this browser");
      var list = Array.isArray(h[probe.id]) ? h[probe.id] : [];
      var empty = 30 - list.length;
      for (var i = 0; i < 30; i++) {
        var bar = document.createElement("span");
        var value = i < empty ? null : list[i - empty];
        bar.className = "status-bar" + (value === 1 ? " up" : value === 0 ? " down" : "");
        bar.title = value === 1 ? "up" : value === 0 ? "down" : "no check yet";
        bars.appendChild(bar);
      }
      row.appendChild(name);
      row.appendChild(bars);
      box.appendChild(row);
    });
  }

  function finish(probe, ok, text) {
    var dot = document.getElementById("dot-" + probe.id);
    var detail = document.getElementById("detail-" + probe.id);
    var time = document.getElementById("time-" + probe.id);
    if (dot) dot.className = "status-indicator " + (ok ? "up" : "down");
    if (detail) detail.textContent = text;
    if (time) time.textContent = new Date().toLocaleTimeString();
    remember(probe.id, ok);
  }

  function probe(p) {
    var detail = document.getElementById("detail-" + p.id);
    var dot = document.getElementById("dot-" + p.id);
    if (!detail || !dot) return;
    dot.className = "status-indicator checking";
    detail.textContent = "Checking...";
    var start = Date.now();
    var opts = { cache: "no-store" };
    if (p.credentials) opts.credentials = p.credentials;
    fetch(p.url, opts).then(function (r) {
      var ms = Date.now() - start;
      if (r.ok) finish(p, true, "Responding (" + ms + "ms)");
      else finish(p, false, "HTTP " + r.status + " (" + ms + "ms)");
    }).catch(function () {
      // The witness key is a static file on another host; a CORS refusal still
      // means the host answered, so ask once more without reading the response.
      if (p.id === "witness") {
        fetch(p.url, { mode: "no-cors", cache: "no-store" }).then(function () {
          finish(p, true, "Reachable (response not readable from this page)");
        }).catch(function () { finish(p, false, "Unreachable"); });
        return;
      }
      finish(p, false, "Unreachable");
    });
  }

  function checkAll() { PROBES.forEach(probe); }

  function loadIncidents() {
    var box = document.getElementById("incident-log");
    if (!box) return;
    function empty() {
      box.textContent = "";
      var p = document.createElement("p");
      p.className = "z-body";
      p.textContent = "No incidents reported in the last 90 days.";
      box.appendChild(p);
    }
    fetch("/status-incidents.json", { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(String(r.status));
      return r.json();
    }).then(function (data) {
      var items = Array.isArray(data && data.incidents) ? data.incidents : [];
      if (!items.length) { empty(); return; }
      box.textContent = "";
      items.forEach(function (it) {
        var row = document.createElement("div");
        row.className = "status-incident";
        var when = document.createElement("strong");
        when.textContent = String(it.date || "") + " - ";
        var text = document.createElement("span");
        text.textContent = String(it.summary || "") + (it.status ? " (" + it.status + ")" : "");
        row.appendChild(when);
        row.appendChild(text);
        box.appendChild(row);
      });
    }).catch(empty);
  }

  paintHistory();
  checkAll();
  loadIncidents();
  setInterval(checkAll, 60000);
})();
