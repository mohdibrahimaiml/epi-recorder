"""Leftover nits from the #444–#451 review round (step 6, PR J):

1. Library-mode EPI_HOME notice must point at the caller's code, not
   inside epi_recorder/epi_core.
2. Short-summary Approval line: signed-by-unpinned reads as such, not
   INCOMPLETE.
3. Unsigned next step under standard must not cite strict.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest


def test_library_notice_points_at_caller_file(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    (home / ".epi" / "keys").mkdir(parents=True)
    (home / ".epi" / "keys" / "default.pub").write_text("ab" * 32, encoding="utf-8")
    epi_home = tmp_path / "epi-home"
    (epi_home / "keys").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(epi_home))
    monkeypatch.setenv("EPI_KEYS_DIR", str(epi_home / "keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")

    # EPI_KEYS_DIR set would short-circuit the notice path; the notice
    # fires on the EPI_HOME resolution path, so unset it again and rely
    # on EPI_HOME (keys land empty there either way).
    monkeypatch.delenv("EPI_KEYS_DIR", raising=False)

    import epi_core.keys as keys_module
    from epi_core.keys import KeyManager
    from epi_recorder.api import record

    keys_module._EMPTY_EPI_HOME_NOTICE_SHOWN = False
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with record(str(tmp_path / "run.epi"), goal="nit1") as epi:
            epi.log_step("agent.decision", {"decision": "done"})
        _ = KeyManager()  # ensure resolution ran even if seal path differs

    ours = [w for w in caught if issubclass(w.category, keys_module.EpiHomeKeyNotice)]
    assert len(ours) == 1, [f"{w.category.__name__}: {w.message} @ {w.filename}:{w.lineno}" for w in caught]
    assert Path(ours[0].filename).resolve() == Path(__file__).resolve()


def _short(report: dict, capsys) -> str:
    from epi_cli.verify import print_short_verification

    print_short_verification(report, Path("x.epi"))
    return capsys.readouterr().out


def _base(**over) -> dict:
    report = {
        "facts": {"integrity_ok": True, "signature_valid": True, "timestamp_verified": False},
        "identity": {"status": "KNOWN", "name": "acme", "pin_source": "local_pin"},
        "decision": {"status": "PASS", "reason": "Integrity verified and identity not revoked", "policy": "standard"},
    }
    report.update(over)
    return report


def test_approval_line_signed_but_unpinned(capsys):
    report = _base(
        human_approval={
            "present": True,
            "status": "unverified",
            "requirement_met": False,
            "approvals": [{"classification": "signed_unknown_key", "approval_id": "r-1"}],
            "requests": [{"approval_id": "r-1", "status": "missing"}],
            "detail": "signed by an unpinned key",
        }
    )
    out = _short(report, capsys)
    assert "Approval: SIGNED, APPROVER NOT PINNED — pin with: epi approvers add" in out
    assert "INCOMPLETE" not in out


def test_approval_line_incomplete_when_nothing_signed(capsys):
    report = _base(
        human_approval={
            "present": True,
            "status": "incomplete",
            "requirement_met": False,
            "approvals": [],
            "requests": [{"approval_id": "r-1", "status": "missing"}],
            "detail": "0 of 1 requests signed off; missing: r-1",
        }
    )
    out = _short(report, capsys)
    assert "Approval: INCOMPLETE — 0 of 1 requests" in out


def test_unsigned_next_step_standard_wording(capsys):
    report = _base()
    report["facts"]["signature_valid"] = None
    report["identity"] = {"status": "UNKNOWN", "name": None, "pin_source": "none"}
    report["decision"] = {"status": "WARN", "reason": "Unsigned artifact", "policy": "standard"}
    out = _short(report, capsys)
    assert "without a signature anyone could have produced it" in " ".join(out.split())
    assert "strict requires a signature" not in " ".join(out.split())


def test_unsigned_next_step_strict_wording(capsys):
    report = _base()
    report["facts"]["signature_valid"] = None
    report["identity"] = {"status": "UNKNOWN", "name": None, "pin_source": "none"}
    report["decision"] = {"status": "FAIL", "reason": "Unsigned", "policy": "strict"}
    out = _short(report, capsys)
    assert "strict requires a signature from a key you pinned" in " ".join(out.split())
