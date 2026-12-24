"""Every viewer page lets only its own scripts run.

The policy in the page names each script by its hash. Text from a file could then not
run as a script, even if a place that shows it forgot to clean it. That the browser
obeys is checked in tests/browser/test_viewer_hostile_file.py.
"""

from __future__ import annotations

import base64
import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from epi_cli.policy import _create_policy_editor_html
from epi_core.container import EPI_CONTAINER_FORMAT_ENVELOPE
from tests.browser.test_viewer_display_honesty import _extract_polyglot_viewer_html
from tests.helpers.artifacts import make_decision_epi


class _Scripts(HTMLParser):
    """The texts of the scripts a browser would run. Data blocks are not run."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []
        self.policy = ""
        self.handlers: list[str] = []
        self._inside = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and "type" not in values:
            self._inside = True
            self.texts.append("")
        if values.get("http-equiv") == "Content-Security-Policy":
            self.policy = values["content"]
        self.handlers += [name for name in values if name.startswith("on")]

    def handle_endtag(self, tag):
        self._inside = False

    def handle_data(self, data):
        if self._inside:
            self.texts[-1] += data


def _page(kind: str, folder: Path) -> str:
    path, _ = make_decision_epi(folder, container_format=EPI_CONTAINER_FORMAT_ENVELOPE)
    if kind == "the policy editor":
        return _create_policy_editor_html({"policy_id": "p", "rules": []}, folder / "policy.json")
    if kind == "inside the file":
        out = _extract_polyglot_viewer_html(path, folder / "inside.html")
    elif kind == "epi view":
        result = CliRunner().invoke(cli_app, ["view", str(path), "--extract", str(folder / "out")])
        assert result.exit_code == 0, result.output
        out = folder / "out" / "viewer.html"
    else:
        out = folder / "shared.html"
        result = CliRunner().invoke(cli_app, ["export-html", str(path), "--output", str(out)])
        assert result.exit_code == 0, result.output
    return out.read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", ["epi view", "inside the file", "epi export-html", "the policy editor"])
def test_only_our_own_scripts_may_run(kind: str, tmp_path: Path) -> None:
    page = _Scripts()
    page.feed(_page(kind, tmp_path))
    allowed = re.search(r"script-src ([^;]+);", page.policy).group(1).split()
    ours = [
        f"'sha256-{base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode()}'"
        for text in page.texts
    ]
    assert len(ours) == (4 if kind == "epi export-html" else 3)
    assert sorted(allowed) == sorted(ours)
    assert page.handlers == [], "a handler inside a tag would not run any more"
