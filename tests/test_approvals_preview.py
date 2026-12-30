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


def test_nobody_is_pushed_to_say_yes(site, browser) -> None:  # noqa: F811
    """In the product both buttons look the same. The preview has to show it the same way."""
    look = "e => [getComputedStyle(e), e].map((s, i) => i ? [s.offsetWidth, s.offsetHeight]"
    look += " : [s.color, s.backgroundColor, s.border, s.font, s.textTransform, s.letterSpacing]).join('|')"
    for width in (390, 1280):
        ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        pg = ctx.new_page()
        try:
            _stub_probe(pg, site, '{"signed_in":false}')
            pg.goto(site + "/approvals-preview.html", wait_until="networkidle")
            for asked in ("refund-10482", "loan-ana"):
                pg.locator(f"[data-open='{asked}']").click()
                assert pg.locator("#apv-no").evaluate(look) == pg.locator("#apv-yes").evaluate(look)
                pg.locator(".apv-back").click()
        finally:
            ctx.close()


def test_the_preview_works_with_a_keyboard(site, browser) -> None:  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    pg = ctx.new_page()
    here = lambda: pg.evaluate("document.activeElement.id || document.activeElement.textContent")  # noqa: E731

    def press(selector: str) -> str:
        pg.locator(selector).focus()
        pg.keyboard.press("Enter")
        return here()

    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        pg.goto(site + "/approvals-preview.html", wait_until="networkidle")
        assert press("[data-open='loan-ana']") == "apv-question"
        assert press("#apv-yes") == "apv-yes", "the document is not open yet"
        assert press("#apv-doc") == "apv-doc"
        assert press("#apv-yes") == "apv-why"
        assert press("#apv-sign") == "1 waiting for you"
    finally:
        ctx.close()
