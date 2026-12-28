"""Browser checks for the public site interactions fixed in the master list."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

from tests.test_verify_drop import browser, site  # noqa: E402,F401 - shared fixtures


def test_calculator_warns_inline_when_numbers_do_not_fit(site, browser) -> None:
    pg = browser.new_page()
    try:
        pg.goto(site + "/ai-autonomy-calculator.html", wait_until="domcontentloaded")
        assert pg.locator("#a-warn").is_hidden()
        pg.fill("#a-k", "300")
        pg.dispatch_event("#a-k", "input")
        warn = pg.locator("#a-warn").inner_text()
        assert "only 240 were checked" in warn, warn
        pg.fill("#a-k", "1")
        pg.fill("#a-c", "50")
        pg.dispatch_event("#a-c", "input")
        warn = pg.locator("#a-warn").inner_text()
        assert "only 20 were planted" in warn, warn
        pg.fill("#a-c", "18")
        pg.dispatch_event("#a-c", "input")
        assert pg.locator("#a-warn").is_hidden()
    finally:
        pg.close()


def test_human_test_result_buttons_fit_one_row_at_1280(site, browser) -> None:
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        pg.goto(site + "/human-in-the-loop-test.html", wait_until="domcontentloaded")
        pg.click("#m-begin")
        for _ in range(12):
            pg.click("#m-approve")
        tops = pg.evaluate(
            "Array.from(document.querySelectorAll('#m-result .ap-actions > *'))"
            ".map(el => Math.round(el.getBoundingClientRect().top))"
        )
        assert len(tops) == 3 and max(tops) - min(tops) <= 4, tops
    finally:
        pg.close()


def test_plans_is_short_on_a_phone_and_tables_scroll(site, browser) -> None:
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page()
    try:
        pg.goto(site + "/plans.html", wait_until="load")
        height = pg.evaluate("document.documentElement.scrollHeight")
        assert height < 8000, height
        assert pg.evaluate("document.documentElement.scrollWidth") <= 392
        assert pg.evaluate("Array.from(document.querySelectorAll('details.ap-fold')).every(d => !d.open)")
        assert pg.evaluate("Array.from(document.querySelectorAll('.ap-scroll td')).filter(td => getComputedStyle(td).display !== 'table-cell').length") == 0
    finally:
        ctx.close()
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        pg.goto(site + "/plans.html", wait_until="load")
        assert pg.evaluate("Array.from(document.querySelectorAll('details.ap-fold')).every(d => d.open)")
    finally:
        pg.close()


def test_theme_follows_system_and_shares_one_key(site, browser) -> None:
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="light")
    pg = ctx.new_page()
    try:
        pg.goto(site + "/plans.html", wait_until="domcontentloaded")
        assert pg.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
        assert pg.evaluate("localStorage.getItem('epi-theme')") is None
        pg.click("[data-theme-toggle]")
        assert pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
        assert pg.evaluate("localStorage.getItem('epi-theme')") == "dark"
    finally:
        ctx.close()
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="dark")
    pg = ctx.new_page()
    try:
        pg.goto(site + "/plans.html", wait_until="domcontentloaded")
        assert pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
    finally:
        ctx.close()


def test_status_page_has_separate_probes_history_and_incident_log(site, browser) -> None:
    pg = browser.new_page()
    try:
        pg.route("https://cloud.epilabs.org/**", lambda route: route.fulfill(status=200, content_type="application/json", body="{}"))
        pg.route("**/status-incidents.json", lambda route: route.fulfill(status=200, content_type="application/json", body='{"incidents": []}'))
        pg.goto(site + "/status.html", wait_until="load")
        pg.wait_for_function("() => document.querySelector('#dot-witness').classList.contains('up')", timeout=15000)
        assert pg.locator("#dot-api").evaluate("el => el.classList.contains('up')")
        assert pg.locator("#dot-auth").evaluate("el => el.classList.contains('up')")
        assert "No incidents reported" in pg.locator("#incident-log").inner_text()
        rows = pg.locator("#uptime-history .status-history-row")
        assert rows.count() == 3
        assert pg.locator("#uptime-history .status-bar").count() == 90
        stored = pg.evaluate("() => JSON.parse(localStorage.getItem('epi-status-history') || '{}')")
        assert all(len(stored.get(k, [])) == 1 for k in ("api", "auth", "witness")), stored
        assert any(t.strip() == "epi-mcp.onrender.com" for t in pg.locator("main code").all_inner_texts())
    finally:
        pg.close()
