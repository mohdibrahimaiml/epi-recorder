# Human approval

**Product version:** 4.13.5. Product map: [README.md](./README.md).

A sealed `.epi` can prove **"a specific, known person approved this exact
decision"** — with a signature from *that person's own key*. This page says how
to check it, what it proves and what it does not.

**Checking an approval is free, for everybody, offline.** Asking a person and
getting their signature is **[EPI Approvals](https://epilabs.org/approvals)**, part of the licensed
`epi-enterprise` package ([plans](https://epilabs.org/plans)): people approve on
their own phone or laptop, or with a key file.

Read it with [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md) (what a
verify result means) and [THREAT_MODEL.md](./THREAT_MODEL.md).

There are three moments a person can sign, and each proves something different:

| When | What it proves | How to require it |
|---|---|---|
| **Before the action ran** | this person approved exactly this call, and it ran after that, with those values | `--require-pre-action-approval` |
| **After the run was sealed** | this person read this record and signed off on it | `--require-human-approval` |
| **For a version of the AI** | this person approved this prompt, policy, model and code | `epi verify run.epi --release version.epi` |

---

## Seal, identity, approval are three different things

| Question | Answered by | Needs |
|---|---|---|
| Was this file changed after sealing? | `epi verify` integrity + signature | the file alone |
| Do I recognise who sealed it? | `epi keys trust` (a pin) | the sender's key, out of band |
| Did a **person** approve this decision? | `epi approvers add` (an approver pin) | that person's key, out of band |

An approval is a review record (version `1.2.0`) carrying a single approval
entry inside its `reviews` list, bound to the artifact and linked into the
review hash chain. It is signed with the **approver's** key, never the agent's.

A run is reported as `human_signed` only when **all** of these hold:

1. the approval record is well-formed, its `review_hash` matches its canonical
   content, its `artifact_binding` matches *this* file, and the review chain is
   intact;
2. the signature verifies against the key it names;
3. that key is pinned in the verifier's **approver** registry (`epi approvers`)
   **with the `approver` role** — a key pinned only as, say, an `auditor` does
   not count, and is reported as `signed_unknown_key`;
4. that key is **not** the key that sealed the run.

Anything else is reported honestly: `unsigned`, `signed_by_sealing_key`
("not independent of the agent"), `signed_unknown_key`, or `invalid`.

**The approver registry is not the signer registry.** Pinning a vendor's
sealing key with `epi keys trust` never makes that key an approver, and pinning
an approver never makes them a trusted sealer.

---

## Trust the people first

A file can name anybody. Only people you pinned count.

### A company with an approvals server

One fingerprint covers everybody on the company's signed list. Ask for it by
phone or take it from a contract, never from the file itself:

```bash
epi approvers add proof.epi --fingerprint "7582 cd54 0e90 5819"
```

```text
[OK] Pinned 2 people from Northwind: Alice Chen, Bob Diaz
```

The source can be a proof file or the list the company downloads from its People
page (`team.json`).

### A person with a key file

The person keeps their own key. The verifier pins its public half.

```bash
# 1. The person creates their own key (in the approver keys dir, never the agent keys dir)
epi approvers keygen alice@bank.com
#    prints the public key path (~/.epi/approver_keys/alice@bank.com.pub)
#    and: Fingerprint: 3f78 7c9e 1a2b 4c5d

# 2. The person sends that .pub file to the verifier's admin (saved here as
#    alice.pub) and reads the fingerprint to them by phone
#    (never accept the fingerprint over the same channel as the file)

# 3. The admin pins it, and must supply the fingerprint that was read aloud
epi approvers add alice.pub --name alice@bank.com --fingerprint "3f78 7c9e 1a2b 4c5d"

# 4. List what is pinned
epi approvers list
```

`epi approvers keygen` takes the name as an argument (`--name` still works),
requires encryption at rest (`--password-stdin` for pipes and CI,
`EPI_KEY_PASSWORD`, or an interactive prompt), refuses to use the agent keys
directory, and its key is stored in `EPI_APPROVER_KEYS_DIR` (default
`~/.epi/approver_keys/`). With no terminal and no password source it stops
with a clear message instead of waiting; the password is never written into
the environment. A key held in an HSM or cloud KMS works too:

```bash
epi approvers link --name alice@bank.com --uri "pkcs11:... | awskms:... | gcpkms:..."
```

`epi approvers add` **refuses** a key that is a local agent key or an already
pinned *signer* — an approver key held by the agent host proves nothing about a
person. `--force` overrides it and prints a warning.

---

## An approval after the run

The person's signature is added to the finished file. That does **not** change the
sealed evidence: the manifest, `steps.jsonl` and the seal signature are untouched,
so the original seal still verifies byte-for-byte.

### What the record carries

```json
{
  "review_version": "1.2.0",
  "reviewer_identity": {"type": "email", "value": "alice@bank.com", "role": "Approver", "verified": false},
  "reviews": [{
    "entry_type": "approval",
    "approval_version": "1.0.0",
    "approval_id": "refund-7",
    "case_level": false,
    "decision": "approve",
    "action": "refund REF-7",
    "reason": "checked against ledger",
    "approver": {"name": "alice@bank.com", "key_fingerprint": "3f787c9e1a2b4c5d"}
  }]
}
```

`reviewer_identity.verified` is always **false** on records we write. Anything
inside the file is the writer's claim; only the verifier decides, against its own
registry. `approver.key_fingerprint` is likewise a claim, checked against the
key that actually signed. `approver.name` is a claim too: the name shown is the
verifier's **own** registry entry for the signing key, and a mismatch is printed
as `(claimed: …)` with a warning (it does not make the record invalid —
registries differ between hosts).

**Backward compatibility.** The approval lives inside the existing `reviews`
list, not a new top-level field. An older reader (4.6.x) keeps `reviews`
verbatim, so its content hash is unchanged and it never raises a false tamper
alarm. It simply shows a signed review and never "human approved".

---

## Verification

```bash
epi verify run.epi -v                           # the report shows a "Human approval:" line
epi verify run.epi --require-human-approval     # exit non-zero unless satisfied
```

The default summary shows an `Approval:` line when the file carries a
human approval (or you require one), e.g. `Approval: VERIFIED — 1 of 1
requests` or `Approval: INCOMPLETE — 0 of 1 requests`; use `-v` to see
which request is missing and why, `--json` for the details, and
`--require-human-approval` when a script must enforce them.

The report gains `human_approval`: `status` (`verified` / `incomplete` / `denied`
/ `unverified` / `none` / `failed`), one entry per approval with its
`classification`, and `requests` — one result per sealed
`agent.approval.request`. When the run has sealed requests, the headline
summarises them rather than the most recent approval:

```text
Human approval: VERIFIED — 2 of 2 requests signed off by pinned approvers after sealing (alice@bank.com)
Human approval: INCOMPLETE — 1 of 2 requests signed off; missing: refund-8
Human approval: DENIED — refund-7 denied by alice@bank.com
```

An approval whose `approval_id` is not a sealed request is listed in
`approvals_not_in_run` and never makes the status `verified`.

The short (non-`-v`) summary shows the same state as one line whenever
the file carries approvals or `--require-human-approval` was given,
e.g. `Approval: VERIFIED — 2 of 2 requests`. When the only reason a
request is unmet is that the approver’s signature is by a key this
machine has not pinned, the line instead reads `Approval: SIGNED,
APPROVER NOT PINNED — pin with: epi approvers add` (pin the approver key
you confirmed out of band, then re-verify); `INCOMPLETE` is reserved
for a request nobody has signed.

`--require-human-approval` passes only when:

- **every** sealed `agent.approval.request` has a human-signed approval whose
  latest human-signed decision is `approve`; **or**
- the latest human-signed **case-level** approval is `approve` and no request
  was denied.

A human-signed `deny` on any request fails. An approval whose `approval_id` is
not a sealed request satisfies nothing (it is still reported, with
`approval_id_present: false`). A run with neither requests nor a case-level
approval fails.

**`--policy strict` does *not* imply `--require-human-approval`.** Strict is
about *who sealed this* (a pinned signer + completeness + a provable chain);
human approval is about *who approved this*. A bank that needs both asks for
both:

```bash
epi verify run.epi --policy strict --require-human-approval
```

**"Latest" means latest in the review hash chain** — walking
`previous_review_hash` back from the tail — not `reviewed_at`, which the signer
writes. A record signed by the sealing key or by an unknown key never overrides
a human decision.

---

## Verifying a release approval

A release record uses the same approver keys and registry, with one difference:
the signed review content includes the release digest.

```bash
epi release history releases/                       # who approved which version, and what changed
epi verify claim.epi --release releases/credit-policy-3.2.epi
```

An approval for one version cannot satisfy another: the digest changes, so the
signature no longer matches. As with a run approval, the verifier decides
against **its own** approver registry; a key that is not pinned is reported as
unpinned and does not count toward the threshold. The verifier's
`--min-approvals` wins when higher than the release's `required_approvals`.

Approvals are still added **after** the release is sealed, because the
signature covers the sealed bytes. `epi verify` therefore checks *when* the
approval happened using independent evidence where it exists (the approval's
own RFC 3161 token, or the `received_at` of its `epi.release_approval` witness
report) and reports `APPROVED AFTER USE` when the threshold was only reached
after the decision was sealed. It never calls that a clean match.

---

## Pre-action approvals (before the action runs)

The review approval above is a **post-seal sign-off**: a named person reviewed
the record after it was sealed. A **pre-action approval** is different: a risky
tool call waits until a pinned approver signs *that exact call*, and does not run
otherwise.

```bash
epi verify run.epi -v                          # who decided, on what, and what then ran
epi verify run.epi --witness-log received.jsonl --require-pre-action-approval
```

```text
Pre-action:  APPROVED BEFORE ACTION (Alice Chen)
             basis: recorded by the company's approvals server, not by the AI
             Alice Chen approved with changes, signed on their own device (Face ID, fingerprint or PIN)
             looked at it for 1m 35s, opened 2 of 2 documents
             changed amount: 480 -> 300
             reason: Only one of two items was broken
```

What the check does:

- **No approval at all is a failure.** `--require-pre-action-approval` exits 1
  when the file records no pre-action approval at all, not only when an
  approval fails a rule. Up to 4.13.2 the flag checked only approvals that were
  there, so a file with none passed. Affected: 4.10.0 to 4.13.2. Without the
  flag nothing changes.
- **It recomputes what was signed.** The signature covers the tool, the canonical
  arguments (`args_digest`), a nonce, the expiry, what the person was shown, their
  decision, their reason and any changed values. An approval copied to another
  request, or shown with other values, does not count.
- **It shows what was on the button.** "Approved" next to "Decline Ana's loan?" can be read as: she
  gets it. When the software that asked named both buttons (`review.yes` and `review.no`, at most 60
  letters each), the report says `approved ("Decline the loan")`. The company chose those words, so
  they never replace the report's own `approved` or `said no`. After a change it shows the change.
- **It keeps the AI's words apart from the company's.** What the AI proposed and why is `review.ai_says`
  and `review.because`. Lines that came from the company's own system, such as "The customer paid 160",
  are also in `review.facts`. The page inside the file and the proof page show those under their own
  heading. It is what the company says about itself: the signature proves that the person was shown it,
  not that it is true.
- **What ran must be what was approved.** Changed arguments stop the call and are
  recorded as `approval.args_mismatch`; one approval runs once.
- **On a phone or laptop**, the device signs only after it has checked its owner
  (Face ID, fingerprint or PIN). ES256 and RS256 keys are accepted; the address the
  person was on is part of what is signed.
- **With a key file**, the key must not live on the agent host. If its private half is
  readable from the agent's approver keys directory, the record says
  `approver_key_colocated: true`; verification labels the result *approver key
  on agent host — not independent* and it does **not** satisfy
  `--require-pre-action-approval`.
- **The company's own review rules must hold**: enough people, every document opened,
  a minimum time, a reason. An approval that skipped them does not count.
- **The order is anchored by the customer's witness.** `epi.approval_executed` is
  reported before the tool runs, so the customer holds request, response and
  execution receipts on their own clock. With `--witness-log`,
  `APPROVED BEFORE ACTION` requires the received order request < response <
  executed and prints `basis: witness received_at (independent)`. Without it,
  the basis is either `recorded by the company's approvals server, not by the AI` or
  `hash chain only (vendor-written, not independent)`, and the strict flag fails both.

What the report can say, when something is wrong:

| Words | Meaning |
|---|---|
| `ACTION BEFORE APPROVAL` | it ran first, and was approved later |
| `ACTION WITHOUT APPROVAL` | it ran, and nobody approved it |
| `DENIED BUT EXECUTED` | the person said no, and it ran anyway |
| `APPROVAL IS NOT FOR THIS ACTION` | the signature belongs to another request, or the request was changed |
| `ARGS CHANGED AFTER APPROVAL` | it ran with other values than the person signed |
| `NOT ENOUGH PEOPLE APPROVED` | two had to say yes, and one did |
| `APPROVED WITHOUT THE REQUIRED REVIEW` | a document was not opened, or a rule of the company was skipped |
| `APPROVAL EXPIRED`, `APPROVAL REUSED` | signed too late, or used for more than one action |
| `APPROVER NOT PINNED` | a good signature by somebody you have not pinned |
| `SIGNED BY SEALING KEY`, `AUTO-APPROVED (NOT HUMAN)` | not a person |
| `EXECUTION NOT WITNESSED` | the customer's log never heard that it ran |
| `NOT WHAT THE WITNESS HEARD` | the customer's log heard another question, another answer or other values |
| `APPROVAL CANNOT BE CHECKED` | the file holds a value the check cannot read |

`BLOCKED BEFORE ACTION (nothing ran)` is a good outcome: nobody approved, and nothing ran.
`TEST DECISION (no action)` is a planted test, a made-up request a company uses to see
whether its people really look.

### When nobody has to look at each one

A company can sign a **permission**: this software may do this one kind of action alone,
inside written limits, until a date. It is an ordinary signed request with the tool name
`epi.permission`, so it is checked like any other approval. An action done under it names
it (`"permission": "<its request id>"`), and `epi verify` compares the two itself:

| The permission says | The action is covered only if |
|---|---|
| `action` | it is that action |
| `at_most: {"amount": 500}` | the value is a number from 0 to 500 |
| `only: {"currency": ["EUR"]}` | the value is one of these, of the same kind |
| `any_value: ["order"]` | these are the only other values there are |
| `ai_version` | the request names the same version of the AI |
| `expires_at` | the request was made before then |

If several people have to approve the action, at least as many must have signed the
permission: one person cannot sign away a rule for two.

One value more, one unknown value, a hidden value, another version, a permission that is
unsigned, changed, signed too late or already stopped (`approval.ended`): the action is
`ACTION WITHOUT APPROVAL`. The company's own rule `always_a_person` cannot be covered at all.

The result is `DONE BY THE AI ALONE (no person saw it)`, with the name of who signed the
permission. **It is never called approved**, and `--require-pre-action-approval` fails on it:
that flag asks for a person on every action. The daily maximum and the share that still
goes to a person are part of what was signed, but one file cannot show whether they were kept.

Try to cheat with one: [break_it.py](https://epilabs.org/assets/demo/break_it.py) changes
[a sample payment](https://epilabs.org/verify/?demo=permission) in ten ways, signs each file
again with a new key, and lets `epi verify` look at it. One of the ten works: the times in a
file come from the company's own server, so it can write an earlier day. A
[witness](WITNESS.md) hears of every action made through the Python call when it happens, also when no person was asked (not yet with plain web requests).
With its list (`--witness-log`), an action it first heard of after the permission had ended is
`ACTION WITHOUT APPROVAL`, and one it never heard of is named.

---

## What an approval does NOT prove

- **A post-seal approval does not prove the approval came *before* the
  action.** It is added **after** the run is sealed — that is the only order
  that format allows, because the signature covers the sealed bytes. It
  evidences "a named person reviewed this record and signed off on it", not
  "a person approved the payment before it left". Use a **pre-action approval**
  (above) when the control requires approval before the action; it is the only
  path whose order is checked.
- **A pre-action approval proves what the gate saw, not what the process did.**
  Only actions routed through the interceptor are gated. Code that calls the
  underlying tool without the interceptor is not covered.
- **The approver approves `args_display`, not the raw values.** Secret fields
  are redacted and listed under `redacted_fields`; those fields are approved
  blind. A free-text `vendor_description` is labelled as a vendor claim, never
  as the approved arguments.
- **The approver's clock is not independent** unless the approval is witnessed
  or carries an RFC 3161 timestamp; verification prints the basis it used.
- **Not that the person saw the truth.** It proves they signed *this* artifact's
  decision; the run's contents are still whatever the recorder wrote.
- **Not that the person thought about it.** The file can show how long a page was open and
  which documents were opened, on the company's own clock. That is a fact about the
  screen, not about attention.
- **Not identity beyond the pin.** It says "the key you pinned as
  alice@bank.com signed this". Verifying that the key really belongs to Alice is
  a human step, done out of band.
- **Not that the approval is on the same host.** Registries differ; pin the key
  yourself and change nothing about the others.
- **`agent.approval.response` steps and `record(approved_by=…)` are agent
  claims.** They are labelled "reported by the agent (not signed by a person)"
  wherever the CLI prints them. They are never counted as human-signed.

## Gateway link clicks vs signed approvals

A gateway link records a **click**. Whether that click came from a logged-in
user changes what *analysis* may say about it — never what verification says.

| Kind of approval | Who can write it | Counts for "approval required" in `epi analyze`? | Counts for `--require-human-approval`? |
|---|---|---|---|
| Signed with the approver's key | only the approver's key | yes | **yes** (only this) |
| Click by a logged-in gateway user (`gateway_link_authenticated`) | the gateway — or anything that writes steps in an SDK recording | **yes**, labelled "gateway-attested (logged-in user), not a signed approval" | no |
| Anonymous link click (`gateway_link_unsigned`) | the gateway — or anything that writes steps in an SDK recording | no, labelled self-reported | no |
| Old `gateway_human` events from before 3b | the gateway (pre-3b) — or anything that writes steps in an SDK recording | yes, unchanged, with a note that anyone with the URL could trigger them | no |

So a gateway customer who has login turned on keeps their "approval required"
checks passing, while a claim that needs a *signature* still needs a person to
sign.

**`approval_source` is a claim, not a proof.** It is a plain string in the
step content, so anything that records a step can write it. At the gateway's
HTTP capture endpoints (`/capture`, `/capture/batch`, `/capture/llm` and the
proxy paths) a client-supplied gateway label is demoted to
`raw_api_unverified` and kept as `claimed_approval_source`, so the analysis can
say "the client claimed X; the gateway did not accept it". Only the gateway's
own approval route writes these labels. In an **SDK** recording the agent writes
its own steps, so it can write any label it likes — that is why the analysis
approval checks are **heuristics**. The only cryptographic proof is
`epi verify --require-human-approval` with a signed approval from a pinned
approver key.

## Fail-closed, on purpose

Anyone who can edit the file can append a review record. If they append a
**broken** one — a bad signature, a hash that does not match, a fingerprint that
does not match the signing key, a broken chain — the file's human-approval
status becomes **FAILED** and `epi verify` exits non-zero. That is deliberate:
a tampered ledger can **block** a run, but it can never **forge** an approval.
Deleting an older record breaks the chain and fails the check. **Deleting the
newest one leaves no trace in the file**: whoever hands you a file can leave out the
last "no". Your own witness log, or the approvals server's list, is what shows it.

What an attacker *cannot* do without the approver's private key is produce a
record that classifies as `human_signed`.

---

## Related

- [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md) — what a verify result means.
- [THREAT_MODEL.md](./THREAT_MODEL.md) — agent self-approval and gateway-link forgery.
- [CLI.md](./CLI.md) — `epi approvers`, `--require-human-approval`, `--require-pre-action-approval`.
- The gateway approval link records an **unsigned** click, never a human-signed
  approval. The link is a single-use, expiring token: `GET` shows a
  confirmation page (mail scanners pre-open links) and records nothing; only
  the POST records, once. The event carries
  `approval_source: "gateway_link_unsigned"`, and `epi analyze` treats it as a
  self-reported approval. A link issued before the upgrade is refused.
