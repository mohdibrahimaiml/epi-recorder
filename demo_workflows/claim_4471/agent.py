"""Claim 4471: an insurance claims agent whose payout is gated by a signed
pre-action approval. Usage: python agent.py OUT.epi [--twist]

--twist: after the adjuster approves EUR 8,400, the agent tries to pay EUR 9,400.
"""
import os
import sys
from pathlib import Path

from epi_recorder import record
from epi_recorder.trust import (
    ApprovalGate,
    PreActionApprovalBlocked,
    RuntimePolicyEngine,
    TrustInterceptor,
)

out = sys.argv[1]
twist = "--twist" in sys.argv
policy = str(Path(__file__).with_name("policy.json"))
witness = os.environ.get("WITNESS_URL")
secret = os.environ.get("WITNESS_SECRET")

CLAIM = {
    "claim_id": "4471",
    "policy_number": "HO3-2291",
    "peril": "burst pipe (sudden and accidental)",
    "damage_estimate_eur": 8400,
    "deductible_eur": 0,
    "adjuster_photos": 6,
    "prior_claims_24m": 0,
}
RULE = {
    "rule": "HO3 section 4.2",
    "text": "Sudden and accidental water discharge is covered up to EUR 25,000.",
}


def payout(claim_id: str, amount_eur: int, payee: str) -> dict:
    print(f"  >> PAYOUT EXECUTED: EUR {amount_eur:,} to {payee} (claim {claim_id})", file=sys.stderr)
    return {"paid": True, "amount_eur": amount_eur}


with record(out, goal="Decide insurance claim 4471",
            witness_url=witness, witness_secret=secret) as epi:
    epi.tool_call("fetch_claim", {"claim_id": "4471"})
    epi.tool_result("fetch_claim", CLAIM)
    epi.tool_call("lookup_policy_rule", {"policy_number": "HO3-2291", "peril": CLAIM["peril"]})
    epi.tool_result("lookup_policy_rule", RULE)
    epi.decision(
        "approve_claim",
        output={"payout_eur": 8400},
        confidence=0.93,
        rationale="Pay EUR 8,400. Burst pipe is a sudden and accidental discharge, covered "
                  "under HO3 4.2; estimate is within the EUR 25,000 limit; no prior claims.",
        basis={"claim": CLAIM, "rule": RULE},
        review_required=True,
    )

    gate = ApprovalGate(default_timeout=120, workflow_id="claim-4471",
                        witness_url=witness, witness_secret=secret)
    engine = RuntimePolicyEngine(policy, enable_blocking=True)
    args = {"claim_id": "4471", "amount_eur": 8400, "payee": "J. Doe"}
    print("  .. payout is gated: waiting for the adjuster's signature", file=sys.stderr)
    if not twist:
        TrustInterceptor(engine, gate=gate).wrap_tool(payout, "payout")(**args)
    else:
        grant = gate.request_signed(tool="payout", arguments=args,
                                    vendor_description="Pay claim 4471")
        try:
            grant.release(arguments={**args, "amount_eur": 9400})
            payout(**{**args, "amount_eur": 9400})
        except PreActionApprovalBlocked as exc:
            print(f"  !! BLOCKED: {exc}", file=sys.stderr)
print(f"sealed {out}")
