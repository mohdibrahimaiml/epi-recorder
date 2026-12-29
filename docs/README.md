# EPI documentation

**Product version:** 4.13.3.  
PyPI can lag the git tag — confirm with `pip index versions epi-recorder` or `epi --version`.

**License:** Apache-2.0 from 4.10.0; versions up to 4.9.0 are MIT (root `LICENSE`, `NOTICE`).  
**Not legal advice. Not a certificate.** A `.epi` file is evidence a third party can re-check. It does not, by itself, certify EU AI Act conformity, SOC 2, ISO 27001, or any other regulatory outcome.

**Normal user (install, record, verify, share a file):** [USER-GUIDE.md](./USER-GUIDE.md).

If you are evaluating EPI for a bank, insurer, or auditor, start here:

1. This page (what exists, what it proves, where to read).
2. [What verification means](./VERIFICATION_CONTRACT.md).
3. [What the product does not do](./KNOWN_LIMITATIONS.md).
4. [Auditor path](./AUDITORS-GUIDE.md) — offline, no account.

This folder has four kinds of files. Only the first kind is current product documentation.

| Kind | What it is | How to treat it |
|------------------|-----------------|-----------------|
| **Product docs** | Recorder, Cloud, website — kept at the current version | Canonical |
| **How-to** | pytest, local review, AGT, identity | Canonical if linked below |
| **Legacy hosted** | ChatGPT / Claude / MCP on Render | Real leftover services, **not** EPI Cloud |
| **Spec / RFC / design** | Wire format, frozen RFCs, design notes | Not a user guide; version in the file may be historical |

`docs/index.html` on GitHub Pages redirects to the **file-format spec**, not this index. Product reading starts here.

---

## Three products, one repo

| Product | What it is | Canonical docs |
|---------|------------|----------------|
| **epi-recorder** | Open-source Python SDK + `epi` CLI. Records an agent run, seals a portable `.epi` file, verifies it **offline**. Apache-2.0. No account required. | [USER-GUIDE.md](./USER-GUIDE.md), root [README.md](../README.md), [CLI.md](./CLI.md) |
| **EPI Cloud** | A customer's account at `https://cloud.epilabs.org` (trial, licence, payment, team), and optionally a way to show records to somebody outside: share links for the files you *choose*, and an outside witness that hears of every decision made through the Python call (not yet with plain web requests). Sign-in creates a free workspace with no approval step; paid EPI Cloud is $300 a month by card or invoice, works with the free epi-recorder and needs no EPI Approvals licence, and is included in EPI Approvals. The hosted witness comes with every paid plan. Verification, and the witness receiver a customer runs themselves, stay free. | [CLOUD.md](./CLOUD.md), [WITNESS.md](./WITNESS.md), [STORAGE.md](./STORAGE.md) |
| **Website** | Public site `https://epilabs.org`. Marketing, in-browser verify, plans, legal. Source of truth is `website/` only. | [WEBSITE.md](./WEBSITE.md) |

How the pieces fit: [ARCHITECTURE.md](../ARCHITECTURE.md).  
Enterprise briefing (CISO / risk / procurement): [EPI_MASTER_DOCUMENTATION.md](./EPI_MASTER_DOCUMENTATION.md).

Login for the website and the CLI is **EPI Cloud**. Older Render login is retired. `epi share` and telemetry use Cloud only since 4.11.0 (no Render fallback). MCP hosting on Render still exists - see [CLOUD.md](./CLOUD.md). They are **not** the account system and **not** required to record or verify.

---

## What a `.epi` file proves — and what it does not

A sealed `.epi` proves: after sealing, these bytes were not altered, and they were signed by the private key that matches the public key in the manifest.

It does **not** prove: that every model call or tool call was captured, that the signer is who they claim until you pin their key, that policy rules are complete, or that a regulation is satisfied.

Seal, identity, and policy are three different checks. Details: [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md).

---

## Start by role

