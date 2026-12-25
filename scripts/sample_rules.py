"""The company rules the insurance samples are checked against.

The samples are sealed from an empty folder that holds only these rules. Before,
they picked up whatever `epi_policy.json` happened to lie in the current folder,
and an insurance record was published with a rule from a bottling line in it.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

CLAIMS_RULES = {
    "policy_format_version": "2.0",
    "policy_id": "claims-rules",
    "system_name": "claims",
    "system_version": "1.0",
    "policy_version": "1.4",
    "rules": [
        {
            "id": "R-WORDING",
            "name": "Read the policy wording before a denial",
            "severity": "high",
            "description": "The policy wording has to be looked up before a claim is denied.",
            "type": "sequence_guard",
            "required_before": "deny_claim",
            "must_call": "check_policy",
        },
        {
            "id": "R-LIMIT",
            "name": "A payment above $15,000 needs a second approval",
            "severity": "high",
            "description": "A payment above $15,000 needs a second approval first.",
            "type": "threshold_guard",
            "threshold_value": 15000,
            "threshold_field": "payable_usd",
            "required_action": "second_approval",
        },
    ],
}


@contextlib.contextmanager
def clean_folder(rules: dict | None = CLAIMS_RULES) -> Iterator[Path]:
    """Seal from an empty folder, with these rules and no others."""
    before = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="epi_sample_") as folder:
        if rules is not None:
            (Path(folder) / "epi_policy.json").write_text(json.dumps(rules, indent=2), encoding="utf-8")
        os.chdir(folder)
        try:
            yield Path(folder)
        finally:
            os.chdir(before)
