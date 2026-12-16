"""WP-SUPPLY-1: the PyPI publish workflow must stay correct.

Publishing 4.6.2+ works only if .github/workflows/publish-pypi.yml:
  - runs on release: published,
  - uses the "pypi" environment with id-token: write (Trusted Publishing),
  - builds in a clean checkout of the release tag (not the merge commit),
  - refuses a tag/version mismatch (v4.6.2 tag must build 4.6.2 files),
  - uploads via pypa/gh-action-pypi-publish (no token; attestations on).
If any of that regresses, a GitHub release silently never reaches PyPI.

Deliberately stdlib-only (no pyyaml): this test also runs inside the
Windows-installer release gate, whose env lacks pyyaml — an import error
there once blocked the .exe. A tiny section reader is enough for this
machine-written file.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "publish-pypi.yml"
MCP_WORKFLOW = REPO / ".github" / "workflows" / "publish-mcp-pypi.yml"


def _text() -> str:
    assert WORKFLOW.is_file(), "publish-pypi.yml missing: releases would never reach PyPI"
    return WORKFLOW.read_text(encoding="utf-8", errors="ignore")


def _section(text: str, header: str) -> str:
    """Return the indented block under a top-level `header:` line."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == header)
    base = len(lines[start]) - len(lines[start].lstrip())
    out = []
    for line in lines[start + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= base:
            break
        out.append(line)
    return "\n".join(out)


def test_publish_workflow_exists_and_triggers_on_release():
    text = _text()
    on = _section(text, "on:")
    assert "release:" in on
    assert "published" in on


def test_publish_workflow_uses_trusted_publishing():
    text = _text()
    assert "environment: pypi" in text
    assert "id-token: write" in text


def test_publish_workflow_builds_tag_and_gates_version():
    text = _text()
    assert "github.event.release.tag_name" in text, "must check out the release tag"
    assert "pypa/gh-action-pypi-publish" in text, "must upload via Trusted Publishing action"
    assert "twine check" in text
    for token in ["tag_name", "pyproject", "exit 1"]:
        assert token in text, f"version/tag mismatch gate looks broken (missing {token!r})"


def _package_version() -> str:
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8", errors="ignore")
    for line in pyproject.splitlines():
        if line.startswith("version"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise AssertionError("pyproject.toml has no version")


def test_releasing_doc_exists():
    doc = REPO / "docs" / "RELEASING.md"
    assert doc.is_file(), "docs/RELEASING.md missing"
    text = doc.read_text(encoding="utf-8", errors="ignore")
    example_tag = f"v{_package_version()}"
    for token in ["publish-pypi", "Trusted Publishing", example_tag, "Manual Deploy"]:
        assert token in text, f"RELEASING.md missing {token!r}"


def _mcp_text() -> str:
    assert MCP_WORKFLOW.is_file(), (
        "publish-mcp-pypi.yml missing: epi-recorder-mcp would never reach PyPI, "
        "so the registry entry would point at a package nobody can install"
    )
    return MCP_WORKFLOW.read_text(encoding="utf-8", errors="ignore")


def test_mcp_workflow_is_standalone_and_dispatchable():
    """It must not wait on the recorder upload, which cannot run twice.

    PyPI refuses a filename it already has, so `needs: publish` made this
    package unpublishable for any tag whose recorder was already released —
    the exact case when bootstrapping it for 4.12.1.
    """
    text = _mcp_text()
    on = _section(text, "on:")
    assert "release:" in on and "published" in on
    assert "workflow_dispatch" in on, "must be runnable for an existing tag"
    needs = [l.strip() for l in text.splitlines() if l.strip().startswith("needs:")]
    # The registry job waits on this workflow's own jobs (the package upload and
    # the .mcpb bundle), never on the recorder's.
    assert needs in ([], ["needs: publish-mcp"], ["needs: [publish-mcp, bundle]"]), (
        "must not wait on the recorder upload"
    )
    if needs:
        assert "if: ${{ !cancelled()" in _section(text, "registry:"), (
            "a job with needs: is skipped when the upload fails (e.g. a re-run for a "
            "version already on PyPI)"
        )


def test_mcp_workflow_uses_trusted_publishing():
    text = _mcp_text()
    assert "environment: pypi-mcp" in text, "must match the PyPI pending publisher"
    assert "id-token: write" in text
    assert "pypa/gh-action-pypi-publish" in text
    assert "packages-dir: mcp_package/dist/" in text
    assert "twine check mcp_package/dist/*" in text
    for token in ["tag_name", "mcp_package/pyproject.toml", "exit 1"]:
        assert token in text, f"tag/version gate looks broken (missing {token!r})"


def test_mcp_bundle_wait_retries_the_final_pypi_check():
    """The 4.12.9 bundle job failed on a stale 404: its wait loop broke on
    a live JSON answer, then the single-shot final check hit PyPI's
    lagging per-version cache. The wait must poll the Simple index and
    retry the JSON check, never trust one shot after an upload."""
    text = _mcp_text()
    job = _section(text, "bundle:")
    assert "pypi.org/simple/epi-recorder/" in job
    assert "seq 1 12" in job, "final JSON check must retry, not fire once"


def test_mcp_workflow_manual_run_builds_the_dispatched_ref():
    """A manual run must not check out a release tag.

    The first release of this package predates any tag containing it, so a tag
    checkout fails with "Source mcp_package is not a directory" — which is what
    run 46752906525 did. The version gate, not the tag, is what protects a
    manual run.
    """
    text = _mcp_text()
    assert "inputs.ref" in text, "the dispatch input that names the ref is missing"
    assert "github.event.release.tag_name || inputs.ref" in text, (
        "checkout must fall back to the dispatched ref"
    )
    assert "server.json" in text, "the gate must compare the version server.json advertises"


def test_recorder_workflow_does_not_also_publish_the_mcp_package():
    """Two workflows uploading the same project on one release fail."""
    assert "mcp_package" not in _text(), (
        "publish-pypi.yml must not build epi-recorder-mcp: publish-mcp-pypi.yml "
        "owns it, and both running on a release upload the same files twice"
    )


def test_mcp_registry_entry_is_published_by_the_workflow():
    """The registry entry used to be published by hand and lagged releases, so
    download sites mirroring it showed old versions. The workflow publishes it
    after the PyPI upload, with GitHub OIDC (no stored secret)."""
    text = MCP_WORKFLOW.read_text(encoding="utf-8", errors="ignore")
    job = _section(text, "registry:")
    needs = next(line.strip() for line in job.splitlines() if line.strip().startswith("needs:"))
    assert "publish-mcp" in needs, "the registry checks the PyPI README, so it must run after the upload"
    assert "id-token: write" in job
    lines = [line.strip() for line in job.splitlines()]
    assert "REGISTRY: https://registry.modelcontextprotocol.io/v0.1" in lines, (
        "must publish to the Official MCP Registry"
    )
    assert "/auth/github-oidc" in job and "/publish" in job
    assert "&audience=https://registry.modelcontextprotocol.io\"" in job, (
        "the registry rejects any other OIDC audience with 401"
    )
    assert "pypi.org/pypi/epi-recorder-mcp/" in job, "must wait until PyPI serves the version"
    assert "secrets." not in job, "OIDC only: no stored registry token"
    assert '--data-binary @server.json' in job


def test_reseal_workflow_needs_a_time_stamp_and_never_pushes():
    path = REPO / ".github" / "workflows" / "reseal-samples.yml"
    text = path.read_text(encoding="utf-8", errors="ignore")
    assert "contents: read" in text and "contents: write" not in text
    assert "persist-credentials: false" in text
    assert "git push" not in text
    assert '.endswith(".tsr")' in text, "a sample sealed without a time stamp must fail the job"
    assert "python scripts/reseal_demo_epis.py" in text
    assert "changed=" in text, "a run with nothing to re-seal must pass, not fail"
