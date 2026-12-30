# EPI CLI Reference (v4.13.4)

**Version:** 4.13.4  
**Primary entrypoint:** `epi`  
**Docs map:** [README.md](./README.md)

> **Paid commands.** `epi approvals`, `epi approval`, `epi oversight`, `epi release approve`,
> `epi review <file> approve`, `epi audit`, `epi annex`, `epi notify`, `epi enterprise`,
> `epi chat`, `epi connect`, `epi gateway` and `epi integrate` ship in the private `epi-enterprise` package and require a
> signed offline licence. The free CLI records, seals, verifies, views, shares,
> pins approver keys (`epi approvers`), checks every approval in a file and checks the
> customer's own org bundle. In one line: recording and checking is free, people signing off is paid.

---

## Start Here

**How to use it:** [USER-GUIDE.md](./USER-GUIDE.md) · **Auditors:** [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md) · **Cloud:** [CLOUD.md](./CLOUD.md)

Start with `epi demo` if you want to capture one AI run from Python, open it in the browser, and verify the resulting `.epi` artifact in minutes. The first browser screen is case-first: it leads with decision, review state, trust, and the evidence trail instead of a setup dashboard.

`epi demo`, `epi run`, `epi record` and the SDK's `record()` seal a **data-only** `.epi` by default: a small plain ZIP (no embedded HTML viewer). Add `--with-viewer` (or `record(..., with_viewer=True)`) to embed the self-opening HTML viewer instead. Both forms verify identically with `epi verify`, and `epi view` opens either one.

To share a sealed run with a customer reviewer (EPI Cloud; a free workspace is enough to share):

```bash
epi cloud login
epi demo
```

Then create a customer-scoped trust link on `https://cloud.epilabs.org`.

For an org kit + auditor pack on a local file:

```bash
epi enterprise setup
epi enterprise pack your-run.epi
```

If you already have exported Microsoft Agent Governance Toolkit evidence, start with:

```bash
epi import agt examples/agt/sample_bundle.json --out sample.epi
epi verify sample.epi
epi view --extract review sample.epi
```

You can also point the same command at a raw AGT evidence directory or an EPI-owned AGT import manifest:

```bash
epi import agt examples/agt/evidence-dir --out sample.epi
epi import agt examples/agt/manifest-input/agt_import_manifest.json --out sample.epi
```

If you are not in the repo checkout, replace the sample path with your own exported AGT bundle, evidence directory, or import manifest.

If you prefer zero local setup for **checking** a file, use the hosted verifier at
<https://epilabs.org/verify>. Recording and sealing still run locally.

`epi view` is the canonical EPI case review experience. Older desktop viewer projects remain legacy/internal compatibility surfaces and are not the recommended front door.

---

## Core Commands

| Command | Purpose |
| --- | --- |
| `epi demo` | Start the sample refund workflow and open the case-first investigation flow in the browser. Recommended first run. Seals data-only by default; `--with-viewer` embeds the self-opening HTML viewer. When logged into EPI Cloud, also pushes and reports witness status honestly. `--with-approval` adds a signed human approval made with a demo manager key; `--no-run` and `--no-verify` skip those steps; `--demo-script <path>` (default `demo_refund.py`) names the script it writes and runs. It records with operation identity and declares `capture_scope=["agent framework"]`, so after `epi keys trust default` the demo file passes `--policy strict` (exit 0). |
| `epi cloud login` | Connect this computer to EPI Cloud (device code at `/auth/device`). Alias: `epi auth login`. `--auto-push` / `--no-auto-push` (default off, kept across logins) uploads every sealed run. `epi auth status` (alias of `epi auth whoami`) shows the workspace, customer, auto-push and witness state; `epi auth logout` clears it locally. |
| `epi cloud push` / `flush` / `outbox` / `status` / `use` | Check a selected `.epi` offline, then upload it to EPI Cloud (tab Records) (an altered or badly signed file is refused); a bare filename such as `epi cloud push demo` resolves inside `./epi-recordings/` like `epi verify` and `epi share`. Retry queued auto-push uploads; list them; show workspace status; switch customer (API-key logins; a browser login switches by running `epi cloud login` again). `epi cloud push --sample N` pushes about N% of runs, chosen deterministically by file hash. |
| `epi cloud keys push\|list\|revoke\|unrevoke` | Register and list **public** keys only (`*.pub`). Informational registry — not a pin. Revoke/unrevoke need a workspace owner. |
| `epi cloud storage show\|set\|test\|flush` | Customer-owned bucket metadata; credentials never leave this machine. `set` needs a workspace owner. |
| `epi enterprise setup` / `pack` / `capabilities` | EPI Enterprise: evidence kit (org trust scaffold + auditor pack). |
| `epi import steps <input> --out <file.epi>` | Seal a step log you already have — `.jsonl`/`.ndjson`, a JSON array, or `.csv`/`.tsv`. Each record needs `kind`; `timestamp` is optional (import time is used and declared if missing). Rebuilds the hash chain at import. |
| `epi import agt <input> --out <file.epi>` | Convert exported AGT evidence into a portable `.epi` Decision Record from a bundle JSON, evidence directory, or AGT import manifest. (`epi import agt-raw` is the deprecated older form; use `epi import agt`.) |
| `epi run [script.py]` | Record a Python workflow that already emits EPI steps (prompts for a script if omitted). Data-only by default; `--with-viewer` embeds the HTML viewer. `--goal`, `--notes`, `--tag` (repeatable), `--metric key=value` (repeatable) and `--approved-by` go into the manifest; `--capture-scope <surface>` (repeatable, or `EPI_CAPTURE_SCOPE`) declares the capture scope for a strict PASS; `--no-verify` skips the post-seal check and `--no-open` does not open the viewer. |
| `epi record --out <file.epi> -- <cmd...>` | Record an arbitrary command with an explicit output path. Data-only by default; `--with-viewer` embeds the HTML viewer. `--capture-scope <surface>` (repeatable, or `EPI_CAPTURE_SCOPE`) declares the capture scope. |
| `epi view <file.epi>` | Open a Decision Record in the browser review view. |
| `epi verify <file.epi>` | Verify Decision Record integrity, signature, identity pin and policy. Auditors: `--policy strict --witness-log received.jsonl`. |
| `epi share <file.epi>` | Upload a hosted browser link for a portable Decision Record. |
| `epi migrate <file.epi> --out <new.epi>` | Convert between legacy ZIP and envelope `.epi` container formats. |
| `epi init --github-action` | Create a starter demo and optional CI evidence workflow. |
| `epi integrate <target>` | EPI Enterprise: generate safe examples for pytest, LangChain, LiteLLM, OpenTelemetry, AGT, or guardrails. |
| `epi telemetry status|enable|disable|test|dashboard` | Manage privacy-first opt-in telemetry and pilot signup; `dashboard` opens the telemetry dashboard in your browser. |
| `epi analyze <file.epi>` | Show fault-analysis output without opening the case view. A file changed after sealing is refused with exit 1 (use `--allow-tampered` for forensics; still exit 1). `--fail-on-not-checked` exits 1 when a rule never applied to the run; `--fail-on-fault` exits 2 when faults are found; `--json` prints a JSON object including `integrity_ok`. |
| `epi ls` | List local recordings. `--sort date\|name\|size`, `--tag <tag>`, `--signed` (signed only), `--failed` (only files that fail the integrity check). |
| `epi status` | Project health from the project root: policy, recordings, signing key and the last fault verdict. |
| `epi export-html <file.epi> [-o out.html]` | Write a standalone HTML copy of a `.epi` that opens in any browser with nothing installed. |
| `epi associate` | Register file association support. Best used as a repair or developer path on Windows. |
| `epi unassociate` | Remove file association support. |
| `epi doctor` | Run self-healing diagnostics. `--gateway <url>` also checks a running gateway. |
| `epi keys generate` | Generate an Ed25519 signing key pair. |
| `epi keys link --uri <vault-uri>` | Sign with an Ed25519 key held in an HSM, AWS KMS or Google Cloud KMS. See [KEY-CUSTODY.md](./KEY-CUSTODY.md). |
| `epi keys list` | List signing key pairs. |
| `epi keys export [--format hex] [--out <path>]` | Export a public key as base64 (default) or hex; `--out` writes the PEM to a file. |
| `epi keys trust <file> --name <name>` / `--from-did <did>` / `--from-cloud <slug>` | Pin a public key (PEM, `did.json` or base64 file, a did:web DID, or a Cloud registry key **after** confirming the fingerprint with the sender). Pinning from an `.epi` or `--from-cloud` also needs `--fingerprint "<confirmed fingerprint>"`; with any source, a key that does not match `--fingerprint` is refused and nothing is pinned. Cloud listings are not pins by themselves. |
| `epi keys revoke <name>` / `unrevoke <name>` | Revoke a pinned key, or undo the revocation. |
| `epi keys trust --from-did did:web:<domain>` | Resolve a vendor's did:web document once and pin its key. |
| `epi keys did --domain <domain>` | Write a `did.json` publishing this machine's key under your domain. |
| `epi policy` | Create, explain, and validate `epi_policy.json` rule files. `init --from <run.epi>` drafts rules from names seen in a real run; `show --fingerprint` prints the rulebook fingerprint. |
| `epi policy test <files...>` | Re-grade sealed runs against the current rulebook (read-only); `--strict` also fails rules that never apply, `--json` for machines. |
| `epi witness status` / `flush` / `drop` | Vendor side: inspect, retry or remove seal reports queued for a customer witness endpoint. |
| `epi witness serve` | Customer side: run the witness receiver that records every seal report (`--out received.jsonl`). |
| `epi refresh-viewer <file.epi>` | Vendor side: regenerate the embedded viewer of your own sealed file and re-sign it with your key. Refuses altered files and files sealed by someone else's key. Stays `WITNESSED`. |
| `epi review <file.epi>` | Confirm or dismiss policy-grounded issues and save human review notes. |
| `epi review <file.epi> approve` | EPI Approvals (paid): a person signs a human approval of a specific decision. See [HUMAN-APPROVAL.md](./HUMAN-APPROVAL.md). |
| `epi approvers add` / `list` / `remove` / `keygen` / `link` | Pin human approvers (separate from trusted signer keys) and hold their keys. |
| `epi scitt register <file.epi> --service <url>` | Register a sealed file with a SCITT transparency service (self-issued local receipt without `--service`). Registration contacts the service you chose; verification never does. |
| `epi scitt trust <url> --key <hex\|path>` / `--fetch` | Pin a SCITT service's key locally — the only way its receipts verify as VERIFIED. `--fetch` is the only key fetch anywhere and requires fingerprint confirmation. |
| `epi scitt trusted` / `untrust <url>` | List or remove pinned SCITT services. |
| `epi scitt verify <file.epi>` | Check the SCITT receipt in a file: statement signature, payload bound to the manifest hash, receipt and service signature. |
| `epi scitt anchor <file.epi>` | Anchor an already-sealed file to a SCITT service afterwards (`--service` or `EPI_SCITT_URL`, or `--local`). |
| `epi verify <file.epi> --require-human-approval` | FAIL unless every sealed approval request has a human-signed approval, or a case-level approval. |

