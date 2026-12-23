"""Free-text goal/notes and market-specific identifiers are redacted.

Before this change:
  * manifest.goal and manifest.notes were written raw, even with redact=True,
    while the same text inside steps was redacted;
  * witness_include_goal=True sent the raw goal to the witness;
  * Indian mobile numbers (+91 5-5), IBAN, Aadhaar and PAN were never caught;
  * MRN / patient id / date-of-birth fields were not treated as PII.
"""

from __future__ import annotations

import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from epi_core.redactor import Redactor, _aadhaar_ok, _iban_ok
from epi_recorder import record

EMAIL = "priya@example.com"
IBAN = "GB82WEST12345698765432"
GOAL = f"Approve refund for {EMAIL}, IBAN {IBAN}"


def _hermetic(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_CHECKPOINTS_ENABLED", "0")
    for key in ("EPI_WITNESS_URL", "EPI_WITNESS_SECRET"):
        monkeypatch.delenv(key, raising=False)


def _manifest(path: Path) -> dict:
    with zipfile.ZipFile(path) as zf:
        return json.loads(zf.read("manifest.json"))


# --------------------------------------------------------------------------
# Redactor patterns
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,label",
    [
        ("call +91 98765 43210 today", "Phone number"),
        (f"pay {IBAN} now", "IBAN"),
        ("pay GB82 WEST 1234 5698 7654 32 now", "IBAN"),
        ("aadhaar 2345 6789 0124", "Aadhaar number"),
        ("pan ABCPE1234F on file", "India PAN"),
        # Next to the word PAN, any PAN-shaped value counts, including the
        # sample number everyone tests with and lower case.
        ("PAN ABCDE1234F", "India PAN"),
        ("Verify PAN: abcde1234f today", "India PAN"),
        ("pan no. ABCDE1234F", "India PAN"),
        ("my PAN is ABCDE1234F", "India PAN"),
    ],
)
def test_new_identifiers_are_redacted(text, label):
    out, count = Redactor().redact(text)
    assert count == 1
    assert f":{label}:HMAC-SHA256:" in out


@pytest.mark.parametrize(
    "text",
    [
        "sha256 ab12cdef0123456789abcdef0123456789",  # hex hash, lower case
        "GB00WEST12345698765432",  # IBAN shape, bad checksum
        "2345 6789 0123",  # Aadhaar shape, bad check digit
        "order 1234-5678-9012",  # 12-digit order id starting with 1
        "ABCDE1234F",  # 4th letter is not a PAN holder type, and no PAN label
        "ORDER1234X",  # product code of the same shape
        "span ABCDE1234F",  # "pan" inside another word is not a label
        "ref ABCD12EFGHIJKLMNOP",
    ],
)
def test_lookalikes_are_left_alone(text):
    out, count = Redactor().redact(text)
    assert count == 0
    assert out == text


def test_card_number_is_not_split_by_aadhaar_pattern():
    out, _ = Redactor().redact("card 4111 1111 1111 1111")
    assert ":Credit card number:" in out
    assert "Aadhaar" not in out


def test_checksums():
    assert _iban_ok(IBAN)
    assert not _iban_ok("GB00WEST12345698765432")
    assert _aadhaar_ok("2345 6789 0124")
    assert not _aadhaar_ok("2345 6789 0123")


def test_health_and_identity_fields_are_pii_by_name():
    data = {
        "patient_id": "P-0042",
        "mrn": "778812",
        "dob": "1984-03-02",
        "date_of_birth": "2 Mar 1984",
        "pan_number": "x1",
        "iban": "DE00 1",
        "order_id": "1234 5678 9012",
        "pan": "0.5",  # a camera pan, not a PAN card
    }
    out, _ = Redactor().redact(data)
    for key in ("patient_id", "mrn", "dob", "date_of_birth", "pan_number", "iban"):
        assert out[key].startswith("***REDACTED***"), key
    assert out["order_id"] == "1234 5678 9012"
    assert out["pan"] == "0.5"


@pytest.mark.parametrize(
    "key,value",
    [
        ("pan", "ABCDE1234F"),
        ("customer_pan", "ABCDE1234F"),
        ("customerPan", "abcde1234f"),
        ("card_pan", "4111 1111 1111 1111"),  # primary account number
        ("pan", 4111111111111111),
    ],
)
def test_pan_named_fields_with_a_pan_value_are_redacted(key, value):
    out, count = Redactor().redact({key: value})
    assert count == 1
    assert str(out[key]).startswith("***REDACTED***"), out


@pytest.mark.parametrize("key,value", [("pan", "0.5"), ("camera_pan", -30), ("pan", "left")])
def test_pan_named_fields_without_a_pan_value_are_kept(key, value):
    out, count = Redactor().redact({key: value})
    assert count == 0
    assert out[key] == value


# --------------------------------------------------------------------------
# Manifest goal / notes
# --------------------------------------------------------------------------


