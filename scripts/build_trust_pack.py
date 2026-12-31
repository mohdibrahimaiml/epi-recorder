#!/usr/bin/env python3
"""Build the EPI trust pack artefacts.

Reproducible output for docs/trust/:

  * SECURITY-QUESTIONNAIRE.xlsx  (Questionnaire, Banks and healthcare, Summary)
  * SECURITY-QUESTIONNAIRE.csv
  * pdf/zero-data-deployment.pdf
  * pdf/security-overview.pdf

The prose lives in the Markdown files; this script does not restate it. Edit
the Markdown, then re-run:

    py -3.11 scripts/build_trust_pack.py

Requires: openpyxl, markdown, playwright (with a Chromium build installed).
"""

from __future__ import annotations

import csv
import html
import math
import posixpath
import re
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import markdown as md

ROOT = Path(__file__).resolve().parent.parent
TRUST = ROOT / "docs" / "trust"
PDF_DIR = TRUST / "pdf"
PUBLIC_DOC_BASE = "https://github.com/mohdibrahimaiml/epi-recorder/blob/main/"

HEADERS = [
    "ID",
    "Domain",
    "Question",
    "Answer (Yes / No / Partial / N/A / FILL)",
    "Explanation",
    "Evidence",
    "Action needed",
]

# --------------------------------------------------------------------------
# Questions. Answer is one of: Yes, No, Partial, N/A, FILL.
# Explanations are deliberately short and plain. Evidence is a repo path,
# a command, or a URL. FILL means "only the founder can answer this".
# --------------------------------------------------------------------------

