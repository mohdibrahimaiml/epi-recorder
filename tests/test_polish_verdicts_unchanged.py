"""Polish must never change a verdict.

Every sample (plus a tampered copy and a deterministically re-signed copy) is
verified with standard and strict policy. The fields that decide anything -
exit code, decision status, failure codes and facts - must match the golden
captured from 4.12.1 before the UX polish.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "polish_verdicts.json"
SOURCE = REPO / "docs" / "assets" / "demo-banking-aml.epi"


def _tamper(src: Path, dst: Path) -> None:
    with zipfile.ZipFile(src) as z:
        infos = [z.getinfo(n) for n in z.namelist()]
        data = {i.filename: z.read(i.filename) for i in infos}
    data["steps.jsonl"] += b"\n"
    with zipfile.ZipFile(dst, "w") as z:
        for info in infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            z.writestr(zi, data[info.filename])


def _resign(src: Path, dst: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from epi_core.container import EPIContainer
    from epi_core.trust import sign_manifest

    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    workspace = dst.parent / "ws-resign"
    EPIContainer.unpack(src, workspace)
    shutil.rmtree(workspace / "artifacts" / "notarization", ignore_errors=True)
    manifest = EPIContainer.read_manifest(src)
    EPIContainer.pack(
        workspace,
        manifest,
        dst,
        signer_function=lambda m: sign_manifest(m, key, "attacker"),
        preserve_generated=True,
        generate_analysis=False,
    )


def _actual(tmp_path: Path) -> dict:
    forged = tmp_path / "forged"
    forged.mkdir()
    trust = tmp_path / "trust"
    keys = tmp_path / "keys"
    trust.mkdir()
    keys.mkdir()
    env = os.environ.copy()
    env.update(
        {
            "EPI_TRUSTED_KEYS_DIR": str(trust),
            "EPI_KEYS_DIR": str(keys),
            "EPI_NOTARIZE": "0",
        }
    )
    _tamper(SOURCE, forged / "tampered.epi")
    _resign(SOURCE, forged / "resigned.epi")

    files = [
        (path.relative_to(REPO).as_posix(), path)
        for path in sorted((REPO / "docs" / "assets").glob("*.epi"))
    ] + [
        ("website/assets/sample.epi", REPO / "website" / "assets" / "sample.epi"),
        ("forged/tampered.epi", forged / "tampered.epi"),
        ("forged/resigned.epi", forged / "resigned.epi"),
    ]
    actual: dict[str, dict] = {}
    for label, path in files:
        actual[label] = {}
        for policy in ("standard", "strict"):
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "epi_cli",
                    "verify",
                    str(path),
                    "--json",
                    "--policy",
                    policy,
                ],
                cwd=REPO,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            report = json.loads(proc.stdout)
            actual[label][policy] = {
                "exit": proc.returncode,
                "status": (report.get("decision") or {}).get("status"),
                "failure_codes": (report.get("decision") or {}).get("failure_codes"),
                "facts": report.get("facts"),
            }
    return actual


def test_verdicts_are_identical_to_pre_polish_golden(tmp_path):
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    actual = _actual(tmp_path)
    assert set(actual) == set(expected)
    mismatches = []
    for label, policies in expected.items():
        for policy, values in policies.items():
            if actual[label][policy] != values:
                mismatches.append(f"{label} [{policy}]: {actual[label][policy]} != {values}")
    assert not mismatches, "\n".join(mismatches)
