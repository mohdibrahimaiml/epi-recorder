"""Extras that install FastAPI must agree on the OpenTelemetry bound.

FastAPI's built-in telemetry calls ``opentelemetry.get_logger`` positionally;
OpenTelemetry 1.46 made those arguments keyword-only, so every request raises
``TypeError`` in an environment without the bound. Two different extras install
FastAPI — ``dev`` (the Windows installer build) and ``test`` (the release gate) —
and a bound in only one of them shipped 4.12.4 to PyPI while its installer build
failed. Keep them identical and keep the upper bound.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"


def _extras() -> dict[str, list[str]]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return data["project"]["optional-dependencies"]


def _specifier(extra: list[str], package: str) -> str | None:
    for requirement in extra:
        name = requirement.split(";")[0]
        for separator in (">=", "==", "~=", "<", ">"):
            if separator in name:
                name = name.split(separator)[0]
                break
        if name.strip().lower() == package:
            return requirement.strip()
    return None


def _fastapi_extras() -> dict[str, list[str]]:
    return {
        name: requirements
        for name, requirements in _extras().items()
        if _specifier(requirements, "fastapi")
    }


def test_some_extra_installs_fastapi() -> None:
    # If this ever becomes empty the guard below would otherwise pass silently.
    assert _fastapi_extras(), "no extra installs fastapi; update this test"


@pytest.mark.parametrize("package", ["opentelemetry-api", "opentelemetry-sdk"])
def test_fastapi_extras_bound_opentelemetry(package: str) -> None:
    extras = _fastapi_extras()
    declared = {}
    for name, requirements in extras.items():
        specifier = _specifier(requirements, package)
        assert specifier is not None, (
            f"the {name!r} extra installs fastapi but does not constrain {package}; "
            "OpenTelemetry 1.46 breaks FastAPI's telemetry"
        )
        assert "<" in specifier, (
            f"the {name!r} extra has an open-ended {package} requirement ({specifier!r}); "
            "it must carry the upper bound"
        )
        declared[name] = specifier

    assert len(set(declared.values())) == 1, (
        "extras that install fastapi must use the same OpenTelemetry bound; "
        f"found {declared}"
    )


def _floor(specifier: str) -> tuple[int, ...]:
    part = specifier.split(">=", 1)[1].split(",", 1)[0]
    return tuple(int(x) for x in part.strip().strip('"').split("."))


def _cap(specifier: str) -> tuple[int, ...]:
    part = specifier.split("<", 1)[1].split(",", 1)[0]
    return tuple(int(x) for x in part.strip().strip('"').split("."))


@pytest.mark.parametrize("package", ["opentelemetry-api", "opentelemetry-sdk"])
def test_opentelemetry_146_needs_fastapi_0167(package: str) -> None:
    # FastAPI fixed its positional get_logger call in 0.167. An extra that
    # admits OpenTelemetry 1.46 must not admit an older FastAPI.
    for name, requirements in _fastapi_extras().items():
        otel = _specifier(requirements, package)
        fastapi = _specifier(requirements, "fastapi")
        assert otel is not None and fastapi is not None
        if _cap(otel) > (1, 46):
            assert _floor(fastapi) >= (0, 167, 0), (
                f"the {name!r} extra allows {package} 1.46 with {fastapi!r}; "
                "FastAPI before 0.167 breaks on OpenTelemetry 1.46"
            )
