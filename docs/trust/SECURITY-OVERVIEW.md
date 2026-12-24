# Security overview

**Product version:** 4.12.13. For a bank CISO or a vendor-risk reviewer. Every
statement here is checkable in the public repository (`mohdibrahimaiml/epi-recorder`)
or by running a command. Where something is not in place, it says so.

---

## 1. What EPI is

EPI turns a decision an AI agent makes into a sealed `.epi` file: an Ed25519
signature over a SHA-256 hash chain, with an optional RFC 3161 timestamp. A
free verifier checks the file offline, and an optional customer-held witness
log makes a rewritten or withheld record visible. Human approvals are signed by
the approver's own key and bound to the exact arguments of the action.

## 2. Architecture and where data lives

The recorder runs **on your machine**, inside your process. The `.epi` file is
written wherever you point it. Three deployment modes exist
([ZERO-DATA-DEPLOYMENT](./ZERO-DATA-DEPLOYMENT.md)):

- **A - witness-only:** EPI Cloud receives hashes, counts and identifiers, never
  content.
- **B - self-hosted witness:** nothing reaches EPI Labs.
- **C - full push:** the whole record is uploaded. Not for patient or customer
  data.

Verification always runs on the reviewer's machine. The browser verifier makes
no network calls to verify a local file (`docs/THREAT_MODEL.md`, viewer note).

## 3. Data handling and redaction

Recording captures tool calls, model requests and responses, and the run's
steps. A redactor is on by default and removes common credentials and
identifiers: API keys, bearer tokens, JWTs, PEM private keys, connection
strings, email addresses, phone numbers, US SSNs and card numbers
(`epi_core/redactor.py`).

From 4.12.6 it also catches IBANs and Aadhaar numbers (only with a valid
checksum), India PAN, and fields named like `mrn`, `patient_id`, `dob`,
`aadhaar`, `pan_number` or `iban`; the run's `goal` and `notes` get the same
redaction as the steps. In 4.12.5 and earlier none of those are caught and
`goal` and `notes` are stored as written, so keep personal data out of them
on those versions.

It does **not** catch person names, postal addresses or free-text identifiers
it has no pattern for. It is a credential safety net, not a de-identification
tool. Fields that
must never leave should be kept out of the record, not entrusted to the redactor. See
[ZERO-DATA-DEPLOYMENT](./ZERO-DATA-DEPLOYMENT.md) for the full table.

## 4. Cryptography and key management

- **Signatures:** Ed25519 (RFC 8032) over the sealed manifest.
- **Integrity:** SHA-256 hash chain across steps; the signature and the chain
  are checked together. A valid signature over an unchanged manifest does not
  by itself mean every ZIP member is intact - see
  [VERIFICATION_CONTRACT](../VERIFICATION_CONTRACT.md).
- **Timestamps:** optional RFC 3161 tokens from a public authority. Only a
  32-byte SHA-256 digest is submitted (`epi_core/notarize.py:154-172`).
- **Keys at rest:** by default an Ed25519 private key file with `0600`
  permissions in a `0700` directory (`epi_core/keys.py:320-364`). It can be
  passphrase-encrypted by setting `EPI_KEY_PASSWORD`
  (`epi_core/keys.py:348-353`). Without that, the key file is not encrypted at
  rest; its protection is the file permissions and the host.
- **Hardware and KMS:** the signing key can live in any PKCS#11 HSM, AWS KMS or
  GCP KMS, so the private key never leaves the vault
  ([KEY-CUSTODY](../KEY-CUSTODY.md)). Azure Key Vault has no Ed25519 key type;
  use an HSM over PKCS#11 there.
- **Revocation:** `epi keys revoke <name>` marks a pinned key revoked in your
  local trust registry and can fail seals signed after that point
  ([AUDITORS-GUIDE](../AUDITORS-GUIDE.md)). EPI Cloud also keeps a public key
  registry with a revoke endpoint. There is no certificate authority and no
  CRL; trust is pinned out of band.
