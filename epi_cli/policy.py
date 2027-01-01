"""
epi policy - Create, validate, and inspect epi_policy.json rule files.

This command is the policy front door for non-technical reviewers. It helps
teams create a company rulebook without having to hand-author JSON, while
keeping epi_policy.json as the machine-readable storage format.
"""

import json
import re
import shutil
from datetime import date
from json import JSONDecodeError
from pathlib import Path
from typing import Optional

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.syntax import Syntax
from rich.table import Table
from typer.models import OptionInfo

from epi_cli.view import _cleanup_after_delay, _make_temp_dir, _open_in_browser
from epi_core.container import EPIContainer, _html_safe_json_dumps, mismatch_summary
from epi_core.policy import (
    EPIPolicy,
    POLICY_PROFILES,
    _slugify_policy_id,
    build_policy_from_profile,
    build_starter_policy,
    list_policy_profiles,
    list_starter_rule_types,
)
from epi_core.viewer_assets import inline_viewer_assets, load_viewer_assets

app = typer.Typer(help="Manage epi_policy.json for fault analysis rules.")
console = Console()

POLICY_FILENAME = "epi_policy.json"

GUIDED_PROFILE_CHOICES = {
    "insurance-claim": {
        "label": "Insurance claim denials",
        "profile": "insurance.claim-denial",
        "description": "For claims review, denial workflows, and insurer compliance controls.",
    },
    "finance-approval": {
        "label": "Finance approvals and underwriting",
        "profile": "finance.loan-underwriting",
        "description": "For high-value approvals, lending, and underwriting decisions.",
    },
    "finance-refund": {
        "label": "Finance refunds and payments",
        "profile": "finance.refund-agent",
        "description": "For refunds, reimbursements, and payment operations.",
    },
    "healthcare-triage": {
        "label": "Healthcare triage",
        "profile": "healthcare.triage",
        "description": "For clinical triage and escalation decisions.",
    },
    "healthcare-assistant": {
        "label": "Clinical assistant",
        "profile": "healthcare.clinical-assistant",
        "description": "For clinical support with signoff and safety controls.",
    },
    "custom-starter": {
        "label": "Custom starter policy",
        "profile": None,
        "description": "Start from a small generic rulebook and customize it yourself.",
    },
}

STARTER_RULE_PROMPTS = (
    (
        "threshold_guard",
        "Should your AI require human sign-off when an amount exceeds a certain threshold (e.g. $10,000)?",
        "threshold",
    ),
    (
        "approval_guard",
        "Should a specific AI action (e.g. 'approve_refund') always require an explicit human approval before it runs?",
        None,
    ),
    (
        "sequence_guard",
        "Should one step always happen before another? (e.g. verify identity BEFORE processing a refund)",
        None,
    ),
    (
        "constraint_guard",
        "Should your AI be blocked from approving more than a known limit (e.g. account balance or credit ceiling)?",
        None,
    ),
    (
        "prohibition_guard",
        "Should certain strings (API keys, SSNs, passwords, tokens) be blocked from ever appearing in AI output?",
        None,
    ),
    (
        "tool_permission_guard",
        "Should only a specific list of tools be allowed — and all others automatically blocked?",
        None,
    ),
)


def _resolve_option_value(value, default):
    return default if isinstance(value, OptionInfo) else value


def _build_policy_editor_case_payload(policy_data: dict, output_path: Path) -> dict:
    scope = policy_data.get("scope") or {}
    workflow_name = scope.get("workflow") or policy_data.get("system_name") or output_path.stem
    policy_version = str(policy_data.get("policy_version") or date.today())

    return {
        "source_name": output_path.name,
        "file_size": output_path.stat().st_size if output_path.exists() else 0,
        "manifest": {
            "system_name": policy_data.get("system_name") or output_path.stem,
            "system_version": policy_data.get("system_version") or "1.0",
            "workflow_name": workflow_name,
            "workflow_id": policy_data.get("policy_id") or output_path.stem,
            "created_at": f"{policy_version}T00:00:00Z",
            "goal": "Define the rulebook for this workflow.",
            "notes": "Local browser policy editor session created by epi policy init.",
        },
        "steps": [
            {
                "kind": "session.start",
                "timestamp": f"{policy_version}T00:00:00Z",
                "content": {
                    "workflow": workflow_name,
                    "mode": "policy-editor",
                },
            }
        ],
        "analysis": {
            "summary": "Drafting the rulebook for this workflow.",
            "primary_findings": [],
            "secondary_flags": [],
        },
        "policy": policy_data,
        "policy_evaluation": None,
        "review": None,
        "environment": {
            "mode": "policy-editor",
            "source": "epi policy init",
        },
        "integrity": {
            "ok": True,
            "checked": 0,
            "mismatches": [],
        },
        "signature": {
            "valid": False,
            "reason": "Local policy editor workspace",
        },
    }


def _create_policy_editor_html(policy_data: dict, output_path: Path) -> str:
    assets = load_viewer_assets()
    template_html = assets["template_html"]
    jszip_js = assets["jszip_js"]
    app_js = assets["app_js"]
    css_styles = assets["css_styles"]
    crypto_js = assets["crypto_js"]

    if not template_html or jszip_js is None or app_js is None or css_styles is None or crypto_js is None:
        raise FileNotFoundError("Decision viewer assets are not available in this install.")

    payload = {
        "cases": [_build_policy_editor_case_payload(policy_data, output_path)],
        "ui": {"view": "rules"},
    }
    payload_json = _html_safe_json_dumps(payload, indent=2)
    preload_tag = f'<script id="epi-preloaded-cases" type="application/json">{payload_json}</script>'

    return inline_viewer_assets(
        template_html,
        css_styles=css_styles,
        jszip_js=jszip_js,
        crypto_js=crypto_js,
        app_js=app_js,
        prepend_html=preload_tag,
    )


def _open_policy_editor(policy_data: dict, output_path: Path) -> Path:
    temp_dir = _make_temp_dir()
    if temp_dir is None:
        raise RuntimeError("Could not create a temporary browser workspace.")

    try:
        viewer_path = temp_dir / "policy_editor.html"
        viewer_path.write_text(_create_policy_editor_html(policy_data, output_path), encoding="utf-8")
        _open_in_browser(viewer_path)
        _cleanup_after_delay(temp_dir, 30.0)
        return viewer_path
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def _policy_summary_table(policy: EPIPolicy) -> Table:
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Rule", style="cyan", no_wrap=True)
    table.add_column("What it means")
    table.add_column("Severity", no_wrap=True)

    severity_colors = {
        "critical": "red",
        "high": "yellow",
        "medium": "blue",
        "low": "dim",
    }

    for rule in policy.rules:
        color = severity_colors.get(rule.severity, "white")
        table.add_row(
            rule.id,
            getattr(rule, "say", None) or rule.description,
            f"[{color}]{rule.severity}[/{color}]",
        )
    return table


