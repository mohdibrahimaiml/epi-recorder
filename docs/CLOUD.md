# EPI Cloud

**Product version:** 4.13.1.  
**Status:** free self-serve workspace at `https://cloud.epilabs.org`.  
**Not:** a paywall on verification, a self-serve hosted-verification product, or a place that must hold every `.epi`.

Open-source `epi-recorder` stays complete without Cloud. Cloud is how a vendor **connects a computer**, **witnesses runs (hashes)**, and **shares selected files** with a customer reviewer.

## What Cloud holds vs what it does not

| Part | What EPI Cloud holds | What stays elsewhere |
|------|----------------------|----------------------|
| Witness | Hash-only receipts, ordered, signed; daily checkpoints | Full `.epi` bytes (unless you upload them) |
| Trust page | Metadata + files you attach to a share link | Reviewer's verification (browser or `epi verify`) |
| Evidence Room | Only runs the vendor *selects* (max 25 MB each) | Everything else |
| Customer bucket | Endpoint/bucket **metadata** and a vendor-reported health check | Credentials and objects — recorder-side only ([STORAGE.md](./STORAGE.md)) |
| Key registry | **Public** keys the vendor registered (`epi cloud keys push` accepts `*.pub` only) | Pins. A registry listing is informational. Reviewers still `epi keys trust` out of band |

The Worker never unzips an upload, never hashes a whole file in memory, and never sees customer bucket keys. Verification is always the reviewer's machine.

## Customer path (vendor → bank reviewer)

1. `epi cloud login` — terminal shows a short code; type it at `https://cloud.epilabs.org/auth/device` and pick the customer this computer records for. Saved to `~/.epi/cloud.json` (mode 0600). `epi auth login` is the same flow.
2. `epi demo` (or your own `record()` + `epi cloud push`) — seals and, when logged in, uploads a sample for that customer.
3. On the Cloud dashboard, create a **share / trust link scoped to that customer** and send it.
4. The reviewer opens the link (nothing to install) and/or downloads the evidence pack and runs `epi verify` offline.

Commands: [CLI.md](./CLI.md) (`epi cloud login|use|push|flush|outbox|status`, `epi cloud keys …`, `epi cloud storage …`). Witness semantics: [WITNESS.md](./WITNESS.md).

## Auto-push does not block the request

`epi cloud login --auto-push` no longer uploads inline after a seal. Each
sealed run is first written to a small local outbox (`~/.epi/cloud_outbox.jsonl`:
path, SHA-256, customer, time) and delivered from a daemon thread, so leaving
`with record(...)` (sync or async) does not wait on the Cloud host. The entry
is removed only after the server confirms receipt.

If the process exits first, or the upload fails, the entry stays and is retried
on the next `record()` exit or by `epi cloud flush`. `epi cloud outbox` lists
what is waiting; `epi cloud status` shows the count. The same offline seal check
`epi cloud push` uses still gates delivery: a file changed after sealing is
never sent. `EPI_AUTO_PUSH_TIMEOUT` (default 30 s) bounds one background attempt.

## Plans

