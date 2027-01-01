"""`epi verify`, the viewer and the Decision Record say the same about one file.

Seven kinds of broken files failed `epi verify` while `epi view` and the Decision
Record called them unaltered: both looked only at the hashes of the files, and whoever
seals a file writes those. Steps that are missing, swapped or not linked, and a wrong
number of steps, count for all three now.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from epi_cli.main import app
from epi_cli.view import _build_viewer_context
from epi_core.schemas import ManifestModel, StepModel
from epi_core.serialize import canonical_format_for, hash_normalized_dict, model_dict_for_hash
from epi_core.trust import sign_manifest

REPO = Path(__file__).resolve().parents[1]
runner = CliRunner()
KEY = Ed25519PrivateKey.from_private_bytes(b"\x07" * 32)
SAME = ("integrity_ok", "sequence_ok", "chain_ok", "chain_present", "signature_valid")


def _steps(count: int = 4) -> list[dict]:
    fmt = canonical_format_for(ManifestModel(workflow_id=uuid4()).spec_version)
    rows, before = [], "CHAIN_START"
    for number in range(count):
        row = {
            "index": number,
            "timestamp": f"2026-12-22T09:14:{number:02d}Z",
            "kind": "tool.response" if number % 2 else "tool.call",
            "content": {"tool": "lookup_claim", "call_id": str(number // 2)},
            "prev_hash": before,
        }
        before = hash_normalized_dict(model_dict_for_hash(StepModel(**row)), fmt)
        rows.append(row)
    return rows


def _seal(path: Path, rows: list[dict], total: int | None, **more) -> Path:
    """A file whose signature and file hashes are right, whatever its steps say."""
    body = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
    manifest = sign_manifest(
        ManifestModel(
            workflow_id=uuid4(), file_manifest={"steps.jsonl": hashlib.sha256(body).hexdigest()}, total_steps=total, **more
        ),
        KEY,
        "test",
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.epi+zip")
        archive.writestr("manifest.json", manifest.model_dump_json())
        archive.writestr("steps.jsonl", body)
    return path


def _changed_link(rows):
    rows[2]["content"]["tool"] = "pay_claim"
    return rows


def _swapped(rows):
    rows[1], rows[2] = rows[2], rows[1]
    return rows


def _back_in_time(rows):
    rows[3]["timestamp"] = "2026-12-22T09:13:00Z"
    return rows


def _no_links(rows):
    for row in rows:
        row["prev_hash"] = None
    return rows


def _all_first(rows):
    for row in rows:
        row["prev_hash"] = "CHAIN_START"
    return rows


def _gap_in_numbers(rows):
    rows = [rows[0], rows[1], rows[3]]
    fmt = canonical_format_for(ManifestModel(workflow_id=uuid4()).spec_version)
    before = "CHAIN_START"
    for row in rows:
        row["prev_hash"] = before
        before = hash_normalized_dict(model_dict_for_hash(StepModel(**row)), fmt)
    return rows


FILES = {
    "whole": (_steps, 4, {}, True),
    "one step": (lambda: _steps(1), 1, {}, True),
    "no number of steps": (_steps, None, {}, True),
    "no links (old file)": (lambda: _no_links(_steps()), 4, {}, True),
    "no steps and none expected": (lambda: [], 0, {}, True),
    "no steps and no number": (lambda: [], None, {}, True),
    "a step was changed": (lambda: _changed_link(_steps()), 4, {}, False),
    "two steps changed places": (lambda: _swapped(_steps()), 4, {}, False),
    "the first steps are missing": (lambda: _steps()[2:], 2, {}, False),
    "the last step is missing": (lambda: _steps()[:3], 4, {}, False),
    "all steps are missing": (lambda: [], 4, {}, False),
    "more steps than the number says": (_steps, 3, {}, False),
    "another hash of the steps": (_steps, 4, {"trust": {"steps_hash": "0" * 64}}, False),
    # `epi verify` keeps integrity_ok true here and says sequence_ok false: it is refused all the same.
    "a time runs backwards": (lambda: _back_in_time(_steps()), 4, {}, False),
    "a gap in the numbers with the links made again": (lambda: _gap_in_numbers(_steps()), 3, {}, False),
    "no links and two steps swapped": (lambda: _swapped(_no_links(_steps())), 4, {}, False),
    "every step says it is the first": (lambda: _all_first(_steps()), 4, {}, False),
}


@pytest.mark.parametrize("kind", FILES)
def test_all_three_agree(tmp_path, kind):
    make, total, more, whole = FILES[kind]
    epi = _seal(tmp_path / "case.epi", make(), total, **more)

    checked = json.loads(runner.invoke(app, ["verify", "--json", str(epi)]).stdout)["facts"]
    shown = _build_viewer_context(epi)["facts"]
    assert {name: shown.get(name) for name in SAME} == {name: checked.get(name) for name in SAME}
    assert (checked["integrity_ok"] and checked["sequence_ok"]) is whole

    out = tmp_path / "record.html"
    written = runner.invoke(app, ["export-summary", str(epi), "--out", str(out)])
    assert (written.exit_code == 0) is whole, written.output
    assert out.exists() is whole, "no Decision Record is written for a file that fails the check"
    if whole:
        assert "Record has not been modified" in out.read_text(encoding="utf-8")


def test_the_marked_copy_of_a_broken_file_has_nothing_green_about_it(tmp_path):
    make, total, more, _whole = FILES["a step was changed"]
    epi, out = _seal(tmp_path / "case.epi", make(), total, **more), tmp_path / "record.html"
    written = runner.invoke(app, ["export-summary", str(epi), "--allow-invalid", "--out", str(out)])
    assert written.exit_code == 0, written.output
    page = out.read_text(encoding="utf-8").split("<main", 1)[1]
    assert page.index("INVALID") < page.index("<h1>"), "the warning comes before anything else"
    assert "Integrity check failed" in page and "Record has not been modified" not in page
    # The seal itself is good, and stands on other contents.
    assert 'class="pill good"' not in page and 'class="indicator good"' not in page


@pytest.mark.parametrize(
    ("damage", "said"),
    [
        (lambda whole: b"", "Not a valid .epi file"),
        (lambda whole: b"PK\x03\x04 half of a file", "Not a valid"),
        # One letter in the steps went wrong on a disk or in a mail: the zip file notices it.
        (lambda whole: whole.replace(b"lookup_claim", b"lookup_clain", 1), "This file is damaged and cannot be read"),
    ],
    ids=["empty", "half of it", "one letter"],
)
def test_a_damaged_file_gets_a_sentence_not_a_python_error(tmp_path, damage, said):
    epi = _seal(tmp_path / "case.epi", _steps(), 4)
    epi.write_bytes(damage(epi.read_bytes()))
    result = runner.invoke(app, ["export-summary", str(epi), "--out", str(tmp_path / "record.html")])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit), result.output
    assert said in " ".join(result.output.split())
    assert not (tmp_path / "record.html").exists()


# --- every place that says a file is intact ------------------------------------------------

_ENV_KEYS = (
    "EPI_HOME", "EPI_KEYS_DIR", "EPI_MCP_KEYS_DIR", "EPI_TRUSTED_KEYS_DIR",
    "EPI_TRUSTED_APPROVERS_DIR", "EPI_APPROVER_KEYS_DIR", "EPI_SIGNING_SEED",
    "EPI_NOTARIZE", "EPI_TELEMETRY",
)
_MODULES: dict[str, object] = {}


def _load_module(path: Path, name: str):
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _MODULES[name] = module
    return _MODULES[name]


@pytest.fixture(scope="module", autouse=True)
def _temporary_home(tmp_path_factory):
    """Every path this module opens uses a throw-away home, never the user's keys or records."""
    home = tmp_path_factory.mktemp("epi_home")
    for name in ("keys", "trusted", "approvers", "approver_keys"):
        (home / name).mkdir(parents=True, exist_ok=True)
    old = {name: os.environ.get(name) for name in _ENV_KEYS}
    os.environ.update({
        "EPI_HOME": str(home),
        "EPI_KEYS_DIR": str(home / "keys"),
        "EPI_MCP_KEYS_DIR": str(home / "keys"),
        "EPI_TRUSTED_KEYS_DIR": str(home / "trusted"),
        "EPI_TRUSTED_APPROVERS_DIR": str(home / "approvers"),
        "EPI_APPROVER_KEYS_DIR": str(home / "approver_keys"),
        "EPI_SIGNING_SEED": "11" * 32,
        "EPI_NOTARIZE": "0",
        "EPI_TELEMETRY": "0",
    })
    from epi_core.keys import KeyManager

    KeyManager(home / "keys").generate_keypair("default")
    try:
        yield home
    finally:
        for name, value in old.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _ask_verify_json(path: Path) -> bool:
    return runner.invoke(app, ["verify", "--json", str(path)]).exit_code == 0


