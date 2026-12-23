# Identity onboarding (did:web)

**Product version:** 4.12.12.

A fresh key verifies as NOT_PINNED, and anyone can re-sign a rebuilt chain
with a fresh key. This page binds the vendor's key to the vendor's domain
once, for free.

## For the vendor (5 minutes)

1. If you have no key yet: `epi keys generate`.
   Optionally encrypt the private key at rest: set `EPI_KEY_PASSWORD` to a long
   random passphrase *before* `epi keys generate` (and keep it set whenever the
   key is loaded — sealing, signing, Cloud upload). The key is written as
   encrypted PKCS#8 PEM; there is no recovery if the passphrase is lost.
   `epi keys import` honours the same variable.
   **For production, don't keep the key on disk at all:** link a key held in a
   PKCS#11 HSM, AWS KMS or Google Cloud KMS instead with
   `epi keys link --name default --uri <vault-uri>` — the private key never
   leaves the vault and nothing secret is written to the machine. Supported
   vaults, key types and credential wiring: [KEY-CUSTODY.md](./KEY-CUSTODY.md).
   (Azure Key Vault has no Ed25519 key type; use an HSM over PKCS#11.)
2. Publish your key:
   `epi keys did --domain vendor.com [--path agents/claims] [--key default]`
   This writes `did.json` and prints the DID (`did:web:vendor.com`, or
   `did:web:vendor.com:agents:claims` with `--path`) and the exact URL to
   host it at (`https://vendor.com/.well-known/did.json`, or
   `https://vendor.com/agents/claims/did.json`).
3. Upload `did.json` to that URL with any static host (GitHub Pages and
   Cloudflare Pages both work; no server code needed).
4. Seal with the DID attached: `record(..., did="did:web:vendor.com")`
   (or set `EPI_DID`). For the gateway, pass
   `--did did:web:vendor.com` to `epi gateway serve` (browser/API exports)
   and to `epi gateway export`, or set `EPI_DID` for both. The DID lands
   in `manifest.governance["did"]` before signing.
   For your customer's `--policy strict` to PASS (exit 0, not 2), also
   declare what the run captured and record calls with operation identity:
   `record(..., did="did:web:vendor.com", capture_scope=["agent framework"])`
   with `agent.tool_call()` / `agent.tool_result()` (or the `wrap_openai` /
   `wrap_anthropic` wrappers, declaring `openai.chat.completions` /
   `anthropic.messages`). See
   [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md#what-a-strict-pass-needs).
5. Rotating keys: add the new key as another `verificationMethod` entry in
   `did.json` (keep the old one until customers have pinned the new one).
   Verifiers accept any listed Ed25519 key.

## For the customer (2 minutes)

1. Resolve once and pin: `epi keys trust --from-did did:web:vendor.com --name vendor`.
   It prints the key fingerprint — confirm it with the vendor out of band
   (call, contract, existing secure channel). For rotation, pin each key in
   their `did.json`. No network? Ask the vendor for the `did.json` file
   itself and pin it offline: `epi keys trust did.json --name vendor`.
   Only ever have the `.epi` file? You can pin from it, but only by supplying
   the fingerprint the sender reads to you — the file's own fingerprint does
   not count, because anyone can create a file carrying their own key:
   ```bash
   epi keys trust case.epi --name vendor --fingerprint "6090 c0d9 4782 bb06"
   ```
   The command refuses if the file's key does not match what you typed, and
   refuses outright if you omit `--fingerprint`.
2. Verify with the recommended command below.
   - Pinned key: identity KNOWN.
   - No pins at all: `NOT_PINNED` (WARN under the default policy, FAIL under
     `--policy strict`).
   - Pins exist but the file's key is not among them: red
     `NOT A KEY YOU TRUST (you have pinned: vendor). This file was not
     sealed by a key you trust.`
   - Verify makes no network requests by default: the DID shows as
     declared but not resolved, and local pins decide. Under the default
     (`standard`) policy, `--online` resolves the DID; strict never does,
     so pin the key.

## Recommended verify command for customers

```bash
epi verify run.epi --policy strict --witness-log received.jsonl
```

Add `--require-timestamp` **only if** the vendor seals with a reachable
RFC 3161 timestamp service. Without it, a file with no timestamp still
passes, so a vendor could re-seal without one; with it, such a file FAILs.
If the vendor has no timestamp service, every file would fail it.

Scripts must rely on the exit code **with `--policy strict`** and accept only
`0`. Strict exits `0` on PASS, `2` on WARN (seal intact and signer pinned, but
the record is not proven complete) and `1` on FAIL. Under the default policy
WARN exits `0`, and an unpinned sealer, a missing witness entry or incomplete
evidence is only a WARN. Leave out `--witness-log` if you do not run a witness receiver
(see [WITNESS.md](./WITNESS.md)).

## What this does not do

- It does not prove the vendor recorded everything, told the truth, or
  complied with anything — only that the sealing key is the one the domain
  publishes (or was, at pin time).
- If the vendor's web server is compromised, the attacker can publish a new
  key. Pins you already made do not change; re-confirm out of band before
  trusting a new key.
