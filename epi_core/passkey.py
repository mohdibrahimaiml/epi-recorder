"""Check an approval that a person signed with a passkey. Offline, free, forever.

A passkey approval is made on the approver's own phone or laptop (Face ID,
fingerprint or PIN). The private key never leaves that device, so neither the
company running the AI nor EPI Labs can produce one. This module only *checks*
such approvals; it needs no account, licence or network.

What the device signs is not a random server number. It is a hash of the exact
request, the decision, the reason, any changes the person made and the facts
about their review, so a verifier can rebuild it from the record alone. Move
the approval to another request, turn a "deny" into an "approve", or edit how
long the person looked at it, and the check fails.

What this does not prove: *which* human owns the passkey. That is what pinning
an approver is for (``epi approvers add``).
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

#: The two kinds of key that phones and laptops make. Windows Hello makes RSA keys,
#: nearly everything else makes P-256 keys.
ES256, RS256 = "webauthn-es256", "webauthn-rs256"
APPROVAL_TYPES = (ES256, RS256)
RESPONSE_VERSION = "1.1.0"
CARD_VERSION = "1.1.0"
REASON_MAX_CHARS = 500
TEAM_CARD_TYPE = "epi-approvers/v1"
#: Where a file exported by an approvals server carries that list.
TEAM_CARD_FILE = "artifacts/approvers.json"
FINGERPRINT_HEX = 24  # 96 bits, read aloud as six groups of four
DECISIONS = ("approve", "change", "deny")

_UP, _UV, _BE, _BS, _AT = 0x01, 0x04, 0x08, 0x10, 0x40


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text: str) -> bytes:
    text = str(text)
    raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if b64u(raw) != text:
        raise ValueError("not canonical base64url")
    return raw


def jcs(value: Any) -> bytes:
    import rfc8785

    return rfc8785.dumps(value)


def digest(value: Any) -> str:
    """SHA-256 over canonical JSON; the empty string for an absent object."""
    return hashlib.sha256(jcs(value)).hexdigest() if value else ""


# --- the credential ------------------------------------------------------------


def _point(jwk: dict[str, Any]) -> bytes:
    if set(jwk) != {"kty", "crv", "x", "y"} or jwk["crv"] != "P-256":
        raise ValueError("a passkey of type EC must be a P-256 key with exactly kty, crv, x, y")
    x, y = unb64u(jwk["x"]), unb64u(jwk["y"])
    if len(x) != 32 or len(y) != 32:
        raise ValueError("passkey coordinates must be 32 bytes")
    return b"\x04" + x + y


def _modulus(jwk: dict[str, Any]) -> int:
    if set(jwk) != {"kty", "n", "e"} or jwk["e"] != "AQAB":
        raise ValueError("a passkey of type RSA must have exactly kty, n, e, with e = 65537")
    raw = unb64u(jwk["n"])
    number = int.from_bytes(raw, "big")
    if raw[:1] == b"\x00" or not 2048 <= number.bit_length() <= 4096 or number % 2 == 0:
        raise ValueError("a passkey of type RSA must have 2048 to 4096 bits")
    return number


def approval_type(jwk: Any) -> str:
    """Which kind of key this is. Raises ``ValueError`` for one that is not accepted."""
    kind = jwk.get("kty") if isinstance(jwk, dict) else None
    if kind == "EC":
        _point(jwk)
        return ES256
    if kind == "RSA":
        _modulus(jwk)
        return RS256
    raise ValueError("a passkey must be a P-256 or an RSA key")


def credential_key_id(jwk: dict[str, Any]) -> str:
    """The full identifier of the key: SHA-256 of the uncompressed point, or for an
    RSA key its RFC 7638 thumbprint."""
    data = _point(jwk) if approval_type(jwk) == ES256 else jcs(jwk)
    return hashlib.sha256(data).hexdigest()


def check_key(jwk: dict[str, Any]) -> Any:
    """A function ``(signature, message)`` that raises ``InvalidSignature``.

    Raises ``ValueError`` when the key itself is not usable.
    """
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

    if approval_type(jwk) == ES256:
        point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _point(jwk))
        return lambda signature, message: point.verify(signature, message, ec.ECDSA(hashes.SHA256()))
    key = rsa.RSAPublicNumbers(65537, _modulus(jwk)).public_key()
    return lambda signature, message: key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())


def credential_fingerprint(jwk: dict[str, Any], *, grouped: bool = True) -> str:
    raw = credential_key_id(jwk)[:FINGERPRINT_HEX]
    if not grouped:
        return raw
    return " ".join(raw[i : i + 4] for i in range(0, FINGERPRINT_HEX, 4))


def parse_authenticator_data(data: bytes) -> dict[str, Any]:
    if len(data) < 37:
        raise ValueError("authenticator data is shorter than 37 bytes")
    flags = data[32]
    return {
        "rp_id_hash": data[:32],
        "up": bool(flags & _UP),
        "uv": bool(flags & _UV),
        "be": bool(flags & _BE),
        "bs": bool(flags & _BS),
        "at": bool(flags & _AT),
        "sign_count": int.from_bytes(data[33:37], "big"),
    }


# --- what the device signs -------------------------------------------------------


def check_reason(reason: Any) -> str:
    if not isinstance(reason, str):
        raise ValueError("reason must be text")
    if len(reason) > REASON_MAX_CHARS:
        raise ValueError(f"reason is longer than {REASON_MAX_CHARS} characters")
    try:
        reason.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("reason is not valid Unicode text") from exc
    if any(ord(ch) < 0x20 and ch != "\n" for ch in reason):
        raise ValueError("reason contains control characters")
    return reason


def challenge_preimage(
    request: dict[str, Any],
    *,
    decision: str,
    reason: str,
    approver: str,
    origin: str,
    rp_id: str,
    changes: dict[str, Any] | None = None,
    review: dict[str, Any] | None = None,
) -> dict[str, str]:
    """The exact object whose hash is the passkey challenge. All values are text."""
    if decision not in DECISIONS:
        raise ValueError("decision must be approve, change or deny")
    if (decision == "change") != bool(changes):
        raise ValueError("a change needs at least one changed value, and only a change may have one")
    return {
        "epi_approval": "1",
        "request_id": str(request["request_id"]),
        "request_digest": str(request["request_digest"]),
        "args_digest": str(request["args_digest"]),
        "nonce": str(request["nonce"]),
        "tool": str(request["tool"]),
        "expires_at": str(request["expires_at"]),
        "decision": decision,
        "reason": check_reason(reason),
        "changes_digest": digest(changes),
        "review_digest": digest(review),
        "approver": str(approver),
        "origin": str(origin),
        "rp_id": str(rp_id),
    }


def challenge(preimage: dict[str, str]) -> str:
    return b64u(hashlib.sha256(jcs(preimage)).digest())


def verify_assertion(
    *,
    jwk: dict[str, Any],
    expected_challenge: str,
    origin: str,
    rp_id: str,
    client_data_json: str,
    authenticator_data: str,
    signature: str,
    require_uv: bool = True,
) -> tuple[bool, str, dict[str, Any]]:
    """WebAuthn Level 2 section 7.2, for one known key. Returns (ok, why, facts)."""
    from cryptography.exceptions import InvalidSignature

    try:
        client_bytes = unb64u(client_data_json)
        client = json.loads(client_bytes)
        auth_bytes = unb64u(authenticator_data)
        auth = parse_authenticator_data(auth_bytes)
        raw_signature = unb64u(signature)
        check = check_key(jwk)
    except Exception as exc:
        return False, f"the passkey signature is malformed ({exc})", {}
    facts = {name: auth[name] for name in ("up", "uv", "be", "bs", "sign_count")}
    if not isinstance(client, dict) or client.get("type") != "webauthn.get":
        return False, "the passkey signature is not an approval (wrong type)", facts
    if client.get("challenge") != expected_challenge:
        return False, "the passkey signed something else (request, decision, reason or review facts differ)", facts
    if client.get("origin") != origin:
        return False, f"the passkey was used on another site ({client.get('origin')!r})", facts
    if client.get("crossOrigin") not in (None, False) or "topOrigin" in client:
        return False, "the passkey was used inside another site's frame", facts
    if auth["rp_id_hash"] != hashlib.sha256(rp_id.encode("utf-8")).digest():
        return False, "the passkey belongs to another site", facts
    if not auth["up"]:
        return False, "nobody touched the device", facts
    if require_uv and not auth["uv"]:
        return False, "the device did not check who was holding it (no Face ID, fingerprint or PIN)", facts
    try:
        check(raw_signature, auth_bytes + hashlib.sha256(client_bytes).digest())
    except InvalidSignature:
        return False, "the passkey signature does not match", facts
    return True, "valid", facts


def self_pin(response: dict[str, Any]) -> dict[str, Any]:
    """A pin built from the response's own claims.

    Good for one question only: "is this signature valid for the key it names?"
    It never says whose key that is.
    """
    return {
        "key_type": response.get("approval_type"),
        "credential_id": response.get("credential_id"),
        "public_key_jwk": response.get("credential_public_key_jwk"),
        "origin": response.get("origin"),
        "rp_id": response.get("rp_id"),
    }


def verify_response(
    request: dict[str, Any], response: dict[str, Any], pin: dict[str, Any] | None
) -> tuple[bool, str, dict[str, Any]]:
    """Check a passkey response against its request and the pinned approver.

    ``ok`` means "this person signed exactly this decision about exactly this
    request". It is true for a signed *deny* too; the caller decides what a
    decision allows.
    """
    facts: dict[str, Any] = {}
    kind = response.get("approval_type")
    if response.get("version") != RESPONSE_VERSION or kind not in APPROVAL_TYPES:
        return False, f"unknown approval type {kind!r}", facts
    if pin is None or pin.get("key_type") not in APPROVAL_TYPES:
        return False, "approver key is not pinned with the approver role", facts
    jwk = pin.get("public_key_jwk")
    try:
        key_id, pinned_kind = credential_key_id(jwk), approval_type(jwk)
    except Exception as exc:
        return False, f"the pinned passkey is not usable ({exc})", facts
    if response.get("credential_id") != pin.get("credential_id"):
        return False, "approver key is not pinned with the approver role", facts
    same_key = response.get("credential_public_key_jwk") == jwk and response.get("public_key") == key_id
    if not same_key or not kind == pin["key_type"] == pinned_kind:
        return False, "the response carries a different key than the pinned approver", facts
    if any(response.get(name) != pin.get(name) for name in ("origin", "rp_id")):
        return False, "the response names another site than the pinned approver's", facts
    changes, review = response.get("changes") or None, response.get("review") or None
    try:
        preimage = challenge_preimage(
            request,
            decision=str(response.get("decision") or ""),
            reason=response.get("reason", ""),
            approver=str(response.get("approver") or ""),
            origin=str(pin.get("origin") or ""),
            rp_id=str(pin.get("rp_id") or ""),
            changes=changes,
            review=review,
        )
    except (KeyError, TypeError, ValueError) as exc:
        return False, f"the approval cannot be rebuilt from the record ({exc})", facts
    signature = str(response.get("signature") or "").split(":", 2)
    if len(signature) != 3 or signature[0] != kind or signature[1] != pin.get("credential_id"):
        return False, "response is not signed (or the signature format is invalid)", facts
    ok, why, facts = verify_assertion(
        jwk=jwk,
        expected_challenge=challenge(preimage),
        origin=preimage["origin"],
        rp_id=preimage["rp_id"],
        client_data_json=str(response.get("client_data_json") or ""),
        authenticator_data=str(response.get("authenticator_data") or ""),
        signature=signature[2],
        require_uv=pin.get("uv_required", True) is not False,
    )
    if ok and pin.get("allow_backup_eligible", True) is False and facts.get("be"):
        return False, "this approver must use a key that cannot be copied to another device", facts
    if ok and pin.get("valid_until"):
        ended, decided = _time(pin["valid_until"]), _time((review or {}).get("decided_at"))
        if ended is None or decided is None or decided > ended:
            return False, "this person was removed as an approver before this decision", facts
    return ok, why, facts


def _time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# --- the approvals server's receipt (its clock, its key) ---------------------------


def receipt_payload(receipt: dict[str, Any]) -> bytes:
    body = {k: v for k, v in receipt.items() if k != "signature"}
    return b"EPI-APPROVAL-RECEIPT-V1\n" + jcs(body)


def verify_receipt(response: dict[str, Any]) -> tuple[bool, str]:
    """Check who timed the review: the server's signature over its own clock."""
    receipt = response.get("receipt")
    if not isinstance(receipt, dict):
        return False, "no server receipt"
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        signature_hash = hashlib.sha256(str(response.get("signature") or "").encode("utf-8")).hexdigest()
        if receipt.get("response_signature_hash") != signature_hash:
            return False, "the server receipt is for another approval"
        if receipt.get("review_digest", "") != digest(response.get("review")):
            return False, "the server receipt has different review facts"
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(str(receipt.get("server_public_key"))))
        key.verify(bytes.fromhex(str(receipt.get("signature"))), receipt_payload(receipt))
    except Exception:
        return False, "the server receipt signature does not match"
    return True, "valid"


