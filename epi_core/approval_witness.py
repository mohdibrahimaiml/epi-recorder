"""What an outside witness heard about one signed decision, next to what the file says.

A file can be made again later, with another amount or another answer. What somebody outside
received when it happened cannot. ``website/js/decisions.js`` has the same rules for a reader
without Python, and ``tests/test_decisions_js.py`` holds the two together.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

SAME, DIFFERENT, MISSING = "same", "different", "missing"
SAYS_TOO_LITTLE = "what the witness heard does not say enough to compare it"

_NEVER = datetime.max.replace(tzinfo=timezone.utc)


def reports_about(entries: Iterable[dict[str, Any]], kind: str, request_id: str) -> list[dict[str, Any]]:
    """The reports of one kind about one decision. When the network drops, the same report is sent
    again and arrives twice, word for word. That is one report."""
    found: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if str(entry.get("type") or "") == kind and str(entry.get("request_id") or "") == request_id:
            said = {key: value for key, value in entry.items() if key != "received_at"}
            found.setdefault(json.dumps(said, sort_keys=True, default=str), entry)
    return list(found.values())


def heard(
    request: dict[str, Any],
    answers: list[dict[str, Any]],
    done: dict[str, Any] | None,
    entries: Iterable[dict[str, Any]],
    *,
    needed: int = 1,
    allowed: tuple[datetime | None, datetime | None] | None = None,
) -> dict[str, Any]:
    """``state`` is "same", "different" (do not rely on it) or "missing" (never reported, or only in
    part), with the reason in ``why``. ``allowed`` is from when to when a signed permission counted,
    for an action that the AI did alone."""
    from epi_core import pre_action as pa

    request_id, entries = str(request.get("request_id") or ""), list(entries)
    asked, said, ran = (
        sorted(reports_about(entries, kind, request_id), key=_received)
        for kind in (pa.WITNESS_REQUEST, pa.WITNESS_RESPONSE, pa.WITNESS_EXECUTED)
    )
    told = [*asked, *said, *ran]
    signed = [pa.response_signature_hash(answer) for answer in answers]
    last = max((str(entry.get("received_at") or "") for entry in told), default="") or None

    def result(state: str, why: str | None = None) -> dict[str, Any]:
        return {"state": state, "why": why, "last_heard": last}

    def says(entry: dict[str, Any], field: str) -> bool:
        return entry.get(field) not in (None, "")

    def other(entry: dict[str, Any], field: str, known: list[Any]) -> bool:
        return says(entry, field) and entry[field] not in known

    if not told:
        return result(MISSING, "the witness never heard of this decision")
    # The fingerprint of what this file asks, not the one it claims for that.
    question = pa.request_digest(request)
    if any(other(entry, "request_digest", [question]) for entry in told):
        return result(DIFFERENT, "the witness heard another question")
    if any(other(entry, "signature_hash", signed) for entry in said):
        return result(DIFFERENT, "the witness heard an answer that is not in this file")
    if len(ran) > 1:
        return result(DIFFERENT, "the witness heard that it ran more than once")
    if ran and done is None:
        return result(DIFFERENT, "the witness heard that it ran, and the file does not say so")
    # Older software reports the values that were asked for, also when the person changed one. The
    # answer it names is what fixes the values: it signs every change.
    if ran and other(ran[0], "args_digest", [(done or {}).get("args_digest"), request.get("args_digest")]):
        return result(DIFFERENT, "the witness heard that it ran with other values")
    if ran and signed and other(ran[0], "response_signature_hash", signed):
        return result(DIFFERENT, "the witness heard that it ran under another answer")
    if ran and signed and not said:
        return result(DIFFERENT, "the witness heard that it ran, but never heard an answer")
    if ran and said and _received(ran[0]) < _received(said[min(needed, len(said)) - 1]):
        return result(DIFFERENT, "the witness heard that it ran before it heard the answer")
    if said and asked and _received(said[0]) < _received(asked[0]):
        return result(DIFFERENT, "the witness heard the answer before the question")
    if ran and allowed:
        first, (start, end) = min(map(_received, [*asked, *ran])), allowed
        if first != _NEVER and end and first > end + pa.CLOCKS_DIFFER:
            return result(DIFFERENT, "the witness first heard of it after the permission had ended")
        if start and first < start - pa.CLOCKS_DIFFER:
            return result(DIFFERENT, "the witness heard of it before the permission was signed")
    if not asked:
        return result(MISSING, "the witness never heard the question")
    if len(said) < len(signed):
        return result(MISSING, "the witness never heard the answer")
    if done is not None and not ran:
        return result(MISSING, "the witness never heard that it ran")
    # A report that does not say what it is about, or a log without times, proves nothing.
    names = [(told, "request_digest"), (said, "signature_hash"), (ran, "args_digest"), (told, "received_at")]
    names += [(ran, "response_signature_hash")] if signed else []
    if any(not says(entry, field) for some, field in names for entry in some):
        return result(MISSING, SAYS_TOO_LITTLE)
    return result(SAME)


def _received(entry: dict[str, Any]) -> datetime:
    from epi_core.pre_action import parse_time

    return parse_time(entry.get("received_at")) or _NEVER
