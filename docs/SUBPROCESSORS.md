# EPI Labs sub-processors

**Product version:** 4.12.13. Last reviewed: 2026-12-06. Related:
[DPA](./DPA.md), [DATA-RETENTION](./DATA-RETENTION.md), [CLOUD](./CLOUD.md),
[trust pack](./trust/README.md).

[EPI Approvals](https://epilabs.org/approvals), the paid product, runs on the
customer's own server and sends nothing to EPI Labs, so none of the parties
below receives anything from it.

EPI Cloud, the website and the trial sign-in run on infrastructure EPI Labs rents. This page names every third
party that can receive customer data, what it can see, and why. Two groups are
listed: parties EPI Cloud sends data to, and parties the **recorder** contacts
directly.

Open-source record, seal and `epi verify` contact none of these. They run on
your machine. The one exception is timestamping: if you ask for an RFC 3161
timestamp, the recorder sends a hash to a public timestamp authority (below).

| Sub-processor | Purpose | What it can receive | Region | Security / DPA |
|---|---|---|---|---|
| Cloudflare (Workers, D1, R2, Durable Objects, Pages) | Runs EPI Cloud: witness log, trust pages, Evidence Room, `epi share` uploads, login sessions | Witness receipts (hash-only), trust-link metadata, files you upload to the Evidence Room, `.epi` bytes you push or share (that is what an upload is), OAuth account identifiers. The Worker never unzips an upload, never hashes a whole file in memory, and never sees customer bucket keys | US (DPA §6) | Provider's public DPA / policy; copy on request |
| GitHub (repos, Actions, OAuth) | Source hosting, CI, release builds; one login option | OAuth profile identifiers at login; nothing from evidence files. CI builds release artifacts from public source | Provider's own | Provider's public DPA / policy; copy on request |
| Google (OAuth) | Alternative login option | OAuth profile identifiers at login only | Provider's own | Provider's public DPA / policy; copy on request |
| Paddle | Payment processing and Merchant of Record, if you purchase | Purchase contact and billing data. Paddle never receives evidence files | Provider's own | Provider's public DPA / policy; copy on request |
| Resend | Sends email for EPI Cloud | The email address of a person who signs in with an emailed code, and that code. A copy of each contact-form and `epi join-pilot` message for the founder (name, work email, company, message). Never evidence files or witness data | Provider's own | Provider's public DPA / policy; copy on request |
| Render (legacy) | Hosts legacy paths only: the old verify portal, MCP HTTP hosting, opt-in telemetry/pilot signup endpoints. Sunset 2027-02-01 (`render.yaml`) | Full `.epi` bytes only if an **old client** uploads to the legacy path. Current `epi share` goes to EPI Cloud with no fallback (`epi_cli/share.py:34-37`) and offline verify never touches Render | Provider's own | Provider's public DPA / policy; copy on request |
| PyPI | Distributes the `epi-recorder` package | Nothing customer-specific. Downloads are public and anonymous | n/a | Provider's public DPA / policy; copy on request |
| freetsa.org | Public RFC 3161 timestamp authority (the recorder's default) | A 32-byte SHA-256 digest and a nonce. No file, no name, no key, no customer identity (`epi_core/notarize.py:30-31`, `:154-172`) | Provider's own | Provider's public DPA / policy; copy on request |
| DigiCert | Backup RFC 3161 timestamp authority | The same digest and nonce only (`epi_core/notarize.py:36`) | Provider's own | Provider's public DPA / policy; copy on request |

The two timestamp authorities receive no personal data by design. They are
listed because a reviewer will ask who the recorder talks to, and because the
request still reveals that a client asked for a timestamp at a time.

Customer-owned buckets (bring-your-own storage) are **not** sub-processors:
credentials and objects stay recorder-side and EPI Labs never receives them
([STORAGE](./STORAGE.md)).

## Changes

A new sub-processor is added to this page before it receives customer data.
Customers can object in writing within 14 days of the change ([DPA §5](./DPA.md)).

Questions or objections: `security@epilabs.org`.
