"""The example of a shared link, /t/acme-demo/: a made-up company, real files, real checks.

It is the page of a real link with four files next to it, so it cannot show more than a customer
gets. The files come out of the real approvals server. Here the free checker and a browser have to
agree with everything the page says about them.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from scripts.build_link_example import EXAMPLE, PAGE, example
from tests.test_trust_page import _checks, _open, _tampered, browser, cloud, page  # noqa: F401 - fixtures

REPO = Path(__file__).resolve().parents[1]
FOLDER = REPO / "website" / "t" / "acme-demo"
LINK = json.loads((FOLDER / "trust.json").read_text(encoding="utf-8"))
FILES = [one["content_url"].rsplit("/", 1)[1] for one in LINK["artifacts"]]


def test_it_is_the_page_of_a_real_link() -> None:
    assert EXAMPLE.read_text(encoding="utf-8") == example(PAGE.read_text(encoding="utf-8")), "run scripts/build_link_example.py"


def test_it_says_that_it_is_made_up() -> None:
    html = EXAMPLE.read_text(encoding="utf-8")
    label = html.index('<p class="rx-example"><strong>Example.</strong>')
    assert "made up" in html[label : label + 400] and label < html.index('id="gate"')
    assert "Demo" in LINK["vendor"] and LINK["example"].startswith("Made up:")
    # The label stays when somebody prints it.
    printed = (REPO / "website" / "css" / "zenjin-trust.css").read_text(encoding="utf-8").split("@media print")[1]
    assert "display: none" in printed and "rx-example" not in printed
    # Nobody comes here from a search engine and takes it for a company.
    assert '<meta name="robots" content="noindex' in html
    assert "acme-demo" not in (REPO / "website" / "sitemap.xml").read_text(encoding="utf-8")


def test_every_file_is_the_one_the_page_describes() -> None:
    assert sorted(FILES) == sorted(path.name for path in FOLDER.glob("*.epi")) and len(FILES) == 4
    for one, name in zip(LINK["artifacts"], FILES):
        data = (FOLDER / name).read_bytes()
        assert (one["claimed_sha256"], one["size_bytes"]) == (hashlib.sha256(data).hexdigest(), len(data)), name
        assert one["key_fingerprint"] == LINK["example_fingerprint"].replace(" ", "")


@pytest.mark.parametrize("mirror", ["site", "epi-official", "verify_portal/static"])
def test_every_mirror_serves_the_same_example(mirror: str) -> None:
    def served(folder: Path) -> dict[str, str]:
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}

    assert served(REPO / mirror / "t" / "acme-demo") == served(FOLDER)


def test_the_free_checker_agrees(tmp_path, monkeypatch) -> None:
    """The steps of the downloaded README: compare the fingerprint, then check every file."""
    for name in ("EPI_HOME", "EPI_TRUSTED_KEYS_DIR", "EPI_TRUSTED_APPROVERS_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    witness = json.loads((FOLDER / "witness.json").read_text(encoding="utf-8"))["witness_pubkey"]

    def check(name: str) -> dict:
        asked = ["verify", str(FOLDER / name), "--policy", "strict", "--offline", "--json"]
        asked += ["--witness-log", str(FOLDER / "witness.json"), "--witness-pubkey", witness]
        return json.loads(CliRunner().invoke(app, asked).stdout)

    def confirm(fingerprint: str) -> int:
        return CliRunner().invoke(app, ["approvers", "add", str(FOLDER / FILES[0]), "--fingerprint", fingerprint]).exit_code

    assert check(FILES[0])["decision"]["status"] == "FAIL"
    assert confirm("0000 0000 0000 0000") != 0
    assert check(FILES[0])["decision"]["status"] == "FAIL"
    assert confirm(LINK["example_fingerprint"]) == 0
    for name in FILES:
        report = check(name)
        assert report["decision"]["status"] == "PASS", (name, report["decision"])
        assert report["witness"]["status"] == "WITNESSED", (name, report["witness"])


@pytest.mark.browser
def test_nothing_is_loaded_before_the_click(cloud, page) -> None:  # noqa: F811
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url))
    page.goto(f"{cloud.base}/t/acme-demo/")
    page.wait_for_timeout(1000)
    assert not [url for url in asked if url.endswith((".epi", ".json"))]
    # "This example reports nothing": not even the sign-in check may leave the page.
    from urllib.parse import urlsplit

    assert not [url for url in asked if urlsplit(url).hostname == "cloud.epilabs.org"], asked
    assert "This example reports nothing." in page.inner_text("#gate")
    assert "Example. This is what your customer or auditor sees." in page.inner_text(".rx-example")


@pytest.mark.browser
def test_the_browser_finds_the_same(cloud, page) -> None:  # noqa: F811
    _open(page, f"{cloud.base}/t/acme-demo/")
    assert page.inner_text("#vendorTitle") == "Acme Claims Demo shares 4 records with you"
    assert page.inner_text("#verdict") == "All 4 files check out. One thing is left for you"
    assert list(_checks(page).values()) == ["ok", "ok", "ok", "warn"]
    said = page.inner_text("#trustSummary")
    # Three of the decisions are in two files. Each counts once.
    assert "2 people decided 8 times: 6 approved, 1 changed deny \u2192 approve and 1 refused." in said
    assert "16 were done by the AI alone, inside limits that people had signed. 2 are planted tests" in said
    assert "EPI Labs heard of all 24 real decisions when they happened" in said
    assert "2 planted tests are not real decisions and are not reported to the witness" in said
    # The sender's internal name for the link is not shown to the recipient.
    assert LINK["link_label"] not in page.inner_text("body")
    # Overturning the AI's decision reads as a change, not as "approved with changes".
    changed = page.inner_text("#file-1")
    assert "Changed: deny \u2192 approve" in changed
    assert "Maya Lind, Claims manager, changed the decision from deny to approve." in changed
    assert f"They would read out: {LINK['example_fingerprint']}" in said
    page.click("[data-do='confirm']")
    assert page.inner_text("#verdict") == "All 4 files check out"
    # An example leaves nothing behind: no word to the cloud, and no confirmed key in this browser.
    assert cloud.requests == []
    assert "epi-confirmed-keys" not in page.evaluate("() => Object.keys(localStorage)")
    # On paper the whole list is there, and what ties the paper to the files.
    page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
    page.emulate_media(media="print")
    assert page.locator(".rx-example").is_visible() and page.locator("#printBtn").is_hidden()
    assert page.locator("#file-3 .rx-list > details").count() == 27
    for one in LINK["artifacts"]:
        assert one["claimed_sha256"] in re.sub(r"\s", "", page.inner_text("#trustContent"))


@pytest.mark.browser
def test_the_checks_are_real(cloud, page) -> None:  # noqa: F811
    changed = _tampered((FOLDER / "denial.epi").read_bytes())
    page.route("**/t/acme-demo/denial.epi", lambda route: route.fulfill(status=200, body=changed))
    _open(page, f"{cloud.base}/t/acme-demo/")
    assert page.inner_text("#verdict") == "Do not rely on 1 of these 4 files"
    assert page.get_attribute("#summaryBox", "data-state") == "bad"
