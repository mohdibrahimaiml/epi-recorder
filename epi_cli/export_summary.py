"""
epi export-summary - produce a printable Decision Record for a .epi artifact.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import typer
from rich.console import Console
from typer.models import OptionInfo

from epi_cli.view import _resolve_epi_file
from epi_core.container import EPIContainer
from epi_core.trust import verify_embedded_manifest_signature

console = Console()

#: What a record can never show, however good its signatures are. Said on every one.
HONEST_LIMIT = "A record shows what was written down and signed. It does not show that the decision was right."


def _resolve_option_value(value, default=None):
    """Normalize Typer Option/Argument defaults when calling functions in-process."""
    try:
        from typer.models import ArgumentInfo, OptionInfo as TyperOptionInfo
        param_types = (OptionInfo, TyperOptionInfo, ArgumentInfo)
    except Exception:
        param_types = (OptionInfo,)
    if isinstance(value, param_types):
        return default
    return value


def _format_ts(ts: str | None, *, seconds: bool = False) -> str:
    """`2026-12-22 09:19 UTC`. With seconds where the order matters: signed 09:19:53, done 09:19:57."""
    return _in_utc(ts, "%Y-%m-%d %H:%M:%S UTC" if seconds else "%Y-%m-%d %H:%M UTC")


def _format_ts_short(ts: str | None) -> str:
    return _in_utc(ts, "%H:%M:%S")


def _in_utc(ts: str | None, look: str) -> str:
    if not ts:
        return "Unknown"
    try:
        from datetime import datetime, timezone

        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime(look)
    except Exception:
        return str(ts)


def _read_json_member(epi_path: Path, name: str) -> dict[str, Any] | None:
    try:
        payload = EPIContainer.read_member_json(epi_path, name)
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _read_steps(epi_path: Path) -> list[dict[str, Any]]:
    return EPIContainer.read_steps(epi_path)


def _read_artifact_context(epi_path: Path) -> dict[str, Any]:
    return {
        "analysis": _read_json_member(epi_path, "analysis.json"),
        "policy": _read_json_member(epi_path, "policy.json"),
        "policy_evaluation": _read_json_member(epi_path, "policy_evaluation.json"),
        "review": _read_json_member(epi_path, "review.json"),
    }


def _titleize(value: str | None) -> str:
    text = str(value or "").replace("_", " ").replace("-", " ").strip()
    if not text:
        return "Unknown"
    return text[0].upper() + text[1:]


def _decision_label(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return "Decision not stated"
    if "deny" in text or "declin" in text:
        return "Denied"
    if "approve" in text or "pay" in text or "accept" in text:
        return "Approved"
    if "escalat" in text or "review" in text:
        return "Escalated"
    raw = str(value).strip()
    return _titleize(text if raw.isupper() else raw)  # "ED_now" is the emergency department, not a person called Ed


_AMOUNT_KEYS = (
    "payable_usd",
    "net_payable_usd",
    "amount_usd",
    "settlement_usd",
    "payout_usd",
    "total_usd",
    "amount",
)


def _amount_from_output(output: Any) -> float | None:
    if not isinstance(output, dict):
        return None
    for key in _AMOUNT_KEYS:
        value = output.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
    return None


def _decision_headline(value: str | None, output: Any = None) -> str:
    """The decision exactly as it was recorded, not a category inferred from it.

    A machine identifier such as ``deny_claim`` is still normalised, because no
    reviewer can read it. A phrase the agent recorded — "partial payment" — is
    shown as written, and the amount is carried through, so the headline cannot
    say "Approved" when the decision that took effect was a partial payment.
    """
    raw = str(value or "").strip()
    if not raw:
        return "Decision not stated"
    if " " not in raw:
        return _decision_label(raw)
    label = raw[:1].upper() + raw[1:]
    amount = _amount_from_output(output)
    if amount is not None and f"{amount:,.0f}" not in label:
        label = f"{label}, ${amount:,.0f}"
    return label


def _review_outcome_label(
    value: str | None, *, human_signed: bool = False, signed: bool = False
) -> str:
    # "Human reviewer approved" is only fair when a key pinned as an approver,
    # distinct from the sealing key, actually signed it (step 3a). A signature
    # whose key this verifier has not pinned is still a signature: say so, and
    # name what to pin, instead of calling it "not a signed approval".
    if not human_signed:
        if signed:
            return (
                "Human reviewer approved the decision "
                "(signed; the approver key is not pinned by this verifier)"
            )
        return "Reviewer recorded (not a signed approval)"
    mapping = {
        "dismissed": "Human reviewer approved the decision",
        "confirmed_fault": "Human reviewer rejected the decision",
        "skipped": "Human reviewer deferred the decision",
    }
    return mapping.get(str(value or "").strip(), "No final human review outcome recorded")


def _human_approval_state(epi_path: Path) -> dict[str, Any]:
    try:
        from epi_core.review import verify_human_approvals

        return verify_human_approvals(epi_path)
    except Exception:
        return {"status": "none", "approvals": []}


def _has_human_signed_approval(epi_path: Path) -> bool:
    state = _human_approval_state(epi_path)
    return any(
        item.get("classification") == "human_signed"
        for item in (state.get("approvals") or [])
    )


def _extract_decision_step(steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    for step in reversed(steps):
        if step.get("kind") == "agent.decision":
            return step
    return None


def _extract_latest_approval(steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    for step in reversed(steps):
        if step.get("kind") == "agent.approval.response":
            return step
    return None



_REASON_KEYS = ("rationale", "reason", "reasons", "explanation", "why", "justification")
_BASIS_KEYS = (
    "basis", "policy", "policy_clause", "policy_reference", "rules", "rule",
    "data", "inputs", "evidence", "citations", "sources", "records",
)


def _first_text(content: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = content.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if value not in (None, "", [], {}):
            return _safe_excerpt(value, 800)
    return None


def _decision_detail(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Outcome, principal reasons, the data/rules relied on, and the model.

    Everything here comes from the sealed steps: the decision step when the
    agent recorded one, otherwise the tool call it acted through. A summary
    that omits the reason is not a decision record a person can be shown.
    """
    decision_step = _extract_decision_step(steps)
    decision = decision_step.get("content") if decision_step else {}
    decision = decision if isinstance(decision, dict) else {}

    outcome = (
        decision.get("decision")
        or decision.get("determination")
        or decision.get("outcome")
        or decision.get("verdict")
        or decision.get("result")
    )

    tool_name = None
    tool_args = None
    rationale = _first_text(decision, _REASON_KEYS)
    for step in reversed(steps):
        if step.get("kind") != "llm.response":
            continue
        content = step.get("content") if isinstance(step.get("content"), dict) else {}
        calls = content.get("tool_calls") or []
        if calls and isinstance(calls[0], dict):
            call = calls[0]
            tool_name = call.get("name")
            tool_args = call.get("arguments_parsed")
            if tool_args is None:
                tool_args = call.get("arguments")
            if not outcome:
                outcome = tool_name
            if rationale is None and isinstance(tool_args, dict):
                rationale = _first_text(tool_args, _REASON_KEYS)
        break

    basis: dict[str, Any] = {}
    for key in _BASIS_KEYS:
        value = decision.get(key)
        if value in (None, "", [], {}):
            continue
        # `basis={"policy": ...}` is a bag of facts, not a fact called "basis".
        if key == "basis" and isinstance(value, dict):
            for sub_key, sub_value in value.items():
                basis.setdefault(str(sub_key), sub_value)
        else:
            basis[key] = value
    if isinstance(tool_args, dict):
        for key in _BASIS_KEYS:
            value = tool_args.get(key)
            if value not in (None, "", [], {}) and key not in basis:
                basis[key] = value

    served_model = None
    requested_model = None
    for step in reversed(steps):
        kind = step.get("kind")
        content = step.get("content") if isinstance(step.get("content"), dict) else {}
        if kind == "llm.response":
            served_model = content.get("served_model") or content.get("model")
            requested_model = content.get("model")
            if served_model:
                break
        if kind == "llm.request" and requested_model is None:
            requested_model = content.get("model")
    if requested_model is None:
        requested_model = served_model

    return {
        "outcome": outcome,
        "output": decision.get("output"),
        "rationale": rationale,
        "basis": basis,
        "served_model": served_model,
        "requested_model": requested_model,
        "tool": tool_name,
        "tool_args": tool_args,
    }


