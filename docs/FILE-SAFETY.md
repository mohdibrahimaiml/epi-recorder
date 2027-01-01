# File safety — is a `.epi` file safe to open?

**Product version:** 4.13.5. Docs map: [README.md](./README.md).

This page answers one question a bank, hospital, or insurer asks before it
lets a vendor's evidence file through the email gateway: **"Is this `.epi`
file malicious, and is it safe to open?"** It says what is inside the file,
proves the embedded viewer makes no network calls, explains how to verify a
file **without** opening it, and is honest about the parts that are not yet
hardened.

Related: [THREAT_MODEL.md](./THREAT_MODEL.md) (attacks), [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md)
(what a verdict means), [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md) (boundaries).

---

## 1. What is inside a `.epi` file

There are two seal shapes, and the difference matters before you open anything.

**Data-only (the default since 4.6).** `record()`, `epi demo`, `epi run` and
`epi record` write a plain ZIP (container `legacy-zip`, ~17 KB for a short run).
There is no HTML and nothing to render, so a data-only file does **not** open by
double-click: inspect it with `epi view case.epi`, or unzip it and read
`steps.jsonl`. This is the shape to send through an email gateway that blocks
HTML attachments.

**Polyglot (opt-in with `--with-viewer` / `with_viewer=True`).** The same bytes
are a valid HTML page *and* a binary envelope carrying a ZIP. That is what lets
a reviewer double-click the file and see the run in a browser with nothing
installed. Its layout is:

```
[ 128-byte binary header ]  magic "<!--", version, payload length,
                            artifact UUID, created_at, payload SHA-256,
                            SHA-256 of the outer viewer HTML
[ outer viewer HTML      ]  self-contained forensic UI (inlined CSS/JS)
[ marker                 ]  "<!-- EPI_ZIP_PAYLOAD_START -->"
[ ZIP payload            ]  the sealed evidence
```

The ZIP payload of a real 4.6.3 seal contains (names vary with options; the
[spec](./spec/EPI-SPEC.md) is the contract):

```
mimetype
manifest.json            ← signed: file_manifest (SHA-256 per member), goal,
                            created_at, public key, Ed25519 signature
steps.jsonl              ← the run timeline (hash-chained)
environment.json
policy.json / policy_evaluation.json / epi_policy.json   (when policy ran)
analysis.json            (when fault analysis ran)
viewer.html              ← the same offline UI, inside the archive
VERIFY.txt               ← plain-text "how to check this file" instructions
artifacts/manifest.json
artifacts/notarization/notarization.json
artifacts/notarization/tsa_reply.tsr, tsa_reply_1.tsr   (RFC 3161 timestamps)
```

There is **no executable, no installer, no macro, no native binary** in the
payload. The only thing that "runs" is the viewer's JavaScript, in your
browser's sandbox, when (and only when) you open the file in a browser.

> **Note for email/DLP filters.** HTML + JavaScript + a ZIP in one attachment
> is exactly the shape that HTML-smuggling filters flag. That is a *shape*
> match, not a behaviour match: the sections below show the embedded viewer
> loads nothing external and calls nothing over the network, and the file can
> be verified without ever rendering its HTML. If your gateway still blocks the
> polyglot, ask the sender for the **data-only** form (§7).

---

## 2. The embedded viewer makes no network calls (evidence)

We scanned a sealed **polyglot** artifact - `docs/assets/demo-banking-aml.epi`
as it shipped in **4.6.3** (SHA-256
`bc8e900bbe508a1662bb85cb8e8a7107fc6044dab710d8c08703327af2b1c0a8`) - for any
way the viewer could reach out. Both the **outer** polyglot HTML and the
**inner** `viewer.html` were checked.

> The samples shipped **today** are **data-only**: the same path is the 4.10.0
> file, SHA-256 `d852078f975c1c21316d621398aa4790470afd0ed57a2b56e1517f9348dfe357`,
> and it carries no `viewer.html` member at all (it opens in `epi view` or on
> `/verify`). The scan below still describes the viewer code that gets inlined
> when a self-opening file *is* requested (`web_viewer/app.js`).


