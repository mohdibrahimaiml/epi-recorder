"""Minimal Sarvam AI smoke test: one chat completion, printed."""

import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# Load .env without extra dependencies (never override a real env var).
env_file = Path(__file__).with_name(".env")
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))

from sarvamai import SarvamAI

client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])

response = client.chat.completions_v2(
    model="glm5.3",
    messages=[{"role": "user", "content": "Say hello in one short sentence."}],
    reasoning_effort="low",
    max_tokens=2000,
)

print(response.choices[0].message.content)
