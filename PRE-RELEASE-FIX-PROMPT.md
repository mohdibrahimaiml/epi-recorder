# Pre-release fix brief — EPI Labs (make every public claim true before v4.11.0)

You are fixing the gap between what EPI Labs **says** (website, pricing page,
refund/terms pages, docs, dashboard text) and what the product **actually does**.
This brief came from a claim-by-claim audit on 2026-11-20. Every item below
names the file and line where the problem lives. Do all of it, in order, one
PR per repository, and stop at the "Do not" list.

---

## 0. Ground rules (read first)

- **Two repositories:**
  - `C:\Users\dell\epi-recorder`, the public, Apache-2.0 repo: CLI, SDK, docs and the website in `epi-official/`, which deploys via Cloudflare Pages on merge to `main`.
  - `C:\Users\dell\epi-cloud-private`, the private repo: the `cloud/` Cloudflare Worker (Hono, D1, R2), `epi_enterprise/`, licensing scripts and private docs. It deploys on merge to `main` via `.github/workflows/cloud.yml`.
- **Branch first** in each repo. Suggested names: `fix/claims-match-product` in epi-recorder and `fix/billing-and-claims` in the cloud repo.
- **Do not**:
  - publish to PyPI
  - create a GitHub Release or tag
  - merge any PR
  - deploy by hand
  - touch Paddle settings
  - make any real payment

  The founder does those.
- **Do not change prices, plan limits or what a plan includes.** The only exception is where this brief says so explicitly. The job is to make the words match the code, or the code match the words. It is not to redesign pricing.
- **Leave the website footer version (`v4.11.0`) alone.** It becomes true the moment 4.11.0 is published, and the release-alignment checks expect it. Do not change it to 4.10.0.
- **Writing style for every user-facing string:**
  - plain words, short sentences, no em dashes
  - no marketing adjectives
  - say exactly what happens and when

  Match the voice already used on `epi-official/plans.html`.
- **Tests:**
  - epi-recorder: `python -m pytest -q`. There's no xdist, so don't pass `-n`.
  - Cloud worker: `cd cloud && npm test && npx tsc --noEmit`.
  - Every behaviour change below needs a test. Every claim change needs the matching consistency test updated, if one exists.
- **Known noise:** two errors in `tests/test_verify_witness_js.py` come from a Windows temp-folder permission problem. Report them but don't "fix" them.

---

## 1. Billing: make "upgrade by card, your workspace moves when the payment clears" provably true

**Today:**
- The dashboard checkout button is on (`cloud/src/index.ts:262`, `var SELF_SERVE_BILLING=true;`).
- No live purchase has ever completed.
- The only events in `billing_events` are two sandbox `subscription.created` events with outcome `no_org`.
- The comment in `cloud/wrangler.toml` lines 12-22 still says checkout is OFF, which contradicts the code.

Do all of this in `epi-cloud-private/cloud`.

### 1a. Explain and test the `no_org` path

`applyBillingEvent` is at `src/lib/entitlements.ts:113-225`.
- It reads `custom_data.org_id` and otherwise falls back to `paddle_subscription_id`.
- A `subscription.created` from checkout carries `custom_data` only if Paddle copies it from the transaction.

Write tests that replay realistic Paddle **live-shaped** payloads, in this order:
1. `transaction.completed` with `custom_data.org_id` and `subscription_id`
2. `subscription.created` without `custom_data` but with the same subscription `id`
3. `subscription.activated`
4. `subscription.updated` (price change from Startup to Growth)
5. `subscription.canceled` with `current_billing_period.ends_at`
6. `transaction.payment_failed`
7. `subscription.past_due`

Then assert:
- **Event order:** whatever order they arrive in, the workspace ends on the right plan with `paddle_subscription_id` and `paddle_customer_id` set.
  - Paddle does not guarantee order, so also test `subscription.created` arriving **before** `transaction.completed`.
  - If that early event comes back `no_org`, it must not be lost. Either store it so a later event can apply it, or show that the later `transaction.completed` alone is enough. Pick one, document it in the file header and test it.
