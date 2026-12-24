#!/usr/bin/env python3
"""Tell search engines which pages of epilabs.org changed (https://www.indexnow.org).

Bing and the other search engines that use IndexNow learn at once that there is
something new. When they read it is up to them. Google does not take part: it
reads the sitemap.

    python scripts/indexnow.py --since <commit>   # pages changed since then
    python scripts/indexnow.py --all              # every page in the sitemap
    ... --dry-run                                 # only list them

The key is public on purpose: it is the name of a text file on the website, and
that file shows that whoever sends the list also runs the site.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
HOST = "epilabs.org"
KEY = next(file.stem for file in SITE.glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}", file.stem))
ENDPOINT = "https://api.indexnow.org/indexnow"


def pages() -> dict[str, str]:
    """{file under site/: address} for every page in the sitemap."""
    found = {}
    for path in re.findall(rf"<loc>https://{re.escape(HOST)}(/[^<]*)</loc>", (SITE / "sitemap.xml").read_text(encoding="utf-8")):
        name = path.strip("/")
        for file in (f"{name}/index.html" if name else "index.html", f"{name}.html"):
            if (SITE / file).is_file():
                found[file] = f"https://{HOST}{path}"
                break
        else:
            raise SystemExit(f"the sitemap lists {path}, but there is no such page in site/")
    return found


def changed_since(commit: str) -> set[str]:
    """Files under site/ that differ between the commit and now."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        raise SystemExit(f"not a commit: {commit!r}")
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=d", commit, "HEAD", "--", "site/"],
        cwd=ROOT, capture_output=True, encoding="utf-8", check=True,
    ).stdout
    return {line.removeprefix("site/") for line in out.splitlines()}


def request(addresses: list[str]) -> urllib.request.Request:
    body = {"host": HOST, "key": KEY, "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": addresses}
    return urllib.request.Request(
        ENDPOINT, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json; charset=utf-8"}, method="POST"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--all", action="store_true")
    which.add_argument("--since", metavar="COMMIT")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    known = pages()
    addresses = sorted(known.values() if args.all else (known[file] for file in changed_since(args.since) & known.keys()))
    print("\n".join(addresses) or "no page changed")
    if args.dry_run or not addresses:
        return 0
    try:
        with urllib.request.urlopen(request(addresses), timeout=30) as answer:
            print(f"{len(addresses)} addresses sent, answer {answer.status}")  # 200, or 202 while the key is checked
    except urllib.error.HTTPError as error:
        print(f"IndexNow refused the list: {error.code} {error.read(300).decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
