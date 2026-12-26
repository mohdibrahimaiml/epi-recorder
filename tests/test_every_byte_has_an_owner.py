"""Every byte of a sealed file belongs to something signed, or to bookkeeping that says nothing.

A reader that follows the archive's directory never looks at the rest. A browser does: it shows
a file from its first byte. So bytes that nobody signed could show a page that nobody signed.
`epi verify`, the shared browser verifier, /verify and the page behind a link refuse the same files.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from epi_core.container import EPIContainer
from tests.helpers.altered_epi import make

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
BROWSER_ONLY = "bytes after the end of a packed part"  # Node unpacks such a part without a word


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, tuple[Path, bool]]:
    folder, out = tmp_path_factory.mktemp("bytes"), {}
    for good, made in zip((True, False), make(), strict=True):
        for i, (name, data) in enumerate(made.items()):
            path = folder / f"{'good' if good else 'bad'}{i:03d}.epi"
            path.write_bytes(data)
            out[name] = (path, good)
    assert sum(good for _, good in out.values()) >= 20 and len(out) >= 130
    return out


def test_epi_verify(files):
    wrong = []
    for name, (path, good) in files.items():
        try:
            intact, mismatches = EPIContainer.verify_integrity(path)
        except ValueError as refused:  # what stands in the file cannot be read as an .epi at all
            intact, mismatches = False, {"": str(refused)}
        if intact is not good:
            wrong.append((name, mismatches))
    assert wrong == []


def test_the_command_ends_with_an_error(files):
    from typer.testing import CliRunner

    from epi_cli.main import app

    names = ["with a page: bytes between two parts", "with a page: a wrong check sum", f"envelope: {BROWSER_ONLY}",
             "the page changed, and its copy in the header", "a page in front of a file sealed without one"]
    for name in names:
        result = CliRunner().invoke(app, ["verify", str(files[name][0])])
        assert result.exit_code == 1 and isinstance(result.exception, SystemExit), (name, result.output)
        assert "Traceback" not in result.output


CHECKER = """
import fs from 'node:fs';
globalThis.window = globalThis; globalThis.self = globalThis;
for (const f of ['jszip.min.js', 'epi-manifest-preimage.js', 'epi-verify-core.js']) (0, eval)(fs.readFileSync('website/js/' + f, 'utf8'));
for (const p of process.argv.slice(1)) {
  const r = await verifyEPI(new Blob([fs.readFileSync(p)]));
  console.log(JSON.stringify({ ok: r.integrity, signed: r.signature, why: r.mismatches.join('; ') || r.message }));
}"""


@pytest.mark.skipif(NODE is None, reason="node required")
def test_the_browser_verifier(files):
    asked = {name: made for name, made in files.items() if not name.endswith(BROWSER_ONLY)}
    done = subprocess.run([NODE, "--input-type=module", "-e", CHECKER, *(str(path) for path, _ in asked.values())],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=240, check=False)
    assert done.returncode == 0, done.stderr[-1500:]
    said = [json.loads(line) for line in done.stdout.splitlines()]
    assert [(name, answer) for (name, (_, good)), answer in zip(asked.items(), said, strict=True)
            if answer["ok"] is not good or (good and answer["signed"] is not True)] == []


@pytest.fixture(scope="module")
def site():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "website")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


# One of each kind. What the shared verifier says about the others is asked above.
SHOWN = [
    "with a page: untouched", "envelope: untouched", "sealed without a page", "envelope: a review with a tag, packed",
    "with a page: a review with a tag, in clear text", f"with a page: {BROWSER_ONLY}", f"envelope: {BROWSER_ONLY}",
    f"archive: {BROWSER_ONLY}", "with a page: bytes after the archive", "envelope: a comment of a part",
    "archive: bytes between two parts", "with a page: a wrong check sum", "with a page: another type",
    "envelope: a review with a tag, in clear text", "the page changed, and its copy in the header",
    "the page declared a part of the archive", "text in the header", "a page in front of a file sealed without one",
]


@pytest.mark.browser
@pytest.mark.parametrize("where", ["/verify/", "/t/acme-demo/"])
def test_the_pages(files, site, where):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            pytest.skip("no chromium available")
        page = browser.new_page(reduced_motion="reduce")
        page.goto(site + where, wait_until="domcontentloaded")
        if where != "/verify/":
            page.click("#gateBtn")
        fine = "hasn't been changed since it was sealed" if where == "/verify/" else "Exactly as it was signed"
        wrong = "(changed after|damaged or was changed|isn't an EPI)" if where == "/verify/" else "(was changed after it was signed)"
        for name in SHOWN:
            path, good = files[name]
            page.evaluate("() => { document.querySelector('#dropResult').innerHTML = ''; }")
            page.set_input_files("#fileInput", str(path))
            page.wait_for_function(
                "([fine, wrong]) => { const t = document.querySelector('#dropResult').textContent.replace(/\u2019/g, \"'\"); return t.includes(fine) || new RegExp(wrong).test(t); }",
                arg=[fine, wrong], timeout=20000)
            said = page.inner_text("#dropResult").replace("\u2019", "'")
            assert (fine in said) is good, (where, name, said[:300])
        browser.close()
