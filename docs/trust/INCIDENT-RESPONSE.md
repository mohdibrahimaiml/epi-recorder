# Incident response policy

**Product version:** 4.12.6. **Owner:** EPI Labs. **Last reviewed:** 2026-12-06.
Review cadence: yearly, or after any critical incident.

---

## Scope

This policy covers incidents affecting the confidentiality, integrity or
availability of EPI software, signing keys, witness logs, or data held by EPI
Cloud. It covers the recorder, the CLI, the verifier, the website and the
hosted service. It does not cover a customer's own environment, which the
customer runs.

## Severity

| Level | Definition | EPI examples |
|---|---|---|
| **Critical** | Records can be forged, hidden or read by an attacker; or many customers are affected | Signing-key compromise; witness log tampering or silent truncation; EPI Cloud data exposure; a verifier bug that reports a tampered file as intact |
| **High** | Integrity or confidentiality at risk for one customer, or a serious defect with no known exploitation | One customer's share link exposed to another; approval gate bypassable for a specific tool; private key leaked into an artifact |
| **Medium** | Limited impact, workaround exists | Redaction miss for a known identifier class; denial of service on the witness endpoint; vulnerability in a dependency with no known exploit path |
| **Low** | Minimal impact | Documentation error that could mislead a reviewer; hardening gap |

## Roles

Today EPI Labs is a solo founder, so the founder is incident lead, comms lead
and engineer. A named backup contact is required so a 3 a.m. page does not
depend on one person: `[FILL: backup contact name and reachable channel]`.

## Detection sources

- GitHub security advisories, private vulnerability reports and
  `security@epilabs.org` `[FILL: confirm live]`
- CI: gitleaks, CodeQL, Scorecard, `pip-audit`, bandit
  (`.github/workflows/`)
- The public challenge, [CHALLENGE.md](../../CHALLENGE.md)
- Customer reports and witness-gap reports (`epi witness audit`)
- Cloud provider notifications and uptime checks
- Dependency and advisory feeds

## Steps

1. **Contain.** Stop the bleeding before investigating: revoke the affected
   key (`epi keys revoke`), rotate the Cloud API key, disable the affected
   endpoint or feature, and preserve the current state. Prefer a short outage
   over continued exposure.
2. **Assess.** Decide severity, affected customers, affected records and
   whether data left the environment. Record what you know, what you assume and
   what you still need. Do not wait for certainty to start the notification
   clock, but do not notify on a guess either.
3. **Notify.** Tell affected customers within the commitments below. Give them
   what they need to act: what happened, which records, what you have done,
   what they should do, and a contact.
4. **Fix.** Ship the fix, then verify it against a reproduction. Add a
   regression test so the same class cannot return silently.
5. **Review.** Write a post-incident review within 5 business days. It states
   the timeline, root cause, impact, what worked, what did not, and dated
   actions with owners. Publish an advisory once customers are notified and the
   fix is available.

## Notification commitments

- **All affected customers: within 24 hours** of confirming an incident that
  affects their data or records.
- **Customers subject to CERT-In (India): without undue delay, with a target
  of 6 hours from confirmation**, so they can make their own CERT-In report.
  We send what we know at that point and follow up as we learn more.
- **First notice content.** What happened, when, which records or keys are
  affected, what we have done, and what the customer should do now. Updates
  follow at least every 24 hours until the incident is resolved.
- **"Confirming"** means we have evidence the incident is real, not only an
  alert.

## Evidence preservation

Do not destroy the record while fixing the problem. Preserve: the affected
`.epi` files, witness logs, Cloud audit logs, relevant CI runs, and the
timeline of actions taken. Keep copies with hashes and store them read-only.
If a key is compromised, preserve the public key and the evidence of compromise
before revoking it.

## Post-incident review and testing

- Post-incident review within **5 business days** of resolution.
- A desktop **tabletop exercise once a year**, using a critical scenario such
  as signing-key compromise. Record the date, the scenario, the gaps found and
  the actions taken.

## Customer-side reporting clocks (reference only)

These are the customer's own duties, not EPI Labs' duties. They are listed so a
customer can see how EPI's notice fits their timeline. **Verify each against
the source text before relying on it**; this table is not legal advice.

| Regime | Clock | Note |
|---|---|---|
| India CERT-In | 6 hours | From the customer's notice of the incident |
| EU DORA | Initial notice within 4 hours of classification, and within 24 hours of detection | For the financial entity's own reporting |
| EU GDPR | 72 hours | To the supervisory authority, where a personal-data breach |
| NYDFS Part 500 | 72 hours | To the superintendent |
| US HIPAA | Without unreasonable delay, within 60 days | Where a breach of protected health information |

EPI notifies the customer. The customer decides whether and how to notify a
regulator.
