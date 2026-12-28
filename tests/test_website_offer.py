"""The site sells one product, at one price, without the earlier offers and overclaims."""

from __future__ import annotations

import html
import json
import pathlib
import re
from html.parser import HTMLParser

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
        "health/sample-prior-authorization-record/index.html",
    ):
        page = _html(name)
        assert "EPI Approvals" in page and "$500 a month" in page, name


def test_a_sample_leads_to_the_product_and_not_only_to_a_call():
    for name in (
        "health/sample-prior-authorization-record/index.html", "insurance/sample-claim-record/index.html",
        "insurance/ai-vendor-decision-record/index.html", "checklist/index.html", "proof/index.html", "verify/index.html",
    ):
        page = _html(name)
        content = page[page.index("<main"):page.index("</main>")]  # the menu has these links on every page
        assert 'href="/approvals"' in content and 'href="https://cloud.epilabs.org/approvals"' in content, name


def test_there_are_three_plans_and_no_fourth():
    plans = _html("plans.html")
    table = plans[plans.index('id="offers"'):]
    table = table[: table.index("</table>")]
    names = [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r'<th scope="row"[^>]*>(.*?)</th>', table, re.S)]
    names = names or [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>", table, re.S)]
    assert names == ["EPI Approvals", "Enterprise", "epi-recorder (open source)"], names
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


class _Reader(HTMLParser):
    """The words of a page, without its scripts and styles."""

    def __init__(self) -> None:
        super().__init__()
        self.words: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs) -> None:
        self.hidden += tag in ("script", "style")

    def handle_endtag(self, tag) -> None:
        self.hidden -= tag in ("script", "style")

    def handle_data(self, data) -> None:
        if not self.hidden:
            self.words.append(data)


def _visible(page: str) -> str:
    reader = _Reader()
    reader.feed(page)
    reader.close()
    assert reader.hidden == 0
    return " ".join("".join(reader.words).split())


def test_a_buyer_reads_the_name_of_the_plan_and_not_of_the_install_file():
    # epi-enterprise is only the name of the file that pip installs. It may stand in code and in the old news.
    offenders = [
        name
        for name, page in _all_html().items()
        if not name.startswith("blog")
        and re.search(
            r"epi-enterprise|EPI Enterprise",
            _visible(re.sub(r'<details class="tech-mapping".*?</details>', "", page, flags=re.S)),
        )
    ]
    assert not offenders, offenders


def test_search_engines_get_only_answers_that_people_can_read():
    def questions(data):
        if isinstance(data, dict):
            if data.get("@type") == "Question":
                yield data["name"]
                yield data["acceptedAnswer"]["text"]
            for value in data.values():
                yield from questions(value)
        elif isinstance(data, list):
            for value in data:
                yield from questions(value)

    seen = 0
    for name, page in _all_html().items():
        blocks = [part.split("</script>", 1)[0] for part in page.split('<script type="application/ld+json">')[1:]]
        visible = _visible(page) if blocks else ""
        for text in questions([json.loads(block) for block in blocks]):
            seen += 1
            assert " ".join(html.unescape(text).split()) in visible, (name, text)
    assert seen > 150


def test_every_address_for_a_price_leads_to_the_one_page_with_prices():
    lines = (SITE / "_redirects").read_text(encoding="utf-8").splitlines()
    rules = {line.split()[0]: line.split()[1] for line in lines if line.startswith("/")}
    for path in ("/enterprise", "/enterprise/", "/enterprise.html", "/pricing", "/pricing/", "/pricing.html"):
        assert rules[path] == "/plans", path
    # A card is asked for in the account only. Nothing here may open the payment form of an old plan.
    assert not [path.name for path in SITE.rglob("*.js") if "Paddle" in path.read_text(encoding="utf-8", errors="ignore")]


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
