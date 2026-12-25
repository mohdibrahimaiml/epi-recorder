"""epilabs.org nav: Dashboard when signed in at cloud.epilabs.org, else Sign In.

Serves website/ statically and stubs ONLY the cross-origin session probe
(Playwright route interception) — the page, its JS and the nav logic are real.
Browser-marked like the other site tests.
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


def test_nav_says_dashboard_when_signed_in(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        _stub_probe(pg, site, '{"signed_in":true}')
        pg.goto(site + "/")
        pg.wait_for_selector("#nav-auth >> text=Dashboard", timeout=15000)
        assert pg.locator("#nav-auth").first.inner_text() == "Dashboard"
        assert pg.locator("#mob-nav-auth").inner_text() == "Dashboard"
    finally:
        ctx.close()


def test_nav_keeps_sign_in_when_probe_unreachable(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.route(PROBE, lambda route: route.abort())
        pg.goto(site + "/")
        pg.wait_for_selector("#nav-auth", timeout=15000)
        # The aborted probe resolves via the safety net; the label stays.
        pg.wait_for_timeout(3200)
        assert pg.locator("#nav-auth").first.inner_text() == "Sign In"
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
