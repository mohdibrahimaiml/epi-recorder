"""The daily production smoke run must not be the first to notice a site change.

`.github/workflows/production-smoke.yml` fetches public pages and looks for a
phrase on each. When a PR edits a page and drops that phrase, the PR passes and
the scheduled run fails a day later (the /reviewers check looked for "4.9.0"
for days after #442 raised the minimum version). This test reads the same
checks and looks for each phrase in the page's source under `website/`, so the
PR that removes one fails instead.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "production-smoke.yml"
WEBSITE = ROOT / "website"

# check https://epilabs.org/<path> "needle"   or   '"needle"'
CHECK_LINE = re.compile(
    r"""^\s*check\s+(?P<url>https://epilabs\.org\S*)\s+(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)')\s*$"""
)
BARE_VERSION = re.compile(r"^\d+\.\d+(\.\d+)?$")


def _checks() -> list[tuple[str, str]]:
    found = []
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        match = CHECK_LINE.match(line)
        if match:
            needle = match.group("dq") if match.group("dq") is not None else match.group("sq")
            found.append((match.group("url"), needle))
    return found


def _source_for(url: str) -> Path:
    """The file under website/ that Cloudflare Pages serves for this URL."""
    path = urlsplit(url).path.lstrip("/")
    candidates = []
    if path == "" or path.endswith("/"):
        candidates.append(WEBSITE / path / "index.html")
    else:
        candidates += [WEBSITE / path, WEBSITE / f"{path}.html", WEBSITE / path / "index.html"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise AssertionError(f"no source file under website/ serves {url} (tried {candidates})")


CHECKS = _checks()


def test_workflow_still_has_its_page_checks():
    # Guards the parser: if the check() lines change shape, fail loudly rather
    # than pass with nothing checked.
    assert len(CHECKS) >= 6, f"expected the smoke workflow's page checks, found {CHECKS}"


@pytest.mark.parametrize("url,needle", CHECKS, ids=[url for url, _ in CHECKS])
def test_smoke_phrase_is_on_the_page(url: str, needle: str):
    source = _source_for(url)
    assert needle in source.read_text(encoding="utf-8"), (
        f"production smoke checks {url} for {needle!r}, but {source.relative_to(ROOT)} "
        "no longer contains it. Update the page or the check in "
        ".github/workflows/production-smoke.yml in the same PR."
    )


@pytest.mark.parametrize("url,needle", CHECKS, ids=[url for url, _ in CHECKS])
def test_smoke_phrase_is_not_a_version_number(url: str, needle: str):
    # A version number changes with every release and silently breaks the run.
    assert not BARE_VERSION.match(needle), (
        f"{url} is checked for the version {needle!r}; check a stable phrase instead"
    )
