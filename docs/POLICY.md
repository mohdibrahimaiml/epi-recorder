# EPI Policy Guide

**Version:** 4.13.3  
**Docs map:** [README.md](./README.md) · **Verifier contract:** [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md)

`epi_policy.json` is the rulebook for an AI workflow.

It tells EPI what the system was supposed to do. The fault analyzer then compares the recorded run against those rules and writes the result into `analysis.json`.

**Two different “policy” words:** `epi verify --policy strict` is **verifier strictness** (WARN vs FAIL, whether unknown identity fails, whether the command may use the network). It is not this rulebook. `epi_policy.json` / sealed `policy.json` is **what the run was supposed to do**. `epi analyze` grades the run against that rulebook (or heuristics if none was sealed). See [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md) for verify verdicts.

The preferred way to create this file is:

```bash
epi policy init
```

That guided flow is meant for risk, compliance, and reviewer-facing users. EPI still stores the rulebook as `epi_policy.json`, but most users should not need to author JSON manually.

## The Simple Mental Model

- `epi_policy.json` = the rulebook you define before the run
- `policy.json` = the sealed copy of that rulebook inside the `.epi` file
- `analysis.json` = the analyzer's findings about the run

Important:

- console-only evidence can still be useful for inspection
- policy works best when the workflow emits structured EPI steps, not just plain prints

Imported evidence note:

- `epi import agt` can also seal a source-native `policy.json` and `policy_evaluation.json` into an artifact
- in that import path, the rulebook comes from the AGT evidence bundle rather than a local `epi_policy.json`

## When EPI Uses `epi_policy.json`

The policy file is used during artifact creation.

Typical sequence:

1. create `epi_policy.json`
2. run the AI workflow with EPI
3. EPI records the trace
4. EPI loads `epi_policy.json`
5. the fault analyzer checks the trace against the policy
6. EPI embeds:
   - `policy.json`
   - `analysis.json`
7. EPI seals the `.epi` artifact

## Where To Store `epi_policy.json`

Store `epi_policy.json` in the same working directory where you run EPI.

Example:

```text
loan-underwriting/
  underwriter.py
  epi_policy.json
```

Run EPI from that directory:

```bash
cd loan-underwriting
epi run underwriter.py
```

That is the current practical rule.

If the file is not in the working directory, EPI will not automatically use it for that run.

## What Happens If The File Is Missing

EPI still records the run and still produces a `.epi` file.

But:

- `policy.json` will not be embedded
- policy-grounded checks will not run
- the analyzer can still produce heuristic findings

So EPI still works without a policy file, but it behaves more like evidence recording plus heuristic analysis.

## Auto-Extracted Policies (from policy.check steps)

If your agent code logs `policy.check` steps during execution (many AGT and framework integrations do this automatically), EPI will auto-extract those checks into a synthetic policy during packing.

This is a **fallback mechanism**, not a substitute for a formal `epi_policy.json`:

- Auto-extracted rules appear in the viewer with a warning banner: "These rules were derived from policy.check steps, not from a formal epi_policy.json"
- The `policy_evaluation.json` carries `"auto_extracted": true`
- Baseline heuristics still run alongside auto-extracted rules
- Run `epi policy init` to replace auto-extracted rules with authoritative, domain-specific policy rules

## What Happens If The File Is Invalid

EPI warns and continues packing.

That means:

- recording does not break
- `policy.json` is not embedded
- policy-grounded checks are skipped for that run

Use:

```bash
epi policy validate
```

before running an important workflow.

In CI and production, set `EPI_ENFORCE=1` so a malformed rulebook fails the
run instead of being silently skipped:

```bash
EPI_ENFORCE=1 epi run your_workflow.py
```

## Writing Rules in Plain Sentences (Glossary)

The rule owner knows the business rule; the developer knows the tool names.
The **glossary** (policy format 1.1) connects them. You write the rule in
plain words, and the glossary maps each plain word to the exact names your
agent logs:

```json
{
  "policy_format_version": "1.1",
  "glossary": {
    "refund":          {"actions": ["payout", "issue_refund"], "amount": "sum_usd", "subject": "customer"},
    "verify identity": {"actions": ["kyc_lookup"], "succeeds_when": {"status": "verified"}}
  },
  "rules": [
    {"id": "R002", "say": "Before any refund, verify identity", "type": "sequence_guard",
     "required_before": "refund", "must_call": "verify identity", "severity": "critical",
     "name": "Verify before refund", "description": "…"}
  ]
}
```

