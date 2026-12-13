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
from epi_core.container import EPIContainer, _html_safe_json_dumps
from epi_core.policy import (
    EPIPolicy,
    POLICY_PROFILES,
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
            rule.description,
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
):
    """
    Create an epi_policy.json rulebook.

    By default this runs a guided setup flow for non-technical reviewers.
    """
    output = _resolve_option_value(output, POLICY_FILENAME)
    profile = _resolve_option_value(profile, None)
    starter_rule = _resolve_option_value(starter_rule, []) or []
    open_editor = _resolve_option_value(open_editor, False)
    yes = _resolve_option_value(yes, False)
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
):
    """Show a reviewer-friendly summary of a policy file or embedded artifact policy."""
    raw = _resolve_option_value(raw, False)
    open_editor = _resolve_option_value(open_editor, False)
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

    from epi_core.fault_analyzer import FaultAnalyzer

    graded: list[dict] = []  # {file, results_by_rule}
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
                "reason": f"integrity check failed ({len(mismatches)} mismatch(es))",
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
            "applied": applied,
            "total": total,
            "failed": len(failed_runs),
            "failed_runs": failed_runs,
            "never_applies": bool(total > 0 and applied == 0),
            "suggestions": suggestions[:5],
        })

    payload = {
        "policy": str(policy_path),
        "files_total": len(files),
        "runs_graded": total,
        "runs_skipped": skipped,
        "rules": rules_out,
    }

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
                f"{r['rule_id']}  {r['rule_name']:<32} "
                f"applied {r['applied']}/{r['total']} runs   failed {r['failed']}"
            )
            console.print(line)
            if r["failed_runs"]:
                detail = ", ".join(
                    ", ".join(
                        f"{Path(fr['file']).stem} step {n}" for n in (fr["step_numbers"] or [fr["file"]])
                    )
                    for fr in r["failed_runs"]
                )
                console.print(f"    failed in: {detail}")
            if r["never_applies"]:
                seen_names: list[str] = []
                for s in r["suggestions"]:
                    m = re.search(r"'([^']+)'", s)
                    seen_names.append(m.group(1) if m else s)
                suffix = f" (seen: {', '.join(seen_names)})" if seen_names else ""
                console.print(
                    f"    [yellow]\u26a0 never checks anything \u2014 fix the names{suffix}[/yellow]"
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
