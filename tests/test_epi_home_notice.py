"""The empty-$EPI_HOME/keys notice must be one clean line, not a raw
Python warning with a source path/line (addendum B).

CLI use prints once to stderr; library use keeps `warnings.warn` with a
dedicated category so callers can filter it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _layout(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "home"
    (home / ".epi" / "keys").mkdir(parents=True)
    (home / ".epi" / "keys" / "default.pub").write_text("ab" * 32, encoding="utf-8")
    epi_home = tmp_path / "epi-home"
    (epi_home / "keys").mkdir(parents=True)
    return home, epi_home


def test_cli_notice_is_one_clean_line_no_source_path(tmp_path: Path, monkeypatch):
    home, epi_home = _layout(tmp_path)
    env = dict(os.environ)
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "EPI_HOME": str(epi_home),
            "PYTHONPATH": str(REPO),
            "EPI_NOTARIZE": "0",
        }
    )
    env.pop("EPI_KEYS_DIR", None)
    result = subprocess.run(
        [sys.executable, "-m", "epi_cli", "keys", "list"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(tmp_path),
        timeout=120,
    )
    combined = (result.stdout or "") + (result.stderr or "")
    assert combined.count("EPI_HOME is set") == 1, combined
    assert "keys.py" not in combined, combined
    assert "UserWarning" not in combined, combined
    assert "are not used" in combined  # wording/copy guidance kept


def test_library_use_warns_with_dedicated_category(tmp_path, monkeypatch):
    home, epi_home = _layout(tmp_path)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(epi_home))
    monkeypatch.delenv("EPI_KEYS_DIR", raising=False)

    import epi_core.keys as keys_module
    from epi_core.keys import KeyManager

    keys_module._EMPTY_EPI_HOME_NOTICE_SHOWN = False
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        KeyManager()
    ours = [w for w in caught if "EPI_HOME is set" in str(w.message)]
    assert len(ours) == 1, [str(w.message) for w in caught]
    assert ours[0].category.__name__ == "EpiHomeKeyNotice"
    # No internal source line: the warning must not point into epi_core/keys.py.
    assert "keys.py" not in str(ours[0].filename)
