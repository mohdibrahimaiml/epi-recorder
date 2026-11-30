"""J2 — bank reviewer journey against an installed wheel.

Genuine file, tampered copy, and a re-signed forgery (new key), checked before
and after the vendor's key is pinned. Also checks the summaries and an offline
verification. Prints PASS/FAIL and exits non-zero on failure.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="epi-j2-"))
SIGNER_KEYS = ROOT / "signer-keys"
VERIFIER_KEYS = ROOT / "verifier-keys"
TRUST = ROOT / "trusted"
ATTACKER_KEYS = ROOT / "attacker-keys"
for directory in (SIGNER_KEYS, VERIFIER_KEYS, TRUST, ATTACKER_KEYS):
    directory.mkdir(parents=True, exist_ok=True)

ENV = os.environ.copy()
ENV.update(
    {
        "EPI_HOME": str(ROOT / "home"),
        "EPI_KEYS_DIR": str(SIGNER_KEYS),
        "EPI_TRUSTED_KEYS_DIR": str(TRUST),
        "EPI_NOTARIZE": "0",
    }
)
# The reviewer's own key store must not contain the vendor's private key.
VERIFIER_ENV = dict(ENV)
VERIFIER_ENV["EPI_KEYS_DIR"] = str(VERIFIER_KEYS)

# In-process record()/pack() calls read the current environment.
os.environ.update(ENV)


def run(args: list[str], *, env=None, check=False) -> subprocess.CompletedProcess:
    result = subprocess.run(
        args,
        env=env or ENV,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if check and result.returncode != 0:
        print((result.stdout or "") + (result.stderr or ""))
        raise SystemExit(f"command failed ({result.returncode}): {' '.join(args)}")
    return result


def cli(*args: str):
    return [sys.executable, "-m", "epi_cli", *args]


def tamper(source: Path, target: Path) -> None:
    with zipfile.ZipFile(source) as z:
        infos = [z.getinfo(n) for n in z.namelist()]
        data = {i.filename: z.read(i.filename) for i in infos}
    data["steps.jsonl"] = data["steps.jsonl"].replace(b"APPROVE", b"DENY") + b"\n"
    with zipfile.ZipFile(target, "w") as z:
        for info in infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            z.writestr(zi, data[info.filename])


def resign(source: Path, target: Path) -> None:
    from epi_core.container import EPIContainer
    from epi_core.keys import KeyManager
    from epi_core.trust import sign_manifest

    km = KeyManager(keys_dir=ATTACKER_KEYS)
    km.generate_keypair("attacker", overwrite=True)
    workspace = ROOT / "resign-ws"
    EPIContainer.unpack(source, workspace)
    steps = workspace / "steps.jsonl"
    steps.write_text(
        steps.read_text(encoding="utf-8").replace("APPROVE", "DENY"), encoding="utf-8"
    )
    manifest = EPIContainer.read_manifest(source)
    EPIContainer.pack(
        workspace,
        manifest,
        target,
        signer_function=lambda current: sign_manifest(
            current, km.load_private_key("attacker"), "attacker"
        ),
        preserve_generated=True,
        generate_analysis=False,
    )


def first_line(result: subprocess.CompletedProcess) -> str:
    return (result.stdout or "").strip().splitlines()[0] if (result.stdout or "").strip() else ""


def expect(label: str, condition: bool, detail: str = "") -> bool:
    print(f"{'PASS' if condition else 'FAIL'}: {label}")
    if not condition and detail:
        print(detail)
    return condition


def main() -> int:
    from epi_core.keys import KeyManager
    from epi_recorder import record

    good = ROOT / "genuine.epi"
    with record(str(good), capture_prints=False, capture_scope=["agent framework"]) as epi:
        epi.log("agent.decision", decision="APPROVE")

    # Pin the vendor's key (hex, as `epi keys trust` stores it).
    vendor_hex = KeyManager(keys_dir=SIGNER_KEYS).load_public_key("default").hex()
    (TRUST / "vendor.pub").write_text(vendor_hex, encoding="utf-8")

    bad = ROOT / "tampered.epi"
    tamper(good, bad)
    forged = ROOT / "resigned.epi"
    resign(good, forged)

    ok = True
    strict_good = run(cli("verify", str(good), "--policy", "strict"), env=VERIFIER_ENV)
    ok &= expect("genuine strict PASS exit 0", strict_good.returncode == 0, strict_good.stdout)

    summary_good = run(cli("export-summary", str(good), "--text"), env=VERIFIER_ENV)
    ok &= expect("genuine summary exit 0", summary_good.returncode == 0, summary_good.stdout)

    strict_bad = run(cli("verify", str(bad), "--policy", "strict"), env=VERIFIER_ENV)
    ok &= expect("tampered verify exit 1", strict_bad.returncode == 1, strict_bad.stdout)

    summary_bad = run(cli("export-summary", str(bad), "--text"), env=VERIFIER_ENV)
    ok &= expect(
        "tampered summary refused",
        summary_bad.returncode == 1
        and "Not producing a decision summary" in (summary_bad.stdout or ""),
        summary_bad.stdout,
    )

    html_bad = run(
        cli("export-html", str(bad), "--output", str(ROOT / "bad.html")),
        env=VERIFIER_ENV,
    )
    ok &= expect("tampered HTML export refused", html_bad.returncode == 1, html_bad.stdout)

    forced = run(
        cli("export-summary", str(bad), "--text", "--allow-invalid"),
        env=VERIFIER_ENV,
    )
    ok &= expect(
        "forced copy leads with INVALID",
        forced.returncode == 0 and first_line(forced).startswith("INVALID"),
        forced.stdout,
    )

    strict_forged = run(cli("verify", str(forged), "--policy", "strict"), env=VERIFIER_ENV)
    ok &= expect(
        "re-signed forgery FAIL exit 1 after pinning",
        strict_forged.returncode == 1,
        strict_forged.stdout,
    )

    summary_forged = run(cli("export-summary", str(forged), "--text"), env=VERIFIER_ENV)
    ok &= expect(
        "re-signed summary names untrusted signer on line 1",
        summary_forged.returncode == 0
        and "Signer not verified" in first_line(summary_forged),
        summary_forged.stdout,
    )

    offline_env = dict(VERIFIER_ENV)
    offline_env.update(
        {"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}
    )
    offline_good = run(
        cli("verify", str(good), "--policy", "strict", "--offline"), env=offline_env
    )
    offline_bad = run(
        cli("verify", str(bad), "--policy", "strict", "--offline"), env=offline_env
    )
    ok &= expect(
        "offline verification gives the same results",
        offline_good.returncode == 0 and offline_bad.returncode == 1,
        (offline_good.stdout or "") + (offline_bad.stdout or ""),
    )

    shutil.rmtree(ROOT, ignore_errors=True)
    print("J2 PASS" if ok else "J2 FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
