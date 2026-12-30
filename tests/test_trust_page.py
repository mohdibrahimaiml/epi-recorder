"""The page behind an EPI Cloud link, in a real browser: what it asks for, shows and refuses.

Nothing happens before a person clicks. The token of the link stays out of addresses, bodies and
logs. A changed file is never shown as fine, a witness that could not be asked is never read as
"never reported", and nothing that comes out of a file or from the cloud becomes markup.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from epi_core import pre_action, webhook
from epi_core.container import EPIContainer
from epi_core.keys import key_fingerprint
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps
from tests.helpers.witness import Witness, decision, later, sealed_report, told
from tests.test_permissions import alone, permission, refund

REPO = Path(__file__).resolve().parents[1]
TOKEN = "f" * 64
SAMPLE = REPO / "website" / "assets" / "sample.epi"

pytestmark = pytest.mark.browser


# --- what the cloud knows about a link -----------------------------------------------------------


class Link:
    """One share link: its record, its files and its witness."""

    def __init__(self, slug: str, *files: tuple[str, bytes], witness: Witness | None = None, **doc) -> None:
        self.witness = witness or Witness()
        self.files = {f"{slug}_{n}": data for n, (_goal, data) in enumerate(files)}
        self.heard_status, self.complete = 200, True
        self.doc = {
            "vendor": "Acme Corp",
            "link_label": "Acme Bank Q3",
            "expires_at": "2027-03-26T04:06:38.787Z",
            "agents": [{"id": "g1", "name": "loans", "status": "active"}],
            "inboxes": [{"id": "inb_1", "label": "Acme Bank", "total_witnessed": 40, "records": None, "decisions": None}],
            "artifacts": [
                {
                    "id": f"{slug}_{n}",
                    "goal": goal,
                    "claimed_sha256": hashlib.sha256(data).hexdigest(),
                    "size_bytes": len(data),
                    "sealed_at": f"2026-10-15T12:{n:02d}:00Z",
                    "signature_check": "valid",
                    "witness_status": "witnessed",
                    "content_url": f"/v1/orgs/org_1/artifacts/{slug}_{n}/content",
                }
                for n, (goal, data) in enumerate(files)
            ],
            "keys": [],
            "note": "stub",
            **doc,
        }


class Cloud:
    """Everything the page may ask for on its own origin: the website's files and the cloud's answers."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.links: dict[str, Link] = {}
        cloud = self

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs) -> None:
                super().__init__(*args, directory=str(REPO / "website"), **kwargs)

            def answer(self, code: int, payload: dict | bytes) -> None:
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/octet-stream" if isinstance(payload, bytes) else "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def cloud(self, method: str) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                cloud.requests.append({"method": method, "path": self.path, "headers": dict(self.headers), "body": body})
                file = re.fullmatch(r"/v1/orgs/org_1/artifacts/(\w+)/content", self.path)
                if file:
                    found = next((link.files[file[1]] for link in cloud.links.values() if file[1] in link.files), None)
                    allowed = self.headers.get("X-EPI-Share-Token") == TOKEN and found is not None
                    return self.answer(200, found) if allowed else self.answer(404, {"error": {}})
                part = re.fullmatch(r"/v1/trust/([\w-]+)(/heard|/witness-lines|/events)?", self.path)
                link = cloud.links.get(part[1]) if part else None
                if not link or self.headers.get("X-EPI-Share-Token") != TOKEN:
                    return self.answer(404, {"error": {"code": "not_found"}})
                if (method, part[2]) == ("GET", None):
                    return self.answer(200, link.doc)
                if (method, part[2]) == ("GET", "/witness-lines"):
                    shas = [a["claimed_sha256"] for a in link.doc["artifacts"]]
                    lines = link.witness.heard({"requests": [], "files": shas})
                    return self.answer(200, {"link": part[1], "witness_pubkey": link.witness.public, "note": "stub", "lines": lines})
                if (method, part[2]) == ("POST", "/heard"):
                    asked = json.loads(body)
                    assert 0 < len(asked["requests"]) + len(asked["files"]) <= 50, asked
                    answer = {"link": part[1], "witness_pubkey": link.witness.public, "complete": link.complete, "lines": link.witness.heard(asked)}
                    return self.answer(link.heard_status, answer)
                if (method, part[2]) == ("POST", "/events"):
                    event = json.loads(body)
                    assert event["kind"] in ("opened", "verified_file", "downloaded_pack", "downloaded_witness")
                    assert len(event.get("detail") or "") <= 300
                    return self.answer(200, {"ok": True})
                return self.answer(404, {"error": {"code": "not_found"}})

            def do_POST(self) -> None:
                self.cloud("POST")

            def do_GET(self) -> None:
                if self.path.startswith("/v1/"):
                    return self.cloud("GET")
                # The production rewrite of _redirects: a link opens the page, which reads its own address.
                if re.match(r"/t/(?!app|acme-demo)[\w-]+", self.path):
                    self.path = "/t/app/index.html"
                return super().do_GET()

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def share(self, slug: str, *files: tuple[str, bytes], **options) -> str:
        """Makes a link and returns its address."""
        self.links[slug] = Link(slug, *files, **options)
        return f"{self.base}/t/{slug}#k={TOKEN}"

    def events(self) -> list[str]:
        return [json.loads(r["body"])["kind"] for r in self.requests if r["path"].endswith("/events")]