| Check | Outer viewer | Inner `viewer.html` |
|-------|:---:|:---:|
| External `<script src=…>` | 0 | 0 |
| External `<link href="http…">` | 0 | 0 |
| `fetch(` | 0 | 0 |
| `XMLHttpRequest` | 0 | 0 |
| `WebSocket` | 0 | 0 |
| `EventSource` | 0 | 0 |
| Dynamic `import(` | 0 | 0 |
| `navigator.sendBeacon` | 0 | 0 |

Every library the viewer needs — JSZip, pako (inflate), and the `noble`
Ed25519/SHA-256 code — is **inlined** at seal time. The only `http(s)://`
strings anywhere in the viewer are:

- **TSA endpoint URLs** (`freetsa.org`, `timestamp.digicert.com`) inside the
  *notarization metadata* — recorded data that names which timestamp service
  issued a token. The viewer **displays** these; it never fetches them.
- **License/doc URLs** in the bundled JSZip and pako source comments
  (`stuartk.com/jszip`, `raw.github.com/Stuk/jszip/main/LICENSE.markdown`,
  `stuk.github.io/jszip/documentation/...`, `github.com/nodeca/pako/...`) —
  inert text.

Reproduce it yourself (no EPI install needed):

```python
import io, re, zipfile, pathlib
data = pathlib.Path("docs/assets/demo-banking-aml.epi").read_bytes()
idx = data.find(b"PK\x03\x04")          # start of the ZIP payload
outer, zf = data[:idx], zipfile.ZipFile(io.BytesIO(data[idx:]))
net = rb"<script[^>]+src=|\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|\bimport\s*\("
if "viewer.html" not in zf.namelist():
    print("data-only sample: no embedded viewer, nothing to scan")
else:
    inner = zf.read("viewer.html")
    for name, blob in (("outer", outer), ("inner", inner)):
        print(name, "network primitives:", len(re.findall(net, blob)))
```

Both print `0`. Offline integrity/signature verification needs no network
either — `epi verify` (§3) runs entirely on the local bytes.

---

## 3. Verify a file **without** opening it

You never have to render a `.epi` to check it. The authoritative check is the
CLI, which reads the ZIP and recomputes hashes and the Ed25519 signature — it
does **not** execute the file's HTML or JavaScript:

```bash
pip install epi-recorder
epi verify case.epi                       # human-readable report
epi verify case.epi --json                # machine-readable
epi verify case.epi --policy strict       # FAIL (1) on unknown sealer / gap; WARN (2) if not proven complete
epi verify case.epi --policy strict --witness-log received.jsonl   # + independent witness
```

`--policy strict` is the claim-ready mode: it FAILs unknown/unpinned sealers,
unsigned artifacts, integrity failures, truncated payloads, and incomplete
evidence, and WARNs (exit `2`) on a record not proven complete. Rely on the
**exit code** only with `--policy strict`, and accept only `0` (under the
default policy a WARN exits `0`). Identity (KNOWN vs UNKNOWN) is separate from integrity — pin the sender's
public key out of band first (`epi keys trust …`, [IDENTITY-ONBOARDING.md](./IDENTITY-ONBOARDING.md)).
Full semantics: [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md). Auditor
walkthrough: [AUDITORS-GUIDE.md](./AUDITORS-GUIDE.md).

A hosted browser check is available at `https://epilabs.org/verify` for a
reviewer with no install, and it runs device-local (no upload on the default
path). It is a convenience — **the CLI is authoritative**, and the browser
check never ranks above it for the same bytes.

---

## 4. Never trust the in-file viewer's verdict — trust `epi verify`

This is the single most important rule for a receiver.

