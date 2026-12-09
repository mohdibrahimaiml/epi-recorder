> **Which file do I need?**
> - **Python users:** nothing here. Run `pip install epi-recorder`.
> - **`epi-setup-*.exe`** installs the `epi` command-line tool on Windows without Python.
> - **Looking for the MCP server?** There is nothing to download. Add this to your MCP client's settings (Claude Desktop, Cursor, VS Code); it needs [`uv`](https://docs.astral.sh/uv/getting-started/installation/):
>   `{"mcpServers":{"epi":{"command":"uvx","args":["epi-recorder-mcp"]}}}`
>   Details: [mcp_package/README.md](https://github.com/mohdibrahimaiml/epi-recorder/tree/main/mcp_package)

