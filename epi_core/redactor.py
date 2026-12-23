"""
EPI Core Redactor - Automatic secret redaction for security.

Provides regex-based pattern matching to automatically remove sensitive
information like API keys, tokens, and credentials from captured data.
"""

import re
import os
import hmac
import hashlib
import secrets
from pathlib import Path
from typing import Any, Dict, List, Tuple

from epi_core.safe_regex import (
    MAX_PATTERN_INPUT,
    PatternTimeout,
    compile_user_pattern,
    is_timed_pattern,
    sub_with_timeout,
)

# User-pattern redaction scans the whole value in MAX_PATTERN_INPUT windows
# overlapping by this many characters, so a secret past the first 1 MiB (or
# straddling a window boundary) is still caught. Each window gets its own
# safe_regex timeout; a timeout anywhere redacts the whole value.
_REDACT_OVERLAP = 4 * 1024


# Default redaction patterns (security-first — always on unless explicitly disabled)
DEFAULT_REDACTION_PATTERNS = [
    # OpenAI / OpenAI-compatible
    (r'sk-proj-[a-zA-Z0-9_-]{20,}', 'OpenAI Project API key'),
    (r'sk-[a-zA-Z0-9]{20,}', 'OpenAI-style API key'),
    # Hyphen/underscore-tolerant live keys (sk-live-…, sk-test-…): the
    # pattern above allows no separator after ``sk-``.
    (r'\bsk-[A-Za-z0-9][A-Za-z0-9_-]{19,}\b', 'API key (sk-…)'),
    # Anthropic
    (r'sk-ant-[a-zA-Z0-9_-]{20,}', 'Anthropic API key'),
    # Google / Gemini
    (r'AIza[a-zA-Z0-9_-]{35}', 'Google API key'),
    # xAI / other sk- prefixes already covered; HF tokens
    (r'hf_[a-zA-Z0-9]{20,}', 'Hugging Face token'),
    (r'xai-[a-zA-Z0-9]{20,}', 'xAI API key'),
    # Slack
    (r'xox[baprs]-[a-zA-Z0-9-]{10,}', 'Slack token'),
    # Stripe
    (r'(?:sk|pk|rk)_(?:live|test)_[a-zA-Z0-9]{16,}', 'Stripe API key'),
    # Twilio
    (r'SK[a-f0-9]{32}', 'Twilio API key'),
    # SendGrid
    (r'SG\.[a-zA-Z0-9_-]{20,}\.[a-zA-Z0-9_-]{20,}', 'SendGrid API key'),
    # Discord
    (r'[MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27}', 'Discord bot token'),
    # Generic Bearer / Basic auth headers
    (r'Bearer\s+[a-zA-Z0-9_\-\.=+/]{20,}', 'Bearer token'),
    (r'Basic\s+[A-Za-z0-9+/=]{16,}', 'Basic auth credential'),
    # AWS
    (r'AKIA[0-9A-Z]{16}', 'AWS Access Key'),
    (r'aws_secret_access_key\s*=\s*[a-zA-Z0-9/+=]{30,}', 'AWS Secret Key'),
    # GitHub
    (r'ghp_[a-zA-Z0-9]{20,}', 'GitHub Personal Access Token'),
    (r'gho_[a-zA-Z0-9]{20,}', 'GitHub OAuth Token'),
    (r'ghu_[a-zA-Z0-9]{20,}', 'GitHub user-to-server token'),
    (r'ghs_[a-zA-Z0-9]{20,}', 'GitHub server-to-server token'),
    (r'github_pat_[a-zA-Z0-9_]{20,}', 'GitHub fine-grained PAT'),
    # Generic API key assignments in text
    (r'api[_-]?key["\']?\s*[:=]\s*["\']?([a-zA-Z0-9_\-]{20,})', 'Generic API key'),
    (r'apikey["\']?\s*[:=]\s*["\']?([a-zA-Z0-9_\-]{20,})', 'Generic API key'),
    (r'(?:secret|password|token)["\']?\s*[:=]\s*["\']([^"\']{8,})["\']', 'Credential assignment'),
    # Unquoted / shell / free-text credentials. Named group `pre` is kept so a
    # reader still sees WHAT was redacted (password=, DB_SECRET=, --token ...);
    # only the value (`val`) is replaced. Values that are already placeholders,
    # booleans or empty-ish words are skipped. `pwd` is deliberately excluded:
    # PWD=/path is the shell's working directory, not a credential.
    (r'(?P<pre>\b[\w.-]*?(?:password|passwd|passphrase|secret|api[_-]?key|private[_-]?key|access[_-]?key|credential)s?(?:[_-]?(?:key|value|hash|token|string|phrase|id|file))?["\']?\s*[:=]\s*["\']?)'
     r'(?P<val>(?!\*\*\*|\[REDACTED|HMAC-SHA256|(?:true|false|null|none|yes|no|undefined)\b)[^\s"\',;&)}\]]{4,})',
     'Credential assignment (unquoted)'),
    # token=... : skip numeric counts (max_tokens=4096) and short values
    (r'(?P<pre>\b[\w.-]*?token(?:s)?(?![a-z])["\']?\s*[:=]\s*["\']?)'
     r'(?P<val>(?!\d+\b)(?!\*\*\*|\[REDACTED|HMAC-SHA256)[A-Za-z0-9_\-.~+/=]{12,})',
     'Token assignment (unquoted)'),
    # CLI flags: --password x, --token=x, --api-key x
    (r'(?P<pre>--(?:password|passwd|passphrase|token|secret|api-?key|access-?key|client-?secret)(?:=|\s+))'
     r'(?P<val>(?!-|\*\*\*|\[REDACTED|HMAC-SHA256)\S{4,})',
     'Credential CLI flag'),
    # curl -u user:password / --user user:password
    (r'(?P<pre>\bcurl\b[^\n]*?\s(?:-u|--user)[=\s]+[^\s:@]+:)(?P<val>(?!\*\*\*|\[REDACTED|HMAC-SHA256)[^\s]+)',
     'curl basic-auth password'),
    # "my password is hunter2hunter2": only values that look like a password
    # (contain a digit or symbol), so "password is required" is left alone
    (r'(?P<pre>\b(?:password|passcode|passphrase)\s+(?:is|was)\s*:?\s*)'
     r'(?P<val>(?=\S*[\d!@#$%^&*_-])(?!\*\*\*|\[REDACTED|HMAC-SHA256)[^\s"\',;]{8,})',
     'Spoken password'),
    # JWT
    (r'eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}', 'JWT token'),
    # PII. Phone and US SSN require separators (or a leading `+`) so that
    # plain numeric identifiers - order IDs, account numbers, paise amounts -
    # are not silently destroyed. A bare 9-10 digit number is only redacted
    # when the field name itself says it is PII (see _is_pii_key), and users
    # can exempt a field explicitly with `redaction.allowlist_fields`.
    (r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', 'Email address'),
    (
        r'(?<![\w])\+\d{1,3}[\s.\-]?\d{1,4}[\s.\-]?\d{3,4}[\s.\-]?\d{3,4}\b'
        r'|\(\d{2,4}\)[\s.\-]?\d{3,4}[\s.\-]?\d{3,4}\b'
        r'|\b\d{3}[\s.\-]\d{3}[\s.\-]\d{4}\b',
        'Phone number',
    ),
    (r'\b\d{3}-\d{2}-\d{4}\b', 'Social Security Number'),
    (r'\b\d{3} \d{2} \d{4}\b', 'Social Security Number'),
    (r'\b(?:\d{4}[- ]?){3}\d{4}\b', 'Credit card number'),
    (r'\b\d{4}[- ]?\d{6}[- ]?\d{5}\b', 'American Express'),
    (r'(?:\.\.\.|\*\*\*\*|ending in)\s*\d{4}', 'Credit card last 4'),
    # Market-specific identifiers. Each needs separators or a fixed shape so
    # plain IDs survive, and IBAN / Aadhaar / bare card-number matches are
    # only redacted when their checksum is valid (see _PATTERN_VALIDATORS), which keeps hashes
    # and order numbers intact.
    (r'(?<![\w])\+\d{1,3}[\s.\-]?\d{5}[\s.\-]?\d{5}\b', 'Phone number'),
    (r'(?-i:\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b)', 'IBAN'),
    (r'(?<!\d)(?<!\d[ -])[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![ -]?\d)', 'Aadhaar number'),
    # India PAN. Written next to the word "PAN" any 5-letter/4-digit/letter
    # value is redacted (so sample numbers such as ABCDE1234F are caught too);
    # on its own only a valid holder-type letter in 4th place counts, so
    # product codes of the same shape survive.
    (r'(?P<pre>\bPAN(?:[ _-]?(?:no\.?|number|card|#))?\s*(?:is\b|:|=|#|-)?\s*["\']?)'
     r'(?P<val>[A-Za-z]{5}\d{4}[A-Za-z])\b',
     'India PAN'),
    (r'(?-i:\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b)', 'India PAN'),
    # Connection strings
    (r'postgres(?:ql)?://[^:\s]+:[^@\s]+@[^\s/]+', 'PostgreSQL connection string'),
    (r'mysql://[^:\s]+:[^@\s]+@[^\s/]+', 'MySQL connection string'),
    (r'mongodb(?:\+srv)?://[^:\s]+:[^@\s]+@[^\s/]+', 'MongoDB connection string'),
    (r'redis://[^:\s]+:[^@\s]+@[^\s/]+', 'Redis connection string'),
    # Private keys (PEM)
    (
        r'-----BEGIN\s+(?:RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE\s+KEY-----[\s\S]+?-----END\s+(?:RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE\s+KEY-----',
        'Private key',
    ),
]

# Three built-ins open with ``\b`` plus a repeated character class (the
# credential / token key name, the email local part). ``re`` retries them at
# every word boundary and rescans the rest of the run each time, which is
# quadratic on long unbroken text such as ``1111-1111-...``. A later start in
# the same run can only reach a subset of what the first one reached, so when
# the first boundary fails the whole run can be skipped. This holds only while
# the pattern keeps that shape and its head class matches the class here.
def _run_head(char_class: str) -> Tuple[re.Pattern, re.Pattern]:
    return (
        re.compile(rf"\b(?={char_class})", re.IGNORECASE),
        re.compile(rf"{char_class}*", re.IGNORECASE),
    )


_KEY_NAME_HEAD = _run_head(r"[\w.-]")
_EMAIL_HEAD = _run_head(r"[A-Z0-9._%+-]")
_RUN_HEADS = {
    pattern: _EMAIL_HEAD if description == "Email address" else _KEY_NAME_HEAD
    for pattern, description in DEFAULT_REDACTION_PATTERNS
    if description
    in {"Credential assignment (unquoted)", "Token assignment (unquoted)", "Email address"}
}


def _sub_once_per_run(pattern: re.Pattern, repl, text: str) -> str:
    """``pattern.sub(repl, text)`` for a pattern in _RUN_HEADS, in linear time."""
    boundary, run = _RUN_HEADS[pattern.pattern]
    parts: list[str] = []
    copied = pos = 0
    while (start := boundary.search(text, pos)) is not None:
        match = pattern.match(text, start.start())
        if match is None:
            pos = run.match(text, start.start()).end()
            continue
        parts += (text[copied:match.start()], repl(match))
        copied = pos = match.end()
    parts.append(text[copied:])
    return "".join(parts)


# Env var carrying user-declared literal secrets (JSON list preferred;
# a bare single value is also accepted). Exact-match redaction, zero
# false positives — covers custom token formats no regex can enumerate.
REDACT_SECRETS_ENV_VAR = "EPI_REDACT_SECRETS"


def load_literal_secrets_from_env() -> List[str]:
    """Read user-declared literal secrets from EPI_REDACT_SECRETS."""
    import json as _json
    import warnings as _warnings

    raw = os.environ.get(REDACT_SECRETS_ENV_VAR, "")
    if not raw or not raw.strip():
        return []
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = _json.loads(text)
            if isinstance(parsed, list):
                return [s for s in (str(v) for v in parsed) if s.strip()]
        except Exception as exc:
            _warnings.warn(
            f"{REDACT_SECRETS_ENV_VAR} looks like a JSON list but does not parse "
            f"— no env secrets loaded (nothing redacted from it). Error: {exc}",
            UserWarning,
            stacklevel=2,
        )
        return []
    return [text]


# Env var carrying user-supplied redaction patterns (JSON list). Each entry is
# either a regex string or {"pattern": "...", "description": "..."}. These are
# ADDED to the built-in patterns; built-ins are never replaced or removed.
REDACT_PATTERNS_ENV_VAR = "EPI_REDACT_PATTERNS"


def load_custom_patterns_from_env() -> List[Tuple[str, str]]:
    """Read user-supplied regex patterns from EPI_REDACT_PATTERNS.

    Accepts a JSON list of strings or of objects:
        ["myid_[0-9]{6}", {"pattern": "acme_[a-z]{12}", "description": "Acme key"}]
    A bare single regex string is also accepted. Invalid entries are reported
    and skipped; built-in patterns always stay on.
    """
    import json as _json
    import warnings as _warnings

    raw = os.environ.get(REDACT_PATTERNS_ENV_VAR, "")
    if not raw or not raw.strip():
        return []
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = _json.loads(text)
        except Exception as exc:
            _warnings.warn(
                f"{REDACT_PATTERNS_ENV_VAR} looks like a JSON list but does not "
                f"parse — no custom patterns loaded. Error: {exc}",
                UserWarning,
                stacklevel=2,
            )
            return []
        if not isinstance(parsed, list):
            parsed = [parsed]
    else:
        parsed = [text]

    patterns: List[Tuple[str, str]] = []
    for item in parsed:
        if isinstance(item, dict):
            pattern_str = str(item.get("pattern") or "").strip()
            description = str(item.get("description") or "Custom pattern").strip()
        else:
            pattern_str = str(item or "").strip()
            description = "Custom pattern"
        if not pattern_str:
            continue
        try:
            re.compile(pattern_str)
        except re.error as exc:
            _warnings.warn(
                f"Ignoring invalid {REDACT_PATTERNS_ENV_VAR} entry "
                f"{pattern_str!r}: {exc}",
                UserWarning,
                stacklevel=2,
            )
            continue
        patterns.append((pattern_str, description))
    return patterns


def _contains_digit(value: Any) -> bool:
    """True when a value (or anything nested in it) contains a digit."""
    if isinstance(value, dict):
        return any(_contains_digit(v) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_contains_digit(v) for v in value)
    return any(ch.isdigit() for ch in str(value))


def _filter_declared_secrets(values: list, source: str) -> list[str]:
    """Keep usable secrets; warn loudly about skipped ones instead of why-nots.

    Values shorter than 4 chars are refused: exact-substring redaction of
    very short strings would nuke ordinary prose (and usually indicates the
    user pasted a placeholder rather than a secret).
    """
    import warnings as _warnings

    kept: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "")
        if not text.strip():
            continue
        if len(text) < 4:
            _warnings.warn(
                f"Ignoring declared secret from {source}: {text!r} is shorter "
                "than 4 characters and will NOT be redacted. Declare the full value.",
                UserWarning,
                stacklevel=3,
            )
            continue
        if text not in seen:
            seen.add(text)
            kept.append(text)
    return kept


