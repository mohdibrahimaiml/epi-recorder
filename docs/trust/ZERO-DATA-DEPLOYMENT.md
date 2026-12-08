# Zero-data deployment: what leaves your environment

**Product version:** 4.12.6. Code references are to that tag, so a reviewer can
check them against the public repository.

Related: [WITNESS.md](../WITNESS.md), [CLOUD.md](../CLOUD.md),
[STORAGE.md](../STORAGE.md), [THREAT_MODEL.md](../THREAT_MODEL.md),
[FILE-SAFETY.md](../FILE-SAFETY.md).

---

## Read the title precisely

EPI has three deployment modes. In two, **no decision content leaves your
systems**. In the third, it does.

"Zero-data" here means *zero decision content* - no prompts, no model output,
no tool arguments, no customer records. It does **not** mean zero bytes. Mode A
still sends a small, fixed set of hashes and identifiers to EPI Cloud, and some
of those identifiers can be personal data if you choose to make them so. This
page lists every field so you can decide for yourself.

| Mode | Decision content leaves? | What EPI Labs can see |
|---|---|---|
| **A** - witness-only on EPI Cloud | No | Hashes, step counts, key identifiers, a workflow UUID, an audience label |
| **B** - self-hosted witness | No | Nothing at all |
| **C** - full push to EPI Cloud | **Yes** | The entire record, including every step |

---

## Mode A - witness-only on EPI Cloud

The full `.epi` file stays in your storage. At seal time the recorder sends one
small report to EPI Cloud. EPI Cloud keeps that report in an append-only,
hash-chained log so a file that is later rewritten or withheld shows up as a
gap.

### Exactly what leaves

Every field below comes from `build_witness_payload`
(`epi_core/webhook.py:673-730`), called at seal time from
`epi_core/webhook.py:871-884`. Fields set to `null` are omitted entirely.

| Field | Value sent | Notes |
|---|---|---|
| `schema` | `epi-witness/v1` | Constant |
| `type` | `epi.sealed` | Constant |
| `workflow_id` | A UUID | **Not** the run name. Generated per run (`epi_core/schemas.py:215`) |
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

The report also carries a signed header, `X-EPI-Seal-Signature`, and the
receiver checks an HMAC shared between you and EPI Cloud
(`epi_cli/main.py` witness commands; `epi_core/witness_receiver.py`).

### What EPI Labs can and cannot see

**Can see:** that a run was sealed, when according to your clock, how many
steps it had, which public key signed it, and which chain position it holds.
Over time, the cadence and volume of your sealing.

**Cannot see:** the workflow name, the goal (unless you switch it on), any step
content, any tool arguments, any model output, the `.epi` file, or your private
key.

### Set it up

```bash
# On the machine that records:
export EPI_WITNESS_URL="https://cloud.epilabs.org/v1/witness/<your-inbox>"
export EPI_WITNESS_SECRET="<shared secret agreed with EPI Labs>"

# Record as usual; the report is queued and delivered in the background.
epi record --out run.epi -- python your_agent.py

# See what is delivered, pending or failed:
epi witness status
epi witness flush      # retry anything pending
```

The seal does not wait on the network. Reports go through a local outbox and
are retried (`docs/CLOUD.md`, "Auto-push does not block the request").

### One opt-in that changes the answer

`witness_include_goal` defaults to `False`
(`epi_recorder/api.py:1135`, `:1242`, `:2694-2698`). If you set it to `True`,
the **goal string** is added to the witness report. It goes through the
redactor first, even with `redact=False` (`epi_recorder/api.py:2707-2719`), but
the redactor does not catch names. A goal such as *"Approve refund for Priya
Sharma, IBAN GB33BUKB20201555555555"* reaches EPI Cloud as *"Approve refund for
Priya Sharma, IBAN \*\*\*REDACTED\*\*\*:IBAN:..."*: the IBAN is removed, the
name is not. This was confirmed by recording a file with the flag on.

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
file's SHA-256, CRC-32, size, an agent label and a reason
(`epi_cli/cloud.py:909-918`), then uploads the file to a signed URL
(`epi_cli/cloud.py:927-931`). The manifest includes every step, so this mode
sends decision content, tool arguments, model output and any personal data the
redactor missed.

```bash
epi cloud login                 # device-code sign-in; choose the customer
epi cloud push run.epi          # upload one selected file
```

`epi share` also uploads the whole file, to EPI Cloud, with no fallback
(`epi_cli/share.py:34-37`).

**Do not use Mode C for patient data or bank customer data.** Use it for
samples, disputes and demos where the content is already safe to hand over.

