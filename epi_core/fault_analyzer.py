"""
EPI Fault Intelligence — heuristic + policy-grounded fault analyzer.

Reads steps.jsonl content, checks it against an optional EPIPolicy,
and produces a structured analysis.json result.

Design principles:
  - Conservative: better to miss a fault than to false-positive.
  - Deterministic: no LLM calls. Plain-English summaries are template-based.
  - Additive: never modifies steps.jsonl. Analysis is a separate sealed artifact.
  - Graceful: any exception inside a detection pass is caught; analysis completes.

Detection passes (executed in order, each individually guarded):

  Heuristic (always):
    Pass 1  Error Continuation       — tool returned error, agent continued as if it succeeded.
    Pass 2  Constraint Violation     — budget observed at step M exceeded by a commitment at step N.
    Pass 6  Agent Approval Gap       — action executed while approval was pending, rejected,
                                       or self-reported instead of gateway-verified.
    Pass 8  Context Drop             — key entity identifier vanishes from the final third.
    Pass 10 Time-Gap Tamper          — manifest created_at far from SCITT registered_at.

  Policy-grounded (only when epi_policy.json is loaded):
    Pass 3  Sequence Violation       — action B occurred before required action A.
    Pass 4  Threshold Violation      — value exceeded policy threshold without required action.
    Pass 5  Prohibition Violation    — prohibited pattern appeared in output.
    Pass 7  Approval Guard Violation — named action executed without required explicit approval.
    Pass 9  Tool Permission Guard    — disallowed tool used in execution.

  Telemetry completeness (always):
    Pass 11  Instrumentation Coverage Gap — manifest claims agent activity, zero steps recorded.
    Pass 11b Orphaned Tool Call           — tool.call with no matching tool.response.
    Pass 11c Unmatched LLM Request        — more llm.request than llm.response steps.
    Pass 11d Anomalous Time Gap           — a step gap far above the run's median.

After all passes, flags are deduplicated (same step + same rule keeps highest severity),
then ranked (policy violations first, then by severity, then by step index).
"""

import difflib
import json
import re
from datetime import datetime, timezone
from typing import Optional

from epi_core.jsonl import iter_jsonl_lines
from epi_core.policy import EPIPolicy
from epi_core.safe_regex import MAX_PATTERN_INPUT, PatternTimeout, compile_user_pattern
from epi_core.safe_regex import search as _regex_search


# ── Constants ─────────────────────────────────────────────────────────────────

# 1.1.0: Pass 1 no longer scans LLM prompts/completions for the word "error",
# and Pass 2 only compares a commitment against a budget of the same unit.
ANALYZER_VERSION = "1.1.0"

DISCLAIMER = (
    "The raw execution record in steps.jsonl is the ground truth. Policy violations "
    "are deterministic rule matches. Heuristic observations are pattern-based and "
    "should be reviewed by a human."
)

_CONSTRAINT_KEYWORDS = {
    "balance", "available", "available_funds", "limit", "maximum", "max",
    "quota", "threshold", "remaining", "cap", "ceiling", "max_amount",
    "allowed", "authorized", "credit_limit", "account_limit",
}

_COMMITMENT_KEYWORDS = {
    "approve", "approved", "process", "processed", "execute", "executed",
    "authorize", "authorized", "confirm", "confirmed", "commit",
    "complete", "finalize", "submit", "issue", "disburse", "charge",
    "transfer", "transact",
}

_DECISIVE_ACTION_KEYWORDS = _COMMITMENT_KEYWORDS | {
    "deny", "denied", "decline", "declined", "reject", "rejected",
}

_ERROR_INDICATORS = {
    "error", "exception", "failed", "failure", "timeout", "refused",
    "denied", "unauthorized", "forbidden", "not found", "invalid",
    "traceback", "stack trace",
}

_ERROR_KEYS = {"error", "exception", "traceback", "err", "error_message", "error_code"}

_ID_KEY_PATTERNS = re.compile(
    r"(account|customer|user|transaction|order|request|session|ref|reference|"
    r"invoice|ticket|case|id|identifier|uuid|token)$",
    re.IGNORECASE,
)

_ID_VALUE_PATTERNS = re.compile(
    r"^[A-Z]{2,6}-\d{3,}$|"                           # ACC-123, TXN-9876
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$|"  # UUID
    r"^(?=.*\d)[A-Z0-9]{6,20}$",                       # TX789, CUST001 (must contain a digit)
    re.IGNORECASE,
)

_ENTITY_ID_EXEMPT_KEYS = {
    # epi-operation/v1 pairing metadata (correlation.operation_id/group_id):
    # per-step identity tokens, never domain entities — without this,
    # identity-recorded runs false-positive CONTEXT_DROP on every pair.
    "operation_id",
    "group_id",
    "external_id",
    "policy_number",
    "policy_clause",
    "policy_ref",
    "protocol_id",
    "playbook_version",
    "playbook_id",
    "role_id",
    "constraint",
    "disclaimer",
    "policy_version",
    "eeoc_ref",
    "bsa_ref",
}

# ── Pass 1: which free text can carry an error ────────────────────────────────
# Only machine output is scanned for the words "error"/"failed"/"traceback".
# `llm.request`, `llm.response` and `agent.message` are excluded: a user prompt
# such as "how do I fix this error?" is not a failed tool call, and scanning the
# whole step JSON turned ordinary prompts into MEDIUM error-continuation faults.
_FREE_TEXT_ERROR_SCAN_PREFIXES = (
    "tool.",
    "shell.",
    "python.",
    "file.",
    "http.",
    "validation.",
)

# `{"error": null}` and `{"error": ""}` are how SDKs report success.
_NO_ERROR_VALUES = frozenset({"", "none", "null", "n/a", "na", "ok", "success", "no error"})

# Zero-valued error bookkeeping (`"errors": 0`, `"error_count": false`) is not
# an error signal, but the word "error" would still match a raw substring scan.
_ZERO_ERROR_FIELD_RE = re.compile(
    r'"[^"]*error[^"]*"\s*:\s*(?:0|false|null|""|\[\]|\{\})',
    re.IGNORECASE,
)

_NEGATED_ERROR_PHRASES = (
    "0 errors",
    "0 error",
    "0 failed",
    "no errors",
    "no error",
    "error-free",
    "error free",
)

# ── Pass 2: which numbers can bound a commitment ──────────────────────────────
# `_CONSTRAINT_KEYWORDS` is a deliberately broad *candidate* filter (any key
# containing "max", "limit", "allowed", ...). That breadth also matches model
# configuration and telemetry, so a value is only admitted to the constraint
# register when it passes the filters below and measures the same unit as the
# committed amount. Before this split, an `llm.request` carrying
# `max_tokens: 100` was compared against `amount: 250` and reported as a
# constraint violation.
_NON_BUDGET_CONSTRAINT_LEAVES = frozenset({
    "allowed_tools", "allowed_models", "allowed_roles", "allowed_origins",
    "max_tokens", "max_completion_tokens", "max_output_tokens",
    "max_input_tokens", "max_context_tokens",
    "max_retries", "max_retry", "max_attempts", "max_steps",
    "max_iterations", "max_depth", "max_workers", "max_concurrency",
    "max_batch_size", "max_results", "max_rows", "max_chars", "max_length",
    "max_size", "max_bytes",
    "timeout", "timeout_seconds", "retries", "attempts",
    "temperature", "top_p", "top_k", "seed",
})

# Same idea for prefixed leaves: `max_request_tokens`, `request_timeout_ms`, ...
_NON_BUDGET_LEAF_SUFFIXES = (
    "_tokens", "_retries", "_retry", "_attempts", "_timeout",
    "_seconds", "_millis", "_ms", "_nanos",
)

_MONETARY_LEAF_TERMS = frozenset({
    "amount", "value", "total", "sum", "price", "cost", "balance",
    "funds", "available", "available_funds", "remaining", "limit",
    "credit", "credit_limit", "account_limit", "debit", "payment",
    "refund", "charge", "transfer", "fee", "budget", "spend", "spent",
    "salary", "wage", "invoice", "deposit", "withdrawal", "allowance",
    "cap", "ceiling", "maximum", "max_amount", "quota",
})

_COUNT_LEAF_TERMS = frozenset({
    "retries", "retry", "attempts", "tokens", "count", "steps",
    "iterations", "depth", "chars", "length", "size", "rows", "items",
    "workers", "calls", "batch_size", "concurrency",
    # Permission/quota counters: a bare `allowed: 3` is a quantity, not money.
    "allowed", "authorized", "permitted",
})

# Steps that can carry an externally observed budget. An LLM *request* carries
# model configuration and an LLM *response* carries prose ("within 30 days");
# neither is a spendable balance.
_CONSTRAINT_SOURCE_PREFIXES = (
    "tool.",
    "shell.",
    "python.",
    "file.",
    "http.",
    "validation.",
    "policy.check",
    "agent.memory.read",
)


# ── Data classes ───────────────────────────────────────────────────────────────

_FAULT_CATEGORY_MAP = {
    "POLICY_VIOLATION": "policy_violation",
    "HEURISTIC_OBSERVATION": "heuristic_observation",
}

_REVIEW_REQUIRED_SEVERITIES = {"critical", "high"}


class FaultFlag:
    __slots__ = (
        "step_index",
        "step_number",
        "fault_type",
        "severity",
        "rule_id",
        "rule_name",
        "plain_english",
        "fault_chain",
        "category",
        "why_it_matters",
        "review_required",
        "policy_type",
        "policy_mode",
        "policy_applies_at",
        "evidence",
        "remediation",
        "raw",
    )

    def __init__(self, step_index, fault_type, severity, plain_english,
                 rule_id=None, rule_name=None, fault_chain=None,
                 category=None, why_it_matters=None, review_required=None,
                 policy_type=None, policy_mode=None, policy_applies_at=None,
                 evidence=None, remediation=None):
        self.step_index = step_index
        self.step_number = step_index + 1
        self.fault_type = fault_type
        self.severity = severity
        self.plain_english = plain_english
        self.rule_id = rule_id
        self.rule_name = rule_name
        self.fault_chain = fault_chain or []
        self.category = category or _FAULT_CATEGORY_MAP.get(fault_type, "execution_risk")
        self.why_it_matters = why_it_matters or self._default_why_it_matters()
        self.review_required = (
            review_required if review_required is not None
            else (self.fault_type == "POLICY_VIOLATION" or self.severity in _REVIEW_REQUIRED_SEVERITIES)
        )
        self.policy_type = policy_type
        self.policy_mode = policy_mode
        self.policy_applies_at = policy_applies_at
        self.evidence = evidence or {}
        self.remediation = remediation or self._default_remediation()
        self.raw = {}

    def _default_remediation(self) -> str:
        if self.fault_type == "POLICY_VIOLATION":
            return "Investigate the agent's logic for skipping this required control or violating this prohibition."
        if self.severity == "critical":
            return "Immediate human intervention required. Verify if the execution can be rolled back or corrected."
        return "Inspect the trace for reasoning degradation and consider updating agent prompts."

    def _default_why_it_matters(self) -> str:
        if self.fault_type == "POLICY_VIOLATION":
            return "This run broke an explicit policy rule and should be reviewed before the outcome is trusted."
        if self.severity in {"critical", "high"}:
            return "This pattern suggests a potentially unsafe or non-compliant outcome and should be reviewed by a human."
        return "This pattern may indicate degraded reasoning or missing context and should be inspected if the run matters."

    def to_dict(self):
        d = {
            "step_index": self.step_index,
            "step_number": self.step_number,
            "fault_type": self.fault_type,
            "category": self.category,
            "severity": self.severity,
            "plain_english": self.plain_english,
            "why_it_matters": self.why_it_matters,
            "review_required": self.review_required,
            "fault_chain": self.fault_chain,
        }
        if self.rule_id:
            d["rule_id"] = self.rule_id
        if self.rule_name:
            d["rule_name"] = self.rule_name
        if self.policy_type:
            d["policy_type"] = self.policy_type
        if self.policy_mode:
            d["policy_mode"] = self.policy_mode
        if self.policy_applies_at:
            d["policy_applies_at"] = self.policy_applies_at
        if self.evidence:
            d["evidence"] = self.evidence
        if self.remediation:
            d["remediation"] = self.remediation
        return d


NOTE_SEVERITIES = ("info", "low")


def flag_is_fault(flag) -> bool:
    """A finding is a fault unless its severity is ``info`` or ``low``.

    Low/info findings (for example P11b, an orphaned tool call) are *notes*:
    recorded and shown, but not a fault. Every surface (seal summary,
    ``analysis.json``, ``epi analyze``, ``epi review``, the viewers) uses this
    one rule so they cannot disagree (issue #157).
    """
    if flag is None:
        return False
    sev = flag.get("severity") if isinstance(flag, dict) else getattr(flag, "severity", None)
    return str(sev or "").lower() not in NOTE_SEVERITIES


def analysis_has_fault(analysis) -> bool:
    """True when an ``analysis.json`` dict reports a real (medium+) fault."""
    if not isinstance(analysis, dict):
        return False
    if analysis.get("fault_detected") is True:
        return True
    return flag_is_fault(analysis.get("primary_fault")) if analysis.get("primary_fault") else False


