# Deployment: one path per surface

Three deployables exist. Each has exactly one source directory and one config.
Do not run `wrangler deploy` from the repository root expecting a particular
target; pick the surface below.

| Surface | Source of truth | Build | Deploy |
|---|---|---|---|
| `epilabs.org` (marketing, `/verify`, `/t/`) | `website/` | `npm run build` copies it to `site/` and the `.well-known` files | Cloudflare Pages project `epilabs`, config `wrangler.toml` (`pages_build_output_dir = "site"`) |
| `cloud.epilabs.org` (accounts, witness, share) | EPI Labs' private Cloud repository | built and tested there | Cloudflare Worker, deployed from that repository |
| Legacy verify portal | `verify_portal/` | `pip install -e ".[portal]"` | Render (`render.yaml`) or Railway (`railway.toml`); being retired |
| `verify.epilabs.org` | EPI Labs' private Cloud repository | no build | Cloudflare Worker: browsers get **301** to `epilabs.org/verify/`; legacy API paths proxy to Render until sunset |

## Rules

1. **One config per directory.** The public repo keeps `wrangler.toml` for
   Pages only. The old `wrangler.jsonc` Worker (name `epi-recorder`, assets
   `docs/`) is retired in `attic/wrangler-docs-worker.jsonc.retired`. It was
   never part of the customer path and made a root deploy ambiguous.
2. **`website/` is the only place to edit page copy.** `site/`,
   `epi-official/`, `verify_portal/static/` and `assets/` are generated copies.
   Run `python scripts/sync_website.py` after editing `website/`.
3. **`.well-known` is committed, not generated at deploy time.** Trust anchors
   live in `website/.well-known/` and are copied to every mirror.
4. **Cloud changes are not deployed from this repo.** The Cloud Worker
   source is not present here, so a public deploy cannot touch it. EPI
   Cloud and the `verify.epilabs.org` redirect are deployed from EPI Labs'
   private Cloud repository.
5. **The legacy portal is not the account system.** Sign-in, witness and share
   links are Cloud. The portal remains only for MCP hosting until it is
   retired; `epi share` and telemetry moved to Cloud in 4.11.0.

## Daily checks

`.github/workflows/production-smoke.yml` runs at 06:17 UTC and checks the live
Pages pages, the trust anchors, Cloud health, the online MCP server, and the
`verify.epilabs.org` redirect. A failure is a real outage signal, not a build warning.

## Checking what is deployed

```powershell
# Static site (Pages)
curl.exe -sI https://epilabs.org/ | Select-String "HTTP/"

# Cloud Worker
curl.exe -s https://cloud.epilabs.org/health

# Share upload path (expects 201)
curl.exe -s -o NUL -w "%{http_code}`n" -X POST https://cloud.epilabs.org/api/share
```

The last command only checks that the route exists; a real upload is exercised
by `tests/test_share_fallback.py` and the release checklist.

## Retiring the docs Worker

`attic/wrangler-docs-worker.jsonc.retired` is kept for history. If a Worker
named `epi-recorder` still exists in the Cloudflare account and is not serving
traffic, delete it in the dashboard. Nothing in the product references it.
