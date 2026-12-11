"""Entry point for the EPI MCP bundle.

The server ships in epi-recorder (epi_mcp.server); pyproject.toml next to
this folder pins the matching release. This file only starts it over stdio,
exactly as the `epi-recorder-mcp` console script does.
"""

from epi_mcp.server import main

if __name__ == "__main__":
    main()