- **`no_org`, `unknown_price` and `subscription_conflict` outcomes:**
  - They are recorded in `billing_events`. Check `src/routes/billing.ts:55-100`.
  - They show on the founder admin page (`src/routes/admin.ts`) as **"needs attention"** with the event id, type, time and outcome. Right now a payment that didn't map to a workspace is silent.
- **Re-sent events:** the same `event_id` sent twice changes nothing the second time.

### 1b. Founder alert for money events

- Add a **"Billing events"** section to the admin page (`src/routes/admin.ts`). List the last 50 rows of `billing_events`, newest first.
- Highlight in red any row whose outcome is not `plan:*`, `canceled_at_period_end`, `past_due` or `assessment_recorded`.
- No email sending is needed. The admin page is the alert.

### 1c. Fix the stale comment

Rewrite the billing block in `cloud/wrangler.toml` (lines 12-22) to say what's true:
- self-serve checkout is ON in the dashboard
- the live catalogue is set up
- no live purchase has completed yet
- the steps for the founder's first real purchase (section 9)

### 1d. Checkout confirmation must not lie

`openCheckout` is in `src/index.ts`; search for `function openCheckout`. After `checkout.completed` it says "Payment received. Updating your plan…" and reloads after 6 seconds.
- After the reload, if the plan is still `free`, show: "Your payment went through. Your plan is still updating; this can take a minute. Refresh in a moment. If it still says Free after 10 minutes, write to mohdibrahim@epilabs.org and we fix it the same day."
- To do this, store a `sessionStorage` flag before reloading and check it on load.
- Add a test, or at least a pure helper with a test, for the message logic.

---

## 2. Retention: paying must never leave a user's existing files on a shorter clock

**Bug:**
- `retention_until` is set once at upload: `src/routes/artifacts.ts:215` calls `retentionUntil(plan, now)` from `src/lib/plans.ts:110-116`.
- `setOrgPlan` (`src/lib/entitlements.ts:37-90`) only rewrites retention when a plan **drops to Free**. Its comment says "Upgrading does not rewrite existing deadlines."
- Result: a Free user uploads 10 files, upgrades to Startup for $500, and those 10 files are still deleted by the daily purge (`src/retention.ts`) 30 days after upload.
- Startup to Growth has the same problem: files stay on the 1-year clock.

**Fix, in `setOrgPlan`:** when `next` has longer retention than `prev`, extend every live artifact (`deleted_at IS NULL`):
- new `retention_until = max(current retention_until, retentionUntil(next, uploaded_at))`
- never shorten anything on an upgrade
- leave the downgrade-to-Free 90-day export window logic exactly as it is
- write one audit-log entry with the count of files extended

Put the "which plan keeps files longer" comparison in `plans.ts` as a pure function, where `null` means forever.

**Tests:**
- Free to Startup extends a 30-day file to upload + 365 days.
- Startup to Growth sets it to `9999-12-31...`.
- Growth to Startup, a paid-to-paid downgrade, does **not** shorten files that already exist. Decide this and document it, because the refund page promises a downgrade only takes effect at renewal.
- Files on legal hold or already deleted are untouched.

---

## 3. Pricing page and site copy: say what the product actually does

All of this is in `epi-recorder/epi-official/`.

### 3a. `plans.html`

- **Line 249, Growth retention says "7 years while subscribed".** The code keeps files with no limit while subscribed (`plans.ts:33`, `retentionDays: null`; `retentionUntil` returns `9999-12-31`). Change the cell to **"Kept while subscribed"**.
- **Lines 210-212, "Upgrade by card in your dashboard… Your workspace moves to the new plan as soon as the payment clears."**
  - Keep it, because section 1 makes it true.
  - Add one sentence: "Moving between Startup and Growth after that: write to us and we switch it the same day."
  - Reason: the dashboard (`cloud/src/index.ts`, `renderHead`) has no self-serve plan switch once a subscription exists, and tells owners to email.
