'use strict';

// ============================================================
//  EPI FORENSIC VIEWER — app.js
//  Loads injected JSON, renders all sections of the forensic
//  document. No frameworks. No external dependencies beyond
//  what viewer_assets.py inlines.
// ============================================================

// ── Utilities ────────────────────────────────────────────────

/** HTML-escape a value for innerHTML. Quotes too: some values go into an attribute. */
const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function esc(v) {
  return v == null ? '' : String(v).replace(/[&<>\u0022\u0027]/g, (c) => HTML_ESCAPES[c]);
}

/** A severity from the opened file, as a CSS class: one of ours, never the file's own text. */
function severityClass(v) {
  const s = String(v || 'medium').toLowerCase();
  return ['low', 'medium', 'high', 'critical'].includes(s) ? s : 'medium';
}

/**
 * Shorten redaction placeholders for display only.
 * `***REDACTED***:Email address:HMAC-SHA256:<64 hex>***` becomes
 * `[REDACTED: Email address]`. The sealed record is unchanged; callers keep
 * the full text available (for example as a tooltip).
 */
const REDACTION_PLACEHOLDER_RE = /\*{3}REDACTED\*{0,3}:([^:*\n]{1,60}):HMAC-SHA256:[0-9a-fA-F]*(?:\*{3}|\.{3})?/g;
function shortRedactions(v) {
  if (v == null) return '';
  return String(v).replace(REDACTION_PLACEHOLDER_RE, (_, label) => `[REDACTED: ${label.trim()}]`);
}

/** Truncate a string to maxLen, appending ellipsis if truncated. Display only — not the sealed record. */
function trunc(s, maxLen) {
  if (!s) return '';
  s = String(s);
  return s.length > maxLen ? s.slice(0, maxLen) + '…' : s;
}

/** Format an ISO timestamp as HH:MM:SS.mmm in UTC (the page says so; see renderEvidence). */
function fmtTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    const hh = String(d.getUTCHours()).padStart(2, '0');
    const mm = String(d.getUTCMinutes()).padStart(2, '0');
    const ss = String(d.getUTCSeconds()).padStart(2, '0');
    const ms = String(d.getUTCMilliseconds()).padStart(3, '0');
    return `${hh}:${mm}:${ss}.${ms}`;
  } catch (e) { return iso; }
}

/** Dates are shown in UTC and labelled: evidence must not depend on the
 *  reader's timezone, and an unlabelled local time is ambiguous. */
function fmtDate(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString('en-GB', {
      timeZone: 'UTC',
      year: 'numeric', month: 'short', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit',
      hour12: false
    }) + ' UTC';
  } catch (e) { return iso; }
}

/** Parse JSON from a script tag by id, return null on failure. */
function parseScriptTag(id) {
  try {
    const el = document.getElementById(id);
    if (!el) return null;
    const text = el.textContent.trim();
    if (!text || text === 'null' || text === '{}') return null;
    return JSON.parse(text);
  } catch (e) {
    console.warn(`[epi] Failed to parse #${id}:`, e);
    return null;
  }
}

/** Show/hide an element and its corresponding nav link. */
function showSection(sectionId, navId) {
  const sec = document.getElementById(sectionId);
  const nav = navId ? document.getElementById(navId) : null;
  if (sec) sec.classList.remove('hidden');
  if (nav) nav.classList.remove('hidden');
}

// ── Step Summarization ────────────────────────────────────────

/**
 * Tool calls a response contains, in any of the shapes EPI records.
 * An agent that decides by calling a tool has no text to summarise, so the
 * timeline has to show the call itself.
 */
function responseToolCalls(c) {
  const out = [];
  const seen = new Set();
  const push = (name, args) => {
    if (!name) return;
    let value = args;
    // Arguments arrive as a JSON string on the wire; decode for display.
    if (typeof value === 'string') {
      const trimmed = value.trim();
      if (trimmed.charAt(0) === '{' || trimmed.charAt(0) === '[') {
        try {
          value = JSON.parse(trimmed);
        } catch (e) {
          value = trimmed;
        }
      }
    }
    let rendered;
    try {
      rendered = JSON.stringify(value === undefined || value === null ? {} : value);
    } catch (e) {
      rendered = String(value);
    }
    const key = name + '\u0000' + rendered;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ name: String(name), args: rendered });
  };
  if (Array.isArray(c.tool_calls)) {
    c.tool_calls.forEach((tc) => push(tc.name || tc.function?.name, tc.arguments_parsed ?? tc.function?.arguments ?? tc.arguments));
  }
  if (Array.isArray(c.choices)) {
    c.choices.forEach((ch) => {
      const calls = ch && ch.message && ch.message.tool_calls;
      if (Array.isArray(calls)) calls.forEach((tc) => push(tc.function?.name || tc.name, tc.function?.arguments ?? tc.arguments));
    });
  }
  if (Array.isArray(c.tool_uses)) {
    c.tool_uses.forEach((tu) => push(tu.name, tu.input));
  }
  if (Array.isArray(c.content)) {
    c.content.forEach((b) => {
      if (b && b.type === 'tool_use') push(b.name, b.input);
    });
  }
  return out;
}

/** Content without EPI's own bookkeeping keys, for one-line previews. */
function withoutBookkeeping(c) {
  if (!c || typeof c !== 'object' || Array.isArray(c)) return c;
  const out = {};
  Object.keys(c).forEach((k) => {
    if (!k.startsWith('_epi_') && k !== '_caller_fields') out[k] = c[k];
  });
  return out;
}

/** True when the record was supplied by the caller (e.g. a sealed chat), not observed by EPI. */
function isCallerProvided(caseData) {
  const cap = caseData && caseData.capture_manifest;
  return !!(cap && cap.capture_path === 'caller_provided');
}

/**
 * Produce a human-readable one-liner for a step.
 * Covers all documented step kinds.
 */
function summarizeStep(step) {
  const kind = (step.kind || '').toLowerCase();
  const c = step.content || {};

  try {
    switch (kind) {
      case 'session.start': {
        const wn = c.workflow_name || c.name || 'unnamed';
        let s = `Session started: ${wn}`;
        if (Array.isArray(c.tags) && c.tags.length > 0) {
          s += ` · tags: ${c.tags.join(', ')}`;
        }
        return s;
      }

      case 'session.end': {
        const dur = c.duration_seconds != null ? c.duration_seconds : '?';
        const ok = c.success === true ? 'success' : (c.success === false ? 'error' : 'unknown');
        return `Completed in ${dur}s — ${ok}`;
      }

      case 'environment.captured': {
        const plat = c.platform || c.os || 'unknown platform';
        const py = c.python_version || c.python || '';
        return py ? `${plat} · Python ${py}` : plat;
      }

      case 'llm.request': {
        const model = c.model || c.engine || 'unknown model';
        const msgCount = Array.isArray(c.messages) ? c.messages.length : 1;
        return `Queried ${model} · ${msgCount} message${msgCount !== 1 ? 's' : ''}`;
      }

      case 'llm.response': {
        // Prefer output field, then choices[0].message.content, then content
        let text = c.output || '';
        if (!text && Array.isArray(c.choices) && c.choices[0]) {
          text = c.choices[0].message?.content || c.choices[0].text || '';
        }
        if (!text && typeof c.content === 'string') text = c.content;
        if (typeof text !== 'string') text = '';
        if (!text.trim()) {
          // No prose: the decision was a tool call, so show the call.
          const calls = responseToolCalls(c);
          if (calls.length) {
            return trunc(calls.map((call) => `Called ${call.name}(${trunc(call.args, 100)})`).join('; '), 200);
          }
        }
        return trunc(text, 200) || `Response from ${c.model || 'model'}`;
      }

      case 'tool.call': {
        const name = c.tool || c.name || c.tool_name || (c.agt_data && (c.agt_data.tool || c.agt_data.tool_name)) || 'unknown';
        const inputStr = JSON.stringify(c.input || c.tool_input || c.parameters || c.agt_data || {});
        return `Called ${name}(${trunc(inputStr, 100)})`;
      }

      case 'tool.response': {
        const result = typeof c.result === 'string'
          ? c.result
          : JSON.stringify(c.result || c.output || c);
        return `Returned: ${trunc(result, 180)}`;
      }

      case 'agent.decision': {
        const decision = String(c.decision || c.verdict || c.outcome || c.text || c.summary || '?').toUpperCase();
        const rationale = c.rationale || c.reasoning || c.reason || '';
        // Never present this as the final outcome: the agent recommends, a
        // person approves. The verdict box says the same (step 4.7.1).
        return `AI decision: ${decision}${rationale ? ' — ' + trunc(rationale, 160) : ''}`;
      }

      case 'agent.approval.request': {
        const action = c.action || c.request || JSON.stringify(c);
        return `Requested approval: ${trunc(String(action), 180)}`;
      }

      case 'agent.approval.response': {
        // The viewer has no approver registry: it can only say what KIND of
        // approval this step is, never that a human was verified (step 3c).
        const reviewer = c.reviewer || c.reviewed_by || 'a reviewer';
        const approved = c.approved === true || String(c.status || c.decision || '').toLowerCase() === 'approved';
        const action = c.action || '';
        const claimed = typeof c.claimed_approval_source === 'string' ? c.claimed_approval_source : '';
        const src = String(c.approval_source || 'raw_api_unverified');
        let label = 'Agent-reported';
        if (claimed) label = `Agent-reported (claimed ${claimed}; the gateway did not accept it)`;
        else if (src === 'gateway_link_unsigned') label = 'Gateway link click (not a signed approval)';
        else if (src === 'gateway_link_authenticated') label = 'Gateway link click by a logged-in user (not a signed approval)';
        else if (src === 'gateway_human') label = 'Gateway link click, older gateway (not a signed approval)';
        if (label === 'Agent-reported') {
          return `Agent-reported: ${reviewer} ${approved ? 'approved' : 'rejected'}${action ? ': ' + trunc(action, 140) : ''}`;
        }
        return `${label}${action ? ': ' + trunc(action, 140) : ''}`;
      }

      case 'approval.request':
        return `Asked a person: ${trunc(decisionQuestion(c), 180)}`;

      case 'approval.response': {
        const r = c.response || {};
        return `${r.approver || 'Someone'} ${decisionWord(r.decision)}${r.reason ? ': ' + trunc(r.reason, 160) : ''}`;
      }

      case 'approval.executed':
        if (c.auto) return 'Ran without a person (auto-approve was on)';
        return c.permission ? 'The AI did this alone, under a signed permission' : 'The approved action ran';

      case 'approval.blocked':
        return `Nothing ran: ${trunc(c.reason || 'it was stopped', 180)}`;

      case 'approval.args_mismatch':
        return 'Nothing ran: the values changed after the approval';

      case 'approval.ended':
        return `The permission to act alone was stopped: ${trunc(c.reason || 'no reason given', 160)}`;

      case 'approval.check':
        return `Planted test, to see if the person looks. What was wrong: ${trunc(c.what_was_wrong || 'not written down', 160)}`;

      case 'agent.run.start': {
        const agentType = c.agent_type || c.type || '';
        return `Agent run started${agentType ? ` (${agentType})` : ''}`;
      }

      case 'agent.run.end':
        return 'Agent run ended';

      case 'application.intake': {
        const appId = c.applicant_id || c.application_id || '?';
        const purpose = c.loan_purpose || c.purpose || '';
        const amount = c.loan_amount != null ? `$${Number(c.loan_amount).toLocaleString()}` : '';
        const parts = [appId, purpose, amount].filter(Boolean);
        return `Intake: ${parts.join(' · ')}`;
      }

      case 'credit.check': {
        const score = c.credit_score != null ? `score: ${c.credit_score}` : '';
        const dti = c.debt_to_income != null ? `DTI: ${c.debt_to_income}` : '';
        const result = c.result || c.status || '';
        const parts = [score, dti, result ? `Result: ${result}` : ''].filter(Boolean);
        return `Credit check — ${parts.join(' · ')}`;
      }

      case 'policy.check': {
        const ruleId = c.constraint || c.policy_ref || c.rule_id || c.control_id || c.id || c.matched_rule || c.policy_name || (c.agt_data && c.agt_data.policy_name) || (typeof c.rule === 'string' ? c.rule : '') || 'policy';
        const status = (c.result || c.status || c.policy_decision || c.outcome || '').toUpperCase() || 'NOTED';
        const ruleText = c.detail || (typeof c.rule === 'string' ? c.rule : '') || c.message || c.plain_english || '';
        return `Rule ${ruleId}: ${status}${ruleText ? ' — ' + trunc(ruleText, 120) : ''}`;
      }

      case 'source.record.loaded': {
        const recId = c.record_id || c.id || '?';
        const system = c.system || c.source || '?';
        return `Loaded record ${recId} from ${system}`;
      }

      case 'artifact.attached':
      case 'artifact.produced': {
        const name = c.filename || c.name || c.path || 'file';
        const sha = typeof c.sha256 === 'string' ? ` \u00b7 sha256 ${c.sha256.slice(0, 12)}\u2026` : '';
        const noteText = [c.text, c.description, c.caption].find((v) => typeof v === 'string' && v.trim());
        const note = noteText ? ` \u2014 ${noteText}` : '';
        return trunc(`${kind === 'artifact.produced' ? 'Produced' : 'Attached'} ${name}${sha}${note}`, 200);
      }

      default: {
        // Readable fallback: the step's own text when it has one; otherwise its
        // content minus the sealer's bookkeeping (_epi_capture, _epi_provenance),
        // which is shown in full when the row is expanded.
        if (typeof c.text === 'string' && c.text.trim()) return trunc(c.text, 200);
        return trunc(JSON.stringify(withoutBookkeeping(c)), 180);
      }
    }
  } catch (e) {
    return '(error summarizing step)';
  }
}

// ── Step Tone (heatmap color + kind label class) ──────────────

/**
 * Returns { htClass, kindClass } for a step.
 * htClass is used on heatmap ticks, kindClass on the ev-kind cell.
 */
function stepTone(step, awaitingReview = false) {
  const kind = (step.kind || '').toLowerCase();
  const c = step.content || {};
  const hasFault = c.fault || c.error || c.exception;

  if (hasFault) return { htClass: 'ht-fail', kindClass: 'ev-kind-fail' };

  switch (kind) {
    case 'llm.request':
    case 'llm.response':
      return { htClass: 'ht-llm', kindClass: 'ev-kind-llm' };

    case 'tool.call':
    case 'tool.response':
      return { htClass: 'ht-tool', kindClass: 'ev-kind-tool' };

    case 'policy.check': {
      const status = String(c.status || c.result || '').toLowerCase();
      if (status === 'triggered' || status === 'failed' || status === 'fail' || status === 'review_required') {
        return { htClass: 'ht-fail', kindClass: 'ev-kind-fail' };
      }
      return { htClass: 'ht-policy', kindClass: 'ev-kind-policy' };
    }

    case 'agent.decision': {
      const dec = String(c.decision || c.verdict || '').toUpperCase();
      // An AI decision that still needs a person is not a green outcome —
      // neither the step's own flag nor a later hand-off makes it approved.
      if (awaitingReview
        || c.review_required === true
        || String(c.review_required).toLowerCase() === 'true') {
        return { htClass: 'ht-warn', kindClass: 'ev-kind-warn' };
      }
      if (dec.includes('APPROVED') || dec.includes('APPROVE') || dec.includes('PASS') || dec.includes('ACCEPT')) {
        return { htClass: 'ht-pass', kindClass: 'ev-kind-pass' };
      }
      if (dec.includes('REJECT') || dec.includes('DENY') || dec.includes('FAIL') || dec.includes('DECLINE')) {
        return { htClass: 'ht-fail', kindClass: 'ev-kind-fail' };
      }
      return { htClass: 'ht-warn', kindClass: 'ev-kind-warn' };
    }

    case 'credit.check': {
      const result = String(c.result || c.status || '').toUpperCase();
      if (result === 'PASS' || result === 'PASSED') {
        return { htClass: 'ht-pass', kindClass: 'ev-kind-pass' };
      }
      if (result === 'FAIL' || result === 'FAILED') {
        return { htClass: 'ht-fail', kindClass: 'ev-kind-fail' };
      }
      return { htClass: 'ht-warn', kindClass: 'ev-kind-warn' };
    }

    case 'session.start':
    case 'session.end':
    case 'environment.captured':
      return { htClass: 'ht-gray', kindClass: 'ev-kind-gray' };

    default:
      return { htClass: 'ht-gray', kindClass: 'ev-kind-default' };
  }
}

// ── Data Loading ──────────────────────────────────────────────

/**
 * Load and normalize the case data from injected script tags.
 * Returns { cases: [], context: null } or null if nothing found.
 */
function loadData() {
  const rawCtx = parseScriptTag('epi-view-context');
  // Only treat as a real context if it has actual verification data
  const context = (rawCtx && (rawCtx.signature_valid != null || rawCtx.integrity_ok != null || rawCtx.facts))
    ? rawCtx : null;

  // Try new multi-case format first
  let preloaded = parseScriptTag('epi-preloaded-cases');
  if (preloaded && Array.isArray(preloaded.cases) && preloaded.cases.length > 0) {
    return { cases: preloaded.cases, context };
  }

  // Fall back to legacy epi-data format
  const legacy = parseScriptTag('epi-data');
  if (legacy) {
    // Wrap legacy format into the case shape
    const fakeCase = {
      source_name: legacy.manifest?.workflow_id || 'artifact',
      file_size: 0,
      archive_base64: null,
      manifest: legacy.manifest || {},
      steps: legacy.steps || [],
      analysis: legacy.analysis || null,
      policy: legacy.policy || null,
      policy_evaluation: legacy.policy_evaluation || null,
      review: legacy.review || null,
      environment: legacy.environment || null,
      integrity: legacy.integrity || null,
      signature: legacy.signature || null,
    };
    return { cases: [fakeCase], context };
  }

  return null;
}

// ── Section Renderers ─────────────────────────────────────────

