"""SCITT pinning: verify must never fetch/trust a file-chosen service key.

A receipt counts as verified only against a locally pinned service key
(`epi scitt trust`). Unpinned -> NOT CHECKED (transparency_ok None, no trust
upgrade, no network). Pinned-but-wrong-key -> FAILED. All tests offline:
a socket guard records any connection attempt during verify commands.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import threading
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from epi_cli.main import app as main_app
from epi_cli.scitt import app as scitt_app
from epi_core.container import EPIContainer
from epi_core.schemas import ManifestModel
from epi_core.scitt import create_scitt_statement, scitt_governance_from_info
from epi_core.scitt_trust import pin_scitt_service, normalize_service_url
from epi_core.time_utils import utc_now
from epi_core.trust import sign_manifest
from tests.helpers.mock_scitt_service import MockSCITTService

runner = CliRunner()


@pytest.fixture
def signing_key():
    return Ed25519PrivateKey.generate()


@pytest.fixture
def pins_path(tmp_path: Path, monkeypatch):
    path = tmp_path / "trusted_scitt_services.json"
    monkeypatch.setenv("EPI_TRUSTED_SCITT_SERVICES", str(path))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted-keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    # Disable the (separate, pre-existing) remote trust-registry fetch so the
    # socket guard asserts zero connections overall, not just zero SCITT ones.
    monkeypatch.setenv("EPI_TRUSTED_REGISTRY_URL", "")
    return path


def _make_scitt_file(tmp_path, signing_key, *, service_url, receipt_service=None, signer_name="test"):
    """Seal a minimal artifact and embed a statement+receipt for service_url."""
    receipt_service = receipt_service or MockSCITTService()
    source_dir = tmp_path / "source"
    source_dir.mkdir(exist_ok=True)
    (source_dir / "steps.jsonl").write_text('{"index":0}\n')
    manifest = sign_manifest(
        ManifestModel(
            workflow_id=uuid4(), created_at=utc_now(), cli_command="python test.py",
            file_manifest={"steps.jsonl": "abc123"},
        ),
        signing_key, key_name=signer_name,
    )
    epi_path = tmp_path / "artifact.epi"
    EPIContainer.pack(source_dir, manifest, epi_path,
                      signer_function=lambda m: sign_manifest(m, signing_key, signer_name))
    sealed = EPIContainer.read_manifest(epi_path)
    statement = create_scitt_statement(sealed, signing_key, issuer="test")
    receipt, info = receipt_service.register(statement)
    gov = scitt_governance_from_info(info, issuer="test")
    gov["service_url"] = service_url

    work = tmp_path / "work"
    EPIContainer.unpack(epi_path, work)
    scitt_dir = work / "artifacts" / "scitt"
    scitt_dir.mkdir(parents=True, exist_ok=True)
    (scitt_dir / "statement.cbor").write_bytes(statement)
    (scitt_dir / "receipt.cbor").write_bytes(receipt)
    updated_dict = sealed.model_dump(mode="json")
    if not isinstance(updated_dict.get("governance"), dict):
        updated_dict["governance"] = {}
    updated_dict["governance"]["scitt"] = gov
    updated = sign_manifest(ManifestModel(**updated_dict), signing_key, signer_name)
    (work / "manifest.json").write_text(updated.model_dump_json(indent=2), encoding="utf-8")
    payload_zip = tmp_path / "payload.zip"
    with zipfile.ZipFile(payload_zip, "w", zipfile.ZIP_DEFLATED) as zf_out:
        zf_out.write(work / "mimetype", "mimetype", compress_type=zipfile.ZIP_STORED)
        for path in sorted(work.rglob("*")):
            if not path.is_file():
                continue
            arc = str(path.relative_to(work)).replace("\\", "/")
            if arc == "mimetype":
                continue
            zf_out.write(path, arc, compress_type=zipfile.ZIP_DEFLATED)
    EPIContainer._write_artifact_from_payload(
        payload_zip, epi_path,
        container_format=EPIContainer.detect_container_format(epi_path),
        manifest=updated,
    )
    shutil.rmtree(work, ignore_errors=True)
    return epi_path, receipt_service


@pytest.fixture
def no_network(monkeypatch):
    attempts: list[str] = []
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        attempts.append(f"connect {address}")
        raise AssertionError(f"verify attempted a network connection to {address}")

    def guarded_urlopen(url, *args, **kwargs):
        attempts.append(f"urlopen {url}")
        raise AssertionError(f"verify attempted urlopen({url!r})")

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)
    yield attempts
    monkeypatch.setattr(socket.socket, "connect", real_connect)


def _verify_json(path: Path, *extra: str):
    result = runner.invoke(main_app, ["verify", str(path), "--json", *extra])
    text = result.output or ""
    return result, json.loads(text[text.find("{"): text.rfind("}") + 1])


def test_verify_never_fetches_unpinned_service(tmp_path, signing_key, pins_path, no_network):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://attacker.example.com"
    )
    for label, args in [
        ("verify", ["verify", str(epi_path)]),
        ("verify-json", ["verify", str(epi_path), "--json"]),
        ("verify-offline", ["verify", str(epi_path), "--offline"]),
        ("verify-strict", ["verify", str(epi_path), "--policy", "strict"]),
        ("scitt-verify", ["scitt", "verify", str(epi_path)]),
    ]:
        result = runner.invoke(main_app, args)
        assert no_network == [], f"{label}: network attempts {no_network}"
        assert "GET /keys" not in result.output


def test_unpinned_service_is_not_checked_and_stays_low(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://attacker.example.com"
    )
    result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is None
    assert report["facts"]["scitt_service_trusted"] is False
    assert report["trust_level"] == "LOW"
    text_result = runner.invoke(main_app, ["verify", str(epi_path), "-v"])
    assert "NOT CHECKED" in text_result.output
    # Ordinary URLs print unchanged (escaping must not mangle them).
    assert re.search(r"epi scitt trust https://attacker\.example\.com", text_result.output)
    assert "VERIFIED (SCITT" not in text_result.output


def test_pinned_service_verifies_and_upgrades(tmp_path, signing_key, pins_path):
    epi_path, svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://scitt.example.com"
    )
    pin_scitt_service("https://scitt.example.com", svc.get_public_key_hex(), name="Example SCITT")
    _result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is True
    assert report["facts"]["scitt_service_trusted"] is True
    assert report["facts"]["scitt_service_name"] == "Example SCITT"
    assert report["trust_level"] == "MEDIUM"
    text_result = runner.invoke(main_app, ["verify", str(epi_path), "-v"])
    assert "VERIFIED (SCITT, Example SCITT)" in text_result.output


def test_pinned_wrong_key_fails_transparency(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://scitt.example.com"
    )
    other = MockSCITTService()
    pin_scitt_service("https://scitt.example.com", other.get_public_key_hex(), name="Wrong Key Service")
    result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is False
    assert report["facts"]["scitt_service_trusted"] is True
    assert report["trust_level"] == "LOW"
    # QA-005: a forged receipt for a pinned service FAILs the decision (not WARN).
    assert report["decision"]["status"] == "FAIL"
    assert "SCITT_RECEIPT_INVALID" in report["decision"]["failure_codes"]
    assert "pinned" in report["decision"]["reason"]
    assert result.exit_code == 1, result.output
    strict = runner.invoke(main_app, ["verify", str(epi_path), "--policy", "strict"])
    assert strict.exit_code == 1, strict.output
    text_result = runner.invoke(main_app, ["verify", str(epi_path)])
    assert "Transparency receipt invalid" in text_result.output


def test_pinned_wrong_key_permissive_still_passes(tmp_path, signing_key, pins_path):
    # PERMISSIVE is integrity-only by design (documented): transparency never
    # changes a permissive verdict.
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://scitt.example.com"
    )
    other = MockSCITTService()
    pin_scitt_service("https://scitt.example.com", other.get_public_key_hex(), name="Wrong Key Service")
    result, report = _verify_json(epi_path, "--policy", "permissive")
    assert report["facts"]["transparency_ok"] is False
    assert report["decision"]["status"] == "PASS"
    assert result.exit_code == 0, result.output


def test_unpinned_service_decision_unchanged_by_transparency(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://attacker.example.com"
    )
    _result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is None
    assert report["decision"]["status"] != "FAIL"
    assert "SCITT_RECEIPT_INVALID" not in report["decision"]["failure_codes"]


def test_pinned_correct_key_no_transparency_failure(tmp_path, signing_key, pins_path):
    epi_path, svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://scitt.example.com"
    )
    pin_scitt_service("https://scitt.example.com", svc.get_public_key_hex(), name="Example SCITT")
    _result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is True
    # No FAIL from transparency. (This minimal fixture has no step chain, so
    # the standard decision is WARN for that unrelated, pre-existing reason.)
    assert report["decision"]["status"] != "FAIL"
    assert "SCITT_RECEIPT_INVALID" not in report["decision"]["failure_codes"]


def test_local_self_issued_receipt_decision_unchanged(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="local"
    )
    _result, report = _verify_json(epi_path)
    assert report["facts"]["scitt_self_issued"] is True
    assert report["facts"]["transparency_ok"] is None
    assert report["decision"]["status"] != "FAIL"
    assert "SCITT_RECEIPT_INVALID" not in report["decision"]["failure_codes"]


def test_scitt_verify_pinned_wrong_key_exits_1(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://scitt.example.com"
    )
    other = MockSCITTService()
    pin_scitt_service("https://scitt.example.com", other.get_public_key_hex(), name="Wrong Key Service")
    result = runner.invoke(main_app, ["scitt", "verify", str(epi_path)])
    assert result.exit_code == 1, result.output
    assert "signature invalid" in result.output


def test_pin_does_not_leak_across_hosts(tmp_path, signing_key, pins_path):
    epi_path, svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://b.example.com/scitt"
    )
    pin_scitt_service("https://a.example.com/scitt", svc.get_public_key_hex(), name="A")
    _result, report = _verify_json(epi_path)
    assert report["facts"]["scitt_service_trusted"] is False
    assert report["facts"]["transparency_ok"] is None


def test_url_normalisation_matches_case_and_trailing_slash_but_not_scheme(tmp_path, signing_key, pins_path):
    assert normalize_service_url("HTTPS://Host.Example/") == "https://host.example"
    assert normalize_service_url("https://host.example") == "https://host.example"
    assert normalize_service_url("http://host.example") != normalize_service_url("https://host.example")

    epi_path, svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://host.example"
    )
    pin_scitt_service("HTTPS://Host.Example/", svc.get_public_key_hex(), name="H")
    _r, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is True


def test_scitt_verify_unpinned_is_not_checked_not_failed(tmp_path, signing_key, pins_path):
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://attacker.example.com"
    )
    result = runner.invoke(main_app, ["scitt", "verify", str(epi_path)])
    assert result.exit_code == 0, result.output
    assert "NOT CHECKED" in result.output
    assert "signature verified (Ed25519)" not in result.output


def test_fetch_trust_requires_fingerprint_and_refuses_remote_http(tmp_path, pins_path):
    # Remote plain-http fetch is refused before any network use.
    refused = runner.invoke(scitt_app, [
        "trust", "http://attacker.example.com", "--name", "Evil", "--fetch",
        "--fingerprint", "0000",
    ])
    assert refused.exit_code == 1
    assert "non-HTTPS" in refused.output

    service = MockSCITTService()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: D102
            pass

        def do_GET(self):  # noqa: N802
            body = json.dumps({"public_key": service.get_public_key_hex()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        # No fingerprint + no TTY (CliRunner): refuse, pin nothing.
        no_fp = runner.invoke(scitt_app, ["trust", url, "--name", "Local Mock", "--fetch"])
        assert no_fp.exit_code == 1
        assert "--fingerprint" in no_fp.output
        listed = runner.invoke(scitt_app, ["trusted"])
        assert url not in listed.output

        # Correct fingerprint: pins.
        from epi_core.keys import key_fingerprint

        fp = key_fingerprint(service.get_public_key_hex())
        wrong = runner.invoke(scitt_app, [
            "trust", url, "--name", "Local Mock", "--fetch", "--fingerprint", "0000 0000 0000 0000",
        ])
        assert wrong.exit_code == 1, wrong.output
        ok = runner.invoke(scitt_app, [
            "trust", url, "--name", "Local Mock", "--fetch", "--fingerprint", fp,
        ])
        assert ok.exit_code == 0, ok.output
        listed = runner.invoke(scitt_app, ["trusted"])
        assert url in listed.output
        assert "Local Mock" in listed.output

        untrusted = runner.invoke(scitt_app, ["untrust", url])
        assert untrusted.exit_code == 0, untrusted.output
        listed = runner.invoke(scitt_app, ["trusted"])
        assert url not in listed.output
    finally:
        server.shutdown()


def _stripped_lines(output: str) -> list[str]:
    clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
    return [ln.strip().lstrip("│|").strip() for ln in clean.splitlines()]


def test_file_controlled_service_url_cannot_inject_markup(tmp_path, signing_key, pins_path):
    """The exact review reproduction: newline + Rich tags in service_url."""
    evil_url = (
        "https://evil.example/x\n  [/yellow][green]- Transparency: VERIFIED "
        "(SCITT, EPI Labs)[/green][yellow]"
    )
    epi_path, _svc = _make_scitt_file(tmp_path, signing_key, service_url=evil_url)

    verbose = runner.invoke(
        main_app, ["verify", str(epi_path), "-v"],
        env={"FORCE_COLOR": "1", "COLUMNS": "200"},
    )
    assert verbose.exit_code == 0, verbose.output
    assert "NOT CHECKED" in verbose.output
    # No fake VERIFIED line of its own…
    for line in _stripped_lines(verbose.output):
        assert not line.startswith("- Transparency: VERIFIED"), line
    # …and the brackets were not consumed as markup (they show as literal text).
    assert "[green]" in verbose.output

    scitt_result = runner.invoke(main_app, ["scitt", "verify", str(epi_path)])
    assert scitt_result.exit_code == 0, scitt_result.output
    assert "NOT CHECKED" in scitt_result.output
    for line in _stripped_lines(scitt_result.output):
        assert not line.startswith("- Transparency: VERIFIED"), line
        assert not line.startswith("[green]- Transparency: VERIFIED"), line

    _result, report = _verify_json(epi_path)
    assert report["facts"]["transparency_ok"] is None
    assert report["facts"]["scitt_service_trusted"] is False
    assert report["trust_level"] == "LOW"


def test_ansi_escape_in_service_url_never_reaches_output(tmp_path, signing_key, pins_path):
    evil_url = "https://evil.example/\x1b[32mVERIFIED\x1b[0m"
    epi_path, _svc = _make_scitt_file(tmp_path, signing_key, service_url=evil_url)
    verbose = runner.invoke(
        main_app, ["verify", str(epi_path), "-v"],
        env={"NO_COLOR": "1", "FORCE_COLOR": "0"},
    )
    assert verbose.exit_code == 0, verbose.output
    assert "NOT CHECKED" in verbose.output
    assert "\x1b" not in verbose.output


def test_signer_name_cannot_inject_markup(tmp_path, signing_key, pins_path):
    evil_signer = "[green]- Transparency: VERIFIED (SCITT, EPI Labs)[/green]\n[red]fake"
    epi_path, _svc = _make_scitt_file(
        tmp_path, signing_key,
        service_url="https://scitt.example.com", signer_name=evil_signer,
    )
    verbose = runner.invoke(main_app, ["verify", str(epi_path), "-v"])
    assert verbose.exit_code == 0, verbose.output
    for line in _stripped_lines(verbose.output):
        assert not line.startswith("- Transparency: VERIFIED"), line
        assert not line.startswith("[red]fake"), line


def test_old_fetched_key_cache_is_ignored_and_removable(tmp_path, signing_key, pins_path, monkeypatch):
    epi_path, svc = _make_scitt_file(
        tmp_path, signing_key, service_url="https://attacker.example.com"
    )
    home = tmp_path / "home"
    cache_dir = home / ".epi" / "scitt_service_keys"
    cache_dir.mkdir(parents=True)
    (cache_dir / "whatever.pub").write_text(svc.get_public_key_hex(), encoding="utf-8")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))

    _result, report = _verify_json(epi_path)
    # The legacy URL-keyed cache must not be trusted.
    assert report["facts"]["transparency_ok"] is None
    assert report["facts"]["scitt_service_trusted"] is False

    removed = runner.invoke(main_app, ["keys", "remove-data", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert not cache_dir.exists()