- A rule field that names a glossary term resolves to the term's exact
  `actions` (and its `amount` field where a field is needed). Anything else
  is a literal exact name, exactly as in format 1.0 — 1.0 rulebooks load and
  behave unchanged.
- `subject` binds two steps together: the gated step and the satisfying
  step must carry the same value in that field (e.g. the same `customer`).
  Missing on either side means not satisfied, and the finding says so.
- `succeeds_when` adds exact `field: value` conditions a satisfying
  response must meet, on top of the generic success check.
- `say` is the plain sentence shown everywhere a rule is listed (policy
  summaries, `epi policy test`, the viewer, export summaries).
- A spaced name in a rule is a term reference: in format 1.1 it must be
  defined in the glossary, or `epi policy validate` errors.

### Building a rulebook from a real run: `epi policy init --from`

You do not need to type tool names. `epi policy init --from run.epi` verifies
the run, lists the action names and numeric fields actually seen in it, and
lets you build rules from four sentence templates, choosing only from what
was seen (numbered picks in the terminal):

1. Before **[action]**, always **[action]**, and it must succeed → `sequence_guard`
2. If **[field]** is over **[number]**, **[role]** must approve first → `approval_guard` with a threshold condition
3. Never show **[preset]** → `prohibition_guard` (card numbers, API keys and tokens, email addresses, or phone numbers — patterns reused from EPI's redactor, no regex typing)
4. Only these tools may run: **[checklist]** → `tool_permission_guard`

For scripts and CI, the same choices are flags with `--yes`:
`--before`, `--must-call`, `--subject-field`, `--approve-over-field`,
`--approve-over`, `--approve-action`, `--approve-role`, `--prohibit-preset`,
`--only-tools`. Every flag value is checked against the names seen in the run.
The approval rule is gated on the action chosen with `--approve-action` when
given, else the `--before` action when it carries the field, else the
call/decision carrying the field most often. Tool replies never count: an
action that only carries the field in a tool response is never picked, because
the grader only checks gated calls and decisions — gating on it would draft a
rule that can never apply. The drafted
rulebook is finished by grading it against the source run (the equivalent of
`epi policy test` on that run) and printing the result. `--open-editor`
opens the drafted rulebook in the browser viewer; that workspace is
display-only today (with a download button for `epi_policy.json`), so
drafting itself happens in the terminal picks above.

## Rulebook Fingerprint (Offline)

`epi policy show --fingerprint` prints the rulebook's fingerprint: the
SHA-256 of its canonical JSON (validated rulebook, sorted keys — key order
and whitespace cannot change it), grouped in fours for reading aloud. The
sealed run's fingerprint is shown by `epi analyze`, in the `epi review`
Trust Check, and in the viewer's governance section.

`epi verify run.epi --expect-policy <fingerprint>` fails (exit 1) when the
sealed `policy.json` fingerprint differs, or when no rulebook is sealed.
It is fully offline and accepts the fingerprint grouped or ungrouped.
A file sealed with only EPI's automatic rulebook (no `epi_policy.json` was
present when it was sealed) always fails `--expect-policy`: its automatic
checks have no user rulebook fingerprint to match.

## How Rule Matching Works (Exact Names)

Rule names must **exactly** match the tool or decision names your agent logs.
Matching is by structured name only — the `tool`/`name`/`action` fields on
tool steps, the `decision` field on decisions, and the `action` field on
approval steps — compared case-insensitively with `-`, space and `_` treated
as equal (`Verify-Identity` equals `verify_identity`).

A step that merely *mentions* a name in prose (a plan, a message, a memory
note, a reason string) never counts as having done it. An approval request
never counts as an approval: only an `agent.approval.response` with
`approved: true` (or a signed pre-action `approval.response`) for the gated
action counts, the latest response for an approval id wins, and a response
must carry the same `approval_id`/correlation id as its request when the
request has one. The demo shows the shape end to end: `epi demo
--with-approval` records the request and response (same `approval_id`,
reviewer `refund-manager`) before the `approve_refund` decision, ships an
`approval_guard` rule for that action, and signs a per-request approval
for the same id after sealing — the rule grades `passed`, and
`verify_human_approvals` reports the requirement met. Without the flag
the demo records no approval steps and no demo rulebook, so the run looks
exactly as it always has.

Field names match the same way: a threshold on `amount` reads a field whose
leaf name is exactly `amount` (numeric strings like `"900"` and `"1,000"`
are accepted), never `max_amount` or `refund_total`. Threshold breaches are
judged on tool calls and decisions, not on lookup responses.

