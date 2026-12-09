"""First-time UX polish: short help, short verify, clear trust mismatch.

These tests assert presentation only. The verdict-equivalence test lives in
tests/test_polish_verdicts_unchanged.py.
"""
from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from epi_cli.main import app

REPO = Path(__file__).resolve().parents[1]
runner = CliRunner()


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "epi_cli", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def _top_names() -> list[str]:
    names = []
    for info in app.registered_commands:
        name = info.name or getattr(info.callback, "__name__", None)
        if name:
            names.append(name)
    for group in app.registered_groups:
        names.append(group.name)
    return sorted(set(names))


def _plain(text: str) -> str:
    """Drop ANSI styling; CI renders help with colour even when captured."""
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


# ------------------------------------------------------------------ U1


def test_default_help_is_short_and_grouped():
    result = _run_cli("--help")
    assert result.returncode == 0
    output = _plain(result.stdout)
    visible = [
        "demo", "keys", "run", "record", "verify", "view",
        "export-summary", "export-html", "share", "ls", "status", "doctor",
    ]
    assert all(name in output for name in visible)
    for advanced in ("join-pilot", "telemetry", "associate", "migrate"):
        assert advanced not in output
    assert "--help --all" in output


def test_help_all_lists_every_command():
    result = _run_cli("--help", "--all")
    assert result.returncode == 0
    text = _plain(result.stdout)
    missing = [name for name in _top_names() if name not in text]
    assert not missing, missing


def test_every_existing_command_still_has_help():
    for name in _top_names():
        result = runner.invoke(app, [name, "--help"])
        assert result.exit_code == 0, (name, result.output)


# ------------------------------------------------------------------ U2


def _pin_signer(epi_path: Path, trust_dir: Path) -> None:
    from epi_core.container import EPIContainer

    trust_dir.mkdir(parents=True, exist_ok=True)
    public_key = EPIContainer.read_manifest(epi_path).public_key
    assert public_key
    (trust_dir / "vendor.pub").write_text(str(public_key), encoding="utf-8")


def _record_case(path: Path, *, signed: bool = True) -> Path:
    from epi_recorder import record

    with record(
        str(path),
        capture_prints=False,
        auto_sign=signed,
        capture_scope=["agent framework"],
    ) as epi:
        epi.log("agent.decision", decision="APPROVE")
    return path


def _tamper(source: Path, target: Path) -> None:
    with zipfile.ZipFile(source) as z:
        infos = [z.getinfo(n) for n in z.namelist()]
        data = {i.filename: z.read(i.filename) for i in infos}
    data["steps.jsonl"] = data["steps.jsonl"].replace(b"APPROVE", b"DENY") + b"\n"
    with zipfile.ZipFile(target, "w") as z:
        for info in infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            z.writestr(zi, data[info.filename])


def _lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.strip()]


def test_short_verify_line_count_and_verdicts(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    trust = tmp_path / "trusted"
    verifier = tmp_path / "verifier"
    for d in (keys, trust, verifier):
        d.mkdir()
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust))
    monkeypatch.setenv("EPI_NOTARIZE", "0")

    genuine = _record_case(tmp_path / "genuine.epi")
    _pin_signer(genuine, trust)
    monkeypatch.setenv("EPI_KEYS_DIR", str(verifier))

    result = runner.invoke(app, ["verify", str(genuine)])
    assert result.exit_code == 0, result.output
    assert len(_lines(result.output)) <= 10, result.output
    assert "Intact" in result.output
    # The summary line is the verification result, not the agent's decision.
    assert "Result:" in result.output
    assert "Decision:" not in result.output

    verbose = runner.invoke(app, ["verify", str(genuine), "-v"])
    assert len(_lines(verbose.output)) > 10
    assert "SEAL" in verbose.output or "DECISION:" in verbose.output

    tampered = tmp_path / "tampered.epi"
    _tamper(genuine, tampered)
    bad = runner.invoke(app, ["verify", str(tampered)])
    assert bad.exit_code == 1
    assert len(_lines(bad.output)) <= 10, bad.output
    assert "Changed after sealing" in bad.output

    unsigned = _record_case(tmp_path / "unsigned.epi", signed=False)
    uns = runner.invoke(app, ["verify", str(unsigned)])
    assert len(_lines(uns.output)) <= 10, uns.output
    assert "Unsigned" in uns.output


