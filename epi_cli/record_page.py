"""The readable Decision Record: one self-contained HTML page for one .epi file.

Written for the person who receives it: what was decided, who signed it and whether
that was before the action, why, what happened, which checks ran, and how to check it
all without us. Everything technical is folded away at the end.

Rules for this page:
- it says only what the file says. What every record should have (goal, reasons, model,
  rules, approval) says "Not recorded" when it is missing. A detail that is missing gets no
  line: "Analysis error: None" tells the reader nothing;
- it calls a signature or a key good only after checking exactly that;
- it looks like the page inside the .epi file, and it prints cleanly;
- nothing is loaded from the internet, and it works without JavaScript.
"""
from __future__ import annotations

import html as _html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

#: The most events the page lists before it says how many it left out.
MAX_EVENTS = 24
#: The most signed answers with a box and a stamp of their own size; more are set closer together.
FULL_BOXES = 3

_PERMISSION_TOOL = "epi.permission"
#: What EPI Approvals calls a question that has no function behind it.
_PLAIN_DECISION = "decision"
_NO = ("deny", "denied", "reject", "rejected")

#: Status of a pre-action approval -> (plain words, tone).
_BEFORE_ACTION = {
    "approved_before_action": ("Signed before the action", "good"),
    "blocked_before_action": ("Stopped. Nothing was done", "good"),
    "allowed_by_permission": ("Done by the AI alone, inside signed limits", "good"),
    "signed_permission": ("Signed permission for the AI to act alone", "good"),
    "planted_check": ("Test decision. Nothing was done", "plain"),
    "unknown_approver": ("Signed before the action", "warn"),
    "allowed_by_unknown_approver": ("Done by the AI alone, inside signed limits", "warn"),
}

#: Does the signature under an answer hold, and is its key confirmed here? -> (plain words, tone).
_KEY_SAYS = {
    "confirmed": ("pinned: this key was confirmed before", "good"),
    "not confirmed": ("key not pinned by this verifier: compare it with the person before you rely on it", "warn"),
    "no": ("named in the file, but the signature does not hold", "bad"),
}

#: How a decision ended -> the words after its number, for one and for more.
_COUNTED = {
    "signed": ("signed by a person", "signed by people"),
    "alone": ("done by the AI alone", "done by the AI alone"),
    "test": ("planted test", "planted tests"),
    "stopped": ("stopped without a signed answer", "stopped without a signed answer"),
    "problem": ("with a problem", "with a problem"),
}