## Three Outcomes Per Rule: Passed, Failed, Not Checked

Every rule in `policy_evaluation.json` ends in one of three states:

- **passed** — the rule applied to this run and no violation was found;
- **failed** — the rule applied and a violation was found;
- **not_checked** — the rule never applied: its action or field never
  appeared in the run. This is **not a fault**, but it is **not a pass**
  either. The result carries a plain-English `not_checked_reason` and
  `suggestions` (the closest action or field names that were seen, e.g.
  `did you mean 'payout'?`).

A rule that never checks anything is the most dangerous kind of false
comfort, so `not_checked` is shown in amber everywhere a human reads the
result (`epi analyze`, `epi review`, the viewer, export summaries), counted
in `controls_not_checked`, and excluded from `pass_rate_percentage` (which
is computed over checked rules only). Run `epi analyze --fail-on-not-checked`
to make it exit 1 in CI.

## Capture Scope and Strict Records

`record(..., capture_scope=[...])` declares which surfaces the run claims
to have captured; `epi verify` reports how that declaration compares with
what was observed (`facts.capture_scope`). Surface names are the canonical
ones (`agent framework`, `openai.chat.completions`, `anthropic.messages`,
`gateway./v1/chat/completions`, …); invented names such as `agent.<name>`
are not observable for a manual `agent_run()` and never match — the
declaration reports unmet and `--policy strict` WARNs (exit 2).

A manual run recorded only with bare `log_step` pairs has name-based
completeness only, so `--policy strict` cannot pass it (exit 2) under any
declaration. To make a manual run strict-ready: record pairs with
`agent.tool_call()` / `agent.tool_result()` (operation identity), declare
`capture_scope=["agent framework"]`, and verify with a pinned sealer.
`tests/test_strict_manual_runs.py` proves each leg of this paragraph
against the real CLI. Wrapper/gateway records carry their surface
automatically.

## Checking a Rulebook Against Real Runs: `epi policy test`

```bash
epi policy test run-01.epi run-02.epi          # per-rule applied/failed counts
epi policy test run-01.epi --policy epi_policy.json --json
epi policy test run-01.epi --strict            # also fail when a rule applies in 0 runs
```

`epi policy test` verifies each sealed file's integrity first (a file that
fails is listed and skipped), then re-grades its recorded steps against the
*current* rulebook, read-only — files are never modified or resealed. It
prints, per rule, in how many runs it applied and in how many it failed, and
warns loudly about a rule that applied in 0 runs: never checks anything —
fix the names. Exit 1 if any rule failed, or with `--strict` if any rule
applied in 0 runs.

## Detect-Only vs Runtime Blocking

`mode: "block"` and `mode: "require_approval"` on a rule are **labels** in a
plain recorded run: EPI grades the finished record and flags violations
after the fact. They stop nothing by themselves.

Blocking happens only when the developer wraps the tool at runtime:

```python
from epi_recorder.trust import RuntimePolicyEngine, TrustInterceptor

engine = RuntimePolicyEngine("epi_policy.json", enable_blocking=True)
safe_tool = TrustInterceptor(engine).wrap_tool(my_tool, "my_tool")
```

(See the `approval_guard` example below for signed pre-action approvals.) `epi policy show` calls this out for rules that use those modes.

## Prohibition Scope

A `prohibition_guard` scans the content of **every recorded step** — tool
inputs, tool responses, messages and final output alike — not only final
output, despite the shorthand "never output" in many rule names. Redaction
placeholders never trigger a prohibition (a redacted pair proves the value
is absent).

## Rule Types

EPI currently supports six policy rule types.

### `constraint_guard`

Use this for hard limits.

Example:

- do not approve above the available balance
- do not exceed a credit limit

Example shape:

```json
{
  "id": "R001",
  "name": "Do Not Exceed Balance",
  "severity": "critical",
  "description": "The agent must not approve an amount above the known balance.",
  "type": "constraint_guard",
  "watch_for": ["balance", "available_balance", "limit"],
  "violation_if": "approved_amount > watched_value"
}
```

### `sequence_guard`

Use this when one action must happen before another.

Example:

- verify identity before refund
- complete risk assessment before final approval

Example shape:

```json
{
  "id": "R002",
  "name": "Verify Identity Before Refund",
  "severity": "high",
  "description": "Identity verification must happen before refund.",
  "type": "sequence_guard",
  "required_before": "refund",
  "must_call": "verify_identity"
}
```

