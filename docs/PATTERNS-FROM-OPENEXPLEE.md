# Patterns worth taking from OpenExplee

Reviewed: `github.com/vikasvardhanv/openexplee` at `main` (42 commits, MIT, ~35 Python
modules, FastAPI + SQLite + one static page).

OpenExplee sells cold outreach. EPI sells evidence. Nothing transfers at the feature
level. What transfers is the shape of a few decisions that keep a self-hosted pipeline
honest about what it actually established, which is the same problem EPI has.

This note lists what is worth taking, what is not, and where each piece would land.
Line references are to the OpenExplee checkout and to this repository.

---

## 1. A placeholder-value firewall in front of the evidence

**What they do.** `app/engine/verifier.py:16-33` keeps a named set of tokens a model
emits when it has nothing to say (`notpresent`, `unknown`, `none`, `null`, `n/a`,
`test`, `sample`, `placeholder`). `is_valid_person_name()` rejects any name built from
those tokens. `app/engine/discovery.py:48-56` goes further: a name the model returns
must appear verbatim in the page text it was extracted from, or it is dropped.
`tests/test_no_guessed_addresses.py` exists only to assert those rules still hold,
written as nine numbered sentences about the product, not as unit tests.

**The idea.** A missing value and a placeholder value look identical downstream. Name
the placeholder tokens, block them at the boundary, and keep a test whose whole job is
to prove nothing placeholder reached the record.

**Where it lands in EPI.** After redaction, this is the second thing that can make a
sealed artifact read as more complete than it is. A provider that times out, an adapter
that swallows an exception, a stream that ends early, or `epi import agt` of a trace
with `"tool": "unknown"` can all put a placeholder in an identity-bearing field. Today
`known_gaps` covers the adapter case that raises. It does not cover the case where the
value arrives and is meaningless.

**Smallest useful version.**
- `epi_core/placeholder_guard.py`: a frozen set of tokens, and one function that takes
  a step dict and returns `(cleaned_step, gaps)`.
- Apply at seal only, to identity-bearing fields (`kind`, tool name, model id, file
  path, session id, signer name). Never rewrite payload content, because payload is
  what the application said.
- A placeholder in an identity field becomes a `known_gaps` entry and the field becomes
  `null`. The artifact then says "we do not know which model answered", which is true,
  instead of "unknown", which reads like a value.
- `tests/test_no_placeholder_evidence.py` in the style of their invariant file: one
  numbered assertion per way a placeholder could reach the seal.

**Effort.** S. **Value.** High. It protects the one claim that matters.

---

## 2. Score readiness with weights, and let CI gate on the number

**What they do.** `app/engine/warmup.py:6-61` audits a domain before use and returns a
0-100 score built from weighted checks (MX 25, SPF 35, DMARC 40) plus a
`recommendations` list where each item is the actual record to add. The score is not a
trust signal, it is a checklist with a number on it, and the number is only useful
because the weights are visible.

**The idea.** Pre-action readiness is a different question from post-hoc validation, and
it needs a number a pipeline can compare against a threshold.

**Where it lands in EPI.** `epi doctor` (`epi_cli/main.py:2479-2734`) already runs the
right checks and already auto-fixes what it can. Three things are missing:
1. no score, so nothing can be compared over time or across machines;
2. no `--json`, so it cannot be consumed by CI or the gateway;
3. it never exits non-zero, so `epi doctor` cannot fail a release gate.

`epi_core/evidence_profile.py` already scores an *artifact* against weighted member
checks. This is the same mechanism one step earlier, on the machine that will produce
the artifact.

**Smallest useful version.**
- `epi_core/readiness.py` with an explicit weight table: signing key present and ACL
  clean, TSA reachable (hash only), redaction on, storage writable and append-only,
  capture scope declared, at least one adapter importable, clock skew under threshold,
  artifact directory on a volume with free space.
- `epi doctor --json --fail-under 90`. Print the score after auto-fixes, and say how
  many points the fixes added.
- Keep the existing closing line verbatim: this checks a machine, it is not a
  certification.
- Use it as a tool for the gateway and a release-gate step, not as marketing copy.

**Effort.** S. **Value.** High, because it converts an advisory command into a contract.

---

## 3. Report where the check stopped, not only whether it passed

