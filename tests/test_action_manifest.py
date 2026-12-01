"""The Marketplace action in action.yml must stay loadable and installable.

Two things broke the published action and are guarded here:

  - `pip install .` installed the *caller's* project. A root action never has
    its own repository in the workspace, so epi-recorder has to come from PyPI.
  - the file ended after `- name: Generate evidence` with no `run:` and no
    `shell:`, so GitHub could not load the action at all.

Also guarded: the pinned default version must equal the released version, and no
`inputs.*` value may be interpolated straight into a `run:` script, where a
crafted input would be shell code.

Deliberately stdlib-only (no pyyaml), like tests/test_publish_workflow.py, so it
also runs in the Windows-installer release gate.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ACTION = REPO / "action.yml"


def _text() -> str:
    assert ACTION.is_file(), "action.yml missing: the Marketplace action cannot be published"
    return ACTION.read_text(encoding="utf-8")


def _project_version() -> str:
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["version"]


def _steps() -> list[str]:
    """Split the composite's step list into per-step blocks."""
    text = _text()
    assert "runs:" in text and "using: 'composite'" in text, "must stay a composite action"
    body = text.split("runs:", 1)[1]
    parts = re.split(r"\n(?=    - name:)", body)
    return [p for p in parts if p.lstrip().startswith("- name:")]


def test_every_step_is_executable():
    steps = _steps()
    assert len(steps) >= 2, "expected an install step and a pytest step"
    for step in steps:
        name = step.splitlines()[0].strip()
        assert "run:" in step or "uses:" in step, f"{name}: no run or uses"
        if "run:" in step:
            assert "shell:" in step, f"{name}: a run step without shell: cannot load"


def _scripts() -> list[str]:
    """Return the bash body of every `run:` block, ignoring comments."""
    scripts: list[str] = []
    lines = _text().splitlines()
    index = 0
    while index < len(lines):
        match = re.match(r"^(\s*)run:\s*\|\s*$", lines[index])
        if not match:
            index += 1
            continue
        indent = len(match.group(1))
        body: list[str] = []
        index += 1
        while index < len(lines):
            line = lines[index]
            if line.strip() and len(line) - len(line.lstrip()) <= indent:
                break
            body.append(line)
            index += 1
        scripts.append("\n".join(body))
    return scripts


def test_installs_from_pypi_not_from_the_checkout():
    scripts = _scripts()
    assert scripts, "the action has no run steps"
    for script in scripts:
        assert "pip install ." not in script, "installs the caller's project, not epi-recorder"
    installs = [s for s in scripts if "pip install" in s]
    assert installs, "no step installs epi-recorder"
    assert any("epi-recorder==" in s for s in installs), "must pin a published version"
    assert "EPI_VERSION" in _text(), "the version must arrive through env, not the script"


def test_default_version_matches_the_release():
    default = re.search(r"epi-version:.*?default:\s*'([0-9][^']*)'", _text(), re.S)
    assert default, "epi-version has no default"
    assert default.group(1) == _project_version(), (
        f"action installs {default.group(1)}, this release is {_project_version()}"
    )


def test_no_input_is_interpolated_into_a_script():
    for line in _text().splitlines():
        if line.strip().startswith("run:"):
            assert "${{ inputs." not in line, f"input interpolated into a run script: {line}"
    # Inputs reach the shell as environment variables instead.
    for name in ("EPI_VERSION", "EPI_DIR", "EPI_ON_PASS", "EPI_PYTEST_ARGS"):
        assert name in _text(), f"{name} missing: the step has nothing to read"


def test_records_failure_evidence_before_failing():
    body = "\n".join(_steps())
    assert "--epi" in body and "--epi-dir" in body
    assert "--epi-on-pass" in body, "epi-on-pass input does nothing"
    assert "exit \"$status\"" in body or "exit $status" in body, (
        "a failing test must still fail the job"
    )
    assert "evidence-count" in body, "output evidence-count is never set"
