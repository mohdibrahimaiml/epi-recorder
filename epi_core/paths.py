"""The one place EPI's state directories are resolved.

Precedence (highest first):

- ``EPI_KEYS_DIR`` > ``$EPI_HOME/keys`` > ``~/.epi/keys``
- ``EPI_TRUSTED_KEYS_DIR`` > ``$EPI_HOME/trusted_keys`` > ``~/.epi/trusted_keys``
- ``EPI_HOME`` > ``~/.epi`` for the state directory itself

``EPI_HOME`` is expanded (``~`` and environment variables) here and nowhere
else. Reading these paths never creates directories; writers create them.
"""

from __future__ import annotations

import os
from pathlib import Path


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name)
    if value:
        return Path(os.path.expandvars(value)).expanduser()
    return None


def state_dir() -> Path:
    """$EPI_HOME, else ~/.epi. Does not create the directory."""
    override = _env_path("EPI_HOME")
    return override if override is not None else Path.home() / ".epi"


def legacy_home_state_dir() -> Path:
    """The real ~/.epi regardless of EPI_HOME (legacy-cache cleanup)."""
    return Path.home() / ".epi"


def state_file(name: str) -> Path:
    return state_dir() / name


def keys_dir() -> Path:
    override = _env_path("EPI_KEYS_DIR")
    return override if override is not None else state_dir() / "keys"


def trusted_keys_dir() -> Path:
    override = _env_path("EPI_TRUSTED_KEYS_DIR")
    return override if override is not None else state_dir() / "trusted_keys"


def trusted_approvers_dir() -> Path:
    override = _env_path("EPI_TRUSTED_APPROVERS_DIR")
    return override if override is not None else state_dir() / "trusted_approvers"


def approver_keys_dir() -> Path:
    override = _env_path("EPI_APPROVER_KEYS_DIR")
    return override if override is not None else state_dir() / "approver_keys"


def view_cache_dir() -> Path:
    return state_dir() / "view-cache"


def cloud_config_path() -> Path:
    return state_dir() / "cloud.json"


def seal_ledger_dir() -> Path:
    override = _env_path("EPI_SEAL_LEDGER_DIR")
    return override if override is not None else state_dir() / "seal_ledger"


def storage_outbox_path() -> Path:
    return state_dir() / "storage_outbox.jsonl"


def witness_outbox_path() -> Path:
    return state_dir() / "witness_outbox.jsonl"


def shares_dir() -> Path:
    return state_dir() / "shares"


def recordings_state_dir() -> Path:
    return state_dir() / "recordings"


def trusted_scitt_services_path() -> Path:
    override = _env_path("EPI_TRUSTED_SCITT_SERVICES")
    return override if override is not None else state_dir() / "trusted_scitt_services.json"


def redaction_secret_path() -> Path:
    return state_dir() / ".redaction_secret"


def config_path() -> Path:
    return state_dir() / "config.toml"


def approvals_inbox_dir() -> Path:
    override = _env_path("EPI_APPROVAL_INBOX_DIR")
    return override if override is not None else state_dir() / "approvals" / "inbox"