### Advanced / operator commands

| Command | Purpose |
| --- | --- |
| `epi gateway serve` | Start the EPI Enterprise capture gateway. Shipped in `epi-enterprise`, not in the free package. |
| `epi gateway export` | EPI Enterprise: export one shared gateway-backed case to a portable `.epi` Decision Record. |
| `epi export trace <file.epi>` | Emit a TRACE v0.2 log-import Trust Record bound to the `.epi` hash. Signing: `--key` → sealing key → `TRACE_PRIVATE_KEY_PEM` → ephemeral. A **signed** export also requires `--transcript-uri <durable URL>`; add `--no-sign` for a local unsigned record. Embedded `cnf.jwk` proves internal consistency, not a trusted issuer. `policy.bundle_hash` hashes `policy.json`, not Cedar (`enforcement_mode: declared`). `appraisal.status` is `none`. |
| `epi connect open` | EPI Enterprise: start the local browser review workspace and connector bridge together. |
| `epi connect serve` | EPI Enterprise: run only the local connector bridge for the browser Setup Wizard. |

### Commands documented in their own guides

| Command | Purpose | Guide |
| --- | --- | --- |
| `epi witness audit <received.jsonl>` | Find seals the vendor never reported: gaps, forks, broken links, tail gaps (`--strict` also fails on declared burns and new chains). | [WITNESS.md](./WITNESS.md) |
| `epi witness report` | What the customer's witness knows, by case. | [WITNESS.md](./WITNESS.md) |
| `epi witness heartbeat --key <name>` | Send a signed "sealed up to #N" report through the witness outbox. | [WITNESS.md](./WITNESS.md) |
| `epi witness check --link "<share link>"` | Audit a hosted witness with the link that a company sent you: the signed total of each day, the hash chain, the public log (Rekor). Offline: `--offline --chain <chain.jsonl> --checkpoints <checkpoints.json>` (`--export <export.jsonl>` optional); `--allow-http` for local trials only. Needs 4.13.2 or newer. | [WITNESS.md](./WITNESS.md) |
| `epi release create` / `history` | Seal a release record; list releases with who approved them. `epi release approve` is EPI Approvals (paid). | [RELEASES.md](./RELEASES.md) |
| `epi policy profiles` / `lint` | List built-in policy profiles; check a policy for semantic errors. | [POLICY.md](./POLICY.md) |
| `epi export agt <file.epi>` | Export a sealed file to AGT-style audit JSON. | [AGT-EXPORT.md](./AGT-EXPORT.md) |
| `epi agt receipt` | Generate or verify a signed EPI evidence receipt for AGT. | this page (`epi agt receipt --help`) |
| `epi org bundle issue` / `verify` | Issue an org trust bundle version; check a file's org identity against a bundle, offline. | [ENTERPRISE-EVIDENCE-PLAYBOOK.md](./ENTERPRISE-EVIDENCE-PLAYBOOK.md) |
| `epi identity register` / `export` / `import` | Map local agent names to DIDs in `~/.epi/identity_map.json`; export or import that map. | this page (`epi identity --help`) |
| `epi global install` / `uninstall` | Turn auto-recording on or off for every Python process in this environment. | this page (`epi global --help`) |

---

## `epi cloud`