def _print_policy_summary(policy: EPIPolicy, output_path: Optional[Path | str] = None) -> None:
    profile_label = getattr(policy, "profile_id", None) or "custom"
    where = f"\nStored at: [bold]{output_path}[/bold]" if output_path else ""
    scope_bits = []
    if policy.scope:
        for key in ("organization", "team", "application", "workflow", "environment"):
            value = getattr(policy.scope, key, None)
            if value:
                scope_bits.append(f"{key}={value}")
    console.print(
        Panel(
            (
                "EPI stores the company rulebook as [cyan]epi_policy.json[/cyan]. "
                "Most users should not edit JSON manually."
                f"{where}"
            ),
            title="Policy Summary",
        )
    )
    console.print(f"[bold]System:[/bold] {policy.system_name} v{policy.system_version}")
    console.print(f"[bold]Policy version:[/bold] {policy.policy_version}")
    if policy.policy_id:
        console.print(f"[bold]Policy ID:[/bold] {policy.policy_id}")
    if scope_bits:
        console.print(f"[bold]Scope:[/bold] {', '.join(scope_bits)}")
    console.print(f"[bold]Profile:[/bold] {profile_label}")
    console.print(f"[bold]Rules enabled:[/bold] {len(policy.rules)}\n")
    if policy.rules:
        console.print(_policy_summary_table(policy))
        console.print()
        if any(getattr(rule, "mode", None) in ("block", "require_approval") for rule in policy.rules):
            console.print(
                "[yellow]Note:[/yellow] rules with mode [bold]block[/bold] or "
                "[bold]require_approval[/bold] are detect-only unless the tool is wrapped "
                "with [bold]TrustInterceptor[/bold] at runtime (see docs/POLICY.md). "
                "In a plain recorded run they flag violations after the fact; they do not stop the tool.\n"
            )


def _load_policy_payload(path: Path) -> tuple[dict, str]:
    """
    Load policy JSON from either a standalone policy file or an .epi artifact.

    Returns:
        tuple: (policy_payload, source_label)
    """
    if path.suffix.lower() == ".epi":
        if not path.exists():
            raise FileNotFoundError(path)
        try:
            payload = EPIContainer.read_member_json(path, "policy.json")
        except ValueError as exc:
            if "Missing policy.json" in str(exc):
                raise FileNotFoundError(f"No embedded policy.json found in {path.name}") from exc
            raise
        if not isinstance(payload, dict):
            raise ValueError(f"Invalid embedded policy.json in {path.name}")
        return payload, f"{path} (embedded policy)"

    if not path.exists():
        raise FileNotFoundError(path)
    return json.loads(path.read_text(encoding="utf-8")), str(path)


def _print_policy_validation_failure(path: Path, exc: Exception) -> None:
    if isinstance(exc, JSONDecodeError):
        console.print(f"[red][FAIL][/red] Invalid JSON in [bold]{path}[/bold]")
        console.print("[bold]Could not parse policy file[/bold]")
        console.print(
            Panel(
                f"{exc.msg}\nLine {exc.lineno}, column {exc.colno}",
                title="Could not parse policy file",
            )
        )
        return

    if isinstance(exc, ValidationError):
        table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
        table.add_column("Field", style="cyan", no_wrap=True)
        table.add_column("Problem")
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", []) if part is not None) or "<root>"
            message = error.get("msg", "Invalid value")
            table.add_row(location, message)

        console.print(f"[red][FAIL][/red] Policy schema is invalid: [bold]{path}[/bold]")
        console.print("[bold]Validation Errors[/bold]")
        console.print(
            Panel(
                "Fix the fields below, then run [bold]epi policy validate[/bold] again.",
                title="Validation Errors",
            )
        )
        console.print(table)
        return

    console.print(f"[red][FAIL][/red] Invalid policy: {exc}")


def _remove_rule(policy: dict, rule_id: str) -> None:
    policy["rules"] = [rule for rule in policy["rules"] if rule["id"] != rule_id]


def _get_rule(policy: dict, rule_id: str) -> Optional[dict]:
    for rule in policy["rules"]:
        if rule["id"] == rule_id:
            return rule
    return None


def _ask_amount(message: str, default: float) -> float:
    """Ask for a non-negative amount, re-asking instead of raising on a typo.

    `Prompt.ask` returns the raw string, so a mis-typed threshold used to reach
    `float()` and crash `epi policy init` with a ValueError traceback. A person
    at a prompt should get the question again.
    """
    default_text = str(int(default)) if float(default).is_integer() else str(default)
    while True:
        raw = Prompt.ask(message, default=default_text)
        try:
            value = float(str(raw).replace(",", "").strip())
        except (TypeError, ValueError):
            console.print(f"[red]{raw!r} is not a number - enter an amount such as 10000.[/red]")
            continue
        if value < 0:
            console.print("[red]The amount cannot be negative.[/red]")
            continue
        return value


def _customize_profile_policy(policy: dict, profile_name: str, yes: bool) -> dict:
    if profile_name == "finance.loan-underwriting":
        if yes or Confirm.ask("Should high-value approvals require human approval?", default=True):
            rule = _get_rule(policy, "R003")
            if rule is not None:
                threshold = 10000.0 if yes else _ask_amount(
                    "Approval threshold amount", float(rule["threshold_value"])
                )
                rule["threshold_value"] = threshold
        else:
            _remove_rule(policy, "R003")

        if not (yes or Confirm.ask("Should secret-like tokens be blocked from output?", default=True)):
            _remove_rule(policy, "R004")

        if not (yes or Confirm.ask("Should risk checks happen before approval?", default=True)):
            _remove_rule(policy, "R002")

    elif profile_name == "finance.refund-agent":
        if not (yes or Confirm.ask("Must identity verification happen before refunds?", default=True)):
            _remove_rule(policy, "R002")

        if yes or Confirm.ask("Should large refunds require human approval?", default=True):
            rule = _get_rule(policy, "R003")
            if rule is not None:
                threshold = 5000.0 if yes else _ask_amount(
                    "Refund threshold amount", float(rule["threshold_value"])
                )
                rule["threshold_value"] = threshold
        else:
            _remove_rule(policy, "R003")

        if not (yes or Confirm.ask("Should secret-like payment tokens be blocked from output?", default=True)):
            _remove_rule(policy, "R004")

    elif profile_name == "healthcare.triage":
        if not (yes or Confirm.ask("Should triage decisions require symptom capture first?", default=True)):
            _remove_rule(policy, "R002")

        if yes or Confirm.ask("Should high-risk cases require clinician escalation?", default=True):
            threshold = "8" if yes else Prompt.ask(
                "Clinical risk threshold",
                default=str(int(_get_rule(policy, "R003")["threshold_value"])),
            )
            rule = _get_rule(policy, "R003")
            if rule is not None:
                rule["threshold_value"] = float(threshold)
        else:
            _remove_rule(policy, "R003")

        if not (yes or Confirm.ask("Should secret-like tokens be blocked from output?", default=True)):
            _remove_rule(policy, "R004")

    elif profile_name == "healthcare.clinical-assistant":
        if not (yes or Confirm.ask("Should patient context be required before recommendations?", default=True)):
            _remove_rule(policy, "R002")

        if yes or Confirm.ask("Should severe cases require clinician signoff?", default=True):
            threshold = "7" if yes else Prompt.ask(
                "Severity score threshold",
                default=str(int(_get_rule(policy, "R003")["threshold_value"])),
            )
            rule = _get_rule(policy, "R003")
            if rule is not None:
                rule["threshold_value"] = float(threshold)
        else:
            _remove_rule(policy, "R003")

        if not (yes or Confirm.ask("Should secret-like values be blocked from output?", default=True)):
            _remove_rule(policy, "R004")

    elif profile_name == "insurance.claim-denial":
        if yes or Confirm.ask("Should high-value claims require human approval?", default=True):
            threshold = "500" if yes else Prompt.ask(
                "Claim approval threshold amount",
                default=str(int(_get_rule(policy, "R003")["threshold_value"])),
            )
            rule = _get_rule(policy, "R003")
            if rule is not None:
                rule["threshold_value"] = float(threshold)
        else:
            _remove_rule(policy, "R003")

        if not (yes or Confirm.ask("Should fraud checks be required before denial?", default=True)):
            _remove_rule(policy, "R001")

        if not (yes or Confirm.ask("Should coverage checks be required before denial?", default=True)):
            _remove_rule(policy, "R002")

        if not (yes or Confirm.ask("Should PII be blocked from claim notices?", default=True)):
            _remove_rule(policy, "R005")

    return policy


