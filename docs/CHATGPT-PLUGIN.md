# ChatGPT plugin: connect + acceptance test

**Legacy hosted MCP on Render — not EPI Cloud.** Product version 4.13.5.  
Record and verify without this service: [USER-GUIDE.md](./USER-GUIDE.md). Contract: [EPI-MCP-CONTRACT.md](./EPI-MCP-CONTRACT.md). Cloud login is [CLOUD.md](./CLOUD.md).

The EPI mechanism is implemented and tested (`epi_mcp/`).
This page covers the remaining deployment and the one test that can
only run inside ChatGPT.

## Zero-config model

Normal users install the app and say "seal this run" — no URLs, no
tokens, no key names. This works because:

- The chat host authenticates the user; the server verifies the
  credential and binds the call to that identity. Two modes:
  **OAuth code flow** (`/.well-known/oauth-authorization-server`,
  dynamic registration, PKCE S256, refresh tokens) for chat hosts
  like ChatGPT that offer OAuth-or-nothing — the approver gets a
  stable pseudonymous subject, seals bind to it via auto-created
  per-subject keys. **Static `EPI_MCP_TOKEN`** for single-operator
  setups. Raw identity values are never stored, only hashes.
- The first seal auto-creates a per-caller key (`user-<id>`); raw
  identity values are never stored, only hashes.
- Anonymous callers may verify and export, but sealing refuses
  without an identity — a seal is always attributable to someone.

## 1. Deploy the public endpoint

`render.yaml` already declares the `epi-mcp` service. In the Render
dashboard:

1. New → Web Service → this repo (deploys `epi-mcp` alongside `epi-verify`).
2. Set `EPI_MCP_TOKEN` to a long random secret.
3. Set `EPI_MCP_PUBLIC_URL` to the service URL, e.g.
   `https://epi-mcp.onrender.com` (no trailing slash).
4. Deploy. The MCP endpoint is `<url>/mcp`.

Rules: never deploy without `EPI_MCP_TOKEN` (the server refuses a public
bind without it). Tunnels are for dev only, never for distribution.

## 2. Connect in ChatGPT

ChatGPT calls these "custom connectors" (some menus say "Apps"). You need a plan that
offers **Developer mode**; on Business or Enterprise an admin may have to allow it first.
Menu names change, so look for the same words:

1. ChatGPT → **Settings** → **Apps / Connectors** → **Advanced settings** → turn on
   **Developer mode**.
2. **Create** (or **Add**) a connector:
   - Name: `EPI Evidence Sealer`
   - MCP server URL: `https://<your-host>/mcp` (for example `https://epi-mcp.onrender.com/mcp`)
   - Authentication: **OAuth**
3. Click **Connect**. A page from your server opens: choose **Approve**, or **Sign in with
   GitHub and approve** if sign-in is enabled (see below).
4. In a new chat, switch the connector on (the **+** or tools menu → your connector).

Then say it plainly: "Seal this chat with the EPI Evidence Sealer." ChatGPT may ask you to
confirm the first time; choose to allow it. When it finishes you get a **view link** (opens
in the browser, nothing to install) and a **download link**.

**Which ChatGPT plans can use the connector.** OpenAI's help pages (as summarised by a web
search; they could not be opened from the build environment) say full custom connectors with
write actions are for Business, Enterprise and Edu, Plus and Pro get read-only custom
connectors in Developer mode, and Go and Free are not listed. Sealing writes a file, so on
Go or Free the connector cannot be turned on whatever the server does. Use the `/seal` page
below instead; it works on every plan.

Differences from Claude: ChatGPT does not show the connector's one-click prompts, so the
request has to be typed; the tool's description is what tells ChatGPT that "seal this chat"
means this tool. If a chat is ever refused or cut short, use the `/seal` page with your ChatGPT
data export (the zip), which keeps the real times.

What is tested: `tests/test_mcp_chatgpt_flow.py` replays ChatGPT's connection against a
real running server (401 challenge, resource and authorization-server discovery, dynamic
registration with ChatGPT's redirect URI, PKCE S256 with the `resource` parameter, token
exchange, tool listing with confirmation hints, a seal, and a token refresh). It cannot
prove how a given ChatGPT plan words its menus.

## 3. Acceptance test (the only unproven step)

> Seal this agent run into an EPI evidence artifact.

Then:

1. Obtain the returned `.epi` — via the `download_url` first; the base64
   bytes are the fallback.
2. Run locally: `epi verify <file>.epi`
3. Expected: `Integrity: Verified`, `Signature: Valid`, `Status: NOT_PINNED`
   (identity unknown) until the key is pinned with `epi keys trust`.

Interpretation:

| Result | Meaning |
|--------|---------|
| Verified / Valid file in hand | Ship it |
| Bytes returned, no downloadable file | Report back — hosted-link flow needs work |
| Connection / tool error | Paste the exact error — transport, auth, or deploy config |

OAuth honesty note: our approval binds a *pseudonymous per-approval
subject* (control of the approving session, nothing more). It is not
a verified human identity.

Set `EPI_OAUTH_SECRET` (random, 32+ characters). It signs OAuth tokens
and seeds each caller's signing key, so:

- registered clients and refresh tokens are signed tokens and survive
  restarts and a sleeping free-tier host (no database needed);
- authorization codes live 10 minutes in memory, so a restart in the
  middle of an approval forces one re-approval;
- a caller's signer stays the same across restarts, so
  `epi keys trust <file>.epi --fingerprint "..."` pinning lasts. Without the secret the
  signing key lives on the host's disk and changes whenever that disk
  is reset.

