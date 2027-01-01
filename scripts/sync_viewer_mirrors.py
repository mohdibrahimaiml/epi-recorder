"""Single-source sync for the browser viewer JS mirrors.

Canonical source: web_viewer/app.js
Mirrors (deployed sites): site/viewer/app.js, website/viewer/app.js,
    epi-official/viewer/app.js, verify_portal/static/viewer/app.js

The packed/embedded viewer already reads only the canonical copy
(epi_core.viewer_assets.load_viewer_assets); these mirrors exist for the
hosted sites and must stay byte-identical. Run after any web_viewer change:

    python scripts/sync_viewer_mirrors.py        # copy canonical -> mirrors
    python scripts/sync_viewer_mirrors.py --check  # CI: fail if diverged

The mirror list must cover every path asserted by
tests/test_viewer_utf8_manifest.py::test_viewer_mirrors_match_canonical —
a mirror that is not synced here is a mirror that silently diverges.

It also copies the check of the steps ("steps: begin" to "steps: end") from
website/js/epi-verify-core.js into epi_viewer_static/crypto.js, so that the page
inside a file and the website give the same answer about it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CANONICAL = REPO / "web_viewer" / "app.js"
MIRRORS = [
    REPO / "site" / "viewer" / "app.js",
    REPO / "website" / "viewer" / "app.js",
    REPO / "epi-official" / "viewer" / "app.js",
    REPO / "verify_portal" / "static" / "viewer" / "app.js",
]
STEPS_SOURCE = REPO / "website" / "js" / "epi-verify-core.js"
STEPS_COPY = REPO / "epi_viewer_static" / "crypto.js"
_STEPS = re.compile(r"/\* steps: begin\n.*?/\* steps: end \*/\n", re.DOTALL)


def _with_steps_block() -> str:
    """crypto.js as it should be, with the step check of epi-verify-core.js in it."""
    block = _STEPS.search(STEPS_SOURCE.read_text(encoding="utf-8")).group()
    return _STEPS.sub(lambda _: block, STEPS_COPY.read_text(encoding="utf-8"))


def check() -> list[str]:
    canonical = CANONICAL.read_text(encoding="utf-8")
    diverged = [str(m) for m in MIRRORS if m.read_text(encoding="utf-8") != canonical]
    if STEPS_COPY.read_text(encoding="utf-8") != _with_steps_block():
        diverged.append(str(STEPS_COPY))
    return diverged


def sync() -> list[str]:
    canonical = CANONICAL.read_bytes()
    updated = []
    for mirror in MIRRORS:
        if not mirror.exists() or mirror.read_bytes() != canonical:
            mirror.parent.mkdir(parents=True, exist_ok=True)
            mirror.write_bytes(canonical)
            updated.append(str(mirror))
    if STEPS_COPY.read_text(encoding="utf-8") != (text := _with_steps_block()):
        STEPS_COPY.write_text(text, encoding="utf-8")
        updated.append(str(STEPS_COPY))
    return updated


def main(argv: list[str]) -> int:
    if "--check" in argv:
        diverged = check()
        if diverged:
            print("Viewer mirrors diverged from web_viewer/app.js:")
            for path in diverged:
                print(f"  - {path}")
            print("Run: python scripts/sync_viewer_mirrors.py")
            return 1
        print("Viewer mirrors in sync.")
        return 0
    updated = sync()
    if updated:
        print("Synced viewer mirrors:")
        for path in updated:
            print(f"  - {path}")
    else:
        print("Viewer mirrors already in sync.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
