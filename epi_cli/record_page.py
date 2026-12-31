"""The readable Decision Record: one self-contained HTML page for one .epi file.

Written for the person who receives it, in the 4.12.12 cream-paper card design:
what was decided, who signed it and whether that was before the action, why, what
happened, which checks ran, and how to check it all without us. Everything
technical is folded away at the end. It prints cleanly and works without JavaScript.

Rules for this page:
- it says only what the file says; a field that is not in the file is left out,
  never filled with "None" or "Not recorded";
- nothing is loaded from the internet, and it works without JavaScript.
"""
from __future__ import annotations

import html as _html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

#: The most events the page lists before it says how many it left out.
MAX_EVENTS = 24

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

LOGO = "data:image/webp;base64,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"

STYLE = """
  :root {
    color-scheme: light;
    --bg: #f5f1ea;
    --paper: #fffdf8;
    --ink: #1f2430;
    --muted: #5a6170;
    --line: #d7cdbf;
    --approved: #dff1e8;
    --approved-ink: #0d5b3f;
    --warning: #fff0cf;
    --warning-ink: #8a5b00;
    --rejected: #f8dfd9;
    --rejected-ink: #8b2414;
    --neutral: #edf0f5;
    --neutral-ink: #334155;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: "Aptos", "Segoe UI", sans-serif;
    line-height: 1.55;
  }
  .page {
    width: min(1080px, calc(100% - 48px));
    margin: 0 auto;
    padding: 28px 0 48px;
  }
  .record-card {
    background: var(--paper);
    border: 1px solid var(--line);
    border-radius: 24px;
    padding: 28px;
    margin-bottom: 20px;
    box-shadow: 0 18px 40px rgba(44, 37, 20, 0.06);
  }
  .cover { display: grid; gap: 16px; }
  .cover-top { display: flex; justify-content: space-between; gap: 16px; align-items: start; }
  .eyebrow {
    text-transform: uppercase;
    letter-spacing: 0.12em;
    font-size: 0.78rem;
    color: var(--muted);
    font-weight: 700;
  }
  h1, h2, h3 {
    margin: 0;
    font-family: "Iowan Old Style", "Palatino Linotype", serif;
    letter-spacing: -0.02em;
  }
  h1 { font-size: 2.6rem; }
  h2 { font-size: 1.6rem; margin-bottom: 14px; }
  h3 { font-size: 1.15rem; margin-bottom: 10px; }
  p { margin: 0; }
  .cover-copy { color: var(--muted); max-width: 760px; font-size: 1rem; }
  .status-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 34px;
    padding: 0 14px;
    border-radius: 999px;
    font-weight: 700;
    font-size: 0.92rem;
    border: 1px solid transparent;
  }
  .tone-approved { background: var(--approved); color: var(--approved-ink); }
  .tone-warning { background: var(--warning); color: var(--warning-ink); }
  .tone-rejected { background: var(--rejected); color: var(--rejected-ink); }
  .tone-neutral { background: var(--neutral); color: var(--neutral-ink); }
  .summary-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin-top: 18px;
  }
  .summary-tile {
    border: 1px solid var(--line);
    border-radius: 18px;
    padding: 16px;
    background: #fffaf3;
  }
  .summary-tile strong { display: block; margin-top: 8px; font-size: 1.05rem; }
  .section-copy { color: var(--muted); margin-bottom: 16px; }
  table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
  th, td {
    border-bottom: 1px solid var(--line);
    padding: 12px 10px;
    text-align: left;
    vertical-align: top;
  }
  th {
    font-size: 0.82rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--muted);
  }
  .timeline-item {
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 14px 16px;
    background: #fffaf3;
    margin-bottom: 12px;
  }
  .timeline-top { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 6px; }
  .detail-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 20px;
  }
  .detail-row { padding: 12px 0; border-bottom: 1px solid var(--line); }
  .detail-row dt {
    color: var(--muted);
    font-size: 0.82rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin-bottom: 5px;
  }
  .detail-row dd { margin: 0; font-weight: 600; }
  details {
    border: 1px solid var(--line);
    border-radius: 18px;
    padding: 14px 16px;
    background: #fffaf3;
  }
  details summary { cursor: pointer; font-weight: 700; }
  pre {
    margin: 14px 0 0;
    white-space: pre-wrap;
    word-break: break-word;
    background: #f6f1e9;
    border-radius: 14px;
    padding: 16px;
    overflow-x: auto;
    font-size: 0.88rem;
  }
  .proof-list { display: grid; gap: 12px; }
  .footnote { margin-top: 12px; color: var(--muted); font-size: 0.92rem; }
  .summary-tile strong, .detail-row dd, td { overflow-wrap: anywhere; }

  /* Newer decision content shown in the same paper card style. */
  .label {
    text-transform: uppercase;
    letter-spacing: 0.1em;
    font-size: 0.78rem;
    color: var(--muted);
    font-weight: 700;
    margin-bottom: 6px;
  }
  .notice {
    border: 2px solid var(--rejected-ink);
    background: var(--rejected);
    color: var(--rejected-ink);
    border-radius: 18px;
    padding: 16px 20px;
    margin-bottom: 20px;
    font-weight: 700;
  }
  .cards { display: grid; gap: 12px; margin-bottom: 16px; }
  .card {
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 16px 18px;
    background: #fffaf3;
  }
  .card.good-edge { border-left: 4px solid var(--approved-ink); }
  .card.warn-edge { border-left: 4px solid var(--warning-ink); }
  .card.bad-edge { border-left: 4px solid var(--rejected-ink); }
  .card h3 { font-family: "Aptos", "Segoe UI", sans-serif; font-weight: 700; }
  .state { font-size: 0.92rem; font-weight: 700; color: var(--muted); margin: 4px 0; }
  .state.good { color: var(--approved-ink); }
  .state.warn { color: var(--warning-ink); }
  .state.bad { color: var(--rejected-ink); }
  .good { color: var(--approved-ink); }
  .warn { color: var(--warning-ink); }
  .bad { color: var(--rejected-ink); }
  .soft { color: var(--muted); }
  blockquote {
    margin: 12px 0 8px;
    padding: 12px 16px;
    background: #fffaf3;
    border-left: 3px solid var(--line);
    border-radius: 8px;
    font-family: "Iowan Old Style", "Palatino Linotype", serif;
    font-size: 1.1rem;
  }
  dl {
    display: grid;
    grid-template-columns: minmax(150px, 210px) minmax(0, 1fr);
    gap: 0 18px;
    margin: 12px 0 0;
  }
  dt, dd { padding: 9px 0; border-top: 1px solid var(--line); font-size: 0.95rem; }
  dt { color: var(--muted); }
  dd { color: var(--ink); overflow-wrap: anywhere; }
  .list { margin: 0; padding-left: 18px; }
  .list.mono { font-family: ui-monospace, Consolas, monospace; font-size: 0.88rem; }
  code { font-family: ui-monospace, Consolas, monospace; font-size: 0.88rem; overflow-wrap: anywhere; }
  ol.events {
    list-style: none;
    margin: 12px 0 0;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 16px;
    overflow: hidden;
  }
  ol.events li {
    display: grid;
    grid-template-columns: 92px minmax(0, 1fr) auto;
    gap: 14px;
    padding: 11px 14px;
    border-top: 1px solid var(--line);
    background: #fffaf3;
    font-size: 0.95rem;
  }
  ol.events li:first-child { border-top: 0; }
  ol.events time { color: var(--muted); font-size: 0.82rem; }
  ol.events .state { margin: 0; text-align: right; }
  ol.checks li { grid-template-columns: minmax(0, 1fr) auto; }

  @media (max-width: 760px) {
    .page { width: calc(100% - 24px); padding: 12px 0 32px; }
    .record-card { padding: 18px; border-radius: 18px; }
    h1 { font-size: 2rem; }
    h2 { font-size: 1.35rem; }
    .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    .detail-list { grid-template-columns: minmax(0, 1fr); gap: 0; }
    .cover-top { flex-direction: column-reverse; }
    table { display: block; overflow-x: auto; }
    .timeline-top { flex-wrap: wrap; }
    dl { grid-template-columns: minmax(0, 1fr); }
    ol.events li { grid-template-columns: minmax(0, 1fr); gap: 2px; }
    ol.events .state { text-align: left; }
  }
  @media (max-width: 420px) {
    .summary-grid { grid-template-columns: minmax(0, 1fr); }
  }
  @media print {
    body { background: white; }
    .page { width: auto; margin: 0; padding: 0; }
    .record-card {
      box-shadow: none;
      border-radius: 0;
      border-left: none;
      border-right: none;
      page-break-inside: avoid;
    }
    details { break-inside: avoid; }
  }
"""

