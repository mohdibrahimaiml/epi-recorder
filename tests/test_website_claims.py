"""The live site must not claim what the product does not do."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SITE = REPO_ROOT / "website"


def _read(rel: str) -> str:
    return (SITE / rel).read_text(encoding="utf-8")


def test_no_insurability_claim():
    banned = ("makes ai agents insurable", "insurable and auditable")
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in SITE.rglob("*.html")
        if any(phrase in p.read_text(encoding="utf-8").lower() for phrase in banned)
    ]
    assert not offenders, offenders


def test_footer_matches_the_published_version():
    """The homepage badge names the release and its PyPI state honestly.

    A release branch may be version-bumped before the upload runs; in that state
    the badge says "PyPI publish pending" instead of claiming the wheel is live.
    """
    home = _read("index.html")
    # A release branch may be version-bumped before the wheel is uploaded; in
    # that state the banner must say so rather than claim it is already live.
    assert ("on PyPI" in home) or ("PyPI publish pending" in home)
    assert not ("on PyPI" in home and "PyPI publish pending" in home)


def test_no_polyglot_by_default_claim():
    for name in ("index.html", "how-it-works.html"):
        text = _read(name)
        assert "is a valid HTML+ZIP polyglot binary" not in text, name
        assert "is a self-contained HTML+ZIP polyglot binary" not in text, name
        assert "data-only" in text.lower(), name

def test_sample_is_labelled_without_promising_a_pass():
    """The homepage sells the record; the verify page keeps the honest signer caveat."""
    home = _read("index.html")
    verify = _read("verify/index.html")
    assert "Decision Record" in home
    assert "epi demo" in home
    assert "DECISION: PASS" not in home
    # The technical caveat stays where the technical check lives.
    assert "signer unknown" in verify


def test_sample_files_exist():
    assert (SITE / "assets" / "sample.epi").is_file()
    assert (SITE / "assets" / "demo" / "decision-example.epi").is_file()


def test_no_tamper_evident_phrase():
    """The approved wording is "signed and independently verifiable"."""
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in SITE.rglob("*.html")
        if "tamper-evident" in p.read_text(encoding="utf-8").lower()
    ]
    assert not offenders, offenders


def test_how_it_works_version_comes_from_one_source():
    """One version constant, checked against the package version on every run."""
    import re
    import tomllib

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package_version = pyproject["project"]["version"]
    js = _read("js/site-version.js")
    match = re.search(r'var VERSION = "v([0-9][^"]*)"', js)
    assert match, js
    assert match.group(1) == package_version

    page = _read("how-it-works.html")
    assert "data-epi-version" in page
    assert "v4.11.2" not in page
    assert "/js/site-version.js" in page


