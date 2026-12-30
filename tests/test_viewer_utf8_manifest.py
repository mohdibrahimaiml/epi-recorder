"""The viewer must verify manifests whose text is not plain ASCII.

Bug: the viewer decoded manifest.json with a bare atob() (Latin-1), so any
non-ASCII character in signed metadata (an em dash in the goal) changed the
bytes it hashed and a valid signature was shown as INVALID.

Since 4.6.3 the page inside the file gives no verdict on the signature, so the
result is read from the page ``epi export-html`` writes, which does.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers.browser import exported_page, open_viewer, page_in_file

REPO = Path(__file__).resolve().parent.parent


def test_viewer_does_not_latin1_decode_the_manifest():
    src = (REPO / "web_viewer" / "app.js").read_text(encoding="utf-8")
    assert "atob(caseData.files['manifest.json'])" not in src
    assert "new TextDecoder('utf-8').decode(base64ToUint8Array(caseData.files['manifest.json']))" in src


def test_viewer_mirrors_match_canonical():
    canonical = (REPO / "web_viewer" / "app.js").read_bytes()
    for rel in ("site/viewer/app.js", "website/viewer/app.js",
                "epi-official/viewer/app.js", "verify_portal/static/viewer/app.js"):
        p = REPO / rel
        if p.exists():
            assert p.read_bytes() == canonical, rel


@pytest.mark.browser
@pytest.mark.parametrize("goal", ["plain ascii goal", "goal with an em dash — here", "Café ✓ 日本語"])
def test_browser_viewer_shows_valid_signature_for_non_ascii_goal(goal, monkeypatch, tmp_path):
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    from epi_mcp.records import seal_record

    r = seal_record(
        [{"kind": "user.message", "content": {"text": "héllo — ✓"}, "timestamp": "2026-10-05T10:00:00Z"}],
        goal=goal,
    )
    with open_viewer(exported_page(r["epi_path"], tmp_path), tmp_path) as page:
        text = page.inner_text("body")
    assert "SIGNATURE VALID" in text, text[:400]
    assert "SIGNATURE INVALID" not in text


def _notice(epi_path, tmp_path):
    with open_viewer(page_in_file(epi_path), tmp_path) as page:
        notice = page.query_selector("#evidence-notice")
        return notice.inner_text() if notice else None  # a clean file has none


@pytest.mark.browser
def test_viewer_shows_sealer_caveats_at_the_timeline(monkeypatch, tmp_path):
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    from epi_mcp.records import seal_record

    shaky = seal_record([
        {"kind": "user.message", "content": {"text": "a"}, "fidelity": "verbatim"},
        {"kind": "assistant.message", "content": {"text": "b"}, "fidelity": "summary"},
    ])
    text = _notice(shaky["epi_path"], tmp_path)
    assert text and "share one timestamp" in text and "summaries" in text

    clean = seal_record([
        {"kind": "user.message", "content": {"text": "a"}, "timestamp": "2026-10-05T10:00:00Z", "fidelity": "verbatim"},
        {"kind": "assistant.message", "content": {"text": "b"}, "timestamp": "2026-10-05T10:00:05Z", "fidelity": "verbatim"},
    ])
    assert _notice(clean["epi_path"], tmp_path) is None


def _tracked_html_js_files():
    """Source files only. The release gate runs the suite with TMPDIR inside the
    repo, and tests legitimately unpack frozen historical artifacts whose embedded
    viewers still carry the old code; those temp copies are not source."""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "ls-files", "*.html", "*.js"],
            cwd=REPO, capture_output=True, text=True, check=True,
        ).stdout
        return [REPO / line for line in out.splitlines() if line]
    except Exception:  # not a git checkout (e.g. an sdist): walk, skipping temp/build dirs
        skip = {"node_modules", "build", ".git", "dist", "__pycache__"}
        return [
            path for path in REPO.rglob("*")
            if path.suffix in {".html", ".js"}
            and not any(part in skip or part.startswith(".tmp") for part in path.parts)
        ]


def test_no_copy_of_the_viewer_latin1_manifest_decode_remains():
    """Static demos and hosted pages embed their own copy of the viewer code."""
    needle = "atob(caseData.files['manifest.json'])"
    offenders = []
    for path in _tracked_html_js_files():
        try:
            if needle in path.read_text(encoding="utf-8", errors="ignore"):
                offenders.append(str(path.relative_to(REPO)))
        except OSError:
            continue
    assert not offenders, offenders[:5]