| You are… | Read first | Then |
|----------|------------|------|
| **Someone who just received a `.epi` file** | **[RECIPIENT-CARD.md](./RECIPIENT-CARD.md)** (one page, no jargon) | [FILE-SAFETY.md](./FILE-SAFETY.md), [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md) |
| **Normal user / developer** | **[USER-GUIDE.md](./USER-GUIDE.md)** | Root [README.md](../README.md), [CLI.md](./CLI.md), [FRAMEWORK-INTEGRATIONS-5-MINUTES.md](./FRAMEWORK-INTEGRATIONS-5-MINUTES.md) |
| **Risk / compliance / bank reviewer** | [EPI_MASTER_DOCUMENTATION.md](./EPI_MASTER_DOCUMENTATION.md) | [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md), [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md), [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md) |
| **Independent auditor** | [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md) | [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md), [THREAT_MODEL.md](./THREAT_MODEL.md), [WITNESS.md](./WITNESS.md) |
| **Vendor sharing a run with a customer** | [CLOUD.md](./CLOUD.md) § customer path | [WITNESS.md](./WITNESS.md), [STORAGE.md](./STORAGE.md), [CLI.md](./CLI.md) (`epi cloud`) |
| **Self-hosting capture/review** | [SELF-HOSTED-RUNBOOK.md](./SELF-HOSTED-RUNBOOK.md) | [CONNECT.md](./CONNECT.md) |
| **Spec implementer** | [spec/README.md](./spec/README.md), [spec/EPI-SPEC.md](./spec/EPI-SPEC.md) | [standards/aiuc-1-evidence.md](./standards/aiuc-1-evidence.md), [standards/scitt-predicate.md](./standards/scitt-predicate.md) |
| **Website / epilabs.org editor** | [WEBSITE.md](./WEBSITE.md) | `website/README.md` |

---

## 1. Product docs (keep current)

### epi-recorder