def _e(value: Any) -> str:
    return _html.escape(str(value))


def _when(value: Any, *, seconds: bool = False) -> str:
    """`20 December 2026, 12:29 UTC`: the same day for a reader in any country."""
    if not value:
        return ""
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    clock = moment.strftime("%H:%M:%S" if seconds else "%H:%M")
    return f"{moment.day} {moment.strftime('%B %Y')}, {clock} UTC"


def _words(name: Any) -> str:
    """`lookup_claim` -> `Lookup claim`; a sentence stays as it was written."""
    text = str(name or "").strip()
    if " " not in text:
        text = text.replace("_", " ").replace("-", " ").strip()
    return text[:1].upper() + text[1:]


def _grouped(fingerprint: Any) -> str:
    text = str(fingerprint or "")
    if len(text) != 16 or " " in text:
        return text
    return " ".join(text[i : i + 4] for i in range(0, 16, 4))


def _rows(pairs: Iterable[tuple[str, Any]]) -> str:
    """A list of facts. A fact that is not there gets no line."""
    body = "".join(
        f"<dt>{_e(label)}</dt><dd>{value if isinstance(value, _Raw) else _e(value)}</dd>"
        for label, value in pairs
        if value not in (None, "", [], {})
    )
    return f"<dl>{body}</dl>" if body else ""


class _Raw(str):
    """Markup built here from escaped parts."""


def _code(value: Any) -> _Raw:
    return _Raw(f"<code>{_e(value)}</code>") if value not in (None, "") else _Raw("")


def _plain(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value)


def _items(value: Any, look: str = " mono") -> _Raw:
    """A list as lines, a nested object as compact text, anything else as it is."""
    values = value if isinstance(value, (list, tuple)) else [value]
    lines = "".join(
        f"<li>{_e(_plain(item))}</li>" for item in values
    )
    return _Raw(f'<ul class="list{look}">{lines}</ul>')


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


