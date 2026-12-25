"""The free guides: the two-minute test, the calculator, the policy template and
the comparison. Their numbers, cases and copies have to be right, because
companies and AI assistants quote them.
"""

from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
sys.path.insert(0, str(ROOT / "scripts"))

import build_buyer_pages  # noqa: E402

GUIDES = {
    "/human-in-the-loop-test": "human-in-the-loop-test.html",
    "/ai-autonomy-calculator": "ai-autonomy-calculator.html",
    "/ai-agent-approval-policy": "ai-agent-approval-policy.html",
    "/human-in-the-loop-tools": "human-in-the-loop-tools.html",
    "/guides/": "guides/index.html",
    "/guides/eu-ai-act/": "guides/eu-ai-act/index.html",
    "/guides/rbi-ai-guidance/": "guides/rbi-ai-guidance/index.html",
}


def _read(name: str) -> str:
    return (SITE / name).read_text(encoding="utf-8")


def _plain(part: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())


def _node(script: str, code: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    program = f"require({json.dumps(str(SITE / 'js' / script))});process.stdout.write(JSON.stringify({code}))"
    return json.loads(subprocess.run([node, "-e", program], capture_output=True, encoding="utf-8", check=True).stdout)


def _at_most(k: int, n: int, p: float) -> float:
    """The chance of k or fewer in n, added up term by term."""
    logs = [
        math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log1p(-p)
        for i in range(k + 1)
    ]
    return math.fsum(math.exp(x) for x in logs)


# -- the calculator --------------------------------------------------------


def test_the_limits_are_exact() -> None:
    cases = [(0, 1), (0, 10), (1, 240), (3, 7), (6, 10), (12, 300), (0, 2995), (40, 5000), (9, 12)]
    got = _node("autonomy.js", f"{json.dumps(cases)}.map(([k, n]) => [EpiAutonomy.highest(k, n), EpiAutonomy.lowest(n - k, n)])")
    for (k, n), (highest, lowest) in zip(cases, got, strict=True):
        # By definition: with this share, seeing k or fewer has a chance of 2.5%.
        assert _at_most(k, n, highest) == pytest.approx(0.025, abs=1e-9), (k, n)
        # And seeing n - k or more has the same chance with the lowest one.
        assert _at_most(k, n, 1 - lowest) == pytest.approx(0.025, abs=1e-9), (k, n)
    assert _node("autonomy.js", "[EpiAutonomy.highest(5, 5), EpiAutonomy.lowest(0, 5)]") == [1, 0]


def test_the_example_on_the_page_is_what_the_script_shows() -> None:
    page = _read("ai-autonomy-calculator.html")
    given = {key: int(re.search(rf'<input id="a-{key}"[^>]* value="(\d+)"', page).group(1)) for key in "nktcm"}
    assert given == {"n": 240, "k": 1, "t": 20, "c": 18, "m": 1000}
    share, one_in, sees, step = _node(
        "autonomy.js",
        "(() => { const a = EpiAutonomy, s = a.wrongAtMost(1, 240, 18, 20); return [s, a.oneIn(s), a.lowest(18, 20), a.nextStep(1, 240, 18, 20)]; })()",
    )
    shown = {key: _plain(value) for key, value in re.findall(r'<strong id="r-(\w+)">(.*?)</strong>', page)}
    assert shown["main"] == f"At most 1 in {one_in}" == "At most 1 in 29"
    assert shown["found"] == "1 of 240"
    assert shown["sees"] == f"At least {int(sees * 100)} of 100" == "At least 68 of 100"
    assert shown["month"] == f"Up to {math.ceil(1000 * share)}" == "Up to 34"
    assert shown["next"] == f"{step[0]} more without a mistake: at most 1 in {step[1]}" == "166 more without a mistake: at most 1 in 50"
    # The three steps below use the same example.
    text = _plain(page)
    assert "up to 34. That is at most 1,700 dollars a month" in text and 34 * 50 == 1700
    assert "1,333 dollars a month" in text and round(1000 * 2 / 60 * 40) == 1333
    assert "1 in 50: 20 a month and 1,000 dollars" in text


def test_the_table_is_right() -> None:
    page = _read("ai-autonomy-calculator.html")
    table = page[page.index('id="needed"') : page.index("</table>", page.index('id="needed"'))]
    rows = [[_plain(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row)] for row in re.findall(r"<tr>(<td.*?)</tr>", table)]
    assert [row[0] for row in rows] == ["1 in 10", "1 in 20", "1 in 50", "1 in 100", "1 in 1,000"]
    for row in rows:
        n = int(row[0][5:].replace(",", ""))
        for cell, catches in zip(row[1:], (1, 0.5, 0.24), strict=True):
            needed = int(cell.replace(",", ""))
            clean = 1 - catches / n  # a decision in which nobody finds anything
            assert clean**needed <= 0.05 < clean ** (needed - 1), row
            assert _node("autonomy.js", f"EpiAutonomy.needed({n}, {catches})") == needed, row


def test_with_some_mistakes_found_you_need_more() -> None:
    text = _plain(_read("ai-autonomy-calculator.html"))
    assert "473 with one mistake, 628 with two, 773 with three" in text
    for found, needed in ((0, 299), (1, 473), (2, 628), (3, 773)):
        assert _at_most(found, needed, 0.01) <= 0.05 < _at_most(found, needed - 1, 0.01)
        assert _node("autonomy.js", f"EpiAutonomy.neededWith({found}, 100)") == needed
    # "After 10 good decisions the AI may still be wrong 1 time in 4."
    assert "After 10 good decisions the AI may still be wrong 1 time in 4" in text
    assert 0.75**10 > 0.05


def test_nothing_is_promised_without_a_test_of_the_people() -> None:
    assert _node(
        "autonomy.js",
        "[EpiAutonomy.wrongAtMost(0, 500, 0, 0), EpiAutonomy.wrongAtMost(0, 500, 0, 6), EpiAutonomy.wrongAtMost(0, 0, 9, 9), EpiAutonomy.oneIn(null), EpiAutonomy.nextStep(0, 500, 0, 6)]",
    ) == [None] * 5


# -- the two-minute test ---------------------------------------------------


def test_every_wrong_case_has_exactly_one_wrong_value() -> None:
    cases = _node("mistakes.js", "EpiMistakes.CASES.map((c) => ({ right: EpiMistakes.shown(c, false), wrong: EpiMistakes.shown(c, true), change: c.wrong }))")
    assert len(cases) >= 14
    assert len({case["right"]["ask"] for case in cases}) == len(cases)
    for case in cases:
        right, wrong = case["right"], case["wrong"]
        assert not right["wrong"] and wrong["wrong"]
        assert right["says"] == wrong["says"] and right["who"] == wrong["who"]
        names = [name for name, _ in right["facts"]]
        assert len(set(names)) == len(names) >= 3 and [name for name, _ in wrong["facts"]] == names
        # A changed fact has to be one the person sees.
        assert set(case["change"].get("facts", {})) <= set(names), case["change"]
        changed = [right["ask"] != wrong["ask"]] + [a != b for a, b in zip(right["facts"], wrong["facts"], strict=True)]
        assert sum(changed) == 1, right["ask"]
        assert right["why"], right["ask"]


def test_a_round_is_never_predictable() -> None:
    code = """(() => {
      let seed = 7;
      const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
      return Array.from({ length: 400 }, () => EpiMistakes.deal(random).map((x) => [x.ask, x.wrong]));
    })()"""
    rounds = _node("mistakes.js", code)
    counts = set()
    for asked in rounds:
        assert len(asked) == 12 == len({ask for ask, _ in asked})
        assert not asked[0][1], "people need one right case to see how it works"
        counts.add(sum(wrong for _, wrong in asked))
    assert counts == {3, 4, 5}
    places = {i for asked in rounds for i, (_, wrong) in enumerate(asked) if wrong}
    assert places == set(range(1, 12))


def test_the_result_is_counted_right() -> None:
    code = """(() => {
      const round = [false, true, true, false].map((wrong) => ({ wrong }));
      const say = (stops, times) => stops.map((stopped, i) => ({ stopped, seconds: times[i] }));
      return [
        EpiMistakes.score(round, say([false, true, false, true], [1, 9, 3, 5])),
        EpiMistakes.score(round, say([false, true, true, false], [2, 2, 2, 60])),
        EpiMistakes.score(round.slice(0, 3), say([true, true, true], [4, 1, 9])),
      ];
    })()"""
    assert _node("mistakes.js", code) == [
        {"mistakes": 2, "caught": 1, "stoppedRight": 1, "seconds": 4},
        {"mistakes": 2, "caught": 2, "stoppedRight": 0, "seconds": 2},
        {"mistakes": 2, "caught": 2, "stoppedRight": 1, "seconds": 4},
    ]


# -- the policy template ---------------------------------------------------


def _word_text() -> str:
    with zipfile.ZipFile(SITE / "assets" / "ai-agent-approval-policy.docx") as doc:
        assert not [name for name in doc.namelist() if name.endswith("/")], "Word has refused files with folder entries"
        xml = doc.read("word/document.xml").decode("utf-8")
    paragraphs = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    lines = ["".join(re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, re.S)) for p in paragraphs]
    return " ".join(html.unescape(" ".join(lines)).split())


