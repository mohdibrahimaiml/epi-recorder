#!/usr/bin/env python3
"""
EPI Verify — GitHub Action verification script.

This runs the same checks as ``epi verify`` (container/mimetype validation,
per-file hashes, step hash chain, step order, completeness, step count, and
signature).
A green result here must mean the CLI would also pass: this script deliberately
does not re-implement verification, it calls the same ``epi_core`` /
``epi_cli.verify`` helpers.

Exit codes:
    0  pass
    1  verification failed (tampered / chain break / bad signature)
    2  the verifier itself could not run (missing install, bad arguments)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _configure_stdio() -> None:
    """CI logs are UTF-8; Windows consoles are not. Never crash on the emoji."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _require_core() -> None:
    """Fail loudly when epi_core is missing instead of mislabelling every file."""
    try:
        import epi_core  # noqa: F401
        from epi_cli.verify import (  # noqa: F401
            _audit_step_sequence_completeness,
            _verify_step_chain,
        )
        from epi_core.container import EPIContainer  # noqa: F401
        from epi_core.trust import verify_embedded_manifest_signature  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment dependent
        print(
            "::error::EPI verifier could not be imported "
            f"({exc}). Install EPI Recorder in this job "
            '(pip install "epi-recorder" or the action repository) before running.',
            file=sys.stderr,
        )
        raise SystemExit(2)


def find_epi_files(path: str) -> list[Path]:
    """Find all .epi files in path."""
    p = Path(path)
    if p.is_file() and p.suffix == ".epi":
        return [p]
    if p.is_dir():
        return sorted(p.rglob("*.epi"))
    return []


def _identity(
    manifest,
    trusted_keys_dir: Path | None,
) -> tuple[str, str | None]:
    """Return (status, signer_name) from pinned keys only.

    No network: CI must be deterministic. No key pinning configured means
    identity is *unchecked*, not trusted and not a failure.
    """
    if not manifest.public_key:
        return ("UNSIGNED", None)
    if not trusted_keys_dir or not Path(trusted_keys_dir).exists():
        return ("UNCHECKED", None)
    try:
        from epi_core.trust import TrustRegistry

        registry = TrustRegistry(trusted_keys_dir=Path(trusted_keys_dir))
        registry.offline = True  # never resolve did:web or fetch a registry in CI
        trusted, name, detail = registry.verify_key_trust(
            manifest.public_key, getattr(manifest, "governance", None)
        )
        status = "KNOWN" if trusted else ("REVOKED" if "REVOKED" in detail else "UNKNOWN")
        return (status, name)
    except Exception:
        return ("ERROR", None)


def verify_single(epi_path: Path, trusted_keys_dir: Path | None = None) -> dict:
    """Verify a single .epi file using the real EPI verification pipeline."""
    result = {
        "file": str(epi_path),
        "name": epi_path.name,
        "container_ok": False,
        "integrity_ok": False,
        "has_steps": False,
        "chain_ok": False,
        "chain_breaks": [],
        "completeness_ok": False,
        "completeness_gaps": [],
        "step_count_ok": False,
        "signed": False,
        "signature_valid": None,
        "signer_name": None,
        "identity": "UNCHECKED",
        "tampered": False,
        "error": None,
    }

    from epi_cli.verify import (
        _audit_step_sequence_completeness,
        _verify_step_chain,
    )
    from epi_core.container import EPIContainer
    from epi_core.trust import verify_embedded_manifest_signature

    try:
        # Enforces the .epi container contract: envelope magic, ZIP payload,
        # mimetype first + stored + no extra field. A re-zipped or forged
        # container is rejected here, before any content is trusted.
        EPIContainer.detect_container_format(epi_path)
        result["container_ok"] = True

        manifest = EPIContainer.read_manifest(epi_path)

        # The whole file: every part of it, and the links, order and number of the steps.
        integrity_ok, mismatches = EPIContainer.verify_integrity(epi_path)
        result["integrity_ok"] = bool(integrity_ok)
        if set(mismatches) == {"__steps__"}:
            result["error"] = mismatches["__steps__"]
        elif mismatches:
            result["error"] = "Integrity mismatch: " + ", ".join(sorted(mismatches)[:5])

        steps = EPIContainer.read_steps(epi_path)
        result["has_steps"] = bool(steps)

        chain_ok, chain_breaks = _verify_step_chain(
            steps, spec_version=getattr(manifest, "spec_version", None)
        )
        result["chain_ok"] = bool(chain_ok)
        result["chain_breaks"] = list(chain_breaks)
        if not chain_ok and not result["error"]:
            result["error"] = "Step chain broken: " + "; ".join(chain_breaks[:3])

        completeness_ok, gaps = _audit_step_sequence_completeness(steps)
        result["completeness_ok"] = bool(completeness_ok)
        result["completeness_gaps"] = list(gaps)

        claimed = manifest.total_steps
        if hasattr(EPIContainer, "check_steps"):
            # Also knows the number that older versions counted wrong.
            result["step_count_ok"] = EPIContainer.check_steps(epi_path, manifest).number_ok
        else:  # epi-recorder up to 4.13.4
            result["step_count_ok"] = claimed is None or len(steps) == claimed
        if not result["step_count_ok"] and not result["error"]:
            result["error"] = (
                f"Step count mismatch: manifest claims {claimed}, archive has {len(steps)}"
            )

        result["signed"] = bool(manifest.signature)
        signature_valid, signer_name, message = verify_embedded_manifest_signature(manifest)
        result["signature_valid"] = signature_valid
        result["signer_name"] = signer_name
        if signature_valid is False and not result["error"]:
            result["error"] = f"Signature invalid: {message}"

        signed = bool(manifest.signature)
        result["tampered"] = bool(
            not result["integrity_ok"]
            or not result["chain_ok"]
            or not result["step_count_ok"]
            or (signed and signature_valid is False)
        )

        if not signed:
            status, _ = _identity(manifest, trusted_keys_dir)
            result["identity"] = status
        else:
            status, name = _identity(manifest, trusted_keys_dir)
            result["identity"] = status
            if name:
                result["signer_name"] = result["signer_name"] or name

    except Exception as exc:
        result["error"] = str(exc)
        result["tampered"] = True

    return result


