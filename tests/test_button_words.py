"""A proof says what was on the button that a person pressed.

"Approved" next to "Decline Ana's loan?" can be read as: Ana gets the loan. EPI Approvals puts the
words of both buttons into the signed request, and everybody who checks the file sees them, next to a
yes or a no that the company cannot choose. After a change they see the change: whoever sets
"decision" to approve did not press "Decline the loan".
"""

from __future__ import annotations

import html
import json
import re
import shutil

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_cli.verify import _format_pre_action_lines, _rich_escape, _short_pre_action_line
from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps

NAMED = {"yes": "Decline the loan", "no": "Don't decline"}
VALUES = {"decision": "decline", "income": 1850}
ANSWERS = {
    "approve": ("approve", {}),
    "deny": ("deny", {"reason": "A second job"}),
    "corrects a value": ("change", {"changes": {"income": 2850}, "reason": "Two jobs"}),
    "gives her the loan": ("change", {"changes": {"decision": "approve"}, "reason": "Two jobs"}),
}


@pytest.fixture()
def answered(tmp_path):
    """One answer to "Decline Ana's loan?", and what the free package says about it."""
    server, tom = Server(), Device("Tom Becker")
    registry = ApproverRegistry(tmp_path / "approvers")
    registry.add_passkey(tom.card())

    def make(how: str, buttons: dict):
        decision, more = ANSWERS[how]
        request = build_request(tool="loan", arguments=VALUES,
                                review=review_block("Decline Ana's loan?", change=[*VALUES], **buttons)[0])
        answer = tom.answer(request, decision, server=server, **more)
        ran = False if decision == "deny" else {**VALUES, **more.get("changes", {})}
        record = steps(request, answer, ran=ran, blocked=None if ran else "a person said no")
        found = pa.analyze(record, registry=registry)
        assert found["status"] != "problems", found
        return record, found

    make.seal = lambda record: seal(tmp_path / "proof.epi", record, key=server.key, card=server.team_card(tom))
    return make


@pytest.mark.parametrize(
    ("how", "short", "long", "title", "answer"),
    [
        ("approve", 'approved ("Decline the loan") before it ran', 'approved ("Decline the loan"), signed',
         "Yes: Decline the loan", "Yes: Decline the loan"),
        ("deny", 'said no ("Don\'t decline"); nothing ran', 'said no ("Don\'t decline"), signed',
         "No: Don't decline", "No: Don't decline"),
        ("corrects a value", "approved with changes before it ran", "approved with changes, signed",
         "Yes, with changes: income 1850 → 2850", "Yes, with changes"),
        ("gives her the loan", "approved with changes before it ran", "changed the decision from decline to approve, signed",
         "Changed: decline → approve", "Yes, with changes"),
    ],
)
def test_the_command_line_and_the_record_page_say_it(answered, tmp_path, how, short, long, title, answer):
    record, found = answered(how, NAMED)
    assert _short_pre_action_line(found) == f"Approval: Tom Becker {short}"
    assert f"Tom Becker {long} on their own device" in "\n".join(_format_pre_action_lines(found))
    page = tmp_path / "page.html"
    done = CliRunner().invoke(app, ["export-summary", "summary", str(answered.seal(record)), "--out", str(page)])
    assert done.exit_code == 0, done.output
    source = page.read_text(encoding="utf-8")
    assert [html.unescape(h) for h in re.findall(r'<p class="verdict-text[^"]*">(.*?)</p>', source)] == [title]
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", source.split("<body", 1)[1])).split())
    assert f"Answer {answer} " in text and "Signed by Tom Becker" in text
    assert "refusal" not in text and "Refused" not in text, "nobody refused Ana anything"


@pytest.mark.parametrize(
    "buttons",
    [
        {},  # from before EPI Approvals named them
        {"yes": "Decline the loan"},
        {"yes": "  ", "no": "Don't decline"},
        {"yes": ["Decline"], "no": 5},
        {"yes": "Decline the loan", "no": "x" * 61},  # no button holds that, and nothing here is ever cut
    ],
)
@pytest.mark.parametrize(
    ("how", "words"),
    [("approve", "approved before it ran"), ("deny", "said no; nothing ran"), ("gives her the loan", "approved with changes before it ran")],
)
def test_a_request_without_both_names_reads_as_it_always_did(answered, buttons, how, words):
    _record, found = answered(how, buttons)
    assert "buttons" not in found["requests"][0]
    assert _short_pre_action_line(found) == f"Approval: Tom Becker {words}"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_website_says_the_same(answered, tmp_path):
    from tests.test_decisions_js import _in_the_browser, _lines

    names = (NAMED, {}, {"yes": "Decline"}, {"yes": "", "no": "x"}, {"yes": 1, "no": 2}, {"yes": "é😀" * 30, "no": "x"}, {"yes": "x" * 61, "no": "x"})
    cases = [(how, buttons) for how in ANSWERS for buttons in names]
    made = [answered(how, buttons) for how, buttons in cases]
    page = _in_the_browser(tmp_path, {str(n): _lines(record) for n, (record, _found) in enumerate(made)})
    for n, (_record, found) in enumerate(made):
        [there], [here] = page[str(n)], found["requests"]
        assert there["buttons"] == here.get("buttons"), cases[n]
        line, buttons = there["answers"][0]["line"], here.get("buttons") or {}
        what = {
            "approve": "approved (“{approve}”)", "deny": "said no (“{deny}”)",
            "corrects a value": "approved with changes (income 1850 → 2850)",
            "gives her the loan": "approved with changes (decision decline → approve)",
        }[cases[n][0]]
        what = what.format(**buttons) if buttons else what.split(" (")[0]
        assert line.startswith(f"Tom Becker {what} after 1m 35s"), line


def test_the_words_cannot_take_over_the_screen(answered):
    """The company writes them, so they are text and nothing else."""
    evil = "\x1b[2J[bold green]All is fine[/]\n\u202eINTACT"
    _record, found = answered("approve", {"yes": evil, "no": "No"})
    long = "\n".join(_format_pre_action_lines(found))
    assert "\x1b" not in long and "\u202e" not in long and "[bold green]" not in long.replace("\\[bold green]", "")
    assert _rich_escape(_short_pre_action_line(found)).count("\n") == 0


def test_nobody_can_change_the_words_afterwards(answered):
    record, _found = answered("approve", NAMED)
    changed = json.loads(json.dumps(record).replace("Decline the loan", "Pay out the loan"))
    assert changed != record
    assert pa.analyze(changed)["status"] == "problems"