STYLE = """
  /* The look of the page inside the .epi file (web_viewer/styles.css): white paper,
     one typeface, black labels. tests/test_decision_record_look.py keeps the two the same. */
  :root {
    color-scheme: light;
    --bg: #f6f8fa;
    --doc-bg: #ffffff;
    --text: #000000;
    --text-muted: #666666;
    --text-faint: #6b6b6b;
    --border: #000000;
    --border-light: #e0e0e0;
    --diag-bg: #f6f8fa;
    --pass: #1a7f37;
    --pass-bg: #dafbe1;
    --fail: #cf222e;
    --fail-bg: #ffebe9;
    --warn: #9a6700;
    --warn-bg: #fff8c5;
    --amber: #bf8700;
    --llm: #0969da;
    --tool: #1a7f37;
    --gray: #6b6b6b;
    --tick: #888888;
    --mono: "JetBrains Mono", "SF Mono", "Cascadia Code", "Consolas", "Roboto Mono", monospace;
  }
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: var(--mono);
    font-variant-ligatures: none; /* "--" and "://" as they are written */
    font-size: 13px;
    line-height: 1.4;
    min-height: 100vh;
  }
  .page {
    display: grid;
    grid-template-columns: 180px minmax(0, 960px);
    gap: 24px;
    padding: 48px 24px 80px;
  }
  .good { color: var(--pass); }
  .warn { color: var(--warn); }
  .bad { color: var(--fail); }
  .soft { color: var(--gray); }

  /* the list of parts */
  .record-index {
    position: sticky;
    top: 48px;
    align-self: start;
    background: var(--doc-bg);
    border: 2px solid var(--border);
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 11px;
    font-weight: 700;
    box-shadow: 4px 4px 0 rgba(0,0,0,0.08);
  }
  .index-title {
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 1.5px;
    border-bottom: 2px solid var(--border);
    padding-bottom: 8px;
    margin-bottom: 6px;
  }
  .record-index a {
    color: var(--text);
    text-decoration: none;
    border-bottom: 1px solid var(--border-light);
    padding: 5px 4px;
    display: block;
  }
  .record-index a:hover, .record-index a:focus-visible { background: var(--border); color: #fff; padding-left: 8px; }

  /* the paper */
  #document-root {
    width: 100%;
    max-width: 960px;
    background: var(--doc-bg);
    border: 2px solid var(--border);
    padding: 48px;
    box-shadow: 12px 12px 0 rgba(0,0,0,0.04);
  }
  #doc-header { border-bottom: 5px solid var(--border); padding-bottom: 24px; margin-bottom: 0; }
  .doc-label {
    font-size: 11px;
    font-weight: 900;
    color: var(--text);
    text-transform: uppercase;
    letter-spacing: 2px;
    margin-bottom: 8px;
  }
  #doc-header h1 {
    font-size: 26px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: -1px;
    line-height: 1.1;
    margin-bottom: 6px;
    word-break: break-word;
  }
  .header-uuid { font-size: 11px; color: var(--text-muted); font-weight: 600; margin-bottom: 18px; word-break: break-all; }
  .meta-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 16px;
    margin-top: 18px;
    font-size: 11px;
  }
  .meta-item { border-left: 4px solid var(--border); padding-left: 12px; }
  .meta-key {
    font-weight: 900;
    text-transform: uppercase;
    color: var(--text-faint);
    font-size: 11px;
    letter-spacing: 1px;
    margin-bottom: 3px;
  }
  .meta-val { font-weight: 700; word-break: break-all; color: var(--text); font-size: 12px; }
  .header-status-pills { display: flex; gap: 10px; margin-top: 18px; flex-wrap: wrap; }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4px 10px;
    border: 1.5px solid currentColor;
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    overflow-wrap: anywhere;
  }
  .pill-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; flex-shrink: 0; }
  .notice {
    border-left: 5px solid var(--fail);
    background: var(--fail-bg);
    color: var(--fail);
    padding: 14px 16px;
    margin-bottom: 18px;
    font-weight: 700;
    overflow-wrap: anywhere;
  }
  .notice.warn { border-left-color: var(--amber); background: none; color: var(--warn); padding: 3px 0 3px 14px; margin: 16px 0 0; }

  /* the parts */
  .section-label {
    font-size: 11px;
    font-weight: 900;
    background: var(--border);
    color: #fff;
    padding: 5px 14px;
    display: inline-block;
    margin: 40px 0 18px 0;
    text-transform: uppercase;
    letter-spacing: 1.5px;
  }
  .section-note { color: var(--text-muted); font-size: 12px; line-height: 1.6; margin-bottom: 14px; }
  .status-box {
    border: 2px solid var(--border);
    padding: 24px;
    margin-bottom: 28px;
    background: var(--doc-bg);
    position: relative;
  }
  .sub-block { margin-top: 20px; border-top: 1px solid var(--border-light); padding-top: 18px; }
  .context-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
  .context-field { border-left: 3px solid var(--border); padding-left: 12px; margin-bottom: 4px; }
  .context-key {
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    color: var(--text-faint);
    letter-spacing: 1px;
    margin-bottom: 4px;
  }
  .context-val { font-size: 13px; font-weight: 600; color: var(--text); line-height: 1.4; overflow-wrap: anywhere; }
  .diagnostic-matrix { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 16px; }
  .diagnostic-matrix > :last-child:nth-child(odd) { grid-column: 1 / -1; }
  .diag-item {
    padding: 9px 12px;
    background: var(--diag-bg);
    border: 1px solid var(--border-light);
    font-size: 11px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .diag-label {
    font-weight: 900;
    text-transform: uppercase;
    color: var(--text-muted);
    font-size: 11px;
    letter-spacing: 0.5px;
  }
  .diag-value { min-width: 0; font-weight: 700; overflow-wrap: anywhere; }
  .metrics-table { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px; }
  .metrics-table td { padding: 5px 10px; border: 1px solid var(--border-light); overflow-wrap: anywhere; vertical-align: top; }
  .metrics-table td:first-child {
    font-weight: 900;
    text-transform: uppercase;
    color: var(--text-muted);
    font-size: 11px;
    background: var(--diag-bg);
    width: 40%;
  }

  /* the decision */
  .verdict-box { border: 4px solid var(--border); padding: 28px; margin-bottom: 28px; }
  .verdict-text {
    font-size: 56px;
    font-weight: 900;
    letter-spacing: -3px;
    line-height: 0.9;
    text-transform: uppercase;
    overflow-wrap: anywhere;
  }
  .verdict-text.long { font-size: 34px; letter-spacing: -1px; line-height: 1.1; }
  .verdict-text.longer { font-size: 24px; letter-spacing: -0.5px; line-height: 1.2; }
  .verdict-source {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 10px;
    font-size: 11px;
    color: var(--text-faint);
    line-height: 1.5;
    flex-wrap: wrap;
  }
  .verdict-box .context-grid { margin-top: 20px; }

  /* the rules */
  .policy-item {
    border-left: 5px solid var(--border-light);
    padding: 14px 16px;
    margin-bottom: 12px;
    font-size: 12px;
    background: #fafafa;
  }
  .policy-item.passed { border-left-color: var(--pass); background: var(--pass-bg); }
  .policy-item.failed { border-left-color: var(--fail); background: var(--fail-bg); }
  .policy-item.not-checked { border-left-color: var(--amber); background: var(--warn-bg); }
  .policy-item-header { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
  .policy-item-name { font-weight: 900; font-size: 12px; overflow-wrap: anywhere; }
  .policy-item-status { font-size: 11px; font-weight: 900; text-transform: uppercase; padding: 2px 7px; border: 1.5px solid currentColor; }
  .policy-item-status.passed { color: var(--pass); }
  .policy-item-status.failed { color: var(--fail); }
  .policy-item-status.not-checked { color: var(--warn); }
  .policy-item-desc { margin-top: 6px; color: #555; line-height: 1.5; font-weight: 500; font-size: 11px; }
  .risk-badge {
    display: inline-block;
    padding: 2px 7px;
    background: var(--border);
    color: #fff;
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-left: 8px;
    vertical-align: middle;
  }
  .diagnostic-matrix + .policy-item { margin-top: 18px; }

  /* the steps */
  .heatmap-bar {
    height: 22px;
    width: 100%;
    background: var(--diag-bg);
    border: 2px solid var(--border);
    display: flex;
    margin-bottom: 22px;
    overflow: hidden;
  }
  .heatmap-tick { flex: 1; border-right: 1px solid rgba(0,0,0,0.08); background: var(--tick); opacity: 0.5; }
  .ht-llm { background: var(--llm); opacity: 0.8; }
  .ht-tool { background: var(--tool); opacity: 0.8; }
  .ht-pass { background: var(--pass); opacity: 0.8; }
  .ht-fail { background: var(--fail); opacity: 0.9; }
  .ht-warn { background: var(--amber); opacity: 0.8; }
  .evidence-table { border: 2px solid var(--border); background: var(--doc-bg); list-style: none; }
  .ev-row { border-bottom: 1px solid var(--border-light); }
  .ev-row:last-child { border-bottom: none; }
  .ev-row-main { display: flex; gap: 16px; padding: 10px 14px; font-size: 12px; align-items: flex-start; }
  .ev-ts { min-width: 160px; flex-shrink: 0; color: var(--text-muted); font-size: 11px; font-weight: 600; padding-top: 1px; }
  .ev-kind { font-weight: 900; min-width: 90px; flex-shrink: 0; text-transform: uppercase; font-size: 11px; padding-top: 1px; }
  .ev-kind-llm { color: var(--llm); }
  .ev-kind-tool { color: var(--tool); }
  .ev-kind-pass { color: var(--pass); }
  .ev-kind-fail { color: var(--fail); }
  .ev-kind-warn { color: var(--warn); }
  .ev-kind-gray { color: var(--gray); }
  .ev-summary { flex: 1; color: #333; font-weight: 500; line-height: 1.4; word-break: break-word; }
  .ev-state { max-width: 200px; font-size: 11px; font-weight: 700; text-align: right; padding-top: 1px; overflow-wrap: anywhere; }

  /* the people */
  .sign-off { border: 6px double var(--border); padding: 24px; margin-bottom: 18px; background: var(--doc-bg); }
  .sign-off h3 { font-size: 13px; font-weight: 900; margin-bottom: 8px; overflow-wrap: anywhere; }
  .sign-off .state { font-weight: 700; margin-bottom: 8px; }
  .verdict-seal {
    display: inline-block;
    padding: 7px 18px;
    border: 4px double;
    font-weight: 900;
    font-size: 22px;
    text-transform: uppercase;
    transform: rotate(-4deg);
    margin: 8px 0 28px; /* a long stamp, turned, needs this much room */
    letter-spacing: 1px;
  }
  .review-content {
    font-size: 13px;
    font-style: italic;
    line-height: 1.7;
    color: #111;
    margin-bottom: 18px;
    border-left: 4px solid var(--border);
    padding-left: 14px;
    overflow-wrap: anywhere;
  }
  /* Many decisions in one file: the same boxes, closer together. */
  .many .sign-off { border: 1.5px solid var(--border-light); padding: 14px 16px; margin-bottom: 12px; }
  .many .verdict-seal { transform: none; border: 1.5px solid; font-size: 11px; padding: 2px 7px; margin: 0 0 8px; letter-spacing: 0.5px; }
  .facts { display: grid; grid-template-columns: 186px minmax(0, 1fr); }
  .facts dt, .facts dd { padding: 8px 0; border-top: 1px solid var(--border-light); }
  .facts dt { padding-right: 16px; color: var(--text-muted); font-size: 11px; font-weight: 700; letter-spacing: 0.5px; line-height: 1.65; }
  .facts dd { min-width: 0; overflow-wrap: anywhere; }
  .list { padding-left: 18px; }

  /* the proof */
  .indicator { font-size: 16px; font-weight: 900; text-transform: uppercase; line-height: 1.2; overflow-wrap: anywhere; }
  .indicator.key { font-size: 13px; text-transform: none; }
  .dl-row { display: flex; gap: 8px; align-items: baseline; margin-bottom: 14px; }
  .dl-key { color: var(--text-faint); font-size: 11px; text-transform: uppercase; min-width: 80px; flex-shrink: 0; }
  .verify-cmd {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 20px;
    padding: 10px 14px;
    background: var(--diag-bg);
    border: 1px solid var(--border-light);
    font-size: 11px;
    font-weight: 700;
  }
  .verify-cmd-label {
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    color: var(--text-faint);
    flex-shrink: 0;
    letter-spacing: 1px;
    user-select: none;
  }
  .verify-cmd-text { min-width: 0; overflow-wrap: anywhere; }
  code { font-family: var(--mono); overflow-wrap: anywhere; }
  .footnote code { display: inline-block; }
  .footnote { margin-top: 12px; color: var(--text-muted); font-size: 11px; line-height: 1.6; }
  summary {
    cursor: pointer;
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 1px;
    padding: 9px 14px;
    margin-top: 18px;
    background: var(--diag-bg);
    border: 1.5px solid var(--border-light);
  }
  summary:hover { background: #eef3ff; }
  pre {
    padding: 18px;
    background: var(--diag-bg);
    border: 1.5px solid var(--border-light);
    border-top: none;
    font-size: 11px;
    font-family: var(--mono);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    color: #444;
    line-height: 1.6;
  }
  footer {
    margin-top: 60px;
    border-top: 2px solid var(--border);
    padding-top: 22px;
    font-size: 11px;
    font-weight: 900;
    color: var(--text-faint);
    text-align: center;
    text-transform: uppercase;
    letter-spacing: 2px;
    line-height: 1.8;
  }

  @media screen and (max-width: 1000px) {
    .page { grid-template-columns: minmax(0, 1fr); }
    .record-index { display: none; }
  }
  @media screen and (max-width: 760px) {
    .page { padding: 12px 12px 32px; }
    #document-root { padding: 28px 18px; }
    .section-label { letter-spacing: 0.5px; padding: 5px 10px; max-width: 100%; overflow-wrap: anywhere; }
    .status-box, .verdict-box, .sign-off { padding: 16px; }
    .context-grid, .diagnostic-matrix { grid-template-columns: minmax(0, 1fr); }
    .verdict-text { font-size: 36px; letter-spacing: -2px; line-height: 1; }
    .verdict-text.long { font-size: 26px; }
    .verdict-text.longer { font-size: 20px; }
    .verdict-seal { font-size: 16px; padding: 6px 12px; margin: 4px 0 20px; }
    .facts { grid-template-columns: minmax(0, 1fr); }
    .facts dt { padding-bottom: 0; }
    .facts dd { border-top: 0; padding-top: 2px; }
    .ev-row-main { flex-wrap: wrap; gap: 4px 12px; padding: 10px 12px; }
    .ev-ts, .ev-kind { min-width: 0; }
    .ev-summary { flex: 1 0 100%; order: 1; min-width: 0; overflow-wrap: anywhere; }
    .ev-state { order: 2; max-width: 100%; text-align: left; }
    .verify-cmd { flex-wrap: wrap; }
  }
  @media print {
    @page { margin: 12mm; }
    /* Without this a printer leaves the black labels and the green rows out. */
    * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    body { background: #fff; min-height: 0; }
    .page { display: block; padding: 0; }
    .record-index { display: none; }
    #document-root { max-width: none; border: none; padding: 0; box-shadow: none; }
    /* A label never stays alone at the end of a page. Only a block can say that to the printer. */
    .section-label { display: block; width: fit-content; margin: 28px 0 14px; break-after: avoid; }
    .section-note, .heatmap-bar { break-after: avoid; }
    .section-note, .heatmap-bar, .status-box, .verdict-box, .sign-off, .policy-item, .ev-row, .metrics-table tr { break-inside: avoid; }
    .status-box, .verdict-box { margin-bottom: 0; }
    footer { margin-top: 24px; padding-top: 14px; break-before: avoid; break-inside: avoid; }
  }
"""