def _approval_detail(
    epi_path: Path,
    steps: list[dict[str, Any]],
    before_action: dict[str, Any] | None = None,
    sealing_key: str | None = None,
) -> dict[str, Any]:
    """Who approved it, exactly as `epi verify` classifies it.

    A signature that exists but whose key is not pinned is still a signature:
    the summary says so and names the fingerprint to pin, instead of calling it
    "not a signed approval" while every other surface reports it signed.

    People sign in two places: on the finished file (an attached approval), or
    inside it, before the action. ``before_action`` is what `epi verify` found
    about the second. Without an attached approval, those signatures are named.
    """
    approval_step = _extract_latest_approval(steps)
    agent_reported = _describe_step(approval_step) if approval_step else None
    state = _human_approval_state(epi_path)
    approvals = [item for item in (state.get("approvals") or []) if isinstance(item, dict)]
    detail: dict[str, Any] = {
        "classification": None,
        "name": None,
        "fingerprint": None,
        "signed_at": None,
        "signed": False,
        "timestamp": None,
        "agent_reported": agent_reported,
    }
    if not approvals:
        from epi_cli.record_page import approval_in_the_file

        detail.update(approval_in_the_file(before_action or {}, steps, sealing_key))
        return detail
    latest = approvals[-1]
    classification = latest.get("classification")
    detail.update(
        {
            "classification": classification,
            "name": latest.get("approver_name"),
            "fingerprint": latest.get("key_fingerprint"),
            "signed_at": _format_ts(latest["signed_at"], seconds=True) if latest.get("signed_at") else None,
            "signed": classification in ("human_signed", "signed_unknown_key"),
            "timestamp": latest.get("timestamp"),
        }
    )
    return detail