Public site: [epilabs.org/plans](https://epilabs.org/plans). There is one paid product,
[EPI Approvals](https://epilabs.org/approvals), and it runs on the customer's own server. EPI Cloud is the
account where a customer starts the trial, pays, and finds the install line. For a company that somebody outside
checks (an auditor, a partner bank, a customer) it also shares files and keeps an independent witness.
Signing in creates a free account; there is no approval step. We never charge per person, per decision or
per AI agent.

| Plan | Price | Customer relationships | Independent witness | Evidence Room files | Retention | How |
|------|-------|------------------------|---------------------|---------------------|-----------|-----|
| Free | $0 | 1 | no | 10 / year | 30 days | self-serve, 7-day share links |
| EPI Approvals | $500 / month or $5,000 / year | 3 (more by agreement) | every decision | 1,000 / year | kept while subscribed | card in the account, or invoice |
| Enterprise | from $20,000 / year | as agreed | every decision | as agreed | kept while subscribed | annual contract |

A customer relationship is one outside party that checks the company's records. EPI Approvals covers one company
with any number of people, AIs and decisions. Enterprise adds a contract of its own, several servers or companies,
the team gateway, the framework adapters and the guardrails.

On the payment form and the invoice, EPI Approvals is called "EPI Cloud Startup" (`startup` in the API). The earlier
plan Growth (`growth`) is not sold any more. A workspace that has it keeps what it had.

The hosted witness (EPI Cloud acting as the independent third party) is part
of the paid plans. A Free workspace's witness reports are refused with HTTP
402 `plan_required`; the CLI keeps them queued on that computer and delivers
them after an upgrade (`epi witness flush`). Verifying a file, and the
open-source receiver a reviewer runs themselves (`epi witness serve`), stay
free on every plan: the reviewer never pays.

Prices are USD and exclude taxes. An owner subscribes at
[cloud.epilabs.org/approvals/buy](https://cloud.epilabs.org/approvals/buy) and pays by card in the Paddle checkout
(Paddle.com is the Merchant of Record). The webhook moves the account to the plan when the payment clears.
Invoices, the card and cancelling are under Manage billing. An order by invoice and Enterprise: write to
mohdibrahim@epilabs.org.
Limits are per workspace. A share link is a reviewer trust link and does not
count toward the relationship limit.

Retention lasts while the subscription is active. After cancelling, the customer
has **90 days to export everything**; downgrading to Free applies that 90-day
window to existing files and never deletes them immediately. Upgrading extends
existing files to the longer limit, so a payment never leaves a file on a
shorter clock. A move to a smaller paid plan never shortens a
file either: only new files use the new plan's retention. Evidence Room files
are counted per rolling year.

Usage is fair use on paid plans: witnessed runs are reported in the dashboard
and founder usage, with no per-run limit and no 402 for usage. The witness
route's only plan check is the one above: a Free workspace's report is refused
(402 `plan_required`); on every paid plan every
report is accepted and chained.

Verification is never limited or charged, and reviewers never pay.

The entitlement code lives with the hosted service. It is deliberately not in
this repository, so plan names, limits and pricing can change without a public
commit. The `epi cloud` client here only consumes the API.

Login for **epilabs.org Sign In** and the CLI is Cloud only.

## Portfolio analytics and audit export

Two read-only endpoints turn a workspace into something a reviewer can renew a
year later. Both are for signed-in members of the workspace (owner, member or
viewer); another workspace's id returns `403`.

- `GET /v1/orgs/:orgId/analytics?from=<iso>&to=<iso>` — files, witnessed runs,
  signature outcomes and bytes for the period, grouped by month and by
  customer. Defaults to the last 90 days; the range is capped at 730 days.
  A file with no customer assigned reports under `unassigned`.
- `GET /v1/orgs/:orgId/export/audit?from=<iso>&to=<iso>&format=json|csv` — one
  row per file: SHA-256, spec version, workflow, customer, sealed and uploaded
  time, witness status, signature check, size and `retention_until`. The CSV is
  RFC 4180 quoted and downloads as `epi-audit-<from>-to-<to>.csv`.

Neither endpoint reads a customer bucket, and neither changes anything. They
report what the workspace already stored; retention deletes rows on its own
schedule, and each exported row carries the date it is retained until.

A workspace can hold more than one customer: each customer is a separate
record set with its own share links, and analytics groups by that name. That is
the "per-customer workspace" in practice - one billing relationship, many
reviewer-facing scopes.

Still on Render (not the account system, not required to record or verify): the one-shot fallback for `epi share` uploads, MCP HTTP hosting, opt-in telemetry/pilot signup URLs, keep-warm cron, and some `/api/*` Cloudflare proxies. `epi share` defaults to `https://cloud.epilabs.org`, which now serves `POST /api/share`; the fallback exists for clients older than the current release. Cloud trust links are the customer path going forward.

---

## Founder ops (internal)

Setup, capacity, backups, and local dev are internal operator material. They are
deliberately not published on this site and are never linked from a public doc.
