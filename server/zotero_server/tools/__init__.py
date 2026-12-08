"""MCP tool registry aggregating all Zotero tools in canonical order."""

from __future__ import annotations

from typing import Any

from .content import TOOL_DEFS as _CONTENT_TOOLS
from .items import TOOL_DEFS as _ITEM_TOOLS
from .library import TOOL_DEFS as _LIBRARY_TOOLS

_ALL_DEFS: dict[str, dict[str, Any]] = {
    **_LIBRARY_TOOLS,
    **_ITEM_TOOLS,
    **_CONTENT_TOOLS,
}

_TOOL_ORDER = [
    "zotero_status",
    "zotero_list_libraries",
    "zotero_list_collections",
    "zotero_list_items",
    "zotero_search_items",
    "zotero_get_item",
    "zotero_read_paper_fulltext",
    "zotero_get_annotations",
    "zotero_list_tags",
    "zotero_export_bibtex",
]

TOOLS: list[dict[str, Any]] = [_ALL_DEFS[name] for name in _TOOL_ORDER]
TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOLS}

__all__ = ["TOOLS", "TOOL_MAP"]
