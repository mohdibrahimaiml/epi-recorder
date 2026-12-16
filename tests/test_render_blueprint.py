"""Render blueprint build commands must only name extras that exist.

The legacy verify portal failed to deploy (2026-12-16) because render.yaml
still installed ".[gateway]" after that extra was removed; pip silently
ignores an unknown extra, so FastAPI was never installed and the start
command crashed. Keep render.yaml and pyproject.toml in step.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _extras() -> dict[str, list[str]]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["optional-dependencies"]


def _render_build_extras(path: Path) -> list[tuple[str, list[str]]]:
    text = path.read_text(encoding="utf-8")
    found = []
    for match in re.finditer(r'buildCommand:\s*pip install -e "\.\[([^\]]+)\]"', text):
        found.append((match.group(1), [e.strip() for e in match.group(1).split(",") if e.strip()]))
    return found


def test_render_build_commands_only_use_defined_extras():
    extras = _extras()
    commands = _render_build_extras(ROOT / "render.yaml")
    assert commands, "no buildCommand found in render.yaml"
    for raw, names in commands:
        for name in names:
            assert name in extras, f"render.yaml uses undefined extra {name!r} in .[{raw}]"


def test_verify_portal_extra_has_its_framework_dependencies():
    portal = " ".join(_extras().get("portal", [])).lower()
    for dep in ("fastapi", "uvicorn", "python-multipart"):
        assert dep in portal, f"portal extra is missing {dep}"


def test_verify_portal_build_uses_portal_extra():
    commands = _render_build_extras(ROOT / "render.yaml")
    portal_cmds = [raw for raw, names in commands if "portal" in names]
    assert portal_cmds, "render.yaml epi-verify must install the portal extra"
    for rel in ("verify_portal/static/render.yaml", "verify_portal/Dockerfile"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert ".[gateway]" not in text, f"{rel} still references the removed gateway extra"
