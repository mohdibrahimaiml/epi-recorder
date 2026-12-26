"""Browser: an approval request a person answered after sealing is not a gap.

The viewer said "GAPS (1)" in red on files `epi verify` passes: an agent never
answers its own request, so the answer is signed later and lies beside the
steps. A request nobody answered yet is waiting, not lost.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from tests.browser.test_viewer_display_honesty import _with_page

pytestmark = pytest.mark.browser

SAMPLE = Path(__file__).resolve().parents[2] / "website/assets/demo/prior-auth/prior-auth-record.epi"


def _answers_row(request, epi: Path, folder: Path) -> str:
    result = CliRunner().invoke(app, ["view", str(epi), "--extract", str(folder)])
    assert result.exit_code == 0, result.output
    manager, browser, page = _with_page(request.config)
    try:
        page.goto((folder / "viewer.html").as_uri(), wait_until="load")
        page.wait_for_function("() => /^(OK|GAPS|WAITING)/.test(document.getElementById('diag-completeness').innerText.trim())")
        return page.locator("#diag-completeness").inner_text().strip().upper()
    finally:
        browser.close()
        manager.__exit__(None, None, None)


def test_a_request_answered_after_sealing_is_fine(tmp_path, request):
    assert _answers_row(request, SAMPLE, tmp_path / "view") == "OK"


def test_a_request_without_an_answer_is_waiting(tmp_path, request):
    unanswered = tmp_path / "unanswered.epi"
    with zipfile.ZipFile(SAMPLE) as src, zipfile.ZipFile(unanswered, "w") as out:
        for info in src.infolist():
            if not info.filename.startswith("review"):
                out.writestr(info, src.read(info))
    assert _answers_row(request, unanswered, tmp_path / "view") == "WAITING FOR A PERSON (1)"
