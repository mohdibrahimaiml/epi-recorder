"""The sample records on the website are what the product writes today.

They once were pages made months earlier and patched by hand: they kept an old
design after the website had moved on, and showed a rule of a bottling line in
an insurance claim. Regenerate them with scripts/make_sample_pages.py.
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import make_sample_pages  # noqa: E402

DEMO = ROOT / "website" / "assets" / "demo"
# The cream paper, the serif and the tiles of the page before 4.14, and the
# grey terminal look of the viewer before it.
OLD_LOOK = ("#f5f1ea", "Iowan Old Style", "Aptos", "summary-tile", "Official_Forensic_Record", "Audit_Index", "#00ff00")


@pytest.mark.parametrize("name", make_sample_pages.PAGES)
def test_the_published_page_is_what_the_product_writes(name):
    published = (DEMO / name).read_text(encoding="utf-8")
    assert published == make_sample_pages.render(name), (
        f"{name} is out of date: run python scripts/make_sample_pages.py"
    )


@pytest.mark.parametrize("name", make_sample_pages.PAGES)
def test_the_page_leads_back_and_shows_who_signed(name):
    page = make_sample_pages.PAGES[name]
    html = (DEMO / name).read_text(encoding="utf-8")
    assert f'href="{page["about"]}"' in html
    assert f'href="/assets/demo/{page["file"]}" download' in html
    assert "Signed approval by" in html
    # The keys are confirmed first, so a visitor never meets the amber warning.
    assert "Signer not verified" not in html and "not pinned" not in html


def test_the_check_link_of_every_sample_opens_that_file():
    script = (ROOT / "website" / "js" / "zenjin-epi.js").read_text(encoding="utf-8")
    names = re.search(r"\[\?&\]demo=\(([^)]*)\)", script).group(1).split("|")
    for page in make_sample_pages.PAGES.values():
        assert page["demo"] in names
        assert re.search(rf'"?{page["demo"]}"?: "{re.escape(page["file"])}"', script)


def test_nothing_keeps_the_old_look():
    files = [
        *(ROOT / "website").rglob("*.html"),
        *(ROOT / "website").rglob("*.css"),
        *(ROOT / "web_viewer").glob("*.*"),
        ROOT / "epi_cli" / "record_page.py",
        ROOT / "epi_cli" / "export_summary.py",
    ]
    found = [
        f"{path.relative_to(ROOT)}: {mark}"
        for path in files
        for mark in OLD_LOOK
        if mark in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert not found, found


@pytest.mark.parametrize("name", ["naic-claim-override.epi", "decision-example.epi", "prior-auth/prior-auth-record.epi"])
def test_a_sample_holds_no_rule_or_computer_name_from_somewhere_else(name):
    with zipfile.ZipFile(DEMO / name) as archive:
        inside = {n: archive.read(n).decode("utf-8", "ignore") for n in archive.namelist() if n.endswith((".json", ".jsonl"))}
    text = "\n".join(inside.values())
    assert "cap-" not in text
    assert "DESKTOP-" not in text
    if "policy.json" in inside:
        assert json.loads(inside["policy.json"])["policy_id"] == "claims-rules"


@pytest.mark.parametrize("folder", ["approvals", "demo", "og"])
def test_no_picture_on_the_website_shows_a_white_interface(folder):
    """The website is black. A light screenshot is a sign that an old interface came back."""
    image = pytest.importorskip("PIL.Image")
    pictures = [p for p in (ROOT / "website" / "assets" / folder).rglob("*") if p.suffix in (".webp", ".jpg", ".png")]
    assert pictures
    for picture in pictures:
        small = image.open(picture).convert("L").resize((32, 32))
        light = sum(1 for value in small.tobytes() if value > 170) / 1024
        assert light < 0.25, f"{picture.name} is {light:.0%} light"


def test_the_old_record_template_is_gone_from_the_website():
    for page in (ROOT / "website").rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        for old in ("Policy Compliance Summary", "record-card", "Case investigation"):
            assert old not in text, f"{page.relative_to(ROOT)} still has {old!r}"