def _approval_headline(detail: dict[str, Any]) -> str:
    if detail.get("headline"):
        return str(detail["headline"])
    classification = detail.get("classification")
    name = detail.get("name") or "an approver"
    if classification == "human_signed":
        return f"Signed approval by {name} (pinned)"
    if classification == "signed_unknown_key":
        return f"Signed approval by {name} (key not pinned by this verifier)"
    if classification == "invalid":
        return f"Approval signed by {name} does NOT verify"
    if classification:
        return f"Approval present, not verifiable ({classification})"
    return "No signed approval attached"


def _controls_not_checked(policy_eval: dict[str, Any]) -> object:
    """Count of rules that never applied to this run ('Not recorded' for
    evaluations sealed before not_checked existed)."""
    if not isinstance(policy_eval, dict) or not policy_eval:
        return "Not recorded"
    if policy_eval.get("controls_not_checked") is not None:
        return policy_eval["controls_not_checked"]
    results = policy_eval.get("results")
    if isinstance(results, list):
        return sum(
            1 for r in results
            if isinstance(r, dict) and r.get("status") == "not_checked"
        )
    return "Not recorded"


def _policy_basis_text(policy_eval: dict[str, Any]) -> str:
    """The rules the record shows were applied, when the decision has no `basis`."""
    if not isinstance(policy_eval, dict) or not policy_eval:
        return "Not recorded"
    policy_id = policy_eval.get("policy_id")
    results = policy_eval.get("results") if isinstance(policy_eval.get("results"), list) else []
    rules = [
        str(result.get("rule_id") or result.get("name") or "")
        for result in results
        if isinstance(result, dict)
    ]
    rules = [rule for rule in rules if rule]
    if not policy_id and not rules:
        return "Not recorded"
    text = f"policy={policy_id}" if policy_id else ""
    if rules:
        text += ("; " if text else "") + "rules=" + ", ".join(rules)
    return _safe_excerpt(text, 600)


