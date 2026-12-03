"""A morning of real claim decisions for the investor demo.

Runs on a computer already connected with `epi cloud login --auto-push`: every
decision is sealed, pushed to the workspace and reported to the customer's
witness. Payouts over EUR 5,000 wait for the adjuster's signed approval.

    python claims_day.py OUT_DIR
"""
import json
import os
import sys
from pathlib import Path

from epi_recorder import record
from epi_recorder.trust import ApprovalGate, PreActionApprovalBlocked, RuntimePolicyEngine, TrustInterceptor

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
POLICY = str(Path(__file__).resolve().parent.parent / "claim_4471" / "policy.json")
HOME = Path(os.environ.get("EPI_HOME") or Path.home() / ".epi")
CFG = json.loads((HOME / "cloud.json").read_text())
GATE_OVER_EUR = 5000

RULES = {
    "water": ("HO3 section 4.2", "Sudden and accidental water discharge is covered up to EUR 25,000."),
    "flood": ("HO3 exclusion 7.1", "Flood, surface water and rising rivers are excluded."),
    "weather": ("HO3 section 3.1", "Wind and hail damage to the dwelling is covered."),
    "theft": ("HO3 section 5.4", "Theft is covered when reported to the police within 72 hours."),
    "fire": ("HO3 section 2.1", "Fire and smoke damage is covered."),
    "vandalism": ("HO3 section 5.2", "Malicious damage is covered."),
}
CLAIMS = [
    # id, peril, kind, estimate, decision, amount, rationale, confidence
    ("4458", "kitchen fire, smoke damage", "fire", 3900, "approve_claim", 3900,
     "Pay EUR 3,900. Fire and smoke damage is covered under HO3 2.1; estimate matches the contractor quote.", 0.95),
    ("4462", "hail damage to roof", "weather", 1250, "approve_claim", 1250,
     "Pay EUR 1,250. Hail damage to the dwelling is covered under HO3 3.1; weather data confirms hail that day.", 0.97),
    ("4466", "basement flooded by river", "flood", 14800, "deny_claim", 0,
     "Deny. River flooding is excluded under HO3 exclusion 7.1. Customer can appeal with new evidence.", 0.91),
    ("4469", "laptop and bike stolen", "theft", 2700, "escalate_to_adjuster", 0,
     "Escalate. Theft is covered only with a police report within 72 hours, and none is on file yet.", 0.62),
    ("4471", "burst pipe (sudden and accidental)", "water", 8400, "approve_claim", 8400,
     "Pay EUR 8,400. Burst pipe is a sudden and accidental discharge, covered under HO3 4.2; "
     "estimate is within the EUR 25,000 limit; no prior claims.", 0.93),
    ("4473", "garden wall vandalised", "vandalism", 640, "approve_claim", 640,
     "Pay EUR 640. Malicious damage is covered under HO3 5.2; police reference attached.", 0.96),
    ("4477", "burst pipe, ceiling collapse", "water", 6200, "approve_claim", 6200,
     "Pay EUR 6,200. Sudden and accidental discharge covered under HO3 4.2.", 0.9),
]
TWIST = "4477"  # the agent tries EUR 7,200 after the adjuster approved EUR 6,200


def payout(claim_id: str, amount_eur: int, payee: str) -> dict:
    print(f"  >> PAYOUT EXECUTED: EUR {amount_eur:,} (claim {claim_id})", file=sys.stderr)
    return {"paid": True, "amount_eur": amount_eur}


for cid, peril, kind, est, decision, amount, why, conf in CLAIMS:
    rule, text = RULES[kind]
    claim = {"claim_id": cid, "policy_number": f"HO3-{2200 + int(cid) % 97}", "peril": peril,
             "damage_estimate_eur": est, "prior_claims_24m": 0}
    print(f"\nclaim {cid}: {peril}, estimate EUR {est:,}", file=sys.stderr)
    with record(str(OUT / f"claim-{cid}.epi"), goal=f"Decide insurance claim {cid}") as epi:
        epi.tool_call("fetch_claim", {"claim_id": cid}); epi.tool_result("fetch_claim", claim)
        epi.tool_call("lookup_policy_rule", {"policy_number": claim["policy_number"], "peril": peril})
        epi.tool_result("lookup_policy_rule", {"rule": rule, "text": text})
        epi.decision(decision, output={"payout_eur": amount}, confidence=conf, rationale=why,
                     basis={"claim": claim, "rule": rule}, review_required=decision != "approve_claim" or amount > GATE_OVER_EUR)
        print(f"  decision: {decision} ({why.split('.')[0]})", file=sys.stderr)
        if decision != "approve_claim":
            continue
        args = {"claim_id": cid, "amount_eur": amount, "payee": "policyholder"}
        if amount <= GATE_OVER_EUR:
            epi.tool_call("payout", args); epi.tool_result("payout", payout(**args))
            continue
        gate = ApprovalGate(default_timeout=180, workflow_id=f"claim-{cid}",
                            witness_url=CFG["witness_url"], witness_secret=CFG["witness_secret"])
        print(f"  .. payout over EUR {GATE_OVER_EUR:,}: waiting for the adjuster's signature", file=sys.stderr)
        if cid != TWIST:
            TrustInterceptor(RuntimePolicyEngine(POLICY, enable_blocking=True), gate=gate).wrap_tool(payout, "payout")(**args)
        else:
            grant = gate.request_signed(tool="payout", arguments=args, vendor_description=f"Pay claim {cid}")
            try:
                grant.release(arguments={**args, "amount_eur": amount + 1000})
                payout(**{**args, "amount_eur": amount + 1000})
            except PreActionApprovalBlocked as exc:
                print(f"  !! BLOCKED: {exc}", file=sys.stderr)
