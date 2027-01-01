"""Browser: the page inside the .epi file and the Decision Record can be read, on any screen.

Found with real files: a verdict that lost its "NOT" at the edge of a phone, green
lines on a file that `epi verify` fails, section 2.1 before section 2.0, and text of
9 pixels in a grey that nobody could read.
"""

from __future__ import annotations

import re

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from tests.browser.test_viewer_foundation import _with_page
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps
from tests.helpers.artifacts import make_decision_epi
from tests.test_one_answer_about_a_file import FILES, _seal

pytestmark = pytest.mark.browser
runner = CliRunner()
WIDTHS = (320, 375, 768, 1440)

#: Smallest and palest text, and whatever sticks out of the page. Decoration has no text.
MEASURE = """() => {
  const lum = (c) => { const f = c.map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  const rgb = (s) => { const m = s.match(/[\\d.]+/g).map(Number); return m.length > 3 ? m : [...m, 1]; };
  const behind = (e) => { const all = []; for (; e; e = e.parentElement) all.push(rgb(getComputedStyle(e).backgroundColor));
    return all.reverse().reduce((under, top) => under.map((v, i) => top[i] * top[3] + v * (1 - top[3])), [255, 255, 255]); };
  document.querySelectorAll('details').forEach((d) => { d.open = true; });
  const out = { small: [], pale: [], wide: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  for (const e of document.querySelectorAll('body *')) {
    const own = [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data.trim()).join(' ').trim();
    if (!own || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || e.closest('script, style, #boot-overlay')) continue;
    const css = getComputedStyle(e), size = parseFloat(css.fontSize), a = lum(rgb(css.color)), b = lum(behind(e));
    const contrast = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (size < 11) out.small.push([size, own.slice(0, 40)]);
    if (contrast < 4.5) out.pale.push([contrast.toFixed(2), own.slice(0, 40)]);
  }
  return out;
}"""


@pytest.fixture()
def browser_page(request):
    manager, browser, page = _with_page(request.config)
    yield page
    browser.close()
    manager.__exit__(None, None, None)


def _open(page, epi, folder, whole=True):
    """What `epi view` shows for this file."""
    result = runner.invoke(app, ["view", str(epi), "--extract", str(folder)])
    assert (result.exit_code == 0) is whole, result.output
    shown = folder if whole else folder.with_name(f"{folder.name}_ALTERED")
    page.goto((shown / "viewer.html").as_uri(), wait_until="load")
    page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)


def test_a_file_that_fails_the_check_is_never_green(tmp_path, browser_page):
    for number, (kind, (make, total, more, whole)) in enumerate(FILES.items()):
        epi = _seal(tmp_path / f"{number}.epi", make(), total, **more)
        _open(browser_page, epi, tmp_path / str(number), whole)
        browser_page.wait_for_timeout(300)  # the page checks the file itself as well, and must not turn it green
        pills = browser_page.locator("#header-pills").inner_text().upper()
        chain = browser_page.locator("#diag-chain")
        said, look = chain.inner_text().upper(), chain.get_attribute("class")
        assert ("INTEGRITY FAILED" in pills or "TAMPERED" in pills or "INTEGRITY COMPROMISED" in pills) is not whole, (kind, pills)
        if kind == "no links (old file)":
            assert "NO LINKS" in said and "unknown" in look, (kind, said, look)
        else:
            assert (" ok" in look) is whole, (kind, said)
        if kind == "a time runs backwards":
            assert "OUT OF ORDER" in said, (kind, said)


def test_a_verdict_never_loses_a_word(tmp_path, browser_page):
    """On a phone "APPROVER NOT TRUSTED HERE" was cut after "APPROVER"."""
    epi, _ = make_decision_epi(tmp_path, signed=True)
    _open(browser_page, epi, tmp_path / "view")
    words = [
        "SIGNED — APPROVER NOT TRUSTED HERE",
        "WAITING FOR HUMAN APPROVAL",
        "NOT AUTHORIZED",
        "AI RECOMMENDATION: APPROVE PARTIAL PAYMENT OF THE CLAIM",
        "ONE-LONG-DECISION-NAME-WITHOUT-ANY-SPACE-FROM-A-MODEL",
    ]
    for width in WIDTHS:
        browser_page.set_viewport_size({"width": width, "height": 900})
        cut = browser_page.evaluate(
            """(words) => {
              const verdict = document.getElementById('verdict-text'), box = document.querySelector('.verdict-box');
              return words.filter((word) => {
                verdict.textContent = word;
                const range = document.createRange(); range.selectNodeContents(verdict);
                const right = Math.max(...[...range.getClientRects()].map((r) => r.right));
                return right > box.getBoundingClientRect().right || right > document.documentElement.clientWidth;
              });
            }""",
            words,
        )
        assert cut == [], width


def _numbers(page) -> list[tuple[int, int]]:
    labels = page.locator("#document-root section:visible > .section-label").all_inner_texts()
    found = [re.match(r"(\d+)\.(\d+)\s", label) for label in labels]
    assert found and all(found), labels
    return [(int(number[1]), int(number[2])) for number in found]


def test_sections_are_numbered_without_a_gap(tmp_path, browser_page):
    server, tom = Server(), Device("Tom Becker")
    asked = build_request(tool="refund", arguments={"amount": 480}, review=review_block("Refund Ana Ruiz?")[0])
    answered = seal(tmp_path / "answered.epi", steps(asked, tom.answer(asked, server=server), ran=True), key=server.key)
    decided, _ = make_decision_epi(tmp_path, signed=True)
    for name, epi in (("answered", answered), ("decided", decided)):
        _open(browser_page, epi, tmp_path / name)
        with_case = _numbers(browser_page)
        # Some files say nothing about the case. Then "2.1 Signed decisions" stood before "2.0".
        browser_page.evaluate("() => { document.getElementById('case-context').classList.add('hidden'); renumberSections(); }")
        for numbers in (with_case, _numbers(browser_page)):
            assert numbers[0] == (1, 0), (name, numbers)
            for before, after in zip(numbers, numbers[1:]):
                assert after in ((before[0] + 1, 0), (before[0], before[1] + 1)), (name, numbers)


@pytest.mark.parametrize("which", ["page inside the file", "record"])
def test_everything_can_be_read_at_every_width(tmp_path, browser_page, which):
    epi, _ = make_decision_epi(tmp_path, signed=True)
    if which == "record":
        out = tmp_path / "record.html"
        assert runner.invoke(app, ["export-summary", str(epi), "--out", str(out)]).exit_code == 0
        browser_page.goto(out.as_uri(), wait_until="load")
    else:
        _open(browser_page, epi, tmp_path / "view")
    # Halfway through a change of colour every text is pale for a moment.
    browser_page.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
    for width in WIDTHS:
        browser_page.set_viewport_size({"width": width, "height": 900})
        assert browser_page.evaluate(MEASURE) == {"small": [], "pale": [], "wide": 0}, width
