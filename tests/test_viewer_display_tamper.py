"""The viewer must not show green integrity banners over altered evidence.

The browser page displays steps from a baked-in copy, while only the hashed
``steps.jsonl`` is bound to the signed manifest. Earlier the page checked the
hashed files but displayed the baked copy and read the header banner from a
flag stored in the same editable page, so changing only what was displayed (or
deleting the hashed copy, or forging the flag) still showed
INTEGRITY VERIFIED / SIGNATURE VALID over the attacker's text.

Two pages show a record. The one inside the file can be edited by whoever holds the file, so it
gives no verdict at all. The one from ``epi view`` holds the whole file and checks it.
"""

from __future__ import annotations

import base64
import json
import re
import zipfile

import pytest

from tests.helpers.viewer_page import launch_chromium, page_of_epi_view

MARK = "I APPROVE TRANSFERRING $1,000,000 (TAMPER)"


@pytest.fixture()
def sealed(monkeypatch, tmp_path):
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    from epi_mcp.records import seal_record

    r = seal_record(
        [
            {"kind": "user.message", "content": {"text": "Please review the clause."},
             "timestamp": "2026-10-05T10:00:00Z", "fidelity": "verbatim"},
            {"kind": "assistant.message", "content": {"text": "Acceptable."},
             "timestamp": "2026-10-05T10:00:05Z", "fidelity": "verbatim"},
        ],
        goal="Contract review",
    )
    return r["epi_path"]


@pytest.fixture()
def sealed_viewer(sealed):
    """The page inside the file."""
    return zipfile.ZipFile(sealed).read("viewer.html").decode("utf-8")


@pytest.fixture()
def checking_viewer(sealed):
    """The page from ``epi view``."""
    return page_of_epi_view(sealed)


def _variant(html, mutate):
    m = re.search(r'(<script id="epi-preloaded-cases" type="application/json">)(.*?)(</script>)', html, re.S)
    data = json.loads(m.group(2))
    mutate(data["cases"][0])
    return html[: m.start(2)] + json.dumps(data) + html[m.end(2):]


def _edit_display(c):
    c["steps"][0]["content"]["text"] = MARK


def _delete_hashed(c):
    _edit_display(c)
    c["files"].pop("steps.jsonl", None)
    c.pop("archive_base64", None)


def _forge_flags(c):
    _delete_hashed(c)
    c["integrity"] = {"ok": True, "checked": 8, "mismatches": []}


def _drop_all_files(c):
    _forge_flags(c)
    c["files"] = {}


def _edit_display_and_copy(c):
    _edit_display(c)
    c["files"]["steps.jsonl"] = base64.b64encode(
        ("\n".join(json.dumps(s) for s in c["steps"]) + "\n").encode()
    ).decode()


def _render(html, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    path = tmp_path / "v.html"
    path.write_text(html, encoding="utf-8")
    with sync_api.sync_playwright() as p:
        browser = launch_chromium(p)
        page = browser.new_page()
        page.goto(path.as_uri())
        # The viewer hides its boot overlay only after the verification pass;
        # read the verdict then, never on a fixed sleep.
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=20000)
        text = page.inner_text("body")
        browser.close()
    return text


CHANGES = pytest.mark.parametrize(
    "mutate",
    [_edit_display, _delete_hashed, _forge_flags, _drop_all_files, _edit_display_and_copy],
    ids=["display-only", "hashed-copy-removed", "flags-forged", "all-files-removed", "copy-edited-hash-stale"],
)


def _gives_no_verdict(text):
    return (
        "INTEGRITY NOT VERIFIED HERE" in text
        and "SIGNATURE NOT VERIFIED" in text
        and "INTEGRITY VERIFIED" not in text
        and "SIGNATURE VALID" not in text
    )


def test_untouched_file_is_verified_by_the_page_that_can_check_it(checking_viewer, tmp_path):
    text = _render(checking_viewer, tmp_path)
    assert "INTEGRITY VERIFIED" in text and "SIGNATURE VALID" in text
    assert MARK not in text
    # signature valid is not an identity: the page says the signer is not verified
    assert "SIGNER NOT VERIFIED" in text


def test_the_page_inside_the_file_gives_no_verdict(sealed_viewer, tmp_path):
    assert _gives_no_verdict(_render(sealed_viewer, tmp_path))


@CHANGES
def test_altered_evidence_never_looks_verified_in_the_page_inside_the_file(sealed_viewer, tmp_path, mutate):
    assert _gives_no_verdict(_render(_variant(sealed_viewer, mutate), tmp_path))


def test_a_changed_display_fails_in_the_page_that_can_check_it(checking_viewer, tmp_path):
    text = _render(_variant(checking_viewer, _edit_display), tmp_path)
    assert "INTEGRITY FAILED" in text and "INTEGRITY VERIFIED" not in text
    assert MARK not in text


@CHANGES
def test_altered_evidence_never_looks_verified_when_the_whole_file_is_taken_out(
    checking_viewer, tmp_path, mutate
):
    """Without the file inside it, this page cannot check anything either, and says so."""

    def without_the_file(case):
        mutate(case)
        case.pop("archive_base64", None)

    text = _render(_variant(checking_viewer, without_the_file), tmp_path)
    assert "INTEGRITY VERIFIED" not in text and "SIGNATURE VALID" not in text


def test_display_only_edit_shows_the_sealed_text_not_the_attackers(sealed_viewer, tmp_path):
    text = _render(_variant(sealed_viewer, _edit_display), tmp_path)
    assert MARK not in text
    assert "Please review the clause." in text
