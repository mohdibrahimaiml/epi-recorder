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
