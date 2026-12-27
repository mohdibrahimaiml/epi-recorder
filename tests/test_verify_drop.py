"""The public /verify/ drop zone works with a real drop, like a customer does.

Opens the real website/verify/ page in Chromium and dispatches a genuine
`drop` event carrying a real file (via DataTransfer) onto the drop zone —
the same handler a customer's drag-and-drop hits. The existing
set_input_files tests only drive the click-to-choose path; nothing until now
executed the drop path, so a broken drop handler would pass every test.
Browser-marked like the other site tests.
"""

from __future__ import annotations

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

REPO = Path(__file__).resolve().parents[1]
SAMPLE_URL = "/assets/sample.epi"

DROP_JS = """(async (url, mutate) => {
  const buf = await (await fetch(url)).arrayBuffer();
  let blob;
  let name = 'case.epi';
  if (mutate === 'text') {
    blob = new Blob(['hello, not an epi file'], { type: 'text/plain' });
    name = 'notes.txt';
  } else {
    const bytes = new Uint8Array(buf);
    if (mutate === 'viewer') {
      const text = new TextDecoder().decode(bytes.slice(0, 4096));
      const i = text.indexOf('<html');
      if (i < 0) return 'no-viewer-marker';
      bytes[i + 1] ^= 0x20;
    }
    blob = new Blob([bytes], { type: 'application/octet-stream' });
  }
  const dt = new DataTransfer();
  dt.items.add(new File([blob], name));
  const dz = document.getElementById('dropZoneEl');
  dz.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
  return 'dropped';
})"""


@pytest.fixture()
def site():
    handler = partial(SimpleHTTPRequestHandler, directory=str(REPO / "website"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            pytest.skip("no chromium available")
        yield b
        b.close()


def _drop(pg, mutate=None) -> str:
    return pg.evaluate(DROP_JS + (f'("{SAMPLE_URL}", "{mutate}")' if mutate else f'("{SAMPLE_URL}")'))


def _resigned_sample(tmp_path: Path):
    """Re-sign the shipped sample with a different key, as an attacker would."""
    import copy
    import shutil

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from epi_core.container import EPIContainer
    from epi_core.keys import key_fingerprint
    from epi_core.trust import sign_manifest

    source = REPO / "website" / "assets" / "sample.epi"
    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    workspace = tmp_path / "ws"
    EPIContainer.unpack(source, workspace)
    shutil.rmtree(workspace / "artifacts" / "notarization", ignore_errors=True)
    manifest = EPIContainer.read_manifest(source)
    target = tmp_path / "resigned.epi"
    EPIContainer.pack(
        workspace,
        copy.deepcopy(manifest),
        target,
        signer_function=lambda current: sign_manifest(current, key, "attacker"),
        preserve_generated=True,
        generate_analysis=False,
    )
    public_hex = key.public_key().public_bytes_raw().hex()
    return target, key_fingerprint(public_hex)


def test_resigned_file_shows_a_different_signer_fingerprint(
    site, browser, tmp_path: Path
) -> None:
    forged, forged_fingerprint = _resigned_sample(tmp_path)
    genuine = REPO / "website" / "assets" / "sample.epi"
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.set_input_files("#fileInput", str(genuine))
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent"
            ".includes('Signer key fingerprint:')",
            timeout=30000,
        )
        genuine_text = pg.locator("#dropResult").inner_text()
        assert "Signer key fingerprint:" in genuine_text, genuine_text[:800]
        assert forged_fingerprint not in genuine_text, genuine_text[:800]

        pg.set_input_files("#fileInput", str(forged))
        pg.wait_for_function(
            "fp => document.querySelector('#dropResult').textContent.includes(fp)",
            arg=forged_fingerprint,
            timeout=30000,
        )
        # The fingerprint must be visible without expanding Details.
        forged_text = pg.locator("#dropResult").inner_text()
        assert f"Signer key fingerprint: {forged_fingerprint}" in forged_text
        assert (
            "Compare this with the fingerprint your sender reads to you. "
            "A different fingerprint means a different signer."
        ) in forged_text
    finally:
        ctx.close()


def test_genuine_file_dropped_on_verify_page(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert _drop(pg) == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.length > 20",
            timeout=30000,
        )
        text = pg.locator("#dropResult").inner_text()
        assert "hasn't been changed since it was sealed" in text, text[:500]
        # What the AI did is shown up front, read from the sealed steps.
        assert "WHAT THE AI DID" in text, text[:500]
        pg.locator("#dropResult summary", has_text="Details").click()
        pg.wait_for_selector("#dropResult >> text=Signature:", timeout=10000)
        full = pg.locator("#dropResult").inner_text()
        assert "Signature: VALID" in full, full[:800]
        assert "was changed after it was sealed" not in text, text[:500]
        assert "INVALID" not in full, full[:800]
    finally:
        ctx.close()


def test_tampered_file_dropped_on_verify_page(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert _drop(pg, "viewer") == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.length > 20",
            timeout=30000,
        )
        text = pg.locator("#dropResult").inner_text()
        assert "was changed after it was sealed" in text, text[:500]
        assert "hasn't been changed since it was sealed" not in text, text[:500]
    finally:
        ctx.close()


def test_non_epi_file_dropped_on_verify_page(site, browser) -> None:
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert _drop(pg, "text") == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.length > 20",
            timeout=30000,
        )
        text = pg.locator("#dropResult").inner_text()
        assert "isn't an EPI evidence file" in text, text[:500]
    finally:
        ctx.close()

