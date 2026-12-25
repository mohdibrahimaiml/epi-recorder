"""The sample prior authorization record: a real page, real files, a real check.

The page tells a visitor to download four files, pin two demo keys and run
``epi verify``. These tests hold that promise: the files are published, the
fingerprints printed on the page are the ones in ``keys.txt``, and the shipped
record really does verify as approved before the denial was issued.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SITE = REPO / "website"
PAGE = SITE / "health" / "sample-prior-authorization-record" / "index.html"
DEMO = SITE / "assets" / "demo" / "prior-auth"
FILES = (
    "prior-auth-record.epi",
    "prior-auth-record.html",
    "prior-auth-preview.jpg",
    "witness.jsonl",
    "reviewer.pub",
    "keys.txt",
)


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _fingerprints() -> dict[str, str]:
    out = {}
    for line in (DEMO / "keys.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(DEMO REVIEWER|DEMO SEALER)\s+((?:[0-9a-f]{4} ?){4})\s*$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def test_page_and_files_exist():
    assert PAGE.is_file()
    for name in FILES:
        assert (DEMO / name).is_file(), name


def test_it_uses_the_site_chrome():
    text = _page()
    assert 'class="z-header"' in text
    assert "/css/zenjin-epi.css" in text
    assert "z-nav__link" in text
    assert "z-footer" in text
    # Content sits in the centre column, not the left gutter.
    assert 'class="z-center"' in text


def test_it_shows_a_preview_and_links_every_file():
    text = _page()
    # The site sends X-Frame-Options: DENY; a screenshot stands in for a frame.
    assert "<iframe" not in text
    assert 'src="/assets/demo/prior-auth/prior-auth-preview.jpg?v=2"' in text
    for name in FILES:
        if name == "prior-auth-preview.jpg":
            continue
        # .html files are linked at their clean URL (Cloudflare 308s /x.html to /x).
        href = name[: -len(".html")] if name.endswith(".html") else name
        assert f'href="/assets/demo/prior-auth/{href}"' in text, name


def test_printed_fingerprints_match_the_published_keys():
    fps = _fingerprints()
    assert set(fps) == {"DEMO REVIEWER", "DEMO SEALER"}, fps
    text = _page()
    # Pin the sealer from the record itself: that path checks the fingerprint.
    sealer, reviewer = fps["DEMO SEALER"], fps["DEMO REVIEWER"]
    assert (
        "epi keys trust prior-auth-record.epi --name demo-sealer "
        f'--fingerprint "{sealer}"' in text
    )
    assert (
        'epi approvers add reviewer.pub --name "DEMO REVIEWER" '
        f'--fingerprint "{reviewer}"' in text
    )
    assert (
        "epi verify prior-auth-record.epi --witness-log witness.jsonl "
        "--require-pre-action-approval" in text
    )


def test_it_says_the_data_is_invented():
    text = _page().lower()
    assert "invented" in text
    assert "not medical or legal advice" in text
    assert "read it with the limits in mind." in text
    assert "not a real person" in text


def test_entry_points_and_sitemap():
    health = (SITE / "health" / "prior-authorization-decision-record" / "index.html").read_text(
        encoding="utf-8"
    )
    use_cases = (SITE / "use-cases.html").read_text(encoding="utf-8")
    sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    assert 'href="/health/sample-prior-authorization-record/"' in health
    assert 'href="/health/sample-prior-authorization-record/"' in use_cases
    assert "https://epilabs.org/health/sample-prior-authorization-record/" in sitemap
    # Visitors land on the wrapper page, not on the bare document.
    assert 'href="/assets/demo/prior-auth/prior-auth-record.html"' not in health
    assert 'href="/assets/demo/prior-auth/prior-auth-record.html"' not in use_cases
    assert 'href="/assets/demo/prior-auth/prior-auth-record"' not in health
    assert 'href="/assets/demo/prior-auth/prior-auth-record"' not in use_cases


def test_the_record_is_marked_as_an_invented_example():
    import zipfile

    with zipfile.ZipFile(DEMO / "prior-auth-record.epi") as z:
        manifest = json.loads(z.read("manifest.json"))
    text = f"{manifest.get('goal') or ''} {manifest.get('notes') or ''}"
    assert "INVENTED EXAMPLE" in text


def test_an_outsider_gets_approved_before_action(monkeypatch, tmp_path: Path):
    """Run the page's own instructions in an empty EPI home."""
    from typer.testing import CliRunner

    from epi_cli.main import app as cli_app

    home = tmp_path / "home"
    work = tmp_path / "work"
    work.mkdir()
    for name in ("prior-auth-record.epi", "witness.jsonl", "reviewer.pub"):
        shutil.copy2(DEMO / name, work / name)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("EPI_HOME", str(home / ".epi"))
    for var in (
        "EPI_KEYS_DIR",
        "EPI_TRUSTED_KEYS_DIR",
        "EPI_TRUSTED_APPROVERS_DIR",
        "EPI_APPROVER_KEYS_DIR",
        "EPI_TRUSTED_REGISTRY_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(work)

    fps = _fingerprints()
    runner = CliRunner()
    r = runner.invoke(
        cli_app,
        [
            "keys",
            "trust",
            "prior-auth-record.epi",
            "--name",
            "demo-sealer",
            "--fingerprint",
            fps["DEMO SEALER"],
        ],
    )
    assert r.exit_code == 0, r.output
    r = runner.invoke(
        cli_app,
        [
            "approvers",
            "add",
            "reviewer.pub",
            "--name",
            "DEMO REVIEWER",
            "--fingerprint",
            fps["DEMO REVIEWER"],
        ],
    )
    assert r.exit_code == 0, r.output

    r = runner.invoke(
        cli_app,
        [
            "verify",
            "prior-auth-record.epi",
            "--witness-log",
            "witness.jsonl",
            "--require-pre-action-approval",
            "--json",
        ],
    )
    report = json.loads(r.output)
    item = report["pre_action_approval"]["requests"][0]
    assert item["status"] == "approved_before_action", item
    assert item["basis"] == "witness received_at (independent)", item
    assert r.exit_code == 0, report.get("decision")


@pytest.mark.parametrize(
    "args",
    [
        ["keys", "trust", "prior-auth-record.epi", "--name", "demo-sealer"],
        ["approvers", "add", "reviewer.pub", "--name", "DEMO REVIEWER"],
    ],
)
def test_a_wrong_fingerprint_is_refused(monkeypatch, tmp_path: Path, args):
    """Both pinning commands on the page check the fingerprint they are given."""
    from typer.testing import CliRunner

    from epi_cli.main import app as cli_app

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("EPI_HOME", str(home / ".epi"))
    for var in ("EPI_TRUSTED_KEYS_DIR", "EPI_TRUSTED_APPROVERS_DIR", "EPI_APPROVER_KEYS_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(DEMO)
    r = CliRunner().invoke(cli_app, [*args, "--fingerprint", "0000 0000 0000 0000"])
    assert r.exit_code != 0, r.output
    assert not list((home / ".epi").rglob("*.pub")), "a key was pinned anyway"