Optional. Requires an EPI Cloud workspace (`https://cloud.epilabs.org`; free workspace, hosted witness on paid plans). Paid EPI Cloud is $300/month by card or invoice, or included in EPI Approvals. Recording and `epi verify` never need this. Product rules: [CLOUD.md](./CLOUD.md).

```bash
epi cloud login
epi cloud login --url https://cloud.epilabs.org --org <org_id> --api-key <key>
epi cloud use Acme Bank
epi cloud push path/to/run.epi
epi cloud push demo          # bare name, from ./epi-recordings/
epi cloud flush
epi cloud outbox
epi cloud status
epi cloud keys push signing.pub --label prod-2026
epi cloud keys list
epi cloud keys revoke <fingerprint> --reason rotated
epi cloud keys unrevoke <fingerprint>
epi cloud storage show
epi cloud storage set s3://bucket/prefix --endpoint https://...
epi cloud storage test
epi cloud storage flush
```

Behavior:

- `login` with no flags is RFC 8628 device flow: a short code, typed at `/auth/device`. Saves `~/.epi/cloud.json` (0600). Flags/env (`EPI_CLOUD_URL`, `EPI_CLOUD_ORG`, `EPI_CLOUD_API_KEY`) remain for automation.
- With `--auto-push`, a sealed run is first written to a durable outbox (`~/.epi/cloud_outbox.jsonl`) and uploaded from a background thread. Leaving `with record(...)` never waits for the Cloud host. An interrupted or failed upload stays in the outbox and is retried on the next `record()` exit or by `epi cloud flush`; `epi cloud outbox` lists what is waiting. `EPI_AUTO_PUSH_TIMEOUT` (default 30 s) bounds one background attempt.
- A bare filename passed to `push` resolves in `./epi-recordings/` (and by stem, newest first), the same lookup `epi verify` and `epi share` use.
- `push` first checks the file on this computer, the same integrity and signature check `epi verify` starts with, and refuses a file that was changed after sealing or carries a bad signature: nothing is sent. The Worker never unzips, so its `Seal` answer covers the manifest signature only; the local check is what covers the contents. Then it streams the file. Max 25 MB. Client sends `manifest.json` separately. Queued auto-push entries get the same check at delivery time.
- A key created with **Records for** a customer tags uploads with that customer automatically, including the `--api-key` login path, which has no local customer name. `push --agent` overrides it; a renamed or closed customer never blocks the upload (the run lands unassigned instead).
- `keys push` accepts only `*.pub` files: the PEM file `epi keys generate` writes, or 64 hex chars (`epi keys export --format hex`). Ed25519 only; private keys are refused. `epi cloud login` already registers this computer's own signing key. Registration is **informational**. Pinning is still `epi keys trust` (optionally `--from-cloud <slug>` after confirming the fingerprint with the sender). Revoked cloud keys are refused as pins.
- A computer's key (from `epi cloud login`) can push, list keys, and show/test storage. `keys revoke`/`unrevoke` and `storage set` change the workspace, so the server allows them only for a workspace owner signed in to EPI Cloud; with a computer's key they say so instead of failing with a sign-in error.
- `storage set` registers bucket metadata only. Credentials stay in the recorder environment (`EPI_STORAGE_URL` / AWS env). Cloud cannot read the bucket.

`epi auth login` is an alias of `epi cloud login`.

---

## `epi export-summary <file.epi>`

Write a sealed file as one readable page: what was decided, who signed it and when, the
reasons, what happened, and how to check it. The page needs nothing but a browser and loads
nothing from the network. On paper it is black on white.

```bash
epi export-summary case.epi                                # case_summary.html beside it
epi export-summary case.epi -o record.html
epi export-summary case.epi --witness-log received.jsonl   # also check: signed before the action?
epi export-summary case.epi --text                         # plain text
```

The page is a copy for reading. The `.epi` file is the proof. The page warns when the key that
sealed the file, or the key of a person who signed, is not one you confirmed (`epi keys trust`,
`epi approvers add`). With `--witness-log`, your own witness log decides whether a signature came
before the action; without it, the page does not claim it.

---

## `epi import steps <input> --out <file.epi>`

Seal a step log you already have, with no SDK at the source. This is the input path for
evidence packs: a customer export becomes a signed, hash-chained `.epi` artifact.

```bash
epi import steps export.jsonl --out case.epi --goal "claim CL-77"
epi import steps export.csv   --out case.epi
epi import steps export.json  --out case.epi --with-viewer
epi import steps export.jsonl --out case.epi --no-sign
```

Field rules:

| Field | Required | Notes |
|---|---|---|
| `kind` (or `type` / `event`) | yes | e.g. `agent.run.start`, `tool.call`, `agent.decision` |
| `timestamp` (or `time` / `ts`) | no | ISO 8601 or epoch (s/ms). If absent, import time is used and `_epi_import.timestamp_assumed` is set on that step |
| `content` (or `data` / `payload`) | no | object, or a JSON string (CSV). Extra columns are merged into content |
| `source_type` | no | one of `user`, `tool`, `reasoning`, `system`; inferred when absent |

The chain is rebuilt at import, so the artifact proves the record has not changed
**since you sealed it** — not that the exporter told the truth. Every step records
`_epi_import` provenance (format, source file, source index).

Accepted suffixes: `.jsonl`, `.ndjson`, `.json`, `.csv`, `.tsv`. Anything else is refused
with a non-zero exit so a pack run cannot silently seal the wrong file.

---

## `epi import agt <input> --out <file.epi>`

Use this when you already have exported AGT evidence and want a normal `.epi` Decision Record that works with `epi verify`, `epi view`, `epi review`, and `epi export-summary`.

```bash
epi import agt examples/agt/sample_bundle.json --out sample.epi
epi import agt examples/agt/evidence-dir --out sample.epi
epi import agt examples/agt/manifest-input/agt_import_manifest.json --out sample.epi
epi verify sample.epi
epi view --extract review sample.epi
```

If you are running from a bare install instead of this repo checkout, replace the sample path with your own exported AGT bundle, AGT evidence directory, or EPI-owned AGT import manifest.

Input modes:

- bundle JSON: the neutral aggregated AGT bundle contract
- evidence directory: AGT-style files such as `audit_logs.json`, `flight_recorder.json`, `compliance_report.json`, and `annex_iv.json`
- manifest JSON: an EPI-owned `agt_import_manifest.json` that maps custom filenames into the same bundle contract

Default behavior:

- preserves the raw AGT payloads under `artifacts/agt/`
- writes `artifacts/agt/mapping_report.json` so the transformation itself is auditable
- synthesizes `analysis.json` so imported artifacts can still participate in `epi review`
- signs the artifact when a default signing key exists

Important options:

- `--strict --dedupe fail` turns unknown event kinds, unclassified fields, and ambiguous dedupe cases into hard failures
- `--analysis none` omits `analysis.json` and keeps the choice visible in `mapping_report.json`
- `--no-attach-raw` skips storing the source AGT payloads under `artifacts/agt/`

What you should see in the resulting artifact:

- `steps.jsonl` - normalized execution trace
- `policy.json` and `policy_evaluation.json` - imported governance evidence
- `analysis.json` - synthesized findings when analysis is enabled
- `artifacts/agt/mapping_report.json` - transformation audit and provenance report

What you should see in the viewer:

