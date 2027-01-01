"""Regression tests for the 4.12.0 real-user findings (public recorder).

Each test corresponds to a bug confirmed against the released package:
P1 crash on the 17th wrapped call, P2 forged summary, P3 strict WARN exit 0,
P4 worker-thread calls dropped, P5 "legacy" wording / missing identity,
P6 capture-scope contradictions, P7 abandoned streams.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

pytest.importorskip("openai")

from tests.helpers.fake_openai import FakeOpenAI  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_leaked_legacy_patching():
    """Earlier suites can leave monkey-patched providers installed.

    A leaked ``patch_all()`` double-logs wrapped calls and can swallow a
    streaming recording entirely. Keep these journeys runnable in any order.
    """
    from epi_recorder.patcher import unpatch_all

    unpatch_all()
    yield
    unpatch_all()


@pytest.fixture()
def isolated_keys(monkeypatch, tmp_path):
    keys = tmp_path / "keys"
    trust = tmp_path / "trusted"
    home = tmp_path / "home"
    keys.mkdir()
    trust.mkdir()
    home.mkdir()
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust))
    monkeypatch.setenv("EPI_HOME", str(home))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_TSA_URLS", "http://127.0.0.1:9")
    monkeypatch.setenv("EPI_CHECKPOINT_DRAIN_SECONDS", "0.2")
    return keys, trust


def _pin(keys: Path, trust: Path, name: str = "vendor") -> None:
    """Pin the signer the way `epi keys trust` does: hex, not PEM."""
    from epi_core.keys import KeyManager

    public_hex = KeyManager(keys_dir=keys).load_public_key("default").hex()
    (trust / f"{name}.pub").write_text(public_hex, encoding="utf-8")


def _become_external_verifier(monkeypatch, keys: Path, trust: Path) -> None:
    """Pin the sender's key, with no local signing key to self-recognise.

    TrustRegistry deliberately excludes pins that match this machine's own
    signing keys, so a true "sender" pin needs a verifier key store that does
    not contain the signer's private key.
    """
    _pin(keys, trust)
    verifier_keys = keys.parent / "verifier-keys"
    verifier_keys.mkdir(exist_ok=True)
    monkeypatch.setenv("EPI_KEYS_DIR", str(verifier_keys))


def _steps(path: Path) -> list[dict]:
    from epi_core.container import EPIContainer

    return EPIContainer.read_steps(path)


# ---------------------------------------------------------------- P1


def test_checkpoint_submitter_preloads_httpx_before_starting_thread():
    """The worker must never be the first importer of httpx.

    openai 3.x reads ``sys.modules['httpx'].Timeout`` on every request. If the
    checkpoint thread is still importing httpx at that moment, the main thread
    sees a partially initialised module and the call crashes. Constructing the
    submitter must complete that import on the caller's thread first.
    """
    code = (
        "import sys\n"
        "assert 'httpx' not in sys.modules, 'test must start without httpx'\n"
        "from epi_core.checkpoints import CheckpointSubmitter\n"
        "s = CheckpointSubmitter('.')\n"
        "assert 'httpx' in sys.modules, 'worker would be first to import httpx'\n"
        "import httpx\n"
        "assert hasattr(httpx, 'Timeout'), 'httpx was left partially initialised'\n"
        "print('ok')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ok" in proc.stdout


def test_100_wrapped_calls_in_one_record_do_not_crash(isolated_keys, tmp_path):
    """Releases crashed at call 17; 100 calls in one record() must succeed."""
    out = tmp_path / "p1.epi"
    with FakeOpenAI() as srv:
        from openai import OpenAI

        from epi_recorder import record
        from epi_recorder.wrappers import wrap_openai

        client = wrap_openai(
            OpenAI(base_url=srv.base_url, api_key="test", max_retries=0)
        )
        with record(str(out), goal="p1", capture_prints=False):
            for _ in range(100):
                client.chat.completions.create(
                    model="m", messages=[{"role": "user", "content": "x"}]
                )

    steps = _steps(out)
    # At least once per call: a leaked legacy patch_all() from another suite
    # can legitimately double-log, but a crash stops the loop entirely.
    assert sum(1 for s in steps if s.get("kind") == "llm.request") >= 100
    assert sum(1 for s in steps if s.get("kind") == "llm.response") >= 100


# ---------------------------------------------------------------- P2


def _record_case(path: Path) -> Path:
    from epi_recorder import record

    with record(str(path), goal="summary", capture_prints=False) as epi:
        epi.log("agent.decision", decision="APPROVE", output="ok")
    return path


def _tamper(path: Path) -> None:
    """Rewrite one sealed member without re-signing (classic forgery)."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        infos = [z.getinfo(n) for n in names]
        data = {n: z.read(n) for n in names}
    data["steps.jsonl"] = data["steps.jsonl"].replace(b"APPROVE", b"DENY") + b"\n"
    with zipfile.ZipFile(path, "w") as z:
        for info in infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            z.writestr(zi, data[info.filename])


