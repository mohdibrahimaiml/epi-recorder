# Public website (`epilabs.org`)

**Source of truth:** the `website/` folder in this repo.  
**Live site:** https://epilabs.org, served by **Cloudflare Pages** from the
generated `site/` directory (`wrangler.toml`: `pages_build_output_dir = "site"`).  
**Version shown on the banner must match `pyproject.toml` (currently 4.12.5).**

This is the marketing and in-browser verify surface. It is **not** a substitute for the technical docs in this folder. Sign-in on the site is **EPI Cloud** (`cloud.epilabs.org`), not the old Render portal.

## What lives here

| Page | Role |
|------|------|
| `/` (`index.html`) | Product home |
| `/verify/` | In-browser verify (no upload in the default path) |
| `/how-it-works`, `/trust`, `/use-cases`, `/enterprise` | Explanatory pages |
| `/decision-record` | The category page: what a Decision Record is, why not a log, ten-question checklist, real CLI output |
| `/blog/` | Articles generated from `blog/posts/*.md` into `website/blog/`; rebuilt by `scripts/build_blog.py` on every Cloudflare build |
| `/plans` | Pricing: open source free under Apache-2.0 from 4.10.0; AI vendor review engagement ($5,000 readiness assessment, $10,000 founding / $16,000 full engagement); EPI Cloud (USD): free workspace (1 customer relationship, 10 files/year, 30 days, 7-day share links), Startup $500/month or $5,000/year, Growth $2,000/month or $20,000/year (upgraded in the dashboard), Enterprise from $40,000/year. Team gateway, framework adapters and guardrails are paid |
| `/login`, `/account` | Redirect / front door into EPI Cloud |
| `/status` | Health of EPI Cloud (not Render login) |
| `/standards` | EU AI Act Annex IV, AIUC-1, SCITT: evidence input, not a certificate |
| `/aiuc-1/` | Service offer: AIUC-1 logging and approvals (parts of E015 and D003) for one agent in 5 days. $1,500 each for the first three customers, then $3,000, invoiced directly. Not certification |
| `/privacy`, `/terms`, `/refund` | Legal |

## Edit rules

| Consumer | How it uses `website/` |
|----------|-------------------------|
| **Cloudflare Pages (production, `epilabs.org`)** | `npm run build` copies `website/` → `site/`; `wrangler.toml` publishes `site/` — the only deploy path |
| Render verify portal static files | `python scripts/sync_website.py` → `verify_portal/static/` |
| `epi-official/` | Sync **target**, never a source |

The GitHub Pages workflow (`deploy-website.yml`) is gone. It uploaded
`website/` to a second host where `_headers` is inert, so that copy had no CSP
and no HSTS, and it was never the `epilabs.org` DNS origin. Checked live:
`epilabs.org` answers with `server: cloudflare` and the `_headers` policy, so
Cloudflare Pages is the publisher and the GitHub Pages copy was dead weight
that could only ever have served a weaker site.

**Always edit `website/` only**, then run:

```bash
python scripts/sync_website.py
```

Do not hand-edit `site/`, `verify_portal/static/*.html` marketing pages, or `epi-official/`. Those copies will be overwritten.

Portal-only extras that are **not** in `website/`:

- `verify_portal/static/auth/`
- `verify_portal/static/admin/`

## Claims the site is allowed to make

Match these or the page is wrong:

- Open-source record / seal / verify is Apache-2.0 from 4.10.0 and free (4.9.0 and earlier are MIT). No account required.
- Verification is never charged.
- EPI Cloud is **self-serve** (sign-in creates a workspace, no approval step), not a hosted-verification paywall. Free, Startup and Growth workspaces are self-serve; Enterprise is invoiced directly. Startup and Growth are paid upgrades in the dashboard.
- Cloud is priced per **customer relationship**, not per agent. Agents are fair use. The paid limits are customer relationships, Evidence Room files per year, retention and share links. Usage is not metered or blocked. Retention lasts while subscribed, and after cancelling the customer has 90 days to export everything.
- The seal proves integrity **after sealing**, not completeness of capture.
- Accounts live on EPI Cloud.
- Seals are numbered. A customer's witness audit reports a seal that exists but
  was not reported to them (`MISSING #n`), using heartbeats for the latest
  seals; burned numbers are listed separately, not counted as clean.
- A decision can be tied to a signed, approved release. `epi verify --release`
  reports **MATCHES**, **DRIFT**, **UNDECLARED**, or **APPROVED AFTER USE**
  (and the other release statuses) for the components EPI observed.
- A pre-action approval is a pinned person signing the exact action before it
  runs. With the customer's witness log, the order is proven on the customer's
  clock (`APPROVED BEFORE ACTION`), not the vendor's hash chain.
- Never claim completeness of capture, "compliant", "tamper-proof", or that
  unobserved components were checked.

Details next to the HTML: [`website/README.md`](../website/README.md).