- the same eight sections every EPI file uses: **0 Summary**, **1 Integrity**,
  **2 Context**, **3 Verdict**, **4 Evidence**, **5 Governance**,
  **6 Analysis**, **7 Attestation**, **8 Appendix**
- AGT import provenance in `artifacts/agt/mapping_report.json` and in the
  Analysis/Appendix views — not in separate `Mapping` or `Attachments` panels
- a provenance marker on imported steps showing what EPI preserved,
  translated, derived, or synthesized

After the deterministic extract proof, you can still open the interactive browser flow with:

```bash
epi view sample.epi
```

For the public walkthrough, see [`AGT-IMPORT-QUICKSTART.md`](AGT-IMPORT-QUICKSTART.md).

---

## `epi init --github-action`

Creates a first-run demo script and can add a safe GitHub Actions workflow for EPI evidence.

```bash
epi init
epi init --github-action
epi init --github-action --force
```

Behavior:
- detects pytest projects and writes a workflow that runs `pytest --epi --epi-dir=evidence`
- skips an existing `.github/workflows/epi-audit.yml` unless `--force` is provided
- asks before adding the workflow in interactive mode when `--github-action` is not passed

---

## `epi integrate <target>` (EPI Enterprise)

Part of the paid `epi-enterprise` package; the free CLI explains this and points to the plans page.
Generates integration examples for existing projects without rewriting user agent code.

```bash
epi integrate pytest --dry-run
epi integrate pytest --apply
epi integrate langchain --write-examples
epi integrate litellm --write-examples
epi integrate opentelemetry --write-examples
epi integrate agt --write-examples
epi integrate guardrails --write-examples
```

Supported targets:
- `pytest`
- `langchain`
- `litellm`
- `opentelemetry`
- `agt`
- `guardrails`

Default behavior:
- non-interactive mode is dry-run unless `--apply` or `--write-examples` is set
- interactive mode shows what would be written before creating examples or workflows
- generated files live under `.epi/examples/` unless the target is the pytest GitHub Actions workflow
- existing generated files are skipped unless `--force` is passed

---

## `epi telemetry status|enable|disable|test`

Manages privacy-first opt-in telemetry and the EPI Pilot signup.

```bash
epi telemetry status
epi telemetry enable
epi telemetry enable --join-pilot --email you@example.com --use-case compliance --consent-to-contact
epi telemetry enable --join-pilot --email you@example.com --use-case "agt integration" --consent-to-contact --link-telemetry
epi telemetry test
epi telemetry disable
```

Telemetry is off by default. EPI does not create an install ID until telemetry is enabled or the user explicitly links a pilot profile to telemetry.

Allowed telemetry metrics are non-content only: event name, timestamp, EPI version, Python version, OS, environment, integration type, command, success/failure, artifact bytes, artifact count, and CI flag.

EPI never sends prompts, outputs, file paths, repo names, hostnames, usernames, API keys, artifact content, or customer data. Pilot signup contact fields are stored separately and require explicit contact consent. Linking a pilot profile to telemetry also requires explicit consent.

After high-intent commands such as `epi init`, `epi integrate`, and successful `epi verify`, EPI may print a local-only opt-in reminder. The reminder does not create an install ID or send telemetry.

If a telemetry send fails after opt-in, EPI queues the sanitized event under `~/.epi/telemetry_queue.jsonl` and retries it on later telemetry sends. Pilot signup is the reachable-user path for dashboard access, compliance report exports, priority support, and roadmap input.

See [`TELEMETRY-PRIVACY.md`](TELEMETRY-PRIVACY.md).

---

## `epi run <script.py>`

Use this when you want EPI to run a Python script and capture whatever evidence is available.

```bash
epi run my_agent.py
```

Typical outcome:
- runs the script
- captures plain `print(...)` output as `stdout.print` steps
- records richer workflow evidence if EPI steps are actually emitted
- seals a `.epi` artifact
- performs analysis before sealing

Important:
- plain console capture is useful, but limited
- for guaranteed evidence capture, use `from epi_recorder import record` or a supported integration
- for a middle ground inside `epi run`, use `get_current_session().log_step(...)`
- for agent-shaped evidence inside `epi run`, use `get_current_session().agent_run(...)`
- to make the sealed file strict-PASS-capable, record pairs with the identity helpers (`tool_call()`/`tool_result()`, `log_llm_request()`/`log_llm_response()`, `approval_request()`/`approval_response()`) and declare the scope: `epi run my_agent.py --capture-scope "agent framework"` (or set `EPI_CAPTURE_SCOPE=agent framework`); unknown surfaces are rejected with the valid names listed
- if no execution steps are captured, `epi run` now exits non-zero and tells you how to fix the script

Think of the evidence quality like this:

- `print(...)` only -> basic console evidence
- `get_current_session().log_step(...)` -> structured custom workflow evidence
- `get_current_session().agent_run(...)` -> structured agent evidence with messages, tools, decisions, approvals, memory activity, and lineage
- `record(...)` / wrappers / integrations -> best path for policy, fault analysis, and review

---

## `epi view <file.epi>`

Opens a saved Decision Record using the canonical browser review flow.

`--browser` is the default; `--native` forces the desktop viewer; `--keep-viewer`
keeps the local viewer server running after the command exits.

```bash
epi view my_run.epi
epi view --extract ./review my_run.epi

# View by name from ./epi-recordings
epi view my_run
```

`epi view` opens a generated browser review page for the case. The `.epi` file
is a polyglot: its outer display layer is valid HTML, so renaming it to
`.html` or opening it directly in a browser renders the embedded viewer. Use
`epi view` when you want the review flow plus the CLI's own verification
context.

`epi view` exits `1` if the file was altered after sealing, so you never
review tampered contents by accident; run `epi verify` for the full report.

An `.epi` is an HTML+ZIP file, so plain `unzip` warns about "extra bytes at
beginning" (and exits non-zero) even on a good file. That is expected. Use
`epi view --extract DIR file.epi` or `python -m zipfile -e file.epi DIR` to
look inside.

`epi view --extract` now writes a self-contained `viewer.html` with the browser runtime inlined, including vendored JSZip, so the extracted review page has no external script dependencies and remains offline/air-gapped safe.

The viewer is case-first. Expect the loaded artifact to open into:

- `0 Summary` — decision, reason, review state, and trust state
- `1 Integrity` — signature, integrity, chain, and timestamp checks
- `2 Context` — workflow/agent context when present
- `3 Verdict` — decision and rationale
- `4 Evidence` — the step trail, tool calls, and model output
- `5 Governance` — policy and review layers when present
- `6 Analysis` — deterministic findings and heuristic output
- `7 Attestation` — review/signature attestation
- `8 Appendix` — hashes, environment, and imported-evidence details

---

## `epi associate` / `epi unassociate`

Registers `.epi` files with the operating system so supported desktop environments can open them with EPI. On Windows, the packaged installer is the recommended path for reliable double-click behavior. `epi associate` remains useful as a repair or developer fallback.

```bash
epi associate
epi unassociate
```

---

## `epi verify <file.epi>`

Recalculates hashes, checks the Ed25519 signature and step chain, matches
the sealer against your pinned keys, and applies a policy. Works offline.

Options (from `epi verify --help`):

