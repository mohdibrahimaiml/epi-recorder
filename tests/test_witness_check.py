"""`epi witness check` audits a hosted inbox: chain, checkpoints, Rekor."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from epi_cli.witness import app


def _chain(payloads: list[str], times: list[str]) -> list[dict]:
    prev = "GENESIS"
    out = []
    for i, (raw, at) in enumerate(zip(payloads, times)):
        inner = hashlib.sha256(raw.encode()).hexdigest()
        h = hashlib.sha256(f"{prev}{inner}{at}".encode()).hexdigest()
        out.append(
            {
                "seq": i + 1,
                "received_at": at,
                "payload_raw": raw,
                "prev_hash": prev,
                "entry_hash": h,
            }
        )
        prev = h
    return out


def _fixtures():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    witness_priv = Ed25519PrivateKey.generate()
    witness_pub = witness_priv.public_key().public_bytes_raw().hex()
    anchor_priv = ec.generate_private_key(ec.SECP256R1())
    anchor_pem = anchor_priv.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()

    raws = [
        '{"schema":"epi-witness/v1","n":1}',
        '{"schema":"epi-witness/v1","n":2}',
        '{"schema":"epi-witness/v1","n":3}',
    ]
    times = ["2026-10-14T23:00:00Z", "2026-10-15T00:30:00Z", "2026-10-15T01:30:00Z"]
    envelopes = _chain(raws, times)
    by_day: dict[str, dict] = {}
    for e in envelopes:
        day = e["received_at"][:10]
        slot = by_day.setdefault(day, {"count": 0, "head": ""})
        slot["count"] += 1
        slot["head"] = e["entry_hash"]
    cps = []
    for day, info in sorted(by_day.items()):
        canonical = json.dumps(
            {"inbox": "inb_test", "day": day, "count": info["count"], "head_hash": info["head"]},
            separators=(",", ":"),
        ).encode()
        sig = witness_priv.sign(canonical).hex()
        cps.append(
            {
                "inbox_id": "inb_test",
                "day": day,
                "count": info["count"],
                "head_hash": info["head"],
                "signature": sig,
                "signed_at": "2026-10-16T00:05:00Z",
                "rekor_uuid": hashlib.sha256(day.encode()).hexdigest(),
                "rekor_log_index": 7,
                "tsa_token_b64": "AA==",
            }
        )
    chain_text = "\n".join(json.dumps(e) for e in envelopes) + "\n"
    export_text = "\n".join(raws) + "\n"
    cp_doc = {"inbox": "inb_test", "checkpoints": cps}
    keys_doc = {"witness_ed25519_pub_hex": witness_pub, "anchor_p256_pem": anchor_pem}
    rekor = {}
    for cp in cps:
        canonical = json.dumps(
            {
                "inbox": "inb_test",
                "day": cp["day"],
                "count": cp["count"],
                "head_hash": cp["head_hash"],
            },
            separators=(",", ":"),
        ).encode()
        anchor_sig = anchor_priv.sign(canonical, ec.ECDSA(hashes.SHA256()))
        digest = hashlib.sha256(canonical).hexdigest()
        body = {
            "spec": {
                "data": {"hash": {"algorithm": "sha256", "value": digest}},
                "signature": {"content": base64.b64encode(anchor_sig).decode()},
            },
            "verification": {"inclusionProof": {"checkpoint": "rekor.sigstore.dev"}},
        }
        # The public log answers with the entry under its number. The number can carry the log's own
        # id (16 characters) in front of the one that was asked for.
        night = datetime.fromisoformat(f"{cp['day']}T00:05:00+00:00") + timedelta(days=1)
        rekor[cp["rekor_uuid"]] = {
            "108e9186e8c5677a" + cp["rekor_uuid"]: {
                "body": base64.b64encode(json.dumps(body).encode()).decode(),
                "integratedTime": int(night.timestamp()),
                "logIndex": 7,
                "logID": "c0" * 32,
            }
        }
    return envelopes, chain_text, export_text, cp_doc, keys_doc, rekor


class _Resp:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _online_handler(cp_doc, chain_text, keys_doc, rekor, *, secret=None, shown=None, asked=None):
    """The servers of a check. With ``secret`` the lines of a log open only for that link."""

    def handle(req, timeout=None):
        url = req.full_url
        token = req.get_header("X-epi-share-token")
        if asked is not None:
            asked.append((url, token))
        closed = urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b"{}"))
        if url.startswith("https://cloud.epilabs.org/v1/trust/"):
            if url.endswith("/acme") and token == secret:
                return _Resp(json.dumps(shown).encode())
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"{}"))
        if url == "https://cloud.epilabs.org/w/inb_test/checkpoints":
            return _Resp(json.dumps(cp_doc).encode())
        if url == "https://cloud.epilabs.org/w/inb_test/chain.jsonl":
            if secret and token != secret:
                raise closed
            return _Resp(chain_text.encode())
        if url == "https://cloud.epilabs.org/.well-known/epi-witness-key.json":
            return _Resp(json.dumps(keys_doc).encode())
        if url.startswith("https://rekor.sigstore.dev/api/v1/log/entries/"):
            return _Resp(json.dumps(rekor[url.rsplit("/", 1)[-1]]).encode())
        raise AssertionError(f"unexpected URL {url}")

    return handle


def _invoke(args: list[str], keys_doc: dict | None = None):
    """Run the command on a computer that knows the witness key of ``keys_doc``."""
    known = (keys_doc or {}).get("witness_ed25519_pub_hex")
    return CliRunner().invoke(app, args, env={"EPI_WITNESS_PUBKEY": known, "EPI_CLOUD_URL": None})


URL = "https://cloud.epilabs.org/w/inb_test"
LINK = "https://epilabs.org/t/acme#k=the-secret"
SHOWN = {"vendor": "Acme", "inboxes": [{"id": "inb_test", "label": "Example Insurance"}]}


def _net(cp_doc, chain_text, keys_doc, rekor, **more):
    handler = _online_handler(cp_doc, chain_text, keys_doc, rekor, **more)
    return patch("urllib.request.urlopen", side_effect=handler)


def test_check_online_happy_path():
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    with _net(cp_doc, chain_text, keys_doc, rekor):
        result = _invoke(["check", "--inbox-url", URL], keys_doc)
    assert result.exit_code == 0, result.output
    assert "OK: hosted witness audited" in result.output
    assert "Chain: 3 entries recomputed" in result.output
    assert "Checkpoint 2026-10-14: signature valid, 1 entry, head matches. In the public log since 2026-10-15 00:05 UTC." in result.output
    assert "Every signed total (2) is in the public log." in result.output


def test_check_with_the_link_a_vendor_sent():
    """The lines of a log are not public: the secret of the link opens them. It goes to EPI Cloud,
    and to nobody else, whatever host the link names."""
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    asked: list = []
    servers = {"secret": "the-secret", "shown": SHOWN, "asked": asked}
    with _net(cp_doc, chain_text, keys_doc, rekor, **servers):
        for link in (LINK, "https://elsewhere.example/t/acme/?utm=x#a=1&k=the-secret"):
            result = _invoke(["check", "--link", link], keys_doc)
            assert result.exit_code == 0, result.output
            assert "Vendor: Acme. The link covers 1 log(s) of the outside witness.\nLog: Example Insurance\n" in result.output
            assert "OK: hosted witness audited" in result.output
        assert {url for url, token in asked if token} == {
            "https://cloud.epilabs.org/v1/trust/acme",
            "https://cloud.epilabs.org/w/inb_test/chain.jsonl",
        }
        # Another secret, or none at all.
        result = _invoke(["check", "--link", LINK + "-no"], keys_doc)
        assert (result.exit_code, "this link has ended, or a part of it is missing" in result.output) == (1, True)
        result = _invoke(["check", "--link", "https://epilabs.org/t/acme"], keys_doc)
        assert (result.exit_code, "this is not the whole link" in result.output) == (1, True)
        # One log by its address: the answer says what to use instead of a bare 403.
        result = _invoke(["check", "--inbox-url", URL], keys_doc)
        assert (result.exit_code, "Use --link with the link you were sent" in result.output) == (1, True)


def test_check_with_a_link_that_covers_no_log():
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    with _net(cp_doc, chain_text, keys_doc, rekor, secret="the-secret", shown={"vendor": "Acme", "inboxes": []}):
        result = _invoke(["check", "--link", LINK], keys_doc)
    assert result.exit_code == 1
    assert "this vendor does not use the outside witness" in result.output
    assert "OK" not in result.output


def test_check_needs_one_way_to_the_log(tmp_path: Path):
    (tmp_path / "chain.jsonl").write_text("")
    for args in ([], ["--link", LINK, "--inbox-url", URL], ["--link", LINK, "--offline"],
                 ["--link", LINK, "--chain", str(tmp_path / "chain.jsonl")]):
        result = _invoke(["check", *args])
        assert result.exit_code == 2, result.output


def test_check_catches_edited_line():
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    bad = chain_text.replace('\\"n\\":2', '\\"n\\":2 ')
    assert bad != chain_text
    with _net(cp_doc, bad, keys_doc, rekor):
        result = _invoke(["check", "--inbox-url", URL], keys_doc)
    assert result.exit_code == 1, result.output
    assert "FAIL: chain broken at seq 2" in result.output


def test_check_catches_reorder_and_bad_signature():
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    lines = chain_text.strip().split("\n")
    reordered = "\n".join([lines[1], lines[0], lines[2]]) + "\n"
    with _net(cp_doc, reordered, keys_doc, rekor):
        assert _invoke(["check", "--inbox-url", URL], keys_doc).exit_code == 1
    cp_doc["checkpoints"][0]["signature"] = "00" * 64
    with _net(cp_doc, chain_text, keys_doc, rekor):
        result = _invoke(["check", "--inbox-url", URL], keys_doc)
    assert result.exit_code == 1
    assert "signature INVALID" in result.output


def test_check_catches_a_log_that_was_written_again():
    """Every line fits the one before it, but the day no longer fits its signed total."""
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    raws, times = [e["payload_raw"] for e in envelopes], [e["received_at"] for e in envelopes]
    for new, words in (
        (_chain(raws[:2], times[:2]), "checkpoint 2026-10-15: chain has 1 entry, checkpoint says 2"),
        (_chain([raws[0], raws[1], raws[2] + " "], times), "checkpoint 2026-10-15: the last entry of the day is another one"),
    ):
        with _net(cp_doc, "\n".join(json.dumps(e) for e in new), keys_doc, rekor):
            result = _invoke(["check", "--inbox-url", URL], keys_doc)
        assert result.exit_code == 1
        assert f"FAIL: {words}" in result.output


def test_check_catches_an_entry_of_the_public_log_about_something_else():
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    first, second = (cp["rekor_uuid"] for cp in cp_doc["checkpoints"])
    (one,), (two,) = rekor[first].values(), rekor[second].values()
    for answer, words in (
        ({first: two}, "Rekor entry hash does not match"),
        ({second: one}, "the public log does not know entry"),
        ({}, "the public log does not know entry"),
        ({first: {**one, "body": "AAAA"}}, "Rekor entry is not readable"),
    ):
        with _net(cp_doc, chain_text, keys_doc, {**rekor, first: answer}):
            result = _invoke(["check", "--inbox-url", URL], keys_doc)
        assert result.exit_code == 1
        assert f"FAIL: checkpoint 2026-10-14: {words}" in result.output
    other = _fixtures()[4]
    with _net(cp_doc, chain_text, {**keys_doc, "anchor_p256_pem": other["anchor_p256_pem"]}, rekor):
        result = _invoke(["check", "--inbox-url", URL], keys_doc)
    assert "Rekor anchor signature INVALID" in result.output


def test_check_says_what_is_still_open():
    """No signed total, none in the public log, or a late one: that is not 'all check out'."""
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    raws, times = [e["payload_raw"] for e in envelopes], [e["received_at"] for e in envelopes]

    def run(cp_doc=cp_doc, chain_text=chain_text, rekor=rekor, known=keys_doc):
        with _net(cp_doc, chain_text, keys_doc, rekor):
            result = _invoke(["check", "--inbox-url", URL], known)
        assert "OK: hosted" not in result.output
        return result

    # Lines of today: their day is signed when it is over.
    now = datetime.now(timezone.utc)
    more = "\n".join(json.dumps(e) for e in _chain([*raws, "{}"], [*times, now.isoformat()]))
    result = run(chain_text=more)
    assert result.exit_code == 0, result.output
    assert f"NOTE: {now:%Y-%m-%d} has 1 entry and no signed total yet" in result.output
    assert "OK so far" in result.output
    # A day that is long over must have one.
    result = run(cp_doc={**cp_doc, "checkpoints": cp_doc["checkpoints"][:1]})
    assert result.exit_code == 1
    assert "FAIL: 2026-10-15 has 2 entries and no signed total" in result.output
    # Signed, but not in the public log.
    first, second = cp_doc["checkpoints"]
    result = run(cp_doc={**cp_doc, "checkpoints": [first, {**second, "rekor_uuid": None}]})
    assert result.exit_code == 0
    assert "NOTE: The total of 2026-10-15 is signed, but not in the public log yet." in result.output
    # In the public log, but days later: until then it could have been another one.
    ((number, entry),) = rekor[first["rekor_uuid"]].items()
    late = {number: {**entry, "integratedTime": entry["integratedTime"] + 5 * 86400}}
    result = run(rekor={**rekor, first["rekor_uuid"]: late})
    assert result.exit_code == 0
    assert "NOTE: The total of 2026-10-14 came into the public log 6 days later." in result.output
    # A key that only the server itself vouches for.
    result = run(known=None)
    assert result.exit_code == 0
    assert "which this package does not know" in result.output


def test_check_offline_with_files(tmp_path: Path):
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    chain_f, cp_f, exp_f = tmp_path / "chain.jsonl", tmp_path / "checkpoints.json", tmp_path / "export.jsonl"
    chain_f.write_text(chain_text)
    cp_f.write_text(json.dumps(cp_doc))
    exp_f.write_text(export_text)
    args = ["check", "--inbox-url", URL, "--offline", "--chain", str(chain_f), "--checkpoints", str(cp_f)]
    with patch("urllib.request.urlopen", side_effect=AssertionError("no network in offline mode")):
        result = _invoke([*args, "--export", str(exp_f)], keys_doc)
        assert result.exit_code == 0, result.output
        assert "Export: 3 lines match the chain byte for byte." in result.output
        assert "not asked (offline)" in result.output
        exp_f.write_text("tampered\n")
        result = _invoke([*args, "--export", str(exp_f)], keys_doc)
        assert result.exit_code == 1
        assert "export.jsonl does not match" in result.output
        # Signed by a key that this computer does not know.
        result = _invoke(args)
        assert result.exit_code == 1
        assert "signature INVALID" in result.output


def test_check_files_alone(tmp_path: Path):
    """What "Download everything" gives a company is enough: no address, no network."""
    envelopes, chain_text, export_text, cp_doc, keys_doc, rekor = _fixtures()
    chain_f, cp_f = tmp_path / "chain.jsonl", tmp_path / "checkpoints.json"
    chain_f.write_text(chain_text)
    args = ["check", "--offline", "--chain", str(chain_f), "--checkpoints", str(cp_f)]

    def answer(checkpoints: str):
        cp_f.write_text(checkpoints)
        return _invoke(args, keys_doc)

    with patch("urllib.request.urlopen", side_effect=AssertionError("no network in offline mode")):
        result = answer(json.dumps(cp_doc))
        assert result.exit_code == 0, result.output
        assert result.output.startswith("Log: inb_test (from the file).\nChain: 3 entries recomputed")
        # The totals are signed for one log: under another name they are worth nothing.
        result = answer(json.dumps({**cp_doc, "inbox": "inb_other"}))
        assert (result.exit_code, "signature INVALID" in result.output) == (1, True)
        # What is no such file is said, without a traceback.
        for text in ("", "[]", '{"inbox": "inb_test", "checkpoints": [{}]}'):
            result = answer(text)
            assert (result.exit_code, "FAIL: a file or an answer cannot be read" in result.output) == (1, True), result.output
        cp_f.unlink()
        result = _invoke(args, keys_doc)
        assert (result.exit_code, "cannot be read (FileNotFoundError" in result.output) == (1, True)
        # One of the two files is not enough.
        assert _invoke(args[:4], keys_doc).exit_code == 2


def test_check_rejects_http_without_flag():
    result = _invoke(["check", "--inbox-url", "http://127.0.0.1:8787/w/inb_test"])
    assert result.exit_code == 2
