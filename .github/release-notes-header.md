> **Which file do I need?**
> - **Python users:** nothing here. Run `pip install epi-recorder`.
> - **`epi-setup-*.exe`** installs the `epi` command-line tool on Windows without Python.
> - **Looking for the MCP server?** Claude Desktop: download **`epi-recorder-mcp-*.mcpb`** below and open it; it installs itself. Any other MCP client (Cursor, VS Code): add this to its settings; it needs [`uv`](https://docs.astral.sh/uv/getting-started/installation/):
>   `{"mcpServers":{"epi":{"command":"uvx","args":["epi-recorder-mcp"]}}}`
>   Details: [mcp_package/README.md](https://github.com/mohdibrahimaiml/epi-recorder/tree/main/mcp_package)