def test_manifest_goal_and_notes_are_redacted(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    out = tmp_path / "run.epi"
    with record(out, goal=GOAL, notes=f"call +91 98765 43210, {EMAIL}") as r:
        r.log_step("tool.call", {"ok": True})
    m = _manifest(out)
    assert EMAIL not in m["goal"] and IBAN not in m["goal"]
    assert m["goal"].startswith("Approve refund for ")
    assert "98765" not in m["notes"] and EMAIL not in m["notes"]


def test_manifest_goal_kept_when_redaction_is_off(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    out = tmp_path / "run.epi"
    with record(out, goal=GOAL, redact=False) as r:
        r.log_step("tool.call", {"ok": True})
    assert _manifest(out)["goal"] == GOAL


def test_plain_goal_is_unchanged(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    out = tmp_path / "run.epi"
    with record(out, goal="Approve refund ORD-9001") as r:
        r.log_step("tool.call", {"ok": True})
    assert _manifest(out)["goal"] == "Approve refund ORD-9001"


# --------------------------------------------------------------------------
# Witness report
# --------------------------------------------------------------------------


def _capture_server(log: list):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            log.append(json.loads(raw))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b'{"accepted": true}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/"


@pytest.mark.parametrize("redact", [True, False])
def test_witness_goal_is_redacted_even_with_redact_off(monkeypatch, tmp_path, redact):
    _hermetic(monkeypatch, tmp_path)
    received: list = []
    server, url = _capture_server(received)
    try:
        out = tmp_path / "run.epi"
        with record(
            out,
            goal=GOAL,
            redact=redact,
            witness_url=url,
            witness_secret="s",
            witness_include_goal=True,
        ) as r:
            r.log_step("tool.call", {"ok": True})
    finally:
        server.shutdown()
        server.server_close()
    reports = [p for p in received if p.get("type") == "epi.sealed"]
    assert reports, received
    goal = reports[0]["goal"]
    assert EMAIL not in goal and IBAN not in goal
    assert goal.startswith("Approve refund for ")


def test_witness_omits_goal_by_default(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    received: list = []
    server, url = _capture_server(received)
    try:
        out = tmp_path / "run.epi"
        with record(out, goal=GOAL, witness_url=url, witness_secret="s") as r:
            r.log_step("tool.call", {"ok": True})
    finally:
        server.shutdown()
        server.server_close()
    reports = [p for p in received if p.get("type") == "epi.sealed"]
    assert reports, received
    assert "goal" not in reports[0]
    assert GOAL not in json.dumps(reports[0])


@pytest.mark.parametrize(
    "value",
    [
        "5000000000000000",  # 0.005 of an 18-decimal token, in atomic units
        "500000000000000",  # 15 digits, the Amex length
        "transfer 5000000000000000 wei",
        {"type": "uint256", "value": "5000000000000000"},
        {"type": "uint256", "encoding": "hex", "value": "0x" + format(2**256 - 1, "064x")},
    ],
)
def test_atomic_amounts_are_not_card_numbers(value):
    out, count = Redactor().redact({"amount": value})
    assert count == 0
    assert out == {"amount": value}


@pytest.mark.parametrize(
    "text",
    [
        "4111111111111111",
        "5555555555554444",
        "378282246310005",
        "paid with 4111111111111111 today",
        "4111-1111-1111-1112",  # grouped like a card: redacted without a checksum
        "4111 1111 1111 1112",
        "3782 822463 10006",
    ],
)
def test_card_numbers_are_still_redacted(text):
    out, count = Redactor().redact(text)
    assert count == 1
    assert ":HMAC-SHA256:" in out


@pytest.mark.parametrize(
    "key,value",
    [
        ("card_number", "4111111111111112"),  # mistyped, fails the checksum
        ("cardNumber", 4111111111111111),
        ("credit_card_number", "378282246310006"),
        ("cc-number", "4111111111111112"),
    ],
)
def test_card_named_fields_are_redacted_without_a_checksum(key, value):
    out, count = Redactor().redact({key: value})
    assert count == 1
    assert str(out[key]).startswith("***REDACTED***")


@pytest.mark.parametrize("key,value", [("card_number", "3"), ("discard_no", "5000000000000000")])
def test_other_values_near_card_names_are_kept(key, value):
    assert Redactor().redact({key: value}) == ({key: value}, 0)


@pytest.mark.parametrize(
    "value",
    [
        "00000000-0000-4000-8000-000000000001",
        "12345678-1234-4234-8234-123456789012",
        "urn:uuid:00000000-0000-4000-8000-000000000001",
        "decision 00000000-0000-7000-8000-000000000001 approved",
        "abcdefab-2345-4123-9012-abcdefabcdef",
        "00000000-0000-0000-0000-000000000000",
        "00000000-0000-0000-0000-000000000001",
        "12345678-1234-1234-C234-123456789012",
    ],
)
def test_uuids_are_not_redacted(value):
    assert Redactor().redact({"decision_id": value})[0]["decision_id"] == value


@pytest.mark.parametrize(
    "text",
    [
        "00000000-0000-4000-8000-000000000001 4111 1111 1111 1111",
        "4111111111111111 00000000-0000-4000-8000-000000000001",
        "card 4111-1111-1111-1111, ref 00000000-0000-4000-8000-000000000001",
    ],
)
def test_card_beside_a_uuid_is_still_redacted(text):
    out = Redactor().redact({"note": text})[0]["note"]
    assert "1111 1111" not in out and "1111-1111" not in out and "4111111111111111" not in out
    assert "00000000-0000-4000-8000-000000000001" in out