/** § 0  Document Header */
function renderHeader(caseData, context) {
  const m = caseData.manifest || {};
  const steps = caseData.steps || [];

  // Resolve workflow name: session.start content > manifest > short UUID
  const sessionStart = steps.find(s => s.kind === 'session.start');
  const workflowName = sessionStart?.content?.workflow_name
    || m.goal  // fallback to goal as title if no workflow name
    || m.workflow_id?.slice(0, 8)
    || caseData.source_name?.slice(0, 8)
    || 'Unknown Artifact';

  const uuid = m.workflow_id || m.artifact_uuid || caseData.source_name || '—';
  const createdAt = m.created_at ? fmtDate(m.created_at) : '—';
  const container = m.container_format || 'unknown';
  const spec = m.spec_version || '—';
  // Seal-time producer version; fall back to spec_version for artifacts
  // sealed before producer_version existed.
  const producer = m.producer_version || m.spec_version || '—';

  const headerTitle = document.getElementById('header-title');
  headerTitle.textContent = shortRedactions(workflowName).replace(/_/g, ' ');
  if (shortRedactions(workflowName) !== String(workflowName)) headerTitle.title = String(workflowName);
  document.getElementById('header-uuid').textContent = 'UUID: ' + uuid;
  document.getElementById('meta-created').textContent = createdAt;
  document.getElementById('meta-container').textContent = container;
  document.getElementById('meta-spec').textContent = spec;
  const producerEl = document.getElementById('meta-producer');
  if (producerEl) producerEl.textContent = producer;
  document.getElementById('meta-steps').textContent = steps.length + ' step' + (steps.length !== 1 ? 's' : '');
  document.title = shortRedactions(workflowName) + ' — EPI Forensic Viewer';

  // Status pills
  const pillsEl = document.getElementById('header-pills');
  // Prefer the live check (done in this browser from the hashed bytes) over a
  // flag stored inside the same editable page — but the live check only
  // re-hashes the inner ZIP members. Envelope failures found server-side
  // (__envelope_header__ / __polyglot_viewer__: outer display-layer edits,
  // payload transplant, trailing bytes) leave inner hashes intact, so a live
  // inner-only pass must never upgrade a baked failure back to green.
  // Real life: a tampered outer viewer that flips APPROVE->REJECT renders the
  // attacker's text while inner hashes still match; `epi verify` reports
  // SEAL FAIL and the viewer must stay red.
  const hasLiveInt = context != null && typeof context.integrity_ok === 'boolean';
  const bakedFailed = !!(caseData.integrity && caseData.integrity.ok === false);
  // Authority: a verdict is only meaningful when it is bound to the signed
  // manifest. The host (epi view) injects an authoritative context; a live
  // in-page check is authoritative only when this page holds the signed
  // manifest bytes. A double-clicked polyglot file carries a display copy
  // only, so it must not paint green.
  const authoritative = !!(context && context.authoritative);
  const liveOk = hasLiveInt ? context.integrity_ok === true : null;
  const intOk = liveOk === null
    ? (authoritative ? caseData.integrity?.ok === true : false)
    : (liveOk && !bakedFailed);
  const intKnown = authoritative || (liveOk !== null);
  const intVerdict = intOk ? 'pass' : (intKnown ? 'fail' : 'gray');
  const intLabel = intOk
    ? 'INTEGRITY VERIFIED'
    : (intKnown
      ? 'INTEGRITY FAILED'
      : 'INTEGRITY NOT VERIFIED HERE — run epi verify');
  // Prefer live context sig_valid, but only when it's been explicitly set.
  // An empty/missing context must not override the preloaded case payload.
  const hasLiveSig = context != null && Object.prototype.hasOwnProperty.call(context, 'signature_valid');
  const sigValid = hasLiveSig ? context.signature_valid : (authoritative ? caseData.signature?.valid : null);
  const sigVerified = sigValid === true;

  pillsEl.innerHTML = '';

  const intPill = document.createElement('span');
  intPill.className = 'pill ' + intVerdict;
  intPill.innerHTML = `<span class="pill-dot"></span>${intLabel}`;
  if (!intKnown) {
    intPill.title =
      'This viewer does not hold the signed manifest bytes, so it cannot verify this file. ' +
      'Verify offline with: epi verify <file>.epi --policy strict';
  }
  pillsEl.appendChild(intPill);

  const sigPill = document.createElement('span');
  if (sigValid == null) {
    sigPill.className = 'pill gray';
    sigPill.innerHTML = `<span class="pill-dot"></span>SIGNATURE NOT VERIFIED`;
  } else if (sigVerified) {
    sigPill.className = 'pill pass';
    sigPill.innerHTML = `<span class="pill-dot"></span>SIGNATURE VALID`;
  } else {
    const hasManifestSig = !!(caseData.manifest && caseData.manifest.signature);
    sigPill.className = hasManifestSig ? 'pill fail' : 'pill warn';
    sigPill.innerHTML = hasManifestSig
      ? `<span class="pill-dot"></span>SIGNATURE INVALID`
      : `<span class="pill-dot"></span>UNSIGNED`;
  }
  pillsEl.appendChild(sigPill);

  // "Not verified here" is a neutral state, not a failure: say what it means
  // and how to get a real check, right where the reader sees the grey pills.
  const oldHelp = document.getElementById('verify-help');
  if (oldHelp) oldHelp.remove();
  if (!intKnown && pillsEl.parentNode) {
    const help = document.createElement('div');
    help.id = 'verify-help';
    help.setAttribute('role', 'note');
    help.style.cssText = 'margin:8px 0 0 0; font-size:14px; line-height:1.5; color:var(--text-muted);';
    help.textContent = 'Not a failure: this page travels inside the file, so it cannot check itself. ' +
      'To check the file, save it and drop it on epilabs.org/verify, or run: epi verify <file>.epi';
    pillsEl.parentNode.insertBefore(help, pillsEl.nextSibling);
  }

  // A valid signature proves the file is unchanged since *this key* signed it.
  // It does not say who holds the key: anyone can generate a key and sign
  // fabricated content. This page cannot check a trust list, so say so.
  if (sigVerified) {
    const signerPill = document.createElement('span');
    signerPill.className = 'pill warn';
    signerPill.innerHTML = `<span class="pill-dot"></span>SIGNER NOT VERIFIED`;
    signerPill.title = 'The signature proves the file was not changed after this key signed it. ' +
      'It does not prove who holds the key. Confirm the signer offline: epi verify <file>.epi --policy strict ' +
      '(after `epi keys trust`).';
    pillsEl.appendChild(signerPill);
  }

  // Who signed in when this was sealed. The claim lives in the signed
  // environment.json, so it is shown only when the file verified; a file that
  // failed integrity or signature must not get to display a name. It is the
  // sealing server's statement, not Claude's or ChatGPT's, and says so.
  const sealer = caseData.sealed_identity;
  if (sealer && sealer.verified === true && intOk && sigVerified) {
    const who = typeof sealer.email === 'string' && sealer.email
      ? sealer.email
      : (typeof sealer.username === 'string' && sealer.username
        ? '@' + sealer.username
        : 'account ' + String(sealer.account_id || '').slice(0, 8));
    const idPill = document.createElement('span');
    idPill.className = 'pill gray';
    const idDot = document.createElement('span');
    idDot.className = 'pill-dot';
    idPill.appendChild(idDot);
    idPill.appendChild(document.createTextNode('SIGNED IN AS ' + who + ' (via ' +
      String(sealer.verified_by || 'identity provider').replace(/^https?:\/\//, '') + ')'));
    idPill.title = String(sealer.statement || '') + ' To rely on it, trust the sealing server\'s signer ' +
      'for this file: epi keys trust <file>.epi';
    pillsEl.appendChild(idPill);
  }

  // Human review status pill
  const humanReview = normalizeReview(caseData.review || caseData);
  if (humanReview) {
    const reviewPill = document.createElement('span');
    const rs = humanReview.status;
    // A signed approval entry is only green when the verifier confirmed it;
    // the viewer itself cannot check an approver registry.
    const approval = approvalState(context);
    const humanConfirmed = approval.kind === 'verified' || approval.kind === 'denied';
    if (humanReview.is_approval_entry && !humanConfirmed) {
      let label = 'APPROVAL RECORDED (NOT VERIFIED HERE)';
      let cls = 'pill warn';
      if (approval.kind === 'untrusted') {
        label = 'SIGNED — APPROVER NOT TRUSTED HERE';
      } else if (approval.kind === 'invalid') {
        label = 'APPROVAL SIGNATURE DOES NOT VERIFY';
        cls = 'pill fail';
      } else if (approval.kind === 'agent_signed') {
        label = 'NOT A HUMAN APPROVAL';
      } else if (approval.kind === 'partial') {
        label = 'PARTLY SIGNED — WAITING';
      }
      reviewPill.className = cls;
      reviewPill.innerHTML = `<span class="pill-dot"></span>${label}`;
    } else {
      if (rs === 'approved') {
        reviewPill.className = 'pill pass';
      } else if (rs === 'rejected') {
        reviewPill.className = 'pill fail';
      } else {
        reviewPill.className = 'pill warn';
      }
      reviewPill.innerHTML = `<span class="pill-dot"></span>REVIEW ${esc(rs.toUpperCase())}`;
    }
    pillsEl.appendChild(reviewPill);
  }

  // Risk level pill
  const pe = caseData.policy_evaluation || {};
  const analysis = caseData.analysis || {};
  const riskLevel = pe.risk_level || analysis.risk_level || null;
  if (riskLevel) {
    const rl = String(riskLevel).toLowerCase();
    const riskPill = document.createElement('span');
    let riskClass = 'warn';
    if (rl === 'high' || rl === 'critical') riskClass = 'fail';
    if (rl === 'low') riskClass = 'pass';
    riskPill.className = 'pill ' + riskClass;
    riskPill.innerHTML = `<span class="pill-dot"></span>RISK ${esc(String(riskLevel).toUpperCase())}`;
    pillsEl.appendChild(riskPill);
  }
}


/** Order-insensitive deep equality for parsed JSON values. */
function epiDeepEqual(a, b) {
  if (a === b) return true;
  if (typeof a !== typeof b || a === null || b === null || typeof a !== 'object') return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (!epiDeepEqual(a[i], b[i])) return false;
    return true;
  }
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  for (const k of ka) {
    if (!Object.prototype.hasOwnProperty.call(b, k) || !epiDeepEqual(a[k], b[k])) return false;
  }
  return true;
}


/** RFC 8785 (JCS) canonical JSON for already-parsed values. Throws if a value
 *  cannot be represented exactly (so a check is skipped, never guessed). */
function epiJcs(v) {
  if (v === null) return 'null';
  switch (typeof v) {
    case 'string': return JSON.stringify(v);
    case 'boolean': return v ? 'true' : 'false';
    case 'number':
      if (!Number.isFinite(v)) throw new Error('non-finite number');
      if (Number.isInteger(v) && !Number.isSafeInteger(v)) throw new Error('integer beyond 2^53');
      return JSON.stringify(v);
    case 'object': {
      if (Array.isArray(v)) return '[' + v.map(epiJcs).join(',') + ']';
      const keys = Object.keys(v).sort();
      return '{' + keys.map((k) => JSON.stringify(k) + ':' + epiJcs(v[k])).join(',') + '}';
    }
    default: throw new Error('unsupported value');
  }
}

/** Mirror of epi_core.serialize.canonical_format_for: which canonical form a
 *  spec_version was signed with. The browser only recomputes the current one. */
function epiCanonicalFormat(spec) {
  const parts = String(spec == null ? '' : spec).replace(/^v+/, '').split('.');
  if (!/^\d+$/.test(parts[0] || '')) return 'cbor';
  const major = parseInt(parts[0], 10);
  if (major <= 1) return 'cbor';
  let minor = 0;
  let patch = 0;
  try {
    if (parts.length > 1 && parts[1]) {
      if (!/^\d+$/.test(parts[1])) throw new Error('bad minor');
      minor = parseInt(parts[1], 10);
    }
    const tok = (parts.length > 2 ? parts[2] : '0').split('-')[0];
    patch = /^\d+$/.test(tok) ? parseInt(tok, 10) : 0;
  } catch (e) { minor = 0; patch = 0; }
  const cur = [major, minor, patch];
  const jcs = [4, 4, 1];
  for (let i = 0; i < 3; i++) {
    if (cur[i] < jcs[i]) return 'legacy';
    if (cur[i] > jcs[i]) return 'jcs';
  }
  return 'jcs';
}

/** Step timestamp exactly as the signing preimage normalizes it: UTC, whole
 *  seconds, naive values read as UTC (the recorder's convention). */
function epiNormStepTime(ts) {
  if (typeof ts !== 'string') throw new Error('timestamp is not a string');
  let s = ts.trim().replace(/^(\d{4}-\d\d-\d\d) (?=\d)/, '$1T');
  if (!/(z|[+-]\d\d:?\d\d)$/i.test(s)) s += 'Z';
  const d = new Date(s);
  if (isNaN(d.getTime())) throw new Error('unparseable timestamp');
  return d.toISOString().slice(0, 19) + 'Z';
}

/** The dict a step's prev_hash commits to: every StepModel field except the two
 *  derived labels (source_type, verification_class), absent optionals as null. */
function epiStepHashDict(st) {
  if (st == null || typeof st !== 'object' || !Number.isInteger(st.index) || typeof st.kind !== 'string') {
    throw new Error('step is missing index/kind');
  }
  const opt = (x) => (x === undefined ? null : x);
  return {
    index: st.index,
    timestamp: epiNormStepTime(st.timestamp),
    kind: st.kind,
    content: st.content === undefined || st.content === null ? {} : st.content,
    trace_id: opt(st.trace_id),
    span_id: opt(st.span_id),
    parent_span_id: opt(st.parent_span_id),
    prev_hash: opt(st.prev_hash),
    governance: opt(st.governance),
  };
}

/** Recompute the prev_hash chain in this browser. Returns
 *  {status: 'ok'|'broken'|'none'|'unchecked', reason?, links?}. Anything the
 *  browser cannot recompute exactly is 'unchecked' -- never reported as OK. */
async function epiVerifyStepChain(steps, specVersion) {
  if (epiCanonicalFormat(specVersion) !== 'jcs') {
    return { status: 'unchecked', reason: 'This file uses an older canonical format that the browser does not recompute. Run: epi verify <file>.epi' };
  }
  if (!Array.isArray(steps) || steps.length === 0) return { status: 'ok', links: 0 };
  const isLink = (h) => h !== undefined && h !== null && h !== 'CHAIN_START';
  const genesisOk = !isLink(steps[0].prev_hash);
  if (steps.length === 1) {
    return genesisOk ? { status: 'ok', links: 0 }
      : { status: 'broken', reason: 'step 1: invalid genesis marker (expected CHAIN_START)' };
  }
  if (!steps.some((s) => isLink(s.prev_hash)) && !steps.some((s) => s.prev_hash === 'CHAIN_START')) {
    return { status: 'none', reason: 'No step carries a prev_hash link (older artifact); there is no chain to check.' };
  }
  const breaks = [];
  if (!genesisOk) breaks.push('step 1: invalid genesis marker (expected CHAIN_START)');
  try {
    for (let i = 1; i < steps.length; i++) {
      const claimed = steps[i].prev_hash;
      if (!isLink(claimed)) {
        breaks.push('step ' + (i + 1) + ': chain restarted with a genesis marker (possible truncation)');
        continue;
      }
      const expected = await sha256Hex(new TextEncoder().encode(epiJcs(epiStepHashDict(steps[i - 1]))));
      if (claimed !== expected) breaks.push('step ' + (i + 1) + ': prev_hash does not match the previous step');
    }
  } catch (e) {
    return { status: 'unchecked', reason: 'The browser could not recompute this chain exactly (' + (e && e.message ? e.message : e) + '). Run: epi verify <file>.epi' };
  }
  return breaks.length ? { status: 'broken', reason: breaks[0], breaks } : { status: 'ok', links: steps.length - 1 };
}

/** Port of epi verify's step-sequence audit: every tool call, model request and
 *  approval request has a matching response. This is NOT a claim that the
 *  record captured everything -- it only finds calls that never got an answer. */
function epiAuditSequence(steps) {
  const gaps = [];
  const toolCalls = [];
  const llmReqs = [];
  const preCommits = [];
  const approvals = [];
  const removeLastMatch = (list, key) => {
    for (let i = list.length - 1; i >= 0; i--) {
      if (list[i][1] === key) { list.splice(i, 1); return true; }
    }
    return false;
  };
  (steps || []).forEach((s, pos) => {
    const kind = s.kind || '';
    const c = s.content || {};
    const idx = Number.isInteger(s.index) ? s.index : pos;
    if (kind === 'tool.call') {
      toolCalls.push([idx, c.call_id === undefined ? null : c.call_id]);
    } else if (kind === 'tool.response') {
      let matched = false;
      if (c.call_id !== undefined && c.call_id !== null) matched = removeLastMatch(toolCalls, c.call_id);
      if (!matched && toolCalls.length) toolCalls.shift();
    } else if (kind === 'llm.pre_commit') {
      preCommits.push([idx, s.span_id === undefined ? null : s.span_id]);
    } else if (kind === 'llm.request') {
      llmReqs.push([idx, s.span_id === undefined ? null : s.span_id]);
    } else if (kind === 'llm.response' || kind === 'llm.error') {
      let matched = false;
      if (s.span_id !== undefined && s.span_id !== null) matched = removeLastMatch(llmReqs, s.span_id);
      if (!matched && llmReqs.length) llmReqs.shift();
      if (preCommits.length) preCommits.shift();
    } else if (kind === 'agent.approval.request') {
      approvals.push([idx, c.action === undefined ? null : c.action, c.approval_id]);
    } else if (kind === 'agent.approval.response') {
      let matched = false;
      if (c.action !== undefined && c.action !== null) matched = removeLastMatch(approvals, c.action);
      if (!matched && approvals.length) approvals.shift();
    }
  });
  toolCalls.forEach(([i]) => gaps.push('tool.call at step ' + (i + 1) + ' has no matching tool.response'));
  preCommits.forEach(([i]) => gaps.push('llm.pre_commit at step ' + (i + 1) + ' was committed but no response arrived'));
  llmReqs.forEach(([i]) => gaps.push('llm.request at step ' + (i + 1) + ' has no matching response or error'));
  // An agent never answers its own request: the answer is signed after sealing
  // and lies beside the steps. So an open request is not a lost response.
  const open = approvals.map(([i, a, id]) => ({ step: i + 1, action: a, approval_id: id === undefined ? null : id }));
  return { ok: gaps.length === 0 && open.length === 0, gaps, open };
}

/**
 * Client-side verification for standalone / export-html viewers.
 * Uses embedded archive_base64 (when present) + verifyManifestSignature from crypto.js.
 * Never punts with a message telling users to open a different tool.
 */
async function verifyCaseInBrowser(caseData) {
  const result = {
    signature_valid: null,
    integrity_ok: null,
    signature_reason: null,
    integrity_reason: null,
    client_verified: false,
    authoritative: false,
  };
  if (!caseData || typeof caseData !== 'object') return result;

  // ── Locate the authoritative manifest bytes ──
  // A verdict is only worth something if it is bound to the manifest the
  // Ed25519 signature actually covers. The polyglot `.epi` page (the one a
  // human opens by double-clicking) carries a pack-time COPY of the manifest
  // inside itself: the archive's manifest.json is re-signed after the viewer
  // is generated, so the baked copy is a different, stale pre-image — and it
  // is editable by whoever holds the file.
  //
  // Re-hashing the baked members against the baked file_manifest is therefore
  // self-consistent by construction and proves nothing. The authoritative
  // manifest is available only when this page holds the archive (export-html,
  // browser Sign & seal) or the manifest member itself.
  let zip = null;
  let zipUnavailable = false;
  if (caseData.archive_base64) {
    if (typeof JSZip !== 'undefined') {
      try {
        zip = await JSZip.loadAsync(base64ToUint8Array(caseData.archive_base64));
      } catch (zipErr) {
        zipUnavailable = true;
      }
    } else {
      zipUnavailable = true; // cannot open the embedded archive
    }
  }

  let rawManifestText = null;       // exact bytes of manifest.json
  let authoritativeManifest = null; // parsed manifest
  let manifestIsAuthoritative = false;
  if (zip) {
    try {
      const mEntry = zip.file('manifest.json');
      if (mEntry) {
        const mBytes = await mEntry.async('uint8array');
        rawManifestText = new TextDecoder('utf-8').decode(mBytes);
        authoritativeManifest = JSON.parse(rawManifestText);
        // These are the bytes the Ed25519 signature covers.
        manifestIsAuthoritative = true;
      }
    } catch (mErr) {
      authoritativeManifest = null;
      rawManifestText = null;
    }
  }
  if (!rawManifestText && caseData.files && caseData.files['manifest.json']) {
    // The manifest member embedded in this page. Decode as UTF-8, NEVER with a
    // bare atob(): atob() is Latin-1, so any non-ASCII character in signed
    // metadata (an em dash in the goal) changed the hashed bytes and showed a
    // valid signature as INVALID.
    //
    // It is NOT a source of authority. In the polyglot page this is the
    // pack-time copy taken before the archive's manifest.json was re-signed —
    // a different, stale pre-image (different signature, different
    // file_manifest) — and the whole page is editable by whoever holds the
    // file. The check below is a diagnostic only; it never drives a verdict.
    try {
      rawManifestText = new TextDecoder('utf-8').decode(base64ToUint8Array(caseData.files['manifest.json']));
      authoritativeManifest = JSON.parse(rawManifestText);
    } catch (mErr2) {
      authoritativeManifest = null;
      rawManifestText = null;
    }
  }

  // Only a check bound to the signed manifest may drive a verdict.
  result.authoritative = manifestIsAuthoritative;

  // The manifest every check below works from: the authoritative one when we
  // have it, otherwise the baked copy (display only).
  const manifest = authoritativeManifest || (caseData.manifest || {});
  const hasSig = !!(manifest.signature || (caseData.signature && caseData.signature.present));

  // ── Signature (Ed25519 over canonical manifest hash) ──
  // Pass raw manifest JSON text so the verifier re-encodes numbers/strings
  // per JCS exactly like Python's rfc8785 (900.0 hashes as "900").
  // Decode as UTF-8, not Latin-1: bare atob() turns every non-ASCII character
  // (an em dash, an accent, a checkmark in the goal) into mojibake, which
  // changes the signed bytes and showed a valid signature as INVALID.
  if (typeof globalThis.verifyManifestSignature === 'function' && manifest.signature) {
    if (!rawManifestText) {
      // No signed manifest bytes in this view. Do NOT fall back to
      // canonicalising the baked copy — that would verify a stale pre-image
      // that the shipped signature does not cover, and paint a false green.
      result.signature_valid = null;
      result.signature_reason =
        'This page carries a display copy of the manifest, not the signed one, so it cannot ' +
        'check the signature here. Verify offline with: epi verify <file>.epi';
    } else {
      try {
        const vr = await globalThis.verifyManifestSignature(manifest, rawManifestText);
        result.signature_valid = vr && vr.valid === true;
        result.signature_reason = (vr && vr.reason) || null;
        result.client_verified = true;
      } catch (e) {
        result.signature_valid = false;
        result.signature_reason = e && e.message ? e.message : String(e);
        result.client_verified = true;
      }
    }
  } else if (!manifest.signature && !hasSig) {
    result.signature_valid = false;
    result.signature_reason = 'No signature in manifest';
    result.client_verified = true;
  }

  // ── Integrity (member hashes from archive_base64 or files{}) ──
  // The page shows evidence from a baked-in `steps` array, but only the hashed
  // members are cryptographically bound to the signed manifest. So the shown
  // steps must be derived from, or checked against, the hashed steps.jsonl,
  // and a member that cannot be checked must never count as verified.
  try {
    const fm = manifest.file_manifest || {};
    const names = Object.keys(fm);
    if (names.length > 0) {
      const mismatches = [];
      const unchecked = [];
      let checked = 0;
      let stepsBytes = null;
      let envBytes = null;
      for (const name of names) {
        const expected = String(fm[name] || '').toLowerCase();
        if (!expected) continue;
        let bytes = null;
        if (zip) {
          const entry = zip.file(name);
          if (!entry) {
            mismatches.push(name);
            continue;
          }
          bytes = await entry.async('uint8array');
        } else if (caseData.files && caseData.files[name]) {
          bytes = base64ToUint8Array(caseData.files[name]);
        } else {
          unchecked.push(name); // cannot check this member offline
          continue;
        }
        const got = await sha256Hex(bytes);
        if (got !== expected) {
          mismatches.push(name);
        } else {
          checked += 1;
          if (name === 'steps.jsonl') stepsBytes = bytes;
          if (name === 'environment.json') envBytes = bytes;
        }
      }
      result.checked = checked;
      result.mismatches = mismatches;
      result.unchecked = unchecked;

      // Who sealed it is read only from the bytes that were hashed above, never
      // from the editable copy baked into this page.
      caseData.sealed_identity = null;
      if (envBytes && mismatches.length === 0) {
        try {
          const envSealed = JSON.parse(new TextDecoder('utf-8').decode(envBytes));
          caseData.sealed_identity = (envSealed && envSealed.sealer_identity) || null;
        } catch (envErr) {
          caseData.sealed_identity = null;
        }
      }

      if (mismatches.length > 0) {
        result.integrity_ok = false;
        result.integrity_reason = 'Hash mismatch: ' + mismatches.slice(0, 5).join(', ');
        result.client_verified = true;
      } else if (fm['steps.jsonl'] && !stepsBytes) {
        // The evidence on screen cannot be tied to the signed hash.
        result.integrity_ok = false;
        result.integrity_reason = zipUnavailable
          ? 'The embedded archive could not be opened, so the evidence shown is unverified.'
          : 'steps.jsonl is not available in this viewer, so the evidence shown is unverified.';
        result.client_verified = true;
      } else if (stepsBytes) {
        // Show what was hashed. If the page was carrying a different copy,
        // that is tampering with the display layer: say so and show the real one.
        let sealed = null;
        try {
          const text = new TextDecoder('utf-8').decode(stepsBytes);
          sealed = text.split('\n').filter((l) => l.trim()).map((l) => JSON.parse(l));
        } catch (parseErr) {
          result.integrity_ok = false;
          result.integrity_reason = 'steps.jsonl matches its hash but is not valid JSON lines.';
          result.client_verified = true;
        }
        if (sealed) {
          if (!epiDeepEqual(sealed, caseData.steps || [])) {
            result.integrity_ok = false;
            result.display_mismatch = true;
            result.integrity_reason =
              'The evidence this page displayed does not match the sealed steps.jsonl. ' +
              'The page was altered; the sealed steps are shown instead.';
          } else {
            result.integrity_ok = true;
          }
          caseData.steps = sealed;
          result.client_verified = true;
          // Recompute from the hashed bytes, never from baked flags.
          result.chain = await epiVerifyStepChain(sealed, manifest.spec_version);
          result.sequence = epiAuditSequence(sealed);
          if (result.chain.status === 'broken') {
            result.integrity_ok = false;
            result.integrity_reason = 'The step hash-chain is broken: ' + result.chain.reason;
          }
        }
      } else if (zip || (caseData.files && Object.keys(caseData.files).length > 0)) {
        result.integrity_ok = true;
        result.client_verified = true;
      }
    }
  } catch (e) {
    // Could not check: never fall back to a flag stored inside the same page.
    result.integrity_ok = false;
    result.integrity_reason = 'Integrity could not be verified in this viewer: ' +
      (e && e.message ? e.message : String(e));
    result.client_verified = true;
  }

  // Only a check bound to the signed manifest may produce a verdict. Without
  // the authoritative manifest bytes, the members and the manifest this page
  // can see are both baked into this same editable file, so any result is
  // self-consistent by construction — report "not verifiable here" instead of
  // a verdict. A flag stored inside this page proves nothing.
  if (!result.authoritative) {
    result.integrity_ok = null;
    result.integrity_reason =
      'This page carries a display copy of the evidence, not the sealed bytes, so it cannot ' +
      'verify integrity here. Verify offline with: epi verify <file>.epi';
    result.client_verified = false;
  }

  // Envelope authority: this live check only re-hashes inner ZIP members, so
  // it cannot clear a server-side envelope verdict. Outer display-layer edits
  // (polyglot viewer HTML), header transplants and payload-hash failures keep
  // inner hashes intact — `epi verify` reports them via __envelope_header__ /
  // __polyglot_viewer__ mismatches. Never upgrade baked failure to green.
  if (caseData.integrity && caseData.integrity.ok === false) {
    const bakedMis = Array.isArray(caseData.integrity.mismatches)
      ? caseData.integrity.mismatches
      : [];
    const envMis = bakedMis.filter(
      (m) => typeof m === 'string' && m.indexOf('__') === 0
    );
    result.integrity_ok = false;
    const prev = Array.isArray(result.mismatches) ? result.mismatches : [];
    result.mismatches = Array.from(new Set(prev.concat(envMis)));
    if (envMis.length > 0) {
      result.integrity_reason =
        'Sealed file was altered after sealing (' + envMis.join(', ') +
        '). The evidence shown is the sealed copy; do not trust the file. Run: epi verify.';
    } else if (!result.integrity_reason) {
      result.integrity_reason =
        'Sealed file failed verification. Run: epi verify.';
    }
    result.client_verified = true;
  }

  return result;
}

/** § 1  Trust & Integrity */
function renderIntegrity(caseData, context) {
  const m = caseData.manifest || {};
  const integrity = caseData.integrity || {};
  const sig = caseData.signature || {};

  // Integrity indicator — prefer live client context, but fail closed:
  // a baked envelope failure (__envelope_header__ / __polyglot_viewer__)
  // survives a live inner-only pass (see renderHeader). Missing data is
  // NOT verified — never default to green.
  //
  // Authority: a verdict is only meaningful when it is bound to the signed
  // manifest. The host (epi view) injects an authoritative context; a live
  // in-page check counts only when this page holds the signed manifest
  // bytes. A double-clicked polyglot file carries a display copy only, so
  // it gets a neutral "not verified here" — never green, never red.
  const intEl = document.getElementById('ind-integrity');
  const authoritative = !!(context && context.authoritative);
  const bakedFailed = integrity.ok === false;
  let intOk;
  let intKnown;
  if (context && typeof context.integrity_ok === 'boolean') {
    intOk = context.integrity_ok === true && !bakedFailed;
    intKnown = true;
  } else if (authoritative) {
    intOk = integrity.ok === true;
    intKnown = true;
  } else {
    intOk = false;
    intKnown = false;
  }
  if (bakedFailed) {
    // Fail closed: a baked failure is never downgraded to "not verified".
    intKnown = true;
    intOk = false;
  }
  if (intKnown && intOk) {
    intEl.textContent = 'VERIFIED';
    intEl.className = 'indicator verified';
    intEl.title = 'File integrity verified — this measures whether the sealed record has been altered since sealing. It does not verify that the recording process captured every action the agent actually took.';
  } else if (!intKnown) {
    intEl.textContent = 'NOT VERIFIED HERE — run epi verify';
    intEl.className = 'indicator unverified';
    intEl.title = 'This viewer does not hold the signed manifest bytes, so it cannot verify this file. ' +
      'Verify offline with: epi verify <file>.epi --policy strict';
  } else {
    intEl.textContent = 'COMPROMISED';
    intEl.className = 'indicator failed';
    if (context && context.integrity_reason) intEl.title = context.integrity_reason;
  }

  // Signature indicator — prefer live client crypto; never punt to another tool
  const sigEl = document.getElementById('ind-signature');
  let resolvedSigValid;
  if (context && Object.prototype.hasOwnProperty.call(context, 'signature_valid')) {
    resolvedSigValid = context.signature_valid;
  } else if (authoritative && sig && typeof sig.valid === 'boolean') {
    resolvedSigValid = sig.valid;
  } else {
    resolvedSigValid = null;
  }

  if (resolvedSigValid === true) {
    sigEl.textContent = 'VALID';
    sigEl.className = 'indicator verified';
    sigEl.style.fontSize = '';
    if (context && context.signature_reason) sigEl.title = context.signature_reason;
  } else if (resolvedSigValid === false) {
    const unsigned = !m.signature && !(sig && (sig.signer || sig.reason));
    sigEl.textContent = unsigned ? 'UNSIGNED' : 'INVALID';
    sigEl.className = 'indicator failed';
    sigEl.style.fontSize = '';
    if (context && context.signature_reason) sigEl.title = context.signature_reason;
    else if (sig && sig.reason) sigEl.title = sig.reason;
  } else {
    sigEl.textContent = 'NOT VERIFIED';
    sigEl.className = 'indicator unverified';
    sigEl.style.fontSize = '';
    sigEl.title = 'Client-side signature verification was not available in this environment.';
  }

  // Identity
  const idEl = document.getElementById('ind-identity');
  const did = m.governance?.did || context?.identity?.did || '';
  const orgRoot = (m.governance && m.governance.org_root) || '';
  const pubkey = m.public_key ? m.public_key.slice(0, 16) : '';
  const signer = context?.signer || context?.identity?.name || '';
  if (did) {
    // Written by whoever signed the file; the browser does not verify it.
    idEl.textContent = 'claims ' + did + ' (unverified)';
    idEl.className = 'indicator unknown';
    idEl.style.fontSize = '11px';
    idEl.title = 'This identifier is stated inside the file by its signer. The browser does not verify it. ' +
      'Confirm offline with epi verify.';
  } else if (orgRoot) {
    // Named org root only — the browser never verifies a bundle, so this is
    // deliberately NOT green. Confirm offline:
    //   epi org bundle verify file.epi org-bundle.json
    idEl.textContent = 'org ' + String(orgRoot).slice(0, 16) + '...';
    idEl.className = 'indicator unknown';
    idEl.style.fontSize = '12px';
    idEl.title = 'Org root named by this artifact (unverified in browser). Confirm offline: epi org bundle verify file.epi org-bundle.json';
  } else if (pubkey) {
    idEl.textContent = pubkey + '...';
    idEl.className = 'indicator unknown';
    idEl.style.fontSize = '12px';
    // Show the signer the way every other EPI surface does: the key
    // fingerprint, the same value `epi keys trust --fingerprint` takes. Only a
    // label for the key in this file; the page still verifies nothing.
    keyFingerprint(m.public_key).then((fp) => {
      if (!fp || idEl.textContent !== pubkey + '...') return;
      idEl.textContent = 'key ' + fp;
      // Exactly as `epi keys trust --fingerprint` prints it, so they compare.
      idEl.style.textTransform = 'none';
      idEl.title = 'Fingerprint of the signing key in this file (as used by epi keys trust). ' +
        'It names the key, not a person, and this page does not check it.';
    }).catch(() => {});
  } else {
    idEl.textContent = signer || '(unsigned)';
    idEl.className = 'indicator unknown';
    idEl.style.fontSize = '12px';
  }

  // T4-S1: signer-not-confirmed caveat when the key is valid but not pinned.
  const signerNotConfirmedRow = document.getElementById('ind-signer-not-confirmed');
  const signerNotConfirmedText = document.getElementById('ind-signer-not-confirmed-text');
  if (signerNotConfirmedRow && signerNotConfirmedText) {
    const signerNotConfirmed = context?.facts?.signer_not_confirmed;
    const pinSource = context?.identity?.pin_source || 'none';
    const isLocal = context?.identity?.status === 'LOCAL';
    if (signerNotConfirmed === true) {
      const msg = isLocal
        ? 'Signer not confirmed: this key is on this computer but not org-pinned. Pin it with epi keys trust if you obtained it from the sender another way.'
        : 'Signer not confirmed: this key isn\u2019t one you\u2019ve pinned. Pin it with epi keys trust if you got it from the sender another way.';
      signerNotConfirmedText.textContent = '\u26A0\uFE0F ' + msg;
      signerNotConfirmedRow.style.display = '';
    }
  }

  // Diagnostic matrix -- every line says whether it was computed in this page.
  // A file-integrity PASS is shown only when this page actually hashed the
  // members against the signed manifest (authoritative), or the host injected a
  // byte-bound result. A double-clicked polyglot carries an editable display
  // copy, so it must never show a green "N checked / 0 mismatches" it did not
  // compute — it says "not verified here" instead.
  const checked = integrity.checked || 0;
  const mismatches = Array.isArray(integrity.mismatches) ? integrity.mismatches.length : 0;
  const listed = Object.keys(m.file_manifest || {}).length;
  const unchecked = Array.isArray(integrity.unchecked) ? integrity.unchecked : [];
  const integrityComputed = authoritative || integrity.computed === true;

  const filesEl = document.getElementById('diag-files');
  if (integrity.ok === false) {
    // Fail closed: a known failure is never downgraded to "not verified".
    let txt = `${checked} checked / ${mismatches} mismatch${mismatches !== 1 ? 'es' : ''}`;
    if (listed > 0 && listed > checked + mismatches) {
      txt += ` · ${listed - checked - mismatches} of ${listed} listed files not checkable here`;
    }
    filesEl.textContent = txt;
    filesEl.className = 'diag-status flagged';
    filesEl.title = unchecked.length
      ? 'Not checkable inside this page: ' + unchecked.join(', ') + '. Check them with: epi verify <file>.epi'
      : 'Sealed file failed verification. Run: epi verify <file>.epi';
  } else if (integrityComputed && (checked > 0 || mismatches > 0)) {
    let txt = `${checked} checked / ${mismatches} mismatch${mismatches !== 1 ? 'es' : ''}`;
    if (listed > 0 && listed > checked + mismatches) {
      txt += ` · ${listed - checked - mismatches} of ${listed} listed files not checkable here`;
    }
    filesEl.textContent = txt;
    filesEl.className = 'diag-status ' + (mismatches === 0 ? 'ok' : 'flagged');
    filesEl.title = unchecked.length
      ? 'Not checkable inside this page: ' + unchecked.join(', ') + '. Check them with: epi verify <file>.epi'
      : 'Every listed file was re-hashed in this page.';
  } else {
    filesEl.textContent = 'NOT VERIFIED HERE — drop this file on epilabs.org/verify';
    filesEl.className = 'diag-status unknown';
    filesEl.title = 'This viewer did not hash these bytes against the signed manifest, so it shows no ' +
      'verdict. Verify with epilabs.org/verify or: epi verify <file>.epi';
  }

  const setDiag = (el, text, cls, title) => {
    el.textContent = text;
    el.className = 'diag-status ' + cls;
    el.title = title || '';
  };

  // Chain: recomputed here when possible; otherwise say it was not checked.
  const chainEl = document.getElementById('diag-chain');
  const liveChain = context && context.chain;
  const reportedChain = (context?.facts?.sequence_ok != null) ? context.facts.sequence_ok
    : (caseData.facts?.sequence_ok != null) ? caseData.facts.sequence_ok : null;
  if (liveChain && liveChain.status === 'ok') {
    setDiag(chainEl, 'OK', 'ok', 'Recomputed in this page: ' + liveChain.links + ' prev_hash link' + (liveChain.links === 1 ? '' : 's') + ' match.');
  } else if (liveChain && liveChain.status === 'broken') {
    setDiag(chainEl, 'BROKEN', 'flagged', liveChain.reason);
  } else if (liveChain && liveChain.status === 'none') {
    setDiag(chainEl, 'NO LINKS', 'unknown', liveChain.reason);
  } else if (reportedChain != null) {
    setDiag(chainEl, reportedChain ? 'OK (reported)' : 'BROKEN', reportedChain ? 'ok' : 'flagged',
      'Reported by the verifier that prepared this page; not recomputed here.');
  } else {
    setDiag(chainEl, 'NOT CHECKED HERE', 'unknown',
      (liveChain && liveChain.reason) || 'This page could not recompute the chain. Run: epi verify <file>.epi');
  }

  // Pairing audit (what this row has always measured): every call has a response.
  const compEl = document.getElementById('diag-completeness');
  const liveSeq = context && context.sequence;
  const reportedComp = (context?.facts?.completeness_ok != null) ? context.facts.completeness_ok
    : (caseData.facts?.completeness_ok != null) ? caseData.facts.completeness_ok : null;
  const pairingNote = 'Checks that every tool call, model request and approval request has a response. ' +
    'It does not mean the record captured everything the agent did.';
  if (liveSeq) {
    const answers = [caseData.review, ...((caseData.review && caseData.review.reviews) || [])];
    const waiting = liveSeq.open.filter((r) => !answers.some((a) => a && r.approval_id && a.approval_id === r.approval_id));
    if (liveSeq.gaps.length) {
      setDiag(compEl, 'GAPS (' + liveSeq.gaps.length + ')', 'flagged', liveSeq.gaps.slice(0, 8).join('\n'));
    } else if (waiting.length) {
      setDiag(compEl, 'WAITING FOR A PERSON (' + waiting.length + ')', 'unknown',
        waiting.map((r) => "The request for '" + r.action + "' at step " + r.step + ' has no answer yet.').join('\n'));
    } else {
      setDiag(compEl, 'OK', 'ok', pairingNote + (liveSeq.open.length
        ? ' A person answered after the record was sealed. This page does not check that signature; epi verify does.' : ''));
    }
  } else if (context?.facts?.event_audit) {
    // Prefer the verifier's per-family audit: it knows whether the pairing was
    // decided by recorder-owned identity or by name alone.
    const audit = context.facts.event_audit;
    const basis = audit.basis === 'operation_identity' ? 'operation identity'
      : audit.basis === 'mixed' ? 'mixed (some families name-only)'
      : 'name only';
    const findingCount = ['missing_terminals', 'orphan_terminals', 'duplicate_operations',
      'duplicate_terminals', 'unresolved_commitments', 'unbound_commitments'].reduce(
      (n, key) => n + ((audit[key] || []).length), 0);
    if (audit.status === 'complete') {
      setDiag(compEl, 'OK', 'ok', 'Audited by ' + basis + '. ' + pairingNote);
    } else if (audit.status === 'incomplete') {
      setDiag(compEl, 'GAPS (' + findingCount + ')', 'flagged',
        'Audited by ' + basis + '. ' + pairingNote);
    } else if (audit.status === 'no_observed_lifecycle_events') {
      setDiag(compEl, 'NOTHING TO AUDIT', 'unknown',
        'No LLM, tool or approval operations were recorded. That does not establish that the agent made none.');
    } else {
      setDiag(compEl, 'NAME ONLY', 'unknown',
        'Audited by ' + basis + '; recorder-owned operation identity was not recorded. ' +
        'Re-seal with a current recorder to prove pairing.');
    }
  } else if (reportedComp != null) {
    setDiag(compEl, reportedComp ? 'OK (reported)' : 'GAPS', reportedComp ? 'ok' : 'flagged',
      pairingNote + ' Reported by the verifier that prepared this page.');
  } else {
    setDiag(compEl, 'NOT CHECKED HERE', 'unknown', 'Run: epi verify <file>.epi');
  }

  // Capture scope: what the owner declared vs what the run observed. Display
  // only — the verifier decides; the viewer never upgrades a verdict.
  const scopeEl = document.getElementById('diag-scope');
  const scope = context?.facts?.capture_scope;
  if (scopeEl) {
    if ((!scope || scope.status !== 'declared') && isCallerProvided(caseData)) {
      setDiag(scopeEl, 'CALLER-PROVIDED', 'unknown',
        'Nothing was instrumented: whoever asked for this seal supplied its contents. ' +
        'It holds what they sent, not everything that happened.');
    } else if (!scope || scope.status !== 'declared') {
      setDiag(scopeEl, 'UNDECLARED', 'unknown',
        'No declared capture scope. Nobody stated which parts of the application ' +
        'should have been inside the boundary, so coverage is unknown.');
    } else if (scope.verdict === 'declaration_not_instrumented') {
      setDiag(scopeEl, 'NOT INSTRUMENTED', 'flagged',
        'Declared but never instrumented: ' + (scope.declared_not_activated || []).join(', ') +
        '. Evidence from it could not have been captured.');
    } else if (scope.verdict === 'declaration_unmet') {
      setDiag(scopeEl, 'PARTLY OBSERVED', 'flagged',
        'Declared but not observed in this run: ' + (scope.declared_not_observed || []).join(', ') +
        '. The declaration may be broader than the run.');
    } else {
      setDiag(scopeEl, 'DECLARED', 'ok',
        'Declared by ' + (scope.declaration_source || 'the owner') + '; every declared surface was observed.');
    }
  }

  const pkEl = document.getElementById('diag-pubkey');
  if (m.public_key) {
    pkEl.textContent = m.public_key.slice(0, 16) + '...';
    pkEl.className = 'diag-status ok';
  } else {
    pkEl.textContent = '(unsigned)';
    pkEl.className = 'diag-status unknown';
  }

  // Verify command
  const sourceName = caseData.source_name || m.workflow_id || 'artifact.epi';
  const cmdText = `epi verify ${sourceName}`;
  document.getElementById('verify-cmd-text').textContent = cmdText;

  // Notarization / RFC 3161 Timestamp and Envelope
  const notarization = caseData.notarization;
  const envelope = caseData.envelope;
  const noteBlock = document.getElementById('notarization-block');
  if (!noteBlock) return;

  if (notarization || envelope) {
    noteBlock.classList.remove('hidden');

    // RFC 3161 TSA — presence only. The token's CMS signature, certificate
    // chain, and messageImprint are NOT cryptographically validated here.
    // Treat the timestamp as an unverified corroborating field.
    const rfcEl = document.getElementById('diag-rfc3161');
    if (notarization?.tsa_token_available) {
      const tsaUrl = notarization.notarized_at?.url || '';
      const tsaHost = tsaUrl ? tsaUrl.replace(/^https?:\/\//, '').split('/')[0] : 'TSA';
      const genTime = notarization.tsa_genTime || caseData.notarization_tsa_time || '';
      rfcEl.textContent = 'RFC 3161 token present (' + tsaHost + (genTime ? ' · genTime ' + genTime : '') + '; signature not validated here — run epi verify)';
      rfcEl.className = 'diag-status unknown';
      rfcEl.title = 'Token present, genTime read. Signature, chain, and messageImprint are not validated in this viewer — offline validation happens in epi verify only (see KNOWN_LIMITATIONS.md).';
      // T4-S3: say plainly that this page did not validate the token.
      const tsNote = document.getElementById('diag-ts-note');
      const tsNoteText = document.getElementById('diag-ts-note-text');
      if (tsNote && tsNoteText) {
        tsNoteText.textContent = '\u26A0\uFE0F Timestamp not checked here. Run epi verify to validate it.';
        tsNote.style.display = '';
      }
      // T4-S4: contents-only note when key_binding is known from injected context
      const tsContentsOnly = document.getElementById('diag-ts-contents-only');
      const tsContentsOnlyText = document.getElementById('diag-ts-contents-only-text');
      const keyBinding = context?.timestamps?.key_binding;
      if (tsContentsOnly && tsContentsOnlyText && keyBinding === 'contents-only') {
        tsContentsOnlyText.textContent = '\u26A0\uFE0F Older seal format: the timestamp covers the contents, not the signing key.';
        tsContentsOnly.style.display = '';
      }
    } else if (notarization) {
      rfcEl.textContent = 'Unavailable';
      rfcEl.className = 'diag-status unknown';
    }

    // Bitcoin (OTS)
    const otsEl = document.getElementById('diag-ots');
    if (notarization?.ots_proof_available) {
      otsEl.textContent = '\u2713 Anchored';
      otsEl.className = 'diag-status ok';
    } else if (notarization?.ots_note) {
      otsEl.textContent = 'Not used';
      otsEl.className = 'diag-status unknown';
      otsEl.title = String(notarization.ots_note);
    }

    // Envelope UUID
    const uuidEl = document.getElementById('diag-envelope-uuid');
    if (envelope?.artifact_uuid) {
      uuidEl.textContent = envelope.artifact_uuid.slice(0, 16) + '...';
      uuidEl.className = 'diag-status ok';
      uuidEl.title = envelope.artifact_uuid;
    }

    // Payload Hash — check both baked (payload_hash) and context (payload_sha256) field names
    const phEl = document.getElementById('diag-payload-hash');
    const payloadHash = envelope?.payload_hash || envelope?.payload_sha256;
    if (payloadHash) {
      phEl.textContent = payloadHash.slice(0, 16) + '...';
      phEl.className = 'diag-status ok';
      phEl.title = payloadHash;
    }

    // T4-S2: SCITT transparency — show row and self-issued caveat when present.
    const scittRow = document.getElementById('diag-scitt-row');
    const scittStatusEl = document.getElementById('diag-scitt-status');
    const scittSelfIssuedRow = document.getElementById('diag-scitt-self-issued');
    const scittSelfIssuedText = document.getElementById('diag-scitt-self-issued-text');
    const scittSelfIssued = context?.facts?.scitt_self_issued;
    const scittGov = (m.governance || {}).scitt;
    const scittIdentity = context?.identity?.scitt || (scittGov
      ? { service_url: scittGov.service_url, entry_id: scittGov.entry_id }
      : null);
    const scittServiceUrl = scittIdentity?.service_url || '';
    const isLocalScitt = scittSelfIssued === true || scittServiceUrl.toLowerCase() === 'local';
    if (scittRow && scittStatusEl && scittIdentity) {
      scittRow.style.display = '';
      if (isLocalScitt) {
        scittStatusEl.textContent = 'Local (self-issued)';
        scittStatusEl.className = 'diag-status unknown';
        scittStatusEl.title = 'Receipt issued by this machine, not an independent transparency service.';
      } else if (scittIdentity.entry_id) {
        scittStatusEl.textContent = scittServiceUrl ? scittServiceUrl.replace(/^https?:\/\//, '') : 'registered';
        scittStatusEl.className = 'diag-status ok';
      } else {
        scittStatusEl.textContent = 'Present (not verified here)';
        scittStatusEl.className = 'diag-status unknown';
      }
    }
    if (scittSelfIssuedRow && scittSelfIssuedText && isLocalScitt) {
      scittSelfIssuedText.textContent = '\u26A0\uFE0F Receipt is self-issued (local), not from an independent transparency service.';
      scittSelfIssuedRow.style.display = '';
    }
  }

  // Capture Manifest (Feature 1) — stated scope, shown prominently, never buried.
  // Downgraded artifacts must not render identically to fully-enforced ones.
  try {
    const cap = caseData.capture_manifest || null;
    const capBlock = document.getElementById('capture-block');
    if (capBlock) {
      if (cap) {
        capBlock.classList.remove('hidden');
        const pathEl = document.getElementById('diag-capture-path');
        if (pathEl) {
          pathEl.textContent = cap.capture_path || 'unknown';
          pathEl.className = 'diag-status ok';
        }
        const enfEl = document.getElementById('diag-capture-enforcement');
        if (enfEl) {
          enfEl.textContent = cap.gateway_enforcement || 'not_applicable';
          enfEl.className = 'diag-status ok';
        }
        const gaps = Array.isArray(cap.known_gaps) ? cap.known_gaps : [];
        const gapsEl = document.getElementById('diag-capture-gaps');
        if (gapsEl) {
          gapsEl.textContent = gaps.length + ' declared';
          gapsEl.className = 'diag-status ' + (gaps.length > 0 ? 'unknown' : 'ok');
          gapsEl.title = gaps.join(' | ');
        }
        // The limits of a record belong on the page, not behind a hover.
        const oldList = document.getElementById('capture-gaps-list');
        if (oldList) oldList.remove();
        if (gaps.length > 0) {
          const list = document.createElement('ul');
          list.id = 'capture-gaps-list';
          list.style.cssText = 'margin:10px 0 0 0; padding-left:18px; font-size:12px; line-height:1.5;';
          gaps.forEach((g) => {
            const li = document.createElement('li');
            li.textContent = String(g);
            list.appendChild(li);
          });
          capBlock.appendChild(list);
        }
        const fo = Array.isArray(cap.fail_open_events) ? cap.fail_open_events : [];
        const dwEl = document.getElementById('diag-capture-downgrade');
        if (dwEl) {
          if (fo.length > 0) {
            dwEl.textContent = 'VERIFIED (enforcement downgraded for ' + fo.length + ' events)';
            dwEl.className = 'diag-status flagged';
            dwEl.title = fo.slice(0, 5).map((e) => (e.event_id || '') + ': ' + (e.reason || '')).join(' | ');
          } else if ((cap.gateway_enforcement || 'not_applicable') === 'not_applicable') {
            // Nothing was enforced, so nothing could be downgraded.
            dwEl.textContent = 'not applicable';
            dwEl.className = 'diag-status unknown';
          } else {
            dwEl.textContent = 'none (fully enforced)';
            dwEl.className = 'diag-status ok';
          }
        }
        // Downgrade must also hit the top-line integrity indicator.
        if (fo.length > 0 && intEl) {
          intEl.textContent = 'VERIFIED (enforcement downgraded for ' + fo.length + ' events)';
          intEl.className = 'indicator unverified';
        }
      } else {
        capBlock.classList.remove('hidden');
        const pathEl2 = document.getElementById('diag-capture-path');
        if (pathEl2) {
          pathEl2.textContent = 'scope undeclared (pre-v artifact, no capture manifest)';
          pathEl2.className = 'diag-status unknown';
        }
      }
    }
    // Checkpoints (Feature 2) — forward-secure timestamp history.
    const cps = Array.isArray(caseData.checkpoints) ? caseData.checkpoints : [];
    const cpEl = document.getElementById('diag-checkpoints');
    if (cpEl) {
      if (cps.length > 0) {
        const withTsa = cps.filter((r) => r && r.tsa_available && r.chain_head).length;
        cpEl.textContent = withTsa + '/' + cps.length + ' with TSA token (not validated)';
        cpEl.className = 'diag-status ' + (withTsa === cps.length ? 'ok' : 'unknown');
        cpEl.title = cps.slice(0, 5).map((r) => 'idx ' + r.index + ' @' + r.event_count + ':' + String(r.chain_head || '').slice(0, 12)).join(' | ');
      } else {
        cpEl.textContent = 'none (seal-time only)';
        cpEl.className = 'diag-status unknown';
      }
    }
  } catch (capErr) { /* viewer must never crash on manifest display */ }
}

window.copyVerifyCmd = function(el) {
  const text = document.getElementById('verify-cmd-text')?.textContent || '';
  if (navigator.clipboard) {
    navigator.clipboard.writeText(text).then(() => {
      el.style.animation = 'none';
      el.offsetHeight; // reflow
      el.style.animation = 'flash-bg 0.5s ease';
    });
  }
};

/** § 2  Case Context */
function renderCaseContext(caseData) {
  const m = caseData.manifest || {};
  const steps = caseData.steps || [];
  const sessionStart = steps.find(s => s.kind === 'session.start');

  const goal = m.goal;
  const notes = m.notes;
  const metrics = m.metrics;
  const approvedBy = m.approved_by;
  const tags = sessionStart?.content?.tags;

  const hasContent = goal || notes || metrics || approvedBy || (Array.isArray(tags) && tags.length > 0);
  if (!hasContent) return;

  showSection('case-context', 'nav-context');

  let html = '<div class="context-grid">';

  if (goal) {
    html += `
      <div class="context-field">
        <div class="context-key">Goal</div>
        <div class="context-val" title="${esc(goal)}">${esc(shortRedactions(goal))}</div>
      </div>`;
  }

  if (notes) {
    html += `
      <div class="context-field">
        <div class="context-key">Notes</div>
        <div class="context-val" title="${esc(notes)}">${esc(shortRedactions(notes))}</div>
      </div>`;
  }

  if (approvedBy) {
    html += `
      <div class="context-field">
        <div class="context-key">Approved by</div>
        <div class="context-val">${esc(approvedBy)}</div>
      </div>`;
  }

  if (Array.isArray(tags) && tags.length > 0) {
    html += `
      <div class="context-field">
        <div class="context-key">Tags</div>
        <div class="context-val">
          <div class="tag-list">
            ${tags.map(t => `<span class="tag">${esc(t)}</span>`).join('')}
          </div>
        </div>
      </div>`;
  }

  html += '</div>';

  if (metrics && typeof metrics === 'object' && Object.keys(metrics).length > 0) {
    html += `
      <div style="margin-top:20px;">
        <div class="context-key" style="margin-bottom:8px;">Metrics</div>
        <table class="metrics-table">
          ${Object.entries(metrics).map(([k, v]) =>
            `<tr><td>${esc(k)}</td><td>${esc(typeof v === 'object' ? JSON.stringify(v) : v)}</td></tr>`
          ).join('')}
        </table>
      </div>`;
  }

  document.getElementById('context-inner').innerHTML = html;
}

/**
 * The verifier's own human-approval result, when the host supplied one.
 *
 * `epi view` puts it in the `epi-view-context` tag. It is computed by
 * epi_core.review.verify_human_approvals — the same rule
 * `epi verify --require-human-approval` uses. The viewer never re-implements
 * that rule in JavaScript: green is only painted when this says the approval
 * verified against a pinned approver key that is not the sealing key.
 */
function humanApprovalContext(context) {
  const ha = context && context.human_approval;
  return (ha && typeof ha === 'object') ? ha : null;
}

function humanApprovalVerified(context) {
  const ha = humanApprovalContext(context);
  return !!ha && ha.status === 'verified' && ha.requirement_met === true;
}

function lastHumanSigner(context) {
  const ha = humanApprovalContext(context);
  if (!ha || !Array.isArray(ha.approvals)) return null;
  const human = ha.approvals.filter(a => a && a.classification === 'human_signed');
  return human.length ? human[human.length - 1] : null;
}

/**
 * What the file's signed approval actually proves, in one of seven states.
 *
 * The classifications come from epi_core.review.verify_human_approvals: this
 * function only picks the wording, never re-verifies a signature in JS.
 *
 *   verified      a pinned approver's approval verifies for this run  -> green
 *   denied        a pinned approver denied it                         -> red
 *   partial       a pinned approver signed, but not everything asked  -> amber
 *   untrusted     the signature verifies, the key is not pinned HERE  -> amber
 *   agent_signed  the sealing key signed it (the agent's own claim)   -> amber
 *   invalid       a signature or binding does not verify              -> red
 *   none          no approval in the file                             -> current copy
 *   unknown       the page was not given a verifier result (double-click)
 */
function approvalState(context) {
  const ha = humanApprovalContext(context);
  if (!ha) return { kind: 'unknown' };
  const approvals = Array.isArray(ha.approvals)
    ? ha.approvals.filter(a => a && typeof a === 'object')
    : [];
  const of = (classification) => approvals.filter(a => a.classification === classification);
  const human = of('human_signed');
  const latestHuman = human.length ? human[human.length - 1] : null;
  const latestDecision = String(
    (latestHuman && latestHuman.decision) || ha.latest_decision || ''
  ).toLowerCase();
  const denied = !!latestHuman
    && (latestDecision === 'deny' || latestDecision === 'reject' || latestDecision === 'rejected');

  if (denied) {
    return { kind: 'denied', signer: latestHuman, detail: ha.detail || '' };
  }
  if (humanApprovalVerified(context) && latestHuman) {
    return { kind: 'verified', signer: latestHuman, detail: ha.detail || '' };
  }
  if (ha.status === 'failed' || of('invalid').length) {
    const bad = of('invalid')[0] || {};
    return { kind: 'invalid', reason: bad.reason || 'the signed approval in this file does not verify' };
  }
  if (of('signed_unknown_key').length) {
    const signer = of('signed_unknown_key').slice(-1)[0];
    return { kind: 'untrusted', signer, reason: signer.reason || '' };
  }
  if (of('signed_by_sealing_key').length) {
    return { kind: 'agent_signed', signer: of('signed_by_sealing_key').slice(-1)[0] };
  }
  if (human.length) {
    // A person signed, but the run still needs something: say which, never
    // "no person has signed".
    return { kind: 'partial', signer: human[human.length - 1], detail: ha.detail || '' };
  }
  return { kind: 'none' };
}

/**
 * The exact command a reader runs to trust this signer on their machine.
 *
 * Key and name come from the opened file, and people paste this into a
 * terminal. Whatever is not plainly a key, a name or a fingerprint is left for
 * the reader to fill in, so a file can never add a command of its own.
 */
function approverTrustCommand(signer) {
  if (!signer) return '';
  const plain = (value, shape, instead) => {
    const text = String(value || '').trim();
    return shape.test(text) ? text : instead;
  };
  const key = plain(signer.signing_key, /^[0-9a-f]{64}$/i, '<their public key>');
  const name = plain(signer.approver_name || signer.claimed_approver_name || 'approver',
    /^[\p{L}\p{N}][\p{L}\p{M}\p{N} @._+-]{0,79}$/u, '<their name>');
  const fp = plain(groupFingerprint(signer.key_fingerprint), /^[0-9a-f ]+$/, '<what they read to you>');
  return `epi approvers add ${key} --name '${name}' --role approver --fingerprint '${fp}'`;
}

function groupFingerprint(value) {
  const text = String(value || '').replace(/\s+/g, '').toLowerCase();
  const groups = text.match(/.{1,4}/g);
  return groups ? groups.join(' ') : '';
}

/** "approve_refund" / "APPROVE" / "deny" -> APPROVE or REJECT. */
function aiRecommendationOf(rawDecision) {
  const value = String(rawDecision || '').toUpperCase();
  const approvedList = ['APPROVED', 'APPROVE', 'PASS', 'PASSED', 'ACCEPT', 'ACCEPTED'];
  const rejectedList = ['REJECTED', 'REJECT', 'DENY', 'DENIED', 'FAIL', 'FAILED', 'DECLINE', 'DECLINED'];
  const negated = ['DIS', 'UN', 'NON', 'DE'].some(p => value.startsWith(p));
  const approved = approvedList.some(v => value.includes(v));
  const rejected = rejectedList.some(v => value.includes(v));
  if (approved && !negated) return 'APPROVE';
  if (rejected || (approved && negated)) return 'REJECT';
  return value.replace(/_/g, ' ');
}

// ── Decisions reviewed by people ─────────────────────────────

function decisionQuestion(request) {
  const shown = request.review || {};
  return shown.question || `Allow ${String(request.tool || 'this action').replace(/_/g, ' ')}?`;
}

/**
 * What the two buttons said, by decision, when the software that asked gave both a name.
 * "APPROVED" next to "Decline Ana's loan?" can be read as: she gets it. The company chose these words:
 * they stand next to a yes or a no of our own, never instead of it. There are none for a change:
 * whoever sets "decision" to approve did not press "Decline the loan".
 */
function decisionButtons(request) {
  const { yes, no } = (request && request.review) || {};
  const fits = (words) => typeof words === 'string' && words.trim() && [...words].length <= 60;
  return fits(yes) && fits(no) ? new Map([['approve', yes], ['deny', no]]) : null;
}

function decisionWord(decision, buttons) {
  const word = { approve: 'approved', change: 'approved with changes', deny: 'said no' }[decision] || 'answered';
  return buttons && buttons.has(decision) ? `${word} (“${buttons.get(decision)}”)` : word;
}

/** "45s" or "2m 05s", from the number of seconds a person looked. */
function decisionTime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  return total < 60 ? `${total}s` : `${Math.floor(total / 60)}m ${String(total % 60).padStart(2, '0')}s`;
}

/** A person allows the AI to do one kind of action alone, inside written limits. */
const PERMISSION_TOOL = 'epi.permission';

/** Every request in the steps, with the answers to it and what happened next. */
function decisionsOf(steps) {
  const found = new Map();
  (steps || []).forEach((step) => {
    const kind = step.kind || '';
    const c = step.content || {};
    if (kind === 'approval.request' && c.request_id && !found.has(c.request_id)) {
      found.set(c.request_id, { id: c.request_id, request: c, answers: [], ran: null, stopped: null, test: null, ended: null });
    }
    const item = found.get(c.request_id);
    if (!item) return;
    if (kind === 'approval.response') {
      // A permission is written next to every action it covers: show it once.
      const again = item.request.tool === PERMISSION_TOOL && item.answers.some((a) => a.signature === (c.response || {}).signature);
      if (!again) item.answers.push(c.response || {});
    } else if (kind === 'approval.executed') item.ran = c;
    else if (kind === 'approval.ended') item.ended = c;
    else if (kind === 'approval.blocked') item.stopped = c;
    else if (kind === 'approval.args_mismatch') item.stopped = { reason: 'the values changed after the approval' };
    else if (kind === 'approval.check') item.test = c;
  });
  return Array.from(found.values());
}

/** What the free checker found. The page itself never decides this. */
const DECISION_CHECKS = {
  approved_before_action: ['pass', 'Signed by a person you trust, before the action ran'],
  approved_before_action_hash_chain_only: ['pass', 'Signed by a person you trust, before the action ran'],
  blocked_before_action: ['pass', 'Nothing ran'],
  planted_check: ['pass', 'A planted test, sealed as one from the start'],
  signed_permission: ['pass', 'Signed by a person you trust'],
  allowed_by_permission: ['pass', 'A signed permission in this file covers it. No person saw this one'],
  unknown_approver: ['warn', 'The signature matches its key, but you have not confirmed whose key it is'],
  allowed_by_unknown_approver: ['warn', 'No person saw this one. You have not confirmed whose key signed the permission for it'],
};

/** § 3  Who decided what. Everything here is set as text, never as HTML. */
function renderDecisions(caseData, context) {
  const section = document.getElementById('decisions-section');
  const list = document.getElementById('decisions-list');
  const items = decisionsOf(caseData.steps);
  if (!section || !list || !items.length) return;

  const el = (tag, cls, ...inside) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    inside.flat().forEach((x) => { if (x != null && x !== '') node.append(x); });
    return node;
  };
  const row = (name, ...inside) => el('div', 'dec-row', el('div', 'dec-name', name), el('div', 'dec-value', ...inside));
  const text = (v) => {
    if (Array.isArray(v)) return v.map(text).join(', ');
    return v !== null && typeof v === 'object' ? Object.entries(v).map(([k, x]) => `${k}: ${text(x)}`).join('; ') : String(v);
  };

  const changedInWords = (before, changes) => {
    const each = Object.keys(changes).map((name) => `${name} ${text(before[name])} → ${text(changes[name])}`).join(', ');
    return `Yes, with changes${[...each].length <= 60 ? `: ${each}` : ''}`;
  };

  const checked = context && context.authoritative && context.pre_action && Array.isArray(context.pre_action.requests)
    ? new Map(context.pre_action.requests.map((r) => [r.request_id, r])) : null;
  document.getElementById('decisions-note').textContent = checked
    ? 'Checked on this computer with the free epi tool.'
    : 'What the file says. This page travels inside the file, so it cannot check the signatures itself: run epi verify <file>.epi';

  const found = new Map(items.map((item) => [item.id, item]));
  list.textContent = '';
  items.forEach((item) => {
    const { request, answers } = item;
    const shown = request.review || {};
    const said = answers.map((a) => a.decision);
    const buttons = decisionButtons(request);
    const changes = Object.assign({}, ...answers.map((a) => a.changes || {}));
    const permission = request.tool === PERMISSION_TOOL;
    const alone = !answers.length && item.ran && item.ran.permission ? found.get(item.ran.permission) : null;
    const outcome = item.test ? 'PLANTED TEST'
      : said.includes('deny') ? (buttons ? `No: ${buttons.get('deny')}` : 'REFUSED')
        : alone ? 'DONE BY THE AI ALONE'
          : !answers.length ? 'NOBODY ANSWERED'
            : permission ? 'PERMISSION TO ACT ALONE'
              : said.includes('change') ? (buttons ? changedInWords(request.args_display || {}, changes) : 'APPROVED WITH CHANGES')
                : buttons ? `Yes: ${buttons.get('approve')}` : 'APPROVED';
    const body = el('div', 'dec-body');

    if (shown.about) body.append(row('About', shown.about));
    // `because` holds the lines from the company's own system too, for checkers that do not know `facts`.
    const [because, facts] = [shown.because, shown.facts].map((lines) => (Array.isArray(lines) ? lines.map(String) : []));
    const own = new Set(facts), reasons = because.filter((line) => !own.has(line));
    const lines = (all) => el('ul', '', all.map((line) => el('li', '', line)));
    if (shown.ai_says) body.append(row('The AI said', shown.ai_says));
    if (reasons.length) body.append(row('Because', lines(reasons)));
    if (facts.length) body.append(row('The company’s own system said', lines(facts)));
    if (shown.model) body.append(row('Model', shown.model));

    Object.entries(request.args_display || {}).forEach(([name, value]) => {
      const changed = Object.prototype.hasOwnProperty.call(changes, name);
      body.append(row(name, changed ? [el('s', '', text(value)), ' ', el('strong', '', text(changes[name]))] : text(value)));
    });
    if ((request.redacted_fields || []).length) {
      body.append(row('Hidden', `The person did not see: ${request.redacted_fields.join(', ')}`));
    }

    const documents = Array.isArray(shown.documents) ? shown.documents : [];
    if (documents.length) {
      const opened = new Set(answers.flatMap((a) => (a.review && a.review.opened) || []));
      body.append(row('Documents', el('ul', '', documents.map((d) => el('li', '',
        `${d.name}${answers.length ? (opened.has(d.sha256) ? ' (opened)' : ' (not opened)') : ''}`,
        el('div', 'dec-hash', `SHA-256 ${d.sha256}`))))));
    }

    answers.forEach((a) => {
      const facts = a.review || {};
      const how = [decisionWord(a.decision, buttons)];
      if (a.review) {
        how.push(`looked at it for ${decisionTime(facts.seconds)}`);
        if (facts.documents_total) how.push(`opened ${(facts.opened || []).length} of ${facts.documents_total} documents`);
      }
      const about = [facts.role, facts.qualification, facts.trained_on ? `trained ${facts.trained_on}` : ''].filter(Boolean);
      const when = facts.decided_at || a.signed_at;
      body.append(row(a.approver || 'Someone',
        el('div', '', how.join(', ')),
        a.reason ? el('div', 'dec-reason', a.reason) : null,
        about.length ? el('div', 'dec-small', about.join(', ')) : null,
        when ? el('div', 'dec-small', fmtDate(when)) : null));
    });

    if (item.test) body.append(row('What was wrong', item.test.what_was_wrong || 'not written down'));
    const ran = item.ran && item.ran.auto ? 'It ran without a person: auto-approve was on.'
      : said.includes('deny') ? 'It ran anyway.' : 'It ran.';
    if (alone) {
      const by = alone.answers.map((a) => a.approver || 'Someone').join(' and ');
      body.append(row('Who decided', `No person saw this one. ${by} signed a permission for the AI to do it alone.`));
    }
    if (permission) {
      body.append(row('Ends', request.expires_at ? fmtDate(request.expires_at) : 'not written down'));
      if (item.ended) body.append(row('Stopped', item.ended.reason || 'no reason given'));
    }
    if (!permission || item.ran || item.stopped) {
      body.append(row('Then', item.ran ? ran
        : `Nothing ran${item.stopped && item.stopped.reason ? `: ${item.stopped.reason}` : '.'}`));
    }

    const result = checked && checked.get(item.id);
    if (checked) {
      const [tone, words] = (result && DECISION_CHECKS[result.status])
        || ['fail', (result && (result.findings || []).join('; ')) || 'This approval does not check out'];
      body.append(row('Check', el('span', `dec-check ${tone}`, words)));
    }

    const card = el('details', 'dec', el('summary', 'dec-head',
      el('span', 'dec-question', decisionQuestion(request)), el('span', 'dec-outcome', outcome)), body);
    card.open = items.length <= 3;
    list.append(card);
  });
  showSection('decisions-section', 'nav-decisions');

  // A file of reviewed decisions is not a run waiting for a verdict.
  const other = (caseData.steps || []).some((s) => !/^approval\./.test(s.kind || ''));
  if (!other && !caseData.analysis && !normalizeReview(caseData.review || caseData)) {
    hideSection('verdict-section');
    hideSection('attestation-section');
  }
}

/** Does this run hand off to a person after the recorded decision? */
function stepsRequireHumanReview(steps, decisionStep) {
  const content = decisionStep?.content || {};
  if (content.review_required === true || String(content.review_required).toLowerCase() === 'true') {
    return true;
  }
  const from = (decisionStep && Array.isArray(steps)) ? steps.indexOf(decisionStep) : -1;
  for (let i = Math.max(from + 1, 0); i < steps.length; i++) {
    const kind = steps[i].kind || '';
    if (kind === 'review.handoff' || kind === 'agent.approval.request') return true;
  }
  return false;
}

/** § 3  Verdict / Decision */
function renderVerdict(caseData, context) {
  const steps = caseData.steps || [];
  const analysis = caseData.analysis || null;
  const pe = caseData.policy_evaluation || null;

  // Find last agent.decision or policy.check with known outcome
  let decisionStep = null;
  for (let i = steps.length - 1; i >= 0; i--) {
    const sk = steps[i].kind || '';
    if (sk === 'agent.decision') { decisionStep = steps[i]; break; }
    // policy.check with final status is also a decision
    if (sk === 'policy.check') {
      const sc = steps[i].content || {};
      const st = String(sc.status || sc.policy_decision || '').toLowerCase();
      if (st === 'deny' || st === 'blocked' || st === 'allow' || st === 'passed') {
        decisionStep = steps[i]; break;
      }
    }
  }

  const decisionContent = decisionStep?.content || {};
  const rawDecision = String(decisionContent.decision || decisionContent.verdict || decisionContent.policy_decision || decisionContent.status || '').toUpperCase();

  // A human-signed approval is the ONLY source of a green final verdict.
  // `humanReview` is a recorded review (possibly an agent-written claim): it
  // may be described, never used to paint APPROVED/REJECTED.
  const humanReview = normalizeReview(caseData.review || caseData);
  const approval = approvalState(context);
  const humanVerified = approval.kind === 'verified';
  const humanSigner = approval.signer || null;
  const isAgentDecision = !!(decisionStep && decisionStep.kind === 'agent.decision');
  const reviewPending = stepsRequireHumanReview(steps, decisionStep);
  const aiRecommendation = isAgentDecision ? aiRecommendationOf(rawDecision) : null;

  // Determine verdict class and display text
  let verdictClass = 'pending';
  let verdictDisplay = 'PENDING';
  let systemVerdict = null;
  let longHeadline = false;

  if (approval.kind === 'invalid') {
    // A signature that does not verify is the loudest thing on the page: this
    // is the one case where the file claims a person signed and cannot show it.
    verdictClass = 'failed';
    verdictDisplay = 'APPROVAL SIGNATURE DOES NOT VERIFY';
    longHeadline = true;
    systemVerdict = 'NOT VERIFIED';
  } else if (approval.kind === 'denied') {
    verdictClass = 'rejected';
    verdictDisplay = 'REJECTED';
    systemVerdict = 'REJECTED';
  } else if (humanVerified) {
    const decision = String(
      (humanSigner && humanSigner.decision)
      || humanApprovalContext(context)?.latest_decision
      || 'approve'
    ).toLowerCase();
    if (decision === 'deny' || decision === 'reject' || decision === 'rejected') {
      verdictClass = 'rejected';
      verdictDisplay = 'REJECTED';
    } else {
      verdictClass = 'approved';
      verdictDisplay = 'APPROVED';
    }
    systemVerdict = verdictDisplay;
  } else if (approval.kind === 'untrusted') {
    // The signature is intact; the signer is simply not pinned on this machine.
    // Saying "nobody signed" here would be false, so say what is true.
    verdictClass = 'pending';
    verdictDisplay = 'SIGNED — APPROVER NOT TRUSTED HERE';
    longHeadline = true;
    systemVerdict = 'SIGNED, NOT TRUSTED HERE';
  } else if (approval.kind === 'agent_signed') {
    verdictClass = 'pending';
    verdictDisplay = 'NOT A HUMAN APPROVAL';
    systemVerdict = 'SIGNED BY THE SEALING KEY';
  } else if (approval.kind === 'partial') {
    verdictClass = 'pending';
    verdictDisplay = 'WAITING FOR HUMAN APPROVAL';
    longHeadline = true;
    systemVerdict = 'PARTLY SIGNED';
  } else if (isAgentDecision) {
    systemVerdict = 'AI RECOMMENDATION';
    verdictClass = 'pending';
    if (reviewPending) {
      verdictDisplay = 'WAITING FOR HUMAN APPROVAL';
      longHeadline = true;
    } else {
      verdictDisplay = `AI RECOMMENDATION: ${aiRecommendation || 'RECORDED'}`;
      longHeadline = true;
    }
  } else if (rawDecision) {
    systemVerdict = rawDecision;
    verdictClass = 'pending';
    if (reviewPending) {
      verdictDisplay = 'WAITING FOR HUMAN APPROVAL';
      longHeadline = true;
    } else {
      // A policy engine's outcome is a recorded rule result, not a person's
      // approval: keep it neutral rather than green.
      verdictDisplay = `RECORDED: ${rawDecision.replace(/_/g, ' ')}`;
      longHeadline = true;
    }
  } else if (analysis) {
    if (analysis.fault_detected === true) {
      const isPolicyViolation = analysis.primary_fault && (
        analysis.primary_fault.fault_type === 'POLICY_VIOLATION' ||
        analysis.primary_fault.category === 'policy_violation'
      );
      if (isPolicyViolation) {
        systemVerdict = 'FAILED';
        verdictClass = 'failed';
        verdictDisplay = 'FAILED';
      } else {
        systemVerdict = 'WARNING';
        verdictClass = 'pending';
        verdictDisplay = 'WARNING';
      }
    } else if (analysis.fault_detected === false) {
      systemVerdict = 'PASSED';
      verdictClass = 'passed';
      verdictDisplay = 'PASSED';
    }
  }

  const verdictEl = document.getElementById('verdict-text');
  verdictEl.textContent = verdictDisplay;
  verdictEl.className = 'verdict-text ' + verdictClass;
  // The waiting headline is long; keep it on the page instead of clipping it.
  verdictEl.style.fontSize = longHeadline ? '34px' : '';
  verdictEl.style.letterSpacing = longHeadline ? '-1px' : '';
  verdictEl.style.lineHeight = longHeadline ? '1.1' : '';

  // Provenance: a verdict display must never read as system adjudication
  // when it only echoes a recorded claim. Name the source (agent step +
  // step number), who signed it, and whether that signature verified.
  const sourceEl = document.getElementById('verdict-source');
  if (sourceEl) {
    const stepNo = decisionStep && typeof decisionStep.index === 'number'
      ? decisionStep.index + 1 : null;
    let agentName = (decisionContent && (decisionContent.agent_name || decisionContent.agent)) || null;
    if (!agentName) {
      const runStart = steps.find(s => s.kind === 'agent.run.start');
      agentName = (runStart && runStart.content && runStart.content.agent_name) || null;
    }
    const where = stepNo != null ? ` at step ${stepNo}` : '';
    const who = agentName ? ` by ${agentName}` : '';
    let srcText = '';
    let attestText = '';
    let attestCls = 'warn';

    if (approval.kind === 'untrusted') {
      const signer = approval.signer || {};
      const name = signer.approver_name || signer.claimed_approver_name || 'an approver';
      const fp = groupFingerprint(signer.key_fingerprint);
      srcText = `Signed by ${name}${fp ? ` (fp ${fp})` : ''} — this machine has not pinned that key. `
        + `To trust it: ${approverTrustCommand(signer)}`;
      attestText = 'NOT TRUSTED HERE';
      attestCls = 'warn';
    } else if (approval.kind === 'agent_signed') {
      srcText = 'The approval is signed by the same key that sealed this run — '
        + "the agent's own claim, not a person's.";
      attestText = 'NOT A PERSON';
      attestCls = 'warn';
    } else if (approval.kind === 'invalid') {
      srcText = `A signed approval is present but does not verify: ${approval.reason}.`;
      attestText = 'BAD SIGNATURE';
      attestCls = 'fail';
    } else if (approval.kind === 'denied') {
      const signer = approval.signer || {};
      const name = signer.approver_name || signer.claimed_approver_name || 'a pinned approver';
      const fp = groupFingerprint(signer.key_fingerprint);
      srcText = `REJECTED by ${name}${fp ? ` (fp ${fp})` : ''} — `
        + 'human-signed approval verified against pinned approver keys.';
      attestText = 'HUMAN-SIGNED';
      attestCls = 'pass';
    } else if (approval.kind === 'partial') {
      srcText = 'A pinned approver signed part of this run — '
        + (approval.detail || 'the rest is still waiting for a person.');
      attestText = 'PARTLY SIGNED';
      attestCls = 'warn';
    } else if (humanVerified) {
      const signerName = (humanSigner && (humanSigner.approver_name || humanSigner.claimed_approver_name))
        || 'a pinned approver';
      const fp = groupFingerprint(humanSigner && humanSigner.key_fingerprint);
      srcText = `${verdictDisplay} by ${signerName}${fp ? ` (fp ${fp})` : ''} — `
        + 'human-signed approval verified against pinned approver keys.';
      attestText = 'HUMAN-SIGNED';
      attestCls = 'pass';
    } else if (isAgentDecision) {
      srcText = `AI decision · recorded${who}${where} — `
        + (reviewPending
          ? 'waiting for a human-signed approval; no person has signed this outcome yet.'
          : 'an AI recommendation, not a human approval; no person signed this outcome.');
      attestText = reviewPending ? 'WAITING FOR SIGN-OFF' : 'AI ONLY';
      attestCls = 'warn';
    } else if (decisionStep) {
      srcText = `Recorded outcome (${decisionStep.kind})${where} — `
        + (humanReview
          ? 'a review is recorded (see Human Attestation), but no human-signed approval verifies for this run.'
          : 'no human-signed approval on this run.');
      attestText = humanReview ? 'REVIEW RECORDED' : 'NO HUMAN APPROVAL';
      attestCls = 'warn';
    }
    if (srcText) {
      sourceEl.innerHTML = `<span class="pill ${attestCls}"><span class="pill-dot"></span>${esc(attestText)}</span><span>${esc(srcText)}</span>`;
    } else {
      sourceEl.innerHTML = '';
    }
  }

  // Compliance stats + risk level
  const isNoPolicy = !pe || pe.policy_source === 'no_policy' || (pe.controls_evaluated || 0) === 0;
  if (pe && !isNoPolicy) {
    const total = pe.controls_evaluated || 0;
    const results = pe.results || [];
    const passed = results.filter(r => r.status === 'passed' || r.status === 'pass').length;
    const failed = results.filter(r => r.status === 'failed' || r.status === 'fail').length;
    const notChecked = results.filter(r => r.status === 'not_checked').length;
    const pendingCount = results.length - passed - failed - notChecked;
    let statsText = `${passed}/${total} GOVERNANCE CONTROL${total !== 1 ? 'S' : ''} SATISFIED`;
    if (notChecked > 0) {
      statsText += ` (${notChecked} NOT CHECKED — NOT A PASS)`;
    }
    if (pendingCount > 0) {
      statsText += ` (${pendingCount} PENDING)`;
    }
    document.getElementById('compliance-stats').textContent = statsText;

    const riskLevel = pe.risk_level || analysis?.risk_level || null;
    const riskEl = document.getElementById('risk-level-badge');
    if (riskLevel && riskEl) {
      const rl = String(riskLevel).toLowerCase();
      riskEl.textContent = `Risk: ${String(riskLevel).toUpperCase()}`;
      riskEl.className = 'risk-level-badge ' + (rl === 'high' ? 'high' : rl === 'low' ? 'low' : 'medium');
    } else if (riskEl) {
      riskEl.textContent = '';
      riskEl.className = 'risk-level-badge';
    }
  } else {
    document.getElementById('compliance-stats').textContent = 'No policy configured — baseline heuristics only';
    const riskEl = document.getElementById('risk-level-badge');
    if (riskEl) {
      riskEl.textContent = '';
      riskEl.className = 'risk-level-badge';
    }
  }

  // Analysis note + human approval context
  const noteEl = document.getElementById('verdict-note');
  const headline = analysis?.summary?.headline;
  const rationale = decisionContent.rationale || decisionContent.reasoning;
  const parts = [];

  if (approval.kind === 'untrusted') {
    // The exact sentence a reader needs: who signed, why it is not green here,
    // and the command that would make the signature count on this machine.
    const signer = approval.signer || {};
    const name = signer.approver_name || signer.claimed_approver_name || 'an approver';
    const fp = groupFingerprint(signer.key_fingerprint);
    parts.push(`Signed by ${name}${fp ? ` (fp ${fp})` : ''}.`);
    parts.push('This machine has not pinned that key.');
    parts.push(`To trust it: ${approverTrustCommand(signer)}.`);
    if (aiRecommendation) parts.push(`AI RECOMMENDATION: ${aiRecommendation}.`);
  } else if (approval.kind === 'agent_signed') {
    parts.push(
      'The approval is signed by the key that sealed this run, so it is the '
      + "agent's own claim — not a human approval."
    );
    if (aiRecommendation) parts.push(`AI RECOMMENDATION: ${aiRecommendation}.`);
  } else if (approval.kind === 'invalid') {
    parts.push(`The signed approval in this file does not verify: ${approval.reason}.`);
  } else if (approval.kind === 'denied') {
    const signer = approval.signer || {};
    const name = signer.approver_name || signer.claimed_approver_name || 'a pinned approver';
    const fp = groupFingerprint(signer.key_fingerprint);
    parts.push(
      `${name}${fp ? ` (fp ${fp})` : ''} denied this run — human-signed approval `
      + 'verified against pinned approver keys.'
    );
    if (aiRecommendation) parts.push(`AI RECOMMENDATION: ${aiRecommendation}.`);
  } else if (approval.kind === 'partial') {
    parts.push(
      'A pinned approver signed part of this run'
      + (approval.detail ? `: ${approval.detail}` : '') + '.'
    );
    if (aiRecommendation) parts.push(`AI RECOMMENDATION: ${aiRecommendation}.`);
  } else if (humanVerified) {
    const detail = humanApprovalContext(context)?.detail;
    parts.push(`Human-signed approval verified${detail ? ': ' + detail : '.'}`);
    if (aiRecommendation) parts.push(`AI RECOMMENDATION: ${aiRecommendation}.`);
  } else if (isAgentDecision) {
    // The AI's own words belong here, labelled as a recommendation — never as
    // the outcome of the case.
    parts.push(`AI RECOMMENDATION: ${aiRecommendation || 'RECORDED'}.`);
    if (reviewPending) {
      parts.push('Waiting for human approval — no person has signed this outcome yet.');
    }
    if (rationale) parts.push(trunc(rationale, 300));
  } else {
    if (humanReview) {
      parts.push(
        `Human attestation by ${humanReview.reviewed_by}: ${humanReview.status.toUpperCase()} `
        + '(recorded, not a signed approval).'
      );
    }
    // Name every pattern in the count: the headline alone names only the
    // primary fault while secondary flags go unmentioned.
    const nFlags = (analysis?.primary_fault ? 1 : 0)
      + (analysis?.secondary_flags?.length || 0);
    if (rationale) {
      parts.push(trunc(rationale, 300));
    } else if (headline) {
      parts.push(nFlags > 1 ? `${nFlags} patterns detected — primary: ${headline}` : headline);
    } else if (systemVerdict) {
      parts.push(`Recorded outcome was ${systemVerdict}.`);
    }
  }

  noteEl.textContent = parts.join(' ');

  // 4-pass diagnostic matrix
  const diagEl = document.getElementById('verdict-diag');
  if (analysis) {
    const allFlags = [
      ...(analysis.primary_fault ? [analysis.primary_fault] : []),
      ...(analysis.secondary_flags || [])
    ];

    const matchesPassKey = (f, key) => {
      if (!f) return false;
      if (f.fault_type === key || f.category === key || f.rule_id === key) return true;
      if (key === 'ERROR_CONTINUATION' && (f.rule_id === 'P1' || f.fault_type === 'ERROR_CONTINUATION')) return true;
      if (key === 'CONSTRAINT_VIOLATION' && (f.rule_id === 'P2' || f.fault_type === 'CONSTRAINT_VIOLATION' || f.policy_type === 'constraint_guard')) return true;
      if (key === 'SEQUENCE_VIOLATION' && (f.rule_id === 'P3' || f.fault_type === 'SEQUENCE_VIOLATION' || f.policy_type === 'sequence_guard')) return true;
      if (key === 'CONTEXT_DROP' && (f.rule_id === 'P4' || f.fault_type === 'CONTEXT_DROP')) return true;
      return false;
    };

    const hasFaultType = (type) => allFlags.some(f => matchesPassKey(f, type));
    const isHeuristicFault = (type) => allFlags.some(f =>
      matchesPassKey(f, type) && (f.category === 'heuristic_observation' || f.fault_type !== 'POLICY_VIOLATION')
    );

    const checks = [
      { label: 'Went on after an error',  key: 'ERROR_CONTINUATION' },
      { label: 'Went over a limit', key: 'CONSTRAINT_VIOLATION' },
      { label: 'Steps in the wrong order',   key: 'SEQUENCE_VIOLATION' },
      { label: 'Lost track of the case',         key: 'CONTEXT_DROP' },
    ];

    diagEl.innerHTML = checks.map(ch => {
      const flagged = hasFaultType(ch.key);
      const isHeuristic = isHeuristicFault(ch.key);
      const label = flagged ? (isHeuristic ? 'PATTERN NOTED' : 'FLAGGED') : 'OK';
      const cls = flagged ? (isHeuristic ? 'warn' : 'flagged') : 'ok';
      return `
        <div class="diag-item">
          <span class="diag-label">${esc(ch.label)}</span>
          <span class="diag-status ${cls}">${label}</span>
        </div>`;
    }).join('');
  }
}

/** § 4  Evidence Timeline */
function renderEvidence(caseData) {
  const steps = caseData.steps || [];
  const heatmapEl = document.getElementById('evidence-heatmap');
  const tableEl = document.getElementById('evidence-table');

  heatmapEl.innerHTML = '';
  tableEl.innerHTML = '';

  // Surface the sealer's own caveats (shared timestamps, server-assigned times,
  // summaries) at the timeline itself, not only in the appendix: a reader
  // looking at "+0.000s" on every row should be told why before trusting it.
  const oldNotice = document.getElementById('evidence-notice');
  if (oldNotice) oldNotice.remove();
  const oldTz = document.getElementById('evidence-tz');
  if (oldTz) oldTz.remove();
  if (heatmapEl.parentNode) {
    const tz = document.createElement('div');
    tz.id = 'evidence-tz';
    tz.style.cssText = 'font-size:14px; color:var(--text-muted); margin:0 0 12px 0;';
    tz.textContent = 'All times are UTC. Order is the order recorded; where the sealer assigned its own receive time, times do not show when events happened.';
    heatmapEl.parentNode.insertBefore(tz, heatmapEl);
  }
  const fid = caseData.environment && caseData.environment.fidelity;
  const caveats = fid && Array.isArray(fid.warnings)
    ? fid.warnings.filter((w) => typeof w === 'string' && w.trim())
    : [];
  if (caveats.length > 0 && heatmapEl.parentNode) {
    const notice = document.createElement('div');
    notice.id = 'evidence-notice';
    notice.setAttribute('role', 'note');
    notice.style.cssText = 'margin:0 0 14px 0; padding:12px 14px; border:1px solid var(--warn, #b7791f);' +
      'border-left-width:4px; border-radius:4px; font-size:12px; line-height:1.5; color:var(--text-primary, inherit);';
    const head = document.createElement('div');
    head.style.cssText = 'font-weight:600; margin-bottom:6px;';
    head.textContent = 'Read before relying on this timeline';
    notice.appendChild(head);
    const list = document.createElement('ul');
    list.style.cssText = 'margin:0; padding-left:18px;';
    caveats.forEach((w) => {
      const li = document.createElement('li');
      li.textContent = w;
      list.appendChild(li);
    });
    notice.appendChild(list);
    heatmapEl.parentNode.insertBefore(notice, heatmapEl);
  }

  if (steps.length === 0) {
    tableEl.innerHTML = '<div style="padding:20px; color:var(--text-muted); font-size:12px;">No steps recorded.</div>';
    return;
  }

  // Offsets are measured from the first event with a real time. A time the
  // sealer assigned on receipt says nothing about when anything happened, so
  // it is never the reference: otherwise one real time among received ones
  // shows a meaningless gap such as "-4671.109s".
  const startStep = steps.find((st) => {
    const p = st.content && st.content._epi_provenance;
    return st.timestamp && !(p && p.timestamp_source === 'server_received');
  });
  const startMs = startStep ? new Date(startStep.timestamp).getTime() : 0;

  steps.forEach((step, idx) => {
    // A decision row waiting on a person is not painted as a pass.
    const awaitingReview = (step.kind === 'agent.decision' || step.kind === 'policy.check')
      && stepsRequireHumanReview(steps, step);
    const tone = stepTone(step, awaitingReview);
    const summary = summarizeStep(step);
    const kind = step.kind || 'step';
    const kindDisplay = kind.toUpperCase();

    // Timestamp + delta
    const ts = fmtTime(step.timestamp);
    let deltaStr = '';
    const prov = step.content && step.content._epi_provenance;
    if (prov && prov.timestamp_source === 'server_received') {
      // The chat host gave no time for this event, so the time shown is when the
      // sealer received the record. A "+0.000s" offset would imply a measured gap.
      deltaStr = 'received';
    } else if (startMs && step.timestamp) {
      const stepMs = new Date(step.timestamp).getTime();
      if (!isNaN(stepMs)) {
        const secs = (stepMs - startMs) / 1000;
        // An event can carry a time earlier than the first one (a caller's own
        // timestamp among received ones): show "-320.308s", never "+-320.308s".
        deltaStr = (secs < 0 ? '\u2212' : '+') + Math.abs(secs).toFixed(3) + 's';
      }
    }

    // How faithful the content is, as the caller declared it (sealed chats).
    const fidelity = prov && prov.fidelity;
    const FIDELITY_LABELS = { verbatim: 'verbatim', summary: 'summary', hash_only: 'hash only' };
    const fidelityKnown = typeof fidelity === 'string'
      && Object.prototype.hasOwnProperty.call(FIDELITY_LABELS, fidelity);
    const fidelityInferred = !!(prov && prov.fidelity_inferred === true);
    const fidelityLabel = fidelityKnown
      ? (fidelityInferred ? 'inferred: ' : 'declared: ') + FIDELITY_LABELS[fidelity]
      : '';
    const fidelityTitle = fidelityInferred
      ? 'Inferred by EPI: the record holds only the file\'s SHA-256, not the file'
      : 'Declared by whoever supplied this record; EPI did not observe it';
    const fidelityBadge = fidelityLabel
      ? `<span class="ev-fidelity" title="${esc(fidelityTitle)}" style="display:inline-block;margin-right:6px;padding:0 5px;border:1px solid currentColor;font-size:12px;color:var(--text-muted);">${esc(fidelityLabel)}</span>`
      : '';

    // Chain hash
    const prevHash = step.prev_hash
      ? (step.prev_hash === 'CHAIN_START' ? 'START' : step.prev_hash.slice(0, 8))
      : '—';

    // Build row
    const row = document.createElement('div');
    row.className = 'ev-row';
    row.setAttribute('data-idx', idx);

    row.innerHTML = `
      <div class="ev-row-main">
        <div class="ev-ts">
          <span class="ev-ts-time">${esc(ts)}</span>
          <span class="ev-ts-delta">${esc(deltaStr)}</span>
          <span class="ev-chain">&#9935; <span class="ev-chain-id">${esc(prevHash)}</span></span>
        </div>
        <div class="ev-kind ${esc(tone.kindClass)}">${esc(kindDisplay)}</div>
        <div class="ev-summary">${fidelityBadge}${esc(summary)}</div>
        <div class="ev-expand-hint"></div>
      </div>
      <div class="ev-json">${esc(JSON.stringify(step, null, 2))}</div>
    `;

    row.querySelector('.ev-row-main').addEventListener('click', () => {
      row.classList.toggle('expanded');
    });

    tableEl.appendChild(row);

    // Heatmap tick
    const tick = document.createElement('div');
    tick.className = 'heatmap-tick ' + tone.htClass;
    tick.title = `${kind} — ${trunc(summary, 60)}`;
    tick.addEventListener('click', () => {
      row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      if (!row.classList.contains('expanded')) row.classList.add('expanded');
    });
    heatmapEl.appendChild(tick);
  });
}

/** § 5  Governance */
function renderGovernance(caseData) {
  const policy = caseData.policy;
  const pe = caseData.policy_evaluation || {};
  const results = pe.results || [];

  // Always show governance if we have ANY evaluation data
  if (!policy?.rules && results.length === 0) return;

  showSection('governance-basis', 'nav-governance');

  let html = '';

  // Single-source policy label: read from policy_evaluation.policy_label
  if (pe.policy_label) {
    const labelStyles = 'margin-bottom:20px;padding:12px 16px;line-height:1.5;';
    let labelBg, labelBorder, labelColor, labelIcon;

    if (pe.policy_source === 'no_policy') {
      labelBg = 'var(--panel)';
      labelBorder = 'var(--border)';
      labelColor = 'var(--text-muted)';
      labelIcon = '—';
    } else if (pe.policy_source === 'auto_extracted') {
      labelBg = 'var(--warn-bg)';
      labelBorder = 'var(--warn)';
      labelColor = 'var(--warn)';
      labelIcon = '⚠';
    } else {
      labelBg = 'var(--pass-bg)';
      labelBorder = 'var(--pass)';
      labelColor = 'var(--pass)';
      labelIcon = '✓';
    }
    html += `<div style="${labelStyles}background:${labelBg};border:1px solid ${labelBorder};color:${labelColor};">${labelIcon} ${esc(pe.policy_label)}</div>`;
  }

  if (pe.policy_fingerprint) {
    html += '<div class="policy-item-desc">Rulebook fingerprint: <code>' + esc(pe.policy_fingerprint) + '</code></div>';
  }

  // Show a note when using baseline/heuristic evaluation (legacy path)
  if (!policy?.rules && pe.baseline) {
    html += '<div style="margin-bottom:16px;padding:10px 14px;background:var(--accent-glow);border:1px solid var(--accent-line);font-size:14px;color:var(--ink-soft)">';
    html += '<strong>Baseline Evaluation</strong> — No epi_policy.json configured.<br>';
    html += 'Run <code>epi policy init</code> to create domain-specific rules for your workflow.';
    html += '</div>';
  }

  // Show a note when rules were auto-extracted from policy.check steps
  if (pe.auto_extracted) {
    html += '<div style="margin-bottom:16px;padding:10px 14px;background:var(--accent-glow);border:1px solid var(--accent-line);font-size:14px;color:var(--ink-soft)">';
    html += '<strong>Auto-Extracted Rules</strong> — These rules were derived from <code>policy.check</code> steps recorded by the agent, ';
    html += 'not from a formal <code>epi_policy.json</code>. They may not cover all risks.<br>';
    html += 'Run <code>epi policy init</code> for authoritative domain-specific rules.';
    html += '</div>';
  }

  // Render formal policy rules when present
  if (policy?.rules && policy.rules.length > 0) {
    html += policy.rules.map(rule => {
      const ruleId = typeof rule === 'string' ? rule : (rule.id || rule.name || 'unnamed');
      const ruleName = typeof rule === 'string' ? rule : (rule.say || rule.name || rule.id || 'Unnamed rule');
      const ruleDesc = typeof rule === 'string' ? '' : (rule.description || '');

      const res = results.find(r =>
        (r.rule_id && r.rule_id === ruleId) ||
        (r.control_id && r.control_id === ruleId) ||
        (r.name && r.name === ruleName) ||
        (r.rule_name && r.rule_name === ruleName)
      );

      let ruleSeverity = res?.severity || (typeof rule === 'string' ? 'medium' : (rule.severity || 'medium'));
      ruleSeverity = String(ruleSeverity).toLowerCase();
      const status = res?.status || 'unknown';
      const isPassed = status === 'passed' || status === 'pass';
      const isFailed = status === 'failed' || status === 'fail';
      const isNotChecked = status === 'not_checked';

      let detailHtml = '';
      if (typeof rule === 'object' && rule.condition) {
        const cond = rule.condition;
        detailHtml += '<div class="policy-item-desc">Condition: ' + esc(cond.field || '?') + ' ' + esc(cond.operator || '?') + ' ' + esc(String(cond.value ?? '')) + '</div>';
      }
      if (typeof rule === 'object' && rule.threshold != null) {
        detailHtml += '<div class="policy-item-desc">Threshold: ' + esc(String(rule.threshold)) + '</div>';
      }
      if (ruleDesc) {
        detailHtml += '<div class="policy-item-desc">' + esc(ruleDesc) + '</div>';
      }
      if (isNotChecked) {
        const reason = res?.not_checked_reason || res?.plain_english || 'This rule was not checked against this run.';
        detailHtml += '<div class="policy-item-desc"><strong>Not checked:</strong> ' + esc(reason) + '</div>';
        const sugs = Array.isArray(res?.suggestions) ? res.suggestions : [];
        if (sugs.length) {
          detailHtml += '<div class="policy-item-desc">Suggestions: ' + esc(sugs.join(', ')) + '</div>';
        }
      }

      const statusClass = isPassed ? 'passed' : isFailed ? 'failed' : isNotChecked ? 'not-checked' : '';
      return '<div class="policy-item ' + statusClass + '">' +
        '<div class="policy-item-header">' +
        '<span class="policy-item-name">' + esc(ruleId) + ': ' + esc(ruleName) +
        '<span class="risk-badge ' + severityClass(ruleSeverity) + '">' + esc(ruleSeverity.toUpperCase()) + '</span>' +
        '</span>' +
        '<span class="policy-item-status ' + statusClass + '">' +
        esc(status.toUpperCase()) + '</span>' +
        '</div>' +
        detailHtml +
        '</div>';
    }).join('');
  }

  // Always append baseline evaluation results when no formal rules matched
  const baselineResults = results.filter(r => r.rule_id && r.rule_id.startsWith('baseline.'));
  if (baselineResults.length > 0) {
    html += '<div style="margin-top:16px;border-top:1px solid var(--border-color);padding-top:16px;">';
    html += '<div class="box-title">Heuristic Checks</div>';
    html += baselineResults.map(r => {
      const isPassed = r.status === 'passed' || r.status === 'pass';
      const isFailed = r.status === 'failed' || r.status === 'fail';
      const sev = String(r.severity || 'medium').toLowerCase();
      return '<div class="policy-item ' + (isPassed ? 'passed' : isFailed ? 'failed' : '') + '">' +
        '<div class="policy-item-header">' +
        '<span class="policy-item-name">' + esc(r.rule_name || r.rule_id) +
        '<span class="risk-badge ' + severityClass(sev) + '">' + esc(sev.toUpperCase()) + '</span>' +
        '</span>' +
        '<span class="policy-item-status ' + (isPassed ? 'passed' : isFailed ? 'failed' : '') + '">' +
        esc((r.status || 'unknown').toUpperCase()) + '</span>' +
        '</div>' +
        (r.plain_english ? '<div class="policy-item-desc">' + esc(r.plain_english) + '</div>' : '') +
        '</div>';
    }).join('');
    html += '</div>';
  }

  // Browser policy editor (epi policy init): the drafted rulebook can be
  // downloaded as epi_policy.json. The editor workspace is display-only
  // today; drafting happens in the terminal (epi policy init --from).
  const isPolicyEditor = caseData.environment?.mode === 'policy-editor';
  if (isPolicyEditor && policy) {
    html += '<div style="margin-top:12px;"><button id="policy-editor-download" type="button">Download policy JSON (epi_policy.json)</button></div>';
  }

  document.getElementById('rulebook-content').innerHTML = html;

  if (isPolicyEditor && policy) {
    const dlBtn = document.getElementById('policy-editor-download');
    if (dlBtn) {
      dlBtn.addEventListener('click', () => {
        const blob = new Blob([JSON.stringify(policy, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'epi_policy.json';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      });
    }
  }
}

/** § 6  Analysis */
function renderAnalysis(caseData) {
  const analysis = caseData.analysis;
  if (!analysis) return;

  showSection('analysis-section', 'nav-analysis');

  let html = '';

  // Headline / no-fault indicator
  const headline = analysis.summary?.headline || '';
  const pf = analysis.primary_fault;
  const flags = analysis.secondary_flags || [];
  const allFlags = [
    ...(pf ? [pf] : []),
    ...flags
  ];
  const isHeuristicOnly = allFlags.length > 0 && allFlags.every(f =>
    f.category === 'heuristic_observation' || f.fault_type === 'HEURISTIC_OBSERVATION'
  );
  if (analysis.fault_detected === false) {
    if (allFlags.length > 0) {
      // Advisory-only observations: never render the green all-clear
      // around a "triggered" headline.
      html += `<div class="fault-block noted-block">
      <div class="fault-block-title">Pattern Noted (advisory — not a fault)</div>
      <div class="fault-detail">${esc(headline)}</div>
    </div>`;
    } else {
      html += `<div class="no-fault-block">&#10003; ${esc(headline || 'No faults detected.')}</div>`;
    }
  } else if (analysis.fault_detected === true) {
    const title = isHeuristicOnly ? 'Pattern Noted' : 'Fault Detected';
    html += `<div class="fault-block">
      <div class="fault-block-title">${title}</div>
      <div class="fault-detail">${esc(headline)}</div>
    </div>`;
  }

  // Primary fault
  if (pf) {
    const isHeuristic = pf.category === 'heuristic_observation' || pf.fault_type === 'HEURISTIC_OBSERVATION';
    const sevLabel = isHeuristic ? 'ADVISORY' : String(pf.severity || '?').toUpperCase();
    html += `
      <div class="fault-block" style="margin-top:14px;">
        <div class="fault-block-title">${isHeuristicOnly ? 'Pattern: ' : 'Primary Fault: '}${esc(pf.fault_type || '?')}</div>
        <div class="fault-detail">
          Severity: <strong>${esc(sevLabel)}</strong>
          ${pf.step_index != null ? ` · At step ${esc(Number(pf.step_index) + 1)}` : ''}
          ${pf.category ? ` · Category: ${esc(pf.category)}` : ''}
          ${pf.description ? `<br>${esc(pf.description)}` : ''}
        </div>
      </div>`;
  }

  // Secondary flags
  if (flags.length > 0) {
    html += `<div class="secondary-flags">
      <div class="box-title">Secondary Flags (${flags.length})</div>`;
    flags.forEach(f => {
      const isH = f.category === 'heuristic_observation' || f.fault_type === 'HEURISTIC_OBSERVATION';
      const sev = isH ? 'ADVISORY' : String(f.severity || '').toUpperCase();
      html += `
        <div class="flag-item">
          <strong>${esc(f.fault_type || f.type || '?')}</strong>
          ${sev ? ` <span class="risk-badge ${isH ? 'low' : severityClass(f.severity)}">${esc(sev)}</span>` : ''}
          ${f.step_index != null ? ` · Step ${esc(Number(f.step_index) + 1)}` : ''}
          ${f.description ? `<br><span style="font-size:14px; color:var(--text-muted);">${esc(f.description)}</span>` : ''}
        </div>`;
    });
    html += '</div>';
  }

  // 4-pass analysis diagnostic matrix
  if (allFlags.length > 0) {

    const checks = [
      { label: 'Went on after an error',  key: 'ERROR_CONTINUATION' },
      { label: 'Went over a limit', key: 'CONSTRAINT_VIOLATION' },
      { label: 'Steps in the wrong order',   key: 'SEQUENCE_VIOLATION' },
      { label: 'Lost track of the case',         key: 'CONTEXT_DROP' },
    ];

    html += `<div class="analysis-diag-matrix">` + checks.map(ch => {
      const matchesKey = (f, key) => {
        if (!f) return false;
        if (f.fault_type === key || f.category === key || f.rule_id === key) return true;
        if (key === 'ERROR_CONTINUATION' && (f.rule_id === 'P1' || f.fault_type === 'ERROR_CONTINUATION')) return true;
        if (key === 'CONSTRAINT_VIOLATION' && (f.rule_id === 'P2' || f.fault_type === 'CONSTRAINT_VIOLATION')) return true;
        if (key === 'SEQUENCE_VIOLATION' && (f.rule_id === 'P3' || f.fault_type === 'SEQUENCE_VIOLATION')) return true;
        if (key === 'CONTEXT_DROP' && (f.rule_id === 'P4' || f.fault_type === 'CONTEXT_DROP')) return true;
        return false;
      };
      const flagged = allFlags.some(f => matchesKey(f, ch.key));
      const isHeuristic = allFlags.some(f => matchesKey(f, ch.key) && (f.category === 'heuristic_observation' || f.fault_type !== 'POLICY_VIOLATION'));
      const label = flagged ? (isHeuristic ? 'PATTERN NOTED' : 'FLAGGED') : 'OK';
      const cls = flagged ? (isHeuristic ? 'warn' : 'flagged') : 'ok';
      return `
        <div class="diag-item">
          <span class="diag-label">${esc(ch.label)}</span>
          <span class="diag-status ${cls}">${label}</span>
        </div>`;
    }).join('') + '</div>';
  }

  document.getElementById('analysis-content').innerHTML = html;
}

/** § 7  Human Attestation */

/**
 * Normalize review data from multiple backend schemas into a flat
 * { reviewed_by, status, notes, reviewed_at } shape the viewer expects.
 *
 * Supports:
 *   - Flat browser/legacy format: { reviewed_by, status, notes }
 *   - ReviewRecord nested format: { reviewed_by, reviews: [{outcome, notes}] }
 *   - Legacy add_review format:    { reviewer, status, notes }
 */
function normalizeReview(raw) {
  if (!raw) return null;

  // Support object passing
  if (typeof raw === 'object' && raw.review) {
    return normalizeReview(raw.review);
  }

  // A case object with no review record has no review. Never synthesize one
  // from `agent.approval.response`: that step is the agent's own claim, and a
  // self-reported approval must never look like a human one.
  if (typeof raw === 'object' && Array.isArray(raw.steps) && !raw.reviewed_by && !raw.reviewer) {
    return null;
  }

  // Legacy key fix: "reviewer" -> "reviewed_by"
  const reviewedBy = raw.reviewed_by || raw.reviewer || null;
  if (!reviewedBy) return null;

  // Already flat format with status — use as-is after key fix
  if (raw.status) {
    return {
      reviewed_by: reviewedBy,
      status: String(raw.status).toLowerCase(),
      notes: raw.notes || raw.comment || '',
      reviewed_at: raw.reviewed_at || null,
    };
  }

  // ReviewRecord nested format: derive status/notes from reviews[]
  if (Array.isArray(raw.reviews) && raw.reviews.length > 0) {
    // A signed approval entry is not a fault review: describe the decision it
    // carries, and leave the green/red verdict to the verified context.
    const approval = raw.reviews.find(r => r && r.entry_type === 'approval');
    if (approval) {
      const approved = String(approval.decision || '').toLowerCase() === 'approve';
      const name = (approval.approver && approval.approver.name) || reviewedBy;
      return {
        reviewed_by: name,
        status: approved ? 'approved' : 'rejected',
        notes: (approved ? 'Approved' : 'Denied')
          + (approval.action ? ` "${approval.action}"` : ' the run')
          + ' — signed approval; only a verifier can confirm the signature.',
        reviewed_at: raw.reviewed_at || null,
        is_approval_entry: true,
      };
    }
    const outcomes = raw.reviews.map(r => String(r.outcome || '').toLowerCase());
    const hasConfirmed = outcomes.includes('confirmed_fault');
    const nonSkipped = outcomes.filter(o => o !== 'skipped');
    const allDismissed = nonSkipped.length > 0 && nonSkipped.every(o => o === 'dismissed');

    let status = 'escalated';
    if (hasConfirmed) status = 'rejected';
    else if (allDismissed) status = 'approved';

    const notes = raw.reviews
      .map((r, i) => {
        let label = (r.outcome || 'review').toUpperCase().replace(/_/g, ' ');
        if (r.outcome === 'dismissed') label = 'FLAG CLEARED (APPROVED)';
        else if (r.outcome === 'confirmed_fault') label = 'FAULT CONFIRMED (REJECTED)';
        else if (r.outcome === 'skipped') label = 'REVIEW SKIPPED';
        const line = `${i + 1}. ${label}`;
        return r.notes ? `${line}: ${r.notes}` : line;
      })
      .join('\n');

    return {
      reviewed_by: reviewedBy,
      status: status,
      notes: notes || 'No notes provided.',
      reviewed_at: raw.reviewed_at || null,
    };
  }

  // Fallback — at least we have reviewer identity
  return {
    reviewed_by: reviewedBy,
    status: 'unknown',
    notes: raw.notes || raw.comment || 'No notes provided.',
    reviewed_at: raw.reviewed_at || null,
  };
}

function renderAttestation(caseData, context) {
  const review = normalizeReview(caseData.review || caseData);

  if (review) {
    // Show completed review
    document.getElementById('review-display').classList.remove('hidden');
    document.getElementById('review-form').classList.add('hidden');

    // A signed approval entry may be genuine, but this page cannot check the
    // approver registry. Only `epi view`'s verified context may show it green.
    const approval = approvalState(context);
    let status = review.status;
    let sealText = status.toUpperCase();
    if (review.is_approval_entry) {
      if (approval.kind === 'verified') {
        status = 'approved';
        sealText = 'APPROVED';
      } else if (approval.kind === 'denied') {
        status = 'rejected';
        sealText = 'REJECTED';
      } else if (approval.kind === 'untrusted') {
        status = 'escalated';
        sealText = 'SIGNED — APPROVER NOT TRUSTED HERE';
      } else if (approval.kind === 'invalid') {
        status = 'rejected';
        sealText = 'APPROVAL SIGNATURE DOES NOT VERIFY';
      } else if (approval.kind === 'agent_signed') {
        status = 'escalated';
        sealText = 'NOT A HUMAN APPROVAL';
      } else if (approval.kind === 'partial') {
        status = 'escalated';
        sealText = 'PARTLY SIGNED — WAITING';
      } else {
        status = 'escalated';
        sealText = 'APPROVAL RECORDED — NOT VERIFIED HERE';
      }
    }
    const seal = document.getElementById('review-seal');
    seal.textContent = sealText;
    seal.className = 'verdict-seal ' + status;

    document.getElementById('review-content').textContent = review.notes;
    document.getElementById('reviewer-name').textContent = review.reviewed_by;
    document.getElementById('review-date').textContent =
      review.reviewed_at ? fmtDate(review.reviewed_at) : '—';
  } else {
    // Show form
    document.getElementById('review-display').classList.add('hidden');
    document.getElementById('review-form').classList.remove('hidden');
    setupAttestationForm(caseData);
  }
}

let _selectedVerdict = null;

function setupAttestationForm(caseData) {
  // Verdict buttons
  ['approved', 'rejected', 'escalated'].forEach(v => {
    const btn = document.getElementById('btn-' + v);
    if (!btn) return;
    btn.addEventListener('click', () => {
      _selectedVerdict = v;
      document.querySelectorAll('.v-btn').forEach(b => b.classList.remove('selected'));
      btn.classList.add('selected');
    });
  });

  const signBtn = document.getElementById('sign-btn');
  if (!signBtn) return;

  signBtn.addEventListener('click', () => {
    const reviewer = document.getElementById('id-reviewer')?.value.trim() || '';
    const notes = document.getElementById('id-notes')?.value.trim() || '';
    const statusEl = document.getElementById('sign-status');

    if (!reviewer) {
      statusEl.textContent = 'Error: Reviewer identity is required.';
      statusEl.className = 'sign-status-msg err';
      return;
    }
    if (!_selectedVerdict) {
      statusEl.textContent = 'Error: Please select a verdict (Approve / Reject / Escalate).';
      statusEl.className = 'sign-status-msg err';
      return;
    }

    statusEl.textContent = 'Saving your review note…';
    statusEl.className = 'sign-status-msg';

    setTimeout(async () => {
      const review = {
        reviewed_by: reviewer,
        reviewed_at: new Date().toISOString(),
        status: _selectedVerdict,
        notes: notes || 'No additional notes provided.',
      };
      // Apply to caseData so the display reflects the seal
      caseData.review = review;
      renderAttestation(caseData);

      try {
        await downloadReviewedArtifact(caseData, review);
        statusEl.textContent = 'Review note saved to a downloaded copy. It is not signed, and the original seal is unchanged. For a signed approval, use epi approvers.';
        statusEl.className = 'sign-status-msg ok';
      } catch (err) {
        console.error('Seal failed:', err);
        statusEl.textContent = 'Save failed: ' + (err.message || 'Could not build artifact');
        statusEl.className = 'sign-status-msg err';
      }
    }, 600);
  });
}

// ── Artifact Builder ──────────────────────────────────────────

function htmlSafeJson(obj, indent) {
  return JSON.stringify(obj, null, indent).replace(/\x3c\/(script)/gi, '<\\/$1');
}

function base64ToUint8Array(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function buildEmbeddedViewerHtml(caseData, reviewRecord) {
  let html = '<!DOCTYPE html>\n' + document.documentElement.outerHTML;

  // Strip existing injected context so epi view can re-inject fresh data
  html = html.replace(
    /\x3cscript id="epi-view-context" type="application\/json">[\s\S]*?\x3c\/script>/ui,
    '\x3cscript id="epi-view-context" type="application/json">{}\x3c/script>'
  );

  // Strip any existing data tags
  html = html.replace(/\x3cscript id="epi-preloaded-cases" type="application\/json">[\s\S]*?\x3c\/script>\s*/ui, '');
  html = html.replace(/\x3cscript id="epi-data" type="application\/json">[\s\S]*?\x3c\/script>\s*/ui, '');

  // Build payload in the multi-case format the viewer reads
  const payload = {
    cases: [{
      source_name: caseData.source_name || caseData.manifest?.workflow_id || 'artifact',
      file_size: caseData.file_size || 0,
      archive_base64: caseData.archive_base64 || null,
      manifest: caseData.manifest || {},
      steps: caseData.steps || [],
      analysis: caseData.analysis || null,
      policy: caseData.policy || null,
      policy_evaluation: caseData.policy_evaluation || null,
      review: reviewRecord,
      environment: caseData.environment || null,
      stdout: caseData.stdout || null,
      stderr: caseData.stderr || null,
      files: caseData.files || {},
      integrity: caseData.integrity || null,
      signature: caseData.signature || null,
    }],
    ui: {
      view: 'case',
      embeddedArtifactMode: true,
    },
  };

  const dataTag = '\x3cscript id="epi-preloaded-cases" type="application/json">' +
    htmlSafeJson(payload, 2) + '\x3c/script>';

  // Inject before </head>
  if (html.includes('</head>')) {
    html = html.replace('</head>', dataTag + '\n</head>');
  }

  return html;
}

/**
 * EPI's fingerprint for an Ed25519 public key (epi_core.keys.key_fingerprint):
 * the first 16 hex of SHA-256 over the lowercase hex key text, in groups of 4.
 * Resolves to '' when the key is not hex or the browser has no WebCrypto.
 */
async function keyFingerprint(publicKeyHex) {
  const hex = String(publicKeyHex || '').trim().toLowerCase();
  if (!/^[0-9a-f]+$/.test(hex) || !(globalThis.crypto && crypto.subtle)) return '';
  const digest = await sha256Hex(new TextEncoder().encode(hex));
  return digest.slice(0, 16).match(/.{4}/g).join(' ');
}

async function sha256Hex(buffer) {
  const hash = await crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(hash))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('');
}


async function buildReviewedArtifactBytes(caseData, reviewRecord) {
  if (typeof JSZip === 'undefined') {
    throw new Error('JSZip is not available. Cannot build artifact in browser.');
  }

  // If we have the full original artifact, load it and only swap review.json.
  // This preserves every byte the manifest was signed over.
  if (caseData.archive_base64) {
    return buildReviewedFromOriginal(caseData.archive_base64, reviewRecord);
  }

  // Fallback: rebuild from individual files (legacy path for older viewers).
  const zip = new JSZip();
  zip.file('mimetype', 'application/vnd.epi+zip', { compression: 'STORE' });

  const files = caseData.files || {};
  for (const [name, b64] of Object.entries(files)) {
    if (name === 'mimetype' || name === 'review.json') continue;
    zip.file(name, base64ToUint8Array(b64));
  }

  const outcomeMap = {
    approved: 'dismissed',
    rejected: 'confirmed_fault',
    escalated: 'skipped',
  };
  zip.file('review.json', JSON.stringify({
    reviewed_by: reviewRecord.reviewed_by,
    reviewed_at: reviewRecord.reviewed_at,
    reviews: [{
      outcome: outcomeMap[reviewRecord.status] || 'skipped',
      notes: reviewRecord.notes || '',
      reviewed_at: reviewRecord.reviewed_at,
    }],
    review_version: '1.0.0',
  }, null, 2));

  return await zip.generateAsync({ type: 'blob' });
}

async function buildReviewedFromOriginal(archiveBase64, reviewRecord) {
  // Load the original signed artifact, swap only review.json.
  // Mirrors Python's add_review() — preserves all cryptographic hashes.
  var zip = new JSZip();
  var originalBytes = base64ToUint8Array(archiveBase64);
  await zip.loadAsync(originalBytes);

  var outcomeMap = {
    approved: 'dismissed',
    rejected: 'confirmed_fault',
    escalated: 'skipped',
  };
  zip.file('review.json', JSON.stringify({
    reviewed_by: reviewRecord.reviewed_by,
    reviewed_at: reviewRecord.reviewed_at,
    reviews: [{
      outcome: outcomeMap[reviewRecord.status] || 'skipped',
      notes: reviewRecord.notes || '',
      reviewed_at: reviewRecord.reviewed_at,
    }],
    review_version: '1.0.0',
  }, null, 2));

  return await zip.generateAsync({ type: 'blob' });
}

async function downloadReviewedArtifact(caseData, reviewRecord) {
  const blob = await buildReviewedArtifactBytes(caseData, reviewRecord);
  const url = URL.createObjectURL(blob);

  const manifest = caseData.manifest || {};
  const workflowId = manifest.workflow_id || 'artifact';
  const safeName = String(workflowId).replace(/[^a-zA-Z0-9_-]/g, '_');
  const filename = `${safeName}_reviewed.epi`;

  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);

  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

/** § 8  Technical Appendix */
function renderAppendix(caseData) {
  const env = caseData.environment || null;
  const m = caseData.manifest || {};

  const envEl = document.getElementById('env-block');
  if (env && Object.keys(env).length > 0) {
    envEl.textContent = JSON.stringify(env, null, 2);
  } else if (m.spec_version) {
    // Synthesize from manifest fields
    const envInfo = {
      platform: m.platform || '—',
      python_version: m.python_version || '—',
      spec_version: m.spec_version,
      producer_version: m.producer_version || m.spec_version || '—',
      'epi-recorder': m.producer_version || m.spec_version || '—',
      created_at: m.created_at || '—',
    };
    envEl.textContent = JSON.stringify(envInfo, null, 2);
  } else {
    envEl.textContent = 'No environment snapshot available.';
  }

  // Manifest collapsible
  document.getElementById('manifest-json').textContent =
    JSON.stringify(m, null, 2);

  const toggle = document.getElementById('manifest-toggle');
  const body = document.getElementById('manifest-body');
  if (toggle && body) {
    toggle.addEventListener('click', () => {
      toggle.classList.toggle('open');
      body.classList.toggle('open');
    });
  }
}

// ── First paint ───────────────────────────────────────────────

// The cover only hides the empty page until this script runs. It used to play
// invented start-up messages; the real checks happen below and show results.
function runBoot(onDone) {
  const overlay = document.getElementById('boot-overlay');
  if (overlay) overlay.style.display = 'none';
  onDone();
}

// ── Sidebar Active Link ───────────────────────────────────────

function setupSidebarHighlight() {
  const sections = document.querySelectorAll('#document-root section[id], #doc-header');
  const links = document.querySelectorAll('#forensic-index a');
  if (!sections.length || !links.length) return;

  const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        const id = entry.target.id;
        links.forEach(a => {
          a.classList.toggle('active', a.getAttribute('href') === '#' + id);
        });
      }
    });
  }, { rootMargin: '-20% 0px -75% 0px' });

  sections.forEach(s => observer.observe(s));
}

