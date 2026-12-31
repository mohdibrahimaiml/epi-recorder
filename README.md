<div align="center">
  <img src="https://raw.githubusercontent.com/mohdibrahimaiml/epi-recorder/main/docs/assets/logo.png" alt="EPI Labs" width="180"/>

<!-- mcp-name: io.github.mohdibrahimaiml/epi-recorder-mcp -->

# Decision records for AI agents
### One sealed record per AI decision: what the model saw, what it decided and why, which model answered, and who approved it. Your customer can check it offline, without trusting you or us.

Record what an AI agent saw, decided, and why — inputs, tool calls, model version (OpenAI, Anthropic, LangChain, MCP), and human approvals. Go beyond internal AI observability logs: seal each decision into a signed `.epi` artifact (SHA-256, Ed25519, optional RFC 3161 timestamp) for independent [AI auditability](https://epilabs.org/ai-auditability/) and [explainability](https://epilabs.org/ai-explainability/) with no account or server.

[![PyPI](https://img.shields.io/pypi/v/epi-recorder?color=blue&label=PyPI)](https://pypi.org/project/epi-recorder/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://pypi.org/project/epi-recorder/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/LICENSE)
[![Release Gate](https://github.com/mohdibrahimaiml/epi-recorder/actions/workflows/release-gate.yml/badge.svg?branch=main)](https://github.com/mohdibrahimaiml/epi-recorder/actions/workflows/release-gate.yml)

```bash
pip install epi-recorder
epi demo --no-browser    # record → seal → verify, no API key
```

**Do people approve everything your AI does, or does it already act alone?** [EPI Approvals](https://epilabs.org/approvals) shows how often it is wrong, and lets the people responsible sign what it may do alone. Paid, on your own server, [14 days free](https://cloud.epilabs.org/approvals) (then 7 more days to arrange a licence). Recording and checking, in this repository, stay free. First, two minutes: [would you catch the AI's mistakes?](https://epilabs.org/human-in-the-loop-test) And [how many correct decisions before an AI may act alone?](https://epilabs.org/ai-autonomy-calculator) Written for [fintech](https://epilabs.org/fintech), [banks](https://epilabs.org/banks), [health insurers](https://epilabs.org/health-insurers) and [AI agents that pay](https://epilabs.org/ai-agents).

**Here for the MCP server?** Claude Desktop: open `epi-recorder-mcp-<version>.mcpb` from the [latest release](https://github.com/mohdibrahimaiml/epi-recorder/releases/latest) (from v4.12.7). Any MCP client: paste `{"mcpServers":{"epi":{"command":"uvx","args":["epi-recorder-mcp"]}}}` into its settings (Claude Desktop, Cursor, VS Code) and it fetches EPI from PyPI itself ([details](#use-it-from-an-mcp-client)).

Release **v4.13.4** — [what changed](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/CHANGELOG.md)

**[See a real decision record](https://epilabs.org/insurance/sample-claim-record/)** ·
**[Interactive demo: Forge a log in 3s vs `.epi`](https://epilabs.org/forge-a-log/)** ·
[What a `.epi` is](#what-a-epi-file-is) ·
[Verify one](#verify-a-file-you-received) ·
[CLI](#cli) ·
[Docs](#docs)

</div>

> **What this proves, and what it does not.** A sealed `.epi` proves the record has not changed
> since it was sealed, and that it was signed by the key you pinned. It does **not** prove the agent
> captured everything it did, that the decision was correct, or that you are compliant. It is
> evidence input, not a certificate.
>
> EPI is **not a compliance guarantee** and **does not provide legal advice**. Whether evidence
> satisfies a specific regulatory threshold is for your auditor or notified body to decide.

---

## Who this is for

Anyone whose AI makes or prepares decisions: companies that **run it**, vendors that **sell it**, and
the customers and auditors who check both. They all get the same question: *"For claim 4471, what did
the model see, decide, why, which version answered, and who overrode it?"* Logs do not answer it, and
your own dashboard is what a reviewer trusts least. EPI answers with **one file per decision** that
leaves your platform and is checkable by the party who does not trust you.

## 60-second path

No API key, no account:

```python
# demo.py  (s.log() is for reading; --policy strict needs agent.tool_call(), see docs/POLICY.md)
from epi_recorder import record, get_current_session

with record("demo.epi", goal="show the golden path"):
    s = get_current_session()
    s.log("tool.call", tool="lookup", id="A-1")
    s.log("tool.response", tool="lookup", ok=True, balance=250)
    s.log("decision", action="approve", reason="within limit")
```

```bash
python demo.py
epi verify demo.epi
epi view demo.epi
```

| Step | Command | What you get |
|------|---------|--------------|
| **Record + seal** | `python demo.py` | Signed `epi-recordings/demo.epi`, secrets redacted by default |
| **Verify** | `epi verify demo.epi` | SHA-256 integrity, Ed25519 signature, step chain — offline |
| **View** | `epi view demo.epi` | Local browser viewer (screenshot below) |
| **Explain** | `epi analyze demo.epi` | Fault and policy summary, without opening the viewer |

**First-run identity is `LOCAL` / `UNKNOWN`, and that is normal.** Seal integrity and identity are
separate facts. A reviewer pins your key, obtained out of band — never from the file being checked:

```bash
epi keys trust vendor.pub --name acme
epi keys trust claim.epi --name acme --fingerprint "6090 c0d9 4782 bb06"  # read to you by phone
epi keys trust --from-did did:web:vendor.example --name acme
```

A bare filename goes to `./epi-recordings/`. A path with a folder (`./demo.epi`) is written exactly
there. Re-running never overwrites evidence: it writes `demo-2.epi`, `demo-3.epi`, and says so.
`EPI_OVERWRITE=1` replaces in place.

<div align="center">
  <img
    src="https://raw.githubusercontent.com/mohdibrahimaiml/epi-recorder/main/docs/assets/epi-file-viewer-full.png"
    alt="The EPI viewer on a sealed file, offline: Refund approval investigation. Integrity verified, signature valid, the signer still has to be confirmed, and what was checked."
    width="900"
  />
  <p><em>A sealed run, opened with <code>epi view</code>. Sample file: <a href="https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/assets/readme-demo.epi"><code>docs/assets/readme-demo.epi</code></a></em></p>
</div>

## What a `.epi` file is

A sealed `.epi` is **data-only by default**: a plain ZIP that verifies offline and opens in the
local viewer with `epi view`, with no HTML inside.

```text
demo.epi
├── mimetype
├── manifest.json              # Ed25519 signature + SHA-256 file hashes
├── steps.jsonl                # Timeline (hash-linked steps)
├── environment.json           # Runtime snapshot (sensitive env redacted)
├── policy.json                # Sealed rulebook copy (when policy ran)
├── policy_evaluation.json     # Control results (when policy ran)
├── analysis.json              # Fault / policy analysis (when generated at seal)
├── VERIFY.txt                 # Plain-text auditor instructions
└── artifacts/notarization/    # RFC 3161 tokens (when a TSA answered)
```

Seal with `--with-viewer` (`record(..., with_viewer=True)`, `epi demo --with-viewer`) and the file
also becomes an **Envelope v2** polyglot HTML+ZIP: it opens by double-click in any browser and still
extracts as a ZIP. The HTML shell is the only difference; both forms verify identically.

| Guarantee | How |
|-----------|-----|
| **Integrity** | SHA-256 over every sealed member |
| **Authenticity** | Ed25519 signature on the manifest |
| **Chain** | Each step's `prev_hash` links the timeline |
| **Time** | Optional RFC 3161 timestamp from a public TSA — only a hash is sent |
| **Privacy** | Redaction on by default: API keys, tokens, email, phone, card, US SSN, IBAN, Aadhaar and PAN patterns, plus health-ID fields |

Redaction is pattern-based. It does **not** catch names, postal addresses or domain-specific identifiers —
read [FILE-SAFETY.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/FILE-SAFETY.md)
before sending a file outside your organisation. To keep a number that looks like a card or phone number,
such as a blockchain payment amount, [record it as hex or allowlist its field](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/USER-GUIDE.md). Upgrading? [MIGRATION.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/MIGRATION.md).

## Verify a file you received

This is the path your customer, auditor or examiner takes. It needs no account, no licence and no
network:

```bash
pip install epi-recorder
epi verify claim-4471.epi --policy strict
```

- `--policy strict` exits **0** on PASS, **1** on FAIL, **2** on WARN; standard WARN exits 0 unless `--fail-on-warn`.
- Add `--witness-log received.jsonl` to prove this is the version reported to you, not a later re-sign.
- No Python? Use the [browser verifier](https://epilabs.org/verify/) or the
  [standalone verifier](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/STANDALONE-VERIFIER.md).

Three separate questions, three separate answers — do not conflate them:

| Question | Command |
|---|---|
| Is the file intact and signed? | `epi verify FILE` |
| Do I know who signed it? | pin the key with `epi keys trust`, then verify |
| Did the run follow our rules? | `epi analyze FILE` / `epi_policy.json` |

- Strict also checks a declaration: `record(..., capture_scope=["openai.chat.completions"])`.
  Valid names include `anthropic.messages`, `gemini.generate_content`, `integration.langchain`,
  `agent framework` and gateway routes; unknown names are rejected, an unobserved one is WARN.

## Install what you need

The base install is small: it records, seals and verifies. Framework support is optional.

| Extra | Adds |
|---|---|
| `epi-recorder[openai]` | `wrap_openai` |
| `epi-recorder[anthropic]` | `wrap_anthropic` |
| `epi-recorder[langchain]` | the LangChain callback (`EpiCallbackHandler`) |
| `epi-recorder[aws-kms]` / `[gcp-kms]` / `[pkcs11]` | HSM/KMS signing |
| `epi-recorder[all]` | everything except the dev/test toolchains |

The team gateway (`epi gateway serve`, `epi connect`) and the framework
adapters for LangGraph, LiteLLM, OpenAI Agents, OpenTelemetry and Guardrails
ship in the paid `epi-enterprise` package. The LangChain callback stays free and
open source, in `epi_recorder.adapters.langchain` (install
`epi-recorder[langchain]`). If it cannot record a step, it never breaks your
chain: it warns, and the sealed file lists the missing step under `known_gaps`.

```python
# pip install "epi-recorder[openai]"
from openai import OpenAI
from epi_recorder import record, wrap_openai

client = wrap_openai(OpenAI())          # needs OPENAI_API_KEY

with record("agent.epi", goal="Answer a user question"):
    client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Hello"}],
    )
```

API keys in prompts and headers are redacted before they reach the file.

## Integrations

| Stack | How |
|---|---|
| OpenAI | `wrap_openai(OpenAI())` |
| Anthropic | `wrap_anthropic(Anthropic())` |
| LangChain | `EpiCallbackHandler(session)` inside `with record(...) as session` (`epi-recorder[langchain]`) |
| LiteLLM | `EPICallback` (EPI Enterprise) |
| pytest | `pytest --epi` — one `.epi` per failing test in `./test-evidence/` (`--epi-on-pass` keeps passes too) |
| Microsoft AGT | `epi import agt <path>` |
| Any HTTP client | `epi gateway serve` records traffic without the SDK (EPI Enterprise) |

**TRACE export** (`epi export trace`) produces a self-consistent Level 0 record. Signing order:
`--key` → the sealing key → `TRACE_PRIVATE_KEY_PEM` → ephemeral. `policy.enforcement_mode` is
`"declared"`: no Cedar engine ran, and `policy.bundle_hash` covers the sealed EPI policy, not a
Cedar bundle. Details: [FRAMEWORK-INTEGRATIONS-5-MINUTES.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/FRAMEWORK-INTEGRATIONS-5-MINUTES.md).

## Use it from an MCP client

Five tools (`epi_seal_record`, `epi_verify`, `epi_export_summary`, `epi_compare_runs`, `epi_delete_artifact`), listed in the Official MCP Registry as `io.github.mohdibrahimaiml/epi-recorder-mcp`.
Claude Desktop: open the `epi-recorder-mcp-<version>.mcpb` bundle from the [latest release](https://github.com/mohdibrahimaiml/epi-recorder/releases/latest) (from v4.12.7) and it installs itself; at install time it asks for the **Folder for sealed files** (default `~/Documents/EPI`), changeable later in the extension’s settings. Versions after 4.13.4 save every sealed file there. Up to 4.13.4 the answer is too long for Claude unless you add to your request: “use `output_path` my-chat.epi and `include_bytes` false”. Other clients start it with [`uv`](https://docs.astral.sh/uv/getting-started/installation/) from the line below, and set that folder with `EPI_MCP_OUTPUT_DIR` (default when unset: `$EPI_HOME/output`, else `~/Documents/EPI`). The `epi-setup-*.exe` on Releases installs the `epi` CLI, not this server. Already have the recorder? `uvx --from "epi-recorder[mcp]" epi-mcp` is the same server.
`epi-mcp-http` serves remote hosts: [EPI-MCP-CONTRACT.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/EPI-MCP-CONTRACT.md).

```json
{"mcpServers":{"epi":{"command":"uvx","args":["epi-recorder-mcp"]}}}
```

## Open core: what is free, what is paid

**Recording and checking is free. People signing off is paid.** Free and open source, in this
repository (Apache-2.0 from 4.10.0; MIT up to 4.9.0): the `.epi` format, `epi verify` with every check
of a person's approval, the viewer, the recorder, the customer-side witness (`epi witness serve` /
`report`), the policy engine, `epi approvers`, `epi review`, `epi org bundle`, every offline check.

**Paid, and not in this repository:** *EPI Approvals* (people approve what your AI does and each new version of it, on their phone; how far you can trust it, and signed limits for what it does alone).
*EPI Cloud* is also sold on its own at $300 a month by card, or by invoice on request: hosted witnessing, trust pages, retention and team review; it works with the free epi-recorder and needs no EPI Approvals licence. It is included in EPI Approvals, and a free EPI Cloud account also exists. *EPI Enterprise* (`epi audit`, `epi annex`, `epi notify`, `epi chat`, the team gateway and `epi connect`, the framework adapters beyond LangChain, regulatory mappings) is arranged directly. The Cloud client and witness protocol stay open so anyone can build a compatible service.

**The promise that makes the file worth anything:** `epi verify` will never require an account, a
licence, a server or a network connection. `scripts/audit_wheel.py` and
`tests/test_open_core_boundary.py` enforce both halves — no paid code in the wheel, no gate in the
verifier. Exact boundary:
[LICENSING.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/LICENSING.md).

## Share a run with a customer (optional)

Sealed runs stay offline unless you push them. EPI Cloud gives a reviewer a browser link:

```bash
epi cloud login     # device code; nothing secret to copy
epi demo            # record, seal, upload for that customer
```

Free workspace: 1 customer relationship, 1 share link (7 days), 10 files a year and 30-day storage. **[EPI Approvals](https://epilabs.org/approvals) is $500 a month or $5,000 a year** for your whole company, with help to connect the first workflow; EPI Cloud is included in EPI Approvals and is the link you send to people outside who want to check, with 3 customer relationships, 1,000 files a year, unlimited share links and an outside witness for every decision made through the Python call (not yet with plain web requests). It is self-serve by card. **[EPI Cloud](https://epilabs.org/cloud) is also $300 a month by card, or by invoice on request**, with the same limits and hosted witness, works with the free epi-recorder and needs no EPI Approvals licence. Enterprise, from $20,000 a year, adds the gateway, the framework adapters and the guardrails and is arranged directly. [Compare plans](https://epilabs.org/plans). Witnessing on paid plans has no limit; Free records, seals and shares but does not witness.
Recording and verification never depend on Cloud. Keys and trust pins live in `~/.epi/` (override `EPI_KEYS_DIR`/`EPI_HOME`); recordings are in `./epi-recordings/`.
`epi keys remove-data` deletes only rebuildable caches (the view cache); add `--include-recordings` to delete sealed `.epi` recordings too. Without `--yes` it only lists the files and exits 0; with `--yes` it deletes them. It never deletes keys, trust pins, the seal ledger, witness state or configuration.

## Security defaults

- **Redaction on** (`redact=True`); `redact=False` warns.
- **Verification local** — integrity and signature checks need no network.
- **Sealing asks a public TSA only for a hash**, never the file. One attempt gets about 3 s (`EPI_TSA_TIMEOUT`; set `EPI_NOTARIZE=0` to skip it). A timeout seals without a token and `epi verify` reports "Timestamp: none"; the seal itself stays valid. Point at your own TSA with `EPI_TSA_URLS`.
- **Seal ≠ identity ≠ policy.** Three checks, three answers.
- **Windows binaries:** how the installer and Store package are signed, and by whom, is in
  [CODE_SIGNING_POLICY.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/CODE_SIGNING_POLICY.md).

## CLI

| Command | Purpose |
|---|---|
| `epi demo` | Guided: record → seal → verify |
| `epi verify <file.epi>` | Offline integrity + signature (`--policy strict` for exit-code trust) |
| `epi view <file.epi>` | Local browser viewer |
| `epi analyze` / `epi export-summary` | Fault and policy summary, or a one-page HTML/text summary |
| `epi keys generate` / `list` / `trust` / `revoke` | Signing and pinned keys; fingerprints printed |
| `epi policy init` / `epi policy test <files...>` | Create `epi_policy.json`; check a rulebook against real sealed runs (read-only) |
| `epi approvers` / `epi review` | Choose whose approval counts for you; read a file's findings and notes |
| `epi witness serve` / `report`, `epi org bundle` | Customer-side witness receiver; the customer's own key history |
| `epi approvals` | EPI Approvals (paid): people sign off on what your AI does, on their own phone |
| `epi import agt` / `epi export trace` / `epi scitt register` | AGT in, TRACE Level 0 out, SCITT receipt (self-issued unless `--service <url>`; remote receipts count only for services you pinned with `epi scitt trust`) |

Full surface: [CLI.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/CLI.md).

## Docs

| Topic | Link |
|---|---|
| **How to use it** (what / where / how) | [USER-GUIDE.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/USER-GUIDE.md) |
| **You received a `.epi`** (one page, no jargon) | [RECIPIENT-CARD.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/RECIPIENT-CARD.md) |
| **Verify with no Python installed** | [STANDALONE-VERIFIER.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/STANDALONE-VERIFIER.md) |
| **What verify means** | [VERIFICATION_CONTRACT.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/VERIFICATION_CONTRACT.md) |
| **Known limitations** (read before a security review) | [KNOWN_LIMITATIONS.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/KNOWN_LIMITATIONS.md) |
| **Is the file safe to open?** | [FILE-SAFETY.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/FILE-SAFETY.md) |
| Architecture, packages, integrity model | [ARCHITECTURE.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/ARCHITECTURE.md) |
| Bank / auditor briefing | [AUDITORS-GUIDE.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/AUDITORS-GUIDE.md) |
| EU AI Act Annex IV (templates, not a certificate) | [ANNEX-IV.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/ANNEX-IV.md) |
| Docs map | [docs/README.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/README.md) |

Runnable examples — pytest plugin, gateway, witness, AGT and TRACE:
[`examples/`](https://github.com/mohdibrahimaiml/epi-recorder/tree/main/examples).

**Break the seal** — try to break the guarantees. Credit only, no bounty:
[CHALLENGE.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/CHALLENGE.md).

## Contributing, security, support

- **Contributing:** [CONTRIBUTING.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/CODE_OF_CONDUCT.md)
- **Security reports:** [SECURITY.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/SECURITY.md) — please do not open a public issue
- **Support and scope:** [SUPPORT.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/SUPPORT.md)
- **License:** Apache-2.0 from 4.10.0 - [LICENSE](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/LICENSE) and [NOTICE](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/NOTICE). Versions up to and including 4.9.0 are MIT and stay MIT. Branding use is covered by [TRADEMARK.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/TRADEMARK.md).

Built by [Mohd Ibrahim Afridi](https://epilabs.org/about) at EPI Labs ·
[epilabs.org](https://epilabs.org) · [Issues](https://github.com/mohdibrahimaiml/epi-recorder/issues)

<sub>EPI is not affiliated with the NAIC, and nothing here is legal advice. Whether evidence satisfies
a regulatory threshold is for your auditor or notified body to decide.</sub>