# --- the approver card -------------------------------------------------------------


def _shown_as_is(text: str) -> bool:
    """Nothing in it moves a terminal's cursor or turns text around. The two
    joiners that some alphabets need in names are fine."""
    return text.replace("\u200c", "").replace("\u200d", "").isprintable()


def validate_card(card: Any) -> dict[str, Any]:
    """An approver's public card, as exported from an approvals server."""
    if not isinstance(card, dict) or card.get("key_type") not in APPROVAL_TYPES:
        raise ValueError("this is not an approver card")
    jwk = card.get("public_key_jwk")
    if approval_type(jwk) != card["key_type"]:
        raise ValueError("the card's key is not the kind it says")
    if not unb64u(str(card.get("credential_id") or "")):
        raise ValueError("the card has no credential id")
    origin, rp_id = str(card.get("origin") or ""), str(card.get("rp_id") or "")
    parts = urlsplit(origin)
    host = parts.hostname or ""
    if not rp_id or (host != rp_id and not host.endswith("." + rp_id)):
        raise ValueError("the card's site and its passkey domain do not match")
    if parts.scheme != "https" and host != "localhost":
        raise ValueError("the card's site must use https")
    if f"{parts.scheme}://{parts.netloc}" != origin or not _shown_as_is(origin):
        raise ValueError("the card's site must be a plain origin such as https://approvals.example.com")
    name = str(card.get("name") or "").strip()
    if not name or not _shown_as_is(name):
        raise ValueError("the card has no name, or one with hidden characters")
    checked = {
        "name": name,
        "key_type": card["key_type"],
        "credential_id": str(card["credential_id"]),
        "public_key_jwk": jwk,
        "rp_id": rp_id,
        "origin": origin,
    }
    if card.get("valid_until"):
        if _time(card["valid_until"]) is None:
            raise ValueError("the card's end date is not a date")
        checked["valid_until"] = str(card["valid_until"])
    return checked


