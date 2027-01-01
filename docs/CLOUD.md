# EPI Cloud

**Product version:** 4.13.5.  
**Status:** free self-serve account, and a paid plan at $300 a month by card or invoice, at `https://cloud.epilabs.org`. What it looks like: [epilabs.org/cloud](https://epilabs.org/cloud).
**Not:** a paywall on verification, a self-serve hosted-verification product, or a place that must hold every `.epi`.

EPI Approvals runs inside your company. EPI Cloud is the link you send to people outside who want to check. EPI Cloud is sold on its own at $300 a month by card or invoice, and is included in EPI Approvals; a free EPI Cloud account also exists. It works with the free epi-recorder and needs no EPI Approvals licence.

EPI Cloud does two things:

- It is the **account** of a customer: trial, licence, install line, payment and team for [EPI Approvals](https://epilabs.org/approvals).
- It **shows a company's records to somebody outside**: a **share link** for the files the company picks, and an **outside witness**, run by EPI Labs, that hears of every decision made through the Python call when it happens (not yet with plain web requests). The company cannot change that log afterwards.

Open-source `epi-recorder` needs no account. EPI Approvals works without the witness and without links.

**No patient data.** We do not offer a business associate agreement today. Send a signed file to a health plan directly; it checks it for free.

## What Cloud holds vs what it does not

| Part | What EPI Cloud holds | What stays elsewhere |
|------|----------------------|----------------------|
| Outside witness | For a sealed file: fingerprints, counts and times. For a decision: the name of the action, who decided, the decision, the times and fingerprints ([every field](./trust/ZERO-DATA-DEPLOYMENT.md#exactly-what-leaves)). In order, with a signed total for each day | The question, the values, the reasons, the documents, the `.epi` file |
| Share link | What it covers, how long it works, and when it was opened, checked or downloaded (not by whom) | The check itself: it runs in the reviewer's browser, or with `epi verify` |
| Records | Only the files the company *adds* (max 25 MB each) | Everything else |
| Customer bucket | Endpoint/bucket **metadata** and a vendor-reported health check | Credentials and objects — recorder-side only ([STORAGE.md](./STORAGE.md)) |
| Key registry | **Public** keys the vendor registered (`epi cloud keys push` accepts `*.pub` only) | Pins. A registry listing is informational. Reviewers still `epi keys trust` out of band |

The Worker never unzips an upload, never hashes a whole file in memory, and never sees customer bucket keys. Verification is always the reviewer's machine.

## From a company to whoever checks it

1. **Connect a computer.** `epi cloud login` shows a short code. Type it at `https://cloud.epilabs.org/auth/device` and pick the customer this computer records for. Saved to `~/.epi/cloud.json` (mode 0600). `epi auth login` is the same flow. On a paid plan the witness hears of every decision made through the Python call from then on (not yet with plain web requests).
2. **Add the files.** Drop them into the browser under **Records**, or use `epi cloud push FILE.epi`. `epi demo` records, seals and, when logged in, uploads a sample.
3. **Make a link.** Under **Share links** an owner makes a link for one customer and sends it. The secret part of the link is shown once.
4. **They check.** The reviewer opens the link (nothing to install, no account). Their browser checks every file and compares each decision with what the witness heard. They can also download the files and run `epi verify` offline. An example with a made-up company: [epilabs.org/t/acme-demo](https://epilabs.org/t/acme-demo/).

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

Public site: [epilabs.org/plans](https://epilabs.org/plans). There are two paid products.
[EPI Approvals](https://epilabs.org/approvals) runs on the customer's own server at $500 a month or $5,000 a year,
and includes EPI Cloud. [EPI Cloud](https://epilabs.org/cloud) is also sold on its own at $300 a month, by card or by
invoice on request: it is the account where a customer starts the EPI Approvals trial, pays, and finds the install line,
and for a company that somebody outside checks (an auditor, a partner bank, a customer) it shares files and runs the
outside witness. It works with the free epi-recorder and needs no EPI Approvals licence. Signing in creates a free
EPI Cloud account; there is no approval step. We never charge per person, per decision or per AI agent.

| Plan | Price | Customer relationships | Outside witness | Stored files | Retention | How |
|------|-------|------------------------|---------------------|---------------------|-----------|-----|
| Free | $0 | 1 | no | 10 / year | 30 days | self-serve, 7-day share links |
| EPI Cloud | $300 / month, card or invoice | 3 (more by agreement) | every decision (Python call) | 1,000 / year | kept while subscribed | card in the account, or invoice by request |
| EPI Approvals | $500 / month or $5,000 / year | 3 (more by agreement) | every decision (Python call) | 1,000 / year | kept while subscribed | card in the account, or invoice; includes EPI Cloud |
| Enterprise | from $20,000 / year | as agreed | every decision (Python call) | as agreed | kept while subscribed | annual contract |

A customer relationship is one outside party that checks the company's records. EPI Approvals covers one company
with any number of people, AIs and decisions. Enterprise adds a contract of its own, several servers or companies,
the team gateway, the framework adapters and the guardrails.

EPI Approvals and EPI Cloud are the two public product names, on the website, on the payment form, on the invoice
and in the API. The billing plan code behind EPI Approvals is `startup`; behind EPI Cloud it is `cloud`. The earlier
plan Growth (`growth`) is not sold any more. A workspace that has it keeps what it had.

A trial of EPI Approvals runs in full for 14 days, then for 7 more days (21 in all) while a licence is arranged.
From day 22 EPI Approvals takes no new requests; records stay readable and can be downloaded. EPI Cloud has a free
account; paid EPI Cloud is by card or invoice and has no separate trial.

The hosted witness (EPI Labs writing along as a third party) is part
of the paid plans: EPI Cloud ($300 a month by card or invoice), EPI Approvals ($500 a month or $5,000 a year) and
Enterprise. It works with the Python call, not yet with plain web requests. A Free workspace's witness reports are refused with HTTP
402 `plan_required`; the CLI keeps them queued on that computer and delivers
them after an upgrade (`epi witness flush`). Verifying a file, and the
open-source receiver a reviewer runs themselves (`epi witness serve`), stay
free on every plan: the reviewer never pays.

Prices are USD and exclude taxes. An owner subscribes to EPI Approvals at
[cloud.epilabs.org/approvals/buy](https://cloud.epilabs.org/approvals/buy) and to EPI Cloud at
[cloud.epilabs.org/cloud/buy](https://cloud.epilabs.org/cloud/buy), and pays by card in the Paddle checkout
(Paddle.com is the Merchant of Record). The webhook moves the account to the plan when the payment clears.
Invoices, the card and cancelling are under Manage billing. An invoice order for EPI Cloud costs $300 a month
from EPI Labs, on request; there is no yearly price for EPI Cloud on its own. Invoice orders and Enterprise:
write to mohdibrahim@epilabs.org.
Limits are per workspace. A share link is a reviewer trust link and does not
count toward the relationship limit.

Retention lasts while the subscription is active. After cancelling, the customer
has **90 days to export everything** ("Download everything" under "Numbers &
export"); downgrading to Free applies that 90-day
window to existing files and never deletes them immediately. Upgrading extends
existing files to the longer limit, so a payment never leaves a file on a
shorter clock. A move to a smaller paid plan never shortens a
file either: only new files use the new plan's retention. Stored files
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

## Numbers and export

The tab **Numbers & export** shows the numbers and gives the list of files. An
owner also gets everything at once with **Download everything**: every signed
file in a folder for each customer, the list with fingerprints, what the outside
witness heard, and the commands to check all of it offline. The browser puts it
together and compares every file with its fingerprint.

Programs read the same with three addresses. They are for signed-in members of
the workspace (owner, member or viewer); another workspace's id returns `403`.

- `GET /v1/orgs/:orgId/analytics?from=<iso>&to=<iso>` — files, witnessed runs,
  signature outcomes and bytes for the period, grouped by month and by
  customer. Defaults to the last 90 days; the range is capped at 730 days.
  A file with no customer assigned reports under `unassigned`.
- `GET /v1/orgs/:orgId/export/audit?from=<iso>&to=<iso>&format=json|csv` — one
  row per file: SHA-256, spec version, workflow, customer, sealed and uploaded
  time, witness status, signature check, size and `retention_until`. The CSV is
  RFC 4180 quoted and downloads as `epi-audit-<from>-to-<to>.csv`.
- `GET /v1/orgs/:orgId/artifacts?before=<next>` — the stored files, the newest
  first, 200 at a time. `next` in the answer leads to the older ones and is
  `null` at the end.

None of them reads a customer bucket, and none changes anything. They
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