def generate_github_summary(results: list, total: int, verified: int, tampered: int, unsigned: int):
    """Generate GitHub Step Summary markdown."""
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_file:
        return

    lines = [
        "## 🔒 EPI Verification Results\n",
        "| Metric | Count |",
        "|:-------|------:|",
        f"| Total .epi files | {total} |",
        f"| ✅ Verified | {verified} |",
        f"| ❌ Tampered | {tampered} |",
        f"| ⚠️ Unsigned | {unsigned} |",
        "",
    ]

    if results:
        lines.append("### Details\n")
        lines.append("| File | Signed | Signature | Chain | Identity | Status |")
        lines.append("|:-----|:------:|:---------:|:-----:|:--------:|:------:|")

        for r in results:
            signed = "✅" if r["signed"] else "⚠️"
            sig = {True: "✅", False: "❌", None: "—"}.get(r["signature_valid"], "—")
            chain = "✅" if r["chain_ok"] else "❌"
            status = "❌ TAMPERED" if r["tampered"] else "✅ OK"
            lines.append(
                f"| `{r['name']}` | {signed} | {sig} | {chain} | {r['identity']} | {status} |"
            )

    lines.append("")
    lines.append("*Verified by [EPI Recorder](https://github.com/mohdibrahimaiml/epi-recorder)*")

    with open(summary_file, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def set_output(name: str, value: str):
    """Set a GitHub Actions output variable."""
    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")
    else:
        # Fallback for local testing
        print(f"::set-output name={name}::{value}")


def main():
    parser = argparse.ArgumentParser(description="Verify EPI recordings")
    parser.add_argument("--path", required=True, help="Path to .epi files")
    parser.add_argument("--fail-on-tampered", default="true")
    parser.add_argument("--fail-on-unsigned", default="false")
    parser.add_argument("--generate-summary", default="true")
    parser.add_argument(
        "--trusted-keys-dir",
        default="",
        help="Directory of pinned *.pub keys (identity is UNCHECKED without it)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable JSON result to stdout",
    )
    args = parser.parse_args()

    _configure_stdio()
    _require_core()

    fail_tampered = args.fail_on_tampered.lower() == "true"
    fail_unsigned = args.fail_on_unsigned.lower() == "true"
    gen_summary = args.generate_summary.lower() == "true"
    trusted_dir = Path(args.trusted_keys_dir) if args.trusted_keys_dir else None

    epi_files = find_epi_files(args.path)

    if not epi_files:
        print("⚠️  No .epi files found")
        set_output("total", "0")
        set_output("verified", "0")
        set_output("tampered", "0")
        set_output("unsigned", "0")
        set_output("result", "pass")
        return

    results = []
    for epi_file in epi_files:
        print(f"Verifying: {epi_file.name} ... ", end="", flush=True)
        result = verify_single(epi_file, trusted_dir)
        results.append(result)

        if result["tampered"]:
            print(f"❌ TAMPERED ({result.get('error', 'unknown')})")
        elif not result["signed"]:
            print("⚠️  UNSIGNED (internally consistent)")
        else:
            print("✅ VERIFIED")

    total = len(results)
    tampered = sum(1 for r in results if r["tampered"])
    unsigned = sum(1 for r in results if not r["signed"] and not r["tampered"])
    verified = total - tampered - unsigned

    set_output("total", str(total))
    set_output("verified", str(verified))
    set_output("tampered", str(tampered))
    set_output("unsigned", str(unsigned))

    if gen_summary:
        generate_github_summary(results, total, verified, tampered, unsigned)

    if args.json:
        # Emit a fixed schema of booleans and constant statuses. Free-form
        # values (exception text, signer names) are derived from key material
        # and must not be logged in clear text; the CLI has full detail.
        safe = [
            {
                "name": r.get("name"),
                "container_ok": r.get("container_ok"),
                "integrity_ok": r.get("integrity_ok"),
                "chain_ok": r.get("chain_ok"),
                "completeness_ok": r.get("completeness_ok"),
                "step_count_ok": r.get("step_count_ok"),
                "signed": r.get("signed"),
                "signature_valid": r.get("signature_valid"),
                "identity": r.get("identity"),
                "tampered": r.get("tampered"),
            }
            for r in results
        ]
        print(json.dumps({"results": safe}, ensure_ascii=False))

    failed = False
    if fail_tampered and tampered > 0:
        print(f"\n❌ FAIL: {tampered} tampered file(s) found")
        failed = True
    if fail_unsigned and unsigned > 0:
        print(f"\n❌ FAIL: {unsigned} unsigned file(s) found")
        failed = True

    if failed:
        set_output("result", "fail")
        raise SystemExit(1)

    print(f"\n✅ PASS: {verified}/{total} verified, {unsigned} unsigned")
    set_output("result", "pass")


if __name__ == "__main__":
    main()
