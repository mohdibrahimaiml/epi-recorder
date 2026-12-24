"""The two-minute test on the website (/human-in-the-loop-test), in a real browser."""

from __future__ import annotations

import pytest

from tests.test_nav_signed_in import _stub_probe, browser, site  # noqa: F401

pytestmark = pytest.mark.browser


@pytest.mark.parametrize(("width", "height"), [(375, 553), (360, 640), (1280, 800)])
def test_a_whole_decision_with_both_buttons_is_on_the_screen(site, browser, width: int, height: int) -> None:  # noqa: F811
    """375 x 553 is what the smallest iPhone shows of a page."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
    pg = ctx.new_page()
    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        pg.goto(site + "/human-in-the-loop-test.html", wait_until="networkidle")
        pg.evaluate("document.fonts.ready.then(() => 0)")
        sent: list[str] = []
        pg.on("request", lambda request: sent.append(request.url))
        pg.locator("#m-begin").click()
        # The page glides to the decision. Measure when it stands still.
        pg.wait_for_function("() => { const last = window.lastY; window.lastY = scrollY; return last === scrollY; }", polling=150)
        places = set()
        for _ in range(12):
            question, stop, approve = (pg.locator(name).bounding_box() for name in ("#m-question", "#m-stop", "#m-approve"))
            menu = pg.locator("header").first.bounding_box()
            assert question["y"] >= menu["y"] + menu["height"]
            assert stop["y"] == approve["y"] and approve["y"] + approve["height"] <= height
            places.add(round(approve["y"]))
            pg.evaluate("document.getElementById('m-approve').click()")  # without the scrolling that Playwright does
        assert len(places) == 1, "the buttons moved between two decisions"
        assert pg.locator("#m-headline").inner_text().startswith("You caught 0 of ")
        assert sent == [], "the page says that nothing leaves the browser"
    finally:
        ctx.close()