| Option | Meaning |
| --- | --- |
| `--json` | Output as JSON. |
| `--verbose`, `-v` | Verbose output. |
| `--report <path>` | Write a verification report to this file (e.g. `verification_report.txt`). |
| `--review` | Verify embedded human review ledger, signature, chain, and artifact binding. |
| `--strict` | Same as `--policy strict`. Exits 0 on PASS, 2 on WARN (seal intact and signer pinned, but the record is not proven complete: no declared capture scope, calls paired by name only, an approval still pending), 1 on FAIL (unsigned, unpinned or untrusted signer, incomplete evidence, tampering). |
| `--policy permissive\|standard\|strict` | PERMISSIVE (integrity only), STANDARD (dev default — unpinned identity is WARN, not claim-ready), STRICT (enterprise/insurance — requires org-pinned sealer; use for claim acceptance). Default: `standard`. |
| `--aiuc1` | Include AIUC-1 trust domain mapping in the verification report. |
| `--fail-on-warn` | Standard policy only: exit 1 on WARN. Default is off, so a standard WARN exits 0. Under `--strict`/`--policy strict`, WARN always exits 2. |
| `--tsa-root <path>` | Extra TSA trust root (PEM). Repeatable. Adds to the pinned roots for timestamp validation. |
| `--require-timestamp` | FAIL unless at least one seal-time RFC 3161 token validates. |
| `--web` | Open verification results in browser at verify.epilabs.org after CLI check. |
| `--qr` | Print a QR code that opens the artifact on verify.epilabs.org. |
| `--offline` | No network. This is the default: verify skips DID resolution and remote fetches (local pins and a synced registry copy still apply). Still accepted, and it wins over `--online`. |
| `--online` | Allow network identity checks: DID:WEB resolution and the public trust-registry fetch. Off by default; `EPI_VERIFY_ONLINE=1` is equivalent. `--offline` wins if both are given; strict policy never goes online. To use registry listings/revocations offline, run `epi keys registry sync` once and verify uses the local copy (with its date). |
| `--witness-log <path>` | Customer witness log (`received.jsonl`) to check this file against. |
| `--witness-pubkey <hex>` | Witness Ed25519 public key for signed receipts. Overrides `EPI_WITNESS_PUBKEY` and package-pinned keys. A key shipped inside the log file itself is never trusted. |
| `--expect-policy <fingerprint>` | FAIL (exit 1) unless the sealed rulebook's fingerprint (from `epi policy show --fingerprint`) matches; also fails when no rulebook is sealed or the value is empty. Offline. |

