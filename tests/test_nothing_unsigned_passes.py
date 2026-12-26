"""A signed file that got a file or a field nobody signed does not pass, in any verifier.

The signature stays valid in all these cases, because it covers neither. So each
verifier has to notice by itself: `epi verify`, the shared browser verifier, the
/verify page and the small example in docs/epi-verifier.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from epi_core.container import EPIContainer, _written_since_4_2

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "assets" / "demo-banking-aml.epi"
NODE = shutil.which("node")

FIELDS = {
    "case_id": {"case_id": "CASE-1"},
    "record_kind": {"record_kind": "release"},
    "runtime_components": {"runtime_components": [{"name": "x"}]},
    "seal_chains": {"seal_chains": [{"seq": 9}]},
}
FILES = ["viewer.html", "notes.txt", "artifacts/approval.pdf", "review.json.bak", "manifest.json.old"]
LATER = ["review.json", "reviews/r1.json", "review_timestamps/r1.json", "artifacts/scitt/receipt.cbor"]


def _changed(tmp_path: Path, name: str, fields: dict | None = None, file: str | None = None) -> Path:
    """The sample with a field or a file added, and everything else as it was."""
    out = tmp_path / f"{name.replace('/', '_')}.epi"
    with zipfile.ZipFile(SAMPLE) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "manifest.json" and fields:
                data = json.dumps(json.loads(data) | fields).encode("utf-8")
            target.writestr(info, data)
        if file:
            target.writestr(file, b"added after the seal")
    return out


@pytest.fixture()
def tampered(tmp_path):
    cases = {f"manifest.json: {name}": _changed(tmp_path, name, fields) for name, fields in FIELDS.items()}
    return cases | {name: _changed(tmp_path, f"file {name}", file=name) for name in FILES}


CHAIN = {"seal_chain": {"ledger_id": "FAKE", "key_fingerprint": "x", "seq": 9}}


@pytest.fixture()
def genuine(tmp_path):
    later = {name: _changed(tmp_path, f"later {name}", file=name) for name in LATER}
    return {"sample": SAMPLE, "seal_chain": _changed(tmp_path, "chain", CHAIN)} | later


def test_epi_verify_names_what_nobody_signed(tampered, genuine):
    for name, path in tampered.items():
        ok, mismatches = EPIContainer.verify_integrity(path)
        assert not ok and name in mismatches, (name, mismatches)
    for name, path in genuine.items():
        assert EPIContainer.verify_integrity(path) == (True, {}), name


def test_an_unsigned_seal_chain_is_ignored(tmp_path):
    """`epi scitt register` with a second key used to leave one there, so it is not a sign of tampering."""
    assert EPIContainer.read_manifest(_changed(tmp_path, "chain", CHAIN)).seal_chain == EPIContainer.read_manifest(SAMPLE).seal_chain


def test_epi_verify_sees_a_field_that_reading_the_file_would_drop(tmp_path):
    with zipfile.ZipFile(SAMPLE) as archive:
        policy = json.loads(archive.read("manifest.json"))["policy"]
    path = _changed(tmp_path, "policy", {"policy": policy | {"approved_by_auditor": "yes"}})
    ok, mismatches = EPIContainer.verify_integrity(path)
    assert not ok and list(mismatches) == ["manifest.json: policy.approved_by_auditor"]


def test_a_signed_field_may_be_repeated_but_not_changed(tmp_path):
    """case_id lives in a file of its own. The same value at the top level says nothing new."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from epi_core.trust import sign_manifest

    folder = tmp_path / "work"
    EPIContainer.unpack(SAMPLE, folder)
    manifest = EPIContainer.read_manifest(SAMPLE).model_copy(update={"case_id": "CASE-7", "signature": None})
    sealed = tmp_path / "case.epi"
    key = Ed25519PrivateKey.generate()
    EPIContainer.pack(folder, manifest, sealed, signer_function=lambda current: sign_manifest(current, key, "test"),
                      generate_analysis=False, container_format="legacy-zip")
    assert EPIContainer.verify_integrity(sealed) == (True, {})
    for value, passes in (("CASE-7", True), ("CASE-8", False)):
        out = tmp_path / f"{value}.epi"
        with zipfile.ZipFile(sealed) as source, zipfile.ZipFile(out, "w") as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == "manifest.json":
                    data = json.dumps(json.loads(data) | {"case_id": value}).encode("utf-8")
                target.writestr(info, data)
        assert EPIContainer.verify_integrity(out)[0] is passes, value