@pytest.fixture()
def cloud():
    made = Cloud()
    yield made
    made.server.shutdown()
    made.server.server_close()


@pytest.fixture(scope="module")
def browser():
    import glob

    from playwright.sync_api import sync_playwright

    hits = glob.glob("/opt/pw-browsers/chromium-*/chrome-linux/chrome")
    exe = os.environ.get("EPI_TEST_CHROMIUM") or (hits[0] if hits else None)
    with sync_playwright() as p:
        for options in ({}, {"executable_path": exe}):
            try:
                b = p.chromium.launch(args=["--no-sandbox"], **options)
                break
            except Exception:
                continue
        else:
            pytest.skip("no chromium available")
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context(accept_downloads=True)
    yield ctx.new_page()
    ctx.close()


def _open(page, url: str) -> None:
    """Opens a link, clicks, and waits until every file and the witness have been read."""
    page.goto(url)
    page.click("#gateBtn")
    page.wait_for_function(
        "() => { const s = document.getElementById('summaryBox').dataset.state; return s && s !== 'wait'; }", timeout=40000
    )


def _checks(page) -> dict[str, str]:
    """The rows of the first answer: heading -> state."""
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('.rx-check')].map("
        "r => [r.querySelector('h3').textContent, r.querySelector('.rx-mark').classList[1]]))"
    )


# --- files ----------------------------------------------------------------------------------------


