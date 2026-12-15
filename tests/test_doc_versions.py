"""Every product doc's version header names the version in pyproject.toml.

At each release about forty doc headers ("**Product version:** 4.12.5.") were
bumped by hand; a missed one stayed wrong until someone noticed. The release PR
bumps pyproject and runs ``python scripts/bump_doc_versions.py``; this test fails
when that step was skipped and names every file.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tool():
    spec = importlib.util.spec_from_file_location("bump_doc_versions", ROOT / "scripts" / "bump_doc_versions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_doc_version_headers_match_pyproject():
    tool = _tool()
    bad = tool.mismatches(tool.project_version())
    assert not bad, (
        "doc headers disagree with pyproject.toml; run `python scripts/bump_doc_versions.py`:\n"
        + "\n".join(bad)
    )


def test_the_check_sees_the_headers_it_should(tmp_path, monkeypatch):
    tool = _tool()
    found = [p.relative_to(ROOT).as_posix() for p in tool.doc_files() if tool.headers(p)]
    assert "docs/USER-GUIDE.md" in found
    assert "docs/CLI.md" in found
    assert "SUPPORT.md" in found
    assert len(found) >= 30, found


def test_bump_rewrites_only_headers(tmp_path, monkeypatch):
    tool = _tool()
    (tmp_path / "docs").mkdir()
    doc = tmp_path / "docs" / "X.md"
    doc.write_text(
        "# X reference (v4.1.0)\n\n**Product version:** 4.1.0. Map.\n\n"
        "Files sealed by 4.1.0 still verify.\n" + "\n" * 10 + "**Product version:** 4.1.0 in the body\n",
        encoding="utf-8",
    )
    banner = tmp_path / "docs" / "Y.md"
    banner.write_text("# Y\n\n**Legacy thing.** Product version 4.1.0. More text.\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "4.9.9"\n', encoding="utf-8")
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    assert tool.mismatches("4.9.9")
    tool.bump("4.9.9")
    text = doc.read_text(encoding="utf-8")
    assert text.startswith("# X reference (v4.9.9)\n\n**Product version:** 4.9.9. Map.")
    assert "Files sealed by 4.1.0 still verify." in text
    assert "**Product version:** 4.1.0 in the body" in text
    assert banner.read_text(encoding="utf-8") == "# Y\n\n**Legacy thing.** Product version 4.9.9. More text.\n"
    assert not tool.mismatches("4.9.9")