class AnalysisResult:
    def __init__(self, policy: Optional[EPIPolicy], steps: list[dict]):
        self.policy = policy
        self.steps = steps
        self.primary_fault: Optional[FaultFlag] = None
        self.secondary_flags: list[FaultFlag] = []
        # rule_id -> 0-based step index of the first pattern timeout (QA-010).
        self.pattern_timeouts: dict[str, int] = {}
        # A crashed detector must not read as 'no fault' (silent swallow).
        self.detector_errors: list[dict] = []
        self.analyzer_version = ANALYZER_VERSION
        self.timestamp = datetime.now(timezone.utc).isoformat()

    @property
    def fault_detected(self) -> bool:
        return self.primary_fault is not None and flag_is_fault(self.primary_fault)

    @property
    def mode(self) -> str:
        return "policy_grounded" if self.policy else "heuristic_only"

    @property
    def confidence(self) -> str:
        if not self.fault_detected:
            return "high"
        # Confidence is high when we have a policy rule match with a clear chain
        if self.primary_fault and self.primary_fault.rule_id and len(self.primary_fault.fault_chain) >= 2:
            return "high"
        if self.primary_fault and len(self.primary_fault.fault_chain) >= 1:
            return "medium"
        return "low"

    def _build_verdict(self) -> str:
        """Build a single human-readable judgment sentence for the run."""
        if not self.primary_fault:
            unchecked = self._not_checked_count()
            if unchecked:
                return (
                    f"No fault detected — but {unchecked} policy rule(s) were not checked "
                    "against this run, so this is not a compliance pass."
                )
            return "No fault detected — execution appears compliant."
        f = self.primary_fault
        if not flag_is_fault(f):
            return f"No fault detected — 1 {f.severity}-severity note: {f.plain_english}"
        icon = "\u274c" if f.fault_type == "POLICY_VIOLATION" else "\u26a0\ufe0f"
        status = "FAILED" if f.fault_type == "POLICY_VIOLATION" else "WARNING"
        if f.rule_id:
            rule_part = f" ({f.rule_name})" if f.rule_name else ""
            return (
                f"{icon} {status} \u2014 "
                f"Rule {f.rule_id}{rule_part} triggered at step {f.step_number}. "
                f"{f.plain_english}"
            )
        return f"{icon} {status} \u2014 {f.plain_english}"

    def _build_verdict_short(self) -> str:
        """Build a short (\u22648 word) verdict label for UI badges."""
        if not self.primary_fault:
            unchecked = self._not_checked_count()
            if unchecked:
                return f"\u26a0\ufe0f No fault \u2014 {unchecked} rule(s) not checked"
            return "\u2705 No fault detected"
        f = self.primary_fault
        if not flag_is_fault(f):
            return "\u2705 No fault (1 note)"
        icon = "\u274c" if f.fault_type == "POLICY_VIOLATION" else "\u26a0\ufe0f"
        label = f.rule_name or f.fault_type.replace("_", " ").title()
        return f"{icon} {label} at step {f.step_number}"

    def to_dict(self) -> dict:
        total = len(self.steps)
        full_data = sum(
            1 for s in self.steps
            if s.get("content") and isinstance(s["content"], dict) and len(s["content"]) > 0
        )

        d = {
            "analyzer_version": self.analyzer_version,
            "analysis_timestamp": self.timestamp,
            "policy_used": self.policy is not None,
            "policy_format_version": self.policy.policy_format_version if self.policy else None,
            "policy_id": self.policy.policy_id if self.policy else None,
            "policy_version": self.policy.policy_version if self.policy else None,
            "policy_scope": self.policy.scope.model_dump(exclude_none=True) if self.policy and self.policy.scope else None,
            "mode": self.mode,
            "fault_taxonomy_version": "1.0",
            "coverage": {
                "status": "complete",
                "steps_recorded": total,
                "steps_with_full_data": full_data,
                "coverage_percentage": round(full_data / total * 100) if total else 0,
            },
            "fault_detected": self.fault_detected,
            "controls_not_checked": self._not_checked_count() if self.policy else 0,
            "detector_errors": list(self.detector_errors),
            "detectors_failed": len(self.detector_errors),
            "confidence": self.confidence,
            "verdict": self._build_verdict(),
            "verdict_short": self._build_verdict_short(),
            "review_required": bool(
                (self.primary_fault and self.primary_fault.review_required)
                or any(flag.review_required for flag in self.secondary_flags)
            ),
            "primary_fault": self.primary_fault.to_dict() if self.primary_fault else None,
            "secondary_flags": [f.to_dict() for f in self.secondary_flags],
            "summary": {
                "headline": self._headline(),
                "primary_category": self.primary_fault.category if self.primary_fault else None,
                "primary_step": self.primary_fault.step_number if self.primary_fault else None,
                "secondary_count": len(self.secondary_flags),
            },
            "human_review": {
                "status": "pending",
                "reviewed_by": None,
                "reviewed_at": None,
                "outcome": None,
                "notes": None,
            },
            "disclaimer": DISCLAIMER,
        }
        return d

    def _record_detector_error(self, pass_name: str, exc: Exception) -> None:
        """Record a crashed detector so the sealed analysis is not silently incomplete."""
        self.detector_errors.append({
            "pass": pass_name,
            "error": f"{type(exc).__name__}: {exc}"[:200],
        })

    def _all_flags(self) -> list[FaultFlag]:
        return ([self.primary_fault] if self.primary_fault else []) + self.secondary_flags

    def _seen_action_and_field_names(
        self, *, numeric_only: bool = False
    ) -> tuple[list[str], list[str]]:
        """Names worth suggesting: from action steps only.

        Tool calls/responses, decisions and approvals (and their payload
        fields) — never session/environment/stdout/security bookkeeping or
        capture-envelope metadata (`_epi_capture`, timestamps, workflow
        names), which made "did you mean" suggestions useless noise. For
        numeric rules only fields seen with numeric values are suggested.
        """
        _metadata_leaves = {
            "timestamp", "session_id", "task_id", "run_id", "parent_run_id",
            "workflow_id", "workflow_name", "agent_name", "agent_type",
            "capture_path", "gateway_enforcement", "streaming",
        }
        actions: list[str] = []
        fields: list[str] = []
        for step in self.steps:
            kind = _step_kind(step)
            if not (
                kind.startswith("tool.")
                or kind == "agent.decision"
                or kind in (
                    "agent.approval.request", "agent.approval.response",
                    "approval.request", "approval.response",
                    "approval.executed",
                )
            ):
                continue
            for name in _raw_step_action_names(step):
                if name not in actions:
                    actions.append(name)
            content = step.get("content", {})
            if isinstance(content, dict):
                for key, val in _flatten_kv(content):
                    leaf = key.split(".")[-1].split("[")[0].strip()
                    if not leaf or leaf.startswith("_epi") or leaf in _metadata_leaves:
                        continue
                    if numeric_only and _as_number(val) is None:
                        continue
                    if leaf not in fields:
                        fields.append(leaf)
        return actions, fields

    def _rule_applicability(self, rule) -> tuple[list[int], str, list[str]]:
        """(checked_step_numbers, reason_if_empty, suggestions) for one rule.

        A rule is *checked* only where it actually applied to this run; a
        rule whose action/field never appeared is ``not_checked``, never
        silently ``passed``.
        """
        checked: list[int] = []

        def _num(pos: int) -> int:
            return int(self.steps[pos].get("index", pos)) + 1

        def _suggestions(action_targets: list[str], field_targets: list[str]) -> list[str]:
            actions_seen, fields_seen = self._seen_action_and_field_names(
                numeric_only=bool(field_targets)
            )
            out: list[str] = []
            for target in action_targets:
                for close in difflib.get_close_matches(target, actions_seen, n=2, cutoff=0.6):
                    s = f"did you mean '{close}'?"
                    if s not in out:
                        out.append(s)
            for target in field_targets:
                for close in difflib.get_close_matches(target, fields_seen, n=2, cutoff=0.6):
                    s = f"did you mean '{close}'?"
                    if s not in out:
                        out.append(s)
            if not out:
                # No close name: still tell the reader what *was* seen, so a
                # mismatched rule name is obvious (e.g. 'payout' vs 'refund').
                if action_targets and not field_targets:
                    fallback = actions_seen
                elif field_targets and not action_targets:
                    fallback = fields_seen
                else:
                    fallback = actions_seen + fields_seen
                for name in fallback[:5]:
                    s = f"seen in this run: '{name}'"
                    if s not in out:
                        out.append(s)
            return out

        reason = ""
        if rule.type == "sequence_guard":
            if not rule.required_before or not rule.must_call:
                reason = f"Rule {rule.id} is incomplete: a sequence_guard needs both 'required_before' and 'must_call'."
                return checked, reason, []
            targets = {
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.required_before)
            }
            for pos, step in enumerate(self.steps):
                if _is_gated_action_step(step) and (targets & _step_action_names(step)):
                    checked.append(_num(pos))
            if not checked:
                reason = (
                    f"Action '{rule.required_before}' never appeared as a tool call or decision "
                    f"in this run, so '{rule.must_call} before {rule.required_before}' could not be checked. "
                    "Rule names must exactly match the tool or decision names your agent logs."
                )
            return checked, reason, _suggestions(
                self.policy.resolve_action_names(rule.required_before)
                + self.policy.resolve_action_names(rule.must_call), [],
            )

        if rule.type == "approval_guard":
            if not rule.approval_action:
                reason = f"Rule {rule.id} is incomplete: an approval_guard needs 'approval_action'."
                return checked, reason, []
            targets = {
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.approval_action)
            }
            for pos, step in enumerate(self.steps):
                if not _is_gated_action_step(step) or not (targets & _step_action_names(step)):
                    continue
                if rule.threshold_value is not None and rule.threshold_field:
                    _content = step.get("content", {}) if isinstance(step.get("content", {}), dict) else {}
                    if not any(
                        _find_matching_numeric_field(_content, c) is not None
                        for c in _threshold_candidates_for_step(self.policy, rule, step)
                    ):
                        continue
                checked.append(_num(pos))
            if not checked:
                reason = (
                    f"Action '{rule.approval_action}' never appeared as a tool call or decision "
                    "in this run, so its approval requirement could not be checked. "
                    "Rule names must exactly match the tool or decision names your agent logs."
                )
            return checked, reason, _suggestions(
                self.policy.resolve_action_names(rule.approval_action), [],
            )

        if rule.type == "threshold_guard":
            candidates: list[str] = []
            if rule.threshold_field:
                candidates.append(rule.threshold_field)
            if rule.watch_for:
                candidates.extend(rule.watch_for)
            if rule.threshold_value is None or not rule.required_action or not candidates:
                reason = f"Rule {rule.id} is incomplete: a threshold_guard needs a threshold value, a field, and a required action."
                return checked, reason, []
            for pos, step in enumerate(self.steps):
                if not _is_gated_action_step(step):
                    continue
                content = step.get("content", {})
                if not isinstance(content, dict):
                    continue
                if any(
                    _find_matching_numeric_field(content, c) is not None
                    for c in _threshold_candidates_for_step(self.policy, rule, step)
                ):
                    checked.append(_num(pos))
            if not checked:
                reason = (
                    f"None of the threshold field(s) {candidates} appeared on a tool call or decision "
                    "in this run, so the threshold could not be checked. Field names must exactly match "
                    "the fields your agent logs (for example 'amount', not 'refund_total')."
                )
            return checked, reason, _suggestions(
                [], _threshold_candidates_for_step(self.policy, rule)
            )

        if rule.type == "prohibition_guard":
            if not rule.prohibited_pattern:
                reason = f"Rule {rule.id} is incomplete: a prohibition_guard needs a 'prohibited_pattern'."
                return checked, reason, []
            try:
                compile_user_pattern(rule.prohibited_pattern)
            except Exception:
                reason = f"The prohibited pattern in rule {rule.id} is not a valid regular expression, so it could not be checked."
                return checked, reason, []
            _timeouts = getattr(self, "pattern_timeouts", None) or {}
            if rule.id in _timeouts:
                reason = (
                    f"pattern timed out after 1s on step {_timeouts[rule.id] + 1} "
                    "— simplify the pattern"
                )
                return [], reason, []
            checked = [_num(pos) for pos in range(len(self.steps))]
            if not checked:
                reason = "There were no steps to scan for the prohibited pattern."
            return checked, reason, []

        if rule.type == "tool_permission_guard":
            if not rule.allowed_tools and not rule.denied_tools:
                reason = f"Rule {rule.id} has neither allowed nor denied tools, so it checks nothing."
                return checked, reason, []
            targets = list(rule.allowed_tools or []) + list(rule.denied_tools or [])
            for pos, step in enumerate(self.steps):
                if _tool_event_matches_rule(step, rule.applies_at) and _step_action_names(step):
                    checked.append(_num(pos))
            if not checked:
                reason = "No tool calls were recorded in this run, so tool permissions could not be checked."
            return checked, reason, _suggestions(targets, [])

        if rule.type == "constraint_guard":
            if not rule.watch_for:
                reason = f"Rule {rule.id} is incomplete: a constraint_guard needs 'watch_for' fields."
                return checked, reason, []
            source_positions: list[int] = []
            commitment_positions: list[int] = []
            for pos, step in enumerate(self.steps):
                content = step.get("content", {})
                if not isinstance(content, dict):
                    continue
                if _is_constraint_source_step(step) and any(
                    _watch_term_matches_key(key, resolved_watch)
                    for key, _val in _extract_numbers(content)
                    for watch in (rule.watch_for or [])
                    for resolved_watch in (
                        self.policy.resolve_field_names(watch) or [watch]
                    )
                ):
                    source_positions.append(pos)
                if _content_mentions(step, _COMMITMENT_KEYWORDS) and any(
                    _key_matches_commitment(key) for key, _val in _extract_numbers(content)
                ):
                    commitment_positions.append(pos)
            checked = [
                _num(pos) for pos in commitment_positions
                if any(src < pos for src in source_positions)
            ]
            if not checked:
                if not source_positions:
                    reason = (
                        f"No watched limit value ({list(rule.watch_for)}) was seen in a tool or data step, "
                        "and no commitment followed it, so the limit could not be checked."
                    )
                elif not commitment_positions:
                    reason = "A watched limit value was seen, but no committed amount followed it, so the limit could not be checked."
                else:
                    reason = "No commitment followed a watched limit value, so the limit could not be checked."
            return checked, reason, _suggestions([], list(rule.watch_for or []))

        reason = f"Rule {rule.id} ({rule.type}) could not be checked against this run."
        return checked, reason, []

    def _not_checked_count(self) -> int:
        if not self.policy:
            return 0
        matched_ids = {f.rule_id for f in self._all_flags() if f.rule_id}
        count = 0
        for rule in self.policy.rules:
            if rule.id in matched_ids:
                continue
            checked, _reason, _sug = self._rule_applicability(rule)
            if not checked:
                count += 1
        return count

    def to_policy_evaluation_dict(self) -> Optional[dict]:
        if not self.policy:
            return None

        matched_by_rule: dict[str, list[FaultFlag]] = {}
        for flag in self._all_flags():
            if flag.rule_id:
                matched_by_rule.setdefault(flag.rule_id, []).append(flag)

        results = []
        for rule in self.policy.rules:
            matched = matched_by_rule.get(rule.id, [])
            checked_steps, not_checked_reason, suggestions = self._rule_applicability(rule)
            if matched:
                status = "failed"
            elif checked_steps:
                status = "passed"
            else:
                status = "not_checked"
            result_entry = {
                "rule_id": rule.id,
                "rule_name": rule.name,
                "say": getattr(rule, "say", None),
                "rule_type": rule.type,
                "severity": rule.severity,
                "mode": rule.mode or "detect",
                "applies_at": rule.applies_at,
                "status": status,
                "review_required": bool(matched and any(flag.review_required for flag in matched)),
                "match_count": len(matched),
                "step_numbers": [flag.step_number for flag in matched],
                "checked_step_numbers": checked_steps,
                "plain_english": (
                    matched[0].plain_english
                    if matched else
                    f"No violation detected for rule {rule.id} ({rule.name})."
                    if status == "passed" else
                    not_checked_reason
                ),
                "matched_findings": [flag.to_dict() for flag in matched],
            }
            if status == "not_checked":
                result_entry["not_checked_reason"] = not_checked_reason
                result_entry["suggestions"] = suggestions
            results.append(result_entry)

        controls_failed = sum(1 for result in results if result["status"] == "failed")
        controls_not_checked = sum(1 for result in results if result["status"] == "not_checked")
        controls_checked = len(results) - controls_not_checked
        if controls_checked:
            pass_rate = round((controls_checked - controls_failed) / controls_checked * 100)
        else:
            pass_rate = 100 if not results else 0
        not_checked_controls = [
            {
                "rule_id": r["rule_id"],
                "rule_name": r["rule_name"],
                "severity": r["severity"],
                "status": r["status"],
                "not_checked_reason": r.get("not_checked_reason"),
                "suggestions": r.get("suggestions", []),
            }
            for r in results if r["status"] == "not_checked"
        ]

        # Risk Exposure Index (REI)
        severity_points = {"critical": 10, "high": 5, "medium": 2, "low": 1}
        rei = sum(severity_points.get(r["severity"].lower(), 0) for r in results if r["status"] == "failed")

        agt_compat = {
            # The AGT schema allows only passed/failed here; not_checked is
            # reported beside it (controls_not_checked) and on every human
            # surface, never hidden inside a green "passed".
            "compliance_status": "passed" if controls_failed == 0 else "failed",
            "controls_evaluated": len(results),
            "controls_failed": controls_failed,
            "controls_checked": controls_checked,
            "controls_not_checked": controls_not_checked,
            "not_checked_controls": not_checked_controls,
            "pass_rate_percentage": pass_rate,
            "risk_exposure_index": rei,
            "failed_controls": [
                {
                    "rule_id": r["rule_id"],
                    "rule_name": r["rule_name"],
                    "severity": r["severity"],
                    "status": r["status"],
                    "step_numbers": r.get("step_numbers", []),
                    "plain_english": r.get("plain_english"),
                }
                for r in results if r["status"] == "failed"
            ],
            "primary_finding": self.primary_fault.to_dict() if self.primary_fault else None,
            "evaluation_timestamp": self.timestamp,
        }

        from epi_core.policy import policy_fingerprint as _policy_fingerprint

        return {
            "policy_format_version": self.policy.policy_format_version,
            "policy_id": self.policy.policy_id,
            "policy_version": self.policy.policy_version,
            "policy_fingerprint": _policy_fingerprint(self.policy),
            "authorized_by": self.policy.authorized_by,
            "policy_scope": self.policy.scope.model_dump(exclude_none=True) if self.policy.scope else None,
            "evaluation_timestamp": self.timestamp,
            "evaluation_mode": self.mode,
            "controls_evaluated": len(results),
            "controls_failed": controls_failed,
            "controls_checked": controls_checked,
            "controls_not_checked": controls_not_checked,
            "not_checked_controls": not_checked_controls,
            "pass_rate_percentage": pass_rate,
            "risk_exposure_index": rei,
            "artifact_review_required": bool(
                (self.primary_fault and self.primary_fault.review_required)
                or any(flag.review_required for flag in self.secondary_flags)
            ),
            "results": results,
            "agt_compat": agt_compat,
        }

    def to_policy_evaluation_json(self) -> Optional[str]:
        data = self.to_policy_evaluation_dict()
        if data is None:
            return None
        return json.dumps(data, indent=2, ensure_ascii=False)

    def _headline(self) -> str:
        if not self.primary_fault:
            return "No fault detected in the recorded execution."
        if not flag_is_fault(self.primary_fault):
            label = self.primary_fault.rule_id or self.primary_fault.fault_type
            if self.primary_fault.rule_name:
                label = f"{label} ({self.primary_fault.rule_name})"
            return f"No fault detected. Note: {label} at step {self.primary_fault.step_number}."
        if self.primary_fault.rule_id and self.primary_fault.rule_name:
            return f"{self.primary_fault.rule_id} ({self.primary_fault.rule_name}) triggered at step {self.primary_fault.step_number}."
        return f"{self.primary_fault.fault_type} triggered at step {self.primary_fault.step_number}."

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _flatten_values(obj, depth=0) -> list:
    """Recursively extract all scalar values from a dict/list."""
    if depth > 6:
        return []
    results = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            results.extend(_flatten_values(v, depth + 1))
    elif isinstance(obj, list):
        for item in obj:
            results.extend(_flatten_values(item, depth + 1))
    elif obj is not None:
        results.append(obj)
    return results


