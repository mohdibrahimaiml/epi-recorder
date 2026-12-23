"""The redactor must stay linear on long unbroken text, with unchanged output."""

import random
import time

import pytest

from epi_core import redactor as redactor_module
from epi_core.redactor import Redactor

# Pieces chosen to hit the edges of the run-skipping shortcut: key names, email
# parts, run breakers, and non-ASCII characters that are ``\w`` or that
# IGNORECASE folds onto ASCII letters.
_FRAGMENTS = [
    "a", "Z", "1", "1111", "_", "-", ".", "%", "+", "~", "/", "=", ":", "@",
    " ", "\n", '"', "'", ",", ";", "&", ")", "é", "ſ", "K", "İ",
    "password", "passwd", "secret", "api_key", "private-key", "credential",
    "token", "tokens", "_value", "=hunter2hunter2", ": abcdefgh12345678",
    "=4096", "***", "[REDACTED", "true", "user@example.com", "@b.co", ".org",
]


def _corpus():
    rng = random.Random(1234)
    cases = [
        "1111-" * 300,
        "00000000-0000-" * 100,
        "x-password=hunter2hunter2 y.token=abcdefghijklmnop",
        "a@b.co+c@d.org_e@f.net%g@h.io",
        "token=abcdefghijklméx.token=abcdefghijklmnop",
    ]
    for _ in range(3000):
        cases.append("".join(rng.choices(_FRAGMENTS, k=rng.randint(1, 30))))
    return cases


@pytest.fixture(autouse=True)
def _fixed_secret(monkeypatch):
    monkeypatch.setenv("EPI_REDACTION_SECRET", "test-secret")


def test_output_identical_to_plain_re_sub(monkeypatch):
    redactor = Redactor()
    cases = _corpus()
    fast = [redactor.redact(case) for case in cases]

    # With the table empty every pattern goes through ``pattern.sub``.
    monkeypatch.setattr(redactor_module, "_RUN_HEADS", {})
    plain = [redactor.redact(case) for case in cases]

    for case, got, expected in zip(cases, fast, plain):
        assert got == expected, repr(case)
    assert sum(count for _, count in plain) > 1000


def test_shortcut_covers_the_three_quadratic_patterns():
    assert len(redactor_module._RUN_HEADS) == 3


@pytest.mark.parametrize(
    "text",
    [
        "1111-" * 8000,
        "00000000-0000-" * 2000,
        # The keywords and "@" are present, so skipping on their absence
        # would not be enough.
        "1111-" * 8000 + " password token a@b",
    ],
)
def test_long_unbroken_text_is_fast(text):
    redactor = Redactor()
    started = time.perf_counter()
    redactor.redact({"d": text})
    # Takes well under a second; the quadratic version took 13-28 s.
    assert time.perf_counter() - started < 5.0