The page you see when you double-click a `.epi` is HTML and JavaScript **that
live inside the file itself**. Since 4.12.11 a genuine page says "not verified
here" and gives no verdict. Older files could show a green "VERIFIED", and an
attacker can craft a page that *says* "VERIFIED" regardless of the truth. So:

- **Nothing that page says about itself is proof.** It is there to read the
  record. `epi verify` (or the hosted verifier, where *you* chose
  the file) is the check.
- Genuine **4.6.3** files bind the outer viewer to the **signed**
  `file_manifest` entry (`viewer.html`), so editing the display layer makes
  `epi verify` FAIL. Pre-4.6.2 files stored only an unsigned copy in the
  envelope header (`reserved_tail[0:32]`); an attacker could edit the viewer and
  recompute that copy, and 4.6.2 still reported PASS. The 4.6.3 verifier checks
  the signed value for legacy files whose manifest lists `viewer.html` and
  reports when no signed binding exists.
- **Legacy** artifacts with an all-zero viewer hash **and no signed
  `viewer.html` manifest entry** do **not** seal the display layer — for those,
  the double-click UI is forgeable. Trust `epi verify`, not the colours. (See
  [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md), "Polyglot embedded viewer".)
- Something can also be **added around** the signed parts: a page in front of a
  file that was sealed without one, or a text between two parts of the archive.
  Versions up to 4.13.1 did not notice most of it, although nothing signed could
  be changed that way. Later versions and the hosted verifier fail such a file.
- A wholly **fabricated** file is a different problem: anyone can build an
  HTML page that looks like an EPI viewer. It will not carry a valid signature
  from a key you pinned, which is why identity pinning (§3) matters.

Every sealed file ships a `VERIFY.txt` that says the same thing in plain text:
*"Trust `epi verify` … not the colors or labels painted by the double-click
embedded HTML viewer alone."*

---

## 5. Viewer hardening: what ships and what is still open

**Shipped: a Content-Security-Policy.** Since 4.11.1 the sealed viewer (both the
outer page and the `viewer.html` member) carries a `<meta>` CSP. Since 4.13.0 it is:

```
default-src 'none'; script-src 'sha256-…' 'sha256-…' 'sha256-…'; style-src 'unsafe-inline';
img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'
```

`connect-src 'none'` means the browser itself blocks fetch, XHR, WebSocket and
beacons from the viewer, so the "no network" result in §2 is enforced, not just a
property of the code. The three hashes name the viewer's own scripts: the browser
runs these and no other, so text from a file cannot run as a script. Tests assert the
tag is in every sealed viewer, that it sits inside `<head>`, that it names exactly our
scripts, and that a file with hostile text in every field stays text.

**Before 4.13.0 a file could run its own script in the viewer** (`epi view` and a
double click, shown for 4.0.0 to 4.12.13): change what the page says, read what you type
into it, or lead you to another website. A file sealed earlier keeps its old viewer
inside. So open files from other people with `epi view` of 4.13.0 or later, not with a
double click, and trust `epi verify`.

Files sealed with 4.12.7 or earlier carry the tag but, opened directly as a `.epi`, the
browser ignored it: a byte-order mark before `<!DOCTYPE>` pushed it out of
`<head>`. `epi view` was not affected. Reseal older files to get the enforced CSP.

**Still open: no adversarial security review.** The shipped viewer HTML-escapes
recorded content in text and in attributes and embeds sealed JSON script-safely, but no
independent penetration test backs that. Open files from **untrusted** senders
with the same caution you would give any HTML attachment: verify with the CLI
first, or use the data-only form (§7). Tracked in
**[issue #153](https://github.com/mohdibrahimaiml/epi-recorder/issues/153)**.

See [THREAT_MODEL.md](./THREAT_MODEL.md) → "Receiver-side threats" for the full
receiver model (malicious file, viewer XSS, ZIP bomb, browser key storage).

---

## 6. Browser signing keys are session-only

The viewer's browser crypto helper can sign in the page. Where that key lives:

- **Generated key:** a 32-byte Ed25519 seed created **in page memory**. It is
  never written to `localStorage`, `sessionStorage` or IndexedDB, and it is gone
  when the tab closes. Each new page session gets a new key, so a browser-made
  identity is not stable across sessions.
- **Imported key:** you may paste an **unencrypted** PKCS#8 private key (PEM from
  `epi keys generate`). Encrypted PEMs are rejected. The pasted key is used for
  that signing call only and is not stored.
