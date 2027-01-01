"""Whether the steps of a file are the steps that were sealed.

Right file hashes are not enough. Whoever seals a file writes those too, so a file can be sealed
with steps that are swapped, missing or not linked, and every hash still fits. The seal says more
about the steps than one hash: how many there are, how each follows from the one before, and that
they are in order. This module compares the steps with all of that.

It is the only place that does. ``EPIContainer.verify_integrity``, the yes or no that every command
asks for, and ``epi verify``, which also shows the details, both get their answer here. The browser
pages do the same in ``website/js/epi-verify-core.js`` and ``epi_viewer_static/crypto.js``.

Nothing here opens a file or prints: the caller brings the bytes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter

from epi_core.schemas import ManifestModel, StepModel
from epi_core.serialize import canonical_format_for, hash_normalized_dict, model_dict_for_hash

# What the first step carries where the others carry the hash of the step before.
_FIRST = (None, "CHAIN_START")

# In the content of a step whose time somebody else told: a sealed chat, an imported log.
_TOLD_BY_OTHERS = ("_epi_provenance", "_epi_import")

_READ_TIME = TypeAdapter(datetime).validate_python
_NO_TIME = datetime.min.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class StepCheck:
    """What the check of the steps found. ``problem`` says it in one sentence, or is empty."""

    links_ok: bool = False
    link_breaks: tuple[str, ...] = ()
    # False: no step carries a link (an old file), so nothing in it proves the order.
    links_present: bool = True
    in_order: bool = True
    hash_ok: bool = True
    number_ok: bool = True
    # True: the number is the old miscount, see match_seal.
    old_miscount: bool = False
    problem: str = ""

    @property
    def fit_the_seal(self) -> bool:
        """The part that ``epi verify`` counts into ``facts.integrity_ok``."""
        return self.links_ok and self.hash_ok and self.number_ok

    @property
    def ok(self) -> bool:
        return self.fit_the_seal and self.in_order

    def facts(self) -> dict[str, bool]:
        """The facts for :func:`epi_core.trust.create_verification_report`."""
        return {
            "chain_ok": self.links_ok,
            "chain_present": self.links_present,
            "sequence_ok": self.in_order,
            "step_count_legacy_miscount": self.old_miscount,
        }


def verify_links(steps: list[dict], spec_version: str | None = None) -> tuple[bool, list[str]]:
    """
    Verify the prev_hash cryptographic chain in a list of steps.

    Dispatch by manifest spec_version via serialize.canonical_format_for —
    the same function the sign path uses. No trial, one path per artifact.

    Genesis contract (strict): index 0 must carry None or "CHAIN_START" —
    there is no previous step to link to. A genesis marker at index > 0
    means the chain was restarted (possible truncation) and is reported as
    a break. Steps without any hash are skipped ONLY for pre-chain
    artifacts where no step carries a verifiable link at all.
    """
    fmt = canonical_format_for(spec_version)

    if not steps:
        return True, []

    if len(steps) == 1:
        # A single step has no link to check. Read the raw dict (no model
        # parse: minimal producers like the browser pack script omit fields
        # such as kind) and enforce only the genesis contract.
        first = steps[0] if isinstance(steps[0], dict) else {}
        if first.get("prev_hash") not in _FIRST:
            return False, ["step 0: invalid genesis marker (expected CHAIN_START)"]
        return True, []

    try:
        breaks: list[str] = []
        models = [StepModel(**s) for s in steps]

        if models[0].prev_hash not in _FIRST:
            breaks.append("step 0: invalid genesis marker (expected CHAIN_START)")

        if all(m.prev_hash is None for m in models):
            # Pre-chain artifact: no step carries any link at all, so there is nothing to
            # check. links_present says so, and `epi verify` prints a note about it.
            return True, []

        for i in range(1, len(models)):
            claimed = models[i].prev_hash
            if claimed in _FIRST:
                breaks.append(f"step {i}: chain restarted with genesis marker (possible truncation)")
                continue
            if claimed != hash_normalized_dict(model_dict_for_hash(models[i - 1]), fmt):
                breaks.append(f"step {i}: prev_hash mismatch")
        return not breaks, breaks
    except (ValueError, TypeError) as exc:
        # Malformed steps must fail loudly — a silent True here would let a
        # corrupted steps.jsonl verify clean. (Old CBOR-hash mismatches surface
        # as normal "prev_hash mismatch" breaks above, not as exceptions.)
        return False, [f"chain verification error: malformed step ({exc})"]
    except Exception as exc:  # noqa: BLE001
        # Unexpected error: do not silently pass — report it as a chain break
        # so operators are aware something went wrong during chain validation.
        return False, [f"chain verification error: {exc}"]


def links_present(steps: list[dict]) -> bool:
    """True when the steps carry at least one prev_hash link.

    A file with no links at all is a *pre-chain* artifact: the chain check
    passes vacuously, so nothing in it proves the recorded order. Fewer than
    two steps cannot be reordered, so there is nothing to prove either way.
    """
    if len(steps) < 2:
        return True
    return any(isinstance(s, dict) and s.get("prev_hash") not in _FIRST for s in steps)


def _is_earlier(stamp: Any, before: Any) -> bool:
    """Is ``stamp`` earlier than ``before``, both as it is written and as a moment in time?

    One of the two is not enough. As text, ``09:00:00.5Z`` comes before ``09:00:00Z``. As a moment,
    ``09:00+02:00`` comes before ``08:00Z``, and the gateway sorts its events as text.
    """
    try:
        if not stamp < before:
            return False
    except TypeError:
        pass  # a number and a text: only the moments can be compared
    return _moment(stamp) < _moment(before)


def _moment(stamp: Any) -> datetime:
    when = _READ_TIME(stamp) if stamp != "" else _NO_TIME
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def order_problem(steps: list[dict]) -> str:
    """Why the steps are not in order, or "" when they are.

    They count 0, 1, 2 and so on, and the recorder's clock never runs backwards. The times of a
    sealed chat or an imported log do not count: somebody else told them, and a step that came
    without one got the moment it was received. They can go back in a file that nobody touched.

    Raises on a malformed step; the caller must read that as a failed check, not a pass.
    """
    # A list that starts at 5 counts on without a gap, but its beginning is missing.
    if [step.get("index", 0) for step in steps] != list(range(len(steps))):
        return "The steps are not numbered 0, 1, 2 and so on: a step is missing or in another place"
    last_time = last_count = None
    for number, step in enumerate(steps):
        content = step.get("content", {})
        if not isinstance(content, dict):
            raise ValueError("the content of a step is not an object")
        if any(mark in content for mark in _TOLD_BY_OTHERS):
            continue
        count, stamp = content.get("timestamp_ns"), step.get("timestamp") or ""
        if count is not None:
            earlier = last_count is not None and count < last_count
            last_count = count
        else:
            earlier = last_time is not None and _is_earlier(stamp, last_time)
            last_time = stamp
        if earlier:
            return f"Step {number} has an earlier time than a step before it"
    return ""


def match_seal(
    manifest: ManifestModel, steps: list[dict], raw: bytes | None, execution: Mapping[str, Any]
) -> tuple[bool, bool, bool]:
    """Compare the steps with what was signed about them: their hash and their number.

    ``raw`` is ``steps.jsonl`` as it lies in the file, or None when the file has none.
    Returns (hash is right, number is right, the number was an old miscount).
    """
    hash_ok = True
    claimed_hash = execution.get("steps_hash") or (manifest.trust or {}).get("steps_hash")
    if claimed_hash:
        hash_ok = raw is not None and hashlib.sha256(raw).hexdigest() == claimed_hash

    # AUD-CO-02: Step Count Attestation
    # Only checked when the manifest has total_steps set (new artifacts).
    # Old artifacts without total_steps are silently skipped.
    claimed = manifest.total_steps
    if claimed is None or len(steps) == claimed:
        return hash_ok, True, False
    if hash_ok and raw is not None:
        # Legacy miscount (pre-QA-009 writers): the signed total_steps was
        # computed with str.splitlines(), which also splits on
        # U+2028/U+2029/U+0085 inside step text. steps.jsonl is hash-covered
        # above, so the legacy count is a fixed function of signed bytes —
        # accepting an exact match cannot hide added/removed steps.
        text = raw.decode("utf-8", errors="replace")
        if sum(1 for line in text.splitlines() if line.strip()) == claimed:
            return hash_ok, True, True
    return hash_ok, False, False


def check_steps(
    manifest: ManifestModel, steps: list[dict], raw: bytes | None, execution: Mapping[str, Any]
) -> StepCheck:
    """All the checks above in one answer. Never raises: a check that could not run is not a pass."""
    try:
        links_ok, breaks = verify_links(steps, manifest.spec_version)
        disorder = order_problem(steps)
        hash_ok, number_ok, old_miscount = match_seal(manifest, steps, raw, execution)
    except Exception as exc:  # noqa: BLE001
        why = f"The steps could not be checked ({exc})"
        return StepCheck(link_breaks=(why,), hash_ok=False, number_ok=False, problem=why)

    if not number_ok:
        problem = f"The seal counts {manifest.total_steps} steps, and the file has {len(steps)}"
    elif not hash_ok:
        problem = "The steps are not the ones that were sealed: their hash is different"
    elif not links_ok:
        problem = f"The steps do not follow from each other ({breaks[0]})"
    else:
        problem = disorder
    return StepCheck(
        links_ok=links_ok,
        link_breaks=tuple(breaks),
        links_present=links_present(steps),
        in_order=not disorder,
        hash_ok=hash_ok,
        number_ok=number_ok,
        old_miscount=old_miscount,
        problem=problem,
    )
