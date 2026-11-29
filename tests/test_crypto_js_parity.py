"""Parity guard for the browser signer's manifest preimage.

``epi_viewer_static/crypto.js`` builds the manifest dict it signs from a
hard-coded field list. If ``ManifestModel`` gains an always-present field and
the JS list is not updated, browser Sign & Seal silently produces a signature
Python will reject. This test makes that drift a failure instead of a mystery.
"""

from __future__ import annotations

import re
from pathlib import Path

from epi_core.schemas import ManifestModel
from epi_core.serialize import MANIFEST_OMIT_NONE_FROM_HASH

CRYPTO_JS = Path(__file__).resolve().parents[1] / "epi_viewer_static" / "crypto.js"


def _js_default_keys() -> set[str]:
    source = CRYPTO_JS.read_text(encoding="utf-8")
    start = source.index("function epiExpandManifestForSigning")
    body = source[start:]
    body = body[body.index("const defaults"): body.index("const out =")]
    return set(re.findall(r"^\s{8}([a-z_]+):", body, re.MULTILINE))


def test_js_signing_fields_match_manifest_model() -> None:
    expected = (
        set(ManifestModel.model_fields)
        - set(MANIFEST_OMIT_NONE_FROM_HASH)
        - {"signature"}
    )
    actual = _js_default_keys()

    missing = expected - actual
    extra = actual - expected

    assert not missing, (
        "crypto.js epiExpandManifestForSigning is missing manifest fields: "
        f"{sorted(missing)}. Browser-signed manifests would not verify in Python."
    )
    assert not extra, (
        "crypto.js epiExpandManifestForSigning has fields ManifestModel does not: "
        f"{sorted(extra)}"
    )


def test_js_omits_optional_hash_fields_consistently() -> None:
    """Fields Python drops when None must not be forced into the JS defaults."""
    actual = _js_default_keys()
    assert not (actual & set(MANIFEST_OMIT_NONE_FROM_HASH))
