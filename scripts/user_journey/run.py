#!/usr/bin/env python3
"""Use EPI Recorder the way a real person does, and write down what happened.

This script does not import EPI. It makes a brand-new virtual environment,
installs epi-recorder the way the README says, and then runs the same
commands and Python snippets a user would type. Each check records the
command, the exit code, the output and whether it behaved as documented.

Perspectives covered:

* New user        - install, help text, first demo
* Developer       - the README golden path, errors inside a run, the SDK
* Reviewer        - a second person with their own home folder verifies,
                    pins the sender's key and opens the record
* Attacker        - edited, truncated and wrongly signed files
* Privacy         - secrets kept out of the file, no network needed
* CI / scripts    - exit codes, JSON output, pytest --epi
* Integrations    - OpenAI and Anthropic wrappers (against a local fake
                    provider, no API key), LangChain, the MCP server

Usage (one command, any OS with Python 3.11+):

    python scripts/user_journey/run.py                # PyPI release
    python scripts/user_journey/run.py --source .     # this checkout

The report is written to ./user-journey-report/REPORT.md (plus
results.json). The exit code is 0 only when every check passed.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import venv
import zipfile
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

IS_WINDOWS = os.name == "nt"
DEAD_PROXY = "http://127.0.0.1:9"  # nothing listens here: any network call fails fast

# Secrets a careless developer might pass into a run. None may reach the file.
PLANTED = {
    "openai": "sk-proj-UJsecretDoNotStore0123456789abcdefABCDEF",
    "anthropic": "sk-ant-api03-UJsecretDoNotStore0123456789abcdef",
    "header": "Bearer UJsecretBearerToken0123456789abcdefXYZ",
    "db": "UJ-hunter2-password-value",
}


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass
class Run:
    cmd: str
    code: int | None
    out: str
    secs: float

    def tail(self, lines: int = 12) -> str:
        text = self.out.strip().splitlines()
        return "\n".join(text[-lines:])


@dataclass
class Check:
    perspective: str
    name: str
    expected: str
    passed: bool
    actual: str
    evidence: list[dict] = field(default_factory=list)


class Journey:
    def __init__(self, work: Path, out: Path, py: Path, bindir: Path, verbose: bool) -> None:
        self.work = work
        self.out = out
        self.py = py
        self.bindir = bindir
        self.verbose = verbose
        self.checks: list[Check] = []
        self._pending: list[Run] = []

    # ---- environment -----------------------------------------------------

    def home(self, name: str) -> Path:
        """A separate home folder: a separate person on a separate computer."""
        h = self.work / "homes" / name
        h.mkdir(parents=True, exist_ok=True)
        return h

    def env(self, home: Path, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("EPI_", "PYTEST_", "VIRTUAL_ENV"))}
        env.pop("PYTHONPATH", None)
        env["HOME"] = str(home)
        env["USERPROFILE"] = str(home)
        env["APPDATA"] = str(home / "AppData" / "Roaming")
        env["LOCALAPPDATA"] = str(home / "AppData" / "Local")
        env["PATH"] = str(self.bindir) + os.pathsep + env.get("PATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        env["COLUMNS"] = "120"
        env["NO_COLOR"] = "1"
        env.update(extra)
        return env

    def offline(self) -> dict[str, str]:
        return {
            "HTTPS_PROXY": DEAD_PROXY,
            "HTTP_PROXY": DEAD_PROXY,
            "https_proxy": DEAD_PROXY,
            "http_proxy": DEAD_PROXY,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }

    # ---- running things ----------------------------------------------------

    def exe(self, name: str) -> str:
        p = self.bindir / (name + (".exe" if IS_WINDOWS else ""))
        return str(p)

    def run(
        self,
        args: list[str],
        *,
        cwd: Path,
        home: Path,
        timeout: int = 180,
        input: str | None = None,
        **extra_env: str,
    ) -> Run:
        shown = " ".join(_quote(a) for a in [Path(args[0]).stem if os.sep in args[0] else args[0], *args[1:]])
        start = time.monotonic()
        try:
            proc = subprocess.run(
                args,
                cwd=str(cwd),
                env=self.env(home, **extra_env),
                input=input,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            code, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            code = None
            out = f"TIMED OUT after {timeout}s\n" + _decode(exc.stdout) + _decode(exc.stderr)
        r = Run(shown, code, _strip_paths(out, self.work), round(time.monotonic() - start, 2))
        self._pending.append(r)
        if self.verbose:
            print(f"    $ {r.cmd}  -> exit {r.code} ({r.secs}s)")
        return r

    def epi(self, *args: str, cwd: Path, home: Path, **kw) -> Run:
        return self.run([self.exe("epi"), *args], cwd=cwd, home=home, **kw)

    def python(self, code: str, *, cwd: Path, home: Path, name: str = "snippet.py", **kw) -> Run:
        script = cwd / name
        script.write_text(textwrap.dedent(code), encoding="utf-8")
        return self.run([str(self.py), name], cwd=cwd, home=home, **kw)

    # ---- recording a check -------------------------------------------------

    def check(self, perspective: str, name: str, expected: str, passed: bool, actual: str) -> bool:
        c = Check(perspective, name, expected, bool(passed), actual,
                  [asdict(r) for r in self._pending])
        self._pending = []
        self.checks.append(c)
        mark = "PASS" if c.passed else "FAIL"
        # What actually happened is in REPORT.md; the console only names the check.
        print(f"[{mark}] {perspective}: {name}" + ("" if c.passed else f"\n       expected: {expected}"))
        return c.passed


def _quote(a: str) -> str:
    return f'"{a}"' if (" " in a or not a) else a


def _decode(b: bytes | str | None) -> str:
    if b is None:
        return ""
    return b if isinstance(b, str) else b.decode("utf-8", "replace")


def _strip_paths(text: str, work: Path) -> str:
    # Keep the report readable and free of machine-specific paths.
    return text.replace(str(work), "<work>").replace(str(work).replace("\\", "/"), "<work>")


def _exit(r: Run) -> str:
    return f"exit {r.code}"


def _has_traceback(r: Run) -> bool:
    return "Traceback (most recent call last)" in r.out


def _epi_bytes(path: Path) -> bytes:
    """Every byte a reader could get out of the file, compressed or not."""
    data = path.read_bytes()
    try:
        with zipfile.ZipFile(path) as z:
            data += b"".join(z.read(n) for n in z.namelist())
    except zipfile.BadZipFile:
        pass
    return data


def _json(r: Run) -> dict | None:
    try:
        start = r.out.index("{")
        return json.loads(r.out[start:])
    except (ValueError, json.JSONDecodeError):
        return None


# --------------------------------------------------------------------------
# A local fake model provider (OpenAI + Anthropic shapes). No real key needed.
# --------------------------------------------------------------------------


class FakeProvider:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # quiet
                pass

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(length).decode("utf-8", "replace")
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if self.path.endswith("/chat/completions"):
                    payload = {
                        "id": "chatcmpl-uj1", "object": "chat.completion", "created": int(time.time()),
                        "model": "gpt-4o-mini",
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": "Approve: within limit."}}],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
                    }
                elif self.path.endswith("/messages"):
                    payload = {
                        "id": "msg_uj1", "type": "message", "role": "assistant", "model": "claude-test",
                        "content": [{"type": "text", "text": "Approve: within limit."}],
                        "stop_reason": "end_turn", "stop_sequence": None,
                        "usage": {"input_tokens": 9, "output_tokens": 4},
                    }
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


# --------------------------------------------------------------------------
# The journey
# --------------------------------------------------------------------------

README_DEMO = '''\
# demo.py
from epi_recorder import record, get_current_session

with record("demo.epi", goal="show the golden path"):
    s = get_current_session()
    s.log("tool.call", tool="lookup", id="A-1")
    s.log("tool.response", tool="lookup", ok=True, balance=250)
    s.log("decision", action="approve", reason="within limit")
'''

PAID_COMMANDS = ["gateway", "connect", "integrate", "audit", "annex", "notify", "chat"]


def new_user(j: Journey, expected_version: str | None) -> None:
    who = "New user"
    home, cwd = j.home("alice"), j.work / "alice"
    cwd.mkdir(exist_ok=True)

    r = j.epi("--version", cwd=cwd, home=home)
    v = j.run([str(j.py), "-c", "import importlib.metadata as m; print(m.version('epi-recorder'))"], cwd=cwd, home=home)
    pkg = v.out.strip().splitlines()[-1] if v.code == 0 else "?"
    j.check(who, "`epi --version` matches the installed package",
            f"exit 0 and prints {pkg}", r.code == 0 and pkg in r.out, f"{_exit(r)}: {r.out.strip()[:120]}")
    if expected_version:
        j.check(who, "Installed the version you asked for", expected_version, pkg == expected_version, pkg)

    listed = []
    for flags in (["--help"], ["--help", "--all"]):
        r = j.epi(*flags, cwd=cwd, home=home)
        listed += [c for c in PAID_COMMANDS if re.search(rf"^[\s│]*{c}\s", r.out, re.M)]
    j.check(who, "Help (`--help`, `--help --all`) does not offer paid commands as free",
            "gateway, audit, annex, notify, chat, connect, integrate are not listed without epi-enterprise",
            r.code == 0 and not listed, f"{_exit(r)}; paid commands listed: {sorted(set(listed)) or 'none'}")

    r = j.epi("gateway", "serve", cwd=cwd, home=home)
    j.check(who, "Typing a paid command says where it comes from",
            "non-zero exit, names epi-enterprise, no traceback",
            r.code not in (0, None) and "enterprise" in r.out.lower() and not _has_traceback(r),
            f"{_exit(r)}: {r.tail(2)}")

    r = j.epi("demo", "--no-browser", cwd=cwd, home=home, timeout=240)
    made = sorted(p.name for p in cwd.rglob("*.epi"))
    j.check(who, "`epi demo --no-browser` works with no API key and no account",
            "exit 0, a sealed .epi is created and verified", r.code == 0 and bool(made) and not _has_traceback(r),
            f"{_exit(r)} in {r.secs}s; files: {made[:3]}")

    r = j.epi("status", cwd=cwd, home=home)
    j.check(who, "`epi status` explains the local setup", "exit 0, no traceback",
            r.code == 0 and not _has_traceback(r), f"{_exit(r)}: {r.tail(3)}")

    r = j.epi("verfiy", "x.epi", cwd=cwd, home=home)
    j.check(who, "A typo in a command gives a helpful error",
            "non-zero exit, no traceback", r.code not in (0, None) and not _has_traceback(r), f"{_exit(r)}: {r.tail(2)}")


def developer(j: Journey) -> Path | None:
    """Returns the sealed demo file the reviewer will receive."""
    who = "Developer"
    home, cwd = j.home("dev"), j.work / "dev"
    cwd.mkdir(exist_ok=True)

    r = j.python(README_DEMO, cwd=cwd, home=home, name="demo.py")
    found = list(cwd.rglob("demo.epi"))
    ok = r.code == 0 and bool(found)
    j.check(who, "README 60-second path: `python demo.py` seals a file",
            "exit 0 and a signed demo.epi exists", ok,
            f"{_exit(r)}; file at {[str(p.relative_to(cwd)) for p in found]}; output: {r.tail(3)}")
    if not ok:
        return None
    sealed = found[0]

    r = j.epi("verify", "demo.epi", cwd=cwd, home=home)
    j.check(who, "README: `epi verify demo.epi` works exactly as written",
            "exit 0, says Intact; WARN only because the key is not pinned yet",
            r.code == 0 and "intact" in r.out.lower(), f"{_exit(r)}: {r.tail(4)}")

    # Two people (or two workers) start the same script at the same moment.
    par = j.work / "parallel"
    par.mkdir(exist_ok=True)
    r = j.python('''
        import subprocess, sys, textwrap
        child = textwrap.dedent("""
            import time
            from epi_recorder import record, get_current_session
            with record("same.epi", goal="parallel run"):
                get_current_session().log("decision", action="approve")
                time.sleep(1)
        """)
        procs = [subprocess.Popen([sys.executable, "-c", child]) for _ in range(3)]
        sys.exit(max(p.wait() for p in procs))
    ''', cwd=par, home=home, name="parallel_app.py", timeout=240)
    files = sorted(par.rglob("same*.epi"))
    intact = []
    for f in files:
        v = j.epi("verify", str(f), "--json", cwd=par, home=home)
        try:
            intact.append(bool(json.loads(v.out).get("integrity_ok")))
        except ValueError:
            intact.append(False)
    j.check(who, "Three runs with the same name at once keep three files",
            "all 3 exit 0; same.epi, same-2.epi, same-3.epi; each verifies intact",
            r.code == 0 and len(files) == 3 and all(intact),
            f"{_exit(r)}; files: {[p.name for p in files]}; intact: {intact}")

    r = j.epi("ls", cwd=cwd, home=home)
    j.check(who, "`epi ls` lists the recording", "exit 0 and shows demo.epi",
            r.code == 0 and "demo" in r.out, f"{_exit(r)}: {r.tail(4)}")

    r = j.epi("analyze", str(sealed), cwd=cwd, home=home)
    j.check(who, "`epi analyze` runs on the file", "exit 0, no traceback",
            r.code == 0 and not _has_traceback(r), f"{_exit(r)}: {r.tail(3)}")

    html = cwd / "demo.html"
    r = j.epi("export-html", str(sealed), "-o", str(html), cwd=cwd, home=home)
    page = html.read_text("utf-8", "replace") if html.exists() else ""
    remote = re.findall(r"<script[^>]+src=[\"'](https?:[^\"']+)", page)
    j.check(who, "`epi export-html` makes one self-contained page",
            "exit 0, HTML file, no scripts loaded from the internet",
            r.code == 0 and len(page) > 1000 and not remote,
            f"{_exit(r)}; {len(page)} bytes; remote scripts: {remote or 'none'}")

    r = j.epi("export-summary", str(sealed), "--text", cwd=cwd, home=home)
    j.check(who, "`epi export-summary --text` prints a readable summary",
            "exit 0 and mentions the decision", r.code == 0 and "approve" in r.out.lower(),
            f"{_exit(r)}: {r.tail(4)}")

    r = j.epi("view", str(sealed), "--extract", str(cwd / "viewer"), cwd=cwd, home=home)
    j.check(who, "`epi view --extract` writes the viewer without opening a browser",
            "exit 0, viewer files written", r.code == 0 and any((cwd / "viewer").rglob("*.html")),
            f"{_exit(r)}: {r.tail(2)}")

    # An exception in the middle of an agent run: the record must still be sealed.
    r = j.python('''
        from epi_recorder import record, get_current_session
        try:
            with record("crash.epi", goal="agent that crashes"):
                get_current_session().log("tool.call", tool="lookup", id="B-2")
                raise RuntimeError("model timed out")
        except RuntimeError:
            print("caller saw the error")
    ''', cwd=cwd, home=home, name="crash.py")
    crash = next(iter(cwd.rglob("crash.epi")), None)
    v = j.epi("verify", str(crash), "--json", cwd=cwd, home=home) if crash else None
    data = _json(v) if v else None
    steps = _epi_bytes(crash).decode("utf-8", "replace") if crash else ""
    j.check(who, "A crash inside `record()` still seals an honest file",
            "the error reaches your code, the file is sealed, intact, and records the error",
            r.code == 0 and "caller saw the error" in r.out and bool(data) and data.get("integrity_ok") is True
            and "model timed out" in steps,
            f"{_exit(r)}; sealed={bool(crash)}; integrity_ok={data and data.get('integrity_ok')}; "
            f"error text in file={'model timed out' in steps}")

    # Writing to a folder that does not exist / cannot be written.
    r = j.python('''
        from epi_recorder import record, get_current_session
        with record("no/such/dir/x.epi", goal="bad path"):
            get_current_session().log("decision", action="approve")
        print("done")
    ''', cwd=cwd, home=home, name="badpath.py")
    j.check(who, "A path in a folder that does not exist", "either creates the folder and seals, or fails with a one-line reason (no silent loss)",
            (r.code == 0 and any(cwd.rglob("x.epi"))) or (r.code != 0 and "x.epi" in r.out),
            f"{_exit(r)}; file created={any(cwd.rglob('x.epi'))}; {r.tail(2)}")
    return sealed


def reviewer(j: Journey, sealed: Path) -> None:
    who = "Reviewer"
    sender_home = j.home("dev")
    home, cwd = j.home("reviewer"), j.work / "reviewer"
    cwd.mkdir(exist_ok=True)
    received = cwd / "claim-4471.epi"
    shutil.copy2(sealed, received)

    r = j.epi("verify", received.name, "--json", cwd=cwd, home=home)
    d = _json(r) or {}
    j.check(who, "Receives a file from an unknown sender",
            "intact and signature valid, but the signer is NOT shown as trusted",
            r.code == 0 and d.get("integrity_ok") is True and d.get("identity_trusted") is False,
            f"{_exit(r)}; integrity_ok={d.get('integrity_ok')}; identity_trusted={d.get('identity_trusted')}")

    r = j.epi("verify", received.name, "--fail-on-warn", cwd=cwd, home=home)
    j.check(who, "`--fail-on-warn` turns 'unknown signer' into a failure for scripts",
            "non-zero exit", r.code not in (0, None), f"{_exit(r)}: {r.tail(2)}")

    pub = sender_home / ".epi" / "keys" / "default.pub"
    shutil.copy2(pub, cwd / "vendor.pub")
    r = j.epi("keys", "trust", "vendor.pub", "--name", "acme", cwd=cwd, home=home)
    j.check(who, "Pins the sender's public key (sent by email)", "exit 0 and prints a fingerprint to read back",
            r.code == 0 and "fingerprint" in r.out.lower(), f"{_exit(r)}: {r.tail(3)}")

    r = j.epi("verify", received.name, "--json", cwd=cwd, home=home)
    d = _json(r) or {}
    j.check(who, "After pinning, the same file shows the sender by name",
            "identity_trusted true, signer 'acme'",
            r.code == 0 and d.get("identity_trusted") is True and (d.get("identity") or {}).get("name") == "acme",
            f"{_exit(r)}; identity_trusted={d.get('identity_trusted')}; name={(d.get('identity') or {}).get('name')}")

    r = j.epi("verify", received.name, "--policy", "strict", cwd=cwd, home=home)
    j.check(who, "Strict on the README demo file: WARN, exit 2, and says what is missing",
            "exit 2 (README: strict exits 2 on WARN) and names the capture scope / operation gap",
            r.code == 2 and ("capture scope" in r.out.lower() or "operation" in r.out.lower()),
            f"{_exit(r)}: {r.tail(3)}")

    r = j.epi("verify", received.name, "--offline", cwd=cwd, home=home, timeout=60, **j.offline())
    j.check(who, "Verifies with no internet at all", "exit 0 within a few seconds",
            r.code == 0 and r.secs < 30, f"{_exit(r)} in {r.secs}s")

    report = cwd / "verify-report.txt"
    r = j.epi("verify", received.name, "--report", str(report), cwd=cwd, home=home)
    j.check(who, "`--report` writes a report file to attach to a review", "exit 0 and the file exists",
            r.code == 0 and report.exists() and report.stat().st_size > 0, f"{_exit(r)}; exists={report.exists()}")

    r = j.epi("export-summary", received.name, "--text", cwd=cwd, home=home)
    j.check(who, "Reads what was decided without installing a viewer", "exit 0, shows the decision",
            r.code == 0 and "approve" in r.out.lower(), f"{_exit(r)}: {r.tail(3)}")


def attacker(j: Journey, sealed: Path) -> None:
    who = "Attacker"
    home, cwd = j.home("reviewer"), j.work / "attack"
    cwd.mkdir(exist_ok=True)

    # 1. Change the decision and re-zip.
    edited = cwd / "edited.epi"
    with zipfile.ZipFile(sealed) as src, zipfile.ZipFile(edited, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "steps.jsonl":
                data = data.replace(b'"approve"', b'"reject"')
            dst.writestr(info, data, compress_type=info.compress_type)
    r = j.epi("verify", str(edited), cwd=cwd, home=home)
    j.check(who, "Edits the decision inside the file and re-zips it",
            "verify FAILS with a non-zero exit and says it was changed",
            r.code not in (0, None) and not _has_traceback(r), f"{_exit(r)}: {r.tail(3)}")

    # 2. Truncated download.
    cut = cwd / "truncated.epi"
    cut.write_bytes(sealed.read_bytes()[: sealed.stat().st_size // 2])
    r = j.epi("verify", str(cut), cwd=cwd, home=home)
    j.check(who, "A half-downloaded file", "non-zero exit with a plain reason, no traceback",
            r.code not in (0, None) and not _has_traceback(r), f"{_exit(r)}: {r.tail(2)}")

    # 3. Not an .epi at all.
    fake = cwd / "invoice.epi"
    fake.write_text("hello, this is not a record", encoding="utf-8")
    r = j.epi("verify", str(fake), cwd=cwd, home=home)
    j.check(who, "A text file renamed to .epi", "non-zero exit, no traceback",
            r.code not in (0, None) and not _has_traceback(r), f"{_exit(r)}: {r.tail(2)}")

    # 4. Forger seals a look-alike with their own key and calls it 'acme'.
    fhome, fcwd = j.home("forger"), j.work / "forger"
    fcwd.mkdir(exist_ok=True)
    j.python(README_DEMO.replace("demo.epi", "claim-4471.epi"), cwd=fcwd, home=fhome, name="forge.py")
    forged = next(iter(fcwd.rglob("claim-4471.epi")), None)
    if forged is None:
        j.check(who, "A look-alike file signed by a different key", "forger could seal a file", False, "no file sealed")
        return
    r = j.epi("verify", str(forged), "--json", cwd=cwd, home=home)
    d = _json(r) or {}
    j.check(who, "A look-alike file signed by a different key",
            "intact, but NOT trusted and NOT shown as 'acme'",
            d.get("identity_trusted") is False and (d.get("identity") or {}).get("name") != "acme",
            f"{_exit(r)}; identity_trusted={d.get('identity_trusted')}; name={(d.get('identity') or {}).get('name')}")
    r = j.epi("verify", str(forged), "--policy", "strict", cwd=cwd, home=home)
    j.check(who, "Strict policy rejects the look-alike", "non-zero exit",
            r.code not in (0, None), f"{_exit(r)}: {r.tail(2)}")


def privacy(j: Journey) -> None:
    who = "Privacy"
    home, cwd = j.home("dev"), j.work / "privacy"
    cwd.mkdir(exist_ok=True)
    r = j.python(f'''
        from epi_recorder import record, get_current_session
        with record("secrets.epi", goal="secrets must not be stored"):
            s = get_current_session()
            s.log("tool.call", tool="crm", api_key={PLANTED["openai"]!r},
                  headers={{"Authorization": {PLANTED["header"]!r}}})
            s.log("llm.request", prompt="use key {PLANTED["anthropic"]} please")
            s.log("tool.call", tool="db", password={PLANTED["db"]!r})
            s.log("decision", action="approve")
    ''', cwd=cwd, home=home, name="privacy_app.py")
    f = next(iter(cwd.rglob("secrets.epi")), None)
    blob = _epi_bytes(f) if f else b""
    leaked = [k for k, v in PLANTED.items() if v.split()[-1].encode() in blob]
    j.check(who, "API keys, bearer tokens and passwords are kept out of the file",
            "none of the 4 planted secrets appear anywhere in the .epi",
            r.code == 0 and f is not None and not leaked,
            f"{_exit(r)}; sealed={f is not None}; leaked: {leaked or 'none'}")

    # README: "API keys, tokens, email, phone, card, US SSN, IBAN, Aadhaar and PAN" are
    # redacted by default. Each entry: (text as a person writes it, value that must vanish).
    personal = {"email": ("jane.doe.uj@example.com",) * 2,
                "card": ("4111 1111 1111 1111",) * 2,
                "iban": ("GB82WEST12345698765432",) * 2,
                "us_ssn": ("123-45-6789",) * 2,
                "phone": ("+1 415 555 0142",) * 2,
                "pan": ("PAN: ABCDE1234F", "ABCDE1234F")}
    note = " / ".join(text for text, _ in personal.values())
    r = j.python(f'''
        from epi_recorder import record, get_current_session
        with record("personal.epi", goal="personal data"):
            get_current_session().log("tool.call", tool="crm", note={note!r},
                                      customer_pan="ABCDE1234F")
    ''', cwd=cwd, home=home, name="personal_app.py")
    f = next(iter(cwd.rglob("personal.epi")), None)
    blob = _epi_bytes(f) if f else b""
    leaked = [k for k, (_, value) in personal.items() if value.encode() in blob]
    j.check(who, "Personal data the README says is redacted (email, card, IBAN, SSN, phone, PAN)",
            "none of the 6 values appear in the .epi",
            r.code == 0 and f is not None and not leaked,
            f"{_exit(r)}; sealed={f is not None}; still in file: {leaked or 'none'}")

    r = j.python('''
        from epi_recorder import record, get_current_session
        with record("offline.epi", goal="no network"):
            get_current_session().log("decision", action="approve")
    ''', cwd=cwd, home=home, name="offline_app.py", timeout=120, **j.offline())
    f = next(iter(cwd.rglob("offline.epi")), None)
    j.check(who, "Sealing works with the network down (timestamp just skipped)",
            "exit 0, file sealed, takes seconds not minutes",
            r.code == 0 and f is not None and r.secs < 60, f"{_exit(r)} in {r.secs}s; sealed={f is not None}")

    r = j.epi("keys", "remove-data", cwd=cwd, home=home)
    keys_still_there = (home / ".epi" / "keys" / "default.key").exists()
    j.check(who, "`epi keys remove-data` without --yes only lists, deletes nothing",
            "exit 0, signing key still present", r.code == 0 and keys_still_there,
            f"{_exit(r)}; key present={keys_still_there}")


def ci(j: Journey) -> None:
    who = "CI / scripts"
    home, cwd = j.home("ci"), j.work / "ci"
    cwd.mkdir(exist_ok=True)
    (cwd / "test_agent.py").write_text(textwrap.dedent('''
        def test_passes():
            assert 1 + 1 == 2

        def test_fails():
            assert "approve" == "reject"
    '''), encoding="utf-8")
    r = j.run([str(j.py), "-m", "pytest", "--epi", "--epi-dir", "evidence", "-q", "-p", "no:cacheprovider"],
              cwd=cwd, home=home, timeout=240)
    made = sorted(p.name for p in (cwd / "evidence").rglob("*.epi")) if (cwd / "evidence").exists() else []
    j.check(who, "`pytest --epi` seals evidence for the failing test",
            "pytest exits 1 (one test fails) and a .epi exists for test_fails",
            r.code == 1 and any("test_fails" in m for m in made),
            f"{_exit(r)}; files: {made[:4]}")
    j.check(who, "`pytest --epi` keeps passing tests out by default", "no .epi for test_passes",
            not any("test_passes" in m for m in made), f"files: {made[:4]}")

    first = next(iter((cwd / "evidence").rglob("*.epi")), None) if made else None
    if first:
        r = j.epi("verify", str(first), "--json", cwd=cwd, home=home)
        j.check(who, "`epi verify --json` gives machine-readable output", "valid JSON with integrity_ok",
                _json(r) is not None and "integrity_ok" in (_json(r) or {}), f"{_exit(r)}")

    r = j.epi("verify", "does-not-exist.epi", cwd=cwd, home=home)
    j.check(who, "A missing file fails a script", "non-zero exit and says not found",
            r.code not in (0, None) and "not found" in r.out.lower(), f"{_exit(r)}: {r.tail(1)}")


def integrations(j: Journey, extras_ok: bool) -> None:
    who = "Integrations"
    home, cwd = j.home("dev"), j.work / "integrations"
    cwd.mkdir(exist_ok=True)
    if not extras_ok:
        j.check(who, "Optional extras installed", "openai, anthropic, langchain, mcp extras install", False,
                "pip could not install the extras; integration checks skipped")
        return

    fake = FakeProvider()
    try:
        r = j.python(f'''
            from openai import OpenAI
            from epi_recorder import record, wrap_openai
            client = wrap_openai(OpenAI(base_url="{fake.url}/v1", api_key={PLANTED["openai"]!r}))
            with record("openai.epi", goal="Answer a user question",
                        capture_scope=["openai.chat.completions"]):
                out = client.chat.completions.create(model="gpt-4o-mini",
                      messages=[{{"role": "user", "content": "Claim 4471: approve?"}}])
            print(out.choices[0].message.content)
        ''', cwd=cwd, home=home, name="openai_app.py")
        f = next(iter(cwd.rglob("openai.epi")), None)
        blob = _epi_bytes(f) if f else b""
        j.check(who, "OpenAI: `wrap_openai` records the call",
                "your code gets the answer; the file holds the prompt and the reply",
                r.code == 0 and "Approve" in r.out and b"Claim 4471" in blob and b"within limit" in blob,
                f"{_exit(r)}; prompt in file={b'Claim 4471' in blob}; reply in file={b'within limit' in blob}")
        j.check(who, "OpenAI: the API key never lands in the file", "key absent",
                f is not None and PLANTED["openai"].encode() not in blob, f"sealed={f is not None}")
        if f is not None:
            r = j.epi("verify", str(f), "--policy", "strict", cwd=cwd, home=j.home("reviewer"))
            j.check(who, "OpenAI + `capture_scope` (README strict recipe) passes strict for a reviewer who pinned the key",
                    "exit 0", r.code == 0, f"{_exit(r)}: {r.tail(3)}")

        r = j.python(f'''
            import anthropic
            from epi_recorder import record, wrap_anthropic
            client = wrap_anthropic(anthropic.Anthropic(base_url="{fake.url}", api_key={PLANTED["anthropic"]!r}))
            with record("anthropic.epi", goal="Answer a user question"):
                out = client.messages.create(model="claude-test", max_tokens=50,
                      messages=[{{"role": "user", "content": "Claim 4472: approve?"}}])
            print(out.content[0].text)
        ''', cwd=cwd, home=home, name="anthropic_app.py")
        f = next(iter(cwd.rglob("anthropic.epi")), None)
        blob = _epi_bytes(f) if f else b""
        j.check(who, "Anthropic: `wrap_anthropic` records the call",
                "your code gets the answer; the file holds the prompt and the reply; key absent",
                r.code == 0 and "Approve" in r.out and b"Claim 4472" in blob
                and PLANTED["anthropic"].encode() not in blob,
                f"{_exit(r)}; prompt in file={b'Claim 4472' in blob}")
    finally:
        fake.stop()

    r = j.python('''
        from langchain_core.language_models.fake_chat_models import FakeListChatModel
        from epi_recorder import record, get_current_session
        from epi_recorder.adapters.langchain import EpiCallbackHandler
        with record("langchain.epi", goal="LangChain decision"):
            handler = EpiCallbackHandler(get_current_session())
            llm = FakeListChatModel(responses=["Approve claim 4473"])
            print(llm.invoke("Claim 4473?", config={"callbacks": [handler]}).content)
    ''', cwd=cwd, home=home, name="langchain_app.py")
    f = next(iter(cwd.rglob("langchain.epi")), None)
    blob = _epi_bytes(f) if f else b""
    j.check(who, "LangChain: the free `EpiCallbackHandler` records the model call",
            "exit 0 and the reply is in the file", r.code == 0 and b"Approve claim 4473" in blob,
            f"{_exit(r)}; reply in file={b'Approve claim 4473' in blob}; {r.tail(2)}")

    r = j.python('''
        try:
            from epi_recorder.integrations.langchain import EPICallbackHandler  # old import
        except ImportError as e:
            print("IMPORT-ERROR:", e)
    ''', cwd=cwd, home=home, name="old_import.py")
    j.check(who, "LangChain: the old import path tells you what to use instead",
            "either works, or the error names `epi_recorder.adapters.langchain`",
            r.code == 0 and ("IMPORT-ERROR" not in r.out or "adapters.langchain" in r.out),
            r.tail(2))

    # MCP server over stdio: initialize, then list tools.
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "user-journey", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    tools, transcript, secs = _mcp_list_tools(j.exe("epi-mcp"), cwd, j.env(home), msgs)
    j._pending.append(Run("epi-mcp  (initialize, then tools/list over stdio)", 0, transcript, secs))
    j.check(who, "MCP: `epi-mcp` starts and lists its tools", "5 tools including epi_seal_record and epi_verify",
            len(tools) == 5 and "epi_seal_record" in tools and "epi_verify" in tools, f"tools: {tools}")


def _mcp_list_tools(exe: str, cwd: Path, env: dict, msgs: list[dict]) -> tuple[list[str], str, float]:
    """Talk to an MCP stdio server the way a client does: keep stdin open until it answers."""
    import queue

    start = time.monotonic()
    proc = subprocess.Popen([exe], cwd=str(cwd), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines: queue.Queue[str] = queue.Queue()
    threading.Thread(target=lambda: [lines.put(ln) for ln in proc.stdout], daemon=True).start()
    seen: list[str] = []
    tools: list[str] = []

    def wait_for(msg_id: int, timeout: float = 60) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                if proc.poll() is not None:
                    return None
                continue
            seen.append(line.rstrip())
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == msg_id:
                return msg
        return None

    try:
        proc.stdin.write(json.dumps(msgs[0]) + "\n")
        proc.stdin.flush()
        if wait_for(1):
            for m in msgs[1:]:
                proc.stdin.write(json.dumps(m) + "\n")
            proc.stdin.flush()
            reply = wait_for(2) or {}
            tools = [t["name"] for t in reply.get("result", {}).get("tools", [])]
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
    transcript = "\n".join(ln[:300] for ln in seen[-10:])
    return tools, transcript, round(time.monotonic() - start, 2)


# --------------------------------------------------------------------------
# Setup + report
# --------------------------------------------------------------------------


def make_venv(work: Path) -> tuple[Path, Path]:
    vdir = work / "venv"
    venv.EnvBuilder(with_pip=True, clear=True).create(vdir)
    bindir = vdir / ("Scripts" if IS_WINDOWS else "bin")
    return bindir / ("python.exe" if IS_WINDOWS else "python"), bindir


def with_extras(spec: str, extras: str) -> str:
    """Add extras to a pip requirement: name[extras] then any version or URL part.

    ``epi-recorder==4.12.5`` -> ``epi-recorder[x]==4.12.5``; a local path
    becomes ``path[x]``.
    """
    m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?(.*)$", spec)
    if m and not Path(spec).exists():
        return f"{m.group(1)}[{extras}]{m.group(3)}"
    return f"{spec.split('[')[0]}[{extras}]"


def install(j: Journey, spec: str) -> tuple[bool, bool]:
    who = "New user"
    home = j.home("alice")
    pip = [str(j.py), "-m", "pip", "install", "--disable-pip-version-check", "-q"]
    j.run([*pip, "--upgrade", "pip"], cwd=j.work, home=home, timeout=300)
    j._pending.clear()
    r = j.run([*pip, spec], cwd=j.work, home=home, timeout=900)
    ok = j.check(who, f"`pip install {spec if 'epi-recorder' in spec else 'epi-recorder'}` in a clean environment",
                 "exit 0", r.code == 0, f"{_exit(r)} in {r.secs}s: {r.tail(3) if r.code else 'installed'}")
    r = j.run([*pip, with_extras(spec, "openai,anthropic,langchain,mcp"), "pytest"],
              cwd=j.work, home=home, timeout=900)
    extras = r.code == 0
    if not extras:
        print("    (extras failed to install)\n" + r.tail(5))
    j._pending.clear()
    return ok, extras


def write_report(out: Path, checks: list[Check], meta: dict) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({"meta": meta, "checks": [asdict(c) for c in checks]}, indent=2),
                                      encoding="utf-8")
    passed = sum(c.passed for c in checks)
    lines = [
        "# EPI Recorder user journey",
        "",
        f"- When: {meta['when']}",
        f"- Installed: `{meta['spec']}` → epi-recorder {meta['version']}",
        f"- Python {meta['python']} on {meta['os']}",
        f"- Result: **{passed}/{len(checks)} checks passed**",
        "",
        "| | Perspective | Check | Expected | Actual |",
        "|---|---|---|---|---|",
    ]
    for c in checks:
        cell = lambda s: s.replace("|", "\\|").replace("\n", " ")  # noqa: E731
        lines.append(f"| {'✅' if c.passed else '❌'} | {c.perspective} | {cell(c.name)} | {cell(c.expected)} | {cell(c.actual)} |")
    lines += ["", "## Evidence (commands and output)", ""]
    for i, c in enumerate(checks, 1):
        lines.append(f"### {i}. {'✅' if c.passed else '❌'} {c.perspective}: {c.name}")
        for e in c.evidence:
            out_tail = "\n".join(e["out"].strip().splitlines()[-25:])
            lines += ["", f"`$ {e['cmd']}` → exit {e['code']} ({e['secs']}s)", "", "```text", out_tail or "(no output)", "```"]
        lines.append("")
    path = out / "REPORT.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--source", type=Path, help="install from this checkout instead of PyPI (e.g. --source .)")
    src.add_argument("--spec", default="epi-recorder", help="pip requirement to install (default: epi-recorder)")
    ap.add_argument("--expect-version", help="fail if the installed version is not this one")
    ap.add_argument("--out", type=Path, default=Path("user-journey-report"), help="where to write REPORT.md")
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder (venv, homes, files)")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every command")
    args = ap.parse_args(argv)

    spec = str(args.source.resolve()) if args.source else args.spec
    work = Path(tempfile.mkdtemp(prefix="epi-user-journey-"))
    print(f"Working folder: {work}\nInstalling {spec} into a fresh virtual environment...")
    py, bindir = make_venv(work)
    j = Journey(work, args.out, py, bindir, args.verbose)
    version = "?"
    try:
        ok, extras = install(j, spec)
        if ok:
            v = j.run([str(py), "-c", "import importlib.metadata as m; print(m.version('epi-recorder'))"],
                      cwd=work, home=j.home("alice"))
            version = v.out.strip().splitlines()[-1] if v.code == 0 else "?"
            j._pending.clear()
            new_user(j, args.expect_version)
            sealed = developer(j)
            if sealed:
                reviewer(j, sealed)
                attacker(j, sealed)
            privacy(j)
            ci(j)
            integrations(j, extras)
    finally:
        report = write_report(args.out, j.checks, {
            "when": _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "spec": "this checkout" if args.source else spec,
            "version": version,
            "python": platform.python_version(),
            "os": f"{platform.system()} {platform.release()}",
        })
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    failed = [c for c in j.checks if not c.passed]
    print(f"\n{len(j.checks) - len(failed)}/{len(j.checks)} passed. Report: {report}")
    return 1 if failed or not j.checks else 0


if __name__ == "__main__":
    sys.exit(main())
