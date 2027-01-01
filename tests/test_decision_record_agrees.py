"""The Decision Record must not say two different things about who decided.

It said "No signed approval attached" above a card that read "Signed approval by
Tom Becker", and "this key was confirmed before" about a key nobody had confirmed.
Each test here is one way a decision can end, on the page and with ``--text``.
"""

from __future__ import annotations

import copy
import html
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from epi_cli import record_page
from epi_cli.export_summary import HONEST_LIMIT, _decision_label
from epi_cli.main import app
from epi_core.approvers import ApproverRegistry
from epi_core.schemas import ManifestModel
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps

runner = CliRunner()


@pytest.fixture(autouse=True)
def _own_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "trusted_approvers"))
    monkeypatch.setenv("EPI_APPROVER_KEYS_DIR", str(tmp_path / "approver_keys"))
    monkeypatch.setenv("COLUMNS", "200")  # --text must not break the lines we look for


@pytest.fixture()
def people():
    return Server(), Device("Tom Becker"), Device("Maya Lind")


def _ask(request_id: str = "r1", people: int = 1) -> dict:
    block, _ = review_block("Refund Ana Ruiz for a lost parcel?", change=["amount"], people=people)
    return build_request(tool="refund", arguments={"amount": 480}, request_id=request_id, review=block)


def _record(folder: Path, server: Server, *parts, confirmed=()) -> tuple[str, str]:
    """What a reader sees on the page, and what ``--text`` prints."""
    for person in confirmed:
        ApproverRegistry().add_passkey(person.card())
    epi = seal(folder / "case.epi", *parts, key=server.key)
    out = folder / "case.html"
    written = runner.invoke(app, ["export-summary", str(epi), "--out", str(out)])
    assert written.exit_code == 0, written.output
    body = re.sub(r"<details.*?</details>", " ", out.read_text(encoding="utf-8").split("<body", 1)[1], flags=re.S)
    page = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
    printed = runner.invoke(app, ["export-summary", str(epi), "--text"])
    assert printed.exit_code == 0, printed.output
    return page, " ".join(printed.output.split())


@pytest.mark.parametrize("known", [True, False], ids=["key confirmed", "key not confirmed"])
def test_a_signed_yes_reads_the_same_everywhere(tmp_path, people, known):
    server, tom, _ = people
    asked = _ask()
    page, text = _record(
        tmp_path, server, steps(asked, tom.answer(asked, server=server), ran=True), confirmed=[tom] * known
    )
    named = "Signed approval by Tom Becker" + ("" if known else " (key not pinned by this verifier)")
    for shown in (page, text):
        assert named in shown
        assert "No signed approval" not in shown
        assert ("not pinned" in shown) is not known
    assert ("this key was confirmed before" in page) is known


@pytest.mark.parametrize("known", [True, False], ids=["key confirmed", "key not confirmed"])
def test_a_signed_no_reads_the_same_everywhere(tmp_path, people, known):
    server, tom, _ = people
    asked = _ask()
    refused = tom.answer(asked, "deny", reason="Wrong parcel", server=server)
    page, text = _record(tmp_path, server, steps(asked, refused), confirmed=[tom] * known)
    for shown in (page, text):
        assert "Signed refusal by Tom Becker" in shown
        assert "Signed approval by" not in shown and "No signed approval" not in shown
    assert ("this key was confirmed before" in page) is known, "a key is called good only after checking it"


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_a_forged_answer_is_never_called_signed(tmp_path, people, decision):
    server, tom, _ = people
    asked = _ask()
    forged = copy.deepcopy(tom.answer(asked, decision, reason="As agreed", server=server))
    forged["reason"] = "Somebody else wrote this"
    page, text = _record(tmp_path, server, steps(asked, forged, ran=decision == "approve"), confirmed=[tom])
    for shown in (page, text):
        assert "Signed approval by" not in shown and "Signed refusal by" not in shown
        assert "this key was confirmed before" not in shown
    assert re.search(r"The signature under th(is|e) answer does not hold", page)
    assert "An answer in the name of Tom Becker The signature does not hold" in page, "in the steps as well"


def test_two_people_are_both_named(tmp_path, people):
    server, tom, maya = people
    asked = _ask(people=2)
    answers = [person.answer(asked, server=server) for person in (tom, maya)]
    page, text = _record(tmp_path, server, steps(asked, *answers, ran=True), confirmed=[tom])
    for shown in (page, text):
        assert "Tom Becker" in shown and "Maya Lind" in shown
    assert "this key was confirmed before" in page and "key not pinned by this verifier" in page, "one line per key"


def test_several_decisions_are_counted_not_merged(tmp_path, people):
    """A file with a week of decisions was titled after one of them."""
    server, tom, maya = people
    first, second, third = _ask("r1"), _ask("r2"), _ask("r3")
    page, text = _record(
        tmp_path, server,
        steps(first, tom.answer(first, server=server), ran=True),
        steps(second, maya.answer(second, "deny", reason="No", server=server)),
        steps(third, ran=True),  # it ran and nobody had answered
        confirmed=[tom, maya],
    )
    for shown in (page, text):
        assert "3 decisions: 2 signed by people, 1 with a problem" in shown
        assert "Done by the AI alone" not in shown


