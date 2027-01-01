# Public website (`epilabs.org`)

**Source of truth:** the `website/` folder in this repo.  
**Live site:** https://epilabs.org, served by **Cloudflare Pages** from the
generated `site/` directory (`wrangler.toml`: `pages_build_output_dir = "site"`).  
**Version shown on the banner must match `pyproject.toml`.**

This is the marketing and in-browser verify surface. It is **not** a substitute for the technical docs in this folder. Sign-in on the site is **EPI Cloud** (`cloud.epilabs.org`), not the old Render portal.

## What lives here

| Page | Role |
|------|------|
| `/` (`index.html`) | The front door for a company: what EPI Approvals does, what it saves, EPI Approvals and EPI Cloud (included, or $300 a month by card or invoice) side by side (`#products`), one answer for each kind of buyer |
| `/approvals` | EPI Approvals, the paid product: people approve what an AI does on their own phone. Real screens of a made-up company; the pictures are in `website/assets/approvals/` |
| `/cloud` | EPI Cloud: one link for whoever checks the company, the outside witness, the account. Real screens of a made-up company; the pictures are in `website/assets/cloud/` |
| `/t/<id>` | The page behind a share link (`website/t/app/`, `website/t/app.js`): the browser checks every file and compares each decision with the witness. `/t/acme-demo/` is a complete example with real files, made by `scripts/build_link_example.py` |
| `/use-cases` | Which decisions an AI may take alone later and which always need a person; below, where a law already asks for proof |
| `/fintech`, `/banks`, `/health-insurers`, `/ai-agents` | One door for each kind of buyer, linked from the front page, `/use-cases` and the footer. Quote a rule word for word only after reading the original; everything else is described, with a link. `/ai-agents` shows the sample payment and `assets/demo/break_it.py`, ten attacks on it: `tests/test_break_it.py` keeps the page, the script and the file in step |
| `/pilot` | The three-week plan to forward, with a calculator. The sums are in `website/js/pilot.js`; nothing typed in leaves the browser |
| `/security` | Every security answer. The table and `assets/epi-approvals-security-answers.csv` are built from one list in `scripts/build_buyer_pages.py` |
| `/it-guide` | Built from [APPROVALS-IT-GUIDE.md](./APPROVALS-IT-GUIDE.md) by the same script. The product ships the same guide: change both |
| `/guides/` | The pages that answer what companies search for: `/human-in-the-loop-test` (would you catch the AI's mistakes? in `website/js/mistakes.js`), `/ai-autonomy-calculator` (how many correct decisions before an AI may act alone, the same sums as the product, in `website/js/autonomy.js`), `/ai-agent-approval-policy` (who approves what, also as a Word file: change both), `/human-in-the-loop-tools` (compared, with sources and the date they were checked) , `/guides/eu-ai-act/` and `/guides/rbi-ai-guidance/` (every quote is from the RBI's own text). Everything runs in the browser, nothing is sent or stored. The numbers are tested in `tests/test_guides.py` |
| `/records/` | The free tools: recorder, checker, EPI Cloud (the homepage until December 2026) |
| `/verify/` | In-browser verify (no upload in the default path). `/verify/?demo=approval` opens the signed decision shown on `/approvals`, and `/verify/?demo=permission` the payment that an AI made alone, on `/fintech` and `/ai-agents` |
| `/how-it-works`, `/trust`, `/reviewers`, `/integrations` | Explanatory pages |
| `/decision-record` | The category page: what a Decision Record is, why not a log, ten-question checklist, real CLI output |
| `/blog/` | Articles generated from `blog/posts/*.md` into `website/blog/`; rebuilt by `scripts/build_blog.py` on every Cloudflare build |
| `/plans` | Pricing: leads with EPI Approvals, $500/month or $5,000/year for a whole company, with help to connect the first workflow, and EPI Cloud, $300/month by card or invoice (subscribe online or write to us) or included in EPI Approvals. Four plans: open source (Apache-2.0 from 4.10.0), EPI Approvals, EPI Cloud, Enterprise from $20,000/year (adds a contract of its own, several servers or companies, the gateway, framework adapters and guardrails). `#cloud-plans` is for a company that somebody outside checks (Free: 1 customer relationship, 10 files/year, 30 days, 7-day share links; EPI Cloud and EPI Approvals: 3 parties, 1,000 files/year, unlimited share links, kept while subscribed). What purchasing and legal ask is in `#buying` |
| `/login`, `/account` | Redirect / front door into EPI Cloud |
| `/status` | Health of EPI Cloud (not Render login) |
| `/standards` | EU AI Act Annex IV, AIUC-1, SCITT: evidence input, not a certificate |
| `/privacy`, `/terms`, `/refund` | Legal |

## Edit rules

| Consumer | How it uses `website/` |
|----------|-------------------------|
| **Cloudflare Pages (production, `epilabs.org`)** | `npm run build` copies `website/` → `site/`; `wrangler.toml` publishes `site/` — the only deploy path |
| Render verify portal static files | `python scripts/sync_website.py` → `verify_portal/static/` |
| `epi-official/` | Sync **target**, never a source |

