"""Open the viewer in a real browser and read what a person would read.

One record has two kinds of page, and they may not say the same:

* the page inside the ``.epi``, shown by a double-click. It travels with the file, so it
  cannot check itself. It says INTEGRITY NOT VERIFIED HERE, for a good file and a bad one.
* the page ``epi export-html`` writes, like the one ``epi view`` opens. It carries the whole
  sealed file and checks it in the browser. It says INTEGRITY VERIFIED or INTEGRITY FAILED.
"""

from __future__ import annotations

import os
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page


def _no_browser(reason: str) -> NoReturn:
    """Skip, unless a browser is required: there a skip would read as a pass."""
    if os.environ.get("EPI_REQUIRE_BROWSER") == "1":
        raise RuntimeError(f"EPI_REQUIRE_BROWSER=1 but {reason}")
    pytest.skip(reason)


@contextmanager
def chromium() -> Iterator[Browser]:
    """The browser named in ``EPI_TEST_CHROMIUM``, or else the one Playwright installed."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        _no_browser(f"playwright is not installed: {exc}")
    named = os.environ.get("EPI_TEST_CHROMIUM") or None
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(executable_path=named, args=["--no-sandbox"])
        except Exception as exc:
            if named:
                raise  # asked for by name, so say why it does not start
            _no_browser(f"Chromium cannot launch: {exc}")
        try:
            yield browser
        finally:
            browser.close()


@contextmanager
def open_viewer(html: str, folder: Path) -> Iterator[Page]:
    """The page after its checks: it lifts its cover only when they are done."""
    path = folder / "page.html"
    path.write_bytes(html.encode("utf-8"))
    with chromium() as browser:
        page = browser.new_page()
        page.goto(path.as_uri())
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=20000)
        yield page


def page_in_file(epi: Path | str) -> str:
    """The page inside the ``.epi``."""
    with zipfile.ZipFile(epi) as archive:
        return archive.read("viewer.html").decode("utf-8")


def exported_page(epi: Path | str, folder: Path) -> str:
    """The page ``epi export-html`` writes for it."""
    out = folder / "exported.html"
    result = CliRunner().invoke(cli_app, ["export-html", str(epi), "--output", str(out)])
    assert result.exit_code == 0, result.output
    return out.read_text(encoding="utf-8")