Watch out for `epi cloud login --auto-push`: it turns every seal into a full
upload, which silently moves you from Mode A to Mode C. Auto-push is opt-in
(`epi_recorder/api.py:2776-2789`, gated by `auto_push_enabled` in
`epi_cli/cloud.py:946`), but once enabled it is easy to forget.

---

## Data flow

```mermaid
flowchart LR
  subgraph Customer["Customer environment"]
    A[Agent run] --> R[EPI recorder]
    R --> F[(".epi file<br/>full record")]
    R --> W["Witness report<br/>hashes + ids only"]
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

- **In the witness report:** no, by design. The report has no field for an
  approver name, a tool name or a decision label. It carries a UUID, hashes and
  counts.
- **In the `.epi` record itself:** yes. Every step you log can contain names,
  ids and free text, and steps are redacted only for the patterns listed
  below. Two fields need special care:
  - The manifest's `goal` and `notes` get the same redaction as steps
    (`epi_recorder/api.py:1451-1452`). Names and addresses still pass through,
    so keep them out of `goal` and `notes`. Files made with 4.12.5 or earlier
    hold `goal` and `notes` exactly as they were passed.
  - The run name falls back to the goal text when you do not pass one
    (`epi_recorder/api.py:1086-1089`) and is written into the `session.start`
    step (`:1373-1377`), where normal step redaction applies.

  That is fine while the file stays local; it matters the moment the file is
  pushed or shared.

- **The one witness field that carries free text** is the opt-in `goal`
  described above. It is redacted, but names pass through. Leave it off.

### 2. What the redactor catches and misses

The default patterns are in `epi_core/redactor.py:18-116`.

| Catches by default | Does **not** catch by default |
|---|---|
| Email addresses (`:86`) | Person names |
| Phone numbers with separators or a leading `+`, in 3-4 digit groups (`:87-92`) and Indian 5-5 groups such as `+91 98765 43210` (`:102`) | Postal addresses |
| US Social Security numbers (`:93-94`) | Bank account numbers other than IBAN |
| Credit card numbers, Amex, card last-4 (`:95-97`) | Medical record numbers, patient ids and dates of birth in free text (caught only under a field name, see below) |
| IBAN, only when the mod-97 checksum is valid (`:103`, `:337-346`) | Aadhaar without spaces or dashes, other national ids |
| Aadhaar in 4-4-4 groups, only when the Verhoeff check digit is valid (`:104`, `:365-374`) | Free-text identifiers of any other kind |
| India PAN, upper case (`:105`) | |
| API keys for common providers, Bearer/Basic tokens, JWTs | |
| PEM private keys, connection strings | |

A bare number is only treated as PII when the **field name** says so - `ssn`,
`phone`, `mobile`, `telephone`, `fax`, `aadhaar`, `pan_number`, `iban`, `mrn`,
`medical_record_number`, `patient_id`, `dob`, `date_of_birth`
(`epi_core/redactor.py:310-335`, `_is_pii_key` at `:813`). A bare `123456789` under `order_id` is left alone;
under `ssn` it is redacted. You can add patterns with `EPI_REDACT_PATTERNS`,
add exact secrets with `EPI_REDACT_SECRETS`, and exempt a field with
`redaction.allowlist_fields`.

Two things follow. First, redaction is a safety net for credentials and common
identifiers, not a de-identification tool for patient or customer data. If a
field must never leave, keep it out of the record rather than relying on
redaction. Second, the one witness field that carries free text (`goal`) is
redacted before it is sent, but names in it still reach the witness.

### 3. What the RFC 3161 timestamp request sends

A 32-byte SHA-256 digest, and nothing else that identifies you
(`epi_core/notarize.py:154-172`). The request contains a hash algorithm
identifier, the digest, and a nonce. No file, no filename, no key, no content.

The default authority is `https://freetsa.org/tsr`, with
`http://timestamp.digicert.com` as a backup (`epi_core/notarize.py:30-36`).
The authority learns that *some client* asked for a timestamp at a given
moment. It cannot read what was timestamped.

---

## Recommendation by sector

| Sector | Use | Why |
|---|---|---|
| **Banks and insurers** | A or B | A keeps content local and gives you a tamper-evident log held by a third party; B removes EPI Labs entirely. Prefer B where outsourcing rules require it |
| **Healthcare** | B, or A with no patient data in metadata | B keeps everything in your environment. If you use A, keep patient identifiers out of the run name, the case id and the audience label; never enable `witness_include_goal` |
| **Everyone else** | Any | Choose by how much you want EPI Labs to hold |

If a reviewer asks "does our data leave?", the answer is: in Mode A, only
hashes and identifiers leave; in Mode B, nothing leaves; in Mode C, everything
does. Point them at the field table above.
