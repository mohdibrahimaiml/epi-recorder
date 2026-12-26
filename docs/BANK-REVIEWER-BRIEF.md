# Bank reviewer brief

One page, for the bank's security or risk reviewer. Every claim here is
checkable by running the command next to it or by following the link.
Companion documents: [security trust pack](trust/README.md).

## What a verified file proves — and does not prove

**Proves (mathematically, offline):** the recorded steps have not changed since
the file was sealed; the seal was made by the private key whose fingerprint you
pinned; and each linked approval was signed by the approver key you pinned.

**Does not prove — timing, in particular:** a review approval is signed *after*
the run has been sealed. It evidences that a person reviewed this record and
signed off on it; it does **not** prove the person approved the action *before*
it happened. If your control requires approval before the action, ask for a
**pre-action approval**: the gated tool waits until a pinned approver signs that
exact call, and `epi verify run.epi --witness-log received.jsonl
--require-pre-action-approval` checks the order against your own witness
receipts. It covers only actions routed through the gate; see
[docs/HUMAN-APPROVAL.md](HUMAN-APPROVAL.md#pre-action-approvals-before-the-action-runs)
and the pre-action limits in [docs/KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
EPI also does not prove the recorded run is the
*only* thing that happened, that the agent was honest, or that the model's
decision was correct. EPI proves provenance and integrity — not truth. See
[docs/VERIFICATION_CONTRACT.md](VERIFICATION_CONTRACT.md) and
[docs/KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## The three commands you run

```bash
epi keys trust vendor.pub --name vendor --fingerprint <fingerprint from the vendor>
epi approvers add alice@bank.com.pub --name alice@bank.com --fingerprint <fingerprint from the approver>
epi verify run.epi --policy strict --require-human-approval
```

The vendor sends you **their sealing public key file** and each approver sends
**theirs** — the commands pin files, not numbers. The two fingerprints must
arrive on a **different channel** from the file (a phone call is enough). If an
attacker swaps the file and its key, the pinned fingerprint no longer matches and
`epi verify` fails.

## What each result means

| Exit | The line to read | Meaning |
|---|---|---|
| `0` | `Result: PASS` and `Approval: VERIFIED — 2 of 2 requests` | Seal intact, signer pinned, every request signed off by a pinned approver (after sealing). |
| `2` | `Result: WARN - No declared capture scope` | Intact, signed and approved, but the vendor did not say what was recorded, so nobody can tell whether something is missing. Ask for it. |
| `1` | `Approval: INCOMPLETE — 1 of 2 requests` | Some requests have no signed approval yet. Do not act on the run. |
| `1` | `Approval: DENIED — 1 of 2 requests` | A pinned approver said no. Treat as rejected. |
| `1` | `Approval: SIGNED, APPROVER NOT PINNED` | Somebody signed, and you have not pinned that person. Confirm their fingerprint by phone. |
| `1` | `Signer: … — not pinned` | Sealed by a key you have not pinned. Confirm the fingerprint by phone. |
| `1` | `[FAIL] Verification failed` | The file changed after sealing, or a signature is bad. Do not use it. |

Add `-v` for the full report.

## Why you can rely on this

- **Verification is offline.** `epi verify` runs on your machine, from open
  source ([github.com/mohdibrahimaiml/epi-recorder](https://github.com/mohdibrahimaiml/epi-recorder)),
  with no network call required.
- **Your file stays yours unless you send it.** In witness-only and self-hosted
  modes the `.epi` file never leaves your environment. In witness-only mode EPI
  Cloud receives fingerprints, and for a decision also the action, who decided
  and when. Pushing or sharing the file uploads it. The
  [zero-data page](trust/ZERO-DATA-DEPLOYMENT.md) lists the exact fields that
  leave. Telemetry is opt-in ([TELEMETRY-PRIVACY](TELEMETRY-PRIVACY.md)).
- **You can check a file in a browser** without installing anything:
  [epilabs.org/verify](https://epilabs.org/verify). The browser reports what it
  can check offline and never claims a human approval it cannot verify.
- **You can break-test the claims yourself:** [CHALLENGE.md](../CHALLENGE.md).

## The honest gaps

- Streaming through the hosted **gateway** is not captured yet; the SDK path is.
- The **analysis** approval checks are heuristics, not proofs. The
  cryptographic proof is `epi verify --require-human-approval`.
- **Azure Key Vault** is not supported (see [docs/KEY-CUSTODY.md](KEY-CUSTODY.md)).

Each of these is a known limitation, listed in
[docs/KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), not a marketing caveat.