**What they do.** `app/engine/verifier.py:117-177` walks four tiers and returns
`status`, `score` and a `details` sentence that names what was established and where
the walk stopped: "Domain has mail servers (mx.acme.com). Mailbox not checked
(ConnectTimeout)." A lower tier succeeding is preserved when a higher tier fails, so
"the domain is real, the mailbox is unknown" is a state you can report. They even treat
the reason string as an API: a comment at line 215 forbids the words "not checked" in
one branch because a scheduler greps for them.

**The idea.** Turns a boolean into a directional answer. "Failed" and "could not be
determined" are different facts and a reviewer needs to tell them apart in one line.

**Where it lands in EPI.** `epi verify` already stores tri-state facts
(`signature_valid` can be `None`) and already emits stable
`decision.failure_codes` (`epi_core/trust.py:1036-1115`). What a reviewer still has to
do is read six flags and reconstruct the ladder themselves. The README promises three
separate questions; the report should answer them in that order.

**Smallest useful version.**
- A `check_ladder` array at report root: `{tier, verdict: pass|fail|unknown|skipped,
  established, stopped_because}` for integrity, signature, signer trust, chain,
  timestamp, capture provenance, declared scope.
- One `weakest_link` string naming the first non-pass tier. It is the sentence a
  reviewer repeats to their auditor.
- Derive every entry from facts already computed. Add nothing that requires new work
  at verify time.
- Additive only. `tests/compatibility/test_verification_report.py:261-262` pins the
  `decision` key set, so the ladder goes at report root and that test stays untouched.
  Check for a root-level key-set assertion before merging.

**Effort.** S. **Value.** High, buyer-facing, no new cryptography.

---

## 4. Write down the fail-open / fail-closed table

**What they do.** The same codebase takes opposite defaults in two places and is
explicit about why. `discovery.py:67-68`: when the model gives no answer about whether
a company is a fit, the company is kept, because a lost lead is worse than a wasted
one. `verifier.py:266-275`: when the mail server did not confirm a mailbox, the address
is not sendable, because the other direction costs domain reputation. Both have a
comment saying so.

**The idea.** "What happens when the model is silent" is a product decision, not a
coding accident. Write it per failure mode and point at the code.

**Where it lands in EPI.** The same principle is already load-bearing here (verify
fails closed, capture discloses gaps instead of aborting) but it is spread across
`VERIFICATION_CONTRACT.md`, `KNOWN_LIMITATIONS.md` and adapter docstrings. A reviewer
reading one artifact cannot find the rule.

**Smallest useful version.** One table in `docs/VERIFICATION_CONTRACT.md`: failure
mode, direction, why, where the code decides. Then audit the adapters against it.
Candidates where the answer is currently implicit: provider 429, stream cut
mid-response, adapter exception swallowed, model returned empty content, clock skew,
TSA timeout, capture scope declared but never observed.

**Effort.** S. **Value.** Medium-high. It is the answer to the first question an
auditor asks about a record that passed during an outage.

---

## 5. Reconcile crash residue on the next run

**What they do.** `app/database.py:149-150`: on boot, any campaign still in
`discovering` becomes `error`, because that status can only be true while the process
is alive. They correct toward "we do not know", never toward "finished".

**The idea.** State that can only exist inside a running process is reconciled at
startup, in the direction of uncertainty.

**Where it lands in EPI.** `epi_mcp/tools.py:132` already sweeps orphaned seals in the
HTTP path, and `epi_core/checkpoints.py:221` retries interrupted captures. The plain
SDK path does not: `record()` writes the container at exit, so a killed process leaves
a partial file or a stray `.tmp` beside a valid one. A file that opens and fails verify
with no explanation is the worst outcome for this product.

**Smallest useful version.** `reconcile_partial_seals(directory)` called from the
recorder on first use and from `epi doctor`: any `*.epi` that fails to open as a zip,
or any temp file older than 15 minutes, is moved to `*.incomplete` with a sidecar note
naming the reason. Never delete. Report the count in the doctor summary.

**Effort.** S-M. **Value.** Medium. Rare event, severe outcome.

---

## 6. One chokepoint for the caveat nobody may forget

**What they do.** `sequencer.py:44-47` builds the opt-out and postal footer, and
`sequencer.py:265-269` applies it inside the single send function every path goes
through, idempotently (`if footer not in clean_body`). Suppression checks sit in the
same function. No caller can send without them.

**The idea.** A disclaimer applied by convention is a disclaimer that will be missing.
Apply it where the object is constructed, and make re-application harmless.