# Exact env / dict key names (case-insensitive match on uppercased key)
REDACT_ENV_VARS = {
    'OPENAI_API_KEY',
    'ANTHROPIC_API_KEY',
    'GOOGLE_API_KEY',
    'GEMINI_API_KEY',
    'XAI_API_KEY',
    'AZURE_OPENAI_API_KEY',
    'AWS_ACCESS_KEY_ID',
    'AWS_SECRET_ACCESS_KEY',
    'AWS_SESSION_TOKEN',
    'GITHUB_TOKEN',
    'GH_TOKEN',
    'HF_TOKEN',
    'HUGGINGFACE_TOKEN',
    'HUGGING_FACE_HUB_TOKEN',
    'STRIPE_SECRET_KEY',
    'STRIPE_API_KEY',
    'SLACK_BOT_TOKEN',
    'SLACK_TOKEN',
    'DISCORD_TOKEN',
    'SENDGRID_API_KEY',
    'TWILIO_AUTH_TOKEN',
    'PADDLE_API_KEY',
    'PADDLE_CLIENT_TOKEN',
    'TURSO_AUTH_TOKEN',
    'LIBSQL_AUTH_TOKEN',
    'API_KEY',
    'SECRET_KEY',
    'CLIENT_SECRET',
    'ACCESS_TOKEN',
    'REFRESH_TOKEN',
    'AUTH_TOKEN',
    'DATABASE_URL',
    'DB_PASSWORD',
    'DB_PASS',
    'PASSWORD',
    'PASSWD',
    'SECRET',
    'PRIVATE_KEY',
    'AUTHORIZATION',
}

