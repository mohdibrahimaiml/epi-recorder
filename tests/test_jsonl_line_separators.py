"""QA-009: JSONL readers must split on "\\n" only, and writers must escape
U+2028/U+2029/U+0085 so a single JSON line never becomes several lines.

``str.splitlines()`` also splits on \\x0b, \\x0c, \\x1c, \\x1d, \\x1e, \\x85,
U+2028 and U+2029. When a tool input/output contains one of those
characters, the old readers broke one step into several fragments, so a
genuine recording verified as "changed after sealing".
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from epi_cli.main import app as main_app
from epi_core.container import EPIContainer
from epi_core.schemas import ManifestModel, StepModel
from epi_core.serialize import get_canonical_hash
from epi_core.time_utils import utc_now
from epi_core.trust import sign_manifest
from epi_recorder.api import record

runner = CliRunner()

SEPARATORS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029", "\r\n", "\r"]


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))


def _record_with_char(tmp_path: Path, ch: str) -> Path:
    epi_file = tmp_path / "run.epi"
    with record(str(epi_file), goal="qa-009") as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": f"before{ch}after"})
        agent.tool_result("lookup", {"out": f"x{ch}y"})
        agent.decision(f"done{ch}")
    return epi_file


def _manifest_total_steps(epi_file: Path) -> int:
    with zipfile.ZipFile(epi_file) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    return int(manifest["total_steps"])


def _verify_json(epi_file: Path):
    result = runner.invoke(main_app, ["verify", str(epi_file), "--json"])
    text = result.output or ""
    report = json.loads(text[text.find("{") : text.rfind("}") + 1])
    return result, report


@pytest.mark.parametrize("ch", SEPARATORS, ids=[repr(c) for c in SEPARATORS])
def test_separator_round_trips_and_verifies(tmp_path, ch):
    epi_file = _record_with_char(tmp_path, ch)
    manifest_total = _manifest_total_steps(epi_file)

    result, report = _verify_json(epi_file)
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True
    assert report["facts"]["chain_ok"] is True
    assert report["metadata"]["steps_count"] == manifest_total

    # The decoded value round-trips exactly, character included.
    with zipfile.ZipFile(epi_file) as zf:
        raw_steps = zf.read("steps.jsonl")
    steps = [json.loads(line) for line in raw_steps.decode("utf-8").split("\n") if line.strip()]
    assert len(steps) == manifest_total

    def all_strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from all_strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from all_strings(item)

    assert any(ch in s for s in all_strings(steps)), f"{ch!r} did not round-trip"

    # analyze reads the same file without error.
    analyzed = runner.invoke(main_app, ["analyze", str(epi_file)])
    assert analyzed.exit_code == 0, analyzed.output

    # view --extract extracts the same number of steps.
    dest = tmp_path / "extracted"
    viewed = runner.invoke(main_app, ["view", str(epi_file), "--extract", str(dest)])
    assert viewed.exit_code == 0, viewed.output
    extracted_steps = dest / "steps.jsonl"
    assert extracted_steps.exists()
    extracted = [
        json.loads(line)
        for line in extracted_steps.read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    assert len(extracted) == manifest_total


def test_writer_escapes_line_and_paragraph_separators(tmp_path):
    epi_file = _record_with_char(tmp_path, "\u2028")
    with zipfile.ZipFile(epi_file) as zf:
        raw = zf.read("steps.jsonl")
    assert "\u2028".encode("utf-8") not in raw
    assert b"\\u2028" in raw


def test_writer_escapes_next_line_char(tmp_path):
    epi_file = _record_with_char(tmp_path, "\x85")
    with zipfile.ZipFile(epi_file) as zf:
        raw = zf.read("steps.jsonl")
    assert "\x85".encode() not in raw
    assert b"\\u0085" in raw


def test_iter_jsonl_lines_splits_on_lf_only():
    from epi_core.jsonl import iter_jsonl_lines

    text = '{"a": 1}\r\n{"b": 2}\n\n   \n{"c": "x\u2028y"}'
    assert list(iter_jsonl_lines(text)) == ['{"a": 1}', '{"b": 2}', '{"c": "x\u2028y"}']


def test_iter_jsonl_lines_no_final_newline_and_whitespace_only_lines():
    from epi_core.jsonl import iter_jsonl_lines

    assert list(iter_jsonl_lines('{"a": 1}')) == ['{"a": 1}']
    assert list(iter_jsonl_lines("  \n\t\n")) == []
    assert list(iter_jsonl_lines("")) == []


def test_escaped_and_raw_lines_hash_equal():
    from epi_core.jsonl import dumps_jsonl_line

    obj = {
        "index": 0,
        "timestamp": "2026-01-01T00:00:00Z",
        "kind": "tool.call",
        "content": {"q": "a\u2028b\u2029c\x85d"},
    }
    raw_line = json.dumps(obj, ensure_ascii=False)
    escaped_line = dumps_jsonl_line(obj)
    assert (
        "\u2028" not in escaped_line and "\u2029" not in escaped_line and "\x85" not in escaped_line
    )
    assert json.loads(escaped_line) == obj
    assert get_canonical_hash(StepModel(**json.loads(raw_line))) == get_canonical_hash(
        StepModel(**json.loads(escaped_line))
    )


def test_old_file_with_raw_separator_still_verifies(tmp_path):
    """A file sealed by an old writer (raw U+2028 in steps.jsonl) must verify."""
    ch = "\u2028"
    steps = [
        {
            "index": 0,
            "timestamp": "2026-01-01T00:00:00Z",
            "kind": "tool.call",
            "content": {"tool": "lookup", "input": {"q": f"a{ch}b"}},
            "prev_hash": "CHAIN_START",
        },
    ]
    steps[0]["prev_hash"] = "CHAIN_START"
    second = {
        "index": 1,
        "timestamp": "2026-01-01T00:00:01Z",
        "kind": "tool.response",
        "content": {"tool": "lookup", "output": {"ok": True}},
        "prev_hash": get_canonical_hash(StepModel(**steps[0]), format="json"),
    }
    steps.append(second)
    # Old writer: raw separator, no escaping.
    steps_bytes = ("\n".join(json.dumps(s, ensure_ascii=False) for s in steps) + "\n").encode(
        "utf-8"
    )
    assert ch.encode("utf-8") in steps_bytes

    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "steps.jsonl").write_bytes(steps_bytes)
    signing_key = Ed25519PrivateKey.generate()
    manifest = sign_manifest(
        ManifestModel(
            workflow_id=uuid4(),
            created_at=utc_now(),
            cli_command="python test.py",
            total_steps=len(steps),
            file_manifest={"steps.jsonl": hashlib.sha256(steps_bytes).hexdigest()},
        ),
        signing_key,
        key_name="test",
    )
    epi_file = tmp_path / "old.epi"
    EPIContainer.pack(
        source_dir,
        manifest,
        epi_file,
        signer_function=lambda m: sign_manifest(m, signing_key, "test"),
    )

    result, report = _verify_json(epi_file)
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True
    assert report["facts"]["chain_ok"] is True
    assert report["metadata"]["steps_count"] == len(steps)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_website_verifier_reads_u2028_file_as_intact(tmp_path):
    """The browser verifier splits steps on '\\n' only, so it already read
    these files correctly; pin that behaviour so it cannot regress."""
    epi_file = _record_with_char(tmp_path, "\u2028")
    helper = Path(__file__).parent / "helpers" / "verify_epi_node.mjs"
    proc = subprocess.run(
        [shutil.which("node"), str(helper), str(epi_file)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["integrity"] is True, report
