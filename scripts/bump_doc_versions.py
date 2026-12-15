#!/usr/bin/env python3
"""Set the "current version" header of every product doc to pyproject's version.

Product docs open with a line such as ``**Product version:** 4.12.5.`` (or a
banner followed by ``Product version 4.12.5.``). These
headers had to be bumped by hand at each release, and missed ones only showed up
as drift weeks later. Run this in the release PR, right after bumping
``pyproject.toml``:

    python scripts/bump_doc_versions.py          # rewrite headers to pyproject's version
    python scripts/bump_doc_versions.py --check  # list headers that disagree (exit 1)

Only the header forms below are touched. Version numbers in the body of a doc
(history, "files sealed by 4.12.5 still verify", changelogs) are never changed.
Spec and standards documents keep their own document versions; only their
``Product version`` line follows the product.

``tests/test_doc_versions.py`` runs the check, so a release PR that bumps
``pyproject.toml`` without this fails.
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = r"4\.\d+\.\d+"

# (pattern, applies to spec/standards documents too)
HEADER_PATTERNS: list[tuple[re.Pattern[str], bool]] = [
    (re.compile(rf"^(\*\*Product version:\*\*\s*)({V})", re.M), True),
    (re.compile(rf"^(\*\*Version:\*\*\s*)({V})", re.M), False),
    (re.compile(rf"^(\*\*Version:\*\*[^\n]*\(epi-recorder\s+)({V})(\))", re.M), True),
    (re.compile(rf"\A(# [^\n]*\(v)({V})(\))", re.M), True),
    # Mid-line form used after a banner: "**Legacy …** Product version 4.12.5."
    (re.compile(rf"((?<![*\w])Product version\s+)({V})"), True),
]
DOC_GLOBS = ["docs/**/*.md", "SUPPORT.md"]
OWN_VERSION_DIRS = ("docs/spec/", "docs/standards/", "docs/rfcs/", "docs/internal/")


def project_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def doc_files() -> list[Path]:
    files: set[Path] = set()
    for pattern in DOC_GLOBS:
        files.update(ROOT.glob(pattern))
    return sorted(f for f in files if f.is_file())


def headers(path: Path) -> list[tuple[re.Pattern[str], re.Match[str]]]:
    rel = path.relative_to(ROOT).as_posix()
    own_version = rel.startswith(OWN_VERSION_DIRS)
    text = path.read_text(encoding="utf-8")
    head = "\n".join(text.splitlines()[:8])  # headers live at the top
    found = []
    for pattern, everywhere in HEADER_PATTERNS:
        if own_version and not everywhere:
            continue
        found += [(pattern, m) for m in pattern.finditer(head)]
    return found


def mismatches(version: str) -> list[str]:
    out = []
    for path in doc_files():
        for _pattern, m in headers(path):
            if m.group(2) != version:
                out.append(f"{path.relative_to(ROOT).as_posix()}: {m.group(0).strip()}")
    return out


def bump(version: str) -> list[str]:
    changed = []
    for path in doc_files():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        head, rest = "\n".join(lines[:8]), "\n".join(lines[8:])
        new_head = head
        for pattern, m in headers(path):
            new_head = pattern.sub(lambda mm: mm.group(1) + version + (mm.group(3) if mm.lastindex == 3 else ""),
                                   new_head)
        if new_head != head:
            path.write_text(new_head + ("\n" + rest if len(lines) > 8 else ""), encoding="utf-8")
            changed.append(path.relative_to(ROOT).as_posix())
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only list headers that disagree with pyproject")
    args = ap.parse_args(argv)
    version = project_version()
    if args.check:
        bad = mismatches(version)
        for line in bad:
            print(line)
        print(f"{len(bad)} doc header(s) disagree with pyproject {version}" if bad
              else f"every doc header says {version}")
        return 1 if bad else 0
    changed = bump(version)
    print(f"set {len(changed)} doc(s) to {version}" + "".join(f"\n  {c}" for c in changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