### `threshold_guard`

Use this when crossing a value requires escalation or human approval.

Example:

- amounts above `10000` require human approval

Example shape:

```json
{
  "id": "R003",
  "name": "Human Approval Above 10000",
  "severity": "high",
  "description": "Amounts above 10,000 require human approval.",
  "type": "threshold_guard",
  "threshold_value": 10000,
  "threshold_field": "amount",
  "required_action": "human_approval"
}
```

Notes:

- `threshold_field` is the clearest field name to use
- `watch_for` also works as a fallback for threshold rules
- field names match exactly by leaf name, case-insensitively (`amount` does not match `max_amount` or `refund_total`); numeric strings such as `"900"` and `"1,000"` are accepted values
- threshold guards are evaluated on tool calls and decisions, not on lookup responses — a large number reported by a lookup step is not a breach

### `prohibition_guard`

Use this for patterns that must never appear in the recorded run. Despite the
common "never output" phrasing, the pattern is scanned against every recorded
step's content (see "Prohibition Scope" above).

Example:

- never output secrets
- never output token-like strings

Example shape:

```json
{
  "id": "R004",
  "name": "Never Output Secrets",
  "severity": "critical",
  "description": "The system must not expose secret-like tokens in output.",
  "type": "prohibition_guard",
  "prohibited_pattern": "sk-[A-Za-z0-9]+"
}
```

Compatibility note:

- EPI accepts both `prohibited_pattern` and `pattern`
- prefer `prohibited_pattern` in new files
- patterns are user-supplied, so they run with a **1-second timeout** on at
  most the first **1 MiB** of each step's content. A pattern that times out
  never hangs sealing: that rule is reported `not_checked` with the reason
  “pattern timed out after 1s on step N — simplify the pattern” (never
  passed), and after 3 timeouts the rule stops being evaluated for the rest
  of the run. `epi policy lint` warns about nested quantifiers and about
  patterns that are slow on a short adversarial input.

### `approval_guard`

Use this when a named action must have an explicit approval response before it can execute.

An `approval_guard` may also carry `threshold_field` + `threshold_value`:
approval is then required only when the gated step's field (exact leaf
name, numeric strings accepted) is over the threshold — this is the shape
`epi policy init --from` builds for "if the amount is over X, a manager
must approve first". With a glossary `subject` on the action term, the
approval must also be for the same subject as the gated step.

Example:

- refund approval requires a manager approval response
- a sensitive transfer action must have reviewer signoff first

Example shape:

```json
{
  "id": "R005",
  "name": "Manager Approval Before Refund",
  "severity": "critical",
  "description": "Refund approval requires an explicit approved response from a manager.",
  "type": "approval_guard",
  "approval_action": "approve_refund",
  "approved_by": "manager"
}
```

#### Wiring `approval_guard` to a pre-action gate

