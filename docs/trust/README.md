# Security trust pack

**Product version:** 4.12.13. Last reviewed: 2026-12-06.

Documents for a vendor-risk reviewer, a bank CISO or a healthcare security
team who is assessing EPI on behalf of an AI vendor's customer. They are
written to be checked, not to be believed: each factual claim points at a file,
a command or a public page, and anything EPI cannot prove is marked as a
limitation.

Looking at **EPI Approvals**, the paid product? It runs on your own server. Its
answers are on [epilabs.org/security](https://epilabs.org/security) (also as a
[CSV file](https://epilabs.org/assets/epi-approvals-security-answers.csv)), and the
[IT guide](../APPROVALS-IT-GUIDE.md) has the container, sign-in and backup. The
documents below are about the open-source recorder and EPI Cloud.

## What is here

| Document | Use it when |
|---|---|
| [Zero-data deployment](./ZERO-DATA-DEPLOYMENT.md) ([PDF](./pdf/zero-data-deployment.pdf)) | The reviewer's first question is "does any of our sensitive data leave our environment?" |
| [Security overview](./SECURITY-OVERVIEW.md) ([PDF](./pdf/security-overview.pdf)) | The reviewer wants the two-page architecture and control summary |
| [Incident response](./INCIDENT-RESPONSE.md) | The review asks how incidents are detected, handled and notified |
| [Vulnerability management](./VULNERABILITY-MANAGEMENT.md) | The review asks for patch timelines and dependency scanning |
| [Sub-processors](../SUBPROCESSORS.md) | The review asks who else can receive data |
| [Security questionnaire](./SECURITY-QUESTIONNAIRE.xlsx) ([CSV](./SECURITY-QUESTIONNAIRE.csv)) | The reviewer sends a questionnaire and wants the answers in one place |

Related documents outside this folder: [Bank reviewer brief](../BANK-REVIEWER-BRIEF.md),
[Threat model](../THREAT_MODEL.md), [Known limitations](../KNOWN_LIMITATIONS.md),
[Key custody](../KEY-CUSTODY.md), [Data retention](../DATA-RETENTION.md),
[File safety](../FILE-SAFETY.md), [DPA](../DPA.md).

## Current status, stated plainly

- No SOC 2 Type II report, no ISO/IEC 27001 audit, no HITRUST assessment.
- No independent penetration test has been completed.
- No HIPAA business associate agreement is in place yet.
- No SSO, MFA or role model inside EPI Cloud has been verified for this pack.

These are gaps, not footnotes. If the review needs any of them, the honest
answer is "not yet", and the reviewer should plan accordingly.

## How to check a claim

Claims cite a file and line at tag `v4.12.5`, or a command you can run. For
example, the redaction table can be checked against `epi_core/redactor.py`, and
the witness fields against `epi_core/webhook.py`. Download the source and look:

```bash
git clone https://github.com/mohdibrahimaiml/epi-recorder
cd epi-recorder && git checkout v4.12.5
```

## What this pack is not

Not legal advice, not a compliance statement, and not a substitute for the
reviewer's own testing. EPI helps a vendor produce evidence. It does not make
the vendor, or EPI, compliant with any framework.

## Contact

`security@epilabs.org`. The reporting process is in [SECURITY.md](../../SECURITY.md).
