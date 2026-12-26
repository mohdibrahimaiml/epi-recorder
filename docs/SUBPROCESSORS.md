# EPI Labs sub-processors

**Product version:** 4.13.1. Last reviewed: 2026-12-26. Related:
[DPA](./DPA.md), [DATA-RETENTION](./DATA-RETENTION.md), [CLOUD](./CLOUD.md),
[trust pack](./trust/README.md).

[EPI Approvals](https://epilabs.org/approvals), the paid product, runs on the
customer's own server. None of the parties below receives anything from it,
unless the customer switches on the outside witness, adds files to EPI Cloud,
or signs with a key file on the command line and has that stamped with the
time. Only its download comes from us.

EPI Cloud, the website, the package index for customers and the trial sign-in run on infrastructure EPI Labs rents. This page names every third
party that can receive customer data, what it can see, and why. Two groups are
listed: parties EPI Cloud sends data to, and parties the **recorder** contacts
directly.

Open-source record, seal and `epi verify` run on your machine and contact none
of these, with one exception: when it seals a file, the recorder asks a public
timestamp authority (below) to stamp a hash. `EPI_NOTARIZE=0` turns that off.

| Sub-processor | Purpose | What it can receive | Region | Security / DPA |
|---|---|---|---|---|
| Cloudflare (Workers, D1, R2, Durable Objects, Pages) | Runs EPI Cloud: sign-in, the account, stored files, share links, the outside witness, `epi share` uploads. Also the website and the package index | From the witness: for a sealed file fingerprints, counts and times; for a decision also the name of the action, who decided and the decision ([every field](./trust/ZERO-DATA-DEPLOYMENT.md#exactly-what-leaves)). Files you add, push or share, complete. The names of your customers and links. Names, email addresses and sign-in identifiers of the people with an account. The Worker never unzips an upload, never hashes a whole file in memory, and never sees customer bucket keys | US (DPA §6) | Provider's public DPA / policy; copy on request. Cloudflare encrypts what it stores ([files](https://developers.cloudflare.com/r2/reference/data-security/), [database](https://developers.cloudflare.com/d1/reference/data-security/), [witness log](https://developers.cloudflare.com/durable-objects/reference/data-security/)) |
| GitHub (repos, Actions, OAuth) | Source hosting, CI, release builds; one login option | OAuth profile identifiers at login; nothing from evidence files. CI builds release artifacts from public source | Provider's own | Provider's public DPA / policy; copy on request |
| Google (OAuth) | Alternative login option | OAuth profile identifiers at login only | Provider's own | Provider's public DPA / policy; copy on request |
| Paddle | Payment processing and Merchant of Record, if you purchase | Purchase contact and billing data. Paddle never receives evidence files | Provider's own | Provider's public DPA / policy; copy on request |
| Resend | Sends email for EPI Cloud | The email address of a person who signs in with an emailed code, and that code. For the founder: a copy of each contact-form and `epi join-pilot` message (name, work email, company, message), and a notice when a company starts the trial, pays or waits for an answer (its name and the person's email address). Never evidence files or witness data | Provider's own | Provider's public DPA / policy; copy on request |
| Render (legacy) | Hosts legacy paths only: the old verify portal, MCP HTTP hosting, opt-in telemetry/pilot signup endpoints. Sunset 2027-02-01 (`render.yaml`) | Full `.epi` bytes only if an **old client** uploads to the legacy path. Current `epi share` goes to EPI Cloud with no fallback (`PRIMARY_SHARE_API_URL` in `epi_cli/share.py`) and offline verify never touches Render | Provider's own | Provider's public DPA / policy; copy on request |
| PyPI | Distributes the `epi-recorder` package | Nothing customer-specific. Downloads are public and anonymous | n/a | Provider's public DPA / policy; copy on request |
| freetsa.org | Public RFC 3161 timestamp authority (the recorder's default) | A 32-byte SHA-256 digest and a nonce. No file, no name, no key, no customer identity (`_build_rfc3161_request` in `epi_core/notarize.py`) | Provider's own | Provider's public DPA / policy; copy on request |
| DigiCert | Backup RFC 3161 timestamp authority | The same digest and nonce only (`_BUILTIN_TSA_URLS`) | Provider's own | Provider's public DPA / policy; copy on request |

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
