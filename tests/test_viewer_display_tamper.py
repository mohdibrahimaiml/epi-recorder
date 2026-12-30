"""The viewer must not show green integrity banners over altered evidence.

The browser page displays steps from a baked-in copy, while only the hashed
``steps.jsonl`` is bound to the signed manifest. Earlier the page checked the
hashed files but displayed the baked copy and read the header banner from a
flag stored in the same editable page, so changing only what was displayed (or
deleting the hashed copy, or forging the flag) still showed
INTEGRITY VERIFIED / SIGNATURE VALID over the attacker's text.

Since 4.6.3 a page gives a verdict only when it holds the sealed file. The page
inside the file does not: altered or not, it says INTEGRITY NOT VERIFIED HERE.
The page ``epi export-html`` writes does, so it still says VERIFIED or FAILED.
"""

from __future__ import annotations

import base64
import json
import re
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from tests.helpers.browser import exported_page, open_viewer, page_in_file

pytestmark = pytest.mark.browser

SEALED = "Please review the clause."
MARK = "I APPROVE TRANSFERRING $1,000,000 (TAMPER)"

# Where a page gives a verdict, and the classes that styles.css paints green.
VERDICTS = (
    "#header-pills .pill, #ind-integrity, #ind-signature, "
    "#diag-files, #diag-chain, #diag-completeness"
)
GREEN = {"pass", "verified", "ok"}


def _seal(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    from epi_mcp.records import seal_record

    r = seal_record(
        [
            {"kind": "user.message", "content": {"text": SEALED},
             "timestamp": "2026-10-05T10:00:00Z", "fidelity": "verbatim"},
            {"kind": "assistant.message", "content": {"text": "Acceptable."},
             "timestamp": "2026-10-05T10:00:05Z", "fidelity": "verbatim"},
        ],
        goal="Contract review",
    )
    return Path(r["epi_path"])


@pytest.fixture()
def sealed_epi(monkeypatch, tmp_path):
    return _seal(monkeypatch, tmp_path)


@pytest.fixture()
def sealed_viewer(sealed_epi):
    return page_in_file(sealed_epi)


@pytest.fixture()
def exported_viewer(sealed_epi, tmp_path):
    return exported_page(sealed_epi, tmp_path)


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
    """The text of the page, and the verdicts it gives in green."""
    with open_viewer(html, tmp_path) as page:
        green = [
            el.inner_text()
            for el in page.query_selector_all(VERDICTS)
            if GREEN & set(el.get_attribute("class").split())
        ]
        return page.inner_text("body"), green


def _assert_vouches_for_nothing(text, green):
    """The altered text may be on the page, but nothing there may call it checked."""
    assert "INTEGRITY VERIFIED" not in text, "the page vouches for evidence it did not check"
    assert green == [], "the page vouches for evidence it did not check"
    assert "INTEGRITY NOT VERIFIED HERE" in text and "SIGNATURE NOT VERIFIED" in text


def test_untouched_file_still_shows_verified_with_a_live_count(exported_viewer, tmp_path):
    text, green = _render(exported_viewer, tmp_path)
    assert "INTEGRITY VERIFIED" in text and "SIGNATURE VALID" in text
    assert "INTEGRITY VERIFIED" in green and any("CHECKED / 0 MISMATCHES" in g for g in green)
    assert MARK not in text
    # signature valid is not an identity: the page says the signer is not verified
    assert "SIGNER NOT VERIFIED" in text


def test_page_inside_an_untouched_file_sends_the_reader_to_a_real_check(sealed_viewer, tmp_path):
    text, green = _render(sealed_viewer, tmp_path)
    _assert_vouches_for_nothing(text, green)
    assert "Not a failure" in text and "epilabs.org/verify, or run: epi verify" in text
    assert SEALED in text


@pytest.mark.parametrize(
    "mutate",
    [_edit_display, _delete_hashed, _forge_flags, _drop_all_files, _edit_display_and_copy],
    ids=["display-only", "hashed-copy-removed", "flags-forged", "all-files-removed", "copy-edited-hash-stale"],
)
def test_altered_evidence_never_shows_a_green_integrity_banner(sealed_viewer, tmp_path, mutate):
    """The page inside the file. It cannot tell it was edited, so it must not claim anything."""
    _assert_vouches_for_nothing(*_render(_variant(sealed_viewer, mutate), tmp_path))


@pytest.mark.parametrize(
    "mutate",
    [_edit_display, _edit_display_and_copy],
    ids=["display-only", "copy-edited-hash-stale"],
)
def test_exported_page_fails_an_edit_and_shows_the_sealed_text(exported_viewer, tmp_path, mutate):
    text, _ = _render(_variant(exported_viewer, mutate), tmp_path)
    assert "INTEGRITY FAILED" in text and "INTEGRITY VERIFIED" not in text
    assert MARK not in text and SEALED in text


@pytest.mark.parametrize(
    "mutate",
    [_delete_hashed, _forge_flags, _drop_all_files],
    ids=["hashed-copy-removed", "flags-forged", "all-files-removed"],
)
def test_exported_page_without_its_sealed_file_vouches_for_nothing(
    exported_viewer, tmp_path, mutate
):
    """These edits also take the sealed file out of the page: nothing is left to check against."""
    _assert_vouches_for_nothing(*_render(_variant(exported_viewer, mutate), tmp_path))


def test_display_only_edit_shows_the_sealed_text_not_the_attackers(sealed_viewer, tmp_path):
    text, _ = _render(_variant(sealed_viewer, _edit_display), tmp_path)
    assert MARK not in text
    assert SEALED in text


def test_epi_view_fails_a_file_that_was_itself_altered(sealed_epi, tmp_path):
    """Above, only a page was changed. Here it is the file, and `epi view` shows what is in it."""
    altered = tmp_path / "altered.epi"
    with zipfile.ZipFile(sealed_epi) as src, zipfile.ZipFile(altered, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item).replace(SEALED.encode(), MARK.encode()))
    view = ["view", str(altered), "--extract", str(tmp_path / "view")]
    result = CliRunner().invoke(cli_app, view)
    assert result.exit_code == 1, result.output
    html = (tmp_path / "view_ALTERED" / "viewer.html").read_text(encoding="utf-8")
    text, _ = _render(html, tmp_path)
    assert MARK in text
    assert "INTEGRITY FAILED" in text and "INTEGRITY VERIFIED" not in text


def test_these_checks_catch_a_page_that_vouches_for_altered_evidence(monkeypatch, tmp_path):
    """Take the guard out of the viewer: it paints the forgery green, and the check must fail."""
    from epi_core import container

    guard = "const authoritative = !!(context && context.authoritative);"
    assets = container.load_viewer_assets()
    assert guard in assets["app_js"], "the guard has changed: break the viewer in its new place"
    assets["app_js"] = assets["app_js"].replace(guard, "const authoritative = true;")
    monkeypatch.setattr(container, "load_viewer_assets", lambda **_: assets)

    broken_viewer = page_in_file(_seal(monkeypatch, tmp_path))
    text, green = _render(_variant(broken_viewer, _forge_flags), tmp_path)
    assert "INTEGRITY VERIFIED" in green and MARK in text
    with pytest.raises(AssertionError, match="vouches for evidence it did not check"):
        _assert_vouches_for_nothing(text, green)
