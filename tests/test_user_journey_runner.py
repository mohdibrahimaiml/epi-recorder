"""The user-journey runner must build valid pip requirements for any --spec.

Found by the QA pass: `--spec "epi-recorder==4.12.5"` produced
`epi-recorder==4.12.5[openai,...]`, which pip rejects, so the extras and the
integration checks were skipped and the baseline report was wrong.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "user_journey" / "run.py"


@pytest.fixture(scope="module")
def runner():
    spec = importlib.util.spec_from_file_location("user_journey_run", RUNNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(spec.name, None)


@pytest.mark.parametrize(
    "spec,expected",
    [
        ("epi-recorder", "epi-recorder[openai,mcp]"),
        ("epi-recorder==4.12.5", "epi-recorder[openai,mcp]==4.12.5"),
        ("epi-recorder>=4.12,<5", "epi-recorder[openai,mcp]>=4.12,<5"),
        ("epi-recorder[openai]==4.12.5", "epi-recorder[openai,mcp]==4.12.5"),
    ],
)
def test_extras_go_before_the_version(runner, spec, expected):
    assert runner.with_extras(spec, "openai,mcp") == expected


def test_local_checkout_path_gets_extras(runner, tmp_path):
    assert runner.with_extras(str(tmp_path), "mcp") == f"{tmp_path}[mcp]"