def _ask_verify(path: Path) -> bool:
    return runner.invoke(app, ["verify", str(path)]).exit_code == 0


def _ask_view(path: Path) -> bool:
    return _build_viewer_context(path)["summary"]["integrity"] == "VALID"


def _ask_ls(path: Path) -> bool:
    from epi_cli.ls import _get_recording_info

    return "OK" in _get_recording_info(path)["status"]


def _ask_after_run(path: Path) -> bool:
    from epi_cli.run import _verify_recording

    return _verify_recording(path)[0] is True


def _ask_review(path: Path) -> bool:
    from epi_cli.review import _build_review_trust_report

    return _build_review_trust_report(path)["trust_level"] != "NONE"


def _ask_analyze(path: Path) -> bool:
    result = runner.invoke(app, ["analyze", str(path), "--json"])
    try:
        return json.loads(result.stdout).get("integrity_ok") is True
    except Exception:
        return False


def _ask_share(path: Path) -> bool:
    from epi_core.artifact_inspector import ArtifactInspectionError, ensure_shareable_artifact

    try:
        ensure_shareable_artifact(path)
        return True
    except ArtifactInspectionError:
        return False


def _ask_cloud_push(path: Path) -> bool:
    from epi_cli.cloud import local_seal_check

    return local_seal_check(path)[0] is True


