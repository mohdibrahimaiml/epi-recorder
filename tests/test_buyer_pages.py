"""What a company reads before it buys: /security, /it-guide, /pilot and the FAQ.

One source per answer (scripts/build_buyer_pages.py), sums that match the prose,
and no claim the product does not keep.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
sys.path.insert(0, str(ROOT / "scripts"))

import build_buyer_pages  # noqa: E402

# One page for each kind of company that decides about money or care.
DOORS = ("fintech.html", "banks.html", "health-insurers.html", "ai-agents.html")


def _read(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


def _text(name: str) -> str:
    page = _read(name)
    body = page[page.index("<main") : page.index("</main>")]
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def test_pages_and_files_say_the_same() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_buyer_pages.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_the_answers_open_in_a_spreadsheet() -> None:
    raw = (SITE / "assets" / "epi-approvals-security-answers.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Excel needs the mark to read UTF-8"
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0] == ["Topic", "Question", "Answer"]
    assert len(rows) - 1 == sum(len(group) for _, group in build_buyer_pages.ANSWERS) >= 35
    for row in rows[1:]:
        assert len(row) == 3 and all(row), row
        # A cell that starts like a formula would be run by the spreadsheet.
        assert not any(cell.startswith(("=", "+", "-", "@")) for cell in row), row
        assert "](" not in row[2] and "<" not in row[2], row


def test_security_page_says_what_is_missing() -> None:
    text = _text("security.html")
    for gap in ("no SOC 2", "no ISO 27001", "no penetration test", "Failover", "no SCIM", "20,000 decisions"):
        assert gap in text, gap
    for claim in ("SOC 2 certified", "ISO 27001 certified", "GDPR compliant", "HIPAA compliant", "bank-grade", "military-grade", "100% secure"):
        assert claim.lower() not in text.lower(), claim


def test_faq_copy_for_search_engines_is_what_people_read() -> None:
    page = _read("faq/index.html")
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1))
    copy = [(q["name"], q["acceptedAnswer"]["text"]) for q in data["mainEntity"]]
    assert copy == build_buyer_pages.questions(page)
    assert len(copy) >= 38
    assert copy[0][0] == "What does EPI Approvals do?"


def _plan(**numbers: float) -> dict[str, float]:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = (
        f"require({json.dumps(str(SITE / 'js' / 'pilot.js'))});"
        f"console.log(JSON.stringify(globalThis.EpiPilot.plan({json.dumps(numbers)})))"
    )
    return json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout)


def _defaults() -> dict[str, float]:
    page = _read("pilot.html")
    return {
        key: float(re.search(rf'<input id="c-{key}"[^>]* value="([\d.]+)"', page).group(1)) for key in "nmcsad"
    }


def test_the_calculator_and_the_prose_agree() -> None:
    numbers = _defaults()
    assert numbers == {"n": 10000, "m": 1, "c": 40, "s": 80, "a": 200, "d": 60}
    got = _plan(**numbers)
    # 10,000 minutes; 2 of 10 outside the limits, 1 in 20 of the rest, plus 1 planted per 20.
    then = 10000 * (0.2 + 0.8 / 20) * 1.05 / 60
    assert got["now"] == pytest.approx(10000 / 60)
    assert got["then"] == pytest.approx(then)
    assert got["money"] == pytest.approx((10000 / 60 - then) * 40)
    assert got["net"] == pytest.approx(got["money"] - 500)
    assert got["worst"] == 200 * 60

    pilot, home, product = _text("pilot.html"), _text("index.html"), _text("approvals.html")
    assert f"Work now {got['now']:.0f} hours a month" in pilot
    assert f"Work after that {got['then']:.0f} hours a month" in pilot
    assert f"Saved ${got['money']:,.0f} a month" in pilot
    assert f"What is left ${got['net']:,.0f} a month" in pilot
    assert f"{got['worst']:,.0f}" in pilot
    assert f"save us about {got['hours']:.0f} hours a month" in pilot
    assert "about 125 hours less" in home and "167 hours a month" in home and "42 hours a month" in home
    assert round(got["money"], -2) == 5000 and "$5,000 of work a month" in home
    assert round(_plan(**{**numbers, "s": 100})["then"]) == 9 and "about 9 hours are left" in product


def test_the_calculator_never_promises_more_than_there_is() -> None:
    # Nothing inside the limits: no hours saved, and the price is a cost.
    got = _plan(n=100, m=1, c=40, s=0, a=200, d=60)
    assert got["hours"] == 0 and got["money"] == 0 and got["net"] == -500


def test_the_numbers_typed_in_stay_in_the_browser() -> None:
    js = (SITE / "js" / "pilot.js").read_text(encoding="utf-8")
    for call in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "document.cookie", "new Image"):
        assert call not in js, call
    assert "#' + Object.keys" in js, "the numbers go behind the #, which is not sent to a server"


def test_the_guide_is_for_the_version_people_install() -> None:
    import tomllib

    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert f"**Product version:** {version} of `epi-recorder`" in (ROOT / "docs" / "APPROVALS-IT-GUIDE.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["index.html", "approvals.html", "plans.html", "security.html", "pilot.html", "it-guide.html", "use-cases.html", *DOORS])
def test_buyer_pages_have_one_heading_and_describe_themselves(name: str) -> None:
    page = _read(name)
    assert len(re.findall(r"<h1[ >]", page)) == 1
    description = re.search(r'<meta name="description" content="([^"]+)"', page).group(1)
    assert 60 <= len(html.unescape(description)) <= 200, len(description)
    assert '<link rel="canonical" href="https://epilabs.org/' in page
    # Tables turn into cards on a phone, so each cell names its column.
    for table in re.findall(r'<div class="z-table-wrap ap-stack(?! ap-answers).*?</table>', page, re.S):
        heads = len(re.findall(r"<th scope=\"col\"", table))
        if heads > 2:
            for row in re.findall(r"<tr[^>]*><td.*?</tr>", table, re.S):
                assert row.count("data-label=") >= heads - 2, row[:200]


@pytest.mark.parametrize("name", DOORS)
def test_every_door_is_found_and_leads_on(name: str) -> None:
    path = "/" + name.removesuffix(".html")
    for where in ("index.html", "use-cases.html"):
        page = _read(where)
        assert f'href="{path}"' in page[page.index("<main") : page.index("</main>")], where
    assert f'href="{path}"' in _read("_footer.html")
    assert f"<loc>https://epilabs.org{path}</loc>" in _read("sitemap.xml")
    assert f"(https://epilabs.org{path})" in _read("llms.txt")

    page = _read(name)
    main = page[page.index("<main") : page.index("</main>")]
    assert 'href="https://cloud.epilabs.org/approvals"' in main, "the trial"
    assert "$500" in main and 'href="/plans"' in main, "the price"
    picture = re.search(r'<meta property="og:image" content="https://epilabs\.org(/[^"]+)"', page).group(1)
    assert (SITE / picture.lstrip("/")).is_file(), picture


def test_the_page_shows_what_the_script_prints() -> None:
    """/ai-agents shows ten attacks on a signed payment. test_break_it.py runs them."""
    script = _read("assets/demo/break_it.py")
    tries = script[script.index("TRIES = [") : script.index("\n]\n")]
    names = re.findall(r'^    \("([^"]+)", ', tries, re.M)
    page = _read("ai-agents.html")
    shown = next(part for part in re.findall(r"<pre[^>]*>(.*?)</pre>", page, re.S) if "CAUGHT" in part)
    lines = re.split(r"\n(?=\S)", html.unescape(shown.strip()))
    assert [" ".join(line.split()).split(" ", 1)[1] for line in lines] == names and len(names) == 11
    assert "Nine of ten are caught." in page and "The last one works." in page
