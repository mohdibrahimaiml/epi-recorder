"""What the AI may do alone: only what a signed permission names, and never shown as if a person had looked."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest

from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps

VERSION = "refund-model-7"
TERMS = {
    "software": "refund-agent",
    "action": "refund",
    "at_most": {"amount": 500},
    "only": {"currency": ["EUR", "USD"], "express": [False]},
    "any_value": ["order"],
    "ai_version": VERSION,
    "most_per_day": 50,
    "spot_check_one_in": 20,
    "stop_after_mistakes": 1,
}
VALUES = {"order": "10482", "amount": 480, "currency": "EUR", "express": False}


def permission(people=1, days=30, **terms):
    block, _ = review_block("Let refund-agent do this alone?", people=people)
    kept = {name: value for name, value in {**TERMS, **terms}.items() if value is not None}
    return build_request(
        tool=pa.PERMISSION_TOOL, arguments=kept, request_id="p1", nonce="p", timeout_seconds=days * 86400, review=block
    )


def refund(tool="refund", model=VERSION, rules=None, request_id="r1", people=1, **values):
    block, _ = review_block("Refund order 10482?", rules=rules, people=people, **({"model": model} if model else {}))
    return build_request(tool=tool, arguments={**VALUES, **values}, request_id=request_id, review=block)


def alone(request, ran=True, under="p1"):
    """An action nobody was asked about, which names the permission it ran under."""
    record = steps(request, ran=ran)
    record[-1]["content"]["permission"] = under
    return record


def permission_records(tom, priya, server):
    """Named records. A name that starts with "!" has something wrong with it. The website judges them too."""
    allowed, two = permission(), permission(people=2)
    signed = steps(allowed, tom.answer(allowed, server=server))
    twice = [person.answer(two, server=server) for person in (tom, priya)]
    ended = [{"kind": pa.STEP_ENDED, "content": {"request_id": "p1", "reason": "a spot check found a mistake"}}]
    over = signed + alone(refund(amount=501))
    changed = copy.deepcopy(over)
    changed[0]["content"]["args_display"]["at_most"]["amount"] = 501

    def under(request, **terms):
        given = permission(**terms)
        return steps(given, tom.answer(given, server=server)) + alone(request)

    return {
        "permission: only signed": signed,
        "permission: used": signed + alone(refund()),
        "permission: used twice, written down twice": [
            *signed, *alone(refund()), *signed, *alone(refund(request_id="r2", amount=500, currency="USD"))
        ],
        "permission: two people signed": steps(two, *twice) + alone(refund()),
        "permission: two people signed, for an action that needs two": steps(two, *twice) + alone(refund(people=2)),
        "! permission: one person signed, for an action that needs two": signed + alone(refund(people=2)),
        "permission: no limits, no version": under(
            refund(model=None), at_most=None, only=None, any_value=sorted(VALUES), ai_version=None
        ),
        "permission: used, then stopped": signed + alone(refund()) + ended,
        "permission: refused": steps(allowed, tom.answer(allowed, "deny", reason="Too early", server=server), blocked="no"),
        "! permission: not signed": steps(allowed) + alone(refund()),
        "! permission: not in the file": alone(refund()),
        "! permission: refused and used": [
            *steps(allowed, tom.answer(allowed, "deny", reason="Too early", server=server), blocked="no"), *alone(refund())
        ],
        "! permission: one person of two": steps(two, twice[0]) + alone(refund()),
        "! permission: signed after it ran": alone(refund()) + signed,
        "! permission: stopped before it ran": signed + ended + alone(refund()),
        "! permission: terms changed after signing": changed,
        "! permission: two different ones with one id": signed + steps(permission(at_most={"amount": 9000})) + alone(refund()),
        "! permission: is an ordinary approval": [
            *steps(refund(request_id="p1"), tom.answer(refund(request_id="p1"), server=server), ran=True), *alone(refund())
        ],
        "! permission: other values ran": signed + alone(refund(), ran={**VALUES, "amount": 9000}),
        "! permission: over the limit": over,
        "! permission: below zero": signed + alone(refund(amount=-480)),
        "! permission: a number as text": signed + alone(refund(amount="480")),
        "! permission: yes is not a number": signed + alone(refund(amount=True)),
        "! permission: another currency": signed + alone(refund(currency="BTC")),
        "! permission: 0 is not no": signed + alone(refund(express=0)),
        "! permission: a new value": signed + alone(refund(note="rush")),
        "! permission: a hidden value": signed + alone(refund(password="hunter2")),
        "! permission: another action": signed + alone(refund(tool="pay")),
        "! permission: another version of the AI": signed + alone(refund(model="refund-model-8")),
        "! permission: the version is not said": signed + alone(refund(model=None)),
        "! permission: a person always decides": signed + alone(refund(rules={"always_a_person": True})),
        "! permission: it had ended": under(
            {**refund(), "requested_at": "2099-01-01T00:00:00+00:00"} | {"request_digest": ""}
        ),
        "! permission: a limit that is not a number": under(refund(), at_most={"amount": "500"}),
    }


def _late(records):
    """A request made after the permission ended, with a digest that fits."""
    request = records["! permission: it had ended"][2]["content"]
    request["request_digest"] = pa.request_digest(request)
    return records


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tom, priya, server = Device("Tom Becker"), Device("Priya Nair"), Server()
    registry = ApproverRegistry(tmp_path_factory.mktemp("approvers"))
    for person in (tom, priya):
        registry.add_passkey(person.card())
    return tom, priya, server, registry


def judge(record, registry, **options):
    return pa.analyze(record, registry=registry, **options)


def test_only_what_the_permission_names_may_run_without_a_person(world):
    tom, priya, server, registry = world
    wrong = {}
    for name, record in _late(permission_records(tom, priya, server)).items():
        found = judge(record, registry)
        if (found["status"] == "problems") is not name.startswith("!"):
            wrong[name] = [(item["status"], item["findings"]) for item in found["requests"]]
    assert wrong == {}


def test_it_says_that_nobody_looked_and_who_allowed_it(world):
    tom, priya, server, registry = world
    signed, action = judge(permission_records(tom, priya, server)["permission: used"], registry)["requests"]
    assert signed["status"] == pa.PERMISSION and signed["approver"] == "Tom Becker"
    assert signed["findings"] == [
        f"refund-agent may do refund alone until {signed['findings'][0][-10:]}",
        "only when amount up to 500 and currency is EUR or USD and express is no",
        "not limited: order",
        "only this version of the AI: refund-model-7",
        "at most 50 a day",
        "1 in 20, picked at random, still goes to a person",
        "it ends after 1 mistake found that way",
    ]
    assert action["status"] == pa.ALLOWED and action["approver"] is None and action["answers"] == []
    assert action["permission_signed_by"] == "Tom Becker"
    assert action["findings"] == ["no person saw this one; Tom Becker signed a permission that covers it"]


def test_a_permission_from_somebody_unknown_is_not_called_no_permission(tmp_path, world):
    """Whoever opens a file for the first time has confirmed nobody yet. It has to say that, and nothing worse."""
    tom, priya, server, registry = world
    nobody, records = ApproverRegistry(tmp_path / "empty"), _late(permission_records(tom, priya, server))
    found = judge(records["permission: used"], nobody)
    signed, action = found["requests"]
    assert (signed["status"], action["status"]) == (pa.UNKNOWN_APPROVER, pa.ALLOWED_BY_UNKNOWN)
    assert found["problems"] == 2 and "permission_signed_by" not in action
    assert action["findings"] == [
        "no person saw this one; the permission for it is signed by Tom Becker, not on your trusted list yet"
    ]
    # Exactly the actions that are in order once Tom and Priya are confirmed. What is wrong either way stays wrong.
    for name, record in records.items():
        later, now = ([item["status"] for item in judge(record, who)["requests"]] for who in (registry, nobody))
        assert [s == pa.ALLOWED for s in later] == [s == pa.ALLOWED_BY_UNKNOWN for s in now], name
        assert pa.ALLOWED not in now, name


def test_a_permission_from_someone_who_had_left_covers_nothing(tmp_path, world):
    tom, priya, server, _ = world
    left = ApproverRegistry(tmp_path / "left")
    left.add_passkey({**tom.card(), "valid_until": "2020-01-01T00:00:00+00:00"})
    assert judge(permission_records(tom, priya, server)["permission: used"], left)["problems"] == 2


def test_epi_verify_never_calls_it_approved(tmp_path, monkeypatch, world):
    from typer.testing import CliRunner

    from epi_cli.main import app

    tom, priya, server, _ = world
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_APPROVERS_DIR", str(tmp_path / "approvers"))
    ApproverRegistry().add_passkey(tom.card())
    records = permission_records(tom, priya, server)
    path = seal(tmp_path / "a.epi", records["permission: used"], key=server.key, card=server.team_card(tom))

    def verify(*flags):
        done = CliRunner().invoke(app, ["verify", str(path), *flags])
        return done.exit_code, " ".join(done.output.split())

    code, short = verify()
    assert code == 0 and "1 done by the AI alone, no person saw it" in short
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "somebody-else"))
    assert (
        "2 decisions (1 signed by people not on your trusted list yet; "
        "1 done by the AI alone, under a permission you have not confirmed yet)" in verify()[1]
    )
    assert "DONE BY THE AI ALONE (permission not confirmed yet)" in verify("-v")[1]
    assert verify("--require-pre-action-approval")[0] != 0
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    full = verify("-v")[1]
    assert "DONE BY THE AI ALONE (no person saw it)" in full and "Tom Becker signed a permission" in full
    assert "SIGNED PERMISSION FOR THE AI TO ACT ALONE (Tom Becker)" in full
    assert "recorded by the company's approvals server" in full
    # Whoever asks for a person on every action does not get this one as "approved".
    code, strict = verify("--require-pre-action-approval")
    assert code != 0 and "no person saw this one" in strict


def _places(value, path=()):
    yield path
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for name, inner in items:
        yield from _places(inner, (*path, name))


def test_nonsense_in_a_permission_is_a_problem_and_never_a_crash(tmp_path, world):
    tom, priya, server, registry = world
    record = permission_records(tom, priya, server)["permission: used"]
    clean = judge(record, registry)
    nobody = ApproverRegistry(tmp_path / "nobody")
    witness = [{"type": pa.WITNESS_EXECUTED, "request_id": "r1", "received_at": record[2]["content"]["requested_at"]}]
    for path in [path for path in _places(record) if len(path) > 1]:
        for value in (None, True, 0, 2**60, float("nan"), "", "\ud800", [None], {"a": 1}):
            broken = copy.deepcopy(record)
            *parents, last = path
            place = broken
            for name in parents:
                place = place[name]
            place[last] = value
            found = judge(broken, registry)
            assert broken == record or found["status"] == "problems" or found == clean, (path, value)
            assert judge(broken, nobody, witness_entries=witness)["requests"], (path, value)


def test_the_witness_knows_when_it_really_ran(tmp_path, world):
    """Whoever has the company's server writes the times in the file. A witness has a clock of its own."""
    tom, priya, server, registry = world
    record = permission_records(tom, priya, server)["permission: used"]
    request, answer = record[0]["content"], record[1]["content"]["response"]
    signed, ends = pa.decided_at(answer), pa.parse_time(request["expires_at"])

    def with_witness(*ran, asked=None, who=registry):
        heard = [
            {"type": pa.WITNESS_EXECUTED, "request_id": "r1", "executed_at": n, "received_at": time and time.isoformat()}
            for n, time in enumerate(ran)
        ]
        if asked:
            heard.append({"type": pa.WITNESS_REQUEST, "request_id": "r1", "received_at": asked.isoformat()})
        item = judge(record, who, witness_entries=heard)["requests"][1]
        return item["status"], item["independent"], item["findings"][-1]

    minute, day = timedelta(minutes=1), timedelta(days=1)
    in_time = signed + day
    fine = "no person saw this one; Tom Becker signed a permission that covers it"
    assert with_witness(in_time) == (pa.ALLOWED, True, fine)
    assert with_witness(ends + minute) == (pa.ALLOWED, True, fine), "two clocks never agree to the second"
    assert with_witness(signed - minute) == (pa.ALLOWED, True, fine)
    # The witness was down when it ran and heard of it late. It had heard the question in time.
    assert with_witness(ends + 2 * day, asked=in_time) == (pa.ALLOWED, True, fine)
    assert with_witness(ends + 2 * day) == (
        pa.ACTION_WITHOUT_APPROVAL, True,
        f"the witness first heard of it on {(ends + 2 * day).date()}, after the permission had ended ({ends.date()})",
    )
    assert with_witness(signed - 2 * day) == (
        pa.ACTION_BEFORE_APPROVAL, True,
        f"the witness heard of it on {(signed - 2 * day).date()}, before the permission was signed ({signed.date()})",
    )
    assert with_witness() == (pa.EXECUTION_NOT_WITNESSED, False, "witness has no execution receipt for this request")
    assert with_witness(in_time, in_time + minute)[0] == pa.APPROVAL_REUSED
    status, independent, why = with_witness(None)
    assert status == pa.ALLOWED and not independent and "no received_at" in why
    # Before you confirmed the company, too: a wrong time stays wrong, and silence never sounds better.
    nobody = ApproverRegistry(tmp_path / "nobody")
    assert with_witness(in_time, who=nobody)[:2] == (pa.ALLOWED_BY_UNKNOWN, True)
    assert with_witness(ends + 2 * day, who=nobody)[0] == pa.ACTION_WITHOUT_APPROVAL
    assert with_witness(who=nobody)[0] == pa.ALLOWED_BY_UNKNOWN