def _ask_policy_init(path: Path) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        result = runner.invoke(
            app, ["policy", "init", "--from", str(path), "--yes", "--output", str(Path(folder) / "p.json")]
        )
    text = " ".join(result.output.split())
    return "failed its integrity" not in text and "refusing" not in text


def _ask_policy_test(path: Path) -> bool:
    from epi_cli.policy import _grade_policy_against_files
    from epi_core.policy import EPIPolicy

    policy = EPIPolicy(
        policy_id="agree", system_name="test", system_version="1", policy_version="1", rules=[]
    )
    payload = _grade_policy_against_files(policy, "agree", [path])
    return not payload["runs_skipped"]


def _ask_refresh_viewer(path: Path) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / path.name
        shutil.copy2(path, copy)
        result = runner.invoke(app, ["refresh-viewer", str(copy)])
    return "does not fit its seal" not in " ".join(result.output.split())


def _ask_release(path: Path) -> bool:
    from epi_core.release import ReleaseError, load_release

    try:
        load_release(path)
        return True
    except ReleaseError as exc:
        return "is not a release record" in str(exc)


def _ask_chat_connector(path: Path) -> bool:
    from epi_mcp.records import verify_artifact

    return verify_artifact(path)["integrity_ok"] is True


def _ask_online_check(path: Path) -> bool:
    from verify_portal.main import _run_verification

    report = _run_verification(path, aiuc1=False)
    return report["summary"]["integrity"] == "VALID" and report["trust_level"] != "NONE"


def _ask_github_action(path: Path) -> bool:
    module = _load_module(REPO / ".github" / "actions" / "verify-epi" / "verify.py", "verify_action")
    return module.verify_single(path)["tampered"] is False


def _ask_challenge(path: Path) -> bool:
    module = _load_module(REPO / "challenge" / "check_submission.py", "challenge_check")
    return module.check(path)[1]["integrity_ok"] is True


def _ask_addon(path: Path) -> bool:
    from epi_core.container import EPIContainer

    return EPIContainer.verify_integrity(path)[0] is True


def _ask_export_summary(path: Path) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        result = runner.invoke(
            app, ["export-summary", str(path), "--out", str(Path(folder) / "record.html")]
        )
    return result.exit_code == 0


