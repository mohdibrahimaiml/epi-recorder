"""The site sells one product, at one price, without the earlier offers and overclaims."""

from __future__ import annotations

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[1]
SITE = REPO / "website"
PRICE = "$5,000"
ENTERPRISE = "$20,000"


def _pyproject_version() -> str:
    import tomllib

    with (REPO / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def _html(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


def _all_html() -> dict[str, str]:
    return {
        str(path.relative_to(SITE)): path.read_text(encoding="utf-8", errors="ignore")
        for path in SITE.rglob("*.html")
    }


def test_design_partner_is_gone_everywhere():
    offenders = [name for name, text in _all_html().items() if "Design Partner" in text]
    assert not offenders, offenders


def test_insurability_claim_is_gone():
    offenders = [
        name
        for name, text in _all_html().items()
        if "insurability" in text.lower() or "insurable" in text.lower()
    ]
    assert not offenders, offenders


def test_one_product_has_one_price_on_every_page_that_sells_it():
    for name in (
        "index.html", "plans.html", "approvals.html", "pilot.html", "records/index.html", "decision-record/index.html",
        "checklist/index.html", "proof/index.html", "fintech.html", "banks.html", "health-insurers.html", "faq/index.html",
        "insurance/ai-vendor-decision-record/index.html", "insurance/sample-claim-record/index.html",
    ):
        page = _html(name)
        assert "EPI Approvals" in page and "$500 a month" in page, name


def test_there_are_three_plans_and_no_fourth():
    plans = _html("plans.html")
    table = plans[plans.index("Three plans, one product"):]
    table = table[: table.index("</table>")]
    names = [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r'<th scope="row"[^>]*>(.*?)</th>', table, re.S)]
    names = names or [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>", table, re.S)]
    assert names == ["Open Source", "EPI Approvals", "Enterprise"], names
    for price in ("$0 forever", "$500 / month", f"{PRICE} / year", f"From {ENTERPRISE} / year"):
        assert price in table, price
    # Open Source is complete, not a trial; EPI Cloud is optional.
    assert "not a trial" in plans.lower()
    assert "Not required to record or verify" in plans


RETIRED = (
    "AI vendor review service", "vendor review engagement", "readiness assessment", "full engagement", "paid engagement",
    "$16,000", "$10,000", "$40,000", "$2,000 a month", "$2,000/month", "Startup and Growth", "Startup and above",
    "Growth, Enterprise", "Design Partner", "founding price",
)


def test_the_earlier_offers_are_gone_everywhere():
    """We sell the product. A buyer who finds an old offer on some page asks which price is right."""
    pages = {**_all_html(), "llms.txt": _html("llms.txt")}
    for doc in [REPO / "README.md", *(REPO / "docs").glob("*.md")]:
        pages[doc.name] = doc.read_text(encoding="utf-8")
    offenders = [(name, old) for name, text in pages.items() for old in RETIRED if old.lower() in text.lower()]
    assert not offenders, offenders


def test_the_footer_shows_the_version_once():
    index = _html("index.html")
    footer = index[index.rindex("<footer"): index.rindex("</footer>")]
    version = _pyproject_version()
    assert footer.count(f"v{version}") == 1, footer.count(f"v{version}")


def test_standards_moved_to_its_own_page_linked_from_the_footer():
    index = _html("index.html")
    assert "Annex IV" not in index and "AIUC-1" not in index
    standards = _html("standards.html")
    assert "Annex IV" in standards and "AIUC-1" in standards
    footer = index[index.rindex("<footer"): index.rindex("</footer>")]
    assert 'href="/standards"' in footer
    assert (SITE / "sitemap.xml").read_text(encoding="utf-8").count("/standards") == 1


def _js_list(script: str, name: str) -> list[str]:
    match = re.search(rf"const {name} = \[(.*?)\];", script, re.S)
    assert match, f"{name} missing from scripts/cf-pages-build.mjs"
    return re.findall(r'"([^"]+)"', match.group(1))


def test_the_pages_build_checks_the_offer_that_actually_exists():
    """The build guard must test for the page we ship, not a retired one."""
    script = (REPO / "scripts" / "cf-pages-build.mjs").read_text(encoding="utf-8")
    plans = _html("plans.html")
    for needle in _js_list(script, "PLANS_PAGE_REQUIRED"):
        assert needle in plans, f"cf-pages-build.mjs requires {needle!r}, plans.html lacks it"
    for needle in _js_list(script, "PLANS_PAGE_RETIRED"):
        assert needle not in plans, f"cf-pages-build.mjs still expects retired {needle!r}"


def test_the_mirrors_serve_the_same_pages():
    for mirror in ("site", "epi-official"):
        for name in ("index.html", "plans.html", "standards.html"):
            source = (SITE / name).read_bytes()
            served = (REPO / mirror / name).read_bytes()
            assert served == source, f"{mirror}/{name} differs from website/{name}"
