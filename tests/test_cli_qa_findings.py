"""CLI behaviour found wrong by the QA pass (December 2026)."""
import sys

import pytest
from typer.testing import CliRunner

from epi_cli.main import app

runner = CliRunner()


@pytest.fixture
def home(monkeypatch, tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(h))
    monkeypatch.chdir(tmp_path)
    return h


@pytest.mark.parametrize("sub", ["trace", "agt"])
def test_export_of_a_missing_file_is_one_line(home, sub):
    result = runner.invoke(app, ["export", sub, "nope.epi"])
    assert result.exit_code == 1
    assert "No .epi file at nope.epi" in result.output
    assert "Traceback" not in result.output and result.exception is None or isinstance(
        result.exception, SystemExit
    )


@pytest.mark.parametrize("sub", ["trace", "agt"])
def test_export_of_a_non_epi_file_is_one_line(home, tmp_path, sub):
    (tmp_path / "junk.epi").write_text("not a zip")
    args = ["export", sub, "junk.epi"] + (["--no-sign"] if sub == "trace" else [])
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "Not a valid .epi file" in result.output
    assert isinstance(result.exception, SystemExit)


def test_doctor_finds_langchain_through_langchain_core(home, monkeypatch):
    import importlib

    real = importlib.import_module

    def fake_import(name, *a, **k):
        if name == "langchain":
            raise ImportError("full langchain is not needed")
        return real(name, *a, **k)

    pytest.importorskip("langchain_core")
    monkeypatch.setattr(importlib, "import_module", fake_import)
    result = runner.invoke(app, ["doctor"])
    line = next(l for l in result.output.splitlines() if "LangChain integration" in l)
    assert "[OK]" in line, line


def test_init_with_framework_never_prompts(home, monkeypatch):
    import rich.prompt

    from epi_cli.main import init

    def boom(*a, **k):
        raise AssertionError("epi init --framework asked a question")

    class Terminal:
        def isatty(self):
            return True

    monkeypatch.setattr(rich.prompt.Prompt, "ask", boom)
    monkeypatch.setattr(rich.prompt.Confirm, "ask", boom)
    monkeypatch.setattr(sys, "stdin", Terminal())
    try:
        init(demo_filename="epi_demo.py", no_open=True, framework="generic",
             github_action=False, force=False)
    except AssertionError:
        raise
    except BaseException:
        pass  # the demo itself may stop early here; only the prompts matter


def test_init_rejects_an_unknown_framework(home):
    result = runner.invoke(app, ["init", "--framework", "djangoo", "--no-open"])
    assert result.exit_code == 2
    assert "Unknown --framework" in result.output
    assert "Setup Wizard" not in result.output


def test_keys_unknown_action_lists_every_action(home):
    result = runner.invoke(app, ["keys", "bogusaction"])
    assert result.exit_code == 1
    assert "Unknown action: bogusaction" in result.output
    assert "link" in result.output
    assert "remove-data" in result.output


def test_sign_failure_guidance_matches_the_failure():
    from epi_recorder.api import _sign_failure_guidance

    expansion = _sign_failure_guidance(
        "Refusing to expand .epi archive: expansion ratio 692x exceeds the 250x limit"
    )
    assert "EPI_MAX_EXPANSION_RATIO" in expansion
    assert "Fix keys" not in expansion

    keys = _sign_failure_guidance("no signing key found under ~/.epi/keys")
    assert "Fix keys" in keys


def test_swapped_public_key_names_the_embedded_key_not_the_claim():
    from epi_core.schemas import ManifestModel
    from epi_core.trust import create_verification_report

    attacker_pk = "c33897bf4a5ac0da" + "ab" * 24
    report = create_verification_report(
        integrity_ok=False,
        signature_valid=False,
        signer_name="cf2e1e9bb1cd5143",
        mismatches={},
        manifest=ManifestModel(
            spec_version="4.12.6", file_manifest={}, public_key=attacker_pk
        ),
    )
    import hashlib

    assert report["identity"]["name"] == hashlib.sha256(attacker_pk.encode()).hexdigest()[:16]


def test_genuine_signer_keeps_its_own_key_id(tmp_path):
    from epi_core.container import EPIContainer
    from epi_core.trust import create_verification_report, get_signer_name
    from tests.helpers.artifacts import make_decision_epi

    epi_path, _ = make_decision_epi(tmp_path)
    manifest = EPIContainer.read_manifest(epi_path)
    signer = get_signer_name(manifest.signature)
    report = create_verification_report(
        integrity_ok=True,
        signature_valid=True,
        signer_name=signer,
        mismatches={},
        manifest=manifest,
    )
    assert report["identity"]["name"] == signer