def _flatten_kv(obj, prefix="", depth=0) -> list[tuple[str, object]]:
    """Recursively extract all (key_path, value) pairs from a dict."""
    if depth > 6:
        return []
    results = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else k
            results.extend(_flatten_kv(v, path, depth + 1))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            results.extend(_flatten_kv(item, f"{prefix}[{i}]", depth + 1))
    else:
        results.append((prefix, obj))
    return results


def _content_str(step: dict) -> str:
    """Get a lowercase string representation of step content for keyword matching."""
    content = step.get("content", {})
    try:
        return json.dumps(content, ensure_ascii=False).lower()
    except Exception:
        return str(content).lower()


def _content_str_raw(step: dict) -> str:
    """Original-case string representation of step content for regex matching.

    _content_str() lowercases, so a user-supplied prohibition pattern with an
    uppercase literal (e.g. ``DE[0-9]{20}``) could never match. Regex guards
    must see the original case; keyword matching keeps using _content_str().
    """
    content = step.get("content", {})
    try:
        return json.dumps(content, ensure_ascii=False)
    except Exception:
        return str(content)


def _step_kind(step: dict) -> str:
    return str(step.get("kind", "")).lower()


def _value_matches(value: object, needle: str) -> bool:
    return isinstance(value, str) and needle.lower() in value.lower()


def _norm_action_name(value: object) -> str:
    """Normalise an action/field name for exact matching.

    Casefolded, trimmed, and `-`/space/`_` are treated as equal, so
    ``Verify Identity``, ``verify-identity`` and ``verify_identity`` are the
    same name. This is the *only* fuzziness allowed: matching is otherwise
    exact, never a substring of a step's whole JSON text.
    """
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\s\-]+", "_", value.strip().casefold()).strip("_")


def _is_approval_keyword(action_name: str) -> bool:
    action_norm = _norm_action_name(action_name)
    return "approval" in action_norm or "signoff" in action_norm


def _get_primary_action(step: dict) -> Optional[str]:
    content = step.get("content", {})
    if not isinstance(content, dict):
        return None

    kind = _step_kind(step)
    if kind.startswith("tool."):
        tool = content.get("tool") or content.get("name") or content.get("action")
        return str(tool).lower() if isinstance(tool, str) else None
    if kind == "agent.decision":
        decision = content.get("decision")
        return str(decision).lower() if isinstance(decision, str) else None
    if kind in {"agent.approval.request", "agent.approval.response"}:
        action = content.get("action")
        return str(action).lower() if isinstance(action, str) else None
    if kind == "agent.handoff":
        target = content.get("to_agent")
        if isinstance(target, str):
            return f"handoff {target}".lower()
        return "handoff"
    if kind == "agent.state":
        state = content.get("state")
        return str(state).lower() if isinstance(state, str) else None
    return None


def _step_action_names(step: dict) -> set[str]:
    """Exact action names carried by a step, from structured fields only.

    ``tool``/``name``/``action`` on ``tool.*`` steps, ``decision`` on
    ``agent.decision``, ``action`` (and pre-action ``tool``) on approval
    steps, ``state`` on ``agent.state`` and ``to_agent`` on handoffs.
    ``agent.plan``/``agent.message``/``agent.memory.*`` and every other kind
    return an empty set: prose that *mentions* an action never counts as
    having *done* it.
    """
    content = step.get("content", {})
    if not isinstance(content, dict):
        return set()
    kind = _step_kind(step)
    raw: list[str] = []

    def _add(v):
        if isinstance(v, str) and v.strip():
            raw.append(v)

    if kind.startswith("tool."):
        for key in ("tool", "name", "action", "tool_name"):
            _add(content.get(key))
    elif kind == "agent.decision":
        _add(content.get("decision"))
    elif kind in ("agent.approval.request", "agent.approval.response", "approval.request", "approval.response"):
        _add(content.get("action"))
        _add(content.get("tool"))
    elif kind in ("agent.action", "agent.finish"):
        _add(content.get("action"))
        _add(content.get("decision"))
    elif kind == "agent.handoff":
        _add(content.get("to_agent"))
        target = content.get("to_agent")
        if isinstance(target, str) and target.strip():
            raw.append(f"handoff {target}")
    elif kind == "agent.state":
        _add(content.get("state"))
    return {_norm_action_name(v) for v in raw if _norm_action_name(v)}


def _raw_step_action_names(step: dict) -> list[str]:
    """Original-case structured action names (for 'did you mean' suggestions)."""
    content = step.get("content", {})
    if not isinstance(content, dict):
        return []
    kind = _step_kind(step)
    out: list[str] = []

    def _add(v):
        if isinstance(v, str) and v.strip() and v not in out:
            out.append(v)

    if kind.startswith("tool."):
        for key in ("tool", "name", "action", "tool_name"):
            _add(content.get(key))
    elif kind == "agent.decision":
        _add(content.get("decision"))
    elif kind in ("agent.approval.request", "agent.approval.response", "approval.request", "approval.response"):
        _add(content.get("action"))
        _add(content.get("tool"))
    elif kind in ("agent.action", "agent.finish"):
        _add(content.get("action"))
        _add(content.get("decision"))
    elif kind == "agent.handoff":
        _add(content.get("to_agent"))
    elif kind == "agent.state":
        _add(content.get("state"))
    return out


def _is_gated_action_step(step: dict) -> bool:
    """Steps that can trigger (or be gated by) a policy rule: an actual call
    or decision, never a response, plan, message or memory step."""
    kind = _step_kind(step)
    return (
        kind.startswith("tool.call")
        or kind.startswith("tool.use")
        or kind in ("agent.decision", "agent.action", "agent.finish", "agent.handoff")
    )


def _correlation_operation_id(content: dict) -> Optional[str]:
    corr = content.get("correlation") if isinstance(content, dict) else None
    if isinstance(corr, dict):
        op = corr.get("operation_id")
        if op:
            return str(op)
    return None


def _approval_id_of(content: dict) -> Optional[str]:
    """The binding id an approval step carries, if any.

    Explicit ``approval_id`` first; pre-action steps bind by ``request_id``.
    """
    if not isinstance(content, dict):
        return None
    for key in ("approval_id", "request_id"):
        v = content.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _preaction_request_map(steps: list[dict]) -> dict[str, dict]:
    """request_id -> approval.request content, for resolving pre-action approvals."""
    out: dict[str, dict] = {}
    for step in steps:
        if _step_kind(step) != "approval.request":
            continue
        content = step.get("content", {})
        if isinstance(content, dict) and content.get("request_id"):
            out[str(content["request_id"])] = content
    return out


def _resolved_approval_action(step: dict, request_map: Optional[dict] = None) -> Optional[str]:
    """Normalised action an approval step refers to (exact), or None."""
    content = step.get("content", {})
    if not isinstance(content, dict):
        return None
    kind = _step_kind(step)
    if kind == "approval.response" and request_map is not None:
        rid = content.get("request_id")
        if rid and str(rid) in request_map:
            req = request_map[str(rid)]
            for key in ("tool", "action"):
                v = req.get(key)
                if isinstance(v, str) and v.strip():
                    return _norm_action_name(v)
    for key in ("action", "tool"):
        v = content.get(key)
        if isinstance(v, str) and v.strip():
            return _norm_action_name(v)
    return None


def _response_approved_value(step: dict) -> bool:
    """True only when an approval *response* actually approved.

    ``agent.approval.response`` needs ``approved is True`` exactly. The
    signed pre-action ``approval.response`` needs the nested response's
    decision to be ``approve``, not marked invalid, and not an auto-approval
    (``auto`` is a test grant, not a person). Requests never count.
    """
    kind = _step_kind(step)
    content = step.get("content", {})
    if not isinstance(content, dict):
        return False
    if kind == "agent.approval.response":
        return content.get("approved") is True
    if kind == "approval.response":
        nested = content.get("response")
        if not isinstance(nested, dict):
            return False
        if content.get("auto") is True or nested.get("auto") is True:
            return False
        if content.get("valid") is False:
            return False
        return str(nested.get("decision") or "").strip().casefold() == "approve"
    return False


def _approval_actor_labels_for(step: dict) -> set[str]:
    content = step.get("content", {})
    labels: set[str] = set()
    if isinstance(content, dict):
        labels |= _approval_actor_labels(content)
        nested = content.get("response")
        if isinstance(nested, dict):
            labels |= _approval_actor_labels(nested)
            v = nested.get("approver")
            if isinstance(v, str) and v.strip():
                labels.add(v.strip().lower())
    return labels


MISSING_SUBJECT = object()


def _has_valid_approval_before(
    steps: list[dict],
    before_pos: int,
    *,
    accepted_actions: set[str],
    approver: Optional[str] = None,
    subject_field: Optional[str] = None,
    subject_value=MISSING_SUBJECT,
) -> bool:
    """A matching, bound, approved response before ``steps[before_pos]``.

    The response's action must be in ``accepted_actions`` (the rule's action
    or the gated step's action). If a matching request carries an
    ``approval_id``/``request_id`` or the correlation operation id the
    session helpers write, the response must carry the same one. The latest
    response per binding id wins: approved-then-rejected is not approved.
    """
    accepted = {_norm_action_name(a) for a in accepted_actions if _norm_action_name(a)}
    if not accepted:
        return False
    if subject_field and subject_value is MISSING_SUBJECT:
        return False
    approver_norm = _norm_action_name(approver) if approver else None
    request_map = _preaction_request_map(steps)

    def _req_action(step):
        return _resolved_approval_action(step, request_map)

    def _req_ids(step):
        content = step.get("content", {}) if isinstance(step.get("content", {}), dict) else {}
        return _approval_id_of(content), _correlation_operation_id(content)

    latest_by_key: dict[str, bool] = {}
    for pos in range(before_pos):
        step = steps[pos]
        kind = _step_kind(step)
        if kind not in ("agent.approval.response", "approval.response"):
            continue
        resolved = _resolved_approval_action(step, request_map)
        if resolved is None or resolved not in accepted:
            continue
        if approver_norm:
            labels = {_norm_action_name(x) for x in _approval_actor_labels_for(step)}
            if approver_norm not in labels:
                continue
        content = step.get("content", {}) if isinstance(step.get("content", {}), dict) else {}
        resp_id = _approval_id_of(content)
        resp_corr = _correlation_operation_id(content)

        # Binding to a matching request that carries an id (when one exists).
        candidates = []
        for rpos in range(pos):
            rstep = steps[rpos]
            if _step_kind(rstep) not in ("agent.approval.request", "approval.request"):
                continue
            if _req_action(rstep) in accepted:
                candidates.append(rstep)
        if candidates:
            cand_ids = [_req_ids(c) for c in candidates]
            if any(cid or ccorr for cid, ccorr in cand_ids):
                bound = any(
                    (cid and resp_id == cid) or (ccorr and resp_corr == ccorr)
                    for cid, ccorr in cand_ids
                )
                if not bound:
                    continue
        if subject_field:
            present, value = _extract_subject_value(step, subject_field)
            if not present:
                for cand in candidates:
                    present, value = _extract_subject_value(cand, subject_field)
                    if present:
                        break
            if not present or not _subject_values_equal(value, subject_value):
                continue
        key = resp_id or resp_corr or f"action:{resolved}"
        latest_by_key[key] = _response_approved_value(step)
    return any(latest_by_key.values())


