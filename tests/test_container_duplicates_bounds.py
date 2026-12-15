"""QA-001/QA-004/QA-002: container-level attacks must fail verify.

Duplicate (incl. normalised) member names, prefix/trailing bytes, archive
comments and extra fields are rejected; member order (mimetype first) is
not covered by the seal and does not change the verdict.
"""

from __future__ import annotations

import struct
import unicodedata
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as main_app
from epi_recorder.api import record

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))


@pytest.fixture()
def clean_epi(tmp_path) -> Path:
    epi_file = tmp_path / "clean.epi"
    with record(str(epi_file), goal="container tests") as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"id": "A-1"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    return epi_file


def _members(path: Path):
    with zipfile.ZipFile(path) as zf:
        return [
            (
                zipfile.ZipInfo(i.filename, date_time=i.date_time),
                i.compress_type,
                i.external_attr,
                zf.read(i.filename),
            )
            for i in zf.infolist()
        ]


def _write(path: Path, members, comment: bytes | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for info, _ct, _ea, data in members:
            info.compress_type = _ct
            info.external_attr = _ea
            zf.writestr(info, data)
        if comment is not None:
            zf.comment = comment
    return path


def _verify(path: Path):
    return runner.invoke(main_app, ["verify", str(path)])


def _tamper_steps(data: bytes) -> bytes:
    return data.replace(b'"lookup"', b'"lookuX"', 1) if b'"lookup"' in data else data + b" "


def _dup_steps(tmp_path, clean_epi, forged_first: bool) -> Path:
    members = _members(clean_epi)
    idx = next(i for i, (info, *_rest) in enumerate(members) if info.filename == "steps.jsonl")
    info, ct, ea, data = members[idx]
    forged = (zipfile.ZipInfo(info.filename, date_time=info.date_time), ct, ea, _tamper_steps(data))
    if forged_first:
        members = members[:idx] + [forged] + members[idx:]
    else:
        members = members[: idx + 1] + [forged] + members[idx + 1 :]
    return _write(tmp_path / "dup.epi", members)


def test_duplicate_steps_forged_first_fails(tmp_path, clean_epi):
    result = _verify(_dup_steps(tmp_path, clean_epi, forged_first=True))
    assert result.exit_code == 1, result.output
    assert "entries named" in result.output


def test_duplicate_steps_forged_last_fails(tmp_path, clean_epi):
    result = _verify(_dup_steps(tmp_path, clean_epi, forged_first=False))
    assert result.exit_code == 1, result.output
    assert "entries named" in result.output


@pytest.mark.parametrize("member", ["manifest.json", "artifacts/manifest.json"])
def test_duplicate_other_members_fail(tmp_path, clean_epi, member):
    members = _members(clean_epi)
    names = [info.filename for info, *_ in members]
    if member not in names:
        pytest.skip(f"{member} not in sealed file")
    idx = names.index(member)
    members = members[: idx + 1] + [members[idx]] + members[idx + 1 :]
    result = _verify(_write(tmp_path / "dup2.epi", members))
    assert result.exit_code == 1, result.output
    assert "entries named" in result.output


@pytest.mark.parametrize(
    "extra_name",
    [
        "Steps.jsonl",
        "./steps.jsonl",
        "../evil.epi",
        "/abs.epi",
        "C:\\evil.epi",
    ],
)
def test_conflicting_member_names_fail(tmp_path, clean_epi, extra_name):
    members = _members(clean_epi)
    members.append((zipfile.ZipInfo(extra_name), zipfile.ZIP_STORED, 0, b"x"))
    result = _verify(_write(tmp_path / "conflict.epi", members))
    assert result.exit_code == 1, result.output


def test_backslash_and_slash_pair_fail(tmp_path, clean_epi):
    members = _members(clean_epi)
    members.append((zipfile.ZipInfo("a\\b.txt"), zipfile.ZIP_STORED, 0, b"x"))
    members.append((zipfile.ZipInfo("a/b.txt"), zipfile.ZIP_STORED, 0, b"y"))
    result = _verify(_write(tmp_path / "pair.epi", members))
    assert result.exit_code == 1, result.output


def test_nfd_nfc_pair_fail(tmp_path, clean_epi):
    nfc = unicodedata.normalize("NFC", "café.txt")
    nfd = unicodedata.normalize("NFD", "café.txt")
    members = _members(clean_epi)
    members.append((zipfile.ZipInfo(nfc), zipfile.ZIP_STORED, 0, b"x"))
    members.append((zipfile.ZipInfo(nfd), zipfile.ZIP_STORED, 0, b"y"))
    result = _verify(_write(tmp_path / "nfc.epi", members))
    assert result.exit_code == 1, result.output


def test_directory_shadowing_file_fails(tmp_path, clean_epi):
    members = _members(clean_epi)
    members.append((zipfile.ZipInfo("steps.jsonl/"), zipfile.ZIP_STORED, 0, b""))
    result = _verify(_write(tmp_path / "shadow.epi", members))
    assert result.exit_code == 1, result.output


def test_view_extract_and_analyze_refuse_duplicate(tmp_path, clean_epi):
    dup = _dup_steps(tmp_path, clean_epi, forged_first=True)
    viewed = runner.invoke(main_app, ["view", str(dup), "--extract", str(tmp_path / "out")])
    assert viewed.exit_code != 0, viewed.output
    assert "Traceback" not in viewed.output
    analyzed = runner.invoke(main_app, ["analyze", str(dup)])
    assert analyzed.exit_code == 1, analyzed.output
    assert "Traceback" not in analyzed.output


# --- QA-004/QA-002: exact ZIP bounds -------------------------------------


def test_prepended_byte_fails(tmp_path, clean_epi):
    data = clean_epi.read_bytes()
    bad = tmp_path / "prefixed.epi"
    bad.write_bytes(b"X" + data)
    result = _verify(bad)
    assert result.exit_code == 1, result.output
    assert "unexpected bytes before the archive" in " ".join(result.output.split())


def test_prepended_html_fails(tmp_path, clean_epi):
    data = clean_epi.read_bytes()
    bad = tmp_path / "polyglot.epi"
    bad.write_bytes(b"<html><body>hi</body></html>\n" + data)
    result = _verify(bad)
    assert result.exit_code == 1, result.output
    assert "unexpected bytes before the archive" in " ".join(result.output.split())


def test_appended_bytes_fail(tmp_path, clean_epi):
    bad = tmp_path / "appended.epi"
    bad.write_bytes(clean_epi.read_bytes() + b"GARBAGE" * 10)
    result = _verify(bad)
    assert result.exit_code == 1, result.output
    assert "trailing" in result.output.lower()


def test_epi1_trailing_bytes_fail(tmp_path, clean_epi):
    payload = clean_epi.read_bytes()
    good = tmp_path / "epi1.epi"
    good.write_bytes(b"EPI1" + payload)
    assert _verify(good).exit_code == 0
    bad = tmp_path / "epi1_bad.epi"
    bad.write_bytes(b"EPI1" + payload + b"junk")
    result = _verify(bad)
    assert result.exit_code == 1, result.output


def test_archive_comment_fails(tmp_path, clean_epi):
    bad = _write(tmp_path / "comment.epi", _members(clean_epi), comment=b"tampered")
    result = _verify(bad)
    assert result.exit_code == 1, result.output
    assert "comment" in result.output.lower()


def test_extra_field_on_member_fails(tmp_path, clean_epi):
    members = _members(clean_epi)
    for info, _ct, _ea, _data in members:
        if info.filename == "steps.jsonl":
            info.extra = struct.pack("<HH", 0x9999, 4) + b"ABCD"
    result = _verify(_write(tmp_path / "extra.epi", members))
    assert result.exit_code == 1, result.output
    assert "extra field" in result.output.lower()


def test_reordered_members_same_verdict(tmp_path, clean_epi):
    members = _members(clean_epi)
    reordered = [members[0]] + list(reversed(members[1:]))
    result = _verify(_write(tmp_path / "reordered.epi", reordered))
    clean_result = _verify(clean_epi)
    assert result.exit_code == clean_result.exit_code == 0, result.output


def test_unlisted_member_fails(tmp_path, clean_epi):
    members = _members(clean_epi)
    members.append((zipfile.ZipInfo("evil.txt"), zipfile.ZIP_STORED, 0, b"hello"))
    result = _verify(_write(tmp_path / "unlisted.epi", members))
    assert result.exit_code == 1, result.output


def _to_zip64_archive(src: Path, dst: Path, *, corrupt_size: int = 0) -> Path:
    """Rewrite a plain ZIP as a ZIP64-EOCD archive (same local/central data)."""
    data = src.read_bytes()
    eocd = data.rfind(b"PK\x05\x06")
    assert eocd != -1
    cd_size, cd_offset = struct.unpack_from("<II", data, eocd + 12)
    entries = struct.unpack_from("<HH", data, eocd + 8)[1]
    head = data[:cd_offset]
    central = data[cd_offset : cd_offset + cd_size]
    zip64_offset = cd_offset + cd_size
    record = struct.pack(
        "<4sQHHIIQQQQ",
        b"PK\x06\x06",
        44,
        45,
        45,
        0,
        0,
        entries,
        entries,
        cd_size + corrupt_size,
        cd_offset,
    )
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, zip64_offset, 1)
    classic = struct.pack(
        "<4sHHHHIIH",
        b"PK\x05\x06",
        0xFFFF,
        0xFFFF,
        0xFFFF,
        0xFFFF,
        0xFFFFFFFF,
        0xFFFFFFFF,
        0,
    )
    dst.write_bytes(head + central + record + locator + classic)
    return dst


def test_zip64_bounds_accepted(tmp_path, clean_epi):
    z64 = _to_zip64_archive(clean_epi, tmp_path / "z64.epi")
    result = _verify(z64)
    assert result.exit_code == 0, result.output


def test_zip64_bounds_corrupt_size_rejected(tmp_path, clean_epi):
    z64 = _to_zip64_archive(clean_epi, tmp_path / "z64bad.epi", corrupt_size=5)
    result = _verify(z64)
    assert result.exit_code == 1, result.output


def test_clean_file_still_verifies(clean_epi):
    result = _verify(clean_epi)
    assert result.exit_code == 0, result.output
