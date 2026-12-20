"""One header on every page: website/_nav.html, applied by scripts/apply_nav.py."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"

TOP_LINKS = [
    "/",
    "/how-it-works",
    "/use-cases",
    "/verify/",
    "/trust",
    "/reviewers",
    "/blog/",
    "/plans",
]


def _pages() -> list[Path]:
    return [
        p
        for p in sorted(WEBSITE.rglob("*.html"))
        if p.name != "_nav.html"
        and 'id="site-navbar"' in p.read_text(encoding="utf-8", errors="replace")
    ]


def _header(text: str) -> str:
    start = text.index('<header id="site-navbar"')
    return text[start : text.index("</div>", text.index('<div id="mmenu"', start))]


def test_every_page_carries_the_shared_header() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "apply_nav.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_headers_are_identical_apart_from_the_current_page_mark() -> None:
    pages = _pages()
    assert len(pages) >= 30
    shapes = {
        re.sub(r' aria-current="page"', "", _header(p.read_text(encoding="utf-8")))
        for p in pages
    }
    assert len(shapes) == 1, f"{len(shapes)} different headers"


def test_the_nav_has_every_agreed_link_desktop_and_mobile() -> None:
    header = _header((WEBSITE / "index.html").read_text(encoding="utf-8"))
    desktop, menu = header.split('<div id="mmenu"')
    for href in TOP_LINKS:
        assert f'<a href="{href}" class="z-nav__link"' in desktop, href
        assert f'<a href="{href}"' in menu, href
    assert "github.com/mohdibrahimaiml/epi-recorder" in desktop
    assert 'id="nav-auth"' in desktop and 'id="mob-nav-auth"' in menu


def test_the_current_page_is_marked() -> None:
    for rel, href in [
        ("index.html", "/"),
        ("use-cases.html", "/use-cases"),
        ("verify/index.html", "/verify/"),
        ("reviewers.html", "/reviewers"),
        ("plans.html", "/plans"),
        ("blog/index.html", "/blog/"),
    ]:
        header = _header((WEBSITE / rel).read_text(encoding="utf-8"))
        assert f'<a href="{href}" class="z-nav__link" aria-current="page">' in header, rel
        assert header.count('aria-current="page"') == 2, rel  # desktop + mobile
