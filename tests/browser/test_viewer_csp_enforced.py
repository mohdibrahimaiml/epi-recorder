"""The resealed sample's viewer CSP must actually take effect in a browser.

Regression for the pre-#421 BOM bug: a UTF-8 BOM after the envelope comment
pushed the CSP <meta> out of <head>, so browsers ignored connect-src 'none'.
Opening the .epi directly (the usual way) must block fetches and must not
persist anything to localStorage.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "website" / "assets" / "sample.epi"


def _with_page(config):  # type: ignore[no-untyped-def]
    playwright = pytest.importorskip("playwright.sync_api")
    headless = bool(config.getoption("--headless", default=True))
    manager = playwright.sync_playwright()
    started = manager.__enter__()
    try:
        try:
            browser = started.chromium.launch(headless=headless)
        except Exception as exc:  # pragma: no cover - depends on local browser install
            pytest.skip(f"Playwright Chromium is not installed or cannot launch: {exc}")
        return manager, browser, browser.new_page()
    except Exception:
        manager.__exit__(None, None, None)
        raise


def test_resealed_sample_csp_blocks_fetch_and_storage(tmp_path: Path, request):  # type: ignore[no-untyped-def]
    # Chromium downloads .epi by MIME type; open the same bytes as .html.
    html_copy = tmp_path / "sample.html"
    shutil.copyfile(SAMPLE, html_copy)

    manager, browser, page = _with_page(request.config)
    console_messages: list[str] = []
    page.on("console", lambda msg: console_messages.append(msg.text))
    try:
        page.goto(html_copy.as_uri(), wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        fetch_result = page.evaluate(
            """async () => {
              try {
                const r = await fetch('https://example.com/');
                return 'fetched:' + r.status;
              } catch (e) {
                return 'blocked:' + e.message;
              }
            }"""
        )
        storage_len = page.evaluate("localStorage.length")
    finally:
        browser.close()
        manager.__exit__(None, None, None)

    assert str(fetch_result).startswith("blocked:"), fetch_result
    assert storage_len == 0
