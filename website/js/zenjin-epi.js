/**
 * EPI LABS — ZENJIN-GRADE TELEMETRY & CHOREOGRAPHY ENGINE (zenjin-epi.js)
 * - The header: three menus (mouse, touch and keyboard) and the menu on a phone
 * - IntersectionObserver scroll-reveal (.z-reveal / .z-reveal--media)
 * - Launch film walkthrough video controller (matches Zenjin launch film)
 * - 6 deterministic multi-beat SVG telemetry state machines
 * - Hero 3-layer verification monolith state machine
 * - Context-aware Post-Upload Tamper Lab (only active AFTER a file is uploaded/loaded)
 * - Smooth single-open FAQ accordion
 * - Full prefers-reduced-motion compliance
 */
(function () {
  "use strict";

  var REDUCED_MOTION =
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ── 1. Theme Controller (Dark default like Zenjin, Light toggleable) ── */
  var THEME_KEY = "epi-theme";
  var OLD_THEME_KEY = "epi-zenjin-theme";
  /* Same storage key and default as theme.js and cloud.epilabs.org:
     the saved choice, else the system preference. */
  function getTheme() {
    try {
      var saved = localStorage.getItem(THEME_KEY);
      if (saved === "light" || saved === "dark") return saved;
      var old = localStorage.getItem(OLD_THEME_KEY);
      if (old === "light" || old === "dark") {
        localStorage.setItem(THEME_KEY, old);
        return old;
      }
    } catch (e) {}
    try {
      if (window.matchMedia) return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    } catch (e) {}
    return "dark";
  }

  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    if (document.body) document.body.setAttribute("data-theme", t);
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      var isDark = t === "dark";
      btn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
      btn.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
      var name = btn.querySelector("[data-theme-name]");
      if (name) name.textContent = isDark ? "Light mode" : "Dark mode";
    });
  }

  applyTheme(getTheme());

  document.addEventListener("click", function (e) {
    var btn = e.target && e.target.closest && e.target.closest("[data-theme-toggle]");
    if (!btn) return;
    e.preventDefault();
    var next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch (err) {}
    applyTheme(next);
  });

  /* ── 2. The header: its menus, and the menu on a phone ──────────────── */
  function initNavbar() {
    var header = document.getElementById("site-navbar");
    if (!header) return;
    var groups = header.querySelectorAll(".z-nav__group");
    var open = null; // the group whose menu is open
    var timer = 0;
    var hoveredAt = 0;

    function show(group) {
      clearTimeout(timer);
      open = group;
      groups.forEach(function (g) {
        g.toggleAttribute("data-open", g === group);
        g.querySelector("button").setAttribute("aria-expanded", String(g === group));
      });
    }

    groups.forEach(function (group) {
      var button = group.querySelector("button");
      // A mouse opens a menu after a moment, so that passing over the bar opens nothing.
      group.addEventListener("pointerenter", function (e) {
        if (e.pointerType !== "mouse") return;
        clearTimeout(timer);
        if (open !== group) timer = setTimeout(function () { show(group); hoveredAt = Date.now(); }, 110);
      });
      group.addEventListener("pointerleave", function (e) {
        if (e.pointerType !== "mouse") return;
        clearTimeout(timer);
        timer = setTimeout(function () { show(null); }, 200);
      });
      button.addEventListener("click", function () {
        // The click of somebody who aims at a menu that has just opened under the mouse keeps it open.
        show(open === group && Date.now() - hoveredAt > 500 ? null : group);
      });
      button.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowDown") return;
        e.preventDefault();
        show(group);
        group.querySelector("a").focus();
      });
      group.addEventListener("focusout", function (e) {
        if (open === group && e.relatedTarget && !group.contains(e.relatedTarget)) show(null);
      });
    });
    document.addEventListener("click", function (e) {
      if (open && !open.contains(e.target)) show(null);
    });

    var burger = document.getElementById("burger");
    var menu = document.getElementById("mmenu");
    function phone(on) {
      menu.classList[on ? "add" : "remove"]("open");
      document.documentElement.classList[on ? "add" : "remove"]("z-menu-open");
      burger.setAttribute("aria-expanded", String(on));
      // What is behind the menu cannot be reached with the keyboard or a screen reader.
      for (var el = menu.nextElementSibling; el; el = el.nextElementSibling) el.inert = on;
      var here = on && menu.querySelector("details [aria-current]");
      if (here) here.closest("details").open = true;
    }
    if (burger && menu) {
      burger.addEventListener("click", function () { phone(!menu.classList.contains("open")); });
      menu.addEventListener("click", function (e) { if (e.target.closest("a")) phone(false); });
      window.matchMedia("(min-width: 68rem)").addEventListener("change", function (e) { if (e.matches) phone(false); });
    }

    window.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      if (open) {
        var button = open.querySelector("button");
        if (open.contains(document.activeElement)) button.focus();
        show(null);
      } else if (menu && menu.classList.contains("open")) {
        phone(false);
        burger.focus();
      }
    });
  }

  /* ── 3. Scroll-Triggered Reveal (Matches Zenjin top 88% trigger) ────── */
  function initScrollReveal() {
    var items = document.querySelectorAll(".z-reveal");
    if (!items.length) return;
    if (REDUCED_MOTION || !("IntersectionObserver" in window)) {
      items.forEach(function (el) {
        el.classList.add("is-visible");
      });
      return;
    }
    var obs = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            obs.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -10% 0px" }
    );
    items.forEach(function (el) {
      obs.observe(el);
    });
  }

  /* ── 4. CLI Copy Button ─────────────────────────────────────────────── */
  function initCopyButtons() {
    document.querySelectorAll("[data-copy-text]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = btn.getAttribute("data-copy-text") || "pip install epi-recorder";
        var orig = btn.textContent;
        function done() {
          btn.textContent = "Copied ✓";
          setTimeout(function () {
            btn.textContent = orig;
          }, 1600);
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(done).catch(done);
        } else {
          done();
        }
      });
    });
  }

  /* ── 5. Walkthrough Video Player (Matches Zenjin Launch Film Section) ─ */
  function initWalkthroughVideo() {
    var video = document.getElementById("walkthroughVideo");
    var playBtn = document.getElementById("walkthroughPlayBtn");
    if (!video || !playBtn) return;

    playBtn.addEventListener("click", function () {
      playBtn.style.display = "none";
      video.controls = true;
      video.muted = false;
      var p = video.play();
      if (p && typeof p.catch === "function") {
        p.catch(function () {
          video.muted = true;
          video.play().catch(function () {});
        });
      }
    });
  }

  /* ── 6. Hero Monolith 3-Layer Interactive State Machine ─────────────── */
  function initHeroMonolith() {
    var root = document.getElementById("heroMonolith");
    if (!root) return;

    var states = [
      {
        key: "seal",
        cmd: "$ epi verify claim-4821.epi",
        badge: "01 / SEAL · VALID",
        badgeColor: "#10b981",
        lines: [
          { k: "CONTAINER", v: "envelope-v2 (HTML+ZIP)", c: "#d4d4d8" },
          { k: "MANIFEST", v: "JCS RFC 8785 · 7 files", c: "#d4d4d8" },
          { k: "SHA-256", v: "142/142 steps intact", c: "#10b981" },
          { k: "SIGNATURE", v: "ed25519:6090c0… VALID", c: "#10b981" },
          { k: "RFC 3161", v: "TSA root verified offline", c: "#10b981" },
          { k: "PROOF", v: "Unaltered since sealing.", c: "#90909b" }
        ]
      },
      {
        key: "identity",
        cmd: "$ epi verify claim-4821.epi --policy strict",
        badge: "02 / IDENTITY · PINNED",
        badgeColor: "#f59e0b",
        lines: [
          { k: "SEAL", v: "Verified (SHA-256 + Ed25519)", c: "#10b981" },
          { k: "SIGNER", v: "6090 c0d9 8a14 (acme-prod)", c: "#f59e0b" },
          { k: "TRUST PIN", v: "Pinned via epi keys trust", c: "#10b981" },
          { k: "WITNESS", v: "WITNESSED · receipt #00419", c: "#06b6d4" },
          { k: "DECISION", v: "PASS (strict claim-ready)", c: "#10b981" },
          { k: "PROOF", v: "Unpinned keys show WARN.", c: "#90909b" }
        ]
      },
      {
        key: "policy",
        cmd: "$ epi analyze claim-4821.epi",
        badge: "03 / POLICY · FAULT",
        badgeColor: "#f43f5e",
        lines: [
          { k: "SEAL", v: "Verified · record intact", c: "#10b981" },
          { k: "RULEBOOK", v: "epi_policy.json (sealed)", c: "#d4d4d8" },
          { k: "STEP #038", v: "issue_refund ($4,800 > $1k)", c: "#f43f5e" },
          { k: "APPROVAL", v: "approval.response MISSING", c: "#f43f5e" },
          { k: "VERDICT", v: "FAULT — review required", c: "#f43f5e" },
          { k: "PROOF", v: "Seal PASS + Policy FAULT.", c: "#90909b" }
        ]
      }
    ];

    var cmdEl = document.getElementById("hmCmd");
    var badgeEl = document.getElementById("hmBadge");
    var rowsEl = document.getElementById("hmRows");
    var tabs = root.querySelectorAll("[data-hm-tab]");
    var idx = 0;
    var timer = null;

    function render(i) {
      idx = i;
      var st = states[i];
      if (cmdEl) cmdEl.textContent = st.cmd;
      if (badgeEl) {
        badgeEl.textContent = st.badge;
        badgeEl.style.color = st.badgeColor;
        badgeEl.style.borderColor = st.badgeColor + "66";
        badgeEl.style.backgroundColor = st.badgeColor + "1a";
      }
      if (rowsEl) {
        rowsEl.innerHTML = st.lines
          .map(function (l) {
            return (
              '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.06)">' +
              '<span style="color:var(--text-muted);flex-shrink:0;font-size:0.68rem">' +
              l.k +
              "</span>" +
              '<span style="color:' +
              l.c +
              ';text-align:right;word-break:break-word">' +
              l.v +
              "</span></div>"
            );
          })
          .join("");
      }
      tabs.forEach(function (t, ti) {
        var active = ti === i;
        t.setAttribute("aria-selected", active ? "true" : "false");
        t.style.borderBottomColor = active ? st.badgeColor : "transparent";
        t.style.color = active ? "var(--foreground)" : "var(--text-muted)";
        t.style.backgroundColor = active ? "rgba(255,255,255,0.05)" : "transparent";
      });
    }

    tabs.forEach(function (t, ti) {
      t.addEventListener("click", function () {
        if (timer) clearInterval(timer);
        render(ti);
      });
    });

    render(0);
    if (!REDUCED_MOTION) {
      timer = setInterval(function () {
        render((idx + 1) % states.length);
      }, 3800);
    }
  }

  /* ── 7. The 6 Multi-Beat Telemetry Stages (Matches Zenjin Module 7494) ── */
  var STAGE_SCRIPTS = {
    envelope: {
      accent: "#10b981",
      beats: [
        {
          label: "01 Capture · steps.jsonl",
          text: "Every prompt, tool call, and decision appends to a SHA-256 hash-linked timeline.",
          activeNodes: ["n-steps"]
        },
        {
          label: "02 Redact · Default Privacy",
          text: "API keys, bearer tokens, emails, cards, and SSNs are scrubbed before bytes hit disk.",
          activeNodes: ["n-steps", "n-env"]
        },
        {
          label: "03 Inventory · manifest.json",
          text: "Every member file is SHA-256 hashed into a JCS-canonical (RFC 8785) manifest.",
          activeNodes: ["n-steps", "n-env", "n-manifest"]
        },
        {
          label: "04 Sign · Ed25519 Seal",
          text: "The canonical manifest is signed with Ed25519. Flipping a single byte invalidates the seal.",
          activeNodes: ["n-manifest", "n-sig"]
        },
        {
          label: "05 Notarize · RFC 3161 TSA",
          text: "Only a 32-byte hash is sent to a public TSA; epi verify checks the token offline.",
          activeNodes: ["n-sig", "n-tsa"]
        },
        {
          label: "06 Polyglot · Envelope v2 (.epi)",
          text: "Valid HTML + ZIP binary: double-click to inspect in any browser, or verify via CLI.",
          activeNodes: ["n-steps", "n-env", "n-manifest", "n-sig", "n-tsa", "n-epi"]
        }
      ]
    },
    trust: {
      accent: "#f59e0b",
      beats: [
        {
          label: "01 Layer 1 · Seal Integrity",
          text: "Checks SHA-256 file hashes, step prev_hash chain, outer viewer hash, and Ed25519 signature.",
          activeNodes: ["t-seal"]
        },
        {
          label: "02 Unpinned Key · Honest Amber",
          text: "Valid signature from an unknown key reports NOT_PINNED (WARN) — never a false green badge.",
          activeNodes: ["t-seal", "t-id"]
        },
        {
          label: "03 Out-of-Band Pin · epi keys trust",
          text: "Auditor pins the vendor's key fingerprint out of band; --policy strict now enforces identity.",
          activeNodes: ["t-seal", "t-id"]
        },
        {
          label: "04 Layer 3 · Policy & Faults",
          text: "epi analyze evaluates the sealed run against epi_policy.json without altering the seal.",
          activeNodes: ["t-seal", "t-id", "t-policy"]
        }
      ]
    },
    capture: {
      accent: "#8b5cf6",
      beats: [
        {
          label: "01 Scan · LLM Providers",
          text: "wrap_openai() and wrap_anthropic() capture model calls, parameters, and token usage.",
          activeNodes: ["c-openai", "c-anthropic", "c-litellm"]
        },
        {
          label: "02 Hook · Agent Orchestrators",
          text: "EpiCallbackHandler and LangGraph checkpoints bind multi-agent spans into one trace.",
          activeNodes: ["c-langchain", "c-langgraph", "c-otel"]
        },
        {
          label: "03 Proxy · epi gateway serve",
          text: "Self-hosted fail-closed capture proxy records full payloads outside application code.",
          activeNodes: ["c-gateway", "c-pytest", "c-agt"]
        },
        {
          label: "04 Seal · Deterministic .epi",
          text: "All 9 capture paths emit the exact same Envelope v2 evidence artifact.",
          activeNodes: ["c-openai", "c-anthropic", "c-litellm", "c-langchain", "c-langgraph", "c-otel", "c-gateway", "c-pytest", "c-agt"]
        }
      ]
    },
    witness: {
      accent: "#06b6d4",
      beats: [
        {
          label: "01 Seal · Vendor Bucket",
          text: "Full .epi artifact stays in your local storage or BYO bucket — prompts never leave.",
          activeNodes: ["w-recorder"]
        },
        {
          label: "02 Witness · Hash-Only Push",
          text: "Only the 32-byte SHA-256 digest and key fingerprint are sent to EPI Cloud Witness.",
          activeNodes: ["w-recorder", "w-witness"]
        },
        {
          label: "03 Receipt · Ed25519 Stamp",
          text: "Witness appends the hash to an ordered log and returns a signed Ed25519 receipt.",
          activeNodes: ["w-witness", "w-checkpoint"]
        },
        {
          label: "04 Share · /t/{slug}#k=token",
          text: "Share token stays in the URL #fragment (never sent in referrer headers or server logs).",
          activeNodes: ["w-checkpoint", "w-reviewer"]
        },
        {
          label: "05 Verify · Offline Evidence Pack",
          text: "Reviewer downloads the ZIP pack and runs epi verify --policy strict --witness-log offline.",
          activeNodes: ["w-recorder", "w-witness", "w-checkpoint", "w-reviewer"]
        }
      ]
    },
    policy: {
      accent: "#f43f5e",
      beats: [
        {
          label: "01 Span #01 · llm.request",
          text: "Agent receives refund claim ORD-9001 ($4,800) and queries order lookup tool.",
          activeNodes: ["p-span1", "p-span2"]
        },
        {
          label: "02 Span #03 · High-Value Action",
          text: "Agent invokes tool.call issue_refund with amount=4800.00 (policy cap is $1,000).",
          activeNodes: ["p-span1", "p-span2", "p-span3"]
        },
        {
          label: "03 Guard · Prohibition Fired",
          text: "epi_policy.json rule R-04 flags missing agent.approval.response before disbursement.",
          activeNodes: ["p-span3", "p-span4"]
        },
        {
          label: "04 Sealed · policy_evaluation.json",
          text: "Fault analysis is hashed and sealed inside the .epi so the violation cannot be hidden.",
          activeNodes: ["p-span1", "p-span2", "p-span3", "p-span4"]
        }
      ]
    },
    audit: {
      accent: "#6366f1",
      beats: [
        {
          label: "01 Input · Sealed .epi Runs",
          text: "Cryptographically verified execution records form the raw input for governance review.",
          activeNodes: ["a-center", "a-annex"]
        },
        {
          label: "02 Group · AIUC-1 & Annex IV",
          text: "epi verify --aiuc1 and epi annex pack organize evidence into structured auditor templates.",
          activeNodes: ["a-center", "a-annex", "a-aiuc"]
        },
        {
          label: "03 Register · SCITT Transparency",
          text: "Embed COSE/SCITT receipts (local or independent ledger) inside artifacts/scitt/.",
          activeNodes: ["a-center", "a-scitt", "a-claims"]
        },
        {
          label: "04 Export · Auditor Pack",
          text: "Deliver a self-contained offline bundle for underwriters, bank risk teams, and regulators.",
          activeNodes: ["a-center", "a-annex", "a-aiuc", "a-scitt", "a-claims"]
        }
      ]
    }
  };

  function initTelemetryStages() {
    document.querySelectorAll("[data-telemetry-stage]").forEach(function (stageEl) {
      var key = stageEl.getAttribute("data-telemetry-stage");
      var cfg = STAGE_SCRIPTS[key];
      if (!cfg) return;

      var pillsContainer = stageEl.querySelector(".z-stage__pills");
      var eyebrowEl = stageEl.querySelector(".z-stage__eyebrow");
      var captionEl = stageEl.querySelector(".z-stage__caption");
      var beats = cfg.beats;
      var cur = REDUCED_MOTION ? beats.length - 1 : 0;
      var timer = null;

      if (pillsContainer) {
        pillsContainer.innerHTML = beats
          .map(function (b, idx) {
            return (
              '<span class="z-stage__pill" data-beat-idx="' +
              idx +
              '" style="pointer-events:auto;cursor:pointer"></span>'
            );
          })
          .join("");
      }

      var pills = stageEl.querySelectorAll(".z-stage__pill");

      function renderBeat(idx) {
        cur = idx;
        var beat = beats[idx];
        if (eyebrowEl) eyebrowEl.textContent = beat.label;
        if (captionEl) captionEl.textContent = beat.text;

        pills.forEach(function (p, pi) {
          var isAct = pi === idx;
          p.classList.toggle("is-active", isAct);
          p.style.backgroundColor = isAct
            ? cfg.accent
            : pi < idx
            ? cfg.accent + "66"
            : "rgba(255,255,255,0.16)";
        });

        stageEl.querySelectorAll("[data-node-id]").forEach(function (node) {
          var nid = node.getAttribute("data-node-id");
          var active = beat.activeNodes.indexOf(nid) !== -1;
          node.style.borderColor = active ? cfg.accent : "rgba(255,255,255,0.14)";
          node.style.boxShadow = active ? "0 0 0 4px " + cfg.accent + "26" : "none";
          node.style.opacity = active ? "1" : "0.52";
        });
      }

      pills.forEach(function (p) {
        p.addEventListener("click", function (e) {
          e.stopPropagation();
          var bi = parseInt(p.getAttribute("data-beat-idx"), 10) || 0;
          if (timer) clearInterval(timer);
          renderBeat(bi);
        });
      });

      renderBeat(cur);
      if (!REDUCED_MOTION) {
        timer = setInterval(function () {
          renderBeat((cur + 1) % beats.length);
        }, 2900);
      }
    });
  }

  /* ── 8. Context-Aware Verifier & Post-Upload Tamper Lab ─────────────── */
  function initVerifierAndTamperLab() {
    var tamperLab = document.getElementById("tamperLabBar");
    var tamperFileName = document.getElementById("tamperFileName");
    var tamperStatus = document.getElementById("tamperLabStatus");
    var flipByteBtn = document.getElementById("tamperLoadedFileBtn");
    var restoreBtn = document.getElementById("restoreLoadedFileBtn");
    var fileInput = document.getElementById("fileInput");
    var dropZone = document.getElementById("dropZoneEl");
    var sampleNote = document.getElementById("sampleNote");

    // Store the user's currently uploaded/loaded .epi bytes so Tamper Lab only acts on an active file!
    var activeOriginalBytes = null;
    var activeOriginalName = "";

    function activateTamperLab(u8, name, isTampered, flippedInfo) {
      if (!tamperLab) return;
      tamperLab.classList.add("is-active");
      if (tamperFileName) {
        tamperFileName.textContent =
          name + " (" + u8.byteLength.toLocaleString() + " bytes)";
      }
      if (tamperStatus) {
        if (isTampered && flippedInfo) {
          tamperStatus.style.display = "block";
          tamperStatus.style.color = "var(--tamper)";
          tamperStatus.textContent =
            "Flipped 1 byte at offset " +
            flippedInfo.offsetHex +
            " (" +
            flippedInfo.beforeHex +
            " → " +
            flippedInfo.afterHex +
            "). The check above now fails.";
        } else {
          tamperStatus.style.display = "none";
          tamperStatus.textContent = "";
        }
      }
      if (restoreBtn) {
        restoreBtn.style.display = isTampered ? "inline-flex" : "none";
      }
    }

    // Capture any file the user uploads via file picker or drag-and-drop
    function captureUserFile(file) {
      if (!file) return;
      file
        .arrayBuffer()
        .then(function (buf) {
          activeOriginalBytes = new Uint8Array(buf.slice(0));
          activeOriginalName = file.name || "uploaded.epi";
          activateTamperLab(activeOriginalBytes, activeOriginalName, false, null);
        })
        .catch(function () {});
    }

    if (fileInput) {
      fileInput.addEventListener("change", function () {
        if (fileInput.files && fileInput.files[0]) {
          captureUserFile(fileInput.files[0]);
        }
      });
    }

    if (dropZone) {
      dropZone.addEventListener("drop", function (e) {
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
          captureUserFile(e.dataTransfer.files[0]);
        }
      });
    }

    // Whoever opens a sample or changes a byte is away from the result:
    // without this it looks as if nothing happened.
    async function check(file, note) {
      var result = document.getElementById("dropResult");
      await window.epiVerifyDroppedFile(file);
      if (note) result.prepend(note);
      result.scrollIntoView();
    }

    async function openDemo(url) {
      if (typeof window.epiVerifyDroppedFile !== "function") return;
      try {
        var res = await fetch(url);
        if (!res.ok) throw new Error("HTTP " + res.status);
        activeOriginalBytes = new Uint8Array(await res.arrayBuffer());
        activeOriginalName = url.split("/").pop();
        var file = new File([activeOriginalBytes], activeOriginalName, {
          type: "application/vnd.epi+zip"
        });
        activateTamperLab(activeOriginalBytes, activeOriginalName, false, null);
        // Why a sample is amber stands above the result, so it comes along.
        var note = sampleNote.cloneNode(true);
        note.removeAttribute("id");
        await check(file, note);
      } catch (err) {
        console.error("Sample load failed:", err);
      }
    }

    // /verify/?demo=approval opens the signed decision shown on /approvals, and
    // ?demo=permission the payment an AI made alone, shown on /ai-agents. The
    // other three are the sample records (scripts/make_sample_pages.py).
    // Only names on this list are loaded, never an address from the link.
    var demos = {
      approval: "demo-approval-refund.epi", permission: "demo-permission-payment.epi",
      "prior-auth": "prior-auth/prior-auth-record.epi", claim: "naic-claim-override.epi", denial: "decision-example.epi"
    };
    var demo = /[?&]demo=(approval|permission|prior-auth|claim|denial)(&|$)/.exec(window.location.search);
    if (demo) {
      // "download a sample" must download the sample that is on screen.
      var sampleLink = document.querySelector("#dropZoneEl a[download]");
      if (sampleLink) sampleLink.setAttribute("href", "/assets/demo/" + demos[demo[1]]);
    }
    if (sampleNote && demo) {
      openDemo("/assets/demo/" + demos[demo[1]]);
    }

    // Where to change one byte: in the middle of the sealed steps. The first
    // bytes of a file can be zip bookkeeping that holds nothing, and changing
    // those proves nothing.
    function byteInsideSteps(u8) {
      try {
        var zip = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
        var end = u8.length - 22;
        while (end >= 0 && zip.getUint32(end, true) !== 0x06054b50) end--;
        var at = end - zip.getUint32(end + 12, true);
        var start = at - zip.getUint32(end + 16, true);
        for (var left = zip.getUint16(end + 10, true); left > 0; left--) {
          var nameLength = zip.getUint16(at + 28, true);
          var name = new TextDecoder().decode(u8.subarray(at + 46, at + 46 + nameLength));
          if (name === "steps.jsonl") {
            var local = start + zip.getUint32(at + 42, true);
            return local + 30 + zip.getUint16(local + 26, true) + zip.getUint16(local + 28, true) +
              Math.floor(zip.getUint32(at + 20, true) / 2);
          }
          at += 46 + nameLength + zip.getUint16(at + 30, true) + zip.getUint16(at + 32, true);
        }
      } catch (err) {
        /* not a readable zip: any byte will do */
      }
      return Math.floor(u8.length / 2);
    }

    // Flip 1 byte in the currently loaded file
    if (flipByteBtn) {
      flipByteBtn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (!activeOriginalBytes || typeof window.epiVerifyDroppedFile !== "function") {
          return;
        }
        var copy = new Uint8Array(activeOriginalBytes.length);
        copy.set(activeOriginalBytes);
        var pos = byteInsideSteps(copy);
        var before = copy[pos];
        var after = before ^ 0xff;
        copy[pos] = after;
        var tamperedName = activeOriginalName.replace(/\.epi$/i, "") + "-tampered.epi";
        var tamperedFile = new File([copy], tamperedName, {
          type: "application/vnd.epi+zip"
        });
        check(tamperedFile);
        activateTamperLab(copy, tamperedName, true, {
          offsetHex: "0x" + pos.toString(16).toUpperCase().padStart(4, "0"),
          beforeHex: "0x" + before.toString(16).toUpperCase().padStart(2, "0"),
          afterHex: "0x" + after.toString(16).toUpperCase().padStart(2, "0")
        });
      });
    }

    // Restore original unmodified bytes of the user's loaded file
    if (restoreBtn) {
      restoreBtn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (!activeOriginalBytes || typeof window.epiVerifyDroppedFile !== "function") {
          return;
        }
        var origFile = new File([activeOriginalBytes], activeOriginalName, {
          type: "application/vnd.epi+zip"
        });
        check(origFile);
        activateTamperLab(activeOriginalBytes, activeOriginalName, false, null);
      });
    }
  }

  /* ── 9. FAQ Accordion (Single-Open, ARIA-Compliant) ─────────────────── */
  function initFaqAccordion() {
    var buttons = document.querySelectorAll(".z-faq-btn");
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var expanded = btn.getAttribute("aria-expanded") === "true";
        var panelId = btn.getAttribute("aria-controls");
        var panel = panelId ? document.getElementById(panelId) : null;

        buttons.forEach(function (other) {
          other.setAttribute("aria-expanded", "false");
          var pid = other.getAttribute("aria-controls");
          var p = pid ? document.getElementById(pid) : null;
          if (p) p.classList.remove("is-open");
        });

        if (!expanded && panel) {
          btn.setAttribute("aria-expanded", "true");
          panel.classList.add("is-open");
        }
      });
    });
  }

  /* ── 10. Which page brought a trial ─────────────────────────────────── */
  // When somebody presses the trial button, the link says which page this is and
  // what was open before it: "/plans,www.google.com". Nothing is stored in the
  // browser, and nothing is sent before that. The privacy page says the same.
  function initTrialLinks() {
    function mark(e) {
      var link = e.target.closest && e.target.closest('a[href^="https://cloud.epilabs.org/approvals"]');
      if (!link || link.pathname !== "/approvals") return;
      var before = new URLSearchParams(location.search).get("utm_source") || "";
      if (!before && document.referrer) {
        var last = new URL(document.referrer);
        before = last.host === location.host ? last.pathname : last.host;
      }
      before = before.replace(/[^\w./-]/g, "");
      link.search = "?from=" + encodeURIComponent(location.pathname + (before ? "," + before : ""));
    }
    document.addEventListener("click", mark);
    document.addEventListener("auxclick", mark);
  }

  /* Sections that fold on a phone. They stay open on wider screens. */
  function initMobileFolds() {
    if (!window.matchMedia) return;
    var mq = window.matchMedia("(max-width: 47.99rem)");
    function apply() {
      document.querySelectorAll("details[data-collapse-mobile]").forEach(function (d) {
        if (mq.matches) d.open = false;
      });
    }
    apply();
    if (mq.addEventListener) mq.addEventListener("change", function (e) { if (e.matches) apply(); });
  }

  function boot() {
    initNavbar();
    initScrollReveal();
    initCopyButtons();
    initWalkthroughVideo();
    initHeroMonolith();
    initTelemetryStages();
    initVerifierAndTamperLab();
    initFaqAccordion();
    initTrialLinks();
    initMobileFolds();
  }

  if (document.readyState !== "loading") boot();
  else document.addEventListener("DOMContentLoaded", boot);
})();