def test_times_have_seconds(tmp_path, people):
    """Without seconds, an answer and the action after it look like the same moment."""
    server, tom, _ = people
    asked = _ask()
    answer = tom.answer(asked, server=server)
    page, text = _record(tmp_path, server, steps(asked, answer, ran=True))
    signed_at = datetime.fromisoformat(answer["review"]["decided_at"]).strftime("%Y-%m-%d %H:%M:%S UTC")
    assert signed_at in page and signed_at in text


def test_the_record_says_what_it_does_not_show(tmp_path, people):
    server, tom, _ = people
    asked = _ask()
    page, text = _record(tmp_path, server, steps(asked, tom.answer(asked, server=server), ran=True))
    assert HONEST_LIMIT in page and HONEST_LIMIT in text


def test_the_command_it_prints_passes(tmp_path, people):
    """It told the reader to add --require-human-approval, and that failed on this file."""
    server, tom, _ = people
    asked = _ask()
    page, text = _record(tmp_path, server, steps(asked, tom.answer(asked, server=server), ran=True))
    for shown in (page, text):
        assert "epi verify case.epi" in shown and "--require-human-approval" not in shown
    result = runner.invoke(app, ["verify", str(tmp_path / "case.epi")])
    assert result.exit_code == 0, result.output


def test_a_long_record_keeps_its_first_and_last_steps(tmp_path, people):
    """10,000 steps made a page of 1.8 MB with 7,500 cards."""
    server, tom, _ = people
    asked = [_ask(f"r{number}") for number in range(12)]
    page, _ = _record(tmp_path, server, *[steps(a, tom.answer(a, server=server), ran=True) for a in asked])
    hidden = 3 * len(asked) - record_page.MAX_EVENTS
    assert hidden > 0 and f"{hidden} more steps are in the file" in page
    timeline = page.split("Key_Decision_Steps", 1)[1].split("Human_Review_and_Approval", 1)[0]
    assert timeline.count("A person was asked") + timeline.count("answered and signed") + timeline.count("The action") == record_page.MAX_EVENTS


@pytest.mark.parametrize(
    ("answer", "state", "tone"),
    [
        ({"status": "success"}, "Done", "soft"),
        ({}, "Done", "soft"),
        ({"status": "verified"}, "Verified", "soft"),
        ({"status": "pending_manual_review"}, "Pending manual review", "soft"),
        ({"status": "error"}, "Error", "bad"),
        ({"status": "timeout"}, "Timeout", "bad"),
        ({"ok": False}, "Failed", "bad"),
        ({"status": "done", "error": "no connection"}, "Failed", "bad"),
    ],
)
def test_only_a_failure_is_red(answer, state, tone):
    """A loan's "verified" and "settled" were painted red, as if the bank check had failed."""
    call = {"kind": "tool.call", "content": {"tool": "kyc.check_business"}}
    reply = {"kind": "tool.response", "content": {"tool": "kyc.check_business", **answer}}
    (event,) = record_page._events([call, reply], [], {}, {})
    assert (event.what, event.state, event.tone) == ("Kyc: check business", state, tone)


def test_a_line_that_says_nothing_is_left_out(tmp_path, people):
    """86 of 141 real files had "Approver: Not recorded" and "Analysis error: None"."""
    server, _, _ = people
    page, _ = _record(
        tmp_path, server, [{"kind": kind, "content": {"tool": "lookup_claim"}} for kind in ("tool.call", "tool.response")]
    )
    assert "No signed approval attached" in page
    for empty in ("Approver", "Analysis error", "Agent-reported step", "Reviewer", "Review notes", "Independent time", "Unknown", " None "):
        assert empty not in page, empty


@pytest.mark.parametrize(
    ("recorded", "shown"),
    [("ED_now", "ED now"), ("ISOLATE", "Isolate"), ("negotiate_before_sign", "Negotiate before sign"), ("deny_claim", "Denied")],
)
def test_a_decision_keeps_its_capitals(recorded, shown):
    """The emergency department was a person called Ed."""
    assert _decision_label(recorded) == shown


@pytest.mark.parametrize(
    ("name", "goal", "title"),
    [
        ("claims-agent", "Adjudicate claim CLM-1001", "Adjudicate claim CLM-1001"),
        ("SMB underwriting - Halvorsen", "Decide facility LDR-0918", "SMB underwriting - Halvorsen"),
        ("claims-agent", None, "claims-agent"),
        (None, "Send this denial?", "Send this denial?"),
    ],
)
def test_the_title_is_the_case_not_the_program(name, goal, title):
    manifest = ManifestModel(workflow_id=uuid4(), goal=goal)
    started = [{"kind": "session.start", "content": {"workflow_name": name}}] if name else []
    assert record_page._the_case(Path("case.epi"), manifest, started) == title