Exit codes: `0` on PASS and `1` on FAIL. WARN exits `0` under `standard`
(`1` with `--fail-on-warn`) and `2` under `--policy strict`.
A text-mode WARN that exits 0 prints a note on stderr. `--json` stays a single
JSON document and does not add that note. Under the default `standard`
policy an unpinned sealer, a seal missing from the witness log, or incomplete
evidence (e.g. a `tool.call` with no `tool.response`, shown as
`Forensic: FAIL — ...` with `-v`) is only a WARN. Under `--policy strict`
each of these FAILs; incomplete evidence reports
`Reason: Evidence incomplete (Strict Policy requires full telemetry coverage)`.
Strict WARNs (exit 2) when the record is not proven complete; what the sealer
must record for a strict PASS is in
[VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md#what-a-strict-pass-needs).

Recommended for auditors and customers ([AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md)):

```bash
epi verify case.epi --policy strict --witness-log received.jsonl
# add --require-timestamp only if the vendor seals with a reachable timestamp service
```

By default the output is a short summary; the first line is the verdict:

```text
$ epi verify case-002.epi --policy strict --witness-log received.jsonl
✔ Intact — not changed since it was sealed
Signer: vendor (6054 fbce c7bf c080) — pinned
Result: PASS - All strict criteria met (Integrity, Identity, Event completeness). Declared capture …
Timestamp: verified
Next step: epi view "case-002.epi" to review the decision
Full detail: add -v
```

Add `-v` for the full report, including the witness and human-approval
lines (trimmed):

```text
$ epi verify case-002.epi --policy strict --witness-log received.jsonl -v
╭──────────────────────── ✔ SEAL · IDENTITY PINNED EPI Verification Report ────────────────────────╮
│ DECISION: PASS                                                                                   │
│ Policy: strict                                                                                   │
│ Reason: All strict criteria met (Integrity, Identity, Event completeness). Declared capture      │
│ scope was satisfied.                                                                             │
│ IDENTITY (who sealed — required for claim trust)                                                 │
│   - Status:       KNOWN                                                                          │
│   - Name:         vendor                                                                         │
│ SEAL (Objective Proofs — not identity)                                                           │
│   - Integrity:    Verified                                                                       │
│   - Signature:    Valid                                                                          │
│   - Forensic:     PASS                                                                           │
│   - Witness:      WITNESSED — verified witness receipt (received 2026-10-12…)
```

All verdict headlines and what they mean: [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md#reading-the-verdict).

Without `-v`, the short summary shows the verdict, signer (pin name when
pinned), the full `Result:` reason (wrapped, never truncated), timestamp,
and — when `--witness-log` was given or the file carries approvals —
`Witness:` / `Approval:` lines, plus one next step that never points at
pinning a key from the file itself.

### Caveat lines

When a result is weaker than it looks, `epi verify -v` prints a yellow `!` line in the report to make it explicit (the default summary does not). These lines are additive — they never change the verdict.

| Caveat line | When it appears |
| --- | --- |
| `! Signer not confirmed: this key isn't one you've pinned. Pin it with epi keys trust if you got it from the sender another way.` | Signature is valid but the sealing key is not in your trust registry (`identity.status = UNKNOWN / NOT_PINNED`). |
| `! Signer not confirmed: this key is on this computer but not org-pinned. Pin it with epi keys trust if you obtained it from the sender another way.` | Key is recognised as a local signing key on this machine but has not been org-pinned (`identity.status = LOCAL`). |
| `! Receipt is self-issued (local), not from an independent transparency service (only checkable on the machine that issued it).` | The file carries a SCITT receipt from `epi-register` without `--service` (`governance.scitt.service_url = "local"`). |
| `- Transparency: NOT CHECKED — receipt from <host>, a service you haven't trusted (epi scitt trust …)` | The file carries a remote SCITT receipt from a service not pinned on this machine. Verify never fetches its key from the file's URL; pin it with `epi scitt trust` to check it. This is not a failure and does not change the exit code. |
| `! Timestamp not checked here. Run epi verify to validate it.` | A notarization token is present but the CLI could not evaluate it (e.g. timestamp validation raised an error); only token presence was confirmed. |
| `! Older seal format: the timestamp covers the contents, not the signing key.` | A validated RFC 3161 token exists but `imprinted_public_key` was null at sealing time, so the timestamp proves the contents existed by time T but does not bind the signing key. |

### New `facts` fields (additive, 4.11.0)

These fields appear in `--json` output under `report.facts`:

| Field | Type | Meaning |
| --- | --- | --- |
| `signer_not_confirmed` | `bool` | `true` when the signature is valid but the sealing key is `UNKNOWN` or `LOCAL` (not org-pinned). |
| `scitt_self_issued` | `bool` | `true` when `governance.scitt.service_url` is `"local"` — a self-issued receipt, not an independent ledger entry. |
| `scitt_service_trusted` | `bool` | `true` only when the receipt's service is pinned locally (`epi scitt trust`) — the only state in which `transparency_ok` may be `true` and trust may upgrade. `scitt_service_name` carries the pin's label. |
| `timestamp_key_bound` | `bool \| null` | `true` = timestamp binds the signing key; `false` = contents-only (older seal); `null` = not evaluated (no token or validation skipped). |

After a successful verification, typical next steps:
- `https://epilabs.org/verify` for client-side browser verification (no account)
- EPI Cloud trust link (customer-scoped) — `epi cloud login` then the dashboard
- `epi share <file.epi>` uploads to EPI Cloud. Since 4.11.0 there is no fallback to the legacy Render portal. It is not the Cloud account system ([CLOUD.md](./CLOUD.md)).

---

## `epi share <file.epi>`

Uploads a validated `.epi` file to a configured hosted share service and prints a browser link.

The **default** host is EPI Cloud (`https://cloud.epilabs.org`). If Cloud refuses the upload or is unreachable, the command reports the error and stops; the file is never sent anywhere else. `epi share --local` still works offline. CLIs older than 4.10.0 still point at the legacy portal directly; upgrade to move uploads to Cloud.

```bash
epi share demo.epi
epi share demo.epi --expires 7
epi share demo.epi --json
epi share demo.epi --api-base-url http://localhost:8787
epi share demo.epi --no-open   # print the link without opening a browser
```

Behavior:
- validates the `.epi` locally before upload
- rejects files larger than 5 MB
- accepts valid signed artifacts and valid unsigned artifacts
- returns a hosted link: `https://cloud.epilabs.org/s/<id>` by default, or an `epilabs.org/cases/` link from the legacy portal

This is the fastest path when a teammate should be able to open the repro in a browser without installing EPI first.

To use your own service, set `--api-base-url` or `EPI_SHARE_API_URL`. An explicit value is used as-is and never falls back.

---

## `epi doctor`

Runs local diagnostics and repairs common setup issues.

```bash
epi doctor
epi doctor --gateway http://localhost:8787   # also check a running gateway
```

---

## `epi policy`

Creates and validates `epi_policy.json` files that define acceptable agent behavior.

In the current **v4.12.8** line, `epi policy init` is the guided front door for
policy. It asks a small number of business-language questions and writes the
machine-readable rulebook for you.
It now shares the same starter rule shapes as the browser Rules editor, and the custom starter path can be pinned with repeated `--starter-rule` options.
For teams that prefer the browser flow, `--open-editor` opens the same Rules editor with the policy preloaded from either `epi policy init` or `epi policy show`.

The analyzer enforces:
- `constraint_guard`
- `sequence_guard`
- `threshold_guard`
- `prohibition_guard`
- `approval_guard`
- `tool_permission_guard`

```bash
epi policy init
epi policy init --starter-rule approval_guard --starter-rule tool_permission_guard
epi policy init --starter-rule approval_guard --open-editor
epi policy show --open-editor
epi policy validate
epi policy validate customer_refund.epi
epi policy show
epi policy show --raw
epi policy show --fingerprint
epi policy init --from run.epi
epi policy init --from run.epi --yes --before payout --must-call kyc_lookup --subject-field customer_id --approve-over-field amount_usd --approve-over 500 --approve-action payout
epi policy test run-01.epi run-02.epi
epi policy test run-01.epi --policy epi_policy.json --json
epi policy test run-01.epi --strict
epi analyze run.epi --fail-on-not-checked
epi verify run.epi --expect-policy "<fingerprint from epi policy show --fingerprint>"
```

`epi policy init --from <run.epi>` drafts a rulebook from the action and field names actually seen in a sealed run (verified first), using sentence templates or `--yes` flags — no tool names to type. It finishes by grading the draft against that run. `--approve-action` names the action the approval rule gates; without it the `--before` action is used when it carries the approval field, else the call/decision carrying the field most often (tool replies never count).

`epi policy test` re-grades sealed runs against the current rulebook, read-only: each file's integrity is verified first (unverified files are listed and skipped), per-rule applied/failed counts are printed, and a rule that applies in 0 runs warns "never checks anything". Exit 1 when any rule fails, or with `--strict` when a rule applies in 0 runs. `epi analyze --fail-on-not-checked` does the same check for a single sealed run in CI.

`epi policy show --fingerprint` prints the rulebook fingerprint (SHA-256 of its canonical JSON, grouped in fours); `epi verify --expect-policy <fingerprint>` fails when the sealed rulebook differs or is absent.

`epi policy validate` now gives line-and-column JSON errors, field-level schema errors, and can validate embedded `policy.json` directly from a `.epi` artifact.

Practical rule:

- store `epi_policy.json` in the same working directory where you run `epi run` or `epi record`
- EPI loads it during packing
- the sealed artifact then contains `policy.json` and `analysis.json` when applicable
- EPI stores the company rulebook as `epi_policy.json`; most users should not edit JSON manually

For the full workflow, see [`POLICY.md`](POLICY.md).

---

## `epi connect open` (EPI Enterprise)

Starts the local browser review workspace and the local connector bridge together, then opens the browser for you.

```bash
epi connect open
epi connect open --no-browser
epi connect open --users-file ./config/gateway-users.example.json
```

This is the simplest local path if you do not want to think about ports, servers, or HTML files.
When `--users-file` is set, the browser app shows a small local sign-in form and keeps the session token only in the current tab.

---

## `epi gateway serve` (EPI Enterprise)

Starts the EPI AI capture gateway (part of EPI Enterprise; requires a licence).

```bash
# Install it with the line from your account: https://cloud.epilabs.org/account
# The epi-enterprise on PyPI is only an empty 0.0.0 that holds the name.
epi gateway serve
epi gateway serve --port 9000 --storage-dir ./gateway-vault
epi gateway serve --retention-mode redacted_hashes --proxy-failure-mode fail-closed
epi gateway serve --access-token change-me
epi gateway serve --users-file ./config/gateway-users.example.json
epi gateway serve --did did:web:vendor.com --witness-url https://customer.example/witness --witness-secret "$SECRET"
epi gateway export --case-id decision::refund-123 --out reviewed.epi --storage-dir ./gateway-vault
epi gateway export --case-id decision::refund-123 --out reviewed.epi --storage-dir ./gateway-vault --did did:web:vendor.com
```

This is the lowest-friction developer entrypoint if you want EPI to act more like infrastructure than a post-hoc viewer:

- developers can point traffic at one capture endpoint
- the gateway normalizes events into the shared open capture schema
- the gateway also exposes `/capture/llm` for provider-native OpenAI-compatible, Anthropic, Gemini, LiteLLM, and generic payloads
- the gateway exposes `/v1/chat/completions` for OpenAI-compatible clients and `/v1/messages` for Anthropic-compatible clients
- the gateway persists append-only capture batches locally
- teams can still export or build `.epi` proof artifacts later

The gateway is intentionally part of the open capture/spec layer. A future enterprise control plane should sit above it, not replace it.

Operator notes:
- `/health` is the liveness/runtime-state endpoint; it also reports `did` and `witness_configured` (never the witness URL or secret)
- identity and witness work as for `record()`: `--did` (or `EPI_DID`) puts the did:web identity in `manifest.governance["did"]` of every export, and `--witness-url` / `--witness-secret` (or `EPI_WITNESS_URL` / `EPI_WITNESS_SECRET`) report each exported file, hash-only, to the customer witness ([WITNESS.md](WITNESS.md)). Delivery is outbox-first and never fails an export; `epi gateway export` prints `DID: ...` and `Witness: delivered to <url>` or `Witness: QUEUED (<reason>) — run epi witness flush`. The serve banner shows the DID and witness URL, never the secret.
- `epi gateway export` refuses a `--storage-dir` with no `cases.sqlite3`, and warns when no signing key exists (`epi keys generate`)
- `/ready` is the supported readiness probe after replay
- `--retention-mode` controls whether provider request/response bodies are stored in redacted-hash form or full content
- `--proxy-failure-mode` controls whether successful upstream proxy calls still return when EPI capture fails
- `--access-token` protects `/api/*` reviewer routes with a shared bearer token
- `--users-file` enables local browser sign-in with simple `admin`, `reviewer`, and `auditor` roles from a JSON file
- if neither `--access-token` nor `--users-file` is set, the shared reviewer APIs stay open for single-node local use

---

## `epi connect serve` (EPI Enterprise)

Runs a localhost bridge that the browser Setup Wizard can use to check connector access and fetch one live source record into the starter-pack flow.

```bash
epi connect serve
epi connect serve --port 8766
epi connect serve --users-file ./config/gateway-users.example.json
```

Typical use:
- easiest path: run `epi connect open`
- advanced path: start the bridge in a terminal
- open the browser setup wizard
- keep the bridge URL at `http://127.0.0.1:8765` unless you changed the port
- click `Check local bridge`, then `Fetch live record`

The bridge stays local to the machine by default and is meant for self-hosted setup flows, not public exposure.

---

## `epi keys`

Manage Ed25519 signing keys and the local trust registry.

Where state lives (precedence): private keys in `EPI_KEYS_DIR`, else
`$EPI_HOME/keys`, else `~/.epi/keys`; trust pins in `EPI_TRUSTED_KEYS_DIR`,
else `$EPI_HOME/trusted_keys`, else `~/.epi/trusted_keys`. When `EPI_HOME`
is set, keys are always read from there — never fallen back to `~/.epi` —
with a one-time notice if that keystore is empty while `~/.epi/keys` has
keys. The same state dir holds the viewer cache, seal ledger, telemetry
and cloud configuration.

```bash
epi keys generate
epi keys generate --name team-key
epi keys list
epi keys export default
epi keys export default --format hex
epi keys trust team-key
epi keys trust /path/to/key.pub --name external-signer
epi keys trust --from-did did:web:vendor.com --name vendor
epi keys did --domain vendor.com [--path agents/claims] [--key default]
epi keys revoke team-key
epi keys unrevoke team-key
```

Actions:

- `generate` — Create a new Ed25519 key pair in `~/.epi/keys/` and print its fingerprint (`xxxx xxxx xxxx xxxx`).
- `list` — Show all signing key pairs and pinned keys, each with its fingerprint and (for pins) `trusted` or `revoked`.
- `export` — Print a public key. Use `--format hex` to get the raw 64-character hex string (useful for DID documents). `--out <path>` writes the PEM public key to a file (mode 0644) instead of printing key material.
- `trust <file> --name <name>` — Pin a public key in `~/.epi/trusted_keys/` so `epi verify` recognizes it as a known identity. `<file>` can be a PEM `.pub` file, the vendor's `did.json`, the base64 key line printed by `epi keys export`, or that command's full saved output (`epi keys export > vendor.pub` — the key line is found automatically). Prints the fingerprint to confirm with the sender by phone. Only pin a key obtained from the sender out of band, never one taken from the file you are checking.
- `trust --from-did <did:web:...>` — Resolve the DID document once (network), pin its Ed25519 key, and print a fingerprint to confirm with the vendor by phone. Only `did:web:` DIDs are accepted. After any pin, files sealed by other keys report `NOT A KEY YOU TRUST`.
- `did --domain <domain>` — Vendor side: write `did.json` for this machine's key (`--key`, default `default`) into the current folder, and print where to host it (`https://<domain>/.well-known/did.json`, or `https://<domain>/<path>/did.json` with `--path`). Refuses to overwrite an existing `did.json` without `--overwrite`.
- `did --domain` also prints the key fingerprint.
- `revoke <name>` — Mark a pinned key as revoked. Revocation applies to the **key**: every pin holding that key shows `revoked` in `epi keys list`, and files it sealed FAIL with `Status: REVOKED`.
- `unrevoke <name>` — Undo `epi keys revoke <name>`.
- `trust --from-cloud <slug>` — Pin a key from an EPI Cloud org's registry **after** confirming its fingerprint with the sender (`--cloud-url`, default `EPI_CLOUD_URL` or `https://cloud.epilabs.org`).
- `link --name <name> --uri <vault-uri>` — Sign with a key held in an HSM or KMS ([KEY-CUSTODY.md](./KEY-CUSTODY.md)).
- `bundle-export --out <file>` / `bundle-import <file>` — Move a set of pins between machines.
- `registry sync` — Save a local copy of the public trust registry so offline verify can show its listings and revocations (with the copy's date). `--registry-url` overrides the source (default `EPI_TRUSTED_REGISTRY_URL`). Listings are information, never pins.
- `remove-data` — Delete rebuildable caches (the view cache); `--include-recordings` also deletes `./epi-recordings/` and `./evidence_vault/`. Lists every file first and needs `--yes`. Never deletes keys, pins, the seal ledger, witness state or configuration.

```text
$ epi keys did --domain vendor.example.com
[OK] Wrote did.json for: did:web:vendor.example.com
  Host it at: https://vendor.example.com/.well-known/did.json
  Free hosting: GitHub Pages or Cloudflare Pages (any static host works).
Then seal with: record(..., did="did:web:vendor.example.com") (or EPI_DID), so verifiers bind your
key to your domain.

$ epi keys trust --from-did did:web:vendor.example.com --name vendor
[OK] Trusted key from did:web:vendor.example.com: ~/.epi/trusted_keys/vendor.pub
  Fingerprint (confirm with the vendor): <fingerprint>
Files sealed by any other key now report NOT A KEY YOU TRUST. For key rotation, pin each key in the
vendor did.json.
```

Offline alternative: get one of these from the vendor out of band and pin it with `epi keys trust <file> --name vendor`:

- their `did.json` file: `epi keys trust did.json --name vendor`
- the output of `epi keys export`, saved whole to a file (`epi keys export > vendor.pub`, then `epi keys trust vendor.pub --name vendor` — the base64 key line is found automatically), or just its key line
- their PEM public key (`~/.epi/keys/default.pub` on their machine): `epi keys trust vendor.pub --name vendor`

If the vendor read you their fingerprint, add `--fingerprint "<their fingerprint>"` to any of these (and to `--from-did`): a key that does not match it is refused and nothing is pinned.

```text
$ epi keys trust did.json --name vendor
[OK] Trusted key: ~/.epi/trusted_keys/vendor.pub
  Fingerprint: 5a32 47ae cc11 f185  (read it to the sender by phone; it must match theirs)
```

## `epi witness status|flush|drop|serve`

Vendor side of the customer witness ([WITNESS.md](./WITNESS.md)). With
`EPI_WITNESS_URL` (or `record(..., witness_url=...)`) set, every seal queues a
hash-only report in `~/.epi/witness_outbox.jsonl` and delivers it in the
background.

- `epi witness status` — List pending, delivered and failed witness entries.
- `epi witness flush` — Retry every undelivered witness entry. Exits 1 while
  anything is still pending.
  - `--secret <str>` — HMAC secret for delivery (default: `EPI_WITNESS_SECRET`).
  - `--timeout <int>` — Per-request timeout in seconds (default: 10).
- `epi witness drop <id>` — Remove one entry from the outbox (e.g. a seal
  queued for a wrong URL, which would otherwise stay pending forever). `<id>`
  is the full id or any unique prefix, such as the 8-character id `status`
  shows; an ambiguous prefix is refused. The sealed `.epi` file is unchanged;
  the receiver simply never gets that report.
  - `--all-failed --yes` — Drop every entry that still has pending URLs
    (without `--yes` it only lists them and exits 1).

```text
$ epi witness status
...
│ 4425f106 │ 2026-10-12T09:35:00 │ 844bedb5 │ 1       │ 0         │ http://127.0.0.1:8099/: HTTP   │
│          │                     │          │         │           │ Error 401: Unauthorized        │
2 entries, 1 URLs pending.

$ epi witness flush
Failed: http://127.0.0.1:8099/ (HTTP Error 401: Unauthorized)
  The receiver rejected the secret (HTTP 401). Use the same secret as the receiver: EPI_WITNESS_SECRET or --secret.
Still pending. Fix the URL/secret and flush again, or remove an entry with: epi witness drop <id>

$ EPI_WITNESS_SECRET=SHARED_SECRET epi witness flush
Delivered: http://127.0.0.1:8099/

$ epi witness drop 4425f106     # if the URL itself was wrong
Dropped 4425f106 (workflow 844bedb5, pending: http://wrong-host:8099/)
```

Customer side: `epi witness serve` runs the witness receiver that the
vendor's `EPI_WITNESS_URL` points at. It checks the `X-EPI-Signature` HMAC,
stamps `received_at` and appends each report to `--out`, the log you later
pass to `epi verify --witness-log`.

- `epi witness serve`
  - `--host <str>` — Interface to listen on (default: `127.0.0.1`). Use
    `0.0.0.0` only behind a TLS-terminating reverse proxy.
  - `--port <int>` — Port (default: 8099). A port in use gives a one-line error.
  - `--out <path>` — Append-only witness log (default: `received.jsonl`).
  - `--secret <str>` — Shared HMAC secret (default: `EPI_WITNESS_SECRET`).
    Required unless `--insecure-no-secret` (local trials only).

```text
$ EPI_WITNESS_SECRET=SHARED_SECRET epi witness serve --out received.jsonl
Witness receiver listening on 127.0.0.1:8099 (HMAC check on)
Give the vendor:  EPI_WITNESS_URL=http://127.0.0.1:8099/
                  EPI_WITNESS_SECRET=<the same secret this receiver uses>
Witness log:      /srv/witness/received.jsonl
Check a file:     epi verify run.epi --policy strict --witness-log /srv/witness/received.jsonl
Press Ctrl-C to stop.
```

## `epi review <file.epi>`

Supports human review of policy-grounded faults. Reviewers can confirm, dismiss, or skip flagged issues. The result is appended to the Decision Record as review notes without replacing the original sealed evidence files.

```bash
epi review payment_run.epi
epi review payment_run.epi --reviewer alice@example.com --key default
epi review payment_run.epi show
epi review payment_run.epi bind --reviewer alice@example.com
```

Options:

- `--reviewer`, `-r` — Reviewer identity (email or name).
- `--key`, `-k` — Name of the signing key to use for the review signature (default: `default`).

Subcommands:

- `show` — Display the existing review record, if present, with each approval's classification and fingerprint.
- `bind` — Promote the latest unbound review into a signed, artifact-bound review entry.
- `approve` — A **person** signs a human approval with **their own** key. This is
  EPI Approvals, in the licensed `epi-enterprise` package ([plans](https://epilabs.org/plans)).

A fault review (`epi review`) or `epi review bind` is **not** a human approval:
those signatures classify as `signed_by_sealing_key` or `signed_unknown_key`,
never `human_signed`. See [HUMAN-APPROVAL.md](./HUMAN-APPROVAL.md).

---

## `epi approvers`

Who counts as a human approver is a local decision the verifier makes, kept
separate from the trusted *signer* keys (`epi keys trust`). Pinning a vendor's
sealing key never makes that key an approver.

```bash
epi approvers keygen alice@bank.com                 # the person's own key (prompts for a password)
epi approvers keygen alice@bank.com --password-stdin  # password from stdin (pipes, CI)
epi approvers add alice.pub --name alice@bank.com --fingerprint "3f78 7c9e 1a2b 4c5d"
epi approvers list
epi approvers remove --name alice@bank.com          # files they signed become signed_unknown_key
epi approvers link --name alice@bank.com --uri "pkcs11:…"   # HSM / cloud KMS
```

- `add` requires the `--fingerprint` the approver read aloud (whitespace and
  case insensitive), and refuses a key that is a local agent key or an already
  pinned signer unless `--force` (which prints a warning).
- Only the `approver` role counts for `human_signed`. A key pinned with
  `--role auditor` alone is listed, but an approval it signs is reported as
  `signed_unknown_key`, never `human_signed`.
- `keygen` takes the name as an argument (`--name` is still accepted), writes
  to `EPI_APPROVER_KEYS_DIR` (default `~/.epi/approver_keys/`), requires
  encryption at rest (`--password-stdin`, `EPI_KEY_PASSWORD`, or a hidden
  prompt), and refuses to use the agent keys directory. With no terminal and
  no password source it stops with a clear message instead of hanging; the
  password is never written into the environment.
- The registry lives in `EPI_TRUSTED_APPROVERS_DIR` (default
  `~/.epi/trusted_approvers/`), one JSON file per approver.

---

## epi annex (EPI Enterprise)

Author, validate, sign, and pack **Annex IV JSON templates**. This is not a certificate and not a filed Declaration of Conformity. See [ANNEX-IV.md](ANNEX-IV.md).

| Command | Description |
|---------|-------------|
| init | Create template JSON files for all 9 sections |
| validate | Validate section JSON against schemas |
| status | Show per-section template completion |
| compile | Generate compliance-summary.json from the templates |
| sign | Ed25519-sign a section (or all) |
| multi-sign | Append a multi-signer approval to the compliance summary |
| pack | Generate all sections, sign, and pack into a signed `.epi` |
| role-bind / role-unbind / role-list | Bind, unbind, or list key-to-role bindings for RBAC |
| role-verify | Verify every signer is authorized for their role |
| verify | Verify those signatures |
| report | HTML view of the templates |

## Notes

- For normal Windows users, use the packaged installer for the best `.epi` opening experience.
- For developer installs from PyPI or source, `epi associate` registers a stable user launcher path and `epi doctor` reports drift when OS policy blocks registry repair.
- Policy and analysis results are embedded into the artifact as `policy.json` and `analysis.json` when available.
- For the supported shared-review deployment shape, see [`SELF-HOSTED-RUNBOOK.md`](SELF-HOSTED-RUNBOOK.md).
