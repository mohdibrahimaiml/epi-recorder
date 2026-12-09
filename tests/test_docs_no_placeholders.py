"""Published docs must not ship with unfinished `[FILL: ...]` placeholders.

A buyer's security reviewer reads docs/ and the trust pack; a placeholder
there reads as an unanswered question.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_fill_placeholders_in_published_docs():
    offenders = []
    for path in [ROOT / "README.md", ROOT / "SECURITY.md", *sorted((ROOT / "docs").rglob("*"))]:
        if path.suffix not in {".md", ".csv", ".html"} or not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "[FILL" in line:
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert not offenders, "Unfinished [FILL] placeholders: " + ", ".join(offenders)