- **Growth includes `epi-enterprise`.** The internal docs (`epi-cloud-private/docs/PRIVATE-INDEX.md` lines 3-7 and `docs/ISSUE-LICENCE.md` lines 3-5) say the licensed `epi-enterprise` package is included with **Growth**, **Enterprise** and the **full 30-day engagement**. The pricing page only lists it under Enterprise (lines 272-275).
  - Add a row or line to the plan table saying Growth includes the `epi-enterprise` package (team gateway, framework adapters, guardrails) with an offline licence.
  - Add it to the "Full engagement" description too.
  - Change "The team gateway, framework adapters and guardrails runtime ship with EPI Enterprise" (top section and the open-source "Not included" line) to "...ship with Growth, Enterprise and the full engagement".
  - If the founder disagrees with the internal docs, stop and ask. Do not guess.
- **How Enterprise and Growth buyers receive the package.** Add one plain line near "Enterprise includes": "We send the package and your licence file by email within 2 working days of payment. It installs with pip from a private index and works offline."
- **Line 275, "Named support and a signed DPA".** The DPA is a draft (`epi-recorder/docs/DPA.md` line 1 says "starting point — have counsel review"). Change it to "Named support and a data processing agreement (we sign ours or review yours)". Section 8 covers the DPA itself.
- **"Need more customer relationships… by agreement"** stays as it is. Section 4 fixes the doc that says otherwise.
- **Line 7, the meta description.** Make sure it matches the edited page: open source free, assessment €4,500, full €9,500, Cloud plans.
- **"We reply within one business day"** (line 335) stays as it is, once section 5 makes the form reliable.

### 3b. `refund.html`

Line: "An upgrade takes effect straight away. A downgrade takes effect at the next renewal."
- That's only true for Free to paid, and for cancelling. Startup and Growth changes happen by email.
- Rewrite it to: "Upgrading from Free takes effect as soon as payment clears. To move between Startup and Growth, write to us; an upgrade is switched the same day and a downgrade takes effect at your next renewal."
- Also check that "in your EPI Cloud dashboard" for cancelling is true. It is when the workspace has a Paddle customer ("Manage billing" goes to `/billing/portal`).

### 3c. `terms.html`

- Read the whole page.
- Fix any plan name, limit, retention or delivery promise that differs from `plans.html` after 3a.
- Line 76 talks about Startup and Growth billing. Keep it consistent.

### 3d. Sweep every other page for the same claims

Search all of `epi-official/` except `blog/` posts and `*backup*` files for:
- `Startup`
- `Growth`
- `\$500`
- `\$2,000`
- `7 years`
- `by card`
- `DPA`
- `enterprise`
- `retention`
- `share link`
- `10 files`
- `customer relationship`

Files that matched in the audit and must be checked: `faq.html`, `about.html`, `reviewers.html`, `integrations.html`, `docs/index.html`, `checklist/index.html`, `index.html`, `status.html`, `use-cases.html`, `packs.html`, `standards.html`, `for/*/index.html`, `insurance/*/index.html`, `decision-record/index.html`, `verify/index.html`, `_nav.html`, `404.html`.

Anything that contradicts `plans.html` gets changed to match it. List every change in the PR description.

---

## 4. Docs that contradict the product

All of this is in `epi-recorder/docs/`.

- **`DATA-RETENTION.md` line 17** has a retired **"Business"** plan: 15 customers, 25,000 a month, 7 years.
  - Replace the whole plan table with the current plans from `cloud/src/lib/plans.ts`:
    - Free: 1 customer / 10 files a year / 30 days / 1 share link (7 days)
    - Startup: 3 / 1,000 a year / 1 year
    - Growth: 15 / 10,000 a year / kept while subscribed
    - Enterprise: custom
  - Add two rules: after cancellation there's a 90-day export window, and upgrading extends existing files (from section 2).
  - `DPA.md` links to this file, so it must be right.
- **`CLOUD.md` line 39:**
  - It says Growth extra customers cost "+$100/month each". The pricing page says "by agreement". Make it "by agreement".
  - It says "7 years while subscribed". Make it "kept while subscribed".
  - Check the rest of the table against `plans.ts`.