def _tampered(data: bytes) -> bytes:
    """One byte of steps.jsonl changed inside the sealed part."""
    src = zipfile.ZipFile(io.BytesIO(data))
    raw = bytearray(src.read("steps.jsonl"))
    raw[len(raw) // 2] ^= 0x01
    return _rezipped(src, {"steps.jsonl": bytes(raw)})


def _tamper_manifest_goal(data: bytes) -> bytes:
    """One signed field changed, with the old signature: the witness heard of another version."""
    src = zipfile.ZipFile(io.BytesIO(data))
    manifest = json.loads(src.read("manifest.json"))
    manifest["goal"] = (manifest.get("goal") or "run") + " (altered)"
    return _rezipped(src, {"manifest.json": json.dumps(manifest).encode()})


def _unsigned(data: bytes) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    return _rezipped(src, {"manifest.json": json.dumps(json.loads(src.read("manifest.json")) | {"signature": None}).encode()})


def _rezipped(src: zipfile.ZipFile, changed: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dest:
        for name in src.namelist():
            dest.writestr(name, changed.get(name, src.read(name)), compress_type=src.getinfo(name).compress_type)
    return out.getvalue()


def _viewer_tampered(data: bytes) -> bytes:
    """One byte of the viewer that is wrapped around the sealed part. Only the hash in the header sees it."""
    marker = b"\n<!-- EPI_ZIP_PAYLOAD_START -->\n"
    assert data[:4] == b"<!--" and marker in data, "sample must be an envelope-v2 polyglot"
    assert any(data[72:104]), "sample must carry a viewer hash"
    out = bytearray(data)
    at = out.index(b"<html", 128)
    assert at < data.index(marker)
    out[at + 1] ^= 0x20  # <html -> <Html
    return bytes(out)


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> SimpleNamespace:
    """A company with an approvals server, one reviewer, and three decisions in three files."""
    folder = tmp_path_factory.mktemp("decisions")
    server, tom = Server(), Device("Tom Becker")

    def file(name: str, *records, server=server) -> tuple[str, bytes]:
        return name, seal(folder / f"{name}.epi", *records, key=server.key, card=server.team_card(tom)).read_bytes()

    decisions = [
        decision(server, tom, "1", 480, new=160, reason="One item arrived"),
        decision(server, tom, "2", 95),
        decision(server, tom, "3", 1250, "deny", reason="Signed for on Tuesday"),
    ]
    files = [file(f"refund {n}", d.record) for n, d in enumerate(decisions, 1)]
    print_ = key_fingerprint(server.public)
    return SimpleNamespace(server=server, tom=tom, decisions=decisions, files=files, file=file, print=print_)


# --- before the click --------------------------------------------------------------------------------


def test_nothing_is_asked_or_reported_before_the_click(cloud, page) -> None:
    page.goto(cloud.share("sh_test", ("Website sample run", SAMPLE.read_bytes())))
    page.wait_for_timeout(1200)
    assert cloud.requests == []
    gate = page.inner_text("#gate")
    assert "The company sees that this link was opened" in gate and "No account" in gate
    assert page.locator("#trustContent").is_hidden()


def test_a_refresh_keeps_working_and_the_address_never_shows_the_token(cloud, page) -> None:
    page.goto(cloud.share("sh_test", ("Website sample run", SAMPLE.read_bytes())))
    page.wait_for_function("() => !location.hash")
    page.reload()
    assert "#" not in page.url and page.locator("#gateBtn").is_enabled()
    page.click("#gateBtn")
    page.wait_for_selector("#trustContent", state="visible")


def test_a_link_without_its_secret_part_says_so(cloud, page) -> None:
    url = cloud.share("sh_test", ("Website sample run", SAMPLE.read_bytes()))
    page.goto(url.split("#")[0])
    assert "The part of the link after the # is missing" in page.inner_text("#gateStatus")
    assert page.locator("#gateBtn").is_disabled()
    # Then the whole link in the same tab: only the part after the # changes, and it works.
    _open(page, url)
    assert page.locator("#trustContent").is_visible() and "#" not in page.url


def test_an_ended_link_says_so_and_offers_no_second_try(cloud, page) -> None:
    page.goto(f"{cloud.base}/t/sh_old#k={TOKEN}")
    page.click("#gateBtn")
    page.wait_for_function("() => document.querySelector('#gateStatus').textContent.includes('Ask the company for a new one')")
    assert "has ended" in page.inner_text("#gateStatus")
    assert page.locator("#gateBtn").is_disabled()


def test_the_token_travels_in_one_header_only(cloud, page, made) -> None:
    _open(page, cloud.share("sh_people", *made.files, witness=told(*made.decisions)))
    page.set_input_files("#fileInput", str(SAMPLE))
    page.wait_for_function("() => document.querySelector('#dropResult').textContent.includes('Exactly as it was signed')", timeout=30000)
    assert len(cloud.requests) > 5
    for r in cloud.requests:
        assert TOKEN not in r["path"] and "#" not in r["path"], r["path"]
        assert TOKEN not in r["body"].decode("utf-8", "ignore"), "token leaked into a body"
        assert r["headers"].get("X-EPI-Share-Token") == TOKEN


# --- the first answer ----------------------------------------------------------------------------------


def test_everything_is_checked_after_one_click(cloud, page, made) -> None:
    witness = told(*made.decisions)
    url = cloud.share("sh_people", *made.files, witness=witness)
    cloud.links["sh_people"].doc["inboxes"][0]["decisions"] = 240
    _open(page, url)
    assert page.inner_text("#vendorTitle") == "Acme Corp shares 3 records with you"
    assert page.title() == "Acme Corp shares 3 records with you | EPI Cloud"
    assert page.inner_text("#verdict") == "All 3 files check out. One thing is left for you"
    assert _checks(page) == {
        "Nothing was changed": "ok",
        "People decided, and signed it themselves": "ok",
        "An outside witness heard the same": "ok",
        "Left for you: is the key really theirs?": "warn",
    }
    # The sender's own name for the link is not shown to the reader.
    assert "Acme Bank Q3" not in page.inner_text("body")
    summary = page.inner_text("#trustSummary")
    assert "Tom Becker decided 3 times: 1 approved, 1 approved with changes and 1 refused." in summary
    # A reader who only sees a selection is told so.
    assert "It heard of 240 decisions in all, and you see 3 here." in summary
    assert made.print in summary
    # One question to the witness, about numbers only: nothing of what is in the files leaves this browser.
    asked = [json.loads(r["body"]) for r in cloud.requests if r["path"].endswith("/heard")]
    assert asked == [{"requests": ["aprq_1", "aprq_2", "aprq_3"], "files": []}]
    assert cloud.events() == ["opened", "verified_file"]
    assert not any(r["path"].endswith("/witness-lines") for r in cloud.requests)


def test_a_decision_shows_both_clocks(cloud, page, made) -> None:
    _open(page, cloud.share("sh_people", *made.files, witness=told(*made.decisions)))
    changed, refused = page.locator("#file-0"), page.locator("#file-2")
    assert "Approved with changes" in changed.inner_text() and "what ran is what was approved" in changed.inner_text()
    assert dict(zip(changed.locator(".rx-values dt").all_inner_texts(), changed.locator(".rx-values dd").all_inner_texts())) == {
        "order": "A-1",
        "amount": "480 160",
    }
    assert "Tom Becker, Support lead, approved with changes." in changed.inner_text()
    assert "One item arrived" in changed.inner_text() and "signed with their own device" in changed.inner_text()
    rows = changed.locator(".rx-times tbody tr").all_inner_texts()
    changed = made.decisions[0]

    def clock(iso: str) -> str:
        return iso[11:19]

    at = [changed.request["requested_at"], changed.response["review"]["decided_at"], changed.record[-1]["content"]["executed_at"]]
    assert [re.findall(r"\d\d:\d\d:\d\d", row) for row in rows] == [[clock(t), clock(later(t, 1))] for t in at]
    assert [row.split("\t")[0] for row in rows] == ["The AI asked", "Tom Becker approved with changes", "It ran"]
    assert "It did not run" in refused.inner_text() and "heard of no run" in refused.inner_text()


def test_a_decision_says_what_was_on_the_button(cloud, page, made) -> None:
    """"Approved" next to "Decline Ana's loan?" can be read as: she gets it."""
    loan = {"question": "Decline Ana's loan?", "yes": "Decline the loan", "no": "Don't decline"}
    both = [
        decision(made.server, made.tom, "7", 1850, **loan),
        decision(made.server, made.tom, "8", 1850, "deny", reason="She has a second job", **loan),
        decision(made.server, made.tom, "9", 1850, new=2850, reason="Two jobs", **loan),  # the words fit a yes, not a change
    ]
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, cloud.share("sh_loan", *[made.file(f"loan {n}", d.record) for n, d in enumerate(both)], witness=told(*both)))
    shown = [page.locator(f"#file-{n}") for n in range(3)]
    assert [one.locator(".rx-chip").inner_text() for one in shown] == [
        "Yes: Decline the loan", "No: Don't decline", "Yes, with changes: amount 1850 → 2850",
    ]
    assert "Tom Becker, Support lead, approved (“Decline the loan”)." in shown[0].inner_text()
    assert "Tom Becker, Support lead, said no (“Don't decline”)." in shown[1].inner_text()
    assert "Tom Becker, Support lead, approved with changes." in shown[2].inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_the_ai_and_the_company_are_told_apart(cloud, page, made) -> None:
    """"The customer paid 160" came from the shop. As a reason of the AI it says the opposite of what it wants."""
    paid = "The customer paid 160 EUR"
    said = {"ai_says": "Refund 480 EUR", "because": ["The parcel is lost", paid], "facts": [paid]}
    now = decision(made.server, made.tom, "7", 480, new=160, reason="He paid 160", **said)
    before = decision(made.server, made.tom, "8", 160, because=[paid])  # software that does not send facts yet
    _open(page, cloud.share("sh_said", *[made.file(f"said {n}", d.record) for n, d in enumerate((now, before))], witness=told(now, before)))
    lines = lambda n: page.locator(f"#file-{n} .rx-body p.rx-small").all_inner_texts()  # noqa: E731
    assert lines(0)[:3] == ["The AI’s proposal: Refund 480 EUR", "The AI’s reason: The parcel is lost", f"The company’s own system said: {paid}"]
    assert lines(1)[0] == f"The AI’s reason: {paid}" and "own system" not in page.inner_text("#file-1")


def test_the_witness_can_contradict_a_file(cloud, page, made) -> None:
    """A file alone cannot show this: only somebody outside who wrote it down when it happened."""
    one, two, three = made.decisions
    witness = told(one, two, three, without="epi.approval_executed")
    # It heard that the refused one ran, and that the approved one ran with another amount.
    witness.hear(webhook.build_approval_executed_payload(three.request, three.response), later(three.reports[-1][1], 5))
    other = {**two.request, "args_digest": pre_action.args_digest("refund", {"order": "A-2", "amount": 9500})}
    witness.hear(webhook.build_approval_executed_payload(other, two.response), later(two.reports[-1][1], 5))
    _open(page, cloud.share("sh_lies", *made.files, witness=witness))
    assert page.inner_text("#verdict") == "Do not rely on 2 of these 3 files"
    assert _checks(page)["The witness heard something else"] == "bad"
    shown = [page.locator(f"#file-{n} .rx-told").all_inner_texts() for n in range(3)]
    assert "The witness never heard that it ran." in shown[0][0]
    assert "The witness heard that it ran with other values." in shown[1][0]
    assert "The witness heard that it ran, and the file does not say so." in shown[2][0]


def test_what_was_never_reported_is_a_question_and_not_a_verdict(cloud, page, made) -> None:
    _open(page, cloud.share("sh_part", *made.files, witness=told(*made.decisions[:2])))
    assert page.inner_text("#verdict") == "Ask about 1 of these 3 files"
    assert _checks(page)["The witness did not hear of everything"] == "warn"
    assert "The witness never heard of this decision." in page.inner_text("#file-2")
    assert "Exactly as it was signed" in page.inner_text("#file-0")


@pytest.mark.parametrize(("status", "complete"), [(500, True), (200, False)])
def test_a_witness_that_cannot_be_asked_is_never_read_as_silence(cloud, page, made, status, complete) -> None:
    url = cloud.share("sh_down", *made.files, witness=told(*made.decisions))
    link = cloud.links["sh_down"]
    link.heard_status, link.complete = status, complete
    _open(page, url)
    assert _checks(page)["The witness could not be asked"] == "warn"
    assert "never heard" not in page.inner_text("#trustContent")
    link.heard_status, link.complete = 200, True
    page.click("[data-do='ask-again']")
    page.wait_for_function("() => document.querySelector('#trustSummary').textContent.includes('An outside witness heard the same')")


def test_no_witness_is_said_and_no_witness_clock_is_shown(cloud, page, made) -> None:
    _open(page, cloud.share("sh_alone", *made.files, inboxes=[]))
    assert _checks(page)["No outside witness"] == "warn"
    assert "Two things are left for you" in page.inner_text("#verdictSub")
    assert "Their clock" in page.inner_text("#file-0") and "The witness’s clock" not in page.inner_text("#file-0")
    assert not any(r["path"].endswith("/heard") for r in cloud.requests)


def test_the_reader_confirms_a_key_once(cloud, page, made) -> None:
    url = cloud.share("sh_people", *made.files, witness=told(*made.decisions))
    _open(page, url)
    assert page.get_attribute("#summaryBox", "data-state") == "warn"
    page.click("[data-do='confirm']")
    assert page.inner_text("#verdict") == "All 3 files check out"
    assert page.get_attribute("#summaryBox", "data-state") == "ok"
    # The next link of the same company does not ask again.
    _open(page, url)
    assert page.inner_text("#verdict") == "All 3 files check out"
    assert "You confirmed it on" in page.inner_text("#trustSummary")
    # The same name with another key does, and says that the key is new.
    elsewhere = Server()
    fourth = decision(elsewhere, made.tom, "4", 70)
    other = made.file("another server", fourth.record, server=elsewhere)
    _open(page, cloud.share("sh_other", other, witness=told(fourth)))
    assert page.get_attribute("#summaryBox", "data-state") == "warn"
    assert f"You confirmed another key for Acme Corp before ({made.print}" in page.inner_text("#trustSummary")
    _open(page, url)
    page.click("[data-do='unconfirm']")
    assert page.get_attribute("#summaryBox", "data-state") == "warn"


def test_a_withdrawn_key_counts_only_for_what_the_witness_heard_before(cloud, page, made) -> None:
    def link(slug: str, day: str, **more) -> str:
        key = {"fingerprint": made.print, "label": "old", "valid_from": "2026-01-10", "revoked_at": day, "revoke_reason": "laptop lost"}
        return cloud.share(slug, made.files[1], keys=[key], **more)

    heard = told(made.decisions[1])
    # Signed after that day: whoever signed it was not the company any more.
    _open(page, link("sh_after", "2026-03-01", witness=heard))
    assert page.inner_text("#verdict") == "Do not rely on this file"
    assert "a key that Acme Corp withdrew on 1 March 2026 (laptop lost)" in page.inner_text("#file-0")
    # Signed before it, and somebody outside had heard of it: a thief cannot change that.
    _open(page, link("sh_heard", "2099-03-01", witness=heard))
    assert page.inner_text("#verdict") == "The file checks out. One thing is left for you"
    assert "The witness had heard of this before that, so it still counts." in page.inner_text("#file-0")
    assert "ask for the one they had before" in page.inner_text("#trustSummary")
    # The same with nothing but the company's own clock is a question.
    _open(page, link("sh_clock", "2099-03-01", inboxes=[]))
    assert page.inner_text("#verdict") == "Ask about one thing"
    assert "Only their own clock says that this was signed before." in page.inner_text("#file-0")


# --- files that are not fine -------------------------------------------------------------------------------


def test_a_changed_file_is_red_and_what_it_says_is_not_shown(cloud, page, made) -> None:
    changed = _tampered(made.files[0][1])
    _open(page, cloud.share("sh_test", ("refund 1", changed), made.files[1], witness=told(*made.decisions)))
    assert page.inner_text("#verdict") == "Do not rely on 1 of these 2 files"
    assert _checks(page)["Something was changed"] == "bad"
    card = page.inner_text("#file-0")
    assert "It was changed after it was signed." in card
    assert "Tom Becker" not in card and "One item arrived" not in card


def test_other_bytes_than_the_link_named_are_red(cloud, page, made) -> None:
    url = cloud.share("sh_test", made.files[0], witness=told(*made.decisions))
    cloud.links["sh_test"].files["sh_test_0"] = made.files[1][1]  # a valid file, but another one
    _open(page, url)
    assert page.inner_text("#verdict") == "Do not rely on this file"
    assert "This is not the file that was shared" in page.inner_text("#file-0")
    assert "Tom Becker" not in page.inner_text("#file-0")
    # Nothing else is said about it, and nobody is asked about it.
    assert _checks(page) == {"Something was changed": "bad"}
    assert not any(r["path"].endswith("/heard") for r in cloud.requests)


def test_a_decision_that_does_not_hold_is_red(cloud, page, made) -> None:
    two = made.decisions[1]
    record = steps(two.request, two.response, ran={"order": "A-2", "amount": 9500})
    _open(page, cloud.share("sh_test", made.file("other values", record), witness=told(two)))
    assert _checks(page)["A decision does not hold"] == "bad"
    assert "It ran with other values than the approved ones." in page.inner_text("#file-0")


def test_an_unsigned_file_is_never_green(cloud, page) -> None:
    _open(page, cloud.share("sh_test", ("Website sample run", _unsigned(SAMPLE.read_bytes()))))
    assert page.get_attribute("#summaryBox", "data-state") != "ok"
    assert "Anyone could have made it" in page.inner_text("#file-0")


def test_a_file_that_does_not_load_is_said_and_can_be_tried_again(cloud, page, made) -> None:
    url = cloud.share("sh_test", made.files[0], witness=told(*made.decisions))
    kept = cloud.links["sh_test"].files.pop("sh_test_0")
    _open(page, url)
    assert page.inner_text("#verdict") == "Ask about one thing"
    assert "could not be loaded (HTTP 404)" in page.inner_text("#file-0")
    cloud.links["sh_test"].files["sh_test_0"] = kept
    page.click("#file-0 [data-do='check']")
    page.wait_for_function("() => document.querySelector('#verdict').textContent.startsWith('The file checks out')", timeout=20000)


def test_nothing_in_a_file_or_from_the_cloud_becomes_markup(cloud, page, made, tmp_path) -> None:
    evil = "<img src=x onerror=window.hit=1>"
    server, person = Server(), Device(evil)
    block, _note = review_block(evil, change=[evil], because=[evil, evil + "3"], facts=[evil + "3"], ai_says=evil, yes=evil, no=evil)
    asked = [build_request(tool=evil, arguments={evil: evil}, review=block, request_id=f"aprq_evil{n}") for n in range(3)]
    answers = [
        steps(asked[0], person.answer(asked[0], "change", server=server, reason=evil, changes={evil: evil + "2"}, role=evil), ran=True),
        steps(asked[1], person.answer(asked[1], server=server, reason=evil, role=evil), ran=True),
        steps(asked[2], person.answer(asked[2], "deny", server=server, reason=evil, role=evil), blocked=evil),
    ]
    file = seal(tmp_path / "evil.epi", *answers, key=server.key).read_bytes()
    keys = [{"fingerprint": key_fingerprint(server.public), "label": evil, "valid_from": evil, "revoked_at": "2026-03-01", "revoke_reason": evil}]
    _open(page, cloud.share("sh_evil", (evil, file), vendor=evil, link_label=evil, keys=keys))
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
    page.set_input_files("#fileInput", files=[{"name": f"{evil}.epi", "mimeType": "application/zip", "buffer": file}])
    page.wait_for_selector("#dropResult .rx-values", state="attached")
    chips = page.locator("#file-0 .rx-chip").all_inner_texts()
    assert {f"Yes: {evil}", f"No: {evil}"} <= set(chips), chips
    assert page.locator("#main-content img").count() == 0
    assert page.evaluate("() => window.hit") is None
    assert page.inner_text("#file-0").count(evil) >= 7  # question, name and value, reasons, person, role
    assert f"The company’s own system said: {evil}3" in page.inner_text("#file-0")


# --- records and long files ---------------------------------------------------------------------------------


def test_a_record_without_a_decision_says_what_it_is(cloud, page) -> None:
    witness = Witness()
    witness.hear(*sealed_report(SAMPLE))
    _open(page, cloud.share("sh_test", ("Website sample run", SAMPLE.read_bytes()), witness=witness))
    checks = _checks(page)
    assert checks["Nothing was changed"] == "ok" and checks["An outside witness heard the same"] == "ok"
    assert "no decision by a person" in page.inner_text("#file-0")
    assert "12:00:01" in page.inner_text("#file-0 .rx-times")
    asked = [json.loads(r["body"]) for r in cloud.requests if r["path"].endswith("/heard")]
    assert asked == [{"requests": [], "files": [hashlib.sha256(SAMPLE.read_bytes()).hexdigest()]}]


def test_a_report_with_many_decisions_is_folded(cloud, page, made) -> None:
    many = [decision(made.server, made.tom, f"m{n}", 100 + n) for n in range(57)]
    allowed = permission()
    under = steps(allowed, made.tom.answer(allowed, server=made.server)) + alone(refund())
    file = made.file("Proof for October", *[d.record for d in many], under)
    _open(page, cloud.share("sh_many", file, witness=told(*many)))
    # Asked about in parts of at most fifty, which the stub insists on.
    assert len([r for r in cloud.requests if r["path"].endswith("/heard")]) == 2
    assert page.locator("#file-0 .rx-list > details").count() == 20
    page.click("[data-do='all']")
    assert page.locator("#file-0 .rx-list > details").count() == 59
    summary = page.inner_text("#trustSummary")
    assert "Tom Becker decided 57 times: 57 approved." in summary
    assert "1 was done by the AI alone, inside limits that people had signed." in summary
    # The AI did one alone and never reported it. The signing of a permission is not the AI's to report.
    assert "EPI Labs heard of 57 of 58 decisions when they happened. Ask why one was not reported." in summary
    last = page.locator("#file-0 .rx-list > details").last
    last.locator("summary").click()
    assert "Nobody looked at this one. Tom Becker had signed on" in last.inner_text()


def test_a_decision_in_two_files_counts_once(cloud, page, made) -> None:
    """One can be in a file of its own and in the file of the month."""
    month = made.file("month", *[one.record for one in made.decisions])
    _open(page, cloud.share("sh_twice", *made.files, month, witness=told(*made.decisions)))
    said = page.inner_text("#trustSummary")
    assert page.inner_text("#verdict") == "All 4 files check out. One thing is left for you"
    assert "Tom Becker decided 3 times: 1 approved, 1 approved with changes and 1 refused." in said
    assert "EPI Labs heard of all 3 decisions when they happened" in said
    # What is wrong in one of the files stays wrong, however often the others are right.
    wrong = [dict(step) for step in made.decisions[0].record]
    wrong[-1] = {**wrong[-1], "content": {**wrong[-1]["content"], "args_digest": "0" * 64}}
    _open(page, cloud.share("sh_two_stories", *made.files, made.file("another story", wrong), witness=told(*made.decisions)))
    assert "1 decision has a problem." in page.inner_text("#trustSummary")
    assert page.inner_text("#verdict") == "Do not rely on 1 of these 4 files"


def test_many_files_are_read_in_parts(cloud, page, made) -> None:
    url = cloud.share("sh_lots", *[made.files[1]] * 30, witness=told(made.decisions[1]))
    _open(page, url)
    assert page.inner_text("#verdict") == "25 of 30 files checked"
    assert "The 25 of 30 files read so far" in page.inner_text("#trustSummary")
    page.click("[data-do='more']")
    page.wait_for_function("() => document.querySelector('#verdict').textContent.startsWith('All 30 files check out')", timeout=40000)
    assert page.locator("#more").is_hidden()


# --- a file that came another way ---------------------------------------------------------------------------


def _drop(page, path: Path, until: str) -> str:
    page.set_input_files("#fileInput", str(path))
    page.wait_for_function("(text) => document.querySelector('#dropResult').textContent.includes(text)", arg=until, timeout=30000)
    return page.inner_text("#dropResult")


def test_a_dropped_file_is_checked_here_and_told_apart(cloud, page, tmp_path) -> None:
    raw, witness = SAMPLE.read_bytes(), Witness()
    witness.hear(*sealed_report(SAMPLE))
    _open(page, cloud.share("sh_test", ("Website sample run", raw), witness=witness))
    before = len(cloud.requests)
    assert "This is a file of this link" in _drop(page, SAMPLE, "Exactly as it was signed. The witness heard the same.")
    for name, data in (("tampered", _tampered(raw)), ("viewer", _viewer_tampered(raw))):
        (tmp_path / f"{name}.epi").write_bytes(data)
        text = _drop(page, tmp_path / f"{name}.epi", "It was changed after it was signed")
        assert "This file is not on this link" in text and "Exactly as it was signed" not in text
    (tmp_path / "text.epi").write_text("not a record")
    _drop(page, tmp_path / "text.epi", "This is not an EPI file.")
    (tmp_path / "half.epi").write_bytes(raw[:-4000])
    _drop(page, tmp_path / "half.epi", "This file is damaged or was changed after it was signed.")
    # The file stays here. Only that a file was checked is reported.
    assert {r["path"] for r in cloud.requests[before:]} == {"/v1/trust/sh_test/events"}


# --- everything in one file ---------------------------------------------------------------------------------


def _pack(page, tmp_path) -> zipfile.ZipFile:
    with page.expect_download(timeout=30000) as download:
        page.click("#packBtn")
    download.value.save_as(str(tmp_path / "pack.zip"))
    page.wait_for_function("() => document.querySelector('#packStatus').textContent.startsWith('Downloaded')", timeout=15000)
    return zipfile.ZipFile(tmp_path / "pack.zip")


def _cli(tmp_path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, EPI_TRUSTED_KEYS_DIR=str(tmp_path / "trusted"), EPI_TRUSTED_APPROVERS_DIR=str(tmp_path / "approvers"), NO_COLOR="1")
    env.pop("EPI_WITNESS_PUBKEY", None)
    return subprocess.run([sys.executable, "-m", "epi_cli", *args], capture_output=True, text=True, timeout=180, cwd=str(REPO), env=env)


def test_the_pack_of_a_record_can_be_checked_offline(cloud, page, tmp_path) -> None:
    """The whole way of its README: signed receipts, the witness key from elsewhere, the company's key by phone."""
    witness = Witness()
    witness.hear(*sealed_report(SAMPLE))
    keys = [{"fingerprint": "9aa7c001f00d0001", "label": "2024", "valid_from": "2024-01-10", "revoked_at": "2026-03-01", "revoke_reason": "rotation"}]
    _open(page, cloud.share("sh_pack", ("Website sample run", SAMPLE.read_bytes()), witness=witness, keys=keys))
    with _pack(page, tmp_path) as zf:
        names = set(zf.namelist())
        assert {"trust.json", "witness.json", "README.txt", "MANIFEST.json"} < names
        [entry] = json.loads(zf.read("MANIFEST.json"))
        epi = zf.read(entry["name"])
        assert hashlib.sha256(epi).hexdigest() == entry["sha256"] == hashlib.sha256(SAMPLE.read_bytes()).hexdigest()
        assert json.loads(zf.read("trust.json"))["keys"][0]["revoke_reason"] == "rotation"
        readme, log = zf.read("README.txt").decode(), json.loads(zf.read("witness.json"))
    assert "epi verify FILE --policy strict --witness-log witness.json --witness-pubkey <PASTE-KEY> --offline" in readme
    assert "NEVER trust the witness_pubkey printed inside witness.json" in readme
    assert "cloud.epilabs.org/.well-known/epi-witness-key.json" in readme and "from your contract" in readme
    assert 'If the\n   answer does not say "verified witness receipt", it proves nothing' in readme
    assert "daily checkpoints, not by this folder" in readme
    assert f'epi keys trust "{entry["name"]}" --name acme-corp --fingerprint "<what they read to you>"' in readme
    assert entry["sha256"] in readme and "expect: PASS or WARN, after step 2. With the witness: WITNESSED." in readme
    assert log["witness_pubkey"] == witness.public and len(log["lines"]) == 1

    (tmp_path / "witness.json").write_text(json.dumps(log))
    (tmp_path / "file.epi").write_bytes(epi)
    (tmp_path / "altered.epi").write_bytes(_tamper_manifest_goal(epi))

    def check(name: str, *more: str) -> dict:
        done = _cli(tmp_path, "verify", str(tmp_path / name), "--policy", "strict", "--witness-log", str(tmp_path / "witness.json"), "--offline", "--json", *more)
        return json.loads(done.stdout)

    key = ("--witness-pubkey", witness.public)
    assert check("file.epi", *key)["witness"]["receipt_verified"] >= 1
    altered = check("altered.epi", *key)
    assert (altered["witness"]["status"], altered["decision"]["status"]) == ("MISMATCH", "FAIL")
    # Without the key of the witness its stamps are unchecked, and must never read as WITNESSED.
    unpinned = check("file.epi")
    assert (unpinned["witness"]["status"], unpinned["decision"]["status"]) == ("NOT CONFIRMED", "FAIL")
    told = key_fingerprint(str(EPIContainer.read_manifest(tmp_path / "file.epi").public_key))
    assert told in readme
    assert _cli(tmp_path, "keys", "trust", str(tmp_path / "file.epi"), "--name", "acme-corp", "--fingerprint", told).returncode == 0
    final = check("file.epi", *key)
    assert final["witness"]["status"] == "WITNESSED" and final["decision"]["status"] in ("PASS", "WARN"), final["decision"]
    assert cloud.events().count("downloaded_pack") == cloud.events().count("downloaded_witness") == 1


def test_the_pack_of_decisions_can_be_checked_offline(cloud, page, made, tmp_path) -> None:
    _open(page, cloud.share("sh_people", *made.files, witness=told(*made.decisions)))
    with _pack(page, tmp_path) as zf:
        zf.extractall(tmp_path / "out")
        readme, log = zf.read("README.txt").decode(), json.loads(zf.read("witness.json"))
        names = [entry["name"] for entry in json.loads(zf.read("MANIFEST.json"))]
    assert len(set(names)) == 3
    assert [json.loads(line["payload_raw"])["type"] for line in log["lines"]].count("epi.approval_response") == 3
    assert made.print in readme and readme.count("expect: PASS, after step 2.") == 3
    command = re.search(r'epi approvers add "(.+?)" --fingerprint', readme)
    assert command and command[1] in names
    first = str(tmp_path / "out" / names[0])
    assert _cli(tmp_path, "verify", first, "--policy", "strict", "--offline").returncode != 0
    assert _cli(tmp_path, "approvers", "add", str(tmp_path / "out" / command[1]), "--fingerprint", made.print).returncode == 0
    for name in names:
        report = json.loads(_cli(tmp_path, "verify", str(tmp_path / "out" / name), "--policy", "strict", "--offline", "--json").stdout)
        assert report["decision"]["status"] in ("PASS", "WARN"), report["decision"]


def test_one_file_that_does_not_match_stops_the_whole_pack(cloud, page, made) -> None:
    url = cloud.share("sh_test", *made.files, witness=told(*made.decisions))
    cloud.links["sh_test"].files["sh_test_2"] = made.files[1][1]
    _open(page, url)
    seen: list = []
    page.on("download", lambda download: seen.append(download))
    page.click("#packBtn")
    page.wait_for_function("() => document.querySelector('#packStatus').textContent.includes('nothing was packed')", timeout=30000)
    assert "does not match its record" in page.inner_text("#packStatus")
    assert "bad" in page.get_attribute("#packStatus", "class")
    page.wait_for_timeout(800)
    assert seen == [] and not {"downloaded_pack", "downloaded_witness"} & set(cloud.events())


def test_one_file_can_be_downloaded(cloud, page, made, tmp_path) -> None:
    _open(page, cloud.share("sh_test", *made.files, witness=told(*made.decisions)))
    with page.expect_download(timeout=30000) as download:
        page.click("#file-1 [data-do='download']")
    download.value.save_as(str(tmp_path / "one.epi"))
    assert (tmp_path / "one.epi").read_bytes() == made.files[1][1]