- **Approver keys are separate** from the sealing key. A pre-action approval is
  signed by the approver and binds the tool, the canonical arguments, a nonce
  and an expiry ([HUMAN-APPROVAL](../HUMAN-APPROVAL.md)).

## 5. Access control to EPI Cloud

Sign-in uses a device-code flow; the CLI stores a per-workspace API key at
`~/.epi/cloud.json` with `0600` permissions (`docs/CLOUD.md`).

**Not verified here, and not claimed:** SSO/SAML, MFA enforcement, and
role-based access inside the Cloud workspace. The Cloud Worker source is not in
the public repository, so this review could not inspect it. If you need answers
on these for a security review, ask `security@epilabs.org`.

## 6. Secure development

Every workflow is in `.github/workflows/`. The ones that bear on security:

| Workflow | What it does |
|---|---|
| `codeql.yml` | Static analysis for Python and JavaScript; results to code scanning |
| `security-audit.yml` | gitleaks over full history; fails if a private key or `.env` is tracked; `pip-audit` on runtime deps; `npm audit` on site deps; bandit (high severity) and ruff; a security test suite |
| `scorecard.yml` | OpenSSF Scorecard, SARIF to code scanning |
| `sbom.yml` | CycloneDX SBOM for the release |
| `release-gate.yml` | Files sealed by HEAD must verify on the last released tag |
| `publish-pypi.yml` | PyPI Trusted Publishing (OIDC, no tokens) with PEP 740 attestations |
| `build-windows-installer.yml` | Authenticode signing of the installer and inner `epi.exe`, via SignPath for open source |
| `key-custody.yml` | Tests external signers against SoftHSM (a software PKCS#11 token) |
| `standalone-verifier.yml`, `storage-interop.yml`, `witness-mirror.yml`, `production-smoke.yml` | Verifier, storage and witness interop checks |

## 7. Vulnerability disclosure

Report privately to the address in [SECURITY.md](../../SECURITY.md); do not open
a public issue. Acknowledgement within 5 business days, initial assessment
within 7 days. A safe-harbour clause covers good-faith research.

There is also a public challenge, [CHALLENGE.md](../../CHALLENGE.md), inviting
anyone to break the seal or forge an approval. It is credit-only: no money and
no bug bounty.

## 8. Availability

Recording does not depend on EPI Cloud. Witness reports go through a local
outbox and are retried; a failed upload never fails the seal
(`epi_recorder/api.py:2747-2760`). In Mode B the witness is yours to run and
back up. Verification works fully offline.

## 9. Retention and deletion

Per [DATA-RETENTION](../DATA-RETENTION.md): Free keeps 10 runs for 30 days;
paid plans keep runs while subscribed; after a paid plan ends there is a 90-day
export window. Expiry is enforced by a daily delete job, with an audit-log
record kept after the bytes are gone. Witness entries are hash-only and cannot
be rewritten without breaking the chain; closing an account does not rewrite
history.

## 10. Compliance status

Honest status, not aspirational:

| Framework | Status |
|---|---|
| SOC 2 Type II | **No** - not audited |
| ISO/IEC 27001 | **No** - not audited |
| HITRUST | **No** |
| Independent penetration test | **No** - none completed; `docs/THREAT_MODEL.md` says so |
| HIPAA business associate agreement | **No** - no BAA in place yet |

No target dates are published for any of these. EPI is designed to help a buyer produce evidence
for their own review. It does not make anyone compliant with any framework.

## 11. What EPI does not prove

It proves that recorded steps have not changed since sealing, that the seal was
made by the key you pinned, and that a gated action carried an approval signed
by the approver key you pinned. It does **not** prove that everything was
recorded, that recorded content is true, that the agent was honest, or that
actions outside the gate were approved. A review approval signed after a run is
not evidence of approval before it; use pre-action approvals for that. See
[THREAT_MODEL](../THREAT_MODEL.md) and [KNOWN_LIMITATIONS](../KNOWN_LIMITATIONS.md).

## 12. Security contact

`security@epilabs.org`. The reporting process is in [SECURITY.md](../../SECURITY.md).
