"""MCP tool registry aggregating all Zotero tools in canonical order."""

from __future__ import annotations

from typing import Any

from .archive import TOOL_DEFS as _ARCHIVE_TOOLS
from .content import TOOL_DEFS as _CONTENT_TOOLS
from .items import TOOL_DEFS as _ITEM_TOOLS
from .library import TOOL_DEFS as _LIBRARY_TOOLS
from .reader import TOOL_DEFS as _READER_TOOLS

_ALL_DEFS: dict[str, dict[str, Any]] = {
    **_LIBRARY_TOOLS,
    **_ITEM_TOOLS,
    **_CONTENT_TOOLS,
    **_ARCHIVE_TOOLS,
    **_READER_TOOLS,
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
    "zotero_open_reader",
    "zotero_archive_paper_note",
    "zotero_get_project_notes",
    "zotero_app_get_pdf_chunk",
    "zotero_app_stage_crop",
    "zotero_app_save_state",
    "zotero_app_browse",
    "zotero_app_get_crop_preview",
    "zotero_app_list_workspaces",
    "zotero_app_pick_workspace",
    "zotero_app_annotations",
]

TOOLS: list[dict[str, Any]] = [_ALL_DEFS[name] for name in _TOOL_ORDER]
TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOLS}

__all__ = ["TOOLS", "TOOL_MAP"]