# Whole-key normalised forms that mark a dict key as sensitive: the key,
# lowercased with `-`, `_` and spaces removed, must equal one of these
# exactly. Substring matching over-redacts (`password_policy`,
# `secret_santa_count`, `token_count` are not secrets), so it is not used.
SENSITIVE_FIELD_KEYS = frozenset({
    'apikey', 'xapikey', 'secret', 'clientsecret', 'secretkey',
    'accesstoken', 'refreshtoken', 'idtoken', 'authtoken', 'token',
    'password', 'passwd', 'pwd', 'passphrase', 'privatekey',
    'authorization', 'proxyauthorization', 'cookie', 'setcookie',
    'sessionid', 'credentials',
})


def _normalized_field_key(key: str) -> str:
    return re.sub(r"[-_ ]", "", str(key).strip().lower())

# Field names whose values are PII even without separators (a bare
# `123456789` under `ssn` or `phone` is PII; under `order_id` it is not).
# Covers identity numbers (SSN, Aadhaar, PAN), bank accounts (IBAN) and
# health identifiers (MRN, patient id, date of birth), which have no shape a
# text pattern could catch safely.
# Matched on word boundaries so e.g. "CLASSNAME" does not match "SSN".
_PII_KEY_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"ssn"
    r"|social[ _-]?security(?:[ _-]?(?:number|no))?"
    r"|phone(?:[ _-]?(?:number|no))?"
    r"|mobile(?:[ _-]?number)?"
    r"|telephone(?:[ _-]?number)?"
    r"|fax(?:[ _-]?number)?"
    r"|aadhaa?r(?:[ _-]?(?:number|no))?"
    r"|pan[ _-]?(?:number|no|card)"
    r"|iban"
    r"|mrn"
    r"|medical[ _-]?record(?:[ _-]?(?:number|no))?"
    r"|patient[ _-]?id"
    r"|dob"
    r"|date[ _-]?of[ _-]?birth"
    r"|birth[ _-]?date"
    r")(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)

