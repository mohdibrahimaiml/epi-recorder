#!/usr/bin/env bash
# Claim 4471: one AI decision, three seats (engineer, vendor, auditor), end to end.
#
# Each seat gets its own home directory and keys, so nothing is shared that
# would not be shared in real life: the adjuster's private key never sits in the
# vendor's directories, and the customer's witness log is written by the
# customer's own receiver.
#
#   bash demo_workflows/claim_4471/run_demo.sh            # rebuild everything (~1 min)
#   EPI_NOTARIZE=1 bash demo_workflows/claim_4471/run_demo.sh   # demo day: real RFC 3161 timestamp (needs internet)
#
# Output: out/claim-4471*.epi, customer/received.jsonl and
# out/claim-4471-evidence-pack.zip (the files a reviewer checks at epilabs.org/verify).
set -u
D="$(cd "$(dirname "$0")" && pwd)"
cd "$D"
rm -rf vendor customer out; mkdir -p vendor customer out
APPROVER=adjuster@insurer.example
SECRET=demo-witness-secret
PORT="${EPI_DEMO_WITNESS_PORT:-8099}"

vendor()   { env HOME="$D/vendor" EPI_HOME="$D/vendor" EPI_KEYS_DIR="$D/vendor/keys" \
  EPI_APPROVER_KEYS_DIR="$D/vendor/approver_keys" EPI_TRUSTED_APPROVERS_DIR="$D/vendor/trusted_approvers" \
  EPI_APPROVAL_INBOX_DIR="$D/vendor/inbox" EPI_KEY_PASSWORD=vendor-pw EPI_NOTARIZE="${EPI_NOTARIZE:-0}" \
  EPI_CHECKPOINTS_ENABLED=0 WITNESS_URL="http://127.0.0.1:$PORT/" WITNESS_SECRET=$SECRET "$@"; }
approver() { env HOME="$D/approver" EPI_HOME="$D/approver" EPI_APPROVER_KEYS_DIR="$D/approver/keys" \
  EPI_KEYS_DIR="$D/approver/agentkeys" EPI_KEY_PASSWORD=demo-adjuster-pw "$@"; }
customer() { env HOME="$D/customer" EPI_HOME="$D/customer" EPI_KEYS_DIR="$D/customer/keys" \
  EPI_TRUSTED_KEYS_DIR="$D/customer/trusted" EPI_TRUSTED_APPROVERS_DIR="$D/customer/trusted_approvers" "$@"; }
say() { printf '\n\033[1m=== %s\033[0m\n' "$*"; }

# The adjuster's key is made once, on "their" machine, and kept between runs.
if [ ! -f "$D/approver/keys/$APPROVER.pub" ]; then
  mkdir -p "$D/approver"
  approver epi approvers keygen --name $APPROVER </dev/null >"$D/approver/keygen.txt" 2>&1
fi
APPROVER_FP="$(sed -n 's/.*Fingerprint: \([0-9a-f ]*\) *(.*/\1/p' "$D/approver/keygen.txt" | head -1 | sed 's/ *$//')"
[ -n "$APPROVER_FP" ] || { echo "could not read the adjuster's fingerprint from approver/keygen.txt"; exit 1; }

say "SETUP: customer starts its witness; vendor and customer pin the adjuster ($APPROVER_FP)"
# Started directly (not through the customer() function) so $! is the receiver itself.
env HOME="$D/customer" EPI_HOME="$D/customer" epi witness serve --port "$PORT" \
  --out "$D/customer/received.jsonl" --secret $SECRET >"$D/out/witness.log" 2>&1 &
WPID=$!
trap 'kill $WPID ${APID:-} 2>/dev/null' EXIT
sleep 2
if ! kill -0 $WPID 2>/dev/null; then
  echo "The customer's witness did not start:"; cat "$D/out/witness.log"
  echo "Stop the other receiver or set EPI_DEMO_WITNESS_PORT to a free port."; exit 1
fi
vendor   epi approvers add "$D/approver/keys/$APPROVER.pub" --name $APPROVER --fingerprint "$APPROVER_FP" >/dev/null 2>&1
customer epi approvers add "$D/approver/keys/$APPROVER.pub" --name $APPROVER --fingerprint "$APPROVER_FP" >/dev/null 2>&1

