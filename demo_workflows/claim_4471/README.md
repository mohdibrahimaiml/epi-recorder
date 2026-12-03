# Claim 4471: one decision, three seats

An insurance claims agent decides to pay EUR 8,400. The payout is gated: it runs
only after a pinned adjuster signs that exact payout. The run is sealed into one
`.epi` file, reported to the customer's witness, and checked by an auditor who
trusts neither the vendor nor EPI.

| Seat | What they see |
|---|---|
| Engineer | A normal agent inside `record()`, with the payout wrapped by the approval gate |
| AI vendor | `>> PAYOUT EXECUTED: EUR 8,400` after the adjuster signs; a later EUR 9,400 attempt is `BLOCKED: the arguments changed after approval` |
| Auditor | Original intact; tampered copy fails; the vendor's re-signed copy looks clean until the customer's witness log is added, then `This is not the version your witness recorded` |

## Run it

```bash
pip install epi-recorder
bash demo_workflows/claim_4471/run_demo.sh                   # about a minute
EPI_NOTARIZE=1 bash demo_workflows/claim_4471/run_demo.sh    # with a real RFC 3161 timestamp (internet needed)
```

Each seat has its own home directory (`vendor/`, `approver/`, `customer/`), so
the adjuster's private key is never readable by the agent and the witness log is
written by the customer's own `epi witness serve`. `out/` holds:

- `claim-4471.epi` — the genuine record
- `claim-4471-tampered.epi` — payout edited to EUR 84,000, nothing else
- `claim-4471-resigned.epi` — the same edit, hash chain rebuilt, re-signed with the vendor's real key
- `claim-4471-twist.epi` — the blocked EUR 9,400 attempt
- `claim-4471-evidence-pack.zip` — the reviewer's files plus `CHECK-IT-YOURSELF.txt`

`make_forgeries.py` makes the two forged copies. It uses the vendor's own key,
which is the attack a customer's witness exists to catch.

## What it does not show

- The browser verifier checks integrity, signer and the witness log. The
  pre-action approval order is checked by the CLI:
  `epi verify claim-4471.epi --witness-log received.jsonl --require-pre-action-approval`.
- Known issue: `epi verify` labels the blocked EUR 9,400 attempt
  `ACTION WITHOUT APPROVAL` although nothing ran. Show the twist in the agent's
  terminal until the verifier labels a blocked call correctly.
- The approval covers only actions routed through the gate. See
  [docs/HUMAN-APPROVAL.md](../../docs/HUMAN-APPROVAL.md) and
  [docs/KNOWN_LIMITATIONS.md](../../docs/KNOWN_LIMITATIONS.md).
