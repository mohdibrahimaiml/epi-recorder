# EPI Architecture

EPI (Evidence Packaged Infrastructure) turns an AI agent's run into a signed, tamper-evident `.epi` evidence file: a portable container holding the run's step timeline, environment snapshot, file hashes and an Ed25519 signature, which anyone can re-check offline with `epi verify` and no account, API key, or network access. Tamper-evident, not tamper-proof: any change to the sealed bytes breaks the check, but nothing stops someone editing a copy.

Two surfaces live in this repo, plus one hosted service that deliberately does not:

- **epi-recorder** — SDK + CLI. Offline record / seal / verify. Required.
- **EPI Cloud** (`https://cloud.epilabs.org`) — optional hosted service: free workspace for storage and sharing; the hosted witness comes with the paid plans (Startup, Growth, Enterprise). Trust pages, Evidence Room. Login for the website and `epi cloud login`. **The server implementation is not part of this repository**; only the open client (`epi_cli/cloud.py`) and the witness protocol are. See [Open core](#open-core-what-is-free-and-what-is-paid).
- **Website** (`website/` → `https://epilabs.org`) — marketing and in-browser verify. Not a docs site; technical docs live in `docs/`.

```mermaid
flowchart LR
    SDK["epi_recorder<br/>(Python SDK)"] --> CORE["epi_core<br/>(container · hashing · signing · verification)"]
    CLI["epi_cli (epi command)"] --> CORE
    GW["epi_gateway<br/>(self-hosted runtime)"] --> CORE
    MCP["epi_mcp<br/>(hosted connector)"] --> CORE
    CORE --> EPIF[".epi file"]
    EPIF --> VERIFY["verify offline (epi verify / browser)"]
    WV["web_viewer + epi_viewer_static<br/>(offline viewer)"] --> EPIF
    CLOUD["EPI Cloud<br/>(hosted · server not in this repo)"] --> CLI
    SITE["website/<br/>(epilabs.org)"] --> CLOUD
    PORTAL["verify_portal<br/>(legacy Render share/MCP)"] --> EPIF
```

Record → steps hash chain → manifest → signature → `.epi` → verify offline:

1. `record()` captures steps into `steps.jsonl`, each step linked to the previous by `prev_hash` (first step: `"CHAIN_START"`).
2. At seal time `EPIContainer.pack()` writes the payload files and records a SHA-256 hash per file in `manifest.json` (`file_manifest`). Files are data-only by default: `record()`, `epi run` and `epi record` seal no viewer unless asked (`with_viewer=True` / `--with-viewer`), in which case `viewer.html` is embedded and listed in `file_manifest`, so the signature covers it. (The low-level `EPIContainer.pack()` keeps `embed_viewer=True` as its own default for backward compatibility.)
3. The manifest (with the public key embedded) is hashed canonically and signed with Ed25519; the signature is stored in the manifest.
4. Verification recomputes file hashes, the chain, and the signature locally — Tier 1 needs only the file.

## Packages

| Package | Responsibility | Main entry point |
|---|---|---|
| `epi_recorder/` | Python SDK: `record()` sessions, LLM/framework wrappers | `from epi_recorder import record` |
| `epi_core/` | Container pack/unpack, canonical hashing, signing, verification, policy/fault analysis | Library (`EPIContainer` in `epi_core/container.py`); no CLI script |
| `epi_cli/` | The `epi` command (record, verify, view, policy, share, **cloud**) and `epi-register` | `epi` (`epi_cli.main:cli_main`), `epi-register` (`epi_cli.register:cli_main`) |
| `web_viewer/` | Canonical browser UI for reviewing Decision Records | Opened by `epi view` |
| `epi_viewer_static/` | Browser crypto (`crypto.js`) baked into the embedded viewer when a file is sealed with a viewer; also loaded by `epi view` (the epilabs.org/verify page uses its own `website/js/epi-verify-core.js`) | Consumed by `epi_core/container.py`; no direct entry |
| `epi_gateway/` (in `epi-enterprise`) | Self-hosted capture, review, approval and share runtime - paid, not in this repository | `epi gateway serve` |
| `epi_mcp/` | Hosted evidence connector for Claude and ChatGPT (stdio for local use, Streamable HTTP for hosting) | `epi-mcp` (stdio), `epi-mcp-http` (still hosted on Render as of 4.6.2) |
| `verify_portal/` | Legacy hosted verify/share API. **Login/auth is EPI Cloud, not this service.** Since 4.11.0 `epi share` and opt-in telemetry go to EPI Cloud only (no Render fallback). MCP hosting and some `/api/*` proxies still run on Render until it is retired — see [docs/CLOUD.md](docs/CLOUD.md) | `python -m verify_portal.main` |
| `pytest_epi/` | Pytest plugin: attach `.epi` evidence to tests | `pytest --epi` |
| `website/` | Public site source (`epilabs.org`) | Edit here only. [docs/WEBSITE.md](docs/WEBSITE.md) |
| `site/` | Cloudflare Pages **build output** of `website/` | `npm run build` copies `website/` → `site/`. Do not hand-edit. |

Console entry points are declared in `pyproject.toml` `[project.scripts]` (`epi`, `epi-register`, `epi-mcp`, `epi-mcp-http`); the gateway and portal run via the `epi` CLI and `python -m` as above.

## Open core: what is free and what is paid

The trust layer is free and open source - MIT up to 4.9.0, Apache-2.0 from 4.10.0: the `.epi` format, `epi verify`, the viewer, the recorder, the customer-side witness receiver, and every offline proof check. The team gateway and the framework adapters beyond the LangChain callback are commercial (`epi-enterprise`). Verification never requires an account, a licence, or a network connection.

The operating layer is the paid product and is not in this repository: the hosted service (multi-tenancy, hosting, retention, admin), billing and entitlements, and **EPI Enterprise** - the private `epi-enterprise` package that adds `epi audit`, `epi annex`, `epi notify`, `epi chat`, the `epi enterprise` kit and their regulatory mappings. **EPI Approvals**, in the same package, is where people sign off: asking a person, getting their signature on a phone, a laptop or with a key file, approving a new version, and the report of who approved what (`epi_recorder/trust/approval.py` hands `ApprovalGate` over when the package is installed). Checking stays free: `epi verify`, `epi approvers`, `epi review` and `epi org bundle` are in the public CLI and need no licence, and `epi_core/pre_action.py` and `epi_core/passkey.py` hold every check of an approval. Nothing in this repository can sign one. The paid commands are discovered through the `epi.plugins` entry point and require a signed offline licence; the public CLI is complete without them. Keeping that code private protects future development; it does **not** make the earlier published versions secret.

Rule for contributors: no paid code may enter the published wheel (`scripts/audit_wheel.py` enforces the allowlist), and `epi verify` must never gain a licence check or a network call.

## How integrity works

- **SHA-256 everywhere.** File bytes, canonical forms and key ids all hash with SHA-256 (`epi_core/serialize.py`, `epi_core/container.py`).
- **Canonical JSON is RFC 8785 (JCS) for spec 4.4.1 and later** (`epi_core/serialize.py`, `epi_core/_version.py`). Older specs verify under their original legacy-JSON/CBOR canonicalization via one dispatch function — sign and verify always use the same selection.
- **`steps.jsonl` is hash-chained.** Step 0 carries the genesis marker `prev_hash: "CHAIN_START"` (the sealer writes it); step N>0 carries the canonical hash of step N−1. A marker past index 0 is reported as a break (`epi_cli/verify.py`).
- **`file_manifest` maps each sealed file to its SHA-256** (`epi_core/schemas.py`). Verification recomputes every entry; any mismatch fails integrity.
- **Ed25519 signature over the canonical manifest hash, signature field excluded.** Stored as `ed25519:<keyname>:<hex>`, where `keyname` is the first 16 hex chars of SHA-256 of the hex-encoded public key (`epi_core/trust.py`).
- **The public key is embedded in the manifest before signing**, so Tier-1 verification needs no server, account, or trust registry (`epi_core/trust.py`).
- **RFC 3161 timestamp tokens are validated offline by `epi verify`.** Seal time stamps a recomputable imprint (`epi-tsa-imprint/v1`, `epi_core/notarize.py`) with two independent TSAs; verification checks imprint, CMS signature, signer EKU and chain to pinned roots (`epi_core/tsa_verify.py`, `epi_core/assets/tsa_roots/`). Pre-4.6 tokens report legacy/presence only. Checkpoints validate the same way (`epi_core/checkpoints.py`). The browser viewer never validates — it says so.

## Where to read next

- [Codebase walkthrough](docs/EPI-CODEBASE-WALKTHROUGH.md) — how the parts fit and the main runtime paths.
- [File format spec](docs/spec/EPI-SPEC.md) — the authoritative wire format.
- [Verification contract](docs/VERIFICATION_CONTRACT.md) — exactly what a verify result means (and does not mean).
- [Threat model](docs/THREAT_MODEL.md) — which attacks are prevented and which are out of scope.
- [Docs map](docs/README.md) — recorder, Cloud, website.
- [EPI Cloud](docs/CLOUD.md) — customer path and product claims (founder ops are internal and are not linked from here).
- [Website](docs/WEBSITE.md) — `website/` is the only public-site source.
- [MCP contract](docs/EPI-MCP-CONTRACT.md) — legacy Render connector tools and honesty limits (not EPI Cloud).
