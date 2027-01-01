# Migration guide (old `.epi` files and old recorders)

**Product version:** 4.13.5. Old files still verify — this page says what
verdicts to expect and what changed, so a legacy artifact never surprises
you. Background: [KNOWN_LIMITATIONS](./KNOWN_LIMITATIONS.md),
[spec/EPI-SPEC](./spec/EPI-SPEC.md).

## Upgrading to 4.13.5

A bug-fix release. The file format, the commands and the Python API are the same.

- **Update if anything but `epi verify` decides for you whether a file is intact.** Up to
  4.13.4, `epi ls`, `epi share`, `epi review`, `epi export-summary`, the GitHub Action, the
  chat connector and `EPIContainer.verify_integrity()` could accept a file whose steps were
  changed, swapped or missing. `epi verify` refused those files, except one: a file whose
  steps were all removed.
- **A file that passed before can fail now.** If `epi verify` refused it, that was right and
  the other places now agree. Check files that you accepted without `epi verify` again.
- **Some files that failed before pass now:** chat records with a message that had no time,
  imported logs that are out of order, and sealed Claude and ChatGPT exports. Their steps
  were never changed; the check mixed two clocks.
- **MCP server on your own computer:** sealed files go to your folder and stay there. The
  answer says where (`saved_to`) and no longer holds the file as text. A program that needs
  the text asks with `include_bytes: true`. Records sealed at the same moment no longer
  replace each other; earlier versions could lose one, and it cannot be brought back.
- **The viewer and the Decision Record look as they did in 4.12.12.** Files sealed earlier keep the
  page they were sealed with. `epi refresh-viewer` gives a file that you sealed the new page
  and signs it again with your key.
- **`epi-enterprise` 1.5.7 works with it unchanged.**

## Upgrading to 4.13.3

A small bug-fix release. Files that EPI wrote verify as with 4.13.2.

- **CI that used `--require-pre-action-approval` on files without an approval passed
  before and now fails.** Up to 4.13.2 the flag checked only approvals that were
  recorded, so a file with no pre-action approval exited 0. From 4.13.3 it exits 1
  when no pre-action approval is recorded. Affected: 4.10.0 to 4.13.2. Without the
  flag, nothing changes.
- **`epi approvers keygen` without a terminal now needs `--password-stdin` or
  `EPI_KEY_PASSWORD`.** A pipe with no terminal could hang at the hidden password
  prompt before; now it stops with a clear message. `keygen alice@bank.com` takes
  the name directly (`--name` still works).
- **Analyzer findings are corrected.** Asking a person for approval
  (`agent.approval.request`) is no longer reported as an approval over a limit.
  An approval over a limit is still found whatever the reason says; the reason
  text never counts, and a status such as `escalated` or `pending_review` still
  clears it. `client.chat.completions.stream()` works with `epi run` and
  `legacy_patching=True`.

## Upgrading to 4.13.2

A security release. Files that EPI wrote verify as with 4.13.1.

- **Update if you check files from other people.** Up to 4.13.1, a page or a text could be put
  around the signed parts of a file, and `epi verify` still called the file unchanged. What was
  signed was never affected: a changed step, decision or approval failed before, too. Now every
  byte of a file must belong to something signed, or to plain bookkeeping that agrees with it.
- **After the seal only these names may be added:** `review.json`, `review_index.json`,
  `reviews/*.json`, `review_timestamps/*.json`, and the two files of a public log's receipt in
  `artifacts/scitt/`. Any other name fails.
- **The exported record and the viewer have the design of the website.** `epi export-summary`
  writes one page a person outside the team can read, and `epi view` uses the same look and
  plain section names. Both still load nothing from the network.

## Upgrading to 4.13.1

A security release. Files that EPI wrote verify as with 4.13.0.

- **Update if you check files from other people.** Up to 4.13.0, somebody could add a field
  such as `case_id`, or a `viewer.html`, to a signed file, and `epi verify` still passed it.
  What was signed was never affected: a changed step, decision or approval failed before, too.
- **If you write `.epi` files with code of your own:** use `EPIContainer.pack`. A ZIP that you
  build by hand has to list its `viewer.html` in `file_manifest`, and must not hold `case_id`,
  `record_kind`, `release_ref`, `runtime_components` or `seal_chains` at the top level of
  `manifest.json`, because the signature does not cover them there. Such a file now fails.
