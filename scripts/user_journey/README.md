# User journey: use EPI Recorder like a real person

One command installs EPI Recorder into a brand-new virtual environment and does what users do:
the README path, a reviewer checking a file they received, someone tampering with it, secrets in
a run, CI, and the OpenAI / Anthropic / LangChain / MCP integrations. It does not import EPI
itself; it only runs the `epi` command and short Python files, like a user would.

```bash
python scripts/user_journey/run.py                 # the release on PyPI
python scripts/user_journey/run.py --source .      # this checkout
python scripts/user_journey/run.py --spec "epi-recorder==X.Y.Z" --expect-version X.Y.Z  # after a release
```

Works on Linux, macOS and Windows with Python 3.11+. No API key and no account: the model
calls go to a small fake provider the script runs on `127.0.0.1`.

It writes `user-journey-report/REPORT.md` (a table of every check, then the exact commands and
output) and `results.json`. The exit code is 0 only when every check passes.

On GitHub: **Actions → User journey → Run workflow** runs it on Linux, Windows and macOS and
attaches the reports. When to run it in a release is in
[docs/RELEASING.md](../../docs/RELEASING.md).

## What it checks

Each check states what a user should expect, then what actually happened.

| Perspective | Checks |
|---|---|
| New user | clean `pip install`, `epi --version`, help does not offer paid commands, a paid command says where it comes from, `epi demo --no-browser`, `epi status`, a typo |
| Developer | README 60-second path exactly as written, `epi verify demo.epi`, `ls`, `analyze`, `export-html` (one page, no internet scripts), `export-summary --text`, `view --extract`, a crash inside `record()`, a bad output path |
| Reviewer | a second person (own home folder) gets the file: intact but unknown signer, `--fail-on-warn`, pins the sender's key, sees the name, strict policy, no internet, `--report` |
| Attacker | edits the decision and re-zips, half a file, a text file named `.epi`, a look-alike signed by another key and called the same name |
| Privacy | API keys, bearer tokens and passwords; email, card, IBAN, SSN and phone; sealing with the network down; `keys remove-data` dry run |
| CI / scripts | `pytest --epi` keeps evidence for failing tests only, `verify --json`, missing file exit code |
| Integrations | `wrap_openai`, `wrap_anthropic` (prompt and reply recorded, key not), the OpenAI strict recipe from the README, LangChain `EpiCallbackHandler`, the old import path, `epi-mcp` tools |

## Adding a check

Add it to the function for its perspective in `run.py`: run the command with `j.epi(...)` or
`j.python(...)`, then call `j.check(perspective, name, expected, passed, actual)`. Write
`expected` as what the docs promise, in plain words.
