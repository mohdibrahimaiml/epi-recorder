#!/usr/bin/env python3
"""Write the sample Decision Records the website opens.

Each page is what ``epi export-summary`` writes for the signed file next to it,
with one bar above it that leads back to the website. Nothing is edited by hand,
so the pages always look like the product does today: tests/test_sample_pages.py
fails when they do not.

The demo keys are confirmed first, as the receiver of a real record would do.

    python scripts/make_sample_pages.py
    python scripts/make_sample_pages.py --pictures   # the two previews as well; needs Playwright
"""

from __future__ import annotations

import contextlib
import html
import io
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEMO = ROOT / "website" / "assets" / "demo"

#: page -> signed file, witness log, the page that explains it, its demo name on
#: /verify/, and what a search result says about it.
PAGES = {
    "prior-auth/prior-auth-record.html": {
        "file": "prior-auth/prior-auth-record.epi",
        "witness": "prior-auth/witness.jsonl",
        "about": "/health/sample-prior-authorization-record/",
        "demo": "prior-auth",
        "description": "Sample Decision Record: an AI recommends denying an MRI, a physician reviews it and signs before the denial goes out. Invented data.",
    },
    "naic-claim-override.html": {
        "file": "naic-claim-override.epi",
        "about": "/insurance/sample-claim-record/",
        "demo": "claim",
        "description": "Sample Decision Record: an AI denies a water damage claim, the adjuster overrides it and signs a partial payment. Invented data.",
    },
    "decision-record-example.html": {
        "file": "decision-example.epi",
        "witness": "witness.jsonl",
        "about": "/decision-record/",
        "demo": "denial",
        "description": "Sample Decision Record: an AI denies a claim, and a person signs before the denial is carried out. Invented data.",
    },
}

#: page -> the picture of its top that the website shows. Make them again when the look changes.
PICTURES = {
    "naic-claim-override.html": "naic-claim-override-preview.jpg",
    "prior-auth/prior-auth-record.html": "prior-auth/prior-auth-preview.jpg",
}

BAR_STYLE = """
  .site-bar { background: #0a0b0e; border-bottom: 1px solid rgba(255,255,255,.12); font: 400 14px/1.5 "Inter", system-ui, sans-serif; }
  .site-bar > div { width: min(1040px, 100% - 48px); margin: 0 auto; padding: 12px 0; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 22px; }
  .site-bar p { flex: 1 1 320px; color: #a1a1aa; }
  .site-bar a { color: #fafafa; }
  .site-bar a.go { background: #fff; color: #09090b; text-decoration: none; font-weight: 500; padding: 7px 14px; border-radius: 4px; }
  @media (max-width: 760px) { .site-bar > div { width: calc(100% - 32px); } .site-bar p { flex-basis: 100%; } }
  @media print { .site-bar { display: none; } }
"""


@contextlib.contextmanager
def _confirmed_keys(epi: Path) -> Iterator[None]:
    """An empty home where the keys of this one sample are trusted."""
    from epi_core.approvers import ApproverRegistry
    from epi_core.container import EPIContainer
    from epi_core.review import verify_human_approvals

    names = ("EPI_HOME", "EPI_KEYS_DIR", "EPI_APPROVER_KEYS_DIR", "EPI_TRUSTED_KEYS_DIR", "EPI_TRUSTED_APPROVERS_DIR")
    before = {name: os.environ.get(name) for name in names}
    with tempfile.TemporaryDirectory(prefix="epi_sample_home_") as home:
        for name in names:
            folder = Path(home) / name.lower()
            folder.mkdir()
            os.environ[name] = str(folder)
        try:
            sealer = str(EPIContainer.read_manifest(epi).public_key)
            (Path(os.environ["EPI_TRUSTED_KEYS_DIR"]) / "demo-sealer.pub").write_text(sealer + "\n", encoding="utf-8")
            people = {a["signing_key"]: a["approver_name"] for a in verify_human_approvals(epi)["approvals"]}
            for step in EPIContainer.read_steps(epi):
                if step["kind"] == "approval.response":
                    answer = step["content"]["response"]
                    people.setdefault(answer["public_key"], answer["approver"])
            registry = ApproverRegistry(approvers_dir=Path(os.environ["EPI_TRUSTED_APPROVERS_DIR"]))
            for key, name in people.items():
                registry.add(str(name).split(" (")[0], key, overwrite=True)
            yield
        finally:
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def render(name: str) -> str:
    """The page as the website shows it."""
    from epi_cli import export_summary

    page = PAGES[name]
    epi = DEMO / page["file"]
    witness = page.get("witness")
    with _confirmed_keys(epi), tempfile.TemporaryDirectory(prefix="epi_sample_page_") as folder:
        out = Path(folder) / "record.html"
        with contextlib.redirect_stdout(io.StringIO()):
            export_summary._export_decision_record(str(epi), out=out, witness_log=DEMO / witness if witness else None)
        text = out.read_text(encoding="utf-8")

    address = "https://epilabs.org/assets/demo/" + name.removesuffix(".html")
    head = (
        f'<meta name="description" content="{html.escape(page["description"])}">\n'
        f'<link rel="canonical" href="{address}">\n'
        '<link rel="stylesheet" href="/css/fonts.css">\n'
        f"<style>{BAR_STYLE}</style>\n</head>"
    )
    bar = (
        '<body>\n<nav class="site-bar" aria-label="Sample record"><div>'
        "<p>Sample, everything in it is invented. The demo keys are already confirmed here, as a receiver does first.</p>"
        f'<a href="{page["about"]}">About this sample</a>'
        f'<a href="/assets/demo/{page["file"]}" download>Download the signed file</a>'
        f'<a class="go" href="/verify/?demo={page["demo"]}">Check it yourself</a>'
        "</div></nav>"
    )
    for old, new in (("</head>", head), ("<body>", bar)):
        if text.count(old) != 1:
            raise RuntimeError(f"the record page changed: expected one {old}")
        text = text.replace(old, new)
    return text


def write_page(name: str) -> Path:
    path = DEMO / name
    path.write_text(render(name), encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(ROOT)}")
    return path


def write_pictures() -> None:
    """The top of a record, without the website's bar: 1600 x 1150, in the website's fonts."""
    import functools
    import http.server
    import threading

    from playwright.sync_api import sync_playwright

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT / "website"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 1000, "height": 720}, device_scale_factor=1.6)
        for name, picture in PICTURES.items():
            page.goto(f"http://127.0.0.1:{server.server_port}/assets/demo/{name}")
            page.add_style_tag(content=".site-bar { display: none !important; }")
            page.evaluate("document.fonts.ready")
            page.screenshot(path=DEMO / picture, type="jpeg", quality=90, clip={"x": 0, "y": 0, "width": 1000, "height": 719})
            print(f"wrote {(DEMO / picture).relative_to(ROOT)}")
        browser.close()
    server.shutdown()


def main() -> int:
    for name in PAGES:
        write_page(name)
    if "--pictures" in sys.argv[1:]:
        write_pictures()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
