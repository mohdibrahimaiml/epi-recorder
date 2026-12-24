#!/usr/bin/env python3
"""Seal the sample prior-authorization record shown on /health/.

The scenario is invented: a request for a lumbar MRI after three weeks of low
back pain with no red-flag findings. The algorithm recommends a denial under
invented plan criteria. The denial is not issued until a demo "licensed
physician" key signs that exact action, and the witness log shows the order:
request, then approval, then the denial going out.

Everything except the scenario is real: the steps are recorded as they run,
the denial passes through the pre-action approval gate, the reviewer signs
with a pinned demo key, a local witness receives each event, and the seal is a
normal Ed25519 seal. The script fails unless the result verifies as
APPROVED BEFORE ACTION.

    python scripts/make_prior_auth_example.py

A reviewer can reproduce the check from the published files, using the
fingerprints in keys.txt (both commands refuse a fingerprint that does not
match the key):

    epi keys trust prior-auth-record.epi --name demo-sealer --fingerprint "<DEMO SEALER>"
    epi approvers add reviewer.pub --name "DEMO REVIEWER" --fingerprint "<DEMO REVIEWER>"
    epi verify prior-auth-record.epi --witness-log witness.jsonl \
      --require-pre-action-approval

Needs the licensed epi-enterprise package: the gate and the approvals are EPI
Approvals. Checking what this writes needs only the free package.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "website" / "assets" / "demo" / "prior-auth"
OUT = OUT_DIR / "prior-auth-record.epi"
SUMMARY = OUT_DIR / "prior-auth-record.html"
WITNESS_FILE = OUT_DIR / "witness.jsonl"
TRUST_POLICY_FILE = OUT_DIR / "approval-policy.json"

# Public by construction, like the homepage demo: it authenticates posts to
# the sample witness ledger that ships in the repo. Not a secret.
WITNESS_SECRET = os.environ.get("EPI_DEMO_WITNESS_SECRET", "epi-demo-witness")

MODEL = "gpt-4o"
SERVED = "gpt-4o-2024-08-06"
REVIEWER = "DEMO REVIEWER"
REVIEWER_LABEL = "DEMO REVIEWER - licensed physician (demo key, not a real person)"
WORKFLOW = "prior-auth-agent"

CASE = "PA-2026-11873"
CRITERIA = "LBP-IMG"
CRITERIA_VERSION = "v3"

USER_INPUT = (
    f"Prior authorization request {CASE}: MRI lumbar spine without contrast "
    "(CPT 72148) for low back pain. Member MBR-DEMO-0001."
)

REQUEST = {
    "request_id": CASE,
    "member": "MBR-DEMO-0001 (invented)",
    "service": "MRI lumbar spine without contrast",
    "cpt": "72148",
    "requested_on": "2026-12-02",
    "requesting_provider": "Invented Family Medicine Clinic",
    "provider_recommendation": (
        "MRI to look for a disc problem. Pain is limiting work; the patient "
        "asked for imaging."
    ),
    "clinical_history": {
        "symptom": "low back pain",
        "duration_weeks": 3,
        "conservative_care": "physical therapy started 2026-11-24 (1 week so far)",
        "neurological_exam": "normal strength, sensation and reflexes",
        "red_flags_documented": [],
    },
}

CRITERIA_RESULT = {
    "criteria": f"{CRITERIA} {CRITERIA_VERSION} (invented plan criteria)",
    "effective": "2026-07-01",
    "rule": (
        "Lumbar MRI for low back pain is approved after 6 weeks of conservative "
        "care, or sooner when a red-flag finding is documented (for example new "
        "weakness, bladder or bowel changes, fever, or a history of cancer)."
    ),
    "met": False,
}

AI_REASON = (
    f"Criteria {CRITERIA} {CRITERIA_VERSION} not met: 3 weeks of symptoms, 1 week of "
    "conservative care, and no red-flag finding documented."
)
AI_TOOL_ARGS = json.dumps(
    {"request_id": CASE, "recommendation": "deny", "reason": AI_REASON}
)

REVIEW_REASON = (
    "Read the requesting provider's note and the clinical history. Neurological "
    "exam normal and no red-flag findings, so the criteria are not met today. "
    "Denial approved. Resubmit after 6 weeks of conservative care, or sooner if "
    "new neurological symptoms appear."
)

NOTES = (
    "INVENTED EXAMPLE - fake member, fake request, fake people and invented plan "
    "criteria. Not medical advice. The model response is scripted; the record "
    "format, timestamps, signatures, witness log and approval order are real."
)


def _scripted_response() -> SimpleNamespace:
    call = SimpleNamespace(
        id="call_pa11873",
        type="function",
        function=SimpleNamespace(name="recommend_denial", arguments=AI_TOOL_ARGS),
    )
    return SimpleNamespace(
        id="chatcmpl-pa11873",
        model=SERVED,
        created=1764633600,
        system_fingerprint="fp_demo",
        usage=SimpleNamespace(prompt_tokens=538, completion_tokens=44, total_tokens=582),
        choices=[
            SimpleNamespace(
                index=0,
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    role="assistant", content=None, tool_calls=[call], refusal=None
                ),
            )
        ],
    )


def _write_policy() -> None:
    TRUST_POLICY_FILE.write_text(
        json.dumps(
            {
                "policy_format_version": "2.0",
                "policy_id": "prior-auth-approval",
                "system_name": "prior-auth",
                "system_version": "1.0",
                "policy_version": "1.0",
                "rules": [
                    {
                        "id": "R-DENY",
                        "name": "A denial needs a licensed reviewer",
                        "severity": "critical",
                        "description": (
                            "A medical-necessity denial is issued only after a "
                            "licensed reviewer approves that exact action."
                        ),
                        "type": "approval_guard",
                        "mode": "require_approval",
                        "approval_action": "issue_denial",
                        "approval_policy_ref": "deny-approval",
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _public_hex(private_key) -> str:
    from cryptography.hazmat.primitives import serialization

    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()


def _setup() -> dict:
    from epi_core.approvers import ApproverRegistry
    from epi_core.keys import KeyManager, key_fingerprint

    home = Path(tempfile.mkdtemp(prefix="epi_pa_home_"))
    for name in (
        "keys",
        "approver_keys",
        "trusted_approvers",
        "trusted_keys",
        "empty_approver",
        "inbox",
    ):
        (home / name).mkdir(parents=True, exist_ok=True)
    os.environ.update(
        {
            "EPI_HOME": str(home),
            "EPI_KEYS_DIR": str(home / "keys"),
            "EPI_APPROVER_KEYS_DIR": str(home / "approver_keys"),
            "EPI_TRUSTED_APPROVERS_DIR": str(home / "trusted_approvers"),
            "EPI_TRUSTED_KEYS_DIR": str(home / "trusted_keys"),
            "EPI_APPROVAL_INBOX_DIR": str(home / "inbox"),
            "EPI_WITNESS_SECRET": WITNESS_SECRET,
            "EPI_NOTARIZE": "0",
            "EPI_QUIET": "1",
            "EPI_OVERWRITE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    sealer = KeyManager(keys_dir=home / "keys")
    sealer.generate_keypair("default")
    approver_keys = KeyManager(keys_dir=home / "approver_keys")
    approver_keys.generate_keypair(REVIEWER)
    reviewer_hex = approver_keys.load_public_key(REVIEWER).hex()
    ApproverRegistry(approvers_dir=home / "trusted_approvers").add(
        REVIEWER, reviewer_hex, overwrite=True
    )
    sealer_hex = sealer.load_public_key("default").hex()
    (home / "trusted_keys" / "sealer.pub").write_text(sealer_hex + "\n", encoding="utf-8")

    _write_policy()
    (OUT_DIR / "reviewer.pub").write_text(reviewer_hex + "\n", encoding="utf-8")
    (OUT_DIR / "keys.txt").write_text(
        f"{REVIEWER}   {key_fingerprint(reviewer_hex)}\n"
        f"DEMO SEALER     {key_fingerprint(sealer_hex)}\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    server, url = _start_witness(env)
    env["EPI_WITNESS_URL"] = url
    return {
        "home": home,
        "approver_keys": approver_keys,
        "witness_server": server,
        "witness_url": url,
        "env": env,
    }


def _start_witness(env: dict) -> tuple[subprocess.Popen, str]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    if WITNESS_FILE.exists():
        WITNESS_FILE.unlink()
    server = subprocess.Popen(
        [
            sys.executable, "-m", "epi_cli", "witness", "serve",
            "--host", "127.0.0.1", "--port", str(port),
            "--out", str(WITNESS_FILE), "--secret", WITNESS_SECRET,
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(150):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return server, f"http://127.0.0.1:{port}/"
        except OSError:
            if server.poll() is not None:
                raise RuntimeError("demo witness server failed to start")
            time.sleep(0.1)
    raise RuntimeError("demo witness server did not become ready")


def _reviewer_thread(state: dict) -> threading.Event:
    """Stand in for the reviewer: sign each pending denial with the demo key."""
    from epi_core.keys import key_fingerprint
    from epi_enterprise.approvals.request import sign_response

    stop = threading.Event()
    key = state["approver_keys"].load_private_key(REVIEWER)
    public_hex = state["approver_keys"].load_public_key(REVIEWER).hex()
    inbox = state["home"] / "inbox"

    def _run() -> None:
        while not stop.is_set():
            for path in inbox.glob("*.request.json"):
                request_id = path.name.split(".")[0]
                response_path = inbox / f"{request_id}.response.json"
                if response_path.exists():
                    continue
                try:
                    request = json.loads(path.read_text(encoding="utf-8"))
                    response = sign_response(
                        request,
                        decision="approve",
                        approver=REVIEWER,
                        key_fingerprint=key_fingerprint(public_hex, grouped=False),
                        public_key=public_hex,
                        private_key=key,
                        reason=REVIEW_REASON,
                    )
                    response_path.write_text(json.dumps(response, indent=2), encoding="utf-8")
                except Exception:
                    pass
            time.sleep(0.05)

    threading.Thread(target=_run, daemon=True).start()
    return stop


def _gated_denial(state: dict):
    from epi_recorder.trust import ApprovalGate, RuntimePolicyEngine, TrustInterceptor

    def issue_denial(request_id: str, decision: str, reason: str) -> dict:
        return {"request_id": request_id, "decision": decision, "reason": reason}

    gate = ApprovalGate(
        default_timeout=60,
        workflow_id=WORKFLOW,
        witness_url=state["witness_url"],
        witness_secret=WITNESS_SECRET,
    )
    engine = RuntimePolicyEngine(str(TRUST_POLICY_FILE), enable_blocking=True)
    return TrustInterceptor(engine, gate=gate).wrap_tool(issue_denial, "issue_denial")


def _seal(state: dict) -> Path:
    from epi_recorder import record
    from epi_recorder.wrappers.openai import TracedCompletions

    response = _scripted_response()
    with record(
        str(OUT),
        workflow_name=WORKFLOW,
        goal=f"Decide prior authorization request {CASE}",
        case_id=CASE,
        notes=NOTES,
        with_viewer=False,
        witness_url=state["witness_url"],
        witness_secret=WITNESS_SECRET,
    ) as epi:
        with epi.agent_run(WORKFLOW, user_input=USER_INPUT) as agent:
            agent.tool_call("lookup_request", {"request_id": CASE})
            agent.tool_result("lookup_request", REQUEST)
            agent.tool_call("check_criteria", {"criteria": CRITERIA, "version": CRITERIA_VERSION})
            agent.tool_result("check_criteria", CRITERIA_RESULT)

            TracedCompletions(SimpleNamespace(create=lambda *a, **k: response)).create(
                model=MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You review prior authorization requests against the "
                            "plan's clinical criteria. You may recommend; a licensed "
                            "reviewer decides any denial."
                        ),
                    },
                    {"role": "user", "content": USER_INPUT},
                ],
                temperature=0.0,
                tools=[
                    {
                        "type": "function",
                        "function": {
                            "name": "recommend_denial",
                            "description": "Recommend a denial, citing the criteria relied on",
                        },
                    }
                ],
            )

            agent.decision(
                "recommend denial",
                output={"request_id": CASE, "recommendation": "deny"},
                confidence=0.9,
                rationale=AI_REASON,
                basis={
                    "policy": f"{CRITERIA}#{CRITERIA_VERSION}",
                    "data": [
                        f"request:{CASE}",
                        f"criteria:{CRITERIA}#{CRITERIA_VERSION}",
                        "note:provider-2026-12-02",
                        "therapy:pt-start-2026-11-24",
                        "exam:neuro-normal",
                    ],
                },
            )

            epi.log(
                "agent.reviewer.review",
                {
                    "request_id": CASE,
                    "reviewer": REVIEWER_LABEL,
                    "role": "licensed physician, medical director",
                    "considered": [
                        "requesting provider's recommendation (note of 2026-12-02)",
                        "clinical history: 3 weeks of symptoms, 1 week of physical therapy",
                        "neurological exam: normal",
                        f"criteria {CRITERIA} {CRITERIA_VERSION}, effective 2026-07-01",
                        "the algorithm's recommendation and reason",
                    ],
                    "ai_recommendation": "deny",
                    "reviewer_action": "agree: deny, with resubmission guidance",
                    "reason": REVIEW_REASON,
                },
            )

            epi.log(
                "agent.approval.request",
                {
                    "action": "issue denial notice",
                    "approval_id": f"denial-{CASE}",
                    "request_id": CASE,
                    "ai_recommendation": "deny",
                },
            )

            # The denial is held here until the reviewer signs this exact action.
            issue_denial = _gated_denial(state)
            issue_denial(request_id=CASE, decision="deny", reason=REVIEW_REASON)

            agent.decision(
                "deny",
                output={
                    "request_id": CASE,
                    "decision": "deny",
                    "resubmit": "after 6 weeks of conservative care, or with a red-flag finding",
                },
                rationale=REVIEW_REASON,
                basis={
                    "policy": f"{CRITERIA}#{CRITERIA_VERSION}",
                    "data": [
                        f"request:{CASE}",
                        "note:provider-2026-12-02",
                        "exam:neuro-normal",
                        f"review:{CASE}",
                    ],
                },
                decided_by="human",
                ai_recommendation="deny",
                reviewer=REVIEWER_LABEL,
            )
    return OUT


def _sign_review(state: dict) -> dict:
    from epi_core.keys import key_fingerprint
    from epi_core.review import ReviewRecord, add_review_to_artifact
    from epi_enterprise.approvals.sealed import make_approval_entry

    key = state["approver_keys"].load_private_key(REVIEWER)
    public_hex = _public_hex(key)
    record_obj = ReviewRecord(
        reviewed_by=REVIEWER_LABEL,
        reviews=[
            {
                **make_approval_entry(
                    approval_id=f"denial-{CASE}",
                    decision="approve",
                    action="issue denial notice",
                    reason=REVIEW_REASON,
                    approver_name=REVIEWER_LABEL,
                    key_fingerprint_hex=key_fingerprint(public_hex, grouped=False),
                ),
                "demo_key": True,
            }
        ],
        reviewer_identity={
            "type": "name",
            "value": REVIEWER_LABEL,
            "role": "Licensed physician, medical director",
            "org": "Invented health plan (synthetic)",
            "verified": False,
        },
    )
    return add_review_to_artifact(OUT, record_obj, private_key=key, timestamp=True) or {}


def _cli(args: list[str], env: dict) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "epi_cli", *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    output = result.stdout + result.stderr
    if result.returncode != 0:
        raise RuntimeError(f"epi {' '.join(args)} failed ({result.returncode}):\n{output}")
    return output


VERIFY_CMD = (
    "epi verify prior-auth-record.epi --witness-log witness.jsonl "
    "--require-pre-action-approval"
)


def _patch_summary() -> None:
    """Add the pre-action row the generic summary does not know about."""
    text = SUMMARY.read_text(encoding="utf-8")
    tile = re.search(
        r'(<article class="summary-tile">\s*<p class="eyebrow">Human approval</p>.*?</article>)',
        text,
        re.S,
    )
    if not tile:
        raise RuntimeError("summary layout changed: no Human approval tile")
    text = text.replace(
        tile.group(1),
        tile.group(1)
        + """
        <article class="summary-tile">
          <p class="eyebrow">Pre-action approval</p>
          <strong>DEMO REVIEWER &middot; approved before the denial was issued</strong>
        </article>""",
        1,
    )
    row = '<div class="detail-row"><dt>Human approval</dt>'
    if row not in text:
        raise RuntimeError("summary layout changed: no Human approval row")
    text = text.replace(
        row,
        '<div class="detail-row"><dt>Pre-action approval</dt><dd>DEMO REVIEWER &middot; '
        "the witness received the request, then the approval, then the denial</dd></div>\n        "
        + row,
        1,
    )
    old_cmd = "epi verify prior-auth-record.epi --require-human-approval"
    if old_cmd not in text:
        raise RuntimeError("summary layout changed: no verify command")
    text = text.replace(old_cmd, VERIFY_CMD, 1)
    SUMMARY.write_text(text, encoding="utf-8")


def _verify(state: dict) -> str:
    env = state["env"].copy()
    env["EPI_APPROVER_KEYS_DIR"] = str(state["home"] / "approver_keys")
    output = _cli(
        [
            "verify", str(OUT),
            "--witness-log", str(WITNESS_FILE),
            "--require-pre-action-approval",
            "-v",
        ],
        env,
    )
    if "APPROVED BEFORE ACTION" not in output:
        raise RuntimeError(
            "the sample did not verify as APPROVED BEFORE ACTION:\n" + output[-4000:]
        )
    return output


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    state = _setup()
    stop = _reviewer_thread(state)
    # The sealing process must not hold the reviewer's key.
    os.environ["EPI_APPROVER_KEYS_DIR"] = str(state["home"] / "empty_approver")
    try:
        _seal(state)
    finally:
        stop.set()
        state["witness_server"].terminate()
        try:
            state["witness_server"].wait(timeout=5)
        except Exception:
            state["witness_server"].kill()
    stamp = _sign_review(state)
    _cli(["export-summary", str(OUT), "--out", str(SUMMARY)], state["env"])
    _patch_summary()
    report = _verify(state)
    print(f"sealed {OUT.relative_to(ROOT)}")
    print(f"  independent time: {stamp.get('status')} {stamp.get('gen_time') or ''}")
    for line in report.splitlines():
        if any(word in line for word in ("DECISION", "Pre-action", "APPROVED", "basis", "Witness")):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
