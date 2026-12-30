"""Check signed PRE-ACTION approvals: request, response, execution, and audit.

Asking a person and signing the answer is EPI Approvals, in the licensed
epi-enterprise package. Checking what it wrote is this module: free, offline,
and the same for everybody who receives the file.

A gated tool does not run until a pinned approver signs *this exact call*.
The request binds the tool and canonical arguments (``args_digest``), a
nonce, an expiry, the redacted argument display and the vendor's context.
The approver signs the request digest. The gate releases the tool only after
verifying that signature, the approver's pin, the digest, the expiry and
single use.

Ordering cannot be proven by the vendor's own hash chain: the vendor writes
that chain. At the moment the gate releases the tool it reports
``epi.approval_executed`` to the customer's witness, so the customer holds
request, response and execution receipts on their own clock. Verification
uses that order when ``--witness-log`` is supplied and labels the hash-chain
fallback as vendor-written.

Limits (docs/KNOWN_LIMITATIONS.md): the gate proves what the gate saw. Code
that calls the tool without the interceptor is not covered, and redacted
argument fields are approved blind.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

from epi_core.approval_witness import DIFFERENT, MISSING, SAYS_TOO_LITTLE, heard, reports_about

PRE_ACTION_VERSION = "1.0.0"
#: A request that also carries what the person was shown: the question, the AI's
#: own answer and reasons, the documents (by hash) and the review rules.
REVIEW_REQUEST_VERSION = "1.1.0"
REQUEST_VERSIONS = (PRE_ACTION_VERSION, REVIEW_REQUEST_VERSION)

STEP_REQUEST = "approval.request"
STEP_RESPONSE = "approval.response"
STEP_EXECUTED = "approval.executed"
STEP_BLOCKED = "approval.blocked"
STEP_CHECK = "approval.check"
STEP_ARGS_MISMATCH = "approval.args_mismatch"

#: A person allows the AI to do one kind of action alone, inside written limits.
#: That permission is itself a request, signed like any other, with this tool name.
PERMISSION_TOOL = "epi.permission"
#: From here on the permission counts for nothing: a mistake was found, or a person stopped it.
STEP_ENDED = "approval.ended"

WITNESS_REQUEST = "epi.approval_request"
WITNESS_RESPONSE = "epi.approval_response"
WITNESS_EXECUTED = "epi.approval_executed"

#: Statuses used by verification.
APPROVED = "approved_before_action"
ACTION_BEFORE_APPROVAL = "action_before_approval"
ACTION_WITHOUT_APPROVAL = "action_without_approval"
DENIED_BUT_EXECUTED = "denied_but_executed"
#: The approver signed a different request than the one in this record.
REQUEST_ALTERED = "request_altered"
#: The record holds a value that breaks the check. Reported, never skipped.
UNREADABLE = "approval_unreadable"
#: This verifier does not know how to check this kind of approval.
UNKNOWN_APPROVAL_TYPE = "unknown_approval_type"
#: The request needed several people and fewer signed.
APPROVALS_MISSING = "approvals_missing"
#: The company's own review rules (open every document, minimum time) were not met.
REVIEW_NOT_DONE = "review_rules_not_met"
#: The outside witness received something else when it happened: another amount, another answer.
NOT_AS_WITNESSED = "not_as_witnessed"
#: A test decision with a known mistake, planted to see whether the person catches it.
PLANTED_CHECK = "planted_check"
#: A signed permission. Nothing runs from it directly.
PERMISSION = "signed_permission"
#: No person saw this action. A signed permission in the same record covers it.
ALLOWED = "allowed_by_permission"
#: The same, but the reader has not confirmed yet who signed that permission.
ALLOWED_BY_UNKNOWN = "allowed_by_unknown_approver"
ARGS_CHANGED = "args_changed_after_approval"
APPROVAL_EXPIRED = "approval_expired"
APPROVAL_REUSED = "approval_reused"
SIGNED_BY_SEALING_KEY = "signed_by_sealing_key"
UNKNOWN_APPROVER = "unknown_approver"
AUTO_APPROVED = "auto_approved"
EXECUTION_NOT_WITNESSED = "execution_not_witnessed"
CHAIN_ONLY = "approved_before_action_hash_chain_only"
BLOCKED = "blocked_before_action"
NOT_USED = "not_used"

_NOT_PINNED = "approver key is not pinned with the approver role"


def parse_time(value: Any) -> datetime | None:
    try:
        text = str(value or "").replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def _canonical(value: Any) -> bytes:
    import rfc8785

    return rfc8785.dumps(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def canonicalize(value: Any) -> Any:
    """JSON-safe, deterministic form of tool arguments."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (bytes, bytearray)):
        return {"__bytes_b64__": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, (list, tuple, set)):
        return [canonicalize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): canonicalize(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if hasattr(value, "model_dump"):
        try:
            return canonicalize(value.model_dump(mode="json"))
        except Exception:
            pass
    return {"__type__": type(value).__name__, "__repr__": repr(value)[:2000]}


def args_digest(tool: str, arguments: dict[str, Any]) -> str:
    return _digest({"tool": str(tool), "args": canonicalize(arguments or {})})


def _redacted_paths(original: Any, redacted: Any, prefix: str, out: list[str]) -> None:
    if isinstance(original, dict) and isinstance(redacted, dict):
        for key in original:
            child = f"{prefix}.{key}" if prefix else str(key)
            _redacted_paths(original[key], redacted.get(key), child, out)
        return
    if isinstance(original, list) and isinstance(redacted, list):
        for index, item in enumerate(original):
            child = f"{prefix}[{index}]"
            _redacted_paths(item, redacted[index] if index < len(redacted) else None, child, out)
        return
    if original != redacted:
        out.append(prefix or "<root>")


def args_display(arguments: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Canonical args with per-field redaction, plus the hidden field paths.

    Exact non-secret values are visible to the approver; secret fields are
    placeholders and listed in ``redacted_fields`` (approved blind).
    """
    canonical = canonicalize(arguments or {})
    try:
        from epi_core.redactor import get_default_redactor

        redacted, _count = get_default_redactor().redact(canonical)
    except Exception:
        redacted = canonical
    paths: list[str] = []
    try:
        _redacted_paths(canonical, redacted, "", paths)
    except Exception:
        paths = []
    return redacted, sorted(set(paths))


def _request_digest_fields(version: str | None = None) -> tuple[str, ...]:
    extra = ("review",) if version == REVIEW_REQUEST_VERSION else ()
    return (
        "version",
        "request_id",
        "nonce",
        "workflow_id",
        "agent_host",
        "tool",
        "args_digest",
        "args_display",
        "redacted_fields",
        "context_digest",
        "vendor_description",
        "release_ref",
        "requested_at",
        "expires_at",
        "producer_public_key",
        *extra,
    )


def request_digest(request: dict[str, Any]) -> str:
    fields = _request_digest_fields(str(request.get("version") or ""))
    return _digest({field: request.get(field) for field in fields})


def validate_request(request: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(request, dict):
        return False, "request is not a JSON object"
    try:
        return _validate_request(request)
    except Exception:  # canonical JSON refuses some values, such as huge numbers
        return False, "it holds a value that cannot be checked"


def _validate_request(request: dict[str, Any]) -> tuple[bool, str]:
    recomputed = request_digest(request)
    if recomputed != str(request.get("request_digest") or ""):
        return False, "request_digest does not match the request contents"
    if request.get("version") not in REQUEST_VERSIONS:
        return False, f"unsupported pre-action version {request.get('version')!r}"
    problem = _review_problem(request)
    if problem:
        return False, problem
    if not request.get("args_digest") or not request.get("nonce"):
        return False, "request is missing args_digest or nonce"
    if not request.get("redacted_fields"):
        # Nothing is hidden, so what the person saw must be what the digest
        # covers. Without this a vendor could show $50 and bind $5,000.
        shown = args_digest(str(request.get("tool") or ""), request.get("args_display") or {})
        if shown != str(request.get("args_digest")):
            return False, "the displayed arguments do not match the approved digest"
    return True, "ok"


def _review_problem(request: dict[str, Any]) -> str | None:
    """Check the ``review`` block: what the person was shown and the rules."""
    review = request.get("review")
    if request.get("version") != REVIEW_REQUEST_VERSION:
        return "it carries a review block its digest does not cover" if review is not None else None
    if not isinstance(review, dict):
        return "the review block is missing"
    needed = review.get("approvals_needed", 1)
    if isinstance(needed, bool) or not isinstance(needed, int) or not 1 <= needed <= 20:
        return "approvals_needed is not a number from 1 to 20"
    editable = review.get("editable") or []
    if not isinstance(editable, list) or not all(isinstance(name, str) for name in editable):
        return "the list of values open to change is malformed"
    documents = review.get("documents") or []
    if not isinstance(documents, list) or not all(
        isinstance(item, dict) and item.get("name") and len(str(item.get("sha256") or "")) == 64
        for item in documents
    ):
        return "a document has no name or no SHA-256"
    return None


def seal_of_kind(kind: str, expected: str, salt: str) -> str:
    """Commitment placed in every request: "this is real" or "this is a test".

    The person cannot tell which it is, and the company cannot relabel it
    afterwards: opening the seal later needs the same salt, kind and answer.
    """
    body = _canonical({"kind": str(kind), "expected": str(expected), "salt": str(salt)})
    return hashlib.sha256(b"EPI-REVIEW-KIND-V1\n" + body).hexdigest()


def rules_problem(request: dict[str, Any], response: dict[str, Any]) -> str | None:
    """Did this approval meet the review rules written in its own request?"""
    shown = request.get("review") or {}
    rules = shown.get("rules") or {}
    documents = {str(item.get("sha256")) for item in shown.get("documents") or []}
    facts = response.get("review") if isinstance(response.get("review"), dict) else {}
    opened = {str(item) for item in facts.get("opened") or []}
    if opened - documents:
        return "the review names documents that were not part of the request"
    if not rules:
        return None
    from epi_core import passkey

    timed, why = passkey.verify_receipt(response)
    if (rules.get("open_all_documents") or rules.get("min_seconds")) and not timed:
        return f"the review facts are not confirmed by the approvals server ({why})"
    if rules.get("open_all_documents") and documents - opened:
        return f"the rule was to open every document; {len(opened)} of {len(documents)} were opened"
    try:
        minimum, spent = int(rules.get("min_seconds") or 0), int(facts.get("seconds") or 0)
    except (TypeError, ValueError):
        return "the review time is not a number"
    if spent < minimum:
        return f"the rule was at least {minimum} seconds; it was {spent}"
    wants_reason = rules.get("reason_required") or []
    if response.get("decision") in wants_reason and not str(response.get("reason") or "").strip():
        return "the rule was to give a reason, and there is none"
    return None


def permission_problem(permission: dict[str, Any], request: dict[str, Any]) -> str | None:
    """Why this permission does not cover this request, or ``None`` when it does.

    The approvals server, the gate next to the AI and this checker share this one
    answer. Whatever a permission does not name is for a person to decide. Who
    signed the permission is checked separately, like any other approval.
    """
    terms, shown = permission.get("args_display") or {}, request.get("args_display") or {}
    at_most, only = terms.get("at_most") or {}, terms.get("only") or {}
    review = request.get("review") or {}
    if permission.get("tool") != PERMISSION_TOOL or permission.get("redacted_fields"):
        return "this is not a readable permission"
    if (review.get("rules") or {}).get("always_a_person"):
        return "a person always has to decide this one"
    if _approvals_needed(request) > _approvals_needed(permission):
        return f"{_approvals_needed(request)} people decide each of these, and fewer had to sign the permission"
    if request.get("tool") != terms.get("action"):
        return "the permission is for another action"
    if terms.get("ai_version") and review.get("model") != terms["ai_version"]:
        return "the permission is for another version of the AI"
    if request.get("redacted_fields"):
        return "it has hidden values, so nobody can check it against the limits"
    if set(shown) != {*at_most, *only, *(terms.get("any_value") or [])}:
        return "it has other values than the permission names"
    for name, most in at_most.items():
        value = shown[name]
        if type(value) not in (int, float) or type(most) not in (int, float) or not 0 <= value <= most:
            return f"{name} is outside the limit of the permission"
    for name, known in only.items():
        if type(shown[name]) not in (str, bool) or (type(shown[name]), shown[name]) not in [(type(k), k) for k in known]:
            return f"{name} is not one the permission allows"
    asked, ends = parse_time(request.get("requested_at")), parse_time(permission.get("expires_at"))
    if asked is None or ends is None or asked > ends:
        return "the permission had ended"
    return None


def describe_permission(permission: dict[str, Any]) -> list[str]:
    """What a permission allows, in plain lines. The same for whoever signs and whoever checks."""
    terms = permission.get("args_display") or {}
    who, action = terms.get("software") or "The AI", terms.get("action") or "this"
    until = str(permission.get("expires_at") or "")[:10] or "an unknown day"
    lines = [f"{who} may do {action} alone until {until}"]
    limits = [f"{name} up to {most}" for name, most in (terms.get("at_most") or {}).items()]
    limits += [
        f"{name} is {' or '.join('yes' if k is True else 'no' if k is False else str(k) for k in known)}"
        for name, known in (terms.get("only") or {}).items()
    ]
    lines.append(f"only when {' and '.join(limits)}" if limits else "whatever the values are")
    if limits and terms.get("any_value"):
        lines.append(f"not limited: {', '.join(map(str, terms['any_value']))}")
    version = terms.get("ai_version")
    lines.append(f"only this version of the AI: {version}" if version else "the version of the AI is not checked")
    if terms.get("most_per_day"):
        lines.append(f"at most {terms['most_per_day']} a day")
    if terms.get("spot_check_one_in"):
        lines.append(f"1 in {terms['spot_check_one_in']}, picked at random, still goes to a person")
    if terms.get("stop_after_mistakes"):
        mistakes = terms["stop_after_mistakes"]
        lines.append(f"it ends after {mistakes} {'mistake' if mistakes == 1 else 'mistakes'} found that way")
    return lines


def apply_changes(arguments: dict[str, Any], changes: dict[str, Any] | None) -> dict[str, Any]:
    """The arguments after the approver changed some of them (top-level fields)."""
    return {**(arguments or {}), **(changes or {})}


def changes_problem(request: dict[str, Any], changes: dict[str, Any] | None) -> str | None:
    """Why these changes are not allowed for this request, or ``None``."""
    if not changes:
        return None
    if request.get("redacted_fields"):
        return "values cannot be changed while some are hidden from the approver"
    if _approvals_needed(request) > 1:
        return "values cannot be changed when several people must approve the same thing"
    editable = set((request.get("review") or {}).get("editable") or [])
    shown = request.get("args_display") or {}
    extra = sorted(str(k) for k in changes if k not in editable or k not in shown)
    return f"the approver changed values that were not open to change ({', '.join(extra)})" if extra else None


def _response_fields() -> tuple[str, ...]:
    return (
        "version",
        "request_id",
        "request_digest",
        "decision",
        "approver",
        "key_fingerprint",
        "public_key",
        "signed_on_host",
        "reason",
        "signed_at",
        "auto",
    )


def response_digest(response: dict[str, Any]) -> str:
    return _digest({field: response.get(field) for field in _response_fields()})


def verify_response_signature(response: dict[str, Any]) -> tuple[bool, str]:
    signature = str(response.get("signature") or "")
    parts = signature.split(":", 2)
    if len(parts) != 3 or parts[0] != "ed25519":
        return False, "response is not signed (or the signature format is invalid)"
    if len(parts[1]) != 64 or len(parts[2]) != 128:
        return False, "response signature has the wrong length"
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(parts[1]))
        key.verify(bytes.fromhex(parts[2]), bytes.fromhex(response_digest(response)))
        return True, "valid"
    except InvalidSignature:
        return False, "response signature does not match its contents"
    except Exception as exc:
        return False, f"response signature could not be verified ({exc})"


def _about_another_request(request: dict[str, Any], response: dict[str, Any]) -> str | None:
    if str(response.get("request_id")) != str(request.get("request_id")):
        return "response is for a different request"
    if str(response.get("request_digest")) != str(request.get("request_digest")):
        return "response does not sign this request digest"
    return None


def _check_signer(
    request: dict[str, Any],
    response: dict[str, Any],
    *,
    registry: Any,
    sealing_key: str | None,
) -> tuple[bool, str]:
    """Did a pinned person sign this response about this request? Any decision."""
    elsewhere = _about_another_request(request, response)
    if elsewhere:
        return False, elsewhere
    kind = response.get("approval_type")
    if kind is not None:
        from epi_core import passkey

        if kind not in passkey.APPROVAL_TYPES:
            return False, f"unknown approval type {kind!r}"
        registry = registry if registry is not None else _default_registry()
        lookup = getattr(registry, "get_approver_by_credential", None)
        pin = lookup(str(response.get("credential_id") or "")) if callable(lookup) else None
        ok, why, _facts = passkey.verify_response(request, response, pin or passkey.self_pin(response))
        if ok and pin is None:
            return False, _NOT_PINNED
        return ok, why
    ok, why = verify_response_signature(response)
    if not ok:
        return False, why
    public_key = str(response.get("public_key") or "").lower()
    if not public_key:
        return False, "response has no approver public key"
    if str(response.get("signature") or "").split(":")[1].lower() != public_key:
        return False, "response was signed by a different key than it names"
    if sealing_key and public_key == str(sealing_key).lower():
        return False, "the sealing key cannot approve its own action"
    registry = registry if registry is not None else _default_registry()
    if registry is None or not registry.is_approver(public_key):
        return False, _NOT_PINNED
    return True, "ok"


def verify_response(
    request: dict[str, Any],
    response: dict[str, Any],
    *,
    registry: Any = None,
    sealing_key: str | None = None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Full gate-time check. Returns ``(ok, reason)``; reason is user-facing.

    ``ok`` means the action may run: a person pinned here signed an approval
    (or an approval with changes) of exactly this request, in time.
    """
    if not isinstance(response, dict):
        return False, "no approval response"
    if response.get("auto"):
        return False, "auto-approval is not a person"
    elsewhere = _about_another_request(request, response)
    if elsewhere:
        return False, elsewhere
    intact, why = validate_request(request)
    if not intact:
        return False, f"request altered: {why}"
    passkey_signed = response.get("approval_type") is not None
    decision = str(response.get("decision") or "")
    if decision not in (("approve", "change") if passkey_signed else ("approve",)):
        return False, f"approver decision was {response.get('decision')!r}"
    ok, why = _check_signer(request, response, registry=registry, sealing_key=sealing_key)
    if not ok:
        return False, why
    problem = changes_problem(request, response.get("changes")) if passkey_signed else None
    if problem:
        return False, problem
    expires = parse_time(request.get("expires_at"))
    signed = decided_at(response)
    current = now or datetime.now(timezone.utc)
    if expires and current > expires:
        return False, "the approval request expired"
    if expires and signed and signed > expires:
        return False, "the approval was signed after the request expired"
    return True, "ok"


def decided_at(response: dict[str, Any]) -> datetime | None:
    """When the person decided, as covered by their own signature."""
    if response.get("approval_type") is not None:
        return parse_time((response.get("review") or {}).get("decided_at"))
    return parse_time(response.get("signed_at"))


def _signed_at(items: list[dict[str, Any]]) -> datetime | None:
    """When the last of them signed, or None if one of the times cannot be read."""
    try:
        return max(decided_at(entry["content"]["response"]) for entry in items)
    except Exception:
        return None


def _default_registry() -> Any:
    try:
        from epi_core.approvers import ApproverRegistry

        return ApproverRegistry()
    except Exception:
        return None


def _pin_of(registry: Any, response: dict[str, Any]) -> dict[str, Any] | None:
    """The pinned entry of whoever signed, for a key file or a passkey."""
    try:
        if response.get("approval_type") is not None:
            lookup = getattr(registry, "get_approver_by_credential", None)
            return lookup(str(response.get("credential_id") or "")) if callable(lookup) else None
        lookup = getattr(registry, "get_by_key", None)
        return lookup(str(response.get("public_key") or "")) if callable(lookup) else None
    except Exception:
        return None


def signer_name(registry: Any, response: dict[str, Any]) -> str | None:
    """The name this verifier pinned for the signer. The signer cannot choose it."""
    pin = _pin_of(registry, response) or {}
    name = pin.get("name") or response.get("approver")
    return str(name) if name else None


def response_signature_hash(response: dict[str, Any]) -> str:
    return hashlib.sha256(str(response.get("signature") or "").encode("utf-8")).hexdigest()


def _step_content(step: dict[str, Any]) -> dict[str, Any]:
    content = step.get("content")
    return content if isinstance(content, dict) else {}


def _step_kind(step: dict[str, Any]) -> str:
    return str(step.get("kind") or "")


def _earliest_received(entries: list[dict[str, Any]]) -> str | None:
    times = [str(entry.get("received_at") or "") for entry in entries if entry.get("received_at")]
    return min(times) if times else None


#: Problems with what was signed. The witness's clock does not change them.
_NOT_ABOUT_ORDER = (
    REQUEST_ALTERED,
    UNREADABLE,
    UNKNOWN_APPROVAL_TYPE,
    APPROVALS_MISSING,
    REVIEW_NOT_DONE,
    DENIED_BUT_EXECUTED,
    PLANTED_CHECK,
    PERMISSION,
)


#: Two companies' clocks never agree to the second.
CLOCKS_DIFFER = timedelta(minutes=5)


def _approvals_needed(request: dict[str, Any]) -> int:
    try:
        return max(1, int((request.get("review") or {}).get("approvals_needed") or 1))
    except (TypeError, ValueError):
        return 1


def _approved_received(entries: list[dict[str, Any]], needed: int) -> str | None:
    """When the customer had received the last approval that was needed."""
    times = sorted(str(entry.get("received_at") or "") for entry in entries if entry.get("received_at"))
    return times[min(needed, len(times)) - 1] if times else None


def button_words(request: Any) -> dict[str, str] | None:
    """What the two buttons said, by decision, when the software that asked gave both a name.

    "Approved" next to "Decline Ana's loan?" can be read as: she gets it. So these are shown too. The
    company chose them: they stand next to a yes or a no of our own, never instead of it. There are
    none for a change: whoever sets "decision" to approve did not press "Decline the loan"."""
    shown = request.get("review") if isinstance(request, dict) else None
    words = (shown.get("yes"), shown.get("no")) if isinstance(shown, dict) else ()
    if not words or not all(isinstance(text, str) and text.strip() and len(text) <= 60 for text in words):
        return None
    return dict(zip(("approve", "deny"), words))


def _answer_of(response: dict[str, Any], registry: Any) -> dict[str, Any]:
    """What one person did, for display. The signature is judged by the status."""
    from epi_core import passkey

    answer = {
        "approver": signer_name(registry, response),
        "decision": response.get("decision"),
        "reason": response.get("reason") or None,
        "method": "passkey" if response.get("approval_type") in passkey.APPROVAL_TYPES else "key file",
    }
    if response.get("changes") and isinstance(response["changes"], dict):
        answer["changes"] = response["changes"]
    if isinstance(response.get("review"), dict):
        answer["review"] = response["review"]
        ok, why = passkey.verify_receipt(response)
        answer["timed_by_server"] = ok
        if ok:
            answer["server_public_key"] = response["receipt"].get("server_public_key")
        elif response.get("receipt") is not None:
            answer["receipt_problem"] = why
    return answer


def _same_permission(first: dict[str, Any], again: dict[str, Any]) -> bool:
    """The software writes the permission next to every action it covers. That is one permission."""
    return first.get("tool") == PERMISSION_TOOL and first == again


def _execution_of(request_id, request_index, executed, tool_calls):
    items = executed.get(request_id) or []
    if items:
        return items[0]
    return next(
        (
            call
            for call in tool_calls
            if call["index"] > request_index
            and str(call["content"].get("approval_request_id") or "") == request_id
        ),
        None,
    )


def _problem_status(why: str) -> str:
    if "request altered" in why or "different request" in why or "this request digest" in why:
        return REQUEST_ALTERED
    if "unknown approval type" in why:
        return UNKNOWN_APPROVAL_TYPE
    if "auto" in why:
        return AUTO_APPROVED
    if "sealing key" in why:
        return SIGNED_BY_SEALING_KEY
    if "not pinned" in why or "approver role" in why:
        return UNKNOWN_APPROVER
    if "expired" in why:
        return APPROVAL_EXPIRED
    if "not open to change" in why or "values cannot be changed" in why:
        return ARGS_CHANGED
    if "removed as an approver" in why:
        return UNKNOWN_APPROVER
    return ACTION_WITHOUT_APPROVAL


def _check_status(
    request: dict[str, Any],
    answers: list[dict[str, Any]],
    execution_item: dict[str, Any] | None,
    check: dict[str, Any],
    findings: list[str],
    registry: Any,
    sealing_key: str | None,
) -> str:
    """A planted test decision: open its seal, then say whether it was caught."""
    seal = str((request.get("review") or {}).get("seal") or "")
    kind, expected = str(check.get("kind") or ""), str(check.get("expected") or "")
    if kind != "check" or seal != seal_of_kind(kind, expected, str(check.get("salt") or "")):
        findings.append("the record calls this a test, but the request was not sealed as one")
        return REQUEST_ALTERED
    if execution_item is not None:
        findings.append("this was a test decision and an action ran on it")
        return ACTION_WITHOUT_APPROVAL
    if not answers:
        findings.append("planted test decision; nobody answered it")
        return PLANTED_CHECK
    signed, why = _check_signer(request, answers[0], registry=registry, sealing_key=sealing_key)
    if not signed:
        findings.append(why)
        return _problem_status(why)
    caught = str(answers[0].get("decision") or "") != "approve"
    who = signer_name(registry, answers[0]) or "the approver"
    findings.append(
        f"planted test decision with a known mistake; {who} {'caught it' if caught else 'missed it'}"
    )
    return PLANTED_CHECK


def _allowed_status(
    request: dict[str, Any],
    execution_item: dict[str, Any],
    permission: dict[str, Any] | None,
    findings: list[str],
) -> str:
    """An action nobody saw, which names the signed permission it ran under."""
    if permission is None:
        findings.append("it ran without a person, and this record holds no valid signed permission for it")
        return ACTION_WITHOUT_APPROVAL
    if permission["index"] > execution_item["index"]:
        findings.append("the permission was signed after the action ran")
        return ACTION_BEFORE_APPROVAL
    ended = permission["ended"]
    if ended is not None and ended["index"] < execution_item["index"]:
        findings.append(f"it ran without a person after the permission was stopped ({ended['reason']})")
        return ACTION_WITHOUT_APPROVAL
    outside = permission_problem(permission["request"], request)
    if outside:
        findings.append(f"it ran without a person, and the signed permission does not cover it: {outside}")
        return ACTION_WITHOUT_APPROVAL
    if str(execution_item["content"].get("args_digest") or "") != str(request.get("args_digest")):
        findings.append("arguments at execution differ from the ones the permission was checked against")
        return ARGS_CHANGED
    if not permission["confirmed"]:
        findings.append(
            f"no person saw this one; the permission for it is signed by {permission['signed_by']}, "
            "not on your trusted list yet"
        )
        return ALLOWED_BY_UNKNOWN
    findings.append(f"no person saw this one; {permission['signed_by']} signed a permission that covers it")
    return ALLOWED


def _status_of(
    request: dict[str, Any],
    repeated: bool,
    response_items: list[dict[str, Any]],
    executed_items: list[dict[str, Any]],
    execution_item: dict[str, Any] | None,
    stops: list[dict[str, Any]],
    findings: list[str],
    *,
    registry: Any,
    sealing_key: str | None,
    check: dict[str, Any] | None = None,
    permissions: dict[str, dict[str, Any]] | None = None,
) -> str:
    """What the record itself shows for one request, before any witness log."""
    # 1. Is this still the request the person was asked about? Whoever seals the
    #    record writes this step, so recompute it instead of trusting its digest.
    if not request:
        findings.append("the request itself is not in this record")
        return REQUEST_ALTERED
    intact, why = validate_request(request)
    if not intact:
        findings.append(f"this is not the request the approver was shown ({why})")
        return REQUEST_ALTERED

    needed = _approvals_needed(request)
    if len(executed_items) > 1 or (needed == 1 and len(response_items) > 1):
        findings.append("more than one response or execution for this request")
        return APPROVAL_REUSED
    if repeated:
        findings.append("this request id is used by more than one request")
        return APPROVAL_REUSED

    answers = [entry["content"].get("response") or {} for entry in response_items]
    if check is not None:
        return _check_status(request, answers, execution_item, check, findings, registry, sealing_key)
    said_no = [answer for answer in answers if str(answer.get("decision") or "") == "deny"]

    # 2. Someone said no. Nothing running is the correct outcome, not a fault.
    if said_no:
        signed, signer_why = _check_signer(request, said_no[0], registry=registry, sealing_key=sealing_key)
        who = signer_name(registry, said_no[0]) or "the approver"
        if execution_item is not None:
            findings.append(f"{who} said no and the action ran anyway")
            return DENIED_BUT_EXECUTED
        buttons = button_words(request)
        findings.append(f"{who} said no" + (f' ("{buttons["deny"]}")' if buttons else "") + "; nothing ran")
        if not signed:
            findings.append(f"the no itself is not proven: {signer_why}")
        return BLOCKED

    # 3. Nobody answered.
    if not answers:
        if execution_item is not None:
            named = str(execution_item["content"].get("permission") or "")
            if named:
                return _allowed_status(request, execution_item, (permissions or {}).get(named), findings)
            findings.append("tool ran without an approval response")
            return ACTION_WITHOUT_APPROVAL
        if stops:
            findings.append(
                f"no approval arrived ({stops[0]['content'].get('reason') or 'blocked by the gate'}); nothing ran"
            )
            return BLOCKED
        findings.append("no answer, no block and no execution is recorded for this request")
        return ACTION_WITHOUT_APPROVAL

    # 4. Everyone who answered said yes: check each signature.
    for entry, answer in zip(response_items, answers, strict=True):
        ok, answer_why = verify_response(
            request,
            answer,
            registry=registry,
            sealing_key=sealing_key,
            now=decided_at(answer),
        )
        if not ok:
            findings.append(answer_why)
            if execution_item is None and stops:
                findings.append("the gate refused it; nothing ran")
                return BLOCKED
            return _problem_status(answer_why)
        skipped = rules_problem(request, answer)
        if skipped:
            findings.append(skipped)
            return REVIEW_NOT_DONE
        claimed, name = str(answer.get("approver") or ""), signer_name(registry, answer)
        if claimed and name != claimed:
            findings.append(f"signed as '{claimed}', but this key is pinned as '{name}'")
        if entry["content"].get("approver_key_colocated"):
            findings.append("approver key is on the agent host (not independent)")
    people = {str(a.get("credential_id") or a.get("public_key") or "") for a in answers}
    names = {signer_name(registry, a) for a in answers}
    enough = min(len(people), len(names)) >= needed

    # A permission is not an action. It only has to be signed by enough people.
    if request.get("tool") == PERMISSION_TOOL and not stops:
        if enough:
            findings.extend(describe_permission(request))
            return PERMISSION
        findings.append(f"{needed} people had to approve; {min(len(people), len(names))} did")
        return APPROVALS_MISSING

    # 5. Did it run, once, after the approval, with the approved values?
    if execution_item is None:
        if stops:
            # The gate refused to release this approval (changed arguments,
            # reuse, too few people): nothing ran under it. Correct, not a fault.
            stop = stops[0]
            reason = (
                "the arguments changed after approval"
                if stop["kind"] == STEP_ARGS_MISMATCH
                else str(stop["content"].get("reason") or "blocked by the gate")
            )
            findings.append(f"the gate blocked the action ({reason}); nothing ran under this approval")
            return BLOCKED
        findings.append("no execution step follows the approval")
        return ACTION_WITHOUT_APPROVAL
    if not enough:
        findings.append(f"{needed} people had to approve; {min(len(people), len(names))} did")
        return APPROVALS_MISSING
    if max(entry["index"] for entry in response_items) > execution_item["index"]:
        findings.append("the approval response is after the execution in the chain")
        return ACTION_BEFORE_APPROVAL
    changes: dict[str, Any] = {}
    for answer in answers:
        changes.update(answer.get("changes") or {})
    expected = str(request.get("args_digest") or "")
    if changes:
        expected = args_digest(
            str(request.get("tool") or ""),
            apply_changes(request.get("args_display") or {}, changes),
        )
    actual = str(execution_item["content"].get("args_digest") or "")
    if not actual:
        findings.append("the record does not say which values it ran with, so no approval covers it")
        return ACTION_WITHOUT_APPROVAL
    if actual != expected:
        findings.append("arguments at execution differ from the approved arguments")
        return ARGS_CHANGED
    return APPROVED


def _witnessed_alone(
    entries: list[dict[str, Any]],
    request_id: str,
    permission: dict[str, Any],
    status: str,
    basis: str,
) -> tuple[str, str, bool, list[str]]:
    """Nobody answered this one, so there is no order to check. The witness still knows, on its
    own clock, whether the action was asked for while the permission was good."""
    ran = reports_about(entries, WITNESS_EXECUTED, request_id)
    if not ran:
        found = EXECUTION_NOT_WITNESSED if status == ALLOWED else status
        return found, basis, False, ["witness has no execution receipt for this request"]
    if len(ran) > 1:
        return APPROVAL_REUSED, basis, False, ["the same action was executed more than once (witness)"]
    # The first report about it: the one about the action itself can be sent late.
    heard = parse_time(_earliest_received([*reports_about(entries, WITNESS_REQUEST, request_id), *ran]))
    if heard is None:
        return status, "witness reports without received_at (not independent)", False, [
            "the witness log has no received_at for these reports; when it ran is not independently proven"
        ]
    basis = "witness received_at (independent)"
    ends = parse_time(permission["request"].get("expires_at"))
    if ends is not None and heard > ends + CLOCKS_DIFFER:
        return ACTION_WITHOUT_APPROVAL, basis, True, [
            f"the witness first heard of it on {heard.date()}, after the permission had ended ({ends.date()})"
        ]
    if permission["signed_at"] is not None and heard < permission["signed_at"] - CLOCKS_DIFFER:
        return ACTION_BEFORE_APPROVAL, basis, True, [
            f"the witness heard of it on {heard.date()}, before the permission was signed ({permission['signed_at'].date()})"
        ]
    return status, basis, True, []


def analyze(
    steps: list[dict[str, Any]],
    witness_entries: Iterable[dict[str, Any]] | None = None,
    *,
    registry: Any = None,
    sealing_key: str | None = None,
) -> dict[str, Any]:
    """Verify every pre-action approval recorded in a sealed run.

    ``witness_entries`` are the customer's received reports; when supplied,
    the order is decided by their ``received_at``, never by the vendor chain.
    """
    heard_about: dict[str, list[dict[str, Any]]] = {}
    for entry in witness_entries or []:
        heard_about.setdefault(str(entry.get("request_id") or ""), []).append(entry)
    registry = registry if registry is not None else _default_registry()
    indexed = list(enumerate(steps or []))
    repeated: set[str] = set()
    requests: dict[str, dict[str, Any]] = {}
    responses: dict[str, list[dict[str, Any]]] = {}
    executed: dict[str, list[dict[str, Any]]] = {}
    tool_calls: list[dict[str, Any]] = []
    blocked: dict[str, list[dict[str, Any]]] = {}
    checks: dict[str, dict[str, Any]] = {}
    ended: dict[str, dict[str, Any]] = {}

    for index, step in indexed:
        kind = _step_kind(step)
        content = _step_content(step)
        if kind == STEP_REQUEST:
            request_id = str(content.get("request_id") or "")
            if request_id in requests:
                if not _same_permission(requests[request_id]["content"], content):
                    repeated.add(request_id)
            else:
                requests[request_id] = {"index": index, "content": content, "step": step}
        elif kind == STEP_RESPONSE:
            request_id = str(content.get("request_id") or "")
            if request_id and isinstance(content.get("response"), dict):
                already = responses.setdefault(request_id, [])
                asked = (requests.get(request_id) or {}).get("content") or {}
                if asked.get("tool") == PERMISSION_TOOL and any(
                    entry["content"]["response"] == content["response"] for entry in already
                ):
                    continue  # written down again next to another action
                already.append({"index": index, "content": content, "step": step})
        elif kind == STEP_EXECUTED:
            request_id = str(content.get("request_id") or "")
            if request_id:
                executed.setdefault(request_id, []).append(
                    {"index": index, "content": content, "step": step}
                )
        elif kind in (STEP_BLOCKED, STEP_ARGS_MISMATCH):
            request_id = str(content.get("request_id") or "")
            if request_id:
                blocked.setdefault(request_id, []).append(
                    {"index": index, "kind": kind, "content": content}
                )
        elif kind == STEP_CHECK:
            checks.setdefault(str(content.get("request_id") or ""), content)
        elif kind == STEP_ENDED:
            ended.setdefault(
                str(content.get("request_id") or ""),
                {"index": index, "reason": str(content.get("reason") or "no reason given")},
            )
        elif kind == "tool.call":
            tool_calls.append({"index": index, "content": content, "step": step})

    for request_id in (*responses, *executed):  # an answer or an action without its request
        requests.setdefault(request_id, {"index": -1, "content": {}, "step": {}})

    results: list[dict[str, Any]] = []
    # Permissions first: the actions done under one lean on what is found here.
    permissions: dict[str, dict[str, Any]] = {}
    order = {request_id: position for position, request_id in enumerate(requests)}
    for request_id, item in sorted(
        requests.items(), key=lambda pair: pair[1]["content"].get("tool") != PERMISSION_TOOL
    ):
        request = item["content"]
        request_index = item["index"]
        entries = heard_about.get(request_id, [])
        findings: list[str] = []
        basis = "hash chain only (vendor-written, not independent)"
        independent = False
        response_items = responses.get(request_id) or []
        response_item = response_items[0] if response_items else None
        execution_item = _execution_of(request_id, request_index, executed, tool_calls)
        stops = blocked.get(request_id) or []
        try:
            status = _status_of(
                request,
                request_id in repeated,
                response_items,
                executed.get(request_id) or [],
                execution_item,
                stops,
                findings,
                registry=registry,
                sealing_key=sealing_key,
                check=checks.get(request_id),
                permissions=permissions,
            )
            answers = [
                _answer_of(entry["content"].get("response") or {}, registry) for entry in response_items
            ]
        except Exception:
            # Whoever sealed the file wrote these values. One that breaks the check
            # must show up as a problem, not make the approval disappear.
            status, answers = UNREADABLE, []
            findings.append("this approval holds a value that cannot be checked")

        names = " and ".join(str(a["approver"] or "unknown") for a in answers) or None
        permission = permissions.get(str(execution_item["content"].get("permission"))) if status == ALLOWED else None
        by_server = permission["by_server"] if permission else bool(answers) and all(
            answer.get("timed_by_server") and answer.get("server_public_key") == sealing_key
            for answer in answers
        )
        # Signed, but by a key the reader has not confirmed: say that, not "nobody allowed it".
        unconfirmed = (
            request.get("tool") == PERMISSION_TOOL
            and findings == [_NOT_PINNED]
            and len(answers) >= _approvals_needed(request)
        )
        if status == PERMISSION or unconfirmed:
            permissions[request_id] = {
                "confirmed": not unconfirmed,
                "request": request,
                "index": max(entry["index"] for entry in response_items),
                "signed_by": names,
                "signed_at": _signed_at(response_items),
                "by_server": by_server,
                "ended": ended.get(request_id),
            }
            if request_id in ended:
                findings.append(f"it was stopped: {ended[request_id]['reason']}")
        if by_server:
            basis = "recorded by the company's approvals server, not by the AI"

        # --- independent order from the customer's witness ---------------
        if response_item is not None:
            witness_request = reports_about(entries, WITNESS_REQUEST, request_id)
            witness_response = reports_about(entries, WITNESS_RESPONSE, request_id)
            witness_executed = reports_about(entries, WITNESS_EXECUTED, request_id)
            if status in _NOT_ABOUT_ORDER:
                # The order of reports cannot repair or explain these.
                pass
            elif witness_entries is not None and status == BLOCKED:
                if witness_executed:
                    status = ACTION_WITHOUT_APPROVAL
                    findings.append(
                        "the customer received an execution report for an approval the record shows blocked"
                    )
            elif witness_entries is not None:
                if len(witness_executed) > 1:
                    status = APPROVAL_REUSED
                    findings.append("the same approval was executed more than once (witness)")
                elif not witness_executed:
                    if status == APPROVED:
                        status = EXECUTION_NOT_WITNESSED
                    findings.append("witness has no execution receipt for this request")
                elif not witness_response:
                    status = ACTION_BEFORE_APPROVAL
                    findings.append(
                        "the customer received an execution report before any approval report"
                    )
                elif not witness_request:
                    if status == APPROVED:
                        status = EXECUTION_NOT_WITNESSED
                    findings.append("witness has no request receipt for this approval")
                else:
                    req_time = _earliest_received(witness_request)
                    resp_time = _approved_received(witness_response, _approvals_needed(request))
                    exe_time = _earliest_received(witness_executed)
                    if not (req_time and resp_time and exe_time):
                        # Reports are present but carry no receive time (e.g. a
                        # raw vendor export): the order is not independently known.
                        basis = "witness reports without received_at (not independent)"
                        findings.append(
                            "the witness log has no received_at for these reports; "
                            "approval order is not independently proven"
                        )
                    else:
                        basis = "witness received_at (independent)"
                        independent = True
                        if exe_time < resp_time:
                            status = ACTION_BEFORE_APPROVAL
                            findings.append(
                                "the customer received the execution report before the approval"
                            )
                        elif resp_time < req_time:
                            status = ACTION_BEFORE_APPROVAL
                            findings.append(
                                "the customer received the approval before the request"
                            )
        elif witness_entries is not None and status in (ALLOWED, ALLOWED_BY_UNKNOWN):
            given = permissions[str(execution_item["content"].get("permission"))]
            status, basis, independent, said = _witnessed_alone(entries, request_id, given, status, basis)
            findings.extend(said)

        # --- and whether it is the same decision -------------------------
        # A planted test comes from the approvals server and so does the signing of a permission.
        # The witness hears what the AI does, so it is never told about these two.
        witnessed = None
        if witness_entries is not None and request_id not in checks and request.get("tool") != PERMISSION_TOOL:
            given = permissions.get(str(execution_item["content"].get("permission"))) if execution_item else None
            try:
                witnessed = heard(
                    request,
                    [entry["content"].get("response") or {} for entry in response_items],
                    execution_item["content"] if execution_item else None,
                    entries,
                    needed=_approvals_needed(request),
                    allowed=(given["signed_at"], parse_time(given["request"].get("expires_at"))) if given else None,
                )
            except Exception:
                # The company writes these values, in the file and to the witness.
                witnessed = {"state": MISSING, "why": SAYS_TOO_LITTLE, "last_heard": None}
            if witnessed["state"] == DIFFERENT and status in (APPROVED, BLOCKED, ALLOWED, ALLOWED_BY_UNKNOWN):
                status = NOT_AS_WITNESSED
                findings.append(witnessed["why"])

        results.append(
            {
                "request_id": request_id,
                "tool": request.get("tool"),
                "status": status,
                "basis": basis,
                "independent": independent,
                "recorded_by_approvals_server": by_server,
                "approver": names,
                "answers": answers,
                **({"permission_signed_by": permission["signed_by"]} if permission else {}),
                **({"witness": witnessed} if witnessed else {}),
                "arguments_shown": request.get("args_display"),
                **({"buttons": buttons} if (buttons := button_words(request)) else {}),
                "approver_public_key": (
                    (response_item["content"].get("response") or {}).get("public_key")
                    if response_item
                    else None
                ),
                "approver_key_colocated": bool(
                    response_item["content"].get("approver_key_colocated")
                    if response_item
                    else False
                ),
                "request_index": request_index,
                "response_index": response_item["index"] if response_item else None,
                "execution_index": execution_item["index"] if execution_item else None,
                "findings": findings,
            }
        )

    results.sort(key=lambda item: order[item["request_id"]])
    clean = (APPROVED, CHAIN_ONLY, BLOCKED, PLANTED_CHECK, PERMISSION, ALLOWED)
    problems = [item for item in results if item["status"] not in clean]
    return {
        "status": "not_used" if not results else ("ok" if not problems else "problems"),
        "requests": results,
        "problems": len(problems),
        "independent": any(item["independent"] for item in results),
        "witness_checked": witness_entries is not None,
    }
