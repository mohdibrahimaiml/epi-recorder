"""Declared capture scope — what the application said it intended to record.

A capture manifest can say what instrumentation *exists* and what this run
*observed*. Neither answers the question a reviewer actually asks: "was the
part of the application I care about inside the declared boundary?" That needs
the application owner to declare the boundary.

This module holds that declaration (sealed beside the artifact), normalises it,
and assesses it against observed evidence. Assessment is disclosure, not proof:
a declared surface that was never observed means the declaration was broader
than the run, not that evidence was lost.

Design contract: docs/rfcs/operation-identity-and-event-completeness.md (P1).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCOPE_SCHEME = "epi-capture-scope/v1"

#: Artifacts sealed at or after this spec version are expected to carry a
#: declaration. Older artifacts are never failed for lacking one.
SCOPE_ENFORCED_VERSION = "4.12.0"

SCOPE_SIDECAR = Path("artifacts") / "capture_scope.json"

SOURCE_NONE = "none"
SOURCE_CALLER = "caller"

VERDICT_UNKNOWN = "unknown"
VERDICT_CONSISTENT = "consistent_with_declaration"
VERDICT_UNMET = "declaration_unmet"
VERDICT_NOT_INSTRUMENTED = "declaration_not_instrumented"


def _version_tuple(value: Any) -> tuple[int, ...] | None:
    if not isinstance(value, str):
        return None
    parts: list[int] = []
    for chunk in value.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts) if parts else None


def is_scope_enforced(spec_version: Any) -> bool:
    """True when this artifact version is expected to declare a scope."""
    current = _version_tuple(spec_version)
    gate = _version_tuple(SCOPE_ENFORCED_VERSION)
    if current is None or gate is None:
        return False
    width = max(len(current), len(gate))
    current += (0,) * (width - len(current))
    gate += (0,) * (width - len(gate))
    return current >= gate


#: Surfaces a declaration may name. Kept explicit so a typo ("banana") fails
#: at record() time instead of silently producing an unmet declaration that a
#: reviewer cannot explain. Provider-specific custom surfaces are allowed with
#: the ``provider.`` prefix (the same shape manifest derivation emits).
KNOWN_SURFACES: tuple[str, ...] = (
    "openai.chat.completions",
    "anthropic.messages",
    "gemini.generate_content",
    "integration.langchain",
    "integration.langgraph",
    "integration.openai_agents",
    "integration.litellm",
    "integration.opentelemetry",
    "integration.guardrails",
    "integration.validators",
    "agent framework",
    "gateway./v1/chat/completions",
    "gateway./v1/messages",
    "gateway./capture/llm",
)


def valid_surface_names() -> list[str]:
    """The names a capture_scope declaration may use, stable order."""
    names = set(KNOWN_SURFACES)
    try:
        from epi_core.manifest import get_instrumented_surfaces

        for name in get_instrumented_surfaces():
            # The manifest aggregates integration class names; declarations use
            # the activation names (integration.langchain). Keep only names the
            # assessment can actually observe.
            if name.startswith("integration."):
                continue
            names.add(str(name))
    except Exception:
        pass
    return sorted(names)


#: Dotted families a declaration may use. Keeps typo rejection ("banana")
#: without forbidding legitimate sub-surfaces a framework reports.
_ALLOWED_PREFIXES: tuple[str, ...] = (
    "openai.",
    "anthropic.",
    "gemini.",
    "integration.",
    "gateway.",
    "provider.",
    "langchain.",
    "langgraph.",
    "litellm.",
    "guardrails.",
    "opentelemetry.",
    "agent.",
)


def _unknown_surfaces(surfaces: list[str]) -> list[str]:
    unknown: list[str] = []
    for surface in surfaces:
        if surface in KNOWN_SURFACES or surface.startswith(_ALLOWED_PREFIXES):
            continue
        # Already-canonical evidence shapes (capture_path:surface) are accepted
        # so a declaration can copy a value seen in `epi verify -v`.
        canonical = _canonical_surface(surface)
        if canonical in KNOWN_SURFACES or canonical.startswith(_ALLOWED_PREFIXES):
            continue
        unknown.append(surface)
    return unknown


def normalize_declaration(value: Any) -> dict[str, Any] | None:
    """Accept a list of surfaces or a declaration dict; return a sealed form.

    Returns ``None`` for malformed input rather than inventing a boundary.
    Raises ``ValueError`` for a surface name that cannot be observed, listing
    the valid names: an unknown name can never be satisfied, so accepting it
    would seal a declaration that is guaranteed to be misleading.
    """
    if value is None:
        return None

    if isinstance(value, (list, tuple)):
        surfaces = value
        exclusions: list[Any] = []
        enforcement = "self_attested"
    elif isinstance(value, dict):
        surfaces = value.get("declared") or value.get("surfaces") or []
        exclusions = value.get("exclusions") or []
        enforcement = str(value.get("enforcement") or "self_attested")
    else:
        return None

    if isinstance(surfaces, str):
        surfaces = [surfaces]
    if isinstance(exclusions, str):
        exclusions = [exclusions]
    if not isinstance(surfaces, (list, tuple)) or not isinstance(
        exclusions, (list, tuple)
    ):
        return None

    clean_surfaces = sorted({str(item) for item in surfaces if str(item).strip()})
    clean_exclusions = sorted({str(item) for item in exclusions if str(item).strip()})
    if not clean_surfaces:
        return None

    unknown = _unknown_surfaces(clean_surfaces)
    if unknown:
        valid = ", ".join(valid_surface_names())
        raise ValueError(
            f"Unknown capture surface(s): {', '.join(unknown)}. "
            f"Valid surfaces are: {valid}. "
            "Custom provider surfaces use the 'provider.<name>' form."
        )

    return {
        "scheme": SCOPE_SCHEME,
        "declaration_source": SOURCE_CALLER,
        "declared": clean_surfaces,
        "exclusions": clean_exclusions,
        "enforcement": enforcement,
    }


def write_declaration(source_dir: Path, declaration: dict[str, Any]) -> Path:
    """Seal the declaration in the workspace so packing carries it."""
    path = Path(source_dir) / SCOPE_SIDECAR
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(declaration, indent=2, sort_keys=True), encoding="utf-8"
    )
    return path


def read_declaration(source_dir: Path) -> dict[str, Any] | None:
    """Read and re-validate a sealed declaration; ``None`` when absent/bad."""
    path = Path(source_dir) / SCOPE_SIDECAR
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    if raw.get("scheme") != SCOPE_SCHEME:
        return None
    declared = raw.get("declared")
    if not isinstance(declared, list) or not declared:
        return None
    return {
        "scheme": SCOPE_SCHEME,
        "declaration_source": str(raw.get("declaration_source") or SOURCE_CALLER),
        "declared": [str(item) for item in declared],
        "exclusions": [str(item) for item in (raw.get("exclusions") or [])],
        "enforcement": str(raw.get("enforcement") or "self_attested"),
    }


def _canonical_surface(surface: str) -> str:
    """Strip the ``capture_path:`` prefix so declarations and evidence compare.

    Observed surfaces are ``"<capture_path>:<surface>"`` (for example
    ``sdk_wrapper:openai.chat.completions``); a caller declares the surface name.
    """
    return surface.split(":", 1)[1] if ":" in surface else surface


def assess_capture_scope(
    capture_manifest: dict | None,
    spec_version: Any = None,
) -> dict[str, Any]:
    """Assess a sealed declaration against what this run actually observed.

    Never raises: a missing or malformed declaration is reported as
    ``unknown``, which is the honest answer, not a failure.
    """
    enforced = is_scope_enforced(spec_version)
    observed: list[str] = []
    declared: list[str] = []
    exclusions: list[str] = []
    activated: list[str] = []
    surface_enforcement: dict[str, str] = {}
    source = SOURCE_NONE
    enforcement = "not_applicable"

    if isinstance(capture_manifest, dict):
        raw_observed = capture_manifest.get("active_surfaces") or []
        if isinstance(raw_observed, list):
            observed = sorted({str(item) for item in raw_observed if str(item)})
        raw_declared = capture_manifest.get("declared_surfaces") or []
        if isinstance(raw_declared, list):
            declared = sorted({str(item) for item in raw_declared if str(item)})
        raw_exclusions = capture_manifest.get("capture_exclusions") or []
        if isinstance(raw_exclusions, list):
            exclusions = sorted({str(item) for item in raw_exclusions if str(item)})
        raw_activated = capture_manifest.get("activated_surfaces") or []
        if isinstance(raw_activated, list):
            activated = sorted({str(item) for item in raw_activated if str(item)})
        raw_enforcement = capture_manifest.get("surface_enforcement") or {}
        if isinstance(raw_enforcement, dict):
            surface_enforcement = {
                str(key): str(value) for key, value in raw_enforcement.items()
            }
        source = str(capture_manifest.get("declaration_source") or SOURCE_NONE)
        enforcement = str(capture_manifest.get("enforcement") or "not_applicable")

    provenance_available = bool(activated)
    observed_canonical = {_canonical_surface(item) for item in observed}
    activated_canonical = {_canonical_surface(item) for item in activated}

    if source == SOURCE_NONE or not declared:
        return {
            "status": "unknown",
            "scheme": None,
            "declaration_source": SOURCE_NONE,
            "declared": [],
            "observed": observed,
            "activated": activated,
            "surface_enforcement": surface_enforcement,
            "provenance_available": provenance_available,
            "declared_not_observed": [],
            "declared_not_activated": [],
            "activated_not_observed": [],
            "observed_not_declared": [],
            "observed_not_activated": [],
            "exclusions": exclusions,
            "enforcement": enforcement,
            "verdict": VERDICT_UNKNOWN,
            "enforced": enforced,
        }

    declared_canonical = {_canonical_surface(item) for item in declared}

    declared_not_observed = [
        item for item in declared if _canonical_surface(item) not in observed_canonical
    ]
    observed_not_declared = [
        item for item in observed if _canonical_surface(item) not in declared_canonical
    ]
    # Provenance only exists for artifacts whose recorder reported activations.
    # Without it, abstain rather than accuse the declaration of not being wired.
    # Observed evidence proves the surface ran, even when the activation
    # registry (process-global, and blind to manual/agent steps) does not list
    # it. Only a surface that is neither activated nor observed is "not
    # instrumented".
    declared_not_activated = (
        [
            item
            for item in declared
            if _canonical_surface(item) not in activated_canonical
            and _canonical_surface(item) not in observed_canonical
        ]
        if provenance_available
        else []
    )
    activated_not_observed = [
        item for item in activated if _canonical_surface(item) not in observed_canonical
    ]
    observed_not_activated = (
        [
            item
            for item in observed
            if _canonical_surface(item) not in activated_canonical
        ]
        if provenance_available
        else []
    )

    if declared_not_activated:
        verdict = VERDICT_NOT_INSTRUMENTED
    elif declared_not_observed:
        verdict = VERDICT_UNMET
    else:
        verdict = VERDICT_CONSISTENT

    return {
        "status": "declared",
        "scheme": SCOPE_SCHEME,
        "declaration_source": source,
        "declared": declared,
        "observed": observed,
        "activated": activated,
        "surface_enforcement": surface_enforcement,
        "provenance_available": provenance_available,
        "declared_not_observed": declared_not_observed,
        "declared_not_activated": declared_not_activated,
        "activated_not_observed": activated_not_observed,
        "observed_not_declared": observed_not_declared,
        "observed_not_activated": observed_not_activated,
        "exclusions": exclusions,
        "enforcement": enforcement,
        "verdict": verdict,
        "enforced": enforced,
    }