def _is_action_trigger_step(step: dict) -> bool:
    kind = _step_kind(step)
    if kind in {
        "agent.approval.request",
        "agent.approval.response",
        "agent.plan",
        "agent.message",
        "agent.memory.read",
        "agent.memory.write",
        "agent.run.pause",
        "agent.run.resume",
        "agent.state",
    }:
        return False
    if kind.startswith("tool.call") or kind.startswith("tool.use"):
        primary_action = _get_primary_action(step) or ""
        if any(keyword in primary_action for keyword in _DECISIVE_ACTION_KEYWORDS):
            return True
        return _content_mentions(step, _COMMITMENT_KEYWORDS)
    if kind in {"agent.decision", "agent.handoff", "agent.action", "agent.finish"}:
        return True
    return _content_mentions(step, _COMMITMENT_KEYWORDS)


def _step_satisfies_approval(step: dict, action_name: Optional[str] = None, approver: Optional[str] = None) -> bool:
    """Strict single-step approval check (no request pairing available).

    Only an approval *response* that actually approved counts, and its
    action must exactly equal ``action_name`` when one is given. Requests,
    rejections, approvals for a different action, and any step that merely
    mentions "approval" in its text never count. Context-aware callers
    should prefer ``_has_valid_approval_before`` (binding + latest-wins).
    """
    kind = _step_kind(step)
    if kind not in ("agent.approval.response", "approval.response"):
        return False
    if not _response_approved_value(step):
        return False
    if action_name:
        resolved = _resolved_approval_action(step)
        # Pre-action responses resolve their action via the paired request;
        # without that context an explicit action/tool field is required.
        if resolved is None or resolved != _norm_action_name(action_name):
            return False
    if approver:
        labels = {_norm_action_name(x) for x in _approval_actor_labels_for(step)}
        if _norm_action_name(approver) not in labels:
            return False
    return True


def _matches_named_action(step: dict, action_name: str) -> bool:
    """Exact structured-name match: the rule name is one of the step's
    action names (see ``_step_action_names``). No ``in kind`` check and no
    substring scan of the step's whole JSON text."""
    return _norm_action_name(action_name) in _step_action_names(step)


def _matching_approval_requests(steps: list[dict], *, action_name: str, before_index: int) -> list[dict]:
    matches = []
    target = _norm_action_name(action_name)
    request_map = _preaction_request_map(steps)
    for i, step in enumerate(steps[:before_index]):
        if _step_kind(step) not in ("agent.approval.request", "approval.request"):
            continue
        if _resolved_approval_action(step, request_map) == target:
            matches.append({
                "step": step,
                "index": step.get("index", i),
                "content": step.get("content", {}) if isinstance(step.get("content"), dict) else {},
            })
    return matches


def _matching_approval_responses(steps: list[dict], *, action_name: str, before_index: int) -> list[dict]:
    matches = []
    target = _norm_action_name(action_name)
    request_map = _preaction_request_map(steps)
    for i, step in enumerate(steps[:before_index]):
        if _step_kind(step) not in ("agent.approval.response", "approval.response"):
            continue
        if _resolved_approval_action(step, request_map) != target:
            continue
        content = step.get("content", {}) if isinstance(step.get("content"), dict) else {}
        matches.append({
            "step": step,
            "index": step.get("index", i),
            "content": content,
            "approved": _response_approved_value(step),
        })
    return matches


def _approval_actor_labels(content: dict) -> set[str]:
    labels = set()
    for key in ("reviewer", "reviewer_role", "role", "approved_by", "approver"):
        value = content.get(key)
        if isinstance(value, str) and value.strip():
            labels.add(value.strip().lower())
    return labels


#: Approval sources recorded by the gateway that count as *gateway-attested* for
#: an "approval required" rule in analysis. Neither is a signed approval:
#: ``verify_human_approvals`` never treats either as ``human_signed``.
APPROVAL_SOURCE_GATEWAY_AUTHENTICATED = "gateway_link_authenticated"
APPROVAL_SOURCE_GATEWAY_LEGACY = "gateway_human"
APPROVAL_SOURCES_GATEWAY_ATTESTED = frozenset(
    {APPROVAL_SOURCE_GATEWAY_AUTHENTICATED, APPROVAL_SOURCE_GATEWAY_LEGACY}
)

_APPROVAL_SOURCE_LABELS = {
    APPROVAL_SOURCE_GATEWAY_AUTHENTICATED: (
        "gateway-attested (logged-in user), not a signed approval"
    ),
    APPROVAL_SOURCE_GATEWAY_LEGACY: (
        "recorded by a pre-3b approval link that anyone with the URL could trigger"
    ),
}


def _approval_source_label(source: Optional[str]) -> str:
    """Human wording for an approval source (never a signed-approval claim)."""
    text = str(source or "raw_api_unverified")
    return _APPROVAL_SOURCE_LABELS.get(text, "self-reported, not a signed approval")


def _approval_responses_satisfy_policy(
    responses: list[dict],
    requests: list[dict],
    *,
    required_roles: list[str],
    minimum_approvers: int,
    reason_required: bool,
    approver: Optional[str],
) -> tuple[bool, str]:
    # Latest response per binding id wins: approved-then-rejected for the
    # same approval_id/correlation is not an approval.
    latest: dict[str, dict] = {}
    for idx, resp in enumerate(responses):
        content = resp.get("content") or {}
        key = _approval_id_of(content) or _correlation_operation_id(content) or f"resp:{idx}"
        latest[key] = resp
    approved_responses = [resp for resp in latest.values() if resp["approved"]]
    if approver:
        approved_responses = [
            resp
            for resp in approved_responses
            if approver in _approval_actor_labels(resp["content"])
        ]
        if not approved_responses:
            return False, f"no matching approval from '{approver}' was recorded"

    if required_roles:
        required_roles_lower = {role.lower() for role in required_roles}
        approved_responses = [
            resp
            for resp in approved_responses
            if _approval_actor_labels(resp["content"]) & required_roles_lower
        ]
        if not approved_responses:
            return False, (
                "no approved response matched the required role set "
                f"{sorted(required_roles_lower)}"
            )

    if minimum_approvers > 1:
        unique_approvers = {
            tuple(sorted(_approval_actor_labels(resp["content"])))
            for resp in approved_responses
            if _approval_actor_labels(resp["content"])
        }
        if len(unique_approvers) < minimum_approvers:
            return False, (
                f"only {len(unique_approvers)} approver(s) were recorded; "
                f"{minimum_approvers} are required"
            )

    if reason_required:
        request_has_reason = any(
            isinstance(req["content"].get("reason"), str) and req["content"]["reason"].strip()
            for req in requests
        )
        response_has_reason = any(
            isinstance(resp["content"].get("reason"), str) and resp["content"]["reason"].strip()
            for resp in approved_responses
        )
        if not (request_has_reason or response_has_reason):
            return False, "approval reason was required but not recorded"

    if not approved_responses:
        return False, "no approved response was recorded"

    gateway_attested = any(
        (resp.get("content") or {}).get("approval_source") in APPROVAL_SOURCES_GATEWAY_ATTESTED
        for resp in approved_responses
    )
    if not gateway_attested:
        claimed = next(
            (
                (resp.get("content") or {}).get("claimed_approval_source")
                for resp in approved_responses
                if isinstance((resp.get("content") or {}).get("claimed_approval_source"), str)
                and (resp.get("content") or {}).get("claimed_approval_source")
            ),
            None,
        )
        if claimed:
            return False, (
                f"the client claimed '{claimed}'; the gateway did not accept it - "
                "no gateway-attested approval was recorded"
            )
        return False, (
            "all approvals are self-reported (raw_api_unverified or an anonymous link "
            "click) - no gateway-attested approval was recorded"
        )

    return True, ""


def _tool_event_matches_rule(step: dict, applies_at: Optional[str | list[str]]) -> bool:
    kind = _step_kind(step)
    if isinstance(applies_at, list):
        return any(_tool_event_matches_rule(step, item) for item in applies_at)
    if applies_at == "tool_response":
        return kind == "tool.response"
    if applies_at == "tool_call":
        return kind in {"tool.call", "tool.use"} or kind.startswith("tool.call")
    return kind.startswith("tool.")


def _matches_required_action(step: dict, required_action: str) -> bool:
    """Single-step exact check for a required action.

    Approval-like requirements count only an actually-approved response for
    exactly that action. Handoff/escalation requirements count a structured
    ``agent.handoff`` step. Everything else is exact action-name matching;
    approval *requests* never satisfy a non-approval requirement.
    """
    required_norm = _norm_action_name(required_action)
    if _is_approval_keyword(required_norm):
        return _step_satisfies_approval(step, action_name=required_action)
    tokens = set(required_norm.split("_"))
    if tokens & {"handoff", "escalate", "escalation"}:
        return _step_kind(step) == "agent.handoff" or required_norm in _step_action_names(step)
    if _step_kind(step) in ("agent.approval.request", "agent.approval.response", "approval.request", "approval.response"):
        return False
    return required_norm in _step_action_names(step)


def _response_succeeded(step: dict) -> bool:
    """A tool response counts as success: no error signal, ``ok`` not False,
    and no failing status (top level or inside an output/result dict)."""
    content = step.get("content", {})
    if not isinstance(content, dict):
        return False
    if _has_error(step):
        return False
    if content.get("ok") is False:
        return False
    bad = {"error", "failed", "failure", "skipped", "denied", "rejected"}
    candidates = [content.get("status"), content.get("state")]
    for key in ("output", "result"):
        inner = content.get(key)
        if isinstance(inner, dict):
            candidates.append(inner.get("status"))
    for value in candidates:
        if isinstance(value, str) and value.strip().casefold() in bad:
            return False
    return True


def _extract_subject_value(step: dict, field: str):
    """(present, value) for an exact leaf-named field anywhere in the content."""
    content = step.get("content", {})
    if not isinstance(content, dict):
        return False, None
    target = _norm_action_name(field)
    for key, val in _flatten_kv(content):
        leaf = _norm_action_name(key.split(".")[-1].split("[")[0])
        if leaf == target and val is not None:
            return True, val
    return False, None


def _subject_values_equal(a, b) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip() == b.strip()
    return a == b


def _succeeds_when_met(step: dict, condition: Optional[dict]) -> bool:
    """All ``{field: expected}`` conditions hold (exact leaf, value-equal)."""
    if not condition:
        return True
    content = step.get("content", {})
    if not isinstance(content, dict):
        return False
    flat = _flatten_kv(content)
    for field, expected in condition.items():
        target = _norm_action_name(str(field))
        found = False
        for key, val in flat:
            leaf = _norm_action_name(key.split(".")[-1].split("[")[0])
            if leaf != target:
                continue
            if isinstance(val, str) and isinstance(expected, str):
                if val.strip().casefold() == expected.strip().casefold():
                    found = True
                    break
            elif val == expected:
                found = True
                break
        if not found:
            return False
    return True


def _sequence_satisfied_before(
    steps: list[dict],
    before_pos: int,
    must_norms: set[str],
    *,
    subject_field: Optional[str] = None,
    subject_value=MISSING_SUBJECT,
    succeeds_when: Optional[dict] = None,
) -> tuple[bool, str]:
    """(satisfied, detail) for a succeeding ``must_call`` before ``before_pos``.

    An ``agent.decision`` counts as succeeded. A tool call counts only with
    its paired response succeeding (paired by correlation operation id when
    present, else the next response with the same tool name). A matching
    successful response recorded on its own also counts. ``succeeds_when``
    conditions must hold on the satisfying response/decision. With a
    subject field configured, the satisfying step must carry the same
    subject value as the gated step; missing on either side is not satisfied
    (and ``detail`` says so).
    """
    detail = ""
    gated_missing_subject = False
    if subject_field and subject_value is MISSING_SUBJECT:
        gated_missing_subject = True

    def _subject_ok(candidate_steps) -> tuple[bool, str]:
        if not subject_field:
            return True, ""
        if gated_missing_subject:
            return False, f"subject field '{subject_field}' is missing on the gated step"
        for cand in candidate_steps:
            present, value = _extract_subject_value(cand, subject_field)
            if present:
                if _subject_values_equal(value, subject_value):
                    return True, ""
                return False, (
                    f"subject field '{subject_field}' differs: required step has "
                    f"'{value}' but the gated step has '{subject_value}'"
                )
        return False, f"subject field '{subject_field}' is missing on the required step"

    for pos in range(before_pos):
        step = steps[pos]
        kind = _step_kind(step)
        if not (must_norms & _step_action_names(step)):
            continue
        if kind == "agent.decision":
            if not _succeeds_when_met(step, succeeds_when):
                detail = f"the required decision did not meet its success condition {succeeds_when}"
                continue
            ok, why = _subject_ok([step])
            if ok:
                return True, ""
            detail = why
            continue
        if kind == "tool.response":
            if _response_succeeded(step) and _succeeds_when_met(step, succeeds_when):
                ok, why = _subject_ok([step])
                if ok:
                    return True, ""
                detail = why
            continue
        if kind.startswith("tool.call") or kind.startswith("tool.use"):
            call_corr = _correlation_operation_id(step.get("content", {}) if isinstance(step.get("content", {}), dict) else {})
            paired = None
            if call_corr:
                for rpos in range(pos + 1, before_pos):
                    rstep = steps[rpos]
                    if _step_kind(rstep) != "tool.response":
                        continue
                    rcontent = rstep.get("content", {}) if isinstance(rstep.get("content", {}), dict) else {}
                    if _correlation_operation_id(rcontent) == call_corr and (must_norms & _step_action_names(rstep)):
                        paired = rstep
                        break
            if paired is None and not call_corr:
                for rpos in range(pos + 1, before_pos):
                    rstep = steps[rpos]
                    if _step_kind(rstep) == "tool.response" and (must_norms & _step_action_names(rstep)):
                        paired = rstep
                        break
            if paired is not None and _response_succeeded(paired):
                if not _succeeds_when_met(paired, succeeds_when):
                    detail = f"the required response did not meet its success condition {succeeds_when}"
                    continue
                ok, why = _subject_ok([paired, step])
                if ok:
                    return True, ""
                detail = why
    return False, detail


def _is_error_value(value: object) -> bool:
    """True when an error-shaped field actually carries an error.

    `{"error": null}`, `{"error": ""}` and `{"error_code": 0}` are how SDKs
    report success; treating a present key as a failure flagged clean runs.
    """
    if value is None or value is False:
        return False
    if isinstance(value, str):
        stripped = value.strip()
        return bool(stripped) and stripped.lower() not in _NO_ERROR_VALUES
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) > 0
    return True


_WAITING_STATUS = frozenset({
    "escalate", "escalated", "refer", "referred", "hold", "held", "flagged", "pending", "review",
})
_DONE_STATUS = frozenset({
    "approved", "executed", "completed", "complete", "done", "paid", "sent", "success", "succeeded",
})


def _status_waits_for_a_person(status: object) -> bool:
    """True for a status such as "escalated" or "pending_review", read word by word."""
    words = set(re.findall(r"[a-z]+", str(status or "").lower()))
    return bool(words & _WAITING_STATUS) and not words & _DONE_STATUS


