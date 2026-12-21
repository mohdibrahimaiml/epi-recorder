"""`epi keys trust --fingerprint` is checked for every kind of key source.

Before this, the fingerprint was only compared when pinning from an .epi file.
Pinning a key file (hex, PEM, base64 export, did.json) or a managed key name
with `--fingerprint <anything>` pinned the key regardless, and `--from-did`
ignored the option entirely. `--from-cloud` compared against the fingerprint
the registry *claimed* for an entry instead of one computed from its key, so a
registry listing the sender's fingerprint next to another key got that key
pinned. A fingerprint the person typed is a promise about the key; a key that
breaks it must never be pinned.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from epi_core.keys import (
    FingerprintMismatchError,
    KeyManager,
    fingerprint_matches,
    key_fingerprint,
)
from tests.test_cloud_keys import _cloud_keys_doc, _fake_cloud_keys
from tests.test_did_onboarding import VENDOR_DID, _did_doc, _hermetic, _keypair_for, _mock_resolve

runner = CliRunner()
WRONG = "0000 0000 0000 0000"


def _trusted(tmp_path: Path) -> Path:
    return tmp_path / "home" / "trusted"


def _pins(tmp_path: Path) -> list[Path]:
    return sorted(_trusted(tmp_path).glob("*.pub"))


def _sources(tmp_path: Path) -> dict[str, tuple[str, str]]:
    """Every way to hand `epi keys trust` a key: name -> (source arg, key hex)."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    private, hex_key = _keypair_for("fp-sources")
    src = tmp_path / "src"
    src.mkdir()
    (src / "hex.pub").write_text(hex_key + "\n", encoding="utf-8")
    (src / "pem.pub").write_bytes(
        private.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    (src / "export.txt").write_text(
        base64.b64encode(bytes.fromhex(hex_key)).decode() + "\n", encoding="utf-8"
    )
    (src / "did.json").write_text(json.dumps(_did_doc(VENDOR_DID, hex_key)), encoding="utf-8")
    KeyManager().generate_keypair("mykey")
    named_hex = KeyManager().load_public_key("mykey").hex()
    return {
        "hex .pub": (str(src / "hex.pub"), hex_key),
        "PEM .pub": (str(src / "pem.pub"), hex_key),
        "base64 export": (str(src / "export.txt"), hex_key),
        "did.json": (str(src / "did.json"), hex_key),
        "managed key name": ("mykey", named_hex),
    }


# -- core --------------------------------------------------------------------


def test_fingerprint_matches_ignores_spacing_and_case() -> None:
    _p, hex_key = _keypair_for("fp-core")
    fp = key_fingerprint(hex_key)
    assert fingerprint_matches(fp, hex_key)
    assert fingerprint_matches(fp.replace(" ", ""), hex_key)
    assert fingerprint_matches(fp.upper(), hex_key)
    assert not fingerprint_matches(WRONG, hex_key)
    assert not fingerprint_matches("", hex_key)
    assert not fingerprint_matches(None, hex_key)


def test_trust_key_refuses_a_mismatch_before_writing(tmp_path: Path) -> None:
    _p, hex_key = _keypair_for("fp-core")
    key_file = tmp_path / "vendor.pub"
    key_file.write_text(hex_key, encoding="utf-8")
    trusted = tmp_path / "trusted"
    km = KeyManager(keys_dir=tmp_path / "keys")

    with pytest.raises(FingerprintMismatchError) as exc:
        km.trust_key(key_file, trusted_keys_dir=trusted, expected_fingerprint=WRONG)
    assert exc.value.actual == key_fingerprint(hex_key)
    assert not list(trusted.glob("*.pub"))

    # An empty fingerprint is a fingerprint that matches nothing, not "no check".
    with pytest.raises(FingerprintMismatchError):
        km.trust_key(key_file, trusted_keys_dir=trusted, expected_fingerprint="")
    assert not list(trusted.glob("*.pub"))

    target = km.trust_key(
        key_file, trusted_keys_dir=trusted, expected_fingerprint=key_fingerprint(hex_key)
    )
    assert target.read_text(encoding="utf-8") == hex_key


# -- CLI: key files and key names ---------------------------------------------


@pytest.mark.parametrize(
    "kind", ["hex .pub", "PEM .pub", "base64 export", "did.json", "managed key name"]
)
def test_wrong_fingerprint_is_refused_for_every_source(monkeypatch, tmp_path: Path, kind) -> None:
    _hermetic(monkeypatch, tmp_path)
    source, hex_key = _sources(tmp_path)[kind]

    res = runner.invoke(
        cli_app, ["keys", "trust", source, "--name", "vendor", "--fingerprint", WRONG]
    )
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert key_fingerprint(hex_key) in res.output
    assert _pins(tmp_path) == []


@pytest.mark.parametrize(
    "kind", ["hex .pub", "PEM .pub", "base64 export", "did.json", "managed key name"]
)
def test_right_fingerprint_pins_for_every_source(monkeypatch, tmp_path: Path, kind) -> None:
    _hermetic(monkeypatch, tmp_path)
    source, hex_key = _sources(tmp_path)[kind]
    fp = key_fingerprint(hex_key)

    res = runner.invoke(
        cli_app,
        ["keys", "trust", source, "--name", "vendor", "--fingerprint", fp.replace(" ", "").upper()],
    )
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "vendor.pub").read_text(encoding="utf-8").strip() == hex_key