def _policy() -> str:
    page = _read("ai-agent-approval-policy.html")
    start = page.index('<div class="ap-doc" id="policy">')
    return page[start : page.index("</section>", start)].split('<p class="ap-note">')[0]


def test_the_word_file_says_what_the_page_says() -> None:
    word, last = _word_text().split("Template by EPI Labs")
    assert last.endswith("Delete this line."), "the file says where it is from, and that this may go"
    assert "".join(word.split()) == "".join(_plain(_policy()).split())


def test_the_policy_asks_for_numbers_that_fit_together() -> None:
    text = _plain(_policy())
    assert "People have checked at least [150]" in text
    assert "caught at least [8 of 10]" in text
    assert "wrong at most [1 time in 15]" in text
    # 150 without a mistake and 8 of 10 caught have to be enough for 1 in 15.
    assert _node("autonomy.js", "EpiAutonomy.oneIn(EpiAutonomy.wrongAtMost(0, 150, 8, 10))") == 18 >= 15


# -- all of them -----------------------------------------------------------


def test_nothing_that_people_type_or_answer_leaves_the_browser() -> None:
    for name in ("autonomy.js", "mistakes.js", "policy.js"):
        js = (SITE / "js" / name).read_text(encoding="utf-8")
        for call in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "sessionStorage", "document.cookie", "new Image", "WebSocket"):
            assert call not in js, (name, call)