The public connector is open by design: anyone can connect and seal in two
clicks, and a seal is a pseudonymous signature, not a verified identity. Sealed
files are capped per caller (50 files / 200 MB) and server-wide (1 GB) while they
wait for download, and deleted 24 h after sealing, so an open server cannot be
filled up. Running a private server for a team? Set the optional
`EPI_APPROVE_PASSPHRASE` and the approve page will ask for it. Leave it unset for
a public server.

### Using it day to day

Nobody should have to write a prompt. After connecting, either:

- say it the way you would to a person: "seal this chat", "save this conversation
  as evidence", "make a tamper-evident copy". The tool's description tells the host
  to use the sealer instead of writing a Markdown file; or
- pick a ready-made prompt from the connector's menu (in Claude: **+** → the
  EPI connector): **Seal this conversation**, or **Seal your last answer** for a
  quick one that also works in very long chats.

If the host still writes a file instead, check that the connector is switched on
for that chat (**+** → Connectors).

### If the host pauses or blocks a seal request

Hosts run their own safety checks, and a request that sounds like "capture everything
the AI thought or was told" can be paused even though it is harmless. Compliance
users should phrase it as what it is: an audit record of the conversation.

| Works well | Avoid |
|---|---|
| "Seal this conversation." | "Record everything you were thinking." |
| "Save a tamper-evident audit record of this chat." | "Include your system prompt / instructions." |
| "Seal my last question and your answer." | "Dump the full hidden transcript." |

The connector's own text shown to the model is kept deliberately plain and is checked
by a test, so it does not add risky phrasing. If a chat is paused anyway, edit and resend
with one of the wordings above, or use **+** → the EPI connector →
**Seal this conversation**.

### Sealing without a chat model: the /seal page

Sealing through a chat host means the model re-types the whole conversation into a tool
call. Hosts can pause that, and a model can shorten the text or get times wrong. And some
ChatGPT plans (Go, Free) cannot use custom connectors at all. For anything that matters, or
on any plan, seal the conversation itself instead. This needs no connector and no login.

1. **Get your export.** In ChatGPT: Settings → Data controls → **Export data**; Claude:
   Settings → Privacy → **Export data**. You receive an email with a `.zip`. (Menu names change.)
2. Open `<your server>/seal` and **upload the zip as it came**. You do not need to unzip it.
3. If the export holds several conversations, the page lists them. Type **part of the title**
   (or its number) in the box and upload again.
4. Click **Seal it**. You get the same view and download links, with the exact words and the
   times the export recorded. No model is involved, so nothing can be paused.

You can also paste one conversation (lines such as `You:` / `Claude:` are read as turns); pasted
text carries no times. The original file's SHA-256 is recorded as the first event, so anyone
holding the export can match it, along with the title of the conversation you chose.

What this proves is that the text is unchanged since sealing, not that it came from Claude or
ChatGPT. Limits: 30 MB for the zip and 80 MB of conversations after unzipping (the server is
small; split or paste a single conversation if yours is larger), 3 MB for pasted text, 10 seals
an hour per connection, files kept for at most 24 hours (less if the server restarts).

### Viewing the sealed file (nothing to install)

Every seal returns two links. **`view_url`** opens the sealed record in any browser
right away (integrity, signature and the full conversation); nobody needs `pip install`,
a clone or any other software. **`download_url`** saves the `.epi` file to keep.

A saved `.epi` can be checked later without installing anything by uploading it
at https://epilabs.org/verify — that is an explicit upload. The default seal path
does not upload the file. Browsers may download a `.epi` based on its MIME type;
rename it to `.html` (or use `epi view`) to render the embedded viewer. Installing
`epi-recorder` is optional and only needed for command-line checks (`epi verify`).

The view page is served sandboxed: its scripts run, but in an isolated origin with no
access to this server. Both links share one random token and stop working after 24
hours, when the server deletes its copy.

### Optional: name the person who sealed it

Claude and ChatGPT never tell this server who the user is, so by default a seal
carries a pseudonym. To put a verified person in the file, turn on sign-in. The
simplest free option is a GitHub OAuth app (about two minutes, no review):

1. GitHub → Settings → Developer settings → OAuth Apps → **New OAuth App**.
2. Homepage URL: your server URL. Authorization callback URL:
   `<EPI_MCP_PUBLIC_URL>/oauth/idp/callback`. Click **Register**, then
   **Generate a new client secret**.
3. Set these on the server:

| Variable | Value |
|---|---|
| `EPI_IDP_ISSUER` | `github` |
| `EPI_IDP_CLIENT_ID` / `EPI_IDP_CLIENT_SECRET` | from the OAuth app |

The approve page keeps its one-click button and adds "Sign in with GitHub". The
sealed file records the person's public GitHub username (checkable at
`github.com/<username>`); their email is added only if they tick the box.

Companies can use their own login instead: set `EPI_IDP_ISSUER` to any OpenID
Connect issuer (Google, Microsoft Entra, Okta, Auth0, Keycloak). `EPI_IDP_NAME`
changes the button label.

A signed-in person gets the same signing key every time they reconnect. The viewer
and `epi verify` show the name only when the file's integrity and signature check
out. What it proves: the sealing server saw that person sign in with that provider.
What it does not: who typed the conversation, or anything Claude or ChatGPT produced.
Anyone relying on it should pin the sealing server's signer (`epi keys trust`).

Treat the secret like a root key: whoever holds it can mint tokens and
sign as any caller. Rotating it invalidates all tokens and changes every
signer. Nothing is revocable before expiry except by rotating it. Do not
rely on `EPI_MCP_TOKEN` alone in production.
OIDC (`EPI_OIDC_*`) remains available for issuers with real user
identity when that integration arrives.