# --- the team card: every approver of one company, one fingerprint to compare ------


def team_card_payload(card: dict[str, Any]) -> bytes:
    body = {k: v for k, v in card.items() if k != "signature"}
    return b"EPI-APPROVERS-V1\n" + jcs(body)


def validate_team_card(card: Any) -> dict[str, Any]:
    """Check a company's signed list of approvers. Raises ``ValueError``.

    The list is signed by the company's approvals server. Comparing that one
    key's fingerprint (by phone, or from a contract) covers everyone on it.
    """
    if not isinstance(card, dict) or card.get("type") != TEAM_CARD_TYPE:
        raise ValueError("this is not a team card")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(str(card.get("server_public_key"))))
        key.verify(bytes.fromhex(str(card.get("signature"))), team_card_payload(card))
    except Exception as exc:
        raise ValueError("the team card's signature does not match; it was changed or is damaged") from exc
    people = card.get("people")
    if not _shown_as_is(str(card.get("team") or "")):
        raise ValueError("the team's name has hidden characters")
    if not isinstance(people, list) or not people:
        raise ValueError("the team card lists nobody")
    return {**card, "people": [validate_card(person) for person in people]}


def read_team_card(epi_file: Any) -> dict[str, Any] | None:
    """The company's list of approvers carried inside a ``.epi`` file, if any.

    Finding it proves nothing: compare its fingerprint with the company first.
    """
    from epi_core.container import EPIContainer

    try:
        if TEAM_CARD_FILE not in EPIContainer.list_members(epi_file):
            return None
        return validate_team_card(EPIContainer.read_member_json(epi_file, TEAM_CARD_FILE))
    except Exception:
        return None


