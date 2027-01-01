"""The MCP server on a person's own computer, used the way Claude Desktop uses it.

Claude sends the messages and a goal, nothing else. The answer used to carry the whole
file as text (over 650,000 characters for two messages; Claude accepts about 150,000),
and the file went to a temporary folder although the person had chosen a folder for
sealed files at install time.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

mcp_client = pytest.importorskip("mcp.client.stdio")

REPO = Path(__file__).resolve().parents[1]
EVENTS = [
    {"kind": "user.message", "content": {"text": "Approve invoice 8812 for payment"}},
    {"kind": "assistant.message", "content": {"text": "Approved, within the 5,000 limit."}},
]


@pytest.fixture
def local(tmp_path, monkeypatch):
    """Call the tools in this process as a local run, with a folder and a temp directory of its own."""
    import tempfile

    from epi_mcp import tools

    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(tmp_path / "chosen"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.delenv("EPI_MCP_PUBLIC_URL", raising=False)
    token = tools._current_subject.set("operator")
    yield tools, tmp_path / "chosen", temp
    tools._current_subject.reset(token)


def test_claude_desktop_seals_into_the_chosen_folder_with_a_short_answer(tmp_path):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    chosen, temp = tmp_path / "chosen", tmp_path / "temp"
    temp.mkdir()
    env = dict(os.environ, EPI_MCP_OUTPUT_DIR=str(chosen), EPI_MCP_KEYS_DIR=str(tmp_path / "keys"),
               EPI_NOTARIZE="0", TMPDIR=str(temp), TEMP=str(temp), TMP=str(temp),
               PYTHONPATH=os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")]))
    env.pop("EPI_MCP_PUBLIC_URL", None)
    server = StdioServerParameters(command=sys.executable, args=["-m", "epi_mcp.server"], env=env)

    async def _chat():
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                answers = []
                for _ in range(2):
                    out = await session.call_tool("epi_seal_record", {"events": EVENTS, "goal": "Invoice 8812"})
                    answers.append(out.content[0].text)
                last = json.loads(answers[-1])
                checked = await session.call_tool("epi_verify", {"artifact_id": last["artifact_id"]})
                return answers, json.loads(checked.content[0].text)

    answers, checked = asyncio.run(asyncio.wait_for(_chat(), 60))
    for text in answers:
        assert len(text) < 20_000
        sealed = json.loads(text)
        saved = Path(sealed["saved_to"])
        assert saved.is_file() and saved.parent == chosen.resolve() and saved.suffix == ".epi"
        assert str(saved) in sealed["share_text"] and sealed["sha256"] in sealed["share_text"]
        # Nothing here may send the person to a link or a deadline that does not exist.
        assert not sealed["view_url"] and not sealed["download_url"]
        assert "download_path" not in sealed and "retention" not in sealed and "epi_b64" not in sealed
    assert len(list(chosen.glob("*.epi"))) == 2  # the second file did not replace the first
    assert checked["integrity_ok"] and checked["signature_valid"]
    assert not list(temp.glob("epi_mcp_seal_*"))  # the chat does not stay behind as plain text


def test_the_file_can_still_be_asked_for_as_text(local):
    tools, chosen, _ = local
    sealed = tools.epi_seal_record_tool(EVENTS, include_bytes=True, local=True)
    assert sealed["epi_b64"] and Path(sealed["saved_to"]).parent == chosen.resolve()


def test_an_unusable_folder_does_not_lose_the_record(local, monkeypatch):
    """macOS and Windows can refuse an app access to Documents. Seal anyway, and say where the file is."""
    tools, _, temp = local

    def _refused():
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(tools, "_output_root", _refused)
    sealed = tools.epi_seal_record_tool(EVENTS, local=True)
    saved = Path(sealed["saved_to"])
    assert saved.is_file() and temp in saved.parents
    assert "Permission denied" in sealed["warnings"][0] and "copy it" in sealed["warnings"][0]
    assert sealed["retention"] == sealed["warnings"][0]
    assert "epi_b64" not in sealed


def test_deleting_says_that_the_persons_own_file_is_gone(local):
    tools, chosen, _ = local
    sealed = tools.epi_seal_record_tool(EVENTS, local=True)
    out = tools.epi_delete_artifact_tool(sealed["artifact_id"])
    assert not list(chosen.glob("*.epi"))
    assert "this computer" in out["note"] and "server's copy" not in out["note"]


def test_a_file_is_found_again_after_a_restart_and_after_renaming(local):
    """Claude Desktop starts the server anew each day. Yesterday's file is still in the folder."""
    tools, chosen, _ = local
    sealed = tools.epi_seal_record_tool(EVENTS, local=True)
    tools.ARTIFACTS.clear()  # what a restart does
    assert tools.epi_verify_tool(sealed["artifact_id"])["signature_valid"]

    renamed = Path(sealed["saved_to"]).rename(chosen / "invoice-8812.epi")
    assert tools.epi_verify_tool(sealed["artifact_id"])["signature_valid"]

    # A changed file is not the sealed file. Its path still works, and then the check says what is wrong.
    data = renamed.read_bytes()
    renamed.write_bytes(data + b"x")
    tools.ARTIFACTS.clear()
    with pytest.raises(ValueError, match="pass its path"):
        tools.epi_verify_tool(sealed["artifact_id"])

    renamed.write_bytes(data)
    assert tools.epi_delete_artifact_tool(sealed["artifact_id"])["deleted"]
    assert not list(chosen.glob("*.epi"))