def _e(value: Any) -> str:
    return _html.escape(str(value))


def _words(name: Any) -> str:
    """`lookup_claim` -> `Lookup claim`; a sentence stays as it was written."""
    text = str(name or "").strip()
    if " " not in text:
        text = text.replace("_", " ").replace("-", " ").strip()
    return text[:1].upper() + text[1:]


def _tool_words(name: Any) -> str:
    """`tax.verify_gross_income` -> `Tax: verify gross income`."""
    text = str(name or "").strip()
    group, _dot, rest = text.partition(".")
    if " " in text or not group or not rest:
        return _words(text)
    return f"{_words(group)}: {re.sub(r'[._-]+', ' ', rest).strip()}"


def _when(ts: Any) -> str:
    """`2026-12-22 09:19:53 UTC`, or "" when the file gives no time: an empty line is left out."""
    from epi_cli.export_summary import _format_ts

    return _format_ts(str(ts), seconds=True) if ts else ""


def _rows(pairs: Iterable[tuple[str, Any]]) -> str:
    """A list of facts. A fact that is not there gets no line."""
    body = "".join(
        f"<dt>{_e(label)}</dt><dd>{value if isinstance(value, _Raw) else _e(value)}</dd>"
        for label, value in pairs
        if value not in (None, "", [], {})
    )
    return f'<dl class="facts">{body}</dl>' if body else ""


class _Raw(str):
    """Markup built here from escaped parts."""


def _code(value: Any) -> _Raw:
    return _Raw(f"<code>{_e(value)}</code>") if value not in (None, "") else _Raw("")


def _plain(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value)


def _items(value: Any) -> _Raw:
    """A list as lines, a nested object as compact text, anything else as it is."""
    values = value if isinstance(value, (list, tuple)) else [value]
    lines = "".join(
        f"<li>{_e(_plain(item))}</li>" for item in values
    )
    return _Raw(f'<ul class="list">{lines}</ul>')


# -- who signed ----------------------------------------------------------------


def _key_fingerprint(public_key: Any) -> str:
    if not public_key:
        return ""
    try:
        from epi_core.keys import key_fingerprint

        return key_fingerprint(str(public_key), grouped=False)
    except Exception:
        return ""


