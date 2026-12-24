"""WP-PRICING-0: the public site sells one offer, not a hosted $199/$799 plan.

Originally this test pinned the Design Partner Program. That programme is gone:
the site now sells a readiness assessment and a full AI vendor review engagement,
and the assertions moved with it, so the guard against hosted-verification checkout
survives.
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
    assert "AI vendor review" in text
    assert PRICE in text
    assert "$10,000" in text and "$16,000" in text
    assert "one workflow" in text.lower()
    assert "create a free workspace" in text.lower()
    assert "request beta access" not in text.lower()
    assert "EPI Cloud" in text
    assert "id=\"tiersGrid\"" not in text
    assert "epi verify FILE --policy strict --witness-log received.jsonl --offline" in text
    # one offer, no discount ladder and no "custom pilot" bucket
    assert "Design Partner" not in text
    assert "Custom pilot" not in text
    assert "Founding price" not in text


def test_home_teaser_is_not_hosted_team_checkout():
    text = (WEBSITE / "index.html").read_text(encoding="utf-8")
    assert "Hosted \u00b7 Team" not in text
    assert "$199" not in text
    assert "$799" not in text
    # One product with one price; the other offers are one click away.
    assert "$500 a month" in text and f"{PRICE} a year" in text
    assert 'href="/plans"' in text
    records = (WEBSITE / "records" / "index.html").read_text(encoding="utf-8")
    assert "Hosted \u00b7 Team" not in records and "$199" not in records and "$799" not in records
    assert "AI vendor review" in records
    assert PRICE in records
    assert "free workspace" in records.lower()
