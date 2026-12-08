"""Stdio JSON-RPC 2.0 MCP server loop and request dispatcher (with MCP Apps UI resource support)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .constants import READER_MIME_TYPE, READER_RESOURCE_URI, SERVER_NAME, SERVER_VERSION
from .store import ZoteroStore
from .tools import TOOL_MAP, TOOLS

_BUNDLED_READER_HTML = Path(__file__).resolve().parent / "assets" / "reader.html"


def _load_reader_html() -> str:
    override = os.environ.get("ZOTERO_READER_HTML", "").strip()
    target = Path(override).expanduser() if override else _BUNDLED_READER_HTML
    if not target.is_file():
        raise FileNotFoundError(f"Zotero Reader UI bundle not found at: {target}")
    return target.read_text(encoding="utf-8")


def _serialize_tool_entry(t: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": t["name"],
        "description": t["description"],
        "inputSchema": t["inputSchema"],
    }
    if t.get("title"):
        entry["title"] = t["title"]
    if t.get("_meta"):
        entry["_meta"] = t["_meta"]
    return entry


def handle_rpc(msg: dict[str, Any], store: ZoteroStore) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications have no id and expect no response
    if req_id is None:
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "initialize":
        client_proto = params.get("protocolVersion")
        supported = {"2024-11-05", "2025-03-26", "2025-06-18"}
        proto = client_proto if client_proto in supported else "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {
                    "tools": {},
                    "resources": {},
                },
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                },
            },
        }

    if method == "tools/list":
        public_tools = [_serialize_tool_entry(t) for t in TOOLS]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": public_tools}}

    if method == "resources/list":
        resources = [
            {
                "uri": READER_RESOURCE_URI,
                "name": "Zotero Paper Reader",
                "description": "Interactive Zotero library browser and PDF reader MCP App.",
                "mimeType": READER_MIME_TYPE,
                "_meta": {
                    "ui": {
                        "prefersBorder": False,
                    }
                },
            }
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": resources}}

    if method == "resources/read":
        uri = str(params.get("uri", "")).strip()
        if uri != READER_RESOURCE_URI:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32002, "message": f"Resource not found: {uri}"},
            }
        try:
            html_text = _load_reader_html()
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": f"Failed to read UI resource: {exc}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "contents": [
                    {
                        "uri": READER_RESOURCE_URI,
                        "mimeType": READER_MIME_TYPE,
                        "text": html_text,
                        "_meta": {
                            "ui": {
                                "prefersBorder": False,
                            }
                        },
                    }
                ]
            },
        }

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        tool_def = TOOL_MAP.get(tool_name)
        if not tool_def:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
            }
        try:
            result_obj = tool_def["handler"](store, tool_args)
            if isinstance(result_obj, dict) and result_obj.get("_mcp_result") is True:
                rpc_result: dict[str, Any] = {
                    "content": result_obj.get("content", []),
                }
                if "structuredContent" in result_obj:
                    rpc_result["structuredContent"] = result_obj["structuredContent"]
                if result_obj.get("isError"):
                    rpc_result["isError"] = True
                return {"jsonrpc": "2.0", "id": req_id, "result": rpc_result}

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(result_obj, ensure_ascii=False, indent=2),
                        }
                    ]
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Zotero Desktop MCP Server")
    parser.add_argument(
        "--data-dir",
        dest="plugin_data_dir",
        default=None,
        help="Persistent plugin data directory for reader state and temporary crop staging.",
    )
    parsed, _ = parser.parse_known_args(argv)

    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    store = ZoteroStore(plugin_data_dir=parsed.plugin_data_dir)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        if not isinstance(msg, dict):
            continue

        try:
            resp = handle_rpc(msg, store)
        except Exception as exc:
            req_id = msg.get("id")
            if req_id is None:
                continue
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }

        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