SAMPLE_EPI = (
    Path(__file__).resolve().parents[1]
    / "website" / "assets" / "demo" / "prior-auth" / "prior-auth-record.epi"
)
SAMPLE_FP = "62e3 2b2e dbe7 aa50"  # published on /health/sample-prior-authorization-record/


def test_an_epi_with_a_wrong_fingerprint_says_not_pinned(monkeypatch, tmp_path: Path) -> None:
    """Same wording for every source: a refused .epi pin also says "Not pinned"."""
    _hermetic(monkeypatch, tmp_path)
    wrong = SAMPLE_FP[:-1] + "1"
    res = runner.invoke(
        cli_app,
        ["keys", "trust", str(SAMPLE_EPI), "--name", "demo-sealer", "--fingerprint", wrong],
    )
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert SAMPLE_FP in res.output
    assert _pins(tmp_path) == []


def test_an_epi_with_the_published_fingerprint_pins(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    res = runner.invoke(
        cli_app,
        ["keys", "trust", str(SAMPLE_EPI), "--name", "demo-sealer", "--fingerprint", SAMPLE_FP],
    )
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "demo-sealer.pub").is_file()


def test_a_key_file_without_fingerprint_still_pins(monkeypatch, tmp_path: Path) -> None:
    """Unchanged: a key file received straight from the sender may be pinned
    without --fingerprint, and the fingerprint is printed to read back."""
    _hermetic(monkeypatch, tmp_path)
    source, hex_key = _sources(tmp_path)["hex .pub"]
    res = runner.invoke(cli_app, ["keys", "trust", source, "--name", "vendor"])
    assert res.exit_code == 0, res.output
    assert key_fingerprint(hex_key) in res.output
    assert (_trusted(tmp_path) / "vendor.pub").is_file()


def test_overwrite_with_a_wrong_fingerprint_keeps_the_old_pin(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    _p_old, old_hex = _keypair_for("fp-old")
    _p_new, new_hex = _keypair_for("fp-new")
    old_file, new_file = tmp_path / "old.pub", tmp_path / "new.pub"
    old_file.write_text(old_hex, encoding="utf-8")
    new_file.write_text(new_hex, encoding="utf-8")
    first = runner.invoke(cli_app, ["keys", "trust", str(old_file), "--name", "vendor"])
    assert first.exit_code == 0, first.output

    res = runner.invoke(
        cli_app,
        ["keys", "trust", str(new_file), "--name", "vendor", "--overwrite", "--fingerprint", WRONG],
    )
    assert res.exit_code == 1, res.output
    assert (_trusted(tmp_path) / "vendor.pub").read_text(encoding="utf-8").strip() == old_hex


# -- CLI: --from-did ------------------------------------------------------------


def test_from_did_refuses_a_wrong_fingerprint(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    _p, hex_key = _keypair_for("fp-did")
    _mock_resolve(monkeypatch, _did_doc(VENDOR_DID, hex_key))
    res = runner.invoke(
        cli_app,
        ["keys", "trust", "--from-did", VENDOR_DID, "--name", "vendor", "--fingerprint", WRONG],
    )
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert _pins(tmp_path) == []


def test_from_did_pins_the_listed_key_that_matches(monkeypatch, tmp_path: Path) -> None:
    """A DID listing two keys (rotation): the confirmed fingerprint picks the
    second one; without --fingerprint the first is pinned, as before."""
    _hermetic(monkeypatch, tmp_path)
    _p1, hex1 = _keypair_for("fp-did-1")
    _p2, hex2 = _keypair_for("fp-did-2")
    _mock_resolve(monkeypatch, _did_doc(VENDOR_DID, hex1, hex2))

    res = runner.invoke(
        cli_app,
        [
            "keys", "trust", "--from-did", VENDOR_DID, "--name", "vendor",
            "--fingerprint", key_fingerprint(hex2),
        ],
    )
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "vendor.pub").read_text(encoding="utf-8").strip() == hex2

    res = runner.invoke(
        cli_app, ["keys", "trust", "--from-did", VENDOR_DID, "--name", "first"]
    )
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "first.pub").read_text(encoding="utf-8").strip() == hex1


