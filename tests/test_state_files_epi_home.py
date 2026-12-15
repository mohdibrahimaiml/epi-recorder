"""State files must honour EPI_HOME (addendum C).

`epi_core/webhook.py` resolved the witness outbox from `Path.home()` (only
a raw, unexpanded `EPI_HOME` string was honoured) and
`epi_core/platform/associate.py` froze `.filetype_registered` under
`~/.epi` at import time. Both now resolve through `epi_core/paths.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture()
def fake_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    (home / ".epi").mkdir(parents=True)
    epi_home = tmp_path / "epi-home"
    epi_home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(epi_home))
    return home, epi_home


def test_witness_outbox_path_uses_epi_home(fake_layout, monkeypatch):
    from epi_core.webhook import outbox_path

    home, epi_home = fake_layout
    assert outbox_path() == epi_home / "witness_outbox.jsonl"
    # Expansion matches epi_core.paths (_env_path): ~ and $VARS expand.
    monkeypatch.setenv("EPI_HOME", "~/epi-home")
    assert outbox_path() == home / "epi-home" / "witness_outbox.jsonl"


def test_witness_outbox_write_lands_under_epi_home(fake_layout):
    from epi_core.webhook import append_outbox_entry, read_outbox

    home, epi_home = fake_layout
    entry = append_outbox_entry({"receipt": "r1"}, ["https://example.invalid/hook"])
    assert (epi_home / "witness_outbox.jsonl").is_file()
    assert not (home / ".epi" / "witness_outbox.jsonl").exists()
    assert read_outbox()[0]["id"] == entry["id"]


def test_filetype_flag_uses_epi_home(fake_layout):
    from epi_core.platform.associate import (
        _clear_registered,
        _get_registration_state,
        _set_registration_state,
    )

    home, epi_home = fake_layout
    _set_registration_state()
    flag = epi_home / ".filetype_registered"
    assert flag.is_file()
    assert not (home / ".epi" / ".filetype_registered").exists()
    assert _get_registration_state()
    _clear_registered()
    assert not flag.exists()
