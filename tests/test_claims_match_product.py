"""Guards for the v4.11.0 claims pass.

These are static checks on the public copy and docs. They fail if a claim that
was corrected drifts back to something the product does not do.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SITE = REPO / "website"
DOCS = REPO / "docs"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def test_plans_page_claims_match_the_code() -> None:
    text = _read(SITE / "plans.html")
    assert "Kept while subscribed" in text
    assert "7 years while subscribed" not in text
    # One name for one product: the package name may appear only inside the
    # collapsed technical mapping block for IT, never in buyer-facing copy.
    import re

    without_tech = re.sub(r'<details class="tech-mapping".*?</details>', "", text, flags=re.S)
    assert "epi-enterprise" not in without_tech
    # The gateway and the adapters need an Enterprise licence (scripts/issue_license.py, FEATURES).
    assert "The team gateway, the framework adapters and the guardrails runtime come with Enterprise." in text
    assert "within 2 working days of payment" in text
    # The DPA is not claimed as signed; the policy says what is true today.
    assert "data processing agreement (we sign ours or review yours)" in text
    assert "signed DPA" not in text
    # One name for one product everywhere: the old invoice alias is gone.
    assert "EPI Cloud Startup" not in text
    # Upgrades extend existing files.
    assert "Upgrading extends the files you already have" in text


def test_refund_page_describes_the_real_plan_change_path() -> None:
    text = _read(SITE / "refund.html")
    assert "<strong>Moving to Enterprise.</strong> Write to us." in text
    assert "An upgrade takes effect straight away" not in text
    # Nobody can buy these any more. Whoever has one keeps the refund that was promised,
    # and the retired plan names are gone from the page.
    assert "a plan that we no longer sell, the 14-day refund above applies" in text
    for old_name in ("Growth", "Hosted", "Team"):
        assert f"(Growth, Hosted or Team)" not in text
    assert "Growth, Hosted" not in text
    # EPI Cloud has its own invoice-only refund section.
    assert '<section id="epi-cloud"' in text
    assert "EPI Cloud costs $300 a month, by card or by invoice" in text
    assert "ask within 14 days of your first payment" in text and "refund it in full" in text


def test_contact_form_posts_before_it_falls_back_to_email() -> None:
    js = _read(SITE / "js" / "contact.js")
    assert 'window.EPI_CONTACT_ENDPOINT = "https://cloud.epilabs.org/contact"' in js
    assert "work_email" in js
    assert "website" in js  # honeypot field
    assert "mailtoFallback(d)" in js
    plans = _read(SITE / "plans.html")
    assert 'name="website"' in plans
    assert "Send message" in plans
    privacy = _read(SITE / "privacy.html")
    assert "12 months" in privacy
    assert "on Render" not in privacy


def test_retention_doc_names_only_current_plans() -> None:
    text = _read(DOCS / "DATA-RETENTION.md")
    assert "| EPI Cloud | 3 | 1,000 a year | kept while subscribed | unlimited |" in text
    assert "| EPI Approvals |" in text
    assert "| Enterprise |" in text
    assert "| Startup |" not in text
    assert "| Growth |" not in text
    assert "| Business |" not in text
    assert "| Team |" not in text
    assert "kept while subscribed" in text
    assert "90-day export window" in text
    assert "Upgrading extends existing files" in text


def test_cloud_doc_does_not_invent_add_on_prices() -> None:
    text = _read(DOCS / "CLOUD.md")
    assert "more by agreement" in text
    assert "| EPI Cloud | $300 / month, card or invoice |" in text
    assert "+$100/month each" not in text
    assert "+$150/month each" not in text
    assert "7 years while subscribed" not in text


def test_no_page_promises_that_a_review_is_passed_or_a_rule_is_met() -> None:
    """We give evidence for a customer's or an authority's review; we never promise a pass."""
    for name in ("index", "plans", "approvals", "pilot", "fintech", "banks", "health-insurers", "ai-agents", "guides/rbi-ai-guidance/index"):
        page = _read(SITE / f"{name}.html").lower()
        for promise in ("pass the review", "pass a review", "pass your customer", "makes you compliant", "guarantees compliance", "fully compliant"):
            assert promise not in page, (name, promise)


def test_each_door_says_what_is_missing_today() -> None:
    """The first question of a bank or a health plan. Better on the page than found in the third meeting."""
    for name in ("fintech", "banks", "health-insurers"):
        page = _read(SITE / f"{name}.html")
        missing = page[page.index("What is missing today") :]
        assert "SOC 2" in missing and "Customer stories" in missing, name
    assert "business associate agreement" in _read(SITE / "health-insurers.html")
    assert "What the file shows, and what it does not" in _read(SITE / "ai-agents.html")


def test_customers_staff_may_sign_only_on_a_server_of_their_own() -> None:
    """What the licence allows since EPI Approvals 1.5.2, with its condition, on the price page and in the guide."""
    plans = " ".join(_read(SITE / "plans.html").split())
    assert "You run a separate server for each customer" in plans
    assert 'href="/it-guide#if-your-customers-people-sign"' in plans
    assert 'id="if-your-customers-people-sign"' in _read(SITE / "it-guide.html")
    assert "Never put two customers on one server" in " ".join(_read(DOCS / "APPROVALS-IT-GUIDE.md").split())


def test_the_medicare_numbers_come_with_their_source_and_their_limits() -> None:
    page = _read(SITE / "health-insurers.html")
    part = page[page.index('aria-labelledby="medicare"') : page.index('aria-labelledby="states"')]
    for needed in ("99% right", "50% right", "146 denials and 344 approvals", "first three months of 2026",
                   "wiser-six-month-report", "We read excerpts of it", "whether software or people", "None of these numbers are about EPI"):
        assert needed in part, needed


def test_the_stop_button_is_described_with_its_limit() -> None:
    """It stops what goes through EPI Approvals, not an AI that has a password of its own to a bank."""
    for name in ("approvals", "security", "ai-agents"):
        page = _read(SITE / f"{name}.html")
        assert "can stop" in page, name
        assert "of its own" in page, name
    guide = _read(DOCS / "APPROVALS-IT-GUIDE.md")
    assert "## Stop an AI" in guide and "**It stops what goes through EPI Approvals.**" in guide


def test_witness_is_a_paid_feature_and_paid_plans_keep_files_while_subscribed() -> None:
    plans = _read(SITE / "plans.html")
    # The hosted witness is part of every paid plan, unlimited there; Free does not witness.
    assert "Recording and verifying are unlimited and never counted, and so is witnessing on every paid plan." in plans
    assert "Every decision witnessed, unlimited." not in plans
    assert ">Outside witness</th>" in plans
    records = _read(SITE / "records" / "index.html")
    assert "EPI Cloud is $300 a month by card or invoice on its own" in records
    assert "included in EPI Approvals from $500 a month" in records
    assert "but does not witness" in records
    readme = _read(REPO / "README.md")
    assert "Free records, seals and shares but does not witness" in readme
    # All paid plans keep files while subscribed; no plan row says "1 year".
    assert plans.count("Kept while subscribed") >= 3
    assert '<td style="padding:0.7rem 0.6rem">1 year</td>' not in plans
    retention = _read(DOCS / "DATA-RETENTION.md")
    assert "| EPI Cloud | 3 | 1,000 a year | kept while subscribed | unlimited |" in retention
    assert "| EPI Approvals | 3 | 1,000 a year | kept while subscribed | unlimited |" in retention
    cloud = _read(DOCS / "CLOUD.md")
    assert "| 1,000 / year | kept while subscribed |" in cloud


def test_readme_describes_the_real_checkout() -> None:
    readme = _read(REPO / "README.md")
    assert "there is no public checkout" not in readme
    assert "It is self-serve by card." in readme
    assert "$300 a month by card, or by invoice on request" in readme
    assert "not a second priced product" not in readme


def test_readme_release_line_does_not_go_stale_on_pypi() -> None:
    # PyPI shows the README of the published release; "publish pending" there is always false.
    readme = _read(REPO / "README.md")
    assert "publish pending" not in readme


def test_a_buyer_can_start_alone_or_book_a_demo() -> None:
    """Most buyers want to try it without talking to anyone; the others book a session.

    Both ways are on the first screen of the pages where somebody decides.
    """
    home = _read(SITE / "index.html")
    plans = _read(SITE / "plans.html")
    approvals = _read(SITE / "approvals.html")
    trial = 'href="https://cloud.epilabs.org/approvals"'
    for page in (home, plans, approvals):
        body = page[page.index("<main") : page.index("</main>")]
        first_screen = body[: body.index("<h2")]
        assert trial in first_screen
        assert body.count(trial) >= 2, "and again where the price is"
        assert "Book a 30-minute demo</a>" in body
    assert '<a href="/plans#contact" class="z-btn-ghost">Book a 30-minute demo</a>' in home
    assert '<a href="#contact" class="z-btn-primary">Book a 30-minute demo</a>' in plans
    assert "<option selected>A 30-minute demo</option>" in plans
    # The verifier stays one click away: checking a file never needs us.
    assert 'href="/verify/"' in home


def test_cloud_doc_never_says_the_witness_is_ungated() -> None:
    """docs/CLOUD.md must not contradict the paid-only hosted witness."""
    cloud = _read(DOCS / "CLOUD.md")
    assert "never gated" not in cloud
    assert "always accepted and chained" not in cloud
    assert "402 `plan_required`" in cloud