QUESTIONS: list[tuple[str, str, str, str, str, str, str]] = [
    # Governance
    ("GOV-01", "Governance", "Is there a named owner accountable for information security?", "Partial",
     "The founder is the owner today. There is no separate security role.",
     "docs/trust/INCIDENT-RESPONSE.md", "Name the owner and a backup in writing."),
    ("GOV-02", "Governance", "Is there a written security policy reviewed at least yearly?", "Partial",
     "Security policy, threat model, incident and patch policies exist. There is no single reviewed policy set with a sign-off date.",
     "SECURITY.md, docs/THREAT_MODEL.md, docs/trust/", "Add a review date and a change log to the policy set."),
    ("GOV-03", "Governance", "Are security roles and responsibilities documented?", "Partial",
     "The incident policy names the roles that a one-person team fills. Other roles are implicit.",
     "docs/trust/INCIDENT-RESPONSE.md", "Fill the backup-contact placeholder."),
    ("GOV-04", "Governance", "Is there a documented threat and risk assessment?", "Partial",
     "A threat model lists attacks prevented and not prevented. It is not a formal, scored risk register.",
     "docs/THREAT_MODEL.md", "Add a risk register with owners and treatment."),
    ("GOV-05", "Governance", "Are legal and contractual obligations tracked?", "FILL",
     "Customer contracts and the DPA template exist, but there is no obligation register.",
     "docs/DPA.md", "Confirm the legal entity, address and governing law."),
    ("GOV-06", "Governance", "Is there a documented change-management process?", "Yes",
     "Changes go through pull requests and CI, and the release gate blocks a release if files sealed by HEAD fail on the previous release.",
     ".github/workflows/release-gate.yml", ""),
    ("GOV-07", "Governance", "Is management or board oversight of security evidenced?", "FILL",
     "EPI Labs is founder-run. No separate oversight body exists.",
     "-", "State the oversight arrangement for a bank review."),

    # Human resources
    ("HR-01", "Human resources", "Are background checks performed for staff with access to customer data?", "FILL",
     "There are no employees today. Any future hire would need a check.",
     "-", "Write the hiring security standard."),
    ("HR-02", "Human resources", "Is security awareness training required?", "FILL",
     "No formal training programme exists.",
     "-", "Adopt a short annual training record."),
    ("HR-03", "Human resources", "Are confidentiality agreements in place?", "FILL",
     "None are documented in this repository.",
     "-", "Confirm whether a contractor or advisor NDA exists."),
    ("HR-04", "Human resources", "Is access removed when a person leaves?", "N/A",
     "No staff or shared accounts exist today.",
     "-", "Revisit when the first hire starts."),

    # Asset management
    ("AST-01", "Asset management", "Is there an inventory of systems and data?", "Partial",
     "The docs describe the components and where data lives, but there is no asset register.",
     "docs/CLOUD.md, docs/trust/ZERO-DATA-DEPLOYMENT.md", "Add a one-page asset and data map."),
    ("AST-02", "Asset management", "Is data classified by sensitivity?", "Partial",
     "The pack distinguishes decision content, hashes and metadata, but there is no formal classification scheme.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md", "Adopt a simple four-level classification."),
    ("AST-03", "Asset management", "Are assets assigned to an owner?", "FILL",
     "No ownership records exist.",
     "-", "Assign owners."),
    ("AST-04", "Asset management", "Is data at rest encrypted on endpoints?", "FILL",
     "Key files use 0600 permissions. Full-disk encryption is a host setting and is not documented here.",
     "epi_core/keys.py", "Confirm disk encryption on the build and signing host."),
    ("AST-05", "Asset management", "Is media securely disposed of?", "FILL",
     "There is no device-disposal procedure.",
     "-", "Write a short disposal note."),

    # Access control
    ("IAM-01", "Access control", "Is access to production systems least-privilege?", "FILL",
     "Cloud provider access is outside this repository and could not be inspected.",
     "-", "Describe who holds production credentials."),
    ("IAM-02", "Access control", "Is MFA enforced on administrative accounts?", "FILL",
     "Not verifiable from the public code.",
     "-", "Confirm MFA on the cloud, GitHub and registrar accounts."),
    ("IAM-03", "Access control", "Is single sign-on available for EPI Cloud?", "Partial",
     "People sign in with Google, GitHub or a code by email. There is no SAML. EPI Approvals, on the customer's own server, has company sign-in with OpenID Connect.",
     "docs/trust/SECURITY-OVERVIEW.md, docs/APPROVALS-IT-GUIDE.md", ""),
    ("IAM-04", "Access control", "Are roles defined inside EPI Cloud?", "Yes",
     "Owner, member and viewer. Only an owner makes share links, deletes files, manages people and pays. A viewer only looks.",
     "docs/trust/SECURITY-OVERVIEW.md", ""),
    ("IAM-05", "Access control", "Are API keys scoped and rotatable?", "Yes",
     "Each computer has a key of its own that can add files and read none, stored at 0600. A read key is made separately. An owner ends a key at any time, and signing in again gives a new one.",
     "docs/trust/SECURITY-OVERVIEW.md, epi_cli/cloud.py", ""),
    ("IAM-06", "Access control", "Is there a joiner, mover and leaver process?", "FILL",
     "No formal process exists.",
     "-", "Write a one-page process."),
    ("IAM-07", "Access control", "Are privileged actions logged?", "Partial",
     "EPI Cloud writes down sign-ins, files, links, keys, people, plan changes and deletions. Access to the console of the cloud provider is not covered.",
     "docs/trust/SECURITY-OVERVIEW.md", "Add access to the provider's console."),
    ("IAM-08", "Access control", "Is remote administrative access controlled?", "FILL",
     "Not documented.",
     "-", "Describe the access path to production."),

    # Cryptography
    ("CRY-01", "Cryptography and keys", "Are records signed with Ed25519?", "Yes",
     "The sealed manifest is signed with Ed25519 (RFC 8032).",
     "README.md, SECURITY.md", ""),
    ("CRY-02", "Cryptography and keys", "Is a SHA-256 hash chain used for integrity?", "Yes",
     "Each step links to the previous hash, and a SHA-256 digest covers the sealed evidence.",
     "docs/VERIFICATION_CONTRACT.md, epi_core/webhook.py", ""),
    ("CRY-03", "Cryptography and keys", "Is there a documented key-management policy?", "Partial",
     "Key custody guidance covers file, HSM and KMS options. It is guidance, not a policy with owners.",
     "docs/KEY-CUSTODY.md", "Turn the guidance into a policy."),
    ("CRY-04", "Cryptography and keys", "Are private keys encrypted at rest by default?", "Partial",
     "The key file is 0600 in a 0700 directory. It is encrypted only when EPI_KEY_PASSWORD is set.",
     "epi_core/keys.py", "Recommend a passphrase or HSM in the deployment guide."),
    ("CRY-05", "Cryptography and keys", "Can the signing key live in an HSM or cloud KMS?", "Yes",
     "PKCS#11 HSMs, AWS KMS and GCP KMS are supported so the key never leaves the vault.",
     "docs/KEY-CUSTODY.md", ""),
    ("CRY-06", "Cryptography and keys", "Is key rotation supported?", "Partial",
     "Keys can be generated and revoked. There is no automated rotation schedule.",
     "docs/AUDITORS-GUIDE.md, epi_core/keys.py", "Publish a rotation runbook."),
    ("CRY-07", "Cryptography and keys", "Is key revocation supported?", "Yes",
     "A pinned key can be marked revoked locally, and EPI Cloud has a revoke endpoint.",
     "docs/AUDITORS-GUIDE.md, epi_cli/cloud.py", ""),
    ("CRY-08", "Cryptography and keys", "Are approver keys separate from the sealing key?", "Yes",
     "Approvals are signed by the approver's own key and pinned separately.",
     "docs/HUMAN-APPROVAL.md, epi_core/approvers.py", ""),
    ("CRY-09", "Cryptography and keys", "Has the cryptography been independently reviewed?", "No",
     "No third-party cryptographic review has been completed.",
     "docs/THREAT_MODEL.md", "Commission a review."),

    # Data security and privacy
    ("DAT-01", "Data security and privacy", "Is data encrypted in transit to EPI Cloud?", "Yes",
     "EPI Cloud is served over HTTPS. A self-hosted witness must sit behind a TLS proxy.",
     "docs/CLOUD.md, docs/trust/ZERO-DATA-DEPLOYMENT.md", ""),
    ("DAT-02", "Data security and privacy", "Is data encrypted at rest in EPI Cloud?", "Yes",
     "Cloudflare encrypts files, database and witness log with keys that it manages. There is no key of the customer's own.",
     "https://developers.cloudflare.com/r2/reference/data-security/", ""),
    ("DAT-03", "Data security and privacy", "Is personal data redacted by default?", "Partial",
     "Email, phone, US SSN, card numbers, IBAN, Aadhaar, India PAN and fields named like mrn or date_of_birth are caught in steps, goal and notes. Names, addresses and identifiers in free text are not.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md, epi_core/redactor.py", "Keep out of the record what must never leave."),
    ("DAT-04", "Data security and privacy", "Can redaction be turned off?", "Yes",
     "redact=False disables it and emits a warning that secrets may be written.",
     "epi_recorder/api.py", ""),
    ("DAT-05", "Data security and privacy", "Is there a data-retention policy?", "Yes",
     "Retention is defined per plan, with a 90-day export window after a paid plan ends.",
     "docs/DATA-RETENTION.md", ""),
    ("DAT-06", "Data security and privacy", "Is deletion supported?", "Partial",
     "An owner deletes single files. Files are also deleted when their time is over, with an audit record. Full account removal is a written request, by design, because the witness chain is not rewritten.",
     "docs/DATA-RETENTION.md", ""),
    ("DAT-07", "Data security and privacy", "Are witness reports minimised to hashes?", "Partial",
     "A report about a sealed file carries hashes, counts and identifiers. A report about a decision also names the action, the person who decided and the decision. Never the question, the values, the reasons or the documents.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md, epi_core/webhook.py", "Use a staff number instead of a name, or your own witness, if names must not leave."),
    ("DAT-08", "Data security and privacy", "Is there a record of processing or a DPIA?", "FILL",
     "Not documented.",
     "docs/DPA.md", "Prepare a short record of processing."),
    ("DAT-09", "Data security and privacy", "Can data be kept in a chosen location?", "Yes",
     "A self-hosted witness or customer-owned bucket keeps all content in the customer's environment.",
     "docs/WITNESS.md, docs/STORAGE.md", ""),
    ("DAT-10", "Data security and privacy", "Are backups encrypted?", "Partial",
     "The database is copied every day to Cloudflare storage, which encrypts it with keys that Cloudflare manages. The copies are kept 90 days. They are not yet encrypted with a key of our own.",
     "docs/DATA-RETENTION.md", "Encrypt the copies with a key of our own."),

    # Secure development
    ("DEV-01", "Secure development", "Is code reviewed before merge?", "Yes",
     "Changes go through pull requests. The repository history shows merged review PRs.",
     "README.md, .github/workflows/", ""),
    ("DEV-02", "Secure development", "Is static analysis run?", "Yes",
     "CodeQL, bandit and ruff run in CI.",
     ".github/workflows/codeql.yml, .github/workflows/security-audit.yml", ""),
    ("DEV-03", "Secure development", "Are dependencies scanned?", "Yes",
     "pip-audit and npm audit run in CI.",
     ".github/workflows/security-audit.yml", ""),
    ("DEV-04", "Secure development", "Is secret scanning run?", "Yes",
     "gitleaks runs over full history, and CI fails if a private key or .env is tracked.",
     ".github/workflows/security-audit.yml", ""),
    ("DEV-05", "Secure development", "Are releases signed and attested?", "Partial",
     "PyPI uses Trusted Publishing with PEP 740 attestations. The Windows installer has SHA-256 checksums and a Sigstore signature, but no Authenticode signature yet, so Windows shows an unknown publisher.",
     ".github/workflows/publish-pypi.yml, .github/workflows/build-windows-installer.yml", "Switch on Authenticode signing once SignPath approves the project (docs/WINDOWS-DISTRIBUTION.md)."),
    ("DEV-06", "Secure development", "Is an SBOM produced?", "Yes",
     "A CycloneDX SBOM is built for releases.",
     ".github/workflows/sbom.yml", ""),
    ("DEV-07", "Secure development", "Is there a security test suite?", "Yes",
     "A dedicated security test suite runs in CI alongside the unit tests.",
     ".github/workflows/security-audit.yml, tests/", ""),
    ("DEV-08", "Secure development", "Is infrastructure configuration reviewed?", "Partial",
     "wrangler, render and railway configs are in the repo, but the main Cloud Worker is not public.",
     "wrangler.toml, render.yaml, railway.toml", "State where the Worker source and review live."),

    # Vulnerability management
    ("VUL-01", "Vulnerability management", "Is there a vulnerability disclosure policy?", "Yes",
     "SECURITY.md sets a private reporting route, safe harbour and response times.",
     "SECURITY.md", ""),
    ("VUL-02", "Vulnerability management", "Are patch timelines defined by severity?", "Yes",
     "Critical 7 days, high 30, medium 90, low best effort.",
     "docs/trust/VULNERABILITY-MANAGEMENT.md", ""),
    ("VUL-03", "Vulnerability management", "Has an independent penetration test been done?", "No",
     "None has been completed.",
     "docs/THREAT_MODEL.md", "Schedule one before a large bank deal."),
    ("VUL-04", "Vulnerability management", "Is there a paid bug bounty?", "No",
     "The public challenge is credit-only.",
     "CHALLENGE.md", ""),
    ("VUL-05", "Vulnerability management", "Are security advisories published?", "Yes",
     "GitHub security advisories are the route once a fix exists.",
     "docs/trust/VULNERABILITY-MANAGEMENT.md", ""),
    ("VUL-06", "Vulnerability management", "Are supported versions defined?", "Yes",
     "4.13.x gets security fixes until 31 December 2027; older versions are no longer supported. At most one new version a month from January 2027, and only security fixes in between.",
     "SECURITY.md", ""),

    # Logging and monitoring
    ("LOG-01", "Logging and monitoring", "Are security-relevant events logged?", "Partial",
     "EPI Cloud logs sign-ins, files, links, keys, people, plan changes and deletions. CI logs are retained by GitHub. Customers cannot read the audit log themselves yet.",
     "docs/trust/SECURITY-OVERVIEW.md", "Show the audit log to the customer."),
    ("LOG-02", "Logging and monitoring", "Are logs protected against tampering?", "Yes",
     "The witness log is append-only and hash-chained with daily checkpoints.",
     "docs/WITNESS.md", ""),
    ("LOG-03", "Logging and monitoring", "Is log retention defined?", "Partial",
     "Witness and audit retention are described per plan. Operational log retention is not.",
     "docs/DATA-RETENTION.md", "State the retention for operational logs."),
    ("LOG-04", "Logging and monitoring", "Is there monitoring and alerting?", "FILL",
     "Uptime and error monitoring are not documented.",
     "-", "Describe alerting and who receives it."),
    ("LOG-05", "Logging and monitoring", "Are logs reviewed regularly?", "FILL",
     "No review cadence is documented.",
     "-", "Set a weekly review."),
    ("LOG-06", "Logging and monitoring", "Is trusted time available for records?", "Yes",
     "An optional RFC 3161 token binds a seal to an independent clock.",
     "docs/THREAT_MODEL.md, epi_core/notarize.py", ""),

    # Incident response
    ("INC-01", "Incident response", "Is there a written incident response policy?", "Yes",
     "Scope, severity, roles, steps and review are documented.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("INC-02", "Incident response", "Are severity levels defined with examples?", "Yes",
     "Critical, high, medium and low, each with EPI-specific examples.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("INC-03", "Incident response", "Is there 24/7 on-call cover?", "No",
     "EPI Labs is founder-run. There is no rota.",
     "docs/trust/INCIDENT-RESPONSE.md", "Name a backup contact."),
    ("INC-04", "Incident response", "Is there a customer notification commitment?", "Yes",
     "Affected customers within 24 hours of confirming an incident. India (CERT-In) customers without undue delay, with a target of 6 hours, so they can make their own report.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("INC-05", "Incident response", "Are post-incident reviews performed?", "Yes",
     "A review is required within 5 business days.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("INC-06", "Incident response", "Is there a tabletop exercise?", "Partial",
     "A yearly tabletop is required by policy. No exercise has been recorded yet.",
     "docs/trust/INCIDENT-RESPONSE.md", "Run and record the first one."),
    ("INC-07", "Incident response", "Is evidence preserved during an incident?", "Yes",
     "The policy requires preserving files, witness logs, audit logs and the action timeline.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),

    # Business continuity
    ("BCP-01", "Business continuity", "Is there a business continuity and disaster recovery plan?", "Partial",
     "Offline verification and the recording outbox reduce dependence on EPI Cloud. There is no full DR plan.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md", "Write a DR plan with scenarios."),
    ("BCP-02", "Business continuity", "Are recovery time and recovery point objectives defined?", "FILL",
     "No RTO or RPO is documented.",
     "-", "Set RTO and RPO for the witness and Cloud."),
    ("BCP-03", "Business continuity", "Are backups tested?", "FILL",
     "Not documented.",
     "-", "Describe backup testing."),
    ("BCP-04", "Business continuity", "Can recording continue if EPI Cloud is unavailable?", "Yes",
     "Witness reports queue in a local outbox and are retried; a failed upload never fails the seal.",
     "epi_recorder/api.py", ""),
    ("BCP-05", "Business continuity", "Can verification run without any service?", "Yes",
     "epi verify and the browser verifier work offline.",
     "docs/VERIFICATION_CONTRACT.md, epi_viewer_static/", ""),
    ("BCP-06", "Business continuity", "Is there a single point of failure?", "Yes",
     "A one-person team is a concentration risk, and a self-hosted witness without backups is another.",
     "docs/trust/INCIDENT-RESPONSE.md", "Name a backup and back up the witness log."),

    # Supply chain
    ("SUP-01", "Supply chain", "Are subprocessors listed?", "Yes",
     "The subprocessor page lists every party that can receive data, including the timestamp authorities.",
     "docs/SUBPROCESSORS.md", ""),
    ("SUP-02", "Supply chain", "Are subprocessor regions known?", "Partial",
     "Cloudflare: US. For the others the page refers to the provider.",
     "docs/SUBPROCESSORS.md", "Add the region of every provider."),
    ("SUP-03", "Supply chain", "Are DPAs in place with subprocessors?", "FILL",
     "Not documented.",
     "docs/DPA.md", "Collect the subprocessor DPAs."),
    ("SUP-04", "Supply chain", "Are subprocessor changes notified to customers?", "Partial",
     "The page commits to adding a subprocessor before it receives data, and a customer can object within 14 days. There is no message to each customer.",
     "docs/SUBPROCESSORS.md, docs/DPA.md", "Tell each customer directly."),
    ("SUP-05", "Supply chain", "Is the software supply chain monitored?", "Yes",
     "Dependency audit, SBOM, Scorecard and signed releases run in CI.",
     ".github/workflows/", ""),
    ("SUP-06", "Supply chain", "Is there an exit plan if EPI Labs disappears?", "Partial",
     "The recorder and verifier are open source and offline, so files remain verifiable. There is no formal exit plan.",
     "LICENSE, docs/STANDALONE-VERIFIER.md", "Write an exit plan."),

    # AI-specific
    ("AI-01", "AI-specific", "Is customer data used to train models?", "No",
     "EPI does not train models. It records calls to models the customer already uses.",
     "docs/FILE-SAFETY.md", ""),
    ("AI-02", "AI-specific", "Does EPI send customer data to an LLM of its own?", "No",
     "There is no EPI model in the recording or verification path.",
     "docs/THREAT_MODEL.md", ""),
    ("AI-03", "AI-specific", "Are malicious files handled safely?", "Yes",
     "The verifier treats an .epi as untrusted input, with expansion budgets and no code execution.",
     "docs/FILE-SAFETY.md", ""),
    ("AI-04", "AI-specific", "Are model inputs and outputs recorded?", "Yes",
     "Wrapped calls are captured as steps, subject to redaction.",
     "docs/VERIFICATION_CONTRACT.md", ""),
    ("AI-05", "AI-specific", "Is there human oversight of gated agent actions?", "Yes",
     "A gated tool waits for a pinned approver to sign the exact call before it runs.",
     "docs/HUMAN-APPROVAL.md", ""),
    ("AI-06", "AI-specific", "Are AI-specific risks documented?", "Yes",
     "The threat model covers tampering, replay, self-approval and what is not prevented.",
     "docs/THREAT_MODEL.md", ""),
    ("AI-07", "AI-specific", "Can a reviewer verify without trusting EPI?", "Yes",
     "The verifier is open source and offline, and the format is documented.",
     "docs/VERIFICATION_CONTRACT.md, docs/STANDALONE-VERIFIER.md", ""),
]

BANKS: list[tuple[str, str, str, str, str, str, str]] = [
    ("BANK-01", "Banks and healthcare: HIPAA", "Is EPI Labs a HIPAA business associate?", "No",
     "EPI Labs does not receive protected health information in the recommended modes. Whether a customer's use makes it a business associate is a legal question.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md", "Confirm with counsel."),
    ("BANK-02", "Banks and healthcare: HIPAA", "Is a business associate agreement available?", "No",
     "No BAA is in place yet. A DPA template exists.",
     "docs/DPA.md", "Prepare a BAA."),
    ("BANK-03", "Banks and healthcare: HIPAA", "Can protected health information be kept out of EPI Cloud?", "Yes",
     "Use a self-hosted witness, or witness-only mode with no patient data in the metadata.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md", ""),
    ("BANK-04", "Banks and healthcare: GLBA", "Is nonpublic personal information safeguarded?", "Partial",
     "Witness-only and self-hosted modes keep the record local. The redactor does not catch names or addresses.",
     "epi_core/redactor.py", "Add name and address handling for financial data."),
    ("BANK-05", "Banks and healthcare: GLBA", "Is there a written information security program?", "Partial",
     "Policies exist across several documents but are not assembled as one programme.",
     "docs/trust/", "Assemble and date the programme."),
    ("BANK-06", "Banks and healthcare: PCI DSS", "Are card numbers redacted by default?", "Yes",
     "Visa/Mastercard, Amex and card last-4 patterns are in the default set.",
     "epi_core/redactor.py", ""),
    ("BANK-07", "Banks and healthcare: PCI DSS", "Is card data stored in EPI Cloud?", "Partial",
     "Not by design. It is stored if a customer pushes or shares a file that contains it.",
     "docs/trust/ZERO-DATA-DEPLOYMENT.md", "State this in the deployment guide."),
    ("BANK-08", "Banks and healthcare: RBI outsourcing", "Is there a right to audit?", "FILL",
     "Not stated in a contract in this repository.",
     "docs/DPA.md", "Add a right-to-audit clause."),
    ("BANK-09", "Banks and healthcare: RBI outsourcing", "Is regulator access supported?", "FILL",
     "Not documented.",
     "-", "State how a regulator request is handled."),
    ("BANK-10", "Banks and healthcare: RBI outsourcing", "Can data be localised in India?", "Yes",
     "A self-hosted witness and customer-owned storage keep data in the customer's chosen location, and EPI Approvals runs on the customer's own server. EPI Cloud itself is in the US.",
     "docs/WITNESS.md, docs/STORAGE.md, docs/SUBPROCESSORS.md", ""),
    ("BANK-11", "Banks and healthcare: DORA", "Is EPI Labs an ICT third-party provider?", "Yes",
     "EPI Cloud is an ICT service to the vendor. Obligations fall mainly on the financial entity.",
     "docs/DORA-VENDOR-EVIDENCE.md", ""),
    ("BANK-12", "Banks and healthcare: DORA", "Is there a register-of-information pack?", "Partial",
     "The DORA evidence page maps controls to articles. It is not a filled register entry.",
     "docs/DORA-VENDOR-EVIDENCE.md", "Fill the provider register fields."),
    ("BANK-13", "Banks and healthcare: DORA", "Is there a documented exit plan?", "FILL",
     "No formal exit plan exists.",
     "docs/STANDALONE-VERIFIER.md", "Write one; the open-source verifier is the basis."),
    ("BANK-14", "Banks and healthcare: India DPDP", "Is personal data processed on a lawful basis?", "FILL",
     "Depends on the customer's use and contract. Not documented as a DPDP mapping.",
     "docs/DPA.md", "Confirm with counsel."),
    ("BANK-15", "Banks and healthcare: India DPDP", "Are data-principal rights supported?", "Partial",
     "Deletion and export exist in part. There is no rights-request workflow.",
     "docs/DATA-RETENTION.md", "Add a rights-request route."),
    ("BANK-16", "Banks and healthcare: CERT-In", "Can you support a customer's 6-hour CERT-In report?", "Partial",
     "India customers are notified without undue delay, with a target of 6 hours from confirmation. The first notice carries what we know; updates follow.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("BANK-17", "Banks and healthcare: CERT-In", "Are logs retained for 180 days as CERT-In expects?", "FILL",
     "Operational log retention is not defined.",
     "docs/DATA-RETENTION.md", "Set retention to at least 180 days."),
    ("BANK-18", "Banks and healthcare: NYDFS", "Is there a named CISO or equivalent?", "Partial",
     "The founder holds the role. It is not stated as a NYDFS control.",
     "docs/trust/INCIDENT-RESPONSE.md", "State the designation."),
    ("BANK-19", "Banks and healthcare: NYDFS", "Can a 72-hour breach notice be supported?", "Yes",
     "EPI notifies affected customers within 24 hours, which is inside the 72-hour window.",
     "docs/trust/INCIDENT-RESPONSE.md", ""),
    ("BANK-20", "Banks and healthcare: audit", "Is there a contractual right to audit?", "FILL",
     "Not present in a contract in this repository.",
     "docs/DPA.md", "Add the clause."),
    ("BANK-21", "Banks and healthcare: exit", "Can a customer export all their data?", "Yes",
     "An owner presses Download everything in EPI Cloud: every file, a list with fingerprints, and what the witness heard. The .epi files are portable and verifiable offline, and the witness log is a plain JSONL file.",
     "docs/DATA-RETENTION.md, docs/STANDALONE-VERIFIER.md", ""),
    ("BANK-22", "Banks and healthcare: exit", "Is data deleted on exit?", "Partial",
     "Cloud files expire and can be deleted with an audit record. Full account removal is a written request.",
     "docs/DATA-RETENTION.md", "Document the exit deletion timeline."),
]

# --------------------------------------------------------------------------
# XLSX
# --------------------------------------------------------------------------

FILLS = {
    "Yes": "C6EFCE",
    "Partial": "FFEB9C",
    "No": "FFC7CE",
    "FILL": "D9D9D9",
    "N/A": "DDEBF7",
}
HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
BODY_FONT = Font(size=9)
THIN = Side(style="thin", color="D1D5DB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WIDTHS = [9, 24, 52, 16, 62, 34, 30]


def _sheet(ws, rows, title):
    ws.title = title
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[1].height = 30

    for row in rows:
        ws.append(list(row))
        r = ws.max_row
        for c in range(1, len(HEADERS) + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        ans = ws.cell(row=r, column=4)
        ans.fill = PatternFill("solid", fgColor=FILLS.get(str(ans.value), "FFFFFF"))
        ans.alignment = Alignment(horizontal="center", vertical="center")
        # Rough auto-height so wrapped text is visible without manual resizing.
        longest = max(
            len(str(ws.cell(row=r, column=c).value or "")) / max(WIDTHS[c - 1], 8)
            for c in (3, 5, 6, 7)
        )
        ws.row_dimensions[r].height = max(18, 13.5 * math.ceil(longest))

    for i, w in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{ws.max_row}"


def build_workbook(path: Path) -> None:
    wb = Workbook()
    ws1 = wb.active
    _sheet(ws1, QUESTIONS, "Questionnaire")
    ws2 = wb.create_sheet()
    _sheet(ws2, BANKS, "Banks and healthcare")

    ws3 = wb.create_sheet("Summary")
    ws3["A1"] = "Security questionnaire summary"
    ws3["A1"].font = Font(bold=True, size=14)
    ws3["A3"] = "Answer"
    ws3["B3"] = "Questionnaire"
    ws3["C3"] = "Banks and healthcare"
    ws3["D3"] = "Total"
    for c in range(1, 5):
        cell = ws3.cell(row=3, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER

    labels = ["Yes", "Partial", "No", "N/A", "FILL"]
    for i, label in enumerate(labels, start=4):
        ws3.cell(row=i, column=1, value=label).fill = PatternFill("solid", fgColor=FILLS[label])
        ws3.cell(row=i, column=2,
                 value=f'=COUNTIF(Questionnaire!$D$2:$D${ws1.max_row},"{label}")')
        ws3.cell(row=i, column=3,
                 value=f'=COUNTIF(\'Banks and healthcare\'!$D$2:$D${ws2.max_row},"{label}")')
        ws3.cell(row=i, column=4, value=f"=B{i}+C{i}")
        for c in range(1, 5):
            ws3.cell(row=i, column=c).border = BORDER
            ws3.cell(row=i, column=c).alignment = Alignment(horizontal="center")

    total = 4 + len(labels)
    ws3.cell(row=total, column=1, value="Total").font = Font(bold=True)
    for c in range(2, 5):
        col = get_column_letter(c)
        ws3.cell(row=total, column=c, value=f"=SUM({col}4:{col}{total - 1})").font = Font(bold=True)
    for c in range(1, 5):
        ws3.cell(row=total, column=c).border = BORDER
        ws3.cell(row=total, column=c).alignment = Alignment(horizontal="center")

    ws3["A12"] = "Legend"
    ws3["A12"].font = Font(bold=True)
    legend = {
        "Yes": "In place and evidenced",
        "Partial": "Partly in place, or in place with a gap",
        "No": "Not in place",
        "N/A": "Does not apply today",
        "FILL": "Only the founder can answer this",
    }
    row = 13
    for k, v in legend.items():
        ws3.cell(row=row, column=1, value=k).fill = PatternFill("solid", fgColor=FILLS[k])
        ws3.cell(row=row, column=1).border = BORDER
        ws3.cell(row=row, column=2, value=v)
        row += 1

    ws3.column_dimensions["A"].width = 22
    ws3.column_dimensions["B"].width = 24
    ws3.column_dimensions["C"].width = 24
    ws3.column_dimensions["D"].width = 10
    wb.save(path)


def build_csv(path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(HEADERS)
        w.writerows(QUESTIONS)
        w.writerows(BANKS)


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------

DIAGRAM = """
<svg viewBox="0 0 760 300" xmlns="http://www.w3.org/2000/svg" class="flow">
  <defs>
    <marker id="a" markerWidth="9" markerHeight="9" refX="7" refY="3"
            orient="auto" markerUnits="strokeWidth">
      <path d="M0,0 L0,6 L8,3 z" fill="#374151"/>
    </marker>
    <marker id="g" markerWidth="9" markerHeight="9" refX="7" refY="3"
            orient="auto" markerUnits="strokeWidth">
      <path d="M0,0 L0,6 L8,3 z" fill="#059669"/>
    </marker>
  </defs>

  <rect x="8" y="8" width="330" height="200" rx="8" fill="#f9fafb"
        stroke="#9ca3af" stroke-dasharray="5 4"/>
  <text x="24" y="32" font-size="12.5" font-weight="700" fill="#111827">
    Customer environment</text>

  <rect x="26" y="44" width="150" height="32" rx="6" fill="#fff" stroke="#6b7280"/>
  <text x="101" y="64" font-size="11.5" text-anchor="middle" fill="#111827">Agent run</text>

  <rect x="26" y="88" width="150" height="32" rx="6" fill="#eef2ff" stroke="#4f46e5"/>
  <text x="101" y="108" font-size="11.5" text-anchor="middle" fill="#111827">EPI recorder</text>

  <rect x="26" y="132" width="150" height="44" rx="6" fill="#fff" stroke="#6b7280"/>
  <text x="101" y="151" font-size="11.5" text-anchor="middle" fill="#111827">.epi file</text>
  <text x="101" y="167" font-size="9.5" text-anchor="middle" fill="#4b5563">full record</text>

  <rect x="196" y="88" width="124" height="84" rx="6" fill="#ecfdf5" stroke="#059669"/>
  <text x="258" y="109" font-size="10.5" text-anchor="middle" fill="#111827">Witness report</text>
  <text x="258" y="125" font-size="9.5" text-anchor="middle" fill="#4b5563">hashes + ids; for a</text>
  <text x="258" y="139" font-size="9.5" text-anchor="middle" fill="#4b5563">decision also action,</text>
  <text x="258" y="153" font-size="9.5" text-anchor="middle" fill="#4b5563">who and when</text>

  <line x1="101" y1="76" x2="101" y2="86" stroke="#374151" stroke-width="1.4" marker-end="url(#a)"/>
  <line x1="101" y1="120" x2="101" y2="130" stroke="#374151" stroke-width="1.4" marker-end="url(#a)"/>
  <line x1="176" y1="104" x2="194" y2="104" stroke="#374151" stroke-width="1.4" marker-end="url(#a)"/>

  <rect x="360" y="40" width="180" height="100" rx="8" fill="#fff" stroke="#6b7280"/>
  <text x="450" y="62" font-size="11.5" font-weight="700" text-anchor="middle" fill="#111827">EPI Cloud</text>
  <text x="450" y="84" font-size="10" text-anchor="middle" fill="#374151">Witness log</text>
  <text x="450" y="97" font-size="9" text-anchor="middle" fill="#6b7280">append-only</text>
  <text x="450" y="117" font-size="10" text-anchor="middle" fill="#374151">Stored files</text>
  <text x="450" y="130" font-size="9" text-anchor="middle" fill="#6b7280">Mode C only</text>

  <rect x="570" y="40" width="180" height="100" rx="8" fill="#fff" stroke="#6b7280"/>
  <text x="660" y="62" font-size="11.5" font-weight="700" text-anchor="middle" fill="#111827">Your witness</text>
  <text x="660" y="86" font-size="10" text-anchor="middle" fill="#374151">received.jsonl</text>
  <text x="660" y="100" font-size="9" text-anchor="middle" fill="#6b7280">Mode B</text>

  <line x1="322" y1="104" x2="358" y2="84" stroke="#059669" stroke-width="1.6" marker-end="url(#g)"/>
  <text x="318" y="72" font-size="9.5" fill="#065f46">Mode A</text>

  <path d="M258,174 L258,232 L660,232 L660,142" fill="none" stroke="#059669"
        stroke-width="1.6" stroke-dasharray="5 4" marker-end="url(#g)"/>
  <text x="360" y="248" font-size="9.5" fill="#065f46">Mode B: nothing reaches EPI Labs</text>

  <path d="M176,168 L176,274 L450,274 L450,142" fill="none" stroke="#9ca3af"
        stroke-width="1.6" stroke-dasharray="4 4" marker-end="url(#a)"/>
  <text x="190" y="290" font-size="9.5" fill="#6b7280">Mode C: push or share uploads the whole file</text>
</svg>
"""

HTML_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{title}</title>
<style>
  @font-face {{
    font-family: "Inter";
    src: url("{font}") format("woff2");
    font-weight: 100 900; font-style: normal;
  }}
  @page {{ size: A4; margin: 14mm 15mm; }}
  html {{ -webkit-print-color-adjust: exact; }}
  body {{
    font-family: "Inter", "Segoe UI", system-ui, sans-serif;
    font-size: 10pt; line-height: 1.45; color: #111827;
    margin: 0;
  }}
  h1 {{ font-size: 20pt; line-height: 1.2; margin: 0 0 6pt; letter-spacing: -0.02em; }}
  h2 {{ font-size: 12.5pt; margin: 14pt 0 5pt; padding-top: 6pt;
        border-top: 1px solid #e5e7eb; }}
  h3 {{ font-size: 10.8pt; margin: 10pt 0 3pt; }}
  p {{ margin: 0 0 5pt; }}
  ul, ol {{ margin: 0 0 6pt; padding-left: 16pt; }}
  li {{ margin-bottom: 2pt; }}
  code {{ font-family: "JetBrains Mono", Consolas, monospace; font-size: 8.4pt;
          background: #f3f4f6; padding: 0.5pt 3pt; border-radius: 3px; }}
  pre {{ background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 5px;
         padding: 7pt 9pt; margin: 0 0 7pt; overflow: hidden; }}
  pre code {{ background: none; padding: 0; font-size: 8.2pt; line-height: 1.35; }}
  table {{ width: 100%; border-collapse: collapse; margin: 4pt 0 9pt;
           font-size: 8.5pt; }}
  th {{ background: #f3f4f6; text-align: left; }}
  th, td {{ border: 1px solid #d1d5db; padding: 3.5pt 5pt; vertical-align: top; }}
  tr {{ page-break-inside: avoid; }}
  a {{ color: #1d4ed8; text-decoration: none; }}
  hr {{ border: none; border-top: 1px solid #e5e7eb; margin: 10pt 0; }}
  blockquote {{ margin: 0 0 6pt; padding-left: 8pt; border-left: 3px solid #d1d5db; color: #374151; }}
  .diagram {{ margin: 6pt 0 10pt; page-break-inside: avoid; break-inside: avoid; }}
  .diagram svg {{ width: 100%; height: auto; }}
  h2, h3 {{ break-after: avoid; page-break-after: avoid; }}
  {extra_css}
</style></head>
<body><div class="wrap">{body}</div></body></html>
"""

MERMAID_RE = re.compile(r"```mermaid.*?```", re.DOTALL)

COMPACT_CSS = """
  body { font-size: 9.2pt; line-height: 1.30; }
  h2 { font-size: 11.2pt; margin: 7pt 0 3pt; padding-top: 3pt; }
  p { margin-bottom: 3pt; }
  ul, ol { margin-bottom: 3pt; }
  li { margin-bottom: 0.5pt; }
  table { font-size: 7.9pt; }
  th, td { padding: 2.3pt 4pt; }
  pre { padding: 4pt 6pt; margin-bottom: 4pt; }
  pre code { font-size: 7.6pt; }
"""


def public_doc_url(md_path: Path, href: str) -> str:
    """Resolve a relative Markdown link to the page in the public repository."""
    parts = urlsplit(href)
    if parts.scheme or parts.netloc or not parts.path:
        return href
    folder = md_path.parent.relative_to(ROOT).as_posix()
    target = posixpath.normpath(posixpath.join(folder, parts.path))
    url = PUBLIC_DOC_BASE + quote(target, safe="/")
    if parts.query:
        url += "?" + parts.query
    if parts.fragment:
        url += "#" + parts.fragment
    return url


LINK_HREF_RE = re.compile(r'(<a\s[^>]*?href=")([^"]+)(")')


def public_links(body: str, md_path: Path) -> str:
    """Rewrite local Markdown links so PDF readers get public URLs, not a temp folder."""
    def repl(match: re.Match[str]) -> str:
        href = public_doc_url(md_path, html.unescape(match.group(2)))
        return match.group(1) + html.escape(href, quote=True) + match.group(3)

    return LINK_HREF_RE.sub(repl, body)


def render_pdf(md_path: Path, out_pdf: Path, *, compact: bool = False) -> None:
    text = md_path.read_text(encoding="utf-8")
    text = MERMAID_RE.sub('\n<div class="diagram">' + DIAGRAM + "</div>\n", text)
    body = public_links(md.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "attr_list"]), md_path)
    font = (ROOT / "website" / "fonts" / "inter-latin-wght-normal.woff2").as_uri()
    doc = HTML_TEMPLATE.format(
        title=html.escape(md_path.stem),
        body=body,
        font=font,
        extra_css=COMPACT_CSS if compact else "",
    )
    tmpdir = Path(tempfile.mkdtemp(prefix="epi-trust-"))
    tmp_html = tmpdir / "doc.html"
    tmp_html.write_text(doc, encoding="utf-8")

    from playwright.sync_api import sync_playwright

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(tmp_html.as_uri(), wait_until="load")
        page.wait_for_timeout(400)
        page.pdf(
            path=str(out_pdf),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            display_header_footer=False,
        )
        browser.close()


def main() -> None:
    xlsx = TRUST / "SECURITY-QUESTIONNAIRE.xlsx"
    csv_path = TRUST / "SECURITY-QUESTIONNAIRE.csv"
    build_workbook(xlsx)
    build_csv(csv_path)
    print(f"wrote {xlsx} ({len(QUESTIONS)} + {len(BANKS)} questions)")
    print(f"wrote {csv_path}")

    for name in ("zero-data-deployment", "security-overview"):
        src = TRUST / {
            "zero-data-deployment": "ZERO-DATA-DEPLOYMENT.md",
            "security-overview": "SECURITY-OVERVIEW.md",
        }[name]
        out = PDF_DIR / f"{name}.pdf"
        render_pdf(src, out, compact=True)
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