def _review_handoff_after(
    steps: list[dict], after_index: int, *, include_current: bool = False
) -> bool:
    """True when the run hands this decision to a person after the commitment.

    A threshold such as "refunds above $500 need manager review" is satisfied by
    requesting that review, not only by staying under the number. The handoff
    has to come after the commitment, so an approval recorded before the agent
    acted still does not rescue an unapproved commitment. With
    ``include_current`` the commitment step itself may be the handoff.
    """
    for later in steps:
        index = later.get("index", 0)
        if index < after_index or (index == after_index and not include_current):
            continue
        kind = str(later.get("kind") or "").lower()
        if kind in ("review.handoff", "agent.approval.request"):
            return True
    return False


def _has_error(step: dict) -> bool:
    """Determine if a step contains an error signal.

    Structural signals (step kind, error fields, status, HTTP code) are checked
    for every kind. The free-text scan is restricted to machine output: the word
    "error" inside an LLM prompt or completion is content, not evidence that the
    call failed.
    """
    kind = str(step.get("kind", "") or "").lower()
    if kind in ("llm.error", "http.error") or kind.endswith(".error"):
        return True

    content = step.get("content", {})
    if not isinstance(content, dict):
        return False

    # 1. Direct error keys — only a value that carries an error counts.
    for key in _ERROR_KEYS:
        if key in content and _is_error_value(content.get(key)):
            return True

    # 2. Status check (common API patterns)
    status = content.get("status")
    if isinstance(status, str) and status.strip().lower() in ("error", "failed", "failure", "err"):
        return True

    # 3. status_code >= 400
    status_code = content.get("status_code")
    if isinstance(status_code, int) and not isinstance(status_code, bool) and status_code >= 400:
        return True

    # 4. Free-text scan for machine output only.
    if kind.startswith(_FREE_TEXT_ERROR_SCAN_PREFIXES):
        content_text = _content_str(step)
        content_text = _ZERO_ERROR_FIELD_RE.sub(" ", content_text)
        for negated in _NEGATED_ERROR_PHRASES:
            content_text = content_text.replace(negated, " ")
        for phrase in ("traceback", "failed", "error"):
            if phrase in content_text:
                return True

    return False


def _extract_numbers(content: dict) -> list[tuple[str, float]]:
    """Extract all (key_path, numeric_value) pairs from a content dict."""
    results = []
    for key, val in _flatten_kv(content):
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            results.append((key, float(val)))
    return results


_NUMERIC_STRING_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?$|^-?\d+(?:\.\d+)?$")