def _signer_cards(
    approvals: list[dict[str, Any]],
    reviews: list[dict[str, Any]],
    before: dict[str, Any],
    steps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """One card per person: what they signed before the action and after the run."""
    from epi_core.pre_action import describe_permission

    questions = [s["content"] for s in steps if s.get("kind") == "approval.request" and isinstance(s.get("content"), dict)]
    asked = {question.get("request_id"): question for question in questions}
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
        said_no, words = str(answer.get("decision") or "").lower() in _NO, _in_words(item, answer)
        looked = answer.get("review") if isinstance(answer.get("review"), dict) else {}
        opened = looked.get("opened")
        total = looked.get("documents_total")
        changes = answer.get("changes")
        shown = item.get("arguments_shown") if isinstance(item.get("arguments_shown"), dict) else {}
        limits = describe_permission(asked.get(item.get("request_id")) or {}) if item.get("tool") == _PERMISSION_TOOL else []
        unpinned = item.get("status") in ("unknown_approver", "allowed_by_unknown_approver")
        # The one finding that is only "you have not confirmed this key yet" is
        # said in plain words below; every other finding is shown as it is.
        findings = [f for f in item.get("findings") or [] if not (unpinned and "not pinned" in str(f))]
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
                "name": " and ".join(str(a.get("approver")) for a in answers if a.get("approver")),
                "title": "" if tone == "bad" else "Signed by" if words else "Signed refusal by" if said_no else "Signed approval by",
                "states": [(state, tone)],
                "words": answer.get("reason") or "",
                "unpinned": unpinned,
                "rows": [
                    ("Answer", "" if tone == "bad" else words),
                    ("Signed for" if answers else "Action", action),
                    ("Limits", _items(limits, "") if limits else ""),
                    ("Order", order),
                    ("Time spent", _minutes(looked.get("seconds"))),
                    ("Documents opened", f"{len(opened)} of {total}" if isinstance(opened, list) and total else ""),
                    (
                        "Changed",
                        "; ".join(f"{k}: {shown.get(k)} → {v}" for k, v in changes.items())
                        if isinstance(changes, dict)
                        else "",
                    ),
                    ("Attention", "; ".join(str(f) for f in findings) if tone != "good" else ""),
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
        outside = _when(stamp.get("gen_time"), seconds=True) if stamp.get("status") == "verified" else ""
        rows = [
            ("Signed for", _words(entry.get("action") or item.get("action"))),
            ("Signed at", _when(item.get("signed_at"), seconds=True)),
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
        cards.append(
            {
                "key": key,
                "name": name,
                "title": "" if tone == "bad" else title,
                "states": [(state, tone)],
                "words": entry.get("reason") or "",
                "unpinned": kind == "signed_unknown_key",
                "rows": rows,
            }
        )
    return cards


_WORST = {"bad": 0, "warn": 1, "plain": 2, "good": 3}


def _approval_outcome(before: dict[str, Any]) -> dict[str, Any] | None:
    """The decision of a file that holds an approval and no `agent.decision`.

    That is every file EPI Approvals writes: the question, the signed answer and
    the action. The last question that is not a permission is the decision.
    """
    asked = [r for r in before.get("requests") or [] if r.get("status") != "not_used"]
    items = [r for r in asked if r.get("tool") != _PERMISSION_TOOL] or asked
    if not items:
        return None
    item = items[-1]
    state, tone = _before_action_state(item)
    answer = (item.get("answers") or [{}])[0]
    said = str(answer.get("decision") or "").lower()
    # No colour for the words on a button: a no to "Decline Ana's loan?" is good news for Ana.
    words = _in_words(item, answer)
    if tone == "bad" or not said:
        title = state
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
    reason = answer.get("reason")
    if not answer and str(item.get("status")).startswith("allowed_by"):
        reason = "A person signed the limits for this before. The action is inside them, so nobody was asked."
    return {
        "title": title,
        "tone": tone if tone in ("good", "bad") else "",
        "reason": reason,
        "asked": item.get("arguments_shown") if isinstance(item.get("arguments_shown"), dict) else {},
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
        ("Written at", _when(latest.get("timestamp") or review.get("reviewed_at"), seconds=True)),
    ]
    return (
        '<article class="card warn-edge"><h3>Reviewer recorded (not a signed approval)</h3>'
        f"<p>Whoever had the file could have written this. No key of this person stands behind it.</p>{_rows(rows)}</article>"
    )


def _render_signers(cards: list[dict[str, Any]], agent_reported: Optional[str]) -> str:
    if not cards:
        reported = f'<p class="soft">{_e(agent_reported)}</p>' if agent_reported else ""
        return (
            '<div class="card warn-edge"><h3>No signed approval attached</h3>'
            "<p>This file does not show that a person signed the decision.</p>"
            f"{reported}</div>"
        )
    out = []
    for card in cards:
        tone = min((t for _s, t in card["states"]), key=lambda t: _WORST[t])
        # Amber belongs to the key nobody confirmed yet, not to the signature.
        states = "".join(f'<p class="state {"" if t == "warn" else t}">{_e(s)}</p>' for s, t in card["states"])
        heading = f"{card['title']} {card['name']}".strip() if card["name"] else "No person saw this one"
        words = f"<blockquote>“{_e(card['words'])}”</blockquote>" if card["words"] else ""
        key = _Raw("")
        if card["key"]:
            say = (
                "key not pinned by this verifier: compare it with the person before you rely on it"
                if card["unpinned"]
                else "pinned: this key was confirmed before"
            )
            key = _Raw(f"<code>{_e(card['key'])}</code> <span class=\"{'warn' if card['unpinned'] else 'good'}\">{say}</span>")
        out.append(
            f'<article class="card {tone}-edge"><h3>{_e(heading)}</h3>{states}{words}'
            f"{_rows([*card['rows'], ('Key', key)])}</article>"
        )
    return "".join(out)


# -- what happened -------------------------------------------------------------


def _events(steps: list[dict[str, Any]], approvals: list[dict[str, Any]], before: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(time, what happened, state, tone), with a call and its answer on one line."""
    from epi_cli.export_summary import _decision_headline, _describe_step

    alone = {r.get("request_id") for r in before.get("requests") or [] if str(r.get("status")).startswith("allowed_by")}
    out: list[list[str]] = []
    waiting: dict[str, int] = {}
    ended = False
    for step in steps:
        kind = str(step.get("kind") or "")
        content = step.get("content") if isinstance(step.get("content"), dict) else {}
        at = str(step.get("timestamp") or "")
        tool = str(content.get("tool") or content.get("name") or content.get("action") or "")
        if kind == "tool.call":
            waiting[tool] = len(out)
            out.append([at, _words(tool) or "Tool used", "", "soft"])
        elif kind == "tool.response":
            status = str(content.get("status") or "done")
            fine = status.lower() in ("success", "ok", "done", "completed", "recorded")
            line = waiting.pop(tool, None)
            if line is None:
                out.append([at, _words(tool) or "Tool answered", "", ""])
                line = len(out) - 1
            out[line][2:] = ["Done" if fine else _words(status), "soft" if fine else "bad"]
        elif kind == "llm.request":
            waiting["llm"] = len(out)
            out.append([at, f"AI model asked ({content.get('model')})" if content.get("model") else "AI model asked", "", "soft"])
        elif kind == "llm.response":
            calls: list[Any] = content.get("tool_calls") or []
            choices = content.get("choices")
            message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
            if not calls and isinstance(message, dict):
                calls = message.get("tool_calls") or []
            called = calls[0] if calls and isinstance(calls[0], dict) else {}
            name = called.get("name") or (called.get("function") or {}).get("name")
            line = waiting.pop("llm", None)
            if line is None:
                out.append([at, "AI model answered", "", "soft"])
                line = len(out) - 1
            out[line][2] = f"Answer: {_words(name).lower()}" if name else "Answered"
        elif kind == "agent.decision":
            said = _decision_headline(content.get("decision") or content.get("action"), content.get("output"))
            out.append([at, "Decision recorded", said, "strong"])
        elif kind in ("agent.reviewer.review", "agent.reviewer.override"):
            who = content.get("reviewer") or "A reviewer"
            did = content.get("reviewer_action") or "looked at it"
            out.append([at, f"{who}: {did}", "Reported by the software", "soft"])
        elif kind == "approval.request":
            if content.get("request_id") in alone:
                out.append([at, f"The AI wanted to act: {_words(tool).lower()}", "Inside signed limits", "strong"])
                continue
            wanted = {_PERMISSION_TOOL: "A person was asked for a permission", _PLAIN_DECISION: "A person was asked"}
            out.append([at, wanted.get(tool, f"A person was asked for approval: {_words(tool).lower()}"), "", "soft"])
        elif kind == "approval.response":
            answer = content.get("response") if isinstance(content.get("response"), dict) else {}
            said = {"approve": "Yes", "change": "Yes, with changes", "deny": "No", "denied": "No", "reject": "No"}.get(
                str(answer.get("decision") or ""), _words(answer.get("decision"))
            )
            out.append([at, f"{answer.get('approver') or 'A person'} answered and signed", said, "strong"])
        elif kind == "approval.executed":
            out.append([at, "The action" if tool == _PLAIN_DECISION else f"The action: {_words(tool).lower()}", "Done", "soft"])
        elif kind == "agent.approval.request":
            out.append([at, f"Approval needed: {_words(content.get('action') or 'the next step').lower()}", "", "soft"])
        elif kind == "agent.approval.response":
            out.append([at, _describe_step(step), "", "soft"])
        elif kind.endswith(".end") and not ended and kind.startswith("agent."):
            ended = True
            out.append([at, "Run finished", "", "soft"])
    for item in approvals:
        if item.get("classification") in ("human_signed", "signed_unknown_key"):
            out.append([str(item.get("signed_at") or ""), f"{item.get('approver_name') or 'A person'} signed the record", "Signed", "strong"])
    return [tuple(line) for line in out]  # type: ignore[misc]


def _render_events(events: list[tuple[str, str, str, str]]) -> str:
    if not events:
        return ""
    from epi_cli.export_summary import _format_ts_short

    left_out = 0
    if len(events) > MAX_EVENTS:
        half = MAX_EVENTS // 2
        left_out = len(events) - 2 * half
        events = [*events[:half], ("", f"{left_out} more steps are in the file", "", "soft"), *events[-half:]]
    days = [_when(at).split(",")[0] for at, *_ in events if at]
    lines = "".join(
        f"<li><time>{_e(_format_ts_short(at)) if at else ''}</time><span>{_e(what)}</span>"
        f'<span class="state {"" if tone == "strong" else tone}">{_e(state)}</span></li>'
        for at, what, state, tone in events
    )
    if not days:
        span = ""
    elif days[0] == days[-1]:
        span = f"{days[0]}. "
    else:
        span = f"{days[0]} to {days[-1]}. "
    return (
        "<section><h2>What happened</h2>"
        f'<p class="soft" style="margin:-8px 0 16px">{_e(span)}Times in UTC, in the order the file holds them.</p>'
        f'<ol class="events">{lines}</ol></section>'
    )


# -- the rest ------------------------------------------------------------------


def _render_checks(evaluation: dict[str, Any]) -> str:
    results = [r for r in evaluation.get("results") or [] if isinstance(r, dict)]
    if not results:
        return ""
    lines = []
    for result in results:
        status = str(result.get("status") or "")
        state, tone = {"passed": ("No problem found", "good"), "not_checked": ("Not checked", "warn")}.get(
            status, (_words(status) or "Unknown", "bad")
        )
        name = result.get("rule_name") or result.get("name") or _words(result.get("rule_id"))
        said = result.get("say") or (result.get("plain_english") if status != "passed" else "")
        extra = f'<br><span class="soft">{_e(said)}</span>' if said and said != name else ""
        lines.append(f'<li><span>{_e(name)}{extra}</span><span class="state {tone}">{_e(state)}</span></li>')
    if evaluation.get("baseline"):
        lead = "No company rules were attached to this run. These basic checks always run."
    else:
        version = evaluation.get("policy_version")
        lead = f"Rules that were attached when the record was sealed: {evaluation.get('policy_id')}" + (f", version {version}." if version else ".")
    return (
        f'<section><h2>Automatic checks</h2><p class="soft" style="margin:-8px 0 16px">{_e(lead)}</p>'
        f'<ol class="events checks">{"".join(lines)}</ol></section>'
    )


def _render_reasons(
    decision: dict[str, Any],
    steps: list[dict[str, Any]],
    outcome: str,
    evaluation: dict[str, Any],
    asked: dict[str, Any],
) -> str:
    from epi_cli.export_summary import _decision_headline, _model_line, _policy_basis_text

    decided = [s.get("content") for s in steps if s.get("kind") == "agent.decision" and isinstance(s.get("content"), dict)]
    earlier = _Raw("")
    if len(decided) > 1:
        first = decided[0]
        said = _decision_headline(first.get("decision") or first.get("action"), first.get("output"))
        if said != outcome:
            why = f'<br><span class="soft">{_e(first.get("rationale"))}</span>' if first.get("rationale") else ""
            earlier = _Raw(f"{_e(said)}{why}")
    rationale = decision.get("rationale")
    basis = decision.get("basis") or {}
    if basis:
        relied = [(_words(key), _items(value)) for key, value in basis.items()]
    else:
        text = _policy_basis_text(evaluation)
        relied = [("Rules", text)] if text != "Not recorded" else []
    args = decision.get("tool_args")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass
    action = _Raw("")
    if decision.get("tool"):
        shown = ""
        if isinstance(args, dict):
            parts = [
                f"<li>{_e(key)}: {_e(_plain(v))}</li>"
                for key, v in args.items()
                if v not in (None, "") and v != rationale and v != (decided[0].get("rationale") if decided else None)
            ]
            shown = f'<ul class="list mono soft">{"".join(parts)}</ul>' if parts else ""
        action = _Raw(f"<code>{_e(decision['tool'])}</code>{shown}")
    model = _model_line(decision)
    if not (rationale or basis or relied or asked or earlier or action):
        return ""
    lead = f"<blockquote>{_e(rationale)}</blockquote>" if rationale else '<p class="soft">The file does not give a reason.</p>'
    return (
        "<section><h2>Decision and Reasons</h2>"
        + f'<p class="label">Why: {_e(outcome)}</p>{lead}'
        + _rows(
            [
                ("What the AI wanted", _items([f"{key}: {_plain(value)}" for key, value in asked.items()]) if asked else ""),
                ("First decision in this run", earlier),
                *relied,
                ("AI model", "" if model == "Not recorded" else model),
                ("What the AI asked for", action),
            ]
        )
        + "</section>"
    )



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
    """The whole page, in the 4.12.12 cream-card Decision Record design.

    ``before_action`` is what ``epi verify`` found about it. All newer decision
    content (signed approvals, permissions, button words, witness log) uses the
    same paper cards so nothing is lost when the old look is restored.
    """
    from epi_cli import export_summary as facts

    analysis = context.get("analysis") or {}
    policy = context.get("policy") or {}
    evaluation = context.get("policy_evaluation") or {}
    review = context.get("review") or {}
    reviews = review.get("reviews") if isinstance(review.get("reviews"), list) else []
    approvals = [a for a in facts._human_approval_state(epi_path).get("approvals") or [] if isinstance(a, dict)]
    approval = facts._approval_detail(epi_path, steps)
    decision = facts._decision_detail(steps)
    outcome, state = facts._derive_outcome(
        manifest,
        steps,
        review,
        human_signed=any(a.get("classification") == "human_signed" for a in approvals),
        signed=approval["signed"],
    )
    tone = {"tone-rejected": "bad", "tone-approved": "good", "tone-warning": "warn"}.get(facts._tone_for_outcome(state, outcome), "")
    if state == "human-reviewed" and tone == "good" and outcome.lower() not in ("approved", "accepted", "passed"):
        tone = ""  # "Partial payment" is not green because a person signed it
    before_action = before_action or {}
    only_approval = _approval_outcome(before_action) if state == "captured" else None
    if only_approval:
        outcome, tone = only_approval["title"], only_approval["tone"]
        decision["rationale"] = decision.get("rationale") or only_approval["reason"]

    cards = _signer_cards(approvals, reviews, before_action, steps)
    signers = _render_signers(cards, approval.get("agent_reported"))
    if review and not approvals:
        signers += _render_unsigned_review(review)
    events = _events(steps, approvals, before_action)

    # ── the old cover page's labels ───────────────────────────────────────
    outcome_tone = {"good": "tone-approved", "bad": "tone-rejected", "warn": "tone-warning"}.get(tone or "", "tone-neutral")
    if not integrity_ok:
        integrity_label = "Integrity check failed"
        integrity_tone = "tone-rejected"
    else:
        integrity_label = "Record has not been modified"
        integrity_tone = "tone-approved"
    if signature_valid is True:
        signature_label = "Verified signature"
    elif signature_valid is False:
        signature_label = "Invalid signature"
    else:
        signature_label = "Unsigned record"

    model_label = facts._model_line(decision)
    if decision.get("tool"):
        raw_args = decision.get("tool_args")
        if isinstance(raw_args, (dict, list)):
            raw_args = json.dumps(raw_args, ensure_ascii=False, sort_keys=True)
        tool_label = f"{decision.get('tool')}({facts._safe_excerpt(raw_args, 200)})"
    else:
        tool_label = "Recorded decision"
    approval_label = facts._approval_headline(approval)
    approval_fingerprint = approval.get("fingerprint") or "Not recorded"
    basis_label = (
        facts._basis_text(decision.get("basis") or {})
        if decision.get("basis")
        else facts._policy_basis_text(evaluation)
    )
    archive_sha = facts._archive_sha256(epi_path)
    policy_eval = evaluation
    latest_review = reviews[-1] if reviews else {}
    approval_step = facts._extract_latest_approval(steps)
    decision_step = facts._extract_decision_step(steps)
    human_signed = any(a.get("classification") == "human_signed" for a in approvals)

    # ── policy table, as in 4.12.12 ───────────────────────────────────────
    policy_results = policy_eval.get("results") if isinstance(policy_eval.get("results"), list) else []
    control_rows = []
    for result in policy_results[:8]:
        status = facts._titleize(result.get("status"))
        if result.get("status") == "passed":
            tone_cls = "tone-approved"
        elif result.get("status") == "not_checked":
            tone_cls = "tone-warning"
        else:
            tone_cls = "tone-rejected"
        control_rows.append(
            f"""
            <tr>
              <td>{_html.escape(str(result.get("rule_id") or ""))}</td>
              <td>{_html.escape(str(result.get("say") or result.get("rule_name") or result.get("name") or ""))}</td>
              <td>{_html.escape(facts._rule_type_label(result.get("rule_type")))}</td>
              <td><span class="status-pill {tone_cls}">{_html.escape(status)}</span></td>
              <td>{_html.escape(str(result.get("plain_english") or ""))}</td>
            </tr>
            """
        )
    if not control_rows:
        control_rows.append(
            """
            <tr>
              <td colspan="5">No embedded policy evaluation was found in this case file.</td>
            </tr>
            """
        )

    # ── timeline rows, as in 4.12.12, filled from the newer event view ────
    timeline_items = []
    for at, what, state_text, event_tone in events:
        when = facts._format_ts(at) if at else ""
        state_html = f'<p class="state {"" if event_tone == "strong" else event_tone}">{_html.escape(state_text)}</p>' if state_text else ""
        timeline_items.append(
            f"""
        <article class="timeline-item">
          <div class="timeline-top">
            <strong>{_html.escape(what)}</strong>
            <span>{_html.escape(when)}</span>
          </div>
          {state_html}
        </article>
        """
        )
    if not timeline_items:
        for step in facts._material_steps(steps):
            timeline_items.append(
                f"""
        <article class="timeline-item">
          <div class="timeline-top">
            <strong>{_html.escape(facts._describe_step(step))}</strong>
            <span>{_html.escape(facts._format_ts(step.get("timestamp")))}</span>
          </div>
          <p>{_html.escape(str(step.get("kind") or ""))}</p>
        </article>
        """
            )
    timeline_html = "".join(timeline_items)

    # ── appendix, as in 4.12.12 ───────────────────────────────────────────
    appendix_items = [
        ("Workflow ID", manifest.workflow_id),
        ("Created at", facts._format_ts(manifest.created_at.isoformat() if manifest.created_at else None)),
        ("Signer", signer_name or "No signer recorded"),
        ("Analysis status", getattr(manifest, "analysis_status", None) or "Not recorded"),
        ("Analysis error", getattr(manifest, "analysis_error", None) or "None"),
        ("Files sealed in manifest", len(manifest.file_manifest)),
        ("Policy profile", policy.get("profile_id") or "Not recorded"),
        ("Rule count", len(policy.get("rules") or [])),
        ("Primary finding", facts._analysis_headline(analysis)),
    ]
    appendix_html = "".join(
        f'<div class="detail-row"><dt>{_html.escape(str(label))}</dt><dd>{_html.escape(facts._render_value(value))}</dd></div>'
        for label, value in appendix_items
    )
    technical_payload = {
        "manifest": json.loads(manifest.model_dump_json()),
        "analysis_summary": analysis.get("summary"),
        "policy_evaluation": {
            "controls_evaluated": policy_eval.get("controls_evaluated"),
            "controls_failed": policy_eval.get("controls_failed"),
            "controls_not_checked": facts._controls_not_checked(policy_eval),
            "artifact_review_required": policy_eval.get("artifact_review_required"),
        },
        "latest_review": latest_review or None,
        "decision": decision_step.get("content") if decision_step else None,
    }
    technical_json = _html.escape(json.dumps(technical_payload, indent=2, ensure_ascii=False))

    banner_html = "".join(f'<p class="notice">{_html.escape(line)}</p>' for line in banner or [])

    command = f"epi verify {epi_path.name}"
    if witness_log:
        command += f" --witness-log {Path(witness_log).name}"
    if approvals:
        command += " --require-human-approval"
    if witness_log and before_action.get("requests"):
        command += " --require-pre-action-approval"
    witness_hint = (
        '<p class="footnote">To check yourself that the signature came before the action, add your own '
        "witness log: <code>--witness-log received.jsonl --require-pre-action-approval</code></p>"
        if before_action.get("requests") and not witness_log
        else ""
    )
    if witness_log and before_action.get("requests"):
        witness_block = (
            '<div class="detail-row"><dt>Witness log</dt><dd>'
            f"{_html.escape(Path(witness_log).name)} was checked against the signed record.</dd></div>"
        )
    else:
        witness_block = ""

    approved_by = approval.get("name")
    if not approved_by and latest_review:
        approved_by = latest_review.get("reviewer") or review.get("reviewed_by")
    review_outcome = (
        facts._review_outcome_label(
            latest_review.get("outcome"), human_signed=human_signed, signed=approval["signed"]
        )
        if latest_review
        else "No final review record attached"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>EPI Decision Record - {_html.escape(epi_path.stem)}</title>
<style>
{STYLE}
</style>
</head>
<body>
  <div class="page">
    {banner_html}
    <section class="record-card cover">
      <div class="cover-top">
        <div>
          <p class="eyebrow">EPI Decision Record</p>
          <h1>{_html.escape(outcome)}</h1>
          <p class="cover-copy">
            This document summarizes one sealed AI decision record in plain business language.
            It includes the outcome, the controls that were evaluated, the human review trail,
            and the cryptographic proof needed to verify the record later.
          </p>
        </div>
        <span class="status-pill {outcome_tone}">{_html.escape(outcome)}</span>
      </div>

      <div class="summary-grid">
        <article class="summary-tile">
          <p class="eyebrow">Workflow</p>
          <strong>{_html.escape(facts._render_value(manifest.workflow_id))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Created</p>
          <strong>{_html.escape(facts._format_ts(manifest.created_at.isoformat() if manifest.created_at else None))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Analysis</p>
          <strong>{_html.escape(getattr(manifest, "analysis_status", None) or "Not recorded")}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Trust</p>
          <strong>{_html.escape(integrity_label)}</strong>
        </article>
      </div>
    </section>

    <section class="record-card">
      <h2>Case Overview</h2>
      <p class="section-copy">A short business summary of the case and the result that was sealed into the artifact.</p>
      <div class="detail-list">
        <div class="detail-row"><dt>Goal</dt><dd>{_html.escape(facts._render_value(manifest.goal))}</dd></div>
        <div class="detail-row"><dt>Notes</dt><dd>{_html.escape(facts._render_value(manifest.notes))}</dd></div>
        <div class="detail-row"><dt>Decision</dt><dd>{_html.escape(outcome)}</dd></div>
        <div class="detail-row"><dt>Headline</dt><dd>{_html.escape(facts._analysis_headline(analysis))}</dd></div>
      </div>
    </section>

    <section class="record-card">
      <h2>Decision and Reasons</h2>
      <p class="section-copy">What the AI decided, the principal reasons it gave, and the data and rules it relied on. This is the part a customer, regulator or affected person reads.</p>
      <div class="summary-grid" style="margin-top: 0; margin-bottom: 18px;">
        <article class="summary-tile">
          <p class="eyebrow">Outcome</p>
          <strong><span class="status-pill {outcome_tone}">{_html.escape(outcome)}</span></strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Model</p>
          <strong>{_html.escape(model_label)}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Decision action</p>
          <strong>{_html.escape(facts._safe_excerpt(tool_label, 120))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Human approval</p>
          <strong>{_html.escape(approval_label)}</strong>
        </article>
      </div>
      <div class="detail-list">
        <div class="detail-row"><dt>Principal reasons</dt><dd>{_html.escape(str(decision.get("rationale") or "Not recorded"))}</dd></div>
        <div class="detail-row"><dt>Data and rules relied on</dt><dd>{_html.escape(basis_label)}</dd></div>
      </div>
    </section>

    <section class="record-card">
      <h2>Policy Compliance Summary</h2>
      <p class="section-copy">These are the control results embedded in the artifact at the time it was sealed.</p>
      <div class="summary-grid" style="margin-top: 0; margin-bottom: 18px;">
        <article class="summary-tile">
          <p class="eyebrow">Policy</p>
          <strong>{_html.escape(str(policy_eval.get("policy_id") or "No embedded policy evaluation"))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Controls Evaluated</p>
          <strong>{_html.escape(facts._render_value(policy_eval.get("controls_evaluated")))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Controls Failed</p>
          <strong>{_html.escape(facts._render_value(policy_eval.get("controls_failed")))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Controls Not Checked</p>
          <strong>{_html.escape(facts._render_value(facts._controls_not_checked(policy_eval)))}</strong>
        </article>
        <article class="summary-tile">
          <p class="eyebrow">Human Review Needed</p>
          <strong>{_html.escape(facts._render_value(policy_eval.get("artifact_review_required")))}</strong>
        </article>
      </div>
      <table>
        <thead>
          <tr>
            <th>Rule</th>
            <th>Name</th>
            <th>Business Label</th>
            <th>Status</th>
            <th>What It Means</th>
          </tr>
        </thead>
        <tbody>
          {''.join(control_rows)}
        </tbody>
      </table>
    </section>

    <section class="record-card">
      <h2>Key Decision Steps</h2>
      <p class="section-copy">Only the material steps are shown here so a reviewer can follow the decision path quickly.</p>
      {timeline_html}
    </section>

    <section class="record-card">
      <h2>Human Review and Approval</h2>
      <p class="section-copy">This section records the human approval and any later attached review notes.</p>
      <div class="cards">{signers}</div>
      <div class="detail-list">
        <div class="detail-row"><dt>Human approval</dt><dd>{_html.escape(approval_label)}</dd></div>
        <div class="detail-row"><dt>Approver</dt><dd>{_html.escape(facts._render_value(approval.get("name")))}</dd></div>
        <div class="detail-row"><dt>Approver key fingerprint</dt><dd>{_html.escape(facts._render_value(approval_fingerprint))}</dd></div>
        <div class="detail-row"><dt>Signed at</dt><dd>{_html.escape(facts._render_value(approval.get("signed_at")))}</dd></div>
        <div class="detail-row"><dt>Independent time</dt><dd>{_html.escape(facts._render_value((approval.get("timestamp") or {}).get("status")))} {_html.escape(str((approval.get("timestamp") or {}).get("gen_time") or ""))}</dd></div>
        <div class="detail-row"><dt>Agent-reported step</dt><dd>{_html.escape(approval.get("agent_reported") or "None")}</dd></div>
        <div class="detail-row"><dt>Review outcome</dt><dd>{_html.escape(review_outcome)}</dd></div>
        <div class="detail-row"><dt>Reviewer</dt><dd>{_html.escape(facts._render_value(latest_review.get("reviewer") or review.get("reviewed_by") or ((approval_step or {}).get("content") or {}).get("reviewer")))}</dd></div>
        <div class="detail-row"><dt>Review notes</dt><dd>{_html.escape(facts._render_value(latest_review.get("notes") or ((approval_step or {}).get("content") or {}).get("reason") or ((approval_step or {}).get("content") or {}).get("reviewer_note")))}</dd></div>
      </div>
    </section>

    <section class="record-card">
      <h2>Cryptographic Proof and Verification</h2>
      <p class="section-copy">Anyone can verify this record later and detect whether it was changed after the decision was made.</p>
      <div class="proof-list">
        <div class="detail-row"><dt>Integrity</dt><dd><span class="status-pill {integrity_tone}">{_html.escape(integrity_label)}</span></dd></div>
        <div class="detail-row"><dt>Signature</dt><dd>{_html.escape(signature_label)}{_html.escape(f' - {signer_name}' if signer_name else '')}</dd></div>
        <div class="detail-row"><dt>Archive SHA-256</dt><dd><code>{_html.escape(archive_sha)}</code></dd></div>
        <div class="detail-row"><dt>Verify locally</dt><dd>{_html.escape(command)}</dd></div>
        <div class="detail-row"><dt>Verify in browser</dt><dd>https://epilabs.org/verify</dd></div>
        <div class="detail-row"><dt>Approver key to pin</dt><dd>{_html.escape(approval_fingerprint)}</dd></div>
        {witness_block}
      </div>
      {witness_hint}
      <p class="footnote">The raw execution record in <code>steps.jsonl</code> remains the ground truth. This Decision Record is a readable summary of the sealed artifact.</p>
    </section>

    <section class="record-card">
      <h2>Appendix</h2>
      <p class="section-copy">Technical detail for engineering, audit, or legal review when deeper inspection is needed.</p>
      <div class="detail-list">
        {appendix_html}
      </div>
      <details>
        <summary>Open technical payload</summary>
        <pre>{technical_json}</pre>
      </details>
    </section>
  </div>
</body>
</html>"""
