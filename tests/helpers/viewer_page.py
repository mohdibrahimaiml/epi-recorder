"""Helpers for tests that open a record's page in a real browser."""

from __future__ import annotations

import glob
import os
import tempfile
from pathlib import Path

import pytest


def launch_chromium(p):
    """Chromium as Playwright installed it, or a copy that is already on this machine.

    Skips when there is none, except where EPI_REQUIRE_BROWSER=1 says that a skip would hide a problem.
    """
    found = [os.environ.get("EPI_TEST_CHROMIUM"), None]
    found += glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")
    problem = None
    for exe in found:
        if exe is None and found[0]:
            continue
        try:
            return p.chromium.launch(args=["--no-sandbox"], **({"executable_path": exe} if exe else {}))
        except Exception as exc:  # not installed here
            problem = exc
    if os.environ.get("EPI_REQUIRE_BROWSER") == "1":
        raise RuntimeError(f"EPI_REQUIRE_BROWSER=1 but Chromium cannot launch: {problem}")
    pytest.skip("no chromium available")


def page_of_epi_view(epi_path) -> str:
    """The page that ``epi view`` and ``epi export-html`` make. It holds the whole file, so it can check it.

    The page inside a ``.epi`` cannot: whoever holds the file can edit that page too, so it says
    "not verified here" and gives no verdict.
    """
    from epi_cli.view import _create_decision_ops_viewer
    from epi_core.container import EPIContainer

    folder = Path(tempfile.mkdtemp())
    EPIContainer.unpack(Path(epi_path), folder)
    return _create_decision_ops_viewer(folder, Path(epi_path))
