# Known Limitations

Current release line: **4.13.5**.
Published on PyPI: **4.13.4** (30 Dec 2026, UTC); the 4.13.5 upload is pending.
Docs map: [README.md](./README.md).

This file tracks gaps between what the product can do and what a user might
reasonably expect. Each entry names the gap honestly, not as a bug report but as
a current boundary. No implied promises — just what's true right now.

## Plain summary (read this first)

EPI seals whatever was written into the file and proves nobody changed it
afterwards. It does **not** prove everything important was recorded, that the
signer is who they claim (until you pin their key), or that any regulation is
satisfied. A signed file from an unknown key is math, not trust. The page
inside the file gives no verdict of its own (since 4.12.11), and a forged page can
say anything — verify with `epi verify`, never with what that page shows. Files from untrusted senders deserve HTML-attachment
caution; a data-only form exists when the clickable shell is unwanted
(`epi migrate case.epi --out case-data.epi --legacy-zip`, plus JSON/text
exports — see [FILE-SAFETY.md](./FILE-SAFETY.md) §7).
Timestamps prove "existed no later than T" only when a valid RFC 3161 token or
a customer witness backs them. Everything below is the engineering detail
behind those sentences.

## A human approval proves a pinned key signed it, not that the person saw the truth

**What you see:** `epi verify` says `Human approval: VERIFIED — alice@bank.com
… approved "refund REF-7"`.

**What is true:** that means a key **you** pinned as alice@bank.com signed an
approval of *this artifact's* decision, and that key is not the key that sealed
the run. It does **not** prove the person read the underlying data, that the
recorded run is truthful, that the key really belongs to Alice (pinning is a
human step done out of band), or that the approval is recognised on other hosts
(registries differ). An approval also cannot be forged without the approver's
private key, but anyone who can edit the file can append a **broken** review —
which turns the status to FAILED, deliberately fail-closed. It can block a run;
it can never create a `human_signed` record. See
[HUMAN-APPROVAL.md](./HUMAN-APPROVAL.md).

