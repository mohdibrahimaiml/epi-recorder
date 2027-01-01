"""The Decision Record looks like the page inside the .epi file.

One white look for both: paper, black labels, one typeface. The record was cream
paper with a serif for most of 2026 and black for a week in December, while the page
inside the file looked like a document all the time. Whoever changes one of the two
style sheets changes the other one too.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from epi_cli.record_page import STYLE

ROOT = Path(__file__).resolve().parents[1]
VIEWER = (ROOT / "web_viewer" / "styles.css").read_text(encoding="utf-8")

#: What may differ, and why. Everything else in a shared rule has to be the same.
NOT_ON_PAPER = {"cursor", "transition", "user-select"}  # the record has nothing to click
LONG_WORDS = {"overflow-wrap", "font-variant-ligatures", "vertical-align", "list-style", "min-width", "line-height"}
OTHER_PLACE = {
    ("body", "padding"),  # the page inside the file leaves room for its index
    (".verdict-seal", "margin"),
    (".verdict-seal", "margin-bottom"),
    (".indicator", "font-size"),  # it stands in a line here, not in a tile
    (".indicator", "margin-bottom"),
    (".ev-ts", "color"),  # date and time here, a counter there
    (".ev-ts", "font-size"),
    (".ev-ts", "font-weight"),
    (".ev-ts", "padding-top"),
    (".verify-cmd-text", "color"),
    (".verify-cmd-text", "font-family"),
}


def _rules(css: str) -> dict[str, dict[str, str]]:
    """Selector -> declarations, without the rules for phones and paper."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules: dict[str, dict[str, str]] = {}
    depth, block = 0, ""
    for char in css:
        block += char
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                names, _, body = block.partition("{")
                if not names.strip().startswith("@"):
                    pairs = (line.split(":", 1) for line in body.rstrip("} \n\r").split(";") if ":" in line)
                    declared = {name.strip(): " ".join(value.split()) for name, value in pairs}
                    for selector in names.split(","):
                        rules.setdefault(" ".join(selector.split()), {}).update(declared)
                block = ""
    return rules


RECORD_RULES, VIEWER_RULES = _rules(STYLE), _rules(VIEWER)
SHARED = sorted((set(RECORD_RULES) & set(VIEWER_RULES)) - {":root"})


def test_the_colours_are_those_of_the_page_inside_the_file():
    ours, theirs = RECORD_RULES[":root"], VIEWER_RULES[":root"]
    names = [name for name in ours if name.startswith("--")]
    assert len(names) >= 20
    assert {name: ours[name] for name in names} == {name: theirs.get(name) for name in names}
    used = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", re.sub(r":root\s*\{.*?\}", "", STYLE, count=1, flags=re.S)))
    assert {colour.lower() for colour in used} <= {colour.lower() for colour in re.findall(r"#[0-9a-fA-F]{3,8}\b", VIEWER)}


def test_what_both_pages_have_looks_the_same():
    differ = {
        f"{selector} {{ {name} }}": (RECORD_RULES[selector].get(name), VIEWER_RULES[selector].get(name))
        for selector in SHARED
        for name in {**RECORD_RULES[selector], **VIEWER_RULES[selector]}
        if RECORD_RULES[selector].get(name) != VIEWER_RULES[selector].get(name)
        and name not in NOT_ON_PAPER | LONG_WORDS
        and (selector, name) not in OTHER_PLACE
    }
    assert not differ, "(record, page inside the file)"


def test_the_parts_that_make_it_a_document_are_shared():
    parts = {"#document-root", "#doc-header h1", ".doc-label", ".section-label", ".verdict-box", ".verdict-text", ".verdict-seal"}
    assert parts <= set(SHARED)
    assert len(SHARED) > 60


def test_neither_the_cream_nor_the_black_record_is_back():
    for mark in ("#f5f1ea", "Iowan Old Style", "Aptos", "Georgia", "summary-tile", "record-card", "#0a0b0e", "#09090b"):
        assert mark not in STYLE, mark
    paper = RECORD_RULES[":root"]["--doc-bg"]
    assert paper.lower() in ("#fff", "#ffffff", "white")


@pytest.mark.parametrize("page", ["record", "page inside the file"])
def test_no_text_is_smaller_than_11_pixels(page):
    css = STYLE if page == "record" else VIEWER
    sizes = [float(size) for size in re.findall(r"font-size:\s*([\d.]+)px", css)]
    assert sizes and min(sizes) >= 11


def test_it_prints_as_a_document():
    paper = STYLE.split("@media print", 1)[1]
    assert "@page" in STYLE
    assert "print-color-adjust: exact" in paper, "a green or red mark must not vanish on paper"
    assert ".record-index" in paper and "display: none" in paper
    assert "break-inside: avoid" in paper