APPROVED_URL = "/assets/demo/demo-insurance-claim-adjudication.epi"


def test_a_human_approved_file_is_not_reported_as_tampered(site, browser) -> None:
    """An approved file carries review_timestamps/ (the RFC 3161 token added by
    `epi review approve` after sealing). The browser's allowlist must know that
    prefix, or every properly signed approval reads as "changed after sealing" -
    the worst possible thing to tell a customer about their own claim.
    """
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert pg.evaluate(DROP_JS + f'("{APPROVED_URL}")') == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.length > 20",
            timeout=30000,
        )
        text = pg.locator("#dropResult").inner_text()
        assert "hasn't been changed since it was sealed" in text, text[:600]
        assert "was changed after it was sealed" not in text, text[:600]
        assert "Extra file" not in text, text[:800]
        # The approval the human signed is shown, not hidden.
        assert "Human approval" in text or "APPROVED" in text, text[:800]
    finally:
        ctx.close()


def test_change_one_byte_really_breaks_the_loaded_file(site, browser) -> None:
    """The page says the checker rejected the changed file, so it must have.

    It used to change byte 200. In a file without a built-in viewer, which is
    what the recorder makes by default, that is a zip field nobody reads: the
    page said "rejected" beside "hasn't been changed since it was sealed".
    """
    pg = browser.new_page()
    try:
        pg.goto(site + "/verify/?demo=approval")
        pg.wait_for_selector("text=hasn't been changed since it was sealed", timeout=15000)
        pg.click("#tamperLoadedFileBtn")
        pg.wait_for_selector("text=/changed after (it was sealed|sealing)/", timeout=15000)
        assert pg.locator("text=hasn't been changed since it was sealed").count() == 0
        assert "Flipped 1 byte" in pg.inner_text("#tamperLabStatus")
        pg.click("#restoreLoadedFileBtn")
        pg.wait_for_selector("text=hasn't been changed since it was sealed", timeout=15000)
    finally:
        pg.close()


RESULT_ON_SCREEN = """() => {
    const top = document.getElementById("dropResult").getBoundingClientRect().top;
    const menu = document.getElementById("site-navbar").getBoundingClientRect().bottom;
    return top > menu - 2 && top < innerHeight / 2;
}"""


@pytest.mark.parametrize("sample", ["A decision a person signed", "A payment an AI made alone"])
@pytest.mark.parametrize("width", [390, 1280])
def test_every_answer_comes_onto_the_screen(site, browser, sample, width) -> None:
    """The buttons stand away from the result. Without a move, nothing seems to happen."""
    pg = browser.new_page(viewport={"width": width, "height": 800})
    try:
        pg.goto(site + "/verify/")
        pg.click(f"text={sample}")
        pg.wait_for_selector("text=hasn't been changed since it was sealed", timeout=15000)
        pg.wait_for_function(RESULT_ON_SCREEN, timeout=5000)
        why_amber = "Our samples come out amber, not green."
        assert why_amber in pg.inner_text("#dropResult")
        pg.click("#tamperLoadedFileBtn")
        pg.wait_for_selector("#dropResult >> text=/changed after (it was sealed|sealing)/", timeout=15000)
        pg.wait_for_function(RESULT_ON_SCREEN, timeout=5000)
        assert why_amber not in pg.inner_text("#dropResult")
        assert "DAMAGED" in pg.inner_text("#chk1"), "the list beside it has to say so too"
    finally:
        pg.close()


