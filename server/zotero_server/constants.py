"""Shared constants for the Zotero Desktop MCP server."""

from __future__ import annotations

SERVER_NAME = "zotero-desktop"
SERVER_VERSION = "2.0.0"

READER_RESOURCE_URI = "ui://zotero/reader.html"
READER_MIME_TYPE = "text/html;profile=mcp-app"

ANNOTATION_TYPE_MAP: dict[int | str, str] = {
    1: "highlight",
    2: "note",
    3: "image",
    4: "ink",
    5: "underline",
    6: "text",
    "1": "highlight",
    "2": "note",
    "3": "image",
    "4": "ink",
    "5": "underline",
    "6": "text",
}

LINK_MODE_MAP: dict[int, str] = {
    0: "imported_file",
    1: "imported_url",
    2: "linked_file",
    3: "linked_url",
}
