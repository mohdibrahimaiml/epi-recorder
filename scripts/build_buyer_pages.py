#!/usr/bin/env python3
"""Build what a company's IT, security and legal teams read before they buy.

One source each, so a page and its file can never say two things:

* the answers below -> the table on ``website/security.html`` and
  ``website/assets/epi-approvals-security-answers.csv`` (for questionnaires);
* ``docs/APPROVALS-IT-GUIDE.md`` -> ``website/it-guide.html``;
* the questions people read at the end of ``FAQ_PAGES`` -> the copy for search
  engines in the head of the same page.

    python scripts/build_buyer_pages.py           # write
    python scripts/build_buyer_pages.py --check   # list what is out of date (exit 1)

Every answer is about EPI Approvals as it ships. If the product changes, change
the answer here first. Claim nothing that the code does not do.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_blog  # noqa: E402

WEBSITE = ROOT / "website"
SITE = "https://epilabs.org"
GITHUB = "https://github.com/mohdibrahimaiml/epi-recorder"
PAGE = WEBSITE / "security.html"
CSV = WEBSITE / "assets" / "epi-approvals-security-answers.csv"
GUIDE = ROOT / "docs" / "APPROVALS-IT-GUIDE.md"
GUIDE_PAGE = WEBSITE / "it-guide.html"
FAQ_PAGES = [
    WEBSITE / name
    for name in (
        "faq/index.html",
        "human-in-the-loop-test.html",
        "ai-autonomy-calculator.html",
        "ai-agent-approval-policy.html",
        "human-in-the-loop-tools.html",
        "guides/eu-ai-act/index.html",
        "guides/rbi-ai-guidance/index.html",
        "fintech.html",
        "banks.html",
        "health-insurers.html",
        "ai-agents.html",
    )
]
START, END = "<!-- answers:start -->", "<!-- answers:end -->"
GUIDE_START, GUIDE_END = "<!-- guide:start -->", "<!-- guide:end -->"

ANSWERS: list[tuple[str, list[tuple[str, str]]]] = [
    ("The product", [
        ("What does it do?",
         "It asks a person before an AI acts, collects their signature, and shows how often the AI is wrong. "
         "The people responsible can then sign what the AI may do alone, inside limits."),
        ("Is it a cloud service?",
         "No. You run it yourself: one program or one container, on your own server or in your own cloud account."),
        ("Who makes it?",
         f"EPI Labs, a company run by its founder, Mohd Ibrahim Afridi. Contact: mohdibrahim@epilabs.org. "
         f"[About us]({SITE}/about)."),
    ]),
    ("Data", [
        ("Where is our data?",
         "In one folder on your server. We have no access to it and no copy of it."),
        ("What does EPI Labs receive?",
         "Nothing from the program, unless you switch on EPI Cloud. Then we receive the files you add, and for each "
         "decision the name of the action, who decided, the decision, the times and fingerprints. For the trial we store your name, your email address and your company, when you "
         f"asked for the install line and when the package was downloaded. Paddle.com handles payments. "
         f"[Privacy policy]({SITE}/privacy)."),
        ("Which personal data does it store?",
         "The names of your people and, if you enter them, their work email, role, qualification and day of "
         "training. Who answered what and when, which documents they opened and how long the page was open. And "
         "whatever your AI writes into its questions, so send as little as you can."),
        ("What does it not store?",
         "Passwords, faces, fingerprints, PINs, IP addresses and browser details."),
        ("Does it process biometric data?",
         "No. The person's own phone or computer checks the face, finger or PIN. Only a signature leaves the device."),
        ("Is our data used to train AI?",
         "No. It does not reach us, and we do not train AI on what you add to EPI Cloud."),
        ("How long is data kept?",
         "As long as you decide. One command deletes everything that ended before a day you choose. Requests that are "
         "waiting and permissions in force stay. Older backups still contain what was deleted."),
        ("Which subprocessors do you use?",
         "None for EPI Approvals, because no data reaches us. For the website, the trial sign-in and EPI Cloud there is "
         f"a public list: [subprocessors]({GITHUB}/blob/main/docs/SUBPROCESSORS.md)."),
        ("Do we need a data processing agreement?",
         "Not for EPI Approvals: there is no data of yours that we process. If you also store files in EPI Cloud, "
         f"there is one ready: [data processing addendum]({GITHUB}/blob/main/docs/DPA.md)."),
        ("In which country is the data?",
         "Where your server is. EPI Approvals sends it nowhere. What you add to EPI Cloud is in the United States."),
    ]),
    ("Who can do what", [
        ("How do people sign in?",
         "With your company account over OpenID Connect: Microsoft Entra ID, Okta, Google Workspace, Keycloak and "
         "others. Without one, people sign in with their own device."),
        ("Is there a second factor?",
         "The rules of your own sign-in provider apply. On top of that, every decision is signed on the person's own "
         "device (a passkey), which checks their face, finger or PIN each time."),
        ("Which roles are there?",
         "Two. A person sees only what was sent to them. An admin also sees all records and manages people, devices, "
         "keys and tests. There are no finer roles yet."),
        ("Somebody leaves, or loses a device?",
         "Disable the company account and they are out within 12 hours, or remove the person and they are out at once. "
         "An admin removes a lost device. What it signed before stays valid."),
        ("Can the AI approve itself?",
         "No. An approval needs a signature from a person's device, and your side checks that signature before the "
         "action runs. An action that your code never sends to EPI Approvals is not covered, so give your AI no "
         "other way to do it."),
        ("How do we stop an AI?",
         "Everybody who decides can stop it, with one press and one line why. Requests and signed permissions stop at "
         "once, actions that need no approval within 5 seconds. Only an admin lets it go on, and both are in the log. "
         "It stops what goes through EPI Approvals. An AI with a password of its own to another system can still use that."),
        ("Can an admin change a decision afterwards?",
         "Not without it showing. Each decision is signed on the person's device, and anybody can check that with free, "
         "open-source software."),
        ("Whom do we have to trust?",
         "Whoever controls the server: for the list of people who may approve, for the times, and that no record is "
         "left out. They cannot sign for a person who is already on that list. If you switch on the outside witness of "
         "EPI Cloud, somebody else has the times and the count too."),
        ("Is there an audit log?",
         "Yes: sign-ins, people, devices, keys, permissions, tests, exports, deletions and backups. One JSON line for "
         "each event, for Splunk, Sentinel, Datadog or any other collector."),
        ("Can EPI Labs get into our system?",
         "No. There is no remote access and no support account, and the program never updates itself."),
    ]),
    ("Running it", [
        ("What does it need?",
         f"One machine or container with Python 3.11 or newer, a local disk and an https address. "
         f"The [IT guide]({SITE}/it-guide) has the Dockerfile and the exact commands."),
        ("Which connections does it need?",
         "In: https from your people's browsers and from your AI. Out: none, unless you switch on company sign-in, "
         "email, Slack or Teams. With the outside witness, the machine where your AI runs also connects to "
         "cloud.epilabs.org. The installation needs pypi.org and pypi.epilabs.org."),
        ("Is data encrypted?",
         "On the way: by the https proxy you already use. On the disk: by the disk encryption you already use. The "
         "program does not encrypt its folder itself."),
        ("How is the container locked down?",
         "It runs without root rights and without extra capabilities, on a read-only file system, with one folder it "
         "may write to."),
        ("How are updates done?",
         "When you decide. Make a backup, install the new version, start it. The data is brought up to date by itself, "
         "and the backup takes you back."),
        ("How do we back it up?",
         "One command, also while it runs. A restore takes minutes. The backup holds your documents and the server's "
         "own key, so protect it like the server."),
        ("Is there automatic failover?",
         "No. One copy runs at a time. A restart takes seconds."),
        ("What happens when it is down?",
         "Nothing that needs an approval runs. Your AI gets an error instead, so it cannot act without one."),
        ("How much can it take?",
         "We tested it with 20,000 decisions on one server, and the slowest page took 1.4 seconds. An action inside a "
         "signed permission waits about 20 milliseconds plus the way to your server, and one server answered 64 of them a second."),
    ]),
    ("How it is built", [
        ("Can we look inside?",
         "Yes. The package is plain Python, so your team can read all of it before you install it. The recorder and "
         f"the program that checks the files are [open source]({GITHUB})."),
        ("How are releases protected?",
         "Open-source releases are built on GitHub from public code and published to PyPI with a signed statement of "
         f"where they were built. Each [release]({GITHUB}/releases) has checksums and a list of its components (SBOM). "
         "The EPI Approvals package comes from our own package server, over https, with a key of your own."),
        ("Which cryptography is used?",
         "Standard methods from a widely used library: SHA-256, Ed25519 for the files, and P-256 or RSA keys that "
         "phones and computers make for passkeys."),
        ("How do you test it?",
         "Automatic tests run on every change, also in real browsers. Before a release we walk through it the way a "
         "customer does, on Linux and on Windows. The open-source part is also scanned with CodeQL and for known "
         "weaknesses in the parts it uses."),
        ("Was there a penetration test?",
         "Not by an outside company yet. The licence does not stop you from testing your own copy."),
        ("How do we report a weakness?",
         "To security@epilabs.org. We confirm it within 5 business days and give a first assessment within 7 days. "
         f"Fixes are listed in the [changelog]({GITHUB}/blob/main/CHANGELOG.md). The last two we "
         "found ourselves and fixed on 24 December 2026: one in how approvals were checked, one in "
         "the viewer page."),
        ("SOC 2 or ISO 27001?",
         "Neither yet. Without EPI Cloud nothing of yours is on our systems, so most vendor questions become questions about your own "
         "server."),
    ]),
    ("People and works councils", [
        ("Does it measure our staff?",
         "Yes. Admins see for each person how long they took, which documents they opened and which planted mistakes "
         "they caught. Tell people before you start. In some countries the works council has to agree first, in "
         "Germany under § 87 (1) no. 6 BetrVG."),
    ]),
    ("Leaving, and if we are gone", [
        ("Can we take everything with us?",
         "Yes. Each decision is a file that anybody can check. There is a table of all decisions for a spreadsheet, "
         "and a backup of everything."),
        ("What happens when the licence ends?",
         "It goes on for 14 days. After that no new requests go through. All records stay readable and can be "
         "downloaded."),
        ("What if EPI Labs is gone?",
         "The licence is a file that works offline, so everything goes on until its end date. Your records stay "
         "checkable for ever: the program that checks them is open source."),
    ]),
]


def _html(answer: str) -> str:
    """An answer as HTML. Links into this site stay on this site."""
    text = build_blog._inline(answer)
    text = text.replace(f'href="{SITE}/', 'href="/')
    return re.sub(r'<a href="(https://[^"]+)">', r'<a href="\1" target="_blank" rel="noopener noreferrer">', text)


def _plain(answer: str) -> str:
    """An answer as text for a spreadsheet cell: "word (address)" in place of a link."""
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", answer).replace("`", "")


def _anchor(title: str) -> str:
    return "a-" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def answers_html() -> str:
    parts = []
    for title, rows in ANSWERS:
        name = _anchor(title)
        body = "\n".join(
            f"                <tr><td>{html.escape(question)}</td><td>{_html(answer)}</td></tr>" for question, answer in rows
        )
        parts.append(f'''          <h3 id="{name}" class="z-h3-card" style="margin-top:2.25rem">{html.escape(title)}</h3>
          <div class="z-table-wrap ap-stack ap-answers" style="margin-top:0.9rem;border:1px solid var(--border-grid)" tabindex="0" role="region" aria-labelledby="{name}">
            <table class="z-table">
              <thead><tr><th scope="col">Question</th><th scope="col">Answer</th></tr></thead>
              <tbody>
{body}
              </tbody>
            </table>
          </div>''')
    return "\n".join(parts)


def answers_csv() -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["Topic", "Question", "Answer"])
    for title, rows in ANSWERS:
        writer.writerows([title, question, _plain(answer)] for question, answer in rows)
    return "\ufeff" + out.getvalue()  # the mark makes Excel read it as UTF-8


def _between(page: str, start: str, end: str, content: str) -> str:
    before, rest = page.split(start, 1)
    return f"{before}{start}\n{content}\n          {end}{rest.split(end, 1)[1]}"


def questions(page: str) -> list[tuple[str, str]]:
    """The questions and answers people read on a page, as plain text."""
    def text(part: str) -> str:
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", part))).strip()

    body = page[page.index("<main"):page.index("</main>")]
    return [
        (text(question), text(answer))
        for question, answer in re.findall(r"<summary[^>]*>(.*?)</summary>(.*?)</details>", body, re.S)
    ]


def _faq(page: str) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": question, "acceptedAnswer": {"@type": "Answer", "text": answer}}
            for question, answer in questions(page)
        ],
    }
    script = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    tag = f'<script type="application/ld+json">{script}</script>'
    for old in re.finditer(r'<script type="application/ld\+json">.*?</script>', page, re.S):
        if '"FAQPage"' in old.group():
            return page[: old.start()] + tag + page[old.end() :]
    return page.replace("</head>", f"  {tag}\n</head>", 1)


def outputs() -> dict[Path, str]:
    guide = _html_guide(GUIDE.read_text(encoding="utf-8"))
    return {
        PAGE: _between(PAGE.read_text(encoding="utf-8"), START, END, answers_html()),
        CSV: answers_csv(),
        GUIDE_PAGE: _between(GUIDE_PAGE.read_text(encoding="utf-8"), GUIDE_START, GUIDE_END, guide),
        **{page: _faq(page.read_text(encoding="utf-8")) for page in FAQ_PAGES},
    }


def _html_guide(markdown: str) -> str:
    return build_blog.markdown_to_html(markdown).replace(f'href="{SITE}/', 'href="/')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only list what is out of date")
    args = ap.parse_args(argv)
    stale = []
    for path, text in outputs().items():
        data = text.encode("utf-8")
        # Git may give a file Windows line ends. That is no change.
        if path.is_file() and path.read_bytes().replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n"):
            continue
        stale.append(path.relative_to(ROOT).as_posix())
        if not args.check:
            path.write_bytes(data)
    print(("out of date: " if args.check else "wrote: ") + (", ".join(stale) or "nothing"))
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