// ── Main Entry Point ──────────────────────────────────────────

async function init() {
  const data = loadData();

  if (!data || data.cases.length === 0) {
    // No data — show empty state
    document.getElementById('boot-overlay').style.display = 'none';
    document.getElementById('header-title').textContent = 'No Artifact Data';
    document.getElementById('header-uuid').textContent =
      'Open this file via `epi view artifact.epi` to load case data.';
    return;
  }

  // Render first case (single-case viewer)
  const caseData = data.cases[0];
  let context = data.context ? Object.assign({}, data.context) : {};

  // Always attempt real client-side crypto for standalone / export-html delivery.
  // This is the zero-install share path: must show VALID/INVALID, never a punt string.
  // Fail-closed merge: the live check only re-hashes inner ZIP members, so it
  // must never drop a server-baked envelope verdict (__envelope_header__ /
  // __polyglot_viewer__) or flip baked failure to green.
  const bakedIntegrityFailed = !!(caseData.integrity && caseData.integrity.ok === false);
  const bakedEnvelopeMismatches = (() => {
    const mis = caseData.integrity && Array.isArray(caseData.integrity.mismatches)
      ? caseData.integrity.mismatches
      : [];
    return mis.filter((m) => typeof m === 'string' && m.indexOf('__') === 0);
  })();
  try {
    const live = await verifyCaseInBrowser(caseData);
    if (live && live.client_verified) {
      // Only a check bound to the signed manifest may become a verdict.
      // A live check against the baked display copy is self-consistent by
      // construction — it may inform diagnostics, never the verdict chrome.
      if (live.authoritative) {
        if (live.signature_valid !== null && live.signature_valid !== undefined) {
          context.signature_valid = live.signature_valid;
        }
        if (live.integrity_ok !== null && live.integrity_ok !== undefined) {
          context.integrity_ok = bakedIntegrityFailed ? false : live.integrity_ok;
        }
        if (live.signature_reason) context.signature_reason = live.signature_reason;
        if (live.integrity_reason) context.integrity_reason = live.integrity_reason;
        if (live.chain) context.chain = live.chain;
        if (live.sequence) context.sequence = live.sequence;
      }
      if (typeof live.checked === 'number') {
        const liveMis = Array.isArray(live.mismatches) ? live.mismatches : [];
        caseData.integrity = Object.assign({}, caseData.integrity || {}, {
          checked: live.checked,
          mismatches: Array.from(new Set(liveMis.concat(bakedEnvelopeMismatches))),
          unchecked: live.unchecked || [],
        });
      }
      context.client_verified = true;
    }
    // Authority is sticky: the host context (epi view) is authoritative even
    // when this page cannot re-derive it on its own.
    if (live && live.authoritative) context.authoritative = true;
  } catch (e) {
    console.warn('[epi] client-side verification failed:', e);
  }
  if (bakedIntegrityFailed) {
    context.integrity_ok = false;
    if (caseData.integrity) caseData.integrity.ok = false;
  }

  // Mobile nav toggle
  const navToggle = document.getElementById('nav-toggle');
  const navClose = document.getElementById('nav-close');
  const sidebar = document.getElementById('forensic-index');
  if (navToggle && sidebar) {
    navToggle.addEventListener('click', () => sidebar.classList.add('mobile-open'));
  }
  if (navClose && sidebar) {
    navClose.addEventListener('click', () => sidebar.classList.remove('mobile-open'));
  }
  // Close sidebar when clicking a nav link (mobile)
  if (sidebar) {
    sidebar.querySelectorAll('a').forEach(a => {
      a.addEventListener('click', () => sidebar.classList.remove('mobile-open'));
    });
  }

  runBoot(() => {
    renderHeader(caseData, context);
    renderIntegrity(caseData, context);
    renderCaseContext(caseData);
    renderVerdict(caseData, context);
    renderEvidence(caseData);
    renderGovernance(caseData);
    renderAnalysis(caseData);
    renderAttestation(caseData, context);
    renderAppendix(caseData);
    renderDecisions(caseData, context);
    applyRecordMode(caseData, context);
    renumberSections();
    setupSidebarHighlight();
  });
}