- **The key "EPI Labs Official" is revoked.** If you ever trusted it, run `epi keys revoke <name>`, and
  `epi keys registry sync` if you keep a copy of the registry.

## Upgrading to 4.13

**Old `.epi` files verify as with 4.12.13.** If you come from an earlier version, read the
section below too.

- **Checking approvals is free. Asking for them moved.** These are now
  **EPI Approvals**, in the licensed `epi-enterprise` package
  ([plans](https://epilabs.org/plans)): `epi approval list|export|sign|import`,
  `epi review <file> approve`, `epi release approve`, `epi oversight report`, and
  `ApprovalGate` in Python. Each says so in one line and stops with exit code 2.
  With `epi-enterprise` 1.4 installed they work as before, under the same names, and
  the import `from epi_recorder.trust import ApprovalGate` does not change.
- **4.12.13 still has them.** You can stay on it to ask and sign without the package, but
  new fixes go into 4.13 ([supported versions](../SECURITY.md)). One is missing there: a
  file made for that purpose can change what `epi view` shows. So on 4.12.13, check files
  from other people with `epi verify`, which was never affected. Do not stay on 4.12.12 or
  earlier: they can also count a false approval.
- **A policy still protects without the package.** A rule that needs approval raises,
  and the action does not run.
- **The old in-memory gate is gone** (`ApprovalTicket`, `ApprovalRequiredError`,
  `gate.request()`, `gate.resolve()`). It never signed anything.

## Upgrading to 4.12.13

**Upgrade if you use approvals (`epi approval`, the approval gate) or signed
release records.** Versions 4.10.0 to 4.12.12 could count an approval that was
signed by somebody else, or that was given for a different action. If you do not
use either, nothing changes for you.

- **Check your old files again with 4.12.13.** The problem was in the check, not
  in the files. A file whose approvals were real verifies as before.
- **A file that now says `APPROVAL IS NOT FOR THIS ACTION`** carries an approval
  that does not match what ran. 4.12.12 did not notice it.
- **`BLOCKED BEFORE ACTION` is good news.** A person said no, or nobody answered,
  and nothing ran. Earlier versions reported that as a fault.
- **Verify with 4.12.13 on both sides.** Someone who checks your file with an
  older version does not get these checks.
- No re-seal and no configuration change is needed.

## Upgrading to 4.12.12

**Old `.epi` files verify exactly as before**, and 4.12.10 and 4.12.11 can
verify files sealed by 4.12.12. No re-seal and no configuration change is
needed.

- **Standard UUIDs are kept.** A UUID such as
  `00000000-0000-4000-8000-000000000001` was partly redacted as a card number.
  If you store UUIDs without dashes to avoid that, you can stop, but you do not
  have to.
- **A UUID already redacted in an old file cannot be recovered.**
- **Secrets are still redacted.** A UUID in a field named like `api_key`,
  `password` or `card_number` is still hidden.

## Upgrading to 4.12.11

**Old `.epi` files verify exactly as before**, and 4.12.10 can verify files
sealed by 4.12.11. No re-seal and no configuration change is needed.

- **Fewer amounts are redacted.** A bare 15- or 16-digit number, such as the
  payment amount `5000000000000000`, is now redacted as a card only when it
  passes the card checksum. A test that expects such an amount to be redacted
  needs updating.
- **An amount already redacted in an old file cannot be recovered.** The
  original value was never stored.
- **A mistyped card number may now be kept.** A bare number that fails the
  checksum is redacted only in a field named like `card_number`. Numbers
  grouped with spaces or dashes are always redacted.
- **About 1 in 10 arbitrary 15/16-digit numbers still pass by chance.** To keep
  an amount exactly, record it as fixed-width hex; see
  [USER-GUIDE.md](./USER-GUIDE.md).
- **`epi keys trust --fingerprint` now refuses any key that does not match**, and
  exits 1. Before, it was ignored for key files and `--from-did`. A script that
  passes a wrong fingerprint will now stop.

## Upgrading to 4.7

**Old `.epi` files verify exactly as before** — same verdicts, same policy, no
re-seal and no migration. What changed is around approvals.

- **Approvals are `review_version` 1.2.0.** The record shape is unchanged: an
  approval rides inside the existing `reviews` list, so an older (4.6.x) verifier
  computes the same content hash and raises no tamper alarm. It just shows a
  signed review and never "human approved". Nothing you already hold is affected.
- **A "signed review" is no longer a human approval.** `epi review` and
  `epi review bind` keep working, but their signatures classify as
  `signed_by_sealing_key` or `signed_unknown_key`, **never** `human_signed`. To
  assert that a person approved, pin their key (`epi approvers add`) and have
  them sign with `epi review <file.epi> approve`. `epi verify` gains a
  `human_approval` field and `--require-human-approval`; `--policy strict` does
  **not** imply it.
- **Analysis wording changed.** An `agent.approval.response` step (or
  `approved_by`) is labelled "reported by the agent (not signed by a person)"
  wherever the CLI and the browser print it, and an anonymous gateway link click
  no longer satisfies a policy's "approval required" rule in `epi analyze`. Cases
  already recorded by an older gateway keep their stored label and their existing
  result.
- **Gateway approval links now need a token, and old links stop working.** Every
  link issued before this change returns 403 (no fallback) — deliberately: the
  old link was an unauthenticated GET that a mail scanner could trigger on its
  own. Re-issue approvals after upgrading; new links expire after
  `EPI_APPROVAL_LINK_TTL_HOURS` (default 72).
- **Seals made by 4.7.0 are stamped 4.7.0**, so `spec_version` moved 4.6.3 →
  4.7.0 for files sealed from then on. Verification dispatches on the value
  **in the file**, so this changes nothing about artifacts you already have.

## Rule 0: never "fix" an old file by re-sealing it

A wrong number in an old artifact (e.g. the 4.4.1–4.4.6 `controls_failed`
undercount) **cannot** be corrected: changing sealed bytes breaks the file's
own signature. Recount from `results`, never from the header. A format where
old artifacts could be quietly rewritten would be a worse format.

## What to expect by seal version

| Sealed with | `epi verify` today | Notes |
|---|---|---|
| Pre-4.4.1 | WARN (legacy canonicalization) | `json.dumps(sort_keys=True)` era; verifier dispatches by `spec_version`, no re-hash. Chain check passes vacuously on pre-chain files. |
| 4.4.1–4.4.6 | Verify OK, but recount `controls_failed` from `results` | Auto-extract merge reset the baseline count. Fixed forward in 4.4.7. |
| 4.4.2 | Unusual | Withdrawn before PyPI (new field's JSON `null` broke Ed25519 for older seals). If you hold one, treat it as suspect and re-record. |
| 4.4.3+ | Current semantics | `content_truncated=false` on new seals; verify **FAILs** when `true`, **WARNs** when absent (everything through 4.4.1). |
| Pre-4.6 timestamps | Presence-only | Seal-time/checkpoint tokens attest nothing checkable. Since 4.6.0, new-scheme tokens are validated offline (imprint, CMS signature, EKU, chain). |
| All-zero viewer hash (legacy polyglot) | PASS possible, display forgeable | Outer viewer HTML is not integrity-covered. Trust `epi verify`, not the double-click colours. New seals (4.4.1+) hash the viewer; 4.6.3+ also binds it in the signed `file_manifest`. |

## Moving to envelope-v2

New seals default to `envelope-v2` (HTML shell + ZIP). A pure-ZIP handover
is one command and verifies identically:

```bash
epi migrate case.epi --out case-data.epi --legacy-zip
```

## Moving to current capture

- Through 4.4.1, long strings truncated at 2000 chars in sealed
  `steps.jsonl`. 4.4.3+ seals full payloads. Old files are incomplete
  transcripts — re-record if you need the tail.
- `epi_signature_valid` in the old AGT helper was presence-only; current
  code runs a real check. Re-verify, don't trust old helper output.
- Gateway streaming was rejected (`501`) before `epi-recorder` 4.12.0 with
  `epi-enterprise` 1.3.0. On that pair, streamed calls are captured per committed
  group; older gateways still reject them, so the gap is declared, not silent.
