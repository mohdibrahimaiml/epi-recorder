from __future__ import annotations

import csv
import re
import zipfile
from pathlib import Path

from epi_core import __version__ as core_version


REPO_ROOT = Path(__file__).resolve().parent.parent
CURRENT_PUBLIC_DOCS = [
    REPO_ROOT / "README.md",
    REPO_ROOT / "docs" / "AGT-IMPORT-QUICKSTART.md",
    REPO_ROOT / "docs" / "CLI.md",
    REPO_ROOT / "docs" / "CONNECT.md",
    REPO_ROOT / "docs" / "EPI-CODEBASE-WALKTHROUGH.md",
    REPO_ROOT / "docs" / "EPI_MASTER_DOCUMENTATION.md",
    REPO_ROOT / "docs" / "FRAMEWORK-INTEGRATIONS-5-MINUTES.md",
    REPO_ROOT / "docs" / "POLICY.md",
    REPO_ROOT / "docs" / "PYTEST-AGENT-REGRESSIONS.md",
    REPO_ROOT / "docs" / "SELF-HOSTED-RUNBOOK.md",
    REPO_ROOT / "docs" / "SHARE-A-FAILURE.md",
    REPO_ROOT / "docs" / "index.html",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_current_public_docs_point_to_runtime_release():
    expected = f"v{core_version}"

    assert expected in _read(REPO_ROOT / "README.md")
    assert expected in _read(REPO_ROOT / "docs" / "CLI.md")
    assert expected in _read(REPO_ROOT / "docs" / "AGT-IMPORT-QUICKSTART.md")
    assert expected in _read(REPO_ROOT / "docs" / "EPI_MASTER_DOCUMENTATION.md")
    assert f"EPI Recorder {expected}" in _read(REPO_ROOT / "docs" / "index.html")
    assert f"Specification v{core_version}" in _read(REPO_ROOT / "docs" / "spec/EPI-SPEC.md")


def test_current_public_docs_have_no_stale_current_release_mentions():
    stale_markers = ("v3.0.3", "v3.0.2")

    offenders: list[str] = []
    for path in CURRENT_PUBLIC_DOCS:
        text = _read(path)
        if any(marker in text for marker in stale_markers):
            offenders.append(str(path))

    assert not offenders, f"Stale release markers found in current public docs: {offenders}"


def test_current_public_docs_describe_envelope_format():
    readme = _read(REPO_ROOT / "README.md")
    walkthrough = _read(REPO_ROOT / "docs" / "EPI-CODEBASE-WALKTHROUGH.md")
    spec = _read(REPO_ROOT / "docs" / "spec/EPI-SPEC.md")

    assert "Envelope v2" in readme and "polyglot HTML+ZIP" in readme
    assert 'E -->|"ZIP"| G["agent.epi"]' not in readme
    assert "binary envelope with a" in walkthrough
    assert "ZIP container with a defined layout." not in walkthrough
    assert "EPI1" in spec


def test_current_flagship_doc_has_no_mojibake():
    text = _read(REPO_ROOT / "docs" / "EPI_MASTER_DOCUMENTATION.md")
    mojibake_markers = (
        "\u00e2\u20ac\u0153",
        "\u00e2\u20ac",
        "\u00e2\u20ac\u2122",
        "\ufffd",
    )

    assert not any(marker in text for marker in mojibake_markers)


SUPPORT_PAGES = [
    REPO_ROOT / "SECURITY.md",
    REPO_ROOT / "docs" / "trust" / "VULNERABILITY-MANAGEMENT.md",
]


def _version_rule(path: Path) -> dict:
    """What a page says under "Supported versions": the table, the rule and the update command."""
    section = re.search(r"^## [^\n]*supported versions\n(.*?)(?=^## )", _read(path), re.I | re.M | re.S)
    assert section, f"{path.name} has no section 'Supported versions'"
    text = section.group(1)
    return {
        "versions": dict(re.findall(r"^\| ((?:< )?4\.\d+(?:\.x)?) +\| (?:[✅❌] )?(.+?) \|$", text, re.M)),
        "rule": re.findall(r"^- (.+)$", text, re.M),
        "update": re.findall(r"^pip install .+$", text, re.M),
    }


def test_both_security_pages_give_the_same_version_rule():
    """In 4.13.0 one page moved on and the other still called 4.12 supported."""
    security, patch_policy = (_version_rule(page) for page in SUPPORT_PAGES)

    assert security == patch_policy
    assert security["versions"] and security["rule"] and security["update"]


def test_the_current_version_is_in_the_supported_table():
    line = ".".join(core_version.split(".")[:2])

    for page in SUPPORT_PAGES:
        answer = _version_rule(page)["versions"].get(f"{line}.x", "missing")
        assert answer.startswith("Security fixes until "), f"{page.name}: {line}.x is {answer}"


def test_the_security_questionnaire_gives_the_same_version_rule():
    """Reviewers get this file on its own, so it must not name an older version."""
    trust = REPO_ROOT / "docs" / "trust"
    with (trust / "SECURITY-QUESTIONNAIRE.csv").open(encoding="utf-8-sig", newline="") as fh:
        answer = next(row["Explanation"] for row in csv.DictReader(fh) if row["ID"] == "VUL-06")
    until = {
        name: text.removeprefix("Security fixes until ")
        for name, text in _version_rule(SUPPORT_PAGES[0])["versions"].items()
        if text.startswith("Security fixes until ")
    }

    assert until
    for name, date in until.items():
        assert f"{name} gets security fixes until {date}" in answer
    with zipfile.ZipFile(trust / "SECURITY-QUESTIONNAIRE.xlsx") as book:
        excel = "".join(book.read(name).decode("utf-8") for name in book.namelist() if name.endswith(".xml"))
    assert answer in excel, "rebuild it with scripts/build_trust_pack.py"


def test_the_windows_installer_signing_story_agrees_everywhere():
    """Until signing is switched on, the FAQ, questionnaire and overview say so together."""
    faq = _read(REPO_ROOT / "website" / "faq" / "index.html")
    overview = _read(REPO_ROOT / "docs" / "trust" / "SECURITY-OVERVIEW.md")
    with (REPO_ROOT / "docs" / "trust" / "SECURITY-QUESTIONNAIRE.csv").open(encoding="utf-8-sig", newline="") as fh:
        dev05 = next(row for row in csv.DictReader(fh) if row["ID"] == "DEV-05")
    states = {
        "website FAQ says unsigned until SignPath approval": "unsigned until SignPath approval" in faq,
        "questionnaire says Partial with no Authenticode signature yet": (
            dev05["Answer (Yes / No / Partial / N/A / FILL)"] == "Partial"
            and "no Authenticode signature yet" in dev05["Explanation"]
        ),
        "security overview says signing is not switched on yet": "not switched on yet" in overview,
    }
    assert len(set(states.values())) == 1, f"installer signing answers disagree: {states}"


def test_the_trust_pack_pdfs_link_to_public_pages():
    """PDF readers must get working web links, never the build machine's temp folder."""
    trust = REPO_ROOT / "docs" / "trust" / "pdf"
    expected_counts = {"security-overview.pdf": 15, "zero-data-deployment.pdf": 6}
    base = "https://github.com/mohdibrahimaiml/epi-recorder/blob/main/"
    for name, expected in expected_counts.items():
        data = (trust / name).read_bytes()
        uris = [uri.decode("utf-8") for uri in re.findall(rb"/URI \((.*?)\)", data)]
        assert len(uris) == expected, f"{name}: expected {expected} links, found {len(uris)}"
        assert all(uri.startswith("https://") for uri in uris), f"{name}: local or broken link remains: {uris}"
        assert all("file:" not in uri and "C:" not in uri for uri in uris), f"{name}: local path remains: {uris}"
    security = (trust / "security-overview.pdf").read_bytes()
    for target in (
        "docs/trust/ZERO-DATA-DEPLOYMENT.md",
        "docs/VERIFICATION_CONTRACT.md",
        "docs/KEY-CUSTODY.md",
        "docs/AUDITORS-GUIDE.md",
        "docs/HUMAN-APPROVAL.md",
        "SECURITY.md",
        "CHALLENGE.md",
    ):
        assert f"{base}{target}".encode() in security, f"security-overview.pdf is missing the link to {target}"
    zero = (trust / "zero-data-deployment.pdf").read_bytes()
    for target in ("docs/WITNESS.md", "docs/CLOUD.md", "docs/STORAGE.md", "docs/THREAT_MODEL.md", "docs/FILE-SAFETY.md"):
        assert f"{base}{target}".encode() in zero, f"zero-data-deployment.pdf is missing the link to {target}"