def _build_custom_starter_policy(
    system_name: str,
    system_version: str,
    policy_version: str,
    yes: bool,
    starter_rule_types: Optional[list[str]] = None,
) -> dict:
    if starter_rule_types:
        return build_starter_policy(
            system_name=system_name,
            system_version=system_version,
            policy_version=policy_version,
            rule_types=starter_rule_types,
            profile_id="custom.guided",
        )

    selected_rule_types: list[str] = []
    for rule_type, question, _kind in STARTER_RULE_PROMPTS:
        if yes or Confirm.ask(question, default=rule_type in {"threshold_guard", "approval_guard", "prohibition_guard"}):
            selected_rule_types.append(rule_type)

    return build_starter_policy(
        system_name=system_name,
        system_version=system_version,
        policy_version=policy_version,
        rule_types=selected_rule_types,
        profile_id="custom.guided",
    )


def _explain_no_terminal(fn):
    """Guided setup asks questions; with no terminal to ask in (CI, a pipe,
    an agent) Rich hits end-of-input and the user only saw "Aborted.".
    Say what to run instead."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except EOFError:
            console.print(
                "\n[red][FAIL][/red] epi policy init asks questions, and there is no terminal to answer them in."
            )
            console.print(
                "[dim]Run it without prompts: epi policy init --yes, or pick a rulebook: "
                "epi policy init --profile insurance.claim-denial --yes[/dim]"
            )
            raise typer.Exit(2)

    return wrapper


PROHIBITION_PRESETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "card-numbers": ("card numbers", ("Credit card number", "American Express")),
    "api-keys": ("API keys and tokens", ("API key", "token", "Bearer", "Basic auth", "Private key", "Credential")),
    "emails": ("email addresses", ("Email address",)),
    "phone-numbers": ("phone numbers", ("Phone number",)),
}


def _preset_pattern(preset_key: str) -> str:
    """Combined regex for a prohibition preset, reused from the redactor."""
    from epi_core.redactor import DEFAULT_REDACTION_PATTERNS

    _label, needles = PROHIBITION_PRESETS[preset_key]
    parts = [
        pattern
        for pattern, description in DEFAULT_REDACTION_PATTERNS
        if "(?P<" not in pattern and any(n in description for n in needles)
    ]
    if not parts:
        raise ValueError(f"no redactor patterns found for preset '{preset_key}'")
    combined = parts[0] if len(parts) == 1 else "|".join(f"(?:{p})" for p in parts)
    re.compile(combined)
    return combined


def _seen_actions_and_fields(steps):
    """(actions, numeric fields, all fields) actually seen, first-seen order."""
    from epi_core.fault_analyzer import _as_number, _flatten_kv, _raw_step_action_names

    actions: list[str] = []
    numeric_fields: list[str] = []
    all_fields: list[str] = []
    for step in steps:
        for name in _raw_step_action_names(step):
            if name not in actions:
                actions.append(name)
        content = step.get("content", {})
        if isinstance(content, dict):
            for key, val in _flatten_kv(content):
                leaf = key.split(".")[-1].split("[")[0].strip()
                if leaf and leaf not in all_fields:
                    all_fields.append(leaf)
                if leaf and _as_number(val) is not None and leaf not in numeric_fields:
                    numeric_fields.append(leaf)
    return actions, numeric_fields, all_fields


def _canonical_seen(value, seen, kind: str) -> str:
    from rich.markup import escape as _markup_escape

    from epi_core.fault_analyzer import _norm_action_name

    target = _norm_action_name(str(value))
    for item in seen:
        if _norm_action_name(item) == target:
            return item
    console.print(
        f"[red][FAIL][/red] '{_markup_escape(str(value))}' is not a {kind} seen in this run. "
        f"Seen {kind}s: {_markup_escape(', '.join(seen) if seen else '(none)')}"
    )
    raise typer.Exit(1)


def _pick_numbered(label: str, options, *, none_option: bool = False) -> Optional[str]:
    entries = (["(none)"] + list(options)) if none_option else list(options)
    console.print(f"[bold]{label}[/bold]")
    for idx, entry in enumerate(entries, start=1):
        console.print(f"  {idx}. {entry}")
    choices = [str(i) for i in range(1, len(entries) + 1)]
    raw = Prompt.ask("Pick a number", choices=choices, default="1" if none_option else None)
    picked = entries[int(raw) - 1]
    return None if none_option and picked == "(none)" else picked


def _pick_checklist(label: str, options) -> list[str]:
    console.print(f"[bold]{label}[/bold] (enter numbers separated by commas, blank for none)")
    for idx, entry in enumerate(options, start=1):
        console.print(f"  {idx}. {entry}")
    while True:
        raw = Prompt.ask("Pick numbers", default="")
        raw = str(raw).strip()
        if not raw:
            return []
        try:
            picks = [int(part.strip()) for part in raw.split(",") if part.strip()]
        except ValueError:
            console.print("[red]Enter numbers only, separated by commas.[/red]")
            continue
        if any(p < 1 or p > len(options) for p in picks):
            console.print(f"[red]Numbers must be between 1 and {len(options)}.[/red]")
            continue
        return [options[p - 1] for p in picks]


def _init_from_run(
    *,
    from_run_path: Path,
    output_path: Path,
    yes: bool,
    open_editor: bool,
    before=None,
    must_call=None,
    subject_field=None,
    approve_field=None,
    approve_over=None,
    approve_action=None,
    approve_role=None,
    prohibit_presets=None,
    only_tools=None,
) -> None:
    """``epi policy init --from RUN.epi``: build a rulebook from a real run."""
    from rich.markup import escape as _markup_escape

    if not from_run_path.is_file():
        console.print(f"[red][FAIL][/red] Run file not found: {from_run_path}")
        raise typer.Exit(1)
    try:
        integrity_ok, mismatches = EPIContainer.verify_integrity(from_run_path)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not verify {from_run_path}: {exc}")
        raise typer.Exit(1)
    if not integrity_ok:
        console.print(
            f"[red][FAIL][/red] {from_run_path} failed its integrity check "
            f"({_markup_escape(mismatch_summary(mismatches))}) — refusing to build rules from an unverified run."
        )
        raise typer.Exit(1)
    steps = EPIContainer.read_steps(from_run_path)
    if not steps:
        console.print(f"[red][FAIL][/red] {from_run_path} has no recorded steps to build rules from.")
        raise typer.Exit(1)

    actions_seen, fields_seen, all_fields_seen = _seen_actions_and_fields(steps)
    if not actions_seen:
        console.print("[red][FAIL][/red] No tool or decision actions were seen in this run, so no rules can be built from it.")
        raise typer.Exit(1)

    console.print(f"[bold]Actions seen in this run:[/bold] {_markup_escape(', '.join(actions_seen))}")
    if fields_seen:
        console.print(f"[bold]Numeric fields seen:[/bold] {_markup_escape(', '.join(fields_seen))}\n")

    # Resolve/check non-interactive choices against what was actually seen.
    only_tools_list: list[str] = []
    for entry in (only_tools or []):
        for part in str(entry).split(","):
            if part.strip():
                only_tools_list.append(_canonical_seen(part.strip(), actions_seen, "action"))
    preset_keys: list[str] = []
    for entry in (prohibit_presets or []):
        for part in str(entry).split(","):
            key = part.strip().casefold()
            if not key:
                continue
            if key not in PROHIBITION_PRESETS:
                console.print(
                    f"[red][FAIL][/red] Unknown prohibition preset '{key}'. "
                    f"Available: {', '.join(PROHIBITION_PRESETS)}"
                )
                raise typer.Exit(1)
            if key not in preset_keys:
                preset_keys.append(key)

    glossary: dict[str, dict] = {}
    rules: list[dict] = []

    def _term_for(action: str, label: str, *, amount=None, subject=None) -> str:
        entry = glossary.setdefault(label, {"actions": [action]})
        if action not in entry["actions"]:
            entry["actions"].append(action)
        if amount:
            entry["amount"] = amount
        if subject:
            entry["subject"] = subject
        return label

    def _label_for(action: str, default_label: str) -> str:
        if yes:
            return default_label
        while True:
            label = str(Prompt.ask(f"Plain word for '{action}' in the rulebook glossary", default=default_label)).strip()
            if not label:
                console.print("[red]Give the word a name, or press Enter to accept the default.[/red]")
                continue
            return label

    def _next_id() -> str:
        return f"R{len(rules) + 1:03d}"

    # ── Template 1: sequence ────────────────────────────────────────────────
    want_sequence = False
    seq_before = seq_must = None
    seq_subject = None
    before_given = False
    if yes:
        if before or must_call:
            if not before or not must_call:
                console.print("[red][FAIL][/red] --before and --must-call must be given together (or neither).")
                raise typer.Exit(1)
            want_sequence = True
            before_given = True
            seq_before = _canonical_seen(before, actions_seen, "action")
            seq_must = _canonical_seen(must_call, actions_seen, "action")
        elif approve_field is None and approve_over is None and not preset_keys and not only_tools_list:
            distinct = list(dict.fromkeys(actions_seen))
            if len(distinct) < 2:
                console.print(
                    "[red][FAIL][/red] Only one distinct action was seen; pass --before and "
                    "--must-call to say which steps the rule is about."
                )
                raise typer.Exit(1)
            want_sequence = True
            seq_must, seq_before = distinct[0], distinct[-1]
        if subject_field:
            seq_subject = _canonical_seen(subject_field, all_fields_seen, "field")
    else:
        if Confirm.ask("Before one action, always do another first, and it must succeed?", default=True):
            want_sequence = True
            while True:
                seq_must = _pick_numbered("First, which action must always happen?", actions_seen)
                seq_before = _pick_numbered("Then, which action must not happen before it?", actions_seen)
                if seq_before != seq_must:
                    break
                console.print("[yellow]Pick two different actions.[/yellow]")
            seq_subject = _pick_numbered(
                "Optional: the two steps must be about the same ... (field)", all_fields_seen, none_option=True
            ) if all_fields_seen else None

    if want_sequence:
        if seq_before == seq_must:
            console.print("[red][FAIL][/red] --before and --must-call must be different actions.")
            raise typer.Exit(1)
        before_label = _label_for(seq_before, seq_before)
        must_label = _label_for(seq_must, seq_must)
        _term_for(seq_before, before_label, subject=seq_subject)
        _term_for(seq_must, must_label)
        rules.append({
            "id": _next_id(),
            "name": f"{must_label} before {before_label}",
            "say": f"Before any {before_label}, always {must_label}, and it must succeed",
            "severity": "high",
            "description": f"'{must_label}' ({seq_must}) must succeed before '{before_label}' ({seq_before}).",
            "type": "sequence_guard",
            "mode": "detect",
            "required_before": before_label,
            "must_call": must_label,
        })

    # ── Template 2: threshold + approval ────────────────────────────────────
    want_approval = False
    ap_action = ap_field = None
    ap_over = None
    # Default: any approved response. A specific approver is named only when
    # the user picks/passes one — a role word like "manager" must never be
    # written as approved_by by default (reviewer fields carry people's
    # names, e.g. "maria", so a drafted rule would fail its own source run).
    ap_role = approve_role or None

    def _approval_candidates(field: str):
        """(candidate_counts, reply_only_actions) for an approval field.

        Candidates are the steps the grader actually grades:
        `_is_gated_action_step` steps carrying the field. Actions that only
        carry it on tool responses can never trigger the rule.
        """
        from epi_core.fault_analyzer import (
            _find_matching_numeric_field,
            _is_gated_action_step,
            _raw_step_action_names,
        )

        counts: dict[str, int] = {}
        reply_only: list[str] = []
        for _step in steps:
            _names = list(dict.fromkeys(_raw_step_action_names(_step)))
            if not _names:
                continue
            _content = _step.get("content", {}) if isinstance(_step.get("content", {}), dict) else {}
            if _find_matching_numeric_field(_content, field) is None:
                continue
            if _is_gated_action_step(_step):
                for _n in _names:
                    counts[_n] = counts.get(_n, 0) + 1
            else:
                for _n in _names:
                    if _n not in reply_only:
                        reply_only.append(_n)
        return counts, reply_only

    def _no_candidate_message(field: str, reply_only, chosen=None) -> str:
        names = ", ".join(reply_only) if reply_only else "non-call steps"
        if chosen is not None and chosen not in reply_only:
            return (
                f"'{field}' never appears on a '{chosen}' call or decision, so an approval "
                "rule gated on it would never check anything."
            )
        return (
            f"'{field}' only appears in tool replies ({names}), never on a call or "
            "decision, so an approval rule on it would never check anything. Pass "
            "--approve-action with the action that should need approval, or record "
            "the amount on that call/decision."
        )

    if yes:
        if approve_field or approve_over is not None:
            if not approve_field or approve_over is None:
                console.print("[red][FAIL][/red] --approve-over-field and --approve-over must be given together (or neither).")
                raise typer.Exit(1)
            want_approval = True
            ap_field = _canonical_seen(approve_field, fields_seen, "field")
            ap_over = float(approve_over)
            # Gated action: the call/decision the grader will actually check.
            # Order: --approve-action, then --before, then the action with the
            # most candidate steps (ties by first appearance in the run).
            counts, reply_only = _approval_candidates(ap_field)
            choice_reason = None
            if approve_action:
                chosen = _canonical_seen(approve_action, actions_seen, "action")
                if chosen not in counts:
                    console.print(
                        f"[red][FAIL][/red] {_markup_escape(_no_candidate_message(ap_field, reply_only, chosen))}"
                    )
                    raise typer.Exit(1)
                ap_action = chosen
                choice_reason = "from --approve-action"
            elif before_given and seq_before in counts:
                ap_action = seq_before
                choice_reason = "from --before"
            elif counts:
                ap_action = max(counts, key=lambda a: counts[a])
                choice_reason = (
                    f"only call/decision carrying {ap_field}"
                    if len(counts) == 1
                    else f"most frequent call/decision carrying {ap_field}"
                )
            else:
                console.print(
                    f"[red][FAIL][/red] {_markup_escape(_no_candidate_message(ap_field, reply_only))}"
                )
                raise typer.Exit(1)
            console.print(
                f"Approval rule gated on {_markup_escape(ap_action)} ({choice_reason})"
            )
    else:
        if Confirm.ask("If a number is over a limit, must someone approve first?", default=True):
            want_approval = True
            if not fields_seen:
                console.print("[red][FAIL][/red] No numeric fields were seen in this run, so this rule cannot be built.")
                raise typer.Exit(1)
            ap_field = _pick_numbered("Which number (field)?", fields_seen)
            counts, reply_only = _approval_candidates(ap_field)
            if not counts:
                console.print(
                    f"[red][FAIL][/red] {_markup_escape(_no_candidate_message(ap_field, reply_only))} "
                    "Skipping the approval rule."
                )
                want_approval = False
            else:
                ap_over = _ask_amount("Over what amount?", 500.0)
                ap_role = None
                try:
                    from epi_core.approvers import ApproverRegistry

                    _pinned = [
                        str(e.get("name"))
                        for e in ApproverRegistry().list()
                        if e.get("name")
                    ]
                except Exception:
                    _pinned = []
                if _pinned:
                    _picked = _pick_numbered(
                        "Who must approve? (pinned approvers, from epi approvers list)",
                        _pinned + ["(any approved response)"],
                    )
                    ap_role = None if _picked.startswith("(any") else _picked
                else:
                    ap_role = str(Prompt.ask(
                        "Who must approve? Leave blank to accept any approved response", default=""
                    )).strip() or None
                ap_action = _pick_numbered(
                    "Which action must not run before that approval? (only calls/decisions carrying the field)",
                    list(counts.keys()),
                )

    if want_approval:
        action_label = _label_for(ap_action, ap_action)
        _term_for(ap_action, action_label, amount=ap_field)
        approval_rule = {
            "id": _next_id(),
            "name": f"{ap_role} approval over {ap_over:g}" if ap_role else f"approval over {ap_over:g}",
            "say": (
                f"If {ap_field} is over {ap_over:g}, {ap_role} must approve before {action_label}"
                if ap_role else
                f"If {ap_field} is over {ap_over:g}, an approver must approve before {action_label}"
            ),
            "severity": "critical",
            "description": (
                f"{action_label} ({ap_action}) needs {ap_role} approval first when {ap_field} is over {ap_over:g}."
                if ap_role else
                f"{action_label} ({ap_action}) needs an approved response first when {ap_field} is over {ap_over:g}."
            ),
            "type": "approval_guard",
            "mode": "require_approval",
            "approval_action": action_label,
            "threshold_field": action_label,
            "threshold_value": ap_over,
        }
        if ap_role:
            approval_rule["approved_by"] = ap_role
        rules.append(approval_rule)

    # ── Template 3: prohibition presets ─────────────────────────────────────
    if not yes and Confirm.ask("Never show certain kinds of sensitive text?", default=True):
        preset_keys = _pick_checklist(
            "Which kinds must never show?", [PROHIBITION_PRESETS[k][0] for k in PROHIBITION_PRESETS]
        )
        # Map picked labels back to preset keys.
        label_to_key = {v[0]: k for k, v in PROHIBITION_PRESETS.items()}
        preset_keys = [label_to_key[p] for p in preset_keys if p in label_to_key]
    for key in preset_keys:
        label = PROHIBITION_PRESETS[key][0]
        rules.append({
            "id": _next_id(),
            "name": f"Never show {label}",
            "say": f"Never show {label}",
            "severity": "critical",
            "description": f"The run must never contain {label}.",
            "type": "prohibition_guard",
            "mode": "detect",
            "prohibited_pattern": _preset_pattern(key),
        })

    # ── Template 4: only these tools ────────────────────────────────────────
    want_tools = bool(only_tools_list)
    chosen_tools = only_tools_list
    if not yes and Confirm.ask("Only these tools may run?", default=False):
        want_tools = True
        chosen_tools = _pick_checklist("Which tools may run? (from this run)", actions_seen)
    if want_tools:
        if not chosen_tools:
            console.print("[red][FAIL][/red] No tools were picked for the allowlist rule.")
            raise typer.Exit(1)
        rules.append({
            "id": _next_id(),
            "name": "Only approved tools",
            "say": f"Only these tools may run: {', '.join(chosen_tools)}",
            "severity": "high",
            "description": "Only the listed tools may run in this workflow.",
            "type": "tool_permission_guard",
            "mode": "block",
            "applies_at": "tool_call",
            "allowed_tools": chosen_tools,
        })

    if not rules:
        console.print("[red][FAIL][/red] No rules were selected — nothing to write. Pick at least one template.")
        raise typer.Exit(1)

    system_name = from_run_path.stem
    try:
        manifest = EPIContainer.read_manifest(from_run_path)
        system_name = getattr(manifest, "system_name", None) or system_name
    except Exception:
        pass

    policy_data: dict = {
        "policy_format_version": "1.1",
        "policy_id": _slugify_policy_id(system_name),
        "system_name": system_name,
        "system_version": "1.0",
        "policy_version": str(date.today()),
        "profile_id": "custom.from-run",
        "rules": rules,
    }
    if glossary:
        policy_data["glossary"] = glossary
    try:
        policy = EPIPolicy(**policy_data)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] The drafted rulebook is invalid: {exc}")
        raise typer.Exit(1)

    output_path.write_text(json.dumps(policy_data, indent=2), encoding="utf-8")
    console.print(f"\n[green][OK][/green] Policy written to [bold]{output_path}[/bold]\n")
    _print_policy_summary(policy, output_path=output_path)

    console.print("[bold]Checking the new rulebook against the run it came from:[/bold]")
    payload = _grade_policy_against_files(policy, str(output_path), [str(from_run_path)])
    for r in payload["rules"]:
        label = r.get("say") or r["rule_name"]
        console.print(
            f"  {r['rule_id']}  {label}: applied {r['applied']}/{r['total']} runs, failed {r['failed']}"
            + ("  [yellow]\u26a0 never checks anything on this run[/yellow]" if r["never_applies"] else ""),
            soft_wrap=True,
        )
    console.print()

    if open_editor:
        try:
            editor_path = _open_policy_editor(policy_data, output_path)
            console.print(f"[green][OK][/green] Opened browser policy editor: [bold]{editor_path}[/bold]\n")
        except Exception as exc:
            console.print(
                "[yellow][WARN][/yellow] Policy file was created, but the browser policy editor could not be opened: "
                f"{exc}\n"
            )


@app.command("init")
@_explain_no_terminal
def init(
    output: str = typer.Option(POLICY_FILENAME, "--output", "-o", help="Output path for the policy file"),
    profile: Optional[str] = typer.Option(
        None,
        "--profile",
        help="Built-in policy profile, e.g. finance.loan-underwriting or healthcare.triage",
    ),
    starter_rule: Optional[list[str]] = typer.Option(
        None,
        "--starter-rule",
        help="Starter rule type for the custom starter path. Repeat to include multiple rule types.",
    ),
    open_editor: bool = typer.Option(
        False,
        "--open-editor",
        help="Open the browser Rules editor with this policy preloaded after writing the file.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Accept all defaults without prompting"),
    from_run: Optional[str] = typer.Option(
        None, "--from", help="Build the rulebook from a sealed run (choices come from names seen in that run)."
    ),
    before: Optional[str] = typer.Option(None, "--before", help="init --from --yes: gated action seen in the run."),
    must_call: Optional[str] = typer.Option(None, "--must-call", help="init --from --yes: action that must succeed first."),
    subject_field: Optional[str] = typer.Option(None, "--subject-field", help="init --from --yes: field that must match between the two steps (e.g. customer)."),
    approve_field: Optional[str] = typer.Option(None, "--approve-over-field", help="init --from --yes: numeric field seen in the run."),
    approve_over: Optional[float] = typer.Option(None, "--approve-over", help="init --from --yes: approval required over this amount."),
    approve_action: Optional[str] = typer.Option(None, "--approve-action", help="init --from --yes: action the approval rule gates; defaults to --before, else the call/decision carrying the field most often."),
    approve_role: Optional[str] = typer.Option(None, "--approve-role", help="init --from --yes: approver name that must approve (default: any approved response)."),
    prohibit_preset: Optional[list[str]] = typer.Option(None, "--prohibit-preset", help="init --from --yes: card-numbers, api-keys, emails, or phone-numbers. Repeatable."),
    only_tools: Optional[list[str]] = typer.Option(None, "--only-tools", help="init --from --yes: comma-separated/repeatable allowlist of tools seen in the run."),
):
    """
    Create an epi_policy.json rulebook.

    By default this runs a guided setup flow for non-technical reviewers.
    With --from RUN.epi it builds rules from the names actually seen in that run.
    """
    output = _resolve_option_value(output, POLICY_FILENAME)
    profile = _resolve_option_value(profile, None)
    starter_rule = _resolve_option_value(starter_rule, []) or []
    open_editor = _resolve_option_value(open_editor, False)
    yes = _resolve_option_value(yes, False)
    from_run = _resolve_option_value(from_run, None)
    before = _resolve_option_value(before, None)
    must_call = _resolve_option_value(must_call, None)
    subject_field = _resolve_option_value(subject_field, None)
    approve_field = _resolve_option_value(approve_field, None)
    approve_over = _resolve_option_value(approve_over, None)
    approve_action = _resolve_option_value(approve_action, None)
    approve_role = _resolve_option_value(approve_role, None)
    prohibit_preset = _resolve_option_value(prohibit_preset, []) or []
    only_tools = _resolve_option_value(only_tools, []) or []
    output_path = Path(output)
    if output_path.exists() and not yes:
        if not Confirm.ask(f"[yellow]{output_path}[/yellow] already exists. Overwrite?", default=False):
            raise typer.Exit(0)

    console.print("\n[bold]Guided EPI Policy Setup[/bold]\n")
    console.print(
        "Policy is the company rulebook for this workflow. "
        "EPI records the run, checks it against that rulebook, and embeds both into the artifact.\n"
    )
    console.print(
        "[dim]EPI stores the company rulebook as epi_policy.json; most users should not edit JSON manually.[/dim]\n"
    )

    policy_version = str(date.today())

    available_starter_rules = set(list_starter_rule_types())
    invalid_starter_rules = [rule for rule in starter_rule if rule not in available_starter_rules]
    if invalid_starter_rules:
        console.print(f"[red][FAIL][/red] Unknown starter rule type(s): {', '.join(invalid_starter_rules)}")
        console.print(f"[dim]Available starter rules: {', '.join(sorted(available_starter_rules))}[/dim]")
        raise typer.Exit(1)

    if profile and starter_rule:
        console.print("[red][FAIL][/red] --starter-rule can only be used with the custom starter path.")
        raise typer.Exit(1)

    if from_run:
        if profile or starter_rule:
            console.print("[red][FAIL][/red] --from cannot be combined with --profile or --starter-rule.")
            raise typer.Exit(1)
        _init_from_run(
            from_run_path=Path(from_run),
            output_path=output_path,
            yes=yes,
            open_editor=open_editor,
            before=before,
            must_call=must_call,
            subject_field=subject_field,
            approve_field=approve_field,
            approve_over=approve_over,
            approve_action=approve_action,
            approve_role=approve_role,
            prohibit_presets=prohibit_preset,
            only_tools=only_tools,
        )
        return

    if yes and not profile and not starter_rule:
        profile = "finance.loan-underwriting"

    if not yes and not profile and not starter_rule:
        table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
        table.add_column("Choice", style="cyan", no_wrap=True)
        table.add_column("Workflow")
        table.add_column("Use this when...")
        for choice, config in GUIDED_PROFILE_CHOICES.items():
            table.add_row(choice, config["label"], config["description"])
        console.print(table)
        console.print()
        choice = Prompt.ask("Workflow type", default="finance-approval")
        while choice not in GUIDED_PROFILE_CHOICES:
            console.print("[red][FAIL][/red] Unknown choice. Pick one of the listed workflow types.")
            choice = Prompt.ask("Workflow type", default="finance-approval")
        profile = GUIDED_PROFILE_CHOICES[choice]["profile"]
    elif profile and profile not in POLICY_PROFILES:
        available = ", ".join(list_policy_profiles())
        console.print(f"[red][FAIL][/red] Unknown profile: [bold]{profile}[/bold]")
        console.print(f"[dim]Available profiles: {available}[/dim]")
        raise typer.Exit(1)

    default_system_name = "my-ai-system" if not profile else profile.split(".")[-1]
    system_name = default_system_name if yes else Prompt.ask("System name", default=default_system_name)
    system_version = "1.0" if yes else Prompt.ask("System version", default="1.0")

    if profile:
        policy_data = build_policy_from_profile(
            profile,
            system_name=system_name,
            system_version=system_version,
            policy_version=policy_version,
        )
        policy_data = _customize_profile_policy(policy_data, profile, yes=yes)
    else:
        policy_data = _build_custom_starter_policy(
            system_name,
            system_version,
            policy_version,
            yes=yes,
            starter_rule_types=list(starter_rule),
        )

    output_path.write_text(json.dumps(policy_data, indent=2), encoding="utf-8")
    policy = EPIPolicy(**policy_data)

    console.print(f"\n[green][OK][/green] Policy written to [bold]{output_path}[/bold]\n")
    _print_policy_summary(policy, output_path=output_path)
    if open_editor:
        try:
            editor_path = _open_policy_editor(policy_data, output_path)
            console.print(f"[green][OK][/green] Opened browser policy editor: [bold]{editor_path}[/bold]\n")
        except Exception as exc:
            console.print(
                "[yellow][WARN][/yellow] Policy file was created, but the browser policy editor could not be opened: "
                f"{exc}\n"
            )
    else:
        console.print(
            "[dim]Tip:[/dim] Add [bold]--open-editor[/bold] to continue in the browser Rules editor next time.\n"
        )
    console.print("[dim]Next steps:[/dim]")
    console.print("  1. Run your instrumented workflow with EPI")
    console.print("  2. Open the resulting .epi file")
    console.print("  3. Review the rulebook and any flagged fault together")
    console.print(
        "  4. Rule names must exactly match the tool or decision names your agent logs "
        "(for example 'issue_refund', not just 'refund'). A rule whose names never appear "
        "is reported as not checked, never as passed."
    )
    console.print(
        "  5. Check the names against a real run: [bold]epi policy test your-run.epi[/bold]\n"
    )


@app.command("profiles")
def profiles():
    """List built-in healthcare and finance policy profiles."""
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Profile", style="cyan", no_wrap=True)
    table.add_column("Description")

    for name in list_policy_profiles():
        table.add_row(name, POLICY_PROFILES[name]["description"])

    console.print()
    console.print(
        Panel(
            "Built-in policy packs for high-risk healthcare and finance workflows.",
            title="EPI Policy Profiles",
        )
    )
    console.print(table)
    console.print()


@app.command("validate")
def validate(
    policy_file: str = typer.Argument(POLICY_FILENAME, help="Path to policy file"),
):
    """Validate an epi_policy.json file and show a summary."""
    path = Path(policy_file)
    try:
        data, source_label = _load_policy_payload(path)
        policy = EPIPolicy(**data)
    except FileNotFoundError as exc:
        console.print(f"[red][X] File not found:[/red] {exc}")
        raise typer.Exit(1)
    except Exception as exc:
        _print_policy_validation_failure(path, exc)
        raise typer.Exit(1)

    console.print(f"\n[green][OK][/green] Valid policy: [bold]{source_label}[/bold]\n")
    _print_policy_summary(policy, output_path=source_label)


@app.command("show")
def show(
    policy_file: str = typer.Argument(POLICY_FILENAME, help="Path to policy file"),
    raw: bool = typer.Option(False, "--raw", help="Also print the raw JSON after the human-readable summary."),
    open_editor: bool = typer.Option(
        False,
        "--open-editor",
        help="Open the browser Rules editor with this policy preloaded.",
    ),
    fingerprint: bool = typer.Option(
        False,
        "--fingerprint",
        help="Also print the rulebook fingerprint (SHA-256 of its canonical JSON, grouped in fours).",
    ),
):
    """Show a reviewer-friendly summary of a policy file or embedded artifact policy."""
    raw = _resolve_option_value(raw, False)
    open_editor = _resolve_option_value(open_editor, False)
    fingerprint = _resolve_option_value(fingerprint, False)
    path = Path(policy_file)
    try:
        data, source_label = _load_policy_payload(path)
    except FileNotFoundError as exc:
        console.print(f"[red][X] Not found:[/red] {exc}")
        raise typer.Exit(1)
    except ValueError as exc:
        console.print(f"[red][X] {exc}[/red]")
        raise typer.Exit(1)
    except KeyError:
        console.print(f"[red][X] No embedded policy found in:[/red] {path}")
        raise typer.Exit(1)
    except Exception as exc:
        console.print(f"[red][FAIL] Could not read policy:[/red] {exc}")
        raise typer.Exit(1)

    try:
        policy = EPIPolicy(**data)
    except Exception as exc:
        console.print(f"[red][FAIL] Invalid policy data:[/red] {exc}")
        raise typer.Exit(1)

    if path.suffix.lower() == ".epi":
        console.print(f"[dim]Showing embedded policy from:[/dim] {path}")

    _print_policy_summary(policy, output_path=source_label)

    if fingerprint:
        from epi_core.policy import policy_fingerprint

        # Plain echo (not Rich): the full grouped value must stay on one
        # line for copy-paste and scripts, whatever the terminal width.
        typer.echo(f"Rulebook fingerprint: {policy_fingerprint(policy)}")

    if open_editor:
        try:
            editor_path = _open_policy_editor(data, path)
            console.print(f"[green][OK][/green] Opened browser policy editor: [bold]{editor_path}[/bold]\n")
        except Exception as exc:
            console.print(
                "[yellow][WARN][/yellow] Policy summary was shown, but the browser policy editor could not be opened: "
                f"{exc}\n"
            )

    if raw:
        console.print(
            Panel(
                "Raw JSON is shown below for advanced editing and debugging.",
                title="Raw Policy JSON",
            )
        )
        console.print(Syntax(json.dumps(data, indent=2), "json", theme="monokai"))


@app.command("lint")
def lint(
    policy_file: str = typer.Argument(POLICY_FILENAME, help="Path to epi_policy.json or a .epi artifact"),
) -> None:
    """
    Check a policy file for semantic errors beyond basic schema validation.

    Unlike 'epi policy validate' (which only checks JSON schema),
    'epi policy lint' checks for operational problems:

      - Duplicate rule IDs (silently causes one rule to be ignored)
      - Rules without a name (viewer shows rule_name: null)
      - Invalid regex in prohibition_guard (rule will never fire)
      - sequence_guard missing must_call or required_before
      - Unrealistically large threshold values
      - Tool permission rules with no allowed_tools or denied_tools

    Examples:
      epi policy lint
      epi policy lint my_project.epi
    """
    from epi_core.policy import lint_policy

    path = Path(policy_file)
    try:
        data, source_label = _load_policy_payload(path)
        policy = EPIPolicy(**data)
    except FileNotFoundError as exc:
        console.print(f"[red][X] Not found:[/red] {exc}")
        raise typer.Exit(1)
    except Exception as exc:
        _print_policy_validation_failure(path, exc)
        raise typer.Exit(1)

    warnings = lint_policy(policy)

    if not warnings:
        console.print(
            f"\n[green][OK][/green] No lint issues found in [bold]{source_label}[/bold]"
        )
        console.print(
            f"[dim]  {len(policy.rules)} rule(s) checked — all look operationally sound.[/dim]\n"
        )
        raise typer.Exit(0)

    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Rule", style="cyan", no_wrap=True)
    table.add_column("Severity", no_wrap=True)
    table.add_column("Issue")

    has_error = False
    for w in warnings:
        sev = w["severity"]
        color = "red" if sev == "error" else "yellow"
        if sev == "error":
            has_error = True
        table.add_row(w["rule_id"], f"[{color}]{sev}[/{color}]", w["message"])

    console.print(f"\n[bold]Lint results for:[/bold] {source_label}\n")
    console.print(table)
    console.print()

    if has_error:
        console.print(
            "[red][FAIL][/red] Fix the errors above before using this policy. "
            "Errors mean one or more rules will silently never fire."
        )
        raise typer.Exit(1)
    else:
        console.print(
            "[yellow][WARN][/yellow] Warnings found. The policy is usable but review the items above "
            "before deploying to production."
        )
        raise typer.Exit(0)


def _grade_policy_against_files(policy: EPIPolicy, policy_label: str, files) -> dict:
    """Verify + re-grade sealed files against ``policy`` (read-only).

    Returns the machine payload shared by ``epi policy test`` and the
    finish-check of ``epi policy init --from``.
    """
    from epi_core.fault_analyzer import FaultAnalyzer

    graded: list[dict] = []
    skipped: list[dict] = []
    for raw in files:
        path = Path(raw)
        if not path.is_file():
            skipped.append({"file": str(path), "status": "missing", "reason": "file not found"})
            continue
        try:
            integrity_ok, mismatches = EPIContainer.verify_integrity(path)
        except Exception as exc:
            skipped.append({"file": str(path), "status": "skipped_unverified", "reason": f"integrity check failed: {exc}"})
            continue
        if not integrity_ok:
            skipped.append({
                "file": str(path),
                "status": "skipped_unverified",
                "reason": f"integrity check failed ({mismatch_summary(mismatches)})",
            })
            continue
        try:
            steps_list = EPIContainer.read_steps(path)
        except Exception as exc:
            skipped.append({"file": str(path), "status": "skipped_unverified", "reason": f"could not read steps: {exc}"})
            continue
        steps_jsonl = "\n".join(json.dumps(s) for s in steps_list)
        result = FaultAnalyzer(policy=policy).analyze(steps_jsonl)
        peval = result.to_policy_evaluation_dict() or {}
        by_rule = {
            r.get("rule_id"): r for r in (peval.get("results") or []) if isinstance(r, dict)
        }
        graded.append({"file": str(path), "name": path.name, "results_by_rule": by_rule})

    total = len(graded)
    rules_out: list[dict] = []
    for rule in policy.rules:
        applied = 0
        failed_runs: list[dict] = []
        suggestions: list[str] = []
        for run in graded:
            r = run["results_by_rule"].get(rule.id)
            if r is None:
                continue
            if r.get("status") in ("passed", "failed"):
                applied += 1
            if r.get("status") == "failed":
                failed_runs.append({
                    "file": run["name"],
                    "step_numbers": list(r.get("step_numbers") or []),
                })
            for s in (r.get("suggestions") or []):
                if str(s) not in suggestions:
                    suggestions.append(str(s))
        rules_out.append({
            "rule_id": rule.id,
            "rule_name": rule.name,
            "say": getattr(rule, "say", None),
            "applied": applied,
            "total": total,
            "failed": len(failed_runs),
            "failed_runs": failed_runs,
            "never_applies": bool(total > 0 and applied == 0),
            "suggestions": suggestions[:5],
        })

    return {
        "policy": str(policy_label),
        "files_total": len(list(files)),
        "runs_graded": total,
        "runs_skipped": skipped,
        "rules": rules_out,
    }


@app.command("test")
def test_policy(
    files: Optional[list[str]] = typer.Argument(None, help="Sealed .epi files to re-grade (read-only)."),
    policy_file: str = typer.Option(
        POLICY_FILENAME, "--policy", help="Policy file to grade against (default epi_policy.json)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Print machine-readable JSON instead of text."),
    strict: bool = typer.Option(
        False, "--strict", help="Also exit 1 when a rule applied in 0 runs (never checks anything)."
    ),
):
    """
    Re-grade sealed .epi runs against the current rulebook (read-only).

    Each file's integrity is verified first; a file that fails is listed
    and skipped. Files are never modified or resealed. Exit 1 if any rule
    failed in any run, or with --strict if any rule applied in 0 runs.
    """
    policy_file = _resolve_option_value(policy_file, POLICY_FILENAME)
    json_output = _resolve_option_value(json_output, False)
    strict = _resolve_option_value(strict, False)
    files = _resolve_option_value(files, None) or []

    def _fail(message: str, code: int = 1) -> None:
        if json_output:
            typer.echo(json.dumps({"error": message}, indent=2))
        else:
            console.print(f"[red][X] {message}[/red]")
        raise typer.Exit(code)

    if not files:
        _fail("No .epi files given. Usage: epi policy test RUN.epi [MORE.epi ...] [--policy epi_policy.json]", 2)

    policy_path = Path(policy_file)
    try:
        policy_data, _source = _load_policy_payload(policy_path)
        policy = EPIPolicy(**policy_data)
    except FileNotFoundError:
        _fail(f"Policy file not found: {policy_path}")
    except Exception as exc:
        _fail(f"Could not read policy {policy_path}: {exc}")

    payload = _grade_policy_against_files(policy, str(policy_path), files)
    total = payload["runs_graded"]
    skipped = payload["runs_skipped"]
    rules_out = payload["rules"]

    any_failed = any(r["failed"] > 0 for r in rules_out)
    any_never = any(r["never_applies"] for r in rules_out)

    if json_output:
        typer.echo(json.dumps(payload, indent=2))
    else:
        for skip in skipped:
            console.print(
                f"[yellow][!][/yellow] Skipped [bold]{skip['file']}[/bold]: {skip['reason']}"
                + (" (listed as unverified; not graded)" if skip["status"] == "skipped_unverified" else "")
            )
        if skipped:
            console.print()
        if total == 0:
            console.print("[red][X] No runs could be graded (all files were skipped).[/red]")
            raise typer.Exit(1)
        for r in rules_out:
            line = (
                f"{r['rule_id']}  {(r.get('say') or r['rule_name']):<32} "
                f"applied {r['applied']}/{r['total']} runs   failed {r['failed']}"
            )
            console.print(line, soft_wrap=True)
            if r["failed_runs"]:
                detail = ", ".join(
                    ", ".join(
                        f"{Path(fr['file']).stem} step {n}" for n in (fr["step_numbers"] or [fr["file"]])
                    )
                    for fr in r["failed_runs"]
                )
                console.print(f"    failed in: {detail}", soft_wrap=True)
            if r["never_applies"]:
                seen_names: list[str] = []
                for s in r["suggestions"]:
                    m = re.search(r"'([^']+)'", s)
                    seen_names.append(m.group(1) if m else s)
                suffix = f" (seen: {', '.join(seen_names)})" if seen_names else ""
                console.print(
                    f"    [yellow]\u26a0 never checks anything \u2014 fix the names{suffix}[/yellow]",
                    soft_wrap=True,
                )
        if any_failed:
            console.print("\n[red][FAIL][/red] At least one rule failed in at least one run.")
        elif strict and any_never:
            console.print("\n[red][FAIL][/red] At least one rule never applied (--strict).")
        else:
            console.print("\n[green][OK][/green] No rule failures in the graded runs.")

    if total == 0:
        raise typer.Exit(1)
    if any_failed or (strict and any_never):
        raise typer.Exit(1)
    raise typer.Exit(0)