| Doc | Purpose |
|-----|---------|
| [USER-GUIDE.md](./USER-GUIDE.md) | What it does, where to use it, how to record / verify / share (includes the command cheat sheet) |
| [DECISION-RECORD.md](./DECISION-RECORD.md) | The category: what a Decision Record is, why not a log, ten-question checklist |
| [RELEASES.md](./RELEASES.md) | Signed release records: pin the logic version, approve it, verify a decision against it |
| [DORA-VENDOR-EVIDENCE.md](./DORA-VENDOR-EVIDENCE.md) | DORA Art. 28/30 evidence an AI vendor can hand an EU bank, with a draft contract schedule |
| Root [README.md](../README.md) | 60-second path |
| [CLI.md](./CLI.md) | Command reference (includes `epi cloud`) |
| [POLICY.md](./POLICY.md) | Policy schema and authoring |
| [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md) | Honest product boundaries |
| [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md) | Exact meaning of a verify result |
| [HUMAN-APPROVAL.md](./HUMAN-APPROVAL.md) | What a human-signed approval proves (and doesn't) |
| [APPROVALS-IT-GUIDE.md](./APPROVALS-IT-GUIDE.md) | Running EPI Approvals, the paid product, on your own server: container, company sign-in, rights, backup |
| [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md) | Offline independent check |
| [THREAT_MODEL.md](./THREAT_MODEL.md) | In-scope / out-of-scope attacks |
| [FILE-SAFETY.md](./FILE-SAFETY.md) | Is a `.epi` safe to open? (receiver guide) |
| [ENTERPRISE-EVIDENCE-PLAYBOOK.md](./ENTERPRISE-EVIDENCE-PLAYBOOK.md) | Org process around evidence |
| [SELF-HOSTED-RUNBOOK.md](./SELF-HOSTED-RUNBOOK.md) | Self-host gateway / connect |
| [FRAMEWORK-INTEGRATIONS-5-MINUTES.md](./FRAMEWORK-INTEGRATIONS-5-MINUTES.md) | SDK wrappers |
| [ACTIONS.md](./ACTIONS.md) | Composite GitHub Actions that actually exist in this repo |
| [STANDALONE-VERIFIER.md](./STANDALONE-VERIFIER.md) | Verify a `.epi` with no Python installed (`epi-verify` binary) |
| [BANK-REVIEWER-BRIEF.md](./BANK-REVIEWER-BRIEF.md) | One page for a bank's security or risk reviewer |
| [BYTE-SWEEP-APPENDIX.md](./BYTE-SWEEP-APPENDIX.md) | Full byte-flip sweep behind the seal-scope summary in KNOWN_LIMITATIONS |

### EPI Cloud

| Doc | Purpose |
|-----|---------|
| [CLOUD.md](./CLOUD.md) | Product claims, customer path |
| [WITNESS.md](./WITNESS.md) | What the witness hears, and how to check it (self-hosted endpoint or Cloud) |
| [STORAGE.md](./STORAGE.md) | Customer-owned bucket (credentials never leave the recorder) |
| [DPA.md](./DPA.md) | Data processing addendum, starting point (counsel review) |
| [SUBPROCESSORS.md](./SUBPROCESSORS.md) | Who touches customer data and what they see |
| [DATA-RETENTION.md](./DATA-RETENTION.md) | What is kept, for how long, how to delete |

### Security trust pack

| Doc | Purpose |
|-----|---------|
| [trust/README.md](./trust/README.md) | Security overview, zero-data deployment, incident response, vulnerability management, questionnaire and PDFs for vendor-risk reviewers |

### Website

| Doc | Purpose |
|-----|---------|
| [WEBSITE.md](./WEBSITE.md) | Source of truth, deploy, what not to edit |
| [DEPLOYMENT.md](./DEPLOYMENT.md) | One path per surface: Pages, Cloud Worker, legacy portal |
| `website/README.md` | Same rules, next to the HTML |

---

## 2. How-to (same product, narrower job)

| Doc | When |
|------|------|
| [CONNECT.md](./CONNECT.md) | Local review workspace (`epi connect open`) |
| [IDENTITY-ONBOARDING.md](./IDENTITY-ONBOARDING.md) | Keys, DID, pinning |
| [KEY-CUSTODY.md](./KEY-CUSTODY.md) | Signing key in an HSM / AWS KMS / Google Cloud KMS (`epi keys link`) |
| [SHARE-A-FAILURE.md](./SHARE-A-FAILURE.md) | Hand a sealed failure to another engineer |
| [PYTEST-AGENT-REGRESSIONS.md](./PYTEST-AGENT-REGRESSIONS.md) | `pytest --epi` |
| [AGT-IMPORT-QUICKSTART.md](./AGT-IMPORT-QUICKSTART.md) | Import a Microsoft AGT export into `.epi` |
| [AGT-EXPORT.md](./AGT-EXPORT.md) | Export `.epi` to AGT-shaped JSON (read-only; does not change the seal) |
| [TELEMETRY-PRIVACY.md](./TELEMETRY-PRIVACY.md) | Opt-in telemetry (off by default) |
| [PILOT-GUIDE.md](./PILOT-GUIDE.md) | Run a bank pilot in a day (for the AI vendor) |
| [MCP-DOCKER.md](./MCP-DOCKER.md) | Run the stdio MCP server in Docker |
| [WINDOWS-DISTRIBUTION.md](./WINDOWS-DISTRIBUTION.md) | Windows installers: who gets which build and who signs it |
| [RELEASING.md](./RELEASING.md) | How a PyPI release is published (signed tags required) |
| [User journey](../scripts/user_journey/README.md) | Install EPI fresh and use it like a real person, in one command, with a report |
| [ROADMAP.md](./ROADMAP.md) | Committed vs considering vs out of scope (no dates) |
| [MIGRATION.md](./MIGRATION.md) | What old `.epi` files and old recorders do under the current version, and what changes when you upgrade |
| [GOVERNANCE.md](./GOVERNANCE.md) | Who decides, how releases work, commercial terms map |
| [EPI_MASTER_DOCUMENTATION.md](./EPI_MASTER_DOCUMENTATION.md) | Bank / procurement briefing |
| [EPI-CODEBASE-WALKTHROUGH.md](./EPI-CODEBASE-WALKTHROUGH.md) | Engineers mapping the repo |

---

## 3. Evidence support for EU Annex IV (not a certificate)

These files describe **templates, schemas, and a packing CLI**. Filling them in does not make a system EU AI Act conformant.

| Doc | Purpose |
|-----|---------|
| [EU-AI-ACT-EVIDENCE-PREP.md](./EU-AI-ACT-EVIDENCE-PREP.md) | What a `.epi` can contribute to an evidence file, and what it cannot |
| [ANNEX-IV.md](./ANNEX-IV.md) | `epi annex` CLI: nine JSON section templates you author and can sign |
| [standards/aiuc-1-evidence.md](./standards/aiuc-1-evidence.md) | AIUC-1 evidence *grouping* (`epi verify --aiuc1`), not a certificate |

There is **no** 113-article “compliance matrix” and **no** CEN-CENELEC implementation claim in this repo. Those documents were removed because they read like certification.

---

## 4. MCP server

The MCP server runs locally from PyPI (`uvx epi-recorder-mcp`, listed in the Official MCP Registry as `io.github.mohdibrahimaiml/epi-recorder-mcp`), in Claude Desktop from the one-click `epi-recorder-mcp-<version>.mcpb` bundle attached to each [GitHub release](https://github.com/mohdibrahimaiml/epi-recorder/releases/latest), or in Docker ([MCP-DOCKER.md](./MCP-DOCKER.md)). A legacy hosted copy on Render still serves the ChatGPT / Claude connectors. Optional. Not required to record or verify. Not the Cloud account.

| Doc | Purpose |
|-----|---------|
| [EPI-MCP-CONTRACT.md](./EPI-MCP-CONTRACT.md) | Tools, honesty limits, what the host does not send |
| [CHATGPT-PLUGIN.md](./CHATGPT-PLUGIN.md) | ChatGPT connection / deploy notes |
| [CLAUDE-CONNECTOR.md](./CLAUDE-CONNECTOR.md) | Claude connector copy |

---

## 5. Spec, RFC, design (not the product front door)

| Path | What it is |
|------|------------|
| [spec/](./spec/) | Language-agnostic `.epi` wire format |
| [api/](./api/) | Generated gateway OpenAPI spec (regenerate, don't hand-edit) |
| [adr/](./adr/) | Architecture decision records (why, not just what) |
| [standards/scitt-predicate.md](./standards/scitt-predicate.md) | SCITT predicate notes |
| [rfcs/agt-portable-evidence-mapping.md](./rfcs/agt-portable-evidence-mapping.md) | Frozen community RFC (May 2026; names v4.1.0) |
| [epi-verifier/](./epi-verifier/) | Independent JS helper; file-integrity needs JSZip; step-chain check is not done |
| [assets/SAMPLES.md](./assets/SAMPLES.md) | Sample `.epi` files for `epi verify` |

---

## Contributing to docs

1. Edit the **canonical** file for that topic (linked from this index).
2. Do not invent paid features or claim certification. Check [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md) and [website/plans.html](../website/plans.html).
3. Keep product-doc version headers equal to `pyproject.toml`. At a release, run `python scripts/bump_doc_versions.py`; `tests/test_doc_versions.py` fails if a header is left behind. Frozen RFCs may keep their original version; label them frozen.
4. Customer docs must not contain admin keys or Cloudflare wrangler secrets, and
   must never link into the internal tree.
5. After structural changes, update this index.
6. Do not add sales talk tracks or article-by-article “compliance” tables.
7. **Nothing internal goes in `docs/`.** Founder ops, capacity and pricing math,
   execution plans, agent prompts and internal design notes live in the
   repo-root `internal/` tree. This directory is published as a website
   (`spec.epilabs.org`), so every file in it is world-readable, and a public doc
   must never link into `internal/`. `tests/test_docs_placement.py` enforces
   both halves.