def _relink(lines: list[str], spec_version: str) -> list[str]:
    """Join the steps again. A forger who seals a file anew does that too."""
    from epi_core.schemas import StepModel
    from epi_core.serialize import canonical_format_for, hash_normalized_dict, model_dict_for_hash

    fmt, before, out = canonical_format_for(spec_version), "CHAIN_START", []
    for line in lines:
        step = StepModel(**{**json.loads(line), "prev_hash": before})
        before = hash_normalized_dict(model_dict_for_hash(step), fmt)
        out.append(step.model_dump_json())
    return out


def _resign_with(source: Path, target: Path, key_name: str) -> None:
    """Re-seal the (tampered) contents under a different key."""
    from epi_core.container import EPIContainer
    from epi_core.keys import KeyManager
    from epi_core.trust import sign_manifest

    # Keep the attacker's key outside the verifier's key store so it cannot be
    # mistaken for "a key on this computer".
    km = KeyManager(keys_dir=target.parent / "attacker-keys")
    km.generate_keypair(key_name, overwrite=True)
    workspace = target.parent / f"ws-{target.stem}"
    EPIContainer.unpack(source, workspace)
    manifest = EPIContainer.read_manifest(source)
    steps = workspace / "steps.jsonl"
    changed = steps.read_text(encoding="utf-8").replace("APPROVE", "DENY").splitlines()
    steps.write_text("\n".join(_relink(changed, manifest.spec_version)) + "\n", encoding="utf-8")
    EPIContainer.pack(
        workspace,
        manifest,
        target,
        signer_function=lambda current: sign_manifest(
            current, km.load_private_key(key_name), key_name
        ),
        preserve_generated=True,
        generate_analysis=False,
    )


def _summary(path: Path, *args: str):
    from epi_cli.main import app

    return CliRunner().invoke(
        app, ["export-summary", str(path), "--text", *args]
    )


def test_forged_summary_is_refused(isolated_keys, tmp_path):
    path = _record_case(tmp_path / "case.epi")
    _tamper(path)
    result = _summary(path)
    assert result.exit_code == 1
    assert "Not producing a decision summary" in result.output


def test_allow_invalid_puts_the_banner_first(isolated_keys, tmp_path):
    path = _record_case(tmp_path / "case.epi")
    _tamper(path)
    result = _summary(path, "--allow-invalid")
    assert result.exit_code == 0, result.output
    first = result.output.strip().splitlines()[0]
    assert first.startswith("INVALID")
    before_outcome = result.output.split("Outcome:", 1)[0]
    assert "Approved" not in before_outcome


def test_resigned_forgery_names_the_untrusted_signer(
    isolated_keys, tmp_path, monkeypatch
):
    keys, trust = isolated_keys
    genuine = _record_case(tmp_path / "genuine.epi")
    _become_external_verifier(monkeypatch, keys, trust)
    forged = tmp_path / "forged.epi"
    _resign_with(genuine, forged, "attacker")

    result = _summary(forged)
    assert result.exit_code == 0, result.output
    first = result.output.strip().splitlines()[0]
    assert "Signer not verified" in first
    assert "Outcome:" in result.output


# ---------------------------------------------------------------- P3


def _verify(path: Path, *args: str):
    from epi_cli.main import app

    return CliRunner().invoke(app, ["verify", str(path), *args])


def test_strict_warn_exits_non_zero(isolated_keys, tmp_path, monkeypatch):
    keys, trust = isolated_keys
    from epi_recorder import record

    path = tmp_path / "warn.epi"
    with record(str(path), capture_prints=False) as epi:
        # Raw log() steps stay name-based: strict warns about missing identity.
        epi.log("tool.call", tool="lookup", input={"id": 1})
        epi.log("tool.response", tool="lookup", output={"ok": True})
    _become_external_verifier(monkeypatch, keys, trust)

    strict = _verify(path, "--policy", "strict")
    assert strict.exit_code == 2, strict.output
    assert "WARN" in strict.output

    standard = _verify(path)
    assert standard.exit_code == 0, standard.output


def test_standard_warn_with_fail_on_warn_exits_one(
    isolated_keys, tmp_path, monkeypatch
):
    from epi_recorder import record

    # An intact but unsigned file is standard-policy WARN (no authorship).
    path = tmp_path / "unsigned.epi"
    with record(str(path), capture_prints=False, auto_sign=False) as epi:
        epi.log("note", message="unsigned")
    assert _verify(path).exit_code == 0
    result = _verify(path, "--fail-on-warn")
    assert result.exit_code == 1, result.output


