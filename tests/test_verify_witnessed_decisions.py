"""``epi verify --witness-log`` for files that people's decisions are in.

EPI Approvals makes such a file when somebody asks for it, so no witness ever heard of the file. It
heard of every decision when it happened. The website compares the same way for a reader without
Python (``website/js/decisions.js``); here a whole file goes through the command line.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.approvers import ApproverRegistry
from tests.helpers.approval_writer import Device, Server, seal
from tests.helpers.witness import decision, told

FINE = ("PASS", "WARN")  # WARN: these test files do not say what was recorded, which is not about a witness


@pytest.fixture
def company(tmp_path, monkeypatch):
    """The reader confirmed the company's people and the key of its approvals server."""
    for name in ("EPI_HOME", "EPI_TRUSTED_KEYS_DIR", "EPI_TRUSTED_APPROVERS_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.delenv("EPI_WITNESS_PUBKEY", raising=False)
    server, tom = Server(), Device("Tom Becker")
    ApproverRegistry(tmp_path / "epi_trusted_approvers_dir").add_passkey(tom.card())
    (tmp_path / "epi_trusted_keys_dir").mkdir()
    (tmp_path / "epi_trusted_keys_dir" / "acme.pub").write_text(server.public, encoding="utf-8")
    return SimpleNamespace(path=tmp_path, server=server, tom=tom)


def _file(company, *decisions):
    record = [step for one in decisions for step in one.record]
    return seal(company.path / f"{len(list(company.path.glob('*.epi')))}.epi", record, key=company.server.key)


def _verify(company, file, witness, *more, key=True, own_log=False, policy="strict"):
    log = company.path / ("received.jsonl" if own_log else "witness.json")
    log.write_text(witness.own_log() if own_log else json.dumps(witness.document()), encoding="utf-8")
    asked = ["verify", str(file), "--policy", policy, "--offline", "--witness-log", str(log), *more]
    asked += ["--witness-pubkey", witness.public] if key else []
    said = CliRunner().invoke(app, asked).output
    asked = [word for word in asked if word != "-v"]
    return json.loads(CliRunner().invoke(app, [*asked, "--json"]).stdout), " ".join(said.split())


@pytest.fixture
def three(company):
    make = lambda n, amount, *a, **k: decision(company.server, company.tom, n, amount, *a, **k)  # noqa: E731
    return [make("1", 480, new=160, reason="1 item"), make("2", 95), make("3", 1250, "deny", reason="Delivered")]


def test_every_decision_was_heard_when_it_happened(company, three) -> None:
    report, said = _verify(company, _file(company, *three), told(*three))
    assert report["witness"]["status"] == "WITNESSED" and report["witness"]["mode"] == "verified-receipt"
    assert report["witness"]["decisions"] == {"heard": 3, "of": 3}
    assert report["decision"]["status"] in FINE, report["decision"]
    assert "Witness: WITNESSED (heard of all 3 decisions when they happened)" in said
    one, said = _verify(company, _file(company, three[1]), told(*three))
    assert one["witness"]["decisions"] == {"heard": 1, "of": 1} and one["decision"]["status"] in FINE
    assert "Witness: WITNESSED (heard of this decision when it happened)" in said


def test_what_was_never_reported_is_named(company, three) -> None:
    report, said = _verify(company, _file(company, *three), told(*three[:2]))
    assert report["witness"]["status"] == "NOT IN WITNESS LOG" and report["witness"]["decisions"] == {"heard": 2, "of": 3}
    assert report["decision"]["status"] == "FAIL" and "never heard of this decision" in report["decision"]["reason"]
    assert "Witness: HEARD OF 2 OF 3 DECISIONS" in said
    # Without the strict rule it is a question for the company, not a verdict.
    loose, _said = _verify(company, _file(company, *three), told(*three[:2]), policy="standard")
    assert loose["decision"]["status"] == "WARN" and "Ask why" in loose["decision"]["reason"]
    half, _said = _verify(company, _file(company, *three), told(*three, without="epi.approval_executed"))
    assert "never heard that it ran" in half["witness"]["detail"] and half["witness"]["decisions"]["heard"] == 1


@pytest.mark.parametrize("policy", ["permissive", "standard", "strict"])
def test_a_file_made_again_with_another_amount(company, policy) -> None:
    """Every signature holds: the person signed again, on the company's own server. The witness remembers."""
    first = decision(company.server, company.tom, "7", 5000)
    again = decision(company.server, company.tom, "7", 50)
    clean, _said = _verify(company, _file(company, first), told(first), policy=policy)
    assert clean["witness"]["status"] == "WITNESSED" and clean["decision"]["status"] in FINE
    report, said = _verify(company, _file(company, again), told(first), policy=policy)
    assert report["facts"]["integrity_ok"] is True and report["identity"]["status"] == "KNOWN"
    assert report["witness"]["status"] == "MISMATCH" and report["decision"]["status"] == "FAIL"
    assert "heard another question" in report["decision"]["reason"]
    assert "Witness: HEARD SOMETHING ELSE" in said and "altered" not in report["decision"]["reason"]


def test_only_a_receipt_of_a_witness_you_trust_counts(company, three) -> None:
    file, witness = _file(company, *three), told(*three)
    unknown, said = _verify(company, file, witness, key=False)
    assert (unknown["witness"]["status"], unknown["decision"]["status"]) == ("NOT CONFIRMED", "FAIL")
    assert "A key that arrives inside the file proves nothing" in unknown["witness"]["detail"]
    assert "Witness: STAMP NOT CONFIRMED" in said and "WITNESSED" not in said
    # Another amount written into the log, and the log of somebody else, do not pass either.
    forged = told(*three)
    for line in forged.lines:
        line["payload_raw"] = line["payload_raw"].replace("aprq_3", "aprq_9")
    assert _verify(company, _file(company, three[2]), forged)[0]["witness"]["status"] == "NOT IN WITNESS LOG"
    for line in forged.lines:
        line["payload_raw"] = line["payload_raw"].replace("aprq_2", "aprq_3")
    bad, _said = _verify(company, _file(company, three[2]), forged)
    assert (bad["witness"]["status"], bad["witness"]["receipt_verified"]) == ("NOT CONFIRMED", 0)


def test_a_line_without_its_receipt_is_not_heard(company, three) -> None:
    witness = told(*three)
    witness.lines[0]["receipt"] = None
    report, _said = _verify(company, _file(company, *three), witness)
    assert report["witness"]["status"] == "NOT IN WITNESS LOG" and report["decision"]["status"] == "FAIL"
    assert "never heard the question" in report["witness"]["detail"]


def test_the_log_of_a_witness_you_run_yourself(company, three) -> None:
    file, witness = _file(company, *three), told(*three)
    report, _said = _verify(company, file, witness, key=False, own_log=True)
    assert (report["witness"]["status"], report["witness"]["mode"]) == ("WITNESSED", "own-log-unsigned")
    assert report["decision"]["status"] in FINE
    # Whoever names a key wants stamps. A plain log has none.
    asked, _said = _verify(company, file, witness, own_log=True)
    assert asked["witness"]["status"] == "NOT CONFIRMED" and asked["decision"]["status"] == "FAIL"


def test_a_log_about_other_decisions_says_nothing_about_this_file(company, three) -> None:
    report, said = _verify(company, _file(company, three[0]), told(*three[1:]))
    assert report["witness"]["status"] == "NOT IN WITNESS LOG" and "decisions" not in report["witness"]
    assert "never reported" in report["decision"]["reason"] and "Witness: NOT IN YOUR LOG" in said


def test_a_changed_file_is_changed_whatever_the_witness_heard(company, three) -> None:
    file = _file(company, three[1])
    data = bytearray(file.read_bytes())
    at = data.index(b"A-2")
    data[at : at + 3] = b"A-3"
    file.write_bytes(bytes(data))
    report, said = _verify(company, file, told(*three))
    assert report["facts"]["integrity_ok"] is False and report["decision"]["status"] == "FAIL"
    assert "Witness: not counted, because the seal is broken" in said and "WITNESSED" not in said


def test_the_full_report_says_it_in_words(company, three) -> None:
    _report, said = _verify(company, _file(company, *three), told(*three[:2]), "-v")
    assert "NOT EVERYTHING WAS REPORTED" in said and "never heard of this decision" in said
    again = decision(company.server, company.tom, "2", 9)
    _report, said = _verify(company, _file(company, again), told(three[1]), "-v")
    assert "HEARD SOMETHING ELSE" in said and "heard another question" in said
