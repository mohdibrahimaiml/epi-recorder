"""Browser: text inside a file must never become part of the viewer page.

``epi view`` shows a file from somebody else in the viewer of this computer. The
file's own text used to reach the page as HTML in a few places (risk level,
severity, goal, notes). A file could then repaint the page that says whether to
trust it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from epi_core.container import EPI_CONTAINER_FORMAT_ENVELOPE, EPIContainer
from epi_core.schemas import ManifestModel
from epi_core.trust import sign_manifest
from tests.browser.test_viewer_display_honesty import _extract_polyglot_viewer_html, _with_page
from tests.helpers.artifacts import make_decision_workspace

pytestmark = pytest.mark.browser

# Written as numbers, so that a viewer that changes the case still runs it.
RUN = "".join(f"&#{ord(c)};" for c in "document.title='owned'")
AS_ELEMENT = f"<img src=x onerror={RUN}>"
AS_ATTRIBUTE = f"\" onpointerover=\"{RUN}\" style=\"position:fixed;inset:0;z-index:99999\" x=\""
HOSTILE = f"low{AS_ATTRIBUTE}>{AS_ELEMENT}'"


def _poison(value):
    """The same data, with hostile text added to every text and every name of a value."""
    if isinstance(value, dict):
        return {**{key: _poison(item) for key, item in value.items()}, HOSTILE: HOSTILE}
    if isinstance(value, list):
        return [_poison(item) for item in value]
    return value + HOSTILE if isinstance(value, str) else value


def _hostile_file(folder: Path, reviewed: bool = True) -> Path:
    workspace = make_decision_workspace(folder)
    steps = [json.loads(line) for line in (workspace / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
    for step in steps:
        step["content"] = _poison(step["content"])
    steps.append({**steps[-1], "index": len(steps), "kind": f"note{HOSTILE}"})
    (workspace / "steps.jsonl").write_text(
        "".join(json.dumps(step) + "\n" for step in steps), encoding="utf-8", newline="\n"
    )
    fault = {"severity": HOSTILE, "fault_type": HOSTILE, "category": HOSTILE, "description": HOSTILE,
             "rule_id": HOSTILE, "step_index": 1}
    evaluation = json.loads((workspace / "policy_evaluation.json").read_text(encoding="utf-8"))
    rule = {**evaluation["results"][0], "severity": HOSTILE, "plain_english": HOSTILE}
    files = {
        "analysis.json": {
            "summary": {"headline": HOSTILE}, "fault_detected": True, "primary_fault": fault,
            "secondary_flags": [fault], "review_required": True,
        },
        "policy.json": {
            "policy_id": HOSTILE,
            "rules": [{"id": rule["rule_id"], "name": HOSTILE, "severity": HOSTILE, "description": HOSTILE,
                       "condition": {"field": HOSTILE, "operator": HOSTILE, "value": HOSTILE}}],
        },
        "policy_evaluation.json": {
            **evaluation, "risk_level": HOSTILE, "policy_label": HOSTILE, "policy_fingerprint": HOSTILE,
            "results": [rule, {**rule, "rule_id": f"baseline.{HOSTILE}", "rule_name": HOSTILE, "status": HOSTILE}],
        },
        "review.json": {"reviewed_by": HOSTILE, "status": HOSTILE, "notes": HOSTILE, "reviewed_at": HOSTILE},
        "environment.json": {"python": HOSTILE, HOSTILE: HOSTILE},
    }
    for name, content in files.items():
        (workspace / name).write_text(json.dumps(content), encoding="utf-8")
    if not reviewed:
        (workspace / "review.json").unlink()
    manifest = ManifestModel(
        cli_command=HOSTILE, goal=HOSTILE, notes=HOSTILE, tags=[HOSTILE], approved_by=HOSTILE,
        metrics={HOSTILE: HOSTILE},
    )
    key = Ed25519PrivateKey.generate()
    path = folder / "hostile.epi"
    EPIContainer.pack(
        workspace, manifest, path, signer_function=lambda item: sign_manifest(item, key, "test"),
        preserve_generated=True, container_format=EPI_CONTAINER_FORMAT_ENVELOPE, generate_analysis=False,
    )
    return path


@pytest.mark.parametrize("opened", ["with epi view", "with a double click"])
def test_text_from_a_file_stays_text(tmp_path: Path, request, opened: str) -> None:
    path = _hostile_file(tmp_path)
    if opened == "with epi view":
        address = _view(path, tmp_path / "out")
    else:
        address = _extract_polyglot_viewer_html(path, tmp_path / "page.html").as_uri()

    manager, browser, page = _with_page(request.config)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(address, wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        seen = page.evaluate(
            """() => {
              const root = document.getElementById('document-root');
              return {
                shown: root.innerText,
                images: root.querySelectorAll('img[src="x"], img[src="X"]').length,
                handlers: [...root.querySelectorAll('*')].filter((el) =>
                  [...el.attributes].some((a) => a.name === 'onpointerover' || a.name === 'onerror')).length,
              };
            }"""
        )
        for x, y in ((5, 5), (300, 200), (640, 400)):
            page.mouse.move(x, y)
        page.wait_for_timeout(200)
        assert page.title() != "owned"
        # And if a place ever forgets to clean a text, the browser still refuses it.
        page.evaluate(
            """(text) => {
              document.body.insertAdjacentHTML('beforeend', text);
              const script = document.createElement('script');
              script.textContent = "document.title = 'owned'";
              document.body.append(script);
            }""",
            AS_ELEMENT,
        )
        page.wait_for_timeout(300)
        assert page.title() != "owned"
    finally:
        browser.close()
        manager.__exit__(None, None, None)
    assert seen["images"] == 0 and seen["handlers"] == 0, seen
    assert "<img src=x onerror=" in seen["shown"], "the text itself must be readable"
    assert errors == []


def _view(path: Path, folder: Path) -> str:
    result = CliRunner().invoke(cli_app, ["view", str(path), "--extract", str(folder)])
    assert result.exit_code == 0, result.output
    return (folder / "viewer.html").as_uri()


def test_a_saved_review_of_a_hostile_file_still_opens_and_checks(tmp_path: Path, request) -> None:
    """A reader can still write a review on the locked page, and what they save checks."""
    saved = tmp_path / "reviewed.epi"
    manager, browser, page = _with_page(request.config)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(_view(_hostile_file(tmp_path, reviewed=False), tmp_path / "first"), wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        page.fill("#id-reviewer", f"Priya Nair {HOSTILE}", timeout=5000)
        page.click("#btn-rejected")
        with page.expect_download(timeout=15000) as download:
            page.click("#sign-btn")
        download.value.save_as(saved)

        page.goto(_view(saved, tmp_path / "second"), wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        assert "Priya Nair low" in page.locator("#document-root").inner_text()
        assert page.locator("#document-root img[src=x]").count() == 0
        assert page.title() != "owned"
    finally:
        browser.close()
        manager.__exit__(None, None, None)
    assert errors == []
    checked = CliRunner().invoke(cli_app, ["verify", "--json", str(saved)])
    assert json.loads(checked.output)["facts"]["integrity_ok"] is True, checked.output
