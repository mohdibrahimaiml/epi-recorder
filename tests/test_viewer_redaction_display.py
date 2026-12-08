"""The viewer shows redaction placeholders in a short, readable form.

A goal such as "Refund for priya@example.com" is sealed as
"Refund for ***REDACTED***:Email address:HMAC-SHA256:<64 hex>***". The viewer
used that whole string as the page title and in the Goal/Notes rows, which
made the title unreadable and pushed the page wider than the screen. The
sealed record is unchanged; only the display is shortened.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
APP_JS = (REPO / "web_viewer" / "app.js").read_text(encoding="utf-8")
HEX = "1d999175e0f5fa9df8fad1490593eab299d153d7e725988b683151732ca0475e"


def _helper_source() -> str:
    start = APP_JS.index("const REDACTION_PLACEHOLDER_RE")
    end = APP_JS.index("\n}\n", APP_JS.index("function shortRedactions")) + 3
    return APP_JS[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize(
    "raw,shown",
    [
        (
            f"Refund for ***REDACTED***:Email address:HMAC-SHA256:{HEX}***, IBAN "
            f"***REDACTED***:IBAN:HMAC-SHA256:{HEX}***",
            "Refund for [REDACTED: Email address], IBAN [REDACTED: IBAN]",
        ),
        # workflow_name is cut at 96 characters, so the hex can end early.
        (
            "Refund for ***REDACTED***:Email address:HMAC-SHA256:1d9991...",
            "Refund for [REDACTED: Email address]",
        ),
        ("Approve refund ORD-9001", "Approve refund ORD-9001"),
        ("", ""),
    ],
)
def test_short_redactions(raw, shown):
    script = _helper_source() + f"\nprocess.stdout.write(shortRedactions({json.dumps(raw)}));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert out.stdout == shown


def test_title_goal_and_notes_use_the_short_form():
    assert "headerTitle.textContent = shortRedactions(workflowName)" in APP_JS
    assert "document.title = shortRedactions(workflowName)" in APP_JS
    for name in ("goal", "notes"):
        assert f"${{esc(shortRedactions({name}))}}" in APP_JS
        # The full sealed value stays available as a tooltip.
        assert f'title="${{esc({name})}}"' in APP_JS


def test_context_values_wrap():
    css = (REPO / "web_viewer" / "styles.css").read_text(encoding="utf-8")
    block = re.search(r"\.context-val \{[^}]*\}", css).group(0)
    assert "overflow-wrap: anywhere" in block