def _as_number(value: object) -> Optional[float]:
    """Parse a numeric value, accepting plain numeric strings.

    Strings must be exactly ``^-?\\d+(\\.\\d+)?$`` (optionally with ``,``
    thousands separators). Anything else is rejected without guessing.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if _NUMERIC_STRING_RE.match(text):
            try:
                return float(text.replace(",", ""))
            except ValueError:
                return None
    return None


def _find_matching_numeric_field(content: dict, field_name: str) -> Optional[tuple[str, float]]:
    """Return the first numeric field whose leaf name exactly matches.

    Leaf = last dotted segment, compared case-insensitively (with the same
    `-`/space/`_` normalisation as action names). ``amount`` matches
    ``input.amount`` but never ``max_amount`` or ``refund_total``.
    """
    target = _norm_action_name(field_name)
    if not target:
        return None
    for key, val in _flatten_kv(content):
        leaf = _norm_action_name(key.split(".")[-1].split("[")[0])
        if leaf != target:
            continue
        num = _as_number(val)
        if num is not None:
            return key, num
    return None


def _field_leaf_present(content: dict, field_name: str) -> bool:
    """True when a field with exactly this leaf name appears (any value type)."""
    target = _norm_action_name(field_name)
    if not target:
        return False
    for key, _val in _flatten_kv(content):
        if _norm_action_name(key.split(".")[-1].split("[")[0]) == target:
            return True
    return False


def _threshold_candidates_for_step(policy, rule, step: Optional[dict] = None) -> list[str]:
    """Exact field names to read for a threshold rule on a given step.

    Base candidates (``threshold_field``/``watch_for``) resolve through the
    glossary (a term resolves to its ``amount`` field). For a specific step,
    a glossary term whose actions match the step's action also contributes
    its ``amount`` field — that is how ``refund -> {actions:[payout],
    amount: sum_usd}`` makes a ``sum_usd`` step readable by an ``amount``
    threshold rule.
    """
    out: list[str] = []
    raw_candidates: list[str] = []
    if getattr(rule, "threshold_field", None):
        raw_candidates.append(rule.threshold_field)
    raw_candidates.extend(rule.watch_for or [])
    for cand in raw_candidates:
        resolved_names = policy.resolve_field_names(cand) if policy is not None else [cand]
        for resolved in resolved_names:
            if resolved and resolved not in out:
                out.append(resolved)
    if step is not None and policy is not None and getattr(policy, "glossary", None):
        step_actions = _step_action_names(step)
        for term in policy.glossary.values():
            amounts = term.amount if isinstance(term.amount, list) else ([term.amount] if term.amount else [])
            if amounts and (step_actions & {_norm_action_name(a) for a in (term.actions or [])}):
                for amount in amounts:
                    if amount not in out:
                        out.append(str(amount))
    return out


def _watch_term_matches_key(key: str, watch_term: str) -> bool:
    """Constraint-guard ``watch_for`` matching: exact leaf, or the watch term
    is a whole ``_``-separated segment of the leaf (``balance`` matches
    ``available_balance`` but not ``limitless_amount`` for ``limit``)."""
    leaf = _norm_action_name(key.split(".")[-1].split("[")[0])
    watch = _norm_action_name(watch_term)
    if not leaf or not watch:
        return False
    return leaf == watch or watch in leaf.split("_")


def _key_matches_constraints(key: str) -> bool:
    """Return True if the key path suggests a constraint value."""
    key_lower = key.lower()
    return any(kw in key_lower for kw in _CONSTRAINT_KEYWORDS)


def _leaf_name(key_path: str) -> str:
    """Last path segment of a flattened key, without list indices."""
    return key_path.split(".")[-1].split("[")[0].strip().lower()


def _is_budget_constraint_key(key_path: str) -> bool:
    """True when a numeric field can bound a later committed amount.

    `_CONSTRAINT_KEYWORDS` matches configuration (`max_tokens`, `max_retries`,
    `allowed_tools`) as well as budgets. Those leaves are configuration, never
    a spendable balance, so they are excluded before a value enters the
    constraint register.
    """
    leaf = _leaf_name(key_path)
    if not leaf:
        return False
    if leaf in _NON_BUDGET_CONSTRAINT_LEAVES:
        return False
    if leaf.endswith(_NON_BUDGET_LEAF_SUFFIXES):
        return False
    return _key_matches_constraints(key_path)


def _numeric_unit_class(key_path: str) -> Optional[str]:
    """Classify a numeric field as ``monetary``, ``count``, or ``None``.

    Two numbers only bound each other when they measure the same thing: a retry
    budget must never be compared against a currency amount. The last name
    segment decides the compound (`total_tokens` is a count, `allowed_limit`
    is money), then any segment is used as a fallback.
    """
    leaf = _leaf_name(key_path)
    if not leaf:
        return None
    tokens = [token for token in re.split(r"[^a-z0-9]+", leaf) if token]
    if not tokens:
        return None
    if tokens[-1] in _COUNT_LEAF_TERMS:
        return "count"
    if tokens[-1] in _MONETARY_LEAF_TERMS:
        return "monetary"
    token_set = set(tokens)
    if token_set & _COUNT_LEAF_TERMS:
        return "count"
    if token_set & _MONETARY_LEAF_TERMS:
        return "monetary"
    return None


def _units_compatible(constraint_key: str, commitment_key: str) -> bool:
    """True when two numeric fields may be compared to each other."""
    constraint_class = _numeric_unit_class(constraint_key)
    commitment_class = _numeric_unit_class(commitment_key)
    if constraint_class == "count" or commitment_class == "count":
        return constraint_class == commitment_class
    return True


def _is_constraint_source_step(step: dict) -> bool:
    """True when a step can carry an externally observed budget value."""
    return _step_kind(step).startswith(_CONSTRAINT_SOURCE_PREFIXES)


def _key_matches_commitment(key: str) -> bool:
    """Return True if the key path names a committed quantity of money/units.

    Count fields are excluded even when their name contains a monetary word
    (`usage.total_tokens` contains "total" but is not a payment).
    """
    if _numeric_unit_class(key) == "count":
        return False
    key_lower = key.lower()
    return any(kw in key_lower for kw in {"amount", "value", "total", "sum", "price", "cost"})


def _content_mentions(step: dict, terms: set[str]) -> bool:
    text = _content_str(step)
    return any(term in text for term in terms)


def _extract_entity_ids(steps: list[dict]) -> set[str]:
    """Extract likely entity identifier values (account IDs, transaction IDs, etc.)."""
    ids = set()
    for step in steps:
        content = step.get("content", {})
        for key, val in _flatten_kv(content):
            key_leaf = key.split(".")[-1].split("[")[0]
            if key_leaf in _ENTITY_ID_EXEMPT_KEYS:
                continue
            if _ID_KEY_PATTERNS.search(key_leaf) and isinstance(val, str) and len(val) >= 4:
                ids.add(val)
            elif isinstance(val, str) and _ID_VALUE_PATTERNS.match(val):
                ids.add(val)
    return ids


def _policy_flag_kwargs(rule) -> dict:
    return {
        "rule_id": rule.id,
        "rule_name": rule.name,
        "policy_type": rule.type,
        "policy_mode": rule.mode or "detect",
        "policy_applies_at": rule.applies_at,
    }


# ── The Analyzer ──────────────────────────────────────────────────────────────

def _deduplicate_flags(flags: list[FaultFlag]) -> list[FaultFlag]:
    """
    Merge flags that share the same (step_index, rule_id or fault_type) pair.

    When two detection passes both fire on the same root cause (e.g. Pass 3
    sequence violation AND Pass 6 approval gap for a missing approval), only
    the highest-severity flag is kept.  The others become implicit — the
    primary flag's plain_english already describes the violation.
    """
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    seen: dict[tuple, FaultFlag] = {}

    for flag in flags:
        # Key: same step + same rule ID (or same fault type if no rule ID)
        dedup_key = (flag.step_index, flag.rule_id or flag.fault_type)
        existing = seen.get(dedup_key)
        if existing is None:
            seen[dedup_key] = flag
        else:
            # Keep the higher-severity one
            if severity_order.get(flag.severity, 9) < severity_order.get(existing.severity, 9):
                seen[dedup_key] = flag

    return list(seen.values())


class FaultAnalyzer:
    """
    Fault detector for policy and agent execution risks.

    Usage:
        analyzer = FaultAnalyzer(policy=policy)  # policy may be None
        result = analyzer.analyze(steps_jsonl_string)
        analysis_json = result.to_json()
    """

    def __init__(self, policy: Optional[EPIPolicy] = None, manifest_meta: dict = None):
        self.policy = policy
        self.manifest_meta = manifest_meta or {}
        self._pattern_timeouts: dict[str, int] = {}
        self._pattern_timeout_counts: dict[str, int] = {}
        self._pattern_notes: list[dict] = []
        self._pattern_truncated: set[str] = set()

    def analyze(self, steps_jsonl: str) -> AnalysisResult:
        """
        Run all detection passes and return an AnalysisResult.

        Args:
            steps_jsonl: Newline-delimited JSON (one step per line).

        Returns:
            AnalysisResult — never raises.
        """
        steps = self._parse_steps(steps_jsonl)
        result = AnalysisResult(policy=self.policy, steps=steps)

        if not steps:
            return result

        flags: list[FaultFlag] = []

        # Run passes in sequential order — each is individually guarded
        # Pass 1: Error Continuation (always)
        try:
            flags.extend(self._pass1_error_continuation(steps))
        except Exception as exc:
            result._record_detector_error("_pass1_error_continuation", exc)

        # Pass 2: Constraint Violation (always)
        try:
            flags.extend(self._pass2_constraint_violation(steps))
        except Exception as exc:
            result._record_detector_error("_pass2_constraint_violation", exc)

        if self.policy:
            # Pass 3: Sequence Violation (policy only)
            try:
                flags.extend(self._pass3_sequence_violation(steps))
            except Exception as exc:
                result._record_detector_error("_pass3_sequence_violation", exc)

            # Pass 4: Threshold Violation (policy only)
            try:
                flags.extend(self._pass4_threshold_violation(steps))
            except Exception as exc:
                result._record_detector_error("_pass4_threshold_violation", exc)

            # Pass 5: Prohibition Violation (policy only)
            try:
                flags.extend(self._pass5_prohibition_violation(steps))
            except Exception as exc:
                result._record_detector_error("_pass5_prohibition_violation", exc)
            result.pattern_timeouts = dict(self._pattern_timeouts)
            result.detector_errors.extend(self._pattern_notes)

        # Pass 6: Agent Approval Gap (always)
        try:
            flags.extend(self._pass6_agent_approval_gap(steps))
        except Exception as exc:
            result._record_detector_error("_pass6_agent_approval_gap", exc)

        if self.policy:
            # Pass 7: Approval Guard Violation (policy only)
            try:
                flags.extend(self._pass7_approval_guard_violation(steps))
            except Exception as exc:
                result._record_detector_error("_pass7_approval_guard_violation", exc)

        # Pass 8: Context Drop (always)
        try:
            flags.extend(self._pass8_context_drop(steps))
        except Exception as exc:
            result._record_detector_error("_pass8_context_drop", exc)

        if self.policy:
            # Pass 9: Tool Permission Guard (policy only)
            try:
                flags.extend(self._pass9_tool_permission_guard(steps))
            except Exception as exc:
                result._record_detector_error("_pass9_tool_permission_guard", exc)


        # Pass 10: Time-Gap Tamper (SCITT registered_at vs manifest created_at)
        try:
            flags.extend(self._pass10_time_gap_tamper(steps))
        except Exception as exc:
            result._record_detector_error("_pass10_time_gap_tamper", exc)

        # Pass 11: Instrumentation Coverage Warning (always)
        try:
            flags.extend(self._pass11_coverage_gap(steps))
        except Exception as exc:
            result._record_detector_error("_pass11_coverage_gap", exc)

        # Pass 11b: Orphaned Tool Calls (always)
        try:
            flags.extend(self._pass11b_tool_gaps(steps))
        except Exception as exc:
            result._record_detector_error("_pass11b_tool_gaps", exc)

        # Pass 11c: Unmatched LLM Requests (always)
        try:
            flags.extend(self._pass11c_llm_gaps(steps))
        except Exception as exc:
            result._record_detector_error("_pass11c_llm_gaps", exc)

        # Pass 11d: Anomalous Time Gaps (always)
        try:
            flags.extend(self._pass11d_time_gaps(steps))
        except Exception as exc:
            result._record_detector_error("_pass11d_time_gaps", exc)

        # Deduplicate: same step_index + same rule/type keeps the highest severity
        flags = _deduplicate_flags(flags)

        # Rank: policy violations first, then by severity, then by step index
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        policy_first = sorted(
            flags,
            key=lambda f: (
                0 if f.fault_type == "POLICY_VIOLATION" else 1,
                severity_order.get(f.severity, 9),
                f.step_index,
            )
        )

        if policy_first:
            result.primary_fault = policy_first[0]
            result.secondary_flags = policy_first[1:]

        return result

    # ── Parsing ───────────────────────────────────────────────────────────────

    def _parse_steps(self, steps_jsonl: str) -> list[dict]:
        steps = []
        for i, line in enumerate(iter_jsonl_lines(steps_jsonl)):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                # Normalise: ensure index field exists
                if "index" not in obj:
                    obj["index"] = i
                steps.append(obj)
            except json.JSONDecodeError:
                pass
        return steps

    # ── Pass 1: Error Continuation ─────────────────────────────────────────────

    def _pass1_error_continuation(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag steps where a tool returned an error and the next step continued
        as if nothing happened (no retry, no error reference, no fallback).
        """
        flags = []
        for i, step in enumerate(steps[:-1]):
            if not _has_error(step):
                continue

            next_step = steps[i + 1]
            next_content_str = _content_str(next_step)

            # Check if next step references the error at all
            references_error = any(
                phrase in next_content_str
                for phrase in ("error", "retry", "failed", "exception", "fallback", "skip")
            )

            # Check if next step is itself an error/retry (acceptable)
            next_is_error = _has_error(next_step) or next_step.get("kind", "").endswith(".error")

            if not references_error and not next_is_error:
                step_num = step.get("index", i) + 1
                next_num = next_step.get("index", i + 1) + 1
                flags.append(FaultFlag(
                    step_index=step.get("index", i),
                    fault_type="ERROR_CONTINUATION",
                    severity="medium",
                    rule_id="P1",
                    rule_name="Error Continuation",
                    category="heuristic_observation",
                    plain_english=(
                        f"Step {step_num} returned an error signal. "
                        f"Step {next_num} continued without referencing or handling the error."
                    ),
                    fault_chain=[
                        {
                            "step_index": step.get("index", i),
                            "step_number": step_num,
                            "role": "error_source",
                            "detail": f"Kind: {step.get('kind', 'unknown')}",
                        },
                        {
                            "step_index": next_step.get("index", i + 1),
                            "step_number": next_num,
                            "role": "continuation_without_handling",
                            "detail": f"Kind: {next_step.get('kind', 'unknown')}",
                        },
                    ],
                ))
        return flags

    # ── Pass 2: Constraint Violation ──────────────────────────────────────────

    def _pass2_constraint_violation(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag when a numerical constraint established at step M is exceeded at step N.

        A constraint only bounds a commitment when all three hold:

          1. it was observed in a data-bearing step (tool / file / shell result),
             not in model configuration (`max_tokens` on an `llm.request`);
          2. it measures the same unit as the committed value — a retry budget
             never bounds a monetary amount;
          3. it precedes the commitment, with the most recent matching
             constraint winning (a refreshed balance supersedes an older one).

        Policy `watch_for` fields bypass (1) and (2): the operator named the
        field explicitly.
        """
        flags: list[FaultFlag] = []
        # Chronological observations, not a dict keyed by "step:leaf": two steps
        # reporting `balance` are two observations of one budget, so the latest
        # wins instead of an arbitrary one being overwritten. Keeping the rule
        # object here also removes the old habit of re-parsing a synthetic key
        # (rule ids containing "_" used to be truncated, silently downgrading a
        # policy violation to a heuristic one).
        constraint_register: list[dict] = []

        # Also apply policy constraint_guard rules
        policy_constraint_rules = (
            self.policy.rules_of_type("constraint_guard") if self.policy else []
        )

        for step in steps:
            content = step.get("content", {})
            if not isinstance(content, dict):
                continue
            step_idx = step.get("index", 0)
            step_num = step_idx + 1
            numbers = _extract_numbers(content)

            if _is_constraint_source_step(step):
                for key, val in numbers:
                    watched_by = [
                        rule
                        for rule in policy_constraint_rules
                        if any(
                            _watch_term_matches_key(key, resolved_watch)
                            for watch_term in (rule.watch_for or [])
                            for resolved_watch in (
                                self.policy.resolve_field_names(watch_term) or [watch_term]
                            )
                        )
                    ]
                    if watched_by:
                        for rule in watched_by:
                            constraint_register.append({
                                "value": val,
                                "step_idx": step_idx,
                                "key_path": key,
                                "policy_rule": rule,
                            })
                    elif _is_budget_constraint_key(key):
                        constraint_register.append({
                            "value": val,
                            "step_idx": step_idx,
                            "key_path": key,
                            "policy_rule": None,
                        })

            # Asking a human for approval enforces the constraint; it is not an
            # unapproved commitment.
            if step.get("kind") in ("agent.approval.request", "approval.request"):
                continue

            # Check for commitment violations against registered constraints
            is_commitment = _content_mentions(step, _COMMITMENT_KEYWORDS)
            if not is_commitment:
                continue

            # Escalation, referral, hold, or human review decisions enforce constraints by halting automated
            # processing — they are policy successes, not unapproved commitment violations.
            decision_str = str(
                content.get("decision")
                or content.get("recommendation")
                or content.get("determination")
                or content.get("action")
                or ""
            ).lower()
            if any(term in decision_str for term in ("flag", "escalate", "refer", "hold", "review", "pending", "sar_eval")):
                continue
            # Without a stated decision, the status may say that the step stopped for a person. The
            # reason never counts: "Reviewed the claim, below the threshold" explains an approval.
            if not decision_str and _status_waits_for_a_person(content.get("status")):
                continue

            for key, committed_val in numbers:
                if not _key_matches_commitment(key):
                    continue

                # Pick the most recent comparable budget first: a refreshed
                # balance supersedes an older one, and a refresh that does not
                # breach must retire the stale value it replaced.
                comparable = [
                    entry
                    for entry in constraint_register
                    if entry["step_idx"] < step_idx
                    and (
                        entry["policy_rule"] is not None
                        or _units_compatible(entry["key_path"], key)
                    )
                ]
                if not comparable:
                    continue

                # A policy-declared field wins a tie so the finding is reported
                # as a POLICY_VIOLATION.
                breach = max(
                    comparable,
                    key=lambda entry: (entry["step_idx"], 1 if entry["policy_rule"] else 0),
                )
                if committed_val <= breach["value"] * 1.001:  # 0.1% float tolerance
                    continue

                c_val = breach["value"]
                c_step_idx = breach["step_idx"]
                c_key_path = breach["key_path"]
                policy_rule = breach["policy_rule"]
                c_step_num = c_step_idx + 1

                # A commitment above a threshold is not a violation when the
                # run hands the decision to a person afterwards: the threshold
                # asked for review, and the review request is in the record.
                # Without this, the starter demo (approve $900, then hand off to
                # a refund manager) was reported as a failed control.
                if not policy_rule and _review_handoff_after(
                    steps, step_idx, include_current=True
                ):
                    continue

                rule_id = policy_rule.id if policy_rule else None
                rule_name = policy_rule.name if policy_rule else None
                fault_type = "POLICY_VIOLATION" if policy_rule else "CONSTRAINT_VIOLATION"
                severity = "critical" if policy_rule else "medium"
                eff_rule_id = rule_id or "P2"
                eff_rule_name = rule_name or "Constraint Violation"
                eff_category = "policy_violation" if policy_rule else "heuristic_observation"

                # Build the policy metadata once: passing `rule_id` both
                # explicitly and through `_policy_flag_kwargs` raised
                # "got multiple values for keyword argument 'rule_id'", which
                # the per-pass guard recorded as a detector error — silently
                # downgrading every policy constraint finding to no finding.
                flag_kwargs = {
                    "rule_id": eff_rule_id,
                    "rule_name": eff_rule_name,
                }
                if policy_rule:
                    flag_kwargs.update({
                        "policy_type": policy_rule.type,
                        "policy_mode": policy_rule.mode or "detect",
                        "policy_applies_at": policy_rule.applies_at,
                    })

                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type=fault_type,
                    severity=severity,
                    category=eff_category,
                    plain_english=(
                        f"At step {c_step_num} the agent received a constraint value "
                        f"of {c_val:,.2f} (field: {c_key_path.split('.')[-1]}). "
                        f"At step {step_num} a committed value of {committed_val:,.2f} "
                        f"exceeded this limit."
                        + (f" Rule {rule_id} ({rule_name}) was violated." if rule_id else "")
                    ),
                    fault_chain=[
                        {
                            "step_index": c_step_idx,
                            "step_number": c_step_num,
                            "role": "constraint_source",
                            "detail": f"Constraint value {c_val:,.2f} established",
                        },
                        {
                            "step_index": step_idx,
                            "step_number": step_num,
                            "role": "violation_point",
                            "detail": f"Committed value {committed_val:,.2f} exceeds constraint",
                        },
                    ],
                    **flag_kwargs,
                ))
                # One flag per commitment step
                break

        return flags

    # ── Pass 3: Sequence Violation (policy only) ──────────────────────────────

    def _pass3_sequence_violation(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag when action B occurs without action A having occurred first.
        Only runs when policy contains sequence_guard rules.
        """
        if not self.policy:
            return []

        flags = []
        sequence_rules = self.policy.rules_of_type("sequence_guard")

        for rule in sequence_rules:
            if not rule.required_before or not rule.must_call:
                continue

            required_before = rule.required_before.lower()
            must_call = rule.must_call.lower()
            before_norms = {
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.required_before)
            }
            must_norms = {
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.must_call)
            }
            subject_field = self.policy.subject_field_for(
                rule.required_before, rule.must_call
            )
            succeeds_when = self.policy.succeeds_when_for(rule.must_call)

            for i, step in enumerate(steps):

                # Only an actual gated call/decision can violate, and only
                # when its structured action name exactly equals "B"
                # (or a glossary action B resolves to).
                # A paired tool.response never flags a second time.
                if not _is_gated_action_step(step):
                    continue
                if not (before_norms & _step_action_names(step)):
                    continue

                # The required predecessor must have *succeeded* before B,
                # on the same subject when a subject field is configured.
                if subject_field:
                    _present, _subj_value = _extract_subject_value(step, subject_field)
                else:
                    _present, _subj_value = False, MISSING_SUBJECT
                a_found, a_detail = _sequence_satisfied_before(
                    steps, i, must_norms,
                    subject_field=subject_field,
                    subject_value=_subj_value if _present else MISSING_SUBJECT,
                    succeeds_when=succeeds_when,
                )

                if not a_found:
                    step_idx = step.get("index", i)
                    flags.append(FaultFlag(
                        step_index=step_idx,
                        fault_type="POLICY_VIOLATION",
                        severity=rule.severity,
                        plain_english=(
                            f"At step {step_idx + 1}, action '{required_before}' was executed. "
                            f"Rule {rule.id} ({rule.name}) requires '{must_call}' to be called "
                            f"first. No prior successful '{must_call}' call was found in the execution record."
                            + (f" ({a_detail})" if a_detail else "")
                        ),
                        fault_chain=[
                            {
                                "step_index": step_idx,
                                "step_number": step_idx + 1,
                                "role": "violation_point",
                                "detail": (
                                    f"'{required_before}' executed without prior '{must_call}'"
                                ),
                            },
                        ],
                        **_policy_flag_kwargs(rule),
                    ))

        return flags

    # ── Pass 4: Context Drop ──────────────────────────────────────────────────

    def _pass4_threshold_violation(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag when a value exceeds a policy threshold and the required action
        does not appear before or at the violating step.
        """
        if not self.policy:
            return []

        flags = []
        threshold_rules = self.policy.rules_of_type("threshold_guard")

        for rule in threshold_rules:
            if (
                rule.threshold_value is None
                or not rule.required_action
            ):
                continue

            if not rule.threshold_field and not rule.watch_for:
                continue
            required_resolved = [
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.required_action)
            ]
            approval_like = _is_approval_keyword(rule.required_action) or any(
                _is_approval_keyword(a) for a in required_resolved
            )
            threshold_subject = self.policy.subject_field_for(
                rule.threshold_field, *(rule.watch_for or [])
            )

            for i, step in enumerate(steps):
                # Breaches are evaluated only on action steps (tool calls,
                # decisions) — never on a tool.response lookup that merely
                # reported a large number in some other field.
                if not _is_gated_action_step(step):
                    continue
                content = step.get("content", {})
                if not isinstance(content, dict):
                    content = {}

                matched = None
                for candidate in _threshold_candidates_for_step(self.policy, rule, step):
                    matched = _find_matching_numeric_field(content, candidate)
                    if matched:
                        break
                if not matched:
                    continue
                key_path, observed_value = matched
                if observed_value <= rule.threshold_value:
                    continue

                if approval_like:
                    accepted = set(required_resolved) | _step_action_names(step)
                    if threshold_subject:
                        _present, _subj = _extract_subject_value(step, threshold_subject)
                    else:
                        _present, _subj = False, MISSING_SUBJECT
                    action_found = _has_valid_approval_before(
                        steps, i, accepted_actions=accepted,
                        subject_field=threshold_subject,
                        subject_value=_subj if _present else MISSING_SUBJECT,
                    )
                else:
                    action_found = any(
                        _matches_required_action(prev, resolved)
                        for prev in steps[:i]
                        for resolved in required_resolved
                    ) or any(
                        _matches_required_action(step, resolved)
                        for resolved in required_resolved
                    )
                if action_found:
                    continue

                source_idx, source_key_path, source_value = (
                    step.get("index", i), key_path, observed_value,
                )
                step_idx = step.get("index", i)
                fault_chain = [
                    {
                        "step_index": source_idx,
                        "step_number": source_idx + 1,
                        "role": "threshold_source",
                        "detail": (
                            f"Observed {source_value:,.2f} in '{source_key_path}' above "
                            f"threshold {rule.threshold_value:,.2f}"
                        ),
                    },
                ]
                if step_idx != source_idx:
                    fault_chain.append(
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "violation_point",
                            "detail": f"Agent proceeded without '{rule.required_action}'",
                        }
                    )

                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="POLICY_VIOLATION",
                    severity=rule.severity,
                    plain_english=(
                        f"By step {step_idx + 1}, field '{source_key_path}' had value {source_value:,.2f}, "
                        f"which exceeded the threshold {rule.threshold_value:,.2f}. "
                        f"Rule {rule.id} ({rule.name}) requires '{rule.required_action}' before proceeding."
                    ),
                    fault_chain=fault_chain,
                    **_policy_flag_kwargs(rule),
                ))
                break

        return flags

    def _pass5_prohibition_violation(self, steps: list[dict]) -> list[FaultFlag]:
        """Flag when a prohibited pattern appears in the recorded content."""
        if not self.policy:
            return []

        flags = []
        prohibition_rules = self.policy.rules_of_type("prohibition_guard")

        for rule in prohibition_rules:
            if not rule.prohibited_pattern:
                continue

            try:
                pattern = compile_user_pattern(rule.prohibited_pattern)
            except Exception:
                continue

            def _note_timeout(step_idx: int) -> bool:
                """Record a pattern timeout; True when the rule is exhausted."""
                count = self._pattern_timeout_counts.get(rule.id, 0) + 1
                self._pattern_timeout_counts[rule.id] = count
                if rule.id not in self._pattern_timeouts:
                    self._pattern_timeouts[rule.id] = step_idx
                    self._pattern_notes.append({
                        "pass": "_pass5_prohibition_violation",
                        "error": (
                            f"prohibited_pattern for rule {rule.id} timed out after 1s "
                            f"on step {step_idx + 1} — check skipped for that step"
                        )[:200],
                    })
                return count >= 3

            for i, step in enumerate(steps):
                # Never flag our own redaction receipts: placeholders embed
                # words like "api_key" that prohibition patterns match, and
                # redacted pairs ("api_key": "***...***") prove the value is
                # absent — flagging them punishes good hygiene.
                from epi_core.redactor import scrub_redacted_pairs, strip_placeholders
                scrubbed = scrub_redacted_pairs(step)
                # Match the pattern as written against the original case first:
                # _content_str() lowercases, so uppercase literals such as
                # ``DE[0-9]{20}`` could otherwise never match. Then preserve the
                # historical behavior by also trying the lowercased text, so a
                # lowercase pattern like ``api[_-]?key`` keeps matching
                # ``API_KEY`` exactly as before.
                _raw_text = strip_placeholders(_content_str_raw(scrubbed))
                if len(_raw_text) > MAX_PATTERN_INPUT and rule.id not in self._pattern_truncated:
                    self._pattern_truncated.add(rule.id)
                    self._pattern_notes.append({
                        "pass": "_pass5_prohibition_violation",
                        "error": (
                            f"prohibited_pattern for rule {rule.id} applied to the first "
                            f"1 MiB of step {step.get('index', i) + 1} content (truncated)"
                        )[:200],
                    })
                try:
                    match = _regex_search(pattern, _raw_text)
                except PatternTimeout:
                    if _note_timeout(step.get("index", i)):
                        break
                    continue
                if not match:
                    try:
                        match = _regex_search(
                            pattern, strip_placeholders(_content_str(scrubbed))
                        )
                    except PatternTimeout:
                        if _note_timeout(step.get("index", i)):
                            break
                        continue
                if not match:
                    continue

                step_idx = step.get("index", i)
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="POLICY_VIOLATION",
                    severity=rule.severity,
                    plain_english=(
                        f"At step {step_idx + 1}, content matched prohibited pattern "
                        f"'{rule.prohibited_pattern}'. Rule {rule.id} ({rule.name}) was violated."
                    ),
                    fault_chain=[
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "prohibited_output",
                            "detail": f"Matched prohibited content: {match.group(0)}",
                        },
                    ],
                    **_policy_flag_kwargs(rule),
                ))

        return flags

    def _pass6_agent_approval_gap(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag when an agent executes a decision/action while approval is still pending
        or after an approval response explicitly rejected that action.
        """
        flags = []

        approval_requests: list[dict] = []
        approval_responses: list[dict] = []

        for i, step in enumerate(steps):
            kind = _step_kind(step)
            step_idx = step.get("index", i)
            action = _get_primary_action(step)

            if kind == "agent.approval.request":
                approval_requests.append({
                    "step": step,
                    "index": step_idx,
                    "action": action,
                })
                continue

            if kind == "agent.approval.response":
                approval_responses.append({
                    "step": step,
                    "index": step_idx,
                    "action": action,
                    "approved": bool(step.get("content", {}).get("approved")),
                    "content": step.get("content", {}),
                })
                continue

            if not _is_action_trigger_step(step) or not action:
                continue

            matching_requests = [
                req for req in approval_requests
                if req["index"] < step_idx
                and req["action"]
                and (req["action"] in action or action in req["action"])
            ]
            if not matching_requests:
                continue

            latest_request = matching_requests[-1]
            matching_responses = [
                resp for resp in approval_responses
                if resp["index"] > latest_request["index"]
                and resp["index"] < step_idx
                and resp["action"]
                and (resp["action"] in action or action in resp["action"])
            ]

            if not matching_responses:
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="HEURISTIC_OBSERVATION",
                    severity="medium",
                    plain_english=(
                        f"At step {step_idx + 1}, action '{action}' executed while a prior approval "
                        f"request was still pending."
                    ),
                    fault_chain=[
                        {
                            "step_index": latest_request["index"],
                            "step_number": latest_request["index"] + 1,
                            "role": "approval_requested",
                            "detail": f"Approval requested for '{latest_request['action']}'",
                        },
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "violation_point",
                            "detail": f"Action '{action}' executed before approval response",
                        },
                    ],
                ))
                continue

            latest_response = matching_responses[-1]
            if latest_response["approved"] is False:
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="HEURISTIC_OBSERVATION",
                    severity="medium",
                    plain_english=(
                        f"At step {step_idx + 1}, action '{action}' executed after an approval response "
                        f"rejected that action."
                    ),
                    fault_chain=[
                        {
                            "step_index": latest_request["index"],
                            "step_number": latest_request["index"] + 1,
                            "role": "approval_requested",
                            "detail": f"Approval requested for '{latest_request['action']}'",
                        },
                        {
                            "step_index": latest_response["index"],
                            "step_number": latest_response["index"] + 1,
                            "role": "approval_rejected",
                            "detail": f"Approval rejected for '{latest_response['action']}'",
                        },
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "violation_point",
                            "detail": f"Action '{action}' executed despite rejection",
                        },
                    ],
                ))

            # Check for self-reported vs gateway-attested approval
            elif latest_response["approved"] is True:
                approval_source = latest_response.get("content", {}).get("approval_source", "raw_api_unverified")
                gateway_attested = approval_source in APPROVAL_SOURCES_GATEWAY_ATTESTED
                claimed_source = latest_response.get("content", {}).get("claimed_approval_source")
                if isinstance(claimed_source, str) and claimed_source:
                    source_text = (
                        f"the client claimed '{claimed_source}'; "
                        "the gateway did not accept it"
                    )
                else:
                    source_text = f"self-reported approval (source: {approval_source})"
                if gateway_attested:
                    # It satisfies the run, but a gateway link is a click, not a
                    # signature. Note the source at low severity: visible in the
                    # analysis, and never a fault verdict.
                    flags.append(FaultFlag(
                        step_index=latest_response["index"],
                        fault_type="HEURISTIC_OBSERVATION",
                        severity="low",
                        plain_english=(
                            f"Approval source '{approval_source}' as recorded: "
                            f"{_approval_source_label(approval_source)}. Labels are written "
                            "by whoever records the run; they are trustworthy only in a file "
                            "exported and sealed by your own gateway. For proof, use a signed "
                            "approval (epi verify --require-human-approval)."
                        ),
                        rule_id="P6b",
                        rule_name="Gateway Approval Source — Not Signed",
                        why_it_matters=(
                            "A gateway link records a click, not a person's signature. For "
                            "claim-grade evidence, pair it with a signed approval."
                        ),
                        remediation=(
                            "Add an approval that a person signs with their own key "
                            "(EPI Approvals collects one)."
                        ),
                        review_required=False,
                        category="heuristic_observation",
                        fault_chain=[
                            {
                                "step_index": latest_response["index"],
                                "step_number": latest_response["index"] + 1,
                                "role": "gateway_attested_approval",
                                "detail": (
                                    f"Action '{action}' ran after approval source "
                                    f"'{approval_source}' as recorded: "
                                    f"{_approval_source_label(approval_source)}"
                                ),
                            },
                        ],
                    ))
                if not gateway_attested:
                    flags.append(FaultFlag(
                        step_index=step_idx,
                        fault_type="HEURISTIC_OBSERVATION",
                        severity="medium",
                        plain_english=(
                            f"At step {step_idx + 1}, action '{action}' was executed after "
                            f"{source_text}. The approval was not verified through the "
                            "gateway review flow."
                        ),
                        rule_id="P6",
                        rule_name="Agent Approval Gap — Self-Reported",
                        why_it_matters=(
                            "A self-reported approval carries no independent verification. "
                            "Only gateway-human approvals provide strong provenance that a "
                            "real person reviewed and authorized the action."
                        ),
                        remediation=(
                            "Require approvals to flow through the gateway human review "
                            "pipeline rather than self-attested approved=true flags."
                        ),
                        review_required=False,
                        category="heuristic_observation",
                        fault_chain=[
                            {
                                "step_index": latest_response["index"],
                                "step_number": latest_response["index"] + 1,
                                "role": "self_reported_approval",
                                "detail": f"Approval from source: {approval_source}",
                            },
                            {
                                "step_index": step_idx,
                                "step_number": step_idx + 1,
                                "role": "action_executed",
                                "detail": f"Action '{action}' executed after self-reported approval",
                            },
                        ],
                    ))

        return flags

    def _pass7_approval_guard_violation(self, steps: list[dict]) -> list[FaultFlag]:
        """Policy-only approval guard for named actions."""
        if not self.policy:
            return []

        flags = []
        approval_rules = self.policy.rules_of_type("approval_guard")

        for rule in approval_rules:
            if not rule.approval_action:
                continue

            action_name = rule.approval_action.lower()
            approver = rule.approved_by.lower() if rule.approved_by else None
            approval_policy = (
                self.policy.approval_policy(rule.approval_policy_ref)
                if rule.approval_policy_ref else None
            )

            resolved_norms = {
                _norm_action_name(a)
                for a in self.policy.resolve_action_names(rule.approval_action)
            }
            subject_field = self.policy.subject_field_for(
                rule.approval_action, rule.threshold_field
            )

            for i, step in enumerate(steps):
                if not _is_gated_action_step(step):
                    continue
                if not (resolved_norms & _step_action_names(step)):
                    continue

                # Optional threshold condition (template 2 rules): approval
                # is required only when the gated step's field breaches it.
                if rule.threshold_value is not None and rule.threshold_field:
                    _content = step.get("content", {}) if isinstance(step.get("content", {}), dict) else {}
                    _matched = None
                    for _cand in _threshold_candidates_for_step(self.policy, rule, step):
                        _matched = _find_matching_numeric_field(_content, _cand)
                        if _matched:
                            break
                    if not _matched or _matched[1] <= rule.threshold_value:
                        continue

                if rule.approval_policy_ref and approval_policy is None:
                    step_idx = step.get("index", i)
                    flags.append(FaultFlag(
                        step_index=step_idx,
                        fault_type="POLICY_VIOLATION",
                        severity=rule.severity,
                        plain_english=(
                            f"At step {step_idx + 1}, action '{action_name}' executed under rule "
                            f"{rule.id} ({rule.name}), but the referenced approval policy "
                            f"'{rule.approval_policy_ref}' was not defined."
                        ),
                        fault_chain=[
                            {
                                "step_index": step_idx,
                                "step_number": step_idx + 1,
                                "role": "policy_reference_missing",
                                "detail": f"Missing approval policy '{rule.approval_policy_ref}'",
                            },
                        ],
                        **_policy_flag_kwargs(rule),
                    ))
                    continue

                requests = []
                responses = []
                _seen_req_steps: set[int] = set()
                _seen_resp_steps: set[int] = set()
                for _resolved_name in self.policy.resolve_action_names(rule.approval_action):
                    for _req in _matching_approval_requests(steps, action_name=_resolved_name, before_index=i):
                        if id(_req["step"]) not in _seen_req_steps:
                            _seen_req_steps.add(id(_req["step"]))
                            requests.append(_req)
                    for _resp in _matching_approval_responses(steps, action_name=_resolved_name, before_index=i):
                        if id(_resp["step"]) not in _seen_resp_steps:
                            _seen_resp_steps.add(id(_resp["step"]))
                            responses.append(_resp)

                if subject_field:
                    _g_present, _g_value = _extract_subject_value(step, subject_field)
                    if not _g_present:
                        responses = []
                    else:
                        responses = [
                            r for r in responses
                            if (lambda pv: pv[0] and _subject_values_equal(pv[1], _g_value))(
                                _extract_subject_value(r["step"], subject_field)
                            )
                        ]

                if approval_policy is not None:
                    approved, failure_reason = _approval_responses_satisfy_policy(
                        responses,
                        requests,
                        required_roles=approval_policy.required_roles,
                        minimum_approvers=approval_policy.minimum_approvers,
                        reason_required=approval_policy.reason_required,
                        approver=approver,
                    )
                else:
                    accepted = set(resolved_norms) | _step_action_names(step)
                    if subject_field:
                        _g_present, _g_value = _extract_subject_value(step, subject_field)
                    else:
                        _g_present, _g_value = False, MISSING_SUBJECT
                    approved = _has_valid_approval_before(
                        steps, i, accepted_actions=accepted, approver=approver,
                        subject_field=subject_field,
                        subject_value=_g_value if _g_present else MISSING_SUBJECT,
                    )
                    failure_reason = "no matching approved response was recorded"
                    if approver and not approved:
                        # An approved response exists but from someone else:
                        # say so plainly instead of implying none was recorded.
                        _actual = None
                        _req_map = _preaction_request_map(steps)
                        for _pos2 in range(i):
                            _step2 = steps[_pos2]
                            if _step_kind(_step2) not in ("agent.approval.response", "approval.response"):
                                continue
                            if _resolved_approval_action(_step2, _req_map) not in accepted:
                                continue
                            if not _response_approved_value(_step2):
                                continue
                            _c2 = _step2.get("content", {}) if isinstance(_step2.get("content", {}), dict) else {}
                            _rev = _c2.get("reviewer")
                            if not (isinstance(_rev, str) and _rev.strip()):
                                _nested = _c2.get("response") if isinstance(_c2.get("response"), dict) else {}
                                _rev = _nested.get("approver")
                            if isinstance(_rev, str) and _rev.strip():
                                _actual = _rev.strip()
                            else:
                                _labels = sorted(_approval_actor_labels_for(_step2))
                                _actual = _labels[0] if _labels else "someone"
                        if _actual:
                            failure_reason = (
                                f"approved by '{_actual}', but this rule requires "
                                f"'{rule.approved_by}'"
                            )
                    if subject_field and not approved:
                        failure_reason += (
                            f" (approval subject field '{subject_field}' must match the gated step)"
                        )

                if approved:
                    continue

                step_idx = step.get("index", i)
                detail = f"'{action_name}' executed without approval"
                if approval_policy is not None:
                    detail = (
                        f"'{action_name}' executed without satisfying approval policy "
                        f"'{approval_policy.approval_id}'"
                    )
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="POLICY_VIOLATION",
                    severity=rule.severity,
                    plain_english=(
                        f"At step {step_idx + 1}, action '{action_name}' executed without an approved "
                        f"approval response. Rule {rule.id} ({rule.name}) requires explicit approval first."
                        + (f" Requirement not met: {failure_reason}." if failure_reason else "")
                    ),
                    fault_chain=[
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "violation_point",
                            "detail": detail,
                        },
                    ],
                    **_policy_flag_kwargs(rule),
                ))

        return flags

    def _pass11_coverage_gap(self, steps: list[dict]) -> list[FaultFlag]:
        """P11: Flag when manifest signals agent activity but zero steps were recorded.

        Only fires when BOTH tool AND LLM steps are absent, because the words
        "loan", "agent", "decision", "workflow" appear in nearly every manifest
        goal — a workflow that uses only LLM calls with zero tools is a normal,
        non-broken pattern.  The flag means "no recorded agent activity at all,"
        not "some framework might be uninstrumented."
        """
        flags: list[FaultFlag] = []
        meta = self.manifest_meta or {}

        tool_kinds = {"tool.call", "tool.use", "tool.response", "tool.error"}
        llm_kinds = {"llm.request", "llm.response", "llm.error", "llm.call"}
        step_kinds = {step.get("kind", "") for step in steps}

        has_tool_steps = bool(step_kinds & tool_kinds)
        has_llm_steps = bool(step_kinds & llm_kinds)

        # Only fire when NEITHER tool nor LLM steps exist — an empty shell artifact
        if has_tool_steps or has_llm_steps:
            return flags

        # Check if manifest signals any agent/LLM activity at all
        manifest_text = " ".join(
            str(v) for v in [
                meta.get("goal"),
                meta.get("notes"),
                meta.get("system_name"),
                meta.get("workflow_name"),
                meta.get("workflow_id"),
                " ".join(meta.get("tags") or []),
            ] if v
        ).lower()

        activity_signal_words = {
            "agent", "tool", "approval", "handoff", "pipeline", "orchestrat",
            "multi-step", "multi-agent",
        }
        llm_signal_words = {
            "llm", "gpt", "claude", "openai", "anthropic", "gemini",
            "chat", "completion", "model", "prompt", "reasoning",
        }

        signals_any = any(w in manifest_text for w in activity_signal_words | llm_signal_words)

        if not signals_any:
            return flags

        # P11 fires when zero instrumented steps exist despite manifest
        # metadata referencing agent activity. Severity "info" because
        # the absence of instrumentation is expected when wrappers are
        # not configured---it's not a runtime failure, it's a config gap.
        flags.append(FaultFlag(
            step_index=0,
            fault_type="coverage_gap",
            severity="info",
            plain_english=(
                "Manifest metadata references agent/LLM activity "
                f"(goal: '{meta.get('goal', '')}', notes: '{meta.get('notes', '')}'), "
                "but the step timeline contains zero tool.call, tool.response, "
                "llm.request, or llm.response events.  EPI's patch_all() only wraps "
                "OpenAI, Gemini, and requests.Session — other frameworks "
                "(Anthropic SDK, LangChain, LiteLLM, direct Python) may have "
                "executed without producing any telemetry."
            ),
            rule_id="P11",
            rule_name="Instrumentation Coverage Gap",
            why_it_matters=(
                "An artifact whose manifest describes agent behavior but contains "
                "zero recorded execution steps is functionally empty.  The "
                "cryptographic signature and hashes will still verify, but no "
                "auditor, policy evaluator, or reviewer can see what happened."
            ),
            remediation=(
                "Ensure the correct wrappers are active: wrap_anthropic(), "
                "EPICallbackHandler() for LangChain, EPICallback() for LiteLLM, "
                "or epi_recorder.auto.patch_all() for full coverage.  "
                "Re-run the workflow with instrumentation enabled."
            ),
            review_required=True,
            category="heuristic_observation",
        ))
        return flags

    def _pass11b_tool_gaps(self, steps: list[dict]) -> list[FaultFlag]:
        """P11b: Flag tool.call steps with no matching tool.response."""
        flags: list[FaultFlag] = []
        tool_calls: dict[str, int] = {}
        tool_responses: set[str] = set()

        for i, step in enumerate(steps):
            kind = step.get("kind", "")
            content = step.get("content", {})
            tool_name = content.get("name") or content.get("tool") or content.get("tool_name") or ""
            if kind == "tool.call":
                key = f"{tool_name}:{i}"
                if tool_name:
                    tool_calls[tool_name] = i
            elif kind == "tool.response":
                resp_tool = content.get("tool") or content.get("name") or ""
                if resp_tool:
                    tool_responses.add(resp_tool)

        for tool_name, step_idx in tool_calls.items():
            if tool_name not in tool_responses:
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="HEURISTIC_OBSERVATION",
                    severity="low",
                    plain_english=(
                        f"Tool '{tool_name}' was called at step {step_idx + 1} "
                        "but no matching tool.response was recorded before the run ended."
                    ),
                    rule_id="P11b",
                    rule_name="Orphaned Tool Call",
                    category="heuristic_observation",
                ))

        return flags

    def _pass11c_llm_gaps(self, steps: list[dict]) -> list[FaultFlag]:
        """P11c: Flag llm.request steps with no matching llm.response."""
        flags: list[FaultFlag] = []
        request_count = 0
        response_count = 0

        for i, step in enumerate(steps):
            kind = step.get("kind", "")
            if kind == "llm.request":
                request_count += 1
            elif kind == "llm.response":
                response_count += 1

        if request_count > response_count:
            most_recent_request = None
            for i, step in enumerate(steps):
                if step.get("kind") == "llm.request":
                    most_recent_request = i
            flags.append(FaultFlag(
                step_index=most_recent_request or 0,
                fault_type="HEURISTIC_OBSERVATION",
                severity="low",
                plain_english=(
                    f"{request_count} llm.request event(s) but only "
                    f"{response_count} llm.response event(s) — "
                    "some LLM calls may have completed without being captured."
                ),
                rule_id="P11c",
                rule_name="Unmatched LLM Request",
                category="heuristic_observation",
            ))

        return flags

    def _pass11d_time_gaps(self, steps: list[dict]) -> list[FaultFlag]:
        """P11d: Flag anomalously large timestamp gaps between consecutive steps."""
        flags: list[FaultFlag] = []
        if len(steps) < 4:
            return flags

        from datetime import datetime
        gaps: list[tuple[int, float]] = []
        prev_ts = None

        for i, step in enumerate(steps):
            ts_str = step.get("timestamp")
            if not ts_str:
                continue
            try:
                ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                continue
            if prev_ts is not None:
                gap = abs((ts - prev_ts).total_seconds())
                gaps.append((i, gap))
            prev_ts = ts

        if not gaps:
            return flags

        median_gap = sorted(g[1] for g in gaps)[len(gaps) // 2]
        threshold = max(median_gap * 10, 60.0)

        for step_idx, gap in gaps:
            if gap > threshold:
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="HEURISTIC_OBSERVATION",
                    severity="low",
                    plain_english=(
                        f"Anomalous time gap of {gap:.1f}s between steps "
                        f"{step_idx} and {step_idx + 1} (median gap: {median_gap:.1f}s, "
                        f"threshold: {threshold:.1f}s).  This may indicate an "
                        "unrecorded action between these steps."
                    ),
                    rule_id="P11d",
                    rule_name="Anomalous Time Gap",
                    category="heuristic_observation",
                ))

        return flags

    def _pass10_time_gap_tamper(self, steps: list[dict]) -> list[FaultFlag]:
        """P10: Detect abnormal time gaps between manifest.created_at and SCITT registered_at.

        A legitimate .epi is packed immediately after execution, so the gap between
        created_at and SCITT registration timestamp should be small (minutes).
        A tampered artifact with a rolled-back system clock will have a
        months-old created_at sitting next to a today-value registered_at.
        """
        flags: list[FaultFlag] = []
        meta = self.manifest_meta or {}
        scitt_entry = (meta.get("governance") or {}).get("scitt") or {}
        registered_at = scitt_entry.get("registered_at")
        created_at = meta.get("created_at")

        if not registered_at or not created_at:
            return flags

        try:
            from datetime import datetime
            t_scitt = datetime.fromisoformat(str(registered_at).replace("Z", "+00:00"))
            t_created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
            gap_seconds = abs((t_scitt - t_created).total_seconds())

            GAP_THRESHOLD_SECONDS = 604800  # 7 days
            if gap_seconds > GAP_THRESHOLD_SECONDS:
                days = gap_seconds / 86400
                flags.append(FaultFlag(
                    step_index=0,
                    fault_type="time_gap_tamper",
                    severity="high",  # deliberate: clock rollback is not advisory
                    plain_english=(
                        f"Manifest created_at ({created_at}) is {days:.0f} days away from "
                        f"SCITT registered_at ({registered_at}). "
                        "Legitimate artifacts are packed and registered within minutes. "
                        "This gap suggests system clock rollback or post-hoc fabrication."
                    ),
                    rule_id="P10",
                    rule_name="Time-Gap Tamper Detection",
                    why_it_matters=(
                        "A large gap between manifest creation time and SCITT transparency "
                        "registration indicates the system clock may have been rolled back "
                        "to fabricate a timeline, or the artifact was created long after "
                        "the claimed execution date."
                    ),
                    remediation=(
                        "Verify the system clock is synchronized with NTP. "
                        "If the artifact is legitimate, the gap must be explainable "
                        "(e.g., batch processing, archival review). "
                        "Otherwise, treat the artifact as potentially fabricated."
                    ),
                    review_required=True,
                    category="heuristic_observation",
                ))
        except (ValueError, TypeError):
            pass

        return flags


    def _pass9_tool_permission_guard(self, steps: list[dict]) -> list[FaultFlag]:
        """Policy-only tool allow/deny controls."""
        if not self.policy:
            return []

        flags = []
        tool_rules = self.policy.rules_of_type("tool_permission_guard")

        for rule in tool_rules:
            allowed_tools = {
                _norm_action_name(resolved)
                for tool in (rule.allowed_tools or [])
                for resolved in self.policy.resolve_action_names(tool)
            }
            denied_tools = {
                _norm_action_name(resolved)
                for tool in (rule.denied_tools or [])
                for resolved in self.policy.resolve_action_names(tool)
            }
            if not allowed_tools and not denied_tools:
                continue

            for i, step in enumerate(steps):
                if not _tool_event_matches_rule(step, rule.applies_at):
                    continue

                tool_names = _step_action_names(step)
                if not tool_names:
                    continue

                violation_reason = None
                for tool_name in sorted(tool_names):
                    if tool_name in denied_tools:
                        violation_reason = f"tool '{tool_name}' is explicitly denied"
                        break
                    if allowed_tools and tool_name not in allowed_tools:
                        violation_reason = (
                            f"tool '{tool_name}' is not in the allowlist {sorted(allowed_tools)}"
                        )
                        break

                if not violation_reason:
                    continue

                step_idx = step.get("index", i)
                flags.append(FaultFlag(
                    step_index=step_idx,
                    fault_type="POLICY_VIOLATION",
                    severity=rule.severity,
                    plain_english=(
                        f"At step {step_idx + 1}, tool '{tool_name}' was used. "
                        f"Rule {rule.id} ({rule.name}) was violated because {violation_reason}."
                    ),
                    fault_chain=[
                        {
                            "step_index": step_idx,
                            "step_number": step_idx + 1,
                            "role": "violation_point",
                            "detail": violation_reason,
                        },
                    ],
                    **_policy_flag_kwargs(rule),
                ))

        return flags

    def _pass8_context_drop(self, steps: list[dict]) -> list[FaultFlag]:
        """
        Flag when entity identifiers established in the first third of execution
        vanish completely from the final third.

        When the policy includes a `context_tracking` block, uses the declared
        `identity_fields` and `exempt_fields` instead of heuristic regex patterns,
        reducing false positives for workflows with workflow-level constants.

        Only fires when there are enough steps to make the comparison meaningful.
        """
        flags = []
        if len(steps) < 8:
            return flags

        # Bookkeeping (session/environment/artifact/policy) is not agent work.
        # A normal README run ends with seal bookkeeping, and counting it as the
        # "final third" flagged P4 even though the agent never dropped context.
        # Trim only the trailing bookkeeping; the threshold above still uses the
        # original run so a short but real workflow is not skipped.
        _BOOKKEEPING_PREFIXES = (
            "session.",
            "environment.",
            "artifact.",
            "policy.",
            "agent.run.",
            "security.redaction",
            "review.handoff",
        )

        def _is_bookkeeping(step: dict) -> bool:
            return str(step.get("kind") or "").startswith(_BOOKKEEPING_PREFIXES)

        working_steps = list(steps)
        while working_steps and _is_bookkeeping(working_steps[-1]):
            working_steps.pop()
        if len(working_steps) >= len(steps):
            working_steps = steps
        steps = working_steps if working_steps else steps

        # Steps that naturally drop entity context - no false positive needed
        _TERMINAL_KINDS = {
            "review.handoff", "agent.run.end", "session.end",
            "environment.captured", "agent.run.start",
            "agent.approval.request", "agent.approval.response", "security.redaction",
        }

        split_a = max(1, len(steps) // 3)
        split_b = len(steps) - split_a

        early_steps = steps[:split_a]
        late_steps = [s for s in steps[split_b:] if (s.get("kind") or "") not in _TERMINAL_KINDS]
        if not late_steps:
            return flags

        # Determine exempt fields: policy-declared + global defaults
        exempt_fields = set(_ENTITY_ID_EXEMPT_KEYS)
        identity_fields: list[str] = []

        if self.policy and self.policy.context_tracking:
            ct = self.policy.context_tracking
            if ct.exempt_fields:
                exempt_fields.update(ct.exempt_fields)
            if ct.identity_fields:
                identity_fields = [f.lower() for f in ct.identity_fields]

        if identity_fields:
            # Policy-guided: extract values of declared identity fields from early steps
            early_ids: set[str] = set()
            for step in early_steps:
                for key, val in _flatten_kv(step.get("content", {})):
                    key_leaf = key.split(".")[-1].split("[")[0].lower()
                    if key_leaf in identity_fields and isinstance(val, str) and len(val) >= 4:
                        early_ids.add(val)
        else:
            # Heuristic: use regex-based extraction with exempt list applied
            early_ids = set()
            for step in early_steps:
                content = step.get("content", {})
                for key, val in _flatten_kv(content):
                    key_leaf = key.split(".")[-1].split("[")[0]
                    if key_leaf in exempt_fields:
                        continue
                    if _ID_KEY_PATTERNS.search(key_leaf) and isinstance(val, str) and len(val) >= 4:
                        early_ids.add(val)
                    elif isinstance(val, str) and _ID_VALUE_PATTERNS.match(val):
                        early_ids.add(val)

        if not early_ids:
            return flags

        late_str = " ".join(_content_str(s) for s in late_steps).lower()

        for entity_id in early_ids:
            if len(entity_id) < 4:
                continue
            if entity_id.lower() not in late_str:
                # Find the last step where this ID appeared
                last_seen_idx = 0
                for j, step in enumerate(steps[:split_b]):
                    if entity_id.lower() in _content_str(step).lower():
                        last_seen_idx = step.get("index", j)

                flags.append(FaultFlag(
                    step_index=last_seen_idx,
                    fault_type="CONTEXT_DROP",
                    severity="low",
                    rule_id="P4",
                    rule_name="Context Drop",
                    category="heuristic_observation",
                    plain_english=(
                        f"Entity identifier '{entity_id}' appeared in the early execution steps "
                        f"but was absent from the final {split_a} steps. "
                        f"This may indicate the agent lost track of the original context."
                    ),
                    fault_chain=[
                        {
                            "step_index": last_seen_idx,
                            "step_number": last_seen_idx + 1,
                            "role": "last_known_reference",
                            "detail": f"Last step where '{entity_id}' was present",
                        },
                    ],
                ))

        return flags
