# GitHub Actions shipped in this repo

**Product version:** 4.12.11.

Two kinds live here: composite actions under `.github/actions/`, used by path
(`owner/repo/.github/actions/<name>@ref`), and the repository-root `action.yml`,
which is the Marketplace action (`owner/repo@ref`). They check or pack **files**.
They do not certify EU AI Act conformity, SOC 2, or any other regime.

## `epi-evidence` (repository root, `action.yml`)

Records one signed `.epi` file per test through the `pytest --epi` plugin. It
installs `epi-recorder` from PyPI, not from the checkout: a root action never has
its own repository in the caller's workspace, so `pip install .` would install
the caller's project.

```yaml
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install -r requirements.txt   # pytest must already be installed
      - uses: mohdibrahimaiml/epi-recorder@v4.12.11
        with:
          epi-dir: './evidence'
          epi-on-pass: 'false'
          epi-version: '4.12.11'   # the default at this tag; keep it equal to the tag you pin
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: epi-evidence
          path: './evidence'
```

Inputs: `epi-version`, `epi-dir`, `epi-on-pass`, `pytest-args`. Outputs:
`evidence-dir`, `evidence-count`.

The step keeps pytest's own exit code, so a failing test still fails the job
after the evidence is written. The action uploads nothing itself — add the
`actions/upload-artifact` step above, with `if: always()`, if you want the files
kept after a failure. In the log the plugin lists each file it sealed, and
`epi verify` re-checks them offline afterwards.

## `verify-epi`

Verifies `.epi` files in a workflow with the same checks as `epi verify`: container/mimetype rules, per-file SHA-256, the step hash chain, step-sequence completeness, the manifest step count, and the Ed25519 signature. Source: `.github/actions/verify-epi/`.

```yaml
name: Verify sealed runs
on: [push]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: mohdibrahimaiml/epi-recorder/.github/actions/verify-epi@v4.12.11
        with:
          path: './epi-recordings'
          fail-on-tampered: true
          generate-summary: true
          # Optional: pin the sealer key(s) you trust. Without this the job
          # reports identity as UNCHECKED; integrity is still verified.
          trusted-keys-dir: './trusted-keys'
```

Inputs that exist today: `path`, `fail-on-tampered`, `fail-on-unsigned`, `trusted-keys-dir`, `python-version`, `generate-summary`. Outputs: `total`, `verified`, `tampered`, `unsigned` (counts) and `result` (`pass` or `fail`). Pin a release tag rather than `@main`, so the checks you rely on do not change under you.

A green job means those files still match their sealed hashes, their step chain and step count are intact, and (when signed) the signature verifies. It does not mean the agent captured every call, and it does not mean a reviewer trusts the sealer key unless `trusted-keys-dir` is set.

## `annex-iv-compliance` (EPI Enterprise)

The Annex IV compliance action is part of **EPI Enterprise** and is not in this
repository. `epi annex` is a paid command; the free CLI records, verifies and
views evidence without it. Licensed customers get the action from their private
distribution.

## After CI: independent check

Anyone with the file can re-check it without GitHub or your secrets:

```bash
pip install epi-recorder
epi verify path/to/file.epi
```

With `--policy strict`, an unpinned sealer FAILs (exit 1) and a record that is not proven complete WARNs (exit 2); only exit 0 is a pass. Default `epi verify` exits 0 on WARN. See [CLI.md](./CLI.md) and [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md#what-a-strict-pass-needs).
