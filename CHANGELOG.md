# Changelog

All notable changes to EPI Recorder are documented here.

## [Unreleased]

## [4.12.0] - 2026-11-29

### Changed: event completeness is identity-based, not order-based

- The verifier pairs current lifecycle events using recorder-minted
  `epi-operation/v1` identities. It never uses event order or FIFO fallback
  to decide which request a response belongs to.
- Each operation carries a per-attempt `operation_id`, a retry-group
  `group_id`, a 1-based `attempt`, and an optional external identifier kept
  only as metadata. Existing event kinds remain unchanged.
- `llm.call` is audited as an LLM start event, closing the LangChain blind
  spot. `llm.response` and `llm.error` are terminal aliases; LLM commitments
  bind to the same operation identity.
- `facts.event_audit` is recomputed by the verifier and includes per-family
  findings for missing terminals, orphan terminals, duplicate IDs, ambiguous
  correlations and uncorrelated steps. Empty lifecycle streams are reported
  separately; they are not invented as missing-operation failures.
- Legacy artifacts retain compatibility matching by unique legacy IDs or
  names. They never receive a proven `complete` status. Under strict policy,
  name-based legacy audits are WARN, while an unambiguous legacy gap remains
  FAIL. Standard-policy verdicts for legacy artifacts remain unchanged.
- Abandoned OpenAI and Anthropic streams emit a `cancelled` terminal. A
  process crash still leaves an unresolved operation, which the verifier
  reports as incomplete.

### Added: declared capture scope and instrumentation provenance

- `record(..., capture_scope=...)` lets an application owner declare the
  surfaces intended to be inside the recording boundary. The declaration is
  sealed as `artifacts/capture_scope.json` and summarized in the capture
  manifest.
- The capture manifest records declared, activated and observed surfaces plus
  enforcement mode. The verifier reports the comparison in
  `facts.capture_scope`; activation records that instrumentation initialized,
  not proof that an application could not bypass it.
- For artifacts with `spec_version >= 4.12.0`, strict verification now warns
  instead of giving a clean PASS when the declaration is missing
  (`EVIDENCE_SCOPE_UNKNOWN`), a declared surface was not observed
  (`EVIDENCE_DECLARATION_UNMET`), or a declared surface was not instrumented
  (`INSTRUMENTATION_NOT_ACTIVATED`). These are scope-disclosure WARNs, not
  integrity failures, and they never override an independent FAIL.
- Artifacts sealed before 4.12.0 are not retroactively subjected to the scope
  gate. Standard policy does not apply the new strict-scope requirement.

### Added: stable machine-readable verification outcomes

- `decision.failure_codes` is included in `epi verify --json`. Codes include
  `ARTIFACT_INTEGRITY_FAILED`, `SIGNATURE_INVALID`, `CHAIN_ABSENT`,
  `EVIDENCE_INCOMPLETE`, `EVIDENCE_NOT_EVALUATED`,
  `EVIDENCE_SCOPE_UNKNOWN`, `EVIDENCE_DECLARATION_UNMET`,
  `INSTRUMENTATION_NOT_ACTIVATED` and witness findings. PASS carries an empty
  list; non-PASS decisions carry at least one code. Codes are additive and
  stable in meaning.

### Changed: reviewer surfaces disclose what was actually verified

- The CLI and JSON report expose the verifier-computed event audit and capture
  scope. The local viewer displays the audit basis and capture-scope details
  supplied by the CLI; it does not independently upgrade a verification
  verdict. The public browser verifier states that event completeness and
  capture scope are evaluated by the local CLI, not by a browser tab.
- EPI still cannot prove that every application action was captured. Direct
  HTTP calls, subprocesses and other paths that bypass installed
  instrumentation remain outside the observed boundary unless separately
  captured. Capture scope is a declaration and assessment, not omniscient
  coverage proof.

### Security: a manifest with a duplicate JSON key no longer verifies (red-team F-07)

- `epi verify`, the browser viewer (`crypto.js`) and epilabs.org/verify
  (`epi-verify-core.js`) refuse duplicate JSON keys at any depth. A duplicate
  key could otherwise produce different first-wins and last-wins views of the
  same signed manifest. `epi verify` exits 1.

### Docs and release metadata

- The operation identity, capture-scope, provenance and failure-code contracts
  are documented in the active EPI specification and the implementation RFC.
- The release updates the package/spec version to 4.12.0. Existing artifacts
  retain their original signed bytes and version.