PLACES = {
    "epi verify": _ask_verify,
    "epi verify --json": _ask_verify_json,
    "epi export-summary": _ask_export_summary,
    "epi view": _ask_view,
    "epi ls": _ask_ls,
    "after epi run": _ask_after_run,
    "epi review": _ask_review,
    "epi analyze --json": _ask_analyze,
    "epi share": _ask_share,
    "push to Cloud": _ask_cloud_push,
    "epi policy init --from": _ask_policy_init,
    "epi policy test": _ask_policy_test,
    "epi refresh-viewer": _ask_refresh_viewer,
    "epi release": _ask_release,
    "chat connector": _ask_chat_connector,
    "online check": _ask_online_check,
    "GitHub Action": _ask_github_action,
    "challenge check": _ask_challenge,
    "EPIContainer.verify_integrity()": _ask_addon,
}


def _browser_results(paths: list[Path]) -> list[dict]:
    """What the shared browser verifier says about these files, one answer each."""
    js = REPO / "website" / "js"
    driver = (
        "import fs from 'fs'; import vm from 'vm'; import { webcrypto } from 'crypto';\n"
        "const ctx = { console, TextEncoder, TextDecoder, crypto: webcrypto, Uint8Array, ArrayBuffer,"
        " DataView, atob, btoa, setTimeout, Promise };\n"
        "ctx.globalThis = ctx; ctx.window = ctx; ctx.self = ctx; vm.createContext(ctx);\n"
        f"for (const f of ['jszip.min.js', 'epi-manifest-preimage.js', 'epi-verify-core.js'])"
        f" vm.runInContext(fs.readFileSync({json.dumps(str(js))} + '/' + f, 'utf8'), ctx);\n"
        "for (const file of process.argv.slice(2)) {\n"
        "  const bytes = new Uint8Array(fs.readFileSync(file));\n"
        "  const r = await ctx.verifyEPI(new Blob([bytes]));\n"
        "  console.log(JSON.stringify({ file, integrity: r.integrity, steps_problem: r.steps_problem, message: r.message }));\n"
        "}\n"
    )
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "verifier.mjs"
        script.write_text(driver, encoding="utf-8")
        result = subprocess.run(
            ["node", str(script), *map(str, paths)],
            capture_output=True, text=True, encoding="utf-8",
        )
    assert result.returncode == 0, result.stderr[:1200]
    return [json.loads(line) for line in result.stdout.strip().splitlines()]


