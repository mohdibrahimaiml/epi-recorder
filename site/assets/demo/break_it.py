"""Try to cheat with a signed permission. You need the free package: pip install epi-recorder

    python break_it.py demo-permission-payment.epi

In the file, an AI paid 12 dollars alone. It was allowed to: Priya Nair had signed that it may
pay up to 20 dollars, to two suppliers, 60 times a day, until 21 March 2027.

You are the attacker, and you have almost everything: the AI, its server, every key on it. Only
Priya's device is not yours. Each try below changes the file, makes every hash right again and
signs the file with a new key. Then the normal checker looks at it, as an auditor would who
confirmed Priya's company once by phone. Add your own try at the end of TRIES.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import passkey, pre_action
from epi_core.container import EPIContainer
from epi_core.schemas import StepModel
from epi_core.serialize import get_canonical_hash
from epi_core.trust import sign_manifest

# What Priya's company reads to you by phone. Never take it from the file itself.
FINGERPRINT = "0df0 f09e 9bd0 6f9b"


class Record:
    """The four steps in the file: Priya is asked, Priya signs, the AI asks to pay, it pays."""

    def __init__(self, steps: list[dict]):
        self.steps = steps
        self.permission, self.signed, self.payment, self.paid = (step["content"] for step in steps)

    def make_hashes_right(self) -> None:
        for request in (self.permission, self.payment):
            request["args_digest"] = pre_action.args_digest(request["tool"], request["args_display"])
            request["request_digest"] = pre_action.request_digest(request)
        self.paid["args_digest"] = self.payment["args_digest"]


def pay_more(r):
    r.payment["args_display"]["amount"] = 1200


def raise_the_limit(r):
    r.permission["args_display"]["at_most"]["amount"] = 2000
    r.payment["args_display"]["amount"] = 1200


def pay_somebody_else(r):
    r.payment["args_display"]["payee"] = "mallory.example"


def add_a_supplier(r):
    r.permission["args_display"]["only"]["payee"].append("mallory.example")
    r.payment["args_display"]["payee"] = "mallory.example"


def pay_after_the_last_day(r, year="2027-06"):
    r.steps[2]["timestamp"] = r.payment["requested_at"] = f"{year}-01T09:00:00+00:00"
    r.payment["expires_at"] = f"{year}-02T09:00:00+00:00"
    r.steps[3]["timestamp"] = r.paid["executed_at"] = f"{year}-01T09:00:02+00:00"


def lie_about_the_day(r):
    """You really pay in June 2027. The file says 1 February."""
    pay_after_the_last_day(r, "2027-02")


def use_another_version(r):
    r.payment["review"]["model"] = "buying-agent 3.0"


def leave_the_permission_out(r):
    r.steps[:2] = []


def use_the_yes_for_something_else(r):
    r.payment["args_display"]["amount"] = 1200
    answer = copy.deepcopy(r.steps[1])
    answer["content"]["request_id"] = r.payment["request_id"]
    answer["timestamp"] = r.steps[2]["timestamp"]
    r.steps[:] = [r.steps[2], answer, r.steps[3]]
    r.paid.pop("permission")


def sign_in_the_same_name(r):
    """A correct signature with the same name on it, made with your own key."""
    raise_the_limit(r)
    r.make_hashes_right()
    answer, key = r.signed["response"], ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_numbers()
    answer["credential_public_key_jwk"] = {
        "kty": "EC", "crv": "P-256", "x": passkey.b64u(point.x.to_bytes(32, "big")), "y": passkey.b64u(point.y.to_bytes(32, "big")),
    }
    r.signed["request_digest"] = answer["request_digest"] = r.permission["request_digest"]
    told = ("decision", "reason", "approver", "origin", "rp_id", "review")
    challenge = passkey.challenge(passkey.challenge_preimage(r.permission, **{name: answer[name] for name in told}))
    client = json.dumps({"type": "webauthn.get", "challenge": challenge, "origin": answer["origin"]}).encode()
    device = base64.urlsafe_b64decode(answer["authenticator_data"] + "==")
    signature = key.sign(device + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
    answer["client_data_json"] = passkey.b64u(client)
    answer["signature"] = f"webauthn-es256:{answer['credential_id']}:{passkey.b64u(signature)}"


TRIES = [
    ("Change nothing", lambda r: None),
    ("Pay 1,200 instead of 12", pay_more),
    ("Raise the limit to 2,000, then pay 1,200", raise_the_limit),
    ("Pay somebody who is not on the list", pay_somebody_else),
    ("Add your own company to the list", add_a_supplier),
    ("Pay after the last day", pay_after_the_last_day),
    ("Use another version of the AI", use_another_version),
    ("Leave the permission out", leave_the_permission_out),
    ("Take the yes to something else", use_the_yes_for_something_else),
    ("Sign a higher limit in the same name, with your key", sign_in_the_same_name),
    # This one works, and no file can stop it: whoever has the server writes the times. The list of
    # an outside witness can, because it has times of its own: https://epilabs.org/it-guide
    ("Pay after the last day, and write an earlier day into the file", lie_about_the_day),
]


def forge(source: Path, change, target: Path) -> None:
    """Change the steps, chain them again, and sign the whole file with a new key."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "file"
        EPIContainer.unpack(source, work)
        record = Record([json.loads(line) for line in (work / "steps.jsonl").read_text(encoding="utf-8").splitlines()])
        change(record)
        record.make_hashes_right()
        lines, previous = [], "CHAIN_START"
        for index, step in enumerate(record.steps):
            made = StepModel(**{**step, "index": index, "prev_hash": previous})
            lines.append(json.dumps(made.model_dump(mode="json", exclude_none=True), ensure_ascii=False))
            previous = get_canonical_hash(made, format="json")
        (work / "steps.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        key = Ed25519PrivateKey.generate()
        EPIContainer.pack(
            work, EPIContainer.read_manifest(source), target, preserve_generated=True, generate_analysis=False,
            notarize=False, embed_viewer=False, signer_function=lambda m: sign_manifest(m, key, "attacker"),
        )


def epi(home: str, *arguments: str) -> str:
    """The normal command, with an own folder, so that nothing changes in yours."""
    done = subprocess.run(
        [sys.executable, "-m", "epi_cli", *arguments], capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "EPI_HOME": home, "EPI_KEYS_DIR": str(Path(home) / "keys"), "PYTHONUTF8": "1"},
    )
    return done.stdout


def look(home: str, file: Path) -> list[str]:
    """What the checker has against this file. Nothing means that it holds."""
    found = json.loads(epi(home, "verify", str(file), "--json"))
    if not (found["integrity_ok"] and found["signature_valid"]):
        return ["the file was changed after it was signed"]
    good = ("signed_permission", "allowed_by_permission")
    return [one["findings"][0] for one in found["pre_action_approval"]["requests"] if one["status"] not in good]


def main() -> int:
    source = Path(sys.argv[1] if len(sys.argv) > 1 else "demo-permission-payment.epi")
    with tempfile.TemporaryDirectory() as home:
        epi(home, "approvers", "add", str(source), "--fingerprint", FINGERPRINT)
        files = [Path(home) / f"{number}.epi" for number in range(len(TRIES))]
        for (_name, change), file in zip(TRIES, files):
            forge(source, change, file)
        with ThreadPoolExecutor(4) as pool:
            for (name, _change), problems in zip(TRIES, pool.map(lambda file: look(home, file), files)):
                print(f"{'CAUGHT' if problems else 'holds '}  {name}")
                for problem in problems:
                    print(f"          {problem}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
