"""The bar of epilabs.org in a real browser: its menus with a mouse, a keyboard and a
finger, and its right side for somebody who is signed in at cloud.epilabs.org or not.

Serves website/ statically and stubs ONLY the calls to the cloud (Playwright route
interception): the page, its JS and the nav logic are real. Browser-marked like the
other site tests.
"""

from __future__ import annotations

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytestmark = pytest.mark.browser

REPO = Path(__file__).resolve().parents[1]
PROBE = "https://cloud.epilabs.org/auth/session"
SIGN_OUT = "https://cloud.epilabs.org/auth/logout"


@pytest.fixture()
def site():
    handler = partial(SimpleHTTPRequestHandler, directory=str(REPO / "website"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            pytest.skip("no chromium available")
        yield b
        b.close()


def _stub_probe(pg, origin: str, body: str):
    def fulfill(route):
        route.fulfill(
            status=200,
            headers={
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Content-Type": "application/json",
            },
            body=body,
        )

    pg.route(PROBE, fulfill)


def _shown(pg) -> list[str]:
    """What the right side of the bar offers, from left to right."""
    return pg.eval_on_selector_all(
        ".z-nav__side > [data-when]", "all => all.filter(e => e.offsetParent).map(e => e.innerText.trim().split('\\n')[0])"
    )


def test_signed_out_it_offers_to_sign_in_and_to_try_it(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        with pg.expect_response(PROBE):
            pg.goto(site + "/")
        assert _shown(pg) == ["Sign in", "Start free trial"]
        assert pg.locator("#nav-auth").get_attribute("href").startswith("https://cloud.epilabs.org/")
    finally:
        pg.close()


def test_without_an_answer_from_the_cloud_it_still_says_sign_in(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        pg.route(PROBE, lambda route: route.abort())
        pg.goto(site + "/")
        pg.wait_for_timeout(500)
        assert _shown(pg) == ["Sign in", "Start free trial"]
    finally:
        pg.close()


def test_signed_in_it_leads_to_the_account_and_signs_out_from_here(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        _stub_probe(pg, site, '{"signed_in":true}')
        asked: list[str] = []

        def cloud(route):
            asked.append(route.request.method)
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": site, "Access-Control-Allow-Credentials": "true"})

        pg.route(SIGN_OUT, cloud)
        pg.goto(site + "/plans.html")
        pg.wait_for_selector("#nav-account", state="visible")
        assert _shown(pg) == ["Your account"]
        pg.click("#nav-account")
        links = pg.eval_on_selector_all("#nav-account-menu a", "all => all.map(a => a.href)")
        assert len(links) == 5 and all(link.startswith("https://cloud.epilabs.org/") for link in links)
        pg.click("#nav-account-menu >> text=Sign out")
        pg.wait_for_selector("#nav-said >> text=You are signed out")
        assert asked == ["POST"]
        assert _shown(pg) == ["Sign in", "Start free trial"]
        assert pg.url == site + "/plans.html"
    finally:
        pg.close()


def test_if_signing_out_fails_here_the_cloud_does_it_on_its_own_page(site, browser) -> None:
    """Never "signed out" while the session is still open."""
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        _stub_probe(pg, site, '{"signed_in":true}')
        pg.route(SIGN_OUT, lambda route: route.abort() if route.request.method == "POST" else route.fulfill(status=200, body="the cloud"))
        pg.goto(site + "/")
        pg.wait_for_selector("#nav-account", state="visible")
        pg.click("#nav-account")
        pg.click("#nav-account-menu >> text=Sign out")
        pg.wait_for_url(SIGN_OUT)
    finally:
        pg.close()


OPEN = "[...document.querySelectorAll('.z-nav__group > button')].filter(b => b.ariaExpanded === 'true').map(b => b.innerText.trim())"
VISIBLE = "id => getComputedStyle(document.getElementById(id)).visibility === 'visible'"


def test_the_menus_open_with_a_mouse_and_one_at_a_time(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        pg.goto(site + "/")
        assert pg.evaluate(OPEN) == []
        pg.hover("text=Products >> nth=0")
        pg.wait_for_function(VISIBLE, arg="nav-products")
        # Down into the menu, across the edge of the bar: it stays open.
        pg.hover("#nav-products >> text=EPI Cloud >> nth=0")
        pg.wait_for_timeout(400)
        assert pg.evaluate(OPEN) == ["Products"]
        pg.click('[aria-controls="nav-solutions"]')
        assert pg.evaluate(OPEN) == ["Solutions"], "a click right after it opened under the mouse keeps it open"
        pg.wait_for_timeout(600)
        pg.click('[aria-controls="nav-solutions"]')
        assert pg.evaluate(OPEN) == [], "a second click closes it"
        pg.click('[aria-controls="nav-resources"]')
        pg.mouse.click(640, 780)
        assert pg.evaluate(OPEN) == [], "a click on the page closes it"
    finally:
        pg.close()


def test_the_menus_work_without_a_mouse(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        pg.goto(site + "/")
        here = "(document.activeElement.innerText || '').trim().split('\\n')[0]"
        pg.focus('[aria-controls="nav-products"]')
        pg.keyboard.press("Tab")
        assert pg.evaluate(here) == "Solutions", "a closed menu is not in the way"
        pg.keyboard.press("Shift+Tab")
        pg.keyboard.press("Enter")
        assert pg.evaluate(OPEN) == ["Products"]
        pg.keyboard.press("Tab")
        assert pg.evaluate(here) == "EPI Approvals"
        pg.keyboard.press("Escape")
        assert pg.evaluate(OPEN) == [] and pg.evaluate(here) == "Products"
        pg.keyboard.press("ArrowDown")
        assert pg.evaluate(OPEN) == ["Products"] and pg.evaluate(here) == "EPI Approvals"
        for _ in range(7):  # six more links, then out of the menu
            pg.keyboard.press("Tab")
        assert pg.evaluate(here) == "Solutions" and pg.evaluate(OPEN) == []
    finally:
        pg.close()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (320, 568)])
def test_the_menu_on_a_phone(site, browser, width: int, height: int) -> None:
    ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    try:
        pg.goto(site + "/approvals.html")
        pg.get_by_role("button", name="Menu").tap()
        menu = pg.locator("#mmenu")
        # The part of the site you are in is open, and the two buttons are on the screen.
        assert menu.locator('[aria-current="page"]').inner_text().startswith("EPI Approvals")
        for name in ("Start free trial", "Sign in"):
            box = menu.get_by_text(name).bounding_box()
            assert box and box["y"] + box["height"] <= height, name
        assert pg.evaluate("document.querySelector('main').inert"), "what is behind cannot be reached"
        menu.locator("summary", has_text="Solutions").tap()
        menu.locator("a", has_text="Banks").scroll_into_view_if_needed()
        assert menu.locator("details[open]").count() == 1, "one group at a time"
        pg.keyboard.press("Escape")
        assert not menu.is_visible() and not pg.evaluate("document.querySelector('main').inert")
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        ctx.close()


@pytest.mark.parametrize(
    ("page", "before", "says"),
    [
        ("/plans.html", None, "/plans.html"),
        ("/plans.html", "https://www.google.com/", "/plans.html,www.google.com"),
        ("/approvals.html?utm_source=chatgpt.com", None, "/approvals.html,chatgpt.com"),
        ("/faq/?utm_source=a b<c>&x=1", "https://www.google.com/", "/faq/,abc"),
    ],
)
def test_the_trial_button_says_which_page_it_was_on(site, browser, page: str, before: str | None, says: str) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        asked: list[str] = []
        pg.route("https://cloud.epilabs.org/approvals**", lambda route: (asked.append(route.request.url), route.fulfill(status=200, body="ok")))
        pg.goto(site + page, **({"referer": before} if before else {}))
        assert pg.locator(".z-nav__cta").get_attribute("href") == "https://cloud.epilabs.org/approvals", "nothing before the click"
        assert pg.evaluate("[document.cookie, localStorage.length, sessionStorage.length]") == ["", 0, 0]
        pg.locator(".z-nav__cta").click()
        pg.wait_for_url("https://cloud.epilabs.org/approvals**")
        assert parse_qs(urlsplit(asked[0]).query) == {"from": [says]}
    finally:
        ctx.close()


def test_one_of_our_pages_before_the_trial_is_named_without_its_address(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        _stub_probe(pg, site, '{"signed_in":false}')
        pg.route("https://cloud.epilabs.org/approvals**", lambda route: route.fulfill(status=200, body="ok"))
        pg.goto(site + "/plans.html")
        pg.goto(site + "/guides/", referer=site + "/plans.html")
        pg.locator(".z-nav__cta").click()
        pg.wait_for_url("https://cloud.epilabs.org/approvals**")
        assert parse_qs(urlsplit(pg.url).query) == {"from": ["/guides/,/plans.html"]}
    finally:
        ctx.close()