def _flat_basis(value: Any, prefix: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(value, dict) and not prefix:
        for key, item in value.items():
            out.extend(_flat_basis(item, str(key)))
        return out
    if isinstance(value, (list, tuple)):
        rendered = ", ".join(
            str(item) if not isinstance(item, (dict, list)) else json.dumps(item, ensure_ascii=False, sort_keys=True)
            for item in value
        )
    elif isinstance(value, dict):
        rendered = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        rendered = str(value)
    out.append((prefix, rendered))
    return out


def _basis_text(basis: dict[str, Any]) -> str:
    """`policy=HO3-4.2; data=claim:CLM-1001, peril:water damage` - not a JSON blob."""
    if not basis:
        return "Not recorded"
    parts = [f"{key}={value}" for key, value in _flat_basis(basis) if key]
    return _safe_excerpt("; ".join(parts), 600)


def _archive_sha256(epi_path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(epi_path).read_bytes()).hexdigest()


def _model_line(detail: dict[str, Any]) -> str:
    served = detail.get("served_model")
    requested = detail.get("requested_model")
    if served and requested and str(served) != str(requested):
        return f"{served} (requested {requested})"
    return str(served or requested or "Not recorded")


def _derive_outcome(
    manifest,
    steps: list[dict[str, Any]],
    review_info: dict[str, Any] | None,
    *,
    human_signed: bool = False,
    signed: bool = False,
) -> tuple[str, str]:
    """A decision record leads with what the AI decided, not with the review.

    The review is a separate fact ("who approved it"), reported in its own
    section. Leading with it told a reader the outcome was "reviewer recorded"
    when the decision itself was, for example, "Denied".
    """
    decision = _decision_detail(steps)
    if decision.get("outcome"):
        state = "human-reviewed" if (human_signed or signed) else "system-recorded"
        return _decision_headline(str(decision["outcome"]), decision.get("output")), state

    latest_review = None
    if review_info and isinstance(review_info.get("reviews"), list) and review_info["reviews"]:
        latest_review = review_info["reviews"][-1]
    if isinstance(latest_review, dict):
        state = "human-reviewed" if human_signed else "review-recorded"
        return (
            _review_outcome_label(
                latest_review.get("outcome"), human_signed=human_signed, signed=signed
            ),
            state,
        )

    if getattr(manifest, "analysis_status", None) == "error":
        return "Analysis failed - inspect appendix", "analysis-error"

    return "Decision record captured", "captured"


def _tone_for_outcome(outcome_state: str, outcome: str | None = None) -> str:
    raw = str(outcome or "").strip().lower()
    if raw in ("denied", "deny", "rejected", "reject", "declined", "decline", "fail", "failed"):
        return "tone-rejected"
    if raw in ("approved", "approve", "accepted", "accept", "pass", "passed"):
        return "tone-approved"
    if outcome_state == "human-reviewed":
        return "tone-approved"
    if outcome_state == "analysis-error":
        return "tone-warning"
    return "tone-neutral"


def _rule_type_label(value: str | None) -> str:
    mapping = {
        "constraint_guard": "Amount limit rule",
        "sequence_guard": "Required step rule",
        "threshold_guard": "High-value approval rule",
        "prohibition_guard": "PII-safe output rule",
        "approval_guard": "Human approval rule",
        "tool_permission_guard": "Allowed-tools rule",
    }
    return mapping.get(str(value or "").strip(), _titleize(value))


def _render_value(value: Any) -> str:
    if value is None or value == "":
        return "Not recorded"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return f"{value}"
    return str(value)


def _analysis_headline(analysis: dict[str, Any]) -> str:
    summary = analysis.get("summary")
    if isinstance(summary, dict):
        return str(summary.get("headline") or summary.get("primary_category") or "Not recorded")
    if isinstance(summary, str) and summary.strip():
        return summary
    return "Not recorded"


def _safe_excerpt(value: Any, limit: int = 200) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _describe_step(step: dict[str, Any]) -> str:
    kind = str(step.get("kind") or "")
    content = step.get("content") if isinstance(step.get("content"), dict) else {}
    tool_name = content.get("tool") or content.get("name") or content.get("action")

    if kind == "tool.call":
        phrases = {
            "load_claim": "Claim file loaded for review.",
            "run_fraud_check": "Fraud check started.",
            "check_coverage": "Coverage review started.",
            "record_denial_reason": "Denial reason was documented.",
            "issue_denial_notice": "Denial notice was prepared.",
        }
        if isinstance(tool_name, str) and tool_name in phrases:
            return phrases[tool_name]
        return f"Business check started: {_titleize(str(tool_name or 'tool call'))}."

    if kind == "tool.response":
        status = content.get("status") or "recorded"
        phrases = {
            "load_claim": "Claim details were loaded successfully.",
            "run_fraud_check": "Fraud check completed.",
            "check_coverage": "Coverage check completed.",
            "record_denial_reason": "Denial reason was saved to the case.",
            "issue_denial_notice": "Denial notice was issued.",
        }
        if isinstance(tool_name, str) and tool_name in phrases:
            return phrases[tool_name]
        return f"Business check result: {_titleize(str(status))}."

    if kind == "llm.request":
        return "AI was consulted for a recommendation."

    if kind == "llm.response":
        choices = content.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message") if isinstance(choices[0], dict) else {}
            return _safe_excerpt(message.get("content") or "AI recommendation recorded.")
        return "AI recommendation recorded."

    if kind == "agent.approval.request":
        return f"Human approval requested for {_titleize(content.get('action') or 'the next step')}."

    if kind == "agent.approval.response":
        reviewer = content.get("reviewer") or "Reviewer"
        status = "approved" if content.get("approved") else "did not approve"
        return (
            f"Agent-reported: {reviewer} {status}: "
            f"{_titleize(content.get('action') or 'the requested action')} — "
            "not signed by a person."
        )

    if kind == "agent.decision":
        return f"Final decision recorded: {_decision_headline(content.get('decision') or content.get('action'), content.get('output'))}."

    if kind.endswith(".end"):
        return "Workflow completed."

    return _titleize(kind.replace(".", " ")) if kind else "The file does not say what this step was."


def _material_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    preferred = {
        "tool.call",
        "tool.response",
        "llm.request",
        "llm.response",
        "agent.approval.request",
        "agent.approval.response",
        "agent.decision",
        "agent.run.end",
    }
    selected = [step for step in steps if step.get("kind") in preferred]
    if not selected:
        selected = steps[:8]
    return selected[:10]


def _build_text_summary(
    epi_path: Path,
    manifest,
    integrity_ok: bool,
    signature_valid: bool | None,
    signer_name: str | None,
    steps: list[dict[str, Any]],
    context: dict[str, Any],
    before_action: dict[str, Any] | None = None,
) -> str:
    from epi_cli.record_page import approval_outcome

    analysis = context.get("analysis") or {}
    policy_eval = context.get("policy_evaluation") or {}
    review_info = context.get("review") or {}
    human_signed = _has_human_signed_approval(epi_path)
    sealing_key = getattr(manifest, "public_key", None)
    approval = _approval_detail(epi_path, steps, before_action, sealing_key)
    outcome, state = _derive_outcome(
        manifest, steps, review_info, human_signed=human_signed, signed=bool(approval.get("signed"))
    )

    latest_review = review_info.get("reviews")[-1] if isinstance(review_info.get("reviews"), list) and review_info["reviews"] else {}
    decision = _decision_detail(steps)
    only_approval = approval_outcome(before_action or {}, steps, sealing_key) if state == "captured" else None
    if only_approval:
        outcome = only_approval["title"]
        decision["rationale"] = decision.get("rationale") or only_approval["reason"]
    timeline = _material_steps(steps)

    if signature_valid is True:
        signature_line = f"Verified signature ({signer_name or 'unknown signer'})"
    elif signature_valid is False:
        signature_line = "Invalid signature"
    else:
        signature_line = "Unsigned record"

    integrity_line = "Record has not been modified" if integrity_ok else "Integrity check failed"

    lines = [
        "EPI DECISION RECORD",
        "=" * 19,
        f"File: {epi_path.name}",
        f"Outcome: {outcome}",
        f"Workflow: {manifest.workflow_id}",
        f"Created: {_format_ts(manifest.created_at.isoformat() if manifest.created_at else None)}",
        "",
        "CASE OVERVIEW",
        "-" * 13,
        f"Goal: {manifest.goal or 'Not recorded'}",
        f"Notes: {manifest.notes or 'Not recorded'}",
        f"Analysis status: {getattr(manifest, 'analysis_status', None) or 'Not recorded'}",
        f"Analysis error: {getattr(manifest, 'analysis_error', None) or 'None'}",
        f"Analysis summary: {_analysis_headline(analysis)}",
        "",
        "DECISION AND REASONS",
        "-" * 21,
        f"Outcome: {outcome}",
        f"Principal reasons: {decision.get('rationale') or 'Not recorded'}",
        f"Data and rules relied on: {_basis_text(decision.get('basis') or {}) if decision.get('basis') else _policy_basis_text(policy_eval)}",
        f"Model: {_model_line(decision)}",
    ]
    if decision.get("tool"):
        lines.append(f"Decision action: {decision.get('tool')}({_safe_excerpt(decision.get('tool_args'), 300)})")
    lines += [
        "",
        "POLICY COMPLIANCE",
        "-" * 17,
        f"Policy ID: {policy_eval.get('policy_id') or 'No embedded policy evaluation'}",
        f"Controls evaluated: {policy_eval.get('controls_evaluated', 'Not recorded')}",
        f"Controls failed: {policy_eval.get('controls_failed', 'Not recorded')}",
        f"Controls not checked: {_controls_not_checked(policy_eval)}",
        "",
        "KEY DECISION STEPS",
        "-" * 18,
    ]

    for step in timeline:
        lines.append(f"[{_format_ts_short(step.get('timestamp'))}] {_describe_step(step)}")

    lines += [
        "",
        "HUMAN REVIEW / APPROVAL",
        "-" * 23,
        f"Human approval: {_approval_headline(approval)}",
        f"Approver: {approval.get('name') or 'Not recorded'}",
        f"Approver key fingerprint: {approval.get('fingerprint') or 'Not recorded'}",
        f"Signed at: {approval.get('signed_at') or 'Not recorded'}",
    ]
    stamp = approval.get("timestamp") or {}
    if stamp:
        files_line = (
            f"Independent time: {stamp.get('status')} "
            f"{(stamp.get('gen_time') or '')} {(stamp.get('tsa_url') or '')}"
        ).strip()
        lines.append(files_line)
    lines += [
        f"Agent-reported step: {approval.get('agent_reported') or 'None'}",
        f"Review outcome: {_review_outcome_label(latest_review.get('outcome'), human_signed=human_signed, signed=approval.get('signed', False)) if latest_review else 'No final review record attached'}",
        f"Reviewer: {latest_review.get('reviewer') or review_info.get('reviewed_by') or 'Not recorded'}",
        f"Review notes: {latest_review.get('notes') or 'Not recorded'}",
        "",
        "CRYPTOGRAPHIC PROOF",
        "-" * 19,
        f"Integrity: {integrity_line}",
        f"Signature: {signature_line}",
        f"Archive SHA-256: {_archive_sha256(epi_path)}",
        f"Verify locally: epi verify {epi_path.name}{' --require-human-approval' if approval.get('classification') else ''}",
        "Verify in browser: https://epilabs.org/verify",
        HONEST_LIMIT,
        "",
        "APPENDIX",
        "-" * 8,
        f"Files sealed in manifest: {len(manifest.file_manifest)}",
        f"Artifact review required: {policy_eval.get('artifact_review_required', 'Not recorded')}",
    ]
    return "\n".join(lines)


def _build_html_summary(
    epi_path: Path,
    manifest,
    integrity_ok: bool,
    signature_valid: bool | None,
    signer_name: str | None,
    steps: list[dict[str, Any]],
    context: dict[str, Any],
    banner: list[str] | None = None,
    before_action: dict[str, Any] | None = None,
    witness_log: str | None = None,
    signer_pinned: bool = False,
) -> str:
    from epi_cli.record_page import build_record_page

    return build_record_page(
        epi_path=epi_path,
        manifest=manifest,
        integrity_ok=integrity_ok,
        signature_valid=signature_valid,
        signer_name=signer_name,
        steps=steps,
        context=context,
        banner=banner,
        before_action=before_action,
        witness_log=witness_log,
        signer_pinned=signer_pinned,
    )


def _before_action(epi_path: Path, manifest, witness_log: Path | None) -> dict[str, Any]:
    """What `epi verify` finds about approvals signed before the action."""
    try:
        from epi_cli.verify import _check_pre_action_approval

        return _check_pre_action_approval(epi_path, manifest, witness_log)
    except Exception:
        return {}


def _signer_trust(manifest) -> tuple[str | None, bool, bool, bool, str]:
    """(fingerprint, trusted, revoked, local_self_match, source) for the signer.

    Uses the same local trust registry `epi verify` uses, offline only: a
    summary must never contact the network to decide whether to trust a key.
    """
    public_key = getattr(manifest, "public_key", None)
    if not public_key:
        return None, False, False, False, "none"
    try:
        from epi_core.keys import key_fingerprint
        from epi_core.trust import TrustRegistry, _match_local_signing_key_name

        fingerprint = key_fingerprint(str(public_key), grouped=False)
    except Exception:
        fingerprint = None
    try:
        registry = TrustRegistry()
        registry.offline = True
        trusted, _name, _detail, source = registry.verify_key_trust_with_source(
            str(public_key), governance=getattr(manifest, "governance", None)
        )
        revoked = source == "revoked"
        local_self = False
        if not trusted and not revoked:
            try:
                local_self = _match_local_signing_key_name(str(public_key)) is not None
            except Exception:
                local_self = False
        return fingerprint, bool(trusted), revoked, local_self, source
    except Exception:
        return fingerprint, False, False, False, "none"


def _invalidity_banner(
    integrity_ok: bool,
    signature_valid: bool | None,
    fingerprint: str | None,
    pinned: bool,
    revoked: bool,
    local_self: bool,
    source: str = "none",
) -> list[str]:
    """Lines that must appear before any outcome. Empty for a clean file."""
    lines: list[str] = []
    if not integrity_ok:
        lines.append(
            "INVALID — DO NOT RELY ON THIS: the file was changed after it was "
            "sealed (integrity check failed)."
        )
    if signature_valid is False:
        lines.append(
            "INVALID — DO NOT RELY ON THIS: the seal does not match the file "
            "(signature invalid)."
        )
    if signature_valid is None:
        lines.append(
            "UNSIGNED — authorship is not established. Anyone could have "
            "produced this file."
        )
    if signature_valid is True and pinned and source == "did_web":
        lines.append(
            "Signer identity is self-asserted (did:web), not a pin you chose: "
            f"{fingerprint or 'unknown'}. Confirm with the sender before relying "
            "on it."
        )
    if signature_valid is True and not pinned:
        if revoked:
            lines.append(
                f"Signer key is REVOKED: {fingerprint or 'unknown'}. Do not rely "
                "on this record."
            )
        elif local_self:
            lines.append(
                "Signer is a key on this computer, not a verified sender pin: "
                f"{fingerprint or 'unknown'}. Confirm with the sender before "
                "relying on it."
            )
        else:
            lines.append(
                f"Signer not verified: {fingerprint or 'unknown'}. Confirm with "
                "the sender before relying on it."
            )
    return lines


def _export_decision_record(
    epi_file: str,
    out: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    text: bool = False,
    allow_invalid: bool = False,
    witness_log: Optional[Path] = None,
) -> None:
    """Shared implementation for flat and legacy `summary` invocation forms."""
    try:
        epi_path = _resolve_epi_file(epi_file)
    except FileNotFoundError:
        console.print(f"[red][FAIL][/red] File not found: {epi_file}")
        raise typer.Exit(1)

    out = _resolve_option_value(out)
    output_dir = _resolve_option_value(output_dir)
    text = bool(_resolve_option_value(text, False))
    allow_invalid = bool(_resolve_option_value(allow_invalid, False))
    witness_log = _resolve_option_value(witness_log)
    if witness_log is not None and not Path(witness_log).is_file():
        console.print(f"[red][FAIL][/red] Witness log not found: {witness_log}")
        raise typer.Exit(1)

    try:
        manifest = EPIContainer.read_manifest(epi_path)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not read manifest: {exc}")
        raise typer.Exit(1)

    try:
        integrity_ok, _ = EPIContainer.verify_integrity(epi_path)
        steps = _read_steps(epi_path)
        context = _read_artifact_context(epi_path)
    except Exception as exc:
        # A damaged zip has nothing to summarize, not even with --allow-invalid.
        console.print(f"[red][FAIL][/red] This file is damaged and cannot be read: {exc}")
        raise typer.Exit(1)
    signature_valid, signer_name, _ = verify_embedded_manifest_signature(manifest)
    fingerprint, pinned, revoked, local_self, trust_source = _signer_trust(manifest)

    # A Decision Record is the document a reviewer forwards. It must not lead
    # with "Outcome: Approved" for a file whose contents were changed after
    # sealing, or whose signature is invalid. Refuse by default and require an
    # explicit override; when overridden, the warning is the first thing read.
    invalid = (not integrity_ok) or (signature_valid is False)
    if invalid and not allow_invalid:
        console.print(
            "[bold red][FAIL] Not producing a decision summary:[/bold red] this "
            "file was changed after it was sealed or its signature is invalid."
        )
        console.print(
            f'[red]  Check it first: epi verify "{epi_path}"[/red]'
        )
        console.print(
            "[dim]  To generate an explicitly marked, non-authoritative copy, "
            "re-run with --allow-invalid.[/dim]"
        )
        raise typer.Exit(1)

    banner = _invalidity_banner(
        integrity_ok,
        signature_valid,
        fingerprint,
        pinned,
        revoked,
        local_self,
        trust_source,
    )

    if text:
        body = _build_text_summary(
            epi_path,
            manifest,
            integrity_ok,
            signature_valid,
            signer_name,
            steps,
            context,
            _before_action(epi_path, manifest, witness_log),
        )
        if banner:
            body = "\n".join(banner + ["", body])
        console.print(body)
        return

    default_output = epi_path.parent / f"{epi_path.stem}_summary.html"
    if out is not None and output_dir is not None:
        console.print("[red][FAIL][/red] Use either --out or --output-dir, not both.")
        raise typer.Exit(1)

    if output_dir is not None:
        if output_dir.suffix.lower() == ".html":
            out = output_dir
        else:
            output_dir.mkdir(parents=True, exist_ok=True)
            out = output_dir / default_output.name
    elif out is None:
        out = default_output
    elif out.exists() and out.is_dir():
        out = out / default_output.name

    html_content = _build_html_summary(
        epi_path,
        manifest,
        integrity_ok,
        signature_valid,
        signer_name,
        steps,
        context,
        banner=banner,
        before_action=_before_action(epi_path, manifest, witness_log),
        witness_log=str(witness_log) if witness_log else None,
        signer_pinned=pinned and trust_source != "did_web",
    )
    out.write_text(html_content, encoding="utf-8")
    console.print(f"[green][OK][/green] Decision Record written: {out}")


def export_summary_command(
    target: str = typer.Argument(
        ...,
        help="Path to .epi file, or the legacy keyword 'summary' followed by the file path.",
    ),
    maybe_file: Optional[str] = typer.Argument(
        None,
        help="Legacy second argument: .epi path when the first argument is 'summary'.",
    ),
    out: Optional[Path] = typer.Option(
        None,
        "--out",
        "-o",
        help="Output .html file (default: <name>_summary.html alongside the .epi file).",
    ),
    output_dir: Optional[Path] = typer.Option(
        None,
        "--output-dir",
        help="Directory to write <name>_summary.html into. If you pass an .html path, it will be used as-is.",
    ),
    text: bool = typer.Option(False, "--text", help="Print plain text to stdout instead of writing HTML."),
    allow_invalid: bool = typer.Option(
        False,
        "--allow-invalid",
        help=(
            "Produce a summary even when the file was changed after sealing or "
            "its signature is invalid. The output is marked INVALID on its first "
            "lines and is not authoritative."
        ),
    ),
    witness_log: Optional[Path] = typer.Option(
        None,
        "--witness-log",
        help=(
            "Your own witness log (received.jsonl). The page then says whether it "
            "confirms that the approval came before the action."
        ),
    ),
):
    """Export a Decision Record for a .epi artifact.

    Preferred:
      epi export-summary case.epi
      epi export-summary case.epi --text
      epi export-summary case.epi -o report.html
      epi export-summary case.epi --witness-log received.jsonl

    Legacy (still works):
      epi export-summary summary case.epi
    """
    # When invoked as a Python function (tests/library), Typer ParameterInfo
    # defaults can leak in; normalize them to real values.
    maybe_file = _resolve_option_value(maybe_file, None)
    out = _resolve_option_value(out, None)
    output_dir = _resolve_option_value(output_dir, None)
    text = bool(_resolve_option_value(text, False))
    allow_invalid = bool(_resolve_option_value(allow_invalid, False))

    if target == "summary":
        if not maybe_file:
            console.print(
                "[red][FAIL][/red] Missing .epi file. Use: [cyan]epi export-summary case.epi[/cyan]"
            )
            raise typer.Exit(2)
        epi_file = maybe_file
    else:
        if maybe_file is not None:
            console.print(
                "[red][FAIL][/red] Unexpected extra argument. Use: "
                "[cyan]epi export-summary case.epi[/cyan]"
            )
            raise typer.Exit(2)
        epi_file = target

    _export_decision_record(
        epi_file,
        out=out,
        output_dir=output_dir,
        text=text,
        allow_invalid=allow_invalid,
        witness_log=_resolve_option_value(witness_log, None),
    )


# Back-compat name used by a few tests/imports.
summary = export_summary_command

# Nested app kept for any code that still imports `app` from this module.
app = typer.Typer(
    help="Export a human-readable HTML or text Decision Record for a .epi case file.",
    invoke_without_command=True,
)
app.command(name="summary")(export_summary_command)