def test_resigned_short_verdict_is_not_a_clean_pass(tmp_path, monkeypatch):
    from epi_core.container import EPIContainer
    from epi_core.keys import KeyManager
    from epi_core.trust import sign_manifest

    keys = tmp_path / "keys"
    trust = tmp_path / "trusted"
    verifier = tmp_path / "verifier"
    for d in (keys, trust, verifier):
        d.mkdir()
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust))
    monkeypatch.setenv("EPI_NOTARIZE", "0")

    genuine = _record_case(tmp_path / "genuine.epi")
    _pin_signer(genuine, trust)
    attacker = KeyManager(keys_dir=tmp_path / "attacker")
    attacker.generate_keypair("attacker", overwrite=True)
    workspace = tmp_path / "ws"
    EPIContainer.unpack(genuine, workspace)
    manifest = EPIContainer.read_manifest(genuine)
    forged = tmp_path / "forged.epi"
    EPIContainer.pack(
        workspace,
        manifest,
        forged,
        signer_function=lambda m: sign_manifest(
            m, attacker.load_private_key("attacker"), "attacker"
        ),
        preserve_generated=True,
        generate_analysis=False,
    )
    monkeypatch.setenv("EPI_KEYS_DIR", str(verifier))

    result = runner.invoke(app, ["verify", str(forged), "--policy", "strict"])
    assert result.exit_code == 1
    assert len(_lines(result.output)) <= 10, result.output
    assert "not fully proven" in result.output or "requirement was not met" in result.output


# ------------------------------------------------------------------ U3


def test_wrong_fingerprint_names_the_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    (tmp_path / "trusted").mkdir()
    epi = _record_case(tmp_path / "case.epi")

    result = runner.invoke(
        app,
        ["keys", "trust", str(epi), "--name", "vendor", "--fingerprint", "0000 0000 0000 0000"],
    )
    assert result.exit_code != 0
    assert "does NOT match" in result.output
    assert "Do not trust this file" in result.output


