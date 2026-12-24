"""scripts/indexnow.py tells search engines which pages of epilabs.org changed."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import indexnow  # noqa: E402


def test_the_key_is_on_the_website() -> None:
    # The search engine reads this file to see that the sender runs the site.
    for folder in ("website", "site"):
        keys = [file for file in (ROOT / folder).glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}", file.stem)]
        assert [file.stem for file in keys] == [indexnow.KEY]
        assert keys[0].read_text(encoding="utf-8").strip() == indexnow.KEY


def test_every_page_in_the_sitemap_has_a_file() -> None:
    pages = indexnow.pages()
    listed = re.findall(r"<loc>([^<]+)</loc>", (ROOT / "site" / "sitemap.xml").read_text(encoding="utf-8"))
    assert sorted(pages.values()) == sorted(listed)
    assert pages["index.html"] == "https://epilabs.org/"
    assert pages["approvals.html"] == "https://epilabs.org/approvals"
    assert pages["guides/eu-ai-act/index.html"] == "https://epilabs.org/guides/eu-ai-act/"


def test_only_changed_pages_that_are_listed_are_sent(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(indexnow, "changed_since", lambda commit: {"approvals.html", "account.html", "js/pilot.js", "faq/index.html"})
    assert indexnow.main(["--since", "abcdef1", "--dry-run"]) == 0
    assert capsys.readouterr().out.split() == ["https://epilabs.org/approvals", "https://epilabs.org/faq/"]


def test_changes_come_from_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, encoding="utf-8", check=True).stdout.strip()

    git("init", "-q")
    git("config", "user.name", "t")
    git("config", "user.email", "t@example.com")
    git("config", "commit.gpgsign", "false")
    (tmp_path / "site").mkdir()
    for name in ("a.html", "b.html", "gone.html"):
        (tmp_path / "site" / name).write_text(name, encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "one")
    before = git("rev-parse", "HEAD")
    (tmp_path / "site" / "b.html").write_text("new", encoding="utf-8")
    (tmp_path / "site" / "c.html").write_text("c", encoding="utf-8")
    (tmp_path / "site" / "gone.html").unlink()
    (tmp_path / "other.txt").write_text("x", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "two")
    monkeypatch.setattr(indexnow, "ROOT", tmp_path)
    assert indexnow.changed_since(before) == {"b.html", "c.html"}


@pytest.mark.parametrize("value", ["", "main", "--output=x", "abc", "0123456789abcdef; rm -rf /"])
def test_only_a_commit_is_accepted(value: str) -> None:
    with pytest.raises(SystemExit):
        indexnow.changed_since(value)


def test_the_list_is_what_the_protocol_asks_for() -> None:
    request = indexnow.request(["https://epilabs.org/", "https://epilabs.org/plans"])
    assert request.full_url == "https://api.indexnow.org/indexnow" and request.get_method() == "POST"
    assert request.headers["Content-type"] == "application/json; charset=utf-8"
    assert json.loads(request.data) == {
        "host": "epilabs.org",
        "key": indexnow.KEY,
        "keyLocation": f"https://epilabs.org/{indexnow.KEY}.txt",
        "urlList": ["https://epilabs.org/", "https://epilabs.org/plans"],
    }


def test_the_workflow_may_only_read() -> None:
    text = (ROOT / ".github" / "workflows" / "indexnow.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read\n" in text
    assert "secrets." not in text and "pull_request" not in text
    # The commit reaches the shell as a variable, never as text inside the script.
    assert text.count("${{") == 1 and "BEFORE: ${{ github.event.before }}" in text
