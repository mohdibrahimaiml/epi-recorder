"""The Claude Desktop bundle must describe the server it actually starts.

Claude Desktop shows a bundle's tools and prompts from manifest.json before the
server runs. If they drift from the live server, people approve one thing and
get another. This needs the ``mcp`` package, so it lives apart from the
stdlib-only registry checks.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("mcp")

MANIFEST = Path(__file__).resolve().parents[1] / "mcp_package" / "bundle" / "manifest.json"


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_bundle_lists_exactly_the_live_tools():
    from epi_mcp.server import server

    live = {t.name for t in asyncio.run(server.list_tools())}
    assert {t["name"] for t in _manifest()["tools"]} == live


def test_bundle_prompts_match_the_live_prompts_word_for_word():
    from epi_mcp.server import server

    live = {p.name: p for p in asyncio.run(server.list_prompts())}
    bundled = {p["name"]: p for p in _manifest()["prompts"]}
    assert set(bundled) == set(live)
    for name, prompt in bundled.items():
        assert prompt["description"] == live[name].description
        result = asyncio.run(server.get_prompt(name))
        text = " ".join(getattr(m.content, "text", "") for m in result.messages)
        assert prompt["text"] == text