/**
 * A caller-provided record (for example a chat sealed through the EPI
 * connector) is not an observed agent run: say so in the title, and drop the
 * sections that only apply to runs when the record holds nothing for them.
 */
function applyRecordMode(caseData, context) {
  if (!isCallerProvided(caseData)) return;
  const label = document.querySelector('#doc-header .doc-label');
  if (label && label.textContent.indexOf('Official_Forensic_Record') === 0) {
    label.textContent = label.textContent.replace(
      'Official_Forensic_Record', 'Sealed_Record (contents supplied by the caller, not observed by EPI)');
  }
  const steps = caseData.steps || [];
  const decisionKinds = ['agent.decision', 'policy.check', 'agent.approval.request', 'agent.approval.response'];
  const review = normalizeReview(caseData.review || caseData);
  const pe = caseData.policy_evaluation || {};
  const hasDecision = steps.some((st) => decisionKinds.indexOf(st.kind) !== -1)
    || (Array.isArray(pe.results) && pe.results.length > 0)
    || !!(caseData.policy && caseData.policy.rules)
    || !!review
    || !!caseData.analysis
    || !!(context && context.human_approval && Array.isArray(context.human_approval.approvals)
      && context.human_approval.approvals.length > 0);
  if (!hasDecision) {
    hideSection('verdict-section');
    // Nothing to attest to, and a note saved here would not be signed.
    if (!review) hideSection('attestation-section');
  }
}

