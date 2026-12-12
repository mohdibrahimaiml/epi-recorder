"""Issue #153: viewer hardening.

1. The browser signing seed is session-only: never read from or written to
   localStorage, and a seed left behind by an older viewer is removed.
2. The fallback viewer (used when the web_viewer template is missing) carries a
   Content-Security-Policy and HTML-escapes the manifest it prints.

The CSP on the normal sealed viewer is covered by test_viewer_js_validation.py
and test_data_only_default.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from epi_core.container import MINIMAL_VIEWER_CSP, EPIContainer
from epi_core.schemas import ManifestModel
from epi_core.viewer_assets import inline_viewer_assets, load_viewer_assets

ROOT = Path(__file__).resolve().parents[1]
CRYPTO_JS = ROOT / "epi_viewer_static" / "crypto.js"
LEGACY_KEY = "epi.viewer.signingSeed.v1"

# Loads crypto.js the way the viewer does (as a classic script) with a fake
# localStorage that already holds a seed from an old viewer, then exercises
# epiResolveSigningSeed and reports every storage call it saw.
_NODE_HARNESS = r"""
const fs = require('fs');
const { webcrypto } = require('crypto');
if (!globalThis.crypto) globalThis.crypto = webcrypto;
const calls = [];
const store = new Map([[%(key)s, 'ab'.repeat(32)]]);
globalThis.localStorage = {
  getItem(k) { calls.push(['get', k]); return store.has(k) ? store.get(k) : null; },
  setItem(k, v) { calls.push(['set', k]); store.set(k, String(v)); },
  removeItem(k) { calls.push(['remove', k]); store.delete(k); },
};
const src = fs.readFileSync(%(path)s, 'utf8');
(0, eval)(src);
const afterLoad = { calls: calls.slice(), keys: [...store.keys()] };
(async () => {
  const a = await globalThis.epiResolveSigningSeed();
  const b = await globalThis.epiResolveSigningSeed('');
  const hex = (u) => Buffer.from(u).toString('hex');
  process.stdout.write(JSON.stringify({
    afterLoad,
    calls,
    keys: [...store.keys()],
    a: { source: a.source, seed: hex(a.seed), fp: a.fingerprint },
    b: { source: b.source, seed: hex(b.seed) },
    legacySeed: 'ab'.repeat(32),
  }));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


@pytest.fixture(scope="module")
def seed_run():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = _NODE_HARNESS % {
        "key": json.dumps(LEGACY_KEY),
        "path": json.dumps(str(CRYPTO_JS)),
    }
    proc = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_loading_the_viewer_removes_a_seed_left_by_an_old_viewer(seed_run):
    assert ["remove", LEGACY_KEY] in seed_run["afterLoad"]["calls"]
    assert LEGACY_KEY not in seed_run["afterLoad"]["keys"]


def test_signing_seed_is_never_read_from_or_written_to_storage(seed_run):
    ops = {op for op, _key in seed_run["calls"]}
    assert "get" not in ops
    assert "set" not in ops
    assert seed_run["keys"] == []
    # The old stored seed is not picked up either.
    assert seed_run["a"]["seed"] != seed_run["legacySeed"]


def test_signing_seed_is_stable_within_the_page_session(seed_run):
    assert seed_run["a"]["source"] == "session"
    assert seed_run["b"]["source"] == "session"
    assert seed_run["a"]["seed"] == seed_run["b"]["seed"]
    assert len(seed_run["a"]["seed"]) == 64
    assert len(seed_run["a"]["fp"]) == 16


def test_crypto_js_has_no_storage_write_left():
    src = CRYPTO_JS.read_text(encoding="utf-8")
    assert "localStorage.setItem" not in src
    assert "localStorage.getItem" not in src
    assert "sessionStorage" not in src.replace(
        "never persisted to localStorage, sessionStorage", ""
    ).replace("Never persisted to localStorage, sessionStorage", "")


def test_minimal_viewer_has_csp_and_escapes_manifest():
    manifest = ManifestModel(cli_command='x </pre><script>alert(1)</script>')
    page = EPIContainer._create_minimal_viewer(manifest)
    assert (
        f'<meta http-equiv="Content-Security-Policy" content="{MINIMAL_VIEWER_CSP}">'
        in page
    )
    assert "default-src 'none'" in MINIMAL_VIEWER_CSP
    assert "connect-src 'none'" in MINIMAL_VIEWER_CSP
    assert "script-src" not in MINIMAL_VIEWER_CSP
    assert "<script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_viewer_template_has_no_byte_order_mark():
    raw = (ROOT / "web_viewer" / "index.html").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")


def test_inlining_drops_a_byte_order_mark_from_the_template():
    assets = load_viewer_assets()
    page = inline_viewer_assets(
        "\ufeff" + assets["template_html"],
        css_styles=assets["css_styles"],
        jszip_js=assets["jszip_js"],
        crypto_js=assets["crypto_js"],
        app_js=assets["app_js"],
    )
    assert page.startswith("<!DOCTYPE html>")