**Whether yours is affected:** any run where "a person approved this" is relied
on. Pin the approver's key yourself and read the fingerprint aloud; `--policy
strict` does not imply human approval — pass `--require-human-approval` too.

**Who can write `approval_source`.** It is a plain string in the step content.
The gateway demotes a client-supplied gateway label at its capture endpoints
(`/capture`, `/capture/batch`, `/capture/llm`, the proxy paths) to
`raw_api_unverified` and records it as `claimed_approval_source`, so only the
gateway's own approval route writes these labels there. But in an **SDK**
recording the agent writes its own steps, so it can write any label — including
`gateway_link_authenticated`. Treat `epi analyze`'s approval checks as
heuristics. The only cryptographic proof that a person approved something is
`epi verify --require-human-approval` with a signed approval from a pinned
approver key.

---

## A manifest with a duplicate JSON key is refused (red-team F-07; fixed in 4.12.0)

**What you saw (4.11.2 and earlier):** `epi verify` passed a `manifest.json`
that contained a duplicate JSON key.

**Why it mattered:** the Ed25519 signature is computed over the RFC 8785
canonical form of the manifest, not over its raw bytes, and in that form a
duplicate key collapses to its last value. A duplicate added after sealing left
the signature valid, while a consumer that resolves duplicates first-wins could
read a different `goal` or `decision` than the verifier did. It was a
display-layer divergence risk, not a signature bypass.

**What is true now (since 4.12.0):** EPI never writes a
duplicate key, so every verifier refuses one, at any depth, before anything
else is checked: `epi verify` (`EPIContainer.read_manifest`, exit code 1), the
browser viewer (`epi_viewer_static/crypto.js`) and epilabs.org/verify
(`website/js/epi-verify-core.js`). Tests:
`tests/test_manifest_duplicate_keys.py`.

**Still true:** insignificant whitespace sits outside the signature, which is
harmless because it cannot change any value.

---

## A .epi can no longer expand without limit (red-team F-22)

**What you see (before):** `epi verify` expanded whatever the archive declared.
The red team measured **524,637,162 bytes written out of a 957,623-byte
artifact (547x)** — enough to exhaust the disk of any machine that opens an
untrusted file.

**What is true now:** the container reader enforces an expansion budget, checked
against the ZIP **central directory** so nothing is expanded to make the
decision — a per-member uncompressed cap, a total uncompressed cap, and a total
expansion-ratio cap (`epi_core/container.py::_check_expansion_budget`). The same
file is now refused before a single member is expanded.

**Residual:** the guard is a policy, not a format limit. Operators can raise it
with `EPI_MAX_EXPANDED_BYTES`, `EPI_MAX_MEMBER_BYTES` and
`EPI_MAX_EXPANSION_RATIO` (a value of `0` or an unparsable value falls back to
the default). The defaults are deliberately generous: legitimate artifacts are
text/JSON and compress well under 50x.

---

## The key-name derivation is not case-normalised (red-team F-09)

**What you see:** nothing — this is fail-closed.

**What is true:** the signing path (`epi_core/trust.py:85`) derives the key name
from the public key string exactly as stored in the manifest, while the
verification path (`trust.py:125`) and the browser (`crypto.js:652`) derive it
from the lowercased hex. They agree only while the manifest stores lowercase
hex. A manifest with an uppercase `public_key` is **rejected** (signature
invalid), so this is a latent inconsistency rather than an impersonation path.

---

## A file with no step hash chain is not claim-ready (red-team F-13)

**What you see:** `epi verify` reports `facts.chain_ok = true` and, under
`--policy strict`, "All strict criteria met (Integrity, Identity, Completeness)".

**What is true:** for an artifact whose steps carry **no `prev_hash` links at
all**, the chain check passes *vacuously* — there is nothing to compare, so
nothing fails. Such a file proves nothing about the recorded **order**: a
producer could reorder the timeline, drop a step, and re-sign, and the file
would still verify. `strict` is documented as the claim-ready policy, so
certifying that file was an overclaim.

**Fixed:** `facts.chain_present` now reports whether the steps carry any chain
links at all. `--policy strict` FAILs a chainless file; `standard` WARNs
instead of printing a clean PASS.

**Whether yours is affected:** any artifact sealed before the chain existed
(spec < 4.4.x) that never carried `prev_hash` links. Check
`facts.chain_present`. Every current release seals a chained timeline, and all
4.6.x sample artifacts in `docs/assets/` are chained.

---

## Seal timestamp does not bind the signing key in pre-change seals

**What you see:** `epi verify` reports a `valid` seal timestamp with
`contents existed no later than T` and `key_binding: "contents-only"`.
**What is true:** seals made before the fix stamped the file on its unsigned
first pack, so at stamping time `imprinted_public_key` is `None`. The timestamp
proves "these contents existed no later than T", not "this signing key sealed
them by time T". New seals stamp the signed repack, so `imprinted_public_key`
is the sealing key and verify reports `key_binding: "key-bound"` with the key
fingerprint. See `docs/VERIFICATION_CONTRACT.md` (timestamps section) and
`epi_core/notarize.py`.
**Whether yours is affected:** check
`artifacts/notarization/notarization.json`: `imprinted_public_key` null means
contents-only. Old files are not upgraded and keep verifying exactly as before
(no FAIL for this); re-seal to obtain a key-bound timestamp.

## Sealed `controls_failed` may understate failures (4.4.1–4.4.6; fixed forward in 4.4.7)

**What you see:** `policy_evaluation.json` reports e.g. `controls_failed: 1`.
**What is true:** counting the `results` array in the same file gives 2
failed. When auto-extracted policy rules were merged alongside already-failing
baseline heuristics at pack time, the baseline failure count was reset instead
of preserved (`epi_core/container.py`, introduced in `e298bc97`, first shipped
in 4.4.1; 4.4.2 was withdrawn and pre-4.4.1 has no auto-extract path).

**Whether yours is affected:** open `policy_evaluation.json`. If
`policy_source` is `"auto_extracted"` (or `results` include
`auto_policy_check` entries), count the entries with `"status": "failed"`
and compare to the `controls_failed` header — if the header is lower, yours
undercounts. Pure-baseline files and pre-4.4.1 seals are unaffected.

**Can it be corrected? No — by design.** Fixing the number would change
sealed bytes and break the file's own signature. The artifact stays valid
and verifiable; only this header field understates. A format where a wrong
number in an old artifact *could* be quietly fixed would be a worse format.

Standing rule, beyond this bug: recount from `results`, never from the
header. A derived count is always weaker evidence than the thing it was
derived from. New seals from 4.4.7 report the true total.

## `epi_signature_valid` in the AGT helper now runs a real check (fixed)

`build_agt_log_data()` used to set `"epi_signature_valid":
bool(manifest.signature)` (presence only). It now calls
`verify_embedded_manifest_signature`. Independent of that helper, auditors
should still run `epi verify` on the artifact. The old presence-only
behaviour remains a reading risk on anything that consumed the helper
before this fix.

## Fixed in 4.8.0 (2026-10-30)

- **Tool-call decisions dropped by the SDK wrappers** - `wrappers/openai.py` and `wrappers/anthropic.py` copied only `role` and `content` off each response. A model that decided by calling a tool - which is how most agents act - was sealed as `content: null`, with the tool name and its arguments missing. Both now seal every `tool_calls` / `tool_use` block (id, name, arguments), the flat decision at the top of the step (`tool_calls` / `tool_uses`, with `arguments_parsed` when the payload is JSON), the served model (`served_model`), the provider request id (`response_id`), `system_fingerprint`, `created`/`stop_reason`, and the request settings that shaped the answer (`temperature`, `top_p`, `max_tokens`, `top_k`, `seed`, `tool_choice`, and the names/descriptions of the tools offered). `log_llm_call()` had the same defect and is fixed with it. Streaming was already partly covered and now records the same identity fields.
- **No structured decision step** - `agent.decision()` now takes `basis=` for the data the decision relied on, next to `decision` (outcome), `rationale` (reason) and `output` (structured result).

**Still a limit:** the wrapper records the model's *request* to call a tool. Whether the tool actually ran, and what it returned, is in the file only if the agent logs it (`agent.tool_call` / `agent.tool_result`, or a framework integration). The effect is still shown - a tool call with no recorded result is an incomplete-evidence finding under `--policy strict`.

## Fixed in 4.4.6 (2026-09-10 batch)

The following were gaps and are now fixed — kept here for audit trail:

- **Streaming pre_commit** — `openai.py`/`anthropic.py` streaming now emits `llm.pre_commit` with canonical `sha256(messages+model)` and TSA binding; `delta.tool_calls/reasoning` captured (was `delta.content` only)
- **Vacuous pre_hash** — `sha256(model+len+time)` replaced with `sha256(canonical_json(messages)+model)`
- **Trust ranking** — `UNSIGNED` now `LOW` not above `signed-unknown`; `32B/64B` sig/pubkey length enforced
- **Envelope trailing bytes & header transplant** — `extract_inner_payload` fails on extra bytes; `verify_integrity` cross-checks `header uuid/timestamp`
- **Viewer 4MiB cap** — outer viewer hash scans full gap, not `4MiB`
- **payload_hash stale** — recomputed after `viewer.html/VERIFY.txt/notarization`
- **Guardrails truncation** - the guardrails session (EPI Enterprise) used to truncate payloads at 2000 characters; full content is sealed now
- **Gateway defaults** — `epi gateway serve` (and direct uvicorn runs) default to `retention_mode full_content` and `proxy_failure_mode fail-closed`: full prompts and responses are stored. Pass `--retention-mode redacted_hashes` to keep hashes only. Streaming was rejected with `501` until `epi-enterprise` 1.3.0 with `epi-recorder` 4.12.0; it is captured now (see the gateway section).
- **SCITT fallback** — missing service key now `transparency_ok=None` not `PASS`
- **Billing** — unknown `price_id` now `ValueError` (empty keeps `hosted` compat)
- **Packaging** — `cryptography<51 typer<0.28 rich<16`, `setup.py` gateways, `docker 3.12`, `spec 4.4.3->4.4.5`, `.well-known` mirrors synced, demos re-sealed

---

## Pre-execution commitment (llm.pre_commit)

**Streaming calls on the legacy patcher path still skip pre-commit.**
`wrappers/openai.py` and `wrappers/anthropic.py` have emitted a streaming
`pre_commit` since 4.4.6; `patcher.py`'s legacy path still falls back to the
old behavior with no pre-commit entry and no warning. Do not assume every
streaming call has a commitment step.

---

## Hosted infrastructure (what runs where)

EPI Cloud runs on Cloudflare (Workers + D1 + R2 + Durable Objects); limits and
capacity math live in [CLOUD.md](./CLOUD.md). The old Render **login** is
retired — sign-in for the website and the CLI goes through EPI Cloud.

What still lives on Render (legacy hosted paths - not the account system, not
required to record or verify): the fallback `epi share` upload (Cloud serves it
by default), MCP HTTP hosting, opt-in telemetry/pilot signup URLs, the
keep-warm cron, and some `/api/*` Cloudflare proxies. Offline CLI verify works
regardless of any hosted service.

---

## Plans and billing

Cloud has a **free self-serve workspace**. Entitlements, in customer
relationships: Free 1; EPI Cloud 3 / 1,000 files a year (kept while
subscribed); EPI Approvals 3 / 1,000 files a year (kept while subscribed);
Enterprise as agreed. EPI Cloud is $300/month by card or invoice and works with
the free epi-recorder without an EPI Approvals licence (billing plan code
`cloud`). EPI Approvals is $500/month or $5,000/year for one company, by card
or by invoice on request, and includes EPI Cloud (billing plan code `startup`).
Enterprise starts at $20,000/year and adds the gateway, adapters and
guardrails. Verification is never limited or charged. (The legacy `free` /
`hosted` / `team` / `enterprise` hosted-check counters still exist in
`verify_portal/tier_gating.py` for the retired self-serve path; do not quote
them as current pricing.) Plan changes go through the Cloud founder admin page
and are audit-logged. Product rules: [CLOUD.md](./CLOUD.md).

---

## verification_class auto-population

**How it works:** `verification_class` (`recomputable` vs `attested_only`) is
computed in one place — `compute_verification_class()` in
`epi_core/schemas.py:15` — and applied two ways: the `StepModel`
`mode="before"` validator fills it on every construction from a dict
(`schemas.py:346-348`), and `epi_recorder/patcher.py` computes it explicitly
at step creation (belt and braces, with a local fallback that never returns
a silent `None`).

**What to know:** non-empty unknown step kinds default to `attested_only`,
never `None` (empty/missing `kind` yields `None` — a gap, not a silent
default). And `recomputable` requires the recorder to set
`epi_deterministic=True` on tool-like steps — i.e. the value is
self-attested. A sealed file from a 4.6.2 recorder carries the field on every
step (spot-check any `steps.jsonl`); pre-4.4.3 files may lack it. Treat the
field as the recorder's claim about re-executability, not a proof of it.

---

## Browser verification honesty

- **Authoritative verify** remains `epi verify` (CLI).
- Browser private check (`/verify/` mode device, home drop zone) uses Web Crypto
  Ed25519 when the browser supports it (Chrome/Edge). When it cannot, UI must
  show **pending / not verified** — never a green PASS for an unverified signature.
- Identity trust (KNOWN/HIGH) still requires CLI key pin / trust bundle; browser
  only proves signature-over-manifest when crypto works.

---

## Polyglot embedded viewer (display layer)

`.epi` envelope-v2 files are polyglots: a 128-byte header, outer viewer HTML
(for double-click in a browser), then a ZIP payload. The **ZIP payload** (steps,
manifest, `viewer.html` inside the archive) is sealed via `payload_sha256` and
`file_manifest` + Ed25519.

**Default is data-only.** `record()`, `epi demo`, `epi run` and `epi record`
seal a plain `legacy-zip` with **no** `viewer.html` member and no outer HTML, so
there is no display layer to forge; `epi view` regenerates the viewer locally.
Everything below applies to artifacts sealed with `--with-viewer`, or to
legacy/migrated envelope-v2 files that still embed a viewer.

**New artifacts** bind the outer viewer to the **signed**
`file_manifest["viewer.html"]` hash. Mutating CSS/JS/labels in the outer HTML
region fails `epi verify` (integrity mismatch on `__polyglot_viewer__`). The
envelope's `reserved_tail[0:32]` copy is unsigned; it only catches naive
corruption.

Through 4.6.1 the **in-file viewer** could still paint INTEGRITY VERIFIED after
an envelope failure (the live inner-ZIP check overwrote the baked verdict).
**4.6.2** made the viewer fail-closed (#141/#143): a baked envelope failure
cannot be upgraded to green. **4.6.3** made `epi verify` check the signed
`viewer.html` hash, so a consistent display-layer forgery now fails the CLI
too. Trust `epi verify`, not the colours.

**The header copy alone was not enough — and the docs said otherwise.** The
`reserved_tail[0:32]` value is unsigned and self-referential: it lives in the
same untrusted header as the bytes it describes, so an attacker who edits the
display layer can recompute it and the file looks self-consistent. Through
4.6.2, `epi verify` reported **PASS** for such a file, including under
`--policy strict`. The 4.6.2 release note claimed this was fixed; it was not.
`THREAT_MODEL.md` R1 and the `VERIFY.txt` shipped inside every artifact were
premature for 4.6.2.

**Fixed in 4.6.3:** the outer polyglot region is byte-identical to the sealed
`viewer.html` member, whose SHA-256 lives in the **signed** `file_manifest`.
`epi verify` now checks the outer region against that signed value, so a
display-layer edit fails even when the header copy is recomputed.

**Legacy envelope-v2 artifacts** whose signed `file_manifest` includes
`viewer.html` are covered by the same check, even when their
`reserved_tail[0:32]` is all-zero, so their outer display layer is **not
forgeable**. Artifacts from before 4.2.0, whose manifest predates the `viewer.html` entry, have no
signed binding for the display layer; the verifier says so rather than
claiming coverage. In a newer artifact, an unlisted `viewer.html` or `VERIFY.txt` fails. The earlier blanket claim that *all* legacy artifacts left
the display HTML unsealed is too broad in one direction and too narrow in the
other — the manifest entry is what decides.

**The viewer never paints a verdict it cannot support.** The double-click
polyglot page carries a pack-time *copy* of the manifest — taken before the
archive's `manifest.json` was re-signed, so it is a different, stale
pre-image — and the whole page is editable by whoever holds the file. A check
against that copy is self-consistent by construction. The viewer therefore
requires the **shipped** manifest bytes (from the archive) before it will
report a verdict, and otherwise shows a neutral **"INTEGRITY NOT VERIFIED
HERE"** instead of green. `epi view` injects a context built from the CLI's
own verification and still shows green for an intact file.

ZIP-internal `viewer.html` was already in `file_manifest`; the gap was only the
**outer** polyglot region used when a human double-clicks the file.

---

## Seats, SSO, hosted PDF

Not shipped. Pricing and tier gates must not claim them. Seats/SSO are consulting
or future product; PDF is CLI-only.

---

## Site mirrors

Production static source is **`website/`**. `scripts/sync_website.py` copies into
`site/`, `verify_portal/static/`, and `epi-official/`. `site/` is build output.
Stale mirrors after editing `website/` are a known ops hazard until sync runs.
See [WEBSITE.md](./WEBSITE.md).

---

## PyPI

Current release line: **4.13.3**, published on PyPI on 28 December 2026 (UTC)
through **Trusted Publishing**. Both files carry **PEP 740 attestations**; check with
`https://pypi.org/integrity/epi-recorder/<version>/<file>/provenance`
(HTTP 200). The `v4.11.0` tag was created by the Cut release workflow and is
**not signed** with the maintainer key (4.10.0 and earlier were); the
attestations still tie the files to this repository's workflow. The **4.6.3** wheel has **no
PEP 740 attestations** because it was uploaded with the project API token; its
provenance endpoint returns HTTP 404. It added signed display-layer
verification, the viewer fail-closed fix (#141/#143), and the pack-time viewer
/ prohibition-guard fix (#145). The published **4.6.2** wheel does **not**
include the 4.6.3 verifier fixes. **4.4.1** remains on PyPI (not yanked) and
still truncates sealed strings at 2000 characters. **4.4.2** never reached
PyPI. **4.4.3+** seals full payloads (`content_truncated=false`; verify FAILs
when `true`, WARNs when absent).

---

## Canonicalization migration (4.4.1)

**Pre-4.4.1 artifacts used `json.dumps(sort_keys=True)`; 4.4.1+ uses RFC 8785 (JCS).** JCS differs on number formatting (`1.0` → `1`) and ensures cross-implementation agreement with TRACE (`agentrust-trace` `rfc8785`). Old artifacts would fail if re-hashed with JCS.

**Verifier dispatches by `manifest.spec_version`:** `<4.4.1` → legacy json sort_keys, `>=4.4.1` → JCS, `1.x` → CBOR. No trial — one path per artifact. Legacy path emits `Verified via legacy canonicalization (spec_version=X <4.4.1)` warning. New artifacts must be sealed with `rfc8785>=0.1.4` (hard dep — broken install raises, never silently diverges). Notarization payload (RFC 3161) also uses JCS for new artifacts; old timestamps remain over old bytes.

---

## Bytes that the signature does not cover

The signature covers `manifest.json`, and through its list of fingerprints every part that was in
the file when it was sealed. It cannot cover the wrapping: the header of the envelope, the page in
front, the bookkeeping of the ZIP archive, and what people add afterwards. So `epi verify` and the
checker on [epilabs.org/verify](https://epilabs.org/verify/) compare the wrapping with the signed
part. A file fails when the wrapping says something else, or anything more.

**Up to 4.13.1 they did not look at all of it.** A page or a text could stand between two parts of
the archive, in a folder entry, behind the end of a name, or in front of a file that was sealed
without a page, and the file was still called unchanged. No signed content could be changed that
way: a changed step, decision or approval failed before, too. With a later version, or on the
website, such a file fails.

What still is not covered:

- **A few numbers of the archive.** For each part the version of the ZIP format, the file rights and
  a "this is text" hint may differ, a few bits each, and up to seven unused bits at the end of a
  packed part. In the header of an envelope it is the fraction of a second of the time. No text fits
  in any of them, and no EPI tool shows them. The signed `workflow_id` and `created_at` stand in
  `manifest.json`; the header's copies must agree with them. An independent time comes from the
  RFC 3161 time stamp, never from the header.
- **What is added after the seal.** Anyone can add or remove a review (`review.json`,
  `review_index.json`, `reviews/*.json`), its time stamp (`review_timestamps/*.json`) and the receipt
  of a public log (`artifacts/scitt/statement.cbor`, `receipt.cbor`). Any other name fails. A review
  carries a signature of its own: `epi verify` says who signed it, or that no person did. A note
  without a signature that somebody puts there does not make the file fail.
- **Words behind an old page.** In a file with a page made before 4.12.8, a browser that opens the
  file shows the archive as unreadable characters under the page. Something added there that a
  browser would show as a page fails. Plain words without any HTML do not.
- **Other tools.** This is what `epi verify` and our checker look at. A ZIP program, a browser or a
  library shows whatever is in the file. The small helper in
  [docs/epi-verifier](./epi-verifier/README.md) does not look at the wrapping.

Which byte belongs to what, tried out bit by bit:
[BYTE-SWEEP-APPENDIX.md](./BYTE-SWEEP-APPENDIX.md).

---

## TRACE `policy.bundle_hash` is not a Cedar hash

TRACE specifies `policy.bundle_hash` as the SHA-256 of the Cedar policy bundle that governed the session. EPI does not ship or evaluate Cedar. `epi export trace` hashes sealed `policy.json` (fallback `policy_evaluation.json`) and sets `policy.enforcement_mode` to `"declared"`. That is an honest binding to authored policy bytes, not a claim that a Cedar engine ran. Reviewers should not treat the field as a Cedar digest.

`appraisal.status` is always `"none"` on export — we have not issued a TRACE verifier judgment.

---

## Capture completeness vs seal integrity

The seal proves that a `.epi` file was not altered **after** it was sealed. It does not prove that every LLM call, tool call, or subprocess was recorded. In-process `record()` is self-attestation. Prefer the gateway proxy (fail-closed) when that distinction matters.

The gateway complements `record()` — it does not prove artifact completeness:

- It only witnesses **LLM traffic routed through the proxy** (`/v1/chat/completions`, `/v1/messages`). Tool calls, approvals, and decisions are still recorded in-process and are exactly what the completeness check audits.
- **Streaming is captured** (`epi-enterprise` 1.3.0 and later, on an `epi-recorder` release that includes `epi_core.operation_identity`). The request record is fsynced before the upstream is contacted, each response group is appended to `events/streams/<stream_id>.jsonl` and fsynced **before** those bytes are forwarded, and the stream ends with exactly one terminal outcome (`completed`, `provider_error`, `timeout`, `cancelled`, `capture_failure`, `interrupted`). A crash recovers as `interrupted`, never `completed`. On 4.11.2 and earlier, which have no `epi_core.operation_identity`, a streaming request returns `501` with an upgrade message; the journal and health endpoints work there. From 4.12.0 onward streaming is captured as described. What streaming capture still does not establish is listed below.
- Capture was **async-enqueued**: accepted events lived only in the worker's in-memory queue until a batch flush (50 events or 2 s), and spool batches were written with a plain `open("w")`, so a crash in that window could lose the queue and a crash mid-write could leave a batch that startup replay quarantined as corrupt.
  **Fixed in `epi-enterprise` 1.3.0 (durable gateway journal).** Accepting an event now appends it to `<storage>/events/journal.jsonl` and `fsync`s before the request is answered, and spool batches are written to a temp file, `fsync`ed, and atomically renamed. On start the journal is replayed after the spool. Recovery is **at-least-once with dedup by `event_id`**, not exactly-once: an event can be delivered twice across a crash boundary and is dropped by the `INSERT OR IGNORE` on the events table. Artifacts written by older gateways still carry the original gap.

## Gateway journals: what they now guarantee, and what they do not

**What is now true** (`epi-enterprise` 1.3.0 and later; verified against `epi-recorder` 4.11.2 and 4.12.0):

- A response that says `X-EPI-Capture-Status: captured` in fail-closed mode means the event was fsynced to the journal before the response was sent. A crash immediately after does not lose it.
- A journal write failure makes the enqueue raise, so the route returns `502` with `X-EPI-Capture-Status: failed-closed` instead of acknowledging an event it could not persist.
- A torn tail record (the append never returned, so it was never acknowledged) is skipped and counted; earlier records are recovered.
- Spool batches are atomic: a crash mid-write leaves a `.tmp` file that is removed on start, never a half-written `evidence_*.json`.

**What it still does not prove:**

- **Coverage.** The journal proves accepted events are durable, not that every action was sent to the gateway. Traffic that bypasses the proxy is still invisible; that is the capture-scope question, not a durability one.
- **Exactly-once.** Delivery is at-least-once with idempotent ingestion. A duplicate can be attempted across a crash boundary; `event_id` dedup prevents a duplicate row, but no component claims exactly-once delivery.
- **Integrity of the upstream exchange.** The journal stores what the gateway recorded, not proof of what the provider actually returned.
- **Streaming capture does not widen coverage.** It records streams that pass through the proxy, per committed group, and records the outcome. Traffic that never reaches the proxy is still invisible, and delivery is at-least-once with `event_id` dedup, not exactly-once. Compressed upstream streams are forwarded but not parsed (`accept-encoding: identity` is forced for the proxy path).


## RFC 3161 timestamps are validated by `epi verify` (fixed in 4.6.0)

Until 4.6.0 the sealed artifact recorded a timestamp token and its `genTime`, but **the verifier did not validate the token's CMS signature, certificate chain, or that its `messageImprint` matches the sealed bytes**. Since 4.6.0 `epi verify` validates all three offline against pinned roots, and a failing new-scheme token FAILs verification. Pre-4.6 tokens report `legacy` (presence only, never a failure).

Remaining timestamp limitations (all still true):

- **No revocation checks.** Validation is fully offline: a compromised TSA key or a revoked TSA certificate is not detected. The check assumes the TSA's private key was not compromised and its clock was honest.
- **Legacy tokens attest nothing checkable.** Files sealed before 4.6 keep their previous verdict; the token is an unverified corroborating field.
- **The browser viewer does not validate.** It reports presence only and names `epi verify` as the only validation place.

## A seal does not wait indefinitely for a timestamp

Seal-time timestamping is bounded to about **3 seconds** (one service attempt,
`EPI_TSA_TIMEOUT`; `EPI_NOTARIZE=0` turns it off). When the TSA does not answer,
the seal is written without a token: `epi verify` reports `Timestamp: none`, the
artifact remains valid, and the run summary says the fallback happened. A token
is never fabricated or attached after sealing.

Low latency **and** a guaranteed token on every record cannot both hold for an
in-seal RFC 3161 token: a token that is part of the sealed bytes must exist
before those bytes are signed. Getting both would need a detached timestamp
proof (a separate, later token bound to the sealed hash) — a format decision,
not a timeout tweak, so it is not implemented here. If a witness is configured,
its `received_at` already gives an independent "sealed no later than" time even
when the TSA was unavailable.

## Historical step-content truncation (through 4.4.1)

Through **4.4.1** (last PyPI release before 4.4.3), `RecordingContext.add_step` shortened strings in sealed `steps.jsonl` at **2000 characters** (`[...truncated: N chars total]`). **Every `.epi` sealed with that recorder may be missing the tail of long prompts and responses.** Those files are not complete transcripts.

**4.4.2** sealed full payloads and added `manifest.content_truncated`, then was **withdrawn** (GitHub Release and tag removed) before PyPI: the new field’s JSON `null` broke Ed25519 for artifacts sealed before 4.4.1.

**4.4.3** is the first PyPI release that seals full step payloads, truncates only in the viewer, sets `content_truncated=false` on new seals, **FAIL**s verify if the flag is `true`, and **WARN**s when the field is absent (everything shipped through 4.4.1).

---

## Card-number redaction is a checksum guess (changed in 4.12.11)

A bare 15- or 16-digit number is redacted as a card only when it passes the
Luhn checksum, or when its field is named like `card_number`. Both kinds of
mistake remain possible:

- **A mistyped card number can stay in the file.** Written without separators
  in free text, it fails the checksum and is kept.
- **An amount can still be hidden.** About 1 in 10 arbitrary 15/16-digit
  numbers pass by chance. Record exact amounts as fixed-width hex
  ([USER-GUIDE.md](./USER-GUIDE.md)).

A standard UUID (8-4-4-4-12 hex digits) is never redacted as a card or Aadhaar
number (since 4.12.12). Through 4.12.11 about 1 in 660 random UUIDs lost some
digits. A UUID joined directly to other letters or digits (`id00000000-...`)
is not recognised; separate it with a space, `-`, `_` or `:`. Any
number written in exactly this shape is treated as a UUID.

Through 4.12.10 every bare 15/16-digit number was redacted. A value redacted
in an existing file cannot be recovered.

## Release rule: strict mode for deliverables

Release deliverables (claims, insurer/bank/audit handoff, release gates) must use:

```bash
epi verify run.epi --policy strict --witness-log received.jsonl
# add --require-timestamp only if the vendor seals with a reachable timestamp service
```

`--policy strict` FAILs unknown/unpinned sealers, unsigned artifacts, integrity
failure, truncated payloads, and incomplete evidence (e.g. a `tool.call` with
no `tool.response`). Scripts must rely on the exit code with
`--policy strict`: a strict WARN exits `2` (not proven), a strict FAIL
exits `1`. `standard` WARNs on unknown sealers by design
(valid seal · not org pin) — never claim-ready. The `--policy` help text and
`docs/VERIFICATION_CONTRACT.md` list every verdict; the browser verifier never
ranks above the CLI for the same bytes.

**Manual runs and `--policy strict`:** a run recorded only with bare
`log_step("tool.call", …)` / `log_step("tool.response", …)` pairs carries no
operation identity, so event completeness is only name-based and
`--policy strict` can never pass it (exit 2), whatever `capture_scope=`
declares — including invented surface names such as `agent.<name>`, which
are not observable for a manual run (`tests/test_strict_manual_runs.py`
proves all three: bare pairs → exit 2 name-based; an invented surface →
exit 2, declaration unmet/not instrumented). A manual run *can* satisfy strict: record pairs
with the `agent.tool_call()` / `agent.tool_result()` helpers (which mint
`epi-operation/v1` identity), declare `capture_scope=["agent framework"]`,
and verify with a pinned sealer — that path passes strict with exit 0.

Recording gaps that survive this rule (no silent completeness claim):

- SDK `record()` is self-attestation; gateway witnesses LLM proxy traffic only.
- Gateway streaming is captured per committed group (`epi-enterprise` 1.3.0):
  the journal bounds are the remaining limit, and coverage of traffic that never
  reaches the proxy is still not established.
- Legacy artifacts: pre-4.4.3 truncation (WARN), `controls_failed` undercount
  4.4.1–4.4.6 (recount `results`), all-zero viewer-hash polyglots **without** a
  signed `viewer.html` manifest entry (display layer not integrity-covered;
  with the entry, 4.6.3 verifies it), SCITT presence-only, pre-4.6 TSA tokens
  legacy/presence-only.

---

## Customer witness limits

With `EPI_WITNESS_URL` (or `witness_url=`) configured, every seal is reported
at seal time to endpoint(s) the customer controls (`docs/WITNESS.md`). Every
seal also carries a signed sequence number and a link to the previous seal, so
`epi witness audit received.jsonl` can show a missing number, a fork (two
different seals with one number), a broken link, or a tail gap against a
signed heartbeat.

What this still does **not** prove:

- A decision that was **never sealed at all** is invisible, except through the
  heartbeat's count and what the customer already knows happened.
- A vendor who **never runs `epi witness heartbeat`** can hide the final seals
  of a chain; the middle of a chain is still visible.
- A **vendor-declared burn** ("number 57 was allocated but never sealed") is
  not verifiable. `epi witness audit` reports it as a warning, never as clean,
  and `--strict` fails it; a high or rising burn rate is a question for the
  vendor, not a proof.
- A key used on a second machine (or a wiped ledger) starts a **new chain**.
  That is shown as a warning, not hidden — but two chains are not merged into
  one history.
- Seals made in the **browser** ("Sign & seal") have no local ledger and are
  **unsequenced**; they are listed as such, never as errors.

The witness still only proves **what was sent**: the vendor can choose not to
send a seal, and a seal covers only what was recorded. A missing witness entry
for a case the customer knows happened is itself evidence — ask the vendor why.
The payload is hashes and counts only (no content); the goal is included
only with `witness_include_goal=True`.

## Pre-action approval limits

A signed pre-action approval (`docs/HUMAN-APPROVAL.md`) proves that a pinned
approver signed one exact tool call, and — with `--witness-log` — that the
customer received the request, approval and execution receipts in that order.

What it does **not** prove:

- **Only gated actions are covered.** The gate only sees calls routed through the
  interceptor. Code that calls the tool directly, or a tool wrapped without a
  gate, is invisible. Gating at a chokepoint narrows this; it does not close it.
- **The approver approves `args_display`.** Secret fields are redacted and listed
  under `redacted_fields`; their exact values are approved blind. A free-text
  `vendor_description` is a vendor claim, labelled as such, never the approved
  arguments.
- **The gate proves what the gate saw.** Arguments passed to the underlying
  function by code outside the interceptor are not covered; the approval binds
  the normalized arguments the gate evaluated.
- **A colocated key is flagged, not prevented.** If the approver's private key is
  readable from the agent host, verification labels the result "approver key on
  agent host — not independent" and `--require-pre-action-approval` fails it.
  A dishonest vendor could hide that flag in its own steps; signing on a host the
  agent cannot read is the real separation.
- **`EPI_AUTO_APPROVE=1` is not a person.** It is recorded as
  `auto (not a person)` and never satisfies human verification.
- **A phone or laptop does not show what it signs.** With a passkey the device
  checks its owner (Face ID, fingerprint, PIN) and signs what the page gave it. The
  request, the answer and the changed values are inside the signature, but the
  person read them on a page of the company's own approvals server. Somebody who
  controls that server could show one thing and have another signed.
- **Reading times are the company's own.** How long a page was open and which
  documents were opened are counted and signed by the approvals server. They show
  what was on the screen, not that somebody thought about it.
- **A missing "no" leaves no trace in one file.** Whoever hands you a file can leave
  out the newest approval record. Compare with your witness log, or ask for the
  approvals server's list for the period.
- **The approver's clock is not independent** unless the response is witnessed
  or carries an RFC 3161 timestamp; verification prints the basis.
- **The demo is the worked example, with one honest seam.**
  `epi demo --with-approval` records the manager's approval request and
  response *before* the refund decision (same `approval_id`,
  `demo-refund-ORD-9001`) and ships an `approval_guard` rule requiring that
  approval before `approve_refund`; with the flag the rule grades `passed`.
  The signature itself is necessarily made after sealing — that is how a
  real approver's per-request signature works too (they sign the sealed
  record) — and the demo's approver key is a throwaway pinned only inside
  the demo directory, so it proves the mechanics, not a real person's
  sign-off. Without `--with-approval` the demo is unchanged: no approval
  steps, no demo rulebook.

## Signed release limits

A signed release record (`docs/RELEASES.md`) pins the components a decision
may use and `epi verify --release` compares what EPI observed. It does not
prove the decision was correct, and it cannot see everything:

- **Only observed components are compared.** Code that runs outside the
  instrumented path, an unobserved prompt, retrieval data, a feature flag or a
  model alias can differ from the release without being noticed. Anything EPI
  did not see is shown as "not observed (declared only)", never as a match.
- The runtime **`policy` component is the `epi_policy.json` EPI loaded**, not
  the vendor's business logic, weights or prompts unless they are passed in.
- A matching **model id** is a label, not proof the provider served the same
  weights or that the same model answered every call.
- **Ordering** uses an RFC 3161 time, the customer witness `received_at`, the
  seal sequence, then the vendor clock, in that order, and prints which one it
  used. Only the first two are independent of the vendor.
- An **approval** proves a pinned key signed this exact release digest; it
  does not prove the person saw the truth. Approvals are added after sealing,
  so a decision whose threshold was only met later is reported as `APPROVED
  AFTER USE`, never as a clean match.
- A **dirty** release (uncommitted code) can never match. A release is not a
  deployment record: it does not prove the matching build is what production
  actually runs.

---

## Last updated

2026-12-28 — `epi verify --require-pre-action-approval` fails when no approval is recorded (4.13.3; affected 4.10.0 to 4.13.2). Asking a person for approval is no longer reported as an approval over a limit, and a reason never hides one. OpenAI `.stream()` works while recording (4.13.3).
2026-12-26 — bytes that belong to nothing signed no longer pass inside a signed file (4.13.2). `epi verify` in versions up to 4.13.1 did not report them.
2026-12-25 — a field or a viewer that nobody signed no longer passes inside a signed file (4.13.1). `epi verify` in versions from 4.0.2 to 4.13.0 did not report it.
2026-12-24 — text inside a file can no longer change what the viewer page shows, and the page runs no script but its own (4.13.0). `epi view` before 4.13.0 has this weakness; `epi verify` does not.
2026-12-24 — approvals signed on a phone or laptop, and signed permissions, are checked offline (4.13.0). Asking for an approval is EPI Approvals, in the licensed package.
2026-12-24 — approvals count only for their signer and for the action the person saw (4.12.13). Versions 4.10.0 to 4.12.12 could show an approval that was not one.
2026-12-23 — standard UUIDs are no longer redacted as card or Aadhaar numbers (4.12.12).
2026-12-23 — card-number redaction uses the Luhn checksum for bare numbers (4.12.11); both remaining kinds of mistake documented.
2026-10-22 — red-team F-01/F-02: display layer bound to the signed `file_manifest`; viewer no longer paints a verdict it cannot support. Red-team F-13: `--policy strict` FAILs a file with no step hash chain.
2026-10-11 — customer witness on every seal (`epi-witness/v1`, outbox + `epi witness flush/status`, `epi verify --witness-log`).
2026-10-10 — RFC 3161 offline validation in `epi verify` (4.6.0): imprint, CMS signature, critical timeStamping EKU, chain to pinned roots; legacy tokens presence-only; no revocation checks; viewer still presence-only.

2026-09-14 — RFC 3161 display honesty (viewer + CLI neutral, no green tick); timestamp + gateway completeness documented as unverified.

2026-08-29 — unsealed header 0–3/16–39 documented; header vs sealed manifest authority; Level 0 TRACE; offset-658 both 4.4.0/4.4.1 FAIL

2026-08-01 — residual fix-before-PyPI: hosted plan key, dual-mode verify,
browser Ed25519 honesty, contact route de-dup, product-first home, release hold.

- **Seal numbers are per customer.** A gap means a seal was withheld from
  that customer's log; it says nothing about another customer's sequence.
  Old files sealed before the audience split carry one chain and are audited
  exactly as they were.
