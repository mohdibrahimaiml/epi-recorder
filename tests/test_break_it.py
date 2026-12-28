"""The sample payment on /ai-agents, and the script that tries to cheat with it, say what the page says."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from epi_core.container import EPIContainer
from epi_core.keys import key_fingerprint

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "website" / "assets" / "demo"
SAMPLE, SCRIPT = DEMO / "demo-permission-payment.epi", DEMO / "break_it.py"


def test_the_script_catches_every_trick_but_the_one_it_names():
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(SAMPLE)], cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=110
    )
    assert done.returncode == 0, done.stderr
    results = [line.split(maxsplit=1) for line in done.stdout.splitlines() if not line.startswith(" ")]
    assert results[0] == ["holds", "Change nothing"], done.stdout
    assert results[-1] == ["holds", "Pay after the last day, and write an earlier day into the file"]
    assert len(results) == 11 and {word for word, _ in results[1:-1]} == {"CAUGHT"}, done.stdout


def test_the_sample_is_a_payment_nobody_saw_under_a_permission_somebody_signed():
    allowed, _, payment, paid = [step["content"] for step in EPIContainer.read_steps(SAMPLE)]
    limits = allowed["args_display"]
    assert allowed["tool"] == "epi.permission" and paid["permission"] == allowed["request_id"]
    assert limits["at_most"] == {"amount": 20} and limits["most_per_day"] == 60 and allowed["expires_at"][:10] == "2027-03-21"
    assert payment["args_display"] == {"payee": "maps.example", "amount": 12, "currency": "USD", "order": "D-2291"}
    team = EPIContainer.read_member_json(SAMPLE, "artifacts/approvers.json")["team"]
    assert "SIMULATED" in team, "made-up people have to be called made up"


def test_the_website_opens_it():
    script = (REPO / "website" / "js" / "zenjin-epi.js").read_text(encoding="utf-8")
    assert 'permission: "demo-permission-payment.epi"' in script and "demo=(approval|permission|" in script
    for mirror in ("site", "epi-official", "verify_portal/static"):
        for name in (SAMPLE.name, SCRIPT.name):
            assert (REPO / mirror / "assets" / "demo" / name).is_file(), f"{mirror} would 404 on {name}"


@pytest.mark.parametrize("name", [SAMPLE.name, "demo-approval-refund.epi"])
def test_a_sample_passes_once_the_company_is_confirmed(name, tmp_path):
    """`epi verify` tells a new user to confirm the company. After that our own sample has to pass, so it
    must carry the seal of the server that its people's answers name."""
    sample = DEMO / name
    server = next(
        step["content"]["response"]["receipt"]["server_public_key"]
        for step in EPIContainer.read_steps(sample) if step["kind"] == "approval.response"
    )
    assert EPIContainer.read_manifest(sample).public_key == server

    code = key_fingerprint(server)
    env = {**os.environ, "EPI_HOME": str(tmp_path), "EPI_KEYS_DIR": str(tmp_path / "keys"), "PYTHONUTF8": "1"}
    env = {key: value for key, value in env.items() if key not in ("EPI_TRUSTED_KEYS_DIR", "EPI_TRUSTED_APPROVERS_DIR")}

    def epi(*arguments):
        return subprocess.run([sys.executable, "-m", "epi_cli", *arguments], cwd=REPO, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)

    added = epi("approvers", "add", str(sample), "--fingerprint", code)
    assert added.returncode == 0, added.stdout + added.stderr
    checked = epi("verify", str(sample), "--json")
    assert checked.returncode == 0 and json.loads(checked.stdout)["decision"]["status"] == "PASS", checked.stdout
