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

    # The old writer computed total_steps with splitlines(), so the raw
    # U+2028 inside step 0 inflated the signed count by one. Simulate that
    # faithfully: the manifest carries the legacy recount, not len(steps).
    legacy_total = sum(1 for line in steps_bytes.decode("utf-8").splitlines() if line.strip())
    assert legacy_total == len(steps) + 1
    epi_file = _build_old_epi(tmp_path, steps_bytes, legacy_total, "old.epi")

    result, report = _verify_json(epi_file)
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True
    assert report["facts"]["chain_ok"] is True
    assert report["facts"]["step_count_legacy_miscount"] is True
    assert report["metadata"]["steps_count"] == legacy_total


def _build_old_epi(tmp_path: Path, steps_bytes: bytes, total_steps: int, name: str) -> Path:
    """Pack steps_bytes under a signed manifest claiming total_steps."""
    source_dir = tmp_path / f"source-{name}"
    source_dir.mkdir()
    (source_dir / "steps.jsonl").write_bytes(steps_bytes)
    signing_key = Ed25519PrivateKey.generate()
    manifest = sign_manifest(
        ManifestModel(
            workflow_id=uuid4(),
            created_at=utc_now(),
            cli_command="python test.py",
            total_steps=total_steps,
            file_manifest={"steps.jsonl": hashlib.sha256(steps_bytes).hexdigest()},
        ),
        signing_key,
        key_name="test",
    )
    epi_file = tmp_path / name
    EPIContainer.pack(
        source_dir,
        manifest,
        epi_file,
        signer_function=lambda m: sign_manifest(m, signing_key, "test"),
    )
    # pack() recounts total_steps with the current (correct) reader before
    # signing, overwriting the legacy total. Rewrite manifest.json with the
    # requested total and re-sign so the file looks exactly like one sealed
    # by a pre-QA-009 writer (whose recount used splitlines()).
    from epi_core.manifest_members import manifest_storage_json

    with zipfile.ZipFile(epi_file) as zf:
        entries = [(item, zf.read(item.filename)) for item in zf.infolist()]
    manifest_dict = next(data for item, data in entries if item.filename == "manifest.json")
    model = ManifestModel(**json.loads(manifest_dict))
    model.total_steps = total_steps
    signed = sign_manifest(model, signing_key, key_name="test")
    new_manifest = manifest_storage_json(signed).encode("utf-8")
    with zipfile.ZipFile(epi_file, "w") as zf:
        for item, data in entries:
            zf.writestr(item, new_manifest if item.filename == "manifest.json" else data)
    return epi_file


def _old_steps_bytes() -> bytes:
    ch = "\u2028"
    first = {
        "index": 0,
        "timestamp": "2026-01-01T00:00:00Z",
        "kind": "tool.call",
        "content": {"tool": "lookup", "input": {"q": f"a{ch}b"}},
        "prev_hash": "CHAIN_START",
    }
    second = {
        "index": 1,
        "timestamp": "2026-01-01T00:00:01Z",
        "kind": "tool.response",
        "content": {"tool": "lookup", "output": {"ok": True}},
        "prev_hash": get_canonical_hash(StepModel(**first), format="json"),
    }
    return ("\n".join(json.dumps(s, ensure_ascii=False) for s in (first, second)) + "\n").encode(
        "utf-8"
    )


def _legacy_count(steps_bytes: bytes) -> int:
    return sum(1 for line in steps_bytes.decode("utf-8").splitlines() if line.strip())


def test_legacy_file_with_step_deleted_still_fails(tmp_path):
    """Deleting a step line breaks the steps hash: the legacy-count
    acceptance is gated on steps_hash_ok, so this must FAIL."""
    steps_bytes = _old_steps_bytes()
    epi_file = _build_old_epi(tmp_path, steps_bytes, _legacy_count(steps_bytes), "victim.epi")

    lines = [
        line for line in steps_bytes.decode("utf-8").split("\n") if line.strip()
    ]
    tampered_bytes = ("\n".join(lines[:-1]) + "\n").encode("utf-8")
    tampered = tmp_path / "tampered.epi"
    with zipfile.ZipFile(epi_file) as src, zipfile.ZipFile(tampered, "w") as dst:
        for item in src.infolist():
            data = tampered_bytes if item.filename == "steps.jsonl" else src.read(item.filename)
            dst.writestr(item, data)

    result, report = _verify_json(tampered)
    assert result.exit_code != 0, result.output
    assert report["facts"]["integrity_ok"] is False
    assert report["facts"]["step_count_legacy_miscount"] is False


def test_total_steps_matching_neither_count_fails(tmp_path):
    """A signed total matching neither the real count nor the legacy
    splitlines recount must FAIL even though the steps hash is intact."""
    steps_bytes = _old_steps_bytes()
    real_count = sum(1 for line in steps_bytes.decode("utf-8").split("\n") if line.strip())
    wrong_total = max(real_count, _legacy_count(steps_bytes)) + 5
    epi_file = _build_old_epi(tmp_path, steps_bytes, wrong_total, "wrong.epi")

    result, report = _verify_json(epi_file)
    assert result.exit_code != 0, result.output
    assert report["facts"]["integrity_ok"] is False
    assert report["facts"]["step_count_legacy_miscount"] is False


LEGACY_FIXTURE = Path(__file__).parent / "fixtures" / "legacy_u2028_4127.epi"


def test_real_legacy_4127_fixture_verifies():
    """A .epi sealed by released 4.12.7 (raw U+2028/U+2029 in tool input,
    splitlines-counted total_steps) verifies on current code."""
    assert LEGACY_FIXTURE.exists()
    manifest_total = _manifest_total_steps(LEGACY_FIXTURE)
    with zipfile.ZipFile(LEGACY_FIXTURE) as zf:
        raw = zf.read("steps.jsonl")
    real_count = sum(1 for line in raw.decode("utf-8").split("\n") if line.strip())
    assert manifest_total > real_count  # the fixture really is miscounted

    result, report = _verify_json(LEGACY_FIXTURE)
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True
    assert report["facts"]["chain_ok"] is True
    assert report["facts"]["step_count_legacy_miscount"] is True


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_website_verifier_reads_real_legacy_fixture_as_intact():
    helper = Path(__file__).parent / "helpers" / "verify_epi_node.mjs"
    proc = subprocess.run(
        [shutil.which("node"), str(helper), str(LEGACY_FIXTURE)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["integrity"] is True, report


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