# A field named just ``pan`` (or ending in ``_pan``) can be an India PAN, a
# card's primary account number, or a camera pan. Its value is redacted only
# when it has the shape of one of the first two.
_PAN_KEY_RE = re.compile(r"(?:^|[^a-z0-9])pan$", re.IGNORECASE)
_PAN_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]{5}\d{4}[A-Za-z]|\d(?:[ -]?\d){11,18})(?![A-Za-z0-9])"
)


def _is_pan_value(key: str, value: Any) -> bool:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return False
    camel_split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    if not _PAN_KEY_RE.search(camel_split):
        return False
    return bool(_PAN_VALUE_RE.search(str(value)))


def _iban_ok(value: str) -> bool:
    """ISO 13616 mod-97 check, so random upper-case tokens are left alone."""
    compact = value.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    try:
        digits = "".join(str(int(ch, 36)) for ch in rearranged)
    except ValueError:
        return False
    return int(digits) % 97 == 1


_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _aadhaar_ok(value: str) -> bool:
    """Verhoeff check digit used by Aadhaar numbers."""
    digits = [int(ch) for ch in value if ch.isdigit()]
    if len(digits) != 12:
        return False
    check = 0
    for i, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][digit]]
    return check == 0


def _card_ok(value: str) -> bool:
    """Is this 15/16-digit match a payment card number?

    A number grouped with spaces or dashes is written the way cards are, so it
    is always redacted. A bare digit run is redacted only when it passes the
    Luhn check every real card number passes; otherwise it is an ordinary
    identifier or amount (``5000000000000000`` atomic units is not a card).
    """
    if not value.isdigit():
        return True
    total = 0
    for i, ch in enumerate(reversed(value)):
        digit = int(ch)
        if i % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


# A field that says it holds a card number keeps its value redacted even when
# the number is mistyped and fails the Luhn check.
_CARD_KEY_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:card|cc)[ _-]?(?:number|num|no)(?:[^a-z0-9]|$)", re.IGNORECASE
)
_CARD_VALUE_RE = re.compile(r"(?<!\d)\d(?:[ -]?\d){14,15}(?!\d)")


def _is_card_value(key: str, value: Any) -> bool:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return False
    camel_split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    return bool(_CARD_KEY_RE.search(camel_split) and _CARD_VALUE_RE.search(str(value)))


# Patterns whose matches are redacted only when this check passes.
_PATTERN_VALIDATORS = {
    "Credit card number": _card_ok,
    "American Express": _card_ok,
    "IBAN": _iban_ok,
    "Aadhaar number": _aadhaar_ok,
}


class RedactionPlaceholderStr(str):
    def __eq__(self, other):
        if not isinstance(other, str):
            return False
        return other == "***REDACTED***" or (
            other.startswith("***REDACTED***:") and ":HMAC-SHA256:" in other
        )

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash("***REDACTED***")


REDACTION_PLACEHOLDER = RedactionPlaceholderStr("***REDACTED***")