The GitHub Pages workflow (`deploy-website.yml`) is gone. It uploaded
`website/` to a second host where `_headers` is inert, so that copy had no CSP
and no HSTS, and it was never the `epilabs.org` DNS origin. Cloudflare Pages is
the publisher (`epilabs.org` answers with `server: cloudflare`), and the GitHub
Pages copy was dead weight that could only ever have served a weaker site.

Cloudflare takes at most 2,000 characters in one line of `_headers` and says
nothing about a longer one. From 25 December 2026 to 1 January 2027 the policy was
longer, and the site sent none. `build_csp_hashes.py` and
`tests/test_website_headers.py` now refuse such a line, and the daily smoke run
asks the live site for the policy. Put a new script into a file of its own: then
it needs no entry at all.

### One address

The website has one address, `https://epilabs.org`. `www.epilabs.org` and `epi-recorder.pages.dev`
redirect to it (`functions/_middleware.js`), and so do the pages on the host of the Render portal
(`_one_address` in `verify_portal/main.py`). Addresses that programs call stay where they are.

Cloudflare counts every request that a function sees, together with the requests to
`cloud.epilabs.org`, and the free plan ends at 100,000 a day. So `site/_routes.json` keeps pictures,
styles, scripts and fonts away from the functions: a visit counts once, not a dozen times
(`functions/routes.test.mjs`).

### Search engines

A new page needs a line in `website/sitemap.xml` and in `website/llms.txt`, a preview picture in
`website/assets/og/`, and a link from the menu, the footer or `/guides/`. After a merge
`.github/workflows/indexnow.yml` tells Bing and others which pages changed; Google reads the sitemap.
A page with questions and answers gets its data for search engines from `scripts/build_buyer_pages.py`
(`FAQ_PAGES`).

The trial button says which page it was on and what was open before it (`?from=/plans,www.google.com`,
`website/js/zenjin-epi.js`). The founder sees it in the email "Trial started". The privacy page says so.

**Always edit `website/` only**, then run:

```bash
python scripts/apply_nav.py          # header and footer: website/_nav.html, website/_footer.html
python scripts/build_blog.py         # articles from blog/posts/*.md
python scripts/build_buyer_pages.py  # /security and its CSV file, /it-guide, the FAQ for search engines
python scripts/build_csp_hashes.py   # inline scripts allowed by website/_headers
python scripts/sync_website.py       # copies to site/, epi-official/, verify_portal/static/
```

Do not hand-edit `site/`, `verify_portal/static/*.html` marketing pages, or `epi-official/`. Those copies will be overwritten.

Portal-only extras that are **not** in `website/`:

- `verify_portal/static/auth/`
- `verify_portal/static/admin/`

## Claims the site is allowed to make

Match these or the page is wrong:

- Open-source record / seal / verify is Apache-2.0 from 4.10.0 and free (4.9.0 and earlier are MIT). No account required.
- Verification is never charged.
- EPI Cloud is **self-serve** for its free account (sign-in creates a workspace, no approval step), not a hosted-verification paywall. It is the customer's account: trial, install line, payment. Paid EPI Cloud is $300 a month by card through Paddle, or by invoice from EPI Labs on request; EPI Approvals is $500 a month or $5,000 a year, bought by card in the account or by invoice, and includes EPI Cloud; Enterprise is invoiced directly. The product names are EPI Approvals and EPI Cloud on the website, payment form, invoice and API (billing plan codes `startup` and `cloud`).
- Nothing is charged per person, per decision or per AI agent. EPI Cloud has limits only for customer relationships, stored files per year, retention and share links. Usage is not metered or blocked. Retention lasts while subscribed, and after cancelling the customer has 90 days to export everything.
- The seal proves integrity **after sealing**, not completeness of capture.
- Accounts live on EPI Cloud.
- EPI Approvals runs on the customer's own server and EPI Labs receives nothing from it, unless the
  customer switches on the outside witness or adds a file to EPI Cloud. The witness then gets the name of
  each action, who decided, the decision, the times and fingerprints: never say "only hashes". Say what is
  missing (no SOC 2, no ISO 27001, no outside penetration test, no failover) wherever security is discussed.
- The number ("at most 1 in 20 is wrong") is an estimate that is right 95 times in 100, from decisions that
  people checked. Never call it a guarantee, and never say that a law lets an AI act alone.
- Seals are numbered. A customer's witness audit reports a seal that exists but
  was not reported to them (`MISSING #n`), using heartbeats for the latest
  seals; burned numbers are listed separately, not counted as clean.
- A decision can be tied to a signed, approved release. `epi verify --release`
  reports **MATCHES**, **DRIFT**, **UNDECLARED**, or **APPROVED AFTER USE**
  (and the other release statuses) for the components EPI observed.
- Recording and checking is free, including every check of an approval. People signing off
  (EPI Approvals) is paid. The people who approve need no licence and no account.
- An approval on a phone shows who signed on which device, what they were shown, which
  documents they opened and how long the page was open. Never claim that it proves
  attention or a right decision. The times come from the company's own server.
- A pre-action approval is a pinned person signing the exact action before it
  runs. With the customer's witness log, the order is proven on the customer's
  clock (`APPROVED BEFORE ACTION`), not the vendor's hash chain.
- Never claim completeness of capture, "compliant", "tamper-proof", or that
  unobserved components were checked.

Details next to the HTML: [`website/README.md`](../website/README.md).
