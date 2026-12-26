# Zero-data deployment: what leaves your environment

**Product version:** 4.13.1. Code references name the file and the function, so a
reviewer can check them against the public repository.

Related: [WITNESS.md](../WITNESS.md), [CLOUD.md](../CLOUD.md),
[STORAGE.md](../STORAGE.md), [THREAT_MODEL.md](../THREAT_MODEL.md),
[FILE-SAFETY.md](../FILE-SAFETY.md).

---

## Read the title precisely

EPI has three deployment modes. In two, **no decision content leaves your
systems**. In the third, it does.

"Zero-data" here means *zero decision content* - no prompts, no model output,
no tool arguments, no customer records. It does **not** mean zero bytes. Mode A
still sends a small, fixed set of hashes and identifiers to EPI Cloud. When
people decide with EPI Approvals, it also sends the name of the action, the
**name of the person who decided**, and the decision. That name is personal data,
and other identifiers can be if you choose to make them so. This page lists every
field so you can decide for yourself.

| Mode | Decision content leaves? | What EPI Labs can see |
|---|---|---|
| **A** - witness-only on EPI Cloud | No | Hashes, step counts, key identifiers, a workflow UUID, an audience label. For decisions by people also the action, who decided, the decision and the times |
| **B** - self-hosted witness | No | Nothing at all |
| **C** - full push to EPI Cloud | **Yes** | The entire record, including every step |

---

## Mode A - witness-only on EPI Cloud

The full `.epi` file stays in your storage. At seal time the recorder sends one
small report to EPI Cloud, and for a decision by a person three: it was asked,
answered, carried out. EPI Cloud keeps the reports in an append-only,
hash-chained log so a file that is later rewritten or withheld shows up as a
gap.

### Exactly what leaves

**When a file is sealed.** Every field comes from `build_witness_payload` in
`epi_core/webhook.py`. Fields set to `null` are omitted entirely.

| Field | Value sent | Notes |
|---|---|---|
| `schema` | `epi-witness/v1` | Constant |
| `type` | `epi.sealed` | Constant |
| `workflow_id` | A UUID | **Not** the run name. Generated per run (`workflow_id` in `epi_core/schemas.py`) |
| `manifest_hash` | SHA-256 hex | Hash of the signed manifest |
| `file_sha256` | SHA-256 hex | Hash of the whole `.epi` file |
| `content_digest` | SHA-256 hex | Hash covering every manifest field and file hash except the signature and later receipts |
| `public_key` | Ed25519 public key, hex | Public only. The private key never leaves your machine |
| `key_fingerprint` | 16 hex chars | Short id of the signing key |
| `steps` | Integer | Count of sealed steps, including EPI's own session/environment steps |
| `sealed_at` | ISO-8601 timestamp | **The recorder's clock**, not a trusted time |
| `seal_timestamp` | `{status, gen_time}` | Whether an RFC 3161 token exists, and its time if so |
| `seal_seq` | Integer | Position in your customer's seal chain |
| `ledger_id` | UUID | Which chain this belongs to |
| `prev_seq` | Integer | Previous link in the chain |
| `prev_content_digest` | SHA-256 hex or `genesis` | Previous link in the chain |
| `audience` | String, e.g. `url:afa13b8b8baaa5d8` | A hash of the witness URL, or your explicit `customer=` label |
| `nonce` | Random hex | Present when one seal is reported to several audiences |
| `case_id` | String | Only for gateway exports. An identifier, never case content |
| `goal` | Free text | **Only if `witness_include_goal=True`**. Off by default. See the warning below |

