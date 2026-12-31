"""Smoke-test a packed EPI .mcpb bundle the way Claude Desktop runs it.

Unpacks the bundle, starts the server with the bundle's own ``mcp_config``
(``uv run --directory <bundle> src/server.py``), then speaks MCP over stdio:
initialize, tools/list, prompts/list. Fails if the server does not start or if
its tools and prompts differ from the ones the manifest advertises.

Usage:
    python scripts/smoke_mcpb.py path/to/epi-recorder-mcp-X.Y.Z.mcpb [--seal]

``--seal`` also seals a two-message record exactly as Claude does it, and checks that
the answer is short enough for Claude and that the file is in the folder for sealed files.

Needs ``uv`` on PATH and network access to PyPI (uv installs the pinned
``epi-recorder`` release into a fresh environment on first run).
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

STARTUP_TIMEOUT_S = 600  # first run downloads Python packages
CALL_TIMEOUT_S = 120
MAX_ANSWER_CHARS = 100_000  # claude.ai and Claude Desktop accept about 150,000 per tool answer


class StdioClient:
    def __init__(self, cmd: list[str], cwd: Path, env: dict[str, str]):
        self.proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr: list[str] = []
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()
        self._next_id = 0

    def _pump_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def _pump_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr.append(line)

    def stderr_tail(self, n: int = 40) -> str:
        return "".join(self._stderr[-n:])

    def send(self, method: str, params: dict | None = None, *, notify: bool = False) -> int | None:
        msg: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        msg_id = None
        if not notify:
            self._next_id += 1
            msg_id = msg["id"] = self._next_id
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        return msg_id

    def request(self, method: str, params: dict | None = None, timeout: float = CALL_TIMEOUT_S) -> dict:
        msg_id = self.send(method, params)
        while True:
            try:
                line = self._lines.get(timeout=timeout)
            except queue.Empty:
                raise SystemExit(f"FAIL: no reply to {method} within {timeout}s\n{self.stderr_tail()}")
            if line is None:
                raise SystemExit(f"FAIL: server exited during {method}\n{self.stderr_tail()}")
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                raise SystemExit(f"FAIL: non-JSON on stdout (breaks stdio transport): {line[:200]!r}")
            if msg.get("id") != msg_id:
                continue  # notifications / logs
            if "error" in msg:
                raise SystemExit(f"FAIL: {method} returned error {msg['error']}")
            return msg["result"]

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


def _unpack(bundle: Path, dest: Path) -> None:
    with zipfile.ZipFile(bundle) as zf:
        for info in zf.infolist():
            target = (dest / info.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise SystemExit(f"FAIL: unsafe path in bundle: {info.filename}")
        zf.extractall(dest)


def _command(manifest: dict, bundle_dir: Path) -> list[str]:
    cfg = manifest["server"]["mcp_config"]
    args = [a.replace("${__dirname}", str(bundle_dir)) for a in cfg.get("args", [])]
    exe = shutil.which(cfg["command"])
    if exe is None:
        raise SystemExit(f"FAIL: {cfg['command']!r} is not on PATH")
    return [exe, *args]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--seal", action="store_true", help="also seal a tiny record")
    opts = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="epi-mcpb-") as tmp:
        bundle_dir = Path(tmp) / "bundle"
        bundle_dir.mkdir()
        _unpack(opts.bundle, bundle_dir)
        manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))

        for required in ("manifest.json", "pyproject.toml", manifest["server"]["entry_point"]):
            if not (bundle_dir / required).is_file():
                raise SystemExit(f"FAIL: bundle is missing {required}")
        for forbidden in ("server/lib", "server/venv", ".venv"):
            if (bundle_dir / forbidden).exists():
                raise SystemExit(f"FAIL: uv bundles must not ship {forbidden}")

        env = dict(os.environ)
        keys = Path(tmp) / "keys"
        keys.mkdir()
        env["EPI_KEYS_DIR"] = str(keys)  # a throwaway signing key, not the real one
        folder = Path(tmp) / "sealed"
        env["EPI_MCP_OUTPUT_DIR"] = str(folder)  # "Folder for sealed files", chosen at install time

        client = StdioClient(_command(manifest, bundle_dir), bundle_dir, env)
        try:
            init = client.request(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "epi-mcpb-smoke", "version": "1"},
                },
                timeout=STARTUP_TIMEOUT_S,
            )
            client.send("notifications/initialized", notify=True)
            server_version = init.get("serverInfo", {}).get("version")
            print(f"server: {init.get('serverInfo')}")
            if server_version != manifest["version"]:
                raise SystemExit(
                    f"FAIL: server reports version {server_version}, manifest says {manifest['version']}"
                )

            tools = {t["name"] for t in client.request("tools/list")["tools"]}
            want_tools = {t["name"] for t in manifest.get("tools", [])}
            print(f"tools: {sorted(tools)}")
            if tools != want_tools:
                raise SystemExit(
                    f"FAIL: tools differ. server-only={sorted(tools - want_tools)} "
                    f"manifest-only={sorted(want_tools - tools)}"
                )

            prompts = {p["name"] for p in client.request("prompts/list")["prompts"]}
            want_prompts = {p["name"] for p in manifest.get("prompts", [])}
            print(f"prompts: {sorted(prompts)}")
            if prompts != want_prompts:
                raise SystemExit(
                    f"FAIL: prompts differ. server-only={sorted(prompts - want_prompts)} "
                    f"manifest-only={sorted(want_prompts - prompts)}"
                )

            if opts.seal:
                # Only what Claude sends: the messages and a goal. This check once passed
                # include_bytes=False, which Claude does not, and so never saw that the normal
                # answer was four times larger than Claude accepts.
                result = client.request(
                    "tools/call",
                    {
                        "name": "epi_seal_record",
                        "arguments": {
                            "goal": "mcpb smoke test",
                            "events": [
                                {"kind": "user.message", "content": {"text": "Is the bundle working?"}},
                                {"kind": "assistant.message", "content": {"text": "Yes."}},
                            ],
                        },
                    },
                )
                if result.get("isError"):
                    raise SystemExit(f"FAIL: epi_seal_record returned an error: {result}")
                payload = result.get("structuredContent")
                if payload is None:
                    text = next((c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"), "")
                    try:
                        payload = json.loads(text)
                    except json.JSONDecodeError:
                        payload = {}
                print(f"sealed: sha256={payload.get('sha256')}")
                if not payload.get("sha256"):
                    raise SystemExit(f"FAIL: no sha256 in seal result: {json.dumps(result)[:500]}")
                size = len(json.dumps(result))
                print(f"answer: {size} characters")
                if size > MAX_ANSWER_CHARS:
                    raise SystemExit(f"FAIL: the answer has {size} characters; Claude accepts about 150,000")
                saved = Path(payload.get("saved_to") or payload.get("epi_path") or "")
                print(f"saved to: {saved}")
                if not saved.is_file() or saved.parent.resolve() != folder.resolve():
                    raise SystemExit(f"FAIL: the sealed file is not in the chosen folder {folder}: {saved}")
        finally:
            client.close()

    print("OK: bundle starts and serves the advertised tools and prompts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