# --- in words ----------------------------------------------------------------------


def spent(seconds: Any) -> str:
    try:
        total = max(0, int(seconds))
    except (OverflowError, TypeError, ValueError):
        return "an unknown time"
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m {total % 60:02d}s"
    return f"{total // 3600}h {total % 3600 // 60:02d}m"


def describe(
    answer: dict[str, Any], *, before: dict[str, Any] | None = None, buttons: dict[str, str] | None = None
) -> list[str]:
    """Plain lines about one approval: who, how, how long, what they opened."""
    who = str(answer.get("approver") or "Someone")
    decision = str(answer.get("decision") or "")
    changes = answer.get("changes") if isinstance(answer.get("changes"), dict) else {}
    was = before.get("decision") if isinstance(before, dict) else None
    # Overturning the AI's own decision (deny -> approve) is not "approved with
    # changes": say plainly what changed.
    if (
        decision == "change"
        and "decision" in changes
        and was is not None
        and str(was) != str(changes.get("decision"))
    ):
        did = f"changed the decision from {was} to {changes.get('decision')}"
    else:
        did = {"approve": "approved", "change": "approved with changes", "deny": "said no"}.get(
            decision, "answered"
        )
        if button := (buttons or {}).get(decision):
            did += f' ("{button}")'
    lines = [f"{who} {did}, signed on their own device (Face ID, fingerprint or PIN)"]
    facts = answer.get("review") or {}
    if facts:
        parts = [f"looked at it for {spent(facts.get('seconds'))}"]
        total, opened = facts.get("documents_total") or 0, facts.get("opened")
        if total:
            parts.append(f"opened {len(opened) if isinstance(opened, list) else 0} of {total} documents")
        lines.append(", ".join(parts))
    for name, value in sorted((answer.get("changes") or {}).items()):
        was = f"{name}: {before.get(name)} -> {value}" if isinstance(before, dict) else f"{name} to {value}"
        lines.append(f"changed {was}")
    if answer.get("reason"):
        lines.append(f"reason: {answer['reason']}")
    role = ", ".join(str(facts[key]) for key in ("role", "qualification") if facts.get(key))
    if role or facts.get("trained_on"):
        trained = f"trained {facts['trained_on']}" if facts.get("trained_on") else ""
        lines.append("; ".join(part for part in (role, trained) if part))
    if facts and not answer.get("timed_by_server"):
        lines.append("these times are not confirmed by an approvals server")
    return lines