**Where it lands in EPI.** Redaction is already at that chokepoint. The honesty banner
is not: it lives in the README (lines 32-38) and in docs, so an artifact handed to a
third party carries no machine-readable statement of what it does not prove.

**Smallest useful version.** `artifacts/limitations.json`, sealed, generated from one
constant in `epi_core`, listing the four claims EPI does not make. Inject at container
finalisation before the manifest hashes, idempotent. Viewer shows it above the timeline.
One source of truth for the text, so the file and the README cannot drift.

**Effort.** S. **Value.** Medium-high. Turns the brand promise into a property of the
file.

---

## 7. Lower value, noted for completeness

- **Per-provider cooldown.** `app/engine/llm.py:11,66-97` stops calling a provider for
  10 minutes after a quota error instead of waiting on every call. `epi_core/llm_capture.py`
  currently has no `try` at all, by design, because the wrapper must not change provider
  behaviour. Revisit only for the gateway, where a batch of 500 calls would otherwise
  produce 500 anonymous gaps. Then: one `known_gaps` entry with a window and a count.
- **Settings masking.** `app/api/settings.py:56-61` returns `abcd••••••••wxyz` for every
  secret and skips masked values on write. If the viewer or MCP HTTP surface ever
  returns configuration, copy this exactly.
- **Errors as tool content.** `app/api/mcp.py:176-191` returns tool failures as
  `isError: true` content, not a 500. `epi_mcp` already does this and does it better;
  no change.
- **Four docs named after jobs.** They ship four guides of about 2.5 KB each, titled by
  what the reader is trying to do. EPI has the material (`RECIPIENT-CARD`,
  `AUDITORS-GUIDE`, `SELF-HOSTED-RUNBOOK`) and 60+ files around it. A four-link
  `docs/START-HERE.md` would cost nothing.

---

## 8. Do not copy these, and why

Each of these is a real choice in OpenExplee that would be a defect in EPI.

| In OpenExplee | Why it must not appear here |
|---|---|
| `sequencer.py:187-189` sets `check_hostname = False` and `CERT_NONE` on every SMTP TLS context, to tolerate one self-signed relay. | Disables certificate validation for all senders. If EPI ever posts artifacts, the default must be verify, with an explicit per-host exception. |
| `warmup.py:64-92` fabricates a peer exchange and increments `health_score`. The score rises because time passed. | This is the anti-pattern for evidence scoring. `epi_core/evidence_profile.py` computes only from sealed members; add a test that the score is a pure function of the artifact, with no stored counter and no clock. |
| `analyzer.py:45-70` returns three canned ICPs when the model fails, shaped exactly like real output. | EPI must never synthesise analysis, summary, or review text when the analysis failed. Return `unavailable` with a reason. A plausible fallback is indistinguishable from a real one, which is the whole threat model. |
| `llm.py:14-63` repairs a model's output into something parseable across six fallback strategies. | Never do this to a captured response. Repairing output rewrites evidence. Parse failures are a gap, not a project. |
| `database.py:144-147` wraps each `ALTER TABLE` in `except Exception: pass`. | A migration that fails silently leaves a schema nobody can reason about. Either fail loudly or make the migration idempotent by construction. |
| `app/api/mcp.py:100-111` exposes `dispatch_campaign`, which sends real email from one tool call with no confirmation argument. | EPI's MCP surface already has a destructive tool (`epi_delete_artifact_tool`). Keep any mutating or irreversible tool behind an explicit confirmation argument and a dry-run default. |
| `app/static/index.html` is 109 KB in one file. | Not wrong for them. It is a file no reviewer reads. Keep the viewer split. |

## 9. Where EPI is already ahead, so nothing gets "fixed" toward them

- Their verification is one live check with no signature, no chain, no offline path.
  The 0-99 score is confidence, not proof. Nothing about their model should shape the
  verification contract.
- Their persisted state has no schema version and no compatibility test. EPI pins both.
- Their `known_gaps` equivalent is a `print` to stdout. EPI seals gaps into the
  manifest, which is the reason the artifact can be believed when it says it is
  incomplete.

---

## Suggested order

1. **Placeholder firewall** (section 1) plus its invariant test. Smallest change with
   the most direct effect on what a sealed file claims.
2. **`epi doctor --json --fail-under`** (section 2). Unblocks a real release gate.
3. **`check_ladder`** (section 3). Additive presentation of facts already computed.
4. **Limitations block** (section 6). Same text in the file and the README.
5. **Fail-open table** (section 4) and **crash residue** (section 5) as one cleanup PR.