def test_strict_pass_still_exits_zero_and_strict_fail_exits_one(
    isolated_keys, tmp_path, monkeypatch
):
    keys, trust = isolated_keys
    from openai import OpenAI

    from epi_recorder import record
    from epi_recorder.wrappers import wrap_openai

    clean = tmp_path / "clean.epi"
    with FakeOpenAI() as srv:
        client = wrap_openai(
            OpenAI(base_url=srv.base_url, api_key="test", max_retries=0)
        )
        with record(
            str(clean),
            capture_prints=False,
            capture_scope=["openai.chat.completions"],
        ):
            client.chat.completions.create(
                model="m", messages=[{"role": "user", "content": "x"}]
            )
    _become_external_verifier(monkeypatch, keys, trust)
    strict_clean = _verify(clean, "--policy", "strict")
    assert strict_clean.exit_code == 0, strict_clean.output

    broken = tmp_path / "broken.epi"
    shutil.copy(clean, broken)
    _tamper(broken)
    assert _verify(broken, "--policy", "strict").exit_code == 1


# ---------------------------------------------------------------- P4


def test_wrapped_calls_in_worker_threads_are_captured(isolated_keys, tmp_path):
    out = tmp_path / "threads.epi"
    with FakeOpenAI() as srv:
        from openai import OpenAI

        from epi_recorder import record
        from epi_recorder.wrappers import wrap_openai

        client = wrap_openai(
            OpenAI(base_url=srv.base_url, api_key="test", max_retries=0)
        )

        def call(_: int):
            return client.chat.completions.create(
                model="m", messages=[{"role": "user", "content": "x"}]
            )

        with record(str(out), capture_prints=False):
            with ThreadPoolExecutor(max_workers=5) as pool:
                list(pool.map(call, range(5)))

    steps = _steps(out)
    assert sum(1 for s in steps if s.get("kind") == "llm.request") >= 5
    assert sum(1 for s in steps if s.get("kind") == "llm.response") >= 5


# ---------------------------------------------------------------- P5


def test_pending_approval_is_warn_not_fail(isolated_keys, tmp_path, monkeypatch):
    keys, trust = isolated_keys
    from epi_recorder import record

    path = tmp_path / "approval.epi"
    with record(str(path), capture_prints=False) as epi:
        epi.approval_request("refund REF-7", approval_id="refund-7")
    _become_external_verifier(monkeypatch, keys, trust)

    result = _verify(path, "--policy", "strict")
    assert result.exit_code == 2, result.output
    assert "Awaiting human approval" in result.output


# ---------------------------------------------------------------- P6


def test_unknown_capture_surface_is_rejected_at_record_time(isolated_keys, tmp_path):
    from epi_recorder import record

    with pytest.raises(ValueError, match="Unknown capture surface"):
        record(str(tmp_path / "x.epi"), capture_scope=["banana"])


def test_langchain_observed_surface_matches_activation():
    from epi_core.manifest import _derive_active_surfaces

    steps = [
        {
            "kind": "llm.request",
            "content": {
                "provider": "langchain",
                "_epi_capture": {"capture_path": "sdk_wrapper"},
            },
        }
    ]
    assert "sdk_wrapper:integration.langchain" in _derive_active_surfaces(steps)


def test_unmet_scope_is_not_printed_as_ok(isolated_keys, tmp_path):
    from epi_recorder import record

    path = tmp_path / "scope.epi"
    with record(
        str(path), capture_prints=False, capture_scope=["anthropic.messages"]
    ) as epi:
        epi.log("note", message="no anthropic call")
    result = _verify(path, "-v")
    assert "Capture scope declared but not" in result.output
    assert "[OK] Capture scope" not in result.output


# ---------------------------------------------------------------- P7


class _FakeChunk:
    def __init__(self, text):
        from types import SimpleNamespace

        self.model = "m"
        self.id = "chatcmpl-x"
        self.choices = [
            SimpleNamespace(
                delta=SimpleNamespace(content=text, tool_calls=None),
                finish_reason=None,
            )
        ]


class _FakeStream:
    def __init__(self):
        self.closed = False

    def __iter__(self):
        yield _FakeChunk("APPROVE")

    def close(self):
        self.closed = True


class _FakeCompletions:
    def create(self, *args, **kwargs):
        return _FakeStream()


def test_stream_context_manager_and_deterministic_cancel(isolated_keys, tmp_path):
    """The wrapper's stream is a context manager and logs cancelled on close.

    Uses the wrapper directly (not the OpenAI SDK) so a leaked legacy patch
    from another suite cannot intercept the stream and hide the regression.
    """
    from epi_recorder import record
    from epi_recorder.wrappers.openai import TracedCompletions

    out = tmp_path / "stream.epi"
    with record(str(out), capture_prints=False):
        completions = TracedCompletions(_FakeCompletions())
        with completions.create(
            model="m", messages=[{"role": "user", "content": "x"}], stream=True
        ) as stream:
            next(stream)

    steps = _steps(out)
    terminal = [s for s in steps if s.get("kind") == "llm.response"][-1]
    assert terminal["content"].get("cancelled") is True
    assert terminal["content"].get("finish_reason") == "cancelled"
