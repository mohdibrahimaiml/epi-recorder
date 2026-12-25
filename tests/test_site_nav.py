"""One header and one footer on every page: website/_nav.html and website/_footer.html,
applied by scripts/apply_nav.py."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"

# What a company needs to buy, then what is free.
TOP_LINKS = ["/approvals", "/use-cases", "/security", "/plans", "/records/", "/verify/"]
FREE_TOOLS = [
    "/records/",
    "/human-in-the-loop-test",
    "/guides/",
    "/decision-record/",
    "/how-it-works",
    "/trust",
    "/integrations",
    "/reviewers",
    "/docs/",
    "/blog/",
]
TRIAL = "https://cloud.epilabs.org/approvals"


def _pages() -> list[Path]:
    return [
        p
        for p in sorted(WEBSITE.rglob("*.html"))
        if p.name not in ("_nav.html", "_footer.html")
        and 'id="site-navbar"' in p.read_text(encoding="utf-8", errors="replace")
    ]


def _header(text: str) -> str:
    start = text.index('<header id="site-navbar"')
    return text[start : text.index("</div>", text.index('<div id="mmenu"', start))]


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
        assert end and "mailto:mohdibrahim@epilabs.org" in marked, page
        # Cloudflare leaves <head> alone, where the data for search engines is.
        for outside in (before.partition("</head>")[2], after):
            assert "@epilabs.org" not in outside, page


def test_the_nav_has_every_agreed_link_desktop_and_mobile() -> None:
    header = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    desktop, menu = header.split('<div id="mmenu"')
    for href in TOP_LINKS:
        assert f'<a href="{href}" class="z-nav__link"' in desktop, href
        assert f'<a href="{href}"' in menu, href
    for href in FREE_TOOLS:
        assert f'<a href="{href}" role="menuitem"' in desktop, href
        assert f'<a href="{href}"' in menu, href
    assert "github.com/mohdibrahimaiml/epi-recorder" in desktop
    assert 'id="nav-auth"' in desktop and 'id="mob-nav-auth"' in menu
    assert f'<a href="{TRIAL}"' in desktop and f'<a href="{TRIAL}"' in menu


def test_what_purchasing_and_it_look_for_is_one_click_away() -> None:
    footer = _footer((WEBSITE / "index.html").read_text(encoding="utf-8"))
    for href in ("/approvals", "/plans", "/security", "/it-guide", "/pilot", "/terms", "/privacy", "/refund", "/about"):
        assert f'<a href="{href}"' in footer, href


def test_the_current_page_is_marked() -> None:
    for rel, href, in_menu in [
        ("approvals.html", "/approvals", False),
        ("use-cases.html", "/use-cases", False),
        ("security.html", "/security", False),
        ("plans.html", "/plans", False),
        ("verify/index.html", "/verify/", False),
        ("reviewers.html", "/reviewers", True),
        ("integrations.html", "/integrations", True),
        ("blog/index.html", "/blog/", True),
    ]:
        header = _header((WEBSITE / rel).read_text(encoding="utf-8"))
        desktop, menu = header.split('<div id="mmenu"')
        kind = 'role="menuitem"' if in_menu else 'class="z-nav__link"'
        assert re.search(rf'<a href="{href}" {kind}[^>]* aria-current="page">', desktop), rel
        assert desktop.count('aria-current="page"') == 1, rel
        assert menu.count('aria-current="page"') == 1, rel
    # The logo leads home, so the homepage marks nothing.
    home = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    assert 'aria-current="page"' not in home
