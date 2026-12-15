"""Addendum I small items: literal `%%` in cloud push text, and the
generated README copy's broken relative docs link.
"""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from epi_cli.main import app

runner = CliRunner()
REPO = Path(__file__).resolve().parents[1]


def test_cloud_push_help_shows_single_percent():
    result = runner.invoke(app, ["cloud", "push", "--help"])
    assert result.exit_code == 0, result.output
    assert "~N% of runs" in result.output
    assert "N%%" not in result.output


def test_website_readme_link_absolute_and_mirrors_follow():
    source = (REPO / "website" / "README.md").read_text(encoding="utf-8")
    assert "../docs/WEBSITE.md" not in source
    assert "https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/WEBSITE.md" in source
    for mirror in (
        REPO / "verify_portal" / "static" / "README.md",
        REPO / "epi-official" / "README.md",
        REPO / "site" / "README.md",
    ):
        if mirror.exists():
            text = mirror.read_text(encoding="utf-8")
            assert "../docs/WEBSITE.md" not in text, mirror