# -- CLI: --from-cloud ------------------------------------------------------------


def test_from_cloud_ignores_the_registry_fingerprint_field(monkeypatch, tmp_path: Path) -> None:
    """The attack: the registry lists the sender's fingerprint next to an
    attacker's key. The fingerprint is computed from the key, so nothing pins."""
    _hermetic(monkeypatch, tmp_path)
    _ps, sender_hex = _keypair_for("fp-sender")
    _pa, attacker_hex = _keypair_for("fp-attacker")
    sender_fp = key_fingerprint(sender_hex)
    _fake_cloud_keys(
        monkeypatch,
        _cloud_keys_doc([
            {
                "public_key": attacker_hex,
                "fingerprint": sender_fp.replace(" ", ""),
                "revoked_at": None,
            },
        ]),
    )
    res = runner.invoke(
        cli_app,
        ["keys", "trust", "--from-cloud", "acme", "--name", "vendor", "--fingerprint", sender_fp],
    )
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert _pins(tmp_path) == []


def test_from_cloud_pins_the_key_whose_computed_fingerprint_matches(
    monkeypatch, tmp_path: Path
) -> None:
    _hermetic(monkeypatch, tmp_path)
    _pa, attacker_hex = _keypair_for("fp-attacker")
    _ps, sender_hex = _keypair_for("fp-sender")
    sender_fp = key_fingerprint(sender_hex)
    _fake_cloud_keys(
        monkeypatch,
        _cloud_keys_doc([
            # Decoy listed first with the sender's fingerprint; must be skipped.
            {
                "public_key": attacker_hex,
                "fingerprint": sender_fp.replace(" ", ""),
                "revoked_at": None,
            },
            {"public_key": sender_hex, "fingerprint": "not-a-fingerprint", "revoked_at": None},
        ]),
    )
    res = runner.invoke(
        cli_app,
        ["keys", "trust", "--from-cloud", "acme", "--name", "vendor", "--fingerprint", sender_fp],
    )
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "vendor.pub").read_text(encoding="utf-8").strip() == sender_hex


# -- follow-ups: nothing on disk when refused, and say when it matched --------


def _flat(output: str) -> str:
    """Rich wraps long lines; compare on single-spaced text."""
    return " ".join(output.split())


def test_trust_key_creates_no_trust_folder_when_refused(tmp_path: Path) -> None:
    _p, hex_key = _keypair_for("fp-core")
    key_file = tmp_path / "vendor.pub"
    key_file.write_text(hex_key, encoding="utf-8")
    trusted = tmp_path / "trusted"
    km = KeyManager(keys_dir=tmp_path / "keys")

    with pytest.raises(FingerprintMismatchError):
        km.trust_key(key_file, trusted_keys_dir=trusted, expected_fingerprint=WRONG)
    assert not trusted.exists(), "a refused pin must not touch the trust registry"

    km.trust_key(key_file, trusted_keys_dir=trusted, expected_fingerprint=key_fingerprint(hex_key))
    assert (trusted / "vendor.pub").is_file()


