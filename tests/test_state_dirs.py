"""QA-006/QA-016: EPI_HOME is honoured everywhere state lives.

With EPI_HOME set, keys generate/trust and the viewer cache stay inside it
— never falling back to (or colliding with) the real ~/.epi.
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app

runner = CliRunner()


@pytest.fixture()
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "fakehome"
    (home / ".epi" / "keys").mkdir(parents=True)
    (home / ".epi" / "keys" / "default.key").write_text("FAKE-EXISTING-KEY", encoding="utf-8")
    (home / ".epi" / "keys" / "default.pub").write_text("a" * 64, encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


@pytest.fixture()
def epi_home(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("EPI_HOME", str(state))
    monkeypatch.delenv("EPI_KEYS_DIR", raising=False)
    monkeypatch.delenv("EPI_TRUSTED_KEYS_DIR", raising=False)
    return state


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_keys_generate_stays_in_epi_home(fake_home, epi_home):
    before = _tree(fake_home)
    result = runner.invoke(cli_app, ["keys", "generate"])
    assert result.exit_code == 0, result.output
    assert (epi_home / "keys" / "default.key").exists()
    assert (epi_home / "keys" / "default.pub").exists()
    assert _tree(fake_home) == before


def test_keys_trust_stays_in_epi_home(fake_home, epi_home, tmp_path):
    pub = tmp_path / "vendor.pub"
    pub.write_text("b" * 64, encoding="utf-8")
    result = runner.invoke(cli_app, ["keys", "trust", str(pub), "--name", "vendor"])
    assert result.exit_code == 0, result.output
    assert (epi_home / "trusted_keys" / "vendor.pub").exists()
    assert not (fake_home / ".epi" / "trusted_keys").exists()


def test_trusted_keys_env_still_wins(fake_home, epi_home, tmp_path, monkeypatch):
    override = tmp_path / "override-trusted"
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(override))
    pub = tmp_path / "vendor.pub"
    pub.write_text("c" * 64, encoding="utf-8")
    result = runner.invoke(cli_app, ["keys", "trust", str(pub), "--name", "vendor"])
    assert result.exit_code == 0, result.output
    assert (override / "vendor.pub").exists()
    assert not (epi_home / "trusted_keys").exists()


def test_empty_epi_home_notice_and_no_fallback(fake_home, epi_home):
    import epi_core.keys as keys_module
    from epi_core.keys import KeyManager

    keys_module._EMPTY_EPI_HOME_NOTICE_SHOWN = False
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        km = KeyManager()
        assert km.keys_dir == epi_home / "keys"
    messages = " ".join(str(w.message) for w in caught)
    assert "EPI_HOME is set" in messages
    assert "are not used" in messages


def test_view_cache_under_epi_home(fake_home, epi_home, tmp_path):
    from epi_cli.view import _get_persistent_viewer_dir

    epi_file = tmp_path / "x.epi"
    epi_file.write_bytes(b"fake")
    cache_dir = _get_persistent_viewer_dir(epi_file)
    assert cache_dir.is_relative_to(epi_home / "view-cache")
    assert not (fake_home / ".epi" / "view-cache").exists()


def test_remove_data_clears_epi_home_cache_only(fake_home, epi_home, tmp_path, monkeypatch):
    cache = epi_home / "view-cache" / "thing"
    cache.mkdir(parents=True)
    (cache / "viewer.html").write_text("x", encoding="utf-8")
    fake_cache = fake_home / ".epi" / "view-cache" / "legacy"
    fake_cache.mkdir(parents=True)
    (fake_cache / "viewer.html").write_text("legacy", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli_app, ["keys", "remove-data", "--yes"])
    assert result.exit_code == 0, result.output
    assert not cache.exists()
    # Legacy real-home *caches* are also remove-data targets (pre-EPI_HOME
    # cleanup), but integrity state there is protected and untouched.
    assert not fake_cache.exists()
    assert (fake_home / ".epi" / "keys" / "default.key").exists()


def test_no_epi_home_uses_home_state(fake_home, monkeypatch):
    monkeypatch.delenv("EPI_HOME", raising=False)
    monkeypatch.delenv("EPI_KEYS_DIR", raising=False)
    monkeypatch.delenv("EPI_TRUSTED_KEYS_DIR", raising=False)
    from epi_core import paths

    assert paths.state_dir() == fake_home / ".epi"
    assert paths.keys_dir() == fake_home / ".epi" / "keys"
    assert paths.trusted_keys_dir() == fake_home / ".epi" / "trusted_keys"
    assert paths.view_cache_dir() == fake_home / ".epi" / "view-cache"
    assert os.environ.get("HOME") == str(fake_home)
