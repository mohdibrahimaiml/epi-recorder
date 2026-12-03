"""Make the two forged copies of a sealed .epi.

tamper  SRC DST: change EUR 8,400 to 84,000 in the decision, nothing else.
resign  SRC DST KEYS_DIR: the same edit, then rebuild the hash chain and
        re-sign with the vendor's own key: the strongest forgery a vendor can make.
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path


def edit(text: str, check: bool = True) -> str:
    if check:
        assert '"payout_eur": 8400' in text or '"payout_eur":8400' in text, "decision not found"
    return text.replace('"payout_eur": 8400', '"payout_eur": 84000').replace(
        '"payout_eur":8400', '"payout_eur":84000').replace('EUR 8,400', 'EUR 84,000')


def tamper(src: Path, dst: Path) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "steps.jsonl":
                data = edit(data.decode()).encode()
            zi = zipfile.ZipInfo(info.filename, info.date_time)
            zi.compress_type = info.compress_type
            zout.writestr(zi, data)


def resign(src: Path, dst: Path, keys_dir: Path) -> None:
    from epi_core.case_store import _chain_steps
    from epi_core.container import EPIContainer
    from epi_core.keys import KeyManager
    from epi_core.trust import sign_manifest

    ws = dst.parent / "_resign_ws"
    shutil.rmtree(ws, ignore_errors=True)
    EPIContainer.unpack(src, ws)
    steps = [json.loads(line) for line in (ws / "steps.jsonl").read_text().splitlines() if line.strip()]
    assert any('"payout_eur": 8400' in json.dumps(s) for s in steps), "decision not found"
    steps = [json.loads(edit(json.dumps(s), check=False)) for s in steps]
    steps = _chain_steps(steps)
    (ws / "steps.jsonl").write_text("".join(json.dumps(s) + "\n" for s in steps))
    shutil.rmtree(ws / "artifacts" / "notarization", ignore_errors=True)
    key = KeyManager(keys_dir=keys_dir).load_private_key("default")
    EPIContainer.pack(ws, EPIContainer.read_manifest(src), dst,
                      signer_function=lambda m: sign_manifest(m, key, "default"),
                      preserve_generated=True, generate_analysis=False,
                      embed_viewer=False)
    shutil.rmtree(ws, ignore_errors=True)


if __name__ == "__main__":
    mode, src, dst = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    tamper(src, dst) if mode == "tamper" else resign(src, dst, Path(sys.argv[4]))
    print(f"wrote {dst}")