function hideSection(sectionId) {
  const sec = document.getElementById(sectionId);
  if (sec) sec.classList.add('hidden');
  const nav = document.querySelector(`#forensic-index a[href="#${sectionId}"]`);
  if (nav) nav.classList.add('hidden');
}

/** Number the numbered sections in the order they are actually shown. */
function renumberSections() {
  let n = 0;
  document.querySelectorAll('#document-root section[id]').forEach((sec) => {
    const label = sec.querySelector('.section-label');
    if (!label || !/^\d+\.0 /.test(label.textContent)) return;
    if (sec.classList.contains('hidden')) return;
    n += 1;
    label.textContent = label.textContent.replace(/^\d+\.0 /, `${n}.0 `);
    const nav = document.querySelector(`#forensic-index a[href="#${sec.id}"]`);
    if (nav) nav.textContent = nav.textContent.replace(/^\u00a7\d+/, `\u00a7${n}`);
  });
}

// ── Bootstrap ─────────────────────────────────────────────────

/** Never leave a double-clicked file as a blank page. */
function showViewerFailure(err) {
  console.error('[epi] viewer failed:', err);
  if (document.getElementById('epi-viewer-failure')) return;
  const box = document.createElement('div');
  box.id = 'epi-viewer-failure';
  box.style.cssText =
    'position:fixed;inset:0;z-index:2147483647;display:flex;align-items:center;' +
    'justify-content:center;padding:32px;background:#000;color:#fafafa;' +
    'font:16px/1.6 Inter,system-ui,sans-serif;text-align:center';
  const inner = document.createElement('div');
  inner.style.maxWidth = '680px';
  const title = document.createElement('div');
  title.style.cssText = 'font-size:26px;margin-bottom:12px;color:#fb7185';
  title.textContent = 'This file is damaged or was altered.';
  const body = document.createElement('div');
  body.textContent =
    'The embedded viewer could not load the sealed evidence. ' +
    'Do not rely on what this page shows. Check the file with: epi verify <file>.epi';
  inner.appendChild(title);
  inner.appendChild(body);
  box.appendChild(inner);
  (document.body || document.documentElement).appendChild(box);
}

function startViewer() {
  try {
    const pending = init();
    if (pending && typeof pending.catch === 'function') {
      pending.catch(showViewerFailure);
    }
  } catch (err) {
    showViewerFailure(err);
  }
}

// CSP: inline event handlers are not allowed - bind here instead of onclick=.
(function () {
  const block = document.getElementById('verify-cmd-block');
  if (block) {
    block.addEventListener('click', function () {
      window.copyVerifyCmd(this);
    });
  }
})();

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', startViewer);
} else {
  startViewer();
}
