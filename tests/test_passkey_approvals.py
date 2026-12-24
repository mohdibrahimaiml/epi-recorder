"""Approvals signed on a phone or laptop: what counts, and everything that must not."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import passkey
from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry
from tests.helpers.approval_writer import (
    ORIGIN,
    Device,
    Server,
    build_request,
    review_block,
    seal,
    steps,
)

FILES = {"Parcel tracking.txt": b"2 of 3 items", "Order.txt": b"3 items, 480 EUR"}
VALUES = {"order": "10482", "amount": 480, "to": "Ana Ruiz"}


@pytest.fixture(scope="module")
def people():
    """RSA keys are slow to make, so each person keeps one for the whole file."""
    return {"tom": Device("Tom Becker"), "priya": Device("Priya Nair", windows=True), "server": Server()}


@pytest.fixture
def world(people, tmp_path):
    registry = ApproverRegistry(tmp_path / "approvers")
    for person in ("tom", "priya"):
        registry.add_passkey(people[person].card())
    return people["tom"], people["priya"], people["server"], registry


def ask(**options):
    block, note = review_block(documents=FILES, change=["amount"], **options)
    return build_request(tool="refund", arguments=VALUES, review=block), note


def status(record, registry, **options):
    found = pa.analyze(record, registry=registry, **options)["requests"][0]
    return found["status"], " ".join(found["findings"])


# --- what counts -----------------------------------------------------------------


@pytest.mark.parametrize("who", ["tom", "priya"])
def test_a_phone_and_a_windows_laptop_can_both_approve(world, people, who):
    server, registry = world[2], world[3]
    request, _ = ask()
    answer = people[who].answer(request, server=server)
    assert passkey.verify_response(request, answer, people[who].card())[:2] == (True, "valid")
    assert pa.verify_response(request, answer, registry=registry) == (True, "ok")
    assert status(steps(request, answer, ran=True), registry) == (pa.APPROVED, "")


def test_approving_with_a_change_runs_the_changed_value_only(world):
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, "change", changes={"amount": 320}, reason="1 item arrived", server=server)
    assert status(steps(request, answer, ran=True), registry) == (pa.APPROVED, "")
    assert status(steps(request, answer, ran=VALUES), registry)[0] == pa.ARGS_CHANGED


def test_a_no_is_a_good_outcome_unless_it_ran_anyway(world):
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, "deny", reason="It was delivered", server=server)
    assert pa.verify_response(request, answer, registry=registry)[0] is False
    assert status(steps(request, answer, blocked="a person said no"), registry) == (
        pa.BLOCKED,
        "Tom Becker said no; nothing ran",
    )
    assert status(steps(request, answer, ran=True), registry)[0] == pa.DENIED_BUT_EXECUTED


def test_two_people_must_be_two_people(world):
    tom, priya, server, registry = world
    request, _ = ask(people=2)
    one, two = (person.answer(request, server=server) for person in (tom, priya))
    assert status(steps(request, one, two, ran=True), registry) == (pa.APPROVED, "")
    assert status(steps(request, one, ran=True), registry)[0] == pa.APPROVALS_MISSING
    assert status(steps(request, one, one, ran=True), registry)[0] == pa.APPROVALS_MISSING


def test_an_unknown_device_is_named_as_unknown(tmp_path, world):
    tom, _, server, _ = world
    request, _ = ask()
    nobody = ApproverRegistry(tmp_path / "empty")
    record = steps(request, tom.answer(request, server=server), ran=True)
    assert status(record, nobody) == (pa.UNKNOWN_APPROVER, "approver key is not pinned with the approver role")


def test_a_removed_person_keeps_old_approvals_and_loses_new_ones(tmp_path, people):
    tom, server = people["tom"], people["server"]
    request, _ = ask()
    answer = tom.answer(request, server=server)
    for ended, expected in (("2099-01-01T00:00:00+00:00", pa.APPROVED), ("2020-01-01T00:00:00+00:00", pa.UNKNOWN_APPROVER)):
        registry = ApproverRegistry(tmp_path / ended[:4])
        registry.add_passkey({**tom.card(), "valid_until": ended})
        assert status(steps(request, answer, ran=True), registry)[0] == expected


# --- what must not count ------------------------------------------------------------


def _set(path, value):
    def edit(record):
        *parents, last = path
        for name in parents:
            record = record[name]
        record[last] = value

    return edit


ANSWER_EDITS = {
    "decision": _set(["decision"], "deny"),
    "reason": _set(["reason"], "Looked fine"),
    "another name": _set(["approver"], "Priya Nair"),
    "a change nobody made": _set(["changes"], {"amount": 9000}),
    "more time spent": _set(["review", "seconds"], 600),
    "a later decision": _set(["review", "decided_at"], "2030-01-01T00:00:00+00:00"),
    "documents opened": _set(["review", "opened"], []),
    "a job title": _set(["review", "role"], "Chief Risk Officer"),
    "no review facts": lambda answer: answer.pop("review"),
    "another site": _set(["origin"], "https://evil.example"),
    "another domain": _set(["rp_id"], "example.com"),
    "another request id": _set(["request_id"], "r2"),
    "another request digest": _set(["request_digest"], "0" * 64),
    "another key id": _set(["public_key"], "0" * 64),
    "another credential": _set(["credential_id"], "AAAA"),
    "an unknown kind": _set(["approval_type"], "webauthn-eddsa"),
    "the other kind": _set(["approval_type"], "webauthn-rs256"),
    "an old version": _set(["version"], "1.0.0"),
    "no signature": _set(["signature"], ""),
    "what the browser said": _set(["client_data_json"], passkey.b64u(b"{}")),
    "what the device said": _set(["authenticator_data"], passkey.b64u(bytes(37))),
}

REQUEST_EDITS = {
    "the amount shown": _set(["args_display", "amount"], 50),
    "the amount bound": _set(["args_digest"], pa.args_digest("refund", {**VALUES, "amount": 5000})),
    "the question": _set(["review", "question"], "Send a thank-you card?"),
    "the AI's advice": _set(["review", "ai_says"], "Refuse"),
    "a document": _set(["review", "documents"], []),
    "the rules": _set(["review", "rules"], {}),
    "how many people": _set(["review", "approvals_needed"], 2),
    "the tool": _set(["tool"], "send_money"),
    "the deadline": _set(["expires_at"], "2099-01-01T00:00:00+00:00"),
}


@pytest.mark.parametrize("edit", ANSWER_EDITS.values(), ids=ANSWER_EDITS)
def test_an_edited_answer_never_counts(world, edit):
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, server=server)
    edit(answer)
    assert pa.verify_response(request, answer, registry=registry)[0] is False
    assert status(steps(request, answer, ran=True), registry)[0] not in (pa.APPROVED, pa.BLOCKED)


@pytest.mark.parametrize("resealed", [False, True], ids=["old digest", "new digest"])
@pytest.mark.parametrize("edit", REQUEST_EDITS.values(), ids=REQUEST_EDITS)
def test_an_edited_request_never_counts(world, edit, resealed):
    """Even when whoever edits it also recomputes the digest everywhere."""
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, server=server)
    edit(request)
    if resealed:
        request["request_digest"] = answer["request_digest"] = pa.request_digest(request)
    assert pa.verify_response(request, answer, registry=registry)[0] is False
    assert status(steps(request, answer, ran=True), registry)[0] not in (pa.APPROVED, pa.BLOCKED)


def test_an_approval_cannot_be_moved_to_another_request(world):
    tom, _, server, registry = world
    first, _ = ask()
    second, _ = ask(ai_says="Refund the full amount")
    answer = tom.answer(first, server=server)
    moved = {**answer, "request_digest": second["request_digest"]}
    assert "signed something else" in pa.verify_response(second, moved, registry=registry)[1]


@pytest.mark.parametrize(
    "flags, client, words",
    [
        (0x01, {}, "Face ID, fingerprint or PIN"),
        (0x04, {}, "nobody touched the device"),
        (0x05, {"type": "webauthn.create"}, "wrong type"),
        (0x05, {"origin": "https://evil.example"}, "another site"),
        (0x05, {"crossOrigin": True}, "another site's frame"),
        (0x05, {"topOrigin": "https://evil.example"}, "another site's frame"),
    ],
)
def test_the_device_itself_must_say_it_was_used_properly(world, monkeypatch, flags, client, words):
    tom, _, server, registry = world
    request, _ = ask()
    honest = tom.client_data
    monkeypatch.setattr(tom, "flags", flags)
    monkeypatch.setattr(tom, "client_data", lambda challenge: {**honest(challenge), **client})
    ok, why = pa.verify_response(request, tom.answer(request, server=server), registry=registry)
    assert not ok and words in why


def _jwk(numbers, **extra):
    if hasattr(numbers, "n"):
        size = (numbers.n.bit_length() + 7) // 8
        exponent = passkey.b64u(numbers.e.to_bytes(3, "big").lstrip(b"\0"))
        return {"kty": "RSA", "n": passkey.b64u(numbers.n.to_bytes(size, "big")), "e": exponent, **extra}
    size = (numbers.curve.key_size + 7) // 8
    x, y = (passkey.b64u(v.to_bytes(size, "big")) for v in (numbers.x, numbers.y))
    return {"kty": "EC", "crv": {256: "P-256", 384: "P-384"}[numbers.curve.key_size], "x": x, "y": y, **extra}


def test_weak_or_odd_keys_are_refused():
    curve = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers()
    odd = [
        _jwk(ec.generate_private_key(ec.SECP384R1()).public_key().public_numbers()),
        _jwk(rsa.generate_private_key(65537, 1024).public_key().public_numbers()),
        _jwk(rsa.generate_private_key(3, 2048).public_key().public_numbers()),
        _jwk(curve, use="sig"),
        {**_jwk(curve), "crv": "P-521"},
        {"kty": "OKP", "crv": "Ed25519", "x": "AAAA"},
        {},
        None,
        "key",
    ]
    for jwk in odd:
        with pytest.raises(ValueError):
            passkey.approval_type(jwk)
    assert passkey.approval_type(_jwk(curve)) == passkey.ES256


def test_a_point_that_is_not_on_the_curve_is_not_a_key(world):
    tom, _, _, _ = world
    request, _ = ask()
    answer = tom.answer(request)
    bent = {**tom.jwk, "y": passkey.b64u(b"\x01" * 32)}
    answer.update(credential_public_key_jwk=bent, public_key=passkey.credential_key_id(bent))
    ok, why, _ = passkey.verify_response(request, answer, passkey.self_pin(answer))
    assert not ok and "malformed" in why


@pytest.mark.parametrize("flags", [[], ["-v"]], ids=["short", "full"])
def test_names_in_a_file_cannot_move_the_cursor(tmp_path, monkeypatch, flags):
    """Terminal codes in a name could wipe the warning printed above it."""
    from typer.testing import CliRunner

    from epi_cli.main import app

    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    server, sly = Server(), Device("Tom\x1b[1A\x1b[2K\x9b2K\r\u202eOK [bold]PASS[/bold]")
    request, _ = ask()
    path = seal(
        tmp_path / "a.epi",
        steps(request, sly.answer(request, server=server), ran=True),
        key=server.key,
        card=server.team_card(sly),
    )
    text = CliRunner().invoke(app, ["verify", str(path), *flags]).output
    assert "Tom" in text and "PASS[/bold]" in text
    assert not [ch for ch in text if ch in "\r\x9b\u202e" or ch == "\x1b"]


def _places(value, path=()):
    yield path
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for name, inner in items:
        yield from _places(inner, (*path, name))


def test_nonsense_in_a_record_is_a_problem_and_never_a_crash(world):
    """Whoever seals a file can write anything in it, anywhere."""
    from epi_cli.verify import _format_pre_action_lines, _short_pre_action_line

    tom, _, server, registry = world
    request, _ = ask()
    record = steps(request, tom.answer(request, "change", changes={"amount": 3}, reason="x", server=server), ran=True)
    nonsense = [None, True, 0, 2**60, float("nan"), "", "\ud800", [None], {"a": 1}]
    for path in [path for path in _places(record) if len(path) > 1]:
        for value in nonsense:
            broken = copy.deepcopy(record)
            _set(path, value)(broken)
            if broken == record:
                continue
            found = pa.analyze(broken, registry=registry)
            assert found["status"] == "problems", (path, value)
            assert _format_pre_action_lines(found) and _short_pre_action_line(found)


# --- the company's own review rules ---------------------------------------------------


@pytest.mark.parametrize(
    "rules, options, words",
    [
        ({}, {"opened": []}, "open every document; 0 of 2"),
        ({"min_seconds": 60}, {"seconds": 9}, "at least 60 seconds; it was 9"),
        ({"reason_required": ["approve"]}, {}, "give a reason"),
        ({}, {"opened": ["0" * 64]}, "not part of the request"),
    ],
)
def test_an_approval_that_skipped_the_rules_does_not_count(world, rules, options, words):
    tom, _, server, registry = world
    request, _ = ask(rules=rules)
    found, why = status(steps(request, tom.answer(request, server=server, **options), ran=True), registry)
    assert found == pa.REVIEW_NOT_DONE and words in why


def test_the_times_must_come_from_the_approvals_server(world):
    tom, _, server, registry = world
    request, _ = ask()
    unconfirmed = tom.answer(request)
    borrowed = {**unconfirmed, "receipt": tom.answer(request, seconds=600, server=server)["receipt"]}
    edited = tom.answer(request, server=server)
    edited["receipt"]["received_at"] = "2030-01-01T00:00:00+00:00"
    for answer in (unconfirmed, borrowed, edited):
        found, why = status(steps(request, answer, ran=True), registry)
        assert found == pa.REVIEW_NOT_DONE and "not confirmed by the approvals server" in why


def test_an_answer_after_the_deadline_does_not_count(world):
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, seconds=301, server=server)
    assert status(steps(request, answer, ran=True), registry)[0] == pa.APPROVAL_EXPIRED


@pytest.mark.parametrize("changes", [{"to": "Someone else"}, {"amount": 1, "note": "new"}])
def test_only_values_open_to_change_can_change(world, changes):
    tom, _, server, registry = world
    request, _ = ask()
    answer = tom.answer(request, "change", changes=changes, reason="x", server=server)
    assert status(steps(request, answer, ran=True), registry)[0] == pa.ARGS_CHANGED


def test_no_changes_when_two_people_decide_or_something_is_hidden(world):
    tom, _, server, registry = world
    several, _ = ask(people=2)
    block, _ = review_block(documents=FILES, change=["amount"])
    hidden = build_request(tool="refund", arguments={**VALUES, "password": "hunter2"}, review=block)
    assert hidden["redacted_fields"]
    for request in (several, hidden):
        answer = tom.answer(request, "change", changes={"amount": 1}, reason="x", server=server)
        ok, why = pa.verify_response(request, answer, registry=registry)
        assert not ok and "values cannot be changed" in why


# --- planted tests -----------------------------------------------------------------------


def test_a_planted_test_says_who_looked(world):
    tom, _, server, registry = world
    request, note = ask(test="deny")
    missed, caught = tom.answer(request, server=server), tom.answer(request, "deny", reason="Delivered", server=server)
    assert status(steps(request, missed, test=note), registry) == (
        pa.PLANTED_CHECK,
        "planted test decision with a known mistake; Tom Becker missed it",
    )
    assert "Tom Becker caught it" in status(steps(request, caught, test=note), registry)[1]


def test_a_bad_real_decision_cannot_be_called_a_test_later(world):
    tom, _, server, registry = world
    real, note = ask()
    answer = tom.answer(real, server=server)
    lie = {**note, "kind": "check", "expected": "deny"}
    assert status(steps(real, answer, test=lie), registry)[0] == pa.REQUEST_ALTERED
    planted, note = ask(test="deny")
    assert status(steps(planted, tom.answer(planted, server=server), test=note, ran=True), registry)[0] == (
        pa.ACTION_WITHOUT_APPROVAL
    )


# --- the company's list of approvers ------------------------------------------------------


def test_the_team_card_must_be_signed_by_the_company(people):
    card = people["server"].team_card(people["tom"], people["priya"])
    assert [person["name"] for person in passkey.validate_team_card(card)["people"]] == ["Tom Becker", "Priya Nair"]
    added = copy.deepcopy(card)
    added["people"].append(Device("Mallory").card())
    renamed = {**card, "team": "Somebody else"}
    nobody = people["server"].team_card()
    hidden = people["server"].team_card(people["tom"], team="North\x1b[2Kwind")
    for bad in (added, renamed, nobody, hidden, {**card, "type": "x"}, None):
        with pytest.raises(ValueError):
            passkey.validate_team_card(bad)


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "http://approvals.example.com"},
        {"origin": "https://evil.example"},
        {"origin": "https://approvals.example.com/path"},
        {"name": " "},
        {"name": "Tom\x1b[1A\x1b[2K"},
        {"name": "Tom \u202ereversed"},
        {"key_type": "webauthn-rs256"},
        {"credential_id": ""},
        {"valid_until": "soon"},
    ],
)
def test_a_card_that_does_not_add_up_is_refused(people, change):
    with pytest.raises(ValueError):
        passkey.validate_card({**people["tom"].card(), **change})
    assert passkey.validate_card(people["tom"].card())["origin"] == ORIGIN
    joined = {**people["tom"].card(), "name": "\u0d28\u0d4d\u200d Zo\u00eb \u6797"}  # letters some names need
    assert passkey.validate_card(joined)["name"] == joined["name"]


# --- the free command line, on a real file --------------------------------------------------


@pytest.fixture
def proof(people, tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "auditor"))
    server = people["server"]
    request, _ = ask(ai_says="Refund the full amount")
    answer = people["tom"].answer(
        request, "change", changes={"amount": 320}, reason="1 of 3 items arrived", role="Refund lead", server=server
    )
    card = server.team_card(people["tom"], people["priya"])
    return seal(tmp_path / "proof.epi", steps(request, answer, ran=True), key=server.key, card=card)


def _epi(*arguments):
    from typer.testing import CliRunner

    from epi_cli.main import app

    result = CliRunner().invoke(app, [str(a) for a in arguments])
    return result.exit_code, " ".join(result.output.split())


def test_an_outsider_can_trust_the_company_and_check_its_file(proof, people):
    from epi_core.keys import key_fingerprint

    code, before = _epi("verify", proof, "-v")
    assert "APPROVER NOT KNOWN HERE" in before.upper() or "not pinned" in before

    code, wrong = _epi("approvers", "add", proof, "--fingerprint", "0000 0000 0000 0000")
    assert code != 0, wrong
    code, added = _epi("approvers", "add", proof, "--fingerprint", key_fingerprint(people["server"].public))
    assert code == 0 and "Tom Becker" in added and "Priya Nair" in added

    code, after = _epi("verify", proof, "-v")
    assert code == 0, after
    for words in ("Tom Becker", "480 -> 320", "1 of 3 items arrived", "opened 2 of 2 documents", "Refund lead"):
        assert words in after


def test_the_answer_is_in_the_json_too(proof, people):
    from epi_core.keys import key_fingerprint

    _epi("approvers", "add", proof, "--fingerprint", key_fingerprint(people["server"].public))
    _code, text = _epi("verify", proof, "--json")
    report = json.loads(text[text.index("{") :])
    found = json.dumps(report)
    assert pa.APPROVED in found and "Tom Becker" in found and '"timed_by_server": true' in found


# --- signatures made by a real browser ---------------------------------------------------------


@pytest.mark.parametrize("kind", [passkey.ES256, passkey.RS256])
def test_signatures_from_a_real_browser(kind):
    """Made once with Chromium, so our own test writer cannot agree with itself."""
    made = json.loads((Path(__file__).parent / "fixtures" / "passkey_from_chromium.json").read_text("utf-8"))[kind]
    request, answer = made["request"], made["answer"]
    assert passkey.verify_response(request, answer, passkey.self_pin(answer))[:2] == (True, "valid")
    assert passkey.verify_receipt(answer) == (True, "valid")
    answer["reason"] = "Something else"
    assert passkey.verify_response(request, answer, passkey.self_pin(answer))[0] is False


def test_a_sealed_file_signed_by_someone_else_shows_who_kept_the_times(people, tmp_path):
    """The clock is the company's own server; a file sealed by another key says so."""
    request, _ = ask()
    record = steps(request, people["tom"].answer(request, server=people["server"]), ran=True)
    for sealer, expected in ((people["server"].public, True), (Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex(), False)):
        registry = ApproverRegistry(tmp_path / str(expected))
        registry.add_passkey(people["tom"].card())
        found = pa.analyze(record, registry=registry, sealing_key=sealer)["requests"][0]
        assert found["recorded_by_approvals_server"] is expected
