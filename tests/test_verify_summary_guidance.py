"""Verify summary guidance (addendum D): next steps must match the actual
trust state, the one-sentence summary must name the actual WARN cause, the
signer line must show the pin name, and witness/approval results must not
be hidden by the short summary.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.keys import KeyManager
from epi_recorder.api import record

runner = CliRunner()


def _home(tmp_path: Path, name: str) -> Path:
    h = tmp_path / name
    (h / "keys").mkdir(parents=True)
    (h / "trusted").mkdir(parents=True)
    return h


def _use_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(home / "state"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(home / "trusted"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")


def _gen_key(monkeypatch: pytest.MonkeyPatch, home: Path) -> str:
    _use_home(monkeypatch, home)
    km = KeyManager(keys_dir=home / "keys")
    km.generate_keypair("default", overwrite=True)
    return km.load_public_key("default").hex()


def _seal(monkeypatch, home: Path, out: Path, *, sign=True, did=None) -> Path:
    _use_home(monkeypatch, home)
    kw: dict = {"goal": "d-guidance", "auto_sign": sign}
    if did:
        kw["did"] = did
    with record(str(out), **kw) as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": "x"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    return out


def _verify(monkeypatch, home: Path, path: Path, *args: str):
    _use_home(monkeypatch, home)
    return runner.invoke(app, ["verify", str(path), *args])


@pytest.fixture()
def three_homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vendor = _home(tmp_path, "vendor")
    auditor = _home(tmp_path, "auditor")
    vendor_pub = _gen_key(monkeypatch, vendor)
    _gen_key(monkeypatch, auditor)
    # The auditor pinned a *third party's* key (not their own — own-key pins
    # are excluded from pinned_names by design), so the vendor's file is
    # "not a key you trust".
    third_keys = tmp_path / "thirdkeys"
    third_km = KeyManager(keys_dir=third_keys)
    third_km.generate_keypair("third", overwrite=True)
    third_pub = third_km.load_public_key("third").hex()
    (auditor / "trusted" / "third.pub").write_text(third_pub, encoding="utf-8")
    signed = _seal(monkeypatch, vendor, tmp_path / "signed.epi")
    return vendor, auditor, vendor_pub, signed


def test_untrusted_signer_next_step_never_points_at_the_file(
    three_homes, monkeypatch, tmp_path
):
    _vendor, auditor, _pub, signed = three_homes
    result = _verify(monkeypatch, auditor, signed)
    assert "confirm the sender's current key out of band" in result.output
    assert "pin the new key from them" in result.output
    assert "epi keys trust <file.epi>" not in result.output
    assert "Do not pin the key from this file" in result.output


def test_local_sealer_next_step_uses_reason_command(three_homes, monkeypatch):
    vendor, _auditor, _pub, signed = three_homes
    result = _verify(monkeypatch, vendor, signed)
    assert "key on this computer" in result.output
    assert "Next step: pin your own key (epi keys trust default)" in result.output


def test_strict_warn_one_sentence_names_the_scope_gap(
    three_homes, monkeypatch
):
    _vendor, auditor, vendor_pub, signed = three_homes
    (auditor / "trusted" / "acme.pub").write_text(vendor_pub, encoding="utf-8")
    result = _verify(monkeypatch, auditor, signed, "--policy", "strict", "-v")
    flat = " ".join(result.output.replace("│", " ").split())
    assert "In one sentence:" in flat
    assert "capture scope" in flat.lower()
    assert "who sealed it" not in flat.split("In one sentence:")[1].split("DECISION")[0]
    assert result.exit_code == 2


def test_unsigned_strict_reason_says_unsigned(three_homes, monkeypatch, tmp_path):
    vendor, auditor, _pub, _signed = three_homes
    unsigned = _seal(monkeypatch, vendor, tmp_path / "unsigned.epi", sign=False)
    result = _verify(monkeypatch, auditor, unsigned, "--policy", "strict")
    assert result.exit_code == 1
    assert "Unsigned — strict requires a signature from a key you pinned" in result.output
    assert "Not a key you trust" not in result.output


def test_did_declared_signer_line_shows_pin_name(three_homes, monkeypatch, tmp_path):
    vendor, _auditor, vendor_pub, _signed = three_homes
    checker = _home(tmp_path, "checker")
    _gen_key(monkeypatch, checker)
    (checker / "trusted" / "acme.pub").write_text(vendor_pub, encoding="utf-8")
    did_file = _seal(
        monkeypatch, vendor, tmp_path / "did.epi", did="did:web:example.com"
    )
    result = _verify(monkeypatch, checker, did_file)
    assert "Signer: acme" in result.output, result.output
    assert " — pinned" in result.output


def _short_summary(report: dict, capsys) -> str:
    from epi_cli.verify import print_short_verification

    print_short_verification(report, Path("x.epi"))
    return capsys.readouterr().out


def test_a_changed_file_gets_no_credit_for_its_approvals(capsys):
    """"Changed after sealing" and "signed by Tom" on one screen: people read the second line."""
    asked = {"requests": [{"status": "approved_before_action", "approver": "Tom Becker", "answers": []}]}
    human = {"present": True, "status": "verified", "requests": [{"status": "approved"}]}
    for facts in ({"integrity_ok": False, "signature_valid": True}, {"integrity_ok": True, "signature_valid": False}):
        for extra in ({"pre_action_approval": asked}, {"human_approval": human}):
            out = _short_summary(_base_report(facts=facts, **extra), capsys)
            assert "Approval: not counted, because the seal is broken" in out, out
            assert "Tom" not in out and "VERIFIED" not in out, out
    assert "Approval: Tom Becker approved before it ran" in _short_summary(_base_report(pre_action_approval=asked), capsys)
    assert "Approval" not in _short_summary(_base_report(facts={"integrity_ok": False, "signature_valid": True}), capsys)


def _base_report(**overrides) -> dict:
    report = {
        "facts": {"integrity_ok": True, "signature_valid": True, "timestamp_verified": False},
        "identity": {"status": "KNOWN", "name": "acme", "pin_source": "local_pin"},
        "decision": {"status": "PASS", "reason": "Integrity verified and identity not revoked"},
    }
    report.update(overrides)
    return report


def test_short_summary_shows_witness_result(capsys):
    report = _base_report(
        witness={"status": "WITNESSED", "received_at": "2026-01-01T00:00:00Z"}
    )
    out = _short_summary(report, capsys)
    assert "Witness: WITNESSED (received 2026-01-01T00:00:00Z)" in out


def test_short_summary_of_a_changed_file_never_says_witnessed(capsys):
    broken = {"integrity_ok": False, "signature_valid": True}
    report = _base_report(facts=broken, witness={"status": "WITNESSED", "received_at": "2026-01-01T00:00:00Z"})
    out = _short_summary(report, capsys)
    assert "Witness: not counted, because the seal is broken" in out and "WITNESSED" not in out


def test_short_summary_shows_not_in_witness_log(capsys):
    report = _base_report(witness={"status": "NOT IN WITNESS LOG"})
    out = _short_summary(report, capsys)
    assert "Witness: NOT IN YOUR LOG" in out


def test_short_summary_shows_approval_result(capsys):
    report = _base_report(
        human_approval={
            "present": True,
            "status": "verified",
            "requirement_met": True,
            "requests": [
                {"approval_id": "a1", "status": "approved"},
                {"approval_id": "a2", "status": "approved"},
            ],
            "detail": "2 of 2 requests signed off by pinned approvers after sealing (acme)",
        }
    )
    out = _short_summary(report, capsys)
    assert "Approval: VERIFIED — 2 of 2 requests" in out


def test_short_summary_omits_witness_and_approval_when_not_checked(capsys):
    report = _base_report(witness={"status": "NOT CHECKED"})
    out = _short_summary(report, capsys)
    assert "Witness:" not in out
    assert "Approval:" not in out


def test_result_line_wraps_instead_of_truncating(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "40")
    long_reason = (
        "Unverified identity — signature valid but signer not pinned in any "
        "trusted registry. Anyone can generate a key and re-sign a rebuilt chain."
    )
    report = _base_report(
        identity={"status": "UNKNOWN", "name": "x", "pin_source": "none"},
        decision={"status": "WARN", "reason": long_reason},
    )
    out = _short_summary(report, capsys)
    flat = " ".join(out.split())
    assert "…" not in flat
    assert long_reason.split(" — ")[0] in flat
    assert "re-sign a rebuilt chain" in flat
