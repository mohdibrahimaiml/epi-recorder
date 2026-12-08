# EPI Labs sub-processors

**Product version:** 4.12.6. Last reviewed: 2026-12-06. Related:
[DPA](./DPA.md), [DATA-RETENTION](./DATA-RETENTION.md), [CLOUD](./CLOUD.md),
[trust pack](./trust/README.md).

EPI Cloud runs on infrastructure EPI Labs rents. This page names every third
party that can receive customer data, what it can see, and why. Two groups are
listed: parties EPI Cloud sends data to, and parties the **recorder** contacts
directly.

Open-source record, seal and `epi verify` contact none of these. They run on
your machine. The one exception is timestamping: if you ask for an RFC 3161
timestamp, the recorder sends a hash to a public timestamp authority (below).

| Sub-processor | Purpose | What it can receive | Region | Security / DPA |
|---|---|---|---|---|
| Cloudflare (Workers, D1, R2, Durable Objects, Pages) | Runs EPI Cloud: witness log, trust pages, Evidence Room, `epi share` uploads, login sessions | Witness receipts (hash-only), trust-link metadata, files you upload to the Evidence Room, `.epi` bytes you push or share (that is what an upload is), OAuth account identifiers. The Worker never unzips an upload, never hashes a whole file in memory, and never sees customer bucket keys | `[FILL: hosting region / data location]` | `[FILL: link to Cloudflare DPA and trust page]` |
| GitHub (repos, Actions, OAuth) | Source hosting, CI, release builds; one login option | OAuth profile identifiers at login; nothing from evidence files. CI builds release artifacts from public source | `[FILL: region]` | `[FILL: link to GitHub DPA / security page]` |
| Google (OAuth) | Alternative login option | OAuth profile identifiers at login only | `[FILL: region]` | `[FILL: link]` |
| Paddle | Payment processing and Merchant of Record, if you purchase | Purchase contact and billing data. Paddle never receives evidence files. Paid Cloud tiers are not sold through a public checkout yet | `[FILL: region]` | `[FILL: link to Paddle DPA]` |
| Render (legacy) | Hosts legacy paths only: the old verify portal, MCP HTTP hosting, opt-in telemetry/pilot signup endpoints. Sunset 2027-02-01 (`render.yaml`) | Full `.epi` bytes only if an **old client** uploads to the legacy path. Current `epi share` goes to EPI Cloud with no fallback (`epi_cli/share.py:34-37`) and offline verify never touches Render | `[FILL: region]` | `[FILL: link]` |
| PyPI | Distributes the `epi-recorder` package | Nothing customer-specific. Downloads are public and anonymous | n/a | `[FILL: link]` |
| freetsa.org | Public RFC 3161 timestamp authority (the recorder's default) | A 32-byte SHA-256 digest and a nonce. No file, no name, no key, no customer identity (`epi_core/notarize.py:30-31`, `:154-172`) | `[FILL: operator jurisdiction]` | `[FILL: link]` |
| DigiCert | Backup RFC 3161 timestamp authority | The same digest and nonce only (`epi_core/notarize.py:36`) | `[FILL: region]` | `[FILL: link to DigiCert timestamp policy]` |

The two timestamp authorities receive no personal data by design. They are
listed because a reviewer will ask who the recorder talks to, and because the
request still reveals that a client asked for a timestamp at a time.

**Resend:** not used by anything in this repository. `[FILL: confirm whether
EPI Cloud uses Resend, or any other provider, for transactional email.]`

Customer-owned buckets (bring-your-own storage) are **not** sub-processors:
credentials and objects stay recorder-side and EPI Labs never receives them
([STORAGE](./STORAGE.md)).

## Changes

A new sub-processor is added to this page before it receives customer data.
Customers are notified `[FILL: notice period and channel]`.

Questions or objections: `security@epilabs.org`
`[FILL: confirm this mailbox is live]`; until then use the address in
[SECURITY.md](../SECURITY.md).
