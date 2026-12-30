"""The no-install interactive EPI Approvals preview (/approvals-preview)."""

from __future__ import annotations

import pytest

from tests.test_nav_signed_in import _stub_probe, browser, site  # noqa: F401

pytestmark = pytest.mark.browser


def test_approvals_preview_flow_runs_locally(site, browser) -> None:  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    pg = ctx.new_page()
    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        sent: list[str] = []
        pg.goto(site + "/approvals-preview.html", wait_until="networkidle")
        pg.on("request", lambda request: sent.append(request.url))

        assert "2 waiting for you" in pg.locator("#apv-root").inner_text()
        pg.locator("[data-open='refund-10482']").click()
        assert "The AI says" in pg.locator("#apv-root").inner_text()
        assert "From your system" in pg.locator("#apv-root").inner_text()

        # Cannot approve before opening the document.
        pg.locator("#apv-yes").click()
        assert "Open Parcel tracking first." in pg.locator("#apv-error").inner_text()

        # Open document, change 480 -> 160, confirm requires a written reason.
        pg.locator("#apv-doc").click()
        assert pg.locator("#apv-doc-status").inner_text() == "opened"
        pg.locator("#apv-field").fill("160")
        assert pg.locator("#apv-yes").inner_text() == "Change amount to $160 and refund"
        pg.locator("#apv-yes").click()
        pg.locator("#apv-sign").click()
        assert "Write why you changed the value." in pg.locator("#apv-error").inner_text()
        pg.locator("#apv-why").fill("Two of three items arrived")
        pg.locator("#apv-sign").click()

        # Second request: symmetric no (reason optional).
        pg.locator("[data-open='loan-ana']").click()
        pg.locator("#apv-no").click()
        pg.locator("#apv-sign").click()

        assert "Nothing is waiting for you" in pg.locator("#apv-empty-heading").inner_text()
        assert "Change amount to $160 and refund" in pg.locator("#apv-root").inner_text()
        assert "Don't decline" in pg.locator("#apv-root").inner_text()
        assert sent == [], "preview must not send anything off the browser"
    finally:
        ctx.close()
