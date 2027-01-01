# Changelog

All notable changes to EPI Recorder are documented here.

## [Unreleased]

## [4.13.5] - 2027-01-01

Bug-fix release. **Update if anything but `epi verify` decides for you whether a file is intact, or if
you use the MCP server on your own computer.** Other commands, the GitHub Action, the chat connector and
`EPIContainer.verify_integrity()` accepted files whose steps were changed; and two records sealed at the
same moment could end up as one. The file format, the commands and the Python API are the same, and
`epi-enterprise` 1.5.7 works with it unchanged. What to expect from old files:
[docs/MIGRATION.md](docs/MIGRATION.md#upgrading-to-4135).

### Changed
- **The `.epi` viewer and the exported Decision Record have the 4.12.12 design again.** `epi view` and
  the page inside each sealed file are the Official Forensic Record viewer: white paper, Audit_Index
  sidebar, numbered sections and monospace type. Everything added since 4.13.0 is still shown in both:
  signed decisions and permissions (including the words on the buttons), company facts kept apart from
  the AI's words, `--witness-log` and pre-action approval checks.
- **The Decision Record looks like the page inside the file.** `epi export-summary` writes one white
  document with a black frame, black section labels and the same typeface and colours. The cream page
  and the black page are gone. Its title is the case, and the decision stands below it in large letters.
  A detail that is not in the file gets no line: "Approver: Not recorded" and "Analysis error: None" told
  the reader nothing. A record with thousands of steps shows the first and the last ones and says how many
  are in the file: 10,000 steps made a page of 1.8 MB, now it is 33 KB. The sample records on the website
  and their pictures show the new page, and the picture in the README is white again.

### Fixed
- **Every place that says a `.epi` file is intact now gives the same answer as `epi verify`.** Before, `epi ls`,
  the check after `epi run`, `epi review`, `epi share`, the push to Cloud, `epi policy init --from`,
  `epi refresh-viewer`, `epi release`, the chat connector, the challenge check and
  `EPIContainer.verify_integrity()` (which the paid add-on calls) accepted files whose steps were changed,
  swapped, missing, linked wrong, counted wrong or out of order. Some of them also passed `epi export-summary`,
  `epi analyze`, the GitHub Action and the website pages. `epi verify` itself accepted a file whose steps
  were all removed. All of them now refuse such a file.
- **The MCP server on your own computer no longer loses records that are sealed at the same moment.** Two
  chats or tool calls that sealed in the same second got the same file name, and the last one replaced the
  others, although each was reported as saved. Now each gets its own file (`-2`, `-3` and so on). A seal that
  fails leaves no empty file behind. The first seals on a new computer no longer fail when they come at
  the same moment.
- **The online MCP server no longer promises 24 hours in one of its answers.** `retention` now says what the
  links and the help pages already said: at most 24 hours, and less if the server restarts.
- **If a computer's clock is set back during a recording, the file is refused.** `epi verify` already did
  this; now every place does.
- **`epi view` and the Decision Record no longer call a broken file unaltered.** `epi verify` refused some
  files, while the page and the record said that nothing was changed: a step was changed, moved, added or left
  out by the person who sealed the file, or the number or the hash of the steps was wrong. They now make
  the same checks. `epi export-summary` refuses such a file, and a copy made with
  `--allow-invalid` shows nothing green about its signature. A damaged file gets a clear sentence, not a
  Python error.
- **Genuine chat records and imported logs pass again.** `epi verify` mixed two clocks: the time a server
  gave a message that arrived without one, and the time a caller wrote on the next message. It called the
  clock backwards. Chat records with such a message, imported logs whose events are out of order or only
  partly dated, and conversation exports (Claude and ChatGPT) sealed through the chat connector were
  refused; they pass now. The record says when the times do not run in order.
- **`epi review` no longer calls a good file with an unpinned signer "Tampered or invalid".** It now says
  "Signed, signer not pinned" as the other places do.
- **The Decision Record no longer says two things about one approval.** It could say "No signed approval
  attached" above a signed approval, call an answer signed although its signature does not hold, and say
  that a key was confirmed when nobody had confirmed it. A file with many decisions was named after one of
  them; now it counts them. Good answers of tools, such as "verified" and "settled", were red. The command
  under the record now passes on that file.
- **Every word on the page inside the file can be read.** On a phone, "NOT TRUSTED HERE" was cut off at the
  edge; now it goes on in the next line. The smallest text was 9 pixels in pale grey; now it is 11 pixels and
  dark enough. Section 2.1 no longer stands before section 2.0. The footer under a failed file no longer says
  "Verified by EPI".
- **Sealing in Claude Desktop works, and the file is in your folder.** The answer carried the whole file as
  text: over 650,000 characters for a chat of two messages, while Claude accepts about 150,000. And the
  file went to a temporary folder for 24 hours, not to the folder that you chose at install time. Now a
  server on your own computer saves every sealed file in that folder, keeps it there, and answers in about
  3,000 characters with the exact place. If you keep the suggested folder, the setting can arrive with an
  unfilled `${HOME}` in it; the server fills it in, so the files do not end up in a folder of that name. A
  file is found by its id also after Claude Desktop restarts and after you rename it. The chat no longer
  stays behind as plain text in the temporary folder. A program that needs the file as text can still ask
  for it with `include_bytes: true`. The self-test of every release now calls the tool as Claude does.
- **The online MCP server keeps an open chat connected when it restarts.** Every change to `main` restarts
  it, and free hosting puts it to sleep. A chat that was already connected then got "Session not found"
  until the person reconnected. The server no longer keeps sessions in memory, so the chat goes on.
- **The online MCP server says honestly how long it keeps a file:** at most 24 hours, and less if it
  restarts. It promised 24 hours, but a restart ends the links and removes the files. The answer in the
  chat, the pages and the guides now say: download it now.

### Security
- **The website sends its Content-Security-Policy again.** The policy tells a browser which scripts may run.
  Cloudflare takes at most 2,000 characters for one header and says nothing about a longer one. The policy had
  grown to 2,649, so `epilabs.org` sent none from 25 December 2026 on. 36 of its 42 entries were for data blocks
  that no browser runs; without them it has 705 characters and allows the same scripts. The build, the tests
  and the daily check of the live site now notice a policy that is too long or missing.

### Docs / CI

- **Guides that were out of date are corrected.** They said that the page inside a file shows a verdict of its
  own (it has given none since 4.12.11), that the MCP server does not look for secrets (it replaces card
  numbers and keys that it recognises), and that sealing with it never uses the network (it asks public
  time-stamp services, with a hash only).
- **The daily check now looks at the online MCP server too,** and shows how long the first answer took.
  Claude allows 10 seconds for each step of the sign-in.
- **A clear rule for new versions.** From 1 January 2027 there is at most one new version a month,
  and only security fixes in between. 4.13 gets security fixes until 31 December 2027, even after 4.14
  comes out. `SECURITY.md`, the patch policy and the security questionnaire now say the same; the last
  two still named 4.12.
- **The files for security reviewers no longer say that the Windows installer is
  Authenticode-signed.** It is not signed that way yet. The questionnaire (DEV-05) and
  the security overview now say what the installer has and what is missing.

## [4.13.4] - 2026-12-30

Companion release to `epi-enterprise` 1.5.6. Update if you verify approvals signed by EPI Approvals
1.5.6 or want proofs to show the exact words on the button a person pressed and keep company system
facts separate from the AI's words.

### Changed
- **A proof says what was on the button that a person pressed.** "Approved" next to "Decline Ana's
  loan?" can be read as: Ana gets the loan. When the software that asked gave both buttons a name,
  `epi verify`, the page inside the file, the one-page record and
  [epilabs.org/verify](https://epilabs.org/verify/) show it next to a yes or a no of their own:
  `approved ("Decline the loan")` or "No: Don't decline". If the person changed a value first, they
  show the change: "Yes, with changes: amount 480 → 320". The names are part of what was signed.
  Files without them read as before.
- **A proof keeps the AI's words apart from the company's.** "The customer paid 160 EUR" came from the
  shop, but stood among the reasons of the AI. When the software that asked marks such lines as `facts`,
  the page inside the file and the proof page show them as "The company's own system said". Older
  versions of EPI show them among the reasons, as before.
- Relaxed the `typer` dependency ceiling from `<0.30.0` to `<0.31.0` (#511).

## [4.13.3] - 2026-12-28

A small release that fixes bugs. Update if you use `--require-pre-action-approval`, or
`epi run` with OpenAI's `.stream()`.

### Fixed
- **`epi verify --require-pre-action-approval` fails when no approval is recorded.** It passed
  before, because it only checked approvals that were there. Affected: 4.10.0 to 4.13.2
  (tried: 4.10.0, 4.11.2, 4.12.0, 4.13.0, 4.13.2). Without the option nothing changes.
- **`client.chat.completions.stream()` works with `epi run` and `legacy_patching=True`.** It
  crashed on OpenAI's `Omit` values. `wrap_openai()` was not affected. Patching twice no longer
  records a call twice.
- **Asking a person for approval is no longer reported as going over a limit.** An approval over
  the limit is still found, whatever its reason says.
- EPI Cloud commands: the `--auto-push` choice of `epi cloud login` is kept across logins,
  `epi cloud storage` shows the right command, errors of `epi share` are readable, and
  links to the plans page work.

### Changed
- `epi approvers keygen` takes the name directly, reads a password with `--password-stdin`, and
  stops with a clear message when there is no terminal to ask in.

## [4.13.2] - 2026-12-26

A security release. `epi verify` now fails a signed file that has bytes nobody signed, and the exported record and viewer have the design of the website. Everyone who checks files from other people should update.

### Security

- **Bytes that belong to nothing signed no longer pass.** A page or a text could be put around the
  signed parts of a file: in front of a file that was sealed without a page, between two parts of the
  archive, in a folder entry, behind the end of a name, or as a note next to the reviews. `epi verify`
  and [epilabs.org/verify](https://epilabs.org/verify/) still called the file unchanged. Nothing signed
  could be changed that way: a changed step, decision or approval failed before, too. Now every byte of
  a file must belong to something signed, or to plain bookkeeping that agrees with it. **Affected:
  4.13.1 and older**, tried on eight versions from 3.0.0 on. No file that EPI itself wrote changes its
  result: tried with all 516 different `.epi` files in this project's history and with files made by
  seven older versions. What is still not covered: `docs/KNOWN_LIMITATIONS.md`, "Bytes that the signature does not cover".
- After the seal only these names may be added: `review.json`, `review_index.json`, `reviews/*.json`,
  `review_timestamps/*.json`, and the two files of a public log's receipt in `artifacts/scitt/`. Before,
  any name in these folders passed.
- The reasons of a failed check are only sentences we wrote. An unexpected error could name a folder of
  the computer that ran the check, also on a server that shows the reason to somebody else.
- `epi cloud storage set` looks at the host of the address to tell which provider it is, not at a piece
  of text anywhere in it.

### Changed

- **The exported record and the viewer have the design of the website.** `epi export-summary`
  writes one page a person outside the team can read: what was decided, who signed it and before
  or after the action, the reasons, what happened, and how to check it. `epi view` uses the same
  look and plain section names, and no longer shows a made-up loading message. Both still load
  nothing from the network, fit a phone, and print black on white.

### Added

- `epi export-summary --witness-log received.jsonl`: the page says "signed before the action" when
  your own witness log confirms it.
- `epi verify --witness-log` understands files with people's decisions. An approvals server makes
  such a file when somebody asks for it, so the witness never heard of the file, only of every
  decision when it happened. The check now compares each of them: the question, the answer, the
  values it ran with and the order. It says "heard of all 58 decisions when they happened", names
  the ones it never heard of, and fails a file that says something else than the witness heard.

### Fixed

- `epi verify` could show "Witness: WITNESSED" next to a file that was changed after sealing. It now
  says that the witness is not counted, because the seal is broken. The result was FAIL before, too.
- A report that was sent to the witness twice, because the network dropped, was read as an approval
  used twice.
- The viewer said "GAPS (1)" when a person had answered an approval request after the file was
  sealed, on files that `epi verify` passes. It now says OK, and names a request that still waits
  for a person as waiting.
- The insurance samples on the website were sealed with a rule from another example and carried a
  computer name. They are sealed again from an empty folder. New demo keys: see
  `website/assets/demo/demo-keys.txt`.

## [4.13.1] - 2026-12-25

A security release. `epi verify` now fails a signed file that got a field or a viewer page that nobody signed. It also revokes an old EPI Labs key. Everyone who checks files from other people should update.


### Security

- The key "EPI Labs Official" (`b9c61599…43c364`) is revoked. It is out of `did:web:epilabs.org`
  and on the revoked list of the public registry. No record in this repository was signed with it.
  If you ever trusted it: `epi keys revoke`, and `epi keys registry sync` for a saved copy of the
  registry. The old verify portal signs nothing with a revoked key.
- **A file or a field that nobody signed no longer passes inside a signed file.** The signature
  never covered them, but `epi verify` and [epilabs.org/verify](https://epilabs.org/verify/) did
  not say so. Now these fail as changed after sealing: a `viewer.html` or `VERIFY.txt` added to a
  file from 4.2.0 or later that does not list it; `case_id`, `record_kind`, `runtime_components`
  or `seal_chains` written at the top level of `manifest.json` with a value the signed files do not
  hold; and an unknown field inside `policy`. An unsigned `seal_chain` there is ignored, because
  `epi scitt register` with a second key used to leave one. It no longer does.
  The shared browser verifier also reports every other unlisted file. What was signed was never
  affected: a changed step, decision or approval failed before, too. No file that EPI itself wrote
  changes its result. **Affected: 4.0.2 to 4.13.0**, checked by running the attack against every one
  of these versions that is on PyPI.

### Added

- `epi verify --witness-log` also checks what the AI did alone. An action the witness first
  heard of after the signed permission had ended, or before it was signed, counts as an action
  nobody approved, and one the witness never heard of is named. Until now the list was only
  compared with decisions that people made. Two clocks may differ by five minutes.
- A sample payment that an AI made alone, inside limits a person signed:
  [epilabs.org/verify/?demo=permission](https://epilabs.org/verify/?demo=permission), and
  [a script that tries to cheat with it](https://epilabs.org/assets/demo/break_it.py).

### Changed

- Messages about paid features name the plans that exist: EPI Approvals and Enterprise.

## [4.13.0] - 2026-12-24

4.13 checks approvals that were signed on a phone or laptop, and what an AI did alone under a signed permission. Asking people for their approval is now a product of its own, [EPI Approvals](https://epilabs.org/approvals). Recording and checking stay free, and files sealed by earlier versions verify as with 4.12.13.

### Added

- **`epi verify` checks approvals signed on a phone or laptop** with Face ID, a
  fingerprint or a PIN (passkeys, both kinds of key that phones and Windows
  laptops make). Checking is free, offline, and needs no account. It confirms:
  - who said yes, no, or yes with changes, and that they saw exactly this request;
  - that what ran is what was approved, including the person's changes;
  - that enough people approved, if the request needed more than one;
  - that the company's own review rules were met: documents opened, minimum
    time, a reason given. The times count only if the approvals server signed them;
  - whether a planted test was caught or missed.
- **`epi verify` checks what the AI did alone.** A company can sign a permission: this
  software may do this one kind of action without asking, inside written limits, until
  a date. The check compares every such action with the signed limits. A covered one is
  shown as `DONE BY THE AI ALONE (no person saw it)`, never as approved, and
  `--require-pre-action-approval` fails on it. An action outside the limits counts as
  an action nobody approved. If you have not confirmed the person who signed the
  permission yet, it says exactly that. The website and the viewer show the same. See
  [When nobody has to look at each one](docs/HUMAN-APPROVAL.md#when-nobody-has-to-look-at-each-one).
- `epi verify --release` and `epi release history` count an approval of a version
  that was signed on a phone or laptop.
- `epi approvers add` accepts an approver's card, or a company's signed list of
  approvers, against one fingerprint you compare with them.
- The viewer opens a file of signed decisions as decisions: the question, the
  answer, who gave it, what they opened and what ran. It used to show "PENDING"
  and an unsigned sign-off form. The verify page on epilabs.org checks the same
  signatures and rules in your browser.
- The short output of `epi verify` has a line about approvals.
- A sample decision that was signed this way is on the site:
  [epilabs.org/verify/?demo=approval](https://epilabs.org/verify/?demo=approval).

### Changed

- **Asking people and getting their signature is now a product of its own,
  [EPI Approvals](https://epilabs.org/approvals), in the licensed `epi-enterprise`
  package 1.4.** Recording and checking stay free. These need it from now on:

  | Moved to EPI Approvals | Still free |
  |---|---|
  | `epi approval export`, `sign`, `import` | `epi verify`, which checks every approval |
  | `ApprovalGate` | `TrustInterceptor` and the policy engine: rules that allow or block |
  | `epi release approve` | `epi release create`, `epi release history` |
  | `epi review FILE approve` | `epi review FILE`, for faults the analysis found |
  | `epi oversight report` | `epi witness report`, `epi witness audit` |

  A moved command says what it needs and how to go on; nothing fails with a
  parse error. Files with approvals from any earlier version check as before,
  and pinned approvers stay pinned. Versions up to 4.12 keep these commands
  under Apache-2.0. See
  [Upgrading to 4.13](docs/MIGRATION.md#upgrading-to-413).
- The older gate inside `TrustInterceptor` that only waited in memory
  (`ApprovalTicket`, `ApprovalRequiredError`) is gone. Nobody signed anything
  there. A rule that needs a person now stops the action until `ApprovalGate`
  has a signature for it.

### Security

- **Text inside a file can no longer change the viewer page.** `epi view` puts the
  risk level, a severity, the goal and the notes of a file into the page. They were
  not cleaned everywhere, so a file made for that purpose could run its own script
  there: change what the page says about the file, read what you type into it, or lead
  you to another website. It could not read your other files. `epi verify` in the
  terminal was never affected. Now every field is cleaned, and the browser refuses any
  script on the page that is not EPI's own. We found this ourselves while preparing this
  release and know of no use of it. Every version before 4.13.0 may have it, so upgrade. A file
  sealed earlier keeps its old viewer inside: open files from other people with
  `epi view`, not with a double click.
- **The commands EPI prints for you to paste contain only plain names.** The command
  that pins an approver repeats a name and a key from the file. A name that is not
  plainly a name is now left for you to fill in, so a file cannot add a second command.

### Fixed

- The verify page's "Flip 1 Byte" button now always changes the recorded steps.
  For a file without the built-in viewer it changed a byte that no program reads,
  so the page said "rejected" next to "this file hasn't been changed".
- A changed file no longer gets credit for its seal or its approvals. The website
  and the viewer said "Signature VALID" next to "Integrity FAIL" when only the
  recorded steps were changed, and `epi verify` still said who signed the
  approval. Such a file was always rejected; only these lines were wrong.
- `epi approvers add` says when there is no file with that name. It asked for
  `--name` instead.
- `examples/witness_pilot` and `examples/pilot_kit` run to the end again. The
  second one now needs EPI Approvals for the approver's step and says so.
- The viewer's timeline can be read on a phone. Each line was one letter wide.

## [4.12.13] - 2026-12-24

4.12.13 is a security release. If you use approvals or signed release records, upgrade: versions 4.10.0 to 4.12.12 could show an approval that was not one. (Corrected on 24 December 2026: this first said 4.12.8 to 4.12.12.) Everything else works as before, and files sealed by earlier versions still verify.

### Security

- **An approval now counts only for the person who signed it.** The check looked
  up the key an approval *named*, not the key that *signed* it. Anyone who knew
  an approver's public key could sign with their own key and have the approval
  accepted as that approver's, at the gate and in `epi verify`. The two keys
  must now be the same.
- **An approval now counts only for the action the person saw.** `epi verify`
  compared an approval with the digest written in the request and did not
  recompute it. Whoever sealed the record could change the amount afterwards
  and keep the approval. The request is now recomputed, and a changed one is
  reported as `APPROVAL IS NOT FOR THIS ACTION`.
- Two requests can no longer share one approval by using the same request id.
- **A record can no longer hide a missing approval.** A value the check could not
  read, such as a very large number, stopped the whole approval check. The file
  then looked like one without approvals, even with `--require-pre-action-approval`.
  It is now reported as a problem, and the flag fails.
- An action counts as approved only if the record says which values it ran with.
  An answer or an action whose request is missing is reported too.
- A "no" copied from another request is reported as not proven.
- **An approval of a version now counts only for that version.** For signed
  release records, `epi verify` and `epi release history` checked the approver's
  signature against a hash stored in the file, not against the approval's own
  text. Whoever held the file could copy an approval to another version, or turn
  a signed "no" into a "yes". The text is now hashed again.
- The independent time of a version approval counts only when its RFC 3161 token
  checks out. The time written beside the token was believed before, so an
  approval could be back-dated.
- A later "no" from the same approver now takes back their approval of a version.
- Files with approvals sealed by earlier versions verify as before unless one
  of these applies to them.

### Fixed

- **A "no" that was respected is no longer reported as a fault.** When a person
  said no, or nobody answered, and nothing ran, `epi verify` reported
  `DENIED BUT EXECUTED` or `ACTION WITHOUT APPROVAL`. It now reports
  `BLOCKED BEFORE ACTION`.
- `epi verify` shows an approver under the name you pinned, not the name typed
  in the record. For an approved action it also says when the two differ.

## [4.12.12] - 2026-12-23

4.12.12 is a patch release. UUIDs are no longer partly hidden as credit card numbers. Files sealed by earlier versions still verify.

### Fixed

- **UUIDs are no longer redacted as card or Aadhaar numbers.** A UUID whose
  groups happen to be all digits, such as
  `00000000-0000-4000-8000-000000000001`, was partly replaced, which broke any
  digest computed over the identifier. About 1 in 660 random UUIDs were
  affected. Card numbers beside a UUID are still redacted, and so is a UUID in
  a field named like `api_key` or `card_number`.

### Docs / CI

- The docs index, Cloud page and spec index named old versions (4.12.5 and
  4.12.8). They now carry the header that `scripts/bump_doc_versions.py`
  keeps current.
- The README shows what Startup costs and includes, and how to keep an exact
  payment amount.

## [4.12.11] - 2026-12-23

4.12.11 is a patch release. Payment amounts with 15 or 16 digits are no longer hidden as credit card numbers, and `epi keys trust --fingerprint` now refuses a key that does not match for every kind of key. Files sealed by earlier versions still verify.

### Changed

- **One nav on every page of epilabs.org.**
  - Every page now carries the same header from `website/_nav.html`:
    Platform · Architecture (dropdown) · Use cases · Verify · Trust model ·
    For reviewers · Blog · Pricing · GitHub · Sign In.
  - Before, the site had seven different link sets.
  - `scripts/apply_nav.py` copies the header in and marks the current page
    (`aria-current="page"`, desktop and mobile); `tests/test_site_nav.py`
    fails if a page drifts.
  - The full bar shows from 1200px wide; narrower screens use the Menu
    button.
  - The dropdown hints are in plain words.

### Fixed

- **Amounts are no longer hidden as card numbers.**
  - Any 15- or 16-digit number written as text was redacted as a credit card,
    including payment amounts in atomic units such as `5000000000000000`.
  - A bare 15/16-digit number is now redacted only when it passes the Luhn
    check that real card numbers pass. Numbers grouped with spaces or dashes
    are still always redacted.
  - Fields named like `card_number` or `cc_number` keep a 15/16-digit value
    redacted even when the check fails, and now also when it is an integer.
  - Trade-off: a mistyped card number written without separators is no longer
    redacted in free text, because it fails the check.
  - Amounts already redacted in existing files cannot be recovered.
  - About 1 in 10 arbitrary 15/16-digit numbers pass the check by chance. To
    keep an amount exactly, record it as fixed-width hex or list its field in
    `redaction.allowlist_fields`.

- **Daily production smoke run failed on /reviewers.**
  - The check looked for "4.9.0", but #442 raised the page's minimum version,
    so every run since 2026-12-18 failed although the site was fine.
  - It now checks the "Needs epi-recorder" line, not a version number.
  - `tests/test_production_smoke_anchors.py` looks for each smoke phrase in
    the page source under `website/`, so a PR that removes one fails at once.
    It also refuses a bare version number as a phrase.

- **Site audit fixes (epilabs.org).**
  - `/epi-viewer/` returned 404; it now redirects to `/verify/`, and
    `/epi-viewer/app.js` is still served.
  - Every internal link points at its final URL: 256 links used to take a
    308 hop, for example `/decision-record` to `/decision-record/` and blog
    `.html` URLs to the clean ones. The sitemap and the blog's canonical and
    `og:url` now name the clean blog URLs too.
  - Every page in the sitemap has Open Graph and Twitter card tags.
  - Accessibility:
    - Plain links in running text are underlined, so they don't rely on
      colour alone.
    - Code blocks can be scrolled from the keyboard.
    - Headings no longer skip from h1 to h3 on `/use-cases`,
      `/how-it-works`, `/trust`, `/cases/` and the trust pages; they look
      the same.
    - The plans comparison table's corner cell has a label.
    - axe reports no serious or critical issues on any page.
  - The homepage hero image is WebP (92 KB, was a 713 KB PNG) with its size
    set.
  - The 404 page uses the site's own styles, with links to Verify and Docs.
  - Demo `.pub` keys are served as `text/plain`, not
    `application/x-mspublisher`.
  - Trust pages (`/t/*`) send one `Referrer-Policy: no-referrer` header
    instead of two conflicting ones.
- A refused `.epi` pin in `epi keys trust` now starts with "Not pinned", like
  every other source.
- **`epi keys trust --fingerprint` is checked for every kind of key.**
  It was only compared when pinning from an `.epi` file. Pinning a key file
  (hex or PEM `.pub`, base64 export, `did.json`) or a managed key name with
  `--fingerprint <anything>` pinned the key anyway, and `--from-did` ignored
  the option. Now a key whose fingerprint does not match is refused, exit 1,
  and nothing is pinned (an existing pin is left as it was). With
  `--from-did`, the fingerprint picks the matching key when the DID lists
  several. `--from-cloud` now matches on the fingerprint computed from each
  listed key rather than the fingerprint the registry claims for it, so a
  registry that lists the sender's fingerprint next to another key no longer
  gets that key pinned. Pinning a key file without `--fingerprint` still
  works and prints the fingerprint to read back. `KeyManager.trust_key` takes
  `expected_fingerprint` and raises `FingerprintMismatchError` (a
  `ValueError`) before writing.
- **The legacy verify portal's Render deploy works again.** `render.yaml`
  still built the `epi-verify` service with `pip install -e ".[gateway]"`
  after that extra was removed (the gateway moved out of this package), so
  pip silently installed no FastAPI and the start command crashed. A `portal`
  extra now carries the verify portal's dependencies (FastAPI, uvicorn,
  python-multipart, with the same OpenTelemetry bound as `dev`/`test`), and
  `render.yaml`, the portal Dockerfile/README and `docs/DEPLOYMENT.md` use
  it. A test keeps render.yaml extras in step with `pyproject.toml`.

## [4.12.10] - 2026-12-17

4.12.10 is a patch release. It removes a false 'No trusted timestamp' warning that the MCP server showed on every seal (the sealed files were always timestamped), and gives local MCP users a clear message for a deleted or unknown record id. Nothing else changes.

### Added

- **`examples/record_external_api_call.py`: the minimal "record an external
  API call and its outcome" example.** It records the request, the result as
  `status: success` or `status: error`, and the agent's decision with its
  rationale, then seals `epi-recordings/api-call.epi`; after
  `epi keys trust default` it passes `epi verify --policy strict`. A test runs
  it against a local HTTP server for both the 200 and the 404 path.

### Fixed

- **The false 'No trusted timestamp' warning is gone.** Every MCP seal
  warned that the public time-stamp service did not answer in time, even
  though the sealed files carried valid FreeTSA and DigiCert tokens and
  `epi verify` reported the timestamps verified. The check passed the
  file path as a plain string to a reader that requires a `Path`, crashed,
  and misreported the crash as a service failure. The reader now accepts
  plain-text paths, and the check only warns when no token was actually
  recorded. Regression tests seal through the MCP code path and assert the
  warning matches the file when a token is present, when the service is
  unreachable, and when notarization is off.
- **`epi_verify`/`epi_export_summary` name the problem for local callers.**
  For an unknown or deleted artifact id (or a missing path) over stdio,
  these tools returned only the generic SDK error with no detail. They now
  return the specific messages (`That sealed file is no longer on the
  server.` / `No .epi file at ….`), matching what the delete tool already
  said and what network callers already received.

### Docs / CI

- **The MCP bundle job no longer races PyPI’s cache.** Its wait for the
  recorder upload polled the per-version JSON endpoint and then trusted a
  single final check, which answered a stale 404 seconds after the upload
  landed — failing the 4.12.9 bundle build (recovered by re-running the
  failed jobs). The wait now polls the Simple index first and retries the
  JSON check, so a lagging cache cannot fail a release.

## [4.12.9] - 2026-12-16

4.12.9 ships the QA fixes merged after the 4.12.8 tag (#431–#440), the doc
pass (#442) and #443–#451, plus the post-review fixes (#452). Security first: archives with
duplicate or colliding members are rejected outright, MCP `output_path` is
confined to a fixed/user-chosen folder with ownership enforced for every
subject, and redaction now covers hyphenated and field-named secrets with
bounded whole-value scanning (including past 1 MiB). Behaviour changes:
`epi verify` is offline by default (use `--online` to opt back in),
`--capture-scope`/`EPI_CAPTURE_SCOPE`/`--epi-capture-scope` make a strict
PASS reachable from the CLI, pytest, the environment and the demo, and the
demo itself now records its approval before the action.

### Fixed

- **Three leftover review nits.** (1) The library-mode empty-`$EPI_HOME/keys`
  notice now points at the caller’s code (first frame outside
  `epi_core`/`epi_recorder`/`epi_cli`) instead of inside
  `epi_recorder/api.py` when reached via `record()`. (2) The short
  summary’s `Approval:` line now reads `SIGNED, APPROVER NOT PINNED — pin
  with: epi approvers add` when the only reason a request is unmet is an
  approver key this machine hasn’t pinned, instead of a misleading
  `INCOMPLETE — 0 of N`. (3) An unsigned file’s next step under the
  standard policy now says “without a signature anyone could have
  produced it” (the strict wording is unchanged under strict). A
  follow-up doc audit (every `epi …` command/flag in the docs, every
  relative link, every Python block) found no broken links and one
  non-compiling RFC signature block, fixed; `epi annex`/`connect`/
  `gateway`/`integrate` remain enterprise-package stubs by design.
- **Two small text fixes:** `epi cloud push --help` no longer prints a
  literal `Push ~N%% of runs` (the skipped-by-sample message had the
  same doubled percent), and the website README’s link to
  `docs/WEBSITE.md` is now an absolute GitHub URL so it works from every
  generated mirror (`verify_portal/static/`, `epi-official/`, `site/`)
  instead of resolving to a nonexistent `../docs/` in the copies.
- **The capture manifest lists canonical surfaces, not Python class
  names.** `get_instrumented_surfaces()` turned every name in
  `epi_recorder.integrations.__all__` into `integration.<name>`, so new
  seals (and `epi verify -v`) listed `integration.EPICheckpointSaver`,
  `integration.AGTInputError`, `integration.record_langgraph`, etc. Each
  integration export now maps to its canonical surface
  (`integration.langgraph`, `integration.openai_agents`,
  `integration.litellm`, `integration.langchain`,
  `integration.opentelemetry`, `integration.guardrails`), de-duplicated;
  AGT bundle utilities have no capture surface and emit none. Old files
  keep their sealed lists; only new seals change.
- **`atool_call()`/`atool_result()` now mint operation identity like their
  sync twins.** The sync `tool_call()`/`tool_result()` fall back to
  `__epi_auto_tool__:<tool>` when no id is given, so manual pairs pair by
  identity; the async versions skipped correlation entirely without an
  id, so an async agent recorded the documented way could never reach a
  strict PASS. They now apply the same fallback. (Audited every other
  `a*` method against its sync twin: approvals already matched; the
  remaining pairs are single steps with no pairing identity in either
  version, and session-level helpers have no async variants.)
- **A strict PASS is now reachable from the CLI, pytest and the demo, not
  just the SDK.** `epi run` and `epi record` accept repeatable
  `--capture-scope <surface>`, the pytest plugin accepts
  `--epi-capture-scope <surface>`, and `record()` reads
  `EPI_CAPTURE_SCOPE` (comma-separated) when no argument is given —
  explicit values win, and unknown surfaces are rejected with the valid
  names listed, exactly as in the SDK. The demo now records its
  tool/LLM/approval pairs with operation identity and declares
  `agent framework`, so after `epi keys trust default` it passes
  `--policy strict` (exit 0); the pilot kit and starter kits do the
  same. Identity steps also no longer false-positive the analyzer’s
  CONTEXT_DROP heuristic: `correlation.operation_id`/`group_id` are
  pairing metadata, now exempt from entity extraction.
- **`epi keys trust` accepts the whole output of `epi keys export`, and
  `epi keys export --out` writes the key file.** Saving
  `epi keys export > vendor.pub` and pinning it used to fail with a raw
  cryptography error (`Unable to load PEM file … MalformedFraming`); the
  loader now finds the single base64 line that decodes to 32 bytes in
  the full output (ambiguity is refused, never guessed) and pins it,
  still printing the fingerprint. Unparseable files now get a plain
  message listing the accepted forms (PEM `.pub`, `did.json`, a file
  with the base64 key line, hex `.pub`, signed `.epi`) with no library
  error text. `epi keys export --out <path>` is no longer silently
  ignored: it writes the PEM public key (mode 0644).
- **`epi verify`’s summary guidance now matches the actual trust state.**
  The short summary’s next step no longer says “pin the sender’s key
  (`epi keys trust <file.epi>`)” for an untrusted signer — it says to
  confirm the sender’s current key out of band and pin a rotated key
  obtained from them directly; on your own machine (`LOCAL`) it uses the
  reason’s own `epi keys trust <your-key>` command. The full report’s
  one-sentence summary is derived from the actual WARN cause (name-based
  completeness, undeclared/unmet capture scope, pending approval, or
  identity) instead of always blaming the signer. An unsigned file under
  `--policy strict` now reads “Unsigned — strict requires a signature
  from a key you pinned” (decision stays FAIL). A signer pinned via
  `did.json` shows its pin name instead of the key-id hex. The short
  summary also shows `Witness:`/`Approval:` lines whenever those checks
  were requested or the file carries approvals, and the `Result:` line
  wraps instead of being truncated with `…` on narrow terminals.
- **Two state files now honour `EPI_HOME` like everything else.** The
  witness outbox (`epi_core/webhook.py`) resolved to
  `~/.epi/witness_outbox.jsonl` with only a raw, unexpanded `EPI_HOME`
  string honoured, and the file-association flag
  (`epi_core/platform/associate.py`) was frozen under `~/.epi` at import
  time. Both now resolve through `epi_core/paths.py`
  (`witness_outbox_path()` / `state_file(".filetype_registered")`, the
  latter resolved live so an `EPI_HOME` set after import counts). A
  package-wide grep for `Path.home()` was audited in the PR: the
  remaining hits are the resolver itself, the legacy-home notice/cleanup
  paths, OS launcher/MIME/`~/Library` integration targets, the AWS
  credentials lookup, and temp-workspace candidates — all deliberate.
- **The empty-`$EPI_HOME/keys` notice no longer prints as a raw Python
  warning.** With `EPI_HOME` set, an empty `$EPI_HOME/keys` and keys in
  `~/.epi/keys`, every CLI command printed
  `…/epi_core/keys.py:325: UserWarning: EPI_HOME is set …` — a source path
  and line as customer noise. The notice now prints once per process as
  one clean line on stderr during CLI use (same wording and copy command);
  library callers still get `warnings.warn`, now under the dedicated
  `EpiHomeKeyNotice` category pointed at their own code.

- **The MCP desktop bundle’s sealed-file folder is now yours to choose, and
  the default no longer depends on where the client starts the server.**
  The `.mcpb` bundle ran via `uv run --directory ${__dirname}` with no
  environment, and the server confined operator `output_path` values to
  its start-up working directory — the extension’s own folder in Claude
  Desktop (so `~/Documents/claim.epi` was refused with no setting to
  change), or `/` for pip/uvx users launched there (no confinement at
  all). The bundle now declares a `Folder for sealed files` user setting
  (default `~/Documents/EPI`) passed as `EPI_MCP_OUTPUT_DIR`, and the
  server’s default root when that is unset is `$EPI_HOME/output` if
  `EPI_HOME` is set, else the fixed `~/Documents/EPI` (created on first
  use) — never the start-up working directory. Escape errors name the
  folder in use and `EPI_MCP_OUTPUT_DIR`.
- **The documented strict path for manual runs is now proven by tests, and
  the exit-code docs match it.** `tests/test_strict_manual_runs.py` pins
  all three documented outcomes against the real CLI: bare `log_step`
  pairs never pass `--policy strict` (exit 2, name-based completeness —
  even with `capture_scope=["agent framework"]` declared and the sealer
  pinned); `agent.tool_call()`/`agent.tool_result()` +
  `capture_scope=["agent framework"]` + a pinned sealer passes strict
  (exit 0, PASS); an invented surface (`agent.my-agent`) is declaration
  unmet (exit 2). No code change was needed — the behaviour was already
  as documented in substance. `docs/KNOWN_LIMITATIONS.md` states the
  manual-run rule with the test reference, and `docs/POLICY.md` gained a
  “Capture Scope and Strict Records” section stating the proved path.
- **`tests/test_api_integration.py` is a real test file now, and no longer
  races itself.** It was a script with module-level recordings into fixed
  file names in the working directory: pytest collected it anyway, so
  under `pytest -n auto` every xdist worker sealed the same files at
  import time (collection errors, `epi-recordings/` litter at the repo
  root). It is now four `tmp_path` tests asserting file creation,
  `epi verify` integrity and the expected step kinds; the manual script
  moved to `scripts/api_integration_smoke.py` behind a `__main__` guard.
  The other module-level generator (`tests/_gen_test_vector.py`) is
  guarded the same way.

- **`epi demo --with-approval` now records the approval before the action.**
  The demo recorded the refund decision, sealed, and only then signed a
  case-level review — so no approval-before-action rule could ever be
  satisfied by the demo, and docs said so. Now the demo records the
  manager's approval request and response (reviewer `refund-manager`, the
  pinned demo approver) before the `approve_refund` decision, under the
  fixed `approval_id` `demo-refund-ORD-9001`, ships an `approval_guard`
  rule for that action (grading `passed` with the flag), and signs a
  per-request approval for that same id after sealing, which
  `verify_human_approvals` matches to the sealed request by `approval_id`.
  The viewer again shows the named signer (`APPROVED by refund-manager`).
  Without `--with-approval` the demo is unchanged: no approval steps, no
  demo rulebook (#437).

- **Documentation corrections (QA-017):** the duplicate-JSON-key limitation
  is recorded as fixed in 4.12.0 (it shipped then, not “unreleased”); the
  release rule now states the real strict exit codes (WARN exits 2, FAIL
  exits 1); and the README quickstart says its `s.log()` shape cannot pass
  `--policy strict` and points to the strict-ready path.
- **MCP: only the caller who sealed a file can delete it — operator included.**
  The local-operator subject could delete any caller's sealed file;
  ownership is now checked for every subject (the operator's own files
  remain deletable by the operator, and files it wrote via its own
  `output_path` stay operator-only). Refusals still read exactly like a
  miss. An authenticated subject literally named `operator` is remapped so
  it cannot gain local-operator privileges.
- **MCP: operator `output_path` is confined to the server's output
  directory** (`EPI_MCP_OUTPUT_DIR`, default the server's working
  directory). Traversal, absolute escapes, non-`.epi` names and symlinked
  components are refused; network callers' `output_path` stays ignored.
- **MCP: tool errors are specific again.** Caller mistakes (bad values,
  missing/sealed-elsewhere ids, quota, size) return isError results with
  the actionable message instead of a generic “Error executing tool …”;
  unexpected faults stay generic internal errors with details logged
  server-side only, and server paths are scrubbed from messages to
  network callers. Note: the MCP package (`mcp_package/`) and its bundle
  need a release with the recorder for these server fixes to ship.

- **`EPI_HOME` now isolates all EPI state, with no fallback to `~/.epi`.**
  With `EPI_HOME` set, `epi keys generate` writes to `$EPI_HOME/keys`
  (previously it failed with “already exists” whenever `~/.epi/keys`
  existed, or silently used the home keystore), `epi keys trust` pins into
  `$EPI_HOME/trusted_keys`, and the viewer cache, seal ledger, telemetry,
  cloud config and redaction secret all resolve through the one
  `epi_core.paths` module instead of ad-hoc `~/.epi` lookups.
  `epi keys remove-data` now only ever touches the resolved state dir.
  If `$EPI_HOME/keys` is empty while `~/.epi/keys` has keys, a one-time
  notice says so instead of switching keystores. Behaviour change: anyone
  who set `EPI_HOME` and relied on the old fallback now gets a fresh,
  empty keystore under `EPI_HOME` (copy keys over, or set
  `EPI_KEYS_DIR` explicitly).

- **Hyphenated API keys (`sk-live-…`, `sk-test-…`) are now redacted.** The
  default patterns only allowed an alphanumeric suffix after `sk-`. Values
  under secret-named fields (`password`, `api_key`, `access_token`,
  `authorization`, …) are now redacted by field name whatever their shape,
  while look-alike fields (`max_tokens`, `token_count`,
  `password_policy`) stay intact. The manifest metadata you write yourself
  (`goal`, `notes`, `tags`, `metrics`) is redacted before signing, like
  captured steps. A secret in free text with no known prefix still needs
  `redact_secrets=[...]`.
- **A catastrophic user regex can no longer hang sealing.** Policy
  prohibition patterns run with a 1-second timeout on at most the first
  1 MiB of each value; custom redaction patterns scan the whole value in
  overlapping 1 MiB windows, each with its own timeout (adding the `regex`
  dependency). A policy pattern that times out is reported
  `not_checked` with the reason, never passed, and stops after 3 timeouts;
  a redaction pattern that times out redacts the whole value. Sealing
  always completes. `epi policy lint` also times patterns on a short
  adversarial input and warns when one is slow.
- **A `.epi` with two ZIP entries of the same name now fails verification.**
  Python's `zipfile` and some other readers return the last entry with a
  given name while others return the first, so a forged duplicate
  `steps.jsonl` could show one timeline in one tool and pass `epi verify`
  in another. Duplicate names (including ones that only collide after
  path/case/Unicode normalisation), absolute or traversing member paths,
  archive comments, extra fields, and bytes before or after the ZIP are
  now rejected on every read path. Member order (with `mimetype` first)
  remains accepted, as contents are what the seal covers. All shipped
  samples still verify.
- **`epi analyze` refuses a tampered file instead of analysing it.** It
  now runs the integrity/chain check first and exits 1 with a plain
  warning; `--allow-tampered` analyses anyway for forensics (warning top
  and bottom, still exit 1). New `--fail-on-fault` exits 2 when faults
  are found (for CI) and `--json` prints an object including
  `integrity_ok`. Default fault behaviour (exit 0) is unchanged.
- **`summary.integrity` no longer says FAILED for intact files with
  record gaps.** It now reflects only the sealed bytes (integrity,
  sequence, chain); completeness is reported separately as
  `summary.completeness` (`COMPLETE`/`GAPS`) with
  `summary.completeness_issues`. Decisions are unchanged.

- **The docs now match what `epi verify` does.** A doc audit against 4.12.8
  found exit codes stated wrongly in ten places (under `--policy strict`
  WARN exits 2, not 0); `docs/VERIFICATION_CONTRACT.md` gains "What a
  strict PASS needs" (a pinned key, operation identity and a declared
  `capture_scope`), linked from the auditor, onboarding, user, pilot and
  integration guides; samples describe the default five-line output and
  mark the full report as `-v`; the spec lists the signed sidecar members
  and the manifest counters; about 30 commands and flags missing from
  `docs/CLI.md` are listed; stale version headers, test paths and links are
  corrected. `scripts/bump_doc_versions.py` now also catches the mid-line
  "Product version X" header form it used to miss.

### Changed

- **`epi verify` is offline by default.** It no longer contacts the
  network: DID:WEB resolution and the public trust-registry fetch happen
  only with the new `--online` flag (or `EPI_VERIFY_ONLINE=1`);
  `--offline` remains accepted and is now the default. Strict policy
  never goes online, even with `--online`. A DID that could have been
  resolved says so (`not resolved offline … Re-run with --online`).
  For registry listings/revocations without going online at verify time,
  `epi keys registry sync` downloads the registry once into a local copy
  that offline verify honours, showing its sync date. Verdicts change
  only where they previously depended on a live fetch: an identity that
  was KNOWN only via DID:WEB or listed remotely now reports UNKNOWN
  (WARN under standard) until you opt in or pin the key.

## [4.12.8] - 2026-12-14

### Security

- **`epi verify` no longer trusts (or contacts) a SCITT service chosen by the
  file.** Verification fetched the transparency service's key from the URL in
  the file's own manifest and cached it, so anyone could mint a receipt with
  their own key and get "Transparency: VERIFIED (SCITT)" plus a LOW→MEDIUM
  trust upgrade on every recipient's machine — and merely verifying a file
  contacted a host its author chose. If you verified files carrying remote
  SCITT receipts, treat any VERIFIED/transparency-anchored result from an
  unpinned service as unproven. Now a receipt counts only against a service
  key you pinned locally (`epi scitt trust <url> --key <hex>`, or `--fetch`
  with fingerprint confirmation — the only remaining key fetch);
  unpinned services report NOT CHECKED (`transparency_ok: null`,
  `scitt_service_trusted: false`, no trust upgrade, no failure), pinned-but-
  wrong-key receipts FAIL the decision under `standard` and `strict` (exit 1,
  failure code `SCITT_RECEIPT_INVALID`; `--policy permissive` stays
  integrity-only), and verify — including `--policy strict` and
  `epi scitt verify` — makes no SCITT network call at all. Verify output
  escapes file-supplied text so a crafted file cannot inject fake report lines.
  Old files still
  verify exactly as before (integrity/signature unchanged); pin the service
  to check their receipts. The legacy fetched-key cache is ignored and
  `epi keys remove-data` now deletes it.
- **The viewer's Content-Security-Policy now takes effect when a `.epi` is
  opened directly.** The CSP added in 4.11.1 was in the file, but the viewer
  template started with a UTF-8 byte-order mark. In a sealed `.epi` that mark
  comes after the binary envelope comment, so browsers read it as page text,
  opened `<body>` early and ignored the CSP `<meta>` as out of place. Opening
  the file by double-click, the usual way, ran without the CSP; `epi view` and
  the `viewer.html` member were not affected. The mark is gone and the viewer
  build strips any that comes back. Checked in Chromium: a `fetch` from an
  opened `.epi` is now blocked by `connect-src 'none'`. Files sealed before
  this release keep the old bytes; reseal to get the fix.
- **Browser signing keys are no longer stored on disk** (#153). The viewer's
  browser crypto helper used to keep a generated Ed25519 signing seed as
  plain-text hex in `localStorage`, where in Chromium any other local HTML file
  could read it. The seed now lives only in page memory for that session, and
  a pasted PEM is used for one call and not kept. Opening a current viewer also
  deletes the seed an older viewer left under `epi.viewer.signingSeed.v1`.
- **The fallback viewer has a Content-Security-Policy too.** The page used when
  the viewer template is missing now carries a CSP and HTML-escapes the
  manifest it prints. `docs/FILE-SAFETY.md` and `docs/THREAT_MODEL.md` said the
  viewer had no CSP at all; they now describe what ships.

### Added

- **Rulebooks have a glossary (policy format 1.1).** Plain business words in
  rules resolve to the exact action and field names a run logs, with optional
  `subject` binding (the gated and satisfying steps must be about the same
  customer/record), `succeeds_when` success conditions, and a plain `say`
  sentence shown everywhere a rule is listed. Format 1.0 rulebooks load and
  behave exactly as before; an undefined spaced term in a 1.1 rulebook is a
  validation error.
- **`epi policy init --from RUN.epi` builds a rulebook from a real run.**
  It verifies the run, lists the actions and numeric fields actually seen,
  and offers four sentence templates (before/always, over-a-limit approval,
  never-show presets reused from the redactor, only-these-tools) with choices
  only from what was seen — no tool names to type. `--yes` takes the same
  choices as flags. It finishes by grading the drafted rulebook against the
  source run.
- **Rulebooks have an offline fingerprint.** `epi policy show --fingerprint`
  prints the SHA-256 of the canonical rulebook JSON, grouped in fours; the
  sealed fingerprint is shown by `epi analyze`, `epi review` and the viewer,
  and `epi verify --expect-policy <fingerprint>` fails when the sealed
  rulebook differs or is absent.
- **Policy rules can now be reported as not checked.** A rule whose action or
  field never appeared in a run is `not_checked` (with a plain-English reason
  and "did you mean" suggestions for the names that were seen), shown in amber
  in `epi analyze`, `epi review`, the viewer and export summaries, counted in
  `controls_not_checked`, and excluded from the pass rate. It is not a fault,
  but it is never a pass. `epi analyze --fail-on-not-checked` exits 1 when any
  rule is not checked, for CI.
- **`epi policy test` re-grades sealed runs against the current rulebook.**
  It verifies each file first (a file that fails verification is listed and
  skipped), prints per rule how many runs it applied in and failed in, warns
  about rules that apply in 0 runs, and never modifies the files. Exit 1 when
  any rule fails, or with `--strict` when a rule applies in 0 runs; `--json`
  gives machine output.
- **`epi policy lint` warns about more rulebook traps:** a threshold rule
  whose required action is an approval (an `approval_guard` is usually the
  right shape), two action names where one is a substring of the other, and
  regexes with nested quantifiers that can be very slow on long text.

### Changed

- **Dependency bounds widened (#418):** `cryptography>=41,<52` (allows 51) for
  the runtime dependency, and in the `dev`/`test` extras
  `opentelemetry-api`/`opentelemetry-sdk>=1.25,<1.47` (allows OpenTelemetry
  1.46) together with `fastapi>=0.167,<1` — 1.46's keyword-only logger
  arguments broke FastAPI telemetry before 0.167, so the floor and the bound
  move together.
- **Policy matching is now exact, so some rules that used to say "passed"
  will now say "not checked".** Action and field names must exactly match
  what your agent logs (case-insensitive, `-`/space/`_` equal); a plan or
  message mentioning a tool no longer counts as calling it, an approval
  *request* (or a rejection, or an approval for a different action) no longer
  counts as approval, a required step must have succeeded, and threshold
  breaches are judged on tool calls and decisions rather than lookup
  responses. A required step logged without a result — a call with no
  recorded response — now counts as not succeeded: record the result of the
  required step (for example with `tool_result`) as well as the call. To fix
  a rule that turns not checked: run `epi policy test` on a
  real run — it lists the action and field names actually seen — and rename
  the rule to match them.

### Fixed

- **A recording whose text contains U+2028, U+2029 or U+0085 now verifies.**
  JSON-lines readers split steps on those characters as well as on the line
  break, so a genuine file (tool text copied from a PDF, Word or a web page
  often contains them) reported a broken chain and a wrong step count and
  was branded as changed after sealing. Readers now split JSONL on the line
  break only, and writers escape those characters, so new files contain no
  raw separators and old files sealed with them verify again (their signed
  step count, inflated by the old line splitting, is accepted only when the
  steps file's hash checks out). Step hashes
  are computed over parsed values, so no sealed file's hash or signature
  changes meaning.
- **`epi policy init --from` no longer drafts an approval rule gated on a tool reply.** The gated action is now picked from calls/decisions that carry the approval field (`--approve-action`, else `--before`, else the most frequent such call/decision), and if the field only appears in tool replies it exits 1 with a plain explanation instead of writing a rule that can never apply.
- **`epi verify --expect-policy` on a file sealed with only EPI's automatic rulebook now fails cleanly.** It prints a plain explanation and removes the raw validation dump; a genuinely invalid sealed user rulebook likewise fails with at most the first validation error, escaped.

- **The shipped refund profile now works on EPI's own refund demo.** Secret
  patterns in the built-in profiles match secret *values* (long `sk-`/`tok_`/
  bearer tokens, key assignments with long values), not the words "api_key" —
  so "no OPENAI_API_KEY" and redacted placeholders no longer false-fail, while
  real-looking keys still match. `finance.refund-agent` is now format 1.1 with
  a glossary (refund actions, amount fields including `amount_usd`, identity
  check names, `customer_id` subject), and the demo now logs a successful
  `verify_customer` step and a `refund_limit` in its order lookup: on a fresh
  demo run all four rules apply and pass, with none `not_checked`. Glossary
  `amount` now also accepts a list of equivalent field names. The loan and
  triage profiles gained matching sequence glossaries; their other rules stay
  honestly `not_checked` on the sector samples (no denial/dose/numeric
  risk-score step is logged there). "Did you mean" suggestions now come only
  from action steps and their payload fields — no more capture-metadata keys.
- **Deleted `epi-official/assets/demo/demo_refund_site.epi`,** which failed
  `epi verify` (hash-chain mismatch) and was linked from nowhere. A test now
  requires every committed `.epi` outside `tests/` to verify (integrity,
  signature and step chain).
- **Resealed the served samples that carried the pre-#421 viewer BOM**
  (`sample.epi` in website/site/epi-official/verify_portal, plus
  `docs/assets/sample-hello.epi` and `sample-refund-ord9001.epi`): the CSP
  `<meta>` is back inside `<head>`, so opening them directly again blocks
  fetches (`connect-src 'none'`, browser-tested) and leaves `localStorage`
  empty. The four `sample.epi` copies remain byte-identical and their pinned
  hashes were refreshed. Unlinked historical copies (root `assets/sample.epi`,
  `demo_workflows/*.epi`, `docs/assets/refund_case.epi`) were left untouched.
- **Policy checks no longer fire (or stay silent) on substring lookalikes.**
  A check that failed, an approval request carrying `approval_id`, or any
  step merely mentioning the right words can no longer satisfy a sequence or
  approval rule; a lookup response reporting `max_amount` no longer trips a
  threshold on `amount`; and one violating call produces one flag, not one
  per call/response pair. A malformed rulebook is still tolerated while
  recording unless `EPI_ENFORCE=1` — docs now recommend setting it in CI and
  production.
- **`epi cloud login` no longer promises witnessing on Free.** It said "new
  runs are witnessed automatically" on every plan, but the hosted witness comes
  with Startup and above, so the first `epi demo` on Free then reported "Not
  witnessed". Login now asks the workspace for its plan: on a paid plan the
  message is unchanged, on Free it says runs are sealed and sent and where to
  upgrade, and against an older server it promises nothing.
- **A low-severity note no longer reads as a fault anywhere** (#157). A
  low/info finding such as P11b (a tool call with no matching response) is a
  note: `analysis.json` already said `fault_detected: false`, but its verdict
  and headline read like a warning, and `epi review` listed it as "1 fault(s)
  to review". Every surface now uses one rule
  (`epi_core.fault_analyzer.analysis_has_fault`): the verdict reads
  "No fault (1 note)", the headline starts "No fault detected. Note:", and
  `epi review` says there is nothing to review.
- **`epi review` no longer calls a signed file "Unsigned".** A file with a valid
  signature from a key that is not pinned now shows "Signed, signer not
  pinned", matching `epi verify`.

### Documentation

- **The file format spec matches the SCITT fix.** `EPI-SPEC.md` (§11 trust
  levels and Pass 7) and the spec page now say a SCITT receipt raises trust
  only when it verifies against a service key pinned locally with
  `epi scitt trust`; an unpinned service is reported as not checked and verify
  makes no network call for it.

## [4.12.7] - 2026-12-11

### Added

- **One-click install for Claude Desktop.** Each release now carries
  `epi-recorder-mcp-<version>.mcpb`, an MCP Bundle: open it in Claude Desktop
  and it installs the MCP server, with Python and the pinned `epi-recorder`
  release set up by Claude Desktop. Before, the MCP Registry entry listed only
  the PyPI package, so download sites that copy it had
  no file to offer. The `publish-mcp-pypi.yml` workflow builds the bundle from
  the release tag, starts it and seals a test record, attaches it to the
  release, and adds it with its SHA-256 to the registry entry. Bundle source:
  `mcp_package/bundle/`; check a bundle with `python scripts/smoke_mcpb.py`.

### Fixed

- **Opening a `.epi` in a browser no longer shows a wall of binary text.**
  A `.epi` is a web page with the record's ZIP data attached after it, and
  browsers printed that data as garbage characters below the footer
  (`PK...mimetype application/vnd.epi+zip...`). The viewer page now ends in a
  hidden element that holds those bytes, so the page stops at the footer.
  Nothing about the record changes: the data, signature and `epi verify`
  results are the same, and older readers open new files as before. Files
  sealed before this release still show the text; reseal them to get the
  clean page.
- **`epi verify` no longer mixes two signer identities.** If a file's
  signature names one key but the file carries a different public key (for
  example, someone swapped the key), the report now shows the ID of the key
  that is actually in the file. Genuine files show the same signer ID as
  before.
- **A signing failure caused by the archive size limits now says so.** It
  used to tell you to fix or regenerate your keys. It now names the limits
  (`EPI_MAX_EXPANSION_RATIO`, `EPI_MAX_MEMBER_BYTES`,
  `EPI_MAX_EXPANDED_BYTES`) you can raise if the content is legitimate. Key
  problems still get the key advice.
- **`epi keys` with an unknown action lists every action**, including `link`
  and `remove-data`, which were missing.

### Documentation

- **Trademark policy and DCO sign-off.** `TRADEMARK.md` says how the EPI name
  and logo may be used; the code stays Apache-2.0. Contributions now need a
  `Signed-off-by:` line (Developer Certificate of Origin 1.1), described in
  `CONTRIBUTING.md`.
- **MCP install everywhere says the same thing.** The website FAQ listed three
  MCP tools; it now lists all five, and the FAQ, `llms.txt` and the docs map
  mention the Claude Desktop bundle next to `uvx epi-recorder-mcp`.

## [4.12.6] - 2026-12-09

**Before you upgrade:** if your code or dashboards read `goal` or `notes`
from `manifest.json`, text that matches a redaction pattern (an email, phone
number, IBAN, card number and so on) now appears as a redaction placeholder
instead of the raw value. Plain goals are unchanged. To keep the old
behaviour, record with `redact=False` (not recommended). Files sealed by
4.12.5 still verify with this release, and files sealed by this release
verify with 4.12.5.

### Security

- **`goal` and `notes` are now redacted in the manifest.** They were written
  raw even with `redact=True`, while the same text inside steps was
  redacted. A goal such as "Refund for priya@example.com" now shows the
  email as a redaction placeholder in `manifest.json`, the viewer and any
  pushed copy. `redact=False` keeps them as written.
- **A goal sent to the witness is always redacted.** With
  `witness_include_goal=True` the raw goal used to reach the witness
  endpoint. It now goes through the redactor first, even with
  `redact=False`, because that report leaves your environment. The default
  (no goal in the report) is unchanged.
- **The redactor catches more identifiers.** Phone numbers written 5-5 after a
  country code (`+91 98765 43210`), IBANs and Aadhaar numbers (only when the
  mod-97 / Verhoeff checksum is valid, so hashes and order numbers are left
  alone) and India PAN. Fields named like `mrn`, `medical_record_number`,
  `patient_id`, `dob`, `date_of_birth`, `aadhaar`, `pan_number` and `iban` are
  redacted by name. Names and postal addresses are still not caught.
- **India PAN is caught the way people write it.** A PAN-shaped value after
  the word "PAN" (`PAN: ABCDE1234F`, `pan no. abcde1234f`) is redacted even
  when it is a sample number, and a field named `pan` or ending in `_pan`
  (`customer_pan`, `card_pan`) is redacted when its value looks like a PAN or
  a card number. A bare value is still only redacted when its 4th letter is a
  real PAN holder type, so product codes of the same shape survive, and a
  `pan` field holding `0.5` (a camera pan) is left alone.

### Fixed

- **Two runs with the same name at the same time each keep their own file.**
  Both could pick the same `name-2.epi`, so one run's evidence was silently
  lost, or one crashed with `WinError 2` while the other replaced the shared
  temporary file. A run now reserves its name with `<name>.epi.lock` the
  moment it starts, so a second run seals to `-2`, a third to `-3`, and so
  on. The same holds for automatic names made in the same second. Signing
  replaces the unsigned file in one step instead of delete-then-rename. If a
  run is killed hard its lock is left behind and later runs say so.
- **A stream the app stops reading still gets an end step.** If an app read
  part of a wrapped OpenAI or Anthropic stream and then dropped it without
  closing it, the record showed a request with no answer. The stream is now
  recorded as cancelled and `abandoned` when it is released, or at the
  latest when the run seals, before `session.end`.
- **`epi export trace` and `epi export agt` give one line, not a traceback,**
  for a missing file or a file that is not an `.epi`.
- **`epi doctor` finds LangChain when the `[langchain]` extra is installed.**
  It looked for the full `langchain` package; the extra installs
  `langchain-core`, which is all the EPI callback needs. Each missing
  optional package now shows the command that installs it.
- **`epi keys remove-data` without `--yes` always exits 0.** The preview
  exited 0 when there was nothing to list and 1 as soon as there was, so
  scripts saw it flip once a view cache existed. It still deletes nothing
  without `--yes`.
- **`epi init --framework ...` asks nothing.** It still asked whether to add
  a GitHub Actions workflow; pass `--github-action` for that. An unknown
  framework name is now an error instead of silently becoming the generic
  demo.
- **A paid command refused for licence reasons says why.** With epi-enterprise
  installed and an expired, edited or missing licence, `epi gateway serve`
  said only "installed but not active". It now adds the licence's own reason,
  such as `Licence: licence expired on 2026-11-09`.

- **The viewer shows redaction placeholders in a short form.** A goal with a
  redacted email used to fill the page title with the full
  `***REDACTED***:Email address:HMAC-SHA256:<64 hex>***` string and push the
  page wider than the screen. The title, Goal and Notes now show
  `[REDACTED: Email address]`, with the full sealed value on hover, and long
  Goal and Notes values wrap. Display only: the sealed record is unchanged.

### Added

- **`scripts/user_journey/run.py`: use EPI like a real person, in one
  command.** It installs epi-recorder into a fresh virtual environment and
  checks 44 behaviours from seven perspectives (new user, developer,
  reviewer, attacker, privacy, CI, integrations), then writes a report with
  the exact commands and output. Run it from Actions → User journey on Linux,
  Windows and macOS.

### Documentation

- **MCP setup is now at the top of the README.** People sent to GitHub from
  a download site looking for the MCP server found no file to download and no
  setup near the top. The README and `mcp_package/README.md` now say there is
  nothing to download, show the one-line client config, say it needs `uv`,
  and say the `epi-setup-*.exe` installs the `epi` CLI, not the MCP server.
  `server.json` now has `websiteUrl` and `repository.subfolder` pointing at
  `mcp_package/`; the MCP Registry picks this up on the next release.
- **Release notes now start with "Which file do I need?"** `cut-release.yml`
  prepends `.github/release-notes-header.md`: the `.exe` is the CLI, and the
  MCP server is a one-line client config, not a download.
- **The MCP Registry entry is published by the release workflow.** It was
  published by hand after each upload and lagged releases, so sites that
  mirror the registry kept showing old versions. `publish-mcp-pypi.yml` now
  waits for PyPI, signs in with GitHub OIDC and posts `server.json`.
- **Release samples are re-sealed in CI with a real time stamp**
  (`reseal-samples.yml`), so the public demos never show "Timestamp: none".

## [4.12.5] - 2026-12-05

Build-only release: no runtime, format or verifier change. The Windows
installer for 4.12.4 was not published because its build environment
resolved `fastapi` 0.165 with `opentelemetry-api` 1.46, whose `get_logger`
made its arguments keyword-only; every auth-route test in that workflow's
gate raised `TypeError`, so the job stopped before packaging.

### Fixed

- **The Windows installer builds again.** The `dev` extra now bounds
  `opentelemetry-api` and `opentelemetry-sdk` below 1.46, the same bound
  `test` already had. `mcp>=2.0` is what pulled the newer OpenTelemetry
  into the installer build. The wheel's code is identical to 4.12.4;
  what this release adds is the Windows installer asset and a build
  environment that no longer goes red on dependency drift.


## [4.12.4] - 2026-12-05

Leaving a record no longer waits on the network, and a signed approval
request now validates itself. No format change: files sealed by
4.12.3 keep their bytes and verdicts.

### Fixed

- **`record()` exit no longer blocks on the cloud push or the timestamp.**
  Auto-push ran the sealed file inline, with a 30 s bound per request, and
  the timestamp used up to 10 s at seal time: leaving a `with record(...)`
  block could take 61 s with a hanging Cloud host and 10.7 s with a hanging
  timestamp service. Auto-push now writes a durable outbox entry and a
  background thread delivers it (`epi cloud flush` retries, `epi cloud
  outbox` lists), and the timestamp budget is 3 s (`EPI_TSA_TIMEOUT`); a
  timeout seals without a token, which `epi verify` already reports as
  none. Measured: cloud hang 61.1 s -> 0.7 s, timestamp hang 10.7 s ->
  3.7 s. With a witness configured, its `received_at` still gives an
  independent "sealed no later than" time.
- **A signed approval request failed its own validation.** `build_request`
  computed `request_digest` before `_producer_signature` added
  `producer_public_key`, a digest-covered field, so `validate_request()`
  reported "request_digest does not match the request contents" and
  `epi approval export`/`sign` refused the request. The gate now resolves
  the signing key before building the request.

## [4.12.3] - 2026-12-04

Patch release for the witness-timestamp fix and the streaming rewrite. No format
change: files sealed by 4.12.2 keep their bytes and verdicts.

### Fixed

- **`epi cloud login --auto-push` now pushes.** The setting was saved and the
  login said "every sealed run will be pushed automatically", but nothing read
  it, so runs sealed with `record()` never reached the workspace. The recorder
  now pushes each sealed run right after the witness report (so the server can
  match it against the customer's witness), with the same checks as
  `epi cloud push`. It never fails or slows the seal beyond a bounded upload
  (`EPI_AUTO_PUSH_TIMEOUT`, default 30 s): on any error it prints one line with
  the `epi cloud push` command that retries it. `EPI_AUTO_PUSH=0` turns it off
  for one process; `EPI_AUTO_PUSH=1` turns it on without the saved setting.
- **`async with record(...)` now reports to the customer's witness.** The async
  exit signed the file and stopped: it never resolved the witness audiences
  before signing, never sent the witness report, never copied the file to the
  customer's own storage and never anchored to SCITT, so async runs showed as
  "not witnessed" in EPI Cloud. Both exits now share the same steps
  (`_resolve_audiences` before signing, `_after_seal` after it), in the same
  order, so they cannot drift apart again.
- **Streams are recorded through the SDK's own objects.** `wrap_openai` and
  `wrap_anthropic` replaced the SDK's stream, so `text_stream`,
  `get_final_message()` and `get_final_completion()` were missing, and an async
  streamed call left no trace in the record at all — not even `llm.request`.
  `_streams.py` now wraps the SDK stream and its `.stream()` manager, forwards
  every attribute, writes the request before the call and exactly one end step
  when the stream ends, closes, or its `with` block exits.
- **A cut stream is not a completed one.** A stream that ends without `[DONE]`,
  `message_stop` or a finish/stop reason is recorded as incomplete, and a cut
  OpenAI stream keeps the partial text the app received. An abandoned stream is
  recorded as cancelled with its partial text, sync and async.
- **`get_final_text()` / `until_done()` record completion.** They were forwarded
  straight to the SDK, so the recorder saw no end and wrote `cancelled` with
  empty text while the app had the full answer.
- **Async `text_stream` is a property**, as the SDK exposes it, so
  `async for t in stream.text_stream` works.
- **The customer's witness log now carries its own timestamps.**
  `export.jsonl` returned the vendor's raw payloads only, so `epi verify` had no
  independent clock for pre-action approval order. Each exported line is the
  vendor's exact bytes plus the witness's `received_at`, and a report that sets
  `received_at` itself is refused with 400.

## [4.12.2] - 2026-12-02

Patch release for the six recorder and MCP defects found by independent review,
plus the wrapper fixes. No format change: artifacts sealed by 4.12.1 keep their
bytes and verdicts.

### Fixed

- **Wrapper call shapes.** `client.chat.completions.parse()` (structured
  outputs) and `.stream()` raised `AttributeError`, and the Responses API
  (`client.responses.create()`) was forwarded to the raw SDK with no evidence
  recorded at all. `client.messages.stream()` from the Anthropic SDK raised
  `TypeError` because the wrapper returned a bare generator instead of the
  documented context manager.

- **A value JCS cannot encode no longer aborts the program being recorded.**
  `rfc8785` raises `IntegerDomainError` above ±(2^53−1), and that raise happened
  inside the caller's `session.log(...)`: nanosecond timestamps, database ids and
  social-media-style ids broke the agent. The value is now kept as
  `{"$number": "<digits>"}` (and `{"$bytes": ...}` for bytes) before the step is
  hashed, so the exact value survives, the file stays plain JSON, and any
  verifier hashes it correctly.
- **`record("x.epi", customer="acme")` dropped `customer`.** One construction
  path forwarded the argument, the common path did not. Without it the witness
  chain is keyed by the witness URL, so a run sent to a second URL started a new
  chain and a hidden run left no gap in the customer's log.
- **SIGTERM lost the run.** `docker stop` and Kubernetes send SIGTERM, which runs
  no `finally`, so `with record(...)` never reached the seal: 50 steps, no file.
  A guard now turns SIGTERM into `SystemExit` (the unwind Ctrl-C already causes),
  installed only on the main thread and only when the application has no handler
  of its own, and removed again on exit.

### Added

- **`epi-recorder-mcp` 4.12.1 is on PyPI and in the Official MCP Registry.**
  `io.github.mohdibrahimaiml/epi-recorder-mcp` is `status: active`,
  `isLatest: true`. The README and the site FAQ now show the one-line install,
  `uvx epi-recorder-mcp`, which starts the server with nothing else to name.
  The FAQ's "ships three executables" is corrected to four.

### Added

- **The MCP server as its own package, so the registry can install it.**
  `mcp_package/` builds `epi-recorder-mcp`, which depends on
  `epi-recorder[mcp]` and exposes one executable, `epi-recorder-mcp`. The
  Official MCP Registry starts a PyPI server by running an executable named
  after the package; `epi-recorder` provides `epi`, `epi-register`, `epi-mcp`
  and `epi-mcp-http`, so `uvx epi-recorder` failed with "An executable named
  `epi-recorder` is not provided by package `epi-recorder`". MCP clients can
  now use `{"command":"uvx","args":["epi-recorder-mcp"]}`, and the documented
  `--from epi-recorder[mcp] epi-mcp` form keeps working.
- **`server.json` is publishable.** It names
  `io.github.mohdibrahimaiml/epi-recorder-mcp`, points at the PyPI project
  above, and passes `mcp-publisher validate` against the live registry.
  `tests/test_mcp_registry_manifest.py` keeps the manifest, the package and
  every version number in agreement, and guards the `mcp-name:` marker the
  registry reads to prove ownership. A separate
  `.github/workflows/publish-mcp-pypi.yml` uploads the package, so it can ship
  for a tag whose recorder is already on PyPI; it refuses a tag/version
  mismatch, and `publish-pypi.yml` no longer builds `mcp_package/` at all.

### Fixed

- **`publish-mcp-pypi.yml` could not bootstrap the package.** A manual run
  checked out the release tag, and `v4.12.1` predates `mcp_package/`, so the
  build failed with "Source mcp_package is not a directory" (run 46752906525).
  Manual runs now build the ref they are dispatched on and rely on the version
  gate; release builds still check out the tag and require it to match.

- **The README advertised an MCP install that PyPI does not have yet.** The
  unreleased text showed `uvx epi-recorder-mcp` before that package was
  published, which is the failure mode this repo refuses to ship: a command
  nobody can run. It shows the working `--from "epi-recorder[mcp]" epi-mcp`
  form again; the short form returns with the release that publishes it.

- **The `EPI Evidence` GitHub Action installed the wrong project.** `action.yml`
  ran `pip install .`, which installs the *caller's* repository (a root action
  never has its own checkout in the workspace), and the file ended after a step
  with no `run:` and no `shell:`, so GitHub could not load it at all. It now
  installs `epi-recorder==<version>` from PyPI through an `epi-version` input,
  records with `pytest --epi`, keeps pytest's exit code so a failing test still
  fails the job, and reports `evidence-count`. `tests/test_action_manifest.py`
  blocks the source install, version drift and any `inputs.*` interpolation
  inside a `run:` script.

### Changed (first-time UX; no verdict changes)

- `epi --help` now lists 12 essential commands in labelled groups and points to
  `epi --help --all`, which lists every command. No command or flag was removed
  or renamed.
- `epi verify` prints a short summary by default (verdict, signer, result,
  timestamp, one next step). `-v/--verbose` keeps the full report; `--json` is
  unchanged, as are decision status, exit codes, failure codes and facts.
- A wrong `--fingerprint` when trusting an `.epi` file now says explicitly that
  it does not match the key that signed the file, and says not to trust it.
  Multi-file verification names how many different keys signed the files.
- `epi keys trust --help` shows the file/fingerprint and key-file routes, and
  `epi keys --help` documents where keys and data live.
- `epi view` no longer says "Opened" when no browser was found; it prints the
  URL and stops the local viewer unless `--keep-viewer` is given.
- Seal output says "N decision steps (M records including session/environment)"
  so it no longer disagrees with `epi verify`'s count.
- The TSA-unreachable warning prints once per process, one line, with
  `EPI_NOTARIZE=0` as the opt-out.
- `epi analyze` ignores session/environment bookkeeping when checking for a
  dropped context (the README example no longer gets a P4 note).
- `epi ls` states its scope, and `epi status` includes `.epi` files in the
  current folder.
- `epi demo` ends with "Questions? epilabs.org" instead of pricing/email.
- `epi keys remove-data` now deletes only rebuildable local caches (the view
  cache and the Windows association probe marker) and keeps every key, trust
  pin, the seal ledger, witness state, credentials and configuration. Sealed
  recordings in `./epi-recordings/` and `./evidence_vault/` are kept unless
  `--include-recordings` is given. Every file is listed first and `--yes` is
  required; with nothing to remove it says "Nothing to remove".
- The short `epi verify` summary labels its verdict line `Result:` instead of
  `Decision:`, so it is not confused with the agent's recorded decision.

## [4.12.1] - 2026-11-30

Patch release for defects found by real-user testing of 4.12.0. No format change;
artifacts sealed by 4.12.0 keep the same bytes and verdicts, except where a false
PASS is corrected.

### Fixed

- **Recording crashed on the 17th wrapped AI call.** The background checkpoint
  thread could be the first importer of `httpx`, while openai 3.x inspected it on
  the main thread, producing `AttributeError: partially initialized module
  'httpx'`. Notarization dependencies are now imported before the worker starts.
  100 wrapped calls in one `record()` succeed, as do streaming calls.
- **`epi export-summary` could present a forged file as "Approved".** A file
  changed after sealing, or with an invalid signature, is now refused (exit 1).
  `--allow-invalid` produces an explicitly marked copy whose first line says
  `INVALID — DO NOT RELY ON THIS`. A signer that is not pinned (or is
  self-asserted via `did:web`) is named in the first lines.
- **`--strict` exited 0 on WARN.** Strict is the documented pass/fail gate, so a
  WARN now exits **2** (FAIL remains **1**, PASS **0**). Standard policy still
  exits 0 on WARN unless `--fail-on-warn` is passed.
- **Wrapped calls made in worker threads were silently dropped.** When exactly
  one recording is active, a call from a thread that did not inherit the
  context is attributed to it. If several recordings are active, the call warns
  even with `EPI_QUIET=1` instead of disappearing.
- **Upstream errors on a normal gateway call were not recorded** (gateway
  package). See the epi-enterprise 1.3.1 changelog.
- **Crash-recovered streaming text was missing from the record** (gateway
  package). See the epi-enterprise 1.3.1 changelog.

### Changed

- Manual `tool_call`/`tool_result`, approval and split LLM logging now emit
  `epi-operation/v1` identity by default, so the documented examples produce a
  provable pair. An explicit `operation_id`/`call_id` still wins.
- A current-spec file whose events are name-based is no longer called a "legacy
  artifact" or told to re-seal the same code; the reason names the families and
  the APIs that add identity. A pending approval reports "awaiting human
  approval" (WARN) instead of a lost response.
- `capture_scope` surface names are validated at `record()` time. Unknown names
  are rejected with the valid list; a declared surface that was observed is no
  longer reported as "not instrumented"; unmet scope is never printed as `[OK]`.
  LangChain's observed surface now matches its activation.
- The OpenAI streaming wrapper is a context manager and records a `cancelled`
  terminal on close/del, so `with client...create(stream=True) as stream:` works.

## [4.12.0] - 2026-11-30

### Changed: `epi verify` audits operation lifecycles by identity, not by order

- **The completeness audit no longer pairs events by their position in the
  file.** It previously consumed the oldest pending operation when an event
  carried no identifier, so a response belonging to one operation could
  discharge a different one. Pairing now requires a recorder-owned identity
  (`epi-operation/v1`), and ambiguity is reported instead of guessed.
- **LangChain LLM calls are now audited.** The adapter emits `llm.call`, which
  the auditor previously ignored, so a call that never returned was invisible.
  LangChain responses could also discharge pending OpenAI requests; they no
  longer can.
- **`facts.event_audit` is added to `epi verify --json`.** It reports a status
  (`complete`, `incomplete`, `consistent_scope_unknown`,
  `no_observed_lifecycle_events`), a per-family breakdown, and the specific
  findings. The verifier recomputes it; nothing in the artifact is trusted as a
  verdict.
- **Strict mode and older files:** a file sealed before this change carries no
  operation identity, so `--policy strict` reports **WARN** — "event
  completeness audited by name only; operation identity is not proven" — instead
  of PASS, when the signer is pinned. The exit code stays `0`, so scripts are
  unaffected. Re-seal with a current recorder to obtain a provable audit.
- **A gap that was already detectable still fails.** An old file with a call
  that has no matching response remains a strict FAIL, exactly as before.
- **Standard mode is unchanged:** no new warnings, and demo/sample verdicts are
  identical to 4.11.2.
- **Streams that are abandoned now record a terminal.** A consumer that stops
  iterating produces `finish_reason: "cancelled"` instead of leaving the
  operation unresolved. A process crash still leaves a real gap.
- **Not covered yet:** whether every operation the application performed was
  captured. `event_audit` is scoped to what the recorder observed; declared
  capture scope and instrumentation provenance are follow-on work.
- The CLI and `--json` report are the only surfaces that show this. The viewer
  and epilabs.org/verify do not, and neither claims completeness.
- **Viewer and website:** the viewer's integrity section now shows a Capture
  scope row and labels the pairing basis (operation identity, name only or
  mixed). epilabs.org/verify states that completeness and capture scope are
  computed by `epi verify` on the user's machine and are not evaluated in a
  browser tab.
- **Instrumentation provenance:** the capture manifest records which surfaces
  the recorder installed (`activated_surfaces`) and how strongly each boundary
  is enforced (`surface_enforcement`). `facts.capture_scope` reports declared
  versus activated versus observed, including declared surfaces the recorder
  never installed.
- **`decision.failure_codes` is added to `epi verify --json`.** A stable,
  machine-readable list of why a verification is not a clean PASS
  (`ARTIFACT_INTEGRITY_FAILED`, `SIGNATURE_INVALID`, `CHAIN_ABSENT`,
  `EVIDENCE_INCOMPLETE`, `EVIDENCE_NOT_EVALUATED`, `EVIDENCE_SCOPE_UNKNOWN`,
  `INSTRUMENTATION_NOT_ACTIVATED`, `WITNESS_NOT_IN_LOG`, and others). A PASS
  carries an empty list. Scripts should branch on these codes, never on the
  prose `reason`. Codes are additive and their meaning does not change.

### Security: a manifest with a duplicate JSON key no longer verifies (red-team F-07)

- The signature covers the canonical manifest, where a duplicate key collapses
  to its last value. A duplicate added after sealing therefore kept the
  signature valid, while a first-wins JSON parser could show a different `goal`
  or `decision` than the one verified.
- `epi verify`, the browser viewer (`crypto.js`) and epilabs.org/verify
  (`epi-verify-core.js`) now refuse such a manifest at any depth with
  `manifest.json contains a duplicate JSON key '<key>'`. `epi verify` exits 1.
  EPI never writes duplicate keys, so no genuine file is affected.

### Docs: ARCHITECTURE.md no longer says every file embeds the viewer

- `record()`, `epi run` and `epi record` seal data-only files unless
  `--with-viewer` / `with_viewer=True` is passed. Only the low-level
  `EPIContainer.pack()` keeps `embed_viewer=True` as its default.


### Fixed: the Windows app no longer flashes and closes on launch

- The Store package's Start-menu entry runs `epi view` with no argument. That
  printed `Missing argument 'epi_file'` and exited 2, so the window closed
  immediately — the behaviour the Store rejects during certification.
- With a keyboard attached, `epi view` now opens the standard Windows file
  dialog (`OpenFileDialog`, filtered to `.epi`), and falls back to a prompt you
  can drag a file into. Cancelling exits cleanly.
- With no terminal (a pipe or a script), it keeps the old usage error and exit
  code 2, so nothing that depends on the command-line contract changes.

### Fixed: only an explicit `agent.run.start` opens a recoverable session

- The case store used to open a session for **any** event that carried a
  `workflow_id`, and only `agent.run.end`/`agent.run.recovered` closed it. A
  run that never logged `agent.run.start` — a gateway stream projection, an
  LLM-only capture, a crashed process — therefore left a session open forever,
  and the next gateway start wrote a false `agent.run.recovered` step and a
  "Run recovered after gateway restart" note.
- Session tracking now follows the event that actually means "a run began":
  `agent.run.start` opens it, `agent.run.end` and `agent.run.recovered` close
  it, and every other event leaves it alone. `find_case_id_for_workflow` still
  resolves the case, because it reads the `cases` table first.
- A run that really did start and then crashed still leaves one open session,
  so it is still recovered exactly once.

### Fixed: verification and session gaps from the full-repo audit

- The `verify-epi` GitHub Action runs the real pipeline (container and mimetype,
  manifest hashes, step chain, completeness, step count, signature), installs the
  action repo instead of the caller workspace, supports key pinning, and reports
  identity as `UNCHECKED` when it cannot check it.
- SCITT receipts bind the Merkle tree head into the signed protected headers and
  verify inclusion proofs against it. Legacy receipts still verify but are marked
  `unsigned-root`; `require_signed_tree_head` lets a caller insist.
- `epi verify` and the hosted portal fail closed when the forensic pass raises,
  instead of leaving chain and step-count checks at `True`.
- The portal no longer merges the bundled public registry into the trust
  directory; it reports `public_registry_listed` without turning it into a known
  signer.
- `filelock` raises `LockTimeoutError` by default, reaps a lock whose owner is
  gone, and no longer starves a healthy holder. The witness outbox opts into
  best-effort explicitly.
- The pytest plugin's `session.end.success` reflects the test outcome.
- The `verify-epi` JSON output uses only constant statuses, so key material cannot
  reach logs.

## [4.11.2] - 2026-11-26

### Fixed: the Windows build could not run `epi demo`

- **`epi demo` failed in the installer**, which is the first command a Windows
  user runs. In a PyInstaller build `sys.executable` *is* `epi.exe`, so the
  demo script was spawned as `epi.exe demo_refund.py` and Typer read the path
  as a command name: `No such command '…\demo_refund.py'`.
- **Five more self-invocations had the same defect** and would have broken
  `epi dev`: the demo approval check (`verify --require-human-approval`),
  `verify`, `verify --json`, `view --native` and `view --extract`. All six now
  go through one `_epi_argv()` helper that knows whether it is a frozen exe or
  a source checkout, and the demo script runs in-process when frozen.
- **A guard test pins it.** `tests/test_demo_frozen_paths.py` checks the argv
  shape, the in-process ordering, and fails if a literal `-m epi_cli`
  self-invocation is reintroduced.

### Added

- **`scripts/refresh_verify_pins.py`.** The demo generator must mint fresh keys
  on every re-seal (it needs the private halves to sign), so the fingerprints
  printed on `/verify` drift each time the samples are rebuilt. The script asks
  the real CLI for each shipped `.pub` file's fingerprint in an empty HOME and
  rewrites only the quoted values on the page. It is now a release step, so the
  page is never hand-edited and never left stale.

### Changed

- Every shipped sample is re-sealed at spec 4.11.2, and `/verify` is re-pinned
  to the keys those samples carry.

## [4.11.1] - 2026-11-26

### Changed

- **`epi demo` ends with the done-for-you offer.** After the seal, the closing
  panel gains one dim line: "One real decision, sealed for you:
  mohdibrahim@epilabs.org". It is the one moment where the reader has just
  sealed a run and is looking for what to do next. `epi verify` and `epi view`
  carry none of it: those run on the reviewer's machine, and selling to the
  person checking your evidence is the one place it would cost us the point.
- README (and therefore the PyPI page) points at the readiness assessment in
  "Who this is for": one workflow, 5 working days, €4,500.
- **The sample decision record and the new `/proof` page** end with the same
  readiness assessment wording as `/plans`. `/proof` documents the tamper tests
  with their real output, and states the question they leave open: what happens
  when the key holder re-seals.
- `/outreach/` is gitignored: it holds named prospects and draft emails, and
  the repository is public.
- `/whale/` and `/.agents/` are gitignored for the same reason: a sales board
  with named prospects and deal values, and internal positioning notes.

### Added

- **A container for the MCP server.** `Dockerfile` and `.dockerignore` build
  the stdio server as a two-stage image running as a non-root user;
  `docs/MCP-DOCKER.md` shows how to point an MCP client at it. The image
  installs the `[mcp]` extra, which the base package does not.
- **Registry metadata for the MCP server.** `server.json` and an `mcp-name:`
  marker in the README prepare a publish to the Official MCP Registry. It is
  **not published in this release**: the PyPI package ships the MCP SDK as the
  `[mcp]` extra, so `uvx epi-recorder` cannot start the server on its own, and
  a registry entry that fails on first run is worse than no entry. The
  container path works today.

## [4.11.0] - 2026-11-23

### Changed: the hosted witness is part of the paid plans

- EPI Cloud's hosted, independent witness now comes with Startup, Growth and
  Enterprise (unlimited there). A Free workspace still records, seals, stores
  and shares, but its witness reports are refused (HTTP 402). The CLI explains
  why and keeps those reports queued, so upgrading and running
  `epi witness flush` delivers them.
- Unchanged and free on every plan: verifying a file, and the open-source
  witness receiver a reviewer runs themselves (`epi witness serve`).

### Fixed after an outside audit

- **`epi share` no longer falls back to the legacy Render portal.** When EPI
  Cloud answered 403/404/5xx or was unreachable, the CLI re-sent the file to
  a second, retiring service. It now reports the error and stops; a file is
  never sent somewhere the user did not choose. `epi share --local` still
  works offline.
- **Opt-in telemetry and `epi join-pilot` go to EPI Cloud**
  (`cloud.epilabs.org/api/telemetry/*`), not the Render portal. Telemetry is
  still off unless you turn it on; Cloud keeps coarse fields only, 12 months.
- **The LangChain callback never loses a step silently.** If it cannot record
  a step, it still warns once and never breaks the chain, and the sealed
  record now lists the missing step under `known_gaps`.
- `pip install "epi-recorder[langchain]"` works: the extra the callback's own
  docs named did not exist. A test now checks every extra named in code,
  docs and examples.
- A paid command whose epi-enterprise package is installed but failed to load
  says so, with the reason, instead of pointing a customer at the plans page;
  installed-but-unlicensed points at `epi enterprise` for the licence status.
- The legacy portal's Paddle routes answer 410 and change nothing; billing
  runs on EPI Cloud only.

### Fixed in pre-release QA (a new user, installed from GitHub)

- **`epi cloud push` uploaded altered files and called them valid.** The
  Worker never unzips, so its `Seal: valid` covered the manifest signature
  only; a file whose `steps.jsonl` was edited after sealing went up as
  "valid". Push now runs the offline integrity and signature check first and
  refuses (exit 1, nothing sent) a file that fails it. The success line says
  the contents were checked on this computer.
- `epi cloud keys push` accepts the PEM `.pub` that `epi keys generate`
  writes (still Ed25519 public keys only; a private key is refused by name).
- `epi cloud keys list` / `storage show` with a computer's key answered
  "Sign in first." The server now lets a workspace's own key read both
  (public keys and secret-free metadata); owner-only changes explain that a
  workspace owner must make them.
- Before login, `epi cloud status` / `push` say "not connected to EPI Cloud
  yet. Run: epi cloud login" instead of "Missing url, org, key".
- `epi cloud login` says the code lasts 10 minutes and, when it expires, that
  nothing was saved and to run login again.
- `epi cloud use` help no longer claims a browser login can switch customer,
  and accepts names with spaces without quotes.
- Witness status lines explain their marks (`✓ accepted, ? none sent yet`),
  and push names witness states in words (`not witnessed yet`, not
  `not_in_witness`).
- The hint after `verify` / `share` pitched a retired "pilot dashboard"; it
  now points at EPI Cloud (`epi cloud login`), stays quiet once connected, and
  prints after the share link instead of before it.
- `epi share` says "1 day", not "1 days".
- `epi policy init` with no terminal (CI, a pipe) said only "Aborted."; it now
  says to use `--yes` or `--profile`.


### Security

A pre-launch audit (85-check framework) was run across the repository. Findings,
evidence and per-item status live in the local, gitignored `AUDIT.md`; this
section records what changed. **42 findings fixed, 0 open, 0 High.**

- **OAuth redirect URI was a wildcard for unknown clients.** A client that
  registered no redirect URIs was accepted with *any* URI, so an authorization
  code could be delivered to a host the client never proved it controlled.
  Registering an empty list is now refused.
- **CSRF on the verify portal.** The session cookie is `SameSite=None` and
  nothing checked `Origin`, so any page could POST to `/api/keys` or
  `/api/share` as the signed-in user. Cookie-authenticated unsafe methods now
  require an allow-listed `Origin`/`Referer`; Bearer clients are unaffected.
- **Token exfiltration through a lookalike redirect.** `verify_portal` used
  `startswith("http://localhost")`, which accepted `http://localhost.evil.com`
  and put the freshly minted bearer token in the attacker's query string. It
  now parses and compares the hostname exactly.
- **The edge proxy could be re-targeted to any host.** In
  `functions/_proxy.js` a pathname beginning `//` is protocol-relative, so
  `new URL(path, BACKEND)` resolved to the attacker's origin. Paths must now
  start with exactly one `/`, and the origin is re-asserted afterwards.
- **Artifact downloads had no owner check.** The artifact id is `sha256[:16]`,
  a content hash rather than a capability, so a caller who saw someone else's
  id could fetch their conversation. Ownership is now enforced; a capability
  link still works (it now carries its token in the URL fragment, see below).
- **Retention could silently fail.** `purge_expired_artifacts` dropped its
  bookkeeping before deleting and swallowed the error, and a restart orphaned
  every sealed temp directory. Tracking is dropped only once the bytes are
  gone, failures retry, and startup sweeps what a previous process left. The
  purge loop runs every minute instead of every 15, so the published 24-hour
  retention is bounded by a minute rather than a quarter hour.
- **`build_app()` treated every remote caller as the local operator,** which
  allowed arbitrary host paths in verify/export. The fallback now requires a
  loopback client.
- **Consent and seal pages could be framed,** so an "Approve" click could be
  clickjacked into sealing. They are now `frame-ancestors 'none'`.
- **The verify portal served `/docs`, `/redoc` and `/openapi.json`** to
  anonymous callers. All three return 404, and every response now carries
  HSTS, `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`
  and a report-only CSP.
- **The site CSP now enforces the whole policy, not four directives.**
  `script-src`, `style-src` and `connect-src` were held back by two assumptions;
  both were measured. jszip's `setImmediate` polyfill calls `new Function` only
  on a branch its own code never reaches: in a real browser under
  `default-src 'none'; script-src 'self'`, `generateAsync`, `loadAsync` and
  `.async()` all succeed with zero violations, while a control
  `new Function("return 1")` throws `EvalError` — so no `'unsafe-eval'` is
  needed and the viewer keeps working. The ~100 `font-src` violations per page
  view were Bunny Fonts' 50 `@font-face` rules, every one resolving to
  `cdn.jsdelivr.net`; Google's stylesheet did the same through
  `fonts.gstatic.com`. The fonts are now self-hosted from `/fonts` (10 woff2
  files, latin + latin-ext, Fontsource 5.3.0, OFL licence included), so
  `font-src 'self'`. `cdn.jsdelivr.net`, `fonts.bunny.net`, `fonts.gstatic.com`,
  `fonts.googleapis.com`, `cdn.paddle.com`, `cdnjs.cloudflare.com` and
  `public.profitwell.com` are gone from the policy — nothing loaded them, and
  Paddle checkout is retired. One enforcing policy ships instead of an
  enforcing one plus a Report-Only twin whose allow-list had drifted. Verified
  by crawling all 37 pages of the built `site/` with the exact response header
  and a report sink counting violations: 0, with an injected inline script as a
  control (blocked, reported, `disposition: enforce`).
  `tests/test_website_headers.py` now fails if a Report-Only policy,
  `'unsafe-eval'` or a third-party font host comes back.
- **One deploy path.** `.github/workflows/deploy-website.yml` republished
  `website/` to GitHub Pages, where `_headers` is inert: the same content, on a
  second host, with no CSP and no HSTS. `epilabs.org` answers with
  `server: cloudflare` and the `_headers` policy, so Cloudflare Pages is the
  publisher; the GitHub Pages copy was dead weight that could only ever have
  served a weaker site. The workflow is deleted.
- **The site build wrote a second output tree.** `scripts/cf-pages-build.mjs`
  copied the site to `dist/` as well as `site/`, and `dist/` is also where
  `python -m build` puts wheels, so a stray `npm run build` could leave website
  files where `twine check dist/*` and the publish workflow expect packages. It
  writes `site/` only now, and a test pins that.
- **A gitignored duplicate of the viewer is archived, not left to rot.**
  `website-v2/js/viewer.js` interpolated sealed-artifact fields into
  `innerHTML`. The tree was never tracked, never deployed, and could not be
  patched by CI, so it was only ever a machine-local copy of security-relevant
  code that looked maintained. It now lives outside the repository, and
  `tests/test_verifier_single_source.py` no longer lists it as a copy to keep in
  sync — an assertion that could only ever run on the machine that had it.
- **Share links no longer put a credential in a URL.** `view_url` and
  `download_url` carried a 24-hour capability as `?t=<token>`, so the token
  landed in the server's access log, in any proxy log in front of it, in `Referer`
  and in browser history. `?t=` is gone. The capability now rides in the URL
  fragment (`#k=…`), which a browser never sends to a server: the link lands on
  a small page that POSTs the fragment to `POST /link/<id>`, receives an
  `HttpOnly` cookie (same-origin, `SameSite=Lax`, 24 hours), and reloads the
  same path with no secret in it. The record is still served with
  `Content-Security-Policy: sandbox` and an opaque origin, and downloads keep
  `Cache-Control: no-store`, now with `Referrer-Policy: no-referrer` as well.
  Programmatic clients are unaffected — they authenticate with a Bearer token,
  and an unauthenticated `/artifacts/` request still returns the 401 that makes
  MCP hosts discover OAuth. Trade-off, stated plainly: a link now needs
  JavaScript to open, because no-JS means no way to move a fragment into a
  request without putting it back in the URL.
- **The privacy page named one timestamp authority; sealing uses several.** It
  now names FreeTSA, DigiCert and the three OpenTimestamps calendars, and says
  each receives only the hash, never the conversation.
- **Self-serve deletion.** New `epi_delete_artifact` MCP tool deletes the
  caller's own sealed file immediately, so erasure no longer depends on someone
  answering email. The privacy page documents it.
- **The demo deployment path could not build.** `epi_gateway` moved to
  `epi-enterprise`; the `Dockerfile`, both compose files and the `Caddyfile`
  that referenced it are removed, and `docs/SELF-HOSTED-RUNBOOK.md` says where
  the gateway lives.
- Fixes in passing: `cbor2`, `rfc8785` and `httpx` pinned; `package-lock.json`
  tracked; the cases page uses the vendored jszip instead of a CDN script
  without SRI; telemetry and case-store files are `0600`; the terminal demo
  echoes typed input with `textContent`; pilot demos generate their key
  passphrase per run; Dependabot targets the directory that exists;
  `/.well-known/*` only proxies a named allow-list.
- Two latent `UnboundLocalError` crashes fixed: `epi_cli/verify.py` used `json`
  before a later `import json` made it local — it fired on the structural
  verification failure path, exactly when an auditor is finding out why a file
  did not verify — and `epi_recorder/api.py` did the same with `sys` when a
  vault key was missing.

### Internal

- **New `Security Audit` workflow** on every push, PR and weekly: gitleaks over
  full history, a tracked-credential check, `pip-audit`, `npm audit`,
  `bandit`, `ruff` (E9/F63/F7/F82), the `-m security` suite, and the OAuth
  connector flow that the release gate excludes as experimental.
- **Every workflow action is pinned to a commit SHA** (with the tag as a
  trailing comment, so Dependabot keeps updating them). A tag is a pointer
  someone else can move; in `publish-pypi` and `key-custody` that pointer
  resolves next to release and signing secrets. `tests/test_workflow_pins.py`
  fails the build on a bare tag.
- `tests/security/test_prelaunch_hardening.py` pins each audit fix to a
  regression test, named after its finding id.

### Fixed

- **`epi doctor`'s Windows PATH repair never worked.** It called
  `epi_postinstall.get_scripts_dir()` and `add_to_user_path_windows()`, and
  neither function existed; the call site sat inside `except Exception: pass`,
  so the command reported that `epi` was missing from PATH and then silently
  did nothing. Both helpers now exist and the error is reported instead of
  swallowed.
- **`test_ci_install_deps_resolves_repo_ceilings` asserted three hardcoded
  versions**, so every Dependabot dependency bump failed the release gate even
  when `scripts/ci-install-deps.py` emitted the correct ceilings from
  `pyproject.toml`. It now reads the dependencies from `pyproject.toml` and
  checks each one appears in the script's output.
- **`epi import agt` rejected every CloudEvents export.** The detector recognised
  a CloudEvents v1.0 envelope, but the importer ignored the detected type and
  parsed every entry as an AGT AuditEntry, so a real export failed with six
  "Field required" errors. Envelopes are now mapped explicitly (`id`/`time`/
  `type`/`source` -> entry id/timestamp/event type/agent DID), the envelope is
  kept under `agt_unknown_fields.cloudevent`, and a missing action, outcome or
  AGT version is reported as synthesized or unknown rather than guessed.
- **The free/paid line was wrong in both directions.** The README, ARCHITECTURE
  and the framework guide called every framework adapter paid while the
  LangChain callback shipped in the free wheel (and the same guide told readers
  to import it); `docs/CLI.md` called the gateway open source. The line now names
  the paid adapters individually and leaves LangChain where it is.
- **Four MIT notices survived the 4.10.0 relicense** in `SUPPORT.md`, the spec
  README/HTML/Markdown and `docs/epi-verifier/package.json`, even though that
  package's own README already said Apache-2.0. Historical "MIT up to 4.9.0"
  statements stay; they are true.
- **The buy path did not work.** `/plans` promised card checkout while
  `/billing/checkout` returned 503 (no Paddle price configured), and the contact
  form POSTed to `/api/contact`, which Cloudflare answers with a managed
  challenge (HTTP 429), so every real submission ended in "Could not send
  automatically". Paid plans are now invoiced, the dashboard offers "Upgrade by
  invoice", and the contact form opens a prefilled mail client carrying every
  field (the portal-shaped payload had been dropping the interest and message).
- **https://epilabs.org/docs returned 404** while PyPI's Documentation link
  pointed at it since 4.10.0. There is now a real documentation page, and every
  target on it is a file in this repository.
- **Small drift**: the spec HTML announced v4.7.0 while the spec Markdown said
  4.11.0; the homepage terminal demo greeted visitors with v4.4.0; `site.css`
  was cached as `?v=15` on seven pages and `?v=16` on two.


## [4.10.0] - 2026-11-12

### Licensing

- **The public tool is Apache-2.0 from 4.10.0.** Every adopter now gets an
  explicit patent grant, not just a copyright licence, and patent litigation
  against other users terminates that grant. Two new obligations, both trivial:
  carry `NOTICE` forward, and mark files you modified. Nothing about the free
  tier changes - recording and verification stay free, and verification still
  never requires an account, a licence or a network call.
- **Versions up to and including 4.9.0 are MIT and stay MIT.** That grant is
  permanent and is not withdrawn by this release.

### Added

- **Signed release records tied to decisions.** `epi release create` seals a
  release record pinning the policy file, prompts, model ids, tool schemas,
  code commit and config by hash or exact identifier; `required_approvals` is
  inside the digest. `epi release approve` adds an approval signed with the
  approver's own key and reports it to the witness as `epi.release_approval`
  (so approval time is independently observed). `record(..., release=...)`
  writes `release_ref` before signing and records the components EPI actually
  observed (`runtime_components`); `epi verify --release` reports MATCHES,
  DRIFT, UNDECLARED, UNAPPROVED RELEASE, APPROVED AFTER USE, DIRTY RELEASE,
  RELEASE NOT FOUND or AMBIGUOUS RELEASE. `epi verify --min-approvals N` lets
  the verifier's threshold win; `--require-release` turns a mismatch into a
  failure; `epi release history` lists versions in seal order. See
  `docs/RELEASES.md`. Old artifacts keep their exact verdict (all new manifest
  fields are omitted from the signature preimage when absent).
- **Signed pre-action approvals.** `ApprovalGate` now builds a request that
  binds one exact tool call (tool, canonical `args_digest`, nonce, expiry,
  redacted `args_display` and `redacted_fields`), waits for a pinned approver's
  signature, and blocks deny/timeout/expiry/argument changes/nonce reuse/the
  sealing key/an unpinned key. The gate reports `epi.approval_executed` to the
  customer's witness before the tool runs, so order is anchored outside the
  vendor's chain; `epi verify --witness-log --require-pre-action-approval`
  reports `APPROVED BEFORE ACTION` only when the received order is request <
  response < executed, otherwise `ACTION BEFORE APPROVAL` and the other
  statuses. `epi approval list/export/sign/import` lets the approver sign on a
  different machine; a key readable from the agent host is flagged as not
  independent. `EPI_AUTO_APPROVE` is recorded as `auto (not a person)` and never
  counts as human. See `docs/HUMAN-APPROVAL.md`.

- **Seal sequence numbers and gap detection.** Every seal made with a signing
  key now carries `seal_chain` (`ledger_id`, `key_fingerprint`, `seq`,
  `prev_seq`, `prev_content_digest`) inside the signed manifest, and the
  witness report carries `seal_seq`, `ledger_id`, `prev_seq` and
  `prev_content_digest`. `epi witness audit received.jsonl` reports MISSING,
  FORK, CHAIN BREAK and TAIL GAP, plus vendor-declared BURNED numbers (warning
  by default, `--strict` fails) and NEW CHAIN warnings. `epi witness
  heartbeat` sends a signed "sealed through #N" report through the same
  outbox, so a withheld tail is visible when run from cron. `epi verify
  --witness-log` shows the file's chain position in one display-only line.
  Allocation is cross-process and links to the last *committed* seal, so
  concurrent seals never duplicate a number. Old artifacts and old witness
  logs verify exactly as before; browser-signed seals are listed as
  unsequenced. See `docs/WITNESS.md`.

- **DORA evidence guide for AI vendors.** `docs/DORA-VENDOR-EVIDENCE.md` maps
  DORA Article 28/30 questions to evidence an EU bank can check itself, gives
  five reviewer commands, and includes a draft contract schedule. It is
  evidence support, not a compliance claim.
- **Blog on epilabs.org.** `scripts/build_blog.py` renders `blog/posts/*.md`
  into `website/blog/` (index and `posts/<slug>.html`) as well as the legacy
  portal, using the site's CSS, nav and footer, with canonical, Open Graph,
  Twitter and Article JSON-LD metadata. The Cloudflare build regenerates it.
  "Verifiable, Not Just Immutable" is the first post on the live site.

### Changed

- **EPI Cloud has one access model: a free, self-serve workspace.** Signing in
  creates it; there is no approval step and no "request beta access". Free is
  1 customer relationship, 10 Evidence Room files a year, 30 days of storage
  and one 7-day share link. Startup and Growth are self-serve upgrades in the
  dashboard; Design Partner and Enterprise are invoiced directly.
  The Cloud onboarding is now a skippable checklist, not a gate: it can create
  a personal workspace, use a test customer, and leave sharing optional.
- **A file is still the product.** The Cloud landing page shows
  `pip install epi-recorder` / `epi demo` / `epi verify` before asking anyone to
  sign in, and the dashboard names the signed-in account so separate GitHub and
  Google identities are not a silent surprise.
- **Open core, final split.** The operational layer moved to the paid
  `epi-enterprise` package: the team gateway and `epi connect`, the framework
  adapters (LangChain, LangGraph, LiteLLM, OpenAI Agents, OpenTelemetry,
  Guardrails) and the guardrails runtime, plus `epi integrate`.
  What stays free is the whole produce-and-check path: recording, sealing,
  release and approval records, analysis, oversight, the customer-side witness,
  AGT/TRACE conversion, reviewer tooling and `epi verify`.
  Moved commands print one line - "X is part of EPI Enterprise and above.
  See https://epilabs.org/plans" - and exit 2 instead of failing with a parse
  error. The free wheel still ships a stub for each moved import path.
- **Why the line sits there.** Analysis and the record writers stay free
  because they are what an individual does to produce evidence a third party
  checks; the paid layer is what an organisation needs to operate it: a gateway,
  stack-wide instrumentation, policy enforcement at the proxy, hosted retention
  and enterprise reporting.
- **`epi share` now targets EPI Cloud** (`https://cloud.epilabs.org`) and falls
  back to the legacy Render portal when Cloud does not serve the upload route
  yet. A pinned `--api-base-url` or `EPI_SHARE_API_URL` never falls back.
- **The CLI identifies itself at the Cloudflare edge.** `epi share`, the
  witness client and SCITT requests send `User-Agent: epi-recorder/<version>`;
  Cloudflare error 1010 rejects bare urllib agents with 403. A 403 during the
  `epi share` migration also falls back to the legacy portal so older clients
  keep working.
- **The public trust anchors moved to `epilabs.org`.** `did:web:epilabs.org`
  resolution, the trust registry and `security.txt` are committed to
  `website/.well-known/` and served from `https://epilabs.org/.well-known/`.
  The Pages Function serves the committed file first and only proxies to the
  legacy portal for paths that are not in the site, so retiring Render no
  longer breaks the trust anchor.
- **Optional plugin seam.** `epi_core/plugins.py` discovers `epi.plugins` entry
  points and supports either a Typer command group or a `register(app)` hook
  that adds top-level commands. It is additive only: with no plugin installed
  the CLI is complete, and a broken plugin cannot stop it starting.
  `epi verify` still contains no licence check and needs no plugin.
- **The compliance-team command surface moved to `epi-enterprise`.** `epi audit`,
  `epi annex`, `epi notify`, `epi chat`, `epi enterprise` and their report/mapping
  generators now live in the private package and require a signed offline
  licence. Without it the public CLI is unchanged; the paid commands simply do
  not appear.
- **The checker and approver stay free.** `epi approvers` (pin the customer's
  approver keys), `epi review` (the approver signs), single-user
  `epi oversight report` and `epi org bundle` remain in the public CLI and need
  no licence. A free install can pin an approver, sign an approval, run the
  oversight report and check the customer's own key history.

### Fixed
- **The browser and CLI agree on the witnessed content digest for 4.10 files.**
  Member-backed fields (`seal_chain`, `seal_chains`, `case_id`, `release`,
  `release_ref`, `runtime_components`) live in their own ZIP members and are
  excluded from the signature preimage. `read_manifest()` restores them, but
  the browser has only `manifest.json`, so the two sides hashed different
  objects and every file sealed with a chain looked like a different version
  when a repackaged copy was checked in the browser. The digest now excludes
  those fields, exactly like the signature preimage. 4.9 files have none of
  them, so their digest is unchanged.
- **Multi-customer files now show the real chain position in `--witness-log`.**
  A file sealed for two customers carries salted commitments, and the verifier
  hashed the witness report itself to find its place. A report is not the
  committed entry (it renames `seq` to `seal_seq` and adds fields), so a valid
  log printed "per-customer (supply --witness-log to check)" even when one was
  supplied. It now prints "#5 of chain a3be…, log contiguous 1..5" or "log has
  gaps", and a log that does not contain this customer's seal says so without
  blaming the flag. The site demo files and their witness log are re-sealed
  together with the current build; a test runs the `/verify` commands exactly
  as printed and fails if the page, keys, log or files drift apart.
- **A connected computer's customer is no longer dropped on upload.** A key
  created in the dashboard with "Records for" a customer already knew the name,
  but `epi cloud push` and `epi demo` uploaded the run unassigned unless a local
  customer was saved, so it disappeared from that customer's analytics and
  reviewer link. The server now falls back to the key's customer, and the CLI
  reports the customer the server stored instead of saying "no customer set
  yet". An explicit `--agent` still wins; a closed or renamed customer never
  blocks the upload.
- **Seal numbers are per customer, not per key.** One key reporting to two
  witnesses shared one 1..n sequence, so each customer's log showed false
  MISSING numbers from the other's seals. Every audience now has its own
  chain; a seal sent to several audiences is stored as salted commitments
  only, so one customer's copy reveals nothing about another's numbers or
  count. A seal made before any witness exists cannot create a hole in a
  customer's chain. Old single-chain files audit exactly as before.

- **The case number is sealed into the record.** `record(case_id="ORD-9001")`
  was accepted and then dropped: `ManifestModel` had no `case_id`, so a reviewer
  could not find an artifact by claim or order number without opening the steps.
  The field is optional, omitted from the signature preimage when unset, so
  artifacts sealed before it still verify unchanged.
- **A review handoff no longer reads as a constraint violation.** `epi demo`
  approves a $900 refund and hands it to a manager, because the policy requires
  review above $500. The analyzer read the $900 as a breach of the $500 limit
  and the summary led with "P2 (Constraint Violation)" and "Controls failed: 1"
  on the first file a new user opens. A commitment followed by a
  `review.handoff` or `agent.approval.request` is now treated as the control
  working, not as an unapproved breach.

## [4.9.0] - 2026-11-01

### Changed

- **The offer is called the Decision File pilot.** "Witnessed pilot" named the
  mechanism; what a vendor buys is the Decision File, delivered on one workflow
  for thirty days. Renamed on `/plans`, the homepage, the deployed mirrors and
  in `docs/PILOT-OFFER.md`, and in the build guard that checks the page still
  sells that one offer. Price, scope and terms are unchanged; "witness",
  "witness log" and "witnessed" stay as the mechanism's name.

- **The site sells one thing, at a price.** The homepage and `/plans` no longer
  offer a "Design Partner Program" with five places; they offer a **witnessed
  pilot: €4,500, one workflow, thirty days**, with decision files for every case
  and the customer keeping their own witness log. The contact form has two
  choices instead of three. The "Insurability & Governance" section is gone: no
  insurer requires or accepts EPI today, so the page says what the witness gives
  them instead. Annex IV, AIUC-1 and SCITT moved to a new `/standards` page
  linked from the footer, where they are labelled evidence input, not a
  certificate. The footer shows the version once. `docs/PILOT-OFFER.md` matches
  the site: one workflow, thirty days, €4,500, no discount or rush tier.
  `tests/test_website_offer.py` fails if "Design Partner", an insurability claim,
  a missing price, a duplicated version stamp or a missing `/standards` link
  comes back, and if the deployed mirrors drift from `website/`.

### Fixed

- **`epi oversight report` no longer counts a forged copy.** A file that is a
  different version of a case the customer's log reported was listed as a
  mismatch and then counted in the outcome, model and approval totals — two
  forged "Denied" copies could outvote the one decision the customer actually
  holds. It is still listed with its reason, but `decisions_in_period`,
  outcomes, models and approvals skip it (`sealed.excluded_forged` in JSON;
  "not counted" on the page and in the console). Files that were never reported
  at all are still counted: that is a delivery gap, not a forgery.

- **The DEMO trust page prints the bytes it serves.** Every card's byte count
  was stale (a 17,748-byte file labelled 498,868), on the one page whose claim
  is that you can check it. The hashes were right, which is how the numbers
  survived a test that compared hashes only. Fixed in `website/` and the
  tracked mirrors, with a test that compares the printed size to the served
  file and a test that every mirror serves identical bytes.

- **`epi verify --witness-log` never calls a tampered file "re-packaged".** The
  re-packaged branch matched on the content digest alone, so a file whose
  evidence was rewritten after the seal (manifest untouched) came back as
  `WITNESSED … re-packaged` — the vendor's own reassurance handed to the
  forger. Both branches now compare the members with the signed manifest: same
  members is a genuine re-package, different members is `MISMATCH`, "altered
  after the report, not re-packaged".

- **The Pages build guards the offer that exists.** It warned unless
  `plans.html` contained two retired tiers, so it warned on the real page and
  would have stayed silent if they came back. It now requires the offer the
  site sells and warns when a retired one returns; a test parses the lists out
  of the build script and checks them against the page. `.gitignore` also
  ignores root `node_modules/` and `founder/`.

- **The Decision Record now explains the decision.** `epi export-summary` - the
  document handed to a customer, regulator or affected person - printed "Final
  decision recorded: Denied" with no reason, no rule, no model, and called a
  signed approval "not a signed approval" while `epi verify` reported it signed.
  It now shows the outcome, the principal reasons, the data and rules relied on,
  the served model version, the approver exactly as `epi verify` classifies them
  (including "signed; key not pinned by this verifier"), the archive SHA-256 and
  the command to check it. Tests fail if the reason, the basis, the served model
  or a verified approval is missing.

- **The homepage leads with the customer's question.** H1: "When your customer
  asks why your AI made a decision, hand them a file they can check." The hero
  shows a real decision record - sealed, signed and downloadable - instead of a
  layer inspector. Every value on the card is asserted against the shipped
  artifact, so the page cannot describe a record it does not ship.

### Added

- **`epi oversight report` - the period-shaped question, answered.** A folder of
  decision files answers nothing on its own; the question a bank or an insurer
  asks is "over these three months, what did your AI decide, which model
  answered, who approved it, and which cases can you not produce?" The command
  joins the sealed files, the customer's witness log and the customer's
  `--expect` list, and reports: decisions by outcome (normalised, so `DENY` and
  `deny_claim` are one outcome), model versions with first/last seen, approvals
  kept distinct (pinned / signed-but-unpinned / absent / invalid / sealing key
  only), cases reported but never delivered, cases expected but never sealed,
  and the files that do not match the witness log. `--out` writes one page a
  customer can keep; `--json` for dashboards; `--fail-on-gaps` for a scripted
  check. See `docs/OVERSIGHT.md`.

- **The browser verifier can use the customer's witness log.** `/verify` now
  takes `received.jsonl` next to the `.epi`, with the same matching as the CLI:
  exact file/manifest hash, then the content digest, then the case by goal. A
  re-sealed forgery that passes integrity and signature now reads
  *"This is not the version your witness recorded"* on the no-install path.
  Signed logs report `NOT CONFIRMED` until a witness key is pinned, because the
  page holds no trust anchor.

## [4.8.0] - 2026-10-30

### Fixed

- **The browser verifier called every approved file tampered.** `epi review
  approve` adds `review_timestamps/` (the RFC 3161 token for that approval)
  after sealing; the CLI knew that folder is post-seal, the browser's allowlist
  (`website/js/home-verify.js` and its three mirrors) did not. Any file a human
  had signed was reported as *"changed after it was sealed — don't rely on it"*
  on the no-install path. Fixed, with a browser test that drops an approved,
  timestamped file and requires integrity to pass.

- **`epi verify` now says what the AI decided**, in one line read from the
  sealed steps: `Decision: deny_claim({"reason": "excluded peril"})`, or the
  `agent.decision` outcome and its rationale when no tool call is present.

- **Tool-call decisions were dropped from the sealed record.** `wrap_openai()`
  and `wrap_anthropic()` copied only `role` and `content` off each response, so
  an agent that decided by calling a tool - which is how most agents act - was
  sealed as `content: null`, with the tool name and its arguments missing. Both
  now seal every `tool_calls` / `tool_use` block (id, name, arguments), a flat
  decision at the top of the step (`tool_calls` / `tool_uses`, plus
  `arguments_parsed` when the payload is JSON), the served model
  (`served_model`), the provider request id (`response_id`),
  `system_fingerprint`, `created` / `stop_reason`, and the request settings that
  shaped the answer (`temperature`, `top_p`, `max_tokens`, `top_k`, `seed`,
  `tool_choice`, plus the names/descriptions of the tools offered). Streaming
  records the same identity fields, and Anthropic stream `input_json` is decoded
  into `input`. `log_llm_call()` had the same defect and is fixed with it.
  The viewer now shows `Called deny_claim({...})` for a response with no prose.
  **If you are on 4.7.0, your records are missing the decision itself.**

- **Host detail in sealed artifacts.** `environment.json` no longer captures
  `USER`, `HOME`, `PWD`, `PYTHONPATH` or `VIRTUAL_ENV` (the username and folder
  paths), the interpreter path/argv/PIDs, or the CPU model and memory. Withheld
  fields are listed in `host_details.fields`. `scripts/check_artifact_privacy.py`
  reports any committed sample that still carries host detail.

- **Every committed sample was leaking the builder's machine.** 16 shipped
  `.epi` files still carried a username, folder paths, interpreter path, argv,
  PIDs, CPU model or memory in `environment.json` - including `assets/sample.epi`
  and the `demo_refund` copies. All are re-sealed
  (`scripts/reseal_sample_privacy.py`, which replaces the snapshot, recomputes
  the payload hashes and signs again), the stale `VERIFY.txt` is regenerated at
  the current version, and the gate now runs in CI as its own job plus a test on
  every platform. `real_llm_refund_case.epi` is renamed `refund_case.epi`
  (nothing showed a live model produced it) and the unlinked
  `epi-official/assets/sample_new.epi` is gone.

### Added

- **`epi witness report` — what the customer's witness knows, by case.**
  Without `--cases` it lists every case in the log with how often, and when, it
  was reported. With `--cases <file|dir>` it matches each sealed file to the log
  and reports `WITNESSED`, `MISMATCH`, `NOT IN WITNESS LOG` or `NOT CONFIRMED`;
  `--json` for scripts and `--fail-on-unwitnessed` to exit non-zero. This is the
  check a signature cannot make: a vendor who re-seals a changed decision signs a
  perfectly valid file, and only the customer's own record shows the bytes they
  were handed are not the bytes that were reported.

  Cases are labelled the way the customer names them: `record(case_id="CLM-1001")`
  travels in the hash-only witness payload, so the report says `CLM-1001`, not a
  workflow uuid. When the vendor re-runs a case under a new workflow id, the
  report matches it on the goal and says *"a different version of 'Adjudicate
  claim CLM-1001' was reported"* instead of "never reported" — and
  `epi verify --witness-log` now returns the same verdict (`MISMATCH`,
  "DIFFERENT VERSION") for a re-sealed copy of a case it has a report for,
  rather than the weaker "NOT IN WITNESS LOG".
  `--expect cases.csv` takes the claim numbers the customer already knows and
  marks any with no witnessed record as `MISSING` — so a claim that was never
  sealed at all is visible, not silently absent.

- **`session.decision(...)`** — the flat form, without opening an `agent_run`:
  `epi.decision("deny_claim", rationale=..., basis=...)`. `agent.decision()`
  inside `agent_run` is unchanged.

- **`examples/witness_pilot/` — the forged re-seal, demonstrated.** Four isolated
  homes (vendor, approver, customer, forger). The vendor seals and reports a
  hash-only line; the approver signs with their own key; the customer pins both
  fingerprints, keeps the log and verifies. Then the vendor's key re-seals
  `approve` → `deny`: plain `epi verify` says **Integrity Verified / Signature
  Valid**, and `epi verify --witness-log` says **NOT THE VERSION REPORTED TO
  YOU**. A CI workflow runs it so the demo cannot rot.

- **An approval now says when it was signed, and a third party proves it.**
  `signed_at` sits inside the payload the approver's key signs (approval
  version 1.1.0; 1.0.0 entries stay valid). After signing, the approval's review
  hash is timestamped with RFC 3161 by the same pinned authorities as the seal
  (FreeTSA, DigiCert) and the token is stored at
  `review_timestamps/<id>.json`, beside the record. `epi review <file> show`
  prints the independent time; `epi review <file> approve` stamps by default
  (`--no-timestamp` for offline, and an unreachable authority is recorded as
  `unavailable` rather than blocking the approval). `epi approvers add
  <file.epi>` can now pin the *approval* key when the supplied fingerprint
  belongs to it, not just the sealing key.

- **`agent.decision(basis=...)`** records the data a decision relied on, next to
  `decision` (outcome) and `rationale` (reason).

- The insurance sector demo ships a labelled `DEMO KEY` approval with a real
  FreeTSA token; pin the printed fingerprint to see it classified as
  `human_signed`.

## [4.7.0] - 2026-10-28

### Added

- **Pilot kit: run the whole story end to end.** `examples/pilot_kit/` holds a
  LangGraph refund agent that runs with **no API key** (deterministic scripted
  graph; `--openai` optional), records two approval requests, and a demo script
  that walks vendor → approver → bank in three separate `EPI_HOME` dirs: seal
  with a vault key, approve both requests with the approver's own key, then have
  the bank pin both fingerprints and run
  `epi verify run.epi --policy strict --require-human-approval`. It also proves
  the failure paths (one byte tampered → non-zero; one approval missing →
  `INCOMPLETE`) and that the bank's home holds no private key. Run it with
  `bash examples/pilot_kit/run_pilot_demo.sh`. Two new documents:
  [docs/PILOT-GUIDE.md](docs/PILOT-GUIDE.md) for the vendor and
  [docs/BANK-REVIEWER-BRIEF.md](docs/BANK-REVIEWER-BRIEF.md) for the bank's
  reviewer, whose every command is run by the demo and asserted by a test. A CI
  workflow runs the demo on changes to the code it depends on, so it cannot rot.

- **"Break the seal" public challenge (credit-only).** `CHALLENGE.md` states
  exactly what counts as a break (an intact+signed file whose steps differ from
  the published original; `--require-human-approval` passing without the
  approver's key; a tampered file shown as intact in the browser; a wrong signer
  fingerprint; a verifier crash/hang/code execution), what does not (stolen keys,
  social engineering, attacks on hosted infrastructure), and the safe-harbour
  rules (private report first, 90-day disclosure). `challenge/` holds the
  published artifact sealed and approved with challenge keys whose private halves
  are held offline, `challenge/check_submission.py` prints BREAK / NO BREAK for
  criteria a–d locally, and `scripts/make_challenge_artifacts.py` regenerates
  everything (writing private keys only to a temp dir outside the repo).
  [GOVERNANCE.md](docs/GOVERNANCE.md) still says no bug bounty: this is credit only.

- **Cross-check the public witness mirror (`epi witness check --mirror`).**
  Compare the live witness against the public `epi-witness-checkpoints` mirror
  (a raw.githubusercontent.com base URL or a local clone; `--offline` works with
  local files). It fails with a plain reason when a mirrored day differs on the
  live side (`head_hash`, `count` or `signature`), when a mirrored day is
  missing from the live witness (history rewritten), or when the witness key
  changed without a key-rotation entry. A day that exists only on the live side
  is fine — the mirror lags by up to a day. The mirror script is now
  append-only: it verifies every checkpoint signature with the published key,
  never rewrites an existing day, and exits non-zero with "history change
  detected" so the workflow fails instead of rewriting history.
  `mirror-template/` holds the README and `checkpoints/` placeholder to copy
  into the new public repo; the workflow cross-checks the mirror before pushing
  and still succeeds trivially while the secrets are unset. See
  [docs/WITNESS.md](docs/WITNESS.md).

- **Honest approval labels in every browser screen (step 3c).** The public
  `/verify/` page and the offline viewers no longer present an approval as a
  verified human decision. An in-run `agent.approval.response` reads
  "Agent-reported: <reviewer> approved <action>"; a gateway link reads
  "Gateway link click (not a signed approval)" (or "by a logged-in user", or
  "older gateway"); a client-claimed label reads "Agent-reported (claimed X; the
  gateway did not accept it)". The page decision line is labelled
  "Decision (agent-reported)" and never painted green from an agent step.
  A 1.2.0 signed approval is verified **in the browser** where it can be
  (canonical `review_hash`, Ed25519 signature, `artifact_binding`), and shows
  "Signed approval (approve|deny) for <id>, key fingerprint XXXX XXXX XXXX XXXX
  … pin approvers with `epi approvers add` and run
  `epi verify --require-human-approval` to confirm who"; a record that fails any
  check shows "Invalid signed approval (does not match this file)" and never
  the name; one signed by the sealing key says so. The embedded approver name is
  only ever shown as "(claimed name: …)". The fingerprint matches
  `epi_core.keys.key_fingerprint`, asserted in Chromium for three keys.

- **Human-signed approvals (`epi approvers`, `epi review approve`,
  `epi verify --require-human-approval`).** A `.epi` can now prove "a specific,
  known person approved this exact decision" with a signature from **that
  person's own key**. The verbatim format, the approval block inside the
  existing `reviews` list, the 1.2.0 review version, the five honest
  classifications, and the per-request `--require-human-approval` rule are
  documented in [docs/HUMAN-APPROVAL.md](docs/HUMAN-APPROVAL.md).
  - New `epi_core/approvers.py` + `epi approvers add|list|remove|keygen|link`.
    Approver keys live in `EPI_APPROVER_KEYS_DIR` (default
    `~/.epi/approver_keys/`), never the agent keys dir; the approver registry is
    separate from the trusted *signer* registry, so pinning a vendor's sealing
    key cannot make it an approver. `epi approvers add` refuses a key that is a
    local agent key or a pinned signer unless `--force` (with a warning).
  - `epi review <file.epi> approve --approval-id <id> --decision approve|deny
    --as <name>` verifies first, shows what is being signed, refuses
    self-approval (the sealing key), refuses an unknown `approval_id`, and signs
    only with a key from the approver keys dir.
  - `epi verify` gains a `human_approval` report field and a single
    `Human approval:` line that summarises the run's sealed requests
    (`VERIFIED` / `INCOMPLETE` / `DENIED`), and `--require-human-approval` FAILs
    unless every sealed approval request has a human-signed approval (or a
    case-level approval). `--policy strict` deliberately does **not** imply it.
  - Only the `approver` role counts: a key pinned with another role alone is
    never `human_signed`. An approval whose `approval_id` is not a sealed
    request is listed separately and never makes the status `verified`.
  - `review_version` moves to `1.2.0`. The record shape is unchanged, so an
    already-deployed 4.6.x verifier computes the same content hash and raises no
    tamper alarm — it just shows a signed review, never "human approved".
  - `agent.approval.response` / `approved_by` are labelled "reported by the
    agent (not signed by a person)" wherever the CLI prints them;
    `approval_id` is now an explicit field of `approval_request()`.
- **Signing keys in an HSM or cloud KMS (`epi keys link`).** A key name can now
  point at an Ed25519 key held in a PKCS#11 HSM, AWS KMS
  (`ECC_NIST_EDWARDS25519`) or Google Cloud KMS (`EC_SIGN_ED25519`). The
  private key never leaves the vault. Signatures are standard Ed25519, so the
  `.epi` format and every verifier are unchanged. Every signing path (record,
  gateway, review, witness report, SCITT) signs through the vault. Each
  signature is checked against the vault's public key, the vault key is pinned
  at link time (a swapped key is refused), and `EPI_REQUIRE_EXTERNAL_KEY=1`
  refuses key files on disk. Optional extras: `[pkcs11]`, `[aws-kms]`,
  `[gcp-kms]`. See `docs/KEY-CUSTODY.md`.

### Changed

- **Behaviour change: the demo exports HTML pages that no longer ship.** The 24
  checked-in `demo-*.html` copies of the eight sector demos (under `website/`,
  `site/`, and `examples/`) were stale: each embedded a **4.6.3** viewer, so they
  showed 4.6.3's approval and verification wording to anyone who opened one, and
  nothing linked to them. They are deleted, and
  `scripts/generate_sector_demo_epis.py` no longer exports HTML — the `.epi` is
  the evidence *and* the viewer. Open one with `epi view <file>`, or drop it on
  <https://epilabs.org/verify>. If you linked to `/assets/demo/demo-*.html`,
  link the matching `.epi` instead.
- **Behaviour change: a vault key is required before `epi keys link`, and EPI
  will not quietly make a key file when one is required.** With
  `EPI_REQUIRE_EXTERNAL_KEY=1` set and no key linked, sealing used to write an
  unencrypted `default.key` — unusable for vault-backed sealing and enough to make
  the following `epi keys link` refuse. Sealing now stops with *"no vault key
  linked: run 'epi keys link …'"* and writes nothing. `module-path` is accepted
  in a PKCS#11 URI as a query attribute (canonical) **or** a path attribute.
- **`pytest` names the file when the tracked-file guard fires.** A test run that
  dirties the checkout used to fail with only "git diff differs from session
  start". The guard now hashes each watched tracked file and prints every path
  that changed, and it no longer trips on files that were already dirty before
  the run started.
- **Docs split into public and internal — and the leak that motivated it.**
  `docs/` is published as a website, so `docs/internal/` was world-readable:
  `https://spec.epilabs.org/internal/BANK-READINESS-EXECUTION-PLAN.md` served
  the bank-readiness plan to anyone. Internal material now lives in the
  repo-root `internal/` tree: the bank-readiness assessment and execution plan,
  the swallow audit, the coding-agent prompts, and the org trust bundle design
  note (moved out of `docs/design/`). No public doc links into `internal/` any
  more — the enterprise briefing, the docs map, `ARCHITECTURE.md`, `SUPPORT.md`,
  `docs/adr/0003-witness-first.md`, `CLOUD`, `DATA-RETENTION`, `WITNESS`,
  `ROADMAP` and `docs/api/README.md` now state that the detail is internal
  without pointing at it. `tests/test_docs_placement.py` enforces both halves.
  This makes the material **unlisted, not secret**: `internal/` is still inside
  a public repository, so anything that must stay genuinely private does not
  belong in this repo at all.

- **Gateway approval clicks are now labelled by who made them (behaviour
  change).** A click by a **logged-in gateway user** is recorded as
  `approval_source: "gateway_link_authenticated"` and still satisfies a policy's
  "approval required" rule in `epi analyze`, labelled "gateway-attested
  (logged-in user), not a signed approval". An **anonymous** link click is
  `"gateway_link_unsigned"` and is treated as self-reported (`P6 Agent Approval
  Gap — Self-Reported`), so it no longer satisfies that rule. Neither is a
  signed approval: `verify_human_approvals()` never reports them
  `human_signed`, and `--require-human-approval` still fails on both. Events
  recorded by older gateways keep their stored `"gateway_human"` label, keep
  satisfying the rule (no flipped results for old cases), and gain an
  informational note that anyone with the URL could trigger them. For a signed
  approval use `epi review <file.epi> approve` (step 3a).
  `approval_source` is a **claim, not a proof**: it is a plain string, so the
  gateway's capture endpoints (`/capture`, `/capture/batch`, `/capture/llm`, the
  proxy paths) demote a client-supplied gateway label to
  `raw_api_unverified` and keep it as `claimed_approval_source`; only the
  gateway's own approval route writes the real labels. In an SDK recording the
  agent writes its own steps, so the analysis approval checks remain
  **heuristics** — the only cryptographic proof is
  `epi verify --require-human-approval` with a signed approval.

- **Data-only is now the default seal; the embedded HTML viewer is opt-in
  (behaviour change).** `record()`, `epi demo`, `epi run` and `epi record` now
  write a small `legacy-zip` `.epi` with **no** `viewer.html` member and no
  outer polyglot HTML — a 5-step demo drops from ~507 KB to ~17 KB, small enough
  to email. The artifact verifies identically with `epi verify` and still opens
  in the local viewer via `epi view` (which regenerates the viewer locally).
  Pass `--with-viewer` (or `record(..., with_viewer=True)`) to embed the
  self-opening **envelope-v2** polyglot shell instead. `epi migrate` preserves
  whichever form an artifact already has; `epi refresh-viewer` now **refuses** a
  data-only file unless `--with-viewer` is given, rather than silently
  re-adding a viewer. `epi verify` output is unchanged, including the key-bound
  seal-timestamp line.

### Fixed

- **One story for low-severity observations (issue #157).** A `low`/`info`
  heuristic finding (e.g. P11b orphaned `tool.call`) made `epi analyze` print
  `FAULT DETECTED` while `analysis.json` said `fault_detected: false` and the
  seal summary said "no heuristic issues flagged". Faults are now medium+ only;
  `epi analyze` prints "No anomalies detected" plus an "Observations" line, and
  the summary reports "N low-severity observation(s) — not a fault".
- **`VERIFY.txt` states the sealing version, not a hardcoded one.** It now lists
  `EPI Version:` (the artifact's `producer_version`) and `Spec Version:`, and the
  correct command (`epi verify <file>`, with a `python -m epi_cli verify`
  fallback). The refresh-path template was updated to match.
- **`manifest.policy` is populated when a policy was actually applied.** It was
  always `null` even with `policy_load_status: "loaded"`. It now carries the
  formal evaluation (`policy_id`, `version`, `status`, rule IDs,
  `violation_count`) when loaded and stays `null` when the policy is `absent` or
  `failed`.
- **Seal timestamps now bind the signing key.** `record()` packed the file
  unsigned, stamped that first pack (so `imprinted_public_key` was `null`), then
  signed a repack with `EPI_NOTARIZE=0`. The timestamp is now taken on the
  signed repack, once the key exists, so `imprinted_public_key` is the sealing
  key and `epi verify` reports `sealed by key <fingerprint> no later than
  <gen_time>` with `timestamps.key_binding: "key-bound"`. Verify also rejects a
  file whose signing key was swapped after sealing (`imprint_mismatch`) instead
  of recomputing the imprint with the recorded key and passing. Seals made
  before this change keep verifying exactly as before as `"contents-only"` —
  no silent upgrade, no new FAIL. See `docs/VERIFICATION_CONTRACT.md` and
  `docs/KNOWN_LIMITATIONS.md`.
- **The embedded viewer no longer shows a file-integrity PASS it did not
  compute.** `_create_embedded_viewer` baked `integrity: {ok: true}` at pack
  time, so a `.epi` whose sealed evidence was rewritten after sealing still
  displayed a green "N checked / 0 mismatches" in the viewer's diagnostic matrix
  when opened by double-click — the display layer lying about the very thing EPI
  exists to catch. The pack-time viewer now bakes no verdict (`ok: null`), and
  the matrix shows a pass only when the page actually hashed the members against
  the signed manifest (an authoritative `epi view` context, or a live check
  against the archive); otherwise it reads "NOT VERIFIED HERE — drop this file on
  epilabs.org/verify". The fail-closed path for a known failure is unchanged.

### Security

- **Hardened gateway approval links.** The approval link is now a single-use,
  expiring capability instead of an unauthenticated GET/POST that recorded on
  its own. `GET /api/approve/<workflow>/<approval>` renders a confirmation page
  and records **nothing** (mail scanners pre-open links); only the POST records,
  once, with a token (≥256 bits, stored as SHA-256 only in the gateway's SQLite
  store) that is bound to that workflow + approval and expires after
  `EPI_APPROVAL_LINK_TTL_HOURS` (default 72). The body token doubles as the CSRF
  token. `reviewer` is never taken from the query string: the authenticated
  principal when gateway auth is on, otherwise `approval-link (identity not
  verified)`. A missing, wrong, expired or reused token returns the **same**
  403; attempts are rate-limited per client IP (60/min). Every value
  interpolated into the gateway's HTML and the approval email is escaped, and
  links issued before this change stop working (no fallback). See
  [docs/HUMAN-APPROVAL.md](docs/HUMAN-APPROVAL.md).
- **Approvals could be forged with the agent's own key, or claimed from an
  unauthenticated link.** Before this release a review signature trusted the
  public key embedded in the signature itself, so the agent (or anyone holding
  the file) could present a "signed review" as a human approval; and a plain GET
  on the gateway approval URL recorded a decision, so a mail scanner could
  approve on its own. An approval is now `human_signed` only when it is signed
  with a key pinned in the verifier's **approver** registry and differing from
  the sealing key, and `epi verify --require-human-approval` is the only
  cryptographic way to assert a person approved. See
  [docs/HUMAN-APPROVAL.md](docs/HUMAN-APPROVAL.md).

## [4.6.3] - 2026-10-23

Security and honesty release. **4.6.2 on PyPI did not contain these
verifier/identity fixes** even though parts of the docs described them; this
section is the authoritative list of what changed after 4.6.2. **4.6.3 was
uploaded on 2026-10-23 with the project API token because Trusted Publishing
was still unconfigured. The 4.6.3 wheel has no PEP 740 attestations (its PyPI
provenance endpoint returns HTTP 404). Configure Trusted Publishing before
4.6.4.** See `docs/RELEASING.md`.

### Security

- **Display-layer forgery is caught by `epi verify` (red-team F-01).** The
  outer polyglot viewer is byte-identical to the sealed `viewer.html` member,
  whose SHA-256 is in the signed `file_manifest`. 4.6.2 only checked the
  unsigned, self-referential `reserved_tail[0:32]` copy, so an attacker who
  edited the viewer and recomputed that copy still got `Integrity: Verified`.
  `epi verify` now checks the outer region against the signed value (for legacy
  envelope-v2 files whose signed `file_manifest` lists `viewer.html`) and
  reports `FAIL — Integrity compromised`.
- **The viewer no longer paints a verdict it cannot support (F-02).** A baked
  envelope failure can never be upgraded to green; missing data defaults to
  unverified.
- **Identity wording stops implying a pin that does not exist (F-19).** A DID
  key verified only against its own DID is reported as
  `SIGNER SELF-ASSERTED (DID)`, with `pin_source` stating why a key counts as
  known. Only an out-of-band pin earns `IDENTITY PINNED`.
- **Remote trust registry remains informational**, and pinned local signing
  keys no longer make unrelated senders fail.
- **Hardening:** decompression-bomb guards and Cloud trust-link validation
  (red-team batch #159 / PR #162).

### Fixed

- **Default redaction no longer destroys evidence values (P0-3/B2).** Bare
  9–10 digit numbers are no longer matched as SSN/phone. Those patterns now
  require separators or a `+`/parentheses, and a bare number is redacted only
  when the field name itself is PII (`ssn`, `phone`, `mobile`, …). New
  `redaction.allowlist_fields` exempts explicit non-PII fields.
- **`epi demo` no longer silently pins the local key (B3).** The vendor's own
  files show the documented `LOCAL` state instead of `IDENTITY PINNED`;
  pinning is an explicit `epi keys trust`.
- **`epi cloud storage set --help` no longer crashes** on Rich markup (B4).
- **A damaged/altered file opened by double-click shows an explanation**
  instead of a blank page (B5), and the neutral banner says how to verify
  (B6).
- **`epi view --extract` marks a failed-seal output folder `_ALTERED` (B7).**
- **`epi keys trust` only suggests `--witness-log` when a witness log exists
  (B8).**
- **`epi export trace` explains the unsigned alternative** when
  `--transcript-uri` is missing (B9).

### Docs

- Corrected product-version claims, canonicalization/test vectors, policy and
  trust tables, viewer section names, `EPI_KEY_PASSWORD`, plan limits, SCITT
  wording, telemetry wording, and stale roadmap/website/release notes.
- `FILE-SAFETY.md` lists the real inert JSZip URLs and a working
  `epi export trace` example.
- `RELEASING.md` records the 4.6.2 attestation gap and the four Trusted
  Publisher fields.

## [4.6.2] - 2026-10-22

First PyPI upload of 4.6.2 (GitHub had a tag; Trusted Publishing was not
configured, so `pip install` stayed on 4.6.1).

Release/tag alignment: the `v4.6.2` tag was re-pointed on 22 Oct to
`623c22cf`, which contains the #143 viewer fail-closed fix and the #145
pack-time fix — the same tree the PyPI wheel uploaded that day was built
from (verified: the wheel's `epi_core/container.py` carries both fixes). If
you fetched the tag on 20–21 Oct, re-fetch; the earlier position predated
#145.

### Security

- **Viewer fail-closed on envelope tamper (#141, #143).** Outer display-layer
  edits left inner ZIP hashes intact and the live browser check overwrote the
  baked envelope failure with INTEGRITY VERIFIED. A baked envelope verdict
  (`__envelope_header__` / `__polyglot_viewer__`) can never be upgraded to
  green; missing data defaults to unverified; the loading placeholder is no
  longer green. **This fixed the in-viewer badge only.** `epi verify` in
  4.6.2 still accepted a display-layer forgery whose unsigned
  `reserved_tail[0:32]` copy had been recomputed; the signed
  `file_manifest` check ships in 4.6.3.
- **Remote trust registry remains informational** (shipped in 4.6.1; still
  true here).

### Added

- **EPI Cloud login from the terminal.** `epi cloud login` (no flags) shows a
  short code; type it at cloud.epilabs.org/auth/device and the CLI picks up
  a push-only key by itself (RFC 8628 device flow). Flag version
  (`--url/--org/--api-key`) kept for automation. `epi auth login` is an
  alias of the same flow.
- **One account system.** Website Sign In and the CLI use EPI Cloud only;
  the old Render login is retired (see docs/CLOUD.md).
- **Cloud setup dashboard.** Guided start (company → computer → first run →
  customer → trust link) then tabs for Runs, Customers, Trust links and
  Computers & keys. Trust links are scoped to one customer by default.
- **Evidence pack (M6).** One "Download evidence pack" button on trust pages
  zips the whole link in the reviewer's browser (never on the server): every
  artifact's hash-checked bytes, `trust.json`, `witness.json`, `README.txt`
  with the exact offline verify commands, and `MANIFEST.json` with SHA-256
  per file. Witness lines arrive link-scoped behind the share token, each
  with a per-line Ed25519 receipt checkable offline (`epi verify
  --witness-log witness.json --witness-pubkey ...` — the key in the file is
  never trust; reviewers pin it from the well-known endpoint and the
  checkpoints repo); revoked keys ride with
  reasons. Full-log consistency stays covered by the signed daily checkpoint;
  per-line Merkle inclusion proofs are planned, not present.
- **Key registry (M5).** Vendors register **public** keys (`epi cloud keys
  push` reads only `*.pub` and refuses anything else); anyone can read the
  history at `/o/{slug}/keys.json`, shown on trust pages with revocations
  and reasons. Revoked keys are kept as tombstones (hard delete refuses them;
  a mistaken revoke is recovered with `epi cloud keys unrevoke`).
  Registration is informational only and never a pin: `epi keys trust
  --from-cloud {slug}` still requires the exact fingerprint confirmed with
  the sender, and refuses revoked keys.
- **Customer-owned storage (M4).** Every sealed `.epi` can also go straight
  to the vendor's own S3-compatible bucket (`EPI_STORAGE_URL=s3://bucket/prefix`,
  endpoint override for MinIO/R2/GCS, credentials from AWS env/profile).
  Outbox-first with bounded background delivery: sealing never fails or slows
  down, offline seals queue and `epi cloud storage flush` retries. EPI Cloud
  never sees these bytes or credentials - it only shows the recorder's
  health heartbeat as vendor-reported. New: `epi cloud storage
  show|set|test|flush`, `docs/STORAGE.md` (write-only bucket policy,
  Object Lock guidance).
- **Witness verdicts say what happened (#131).** A witness receipt signed
  by a key that is not the EPI witness reads NOT CONFIRMED ("STAMP NOT
  FROM THE EPI WITNESS"), never MISMATCH — MISMATCH means the file bytes
  differ.
- **Witness stamps get through (#132).** The recorder stamps with a
  distinctive client User-Agent (proxies were blocking the default one),
  with honest hints: 401 means re-run login, 403 means a network block.
- **Demo tells the truth (#133).** `epi demo` prints "Witnessed by EPI
  Cloud" (or why not, with the fix) and one Next step; the Runs list shows
  a short id and seal time under each title, goal-less runs show
  "Run 29e5812b", and every non-witnessed badge explains itself. Re-pushing
  refreshes a stale witness status and fills in a missing customer tag —
  never replacing one.
- **Walkthrough fixes (#134).** Sign out works (fetch POST, no more
  `Origin not allowed`); the guide says 3 steps; plan limits say
  "customers"; `epi cloud login` nudges after 30 silent seconds; trust
  pages explain counts before the first checkpoint.
- **Cloud customer overhaul (#135).** Team endpoints (members, invites,
  remove member, never the last owner) with an invite page; dashboard plan
  bar with usage; customer names match case-insensitively; closed
  customers free their plan slot; device login resolves the customer first
  (no dead keys); expired share links don't count toward limits; trust
  page catches viewer-tampered files; three security fixes (invites bound
  to the invited email, runs can't be moved between customers, reviewer
  drop-zone checks the embedded viewer).
- **Founder plan admin.** A founder-only page (`/admin`) lists every
  workspace with owner, usage and a plan picker — no more D1 console for
  plan changes. Every change is audited. Unlimited plans show a short
  "Plan: <Name> — unlimited" with no Upgrade link.
- **Paid plan limits match the pricing note (#139).** Startup: 3 customer
  relationships and 1,000 evidence files (1-year retention). Growth: 15
  relationships and 10,000 files (7-year retention). Limits speak in
  customers, never internal metric names.

### Fixed

- **Pack-time viewer carries VERIFY.txt; prohibition guards see original
  case (#145).**
- **CI signing uses the org key, not a throwaway.** `epi annex pack` (and
  `sign` / `multi-sign`) now import `EPI_SIGNING_KEY` — a 64-hex Ed25519
  seed — as the named key when it does not exist locally, instead of
  minting a disposable key. A green compliance-gate run now proves the
  signature came from the org's key. New `KeyManager.import_hex_seed()`.
- **Independent JS verifier can read real artifacts.** `docs/epi-verifier/`
  located the ZIP via a magic value that envelope-v2 files never have, and
  its bundled Ed25519 core could not verify a signature. It now finds the
  payload via the `EPI_ZIP_PAYLOAD_START` marker (legacy ZIP still works),
  uses the same proven crypto core as the shipped viewer, and verifies
  signatures for real 4.6.2 and legacy-zip seals.
- **`epi integrate guardrails` is listed.** The target existed but was
  missing from the help text and the command summary.
- **Docs matched to code.** `docs/`: Annex IV commands, EU AI Act evidence
  claims, EPI-SPEC required/optional members, trust-level table, canonical
  hash references, witness render strings, telemetry opt-in wording, Cloud
  plan entitlements, and the gateway/Cloudflare deployment notes now match
  the implementation. New: `docs/FILE-SAFETY.md`, `docs/adr/`, `docs/api/`,
  `docs/DPA.md`, `docs/SUBPROCESSORS.md`, `docs/DATA-RETENTION.md`,
  `docs/MIGRATION.md`, `docs/ROADMAP.md`, `docs/GOVERNANCE.md`,
  `SUPPORT.md`, `CODE_OF_CONDUCT.md`, `CODEOWNERS`, Dependabot, CodeQL,
  Scorecard, SBOM, and Sigstore-signed releases with `SHA256SUMS`.
- **Smaller Cloud fixes.** D1 migrations run before every cloud deploy (prod
  sign-in repair); device-code guess throttling; push-only `status`
  explains instead of dumping 403; witness exports enforce trust-link
  inbox scope.

## [4.6.1] - 2026-10-13

### Security

- **Remote trust registry is informational only.** A key listed only in
  `https://epilabs.org/.well-known/epi-trust-registry.json` no longer counts
  as trusted: the file is unsigned, so anyone controlling it could otherwise
  make every verifier accept their key. Such keys report
  `LISTED … (informational; not a pin)`, stay `UNKNOWN` (WARN under standard,
  FAIL under strict), and `epi verify` prints
  `Registry: listed as "<name>" by epilabs.org (not a pin)`. Remote
  revocations are still honoured. `--policy strict` never fetches the list:
  strict is local-only and needs no network. That also means strict never
  resolves `did:web`: an unpinned `did:web` key FAILs under strict until you
  pin it (`epi keys trust --from-did did:web:<domain>`, then phone-confirm
  the fingerprint). Remote revocation entries apply only to keys you have
  NOT pinned, and only under `standard` (strict never fetches): your own
  pins and revocations (`epi keys revoke` / `unrevoke`) are decided only
  by you — EPI Labs cannot overrule them through the unsigned list.

- **Share links really expire.** `epi share` uploads default to 7 days
  (max 30) and are deleted afterwards: expired shares return 410 Gone
  ("This link has expired") even before the hourly purger removes their
  files. Anonymous uploads are capped at 10 per hour per IP (429 beyond
  that). This enforces the retention the privacy page promises.

## [4.6.0] - 2026-10-12

**Highlights:**
- Offline RFC 3161 timestamp validation for seal and checkpoints.
- Customer witness on every seal (hash-only, outbox-first).
- Hash-chained gateway exports with capture-time checkpoints.
- did:web identity onboarding and key pinning.
- Checkpoints moved off the agent's hot path (background submit).

### Fixed

- **Bank-side safety from three rounds of user walkthroughs.**
  - A witness log entry for the same workflow but a different copy is
    `✘ FAIL — NOT THE VERSION REPORTED TO YOU` (`Witness: DIFFERENT VERSION`), never
    "FILE ALTERED"; the file's own integrity is reported as it is. Gateway witness reports
    carry `case_id`.
  - `epi keys trust <file>.epi` requires `--fingerprint` matching the file's key (a file can
    carry anyone's key). Verify output never suggests pinning from the file being checked;
    a DID line says whether it was resolved or only claimed.
  - Revocation applies to the key (every pin with it shows revoked); `epi keys unrevoke`
    undoes it; revoked-key reasons no longer advise re-pinning.
  - Under the default policy, incomplete evidence (`Forensic: FAIL`) is WARN, not PASS.
  - `epi audit` checks the real hash chain; an altered file FAILs every domain, is rated
    `altered` and exits 1. `epi view` (also `--extract`) exits 1 on an altered file.
  - Every printed hint uses the one recommended command:
    `epi verify FILE --policy strict --witness-log received.jsonl`.
- **Witness tooling.** `epi witness serve` (the customer receiver, now installed with the
  package), `epi witness drop` for undeliverable reports, clearer flush hints (no secret vs.
  wrong secret). `epi gateway export` reuses the DID and witness URL of `epi gateway serve`
  on the same storage dir. The gateway no longer creates a stray `./evidence_vault/`.
- **Pinning and repacking hardening.** A case file can never replace a pinned sender's key
  (`--overwrite` from an `.epi` is refused; rotate from the sender's key file or DID). `epi
  refresh-viewer` refuses altered files and files sealed by someone else's key, and a
  refreshed file stays `WITNESSED`. A file re-packed by a zip tool gets one clear error in
  verify, audit, view and export-html, and `--report` is still written. Restarting `epi
  gateway serve` without flags keeps the saved DID and witness URL.
- **Fingerprints on the vendor side.** `epi keys generate`, `did` and `list` print them.
- **No-timestamp seals are announced, and no longer hang.** All configured time-stamp
  services are asked in parallel with a 10 s default (`EPI_TSA_TIMEOUT`), so a network that
  silently drops traffic costs one wait instead of 30 s per service. When no timestamp is
  obtained, sealing prints one line naming the services and the fix (`EPI_TSA_URLS`, or
  `EPI_NOTARIZE=0` to skip).
- **A seal missing from your witness log is never a clean PASS.** `epi verify --witness-log`
  downgrades PASS to WARN with "never reported to your witness log" — what a re-run or
  re-sealed case looks like. A witness log path that cannot be read now FAILs instead of
  being silently skipped. A tampered file no longer shows a green WITNESSED line.
- **One key fingerprint everywhere.** `epi verify`, `epi keys export`, `epi keys trust`,
  `epi keys list`, the witness log and `VERIFY.txt` all show the same fingerprint, grouped
  for reading aloud (`4148 fb59 a148 a6dc`). `epi keys list` also lists pinned keys.
  `epi keys trust` accepts a vendor's `did.json` or the base64 key `epi keys export` prints.
- **Witness delivery is visible at seal time.** One line: delivered, or queued with the
  reason and `epi witness flush`. `epi witness flush` exits 1 while anything is undelivered
  and hints at `EPI_WITNESS_SECRET` on 401/403.
- **`record()` file paths.** A bare name (`"demo.epi"`) still goes to `./epi-recordings/`;
  a path with a folder (`"./demo.epi"`, `"out/demo.epi"`) is written exactly there. An
  existing non-empty file is never replaced silently: the new seal goes to `demo-2.epi`
  (`EPI_OVERWRITE=1` restores replace-in-place). "Next:" hints print the real path.
- **Local SCITT receipts are labelled as such.** `epi-register` without `--service` says the
  receipt is self-issued, and `epi verify` shows `Transparency: LOCAL (self-issued receipt,
  not an independent ledger)` instead of `VERIFIED (SCITT)`.
- **`epi gateway serve` ignored its flags, including `--access-token` (security).** The CLI
  imported `epi_gateway.main`, whose module-level app is built from the environment at import
  time, before exporting its flags, then ran that stale app. `--storage-dir`,
  `--retention-mode`, `--proxy-failure-mode`, `--webhook-url`, `--access-token` and
  `--users-file` were silently ignored: a `0.0.0.0` bind with `--access-token` ran with auth
  disabled. uvicorn now runs the `create_app` factory after the env is set. Regression since
  v4.5.0 (never published to PyPI).
- **A file sealed by a key you did not pin now FAILs.** When the verifier has pinned other
  parties' keys and the file was sealed by none of them, `epi verify` (standard policy)
  returns `FAIL — NOT A KEY YOU TRUST` with exit 1 instead of `WARN` / exit 0, and no longer
  suggests pinning the key from the file itself. The user's own auto-pinned key (`epi demo`)
  does not count as a pin for this rule.
- **`epi view`, `epi audit` and `epi export-html` flag tampered files.** `view` printed a fixed
  "Seal OK"; `audit` ticked "Cryptographic" from the signature alone; `export-html` packaged an
  altered file as a shareable page. They now report `ALTERED`, show `✗ FILE ALTERED`, and refuse
  to export, respectively.
- **Verify headline names what failed.** `SEAL FAIL — FILE ALTERED`, `SEAL FAIL — SIGNATURE
  INVALID`, `FAIL — NOT A KEY YOU TRUST`, or `FAIL — SEAL INTACT, REQUIREMENT NOT MET` (e.g.
  `--require-timestamp` with no timestamp), instead of `SEAL FAIL` for all of them. The
  `--require-timestamp` reason is a sentence, not appended to "Integrity verified…". A FAIL is
  no longer re-labelled "VERIFIED (enforcement downgraded…)".
- **`epi-register demo.epi` finds `epi-recordings/demo.epi`**, like `epi verify` and `epi view`
  (README 60-second path).
- **Gateway docs match the code.** Defaults are `full_content` / `fail-closed`; install with
  `pip install "epi-recorder[gateway]"`; runbook port 8787 and relative links.
- **`--tsa-root` now applies to checkpoint timestamps too.** `epi verify --tsa-root PATH`
  previously added trusted TSA roots for the seal timestamp only; SDK checkpoints
  (`epi_core/checkpoints.py` `verify_checkpoints()`) and gateway capture checkpoints
  (`epi_core/case_store.py` `verify_capture_checkpoints()`) still used pinned roots plus
  `EPI_TSA_TRUST_ROOTS`. Both verifiers take an optional `trust_roots` passthrough and the
  CLI builds the list once (`_tsa_trust_roots`: pinned + `--tsa-root` + env) for all three
  paths. Custom-TSA checkpoints report UNVERIFIED without the flag and valid with it.
- **Checkpoint `UNVERIFIED` prints as `[WARN]`, not `[FAIL]`.** The SDK checkpoint block in
  `epi_cli/verify.py` now matches the gateway block (`CAPTURE TIMESTAMP UNVERIFIED`).
- **Seal timestamp scope is stated plainly.** A `valid` seal timestamp proves "these contents
  existed no later than T"; in the default `record()` flow (`imprinted_public_key` null) it
  does not bind the signing key. See `docs/VERIFICATION_CONTRACT.md` and
  `docs/KNOWN_LIMITATIONS.md`. Customer docs (`docs/IDENTITY-ONBOARDING.md`) now recommend
  `epi verify run.epi --require-timestamp --witness-log received.jsonl`.

### Changed

- **Core vs experimental split (no code deleted).** README project layout and new `docs/SCOPE.md`
  name the core (`epi_recorder`, `epi_core`, `epi_cli`, `epi_gateway`, viewers, `pytest_epi`,
  `website/`) vs frozen experimental surfaces (MCP, portal/billing, TRACE + AGT, guardrails,
  `website-v2/`, remote SCITT) under the rule "no new surface until three external companies use
  the core". Tests carry an `experimental` marker: the release gate runs
  `-m "not browser and not experimental"` with a separate non-blocking experimental CI job.
  The keep-warm schedule is disabled (nothing core depends on Render); the demo fails seal-time
  timestamps fast (`EPI_TSA_TIMEOUT=5`).

### Added

- **did:web identity onboarding.** `epi keys did --domain vendor.com [--path agents/claims] [--key default]`
  writes `did.json` and prints the DID, the exact hosting URL and free hosting options;
  `record(..., did=...)` / `EPI_DID` (gateway: `did_web` setting) binds it into the seal; `epi keys trust
  --from-did did:web:vendor.com --name vendor` resolves once, pins locally and prints the fingerprint for
  out-of-band confirmation. Verify shows red `NOT A KEY YOU TRUST (you have pinned: ...)` when pins exist
  but the file's key is untrusted (soft `NOT_PINNED` when no pins exist at all), supports `--offline`
  (DID declared but unresolved; local pins decide), and accepts any listed key for rotation. Guide:
  `docs/IDENTITY-ONBOARDING.md`.
- **Gateway exports are hash-chained with capture-time checkpoints (issue #26).** Projected steps carry
  `prev_hash` (`CHAIN_START` genesis, same JCS construction as the SDK recorder) after the ordering freeze,
  so trimming after export breaks the chain; exports also attest `total_steps`. The gateway worker maintains
  a running chain over raw capture events in acceptance order, checkpoints the head to the TSA throttled per
  case, and the export bundles `artifacts/capture/events.jsonl` plus `artifacts/capture/checkpoints/`.
  `epi verify` recomputes the raw-event chain and reports `CAPTURE TRIMMED` on deletion and `CAPTURE
  CHECKPOINT MISMATCH` on reorder (10k-event export measured at ~4 s). Old unchained exports verify on the
  pre-chain path as before — no migration.
- **Customer witness on every seal.** With `EPI_WITNESS_URL` (or `record(..., witness_url=)`, comma-separated
  for several customer systems) every sealed `.epi` is reported at seal time as a hash-only payload
  (`schema: epi-witness/v1` — workflow id, manifest/file hashes, key fingerprint, step count; no content,
  goal only with `witness_include_goal=True`). HMAC header when `EPI_WITNESS_SECRET` is set, plus an Ed25519
  seal signature verifiable with the vendor's pinned key. Outbox-first (`~/.epi/witness_outbox.jsonl`) with
  daemon-thread delivery and a bounded wait, so witnessing never fails or slows the seal; `epi witness flush`
  retries the undelivered and `epi witness status` lists entries. `epi verify --witness-log received.jsonl`
  reports WITNESSED / NOT IN WITNESS LOG / MISMATCH (a mismatch FAILs). Gateway case export witnesses through
  the same settings. Reference receiver in `examples/witness_receiver/`; customer guide in `docs/WITNESS.md`.
  `send_signed_webhook` moved to `epi_core/webhook.py` (re-exported from the gateway module, behaviour unchanged).
- **RFC 3161 timestamps are now validated offline by `epi verify` (4.6.0).** Seal time stamps a recomputable
  imprint (`epi-tsa-imprint/v1`: workflow id, creation time, sealing key, payload file hashes) with two
  independent TSAs (FreeTSA + DigiCert; `EPI_TSA_URLS` overrides, `EPI_TSA_URL` still a single-URL override).
  Verification checks the imprint, CMS signature, critical timeStamping EKU and chain to pinned roots shipped
  with the package (`epi_core/assets/tsa_roots/`), for seal tokens and heartbeat checkpoints alike. New flags
  `epi verify --tsa-root` (repeatable) and `--require-timestamp`; `report.timestamps` and
  `facts.timestamp_verified` in JSON output; AIUC-1 Accountability gains timestamp evidence without claiming any
  control. Pre-4.6 tokens report legacy/presence-only and never change the decision; the browser viewer still
  does not validate and says so.

- **Per-tool sign-in declarations** (`_meta.securitySchemes`, `oauth2` with one scope) on all four tools, for hosts that read
  them, and a test that every tool sets all three directory hints explicitly. The seal tool's comment now says plainly that
  it sends a hash to a public time-stamp service.

- **Privacy, terms and support pages, and a ChatGPT app submission pack.** `/privacy`, `/terms` and
  `/support` describe what the hosted connector actually does (retention hours come from the code), with
  the contact set by `EPI_SUPPORT_EMAIL`. The server now deletes expired sealed files on a timer and forgets
  rate-limit addresses after an hour, so those promises hold on a quiet server. Publishing EPI in
  ChatGPT's app directory is the route to working on every plan.
- **`/seal` takes the export zip as downloaded.** Upload the ChatGPT or Claude data-export zip
  directly (sharded `conversations-000.json` files included), pick one conversation by part of its
  title or its number, and large histories are read one conversation at a time with safe size limits
  (30 MB zip, 80 MB unzipped). This is the route for ChatGPT plans without custom connectors.
- **ChatGPT connector support, tested end to end.** Tools now carry titles and confirmation hints
  (sealing is a write that touches nothing outside the server; verify, read back and compare are
  read-only), so ChatGPT asks for confirmation only where it should. A new test replays ChatGPT's
  whole connection sequence against a real server (OAuth discovery, registration with ChatGPT's
  redirect URI, PKCE with the resource parameter, tool calls, refresh). Docs have current setup steps.
- **Seal a conversation without a chat model: `/seal` page.** Upload a Claude or ChatGPT
  chat export (or paste the text) and get a sealed `.epi` with the exact words and the export's
  real times, plus the same view and download links. Sealing through a chat host makes the model
  re-type the whole conversation into a tool call, which hosts can pause and a model can shorten.
  The original export's SHA-256 is recorded as the first event. Public, size- and rate-limited.
- **View a sealed file in the browser with nothing installed.** Each seal now returns a
  `view_url` (alongside `download_url`) that opens the sealed record as a web page, sandboxed
  and protected by the same expiring link token, and a `how_to_view` note that points to
  epilabs.org/verify for saved files. A raw `.epi` only downloads in a browser, so a new
  user had no way to look at the result without installing `epi-recorder`.
- **Natural requests now reach the sealer.** The seal tool's description and the server
  instructions say that "seal / save / export this chat" means this tool, not a Markdown
  file, and the connector offers two one-click prompts ("Seal this conversation", "Seal
  your last answer") so nobody has to word a request.
- **Sign in with GitHub for the evidence connector** (`EPI_IDP_ISSUER=github`). The simplest
  free way to name the person who sealed a file: a GitHub OAuth app, no review, and the
  sealed file records the public username (email only if the person opts in). Same rules
  as the OpenID Connect path: shown only when integrity and signature pass, never proof
  of who typed the conversation.
- **Optional sign-in for the evidence connector.** When an operator configures an
  OpenID Connect provider (`EPI_IDP_ISSUER`, `EPI_IDP_CLIENT_ID`,
  `EPI_IDP_CLIENT_SECRET`; Google, Microsoft Entra, Okta, Auth0), the approve
  page offers "Sign in and approve". The verified account is written into the
  sealed file's signed `environment.json` (`sealer_identity`), gives that person
  one stable signer across reconnects, and is shown by the viewer and
  `epi verify` only when integrity and signature passed. The email is included
  only if the person leaves the box ticked. Anonymous one-click approval stays
  the default and is unchanged. The identity is the sealing server's statement:
  it does not prove who typed the conversation.
- Optional `EPI_APPROVE_PASSPHRASE` and per-caller / server-wide storage quotas
  for the evidence connector.

#### MCP evidence connector (`epi_mcp`)

- Seals carry an honest provenance record: `caller_provided` capture scope,
  per-event timestamp source (caller vs server-received), per-event
  `fidelity` (verbatim / summary / hash_only), a real `prev_hash` chain, and
  the sealer's own caveats as declared known gaps. The viewer shows those
  caveats directly above the timeline.
- Stable per-caller signing identity derived from `EPI_OAUTH_SECRET` /
  `EPI_SIGNING_SEED`, so a signer survives restarts and `epi keys trust`
  pinning lasts. OAuth clients and refresh tokens are signed tokens (no
  database needed).
- Expiring browser download links; sealed files the server wrote are deleted
  when the link expires. `epi_verify` / `epi_export_summary` / `epi_compare_runs`
  accept the returned `artifact_id`.
- Step origin is labelled correctly (`user.message` is `user`, not `reasoning`);
  tool calls without a name are flagged; declared omissions are counted.
- Model-facing tool text no longer uses phrasing that host safety systems can
  misread as a request to expose reasoning; oversized records fail fast with a
  way forward. Requires `mcp>=2.0`.
- Schema: `CapturePath` gains `caller_provided`.

### Changed

- **`epi verify --aiuc1` no longer prints PASS or FAIL next to AIUC-1.** Each domain now reads "evidence found",
  "some evidence found" or "no evidence found" (`FOUND`, `PARTIAL`, `NOT_FOUND` in JSON, including the verify
  portal's `aiuc1.overall` and its signed attestation), with a note that these are EPI's own checks and not an
  AIUC-1 result. The overall line is `FOUND` only when every domain is, `NOT_FOUND` only when none is, and
  `PARTIAL` otherwise. **Society** no longer requires the analyzer to have found faults (a clean run scored
  lower than a faulty one) or two kinds of redaction; it now checks that a complete analysis was sealed.
  Scripts that compared these values to `PASS`/`FAIL` need updating.
- **The wording Claude and ChatGPT read from the connector states facts instead of giving orders.** Phrases such as
  "Do not write a Markdown file", "Replace passwords" and "tell the user" could read as steering and make a host more
  cautious. They now say what is true (a Markdown file is not a signed record). A test fails if directive wording returns.
- Tool titles are also set inside each tool's annotations, as the Claude connector directory expects.
- **Repository cleanup: removed top-level debug files and moved developer scripts to `scripts/dev/`. No behaviour change.**
- **Connector text is leaner and phrased to avoid host safety pauses.** The tool description,
  server notes and one-click prompts shown to the model are about 40% shorter and no longer
  mention decision rationale, host-supplied or system text, or "every message / word for word".
  The summary-fidelity hint moved into the seal warnings. A test checks all model-visible
  text for risky phrasing.

### Fixed

- **Checkpoint timestamping no longer blocks the agent's step.** `RecordingContext.add_step` called the TSA
  synchronously (up to a 30 s HTTP timeout per heartbeat). Heartbeats now only enqueue
  `(index, event_count, chain_head)` to a per-recording daemon thread that calls `create_checkpoint`;
  `finalize()` drains the queue for at most `EPI_CHECKPOINT_DRAIN_SECONDS` (default 10) before sealing and
  records unfinished checkpoints as a runtime gap. Each checkpoint stays bound to the chain head at enqueue
  time, so imprints are unchanged.
- **Internal sales templates are no longer publicly deployed.** `website/outreach.md` (cold-email templates and
  target-company lists) was synced into `site/`, `verify_portal/static/` and `epi-official/`. All four copies are
  removed, and both sync paths (`scripts/sync_website.py` and `npm run build`) now refuse to copy any `website/`
  Markdown other than `README.md` into public outputs, with a test pinning it. The file's "August 2, 2026" EU AI Act
  date was also stale (Annex III high-risk obligations apply from 2 December 2027 under Regulation (EU) 2026/1744);
  no other non-archive public file carried that date.
- **A redaction note no longer counts as an unlabelled event.** A `redaction.omitted` event describes what was left out and
  has no text to mark verbatim or summary, so it no longer triggers "events do not say whether their content is verbatim".
- **The seal result carries a copy-ready `share_text`** (view link, download link, SHA-256, expiry). In one real chat the
  assistant rebuilt the view link itself, using the hash as the id and dropping the access token, so the link did not work.
- **The seal summary counted events by the names the caller sent.** A chat that sent `tool_call` reported `tool_calls: 0`
  and listed `user_request` while the sealed record said `user.message`. The counts now use the same canonical kinds.
- **`epi_verify`, `epi_export_summary` and `epi_compare_runs` now accept `artifact_id`.** Their descriptions told the chat
  assistant to pass the artifact id, but the parameter was named `epi_path`, so the call was rejected. Both names work.
- **Near-miss event kinds are read as the real ones.** Chat models often send `user_request`, `assistant_response` or
  `tool_call`. The sealer mapped none of them, so it warned "No user message" on a record full of user messages and the viewer
  labelled them wrongly. These now map to `user.message`, `assistant.message`, `tool.call` and so on, and the name the
  caller sent is kept in the step's provenance.
- **Viewer no longer shows `+0.000s` on every row of a chat seal.** Chat hosts give no per-message times, so the sealer
  stamps its own receive time. Those rows now say "received" instead of an offset that reads as a measured gap.
  Times a caller supplied still show offsets. The trusted RFC 3161 timestamp on the file is unchanged.
- **A slow public time-stamp service could make a hosted seal fail.** Every seal waits for a free RFC 3161
  service (freetsa.org) for up to 30 seconds. When it was slow or down, the seal call outlasted what the
  chat host would wait and the host reported a server error, even though nothing was wrong with the record.
  The hosted server now waits at most 6 seconds (`EPI_TSA_TIMEOUT`; the local CLI keeps 30), seals without the
  timestamp, and adds a warning that no trusted timestamp was obtained. The signature and hash chain are
  unaffected.
- Remote callers no longer get the whole sealed file back as base64 text when view and download links exist
  (a small chat was over half a megabyte, filling the chat model's context). Local and stdio use is unchanged.

- **Viewer showed a valid signature as INVALID** when signed metadata contained
  non-ASCII text (an em dash, an accent, a checkmark in the goal). The browser
  viewer decoded `manifest.json` as Latin-1; it now decodes UTF-8. Applies to
  every sealed file's embedded viewer, the hosted viewer mirrors and the 40
  embedded demo pages. Python verification was never affected. A repo-wide test
  blocks the old pattern.
- **`epi view` / `export-html` showed "scope undeclared (pre-v artifact)"** for
  every artifact: the capture manifest and checkpoints were missing from the
  data passed to the viewer.

### Security

- **Hosted connector: every approved caller signed with one shared key, and a caller could choose where
  the server writes.** The seal tool forced the caller to the server operator even over HTTP, so all people
  sealing through the connector shared one signing key and one storage quota (per-person signers and quotas
  only worked when the tool was called directly). Separately, `output_path` was honoured from the network,
  letting an approved caller make the server write a file at any path it could write to, and skip the quota.
  Now the caller the server identified is kept, `output_path` is ignored for anyone but the local operator, and
  verify, read-back and compare accept only the `artifact_id` returned by sealing over the network (file paths
  remain for local stdio use). **Signers change:** files sealed through the hosted connector before this fix
  carry the old shared key; new ones carry a per-person key, so re-pin trusted signers.

### Documentation

- **AIUC-1 evidence document rewritten to claim only what EPI does.** It no longer calls EPI "the definitive" container or says it "satisfies" AIUC-1 domains; it lists what each domain's evidence covers and does not, explains that `--aiuc1` PASS/PARTIAL/FAIL are EPI's own evidence checks rather than AIUC-1 results, and notes that the default SCITT receipt is local, not independent. No behaviour change.
- **Honest badges, architecture overview, consistent spec labels, fixed links.** README uses the real Release Gate CI badge; new `ARCHITECTURE.md` describes the packages and integrity model from the code; `docs/spec/` version labels read 4.5.0; `docs/README.md` archive links are marked archived and README presents them in one Archive row. No behaviour change.

### Ops

- `keep-warm` also pings the MCP connector so the first seal of a session does
  not hit a cold start.

## [4.5.0] - 2026-10-04

### Behavior changes (read before upgrading)

- **Gateway `serve` defaults are now fail-closed**: `--retention-mode`
  `redacted_hashes` → `full_content`, `--proxy-failure-mode` `fail-open` →
  `fail-closed` (`epi_cli/gateway.py`, matching library defaults).
- **CORS closed by default**: `allowed_origins` `["*"]` → `[]`. Set
  `EPI_GATEWAY_ALLOWED_ORIGINS` explicitly to allow browser origins.
- **Client `x-epi-failure-mode` header ignored**: the server setting always
  wins; a proxied agent can no longer downgrade enforcement per-request.
- **Non-loopback bind requires auth**: `epi gateway serve --host 0.0.0.0`
  without `--access-token`/`--users-file` refuses to start.
- **`/metrics` requires auth when gateway auth is configured**.
- **AGT exporter `epi_signature_valid` now means verified**: previously
  presence-only; adds `epi_signature_present`.

### Docs

- TSA wording is presence-only everywhere ("token present, not validated").
- `VERIFICATION_CONTRACT.md` lists every verdict; browser never exceeds CLI.
- `KNOWN_LIMITATIONS.md` current (PyPI line, gaps, strict sprint rule).

## [4.4.8] - 2026-09-26

### Security — container and browser verifier

- **Zip-slip guard in `refresh_viewer`** `container.py`: payload extraction now rejects `../` entries (same guard `unpack` already had). Regression test poisons a payload and asserts `ValueError`.
- **Browser JCS parity** `epi_viewer_static/crypto.js` (inlined into every sealed viewer): escape-decoding tokenizer fix, JCS number encoding (`900.0` hashes as `"900"`), offset-to-UTC datetime normalization, era-aware legacy handling, CBOR-v1 honest-unsupported path, `key_name` binding check. Proven by an 11-fixture Node↔Python byte-equality harness plus a live Python-seal → browser-verify round-trip (valid / relabeled-key / tampered / v1).
- **Portal parity** `website/js/epi-manifest-preimage.js`, `website/js/home-verify.js` (+ synced mirrors): same JCS number/datetime fixes, v1 honest error, genesis-anchored chain audit. Proven against Python hashes including the 4.3.0 golden and a synthetic legacy-with-float manifest.

### Fixed — one canonical dispatch, strict chain, honest decisions

- **Unified canonicalization dispatch** `serialize.py:canonical_format_for`: sign, signature-verify, and chain-verify previously answered differently for old/missing/malformed `spec_version` (three answers for input `"foo"`). One function now decides CBOR (1.x) vs legacy JSON (2.x–pre-4.4.1) vs JCS; legacy normalization deduplicated into shared helpers. Round-trip test signs and verifies across 13 version inputs.
- **Strict step chain** `verify.py`: genesis marker (`CHAIN_START`) allowed only at index 0 — mid-chain restart is reported as possible truncation; index sequence anchored at 0; pre-chain artifacts pass loudly with a warning instead of silently.
- **Unsigned no longer outranks signed** `trust.py`: unsigned-intact under STANDARD is now WARN (was PASS — stripping a signature upgraded your verdict while signed-unknown only gets WARN).
- **Coverage honesty** `verify.py --verbose`: names what file hashes do not cover (mutable review files, SCITT receipts, self-asserted manifest on unsigned artifacts).
- **Verify portal** `verify_portal/main.py`: passes the real `spec_version` to chain verification (was `None`, which only worked by coincidence) and anchors its sequence audit.

### Docs

- **EPI-SPEC alignment**: header table (restored `format` byte, documented `viewer_sha256` tail split), marker-based parsing rule, MIME clarification, the three canonicalizations + dispatch table, corrected signing preimage (`signature` excluded only), true `file_manifest` exemption list, `CHAIN_START` genesis, and the two-`payload_hash` naming trap.

## [4.4.7] - 2026-09-26

### Fixed — Viewer/CLI agreement on findings (screenshot-review follow-ups)

- **§6 advisory styling**: heuristic-only observations no longer render inside the green all-clear block; they get an amber "Pattern Noted (advisory — not a fault)" block `web_viewer/app.js, styles.css`
- **§3 banner counts all patterns**: the verdict note names the total detected count with the primary headline instead of the primary alone
- **1-based step numbers everywhere**: CLI completeness gaps (`verify.py`), viewer primary/secondary flag steps now use 1-based step numbers matching the analyzer `step_number` and the §4 log
- **Sealed `controls_failed` undercount**: auto-extracted policy evaluation no longer resets the baseline failure count (`container.py`) — new seals report the true total
- **Disclosure**: artifacts sealed before this fix may report `controls_failed` lower than the failed entries in `results` (baseline failures were dropped when auto-extracted rules were present). The `results` array itself was always complete — recount from `results`, not the header field. See `KNOWN_LIMITATIONS.md`

## [4.4.6] - 2026-09-10

### Fixed — Viewer shows the version that sealed the file (Task 1)

- **Seal-time `producer_version`** `schemas.py:ManifestModel` new optional field, stamped by `container.py:pack` from the sealing package version (never backfilled on load; omitted from the signature preimage when absent so pre-4.4.6 seals still verify)
- **Viewer header/footer** `container.py:_create_embedded_viewer` + `view.py:_create_decision_ops_viewer` now render `manifest.producer_version` (fallback `spec_version`) instead of the verifier's installed version — a 4.4.1 artifact opened with 4.4.6 installed reports 4.4.1
- **Two labelled fields**: header shows `Spec_Version (envelope)` (canonicalization selector, unchanged) alongside `Producer_Version (sealed by)`; §8 appendix carries both plus `"epi-recorder"`
- Browser preimages (`epi_viewer_static/crypto.js`, `epi-manifest-preimage.js`, `epi-verify-core.js` mirrors) omit null `producer_version`, matching `serialize.py:MANIFEST_OMIT_NONE_FROM_HASH`
- Regression test `tests/test_producer_version.py` (seal → manifest version == package version)

### Breaking — Stricter verification (correctness)

- **Trust ranking** `UNSIGNED` now `LOW` not `MEDIUM` above `signed-unknown`; `32B/64B` length enforced `trust.py:239,124`
- **Trailing bytes** after `EOCD` now `FAIL` `container.py:623` (was `PASS` injection)
- **Header transplant** `artifact_uuid/created_at_micros` cross-checked `container.py:1648`
- **payload_hash** recomputed after `viewer.html/VERIFY.txt` `container.py:1177` (was stale)
- **Gateway** `retention_mode full_content` + `proxy_failure_mode fail-closed` `gateway/main.py:95` (was `redacted_hashes/fail-open`), streaming `501`
- **Billing** unknown `price_id` now `ValueError` `billing.py:127` (was silent `hosted`)
- **Auth** `TOKEN_TTL 90->7` + strict CSRF `auth.py:36,522`

### Fixed — Evidence completeness (14 MUST)

- Streaming `pre_commit` canonical `sha256(messages+model)` + `tool_calls/reasoning` captured `wrappers/openai.py:72, anthropic.py:54, patcher.py:230`
- Guardrails `[:2000]` truncation removed `guardrails/session.py:609`
- SCITT fallback `transparency_ok=None` not `PASS` `verify_portal/main.py:813`
- Verification `verification_class` single-source `schemas.py:compute_verification_class` never `None`
- LangGraph `put/get/list` running-loop safe + nested chains captured `adapters/langchain.py:406`
- Deadletter `litellm/otel/langchain/bootstrap/api` warn + `.epi-deadletter.jsonl`
- Rate-limit `XFF last-entry + CF-Connecting-IP` `verify_portal/main.py:583`
- Packaging `cryptography<51 typer<0.28 rich<16` `pyproject.toml:58`, `setup.py` gateways, `docker 3.12`, demos re-sealed `payload_hash` fix

### Docs

- `KNOWN_LIMITATIONS.md` `Fixed in 4.4.6` audit trail, `spec 4.4.3->4.4.5`, `.well-known` mirrors synced

### Fixed — NICE batches (B1/C1/D1/D2/B2)

- **B1 viewer genTime** `TSTInfo.genTime` parsed at seal into `notarization.json:tsa_genTime` `notarize.py`; extractor hardened (UTCTime/fractions/TZ) `view.py:434`; viewer shows `host · time` `web_viewer/app.js:636`
- **B2 TRACE strict** signed export fail-closed on placeholder `transcript_uri`/`transparency` `trace_exporter.py:strict`; CLI `--sign` requires `--transcript-uri`; golden updated to `steps.jsonl` hash
- **C1 Merkle RFC6962** leaf `sha256(0x00||entry_hash)` `scitt.py:126` (was index-prefixed); verify accepts legacy receipts; portal + mock synced
- **D1 Redis persistence** opt-in `EPI_GATEWAY_REDIS_URL` shared sliding-window limiter `gateway/main.py` (fail-deny on outage); quota already SQLite-persistent
- **D2 auth local users** plaintext `password_hash` rejected `auth_local.py:37`; `password:` warns deprecation; `epi gateway hash-password` migration helper; world-readable users-file warning
- **Leak** OTel best-effort deadletter gated behind `EPI_DEADLETTER=1` `opentelemetry.py:425` (was unconditional raw-steps write); `*.epi.deadletter` gitignored
- **Legacy EPI1** header-size probe instead of fixed 16B `container.py` (was rejecting spec-conformant files); audit tool + SPEC §2.2 aligned
- **Windows fallback** VBS launcher probes payload start (bare/EPI1/envelope) + `ChrB` InStrB fix + stale temp sweep + cscript compile gate `platform/associate.py`
- **Tests** aligned stale expectations (nested chains captured, UNSIGNED LOW) + demo subprocess works without pip install `dev.py`
- **Redact** user-declared literal secrets via `record(redact_secrets=[...])`, `EPI_REDACT_SECRETS`, config `literal_secrets`
- **Audit** resurrected as plain command (group callback never parsed ARTIFACT) + honest low rating for signed artifacts
- **Policy** prohibition scans ignore redaction receipts instead of flagging them
- **Billing** empty/unknown Paddle price_id raises (non-2xx, retried) instead of minting Hosted
- **Site** undeliverable Team bullets removed; honest support/SCITT wording
- **CI** gate deps derived from pyproject (no stale pins); fresh-venv harness skips cleanly, Windows venv paths fixed

## [4.4.5] - 2026-09-07

### Fixed — TRACE integration unblocked

- **Pydantic ceiling relaxed: `pydantic>=2.0.0,<3.0.0`.** The `<=2.12.3` cap (a defensive cap from March 2026 with no associated breakage) conflicted with `agentrust-trace==0.10.0`, which requires `pydantic>=2.13.5`, making the two packages uninstallable together. Verified safe before relaxing: full suite on pydantic 2.13.5 gives `1533 passed, 108 skipped` with only 8 pre-existing harness failures (asyncio-loop / Playwright-browser-environment issues that reproduce identically on the pinned 2.12.3 baseline; no traceback touches pydantic), and the signature-critical suites (`test_legacy_preimage`, `test_cross_verifier_parity`, `test_verifier_single_source`) are fully green.
- **Emitter proven against 0.10.0.** `epi export trace` emits the optional `references` block (`rel: behavior-trace`, `digest` equal to the `.epi` sha256), `iter_errors` is empty, and `trace-tests verify --level 0` PASSES with TR-SIG green.

### Notes

- The `cryptography<44`, `typer<0.26`, and `rich<14` ceilings already exclude current PyPI latest releases (50.0.1, 0.27.2, 15.0.0 respectively) and are left untouched this release for separate handling.

---

## [4.4.4] - 2026-08-31

### Fixed — Fail-closed evidence

- **Policy loading now fail-closed with `EPI_ENFORCE=1` / `--policy strict`.** `load_policy()` raises `PolicyLoadError` on malformed `epi_policy.json` when strict, instead of silently downgrading to `heuristic_only`. Manifest now records `policy_load_status` (`loaded`/`failed`/`absent`) so a verifier can tell if a run claiming policy enforcement actually had one. Added `policy_load_status` to `MANIFEST_OMIT_NONE_FROM_HASH` and mirrored in browser verifiers (`website/js`, `epi_viewer_static`).
- **Key fallback no longer silently uses tmpdir.** `_resolve_default_keys_dir` now requires `EPI_ALLOW_TMP_KEYS=1` for `tmpdir/epi/keys`; otherwise raises `PermissionError` with clear message that tmpdir may be cleared on reboot and make artifacts permanently unverifiable.

### Tests

- Updated `FROZEN_MANIFEST_FIELDS` and canonical hash vectors for `policy_load_status`.
- `tests/test_verifier_single_source.py` now also checks `policy_load_status` in embedded viewer.

---

## [4.4.3] - 2026-08-29

First PyPI release after the withdrawn 4.4.2 GitHub-only build. **Do not yank 4.4.1.**

### Fixed — Sealed content completeness

- **Step payloads are sealed in full.** `RecordingContext.add_step` no longer truncates strings at 2000 characters. The viewer still shortens *display* summaries; `steps.jsonl` is the evidence.
- **`manifest.content_truncated`** — new seals set `false` at pack time. `epi verify` **FAIL**s if the flag is `true`. Artifacts without the field (everything shipped through 4.4.1) **WARN**.

### Fixed — Legacy signature preimage

- **`content_truncated` null no longer enters the signed bytes.** Shared omit list for JCS and legacy Ed25519. Frozen goldens under `tests/goldens/`; preflight fails if a spec 4.3.0 golden does not verify.

### TRACE

- `origin.producer` is `epi-recorder/` plus **package** `get_version()`, not the artifact `spec_version`.

### Tests

- Frozen goldens `tests/goldens/legacy-spec-4.3.0.epi` and `legacy-spec-4.4.0.epi` must keep `signature_valid` true. New `ManifestModel` optional fields that are absent from the 4.3.0 golden must be listed in `MANIFEST_OMIT_NONE_FROM_HASH`.
- `scripts/preflight.py` fails if a pre-4.4.1 artifact does not verify `signature_valid`.

### Changed — Homepage honesty

- Hero copy states the seal proves integrity after sealing, not that every call was captured. Builder loop leads with gateway proxy; `record()` is the quickstart.

---

## [4.4.2] - 2026-08-29 — withdrawn before PyPI

**Withdrawn.** The GitHub Release and `v4.4.2` tag were deleted. That build hashed Pydantic's synthetic `content_truncated: null` on the legacy Ed25519 path (`spec_version` before 4.4.1), so every artifact sealed before 4.4.1 failed `Invalid signature` while file hashes still matched. It never reached PyPI. Use **4.4.1** (still on PyPI, truncates step strings) or **4.4.3**. Hotfix landed on `main` before 4.4.3.

### Fixed — Legacy signature preimage

- **`content_truncated` null no longer enters the signed bytes.** `omit_absent_optional_hash_fields` is shared by the JCS hash and the legacy JSON path. Keep `true`/`false` bound.

### Fixed — Sealed content completeness

- **Step payloads are sealed in full.** `RecordingContext.add_step` no longer truncates strings at 2000 characters. The viewer still shortens *display* summaries; `steps.jsonl` is the evidence.
- **`manifest.content_truncated`** — new seals set `false` at pack time so completeness of sealed payloads is asserted, not implied. `epi verify` **FAIL**s if the flag is `true`. Artifacts without the field (everything shipped through 4.4.1) **WARN**: those seals may have truncated strings. Do not treat pre-this-change `.epi` files as complete transcripts.

### Changed — Homepage honesty

- Hero copy states the seal proves integrity after sealing, not that every call was captured. Builder loop leads with gateway proxy; `record()` is the quickstart.

---

## [4.4.1] - 2026-08-29

### Fixed — Wheel, Canonicalization & TRACE Interop (evidence-correctness)

#### Changed

- **Wheel size 11.0 MB → 0.64 MB** — removed `verify_portal` (19.5 MB demo assets, duplicate video) from `pyproject.toml` `packages.find` + `package-data`. Verified via `zipfile` inventory: `verify_portal 150 → 0` files. Hosted demos remain on `epilabs.org`, not in pip wheel.
- **Canonical JSON now RFC 8785 (JCS)** — `epi_core/serialize.py` `_get_json_canonical_hash` and `epi_core/container.py` notarize payload now use `rfc8785.dumps` (hard dep `rfc8785>=0.1.4`) to match `agentrust-trace 0.9.0`. Fixes float `1.0 → 1` divergence. Missing `rfc8785` raises; it does not silently fall back. **Verifier dispatch is version-gated:** `manifest.spec_version` `<4.4.1` → legacy `json` sort_keys (warning at dispatch, including short artifacts with no chain), `>=4.4.1` → JCS, `1.x` → CBOR. New seals use different signature bytes than 4.4.0.
- **Duplicate asset removed** — `verify_portal/static/assets/demo/epi-walkthrough.mp4` identical to parent (SHA256 `9dbbe7eb…` 897609 B) deduplicated.

#### Added

- **`epi export trace`** — Level 0 log-import TRACE Trust Record exporter (`epi_recorder/integrations/trace_exporter.py` + `epi_cli/main.py` `export trace`). Maps `.epi` → `tool_transcript.hash = sha256(.epi)`, `call_count`, `origin.kind=log-import`, `policy.enforcement_mode=declared`, `runtime.software-only`. Validated via `agentrust_trace.iter_errors == 0` and `sign_record`/`verify_record` (both py3.11 store + py3.12). Uses only shipped TRACE v0.2 fields; `references` correctly rejected.

#### Verified

- Old `.epi` (`docs/assets/readme-demo.epi`) still `WARN` (seal valid, chain PASS)
- New `.epi` with `balance=1.0` + `école` now `PASS` on both interpreters (was step 3 prev_hash FAIL before fix)
- `tests/test_core_loop_golden.py` 2 passed
- TRACE `iter_errors 0`, tamper → `InvalidSignature`, stale `90000s` → rejected, `references` → `Additional properties not allowed`

---

## [4.4.0] - 2026-05-31

### Portal Launch, SCITT Service & AGT Interoperability

#### Added

- Live verify portal - Full EPI-OFFICIAL website on Render.
- SCITT transparency service - Live receipt signing and verification.
- AGT adapter - Microsoft AGT mapping layer.
- AIUC-1 compliance mapping - 6-domain audit layer.
- epi export-html - Zero-install browser sharing.
- Auto-SCITT anchoring - Per-workflow receipt embedding.
- DID:WEB trust registry - did:web:epilabs.org identity.

#### Changed

- Render deployment - render.yaml blueprint.
- Railway deployment - railway.toml config.
- Self-hosted runbook - Operations guide.

#### Fixed

- Security audit - 8 flaws resolved.
- SCITT hash consistency - Statement alignment.
- Viewer error handling - Error URLs, 413 handling.
- Portal routing - Explicit routes, redirects.
- Packaging hygiene - verify_portal in wheels.

#### Documentation

- New: AGT quickstart, AIUC-1 submission, SCITT predicate.
- Updated: CLI ref, spec, release docs, README.

---

EPI follows [Semantic Versioning](https://semver.org/) and treats version changes as
**corrections to evidence guarantees**, not just feature updates.

---

## [4.1.0] - 2026-05-14

### Chain Verification & Trust Correctness Release

#### Fixed

- **`prev_hash` chain verification** -- Changed `StepModel` hashing from CBOR to JSON canonicalization via new `format="json"` parameter in `get_canonical_hash()`. Added chain verification to `epi verify` and `chain_ok` to verification reports. Old CBOR-hashed artifacts gracefully default to `chain_ok=True`.
- **Guardrails test skip** -- Added `pytest.importorskip("guardrails")` to 5 tests in `tests/integration/test_epi_guardrails.py` when guardrails is not installed.
- **Typer CLI compatibility** -- Changed `DedupStrategy` annotation from `Literal[...]` to `str` in `epi_cli/importer.py` to avoid `RuntimeError: Type not yet supported` in typer 0.12.5.

#### Notes

- No artifact wire-format changes. Existing `.epi` files remain valid and readable.
- No CLI interface changes. All commands behave the same.

---

## [4.0.3] - 2026-05-03

### Forensic Viewer Redesign & Trust Correctness Release

#### Changed

- **Forensic document viewer -- complete redesign** -- Replaced the 8,382-line SPA (inbox queues, team panels, filters) with a 2,340-line forensic document viewer. New design: numbered sections (section 0-8), monospace aesthetic, expandable step rows with terminal-style JSON expansion, heatmap timeline bar, fixed sidebar navigation. Oriented around case investigation rather than team workspace management.
- **`did_web.py` rewritten to use stdlib `urllib.request`** -- Eliminates the undeclared `requests` dependency. Added `generate_did_document()` helper for self-hosting. Added support for both `publicKeyMultibase` (z-prefixed base58btc) and `publicKeyJwk` (crv=Ed25519) key formats.

#### Fixed

- **`workflow_name` resolution** -- Viewer title and source name always showed UUID in v4.0.2. Both `epi_core/container.py` (`_create_embedded_viewer`) and `epi_cli/view.py` (`_build_preloaded_case_payload`) now read `workflow_name` from the `session.start` step content, which is the authoritative source.
- **Case context not visible** -- `manifest.goal`, `manifest.notes`, `manifest.metrics`, and `manifest.approved_by` are now displayed as section 2 (Case Context) in the forensic viewer.
- **Smart step summaries** -- 14+ step kinds now show human-readable summaries in the evidence timeline instead of raw `JSON.stringify` dumps. Covered: `session.start/end`, `llm.request/response`, `tool.call/response`, `agent.decision`, `agent.approval.request/response`, `agent.run.start/end`, `application.intake`, `credit.check`, `policy.check`, `environment.captured`, `source.record.loaded`.
- **`epi verify` Forensic: FAIL on normal recordings** -- `completeness_ok` in `epi_cli/verify.py` incorrectly required guardrails steps in every artifact. Fixed: `len(iteration_steps) == 0 or all(...)` so empty guardrails step lists are treated as complete. Normal recordings now show `Forensic: PASS`.
- **`VERIFY.txt` always showed `public_key: None`** -- Was written before signing. Now written after signing so it contains the real Ed25519 public key. Also excluded from `file_manifest` to prevent integrity failures on re-open.
- **DID identity missing from `epi verify` trust report** -- Trust report now shows `DID: did:web:...` when the artifact was recorded with a DID:WEB governance binding.
- **Viewer hardcoded signature state to unsigned** -- Signature state is now read from case payload verification result. Properly signed artifacts now show `SIGNED` in the viewer header.

#### Added

- **Simulation framework** -- `simulation/run_simulation.py` with five scenarios (loan happy path, loan policy fault, medical triage, refund compliant, refund policy fault), all passing end-to-end.

#### Notes

- No artifact format changes. Existing `.epi` files remain valid and readable.
- No CLI interface changes. All commands behave the same.
- The viewer fix is a **correction to evidence guarantees** -- previously, auto-open paths and the baked-in viewer could show incorrect trust state, missing case context, and unreadable step summaries.

---

## [4.0.2] - 2026-05-02

### Viewer Consistency & AGT Interoperability Release

#### Fixed

- **Eliminated stale "old viewer" across all open paths** — `_open_viewer()` in `epi_cli/run.py` was using a throwaway temp dir (`epi_view_<uuid>`) and regenerating the legacy embedded viewer (`epi-data` format). It now uses the persistent viewer cache (`~/.epi/view-cache/`) and the current decision-ops viewer (`epi-preloaded-cases` format), matching `epi view` behavior.
- **`EPIContainer._create_embedded_viewer()` now bakes the new viewer format** — the embedded `viewer.html` inside every `.epi` artifact now uses the `epi-preloaded-cases` payload (`cases[]` + `ui` config) instead of the legacy flat `epi-data` format. This fixes:
  - Windows double-click VBS fallback
  - `epi extract` output
  - `epi refresh-viewer` output
  - Offline/email sharing of the baked-in viewer

#### Added

- AGT export features and interoperability adapters:
  - workspace and archive exporters in `epi_recorder.integrations.agt.exporter`
  - `EPIContainer.pack(..., embed_agt=True)` to optionally embed `artifacts/agt_export.json` into `.epi` artifacts
  - identity resolution using the local `epi_cli.identity` mapping to populate AGT `agent` fields
  - compact `agt_compat` summary block in `policy_evaluation.json` for downstream governance systems
- Demo and pitch assets: `demo_assets/README.md` and `scripts/package_demo.py` to create a demo bundle
- Unit tests and automation: added `tests/test_policy_evaluation_agt_compat.py`, `tests/test_workspace_to_agt_exporter.py`, `tests/test_export_identity_resolution.py`, and the reusable verifier `tests/verify_3layer.py`

#### Changed

- Documentation and examples updated to describe AGT export, embedding, and identity mapping workflows

#### Notes

- This release focuses on EPI-side interoperability for AGT without modifying AGT itself; features are opt-in and additive.
- The viewer fix is a **correction to evidence guarantees** — previously, auto-open paths (`epi run`, `epi init`) and the baked-in viewer could display stale or incomplete verification context. All paths now render the same current decision-ops UI.

---

## [4.0.1] - 2026-04-12

### Go-To-Market Layer

#### Added

- **Privacy-first opt-in telemetry**
  - `epi telemetry status|enable|disable|test` now manages local opt-in state
  - no telemetry is sent, and no install ID is created, before opt-in
  - telemetry is limited to non-content metrics such as command, integration type, success/failure, artifact bytes, artifact count, CI flag, Python version, OS, and EPI version
- **Pilot signup**
  - `epi telemetry enable --join-pilot` captures explicit contact consent
  - telemetry can be linked to a pilot profile only with explicit `--link-telemetry` consent
- **Onboarding distribution commands**
  - `epi init --github-action` can create a safe CI evidence workflow
  - `epi integrate <target>` generates examples for `pytest`, `langchain`, `litellm`, `opentelemetry`, and `agt`
- **Gateway telemetry ingestion**
  - self-hosted gateways can enable `POST /api/telemetry/events` and `POST /api/telemetry/pilot-signups` with `EPI_GATEWAY_TELEMETRY_ENABLED=true`
  - telemetry records and pilot signup records are stored separately as append-only JSONL

#### Documentation

- Added telemetry privacy documentation.
- Added legal-safe `.epi` evidence-preparation guidance.
- Added an internal go-to-market execution plan with AGT outreach thresholds, framework PR fallbacks, dashboard beta definition, and contingency paths.

---

## [4.0.0] - 2026-04-08

### `.epi` Envelope Format

#### Added

- **New binary `.epi` outer envelope**
  - newly written artifacts now use an `EPI1` header instead of starting with ZIP magic bytes
  - the envelope stores payload length and SHA-256 so readers can fail fast before opening the embedded evidence payload
- **Dual-format container support**
  - EPI now reads both legacy ZIP-based `.epi` files and the new envelope-based `.epi` files transparently
  - legacy artifacts remain valid and readable
- **Artifact migration command**
  - `epi migrate` converts between legacy ZIP and envelope container formats without changing the inner evidence payload

#### Changed

- **Default wire format**
  - `EPIContainer.pack()` and the normal CLI write paths now default to `envelope-v2`
  - the signed inner manifest remains the trust root for this release line
- **Share and gateway transport**
  - new envelope artifacts are served as `application/vnd.epi`
  - legacy ZIP artifacts keep `application/vnd.epi+zip`

#### Fixed

- **Raw artifact identity during sharing**
  - `.epi` files no longer begin with ZIP bytes by default, which avoids the most common “compressed folder” misclassification path in download channels
- **Container abstraction coverage**
  - `view`, `verify`, `review`, `export-summary`, policy inspection, AGT import, and share validation now route through one shared container layer instead of assuming the outer file is a ZIP archive

---

## [3.0.3] - 2026-04-07

### AGT Front-Door Release Polish

#### Added

- **Microsoft Agent Governance Toolkit quickstart**
  - the public docs now treat `epi import agt` as a first-class onboarding path instead of leaving it buried in examples
  - a canonical `AGT -> EPI` walkthrough now starts from `examples/agt/sample_bundle.json`
- **Imported-evidence trust guidance**
  - current docs now explain the imported artifact surfaces that matter most to reviewers:
    - `steps.jsonl`
    - `policy.json`
    - `policy_evaluation.json`
    - `analysis.json`
    - `artifacts/agt/mapping_report.json`

#### Improved

- **Current release documentation alignment**
  - README, docs hub, CLI reference, policy guide, spec, self-hosted runbook, and flagship explainer now align on `v3.0.3`
  - the current docs set now points at the `v3.0.3` flagship explainer instead of the previous release-line document
- **First-time AGT user flow**
  - the CLI help and importer output now make the `import -> verify -> view` flow more obvious to users coming from exported AGT evidence

#### Notes

- `v3.0.3` is a release-polish line focused on discoverability, trust clarity, and current-doc consistency for the AGT import path.

---

## [3.0.2] - 2026-04-04

### Offline Viewer Packaging Fix

#### Fixed

- **Extracted browser viewer**
  - `epi view --extract` now vendors and inlines `jszip.min.js` instead of leaving a JSDelivr dependency in the generated `viewer.html`
  - extracted viewers now open cleanly in offline and air-gapped environments without remote script loading
- **Embedded and policy editor viewer parity**
  - the shared viewer inlining path now bundles the same JSZip runtime for embedded artifact viewers and the browser policy editor
- **Release audit coverage**
  - wheel auditing now fails if the vendored `web_viewer/jszip.min.js` runtime asset is missing from the built package

---

## [3.0.1] - 2026-04-02

### Front-Door Reliability Patch

#### Fixed

- **Packaged browser viewer**
  - `epi view` now works from a clean wheel install because the `web_viewer` assets ship in the package and are loaded through package resources
- **LangChain callback stability**
  - `EPICallbackHandler` no longer crashes when LangChain omits `serialized` metadata in callback payloads
- **Insurance policy threshold alignment**
  - the built-in `insurance.claim-denial` profile now evaluates the public `amount` field shape while keeping `claim_amount` compatibility
- **Threshold analyzer realism**
  - high-value approval rules now wait for the consequential decision/action instead of flagging intermediate fraud or coverage investigation steps

#### Improved

- **Release audit coverage**
  - wheel auditing now fails if required viewer assets are missing from the packaged artifact
- **Current release docs**
  - release-facing documentation now matches the packaged `3.0.1` behavior and current share/view guidance

---

## [2.8.10] - 2026-03-24

### Notebook Packaging Correction

#### Fixed

- **Source release demo assets**
  - `colab_demo.ipynb` and `EPI NEXUA VENTURES.ipynb` are now packaged in the source distribution
  - older notebook snapshots are explicitly kept out of the release artifact
- **Release audit coverage**
  - release gating now audits the source tarball for the required notebooks and rejects temporary packaging leaks
- **Release honesty**
  - release-facing docs now describe the notebooks as GitHub/source-release assets while keeping the wheel runtime-focused

## [2.8.9] - 2026-03-24

### Colab Viewer Fix and Policy Schema Hotfix

#### Added

- **Branded investor notebook**
  - `EPI NEXUA VENTURES.ipynb` added to the repo as an investor-grade Colab walkthrough

#### Improved

- **Colab demo fidelity**
  - both notebook surfaces now render the actual extracted `viewer.html` inside an iframe so Colab shows the real embedded artifact viewer
- **Release alignment**
  - current release surfaces now align on `2.8.9`

#### Fixed

- **Policy schema compatibility**
  - reusable approval policies now accept both `approval_id` and `id`
  - policy rules now accept list-valued `applies_at`
  - tool-permission evaluation now handles list-valued `applies_at`
- **Notebook product fit**
  - tracked Colab demos now match the current Policy v2 and viewer behavior instead of relying on brittle notebook-only fallbacks

## [2.8.8] - 2026-03-24

### Tight Release Hardening

#### Added

- **OpenAI Agents-style event bridge**
  - `OpenAIAgentsRecorder`
  - `record_openai_agent_events(...)`
  - stream-event mapping into EPI agent steps for messages, tools, approvals, handoffs, memory, and decisions

#### Improved

- **Policy validation UX**
  - `epi policy validate` now accepts both standalone policy files and embedded artifact policies
  - invalid JSON now reports line-and-column diagnostics
  - invalid schema fields now report clearer field-level validation errors
- **Viewer reviewer flow**
  - jumping from failed controls into the timeline auto-opens the target step details

#### Fixed

- **Release consistency**
  - release surfaces aligned on `2.8.8`
- **Windows installer guardrails**
  - regression coverage now prevents unsupported Inno task flags from slipping back into the installer script

## [3.0.0] - 2026-04-01

### Stable Evidence Release Line

#### Added

- **Policy-first workflow surfaces**
  - guided `epi policy init`
  - sealed `policy.json` and `policy_evaluation.json`
- **Insurance/compliance-facing review flow**
  - Decision Record export
  - browser review surfaces for trust, policy, and case evidence
- **Hosted pilot foundations**
  - gateway share routes
  - hosted browser case page

#### Fixed

- **Release packaging and docs**
  - release surfaces aligned around the `3.0.0` evidence workflow and policy model

#### Notes

- `3.0.0` is the stable software line for the current `.epi` evidence specification.

---

## [2.8.7] - 2026-03-24

### Policy v2 Foundation and Trust Hardening

#### Added

- **Policy v2 metadata**
  - `policy_format_version`, `policy_id`, policy scope, approval policy references, rule `mode`, and rule `applies_at`
- **Enterprise control support**
  - `tool_permission_guard`
  - structured `policy_evaluation.json` output sealed into artifacts when policy is present
- **Viewer control review flow**
  - control outcomes panel in the embedded viewer
  - jump-to-step navigation from failed controls into the timeline

#### Improved

- **Policy review clarity**
  - `epi policy show` surfaces policy ID and scope when present
  - policy docs now describe both the current rulebook model and the next enterprise direction
- **Version consistency**
  - installer metadata and current-version docs now align with `2.8.7`

#### Fixed

- **Desktop trust verification**
  - the separate `epi-viewer` app now performs real Ed25519 manifest verification instead of format-only checks
- **Windows association honesty**
  - association repair now fails honestly if post-registration diagnostics are still broken
  - system elevation prefers the current install's adjacent `epi.exe` instead of a stale `PATH` entry
- **Packaging/release hygiene**
  - stale static-file manifest include removed
  - release/version drift checks tightened

## [2.8.6] - 2026-03-22

### Product Hardening and Agent-First Workflow Evidence

This release makes the `v2.8.x` line feel much more like a product for both normal users and AI-agent workflows.

#### Added

- **Agent-first recording surface**
  - `epi.agent_run(...)` / `epi.agent(...)` for direct `record(...)` sessions
  - `get_current_session().agent_run(...)` in `epi run` bootstrap mode
  - first-class agent events for plans, tool calls/results, decisions, approvals, memory reads/writes, handoffs, and pause/resume checkpoints
- **Agent-aware viewer flow**
  - agent timeline filter
  - clearer summaries for agent/tool/approval/memory events
  - case-level highlights for approvals, handoffs, and pause/resume checkpoints
- **`approval_guard` policy rule**
  - explicit policy rule for actions that require an approved response before execution

#### Improved

- **First-run onboarding**
  - `epi init` now behaves more like a setup wizard
  - generated demo content teaches the difference between console evidence and structured workflow evidence
- **`epi run` usability**
  - captures plain `print(...)` output as `stdout.print`
  - distinguishes console-only evidence from richer structured workflow evidence
  - prefers a child script's real `record(...)` artifact over a misleading bootstrap artifact
- **Reviewer trust flow**
  - `epi review` shows trust state first and blocks tampered evidence from review
  - `epi policy show` now works directly on `.epi` artifacts with embedded rulebooks
- **Viewer clarity**
  - better plain-language trust guidance
  - clearer review-first and rulebook-first explanations for non-technical reviewers
- **CLI responsiveness**
  - lazy imports and narrower startup checks make basic commands materially faster on Windows
- **Windows opening reliability**
  - association/open flow now prefers the live `epi view \"%1\"` path to avoid stale viewer launches

#### Fixed

- **Front-door trust issues**
  - onboarding/demo artifacts no longer get noisy `stdout` context-drop faults
  - short healthy workflows no longer trigger misleading context-drop findings
- **Viewer packaging/injection**
  - embedded viewer data is HTML-safe
  - stale generated files are cleared before sealing
  - repeated reviews replace `review.json` cleanly instead of creating duplicate ZIP entries
- **Trust consistency**
  - `run`, `view`, `verify`, and `ls` now interpret signed/unsigned/invalid artifacts more consistently
- **CLI and Windows dev quality**
  - stale standalone test scripts were repaired for Windows encoding/path behavior
  - developer association diagnostics are stricter about stale launcher drift

## [2.7.2] - 2026-03-14

### Bug Fixes & Reliability

This patch release closes a critical verification gap for pre-v2.7.1 evidence files and hardens the CLI across the board.

#### Fixed

- **Legacy Signature Compatibility (Critical)**: `verify_signature()` now auto-detects encoding — it tries **Hex** first (current format) and falls back to **Base64** (pre-v2.7.1 format). Previously, any `.epi` file signed by an older version would fail verification with a cryptic error instead of a meaningful result.
- **Browser Viewer Signature Compatibility**: `crypto.js` (inlined into every new `.epi` file) now applies the same hex-then-base64 fallback, so the built-in HTML viewer correctly verifies both old and new files.
- **`epi associate` Exit Code**: The `associate` command incorrectly returned exit code `1` when the file association was already registered. It now prints a confirmation and exits `0`.
- **Verbose Verify Traceback**: In `--verbose` mode, `epi verify` would print a spurious Python traceback when verification failed (e.g. tampered file). `typer.Exit` is now re-raised before the generic exception handler catches it.
- **Analytics Import Crash**: `import epi_recorder` would crash with `ModuleNotFoundError` if `pandas` was not installed, even for users who never use analytics. Import is now lazy with a clear error on first use.
- **Missing `wrap_anthropic` Export**: `wrap_anthropic` and `TracedAnthropic` were not exported from the top-level `epi_recorder` package despite being documented.
- **Incorrect Google AI Studio URL**: `epi chat` help text linked to a dead URL for obtaining a Gemini API key. Fixed to `aistudio.google.com/app/apikey`.
- **`analytics` Missing from Optional Dependencies**: `pyproject.toml` had no `analytics` extras group, so `pip install epi-recorder[analytics]` failed. Added `analytics = ["pandas>=1.5.0", "matplotlib>=3.5.0"]`.

#### Internal

- Extracted shared subprocess helpers (`ensure_python_command`, `build_env_for_child`) from `epi_cli/run.py` and `epi_cli/record.py` into `epi_cli/_shared.py`, eliminating duplicate code.
- `associate` command in `main.py` now calls `_needs_registration()` before delegating to `register_file_association()` to produce the correct "already registered" message.

---

## [2.7.1] – 2026-03-12

### 🛡️ Decentralized Trust & Architectural Symmetry

This release stabilizes the v2.7 series by aligning decentralized verification logic across all components and hardening the file association system.

#### Added
- **Self-Healing File Association**: Registry hooks now perform real-time health checks on every CLI run. If associations are missing or broken (due to OS updates or manual deletion), they are automatically repaired silently.
- **Embedded Public Key Verification**: `epi run` and `epi verify` now prioritize the public key embedded in the `.epi` manifest, enabling zero-config verification on air-gapped or guest machines without local keys.

#### Fixed
- **Architectural Symmetry**: aligned all cryptographic components to use **Hex** encoding for signatures (matching backend/gateway) and **Canonical JSON** for hashing v2.x manifests.
- **SQL Integrity (Critical)**: Fixed a column index mismatch in `epi_analyzer/detector.py` that caused JSON decoding failures when loading recordings from SQLite.
- **`epi run` Verification Logic**: Fixed a bug where `epi run` would incorrectly report successful verification for signed files even if the signer's identity wasn't embedded.
- **Windows Encoding**: Ensured UTF-8 wrap for stdout/stderr is applied at the entry point of every CLI command.

#### Internal
- Final comprehensive audit of `epi_cli`, `epi_core`, and `epi_recorder` completed.
- Full parity between CLI verification and GitHub Actions verification logic.

---

## [2.7.0] – 2026-03-11

### 🚀 Zero-Friction File Opening & Unicode Safety

This release makes `.epi` files first-class OS citizens — double-clicking opens the viewer automatically — and eliminates Unicode crashes across the codebase.

#### Added

**Cross-Platform File Association** (`epi_core/platform/associate.py`)
- Automatic OS-level registration of `.epi` file type at first CLI use
- Windows: `HKEY_CURRENT_USER\Software\Classes` registry (no admin required)
- macOS: Minimal `EPI Viewer.app` bundle with UTI declaration
- Linux: `xdg-mime` MIME type + `.desktop` launcher
- Idempotent: runs once, never duplicates entries
- `epi associate` — manually (re)register file association
- `epi unassociate` — clean removal of file association

#### Fixed

**Unicode Safety (Windows Critical)**
- Windows console encoding fixed at CLI entry point (`cp1252` → `utf-8`)
- All file I/O now uses explicit `encoding="utf-8"` (3 calls fixed in `main.py`, `run.py`)
- All path operations use `pathlib.Path` — no string concatenation
- `epi view` uses `webbrowser.open(path.as_uri())` — correct cross-platform method

**`epi view` Robustness**
- Stem resolution now picks most recent match by mtime when multiple files match
- Temp directories auto-cleaned after 5 seconds via daemon thread
- Explicit `BadZipFile` handling with clear error message
- Warning when file lacks `.epi` extension
- Exit code 1 on all error paths

#### Internal
- New `epi_core/platform/` package for OS integration utilities
- `pyproject.toml` `setuptools.packages.find` includes `epi_core*` (covers new subpackage)

---

## [2.6.0] – 2026-02-20

### 🚀 Framework Integrations, CI Verification & OpenTelemetry Support

This release transforms EPI from a standalone recorder into a **framework-native evidence layer** — integrating with the tools AI engineers already use.

#### Added

**LiteLLM Integration** (`epi_recorder.integrations.litellm`)
- `EPICallback` — callback handler for 100+ LLM providers
- `enable_epi()` / `disable_epi()` — one-line global activation
- Captures request, response, error, and streaming events

**LangChain Callback Handler** (`epi_recorder.integrations.langchain`)
- `EPICallbackHandler` — logs LLM, tool, chain, retriever, and agent events
- Works with LangChain, LangGraph, and any callback-compatible framework
- Graceful fallback when LangChain is not installed

**OpenAI Streaming Support**
- `stream=True` auto-routed to streaming handler in `TracedCompletions`
- Chunks yielded in real-time, assembled response logged after completion
- Usage stats captured from final streaming chunk

**pytest Plugin** (`pytest-epi`)
- `--epi` flag generates signed `.epi` evidence per test
- `--epi-dir` for custom output directory
- End-of-session summary with file listing
- Registered via `pytest11` entry point

**GitHub Action** (`.github/actions/verify-epi/`)
- Composite action for CI/CD pipeline verification
- Scans for `.epi` files, verifies integrity and signatures
- Generates GitHub Step Summary with pass/fail table
- Configurable `fail-on-tampered` and `fail-on-unsigned` inputs

**Global Install/Uninstall** (`epi install --global` / `epi uninstall --global`)
- Injects EPI auto-recording into `sitecustomize.py`
- Idempotent installation (safe to run multiple times)
- Clean removal with `EPI_AUTO_RECORD=0` disable flag
- Respects existing sitecustomize.py content

**OpenTelemetry Exporter** (`epi_recorder.integrations.opentelemetry`)
- `EPISpanExporter` — converts OpenTelemetry spans to signed `.epi` files
- `setup_epi_tracing()` — one-line setup for any OTel-instrumented application
- Trace-level grouping, LLM semantic conventions, batch flushing
- Graceful fallback when OpenTelemetry is not installed

#### Fixed

- **Signature verification**: `verify_signature()` now correctly extracts public key from manifest
- **LangChain handler**: Warns instead of crashing when LangChain is not installed
- **pytest plugin**: Uses `makereport` hookwrapper for correct test outcome capture
- **pytest plugin**: Safe `config.getini()` access with fallback

#### Internal
- 60 end-to-end test assertions, all passing
- Real `.epi` file generation and verification in tests
- Real `sitecustomize.py` round-trip testing

## [2.5.0] – 2026-02-13

### 🚀 Major Features

#### Added

**Anthropic Claude Wrapper**
- `wrap_anthropic()` — proxy wrapper for Anthropic's Claude API
- `TracedAnthropic` — fully wrapped client with automatic evidence capture
- `TracedMessages` — traced `messages.create()` for Claude conversations
- Captures `temperature`, `top_p`, and `system` parameters in evidence logs
- Full request/response logging: messages, tokens, latency, model info
- Mirrors `wrap_openai()` architecture for consistency

**Enhanced Provider Support**
- Anthropic now has first-class wrapper support (not just explicit API)
- Updated supported providers table

#### Fixed

**Critical: Path Resolution Bug**
- Fixed `_resolve_output_path()` double-prepending `epi-recordings/` directory
- Before: `record("epi-recordings/test.epi")` → `epi-recordings/epi-recordings/test.epi` (broken)
- After: `record("epi-recordings/test.epi")` → `epi-recordings/test.epi` (correct)
- Root cause: relative paths containing the recordings directory name were not detected

**Signing & Verification**
- Confirmed Ed25519 signing and verification are fully operational
- Fixed file creation appearing to fail due to path resolution bug above

#### Internal
- Comprehensive signing/verification test suite
- Path resolution test coverage
- Anthropic wrapper test suite (19 tests, 100% pass rate)

---

## [2.4.0] – 2026-02-12

### 🚀 Major Features

This release adds comprehensive agent development and monitoring capabilities.

#### Added

**Agent Analytics Engine**
- `AgentAnalytics` class for analyzing `.epi` files in batch
- Performance summary: success rates, costs, duration trends
- Error pattern detection and analysis
- Tool usage distribution tracking
- Period comparison (this week vs last week, etc.)
- HTML dashboard generation (`generate_report()`)

**Async/Await Support**
- Async context manager (`async with record()`)
- `__aenter__` and `__aexit__` methods
- `alog_step()` async logging method
- Non-blocking I/O using `asyncio.run_in_executor()`
- Full backward compatibility with sync mode
- Perfect for LangGraph, AutoGen, and async-first frameworks

**LangGraph Integration**
- `EPICheckpointSaver` class (native checkpoint backend)
- Implements LangGraph's `BaseCheckpointSaver` interface
- Async checkpoint methods: `aput()`, `aget()`, `alist()`
- Smart state serialization (hashes large states >1MB)
- Automatic capture of all state transitions
- Integration with EPI recording sessions

**Local LLM Support (Ollama)**
- Full compatibility with Ollama's OpenAI-compatible API
- Enables free, unlimited local testing
- Works with DeepSeek-R1, Llama, and other Ollama models
- Zero API costs for development and testing

#### Documentation
- Updated README with "New in v2.3.0" section
- Comprehensive feature documentation
- Code examples for all new features
- Usage guides for analytics, async, LangGraph, and Ollama

#### Internal
- Created `epi_recorder/analytics/` package
- Created `epi_recorder/integrations/` package
- Added comprehensive test suites (15 new tests)
- All tests passing

---

## [2.3.0] – 2026-02-06

### ⚠️ Design Correction (Migration Required)

This release clarifies EPI's role as an **evidence system**, not a passive logger.

#### Breaking
- **Implicit monkey-patching disabled by default**
  - Automatic interception of LLM calls is no longer enabled
  - Evidence capture is now **explicit by design**

#### Rationale
Evidence systems must be:
- intentional
- reviewable in code
- stable across SDK versions

Implicit interception was convenient but fragile.  
Explicit capture provides stronger evidentiary guarantees.

#### Added
- **Explicit evidence API**
  - `log_llm_call(response)` — structured capture of LLM responses
  - `log_chat(data)` — simplified, framework-agnostic capture
- **Wrapper clients**
  - `wrap_openai()` — proxy wrapper enabling capture without SDK modification
- **TracedOpenAI**
  - Fully wrapped OpenAI client with automatic evidence capture

#### Deprecated
- `legacy_patching=True`
  - Temporary compatibility flag
  - Will be removed in v3.0.0

---

## [2.2.1] – 2026-02-06

### Fixed
- Guaranteed creation of `steps.jsonl` at recording start
- Updated tests to match current evidence specification
- Removed brittle test return semantics

### Added
- `unpatch_all()` to restore original methods in legacy patching mode
- Viewer support for error-level evidence steps:
  - `llm.error`
  - `http.request`
  - `http.response`
  - `http.error`

### Changed
- Evidence spec version bumped to 2.2.1

---

## [2.2.0] – 2026-01-30

### Clarified Scope
- EPI's primary artifact is a **portable, verifiable `.epi` artifact that packages execution as evidence**
- Debugging tools are treated as **secondary consumers** of evidence

### Added
- Thread-safe recording using `contextvars`
- Crash-safe SQLite-based evidence storage
- `epi debug` — heuristic analysis of recorded evidence
- Async recording API for concurrent workflows

### Changed
- License standardized to MIT
- Documentation updated to emphasize execution evidence

### Technical
- Replaced global state with context-isolated recording
- Introduced atomic, append-only storage guarantees

---

## [2.1.3] – 2026-01-24

### Added
- Google Gemini evidence capture
- `epi chat` — natural language querying of evidence files

### Fixed
- Windows terminal compatibility issues
- Improved error classification and reporting
- Reduced SDK deprecation noise

---

## [2.1.2] – 2026-01-17

### Security
- Client-side, offline signature verification in embedded viewer
- Canonical serialization and public-key inclusion in evidence manifests

### Changed
- Viewer trust indicators updated
- Evidence specification versioned

---

## [2.1.1] – 2025-12-16

### Added
- Reliable `python -m epi_cli` fallback
- Automatic PATH repair on Windows
- Universal install scripts
- Self-healing `epi doctor` diagnostics

### Fixed
- Windows Unicode terminal issues
- Packaging and installer reliability

---

## [1.0.0] – 2025-12-15

### Initial Release
- Portable `.epi` evidence format
- Cryptographic sealing with Ed25519
- Embedded offline viewer
- Zero-config CLI recording
