"""Browser: what a reader sees for each kind of record.

Two kinds of .epi reach the same viewer:

* a record sealed by the MCP server (the Claude connector): its contents were
  supplied by whoever sealed it, nothing was instrumented, and it has no
  decision or human sign-off;
* a record made by the recorder: it can carry a verdict and an attestation.

The first must not be dressed as the second (no empty "verdict" and "sign-off"
sections, no "forensic record" title, no "UNDECLARED" scope, no "+-" times),
and the second must keep everything it had. Neither page may paint green: a
page cannot verify the file that carries it (see test_viewer_display_honesty).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from epi_core.container import EPI_CONTAINER_FORMAT_ENVELOPE
from tests.browser.test_viewer_display_honesty import (
    _extract_polyglot_viewer_html,
    _with_page,
)
from tests.helpers.artifacts import make_decision_epi

pytestmark = pytest.mark.browser


def _read_page(request, html: Path) -> dict:
    manager, browser, page = _with_page(request.config)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(html.as_uri(), wait_until="load")
        page.locator("#boot-overlay").wait_for(state="hidden", timeout=15000)
        # The signer fingerprint is filled in asynchronously (WebCrypto); give
        # it a moment, and let the test that cares assert on what is shown.
        try:
            page.wait_for_function(
                "() => (document.getElementById('ind-identity')?.innerText || '')"
                ".trim().startsWith('key ')",
                timeout=5000,
            )
        except Exception:
            pass
        info = page.evaluate(
            """() => {
              const shown = (el) => el && !el.hidden && getComputedStyle(el).display !== 'none';
              return {
                label: document.querySelector('#doc-header .doc-label')?.innerText || '',
                pills: document.getElementById('header-pills')?.innerText || '',
                help: document.getElementById('verify-help')?.innerText || '',
                sections: [...document.querySelectorAll('#document-root section[id]')]
                  .filter(shown)
                  .map((s) => [s.id, s.querySelector('.section-label')?.innerText || '']),
                nav: [...document.querySelectorAll('a[href^="#"]')]
                  .filter(shown)
                  .map((a) => a.innerText.trim())
                  .filter((t) => /^§\\d/.test(t)),
                scope: document.getElementById('diag-scope')?.innerText || '',
                trace: document.getElementById('evidence-trace')?.innerText || '',
                badges: [...document.querySelectorAll('.ev-fidelity')].map((b) => b.innerText),
                deltas: [...document.querySelectorAll('.ev-ts-delta')]
                  .map((d) => d.innerText.trim()),
                identity: document.getElementById('ind-identity')?.innerText || '',
              };
            }"""
        )
    finally:
        browser.close()
        manager.__exit__(None, None, None)
    info["errors"] = errors
    return info


def _assert_sections_numbered_in_order(info: dict) -> None:
    numbers = [re.match(r"\s*(\d+)\.0", label).group(1) for _, label in info["sections"]]
    assert numbers == [str(i) for i in range(1, len(numbers) + 1)], info["sections"]
    nav = [re.match(r"§(\d+)", n).group(1) for n in info["nav"]]
    assert nav == [str(i) for i in range(len(nav))], info["nav"]


def _assert_not_green(info: dict) -> None:
    pills = " ".join(info["pills"].upper().split())
    assert "INTEGRITY VERIFIED" not in pills and "SIGNATURE VALID" not in pills, pills
    assert "INTEGRITY NOT VERIFIED HERE" in pills, pills
    # ...and the reader is told it is not a failure and how to check.
    assert "Not a failure" in info["help"] and "epi verify" in info["help"], info["help"]


def test_connector_sealed_record_reads_as_what_it_is(tmp_path, request, monkeypatch):
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(tmp_path))
    from epi_mcp.records import seal_record

    sealed = seal_record(
        [
            {"kind": "user.message", "content": {"text": "Seal this chat."},
             "fidelity": "verbatim", "ts": "2026-12-17T21:00:00Z"},
            # Earlier than the first event: the gap must read as a minus.
            {"kind": "agent.message", "content": {"text": "Sealing it now."},
             "fidelity": "summary", "ts": "2026-12-17T20:55:00Z"},
            {"kind": "artifact.attached",
             "content": {"filename": "shot.png", "sha256": "ab" * 32,
                         "description": "A screenshot"}},
        ],
        goal="Chat seal",
    )
    html = _extract_polyglot_viewer_html(Path(sealed["epi_path"]), tmp_path / "mcp.html")
    info = _read_page(request, html)

    assert info["errors"] == []
    _assert_not_green(info)
    assert "SEALED_RECORD" in info["label"].upper(), info["label"]
    assert "SUPPLIED BY THE CALLER" in info["label"].upper(), info["label"]
    assert "FORENSIC" not in info["label"].upper(), info["label"]

    ids = [sid for sid, _ in info["sections"]]
    assert "verdict-section" not in ids and "attestation-section" not in ids, ids
    assert "evidence-trace" in ids and "integrity-status" in ids, ids
    _assert_sections_numbered_in_order(info)

    assert info["scope"].strip().upper() == "CALLER-PROVIDED", info["scope"]

    trace = info["trace"]
    assert "+-" not in trace, trace
    assert "\u2212300.000s" in trace, trace
    assert "Seal this chat." in trace and "Sealing it now." in trace
    # Bookkeeping the sealer adds is not shown as if it were the message.
    assert "_epi_provenance" not in trace and "_epi_capture" not in trace
    assert "Attached shot.png" in trace and "A screenshot" in trace, trace
    # The badge says, in visible text, whose word it is.
    assert [b.upper() for b in info["badges"]] == [
        "DECLARED: VERBATIM", "DECLARED: SUMMARY", "INFERRED: HASH ONLY"
    ]


def test_recorder_record_keeps_its_verdict_and_sign_off(tmp_path, request):
    artifact, _key = make_decision_epi(
        tmp_path, container_format=EPI_CONTAINER_FORMAT_ENVELOPE
    )
    html = _extract_polyglot_viewer_html(artifact, tmp_path / "decision.html")
    info = _read_page(request, html)

    assert info["errors"] == []
    _assert_not_green(info)
    assert "SEALED_RECORD" not in info["label"].upper(), info["label"]
    ids = [sid for sid, _ in info["sections"]]
    assert "verdict-section" in ids and "attestation-section" in ids, ids
    _assert_sections_numbered_in_order(info)
    assert info["scope"].strip().upper() != "CALLER-PROVIDED", info["scope"]
    assert "+-" not in info["trace"]


def test_offsets_never_measured_from_a_received_time(tmp_path, request, monkeypatch):
    """A record whose first event has no real time: offsets between the real
    times are measured from the first real one, never from a receive time."""
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(tmp_path))
    from epi_mcp.records import seal_record

    sealed = seal_record(
        [
            {"kind": "user.message", "content": {"text": "no time"}},
            {"kind": "tool.response", "content": {"result": "CI green"},
             "timestamp": "2026-12-17T21:57:45Z"},
            {"kind": "assistant.message", "content": {"text": "no time either"}},
            {"kind": "tool.response", "content": {"result": "merged"},
             "timestamp": "2026-12-17T22:24:36Z"},
        ],
        goal="Mixed times",
    )
    html = _extract_polyglot_viewer_html(Path(sealed["epi_path"]), tmp_path / "mixed.html")
    info = _read_page(request, html)

    assert info["errors"] == []
    assert info["deltas"] == ["received", "+0.000s", "received", "+1611.000s"], info["deltas"]


def test_signer_shown_as_the_fingerprint_epi_keys_trust_uses(tmp_path, request, monkeypatch):
    """The page and the seal's trust command must name the signer the same way."""
    monkeypatch.setenv("EPI_MCP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_MCP_OUTPUT_DIR", str(tmp_path))
    from epi_core.container import EPIContainer
    from epi_core.keys import key_fingerprint
    from epi_mcp.records import seal_record

    sealed = seal_record([{"kind": "user.message", "content": {"text": "hi"}}], goal="g")
    epi = Path(sealed["epi_path"])
    expected = key_fingerprint(EPIContainer.read_manifest(epi).public_key)
    html = _extract_polyglot_viewer_html(epi, tmp_path / "fp.html")
    info = _read_page(request, html)

    assert info["errors"] == []
    assert info["identity"].strip() == f"key {expected}", (info["identity"], expected)
