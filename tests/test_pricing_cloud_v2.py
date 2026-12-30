"""The public site sells two paid products, not a hosted $199/$799 plan.

EPI Approvals is $500 a month or $5,000 a year; EPI Cloud is $300 a month by
card or invoice, or included in EPI Approvals. The old Design Partner and
review offers stay gone.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WEBSITE = REPO / "website"

PRICE = "$5,000"


def test_plans_does_not_sell_hosted_199_799():
    text = (WEBSITE / "plans.html").read_text(encoding="utf-8")
    assert "$199" not in text
    assert "$799" not in text
    assert "Hosted Plan" not in text
    assert "Team Plan" not in text
    assert "EPI Approvals" in text and PRICE in text
    assert "EPI Cloud" in text and "$300 / month" in text
    assert "by card or invoice" in text
    assert "Subscribe by card" in text
    assert "https://cloud.epilabs.org/cloud/buy" in text
    assert "Write to us" in text
    assert "by invoice only" not in text
    assert "first workflow" in text.lower()
    assert "create a free account" in text.lower()
    assert "request beta access" not in text.lower()
    assert 'id="tiersGrid"' not in text
    assert "epi verify FILE --policy strict --witness-log received.jsonl --offline" in text
    # two products, no discount ladder and no "custom pilot" bucket
    assert "Design Partner" not in text
    assert "Custom pilot" not in text
    assert "Founding price" not in text
    assert "not a second priced product" not in text
    assert "not a separate purchase" not in text


def test_home_teaser_is_not_hosted_team_checkout():
    text = (WEBSITE / "index.html").read_text(encoding="utf-8")
    assert "Hosted \u00b7 Team" not in text
    assert "$199" not in text
    assert "$799" not in text
    # Two products with their prices; the other offers are one click away.
    assert "$500 a month" in text and f"{PRICE} a year" in text
    assert "$300 a month" in text and "by card or invoice" in text
    assert "https://cloud.epilabs.org/cloud/buy" in text
    assert "https://cloud.epilabs.org/approvals/buy" in text
    assert "Buy by card" in text
    assert 'href="/plans"' in text
    approvals = (WEBSITE / "approvals.html").read_text(encoding="utf-8")
    assert "https://cloud.epilabs.org/approvals/buy" in approvals
    assert "Buy by card" in approvals
    records = (WEBSITE / "records" / "index.html").read_text(encoding="utf-8")
    assert "Hosted \u00b7 Team" not in records and "$199" not in records and "$799" not in records
    assert "EPI Approvals" in records and "$500 a month" in records
    assert "EPI Cloud" in records and "$300 a month" in records
    assert "free account" in records.lower()