# Matches redaction placeholder spans in any emitted shape:
#   ***REDACTED***, ***REDACTED***:desc:HMAC-SHA256:hex***,
#   ***REDACTED:...***, lowercase ***redacted***:... variants.
# The tail after "redacted" is consumed too: placeholders embed the match
# description (e.g. ":api_key:..."), which is exactly what prohibition
# scanners must not see. Used to keep those scanners from flagging EPI's
# own redaction receipts.
_PLACEHOLDER_SPAN_RE = re.compile(
    r"\*{3,}\s*redacted\b\*{0,3}\s*[A-Za-z0-9_: .\-/=+,]*\*{3,}", re.IGNORECASE
)


def strip_placeholders(text: str | None) -> str:
    """Remove redaction placeholder spans so scanners see only real content."""
    if not text:
        return ""
    return _PLACEHOLDER_SPAN_RE.sub(" ", str(text))


def scrub_redacted_pairs(data: Any) -> Any:
    """Drop proven-safe entries before prohibition scanning.

    A dict pair like `"api_key": "***redacted***:..."` proves its value is
    NOT present — but the key *name* still matches prohibition patterns
    (`api[_-]?key`), so scanners cry wolf on every redacted secret. This
    renames such keys to inert tokens (keeping any surviving real text in
    the value, which still scans). Bare-string placeholders are left for
    strip_placeholders().
    """
    counter = [0]

    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            out: dict[Any, Any] = {}
            for k, v in node.items():
                v2 = _walk(v)
                if isinstance(v2, str) and _PLACEHOLDER_SPAN_RE.search(v2):
                    key = f"__redacted_{counter[0]}__"
                    counter[0] += 1
                    out[key] = strip_placeholders(v2)
                else:
                    out[k] = v2
            return out
        if isinstance(node, list):
            return [_walk(item) for item in node]
        return node

    return _walk(data)


def _load_or_generate_redaction_secret() -> bytes:
    """
    Load the redaction secret from ~/.epi/.redaction_secret,
    or generate a new cryptographically secure one if it doesn't exist.

    Returns:
        32-byte secret for HMAC-SHA256 redaction.
    """
    from epi_core.paths import legacy_home_state_dir, redaction_secret_path

    epi_dir = redaction_secret_path().parent
    secret_path = redaction_secret_path()

    # Load existing secret (state dir first, legacy ~/.epi as read fallback
    # so an existing secret keeps producing the same placeholders).
    if secret_path.exists():
        return secret_path.read_bytes()
    legacy_secret = legacy_home_state_dir() / ".redaction_secret"
    if legacy_secret != secret_path and legacy_secret.exists():
        return legacy_secret.read_bytes()

    # Ensure directory exists
    epi_dir.mkdir(parents=True, exist_ok=True)

    # Generate a 256-bit (32-byte) cryptographically secure random secret
    secret = secrets.token_bytes(32)

    # Write with restrictive permissions (owner read/write only)
    # On Windows, os.chmod with 0o600 may not fully restrict but is best-effort
    secret_path.write_bytes(secret)
    try:
        os.chmod(secret_path, 0o600)
    except Exception:
        pass  # Permissions may not be modifiable on all platforms

    print(f"EPI: Generated redaction secret at {secret_path}")
    return secret


