# Security overview

**Product version:** 4.13.5. For a bank CISO or a vendor-risk reviewer. Every
statement about the recorder is checkable in the public repository
(`mohdibrahimaiml/epi-recorder`) or by running a command. The source of EPI Cloud
is not public. Where something is not in place, it says so.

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

- **A - witness-only:** EPI Cloud receives hashes, counts and identifiers, and
  for a decision also the action, who decided and when. Never the content.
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
  32-byte SHA-256 digest is submitted (`_build_rfc3161_request` in
  `epi_core/notarize.py`).
- **Keys at rest:** by default an Ed25519 private key file with `0600`
  permissions in a `0700` directory (`KeyManager` in `epi_core/keys.py`). It can be
  passphrase-encrypted by setting `EPI_KEY_PASSWORD`. Without that, the key file is not encrypted at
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

- **Signing in:** with Google, GitHub or a code by email (8 digits, valid for 15
  minutes, used once, five tries). There is no EPI password. A second factor is
  the one of your Google or GitHub account; EPI Cloud has none of its own, and
  no SAML.
- **Staying signed in:** a sign-in ends after 7 days without use, and after 30
  days in any case. The cookie goes only to this host, only over HTTPS, and
  scripts cannot read it. Everybody sees where they are signed in and can end one
  place or all others.
- **Roles:** an owner makes and ends share links, deletes files, adds and removes
  people and pays. A member adds files and customers. A viewer only looks.
- **Computers** sign in with a short code. Each gets a key of its own, stored at
  `~/.epi/cloud.json` with `0600` permissions. It can add files and public keys and
  cannot read any record; an owner can end it at any time.
- **Share links:** the secret part is shown once and stored as a hash. A link has
  an end date, can be limited to one customer, and can be ended at once.
- **Log:** sign-ins and sign-outs, files, links, keys, people, plan changes and
  deletions are written down.
- **At rest:** Cloudflare encrypts the [files](https://developers.cloudflare.com/r2/reference/data-security/),
  the [database](https://developers.cloudflare.com/d1/reference/data-security/)
  and the [witness log](https://developers.cloudflare.com/durable-objects/reference/data-security/).

The source of EPI Cloud is not public, so this cannot be checked in the
repository. Ask `security@epilabs.org` to be shown.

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
| `build-windows-installer.yml` | Builds the Windows installer with SHA-256 checksums and a Sigstore signature. Authenticode signing (via SignPath) is prepared, but not switched on yet |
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
(`_witness_seal` in `epi_recorder/api.py`). In Mode B the witness is yours to run and
back up. Verification works fully offline.

## 9. Retention and deletion

Per [DATA-RETENTION](../DATA-RETENTION.md): Free keeps 10 runs for 30 days;
paid plans keep runs while subscribed; after a paid plan ends there is a 90-day
export window, and "Download everything" gives an owner all files and what the
witness heard. Expiry is enforced by a nightly job, with an audit-log
record kept after the bytes are gone. Witness entries hold no content (for a
decision: the action, who decided and when) and cannot be rewritten without
breaking the chain; closing an account does not rewrite history. The database
is copied every day, and each copy is deleted after 90 days.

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
