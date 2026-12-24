"""The website has one address, https://epilabs.org.

The verify portal still answers API calls on its old host and serves a copy of
every page there. Search engines showed that copy, so on that host (and only
there) pages redirect and nothing else is indexed.
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from verify_portal import main  # noqa: E402

OLD = "https://epi-verify-portal.onrender.com"


def _client(base: str) -> TestClient:
    # Not as a context manager: no startup, no database, no background thread.
    return TestClient(main.app, base_url=base, follow_redirects=False)


@pytest.mark.parametrize(
    ("asked", "target"),
    [
        ("/", "/"),
        ("/index.html", "/"),
        ("/plans", "/plans"),
        ("/plans.html", "/plans"),
        ("/faq", "/faq/"),
        ("/faq/", "/faq/"),
        ("/faq/index.html", "/faq/"),
        ("/verify/", "/verify/"),
        ("/verify/?demo=approval", "/verify/?demo=approval"),
        ("/guides/eu-ai-act/", "/guides/eu-ai-act/"),
        ("/human-in-the-loop-test", "/human-in-the-loop-test"),
    ],
)
def test_pages_on_the_old_host_lead_to_the_website(asked: str, target: str) -> None:
    for method in ("GET", "HEAD"):
        res = _client(OLD).request(method, asked)
        assert res.status_code == 301, asked
        assert res.headers["location"] == f"https://epilabs.org{target}"


def test_every_page_in_the_sitemap_is_covered() -> None:
    pages = re.findall(r"<loc>https://epilabs\.org(/[^<]*)</loc>", (main.STATIC_DIR / "sitemap.xml").read_text(encoding="utf-8"))
    assert len(pages) >= 40
    assert sorted(main._website_pages().values()) == sorted(pages)


def test_what_programs_call_stays_and_is_not_indexed() -> None:
    client = _client(OLD)
    for path in ("/api/ping", "/health", "/.well-known/did.json", "/js/zenjin-epi.js"):
        res = client.get(path)
        assert res.status_code == 200, path
        assert res.headers["x-robots-tag"] == "noindex", path
    assert client.post("/plans").status_code != 301


def test_nobody_is_sent_to_another_website() -> None:
    for path in ("//evil.example/plans", "/%2F%2Fevil.example", "/evil.example", "/plans%0d%0aset-cookie:a=b"):
        location = _client(OLD).get(path).headers.get("location", "")
        assert not location.startswith(("//", "http")) or location.startswith("https://epilabs.org/"), (path, location)


@pytest.mark.parametrize("host", ["http://testserver", "https://portal.example.com", "https://somebody-elses.onrender.com"])
def test_portals_of_other_people_keep_their_pages(host: str) -> None:
    for path in ("/", "/verify/", "/plans.html"):
        res = _client(host).get(path)
        assert res.status_code == 200, (host, path)
        assert "x-robots-tag" not in res.headers