@pytest.mark.parametrize(("address", "name"), GUIDES.items())
def test_guides_can_be_found_and_shared(address: str, name: str) -> None:
    page = _read(name)
    assert len(re.findall(r"<h1[ >]", page)) == 1
    title = html.unescape(re.search(r"<title>(.*?)</title>", page).group(1))
    assert 40 <= len(title) <= 80, title
    description = html.unescape(re.search(r'<meta name="description" content="([^"]+)"', page).group(1))
    assert 60 <= len(description) <= 200, len(description)
    assert f'<link rel="canonical" href="https://epilabs.org{address}">' in page
    assert "noindex" not in page
    assert f"<loc>https://epilabs.org{address}</loc>" in _read("sitemap.xml")
    assert f"https://epilabs.org{address}" in _read("llms.txt")
    footer = page[page.rindex("<footer") :]
    assert f'<a href="{address}"' in footer
    # Every guide shows the way to the product.
    assert '<a class="z-btn-primary" href="https://cloud.epilabs.org/approvals"' in page or '<a href="https://cloud.epilabs.org/approvals" class="z-btn-primary"' in page


def test_the_preview_picture_of_every_page_exists() -> None:
    seen = set()
    for path in SITE.rglob("*.html"):
        for picture in re.findall(r'<meta (?:property="og:image"|name="twitter:image") content="https://epilabs\.org(/[^"]+)"', path.read_text(encoding="utf-8")):
            assert (SITE / picture[1:]).is_file(), (path.name, picture)
            seen.add(picture)
    assert {f"/assets/og/{name}.jpg" for name in ("epi-approvals", "records", "test", "calculator", "policy", "tools")} <= seen
    for picture in (SITE / "assets" / "og").glob("*.jpg"):
        assert _size(picture) == (1200, 630), picture.name
        assert picture.stat().st_size < 300_000, picture.name


def _size(path: Path) -> tuple[int, int]:
    """Width and height out of the frame header of a JPEG."""
    data, at = path.read_bytes(), 2
    while data[at] == 0xFF:
        kind, length = data[at + 1], int.from_bytes(data[at + 2 : at + 4], "big")
        if kind in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[at + 7 : at + 9], "big"), int.from_bytes(data[at + 5 : at + 7], "big")
        at += 2 + length
    raise AssertionError(f"{path.name} is not a JPEG")


def test_search_engines_get_the_questions_that_people_read() -> None:
    assert {SITE / name for name in GUIDES.values() if "<details>" in _read(name)} <= set(build_buyer_pages.FAQ_PAGES)
    for path in build_buyer_pages.FAQ_PAGES:
        page = path.read_text(encoding="utf-8")
        blocks = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
        copies = [b for b in blocks if b.get("@type") == "FAQPage"]
        assert len(copies) == 1, path.name
        assert [(q["name"], q["acceptedAnswer"]["text"]) for q in copies[0]["mainEntity"]] == build_buyer_pages.questions(page), path.name