def test_a_refused_pin_on_a_new_machine_leaves_no_trust_folder(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    source, _hex = _sources(tmp_path)["hex .pub"]
    res = runner.invoke(
        cli_app, ["keys", "trust", source, "--name", "vendor", "--fingerprint", WRONG]
    )
    assert res.exit_code == 1, res.output
    assert not _trusted(tmp_path).exists()


def test_a_matched_fingerprint_is_reported_as_matched(monkeypatch, tmp_path: Path) -> None:
    """With --fingerprint the key was checked, so don't ask to read it back."""
    _hermetic(monkeypatch, tmp_path)
    source, hex_key = _sources(tmp_path)["hex .pub"]

    res = runner.invoke(
        cli_app,
        ["keys", "trust", source, "--name", "checked", "--fingerprint", key_fingerprint(hex_key)],
    )
    assert res.exit_code == 0, res.output
    assert f"{key_fingerprint(hex_key)} (matches the fingerprint you typed)" in _flat(res.output)
    assert "read it to the sender" not in _flat(res.output)

    # Without --fingerprint nothing was checked: keep asking to confirm it.
    res = runner.invoke(cli_app, ["keys", "trust", source, "--name", "unchecked"])
    assert res.exit_code == 0, res.output
    assert "read it to the sender by phone" in _flat(res.output)
    assert "matches the fingerprint you typed" not in _flat(res.output)


def test_from_did_reports_a_matched_fingerprint(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    _p, hex_key = _keypair_for("fp-did")
    _mock_resolve(monkeypatch, _did_doc(VENDOR_DID, hex_key))

    res = runner.invoke(
        cli_app,
        [
            "keys", "trust", "--from-did", VENDOR_DID, "--name", "vendor",
            "--fingerprint", key_fingerprint(hex_key),
        ],
    )
    assert res.exit_code == 0, res.output
    assert f"{key_fingerprint(hex_key)} (matches the fingerprint you typed)" in _flat(res.output)

    res = runner.invoke(cli_app, ["keys", "trust", "--from-did", VENDOR_DID, "--name", "other"])
    assert res.exit_code == 0, res.output
    assert "Fingerprint (confirm with the vendor)" in _flat(res.output)


def test_recipient_card_says_fingerprint_checks_every_form() -> None:
    card = Path(__file__).resolve().parents[1] / "docs" / "RECIPIENT-CARD.md"
    text = _flat(card.read_text(encoding="utf-8"))
    assert "Add the same `--fingerprint` to the first two forms" in text
    assert "a key that does not match it is refused and nothing is pinned" in text


# -- typed text is shown literally, never parsed as Rich markup ----------------

# "[/bold]" used to crash Rich with a MarkupError traceback instead of the
# refusal; "[red]" would have been swallowed as a style.
BRACKETED = "[/bold] [red]0000"


def _no_traceback(res) -> None:
    assert res.exception is None or isinstance(res.exception, SystemExit), repr(res.exception)
    assert "Traceback" not in res.output
    assert "MarkupError" not in res.output


def test_a_bracketed_fingerprint_for_a_key_file_is_refused_cleanly(
    monkeypatch, tmp_path: Path
) -> None:
    _hermetic(monkeypatch, tmp_path)
    source, _hex = _sources(tmp_path)["hex .pub"]
    res = runner.invoke(
        cli_app, ["keys", "trust", source, "--name", "vendor", "--fingerprint", BRACKETED]
    )
    _no_traceback(res)
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert BRACKETED in _flat(res.output)
    assert _pins(tmp_path) == []


def test_a_bracketed_fingerprint_for_an_epi_is_refused_cleanly(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    res = runner.invoke(
        cli_app,
        ["keys", "trust", str(SAMPLE_EPI), "--name", "demo-sealer", "--fingerprint", BRACKETED],
    )
    _no_traceback(res)
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert BRACKETED in _flat(res.output)
    assert _pins(tmp_path) == []


def test_a_bracketed_fingerprint_with_from_did_is_refused_cleanly(
    monkeypatch, tmp_path: Path
) -> None:
    _hermetic(monkeypatch, tmp_path)
    _p, hex_key = _keypair_for("fp-did")
    _mock_resolve(monkeypatch, _did_doc(VENDOR_DID, hex_key))
    res = runner.invoke(
        cli_app,
        ["keys", "trust", "--from-did", VENDOR_DID, "--name", "vendor", "--fingerprint", BRACKETED],
    )
    _no_traceback(res)
    assert res.exit_code == 1, res.output
    assert "Not pinned" in res.output
    assert f"fingerprint you gave ({BRACKETED})" in _flat(res.output)
    assert _pins(tmp_path) == []


def test_a_bracketed_pin_name_is_printed_as_typed(monkeypatch, tmp_path: Path) -> None:
    _hermetic(monkeypatch, tmp_path)
    source, hex_key = _sources(tmp_path)["hex .pub"]
    res = runner.invoke(
        cli_app,
        [
            "keys", "trust", source, "--name", "vendor[old]",
            "--fingerprint", key_fingerprint(hex_key),
        ],
    )
    _no_traceback(res)
    assert res.exit_code == 0, res.output
    assert (_trusted(tmp_path) / "vendor[old].pub").is_file()
    # Rich used to drop "[old]" as an unknown style tag.
    assert "vendor[old].pub" in res.output.replace("\n", "")