def test_a_renamed_file_is_really_deleted_and_a_missing_one_is_not_called_deleted(local):
    tools, chosen, _ = local
    renamed, moved_away = (tools.epi_seal_record_tool(EVENTS, goal=g, local=True) for g in ("one", "two"))
    Path(renamed["saved_to"]).rename(chosen / "invoice-8812.epi")
    Path(moved_away["saved_to"]).unlink()
    assert tools.epi_delete_artifact_tool(renamed["artifact_id"])["deleted"]
    assert not list(chosen.glob("*.epi"))
    with pytest.raises(ValueError, match="no longer on the server"):
        tools.epi_delete_artifact_tool(moved_away["artifact_id"])


def test_claude_is_told_to_leave_the_size_and_place_options_alone():
    from epi_mcp.server import server

    tool = {t.name: t for t in asyncio.run(server.list_tools())}["epi_seal_record"]
    options = tool.input_schema["properties"]
    assert options["include_bytes"]["description"].startswith("Leave out.")
    assert options["output_path"]["description"].startswith("Leave out,")
    assert tool.input_schema["required"] == ["events"]


def test_a_caller_over_the_network_never_writes_into_the_folder(local, monkeypatch):
    tools, chosen, temp = local
    monkeypatch.setenv("EPI_MCP_PUBLIC_URL", "https://epi.example")
    token = tools._current_subject.set("someone-else")
    try:
        sealed = tools.epi_seal_record_tool(EVENTS)
    finally:
        tools._current_subject.reset(token)
    assert "saved_to" not in sealed and sealed["view_url"] and sealed["download_url"]
    assert temp in Path(sealed["epi_path"]).parents and not chosen.exists()


def _in_parallel(tools, count, **kwargs):
    """Seal ``count`` different records at the same moment, as parallel tool calls do."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    start = Barrier(count)

    def seal(number):
        events = [{"kind": "user.message", "content": {"text": f"record {number}"}}]
        start.wait()
        return tools.epi_seal_record_tool(events, local=True, **kwargs)

    with ThreadPoolExecutor(count) as pool:
        jobs = [pool.submit(contextvars.copy_context().run, seal, n) for n in range(count)]
        return [job.result() for job in jobs]


@pytest.mark.parametrize("name", [None, "invoice.epi"], ids=["no name given", "the same name given"])
def test_records_sealed_at_the_same_moment_are_all_kept(local, name):
    import hashlib

    tools, chosen, _ = local
    answers = _in_parallel(tools, 6, **({"output_path": name} if name else {}))

    on_disk = {hashlib.sha256(f.read_bytes()).hexdigest() for f in chosen.glob("*.epi")}
    assert len(on_disk) == 6
    assert {a["sha256"] for a in answers} == on_disk
    assert len({a["saved_to"] for a in answers}) == 6
    signers = {tools.epi_verify_tool(epi_path=a["saved_to"])["signer"] for a in answers}
    assert len(signers) == 1  # the key is made once, also when these are the first seals
    told = set()
    for answer in answers:
        assert hashlib.sha256(Path(answer["saved_to"]).read_bytes()).hexdigest() == answer["sha256"]
        assert tools.epi_verify_tool(epi_path=answer["saved_to"])["integrity_ok"]
        timeline = tools.epi_export_summary_tool(epi_path=answer["saved_to"])["timeline"]
        told.add(timeline[0]["content"]["text"])
    assert told == {f"record {n}" for n in range(6)}


def test_a_seal_that_fails_leaves_no_empty_file_and_touches_no_other(local, monkeypatch):
    from epi_mcp import records

    tools, chosen, _ = local
    first = tools.epi_seal_record_tool(EVENTS, output_path="invoice.epi", local=True)

    def broken(*_args, **_kwargs):
        raise OSError("the disk is full")

    monkeypatch.setattr(records.EPIContainer, "pack", broken)
    with pytest.raises(OSError, match="disk is full"):
        tools.epi_seal_record_tool(EVENTS, output_path="invoice.epi", local=True)
    assert [f.name for f in chosen.glob("*.epi")] == ["invoice.epi"]
    assert tools.epi_verify_tool(epi_path=first["saved_to"])["integrity_ok"]


def test_a_record_without_a_chosen_place_holds_only_its_own_files(tmp_path, monkeypatch):
    """The hosted server seals in the work folder, and everything in that folder goes into the record."""
    from epi_core.container import EPIContainer
    from epi_mcp import records

    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    sealed = records.seal_record(EVENTS)
    listed = EPIContainer.read_manifest(Path(sealed["epi_path"])).file_manifest
    assert "steps.jsonl" in listed
    assert not [name for name in listed if name.endswith(".epi")]