class Redactor:
    """
    Redacts sensitive information using configurable regex patterns.
    
    Automatically removes API keys, tokens, credentials, and other secrets
    from captured workflow data.
    """
    
    def __init__(self, config_path: Path | None = None, enabled: bool = True, allowlist: List[str] = None,
                 literal_secrets: List[str] | None = None,
                 allowlist_fields: List[str] | None = None):
        """
        Initialize redactor with optional custom configuration.
        
        Args:
            config_path: Optional path to config.toml with custom patterns
            enabled: Whether redaction is enabled (default: True)
            allowlist: Optional list of strings to NEVER redact
            literal_secrets: Optional list of exact secret values to redact
                (re.escape'd, HMAC placeholders like everything else).
                EPI_REDACT_SECRETS env (JSON list or single value) and
                config `literal_secrets` are always merged in.
            allowlist_fields: Optional list of field names that must never be
                redacted (case-insensitive). Use this for IDs/amounts whose
                field name is not PII; it is an explicit trust decision and
                also disables key-name redaction for that field.
        """
        self.enabled = enabled
        self.patterns: List[Tuple[re.Pattern, str]] = []
        self.env_vars_to_redact = REDACT_ENV_VARS.copy()
        self.allowlist = set(allowlist) if allowlist else set()
        self.allowlist_fields = {
            str(name).strip().lower() for name in (allowlist_fields or []) if str(name).strip()
        }

        # User-declared literal secrets: exact values, applied FIRST so they
        # win over (and are never mangled by) generic patterns. Short values
        # are refused with a warning, never silently.
        declared: List[str] = _filter_declared_secrets(
            [*list(literal_secrets or []), *load_literal_secrets_from_env()],
            source="Redactor(literal_secrets=)/EPI_REDACT_SECRETS",
        )
        for secret in declared:
            try:
                self.patterns.append((re.compile(re.escape(secret)), "Declared secret"))
            except re.error:
                pass
        
        # Derive redaction secret from environment or generated file
        # Never use a hardcoded fallback — that would make redaction forgeable
        secret_str = os.environ.get("EPI_REDACTION_SECRET")
        if secret_str:
            self.redaction_secret = secret_str.encode("utf-8")
        else:
            self.redaction_secret = _load_or_generate_redaction_secret()
        
        # Compile default patterns
        for pattern_str, description in DEFAULT_REDACTION_PATTERNS:
            try:
                compiled = re.compile(pattern_str, re.IGNORECASE)
                self.patterns.append((compiled, description))
            except re.error as e:
                # Skip invalid patterns (should not happen with defaults)
                print(f"Warning: Invalid pattern '{pattern_str}': {e}")

        # User-supplied patterns from EPI_REDACT_PATTERNS. Appended after the
        # built-ins, so a custom pattern can never switch a built-in off.
        for pattern_str, description in load_custom_patterns_from_env():
            try:
                self.patterns.append(
                    (compile_user_pattern(pattern_str, re.IGNORECASE), description)
                )
            except Exception:
                # Validated in load_custom_patterns_from_env already.
                pass


        # Load custom config if provided
        if config_path and config_path.exists():
            self._load_config(config_path)
    
    def _load_config(self, config_path: Path):
        """
        Load custom redaction patterns from TOML config.
        
        Args:
            config_path: Path to config.toml
        """
        try:
            import tomllib  # Python 3.11+
            
            with open(config_path, 'rb') as f:
                config = tomllib.load(f)
            
            # Load custom patterns
            if 'redaction' in config and 'patterns' in config['redaction']:
                for pattern_dict in config['redaction']['patterns']:
                    pattern_str = pattern_dict.get('pattern')
                    description = pattern_dict.get('description', 'Custom pattern')
                    
                    if pattern_str:
                        try:
                            compiled = compile_user_pattern(pattern_str, re.IGNORECASE)
                            self.patterns.append((compiled, description))
                        except Exception as e:
                            print(f"Warning: Invalid custom pattern '{pattern_str}': {e}")
            
            # Load custom env vars
            if 'redaction' in config and 'env_vars' in config['redaction']:
                self.env_vars_to_redact.update(config['redaction']['env_vars'])
                
            # Load allowlist
            if 'redaction' in config and 'allowlist' in config['redaction']:
                self.allowlist.update(config['redaction']['allowlist'])

            # Load field-name allowlist (never redact these fields)
            if 'redaction' in config and 'allowlist_fields' in config['redaction']:
                raw_fields = config['redaction']['allowlist_fields']
                if isinstance(raw_fields, str) or not isinstance(raw_fields, list):
                    import warnings as _warnings

                    _warnings.warn(
                        "redaction.allowlist_fields must be a TOML list - ignoring "
                        f"malformed value of type {type(raw_fields).__name__}.",
                        UserWarning,
                        stacklevel=2,
                    )
                else:
                    self.allowlist_fields.update(
                        str(name).strip().lower()
                        for name in raw_fields
                        if str(name).strip()
                    )

            # Load literal secrets (exact values, TOML list)
            if 'redaction' in config and 'literal_secrets' in config['redaction']:
                raw_literals = config['redaction']['literal_secrets']
                if isinstance(raw_literals, str) or not isinstance(raw_literals, list):
                    import warnings as _warnings

                    _warnings.warn(
                        "redaction.literal_secrets must be a TOML list — ignoring "
                        f"malformed value of type {type(raw_literals).__name__}.",
                        UserWarning,
                        stacklevel=2,
                    )
                else:
                    for value in raw_literals or []:
                        text = str(value or "")
                        if len(text) < 4:
                            if text.strip():
                                import warnings as _warnings

                                _warnings.warn(
                                    f"Ignoring literal_secrets entry {text!r}: shorter than "
                                    "4 characters, will NOT be redacted.",
                                    UserWarning,
                                    stacklevel=2,
                                )
                            continue
                        if not any(
                            p.pattern == re.escape(text) for p, _ in self.patterns
                        ):
                            try:
                                self.patterns.insert(
                                    0, (re.compile(re.escape(text)), "Declared secret")
                                )
                            except re.error:
                                pass
        
        except Exception as e:
            print(f"Warning: Could not load config from {config_path}: {e}")
    
    def _get_placeholder(self, description: str, value: str) -> str:
        """
        Generate HMAC-SHA256 placeholder for a redacted value.
        """
        if not isinstance(value, str):
            value = str(value)
        h = hmac.new(self.redaction_secret, value.encode("utf-8"), hashlib.sha256)
        hex_hmac = h.hexdigest()
        return f"***REDACTED***:{description}:HMAC-SHA256:{hex_hmac}***"

    def verify_redacted_value(self, redacted_value: str, original_value: str) -> bool:
        """
        Verify if an original value matches a redacted placeholder.
        
        Args:
            redacted_value: The placeholder string, e.g. '***REDACTED***:OpenAI API key:HMAC-SHA256:abc123xyz...'
            original_value: The original raw secret/value to check.
            
        Returns:
            bool: True if original_value produces the HMAC in redacted_value, False otherwise.
        """
        if not isinstance(redacted_value, str):
            return False
            
        # Extract the part between the prefix and optional suffix
        if redacted_value.startswith("***REDACTED***:"):
            inner = redacted_value[15:]
        elif redacted_value.startswith("***REDACTED:") and redacted_value.endswith("***"):
            inner = redacted_value[12:-3]
        else:
            return False
            
        # Strip trailing stars if they exist in the inner part
        if inner.endswith("***"):
            inner = inner[:-3]
            
        parts = inner.split(":")
        if len(parts) < 3:
            return False
            
        hex_hmac = parts[-1]
        algo = parts[-2]
        
        if algo != "HMAC-SHA256":
            return False
            
        if not isinstance(original_value, str):
            original_value = str(original_value)
            
        expected_h = hmac.new(self.redaction_secret, original_value.encode("utf-8"), hashlib.sha256).hexdigest()
        
        return hmac.compare_digest(hex_hmac, expected_h)

    def redact(self, data: Any) -> Tuple[Any, int]:
        """
        Redact sensitive information from data.
        
        Recursively processes dicts, lists, and strings to find and replace
        sensitive patterns with REDACTION_PLACEHOLDER.
        
        Args:
            data: Data to redact (dict, list, str, or primitive)
            
        Returns:
            tuple: (redacted_data, redaction_count)
        """
        if not self.enabled:
            return data, 0
        
        redaction_count = 0
        
        if isinstance(data, dict):
            redacted_dict = {}
            for key, value in data.items():
                key_name = str(key)
                # Explicit field allowlist: an operator has declared this
                # field safe (e.g. an order id that contains dashes).
                if key_name.strip().lower() in self.allowlist_fields:
                    redacted_dict[key] = value
                    continue
                # Key-name based redaction (exact env names + sensitive
                # substrings), plus PII-named fields that actually carry
                # digits. A plain numeric identifier is only redacted when
                # its field name says it is PII.
                _field_secret = (
                    _normalized_field_key(key_name) in SENSITIVE_FIELD_KEYS
                )
                _scalar_secret = (
                    isinstance(value, (str, int, float))
                    and not isinstance(value, bool)
                    and str(value) != ""
                )
                if self._is_sensitive_key(key_name) and _scalar_secret:
                    _desc = f"field:{key_name}" if _field_secret else key_name
                    redacted_dict[key] = self._get_placeholder(_desc, value)
                    redaction_count += 1
                elif (
                    self._is_pii_key(key_name) and _contains_digit(value)
                ) or _is_pan_value(key_name, value) or _is_card_value(key_name, value):
                    redacted_dict[key] = self._get_placeholder(key_name, value)
                    redaction_count += 1
                else:
                    redacted_value, count = self.redact(value)
                    redacted_dict[key] = redacted_value
                    redaction_count += count
            return redacted_dict, redaction_count
        
        elif isinstance(data, list):
            redacted_list = []
            for item in data:
                # Header-style pairs: [["Authorization", "…"], …]
                if (
                    isinstance(item, (list, tuple))
                    and len(item) == 2
                    and isinstance(item[0], str)
                    and isinstance(item[1], str)
                    and item[1] != ""
                    and _normalized_field_key(item[0]) in SENSITIVE_FIELD_KEYS
                ):
                    redacted_list.append(
                        [item[0], self._get_placeholder(f"field:{item[0]}", item[1])]
                    )
                    redaction_count += 1
                    continue
                redacted_item, count = self.redact(item)
                redacted_list.append(redacted_item)
                redaction_count += count
            return redacted_list, redaction_count
        
        elif isinstance(data, str):
            # Check allowlist first
            if data in self.allowlist:
                return data, 0
                
            redacted_str = data
            for pattern, description in self.patterns:
                matches_count = 0
                validator = _PATTERN_VALIDATORS.get(description)

                def repl(match_obj):
                    nonlocal matches_count
                    if validator is not None and not validator(match_obj.group(0)):
                        return match_obj.group(0)
                    matches_count += 1
                    named = match_obj.groupdict()
                    if named.get("val") is not None:
                        # keep the key (`pre`), replace only the secret value
                        return (named.get("pre") or "") + self._get_placeholder(description, named["val"])
                    groups = match_obj.groups()
                    secret_val = groups[0] if (groups and groups[0] is not None) else match_obj.group(0)
                    return self._get_placeholder(description, secret_val)
                
                if is_timed_pattern(pattern):
                    # User-supplied pattern: scan the WHOLE value in
                    # MAX_PATTERN_INPUT windows overlapping by _REDACT_OVERLAP,
                    # each with its own timeout (safe_regex.DEFAULT_TIMEOUT,
                    # read at call time). Matches starting in a window's
                    # overlap tail are deferred to the next window (which
                    # re-covers them); a match touching a window's end may be
                    # truncated by the edge, so emission stops at its start
                    # and the next window rescans from there. Any timeout
                    # redacts the whole value (fail closed).
                    try:
                        new_str = self._sub_timed_windows(pattern, repl, redacted_str)
                        if new_str is None:
                            return (
                                self._get_placeholder(description, redacted_str),
                                redaction_count + 1,
                            )
                    except PatternTimeout:
                        return (
                            self._get_placeholder(description, redacted_str),
                            redaction_count + 1,
                        )
                elif pattern.pattern in _RUN_HEADS:
                    new_str = _sub_once_per_run(pattern, repl, redacted_str)
                else:
                    new_str = pattern.sub(repl, redacted_str)
                if matches_count > 0:
                    redacted_str = new_str
                    redaction_count += matches_count
            
            return redacted_str, redaction_count
        
        else:
            # Primitive types (int, float, bool, None)
            return data, 0
    
    def _sub_timed_windows(self, pattern, repl, text: str) -> str | None:
        """Apply a timed user pattern over the whole value, window by window.

        Windows are MAX_PATTERN_INPUT wide, overlapping by _REDACT_OVERLAP;
        each gets its own timeout via sub_with_timeout (PatternTimeout
        propagates to the caller, which redacts the whole value). Matches
        starting in a window's overlap tail are deferred to the next window;
        a match touching a window's end is deferred by stopping emission at
        its start and rescanning from there. Returns None when a single
        match spans a whole window (caller redacts the whole value).
        """
        step = MAX_PATTERN_INPUT - _REDACT_OVERLAP
        parts: list[str] = []
        pos = 0
        emit_pos = 0
        text_len = len(text)
        while pos < text_len:
            win_end = min(pos + MAX_PATTERN_INPUT, text_len)
            last = win_end == text_len
            window = text[pos:win_end]
            accepted: list[tuple[int, int, str]] = []
            defer_from: int | None = None

            def _window_repl(m, _accepted=accepted, _window=window, _last=last):
                nonlocal defer_from
                if not _last and m.start() >= step:
                    return m.group(0)  # overlap tail: next window re-covers it
                if not _last and m.end() == len(_window):
                    # Possibly truncated by the window edge; rescan from here.
                    defer_from = m.start()
                    return m.group(0)
                replacement = repl(m)
                _accepted.append((m.start(), m.end(), replacement))
                return replacement

            subbed = sub_with_timeout(pattern, _window_repl, window)

            def _mapped(offset, _accepted=accepted):
                # Window-local original offset -> offset in the substituted text.
                return offset + sum(len(r) - (e - s) for s, e, r in _accepted if e <= offset)

            emit_local = emit_pos - pos
            if last:
                parts.append(subbed[_mapped(emit_local) :])
                break
            if defer_from is not None:
                if defer_from == 0:
                    return None  # one match spans a whole window: fail closed
                cut = defer_from
                next_pos = pos + defer_from
            else:
                cut = step
                crossing = [e for s, e, _r in accepted if s < step < e]
                if crossing:
                    cut = max(crossing)
                next_pos = pos + step
            if next_pos <= pos:
                return None
            parts.append(subbed[_mapped(emit_local) : _mapped(cut)])
            emit_pos = pos + cut
            pos = next_pos
        return "".join(parts) if parts else text

    def _is_sensitive_key(self, key: str) -> bool:
        """True if dict/env key should have its value fully redacted."""
        if not key:
            return False
        ku = key.upper()
        if ku in self.env_vars_to_redact:
            return True
        if _normalized_field_key(key) in SENSITIVE_FIELD_KEYS:
            return True
        # Common suffix forms (whole suffix, never a substring):
        # db_password, aws_secret_access_key, my_auth_token.
        kn = re.sub(r"[^A-Z0-9]", "", ku)
        if kn.endswith(("TOKEN", "SECRET", "PASSWORD", "APIKEY", "PRIVATEKEY")):
            return True
        return False

    def _is_pii_key(self, key: str) -> bool:
        """True if the field name itself marks its value as PII.

        Word-boundary matched so identifiers such as ``CLASSNAME`` are not
        mistaken for ``SSN``, and camelCase names are split first.
        """
        if not key:
            return False
        camel_split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
        return bool(_PII_KEY_RE.search(camel_split))

    def redact_dict_keys(self, data: Dict[str, Any], sensitive_keys: set[str]) -> Tuple[Dict[str, Any], int]:
        """
        Redact specific dictionary keys by name.
        
        Args:
            data: Dictionary to redact
            sensitive_keys: Set of key names to redact (case-insensitive)
            
        Returns:
            tuple: (redacted_dict, redaction_count)
        """
        if not self.enabled:
            return data, 0
        
        redacted_dict = {}
        redaction_count = 0
        sensitive_keys_lower = {k.lower() for k in sensitive_keys}
        
        for key, value in data.items():
            if key.lower() in sensitive_keys_lower or self._is_sensitive_key(str(key)):
                redacted_dict[key] = self._get_placeholder(key, value)
                redaction_count += 1
            else:
                # Still run pattern redaction on nested values
                nested, c = self.redact(value)
                redacted_dict[key] = nested
                redaction_count += c
        
        return redacted_dict, redaction_count