@pytest.mark.parametrize("container", ["legacy-zip", "envelope-v2"])
def test_a_file_with_a_transparency_receipt_still_passes(tmp_path, monkeypatch, container):
    """Registering signs again, maybe with another key. Until 4.13.0 it wrote every field to the top level."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from epi_cli import scitt
    from epi_core.trust import sign_manifest

    monkeypatch.setattr(scitt, "scitt_governance_from_info", lambda info, issuer=None: {"service_url": "x"})
    first, second = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    folder, sealed = tmp_path / "work", tmp_path / "sealed.epi"
    EPIContainer.unpack(SAMPLE, folder)
    manifest = EPIContainer.read_manifest(SAMPLE).model_copy(
        update={"case_id": "CASE-7", "signature": None, "public_key": None})
    EPIContainer.pack(folder, manifest, sealed, signer_function=lambda current: sign_manifest(current, first, "test"),
                      generate_analysis=False, container_format=container)
    for key in (first, second):
        for writes_all in (False, True):
            if writes_all:
                monkeypatch.setattr(scitt, "manifest_storage_json", lambda m: m.model_dump_json(indent=2))
            out = tmp_path / f"registered-{key is first}-{writes_all}.epi"
            scitt._build_scitt_artifact(sealed, out, EPIContainer.read_manifest(sealed), b"s", b"r", None, key, "test")
            stored = json.loads(EPIContainer.read_member_text(out, "manifest.json"))
            assert (stored.get("case_id") == "CASE-7") is writes_all
            assert EPIContainer.verify_integrity(out) == (True, {})
            assert EPIContainer.read_manifest(out).case_id == "CASE-7"
        monkeypatch.undo()
        monkeypatch.setattr(scitt, "scitt_governance_from_info", lambda info, issuer=None: {"service_url": "x"})


def test_only_files_from_before_4_2_may_have_an_unlisted_viewer():
    for version, listed in {"4.2.0": True, "4.13.0": True, "v5.0": True, "10.0": True,
                            "4.1.0": False, "2.8.10": False, "": False, None: False}.items():
        assert _written_since_4_2(version) is listed, version


def _node(script: str, paths: list[Path]) -> list[dict]:
    done = subprocess.run([NODE, "--input-type=module", "-e", script, *map(str, paths)], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-1500:]
    return [json.loads(line) for line in done.stdout.splitlines()]


SHARED = """
import fs from 'node:fs';
globalThis.window = globalThis; globalThis.self = globalThis;
for (const f of ['js/jszip.min.js', 'js/epi-verify-core.js']) (0, eval)(fs.readFileSync('website/' + f, 'utf8'));
for (const p of process.argv.slice(1)) {
  const r = await verifyEPI(new Blob([fs.readFileSync(p)]));
  console.log(JSON.stringify({ ok: r.integrity, why: r.mismatches.join('; ') }));
}"""
EXAMPLE = """
import fs from 'node:fs';
globalThis.window = globalThis; globalThis.self = globalThis;
(0, eval)(fs.readFileSync('website/js/jszip.min.js', 'utf8'));
const code = fs.readFileSync('docs/epi-verifier/verify.js', 'utf8');
const { verifyEpi } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
for (const p of process.argv.slice(1)) {
  const r = await verifyEpi(new Uint8Array(fs.readFileSync(p)));
  console.log(JSON.stringify({ ok: r.integrity, why: r.error || r.mismatches.map((m) => m.path).join('; ') }));
}"""


@pytest.mark.skipif(NODE is None, reason="node required")
@pytest.mark.parametrize("script", [SHARED, EXAMPLE], ids=["shared", "docs-example"])
def test_the_browser_verifiers_name_it_too(script, tampered, genuine):
    for (name, _), result in zip(tampered.items(), _node(script, list(tampered.values())), strict=True):
        assert result["ok"] is False and name in result["why"], (name, result)
    for (name, _), result in zip(genuine.items(), _node(script, list(genuine.values())), strict=True):
        assert result == {"ok": True, "why": ""}, name


@pytest.mark.browser
def test_the_verify_page_says_the_file_was_changed(tampered, genuine):
    from playwright.sync_api import sync_playwright

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(ROOT / "website")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(args=["--no-sandbox"])
            except Exception:
                pytest.skip("no chromium available")
            for name, path in (tampered | genuine).items():
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/verify/", wait_until="domcontentloaded")
                page.set_input_files("#fileInput", str(path))
                page.wait_for_function("() => document.querySelector('#dropResult').textContent.includes('Signer key fingerprint')")
                shown = page.locator("#dropResult").text_content()
                assert ("This file was changed after it was sealed" in shown) is (name in tampered), (name, shown[:600])
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
