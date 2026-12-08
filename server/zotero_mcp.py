#!/usr/bin/env python3
"""
Zotero Desktop MCP Server (stdio JSON-RPC 2.0)

Thin CLI entrypoint delegating to the modular `zotero_server` package.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SERVER_DIR = str(Path(__file__).resolve().parent)
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

from zotero_server.rpc import main  # noqa: E402

if __name__ == "__main__":
    main()