- **Old viewers:** viewers before #153 stored the seed as plain-text hex in
  `localStorage` under `epi.viewer.signingSeed.v1`. Current viewers delete that
  key whenever they open, so a seed left behind by an old viewer does not linger.

**What remains.** While the page is open, the seed is in memory, where malware
with access to the browser process could read it. A browser-made identity is
therefore **low-assurance** compared with a CLI key.

**Recommendation.** For real evidence, seal with CLI keys: `epi keys generate`
stores them under `~/.epi/keys/` with filesystem permissions, and `epi record`
signs from there on pack.

> The private key never goes **into** the artifact: the signing code embeds only
> the **public** key, and automated tests scan artifact bytes for private-key
> material. The point above is about where the key lives *in the browser*, not
> about leaking it into the file.

---

## 7. Data-only by default (no clickable HTML shell)

New evidence is **data-only by default**. `record()`, `epi demo`, `epi run` and
`epi record` seal a plain ZIP with **no** `viewer.html` member and **no** outer
polyglot HTML — typically ~17 KB for a short run, small enough to email. There is
no web page to render on double-click and no display layer to forge. `epi verify`
and `epi view` behave exactly as for the polyglot: verify proves the seal;
`epi view` regenerates the viewer locally and opens it.

Opt back into the self-opening polyglot shell (larger — it bundles the viewer)
with `--with-viewer` / `record(..., with_viewer=True)`.

To strip the outer HTML shell from an **existing** polyglot (e.g. one a vendor
sent you), convert the container:

```bash
# Pure ZIP container — drops the outer HTML shell (double-click opens an archive
# tool, not a browser). Still a valid, verifiable .epi.
epi migrate case.epi --out case-data.epi --legacy-zip
epi verify case-data.epi          # → same seal verdicts (identity is still unpinned)

# Or export the data in non-HTML shapes:
epi export agt case.epi --out case.agt.json      # AGT-style audit JSON
# Signed TRACE export requires a durable URI for the .epi transcript:
epi export trace case.epi --out case.trace.json \
  --transcript-uri https://evidence.example/case.epi
# Local demo only (no durable URI, unsigned):
epi export trace case.epi --out case.trace.json --no-sign
epi export-summary case.epi --text               # plain-text decision record
```

**Honest caveat.** `epi migrate --legacy-zip` copies the sealed payload as-is, so
the *outer* clickable shell goes away but any `viewer.html` that was already
**inside** the ZIP stays as a member (it is part of the signed payload and cannot
be removed without breaking the seal). It only runs if someone deliberately
extracts and opens it. To hand over evidence that never contained a viewer at
all, seal it that way — the new default — or use the JSON/text exports
(`epi export agt|trace`, `epi export-summary --text`); note those are **derived
views**, not the sealed original, so `epi verify` on the `.epi` remains the
authoritative check.

---

## 8. Bottom line for a security reviewer

- A `.epi` is **data + an offline viewer**, not a program. No native code, no
  installer, no macro.
- The shipped 4.6.3 viewer makes **zero external/network calls** (§2, with a
  reproduction script). Verification is **fully offline** (§3).
- **Do not trust a verdict inside the file** — trust `epi verify`, and pin the
  sender's key (§3, §4).
- Open files from **untrusted** senders with normal HTML-attachment caution;
  the viewer has a CSP but no third-party pen-test yet (§5, issue #153).
- Prefer **CLI keys** over browser signing; a browser key lasts only for the
  page session (§6).
- Need a non-HTML handover? Send the **data-only** form (§7).
