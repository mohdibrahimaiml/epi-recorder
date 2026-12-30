"""Browser: a file of decisions people signed must read as decisions.

It used to open with a big "PENDING", an unsigned sign-off form and raw JSON.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from epi_cli.view import _build_viewer_context, _inject_viewer_context
from epi_core.approvers import ApproverRegistry
from epi_core.container import EPI_CONTAINER_FORMAT_ENVELOPE, EPIContainer
from tests.browser.test_viewer_display_honesty import _extract_polyglot_viewer_html, _with_page
from tests.helpers.approval_writer import Device, Server, build_request, review_block, seal, steps

pytestmark = pytest.mark.browser
HOSTILE = "<img src=x onerror=document.title='owned'>"


@pytest.fixture()
def signed(tmp_path):
    server, tom = Server(), Device("Tom Becker")
    block, _ = review_block(
        documents={"Order.txt": b"3 items", f"{HOSTILE}.txt": b"x"}, change=["amount"], ai_says=HOSTILE,
        because=["No movement for 21 days", "Ana paid 480 EUR", HOSTILE], facts=["Ana paid 480 EUR", HOSTILE], about="order 10482",
    )
    request = build_request(tool="refund", arguments={"amount": 480, HOSTILE: HOSTILE}, review=block)
    changed = tom.answer(request, "change", changes={"amount": 320}, reason=f"1 of 3 arrived {HOSTILE}", server=server)
    block, note = review_block("Refund Omar Haddad?", test="deny")
    planted = build_request(tool="refund", arguments={"amount": 90}, request_id="r2", review=block)
    missed = tom.answer(planted, server=server)
    path = seal(
        tmp_path / "proof.epi",
        steps(request, changed, ran=True),
        steps(planted, missed, test={**note, "what_was_wrong": "It was delivered"}),
        key=server.key,
        card=server.team_card(tom),
    )
    assert EPIContainer.detect_container_format(path) == EPI_CONTAINER_FORMAT_ENVELOPE
    return path, tom, request, changed


def _open(request, epi: Path, folder: Path, width: int = 1200, context: dict | None = None) -> dict:
    page_file = _extract_polyglot_viewer_html(epi, folder / "page.html")
    if context is not None:
        _inject_viewer_context(page_file, context)
    manager, browser, page = _with_page(request.config)
    try:
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(page_file.as_uri(), wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        return page.evaluate(
            """() => {
              const seen = (id) => !document.getElementById(id).classList.contains('hidden');
              return {
                title: document.title,
                images: document.querySelectorAll('#document-root img').length,
                body: document.getElementById('document-root').innerText,
                decisions: document.getElementById('decisions-section').innerText,
                checks: [...document.querySelectorAll('.dec-check')].map((c) => [c.className, c.innerText]),
                said: [...document.querySelectorAll('.dec-row')].map((r) => [...r.children].map((c) => c.innerText.trim()))
                  .filter(([name]) => /said$|^Because$/.test(name)),
                verdict: seen('verdict-section'), sign_off: seen('attestation-section'), shown: seen('decisions-section'),
                fits: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
                line_width: Math.min(...[...document.querySelectorAll('.ev-summary')].map((e) => e.offsetWidth)),
              };
            }"""
        )
    finally:
        browser.close()
        manager.__exit__(None, None, None)


def test_the_file_opens_as_decisions_in_plain_words(signed, tmp_path, request):
    page = _open(request, signed[0], tmp_path)
    assert page["shown"] and not page["verdict"] and not page["sign_off"]
    assert "PENDING" not in page["body"]
    for words in (
        "Refund Ana Ruiz for a lost parcel?", "APPROVED WITH CHANGES", "order 10482", "No movement for 21 days",
        "480 320", "Order.txt (opened)", "looked at it for 1m 35s", "opened 2 of 2 documents", "1 of 3 arrived",
        "It ran.", "PLANTED TEST", "It was delivered", "it cannot check the signatures itself",
    ):
        assert words in " ".join(page["decisions"].split()), words
    assert "Tom Becker approved with changes" in page["body"]  # the timeline is in words too
    assert page["said"] == [
        ["The AI said", HOSTILE], ["Because", "No movement for 21 days"],
        ["The company’s own system said", f"Ana paid 480 EUR\n{HOSTILE}"],
    ], "the AI is not credited with what the company knows"


def test_reasons_from_older_software_stay_where_they_were(tmp_path, request):
    """It does not say which lines came from the company, so the page does not guess."""
    server, tom = Server(), Device("Tom Becker")
    asked = [
        build_request(tool="refund", arguments={}, request_id=f"r{n}", review=review_block(because=because, facts=facts)[0])
        for n, (because, facts) in enumerate([(["Ana paid 480 EUR"], None), ("not a list", 5)])
    ]
    path = seal(tmp_path / "old.epi", *[steps(a, tom.answer(a, server=server), ran=True) for a in asked], key=server.key)
    assert _open(request, path, tmp_path)["said"] == [["Because", "Ana paid 480 EUR"]]


def test_a_decision_says_what_was_on_the_button(tmp_path, request):
    """"APPROVED" next to "Decline Ana's loan?" can be read as: she gets it."""
    server, tom = Server(), Device("Tom Becker")
    values, longest = {"decision": "decline", "income": 1850}, "W" * 60  # as long as EPI Approvals allows

    def decided(number: int, decision: str = "approve", yes: str = "Decline the loan", **more):
        asked = build_request(
            tool="loan", arguments=values, request_id=f"r{number}",
            review=review_block("Decline Ana's loan?", change=[*values], yes=yes, no="Don't decline")[0],
        )
        answer = tom.answer(asked, decision, server=server, **more)
        if decision == "deny":
            return steps(asked, answer, blocked="a person said no")
        return steps(asked, answer, ran={**values, **more.get("changes", {})})

    loans = [
        decided(1),
        decided(2, "deny", reason="A second job"),
        decided(3, "change", changes={"decision": "approve"}, reason="Two jobs"),
        decided(4, yes=longest),
    ]
    labels = [
        "Yes: Decline the loan", "No: Don't decline", "Yes, with changes: decision decline → approve", f"Yes: {longest}",
    ]
    # Up to three are open. Of more, only the first line shows, so that line has to be right by itself.
    for count, width in ((3, 1200), (3, 390), (4, 1200), (4, 390)):
        path = seal(tmp_path / f"loans-{count}-{width}.epi", *loans[:count], key=server.key, card=server.team_card(tom))
        page = _open(request, path, tmp_path, width=width)
        shown = " ".join(page["decisions"].split())
        for label in labels[:count]:
            assert f"Decline Ana's loan? {label}" in shown, label
        for words in (
            "approved (“Decline the loan”), looked at it", "said no (“Don't decline”), looked at it",
            "approved with changes, looked at it",
        ):
            assert (words in shown) is (count == 3), words
        assert "APPROVED" not in shown and "REFUSED" not in shown
        assert shown.count("Decline the loan") == (2 if count == 3 else 1), "never at the one that gives her the loan"
        assert page["fits"], "nothing is wider than the screen"


def test_text_from_the_file_is_never_run(signed, tmp_path, request):
    page = _open(request, signed[0], tmp_path)
    assert HOSTILE in page["decisions"]
    assert page["images"] == 0 and page["title"] != "owned"


def test_the_words_on_a_button_are_never_run(tmp_path, request):
    server, tom = Server(), Device("Tom Becker")
    asked = [
        build_request(tool="loan", arguments={}, request_id=f"r{n}", review=review_block(yes=HOSTILE, no=HOSTILE)[0]) for n in range(2)
    ]
    path = seal(
        tmp_path / "hostile.epi",
        steps(asked[0], tom.answer(asked[0], server=server), ran=True),
        steps(asked[1], tom.answer(asked[1], "deny", reason="x", server=server), blocked="a person said no"),
        key=server.key,
    )
    page = _open(request, path, tmp_path)
    for words in (f"Yes: {HOSTILE}", f"No: {HOSTILE}", f"approved (“{HOSTILE}”)", f"said no (“{HOSTILE}”)"):
        assert words in page["decisions"], words
    assert page["images"] == 0 and page["title"] != "owned"


def test_epi_view_shows_what_the_free_tool_found(signed, tmp_path, request, monkeypatch):
    path, tom, asked, answer = signed
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))

    unknown = _open(request, path, tmp_path, context=_build_viewer_context(path))
    assert unknown["checks"][0] == [
        "dec-check warn",
        "The signature matches its key, but you have not confirmed whose key it is",
    ]

    ApproverRegistry().add_passkey(tom.card())
    trusted = _open(request, path, tmp_path, context=_build_viewer_context(path))
    assert [check[0] for check in trusted["checks"]] == ["dec-check pass", "dec-check pass"]

    bad = seal(tmp_path / "bad.epi", steps(asked, answer, ran={"amount": 9000}), key=Server().key)
    assert _open(request, bad, tmp_path, context=_build_viewer_context(bad))["checks"] == [
        ["dec-check fail", "arguments at execution differ from the approved arguments"]
    ]


def test_the_timeline_can_be_read_on_a_phone(signed, tmp_path, request):
    page = _open(request, signed[0], tmp_path, width=390)
    assert page["line_width"] > 200  # it used to be one letter wide
