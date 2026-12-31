"""MCP output root must not depend on the server's start-up cwd.

MCP clients start servers in arbitrary folders (the .mcpb bundle folder via
`uv run --directory`, `/`, `$HOME`). The operator `output_path` root is
`EPI_MCP_OUTPUT_DIR` when set, else `$EPI_HOME/output` when `EPI_HOME` is
set, else the fixed `~/Documents/EPI` — created on first use.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from epi_mcp.tools import _validate_output_path

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "userhome"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Path.home() on Windows
    monkeypatch.delenv("EPI_MCP_OUTPUT_DIR", raising=False)
    monkeypatch.delenv("EPI_HOME", raising=False)
    return home


@pytest.mark.parametrize("cwd_name", ["root-ish", "userhome", "deep/nested"])
def test_relative_output_lands_in_fixed_default(fake_home, tmp_path, monkeypatch, cwd_name):
    start = fake_home if cwd_name == "userhome" else tmp_path / cwd_name
    start.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(start)

    resolved = _validate_output_path("claim.epi")

    assert resolved == (fake_home / "Documents" / "EPI" / "claim.epi").resolve()
    assert (fake_home / "Documents" / "EPI").is_dir()


def test_default_folder_created_mode_0700(fake_home, tmp_path, monkeypatch):
    if Path.home() != fake_home.resolve():
        pytest.skip("Path.home() does not follow HOME/USERPROFILE here")
    monkeypatch.chdir(tmp_path)
    _validate_output_path("claim.epi")
    root = fake_home / "Documents" / "EPI"
    if os_name_is_posix():
        assert stat.S_IMODE(root.stat().st_mode) == 0o700


def os_name_is_posix() -> bool:
    import os

    return os.name == "posix"


def test_epi_home_output_when_epi_home_set(fake_home, tmp_path, monkeypatch):
    epi_home = tmp_path / "epi-state"
    monkeypatch.setenv("EPI_HOME", str(epi_home))
    monkeypatch.chdir(tmp_path)

    resolved = _validate_output_path("claim.epi")
    assert resolved == (epi_home / "output" / "claim.epi").resolve()
    assert (epi_home / "output").is_dir()


def test_env_output_dir_overrides_default(fake_home, tmp_path, monkeypatch):
    chosen = tmp_path / "chosen"
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(chosen))
    monkeypatch.chdir(tmp_path)

    resolved = _validate_output_path("sub/claim.epi")
    assert resolved == (chosen / "sub" / "claim.epi").resolve()


@pytest.mark.parametrize(
    "bad",
    ["../escape.epi", "sub/../../escape.epi", "claim.txt"],
)
def test_escapes_still_refused(fake_home, tmp_path, monkeypatch, bad):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        _validate_output_path(bad)


def test_escape_message_names_env_and_folder(fake_home, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError) as excinfo:
        _validate_output_path("../escape.epi")
    message = str(excinfo.value)
    assert "EPI_MCP_OUTPUT_DIR" in message
    assert "Documents" in message and "EPI" in message


@pytest.mark.parametrize("value", ["${HOME}/Documents/EPI", "${user_config.output_dir}", ""])
def test_a_placeholder_nobody_filled_in_is_not_a_folder(fake_home, tmp_path, monkeypatch, value):
    """Anthropic's bundle library hands our default over as the bare text "${HOME}/Documents/EPI"
    when the person never changed the setting. Files must not go into a folder called "${HOME}"."""
    start = tmp_path / "extension"
    start.mkdir()
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", value)
    monkeypatch.chdir(start)

    resolved = _validate_output_path("claim.epi")

    assert resolved == (fake_home / "Documents" / "EPI" / "claim.epi").resolve()
    assert not list(start.iterdir())


def test_bundle_manifest_exposes_output_dir_user_config():
    manifest = json.loads(
        (REPO / "mcp_package" / "bundle" / "manifest.json").read_text(encoding="utf-8")
    )
    output_dir = manifest["user_config"]["output_dir"]
    assert output_dir["type"] == "directory"
    assert output_dir["title"] == "Folder for sealed files"
    assert output_dir["required"] is False
    env = manifest["server"]["mcp_config"]["env"]
    assert env["EPI_MCP_OUTPUT_DIR"] == "${user_config.output_dir}"
