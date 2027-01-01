# Releasing epi-recorder

**4.13.5 status (1 Jan 2027): published.** Bug-fix release, the one version of
January 2027: every place that says a file is intact now makes the checks of
`epi verify` (#518); the MCP server works in Claude Desktop, keeps sealed files
in the user's folder (#516) and keeps every record when several are sealed at
once (#520); the viewer and the Decision Record have the 4.12.12 design again
(#517). It is a patch and not 4.14: no format, command or API changed. Tag
`v4.13.5` on `f9a0982f`, created by **Cut release** (not signed with the
maintainer key). `epi-recorder` 4.13.5 and `epi-recorder-mcp` 4.13.5 are on PyPI
through Trusted Publishing, both files of each package return 200 at their
provenance address, and the published `epi-recorder` files hold exactly what was
tested. The SBOM, `epi-recorder-mcp-4.13.5.mcpb` and the Windows installer
`epi-setup-4.13.5.exe` with `SHA256SUMS.txt` and the Sigstore bundles of both are
attached. The MCP Registry lists 4.13.5 as latest, with a bundle SHA-256 that
matches the release asset. The user journey passed against PyPI 4.13.5
(`install=pypi`) on Ubuntu, Windows and macOS. `epi-enterprise` 1.5.7 works with
it unchanged.

**4.13.4 status (30 Dec 2026): published.** Companion patch release to
`epi-enterprise` 1.5.6: proofs show the exact words on the button a person
pressed and keep company system facts separate from the AI's words (#508);
`typer` ceiling relaxed to `<0.31.0` (#511). Tag `v4.13.4` on `b3763981`;
`epi-recorder` 4.13.4 and `epi-recorder-mcp` 4.13.4 are on PyPI through Trusted
Publishing, and both files of each package return 200 at their provenance
address. The SBOM, `epi-recorder-mcp-4.13.4.mcpb` and the Windows installer
`epi-setup-4.13.4.exe` with `SHA256SUMS.txt` and the Sigstore bundles of both are
attached. The MCP Registry listed 4.13.4 as latest, with a bundle SHA-256 that
matches the release asset. The **User journey** workflow was not run for this
version.

**4.13.3 status (28 Dec 2026): published.** Bug-fix release:
`epi verify --require-pre-action-approval` fails when no approval is recorded
(affected 4.10.0 to 4.13.2), asking a person for approval is no longer reported
as an approval over a limit, and a reason never hides one; OpenAI
`client.chat.completions.stream()` works with `epi run` and legacy patching;
EPI Cloud command fixes. Tag `v4.13.3` on `71ed52e0`, created by **Cut release**
(not signed with the maintainer key); `epi-recorder` 4.13.3 and
`epi-recorder-mcp` 4.13.3 are on PyPI through Trusted Publishing, and both files
of each package return 200 at
`https://pypi.org/integrity/<package>/<version>/<file>/provenance`. The first
run of the MCP publish workflow failed its bundle smoke test because PyPI's
per-version JSON did not serve 4.13.3 yet; the re-run passed. The SBOM and
`epi-recorder-mcp-4.13.3.mcpb` are attached, and the MCP Registry lists 4.13.3
as latest with a bundle SHA-256 that matches the release asset. The user
journey passed against PyPI 4.13.3 (`install=pypi`) on Ubuntu, Windows and
macOS. The Windows installer `epi-setup-4.13.3.exe` is attached with
`SHA256SUMS.txt` and the Sigstore bundles of both; its SHA-256 matches
`SHA256SUMS.txt`. `epi-enterprise` 1.5.3 works with it unchanged.

**4.13.2 status (26 Dec 2026): published.** Security release:
bytes that belong to nothing signed no longer pass inside a signed file, and the
exported record and viewer have the design of the website. **Affected: 4.13.1
and older**, tried on eight versions from 3.0.0 on. Tag `v4.13.2` on `2d07c1b2`,
created by **Cut release** (not signed with the maintainer key); `epi-recorder`
4.13.2 (both provenance endpoints return 200) and `epi-recorder-mcp` 4.13.2 are
on PyPI through Trusted Publishing, and the published wheel holds exactly the
files that were tested: it accepts none of the 139 altered files of the test
and all 29 honest ones. The SBOM and `epi-recorder-mcp-4.13.2.mcpb` are
attached, and the MCP Registry lists 4.13.2 as latest with a bundle SHA-256 that
matches the release asset. The user journey passed against PyPI 4.13.2
(`install=pypi`) on Ubuntu, Windows and macOS; the first run, minutes after the
upload, got the old package list on Ubuntu, and that job passed when run again.
The Windows installer `epi-setup-4.13.2.exe` is attached with `SHA256SUMS.txt`
and the Sigstore bundles of both. `epi-enterprise` 1.5.3 works with it unchanged.

**4.13.1 status (25 Dec 2026): published.** Security release: a
field or a viewer that nobody signed no longer passes inside a signed file (#491),
and the key "EPI Labs Official" is revoked (#489). **Affected: 4.0.2 to 4.13.0**,
checked by running the attack against the published wheels. Tag `v4.13.1` on
`c67d6b19`, created by **Cut release** (not signed with the maintainer key);
`epi-recorder` 4.13.1 (both provenance endpoints return 200) and
`epi-recorder-mcp` 4.13.1 are on PyPI through Trusted Publishing, and the
published wheel holds exactly the files that were tested. The SBOM and
`epi-recorder-mcp-4.13.1.mcpb` are attached, and the MCP Registry lists 4.13.1
as latest with a bundle SHA-256 that matches the release asset. The user journey
passed against PyPI 4.13.1 (`install=pypi`) on Ubuntu, Windows and macOS; the
first run, a minute after the upload, got the old package list on two of them,
and the failed jobs passed when run again. The Windows installer
`epi-setup-4.13.1.exe` is attached with `SHA256SUMS.txt` and the Sigstore
bundles of both. `epi-enterprise` 1.5.2 works with it unchanged.

**4.13.0 status (24 Dec 2026): published.** Checks approvals signed on a phone
or laptop and what an AI did alone under a signed permission. Asking people for
their approval moves to EPI Approvals, in the licensed `epi-enterprise` 1.4,
which needs this version. Also a security release for the viewer page: text
inside a file can no longer change it, and it runs no script but its own.
**Affected: 4.0.0 to 4.12.13**, checked by opening the attack in the published
wheels. Tag `v4.13.0` on `98817fab`, created by **Cut release** (not signed with
the maintainer key); `epi-recorder` 4.13.0 and `epi-recorder-mcp` 4.13.0 are on
PyPI through Trusted Publishing (all four provenance endpoints return 200), and
the published wheel holds exactly the files that were tested. The SBOM and
`epi-recorder-mcp-4.13.0.mcpb` are attached, and the MCP Registry lists 4.13.0
as latest with a bundle SHA-256 that matches the release asset. The user journey
passed against PyPI 4.13.0 (`install=pypi`) on Ubuntu, Windows and macOS. The
Windows installer `epi-setup-4.13.0.exe` is attached with `SHA256SUMS.txt` and
the Sigstore bundles of both. `epi-enterprise` 1.4.0 and EPI Cloud followed the
same day, then the new website, because its trial buttons need both. A private
check that starts right after the upload can still get the old package list from
PyPI; run it again a few minutes later.

**4.12.13 status (24 Dec 2026): published.** Security release: an approval
counts only for the person who signed it and for the action they saw (#480).
**Affected: 4.10.0 to 4.12.12**, checked by running the attacks against every
one of these versions from PyPI. The first release notes said 4.12.8, because
the first version was looked up in a shallow clone, whose history starts later
than the code does. Look it up in the published wheels. Tag `v4.12.13` on
`83342549`, created by **Cut release** (not signed with the maintainer key);
`epi-recorder` 4.12.13 (both provenance endpoints return 200) and
`epi-recorder-mcp` 4.12.13 are on PyPI through Trusted Publishing. The SBOM and
`epi-recorder-mcp-4.12.13.mcpb` are attached, and the MCP Registry lists 4.12.13
as latest with a bundle SHA-256 that matches the release asset. The user journey
passed against PyPI 4.12.13 (`install=pypi`) on Ubuntu, Windows and macOS. The
Windows installer was still building when this was written; check the release
page for `epi-setup-4.12.13.exe`.

**4.12.12 status (23 Dec 2026): published.** Patch release: standard UUIDs
are no longer redacted as card or Aadhaar numbers (#478). Tag `v4.12.12` on
`c20a0d3f`, created by **Cut release** (not signed with the maintainer key);
`epi-recorder` 4.12.12 (both provenance endpoints return 200) and
`epi-recorder-mcp` 4.12.12 are on PyPI through Trusted Publishing. The SBOM
and `epi-recorder-mcp-4.12.12.mcpb` are attached, and the MCP Registry lists
4.12.12 as latest with a bundle SHA-256 that matches the release asset. The
user journey passed against PyPI 4.12.12 (`install=pypi`) on Ubuntu, Windows
and macOS. The Windows installer was still building when this was written;
check the release page for `epi-setup-4.12.12.exe`. The first
`publish-mcp-pypi.yml` run failed in the bundle job because PyPI did not list
the new recorder to that runner yet; re-running the failed job passed. Wait a
few minutes after the PyPI upload before starting it.

**4.12.11 status (23 Dec 2026): published.** Patch release:
bare 15/16-digit numbers are redacted as cards only when they pass the Luhn
check, so atomic-unit payment amounts survive. Also ships #466
(`epi keys trust --fingerprint` checked for every kind of key), #470 (typed
text shown literally), #460 (portal extra), #461 and #462 (MCP consent page
and connector-sealed records in the viewer). Tag `v4.12.11` on
`dffd88a2`, created by **Cut release** (not signed with the maintainer key);
`epi-recorder` 4.12.11 (both provenance endpoints return 200) and
`epi-recorder-mcp` 4.12.11 are on PyPI through Trusted Publishing. The MCP
Registry lists 4.12.11 as latest and its bundle SHA-256 matches the release
asset. Wait a few minutes after publishing before starting **User journey**
with `install=pypi`: a run started within a minute failed on macOS because
PyPI did not list the new version to that runner yet.

**4.12.10 status (17 Dec 2026): published.** Patch release: removes the
false 'No trusted timestamp' warning the MCP server showed on every seal
(#457; the sealed files were always timestamped), with regression tests that
seal through the MCP code path and assert the warning matches the file in all
three timestamp cases. Also #456 (the external API call example) and #454
(docs say 4.12.9 is published; the MCP bundle job no longer races PyPI's
cache). Tag `v4.12.10` on `2dab251f`, created by **Cut release** (not signed
with the maintainer key); `epi-recorder` 4.12.10
(`epi_recorder-4.12.10-py3-none-any.whl` and `epi_recorder-4.12.10.tar.gz`,
both provenance endpoints return 200) and `epi-recorder-mcp` 4.12.10 are on
PyPI through Trusted Publishing. The Windows installer
(`epi-setup-4.12.10.exe`), `SHA256SUMS.txt`, their Sigstore bundles, the SBOM
(`sbom.cdx.json`) and `epi-recorder-mcp-4.12.10.mcpb` are attached. The MCP
Registry lists 4.12.10 as latest with the PyPI package and the bundle (its
SHA-256 matches the release asset), the published bundle passed
`scripts/smoke_mcpb.py --seal` with no false timestamp warning, and the user
journey passed against PyPI 4.12.10 (`install=pypi`) on Ubuntu, Windows and
macOS. Plain `uvx epi-recorder-mcp` now resolves 4.12.10, so no `@latest`
docs change was needed.

**4.12.9 status (16 Dec 2026): published.** Ships the QA fixes merged after
the 4.12.8 tag (#431–#440), the doc pass (#442), #443–#451 and the
post-review fixes (#452). Security: duplicate-member archives are rejected
outright, MCP `output_path` is confined with ownership enforced for every
subject, and redaction covers hyphenated/field-named secrets with bounded
whole-value scanning. Behaviour: `epi verify` is offline by default
(`--online` opt-in), capture scope is declarable from `epi run`/`epi record`/
pytest/`EPI_CAPTURE_SCOPE`, and the demo passes `--policy strict` after
`epi keys trust default`. Tag `v4.12.9` on `9342766b`, created by
**Cut release** (not signed with the maintainer key); `epi-recorder` 4.12.9
(wheel and sdist, both provenance endpoints return 200) and
`epi-recorder-mcp` 4.12.9 are on PyPI through Trusted Publishing. The Windows
installer, `SHA256SUMS.txt`, their Sigstore bundles, the SBOM and
`epi-recorder-mcp-4.12.9.mcpb` are attached. The MCP Registry lists 4.12.9
with the PyPI package and the bundle (its SHA-256 matches the release
asset), and the published bundle passed `scripts/smoke_mcpb.py --seal`. The
user journey passed against PyPI 4.12.9 (`install=pypi`) on Ubuntu, Windows
and macOS.

**4.12.8 status (15 Dec 2026): published.** Security: `epi verify` trusts a
SCITT receipt only against a service key pinned locally (`epi scitt trust`)
and makes no SCITT network call, and a receipt for a pinned service signed
by the wrong key now FAILs (`SCITT_RECEIPT_INVALID`); the viewer's
Content-Security-Policy now applies when a `.epi` is opened directly; browser
signing keys are no longer stored in `localStorage`. Fixed: recordings whose
text contains U+2028/U+2029/U+0085 verify again (including files sealed by
older versions). Added: policy format 1.1 with a glossary,
`epi policy init --from RUN.epi`, rulebook fingerprints
(`epi verify --expect-policy`), `not_checked` rules and `epi policy test`.
Tag `v4.12.8` on `05dba6dc`, created by **Cut release** (not signed with the
maintainer key); `epi-recorder` 4.12.8 and `epi-recorder-mcp` 4.12.8 are on
PyPI through Trusted Publishing (both recorder files return provenance 200).
The Windows installer, `SHA256SUMS.txt`, their Sigstore bundles, the SBOM
and `epi-recorder-mcp-4.12.8.mcpb` are attached. The MCP Registry lists
4.12.8 as latest with the PyPI package and the bundle (its SHA-256 matches
the release asset), and the published bundle passed
`scripts/smoke_mcpb.py --seal`. The user journey passed against PyPI 4.12.8.

**4.12.7 status (11 Dec 2026): published.** One-click Claude Desktop install:
each release now carries an MCP Bundle (`epi-recorder-mcp-<version>.mcpb`).
Also: the viewer page no longer shows the record's ZIP bytes as text, `epi
verify` names the key that is actually in the file, and signing failures
caused by the archive size limits say so. Tag `v4.12.7` on `02193a60`,
created by **Cut release**; `epi-recorder` 4.12.7 and `epi-recorder-mcp`
4.12.7 are on PyPI through Trusted Publishing (both recorder files return
provenance 200). The Windows installer, `SHA256SUMS.txt`, their Sigstore
bundles, the SBOM and `epi-recorder-mcp-4.12.7.mcpb` are attached. This is
the first release whose **MCP Registry entry lists the bundle**: the registry
shows 4.12.7 as latest with the PyPI package and the `.mcpb` (its SHA-256
matches the release asset), and the published bundle passed
`scripts/smoke_mcpb.py --seal`. The website samples were re-sealed by
**Re-seal website samples** and carry RFC 3161 time stamps.

**4.12.6 status (9 Dec 2026): published.** Pre-release QA fixes: PAN
redaction, parallel runs that overwrote each other's files, stream records
left open on abandon, CLI rough edges, and the trust docs; MCP setup at the
top of the README. Tag `v4.12.6` on `f5186e13`, created by **Cut release**;
`epi-recorder` 4.12.6 and `epi-recorder-mcp` 4.12.6 are on PyPI through
Trusted Publishing (both recorder files return provenance 200). The Windows
installer, `SHA256SUMS.txt`, their Sigstore bundles and the SBOM are attached.
The website samples were re-sealed by **Re-seal website samples** and carry
RFC 3161 time stamps.

This is the first release whose **MCP Registry entry was published by the
workflow** (the `registry` job of `publish-mcp-pypi.yml`). Its first run
failed: the registry accepts only the OIDC audience
`https://registry.modelcontextprotocol.io`, not `mcp-registry`. With that
fixed, a manual run for `v4.12.6` published the entry (the PyPI step of that
run failed as a duplicate, as designed); the registry lists 4.12.6 as latest.

**4.12.5 status (5 Dec 2026): published.** Build-only fix: the Windows
installer's environment installs the `dev` extra, where `mcp` pulled
OpenTelemetry 1.46 and FastAPI's telemetry failed every auth-route test,
so the installer build for 4.12.4 attached no asset. `dev` now bounds it
like `test` does. No runtime or format change. Tag `v4.12.5` on
`676cefbd`; both `epi-recorder` 4.12.5 and `epi-recorder-mcp` 4.12.5 are on
PyPI through Trusted Publishing, the registry entry is republished at
4.12.5, and this time the Windows installer asset is attached.

**4.12.4 status (5 Dec 2026): published.** Non-blocking record() exit (durable
cloud outbox, 3 s timestamp budget) and the approval request-digest fix.
Tag `v4.12.4` on `b6fd923a`; both `epi-recorder` 4.12.4 and `epi-recorder-mcp`
4.12.4 are on PyPI through Trusted Publishing, and the registry entry is
republished at 4.12.4. **No Windows installer asset was published for it:**
the build failed on the OpenTelemetry drift that 4.12.5 fixes, so Windows
users should take the 4.12.5 installer.

**4.12.3 status (3 Dec 2026): published.** Witness export timestamps, the
streaming rewrite and the async witness/cloud-push fixes. Tag `v4.12.3` on
`b282ceef`; both `epi-recorder` 4.12.3 and `epi-recorder-mcp` 4.12.3 are on
PyPI through Trusted Publishing, and the registry entry is republished at 4.12.3.

**4.12.2 status (2 Dec 2026): published.** Patch release for the six recorder and
MCP defects found by independent review, plus the wrapper fixes. Tag `v4.12.2`
on `1c22f173`; both `epi-recorder` 4.12.2 and `epi-recorder-mcp` 4.12.2 are on
PyPI through Trusted Publishing, and the registry entry is republished at 4.12.2.

**4.12.1 status (1 Dec 2026): published.** Bug-fix patch for the real-user findings
(checkpoint import race, forged summary, strict WARN exit code, worker-thread
capture, identity defaults, capture-scope wording, stream finalization).

- Tag `v4.12.1` on `a8fb1646`; GitHub Release published, which started Trusted Publishing.
- PyPI wheel `epi_recorder-4.12.1-py3-none-any.whl`, 974,104 bytes, SHA-256
  `064eb2e2f1ffc99fb504ab31eb9be218315dd555fc63e341de93b775be0cebd2`; sdist
  `epi_recorder-4.12.1.tar.gz`, 1,598,537 bytes, SHA-256
  `b9113605cac25568cfd511cc905832ceced726401ca9e8f7b00463f6e47f55f6`.
- These are the hashes of the exact files uploaded by Trusted Publishing, not a
  local rebuild. J1-J4 acceptance journeys pass on the prepared wheel.

**4.12.0 status (30 Nov 2026): published.** Identity-based completeness audit, declared capture scope with the strict-policy gate active for new artifacts, instrumentation provenance and stable failure codes.

- Tag `v4.12.0` on `e258c287`; GitHub Release published, which started Trusted Publishing.
- PyPI wheel (`epi_recorder-4.12.0-py3-none-any.whl`, 966,800 bytes) and sdist
  (`epi_recorder-4.12.0.tar.gz`, 1,580,436 bytes); both provenance URLs return 200.
- `pip install epi-recorder==4.12.0` in a clean environment reports 4.12.0, ships
  `epi_core.operation_identity`, and seals new artifacts at `spec_version` 4.12.0.

- Tag `v4.12.0` on the release commit; GitHub Release published, which starts Trusted Publishing.

**4.11.2 status (26 Nov 2026): published.** Fixes the frozen Windows build: `epi demo` and
the `epi dev` verify/view steps re-entered the CLI through `sys.executable`, so `epi demo` failed
with "No such command '...demo_refund.py'" in the installer.

  - Tag `v4.11.2` on `9cbe69d8`; GitHub Release published.
  - PyPI wheel and sdist, with PEP 740 attestations; both provenance URLs return 200.
  - `sbom.cdx.json` (CycloneDX 1.6, 59 components).
  - `epi-setup-4.11.2.exe`, `SHA256SUMS.txt`, and Sigstore bundles
    (`epi-setup-4.11.2.exe.sigstore.json`, `SHA256SUMS.txt.sigstore.json`).
  - Not Authenticode-signed: SignPath Foundation approval is still pending, so Windows
    SmartScreen still shows "unknown publisher".

The first installer run for this tag attached no bundles: the attach step globbed `*.sigstore`
while the action writes `*.sigstore.json`. Fixed in #335, which also fails the job when no
bundle is produced; the installer workflow was then re-run for `v4.11.2`.

**4.11.1 status (26 Nov 2026): published.** Tag `v4.11.1`, GitHub Release, and the PyPI upload
with PEP 740 attestations. No Windows installer asset was published for it.

**4.11.0 status (23 Nov 2026): published.** The **Cut release** workflow
created tag `v4.11.0` on commit `6cbd13c9` and the GitHub Release (notes from
CHANGELOG.md); **Publish to PyPI (Trusted Publishing)** was then run for that
tag and uploaded the wheel and sdist. Both provenance endpoints return HTTP
200 (PEP 740 attestations), and a clean `pip install epi-recorder` installs
4.11.0. The tag is **not signed** with the maintainer SSH key (the session that
cut it had no access to it); sign future tags locally if that matters for a
reviewer. SBOM and the Windows installer were run for the tag afterwards.

**4.10.0 status (12 Nov 2026): published.** Tag `v4.10.0` is signed with the
maintainer SSH key on commit `6aad0929`; the GitHub Release triggered
`.github/workflows/publish-pypi.yml`, which uploaded the wheel and sdist with
PEP 740 attestations. The public tool is Apache-2.0 from this release; 4.9.0
and earlier remain MIT. `pip install epi-recorder==4.10.0` serves it. Verify
the tag locally with a configured `gpg.ssh.allowedSignersFile`; without one,
`git tag -v` reports that the file is missing even though the tag is signed.

**4.9.0 status (1 Nov 2026): cut, tagged `v4.9.0`, and uploaded through Trusted
Publishing** — the same path as 4.8.0, so both files carry PEP 740 attestations.
The tag is signed by the maintainer (`git tag -v v4.9.0`). It adds
`epi oversight report` (period-shaped: outcomes, models, approvals, delivery
gaps), the witness log in the browser verifier, one offer at one price on the
site, and an oversight total that leaves out files which are not the version the
customer's log recorded.

**4.8.0 status (30 Oct 2026): published through Trusted Publishing**, with
**PEP 740 attestations** on both files (provenance endpoints return HTTP 200).
The tag `v4.8.0` is signed with the maintainer's SSH key
(`git tag -v v4.8.0` against `gpg.ssh.allowedSignersFile`). It restores the
tool-call decision to the sealed record - 4.7.0 does not - and fixes the
browser verifier that called every approved file tampered.

**4.7.0 status (28 Oct 2026): published through Trusted Publishing**, with
**PEP 740 attestations** on both files (the wheel and the sdist provenance
endpoints return HTTP 200). It is the first release that shipped through this
workflow. **4.6.3** is still on PyPI and has **no PEP 740 attestations** (its
provenance endpoint returns HTTP 404): it was uploaded with the project API token
after the 4.6.2 `invalid-publisher` failure. Do not treat 4.6.3 as an attested
release. The one-time publisher setup below is the reason this worked — do not
undo it.

## One-time setup (founder, ~3 minutes)

1. Log in to pypi.org → **Your projects** → `epi-recorder` → **Manage** →
   **Publishing** → **Add a new publisher (GitHub)**.
2. Enter exactly:
   - Owner: `mohdibrahimaiml`
   - Repository: `epi-recorder`
   - Workflow name: `publish-pypi.yml`
   - Environment name: `pypi`
3. Click **Add**.
4. Go to **Account settings → API tokens** and **delete every token**
   for this project (Trusted Publishing replaces them).

### One-time setup for the MCP package (founder, ~2 minutes)

`server.json` publishes `io.github.mohdibrahimaiml/epi-recorder-mcp`, and its
`packages[].identifier` is the PyPI project `epi-recorder-mcp`. That project is
a thin distribution in `mcp_package/` with no code of its own: it depends on
`epi-recorder[mcp]` and exposes one executable, `epi-recorder-mcp`. It exists
because the registry starts a PyPI server by running an executable named after
the package, and `epi-recorder` ships `epi`, `epi-register`, `epi-mcp` and
`epi-mcp-http` — so `uvx epi-recorder` fails with "An executable named
`epi-recorder` is not provided by package `epi-recorder`".

1. Log in to pypi.org → **Publishing** → **Add a pending publisher (GitHub)**,
   project name `epi-recorder-mcp` (the project does not exist yet; the first
   successful run creates it).
2. Enter exactly: Owner `mohdibrahimaiml`, Repository `epi-recorder`,
   Workflow name `publish-mcp-pypi.yml`, Environment name `pypi-mcp`.
3. Nothing else. No token: `.github/workflows/publish-mcp-pypi.yml` uses
   Trusted Publishing like the main workflow, and refuses to run when
   `mcp_package/pyproject.toml`, `pyproject.toml` and the release tag disagree.

It is a separate workflow, not a job in `publish-pypi.yml`, for one specific
reason: PyPI refuses a filename it already has, so a job gated with
`needs: publish` is skipped whenever the recorder upload fails — and it always
fails for a tag whose recorder is already on PyPI. That is the bootstrapping
case, so the workflow can also be dispatched on its own:

```bash
gh workflow run publish-mcp-pypi.yml --field ref=main
```

A manual run builds the ref you name, not a release tag. The first release of
this package predates any tag that contains it, so a tag checkout would fail
with "Source `mcp_package` is not a directory" (run 46752906525 did). What
protects a manual run is the version gate: `mcp_package/pyproject.toml`,
`pyproject.toml` and `server.json` must all agree, and PyPI refuses a duplicate
upload. A `release: published` event still builds the tag and additionally
requires the tag to equal the built version.

Every release after the first publishes both projects automatically, because
both workflows trigger on `release: published`.

The 20 Oct 2026 GitHub Release `v4.6.2` built the wheel and passed
`twine check`, then failed upload with `invalid-publisher` (OIDC token valid,
no matching publisher on PyPI). Those four fields now exist — 4.7.0 published
with attestations on 28 Oct 2026 — so a failure here again means the publisher
was changed or removed on pypi.org. Do not use the token path again for future
releases: 4.6.3 was uploaded by token only because the publisher was still
unconfigured, and that is why it has no attestations.

**The published 4.6.2 wheel has no PEP 740 attestations.** Its PyPI
provenance endpoint returns HTTP 404
(`https://pypi.org/integrity/epi-recorder/4.6.2/epi_recorder-4.6.2-py3-none-any.whl/provenance`),
because that upload did not come from this Trusted Publishing workflow. The
exact upload path was not recorded. Treat 4.6.2 and 4.6.3 as unattested.
4.7.0 is the first release published through the workflow above and it shows
**Attestations** on PyPI.

## Every release (example: v4.7.0)

**Batch, then cut once.** A release is a gate run, a tag, two PyPI uploads and
an installer build; cutting one per fix means paying all of that repeatedly and
publishing half-tested intermediate versions. Accumulate fixes on `main` and
release when the batch is ready.

**At most one new version a month.** From 1 January 2027 this is a promise in
[SECURITY.md](../SECURITY.md) and in the
[patch policy](./trust/VULNERABILITY-MANAGEMENT.md). In between, cut a version
only for a security fix, with nothing else in it. 4.13 gets security fixes until
31 December 2027, also after 4.14 is out. **Cut release** runs only on `main`
today, so before 4.14 is cut it must learn to cut 4.13.x from its own branch.

**Tag only when the full check set is green on the release commit,** including
`Installer environment (dev extra)`. That job exists because the release gate
uses the `test` extra while the Windows installer builds in the `dev` extra; a
bound present in only one of them shipped 4.12.4 to PyPI with no installer, and
4.12.5 existed only to produce that asset. The job installs `.[dev]` and runs
the FastAPI-facing tests, so a drift shows up on the PR, not after the tag.
`tests/test_dependency_pins.py` keeps the two extras' OpenTelemetry bounds
identical.

1. Make sure `main` is green and `CHANGELOG.md` has the version section dated.
   If any shipped sample was rebuilt, re-seal it at the current spec, then run
   these two, in order:

   ```bash
   python scripts/refresh_verify_pins.py          # the three key fingerprints /verify prints
   python scripts/sync_website.py                 # copy website/ to site/, epi-official/, verify_portal/
   ```

   **The release PR re-seals the samples in CI.** Bumping `pyproject.toml`
   starts **Re-seal website samples**, which re-seals every stale sample with
   a real RFC 3161 time stamp, refreshes the pins and mirrors, fails if any
   re-sealed sample has no time stamp, and uploads a patch. Apply it to the
   release branch (`gh run download <run-id> -n resealed-samples && git apply
   --binary resealed-samples.patch`). Re-sealing on a machine that cannot
   reach freetsa.org and timestamp.digicert.com ships samples that show
   "Timestamp: none".

   The demo generator mints fresh keys on every run — it needs the private
   halves to sign — so `/verify` shows stale fingerprints unless the pins are
   refreshed from the shipped `.pub` files. Never hand-edit those numbers.
   `tests/test_verify_demo_commands.py` fails on drift, so a missed step is
   caught before tagging.

   The example of a shared link (`website/t/acme-demo/`) holds files of a real
   approvals server, so it is never re-sealed here. When the format or the
   viewer in a file changed, make it again with `scripts/link_example.py` of
   the private repository, then `python scripts/build_link_example.py`.
   `tests/test_link_example.py` checks every file with the free checker and in
   a browser.
2. **The release PR** bumps the version in `pyproject.toml`,
   `mcp_package/pyproject.toml` (its own version and the `epi-recorder[mcp]`
   floor), `server.json` (both `version` fields) and the Claude Desktop bundle
   (`mcp_package/bundle/manifest.json`, and in `mcp_package/bundle/pyproject.toml`
   the version and the exact `epi-recorder[mcp]==` pin).
   `tests/test_mcp_registry_manifest.py` fails if any of them disagree. It also
   renames `## [Unreleased]` in
   `CHANGELOG.md` to the dated version, and runs
   `python scripts/bump_doc_versions.py`, which sets the "Product version" header
   of every doc (about forty) to the new version. `tests/test_doc_versions.py`
   fails if that step was skipped. Do not hand-edit those headers.
3. **Run the user journey on the release PR**: **Actions → User journey → Run
   workflow**, *What to install* = `checkout`, on that branch. It installs the
   branch into a fresh environment on Linux, Windows and macOS and uses it the
   way a person does (README path, reviewer, tampering, secrets, CI,
   integrations). Every check must pass on all three. Locally:
   `python scripts/user_journey/run.py --source .`.
4. **Version-bump PRs merge only when you are about to publish.** The site
   deploys on merge, so a merged bump advertises the release immediately —
   do not merge a website version bump days before the release, or the
   banner will claim a version that isn't out yet.
5. GitHub → **Releases** → **Draft a new release**.
6. Tag: **`v4.7.0`** (must match `pyproject.toml`; the workflow refuses a
   mismatch), target: `main`. **Sign the tag** (`git tag -s v4.7.0 -m "…"`;
   verify with `git tag -v`). This is convention, not a gate — no workflow
   checks the signature yet, so the releaser owns it. Unsigned tags are a
   supply-chain gap.
7. Paste the CHANGELOG section for the version into the release notes.
8. Click **Publish release**.
9. Watch **Actions → Publish to PyPI (Trusted Publishing)** turn green.
   It builds from a clean checkout of the tag, runs `twine check`, and
   uploads with signed build attestations (PEP 740, on by default).
10. Confirm on pypi.org that the version shows **Attestations** on its files.
11. Watch **Actions → SBOM** turn green: `sbom.cdx.json` (CycloneDX, resolved
   environment) attaches to the same GitHub release automatically.
12. Watch **Build Windows Installer** turn green: the `.exe`, `SHA256SUMS.txt`,
    and free Sigstore bundles (`.sigstore.json`) attach to the release. A reviewer
    checks them with:

```bash
sha256sum -c SHA256SUMS.txt
pip install sigstore
# The identity names the workflow file and the ref that built the artifact.
# A release built by a tag push carries refs/tags/vX.Y.Z; one built by a manual
# workflow_dispatch carries refs/heads/main. sigstore 4.x matches --cert-identity
# exactly, so use the ref that actually built the file you are checking.
sigstore verify identity epi-setup-4.11.2.exe \
  --bundle epi-setup-4.11.2.exe.sigstore.json \
  --cert-identity "https://github.com/mohdibrahimaiml/epi-recorder/.github/workflows/build-windows-installer.yml@refs/heads/main" \
  --cert-oidc-issuer https://token.actions.githubusercontent.com
```

This proves the bytes came from this repo's CI (transparency log), not from
an impostor site. It is not Windows SmartScreen reputation — first-time
downloads may still show a SmartScreen prompt until reputation builds. Say
that honestly if a customer asks.

### Publish the MCP registry entry (after the PyPI upload)

`server.json` is checked on every release by
`tests/test_mcp_registry_manifest.py` and **published by the `registry` job of
`publish-mcp-pypi.yml`**: it waits until PyPI serves the version (the registry
verifies ownership by reading that version's PyPI README), signs in with the
workflow's GitHub OIDC token (no stored secret), posts `server.json`, and fails
unless the registry then lists that version as latest. Re-running the workflow
for a version already on PyPI republishes only the entry.

Before that, the `bundle` job builds the Claude Desktop bundle
(`epi-recorder-mcp-<version>.mcpb`) from `mcp_package/bundle/` **at the tag
`v<version>`**, whatever ref the run was started on. It validates and packs it
with the official `@anthropic-ai/mcpb` CLI, waits until PyPI serves
`epi-recorder` at that version, starts the bundle with the command Claude
Desktop uses and seals a test record (`scripts/smoke_mcpb.py`), attaches it to
the GitHub release, and checks the public download URL serves the same bytes.
The `registry` job then adds it to the entry as an `mcpb` package with that
SHA-256. So run this workflow after the tag and the GitHub release exist and
after **Publish to PyPI** has uploaded `epi-recorder`; the job waits up to ten
minutes for each.

- A bundle already attached to the release is reused, never rebuilt: packing
  is not byte-for-byte reproducible and the registry pins the first hash.
  To replace a bad one, delete the asset from the release before re-running,
  and only while the registry does not list that version yet.
- If the `bundle` job fails, the `registry` job does not run: a registry
  version cannot be published twice, so an entry published without the bundle
  could never gain it. Fix the cause and re-run the workflow.
- A tag without `mcp_package/bundle/` (anything before 4.12.7) skips the
  bundle, and the entry lists PyPI only.

If that job fails, publish by hand:

```bash
mcp-publisher validate          # schema, field limits, against the live registry
mcp-publisher login github      # device flow, as the account that owns io.github.mohdibrahimaiml
mcp-publisher publish           # reads ./server.json
```

If `validate` passes and `publish` fails on ownership, the `mcp-name:` marker in
`mcp_package/README.md` did not reach PyPI — the README is the PyPI long
description. Re-publish the package; do not edit the registry entry. Confirm
the listing afterwards:

```bash
curl -s "https://registry.modelcontextprotocol.io/v0/servers?search=epi-recorder-mcp"
```

### Without the GitHub Release page

Either run **Actions → Cut release** with the version (it tags `main` and
creates the GitHub Release from the CHANGELOG section), or push the tag
yourself (`git push origin vX.Y.Z`). Then start **Actions → Publish to PyPI
(Trusted Publishing) → Run workflow** with that tag. A release made by Cut
release does not start other workflows (GitHub's rule for `GITHUB_TOKEN`), so
also run SBOM and Build Windows Installer with the tag. It is the same build,
the same tag/version check and the same Trusted Publishing upload with
attestations. The tag push also runs SBOM and Build Windows Installer, which
create the GitHub Release page and attach their files.

## After the upload lands (same day)

The release *state* lives in the copy, not just the number: four files say
"prepared; publish pending" until the upload exists. Flip all of them in one PR
once PyPI shows the version and its attestations.

1. `website/index.html` — change `v4.11.0 · PyPI publish pending` to
   `v4.11.0 on PyPI`. `tests/test_website_claims.py` accepts exactly one of the
   two strings, so a half-done flip fails the gate rather than shipping.
2. `README.md` — "Current release: **v4.11.0** (prepared; PyPI publish pending)"
   becomes "(published)".
3. `docs/KNOWN_LIMITATIONS.md` — "Current release line: **4.11.0**, published on
   PyPI: **4.10.0** … upload is pending" becomes published-on-PyPI 4.11.0 with
   the pending sentence removed.
4. `docs/RELEASING.md` — add the new `**4.11.0 status (date): published.**`
   block, with the tag signature and the attestation check.
5. `python scripts/sync_website.py` so `site/`, `epi-official/` and
   `verify_portal/static/` carry the same bytes.
6. **Run the user journey against PyPI**: **Actions → User journey → Run
   workflow**, *What to install* = `pypi`, *Version* = the new version. This is
   what a new user gets from `pip install epi-recorder`; it fails if PyPI serves
   any other version. Then re-run the enterprise user journey: it installs the
   newest epi-recorder from PyPI with epi-enterprise, so a public change that
   breaks paying customers shows up the same day.

Leaving step 1 undone is the failure this list exists to prevent: the site would
advertise a version that pip cannot install.

## Windows installer

Pushing the `v*` tag also triggers **Build Windows Installer**, which
attaches `epi-setup-<version>.exe` **plus `SHA256SUMS.txt`** to the same
GitHub release. No extra step.

Not yet configured: **Authenticode code signing** for the `.exe` (needs a
purchased certificate). Until then, `SHA256SUMS.txt` proves *which bytes*
shipped, not *who* built them — the PyPI attestations cover the Python
distribution; the exe relies on tag signature + CI transparency. Do not claim
otherwise to a customer.

## Hosted MCP server (epi-mcp.onrender.com)

The Render service that serves epi-mcp.onrender.com redeploys automatically
from `main`, so every merge to `main` reaches Claude connector users within
minutes — before any release. After a merge that touches `epi_mcp/` or
`epi_core/`, the owner seals one test record from Claude to confirm (no false
'No trusted timestamp' warning, and the version in the sealed manifest
matches). Only if auto-deploy is ever turned off: Manual Deploy → Deploy
latest commit on that service.

## After a backend change ships in the release

If the release changes the verify portal (legacy Render share API):
Render → **epi-verify** → **Manual Deploy** → **Deploy latest commit**.

## Never

- `twine upload` from a laptop, tag pushes by hand, or pasting tokens in chat.
- Editing this file and the workflow in different PRs: they must agree
  (`tests/test_publish_workflow.py` enforces the workflow side).
