"""`record(...)` must forward its arguments to the session it builds.

`record("x.epi", customer="acme")` silently dropped `customer`, because one of
the three construction paths in `record()` forgot the keyword. The effect was
not cosmetic: without `customer`, the witness chain is keyed by the witness URL,
so the same customer pointed at a second URL started a new chain and a hidden
run left no visible gap in the customer's log.

This guards the forwarding directly, so the next forgotten keyword fails here
instead of in a witness audit.
"""

from __future__ import annotations

from pathlib import Path

from epi_recorder.api import record

PASSED_THROUGH = {
    "customer": "acme-bank",
    "case_id": "CLAIM-4471",
    "goal": "answer the question",
    "witness_url": "https://witness.example/epi",
    "witness_secret": "s3cret",
    "storage_url": "s3://acme-evidence",
}


def test_path_form_forwards_the_audience_arguments(tmp_path: Path):
    session = record(tmp_path / "claim.epi", **PASSED_THROUGH)

    for name, expected in PASSED_THROUGH.items():
        assert getattr(session, name) == expected, f"record() dropped {name}="


def test_zero_config_form_forwards_the_audience_arguments():
    handle = record(**PASSED_THROUGH)

    with handle as session:
        for name, expected in PASSED_THROUGH.items():
            assert getattr(session, name) == expected, f"record() dropped {name}="


def test_decorator_form_forwards_the_audience_arguments():
    @record(**PASSED_THROUGH)
    def decide():
        from epi_recorder.api import get_current_session

        return get_current_session()

    session = decide()
    for name, expected in PASSED_THROUGH.items():
        assert getattr(session, name) == expected, f"record() dropped {name}="
