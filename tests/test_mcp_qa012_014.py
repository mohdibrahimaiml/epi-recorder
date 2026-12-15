"""QA-012/QA-013/QA-014: MCP ownership, output-path confinement, errors."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from epi_mcp import tools as mcp_tools
from epi_mcp.tools import (
    _current_subject,
    epi_delete_artifact_tool,
    epi_seal_record_tool,
)

try:
    from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
except Exception:  # pragma: no cover - older SDK layout
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore

    UnexpectedToolError = ToolError  # type: ignore


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("EPI_MCP_PUBLIC_URL", raising=False)
    out_root = tmp_path / "outroot"
    out_root.mkdir()
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(out_root))
    monkeypatch.setattr(mcp_tools, "_OUTPUT_ROOT", out_root, raising=False)
    yield out_root


def _as(subject: str):
    return _current_subject.set(subject)


def _reset(token):
    _current_subject.reset(token)


def _seal(subject: str, **kw):
    token = _as(subject)
    try:
        return epi_seal_record_tool([{"role": "user", "content": "hello"}], goal="qa012", **kw)
    finally:
        _reset(token)


def _delete(subject: str, artifact_id: str):
    token = _as(subject)
    try:
        return epi_delete_artifact_tool(artifact_id)
    finally:
        _reset(token)


MISS = "That sealed file is no longer on the server."


def test_subject_a_seals_and_deletes_own():
    sealed = _seal("alice")
    out = _delete("alice", sealed["artifact_id"])
    assert out["deleted"] is True


def test_subject_b_cannot_delete_a():
    sealed = _seal("alice")
    with pytest.raises(ValueError, match="no longer on the server"):
        _delete("bob", sealed["artifact_id"])


def test_operator_cannot_delete_a():
    sealed = _seal("alice")
    with pytest.raises(ValueError, match="no longer on the server"):
        _delete("operator", sealed["artifact_id"])


def test_operator_deletes_own_managed():
    sealed = _seal("operator")
    out = _delete("operator", sealed["artifact_id"])
    assert out["deleted"] is True


def test_operator_deletes_own_output_path_file(_isolated):
    target = _isolated / "mine.epi"
    sealed = _seal("operator", output_path=str(target))
    out = _delete("operator", sealed["artifact_id"])
    assert out["deleted"] is True


def test_subject_cannot_delete_operator_output_path_file(_isolated):
    target = _isolated / "mine2.epi"
    sealed = _seal("operator", output_path=str(target))
    with pytest.raises(ValueError, match="no longer on the server"):
        _delete("alice", sealed["artifact_id"])


# --- QA-013: output_path confinement -------------------------------------


@pytest.mark.parametrize(
    "bad",
    ["../x.epi", "sub/../../x.epi", "x.txt"],
)
def test_output_path_traversal_and_suffix_refused(_isolated, bad):
    with pytest.raises(ValueError):
        _seal("operator", output_path=bad)


def test_output_path_absolute_outside_root_refused(_isolated, tmp_path):
    outside = tmp_path / "elsewhere.epi"
    with pytest.raises(ValueError):
        _seal("operator", output_path=str(outside))
    assert not outside.exists()


def test_output_path_symlinked_dir_refused(_isolated, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = _isolated / "linkdir"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        _seal("operator", output_path=str(link / "x.epi"))


def test_output_path_existing_non_epi_refused_and_intact(_isolated):
    keep = _isolated / "keep.txt"
    keep.write_text("SENTINEL", encoding="utf-8")
    with pytest.raises(ValueError):
        _seal("operator", output_path=str(keep))
    assert keep.read_text(encoding="utf-8") == "SENTINEL"


def test_output_path_inside_root_works(_isolated):
    target = _isolated / "sub" / "run.epi"
    sealed = _seal("operator", output_path=str(target))
    assert Path(sealed["epi_path"]).resolve() == target.resolve()
    assert target.exists()


def test_network_subject_output_path_ignored(_isolated, tmp_path):
    requested = tmp_path / "requested.epi"
    sealed = _seal("alice", output_path=str(requested))
    assert not requested.exists()
    assert Path(sealed["epi_path"]).resolve() != requested.resolve()


# --- QA-014: error mapping at the manager level ---------------------------


def _call(name, args):
    from epi_mcp.server import server

    return asyncio.run(server.call_tool(name, args))


def test_unknown_tool_raises_tool_error():
    with pytest.raises(ToolError, match="Unknown tool"):
        _call("no_such_tool", {"x": 1})


def test_wrong_argument_type_is_validation_error():
    with pytest.raises(ToolError, match="validation error"):
        _call("epi_seal_record", {"events": "not-a-list"})


def test_delete_unknown_is_specific_tool_error():
    token = _as("operator")
    try:
        with pytest.raises(ToolError, match="no longer on the server"):
            _call("epi_delete_artifact", {"artifact_id": "nope123"})
    finally:
        _reset(token)


def test_too_large_record_is_specific_tool_error():
    token = _as("operator")
    try:
        with pytest.raises(ToolError, match="too large"):
            _call(
                "epi_seal_record",
                {"events": [{"role": "user", "content": "x" * 9_000_000}]},
            )
    finally:
        _reset(token)


def test_unexpected_exception_is_generic_without_paths(monkeypatch):
    def boom(_path):
        raise RuntimeError("boom at /home/secret/server.log Traceback frame")

    monkeypatch.setattr(mcp_tools, "verify_artifact", boom)
    token = _as("operator")
    try:
        with pytest.raises(UnexpectedToolError) as exc_info:
            _call(
                "epi_seal_record",
                {"events": [{"role": "user", "content": "hello"}]},
            )
    finally:
        _reset(token)
    message = str(exc_info.value)
    assert "/home/" not in message
    assert "Traceback" not in message
    assert "secret" not in message


def test_oidc_operator_subject_is_remapped(monkeypatch):
    """An authenticated subject literally named 'operator' must not gain
    operator privileges when auth is configured (QA-012.2)."""
    from epi_mcp import auth as mcp_auth

    monkeypatch.setattr(mcp_auth, "_verify_oidc", lambda token: "operator")
    monkeypatch.setenv("EPI_MCP_TOKEN", "static-token-123")
    assert mcp_auth.verify_bearer_token("some-oidc-token") == "operator-oidc"
