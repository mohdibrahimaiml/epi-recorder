"""The offer states its terms, and the sales script is not in the public repo.

Both of these have regressed before: the offer was published without its terms,
and an internal sales script sat in a world-readable folder.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLANS = REPO / "website" / "plans.html"
PRIVATE_SALES = REPO / "PRIVATE-EPI" / "SALES-QUESTIONS.md"

TERMS = [
    "within 2 working days of payment",
    "The first payment comes back in full if you ask within 14 days",
    "There is no setup fee and no notice period",
    "EPI Approvals and EPI Cloud are the two product names",
    "The person who built it, by email, within one business day",
    "EPI Cloud is $300 a month by card or invoice",
]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("&mdash;", "-")


def test_the_plans_page_states_the_terms():
    text = _text(PLANS)
    for term in TERMS:
        assert term in text, term
    # One public name for each product: the old invoice alias is gone.
    assert "EPI Cloud Startup" not in text
    assert "EPI Approvals is the product name on every plan" not in text


def test_refund_terms_and_price_page_say_the_same():
    """What purchasing reads in three places has to be one thing."""
    refund = _text(REPO / "website" / "refund.html")
    terms = _text(REPO / "website" / "terms.html")
    assert "ask within 14 days of your first payment" in refund and "refund it in full" in refund
    assert "renews automatically until cancelled" in terms
    for page in (refund, terms):
        assert "https://cloud.epilabs.org/account" in page, "cancelling is one link away"
    # EPI Cloud can be paid by card or invoice, and has its own refund terms.
    for page in (refund, terms):
        assert "EPI Cloud" in page and "$300 a month" in page and "by card" in page and "by invoice" in page
    assert "EPI Cloud costs $300 a month, by card or by invoice" in refund
    assert "ask within 14 days of your first payment" in refund and "refund it in full" in refund
    assert "For a card plan, cancel under Manage billing" in refund and "for an invoice plan, write to" in refund
    assert "card subscription renews monthly until cancelled" in terms
    assert "renews monthly until cancelled" in terms


def test_the_sales_script_is_not_tracked():
    tracked = subprocess.run(
        ["git", "ls-files", "internal", "PRIVATE-EPI"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "SALES-QUESTIONS.md" not in tracked
    assert not (REPO / "internal" / "SALES-QUESTIONS.md").exists()


def test_private_epi_is_ignored():
    if not PRIVATE_SALES.exists():
        return  # local-only folder; on a clean clone there is nothing to ignore
    result = subprocess.run(
        ["git", "check-ignore", str(PRIVATE_SALES)],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, "PRIVATE-EPI/ must stay out of the public repo"
