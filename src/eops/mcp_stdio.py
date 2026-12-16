"""The local MCP server (stdio), for Claude Desktop, Claude Code and other MCP clients:

    uvx eops-server eops-mcp        or        pip install eops-server && eops-mcp

Without any setup it answers with hourly day-ahead prices and CO₂ for Denmark, every EU price zone, Norway and
Switzerland (no key; only Ireland needs ENTSOE_API_TOKEN). With EOPS_DATA_DIR
pointing at an EOPS server's data folder, it also answers from the company's own production orders: move
suggestions, the process profile and the server's status.
"""
from __future__ import annotations

import json
import os

from . import __version__
from .mcp_tools import INSTRUCTIONS, register_tools


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def build_server():
    from mcp.server.mcpserver import MCPServer

    data = os.environ.get("EOPS_DATA_DIR")
    server = MCPServer(name="eops", title="EOPS", instructions=INSTRUCTIONS, version=__version__)
    register_tools(
        server,
        hent_seneste=lambda: _read(os.path.join(data, "seneste-bc.json")) if data else None,
        hent_kalibrering=lambda: _read(os.path.join(data, "kalibrering-bc.json")) if data else None,
        status=lambda: {"version": __version__, "data": data or "ingen (sæt EOPS_DATA_DIR til EOPS-serverens datamappe)"},
        planlaegning=bool(data),
    )
    return server


def main():
    import logging
    logging.getLogger("httpx").setLevel(logging.WARNING)
    build_server().run("stdio")


if __name__ == "__main__":
    main()
