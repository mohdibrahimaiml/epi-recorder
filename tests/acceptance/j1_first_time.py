"""J1 — first-time developer journey, run against an installed wheel.

Fresh HOME/keys/trust dirs. Follows only what the README says: record, seal,
`epi keys trust`, `epi verify --policy strict`, then tamper one byte.
Prints PASS/FAIL for each step and exits non-zero on failure.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="epi-j1-"))
ENV = os.environ.copy()
ENV.update(
    {
        "EPI_HOME": str(ROOT / "home"),
        "EPI_KEYS_DIR": str(ROOT / "keys"),
        "EPI_TRUSTED_KEYS_DIR": str(ROOT / "trusted"),
        "EPI_NOTARIZE": "0",
        "EPI_CHECKPOINT_DRAIN_SECONDS": "0.2",
    }
)


def run(args: list[str], *, check: bool = False) -> subprocess.CompletedProcess:
    result = subprocess.run(
        args,
        env=ENV,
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


def tamper(path: Path) -> None:
    with zipfile.ZipFile(path) as z:
        infos = [z.getinfo(n) for n in z.namelist()]
        data = {i.filename: z.read(i.filename) for i in infos}
    data["steps.jsonl"] = data["steps.jsonl"].replace(b"APPROVE", b"DENY") + b"\n"
    with zipfile.ZipFile(path, "w") as z:
        for info in infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            z.writestr(zi, data[info.filename])


def main() -> int:
    cli = [sys.executable, "-m", "epi_cli"]
    print("== epi demo --no-browser")
    run(cli + ["demo", "--no-browser"], check=True)

    print("== README record() example (capture_scope declared)")
    script = ROOT / "agent.py"
    script.write_text(
        "from epi_recorder import record\n"
        f"with record(r'{ROOT / 'run.epi'}', capture_prints=False,\n"
        "            capture_scope=['agent framework']) as epi:\n"
        "    epi.log('agent.decision', decision='APPROVE')\n",
        encoding="utf-8",
    )
    run([sys.executable, str(script)], check=True)

    print("== epi keys trust default")
    run(cli + ["keys", "trust", "default"], check=True)

    print("== epi verify --policy strict")
    strict = run(cli + ["verify", str(ROOT / "run.epi"), "--policy", "strict"])
    if strict.returncode != 0:
        print((strict.stdout or "") + (strict.stderr or ""))
        print("FAIL: strict did not pass a README-path file")
        return 1
    print("PASS: strict exit 0")

    print("== tamper one byte")
    tamper(ROOT / "run.epi")
    bad = run(cli + ["verify", str(ROOT / "run.epi"), "--policy", "strict"])
    if bad.returncode != 1:
        print((bad.stdout or "") + (bad.stderr or ""))
        print(f"FAIL: tampered file exit {bad.returncode}, expected 1")
        return 1
    print("PASS: tampered file exit 1")

    shutil.rmtree(ROOT, ignore_errors=True)
    print("J1 PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