def test_a_click_in_the_result_does_not_ask_for_a_file(site, browser) -> None:
    """The result lies inside the box that asks for a file when somebody clicks it."""
    pg = browser.new_page()
    asked: list[object] = []
    pg.on("filechooser", lambda chooser: asked.append(chooser))
    try:
        pg.goto(site + "/verify/?demo=approval")
        pg.click("text=Tom Becker approved with changes", timeout=15000)
        details = pg.locator("#dropResult summary", has_text="Details")
        details.click()
        assert details.evaluate("summary => summary.parentElement.open")
        details.press("Enter")
        assert not details.evaluate("summary => summary.parentElement.open"), "the keyboard has to work too"
        with pg.expect_download() as sample:
            pg.click("text=download a sample")
        assert sample.value.suggested_filename == "demo-approval-refund.epi"
        with pg.expect_file_chooser():
            pg.click("text=Drop .epi file here")
        assert len(asked) == 1, "only the box itself asks for a file"
    finally:
        pg.close()


def test_the_demo_link_shows_a_signed_decision_and_loads_nothing_else(site, browser) -> None:
    """/approvals links to one signed decision. An address in the link is never loaded."""
    pg = browser.new_page()
    asked: list[str] = []
    pg.on("request", lambda request: asked.append(request.url))
    try:
        pg.goto(site + "/verify/?demo=approval")
        pg.wait_for_selector("text=Tom Becker approved with changes", timeout=15000)
        shown = pg.inner_text("main")
        assert "opened 1 of 1 documents" in shown and "Then it ran." in shown
        for other in ("?demo=https://example.com/x.epi", "?demo=approval-x", "?demo=../../x"):
            asked.clear()
            pg.goto(site + "/verify/" + other)
            pg.wait_for_timeout(500)
            assert not [url for url in asked if url.split("?")[0].endswith(".epi")], other
    finally:
        pg.close()


def test_reader_can_confirm_the_signer_and_reach_green(site, browser) -> None:
    """A non-Python reviewer confirms the fingerprint in the browser and gets green."""
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(site + "/verify/", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert _drop(pg) == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.includes('Signer key fingerprint:')",
            timeout=30000,
        )
        text = pg.locator("#dropResult").inner_text()
        assert "hasn't been changed since it was sealed" in text
        assert "We can't confirm WHO sealed it" in text
        assert not pg.locator("#chk5").evaluate("el => el.classList.contains('pass')")
        assert not pg.locator("#dropZoneEl").evaluate("el => el.classList.contains('seal-ok')")

        pg.click('#dropResult [data-do="confirm-signer"]')
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.includes('you confirmed whose key sealed it')",
            timeout=10000,
        )
        assert pg.locator("#chk5").evaluate("el => el.classList.contains('pass')")
        assert pg.locator("#dropZoneEl").evaluate("el => el.classList.contains('seal-ok')")
        stored = pg.evaluate("() => Object.keys(JSON.parse(localStorage.getItem('epi-verify-confirmed-keys') || '{}'))")
        assert any(len(k.replace(' ', '')) == 16 for k in stored), stored

        # The same browser recognises the same key on the next visit.
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector("#dropZoneEl", timeout=15000)
        assert _drop(pg) == "dropped"
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.includes('you confirmed whose key sealed it')",
            timeout=30000,
        )
        pg.click('#dropResult [data-do="unconfirm-signer"]')
        pg.wait_for_function(
            "() => document.querySelector('#dropResult').textContent.includes(\"We can't confirm WHO sealed it\")",
            timeout=10000,
        )
        assert not pg.locator("#chk5").evaluate("el => el.classList.contains('pass')")
    finally:
        ctx.close()


def test_demo_sample_link_matches_the_demo_on_screen(site, browser) -> None:
    pg = browser.new_page()
    try:
        for demo, name in (
            ("approval", "demo-approval-refund.epi"),
            ("permission", "demo-permission-payment.epi"),
            ("claim", "naic-claim-override.epi"),
        ):
            pg.goto(f"{site}/verify/?demo={demo}", wait_until="domcontentloaded")
            pg.wait_for_function(
                "(want) => (document.querySelector('#dropZoneEl a[download]') || {}).getAttribute"
                " && document.querySelector('#dropZoneEl a[download]').getAttribute('href').endsWith(want)",
                arg=name,
                timeout=15000,
            )
    finally:
        pg.close()


def test_demo_claim_shows_the_clean_approval_summary(site, browser) -> None:
    import re

    pg = browser.new_page()
    try:
        pg.goto(site + "/verify/?demo=claim", wait_until="domcontentloaded")
        pg.wait_for_selector("text=Signed approval (approve)", timeout=20000)
        text = pg.locator("#dropResult").inner_text()
        assert "This browser has no pinned approver list" in text
        assert "APPROVER NOT TRUSTED" not in text
        assert not re.search(r"[0-9a-f]{64}", text), text[:800]
        assert 'epi approvers add <file>.epi --name "<approver>"' in text
    finally:
        pg.close()
