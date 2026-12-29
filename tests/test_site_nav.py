"""One header and one footer on every page: website/_nav.html and website/_footer.html,
applied by scripts/apply_nav.py."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"

TOP_LINKS = ["/security", "/plans", "/verify/"]
MENUS = {
    "nav-products": ["/approvals", "/cloud", "/records/", "/human-in-the-loop-test", "/ai-autonomy-calculator"],
    "nav-solutions": [
        "/fintech",
        "/banks",
        "/health-insurers",
        "/insurance/ai-vendor-decision-record/",
        "/ai-agents",
        "/use-cases",
        "/pilot",
        "/guides/eu-ai-act/",
        "/guides/rbi-ai-guidance/",
        "/guides/dora/",
    ],
    "nav-resources": [
        "/how-it-works",
        "/guides/",
        "/faq/",
        "/blog/",
        "/docs/",
        "/integrations",
        "/it-guide",
        "https://github.com/mohdibrahimaiml/epi-recorder",
        "/reviewers",
        "/decision-record/",
        "/trust",
        "/proof/",
    ],
}
TRIAL = "https://cloud.epilabs.org/approvals"


def _pages() -> list[Path]:
    return [
        p
        for p in sorted(WEBSITE.rglob("*.html"))
        if p.name not in ("_nav.html", "_footer.html")
        and 'id="site-navbar"' in p.read_text(encoding="utf-8", errors="replace")
    ]


def _header(text: str) -> str:
    return text[text.index('<header id="site-navbar"') : text.index("<!--/site-navbar-->")]


def _footer(text: str) -> str:
    return text[text.rindex("<footer") : text.rindex("</footer>")]


def test_every_page_carries_the_shared_header_and_footer() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "apply_nav.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_headers_and_footers_are_identical_apart_from_the_current_page_mark() -> None:
    pages = _pages()
    assert len(pages) >= 30
    headers = {
        re.sub(r' aria-current="page"', "", _header(p.read_text(encoding="utf-8")))
        for p in pages
    }
    assert len(headers) == 1, f"{len(headers)} different headers"
    footers = {_footer(p.read_text(encoding="utf-8")) for p in pages}
    assert len(footers) == 1, f"{len(footers)} different footers"


def test_our_email_address_stays_readable_for_search_engines_and_ai_assistants() -> None:
    """Cloudflare replaces an address with "[email protected]" and a link that is a
    404 for everything that is not a browser, except between these two marks."""
    for page in _pages():
        text = page.read_text(encoding="utf-8")
        before, _, rest = text.partition("<!--email_off-->")
        marked, end, after = rest.partition("<!--/email_off-->")
        assert end and "mailto:support@epilabs.org" in marked, page
        # Cloudflare leaves <head> alone, where the data for search engines is.
        for outside in (before.partition("</head>")[2], after):
            assert "@epilabs.org" not in outside, page


def test_the_nav_has_every_agreed_link_desktop_and_mobile() -> None:
    header = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    desktop, phone = header.split('<div id="mmenu"')
    for href in TOP_LINKS:
        assert f'<a href="{href}" class="z-nav__link"' in desktop, href
        assert f'<a href="{href}"' in phone, href
    for name, links in MENUS.items():
        menu = desktop.split(f'id="{name}"')[1].split('class="z-mega__strip"')[0]
        assert re.findall(r'<a href="([^"]+)"', menu) == links, name
        for href in links:
            assert f'<a href="{href}" class="z-mobile-menu__sub"' in phone, href
    assert 'id="nav-auth"' in desktop and 'id="mob-nav-auth"' in phone
    assert f'<a href="{TRIAL}"' in desktop and f'<a href="{TRIAL}"' in phone
    assert "From $0, or $300 a month" in desktop and "From $0, or $300 a month" in phone


def test_every_link_of_the_nav_leads_to_a_page() -> None:
    header = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    for href in set(re.findall(r'href="(/[^"#]*)', header)):
        name = href.strip("/")
        assert any((WEBSITE / f).is_file() for f in (f"{name}.html", f"{name}/index.html", "index.html" if not name else "-")), href


def test_a_menu_button_says_what_it_opens_and_that_it_is_closed() -> None:
    header = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    buttons = re.findall(r'<button[^>]*aria-controls="([^"]+)"[^>]*>', header)
    assert sorted(buttons) == sorted([*MENUS, "nav-account-menu", "mmenu"])
    for name in buttons:
        assert f'id="{name}"' in header, name
        assert re.search(rf'<button[^>]*aria-expanded="false"[^>]*aria-controls="{name}"', header), name


def test_what_purchasing_and_it_look_for_is_one_click_away() -> None:
    footer = _footer((WEBSITE / "index.html").read_text(encoding="utf-8"))
    for href in ("/approvals", "/plans", "/security", "/it-guide", "/pilot", "/terms", "/privacy", "/refund", "/about"):
        assert f'<a href="{href}"' in footer, href


def test_the_current_page_is_marked() -> None:
    for rel, href in [
        ("security.html", "/security"),
        ("plans.html", "/plans"),
        ("verify/index.html", "/verify/"),
        ("approvals.html", "/approvals"),
        ("cloud.html", "/cloud"),
        ("use-cases.html", "/use-cases"),
        ("reviewers.html", "/reviewers"),
        ("integrations.html", "/integrations"),
        ("blog/index.html", "/blog/"),
    ]:
        header = _header((WEBSITE / rel).read_text(encoding="utf-8"))
        desktop, phone = header.split('<div id="mmenu"')
        assert re.findall(r'<a href="([^"]+)"[^>]* aria-current="page">', desktop) == [href], rel
        assert re.findall(r'<a href="([^"]+)"[^>]* aria-current="page">', phone) == [href], rel
    # The logo leads home, so the homepage marks nothing.
    home = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    assert 'aria-current="page"' not in home