def create_default_config(config_path: Path) -> None:
    """
    Create default configuration file with redaction patterns.
    
    Args:
        config_path: Path where config should be created
    """
    config_content = """# EPI Configuration
# Redaction patterns for automatic secret removal

[redaction]
# Whether redaction is enabled (true by default)
enabled = true

# Additional custom patterns (regex)
# Example:
# [[redaction.patterns]]
# pattern = "my_secret_[a-zA-Z0-9]{20}"
# description = "My custom secret"
# Prefer the EPI_REDACT_PATTERNS env var (JSON list) so patterns can vary
# per environment; TOML also works and built-ins are never replaced.

# Additional environment variable names to redact
# env_vars = ["MY_SECRET_VAR", "CUSTOM_TOKEN"]

# Allowlist: Strings that should NEVER be redacted (exact match)
# allowlist = ["sk-not-actually-a-key", "my-public-token"]

# Field allowlist: dict field names whose values should NEVER be redacted
# (case-insensitive). Use for IDs/amounts that are not PII, e.g. an
# order_id that contains dashes. This is an explicit trust decision.
# allowlist_fields = ["order_id", "amount_paise", "account_number"]

# Literal secrets: exact values to redact (custom formats no regex covers).
# Prefer the EPI_REDACT_SECRETS env var (JSON list, or a single value) so
# secrets never live in files; TOML list also works:
# literal_secrets = ["my-lab-token-123"]
"""
    
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(config_content)


def get_default_redactor(literal_secrets: List[str] | None = None) -> Redactor:
    """
    Get a redactor with default configuration.
    
    Attempts to load ~/.epi/config.toml if it exists.
    
    Returns:
        Redactor: Configured redactor instance
    """
    from epi_core.paths import config_path as _config_path

    config_path = _config_path()
    
    # Create default config if it doesn't exist
    if not config_path.exists():
        try:
            create_default_config(config_path)
        except Exception:
            pass  # Fail silently, use defaults
    
    return Redactor(
        config_path=config_path if config_path.exists() else None,
        literal_secrets=literal_secrets,
    )


