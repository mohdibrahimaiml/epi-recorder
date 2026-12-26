"""The browser's witness digest and verdict match the CLI's, without a browser.

`epi_core.webhook.witness_content_digest` is what the witness payload stores for
a repacked file. If the page computed a different digest, every approved file
would look like a different version. This runs the real page script in Node and
compares the two, then checks the four verdicts.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from tests.helpers.approval_writer import Device, Server
from tests.helpers.witness import decision, told

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "docs" / "assets" / "demo-insurance-claim-adjudication.epi"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');
const el = () => ({ _v:'', set textContent(v){this._v=v;}, get textContent(){return this._v;},
  get innerHTML(){return String(this._v);}, set innerHTML(v){this._v=v;}, style:{}, dataset:{}, children:[],
  classList:{add(){},remove(){},toggle(){}}, addEventListener(){}, appendChild(){}, setAttribute(){},
  getAttribute(){return null;}, querySelector(){return null;}, querySelectorAll(){return [];} });
const document = { readyState:'loading', addEventListener(){}, removeEventListener(){},
  createElement: el, createTextNode:(t)=>({textContent:t}), getElementById(){return null;},
  querySelector(){return null;}, querySelectorAll(){return []}, body:el(), documentElement:el(), head:el() };
const window = { addEventListener(){}, removeEventListener(){}, location:{protocol:'file:',href:'file:///x',search:''},
  localStorage:{getItem(){return null},setItem(){}}, matchMedia(){return{matches:false,addEventListener(){}}} };
const ctx = { document, window, console, navigator:{clipboard:{writeText(){}},userAgent:'node'},
  JSZip:function(){}, Blob:function(){}, FileReader:function(){}, URL,
  setTimeout, clearTimeout, setInterval, clearInterval, TextEncoder, TextDecoder, atob, btoa,
  fetch:()=>Promise.resolve({ok:false,json:()=>Promise.resolve({})}),
  crypto: crypto.webcrypto, location: window.location, localStorage: window.localStorage };
ctx.globalThis = ctx; ctx.self = ctx; ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('website/js/epi-manifest-preimage.js','utf8'), ctx, {filename:'preimage.js'});
vm.runInContext(fs.readFileSync('website/js/decisions.js','utf8'), ctx, {filename:'decisions.js'});
vm.runInContext(fs.readFileSync('website/js/home-verify.js','utf8'), ctx, {filename:'home-verify.js'});

(async () => {
  if (process.argv[3]) {
    // Files with people's decisions: { name: { steps, log, intact } }
    const asked = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')), out = {};
    for (const [name, one] of Object.entries(asked)) {
      const found = await ctx.epiDecisions.read(one.steps), log = ctx.epiParseWitnessLog(one.log);
      out[name] = ctx.epiWitnessVerdict({ goal: 'Refund a lost parcel?', workflow_id: 'w1' }, 'b', 'a', null, log, one.intact, found);
      out[name].line = ctx.epiWitnessLine({ witness: out[name] });
    }
    return console.log(JSON.stringify(out));
  }
  const manifest = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const digest = await ctx.epiWitnessContentDigest(manifest);
  const verdict = ctx.epiWitnessVerdict;
  const fileSha = 'a'.repeat(64), manifestHash = 'b'.repeat(64);
  const line = { workflow_id: manifest.workflow_id, manifest_hash: manifestHash,
                 file_sha256: fileSha, goal: manifest.goal, received_at: '2026-10-30T10:00:00+00:00' };
  const log = { signed: false, reports: [line] };
  const otherRun = Object.assign({}, manifest, { workflow_id: '00000000-0000-0000-0000-000000000000' });
  const unrelated = Object.assign({}, manifest, { workflow_id: '11111111-1111-1111-1111-111111111111', goal: 'something else' });
  console.log(JSON.stringify({
    digest,
    exact: verdict(manifest, manifestHash, fileSha, null, log).status,
    differentBytes: verdict(manifest, 'c'.repeat(64), 'd'.repeat(64), null, log).status,
    otherRun: verdict(otherRun, 'e'.repeat(64), 'f'.repeat(64), null, log).status,
    otherRunDetail: verdict(otherRun, 'e'.repeat(64), 'f'.repeat(64), null, log).detail,
    unrelated: verdict(unrelated, '1'.repeat(64), '2'.repeat(64), null, log).status,
    signed: verdict(manifest, manifestHash, fileSha, null, Object.assign({}, log, {signed: true})).status,
  }));
})();
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    raw = SAMPLE.read_bytes()
    marker = b"\n<!-- EPI_ZIP_PAYLOAD_START -->\n"
    index = raw.find(marker)
    with zipfile.ZipFile(io.BytesIO(raw[index + len(marker):] if index >= 0 else raw)) as zf:
        manifest = json.loads(zf.read("manifest.json"))

    work = tmp_path_factory.mktemp("witness-js")
    manifest_path = work / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    harness = work / "harness.js"
    harness.write_text(HARNESS, encoding="utf-8")

    run = subprocess.run(
        ["node", str(harness), str(manifest_path)],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_browser_content_digest_matches_python(result):
    from epi_core.container import EPIContainer
    from epi_core.webhook import witness_content_digest

    expected = witness_content_digest(EPIContainer.read_manifest(SAMPLE))
    assert result["digest"] == expected


def test_browser_verdicts_match_the_cli(result):
    assert result["exact"] == "WITNESSED"
    assert result["differentBytes"] == "MISMATCH"
    assert result["otherRun"] == "MISMATCH"
    assert "a different version of" in result["otherRunDetail"]
    assert result["unrelated"] == "NOT IN WITNESS LOG"
    assert result["signed"] == "NOT CONFIRMED"


def test_a_file_with_decisions_is_compared_decision_by_decision(tmp_path):
    """The witness never heard of the file, only of every decision. `epi verify` says the same."""
    server, tom = Server(), Device("Tom Becker")
    one, two = decision(server, tom, "1", 480, new=160, reason="1 item"), decision(server, tom, "2", 95)
    again = decision(server, tom, "2", 9)
    text = lambda *some: "\n".join(json.dumps(step) for item in some for step in item.record)  # noqa: E731
    asked = {
        "heard": {"steps": text(one, two), "log": told(one, two).own_log()},
        "in part": {"steps": text(one, two), "log": told(one).own_log()},
        "something else": {"steps": text(again), "log": told(two).own_log()},
        "only others": {"steps": text(one), "log": told(two).own_log()},
        "with stamps": {"steps": text(one), "log": json.dumps(told(one).document())},
        "changed file": {"steps": text(one), "log": told(one).own_log(), "intact": False},
    }
    (tmp_path / "asked.json").write_text(json.dumps(asked), encoding="utf-8")
    (tmp_path / "none.json").write_text("{}", encoding="utf-8")
    (tmp_path / "harness.js").write_text(HARNESS, encoding="utf-8")
    done = subprocess.run(
        ["node", str(tmp_path / "harness.js"), str(tmp_path / "none.json"), str(tmp_path / "asked.json")],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr[:800]
    found = json.loads(done.stdout)
    assert {name: (item["status"], item.get("decisions")) for name, item in found.items()} == {
        "heard": ("WITNESSED", {"heard": 2, "of": 2}),
        "in part": ("NOT IN WITNESS LOG", {"heard": 1, "of": 2}),
        "something else": ("MISMATCH", {"heard": 0, "of": 1}),
        "only others": ("NOT IN WITNESS LOG", None),
        "with stamps": ("NOT CONFIRMED", None),
        "changed file": ("NOT CHECKED", None),
    }
    assert "heard of 2 of 2 decisions" in found["heard"]["line"] and found["changed file"]["line"] == ""
    assert "the witness never heard of this decision" in found["in part"]["line"]
    assert "heard something else" in found["something else"]["line"]
    assert "the witness heard another question" in found["something else"]["line"]
