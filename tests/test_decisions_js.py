"""The website's check of signed decisions must agree with the free command line.

An outsider without Python uses ``website/js/decisions.js``. Every record below is
judged by both. If the command line finds a problem, the page must show one too.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import passkey, webhook
from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry
from tests.helpers.approval_writer import (
    Device,
    Server,
    build_request,
    public_hex,
    review_block,
    sign_with_key_file,
    steps,
)
from tests.test_passkey_approvals import ANSWER_EDITS, FILES, REQUEST_EDITS, VALUES
from tests.test_permissions import _late, alone, permission, permission_records, refund

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

DRIVER = """
import fs from 'node:fs'; import vm from 'node:vm';
const ctx = vm.createContext({ crypto: globalThis.crypto, TextEncoder, TextDecoder, URL, atob, btoa });
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);
const records = JSON.parse(fs.readFileSync(0, 'utf8')), out = {};
for (const [name, given] of Object.entries(records)) {
  const decisions = await ctx.epiDecisions.read(given.text ?? given);
  out[name] = given.heard ? decisions.map((d) => ctx.epiDecisions.heard(d, given.heard)) : decisions;
}
process.stdout.write(JSON.stringify(out));
"""


def _in_the_browser(folder: Path, records: dict) -> dict:
    script = folder / "driver.mjs"
    script.write_text(DRIVER, encoding="utf-8")
    done = subprocess.run(
        ["node", str(script), str(REPO / "website" / "js" / "decisions.js")],
        input=json.dumps(records), capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr[:800]
    return json.loads(done.stdout)


def _lines(steps: list) -> str:
    return "\n".join(json.dumps(step, ensure_ascii=False) for step in steps)


def _edited(record, edit):
    record = copy.deepcopy(record)
    edit(record)
    return record


def _records(server, tom, priya, alice, chromium) -> dict[str, list]:
    """Named records. A name that starts with "!" has something wrong with it."""

    def ask(**options):
        block, note = review_block(documents=FILES, change=["amount"], **options)
        return build_request(tool="refund", arguments=VALUES, review=block), note

    request, note = ask()
    yes = tom.answer(request, server=server)
    no = tom.answer(request, "deny", reason="Delivered", server=server)
    fewer = tom.answer(request, "change", changes={"amount": 320}, reason="1 item", server=server)
    two, _ = ask(people=2)
    both = [person.answer(two, server=server) for person in (tom, priya)]
    planted, opened_note = ask(test="deny")
    slow, _ = ask(rules={"min_seconds": 60})
    why, _ = ask(rules={"reason_required": ["approve"]})
    paid = "The customer paid 160"
    voices, _ = ask(ai_says="Refund 480", because=["It is lost", paid], facts=[paid])
    odd_facts, _ = ask(because="one line", facts={"not": "a list"})
    old = build_request(tool="pay", arguments=VALUES)
    odd = build_request(
        tool="pay",
        arguments={"\u20ac": 1.5, "a\U0001f4e6": -0.0, "z": [1e15, 1e-7, True, None], "\u2028": {"b": "\n\"\\"}},
        review=review_block("\u00bfPay \u20ac5\u2009000? \U0001f4e6")[0],
    )
    ran_first = [steps(request, yes, ran=True)[at] for at in (0, 2, 1)]
    unnamed = steps(request, yes, ran=True)
    unnamed[-1]["content"].pop("args_digest")
    stranger = Ed25519PrivateKey.generate()
    records = {
        "approved": steps(request, yes, ran=True),
        "approved on Windows": steps(request, priya.answer(request, server=server), ran=True),
        "changed": steps(request, fewer, ran=True),
        "the AI and the company": steps(voices, tom.answer(voices, server=server), ran=True),
        "facts that are no lines": steps(odd_facts, tom.answer(odd_facts, server=server), ran=True),
        "refused": steps(request, no, blocked="a person said no"),
        "nobody answered": steps(request, blocked="nobody answered in time"),
        "two people": steps(two, *both, ran=True),
        "test, missed": steps(planted, tom.answer(planted, server=server), test=opened_note),
        "test, caught": steps(planted, tom.answer(planted, "deny", reason="x", server=server), test=opened_note),
        "test, nobody answered": steps(planted, test=opened_note),
        "key file": steps(old, sign_with_key_file(old, alice), ran=True),
        "key file said no": steps(old, sign_with_key_file(old, alice, decision="deny"), blocked="no"),
        "unusual values": steps(odd, tom.answer(odd, server=server, reason="ok \u2028 \U0001f4e6"), ran=True),
        **{kind: steps(made["request"], made["answer"], ran=True) for kind, made in chromium.items()},
        "! ran after a no": steps(request, no, ran=True),
        "! ran without an answer": steps(request, ran=True),
        "! nothing says what happened": steps(request, yes),
        "! one person of two": steps(two, both[0], ran=True),
        "! the same person twice": steps(two, both[0], both[0], ran=True),
        "! two answers for one": steps(request, yes, no, ran=True),
        "! other values ran": steps(request, yes, ran={**VALUES, "amount": 9000}),
        "! the unchanged value ran": steps(request, fewer, ran=VALUES),
        "! does not say which values ran": unnamed,
        "! ran twice": steps(request, yes, ran=True) + steps(request, yes, ran=True)[-1:],
        "! asked twice": steps(request)[:1] + steps(request, yes, ran=True),
        "! ran, then approved": ran_first,
        "! the request is missing": steps(request, yes, ran=True)[1:],
        "! too quick": steps(slow, tom.answer(slow, seconds=9, server=server), ran=True),
        "! no reason": steps(why, tom.answer(why, server=server), ran=True),
        "! a document not opened": steps(request, tom.answer(request, opened=[], server=server), ran=True),
        "! an unknown document": steps(request, tom.answer(request, opened=["0" * 64], server=server), ran=True),
        "! nobody confirmed the times": steps(request, tom.answer(request), ran=True),
        "! after the deadline": steps(request, tom.answer(request, seconds=301, server=server), ran=True),
        "! a value not open to change": steps(
            request, tom.answer(request, "change", changes={"to": "Me"}, reason="x", server=server), ran=True
        ),
        "! a real one called a test": steps(request, yes, test={**note, "kind": "check"}),
        "! a test that ran": steps(planted, tom.answer(planted, server=server), test=opened_note, ran=True),
        "! auto-approve": steps(old, sign_with_key_file(old, None, name="auto"), ran=True),
        "! another key file": steps(old, sign_with_key_file(old, stranger, names_key=public_hex(alice)), ran=True),
        "! a huge number": [
            _edited(steps(request)[0], lambda step: step["content"]["args_display"].update(amount=2**60)),
            *steps(request, yes, ran=True)[1:],
        ],
    }
    for name, edit in ANSWER_EDITS.items():
        records[f"! answer: {name}"] = steps(request, _edited(yes, edit), ran=True)
    for name, edit in REQUEST_EDITS.items():
        records[f"! request: {name}"] = steps(_edited(request, edit), yes, ran=True)
    return records | _late(permission_records(tom, priya, server))


@pytest.fixture(scope="module")
def judged(tmp_path_factory):
    folder = tmp_path_factory.mktemp("js")
    chromium = json.loads((REPO / "tests/fixtures/passkey_from_chromium.json").read_text("utf-8"))
    server, tom, priya = Server(), Device("Tom Becker"), Device("Priya Nair", windows=True)
    alice = Ed25519PrivateKey.generate()
    records = _records(server, tom, priya, alice, chromium)
    registry = ApproverRegistry(folder / "approvers")
    registry.add("alice", public_hex(alice))
    for card in (tom.card(), priya.card(), *(made["card"] for made in chromium.values())):
        registry.add_passkey(card)

    return records, registry, _in_the_browser(folder, {name: _lines(steps) for name, steps in records.items()})


def _shown_problems(decisions):
    return [
        text
        for item in decisions
        for text in (item["problem"], *(answer["problem"] for answer in item["answers"]))
        if text
    ]


def test_the_page_finds_what_the_command_line_finds(judged):
    records, registry, page = judged
    disagree = {}
    for name, record in records.items():
        found = pa.analyze(record, registry=registry)
        wrong, shown = name.startswith("!"), _shown_problems(page[name])
        if (found["status"] == "problems") is not wrong or bool(shown) is not wrong or not page[name]:
            disagree[name] = ([item["findings"] for item in found["requests"]], shown)
    assert disagree == {}


def test_what_the_page_says(judged):
    records, _registry, page = judged
    changed, request, answer = page["changed"][0], records["changed"][0]["content"], records["changed"][1]["content"]["response"]
    [told] = changed.pop("answers")
    assert changed == {
        "id": "r1",
        "digest": request["request_digest"],
        "args_digest": request["args_digest"],
        "action": "refund",
        "buttons": None,
        "question": "Refund Ana Ruiz for a lost parcel?",
        "values": request["args_display"],
        "hidden": [],
        "changes": {"amount": 320},
        "changed": "amount 480 → 320",
        "says": "",
        "because": [],
        "facts": [],
        "asked": request["requested_at"],
        "needed": 1,
        "stopped": False,
        "done": {"when": None, "args_digest": records["changed"][2]["content"]["args_digest"]},
        "allowed": None,
        "ran": True,
        "test": None,
        "alone": None,
        "permission": None,
        "problem": None,
    }
    assert told == {
        "who": "Tom Becker",
        "role": "",
        "decision": "change",
        "reason": "1 item",
        "when": answer["review"]["decided_at"],
        "took": "1m 35s",
        "opened": 2,
        "documents": 2,
        "device": True,
        "signature": pa.response_signature_hash(answer),
        "line": "Tom Becker approved with changes after 1m 35s, opened 2 of 2 documents: 1 item",
        "problem": None,
    }
    assert [page[f"test, {how}"][0]["test"] for how in ("missed", "caught", "nobody answered")] == [
        "missed",
        "caught",
        "nobody answered",
    ]
    both = page["the AI and the company"][0]
    assert (both["says"], both["because"], both["facts"]) == ("Refund 480", ["It is lost"], ["The customer paid 160"])
    assert (page["facts that are no lines"][0]["because"], page["facts that are no lines"][0]["facts"]) == ([], [])
    assert page["! ran after a no"][0]["problem"] == "a person said no and it ran anyway"
    assert page["key file"][0]["question"] == "Allow pay?"


def test_the_page_never_shows_an_action_nobody_saw_as_looked_at(judged):
    records, registry, page = judged
    permission, action = page["permission: used, then stopped"]
    command_line = pa.analyze(records["permission: used, then stopped"], registry=registry)["requests"]
    assert permission["permission"] == command_line[0]["findings"]
    assert permission["permission"][-1] == "it was stopped: a spot check found a mistake"
    assert (action["alone"], action["answers"], action["problem"]) == ("Tom Becker", [], None)
    assert page["! permission: not signed"][1]["alone"] is None


def test_the_command_line_and_the_page_use_the_same_words_for_the_format():
    """The names both sides hash. A field added on one side only would break the other."""
    source = (REPO / "website" / "js" / "decisions.js").read_text(encoding="utf-8")
    for field in (*pa._request_digest_fields("1.0.0"), *pa._response_fields()):
        assert f"'{field}'" in source, field
    for kind in passkey.APPROVAL_TYPES:
        assert f"'{kind}'" in source


# --- next to what an outside witness heard ---------------------------------------------------------


def _reports(request, answers, ran=None) -> list[dict]:
    """What the software tells the witness, each with the time the witness received it."""
    said = [webhook.build_approval_request_payload(request)]
    said += [webhook.build_approval_response_payload(request, answer) for answer in answers]
    if ran is not None:
        values = {**request, "args_digest": pa.args_digest(request["tool"], ran)}
        said.append(webhook.build_approval_executed_payload(values, answers[0] if answers else {}))
    return _received(said)


def _received(reports, start: str = "2026-12-26T10:00:00+00:00") -> list[dict]:
    first = datetime.fromisoformat(start)
    return [{**report, "received_at": (first + timedelta(seconds=n)).isoformat()} for n, report in enumerate(reports)]


def _witness_cases(server, tom, priya) -> dict[str, tuple[list, list, str | None]]:
    """Name -> the steps of a file, what the witness heard, and what must come out: "same", or the reason."""
    block, _note = review_block(change=["amount"])
    request = build_request(tool="refund", arguments=VALUES, review=block)
    yes, no = tom.answer(request, server=server), tom.answer(request, "deny", reason="Delivered", server=server)
    fewer = tom.answer(request, "change", changes={"amount": 320}, reason="1 item", server=server)
    two = build_request(tool="refund", arguments=VALUES, review=review_block(people=2)[0])
    both = [person.answer(two, server=server) for person in (tom, priya)]
    planted, opened = review_block(test="deny")
    test = build_request(tool="refund", arguments=VALUES, review=planted)
    other = build_request(tool="refund", arguments={**VALUES, "amount": 9000}, review=block)
    less = {**VALUES, "amount": 320}

    approved, changed, refused = steps(request, yes, ran=True), steps(request, fewer, ran=True), steps(request, no, blocked="no")
    asked, said, ran = _reports(request, [yes], ran=VALUES)
    allowed, action = permission(), refund()
    under = steps(allowed, tom.answer(allowed, server=server)) + alone(action)
    signed, until = pa.decided_at(under[1]["content"]["response"]), pa.parse_time(allowed["expires_at"])
    act = [webhook.build_approval_request_payload(action), webhook.build_approval_executed_payload(action, {})]

    def heard_at(moment) -> list[dict]:
        return _received(act, moment.isoformat())

    def without(report, field) -> dict:
        return {key: value for key, value in report.items() if key != field}

    def shown_as(record, amount) -> list:
        """Another amount in the file. The fingerprint that the request names stays the old one."""
        changed = copy.deepcopy(record)
        changed[0]["content"]["args_display"]["amount"] = amount
        return changed

    return {
        "approved": (approved, [asked, said, ran], "same"),
        "changed": (changed, _reports(request, [fewer], ran=less), "same"),
        "changed, told by older software": (changed, _reports(request, [fewer], ran=VALUES), "same"),
        "refused": (refused, _reports(request, [no]), "same"),
        "two people": (steps(two, *both, ran=True), _reports(two, both, ran=VALUES), "same"),
        "sent again after the network dropped": (approved, [asked, said, ran, {**ran, "received_at": "2026-12-26T10:05:00+00:00"}], "same"),
        "in another order in the log": (approved, [ran, said, asked], "same"),
        "about something else as well": (approved, [asked, said, ran, {**ran, "request_id": "r9"}], "same"),
        "done alone, inside the permission": (under, heard_at(signed + timedelta(hours=1)), "same"),
        "nothing": (approved, [], "the witness never heard of this decision"),
        "only something else": (approved, [{**asked, "request_id": "r9"}], "the witness never heard of this decision"),
        "not the question": (approved, [said, ran], "the witness never heard the question"),
        "not the refusal": (refused, [asked], "the witness never heard the answer"),
        "not that it ran": (approved, [asked, said], "the witness never heard that it ran"),
        "one answer of two": (steps(two, *both, ran=True), _reports(two, both[:1], ran=VALUES), "the witness never heard the answer"),
        "a report without a digest": (approved, [asked, said, without(ran, "args_digest")], "what the witness heard does not say enough to compare it"),
        "a log without times": (approved, [without(r, "received_at") for r in (asked, said, ran)], "what the witness heard does not say enough to compare it"),
        "another question": (approved, [{**asked, "request_digest": other["request_digest"]}, said, ran], "the witness heard another question"),
        "it as it was before the file was changed": (shown_as(approved, 9), [asked, said, ran], "the witness heard another question"),
        "another answer": (approved, [asked, *_reports(request, [no])[1:], ran], "the witness heard an answer that is not in this file"),
        "an answer that the file leaves out": (approved, [asked, said, *_received(_reports(request, [no])[1:]), ran], "the witness heard an answer that is not in this file"),
        "that it ran twice": (approved, [asked, said, ran, {**ran, "executed_at": "2026-12-26T11:00:00+00:00"}], "the witness heard that it ran more than once"),
        "that a refused one ran": (refused, _reports(request, [no], ran=VALUES), "the witness heard that it ran, and the file does not say so"),
        "that one with no answer ran": (steps(request, blocked="nobody answered"), [asked, ran], "the witness heard that it ran, and the file does not say so"),
        "other values": (approved, _reports(request, [yes], ran={**VALUES, "amount": 9000}), "the witness heard that it ran with other values"),
        "a run under another answer": (approved, [asked, said, {**ran, "response_signature_hash": "0" * 64}], "the witness heard that it ran under another answer"),
        "a run and never an answer": (approved, [asked, ran], "the witness heard that it ran, but never heard an answer"),
        "a run before the answer": (approved, [asked, {**said, "received_at": "2026-12-26T11:00:00+00:00"}, ran], "the witness heard that it ran before it heard the answer"),
        "a run after one answer of two": (steps(two, *both, ran=True), _received([_reports(two, both, ran=VALUES)[n] for n in (0, 1, 3, 2)]), "the witness heard that it ran before it heard the answer"),
        "an answer before the question": (approved, [{**asked, "received_at": "2026-12-26T10:00:01.500000+00:00"}, said, ran], "the witness heard the answer before the question"),
        "it after the permission had ended": (under, heard_at(until + timedelta(days=2)), "the witness first heard of it after the permission had ended"),
        "it before the permission was signed": (under, heard_at(signed - timedelta(days=2)), "the witness heard of it before the permission was signed"),
        "a planted test": (steps(test, tom.answer(test, "deny", reason="x", server=server), test=opened), [], None),
    }


def test_the_page_and_the_command_line_hear_the_same_witness(tmp_path):
    """What a file says, next to what somebody outside heard when it happened. Two programs, one rule."""
    server, tom, priya = Server(), Device("Tom Becker"), Device("Priya Nair", windows=True)
    registry = ApproverRegistry(tmp_path / "approvers")
    for person in (tom, priya):
        registry.add_passkey(person.card())
    cases = _witness_cases(server, tom, priya)
    page = _in_the_browser(tmp_path, {name: {"text": _lines(record), "heard": heard} for name, (record, heard, _want) in cases.items()})
    differ = {}
    for name, (record, heard, want) in cases.items():
        judged = pa.analyze(record, heard, registry=registry)
        ours = [((item.get("witness") or {}).get("state"), (item.get("witness") or {}).get("why")) for item in judged["requests"]]
        theirs = [(item["state"], item["why"]) for item in page[name]]
        if ours != theirs or (ours[-1][1] or ours[-1][0]) != want:
            differ[name] = (want, ours, theirs)
        # Heard something else: never a clean file. Heard nothing: a question for the company.
        elif ours[-1][0] == "different" and judged["status"] != "problems":
            differ[name] = judged["requests"]
    assert differ == {}
    assert {ours for _record, _heard, ours in cases.values()} >= {None, "same"}


def test_nonsense_told_to_the_witness_never_sounds_right(tmp_path):
    """The company chooses what it tells the witness. No value may stop a reader's check, or pass it."""
    server, tom = Server(), Device("Tom Becker")
    registry = ApproverRegistry(tmp_path / "approvers")
    registry.add_passkey(tom.card())
    request = build_request(tool="refund", arguments=VALUES, review=review_block()[0])
    record = steps(request, tom.answer(request, server=server), ran=True)
    good = _reports(request, [record[1]["content"]["response"]], ran=VALUES)
    compared = {"type", "request_id", "request_digest", "args_digest", "signature_hash", "response_signature_hash"}
    asked = {
        f"{n} {field} {value!r}": [{**report, field: value} if n == at else report for at, report in enumerate(good)]
        for n, told in enumerate(good)
        for field in set(told) - {"received_at"}
        for value in (None, True, False, 0, 2**60, "", "x", "\ud800", [], [None], {}, {"a": 1})
    }
    # A question is asked with its own values, so what it says about them is the same field twice.
    free = {name for name, _heard in asked.items() if name.split()[1] not in compared or name.startswith("0 args_digest")}
    page = _in_the_browser(tmp_path, {name: {"text": _lines(record), "heard": heard} for name, heard in asked.items()})
    wrong = {}
    for name, heard in asked.items():
        ours = pa.analyze(record, heard, registry=registry)["requests"][0]["witness"]
        theirs = page[name][0]
        if (ours["state"], ours["why"]) != (theirs["state"], theirs["why"]) or (ours["state"] == "same") != (name in free):
            wrong[name] = (ours, theirs["state"], theirs["why"])
    assert wrong == {}


def test_the_page_shows_when_the_witness_heard_each_step(tmp_path):
    server, tom = Server(), Device("Tom Becker")
    request = build_request(tool="refund", arguments=VALUES, review=review_block()[0])
    yes = tom.answer(request, server=server)
    reports = _reports(request, [yes], ran=VALUES)
    [[found]] = _in_the_browser(tmp_path, {"one": {"text": _lines(steps(request, yes, ran=True)), "heard": reports}}).values()
    asked, said, ran = (report["received_at"] for report in reports)
    assert found["at"] == {"asked": asked, "said": [said], "ran": ran}
