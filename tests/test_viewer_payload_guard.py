"""Opening a polyglot .epi in a browser must not show the ZIP bytes.

The binary payload follows the viewer HTML. Without a guard the browser
renders it as text under the footer ("PK...mimetype...").
"""
from __future__ import annotations

from pathlib import Path

from epi_core.container import (
    EPI_CONTAINER_FORMAT_ENVELOPE,
    EPI_ZIP_MARKER,
    VIEWER_PAYLOAD_GUARD,
    EPIContainer,
)
from tests.helpers.artifacts import make_decision_epi


def test_zip_payload_sits_inside_a_hidden_plaintext_element(tmp_path: Path) -> None:
    epi_path, _ = make_decision_epi(tmp_path, container_format=EPI_CONTAINER_FORMAT_ENVELOPE)
    data = epi_path.read_bytes()

    marker = data.index(EPI_ZIP_MARKER)
    assert data[:marker].endswith(VIEWER_PAYLOAD_GUARD.encode("utf-8"))
    # Nothing else may follow the guard but the marker and the ZIP itself.
    assert data[marker + len(EPI_ZIP_MARKER):].startswith(b"PK\x03\x04")


def test_guard_keeps_the_viewer_integrity_check_passing(tmp_path: Path) -> None:
    epi_path, _ = make_decision_epi(tmp_path, container_format=EPI_CONTAINER_FORMAT_ENVELOPE)
    ok, detail = EPIContainer.verify_polyglot_viewer(epi_path)
    assert ok, detail