**When a person decides** ([EPI Approvals](https://epilabs.org/approvals)). The
functions are `build_approval_request_payload`, `build_approval_response_payload`
and `build_approval_executed_payload` in the same file.

| Field | Value sent | In the report that |
|---|---|---|
| `request_id` | A random number for the question | all three |
| `request_digest` | SHA-256 hex of the question | all three |
| `tool` | **The name of the action**, for example `pay_claim` | it was asked, it ran |
| `args_digest` | SHA-256 hex of the action and its values | it was asked, it ran |
| `requested_at`, `expires_at` | When it was asked, and until when it can be answered | it was asked |
| `release_ref` | Which signed release was running, if you use releases | it was asked |
| `decision` | `approve` or `deny` | it was answered |
| `approver` | **The name of the person who decided.** Personal data | it was answered |
| `approver_key_fingerprint` | Short id of the key. Empty when it was signed on a phone or computer with EPI Approvals | it was answered |
| `signed_at` | When it was signed | it was answered |
| `signature_hash`, `response_signature_hash` | SHA-256 hex of the signature | it was answered, it ran |
| `auto` | `true` when software answered and no person | it was answered |
| `chain_head` | SHA-256 hex of the last recorded step | it ran |
| `executed_at` | When it ran | it ran |

**When you use releases or heartbeats.** `epi release` reports the name, version and
digest of the release, how many approvals it needs, and who approved it.
`epi witness heartbeat` reports the number of the last sealed file with its digest.
Both carry the identifiers of the key.

The report also carries a signed header, `X-EPI-Seal-Signature`, and the
receiver checks an HMAC shared between you and EPI Cloud
(`epi_cli/main.py` witness commands; `epi_core/witness_receiver.py`).

### What EPI Labs can and cannot see

**Can see:** that a run was sealed, when according to your clock, how many
steps it had, which public key signed it, and which chain position it holds.
For a decision: which action, who decided, what, and when. Over time, the cadence
and volume of your sealing and your decisions.

**Cannot see:** the workflow name, the goal (unless you switch it on), the
question that a person was asked, any step content, any tool arguments, the
reasons, the documents, any model output, the `.epi` file, or your private key.

### Set it up

```bash
# On the machine that records. This sets the address and the secret for you:
epi cloud login

# Or by hand, with the two values from your account:
export EPI_WITNESS_URL="https://cloud.epilabs.org/w/<your-inbox>"
export EPI_WITNESS_SECRET="<the secret that belongs to it>"

# Record as usual; the report is queued and delivered in the background.
epi record --out run.epi -- python your_agent.py

# See what is delivered, pending or failed:
epi witness status
epi witness flush      # retry anything pending
```

The seal does not wait on the network. Reports go through a local outbox and
are retried (`docs/CLOUD.md`, "Auto-push does not block the request").

### One opt-in that changes the answer

`witness_include_goal` defaults to `False`. If you set it to `True`, the goal
string is added to the witness report.

- **4.12.6 and later:** the goal goes through the redactor first, even with
  `redact=False`. In *"Approve refund for Priya Sharma, IBAN
  GB33BUKB20201555555555"* the IBAN is replaced, but the name **Priya Sharma
  still reaches EPI Cloud**: names are not caught.
- **4.12.5 and earlier:** the raw goal reaches EPI Cloud verbatim.

Do not enable it for bank customer data or patient data. If you need a
human-readable label on the Cloud side, use `customer=` with a code, not a
name.

### Limits

- The witness proves a file **was reported**. It cannot prove a file you never
  sealed and never reported existed. Absence of a report is not proof of
  absence.
- Hashes reveal equality, not content: two runs with identical content produce
  identical digests, so an observer can tell "same" from "different".
- `sealed_at` is your clock. Treat it as a claim until an RFC 3161 token backs
  it.

---

## Mode B - self-hosted witness

You run the witness receiver yourself. Nothing reaches EPI Labs in this mode.

```bash
# On a host inside your network:
epi witness serve \
  --host 0.0.0.0 \
  --port 8099 \
  --out /var/lib/epi/received.jsonl \
  --secret "<shared secret>"
```

Put it behind a TLS-terminating reverse proxy; the built-in server speaks
plain HTTP and the help text says so. Then point the recorder at it:

```bash
export EPI_WITNESS_URL="https://witness.internal.example/epi"
export EPI_WITNESS_SECRET="<same secret>"
```

Checking later, against your own log:

```bash
epi verify run.epi --policy strict --witness-log /var/lib/epi/received.jsonl
epi witness audit           # gaps, forks, broken links, tail gaps
```

**What EPI Labs can see:** nothing. **What you must run:** a small service, its
storage, backups of that storage, and TLS in front of it. If the witness host
is lost and not backed up, you lose the ability to prove a gap.

---

## Mode C - full push to EPI Cloud

The record itself is uploaded: the full manifest and the `.epi` bytes.

The client first registers the upload, sending the **entire manifest** plus the
file's SHA-256, CRC-32, size, an agent label and a reason,
then uploads the file (`_upload` in `epi_cli/cloud.py`). The file holds every
step, so this mode sends decision content, tool arguments, model output and any
personal data the redactor missed.

```bash
epi cloud login                 # device-code sign-in; choose the customer
epi cloud push run.epi          # upload one selected file
```

`epi share` also uploads the whole file, to EPI Cloud, with no fallback
(`PRIMARY_SHARE_API_URL` in `epi_cli/share.py`). So does adding a file in the
browser, under Records.

**Do not use Mode C for patient data or bank customer data.** Use it for
samples, disputes and demos where the content is already safe to hand over.

Watch out for `epi cloud login --auto-push`: it turns every seal into a full
upload, which silently moves you from Mode A to Mode C. Auto-push is opt-in
(`_auto_push_cloud` in `epi_recorder/api.py`, gated by `auto_push_enabled` in
`epi_cli/cloud.py`), but once enabled it is easy to forget.

---

## Data flow

```mermaid
flowchart LR
  subgraph Customer["Customer environment"]
    A[Agent run] --> R[EPI recorder]
    R --> F[(".epi file<br/>full record")]
    R --> W["Witness report<br/>hashes + ids<br/>for a decision: action, who, when"]
  end
  subgraph Cloud["EPI Cloud (Cloudflare)"]
    L[("Witness log<br/>append-only")]
    S[("Stored files<br/>Mode C only")]
  end
  W -->|Mode A| L
  W -->|Mode B| B[("Your own witness<br/>received.jsonl")]
  F -.->|"Mode C: push / share"| S
  F -->|"stays local in A and B"| F
```

---

## The three checks you asked for

### 1. Can approver names, tool names or decision labels in the metadata hold personal data?

- **In the report about a sealed file:** no, by design. The report has no field
  for an approver name, a tool name or a decision label. It carries a UUID,
  hashes and counts.
- **In a report about a decision:** yes. It carries the name of the person who
  decided, the name of the action and the decision. You choose the names of
  actions: keep customers and patients out of them. If the names of your people
  must not leave, add them with a staff number instead of a name, or run the
  witness yourself (mode B).
- **In the `.epi` record itself:** yes. Every step you log can contain names,
  ids and free text, and steps are redacted only for the patterns listed
  below. The manifest's `goal` and `notes` get the same redaction as steps
  from 4.12.6. In 4.12.5 and earlier they are written **as you pass them**, so
  on those versions keep personal data out of `goal` and `notes`. The run name
  falls back to the goal text when you do not pass one and is written into the
  `session.start` step, where normal step redaction applies.

- **The one field that leaks raw text to the witness** is the opt-in `goal`
  described above. Leave it off.

### 2. What the redactor catches and misses

The default patterns are in `epi_core/redactor.py`. Rows marked *4.12.6* are
not caught by 4.12.5 and earlier.

| Catches by default | Does **not** catch by default |
|---|---|
| Email addresses | Person names |
| Phone numbers with separators or a leading `+`, including `+91 98765 43210` (5-5 groups: *4.12.6*) | Postal addresses |
| US Social Security numbers | Account numbers other than IBAN |
| 15/16-digit card numbers (a bare number must pass the card checksum), card last-4 | National ids other than SSN, Aadhaar and PAN |
| IBAN and Aadhaar with a valid checksum, India PAN (*4.12.6*) | Medical record numbers or patient ids written in free text |
| Fields named `mrn`, `patient_id`, `dob`, `date_of_birth`, `aadhaar`, `pan_number`, `iban` (*4.12.6*) | Dates of birth in free text |
| API keys for common providers, Bearer/Basic tokens, JWTs | Free-text identifiers of any other kind |
| PEM private keys, connection strings | |

A bare number is only treated as PII when the **field name** says so - `ssn`,
`phone`, `mobile`, `telephone`, `fax` and, from 4.12.6, the health and
identity names above (`_is_pii_key` in `epi_core/redactor.py`). A bare `123456789` under `order_id` is left alone;
under `ssn` it is redacted. You can add patterns with `EPI_REDACT_PATTERNS`,
add exact secrets with `EPI_REDACT_SECRETS`, and exempt a field with
`redaction.allowlist_fields`.

Two things follow. First, redaction is a safety net for credentials and common
identifiers, not a de-identification tool for patient or customer data. If a
field must never leave, keep it out of the record rather than relying on
redaction. Second, the redactor runs on the record. In a witness report it only
runs on `goal` (from 4.12.6): names of actions and people are sent as they are.

### 3. What the RFC 3161 timestamp request sends

A 32-byte SHA-256 digest, and nothing else that identifies you
(`_build_rfc3161_request` in `epi_core/notarize.py`). The request contains a hash algorithm
identifier, the digest, and a nonce. No file, no filename, no key, no content.

The default authority is `https://freetsa.org/tsr`, with
`http://timestamp.digicert.com` as a backup (`_BUILTIN_TSA_URLS` in the same
file). `EPI_NOTARIZE=0` turns it off.
The authority learns that *some client* asked for a timestamp at a given
moment. It cannot read what was timestamped.

---

## Recommendation by sector

| Sector | Use | Why |
|---|---|---|
| **Banks and insurers** | A or B | A keeps content local and gives you a tamper-evident log held by a third party; B removes EPI Labs entirely. Prefer B where outsourcing rules require it |
| **Healthcare** | B, or A with no patient data in metadata | B keeps everything in your environment. If you use A, keep patient identifiers out of the names of actions, the run name, the case id and the audience label; never enable `witness_include_goal` |
| **Everyone else** | Any | Choose by how much you want EPI Labs to hold |

If a reviewer asks "does our data leave?", the answer is: in Mode A, only
hashes and identifiers leave, and for a decision the action, who decided, the
decision and the times; in Mode B, nothing leaves; in Mode C, everything does.
Point them at the field tables above.