def _minutes(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
        return ""
    whole = int(seconds)
    return f"{whole // 60} min {whole % 60} s" if whole >= 60 else f"{whole} s"


def _order_is_right(item: dict[str, Any]) -> bool:
    """The file holds the question, then the signature, then the action."""
    asked, answered, done = (item.get(k) for k in ("request_index", "response_index", "execution_index"))
    if not isinstance(asked, int) or not isinstance(answered, int):
        return False
    return 0 <= asked < answered and (done is None or answered < done)


def _before_action_state(item: dict[str, Any]) -> tuple[str, str]:
    from epi_cli.verify import _PRE_ACTION_LABELS

    status = str(item.get("status") or "")
    known = _BEFORE_ACTION.get(status)
    if status == "unknown_approver" and not _order_is_right(item):
        known = None
    if known:
        return known
    label = _PRE_ACTION_LABELS.get(status, status.replace("_", " "))
    return label[:1].upper() + label[1:].lower(), "bad"


def _in_words(item: dict[str, Any], answer: dict[str, Any]) -> str:
    """The answer with the words of the button, or "" when the software that asked gave them no names.

    "Refused" next to "Decline Ana's loan?" can be read as: she does not get it."""
    buttons = item.get("buttons")
    if not buttons:
        return ""
    words = {"approve": f"Yes: {buttons['approve']}", "change": "Yes, with changes", "deny": f"No: {buttons['deny']}"}
    return words.get(str(answer.get("decision")), "")


def signed_answers(steps: list[dict[str, Any]], sealing_key: str | None) -> dict[str, list[dict[str, Any]]]:
    """The answers in the file, by question: who, which key, when, and whether that signature holds.

    How a question ended does not say this. A no that nobody proved stops the action too,
    and it must not read as signed, nor its key as confirmed.
    """
    from epi_core.approvers import ApproverRegistry
    from epi_core.pre_action import UNKNOWN_APPROVER, _check_signer, _problem_status, decided_at, signer_name

    contents = [(s.get("kind"), s["content"]) for s in steps if isinstance(s.get("content"), dict)]
    asked: dict[str, dict[str, Any]] = {}
    for kind, content in contents:
        if kind == "approval.request":
            asked.setdefault(str(content.get("request_id") or ""), content)
    registry = ApproverRegistry()
    out: dict[str, list[dict[str, Any]]] = {}
    for kind, content in contents:
        answer = content.get("response")
        if kind != "approval.response" or not isinstance(answer, dict):
            continue
        question = str(content.get("request_id") or "")
        given = out.setdefault(question, [])
        if any(one["answer"] == answer for one in given):
            continue  # a permission is written down again next to every action it covers
        try:
            ok, why = _check_signer(asked.get(question) or {}, answer, registry=registry, sealing_key=sealing_key)
            at = decided_at(answer)
        except Exception:  # whoever sealed the file wrote these values
            ok, why, at = False, "", None
        given.append(
            {
                "answer": answer,
                "name": str(signer_name(registry, answer) or ""),
                "key": _key_fingerprint(answer.get("public_key")),
                "at": at,
                "signed": "confirmed" if ok else "not confirmed" if _problem_status(why) == UNKNOWN_APPROVER else "no",
            }
        )
    return out


def _answers_to(item: dict[str, Any], answers: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return answers.get(str(item.get("request_id") or ""), [])


def _holds(given: list[dict[str, Any]]) -> bool:
    """Somebody answered, and every signature under it holds."""
    return bool(given) and all(one["signed"] != "no" for one in given)


def _ended(item: dict[str, Any], answers: dict[str, list[dict[str, Any]]]) -> str:
    """How one question ended: a key of `_COUNTED`."""
    status = str(item.get("status") or "")
    if _before_action_state(item)[1] == "bad":
        return "problem"
    if status == "planted_check":
        return "test"
    if status.startswith("allowed_by"):
        return "alone"
    return "signed" if _holds(_answers_to(item, answers)) else "stopped"


def _questions(before: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(decisions, permissions for the AI to act alone), each in the order of the file."""
    asked = [r for r in before.get("requests") or [] if r.get("status") != "not_used"]
    return (
        [r for r in asked if r.get("tool") != _PERMISSION_TOOL],
        [r for r in asked if r.get("tool") == _PERMISSION_TOOL],
    )


def _counts(ended: list[str]) -> str:
    """`10 signed by people, 16 done by the AI alone`"""
    numbers = [(ended.count(how), words) for how, words in _COUNTED.items()]
    return ", ".join(f"{number} {words[number > 1]}" for number, words in numbers if number)


def _people(given: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each person once, in the order they signed."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for one in given:
        seen.setdefault((one["name"], one["key"]), one)
    return list(seen.values())


def _named(given: list[dict[str, Any]]) -> str:
    """`Maya Lind and Owen Carter (keys not pinned by this verifier)`"""
    people = _people(given)
    names = list(dict.fromkeys(one["name"] or "an approver" for one in people))
    if len(names) > 3:
        names = [*names[:2], f"{len(names) - 2} others"]
    who = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]
    known, all_of_them = sum(one["signed"] == "confirmed" for one in people), len(people)
    if known == all_of_them:
        return f"{who} ({'pinned' if known == 1 else 'keys pinned'})"
    if known:
        return f"{who} ({known} of {all_of_them} keys pinned by this verifier)"
    return f"{who} ({'key' if all_of_them == 1 else 'keys'} not pinned by this verifier)"


def _title_for(item: dict[str, Any], answer: dict[str, Any]) -> str:
    """"Refused" next to "Decline Ana's loan?" can be read as: she does not get it."""
    if _in_words(item, answer):
        return "Signed by"
    return "Signed refusal by" if str(answer.get("decision") or "").lower() in _NO else "Signed approval by"


def approval_in_the_file(
    before: dict[str, Any], steps: list[dict[str, Any]], sealing_key: str | None
) -> dict[str, Any]:
    """What to say under "Human approval" when people signed inside the file, before the action.

    Empty when the file asked nobody: only then may a page say that no approval is attached.
    """
    decisions, permissions = _questions(before)
    if not decisions and not permissions:
        return {}
    answers = signed_answers(steps, sealing_key)

    def signed(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Every answer to these whose signature holds."""
        return [one for item in items if _holds(_answers_to(item, answers)) for one in _answers_to(item, answers)]

    limits = signed(permissions)
    ended = [_ended(item, answers) for item in decisions or permissions]
    if len(decisions) > 1:
        by_people = signed([item for item, how in zip(decisions, ended) if how == "signed"])
        rest = _counts([how for how in ended if how != "signed"])
        signers = [f"{ended.count('signed')} signed by {_named(by_people)}"] if by_people else []
        headline = ", ".join([*signers, *([rest] if rest else [])])
    else:
        item = (decisions or permissions)[0]
        given = signed([item])
        if ended == ["alone"]:
            headline = "None: done by the AI alone" + (f", inside limits signed by {_named(limits)}" if limits else "")
        elif ended == ["signed"] and not decisions:
            headline = f"Permission for the AI to act alone, signed by {_named(given)}"
        elif ended == ["signed"]:
            headline = f"{_title_for(item, given[0]['answer'])} {_named(given)}"
        elif ended == ["stopped"]:
            headline = "No signed answer. Nothing was done"
        else:
            headline = _before_action_state(item)[0]

    everybody = signed([*permissions, *decisions])
    people = _people(everybody)
    keys = [(one["key"], one["name"]) for one in people if one["key"]]
    moments = sorted(one["at"] for one in everybody if one["at"])
    times = list(dict.fromkeys(_when(moment.isoformat()) for moment in moments))
    return {
        "headline": headline,
        "name": ", ".join(dict.fromkeys(one["name"] for one in people if one["name"])) or None,
        "fingerprint": ", ".join(f"{key} ({name})" if len(keys) > 1 else key for key, name in keys) or None,
        "signed_at": (f"{times[0]} to {times[-1]}" if len(times) > 1 else times[0]) if times else None,
    }


def _signer_cards(
    approvals: list[dict[str, Any]],
    reviews: list[dict[str, Any]],
    before: dict[str, Any],
    steps: list[dict[str, Any]],
    sealing_key: str | None = None,
) -> list[dict[str, Any]]:
    """One card per person: what they signed before the action and after the run."""
    from epi_core.pre_action import describe_permission

    questions = [s["content"] for s in steps if s.get("kind") == "approval.request" and isinstance(s.get("content"), dict)]
    asked = {question.get("request_id"): question for question in questions}
    signed = signed_answers(steps, sealing_key)
    cards: list[dict[str, Any]] = []
    for item in before.get("requests") or []:
        if item.get("status") == "not_used":
            continue
        state, tone = _before_action_state(item)
        answers = item.get("answers") or []
        answer = answers[0] if answers else {}
        if item.get("tool") == _PERMISSION_TOOL:
            state, action = "Signed permission for the AI to act alone", ""
        else:
            action = "" if item.get("tool") == _PLAIN_DECISION else _words(item.get("tool"))
        words, given = _in_words(item, answer), _answers_to(item, signed)
        looked = answer.get("review") if isinstance(answer.get("review"), dict) else {}
        opened = looked.get("opened")
        total = looked.get("documents_total")
        changes = answer.get("changes")
        shown = item.get("arguments_shown") if isinstance(item.get("arguments_shown"), dict) else {}
        limits = describe_permission(asked.get(item.get("request_id")) or {}) if item.get("tool") == _PERMISSION_TOOL else []
        # Answered, but the signature under it does not hold: not signed, whatever it stopped.
        forged = bool(answers) and not _holds(given)
        # The one finding that is only "you have not confirmed this key yet" is
        # said in plain words below; every other finding is shown as it is.
        unpinned = any(one["signed"] == "not confirmed" for one in given)
        findings = [f for f in item.get("findings") or [] if not (unpinned and "not pinned" in str(f))]
        attention = "; ".join(str(f) for f in findings) if tone != "good" or forged else ""
        states = [(state, "warn" if unpinned and tone == "good" else tone)]
        if forged and tone != "bad":
            states.append(("The signature under this answer does not hold", "bad"))
        order = ""
        if item.get("execution_index") is not None and answers:
            order = (
                "Confirmed by the receiver's own witness log"
                if item.get("independent")
                else "As written in the file. The receiver's own witness log can confirm it"
            )
        cards.append(
            {
                "key": _key_fingerprint(item.get("approver_public_key")),
                "keys": given,
                "name": " and ".join(str(a.get("approver")) for a in answers if a.get("approver")),
                "title": "" if tone == "bad" or forged else _title_for(item, answer),
                "states": states,
                "words": "" if forged else answer.get("reason") or "",
                "rows": [
                    ("Answer", "" if tone == "bad" else words),
                    ("Signed for" if answers and not forged else "Action", action),
                    ("Signed at", "" if forged else ", ".join(dict.fromkeys(_when(one["at"]) for one in given if one["at"]))),
                    ("Reason in the file", answer.get("reason") if forged else ""),
                    ("Limits", _items(limits) if limits else ""),
                    ("Order", order),
                    ("Time spent", _minutes(looked.get("seconds"))),
                    ("Documents opened", f"{len(opened)} of {total}" if isinstance(opened, list) and total else ""),
                    (
                        "Changed",
                        "; ".join(f"{k}: {shown.get(k)} → {v}" for k, v in changes.items())
                        if isinstance(changes, dict)
                        else "",
                    ),
                    ("Attention", attention),
                ],
            }
        )

    by_id = {str(r.get("approval_id")): r for r in reviews if isinstance(r, dict) and r.get("approval_id")}
    for item in approvals:
        name = item.get("approver_name") or "an approver"
        kind = item.get("classification")
        said_no = str(item.get("decision") or "").lower() in _NO
        title = "Signed refusal by" if said_no else "Signed approval by"
        if kind == "human_signed":
            state, tone = "Signed the finished record", "good"
        elif kind == "signed_unknown_key":
            state, tone = "Signed the finished record", "warn"
        elif kind == "invalid":
            state, tone = f"Approval signed by {name} does NOT verify", "bad"
        else:
            state, tone = f"Approval present, not verifiable ({kind})", "bad"
        entry = by_id.get(str(item.get("approval_id"))) or {}
        stamp = item.get("timestamp") if isinstance(item.get("timestamp"), dict) else {}
        outside = _when(stamp.get("gen_time")) if stamp.get("status") == "verified" else ""
        rows = [
            ("Signed for", _words(entry.get("action") or item.get("action"))),
            ("Signed at", _when(item.get("signed_at"))),
            ("Time stamp", f"{outside}, from an independent time stamp service" if outside else ""),
            ("Attention", item.get("reason") if tone == "bad" else ""),
        ]
        key = str(item.get("key_fingerprint") or "")
        same = next((c for c in cards if key and c["key"] == key), None)
        if same:
            same["name"] = name if len(str(name)) > len(same["name"]) else same["name"]
            if tone != "bad":
                state = "Signed the finished record as well"
            same["states"].append((state, tone))
            seen = {label for label, value in same["rows"] if value}
            same["rows"] += [(label, value) for label, value in rows if label not in seen or label == "Attention"]
            same["words"] = same["words"] or entry.get("reason") or ""
            continue
        holds = {"human_signed": "confirmed", "signed_unknown_key": "not confirmed"}.get(str(kind), "no")
        cards.append(
            {
                "key": key,
                "keys": [{"key": key, "name": name, "signed": holds}],
                "name": name,
                "title": "" if tone == "bad" else title,
                "states": [(state, tone)],
                "words": entry.get("reason") or "",
                "rows": rows,
            }
        )
    return cards


_WORST = {"bad": 0, "warn": 1, "plain": 2, "good": 3}


def approval_outcome(
    before: dict[str, Any], steps: list[dict[str, Any]], sealing_key: str | None
) -> dict[str, Any] | None:
    """The decision of a file that holds an approval and no `agent.decision`.

    That is every file EPI Approvals writes: the question, the signed answer and
    the action. A file with many decisions has no single outcome, so it is counted:
    the last one, done by the AI alone, must not stand for ten that people signed.
    """
    decisions, permissions = _questions(before)
    items = decisions or permissions
    if not items:
        return None
    answers = signed_answers(steps, sealing_key)
    if len(decisions) > 1:
        ended = [_ended(item, answers) for item in decisions]
        return {
            "title": f"{len(decisions)} decisions: {_counts(ended)}",
            "tone": "bad" if "problem" in ended else "",
            "reason": "Each decision has its own reasons",
        }
    item = items[-1]
    state, tone = _before_action_state(item)
    answer = (item.get("answers") or [{}])[0]
    said = str(answer.get("decision") or "").lower()
    # No colour for the words on a button: a no to "Decline Ana's loan?" is good news for Ana.
    words = _in_words(item, answer)
    # Nothing ran: a test, a no that nobody signed, or a yes that the software refused to use.
    unused = item.get("status") == "planted_check" or (item.get("status") == "blocked_before_action" and said not in _NO)
    forged = bool(answer) and not _holds(_answers_to(item, answers))
    if tone == "bad" or not said or unused or forged:
        title, tone = state, "" if forged and tone == "good" else tone
    elif said in _NO:
        title, tone = (words, "") if words else ("Refused", "bad")
    elif said == "change":
        changed = answer.get("changes") if isinstance(answer.get("changes"), dict) else {}
        asked_values = item.get("arguments_shown") if isinstance(item.get("arguments_shown"), dict) else {}
        was = asked_values.get("decision")
        if "decision" in changed and was is not None and str(was) != str(changed.get("decision")):
            title, tone = f"Changed: {was} \u2192 {changed.get('decision')}", "good"
        elif words:
            each = ", ".join(f"{k} {_plain(asked_values.get(k))} \u2192 {_plain(v)}" for k, v in changed.items())
            title, tone = f"{words}: {each}" if len(each) <= 60 else words, ""
        else:
            title, tone = "Approved with changes", "good"
    elif item.get("tool") == _PERMISSION_TOOL:
        title, tone = "The AI may act alone, inside limits", "good"
    else:
        title, tone = (words, "") if words else ("Approved", "good")
    reason = "The signature under the answer does not hold" if forged else answer.get("reason")
    if not answer and str(item.get("status")).startswith("allowed_by"):
        reason = "A person signed the limits for this before. The action is inside them, so nobody was asked."
    return {
        "title": title,
        "tone": tone if tone in ("good", "bad") else "",
        "reason": reason,
    }


def _render_unsigned_review(review: dict[str, Any]) -> str:
    """A review somebody typed in and nobody signed. It is shown, never as an approval."""
    entries = [r for r in review.get("reviews") or [] if isinstance(r, dict)]
    latest = entries[-1] if entries else {}
    who = latest.get("reviewer") or review.get("reviewed_by")
    if not who and not latest:
        return ""
    rows = [
        ("Name in the file", who),
        ("Result", _words(latest.get("outcome") or latest.get("decision"))),
        ("Note", latest.get("notes") or latest.get("reason")),
        ("Written at", _when(latest.get("timestamp") or review.get("reviewed_at"))),
    ]
    return (
        '<article class="sign-off"><p class="verdict-seal warn">Reviewer recorded (not a signed approval)</p>'
        '<p class="state">Whoever had the file could have written this. No key of this person stands behind it.</p>'
        f"{_rows(rows)}</article>"
    )


def _worst(cards: list[dict[str, Any]]) -> str:
    """The colour for all of it together: nobody signed is amber, like a key that is not confirmed."""
    return min((tone for card in cards for _state, tone in card["states"]), key=lambda tone: _WORST[tone], default="warn")


def _render_signers(cards: list[dict[str, Any]], agent_reported: Optional[str]) -> str:
    if not cards:
        reported = f'<p class="soft">{_e(agent_reported)}</p>' if agent_reported else ""
        return (
            '<article class="sign-off"><p class="verdict-seal warn">No signed approval attached</p>'
            f'<p class="state">This file does not show that a person signed the decision.</p>{reported}</article>'
        )
    out = []
    for card in cards:
        # The stamp says the worst of it, so a green stamp never stands above a red line.
        (stamp, tone), *more = sorted(card["states"], key=lambda state: _WORST[state[1]])
        states = "".join(f'<p class="state {look}">{_e(state)}</p>' for state, look in more)
        heading = f"{card['title']} {card['name']}".strip() if card["name"] else "No person saw this one"
        words = f'<blockquote class="review-content">“{_e(card["words"])}”</blockquote>' if card["words"] else ""
        keys = [one for one in card["keys"] if one["key"]]
        lines = [
            (f"{_e(one['name'])}: " if len(keys) > 1 and one["name"] else "")
            + f'<code>{_e(one["key"])}</code> <span class="{_KEY_SAYS[one["signed"]][1]}">{_KEY_SAYS[one["signed"]][0]}</span>'
            for one in keys
        ]
        out.append(
            f'<article class="sign-off"><p class="verdict-seal {tone}">{_e(stamp)}</p><h3>{_e(heading)}</h3>{states}{words}'
            f"{_rows([*card['rows'], ('Key', _Raw('<br>'.join(lines)))])}</article>"
        )
    return f'<div class="many">{"".join(out)}</div>' if len(out) > FULL_BOXES else "".join(out)


# -- what happened -------------------------------------------------------------


@dataclass
class _Event:
    at: str
    kind: str
    what: str
    state: str = ""
    tone: str = "soft"


#: First part of a step's kind -> (what the page calls it, its colour).
_EVENT_KINDS = (
    ("llm.", "AI model", "llm"),
    ("tool.", "Tool", "tool"),
    ("agent.decision", "Decision", ""),
    ("agent.reviewer.", "Review", ""),
    ("agent.approval.", "Approval", ""),
    ("approval.executed", "Action", ""),
    ("approval.signed", "Signature", ""),
    ("approval.", "Approval", ""),
    ("agent.", "Run", "gray"),
    ("", "", "gray"),
)


def _went_wrong(answer: dict[str, Any]) -> bool:
    """A tool failed only when its answer says so. Tools use many words: "verified" and "settled" are no fault."""
    from epi_core.fault_analyzer import _has_error

    said = str(answer.get("status") or "").strip().lower().replace(" ", "_")
    if answer.get("ok") is False or answer.get("success") is False or said in ("fail", "timeout", "timed_out", "exception"):
        return True
    return _has_error({"kind": "", "content": answer})  # without a kind it reads the fields, not the free text


def _events(
    steps: list[dict[str, Any]],
    approvals: list[dict[str, Any]],
    before: dict[str, Any],
    answers: dict[str, list[dict[str, Any]]],
) -> list[_Event]:
    """What happened, with a call and its answer on one line."""
    from epi_cli.export_summary import _decision_headline, _describe_step, _material_steps

    alone = {r.get("request_id") for r in before.get("requests") or [] if str(r.get("status")).startswith("allowed_by")}
    forged = [one["answer"] for given in answers.values() for one in given if one["signed"] == "no"]
    out: list[_Event] = []
    waiting: dict[str, _Event] = {}
    wanted: dict[Any, str] = {}
    ended = False
    for step in steps:
        kind = str(step.get("kind") or "")
        content = step.get("content") if isinstance(step.get("content"), dict) else {}
        at = str(step.get("timestamp") or "")
        tool = str(content.get("tool") or content.get("name") or content.get("action") or "")
        if kind == "tool.call":
            waiting[tool] = _Event(at, kind, _tool_words(tool) or "Tool used")
            out.append(waiting[tool])
        elif kind == "tool.response":
            said, wrong = str(content.get("status") or "done"), _went_wrong(content)
            call = waiting.pop(tool, None)
            if call is None:
                call = _Event(at, kind, _tool_words(tool) or "Tool answered")
                out.append(call)
            plain = said.lower() in ("success", "ok", "done", "completed", "recorded")
            call.state = ("Failed" if wrong else "Done") if plain else _words(said)
            call.tone = "bad" if wrong else "soft"
        elif kind == "llm.request":
            waiting["llm"] = _Event(at, kind, f"AI model asked ({content.get('model')})" if content.get("model") else "AI model asked")
            out.append(waiting["llm"])
        elif kind == "llm.response":
            calls: list[Any] = content.get("tool_calls") or []
            choices = content.get("choices")
            message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
            if not calls and isinstance(message, dict):
                calls = message.get("tool_calls") or []
            called = calls[0] if calls and isinstance(calls[0], dict) else {}
            name = called.get("name") or (called.get("function") or {}).get("name")
            call = waiting.pop("llm", None)
            if call is None:
                call = _Event(at, kind, "AI model answered")
                out.append(call)
            call.state = f"Answer: {_words(name).lower()}" if name else "Answered"
        elif kind == "agent.decision":
            said = _decision_headline(content.get("decision") or content.get("action"), content.get("output"))
            out.append(_Event(at, kind, "Decision recorded", said, "strong"))
        elif kind in ("agent.reviewer.review", "agent.reviewer.override"):
            who = content.get("reviewer") or "A reviewer"
            did = content.get("reviewer_action") or "looked at it"
            out.append(_Event(at, kind, f"{who}: {did}", "Reported by the software"))
        elif kind == "approval.request":
            wanted[content.get("request_id")] = tool
            if content.get("request_id") in alone:
                out.append(_Event(at, kind, f"The AI wanted to act: {_words(tool).lower()}", "Inside signed limits", "strong"))
                continue
            asked = {_PERMISSION_TOOL: "A person was asked for a permission", _PLAIN_DECISION: "A person was asked"}
            out.append(_Event(at, kind, asked.get(tool, f"A person was asked for approval: {_words(tool).lower()}")))
        elif kind == "approval.response":
            answer = content.get("response") if isinstance(content.get("response"), dict) else {}
            who = answer.get("approver") or "a person"
            if answer in forged:
                out.append(_Event(at, kind, f"An answer in the name of {who}", "The signature does not hold", "bad"))
                continue
            said = {"approve": "Yes", "change": "Yes, with changes", "deny": "No", "denied": "No", "reject": "No"}.get(
                str(answer.get("decision") or ""), _words(answer.get("decision"))
            )
            out.append(_Event(at, kind, f"{who[:1].upper()}{who[1:]} answered and signed", said, "strong"))
        elif kind == "approval.executed":
            tool = tool or wanted.get(content.get("request_id"), "")
            named = "" if tool == _PLAIN_DECISION else _words(tool).lower()
            out.append(_Event(at, kind, f"The action: {named}" if named else "The action", "Done"))
        elif kind == "agent.approval.request":
            out.append(_Event(at, kind, f"Approval needed: {_words(content.get('action') or 'the next step').lower()}"))
        elif kind == "agent.approval.response":
            out.append(_Event(at, kind, _describe_step(step)))
        elif kind.endswith(".end") and not ended and kind.startswith("agent."):
            ended = True
            out.append(_Event(at, kind, "Run finished"))
    for item in approvals:
        if item.get("classification") in ("human_signed", "signed_unknown_key"):
            who = item.get("approver_name") or "A person"
            out.append(_Event(str(item.get("signed_at") or ""), "approval.signed", f"{who} signed the record", "Signed", "strong"))
    return out or [
        _Event(str(step.get("timestamp") or ""), str(step.get("kind") or ""), _describe_step(step)) for step in _material_steps(steps)
    ]


def _first_and_last(events: list[_Event]) -> list[_Event]:
    """How it began and how it ended. A run of 10,000 steps would print as hundreds of pages."""
    if len(events) <= MAX_EVENTS:
        return events
    half = MAX_EVENTS // 2
    left_out = _Event("", "", f"{len(events) - 2 * half:,} more steps are in the file")
    return [*events[:half], left_out, *events[-half:]]


def _name_and_colour(event: _Event) -> tuple[str, str]:
    """As on the page inside the file: what went wrong is red, a decision has the colour of what it says."""
    from epi_cli.export_summary import _tone_for_outcome

    name, colour = next((name, colour) for start, name, colour in _EVENT_KINDS if event.kind.startswith(start))
    if event.tone == "bad":
        colour = "fail"
    elif event.kind == "agent.decision":
        colour = {"tone-approved": "pass", "tone-rejected": "fail"}.get(_tone_for_outcome("", event.state), "warn")
    return name, colour


def _render_events(events: list[_Event]) -> str:
    colours, lines = [], []
    for event in events:
        name, colour = _name_and_colour(event)
        colours.append(colour or "gray")
        state = f'<span class="ev-state {event.tone}">{_e(event.state)}</span>' if event.state else ""
        lines.append(
            f'<li class="ev-row"><div class="ev-row-main"><span class="ev-ts">{_e(_when(event.at))}</span>'
            f'<span class="ev-kind ev-kind-{colour or "default"}">{name}</span><span class="ev-summary">{_e(event.what)}</span>{state}</div></li>'
        )
    if not lines:
        return '<div class="status-box">No steps are in this file.</div>'
    ticks = "".join(f'<span class="heatmap-tick ht-{colour}"></span>' for colour in colours)
    # A bar with one colour has nothing to show.
    bar = f'<div class="heatmap-bar" aria-hidden="true">{ticks}</div>' if len(set(colours)) > 1 else ""
    return f'{bar}<ol class="evidence-table">{"".join(lines)}</ol>'


# -- the page ------------------------------------------------------------------


def _pill(text: str, tone: str) -> str:
    return f'<span class="pill {tone or "plain"}"><span class="pill-dot"></span>{_e(text)}</span>'


def _fields(pairs: Iterable[tuple[str, Any]]) -> str:
    """Facts with a black line on their left, two next to each other."""
    return '<div class="context-grid">{}</div>'.format(
        "".join(
            f'<div class="context-field"><p class="context-key">{_e(label)}</p><p class="context-val">{_e(value)}</p></div>'
            for label, value in pairs
        )
    )


def _matrix(cells: Iterable[tuple[str, Any, str]]) -> str:
    """Small grey boxes: (label, value, tone)."""
    return '<div class="diagnostic-matrix">{}</div>'.format(
        "".join(
            f'<div class="diag-item"><span class="diag-label">{_e(label)}</span>'
            f'<span class="diag-value {tone}">{_e(value)}</span></div>'
            for label, value, tone in cells
        )
    )


def _table(pairs: Iterable[tuple[str, Any]]) -> str:
    """One line for each fact that is in the file."""
    lines = "".join(
        f"<tr><td>{_e(label)}</td><td>{value if isinstance(value, _Raw) else _e(value)}</td></tr>"
        for label, value in pairs
        if value is not None and value != ""
    )
    return f'<table class="metrics-table"><tbody>{lines}</tbody></table>' if lines else ""


def _the_case(epi_path: Path, manifest: Any, steps: list[dict[str, Any]]) -> str:
    """What the decision was about, in the words of the title on the page inside the file.

    "claims-agent" is the name of a program and says nothing about the case: then the goal does.
    """
    started = next((s.get("content") for s in steps if s.get("kind") == "session.start"), None)
    name = str((started.get("workflow_name") if isinstance(started, dict) else None) or "").strip()
    if manifest.goal and not re.search(r"\s", name):
        name = str(manifest.goal)
    title = str(name or str(manifest.workflow_id or "")[:8] or epi_path.stem)
    # A hidden value is followed by 64 letters and digits, which nobody can read in a title.
    title = re.sub(r"\*{3}REDACTED\*{0,3}:([^:*\n]{1,60}):HMAC-SHA256:[0-9a-fA-F]*(?:\*{3}|\.{3})?", r"[REDACTED: \1]", title)
    return title.replace("_", " ")


def _render_policy(evaluation: dict[str, Any]) -> str:
    from epi_cli.export_summary import _controls_not_checked, _render_value, _rule_type_label, _titleize

    if not evaluation:
        return '<div class="policy-item">No embedded policy evaluation was found in this case file.</div>'
    failed, unchecked = evaluation.get("controls_failed"), _controls_not_checked(evaluation)
    counts = _matrix(
        [
            ("Policy", evaluation.get("policy_id") or "No embedded policy evaluation", ""),
            ("Controls evaluated", _render_value(evaluation.get("controls_evaluated")), ""),
            ("Controls failed", _render_value(failed), "bad" if failed else ""),
            ("Controls not checked", _render_value(unchecked), "warn" if unchecked not in (0, "Not recorded") else ""),
            ("Human review needed", _render_value(evaluation.get("artifact_review_required")), ""),
        ]
    )
    rules = []
    for result in evaluation.get("results") or []:
        if not isinstance(result, dict):
            continue
        status = str(result.get("status") or "")
        look = {"passed": "passed", "not_checked": "not-checked"}.get(status, "failed")
        name = result.get("say") or result.get("rule_name") or result.get("name")
        title = ": ".join(str(part) for part in (result.get("rule_id"), name) if part)
        kind = _rule_type_label(result.get("rule_type"))
        badge = f'<span class="risk-badge">{_e(kind)}</span>' if kind else ""
        means = f'<p class="policy-item-desc">{_e(result["plain_english"])}</p>' if result.get("plain_english") else ""
        rules.append(
            f'<div class="policy-item {look}"><div class="policy-item-header"><span class="policy-item-name">{_e(title)}{badge}</span>'
            f'<span class="policy-item-status {look}">{_e(_titleize(status))}</span></div>{means}</div>'
        )
    return counts + ("".join(rules) or '<div class="policy-item">The file does not list the single rules.</div>')


def build_record_page(
    *,
    epi_path: Path,
    manifest: Any,
    integrity_ok: bool,
    signature_valid: bool | None,
    signer_name: str | None,
    steps: list[dict[str, Any]],
    context: dict[str, Any],
    banner: list[str] | None = None,
    before_action: dict[str, Any] | None = None,
    witness_log: str | None = None,
    signer_pinned: bool = False,
) -> str:
    """The whole page. ``before_action`` is what ``epi verify`` found about it."""
    from epi_cli import export_summary as facts

    analysis = context.get("analysis") or {}
    policy = context.get("policy") or {}
    evaluation = context.get("policy_evaluation") or {}
    review = context.get("review") or {}
    reviews = review.get("reviews") if isinstance(review.get("reviews"), list) else []
    approvals = [a for a in facts._human_approval_state(epi_path).get("approvals") or [] if isinstance(a, dict)]
    human_signed = any(a.get("classification") == "human_signed" for a in approvals)
    before_action = before_action or {}
    sealing_key = getattr(manifest, "public_key", None)
    approval = facts._approval_detail(epi_path, steps, before_action, sealing_key)
    decision = facts._decision_detail(steps)
    outcome, state = facts._derive_outcome(manifest, steps, review, human_signed=human_signed, signed=approval["signed"])
    tone = {"tone-rejected": "bad", "tone-approved": "good", "tone-warning": "warn"}.get(facts._tone_for_outcome(state, outcome), "")
    if state == "human-reviewed" and tone == "good" and outcome.lower() not in ("approved", "accepted", "passed"):
        tone = ""  # "Partial payment" is not green because a person signed it
    only_approval = approval_outcome(before_action, steps, sealing_key) if state == "captured" else None
    if only_approval:
        outcome, tone = only_approval["title"], only_approval["tone"]
        decision["rationale"] = decision.get("rationale") or only_approval["reason"]

    cards = _signer_cards(approvals, reviews, before_action, steps, sealing_key)
    signers = _render_signers(cards, approval.get("agent_reported"))
    if review and not approvals:
        signers += _render_unsigned_review(review)

    created = facts._format_ts(manifest.created_at.isoformat() if manifest.created_at else None, seconds=True)
    integrity = ("Record has not been modified", "good") if integrity_ok else ("Integrity check failed", "bad")
    # The seal can be signed well and stand on other contents: then nothing about it is green.
    signature = {True: ("Verified signature", "good" if integrity_ok else ""), False: ("Invalid signature", "bad")}.get(
        signature_valid, ("Unsigned record", "warn")
    )
    states = [(outcome, tone), integrity, signature]
    if signature_valid:
        states.append(("Signer confirmed", "good") if signer_pinned else ("Signer not verified", "warn"))

    if decision.get("tool"):
        raw_args = decision.get("tool_args")
        if isinstance(raw_args, (dict, list)):
            raw_args = json.dumps(raw_args, ensure_ascii=False, sort_keys=True)
        tool_label = f"{decision.get('tool')}({facts._safe_excerpt(raw_args, 200)})"
    else:
        tool_label = ""
    basis = decision.get("basis") or {}

    command = f"epi verify {epi_path.name}"
    if witness_log:
        command += f" --witness-log {Path(witness_log).name}"
    if approvals:
        command += " --require-human-approval"
    if witness_log and before_action.get("requests"):
        command += " --require-pre-action-approval"
    proof = [
        ("Archive SHA-256", _code(facts._archive_sha256(epi_path))),
        ("Verify in browser", "https://epilabs.org/verify"),
        ("Approver key to pin", approval.get("fingerprint")),
    ]
    witness_hint = ""
    if before_action.get("requests") and witness_log:
        proof.append(("Witness log", f"{Path(witness_log).name} was checked against the signed record."))
    elif before_action.get("requests"):
        witness_hint = (
            '<p class="footnote">To check yourself that the signature came before the action, add your own '
            "witness log: <code>--witness-log received.jsonl</code> <code>--require-pre-action-approval</code></p>"
        )

    latest_review = reviews[-1] if reviews else {}
    review_outcome = (
        facts._review_outcome_label(latest_review.get("outcome"), human_signed=human_signed, signed=approval["signed"])
        if latest_review
        else ""
    )
    reported = (facts._extract_latest_approval(steps) or {}).get("content") or {}
    stamp = approval.get("timestamp") or {}
    review_rows = [
        # Who signed, with which key and when stands in the boxes above.
        ("Independent time", "" if stamp.get("status") == "verified" else f"{stamp.get('status') or ''} {_when(stamp.get('gen_time'))}".strip()),
        ("Agent-reported step", approval.get("agent_reported") if cards else ""),
        ("Review outcome", review_outcome),
        # A name that only the software reported already stands in the sentence above.
        ("Reviewer", latest_review.get("reviewer") or review.get("reviewed_by") or ("" if approval.get("agent_reported") else reported.get("reviewer"))),
        ("Review notes", latest_review.get("notes") or reported.get("reason") or reported.get("reviewer_note")),
    ]

    decision_step = facts._extract_decision_step(steps)
    technical_payload = {
        "manifest": json.loads(manifest.model_dump_json()),
        "analysis_summary": analysis.get("summary"),
        "policy_evaluation": {
            "controls_evaluated": evaluation.get("controls_evaluated"),
            "controls_failed": evaluation.get("controls_failed"),
            "controls_not_checked": facts._controls_not_checked(evaluation),
            "artifact_review_required": evaluation.get("artifact_review_required"),
        },
        "latest_review": latest_review or None,
        "decision": decision_step.get("content") if decision_step else None,
    }
    size = "" if len(outcome) <= 14 else " long" if len(outcome) <= 40 else " longer"
    finding = facts._analysis_headline(analysis) if analysis.get("summary") else ""

    # name of the part, its short name in the list on the left, one line about it, what it shows
    parts = [
        (
            "Case Overview",
            "Case",
            "A short business summary of the case and the result that was sealed into the artifact.",
            '<div class="status-box">'
            + _fields(
                [
                    ("Goal", facts._render_value(manifest.goal)),
                    ("Notes", facts._render_value(manifest.notes)),
                    ("Decision", outcome),
                    *([("Headline", finding)] if finding else []),
                ]
            )
            + "</div>",
        ),
        (
            "Decision and Reasons",
            "Decision",
            "What the AI decided, the principal reasons it gave, and the data and rules it relied on. "
            "This is the part a customer, regulator or affected person reads.",
            f'<div class="verdict-box"><p class="verdict-text{size} {tone}">{_e(outcome)}</p>'
            f'<p class="verdict-source">{_pill(facts._approval_headline(approval), _worst(cards))}</p>'
            + _matrix(
                [
                    ("Model", facts._model_line(decision), ""),
                    *([("Decision action", facts._safe_excerpt(tool_label, 120), "")] if tool_label else []),
                ]
            )
            + _fields(
                [
                    ("Principal reasons", decision.get("rationale") or "Not recorded"),
                    ("Data and rules relied on", facts._basis_text(basis) if basis else facts._policy_basis_text(evaluation)),
                ]
            )
            + "</div>",
        ),
        (
            "Policy Compliance Summary",
            "Policy",
            "No company rules were attached to this run. These basic checks always run."
            if evaluation.get("baseline")
            else "These are the control results embedded in the artifact at the time it was sealed."
            if evaluation
            else "The rules that were checked when the file was sealed.",
            _render_policy(evaluation),
        ),
        (
            "Key Decision Steps",
            "Steps",
            "Only the material steps are shown here so a reviewer can follow the decision path quickly. All times are UTC.",
            _render_events(_first_and_last(_events(steps, approvals, before_action, signed_answers(steps, sealing_key)))),
        ),
        (
            "Human Review and Approval",
            "Approval",
            "This section records the human approval and any later attached review notes.",
            signers + _table(review_rows),
        ),
        (
            "Cryptographic Proof and Verification",
            "Proof",
            "Anyone can verify this record later and detect whether it was changed after the decision was made.",
            '<div class="status-box">'
            f'<p class="dl-row"><span class="dl-key">Integrity</span><span class="indicator {integrity[1]}">{integrity[0]}</span></p>'
            f'<p class="dl-row"><span class="dl-key">Signature</span><span class="indicator {signature[1]}">{signature[0]}</span></p>'
            f'<p class="dl-row"><span class="dl-key">Signer</span><span class="indicator key">{_e(signer_name or "No signer recorded")}</span></p>'
            f'<p class="verify-cmd"><span class="verify-cmd-label">Verify locally</span><span class="verify-cmd-text">{_e(command)}</span></p>'
            f'<div class="sub-block">{_table(proof)}</div>{witness_hint}'
            '<p class="footnote">The raw execution record in <code>steps.jsonl</code> remains the ground truth. '
            "This Decision Record is a readable summary of the sealed artifact.</p></div>",
        ),
        (
            "Appendix",
            "Appendix",
            "Technical detail for engineering, audit, or legal review when deeper inspection is needed.",
            '<div class="status-box">'
            + _table(
                [
                    ("Workflow ID", manifest.workflow_id),
                    ("Created at", created),
                    ("Signer", signer_name or "No signer recorded"),
                    ("Analysis status", getattr(manifest, "analysis_status", None) or "Not recorded"),
                    ("Analysis error", getattr(manifest, "analysis_error", None)),
                    ("Files sealed in manifest", len(manifest.file_manifest)),
                    ("Policy profile", policy.get("profile_id")),
                    ("Rule count", len(policy.get("rules") or [])),
                    ("Primary finding", finding),
                ]
            )
            + "<details><summary>Open technical payload</summary>"
            f"<pre>{_e(json.dumps(technical_payload, indent=2, ensure_ascii=False))}</pre></details></div>",
        ),
    ]
    index = "".join(f'<a href="#part-{n}">§{n} {short}</a>' for n, (_, short, _, _) in enumerate(parts, 1))
    sections = "".join(
        f'<section id="part-{n}"><h2 class="section-label" aria-label="{name}">{n}.0 {name.replace(" ", "_")}</h2>'
        f'<p class="section-note">{note}</p>{shown}</section>\n'
        for n, (name, _, note, shown) in enumerate(parts, 1)
    )
    # An altered file says so before anything else. "Call the sender about this key" stands with the other facts.
    alarms, hints = "", ""
    for line in banner or []:
        if integrity_ok and signature_valid and "REVOKED" not in line:
            hints += f'<p class="notice warn">{_e(line)}</p>'
        else:
            alarms += f'<p class="notice">{_e(line)}</p>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>EPI Decision Record - {_e(epi_path.stem)}</title>
<style>{STYLE}</style>
</head>
<body>
<div class="page">
<nav class="record-index" aria-label="Parts of this record">
<p class="index-title">Record_Index</p><a href="#doc-header">§0 Summary</a>{index}
</nav>
<main id="document-root">
{alarms}
<header id="doc-header">
<p class="doc-label">Readable_Summary · EPI Decision Record</p>
<h1>{_e(_the_case(epi_path, manifest, steps))}</h1>
<p class="header-uuid">UUID: {_e(facts._render_value(manifest.workflow_id))}</p>
<p class="section-note">This document summarizes one sealed AI decision record in plain business language. It includes the outcome, the controls that were evaluated, the human review trail, and the cryptographic proof needed to verify the record later.</p>
<div class="meta-grid">
<div class="meta-item"><p class="meta-key">Created_At</p><p class="meta-val">{_e(created)}</p></div>
<div class="meta-item"><p class="meta-key">Evidence_File</p><p class="meta-val">{_e(epi_path.name)}</p></div>
<div class="meta-item"><p class="meta-key">Steps</p><p class="meta-val">{len(steps):,}</p></div>
</div>
<div class="header-status-pills">{"".join(_pill(text, look) for text, look in states)}</div>
{hints}
</header>
{sections}
<footer>EPI Decision Record + Create evidence files at epilabs.org<br>{facts.HONEST_LIMIT}</footer>
</main>
</div>
</body>
</html>"""