def test_multi_file_verify_reports_different_signers(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    first_keys = tmp_path / "first"
    second_keys = tmp_path / "second"
    first_keys.mkdir()
    second_keys.mkdir()

    monkeypatch.setenv("EPI_KEYS_DIR", str(first_keys))
    first = _record_case(tmp_path / "first.epi")
    monkeypatch.setenv("EPI_KEYS_DIR", str(second_keys))
    second = _record_case(tmp_path / "second.epi")

    result = runner.invoke(app, ["verify", str(first), str(second)])
    assert result.exit_code == 0, result.output
    assert "2 different keys" in result.output


def test_keys_trust_help_documents_the_file_route():
    result = runner.invoke(app, ["keys", "trust", "--help"])
    assert result.exit_code == 0
    text = _plain(result.output)
    assert "file.epi" in text
    assert "--fingerprint" in text


# ------------------------------------------------------------------ U4


def test_view_without_browser_does_not_claim_opened(monkeypatch, tmp_path):
    import epi_cli.view as view_mod

    stopped = {"called": False}
    monkeypatch.setattr(view_mod.webbrowser, "open", lambda *a, **k: False)
    monkeypatch.setattr(
        view_mod.os,
        "startfile",
        lambda *a, **k: (_ for _ in ()).throw(OSError("no browser")),
        raising=False,
    )
    monkeypatch.setattr(
        view_mod,
        "_spawn_detached_viewer_server",
        lambda *a, **k: "http://127.0.0.1:12345/viewer.html",
    )
    monkeypatch.setattr(view_mod, "_wait_for_port", lambda *a, **k: True)
    monkeypatch.setattr(
        view_mod, "_stop_last_viewer_server", lambda: stopped.update(called=True)
    )
    viewer = tmp_path / "viewer.html"
    viewer.write_text("<html></html>", encoding="utf-8")
    opened = view_mod._open_in_browser(viewer)
    assert opened is False
    assert stopped["called"] is True


def test_demo_closing_has_no_pricing_or_personal_email():
    from epi_cli.dev import _demo_done_lines

    lines = "\n".join(_demo_done_lines(epi_path=Path("demo.epi"), pushed=False))
    assert "epilabs.org/plans" not in lines
    assert "mohdibrahim@epilabs.org" not in lines
    assert "Questions? epilabs.org" in lines


def _set_local_home(monkeypatch, tmp_path, home: Path, state: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setenv("EPI_HOME", str(state))
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / ".epi" / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(home / ".epi" / "trusted_keys"))


def test_remove_data_keeps_the_seal_ledger_and_sequence(tmp_path, monkeypatch):
    from epi_core.container import EPIContainer

    home = tmp_path / "home"
    state = tmp_path / "state"
    view_cache = home / ".epi" / "view-cache"
    view_cache.mkdir(parents=True)
    (view_cache / "viewer.html").write_text("cache", encoding="utf-8")
    _set_local_home(monkeypatch, tmp_path, home, state)
    monkeypatch.setenv("EPI_NOTARIZE", "0")

    first = _record_case(tmp_path / "first.epi")
    first_chain = EPIContainer.read_manifest(first).seal_chain
    assert first_chain is not None and first_chain.seq == 1
    assert (state / "seal_ledger").is_dir()

    removed = runner.invoke(app, ["keys", "remove-data", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert not view_cache.exists()
    # The seal ledger is integrity state, not a cache.
    assert (state / "seal_ledger").is_dir()

    second = _record_case(tmp_path / "second.epi")
    second_chain = EPIContainer.read_manifest(second).seal_chain
    assert second_chain is not None
    assert second_chain.seq == 2
    assert second_chain.prev_seq == 1
    assert second_chain.prev_content_digest != "genesis"
    assert second_chain.ledger_id == first_chain.ledger_id


def test_remove_data_keeps_integrity_state(tmp_path, monkeypatch):
    home = tmp_path / "home"
    state = tmp_path / "state"
    view_cache = home / ".epi" / "view-cache"
    view_cache.mkdir(parents=True)
    (view_cache / "viewer.html").write_text("cache", encoding="utf-8")

    protected_files = [
        state / "seal_ledger" / "state.json",
        state / "witness_outbox.jsonl",
        state / "witness_outbox.jsonl.tmp-1",
        home / ".epi" / "trusted_keys" / "vendor.pub",
        home / ".epi" / "approver_keys" / "approver.key",
        home / ".epi" / "local-scitt" / "service.key",
        state / "shares" / "shared.epi",
        home / ".epi" / "config.toml",
    ]
    for path in protected_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("keep", encoding="utf-8")

    _set_local_home(monkeypatch, tmp_path, home, state)

    removed = runner.invoke(app, ["keys", "remove-data", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert not view_cache.exists()
    for path in protected_files:
        assert path.exists(), f"remove-data deleted integrity state: {path}"


def test_remove_data_recordings_need_the_explicit_flag(tmp_path, monkeypatch):
    home = tmp_path / "home"
    state = tmp_path / "state"
    keys = home / ".epi" / "keys"
    keys.mkdir(parents=True)
    (keys / "default.pub").write_text("pub", encoding="utf-8")

    recordings = tmp_path / "epi-recordings"
    recordings.mkdir()
    (recordings / "one.epi").write_text("evidence", encoding="utf-8")
    vault = tmp_path / "evidence_vault"
    vault.mkdir()
    (vault / "two.epi").write_text("evidence", encoding="utf-8")

    _set_local_home(monkeypatch, tmp_path, home, state)

    refused = runner.invoke(app, ["keys", "remove-data", "--include-recordings"])
    # A preview exits 0, the same as "Nothing to remove" (it used to flip to 1
    # as soon as there was something to list).
    assert refused.exit_code == 0, refused.output
    assert "Nothing was deleted" in refused.output
    assert "one.epi" in refused.output
    assert "two.epi" in refused.output
    assert "without --yes" in refused.output
    assert (recordings / "one.epi").exists()
    assert (vault / "two.epi").exists()

    removed = runner.invoke(
        app, ["keys", "remove-data", "--include-recordings", "--yes"]
    )
    assert removed.exit_code == 0, removed.output
    assert not recordings.exists()
    assert not vault.exists()
    assert (keys / "default.pub").exists()


def test_remove_data_says_nothing_to_remove(tmp_path, monkeypatch):
    home = tmp_path / "home"
    state = tmp_path / "state"
    _set_local_home(monkeypatch, tmp_path, home, state)

    result = runner.invoke(app, ["keys", "remove-data", "--yes"])
    assert result.exit_code == 0, result.output
    assert "Nothing to remove" in result.output


def test_remove_data_never_deletes_a_keys_directory(tmp_path, monkeypatch):
    home = tmp_path / "home"
    state = tmp_path / "state"
    keys = home / ".epi" / "keys"
    keys.mkdir(parents=True)
    (keys / "default.pub").write_text("pub", encoding="utf-8")
    _set_local_home(monkeypatch, tmp_path, home, state)
    monkeypatch.setenv("EPI_RECORDINGS_DIR", str(keys))

    result = runner.invoke(
        app, ["keys", "remove-data", "--include-recordings", "--yes"]
    )
    assert result.exit_code == 0, result.output
    assert "Nothing to remove" in result.output
    assert (keys / "default.pub").exists()


def test_p4_ignores_bookkeeping_tail():
    from epi_core.fault_analyzer import FaultAnalyzer

    steps = [
        {"index": i, "kind": "agent.message", "content": {"order_id": "ORD-9001"}}
        for i in range(8)
    ] + [
        {"index": 8, "kind": "session.end", "content": {}},
        {"index": 9, "kind": "environment.captured", "content": {}},
    ]
    flags = FaultAnalyzer()._pass8_context_drop(steps)
    assert not [f for f in flags if getattr(f, "rule_id", None) == "P4"]
