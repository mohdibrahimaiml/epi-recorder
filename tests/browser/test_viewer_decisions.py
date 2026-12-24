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


@pytest.fixture(scope="module")
def signed(tmp_path_factory):
    folder = tmp_path_factory.mktemp("decisions")
    server, tom = Server(), Device("Tom Becker")
    block, _ = review_block(
        documents={"Order.txt": b"3 items", f"{HOSTILE}.txt": b"x"}, change=["amount"], ai_says=HOSTILE,
        because=["No movement for 21 days"], about="order 10482",
    )
    request = build_request(tool="refund", arguments={"amount": 480, HOSTILE: HOSTILE}, review=block)
    changed = tom.answer(request, "change", changes={"amount": 320}, reason=f"1 of 3 arrived {HOSTILE}", server=server)
    block, note = review_block("Refund Omar Haddad?", test="deny")
    planted = build_request(tool="refund", arguments={"amount": 90}, request_id="r2", review=block)
    missed = tom.answer(planted, server=server)
    path = seal(
        folder / "proof.epi",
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
                verdict: seen('verdict-section'), sign_off: seen('attestation-section'), shown: seen('decisions-section'),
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


def test_text_from_the_file_is_never_run(signed, tmp_path, request):
    page = _open(request, signed[0], tmp_path)
    assert HOSTILE in page["decisions"]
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
