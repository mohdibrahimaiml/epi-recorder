# The Decision Record

**Every AI decision needs a Decision Record.** One readable record per decision:
what the model saw, what it decided and why, which model answered, who approved
it, and what happened next.

A Decision Record is not a log, a trace, or a governance dashboard. Those answer
questions for engineers and risk teams. A Decision Record answers the question a
customer, auditor or insurer asks:

> "Why was this case decided this way, and who approved it?"

Live page: <https://epilabs.org/decision-record>  
Download the checklist: <https://epilabs.org/checklist>  
See real output: <https://epilabs.org/assets/demo/decision-record-example.html>

## What is inside

| Field | What it answers |
|---|---|
| Goal and case | What the agent was asked to do, for whom |
| Steps | What the model saw, which tools it called, what came back |
| Decision | The outcome, in plain language |
| Reasons | Why that outcome was chosen |
| Rules | The policy, limit or eligibility rule that applied |
| Model | Which model and version answered, and when |
| Release | Which approved version of the decision logic produced this record |
| Approval | Who signed off, with which key — or that none was required |
| Outcome | The action taken or the customer result |

A decision can name a **signed release record** (`release_ref`): the pinned
policy file, prompts, models, tool schemas, code commit and config a version
was approved to use. `epi verify --release release.epi` then compares what EPI
actually observed with what was approved. See [RELEASES.md](./RELEASES.md).

## Why not a log

| What you have | Who it serves | The question it answers | What it cannot do |
|---|---|---|---|
| Logs | Engineers | What did the system do? | Explain one decision to a customer |
| Traces | Engineers | Where did time and tokens go? | Show reasons and approval per case |
| Governance dashboards | Risk and compliance | Do we have the policy and inventory? | Produce the record of a specific decision |
| **Decision Record** | **Customer, reviewer, auditor** | **Why was this case decided this way, and who approved it?** | Replace your observability stack |

## The checklist

The questions live in one place: <https://epilabs.org/checklist>. Ten for any AI
decision, then four more for insurance. Score one point per question you can
answer **from the record itself**, without asking the vendor to log in or search
another system.

**12-14:** a decision record a carrier can rely on. **8-11:** close, but reasons,
review or timing are incomplete. **4-7:** observability data. **0-3:** logs.

## How EPI produces it

- **Capture without re-platforming:** the gateway, runtime wrappers, or the SDK;
  OpenAI, Anthropic, LangChain, LangGraph, LiteLLM, OpenTelemetry, Guardrails.
- **Approval as data:** approver registry, single-use approval links, review
  records, role bindings.
- **Policy at decision time:** the runtime policy engine and interceptor can
  pause or block before the action.
- **Reviewer output:** `epi export-summary` writes the one-page record;
  `epi view` opens it in a browser; `epi oversight report` (EPI Approvals) aggregates a period.
- **Gap detection:** `epi_core.evidence_profile` and `fault_analyzer` show what a
  reviewer would find missing.

Technical details — sealing, keys, the customer witness and offline verification
— are on the [trust model](https://epilabs.org/trust) page and in
[VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md). They are proof mechanics,
not the category.

## Where this fits commercially

Making records and reading them is free and open source, for you and for whoever
checks you. [EPI Approvals](https://epilabs.org/approvals) adds what a record alone
cannot have: it asks the right person before the AI acts, puts their signature into
the record, and measures whether they really look. $500 a month for a whole company
([plans](https://epilabs.org/plans)).