- **`DPA.md`:**
  - Update the "Product version" line.
  - Remove "private-beta pilots" wording; it covers paid EPI Cloud plans now.
  - Do **not** pretend it's final. Keep the "have counsel review" banner. Section 8 explains why.
- **Other files:**
  - Search all of `docs/*.md` for `Business`, `Team plan`, `Hosted`, `Starter`, `Pro`, `Advanced` and `Agent Evidence Sprint`. Those are retired products.
  - Keep history in `CHANGELOG.md`. Elsewhere, current docs must only name Free, Startup, Growth and Enterprise, plus the two engagements.
- **`epi-cloud-private/docs/`:** apply the same sweep to `CLOUD.md`, `CUTOVER*.md`, `ISSUE-LICENCE.md` and `PRIVATE-INDEX.md`.

---

## 5. Contact form: make "we reply within one business day" possible

**Today:**
- `epi-official/js/contact.js` is mailto-only.
- Nothing is stored.
- A visitor with no mail app set up cannot reach EPI Labs.
- Line 8 warns not to use `/api/contact`, because that path proxies to the retired Render backend (`epi-official/functions/api/[[path]].js`).

### 5a. Worker endpoint

Add `POST https://cloud.epilabs.org/contact` in `epi-cloud-private/cloud`.
- **Validation:** name, work email, company, interest and message are required, and capped at 200 / 320 / 200 / 80 / 4000 characters.
- **Spam:** a honeypot field, plus a rate limit per IP hash.
  - Reuse whatever rate-limit helper the Worker already has. Search for `429`.
  - Store only a salted hash of the IP, never the raw IP.
- **Storage:** a new migration `migrations/0013_contact.sql` with table `contact_requests`.
- **CORS:** allow only `https://epilabs.org` and `https://www.epilabs.org`.
- **Response:** return `{ ok: true }`.
- Never log the message body. `test/log-hygiene` enforces this.

### 5b. Admin page

Add a "Contact requests" list to the admin page (`src/routes/admin.ts`), newest first, with a "replied" toggle.

### 5c. Front end

Change `contact.js` to POST to that endpoint first.
- **On success:** show "Sent. We reply within one business day from mohdibrahim@epilabs.org."
- **On any failure:** fall back to the existing mailto flow. Keep `mailtoFallback`.
- Update the comment block at the top of the file.

### 5d. Privacy page

`privacy.html` currently says the form opens your email. Update it to say form messages are stored for replying and deleted after 12 months.
- Add the cron purge for that: rows older than 365 days are deleted in the existing daily cron, `src/cron.ts`.

**Tests:** validation, honeypot, rate limit, CORS rejection, purge, and a log-hygiene check that the body is never logged.

---

## 6. Dashboard gaps a paying owner hits

All of this is in `epi-cloud-private/cloud/src/index.ts`, the inline dashboard.

- **Revoke a computer's key.**
  - The API exists, because the CLI does it (`epi cloud keys revoke`).
  - Add an owner-only "Computers" section listing keys (fingerprint, label, added, revoked) with a Revoke button and a confirm step.
  - Use the existing routes in `src/routes/orgkeys.ts`. Don't add new server behaviour unless a route is missing.
- **Storage target.**
  - Add an owner-only "Your storage bucket" card that shows the current target (`GET /orgs/:orgId/storage-target`) and lets the owner set it (`PUT`, owner session only, from `src/routes/storage.ts`).
  - Show the same help text the CLI prints.
- **Usage meter.** "Using X of 10 files this year" must count the **rolling year**, as the server does (`src/routes/artifacts.ts` around line 141). Today `usageOf()` falls back to `(S.runs||[]).length`, which counts every run listed.
  - Make the server's `/orgs` response include usage, if it doesn't already (`src/routes/orgs.ts` around line 60), and use only that.
- **After an upgrade**, the billing card should show the plan, the status and "renews <date>". It already does this when `billing.renews_at` is set. Make sure the webhook path in section 1 fills it in.

