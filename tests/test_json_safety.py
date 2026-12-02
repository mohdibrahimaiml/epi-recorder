"""Values RFC 8785 cannot encode must not abort the program being recorded.

`rfc8785.dumps` raises ``IntegerDomainError`` for any integer outside
±(2**53 - 1) — nanosecond timestamps, database ids, tweet-style ids. That raise
used to happen inside the caller's ``session.log(...)``, so a recorder broke
the agent it was supposed to observe.

The value is kept, not dropped: it becomes ``{"$number": "<digits>"}`` before
the step is hashed, so the file remains plain JSON, the exact digits survive,
and a verifier that knows nothing about EPI still hashes it correctly.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from epi_core.json_safety import MAX_SAFE_INTEGER, make_json_safe
from epi_core.trust import verify_embedded_manifest_signature
from epi_recorder.api import get_current_session, record


class TestMakeJsonSafe:
    def test_safe_integers_are_untouched(self):
        assert make_json_safe(0) == 0
        assert make_json_safe(MAX_SAFE_INTEGER) == MAX_SAFE_INTEGER
        assert make_json_safe(-MAX_SAFE_INTEGER) == -MAX_SAFE_INTEGER

    def test_large_integer_keeps_its_digits(self):
        assert make_json_safe(2**53) == {"$number": "9007199254740992"}
        assert make_json_safe(-(2**63)) == {"$number": "-9223372036854775808"}
        assert make_json_safe(10**40) == {"$number": "1" + "0" * 40}

    def test_non_finite_floats_are_tagged(self):
        assert make_json_safe(float("nan")) == {"$number": "NaN"}
        assert make_json_safe(float("inf")) == {"$number": "Infinity"}
        assert make_json_safe(float("-inf")) == {"$number": "-Infinity"}
        assert make_json_safe(1.5) == 1.5

    def test_bytes_are_base64(self):
        assert make_json_safe(b"\x00\xff") == {"$bytes": "AP8="}

    def test_nested_containers(self):
        payload = {"amount": 2**60, "items": [1, 2, 2**70], "ok": True}
        assert make_json_safe(payload) == {
            "amount": {"$number": str(2**60)},
            "items": [1, 2, {"$number": str(2**70)}],
            "ok": True,
        }

    def test_sets_are_ordered_deterministically(self):
        assert make_json_safe({"tags": {"b", "a"}}) == {"tags": ["a", "b"]}

    def test_plain_payload_is_returned_unchanged(self):
        payload = {"a": 1, "b": [1.5, "x"], "c": {"d": None}}
        assert make_json_safe(payload) is payload

    def test_int_and_string_do_not_collide(self):
        as_number = json.dumps(make_json_safe(2**53), sort_keys=True)
        as_string = json.dumps(make_json_safe(str(2**53)), sort_keys=True)
        assert as_number != as_string


class TestRecordingSurvives:
    @pytest.mark.parametrize(
        "value",
        [2**53, 2**63 + 1, 10**40, float("nan"), float("inf"), b"\x00\x01"],
        ids=["2^53", "2^63+1", "10^40", "nan", "inf", "bytes"],
    )
    def test_seals_and_verifies(self, tmp_path: Path, value):
        out = tmp_path / "unusual.epi"

        with record(str(out), goal="unusual values"):
            session = get_current_session()
            session.log("decision", action="approve", amount=value)

        assert out.is_file(), "the seal must still happen"
        with zipfile.ZipFile(out) as archive:
            steps = [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]
        assert any(json.dumps(step).find("$number") != -1 or "$bytes" in json.dumps(step)
                   for step in steps)

        manifest = _manifest(out)
        valid, _, message = verify_embedded_manifest_signature(manifest)
        assert valid is True, message

    def test_two_signed_integers_keep_their_exact_values(self, tmp_path: Path):
        out = tmp_path / "both.epi"
        with record(str(out), goal="two big ids"):
            session = get_current_session()
            session.log("decision", tiny=2**53, huge=2**70)

        with zipfile.ZipFile(out) as archive:
            text = archive.read("steps.jsonl").decode("utf-8")
        assert str(2**53) in text and str(2**70) in text


def _manifest(path: Path):
    from epi_core.container import EPIContainer

    return EPIContainer.read_manifest(path)
