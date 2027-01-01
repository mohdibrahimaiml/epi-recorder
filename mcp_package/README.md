<!-- mcp-name: io.github.mohdibrahimaiml/epi-recorder-mcp -->

# epi-recorder-mcp

The EPI evidence server for MCP clients, as its own distribution, so it starts
with one command and no extras syntax.

```json
{"mcpServers":{"epi":{"command":"uvx","args":["epi-recorder-mcp"]}}}
```

**Claude Desktop, one click:** download `epi-recorder-mcp-<version>.mcpb` from the
[latest release](https://github.com/mohdibrahimaiml/epi-recorder/releases/latest) (attached from v4.12.7 on) and open it. Claude Desktop
sets up Python and the package itself, so you need nothing else installed.

**Any MCP client:** paste that line into your client's settings
(Claude Desktop: `claude_desktop_config.json`; Cursor: `.cursor/mcp.json`) and restart the
client. It fetches `epi-recorder-mcp` from PyPI and starts it. The only thing the machine needs
is [`uv`](https://docs.astral.sh/uv/getting-started/installation/), which provides `uvx`.
Without `uv`: `pip install epi-recorder-mcp`, then use `"command": "epi-recorder-mcp"` with no
`args`. The `epi-setup-*.exe` on the GitHub Releases page installs the `epi` command-line tool,
not this server.

Five tools:

- `epi_seal_record` — seal caller-provided observable events into a signed
  `.epi` file, and say where it is and what its self-check found.
- `epi_verify` — verify a `.epi` file: integrity, signature, identity, trust.
- `epi_export_summary` — read back a sealed timeline.
- `epi_compare_runs` — compare two sealed timelines: step deltas, decisions
  and the first point where they diverge.
- `epi_delete_artifact` — delete a sealed file. On your own computer that is the
  file in your folder; a hosted server deletes its copy.

Every check is offline. No account, no licence, no server. Sealing works offline too; when
there is a network, a hash of the steps (never their content) goes to public time-stamp
services, so the file can prove when it existed. `EPI_NOTARIZE=0` turns that off.

Every sealed file is saved in your folder for sealed files, as
`sealed-<date>-<time>.epi`, and stays there. Ask for a file name if you want another
one. The answer says where the file is; it does not repeat the file as text, unless a
client asks for it with `include_bytes: true`.

Environment: `EPI_MCP_OUTPUT_DIR` sets that folder. `output_path` must stay inside
it. When it is unset the server uses `$EPI_HOME/output` if `EPI_HOME` is set, otherwise the fixed
`~/Documents/EPI` (created on first use) — never the start-up working
directory, which MCP clients choose arbitrarily (the `.mcpb` bundle
folder, `/`, your home). The one-click Claude Desktop bundle asks for
this folder at install time (“Folder for sealed files”, default
`~/Documents/EPI`) and passes it as `EPI_MCP_OUTPUT_DIR`. Paths outside
the folder, non-`.epi` names, and symlinked components are refused.
Network callers cannot choose an output path at all.

## Why this package exists

The Official MCP Registry runs a PyPI server by installing the package and
executing a program named after it. `epi-recorder` provides `epi`,
`epi-register`, `epi-mcp` and `epi-mcp-http`, and none of those is called
`epi-recorder`, so `uvx epi-recorder` fails with:

```
An executable named `epi-recorder` is not provided by package `epi-recorder`.
```

This package adds exactly one executable, `epi-recorder-mcp`, and depends on
`epi-recorder[mcp]`. It contains no code of its own. If you already have the
main package installed, this equivalent line still works and is what the
project README has always documented:

```json
{"mcpServers":{"epi":{"command":"uvx","args":["--from","epi-recorder[mcp]","epi-mcp"]}}}
```

## Remote hosts

`epi-recorder` also ships `epi-mcp-http` for a Streamable HTTP deployment at
`/mcp`. The hosted instance is `https://epi-mcp.onrender.com/mcp` and requires
OAuth; its contract is documented in
[EPI-MCP-CONTRACT.md](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/docs/EPI-MCP-CONTRACT.md).

## Licence

Apache-2.0. The full text is in the repository's
[LICENSE](https://github.com/mohdibrahimaiml/epi-recorder/blob/main/LICENSE).