**Tests:** the existing dashboard tests (search `test/` for `renderHead`, `planbar` or `billing`) must cover the new sections. At minimum, test that each new section only appears for an owner.

---

## 7. Enterprise / Growth delivery: make it repeatable

Paying for Growth or the full engagement entitles the customer to `epi-enterprise`. Delivery today is a manual script (`scripts/issue_license.py`, `docs/ISSUE-LICENCE.md`).

- **Admin page:** when an org moves to `growth` or `enterprise` (detected in `setOrgPlan` and recorded in the audit log), show it under "Needs a licence" until the founder marks it issued.
  - Store that in a small table or column, in a new migration.
- **`docs/ISSUE-LICENCE.md`:**
  - Add a final step that sends the customer one email template. Write the template in the doc: what they get, install command, where the licence goes, support address.
  - State the promise from section 3a: within 2 working days.
- **Activation test:** do a clean-environment run of step 3 in `ISSUE-LICENCE.md` (build the wheel, issue a test licence to a throwaway org, install in a fresh venv with `epi-recorder` from PyPI, run `epi_enterprise` activation).
  - Record the exact commands and output in the PR.
  - Don't commit the issued licence.
  - Never print or commit `.secrets/license-private-key.hex`.

---

## 8. Things only the founder can do: list them, don't do them

Put this checklist at the top of the epi-cloud-private PR description:

1. **First real purchase.**
   - Sign in to a fresh workspace.
   - Dashboard, then Billing, then Startup monthly.
   - Pay with your own card.
   - Within 10 minutes the dashboard must say Startup with a renewal date, and the admin "Billing events" list must show `plan:startup`.
   - Then cancel in "Manage billing", check the period-end date shows, and refund it in Paddle.
   - If anything fails, switch the dashboard to invoice-only by setting `SELF_SERVE_BILLING=false` in `cloud/src/index.ts:262`, and change the plans page line to "upgrade by invoice" before telling anyone to pay.
2. **Paddle.** Confirm the account is approved for live payments and that `epilabs.org` is verified as a domain.
3. **DPA.** Have a lawyer review `docs/DPA.md` and produce a signable version. Until then the pricing page says "data processing agreement (we sign ours or review yours)", from section 3a.
4. **Release.** After both PRs are merged and step 1 passes, publish v4.11.0.
   - The version currently on PyPI (4.10.0) uploads a file that was edited after sealing and labels it valid. 4.11.0 fixes that, so don't hold the open-source release longer than needed.

---

## 9. Final verification (the agent does this, then reports)

1. **Tests:**
   - epi-recorder: full pytest. Report the pass, skip and error counts.
   - cloud: `npm test` and `tsc`.
   - Everything green apart from the known Windows temp error.
2. **Claim table.** Write `docs/internal/CLAIMS-CHECK-2026-11.md` in epi-cloud-private, with one row per claim on `plans.html` after your edits: claim, where it's enforced (file:line), the test that proves it, status.
   - Claims to cover:
     - free limits
     - Startup limits
     - Growth limits
     - retention
     - 90-day export
     - upgrade extends files
     - card checkout
     - plan switch by email
     - `epi-enterprise` included with Growth, Enterprise and the full engagement
     - delivery in 2 working days
     - verification free
     - Apache-2.0
     - adapters, gateway and guardrails not in the free wheel
     - contact reply
     - refund in 14 days
   - Anything you couldn't prove gets status "founder to confirm".
3. **Free wheel check.** Build the epi-recorder wheel and confirm `epi_recorder/integrations/{langchain,langgraph,litellm,openai_agents,guardrails}.py` are still the 14-line `ImportError` stubs. They must not contain real code.
4. **Links.** Crawl every page in `epi-official/` locally for broken internal links and anchors (`/#film`, `#contact`, `#cloud-plans`, `https://cloud.epilabs.org/#billing`).
5. **PRs.** Open one PR per repo with:
   - what changed and why, one line per section above
   - the founder checklist from section 8
   - test output

   **Don't merge.**