def _seal_body(path: Path, body: bytes, total: int = 2) -> Path:
    manifest = sign_manifest(
        ManifestModel(
            workflow_id=uuid4(),
            file_manifest={"steps.jsonl": hashlib.sha256(body).hexdigest()},
            total_steps=total,
        ),
        KEY,
        "test",
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.epi+zip")
        archive.writestr("manifest.json", manifest.model_dump_json())
        archive.writestr("steps.jsonl", body)
    return path


@pytest.fixture(scope="module")
def all_kinds(tmp_path_factory, _temporary_home):
    """Every good and broken kind of file, made once with the throw-away home."""
    folder = tmp_path_factory.mktemp("every_kind")
    files: dict[str, tuple[Path, bool]] = {}
    for number, (kind, (make, total, more, whole)) in enumerate(FILES.items()):
        files[kind] = (_seal(folder / f"kind-{number:02d}.epi", make(), total, **more), whole)

    from epi_cli.importer import import_steps
    from epi_mcp.records import seal_record
    from epi_mcp.transcripts import parse_transcript

    chat = [
        {"kind": "user.message", "content": {"text": "first"}, "ts": "2026-10-01T09:00:00Z"},
        {"kind": "assistant.message", "content": {"text": "second, with no time of its own"}},
        {"kind": "user.message", "content": {"text": "third"}, "ts": "2026-10-01T09:00:05Z"},
    ]
    sealed = seal_record(chat, goal="Chat with a server time", output_path=folder / "chat.epi")
    files["chat record with a time the server added"] = (Path(sealed["epi_path"]), True)

    export = [{
        "name": "Refund check",
        "chat_messages": [
            {"sender": "human", "text": "Can we refund?", "created_at": "2026-10-01T09:00:05Z"},
            {"sender": "assistant", "text": "Yes.", "created_at": "2026-10-01T09:00:09Z"},
        ],
    }]
    parsed = parse_transcript(json.dumps(export), "conversations.json")
    sealed = seal_record(
        parsed["events"], goal=parsed["goal"], output_path=folder / "transcript.epi"
    )
    files["conversation export through the connector"] = (Path(sealed["epi_path"]), True)

    log = folder / "log.jsonl"
    log.write_text("\n".join(json.dumps(row) for row in [
        {"kind": "tool.call", "timestamp": "2026-10-01T10:05:00Z", "content": {"tool": "lookup"}},
        {"kind": "tool.response", "timestamp": "2026-10-01T10:00:00Z", "content": {"tool": "lookup"}},
        {"kind": "agent.decision", "content": {"decision": "approve"}},
        {"kind": "session.end", "timestamp": "2026-10-01T10:10:00Z", "content": {}},
    ]) + "\n", encoding="utf-8")
    imported = folder / "imported.epi"
    import_steps(
        input_path=log, out=imported, goal="Imported log", key_name="default",
        no_sign=False, with_viewer=False,
    )
    files["imported log out of order and partly dated"] = (imported, True)

    for sample in sorted((REPO / "website" / "assets" / "demo").rglob("*.epi")):
        copy = folder / f"demo-{sample.stem}.epi"
        shutil.copy2(sample, copy)
        files[f"sample {sample.name}"] = (copy, True)
    return files


def _asked(ask, path: Path):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return ask(path)


@pytest.mark.parametrize("place", list(PLACES))
def test_every_place_refuses_every_broken_kind(all_kinds, place):
    ask = PLACES[place]
    broken = {kind: item for kind, item in all_kinds.items() if not item[1]}
    assert broken
    failures = []
    for kind, (path, whole) in broken.items():
        try:
            got = _asked(ask, path)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{place} on {kind}: raised {type(exc).__name__}: {exc}")
            continue
        if got is not whole:
            failures.append(f"{place} on {kind}: said {got}, `epi verify` says {whole}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("place", list(PLACES))
def test_every_place_accepts_every_good_kind(all_kinds, place):
    ask = PLACES[place]
    good = {kind: item for kind, item in all_kinds.items() if item[1]}
    assert len(good) >= 25
    failures = []
    for kind, (path, whole) in good.items():
        try:
            got = _asked(ask, path)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{place} on {kind}: raised {type(exc).__name__}: {exc}")
            continue
        if got is not whole:
            failures.append(f"{place} on {kind}: said {got}, `epi verify` says {whole}")
    assert not failures, "\n".join(failures)


def test_browser_refuses_every_broken_kind(all_kinds):
    broken = {kind: item for kind, item in all_kinds.items() if not item[1]}
    answers = _browser_results([path for path, _whole in broken.values()])
    for (kind, _item), answer in zip(broken.items(), answers, strict=True):
        assert answer["integrity"] is False, (kind, answer)


def test_browser_accepts_every_good_kind(all_kinds):
    good = {kind: item for kind, item in all_kinds.items() if item[1]}
    answers = _browser_results([path for path, _whole in good.values()])
    for (kind, _item), answer in zip(good.items(), answers, strict=True):
        assert answer["integrity"] is True, (kind, answer)


@pytest.mark.parametrize(
    "label",
    ["30 February", "half an emoji", "NaN", "a key named __proto__"],
)
def test_tricky_bytes_cannot_fool_the_browser(tmp_path, label):
    """The browser must never accept a file Python refuses, even with input JS reads loosely."""
    fmt = canonical_format_for(ManifestModel(workflow_id=uuid4()).spec_version)

    def two(first_ts: str, first_content: str, *, mutate=None) -> bytes:
        first = (
            '{"index": 0, "timestamp": %s, "kind": "session.start", "content": %s, '
            '"prev_hash": "CHAIN_START"}' % (first_ts, first_content)
        )
        try:
            before = hash_normalized_dict(model_dict_for_hash(StepModel(**json.loads(first))), fmt)
        except Exception:  # noqa: BLE001
            before = "0" * 64
        second = (
            '{"index": 1, "timestamp": "2026-12-22T09:15:00Z", "kind": "session.end", '
            '"content": {}, "prev_hash": "%s"}' % before
        )
        if mutate:
            first = mutate(first)
        return (first + "\n" + second + "\n").encode("utf-8")

    if label == "30 February":
        body = two('"2026-02-30T10:00:00Z"', "{}")
    elif label == "half an emoji":
        body = two('"2026-12-22T09:14:00Z"', '{"text": "\\ud800"}')
    elif label == "NaN":
        body = two('"2026-12-22T09:14:00Z"', '{"x": NaN}')
    else:
        body = two(
            '"2026-12-22T09:14:00Z"',
            '{"__proto__": {"polluted": true}}',
            mutate=lambda first: first.replace("true", "false", 1),
        )
    epi = _seal_body(tmp_path / "tricky.epi", body)
    from epi_core.container import EPIContainer

    assert EPIContainer.verify_integrity(epi)[0] is False
    assert _browser_results([epi])[0]["integrity"] is False


def test_the_steps_block_is_the_same_in_the_viewer_crypto():
    def block(path: Path) -> str:
        text = path.read_text(encoding="utf-8")
        start = text.index("/* steps: begin")
        end = text.index("/* steps: end */") + len("/* steps: end */")
        return text[start:end]

    core = block(REPO / "website" / "js" / "epi-verify-core.js")
    viewer = block(REPO / "epi_viewer_static" / "crypto.js")
    assert core == viewer


def test_review_of_a_good_file_with_an_unpinned_signer_says_so(tmp_path):
    epi = _seal(tmp_path / "case.epi", _steps(), 4)
    result = runner.invoke(app, ["review", str(epi)])
    assert result.exit_code == 0, result.output
    assert "Signed, signer not pinned" in result.output
    assert "Tampered or invalid" not in result.output


@pytest.mark.parametrize(
    ("kind", "words"),
    [
        (
            "a time runs backwards",
            "\u2718 Steps missing or out of order \u2014 do not rely on it",
        ),
        (
            "a gap in the numbers with the links made again",
            "\u2718 Steps missing or out of order \u2014 do not rely on it",
        ),
        (
            "no links and two steps swapped",
            "\u2718 Steps missing or out of order \u2014 do not rely on it",
        ),
        ("a step was changed", "\u2718 Changed after sealing \u2014 do not rely on it"),
        ("all steps are missing", "\u2718 Changed after sealing \u2014 do not rely on it"),
        ("more steps than the number says", "\u2718 Changed after sealing \u2014 do not rely on it"),
        ("another hash of the steps", "\u2718 Changed after sealing \u2014 do not rely on it"),
        ("the last step is missing", "\u2718 Changed after sealing \u2014 do not rely on it"),
    ],
)
def test_the_short_verdict_words(tmp_path, kind, words):
    make, total, more, _whole = FILES[kind]
    epi = _seal(tmp_path / "case.epi", make(), total, **more)
    result = runner.invoke(app, ["verify", str(epi)])
    assert result.exit_code == 1, result.output
    assert words in result.output


def test_notes_about_times_that_do_not_run_in_order(tmp_path):
    from epi_mcp.records import seal_record

    epi = tmp_path / "chat.epi"
    result = seal_record(
        [
            {"kind": "user.message", "content": {"text": "later"}, "ts": "2026-10-01T10:05:00Z"},
            {"kind": "assistant.message", "content": {"text": "earlier"}, "ts": "2026-10-01T10:00:00Z"},
        ],
        output_path=epi,
    )
    assert any("do not run in order" in warning for warning in result["fidelity"]["warnings"])
    assert runner.invoke(app, ["verify", str(epi)]).exit_code == 0

    log = tmp_path / "log.jsonl"
    log.write_text("\n".join(json.dumps(row) for row in [
        {"kind": "tool.call", "timestamp": "2026-10-01T10:05:00Z", "content": {"tool": "a"}},
        {"kind": "tool.response", "timestamp": "2026-10-01T10:00:00Z", "content": {"tool": "a"}},
    ]) + "\n", encoding="utf-8")
    from epi_cli.importer import import_steps
    from epi_core.container import EPIContainer

    imported = tmp_path / "imported.epi"
    import_steps(
        input_path=log, out=imported, goal="Imported", key_name="default",
        no_sign=False, with_viewer=False,
    )
    assert "timestamps do not run in order" in EPIContainer.read_manifest(imported).notes
    assert runner.invoke(app, ["verify", str(imported)]).exit_code == 0