# The adjuster, on their own machine: export -> sign -> import. In the live demo
# you type these three commands yourself instead of this loop.
approve_loop() {
  while true; do
    for req in "$D"/vendor/inbox/*.request.json; do
      [ -e "$req" ] || continue
      id="$(basename "$req" .request.json)"
      [ -e "$D/vendor/inbox/$id.response.json" ] && continue
      vendor epi approval export "$id" --out "$D/out/$id.request.json" >/dev/null 2>&1
      approver epi approval sign "$D/out/$id.request.json" --as $APPROVER \
        --reason "Photos and estimate checked" --out "$D/out/$id.response.json" --yes \
        >"$D/out/$id.sign.log" 2>&1
      vendor epi approval import "$D/out/$id.response.json" >/dev/null 2>&1
      echo "  [adjuster] signed $id"
    done
    sleep 0.3
  done
}
approve_loop & APID=$!

say "SEAT 1 ENGINEER + SEAT 2 VENDOR: run the agent; the payout waits for the adjuster"
vendor python3 "$D/agent.py" "$D/out/claim-4471.epi" 2>&1
say "SEAT 2 VENDOR twist: the agent tries EUR 9,400 after approval of EUR 8,400"
vendor python3 "$D/agent.py" "$D/out/claim-4471-twist.epi" --twist 2>&1
kill $APID 2>/dev/null
sleep 1; kill $WPID 2>/dev/null; wait 2>/dev/null

say "FORGERIES: tampered (edit only) and re-signed (edit + rebuilt chain + vendor's own key)"
python3 "$D/make_forgeries.py" tamper "$D/out/claim-4471.epi" "$D/out/claim-4471-tampered.epi"
vendor python3 "$D/make_forgeries.py" resign "$D/out/claim-4471.epi" "$D/out/claim-4471-resigned.epi" "$D/vendor/keys"

# In the room the vendor reads this aloud; here it is taken from the signer line.
VENDOR_FP="$(customer epi verify "$D/out/claim-4471.epi" 2>&1 | sed -n 's/^Signer: .*(\([0-9a-f ]*\)).*/\1/p' | head -1)"

say "SEAT 3 AUDITOR 1/5: verify before pinning"
customer epi verify "$D/out/claim-4471.epi" 2>&1 | head -3
say "SEAT 3 AUDITOR 2/5: pin the vendor key from the fingerprint read aloud ($VENDOR_FP), verify"
customer epi keys trust "$D/out/claim-4471.epi" --name claims-vendor --fingerprint "$VENDOR_FP" >/dev/null 2>&1
customer epi verify "$D/out/claim-4471.epi" 2>&1 | head -3
say "SEAT 3 AUDITOR 3/5: tampered copy"
customer epi verify "$D/out/claim-4471-tampered.epi" 2>&1 | head -3
say "SEAT 3 AUDITOR 4/5: vendor re-signed copy, without and then with the witness log"
customer epi verify "$D/out/claim-4471-resigned.epi" 2>&1 | head -3
echo "--- with the customer's witness log:"
customer epi verify "$D/out/claim-4471-resigned.epi" --witness-log "$D/customer/received.jsonl" 2>&1 | head -3
say "SEAT 3 AUDITOR 5/5: approval before the payout, checked on the customer's own clock"
customer epi verify "$D/out/claim-4471.epi" --witness-log "$D/customer/received.jsonl" --require-pre-action-approval 2>&1 | head -3

# Known issue: the blocked EUR 9,400 attempt is labelled "ACTION WITHOUT APPROVAL"
# by `epi verify` although nothing ran. Show the twist in the agent's terminal
# only until the verifier labels a blocked call correctly.

say "EVIDENCE PACK for reviewers (drop these on epilabs.org/verify)"
[ -s "$D/customer/received.jsonl" ] || { echo "No witness log was written; not building the pack."; exit 1; }
cp "$D/customer/received.jsonl" "$D/out/witness-log.jsonl"
cat > "$D/out/CHECK-IT-YOURSELF.txt" <<EOF
Claim 4471: check it yourself in about two minutes. No install, no account.

1. Open https://epilabs.org/verify
2. Drop claim-4471.epi. Compare the signer fingerprint with: $VENDOR_FP
3. Drop claim-4471-tampered.epi: the payout was edited after sealing.
4. Drop claim-4471-resigned.epi: the vendor edited it AND re-signed it with its
   real key. It looks clean.
5. Add witness-log.jsonl in the witness box (the customer's own copy), then drop
   claim-4471-resigned.epi again: it is caught.

The .epi files stay in your browser; they are not uploaded.
EOF
(cd "$D/out" && rm -f claim-4471-evidence-pack.zip && python3 -c "
import zipfile
with zipfile.ZipFile('claim-4471-evidence-pack.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for f in ['CHECK-IT-YOURSELF.txt', 'claim-4471.epi', 'claim-4471-tampered.epi',
              'claim-4471-resigned.epi', 'witness-log.jsonl']:
        z.write(f)
")
ls -1 "$D/out"/claim-4471-evidence-pack.zip "$D/out"/*.epi
