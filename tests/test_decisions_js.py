"""The website's check of signed decisions must agree with the free command line.

An outsider without Python uses ``website/js/decisions.js``. Every record below is
judged by both. If the command line finds a problem, the page must show one too.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import passkey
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
from tests.test_permissions import _late, permission_records

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

DRIVER = """
import fs from 'node:fs'; import vm from 'node:vm';
const ctx = vm.createContext({ crypto: globalThis.crypto, TextEncoder, TextDecoder, URL, atob, btoa });
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);
const records = JSON.parse(fs.readFileSync(0, 'utf8')), out = {};
for (const [name, text] of Object.entries(records)) out[name] = await ctx.epiDecisions.read(text);
process.stdout.write(JSON.stringify(out));
"""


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

    script = folder / "driver.mjs"
    script.write_text(DRIVER, encoding="utf-8")
    texts = {name: "\n".join(json.dumps(s, ensure_ascii=False) for s in steps) for name, steps in records.items()}
    done = subprocess.run(
        ["node", str(script), str(REPO / "website" / "js" / "decisions.js")],
        input=json.dumps(texts), capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr[:800]
    return records, registry, json.loads(done.stdout)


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
    page = judged[2]
    assert page["changed"][0] == {
        "question": "Refund Ana Ruiz for a lost parcel?",
        "ran": True,
        "test": None,
        "alone": None,
        "permission": None,
        "problem": None,
        "answers": [
            {
                "line": "Tom Becker approved with changes after 1m 35s, opened 2 of 2 documents: 1 item",
                "problem": None,
            }
        ],
    }
    assert [page[f"test, {how}"][0]["test"] for how in ("missed", "caught", "nobody answered")] == [
        "missed",
        "caught",
        "nobody answered",
    ]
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