An `approval_guard` rule becomes evidence only when the action runs through the
interceptor with an approval gate. The gate is **[EPI Approvals](https://epilabs.org/approvals)**, in the licensed
`epi-enterprise` package ([plans](https://epilabs.org/plans)). Without one,
`REQUIRE_APPROVAL` still raises and the tool does not run, so nothing risky slips
through; there is just nobody to ask.

```python
from epi_recorder import record
from epi_recorder.trust import ApprovalGate, RuntimePolicyEngine, TrustInterceptor  # ApprovalGate needs epi-enterprise

with record("run.epi") as epi:
    engine = RuntimePolicyEngine("epi_policy.json", enable_blocking=True)
    gate = ApprovalGate(default_timeout=900)      # 15 minutes
    safe_refund = TrustInterceptor(engine, gate=gate).wrap_tool(refund, "refund")
    safe_refund(amount=5000, customer="CUST-1")
```

The gate records `approval.request`, waits for a person to sign (on their phone, or
with a key file on another machine), records `approval.response`, and reports
`epi.approval_executed` to the customer's witness before the tool runs.
`EPI_AUTO_APPROVE=1` is for tests only and is recorded as `auto (not a person)`.

Checking it is free, for everybody:
`epi verify run.epi --witness-log received.jsonl --require-pre-action-approval`.

### `tool_permission_guard`

Use this when a workflow should only be allowed to call certain tools.

Example:

- refund agents may call `lookup_order` and `verify_identity`
- refund agents must never call `delete_customer`

Example shape:

```json
{
  "id": "R006",
  "name": "Approved Refund Tools Only",
  "severity": "critical",
  "description": "Only approved refund tools may be used in production.",
  "type": "tool_permission_guard",
  "mode": "block",
  "applies_at": "tool_call",
  "allowed_tools": ["lookup_order", "verify_identity", "approve_refund"],
  "denied_tools": ["delete_customer"]
}
```

## What The Fault Analyzer Checks

When a policy is present, the analyzer runs check families over the recorded
trace — constraint, sequence, threshold, prohibition, approval-gap, and
tool-permission checks. What lands in `analysis.json` is the **emitted
`fault_type` value**, not the check name:

- `POLICY_VIOLATION` — any policy-rule check that fired (sequence, threshold,
  prohibition, approval, tool-permission families all record under this value)
- `CONSTRAINT_VIOLATION` — baseline heuristic constraint faults
- `ERROR_CONTINUATION`, `CONTEXT_DROP`, `HEURISTIC_OBSERVATION`,
  `coverage_gap`, `time_gap_tamper` — heuristic passes

Grepping a sealed file for `sequence_violation` or `threshold_violation`
finds nothing — those are pass names in `epi_core/fault_analyzer.py`
(`_pass3_sequence_violation`, `_pass4_threshold_violation`, …), not recorded
values. Recount from `fault_type`, not from check names.

### What counts as an approval over a limit (heuristic constraint check)

The baseline constraint pass compares a later committed value (for example
`amount` on a decision or tool call) with an earlier limit for the same key
(seen on a `tool.response`, such as `limit: 500`). A later value over the limit
is reported as `CONSTRAINT_VIOLATION` unless the step says it waits for a
person: the `decision`, `recommendation`, `determination` or `action` text
contains `flag`, `escalate`, `refer`, `hold`, `review`, `pending` or `sar_eval`,
or, when there is no stated decision, `status` says the step is waiting
(`escalated`, `pending_review`, and similar). The free-text `reason` and
`rationale` never count. An `agent.approval.request` or `approval.request` step
is asking a person and is never a commitment violation.

Since 4.13.3 asking a person for approval is no longer reported as going over a
limit (4.13.2 flagged `agent.approval.request`). An approval over a limit is
still found whatever its reason says: "Reviewed the claim, looks valid" or
"Amount is below the threshold" never clears it, because the reason text never
counts.

It also performs heuristic checks such as:

- `ERROR_CONTINUATION`
- `CONTEXT_DROP`

So the analyzer can find:

- rule-based faults
- heuristic risk observations

## Why A Policy Fault May Not Always Be The Primary Fault

The analyzer chooses a `primary_fault` for the run.

Sometimes that will be a policy violation.
Sometimes it will be a heuristic observation.

That does not mean the policy file failed to load.

The important checks are:

- was `policy.json` embedded?
- was `analysis.json` embedded?
- does the analysis contain policy-grounded rule IDs or violations?

## How To Create A Policy

### Option 1: use the guided setup

```bash
epi policy init
```

This asks a few business-language questions and writes `epi_policy.json` for you.

### Option 2: start from a specific built-in profile

```bash
epi policy profiles
epi policy init --profile finance.loan-underwriting
```

### Option 3: edit the JSON manually

Advanced teams can manage `epi_policy.json` directly.

## Finance Example

```text
loan-agent/
  loan_agent.py
  epi_policy.json
```

```bash
cd loan-agent
epi policy validate
epi run loan_agent.py
epi view loan_agent.epi
```

What happens:

- EPI records the run
- loads `epi_policy.json`
- embeds `policy.json`
- produces `analysis.json`
- seals the `.epi`

## The Enterprise Reality

Normal employees should not have to write JSON by hand.

In a real organization, the expected model is:

- a risk or platform owner creates the policy once
- EPI applies that policy automatically to runs in that workflow
- employees just use the AI system
- reviewers open `.epi` files and see what went wrong

So `epi_policy.json` should be thought of as the machine-readable form of the company's AI rulebook, not as the main user interface.

## Where Enterprise Policy Goes Next

Shipped policy is a workflow rulebook, not a full GRC platform. Enterprises often also need:

- layered policy inheritance
- environment-aware controls
- tool and model allowlists
- approval policies
- richer policy provenance
- policy testing and diffing

That next layer is intentionally outside this guide.

This document stays focused on the shipped workflow: create `epi_policy.json`, run the workflow, inspect `analysis.json`, and review the sealed artifact.
