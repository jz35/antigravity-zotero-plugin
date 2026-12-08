"""MCP App interactive PDF reader entrypoint and App-Only helper tools."""

from __future__ import annotations

import base64
import json
import re
import uuid
from pathlib import Path
from typing import Any

from ..constants import READER_RESOURCE_URI
from ..db import find_item_row
from ..store import ZoteroStore
from ..workspace_notes import read_project_paper_notes
from .items import tool_zotero_get_item, tool_zotero_list_items, tool_zotero_search_items
from .library import tool_zotero_list_collections, tool_zotero_list_libraries

_READER_META = {
    "ui": {
        "resourceUri": READER_RESOURCE_URI,
    },
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Zotero Reader"},
            {"type": "global", "title": "Zotero Reader"},
        ]
    },
}

_APP_ONLY_META = {
    "ui": {
        "visibility": ["app"],
    }
}


def _load_reader_state(store: ZoteroStore) -> dict[str, Any]:
    path = store.reader_state_path
    if not path.is_file():
        return {
            "openTabs": [],
            "activeTabKey": None,
            "activeWorkspace": None,
            "recentWorkspaces": [],
            "zoom": 1.15,
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "openTabs": data.get("openTabs") if isinstance(data.get("openTabs"), list) else [],
                "activeTabKey": data.get("activeTabKey"),
                "activeWorkspace": data.get("activeWorkspace"),
                "recentWorkspaces": data.get("recentWorkspaces") if isinstance(data.get("recentWorkspaces"), list) else [],
                "zoom": float(data.get("zoom", 1.15)),
            }
    except Exception:
        pass
    return {
        "openTabs": [],
        "activeTabKey": None,
        "activeWorkspace": None,
        "recentWorkspaces": [],
        "zoom": 1.15,
    }


def _save_reader_state(store: ZoteroStore, state: dict[str, Any]) -> dict[str, Any]:
    path = store.reader_state_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state


def _pick_pdf_attachment(
    store: ZoteroStore,
    item_key: str,
    attachment_key: str | None = None,
    library_id: int | None = None,
) -> tuple[str, Path, str]:
    conn = store.connect()
    try:
        row = find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
        iid = row["itemID"]
        cur = conn.cursor()
        cur.execute(
            """
            SELECT att_i.key, ia.linkMode, ia.contentType, ia.path
            FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE (ia.parentItemID = ? OR ia.itemID = ?)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY CASE WHEN ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf' THEN 0 ELSE 1 END,
                     att_i.itemID ASC
            """,
            (iid, iid),
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    target_att = attachment_key.strip().upper() if attachment_key else None
    for r in rows:
        if target_att and str(r["key"]).upper() != target_att:
            continue
        f_path = store.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
        if f_path and f_path.is_file():
            is_pdf = r["contentType"] == "application/pdf" or f_path.suffix.lower() == ".pdf"
            if is_pdf:
                return r["key"], f_path, f_path.name

    raise FileNotFoundError(
        f"No readable local PDF attachment found for item '{item_key}'"
        + (f" (attachment '{attachment_key}')" if attachment_key else "")
        + "."
    )


def tool_zotero_open_reader(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip() or None
    attachment_key = str(args.get("attachment_key", "")).strip() or None
    library_id = args.get("library_id")
    collection = str(args.get("collection", "")).strip() or None
    page_raw = args.get("page")
    page = max(1, int(page_raw)) if page_raw is not None else None
    workspace_dir = str(args.get("workspace_dir", "")).strip() or None

    state = _load_reader_state(store)
    if workspace_dir:
        resolved_ws = str(Path(workspace_dir).expanduser().resolve())
        state["activeWorkspace"] = resolved_ws
        recent = [w for w in state.get("recentWorkspaces", []) if w != resolved_ws]
        state["recentWorkspaces"] = [resolved_ws, *recent][:8]

    active_item: dict[str, Any] | None = None
    if item_key:
        active_item = tool_zotero_get_item(
            store,
            {
                "item_key": item_key,
                "library_id": library_id,
                "include_annotations": True,
            },
        )
        pdf_atts = [
            a for a in (active_item.get("attachments") or [])
            if a.get("fileExists") and (
                a.get("contentType") == "application/pdf" or str(a.get("filename") or "").lower().endswith(".pdf")
            )
        ]
        chosen_att = attachment_key or (pdf_atts[0]["attachmentKey"] if pdf_atts else None)
        tabs = [t for t in state.get("openTabs", []) if str(t.get("itemKey", "")).upper() != active_item["key"].upper()]
        existing_tab = next(
            (t for t in state.get("openTabs", []) if str(t.get("itemKey", "")).upper() == active_item["key"].upper()),
            None,
        )
        tab_entry = {
            "itemKey": active_item["key"],
            "libraryID": active_item["libraryID"],
            "title": active_item["title"],
            "citekey": active_item.get("citekey") or active_item["key"],
            "attachmentKey": chosen_att or (existing_tab.get("attachmentKey") if existing_tab else None),
            "page": page or (existing_tab.get("page") if existing_tab else 1),
        }
        state["openTabs"] = [tab_entry, *tabs][:12]
        state["activeTabKey"] = active_item["key"]
    elif state.get("activeTabKey"):
        try:
            active_tab = next(
                (t for t in state.get("openTabs", []) if t.get("itemKey") == state["activeTabKey"]),
                None,
            )
            active_item = tool_zotero_get_item(
                store,
                {
                    "item_key": state["activeTabKey"],
                    "library_id": active_tab.get("libraryID") if active_tab else None,
                    "include_annotations": True,
                },
            )
        except Exception:
            active_item = None

    _save_reader_state(store, state)

    libraries = tool_zotero_list_libraries(store, {})["libraries"]
    collections = tool_zotero_list_collections(store, {})["collections"]
    initial_items = tool_zotero_list_items(
        store,
        {
            "library_id": library_id,
            "collection": collection,
            "limit": 40,
        },
    )

    active_notes: dict[str, Any] | None = None
    active_ws = state.get("activeWorkspace")
    if active_ws and active_item:
        try:
            active_notes = read_project_paper_notes(active_ws, item_key=active_item["key"], citekey=active_item.get("citekey"))
        except Exception:
            active_notes = None

    structured = {
        "libraries": libraries,
        "collections": collections,
        "initialItems": initial_items,
        "selectedCollection": collection,
        "state": state,
        "activeItem": active_item,
        "targetPage": page,
        "targetAttachmentKey": attachment_key,
        "activeProjectNotes": active_notes,
    }

    if active_item:
        summary_msg = (
            f"Opened '{active_item['title']}' (key={active_item['key']}, citekey={active_item.get('citekey')}) "
            f"in Zotero Reader"
            + (f" at page {page}" if page else "")
            + (f" (workspace: {active_ws})" if active_ws else "")
            + "."
        )
    else:
        summary_msg = (
            f"Opened Zotero Reader with {len(libraries)} libraries and {len(collections)} collections."
        )

    return {
        "_mcp_result": True,
        "content": [{"type": "text", "text": summary_msg}],
        "structuredContent": structured,
    }


def tool_zotero_app_get_pdf_chunk(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    attachment_key = str(args.get("attachment_key", "")).strip() or None
    library_id = args.get("library_id")
    offset = max(0, int(args.get("offset", 0)))
    length = max(16384, min(int(args.get("length", 524288)), 786432))

    chosen_att_key, pdf_path, filename = _pick_pdf_attachment(store, item_key, attachment_key, library_id)
    total_bytes = pdf_path.stat().st_size
    with pdf_path.open("rb") as fh:
        fh.seek(offset)
        chunk = fh.read(length)

    bytes_read = len(chunk)
    return {
        "itemKey": item_key,
        "attachmentKey": chosen_att_key,
        "filename": filename,
        "totalBytes": total_bytes,
        "offset": offset,
        "bytesRead": bytes_read,
        "hasMore": (offset + bytes_read) < total_bytes,
        "base64": base64.b64encode(chunk).decode("ascii"),
    }


def tool_zotero_app_stage_crop(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    raw_b64 = str(args.get("png_base64", "")).strip()
    if not raw_b64:
        raise ValueError("Parameter 'png_base64' is required.")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]

    item_key = re.sub(r"[^a-zA-Z0-9_-]", "", str(args.get("item_key", "paper"))) or "paper"
    att_label = re.sub(r"[^a-zA-Z0-9_-]", "", str(args.get("attachment_label", "main"))) or "main"
    page = max(1, int(args.get("page", 1)))

    png_bytes = base64.b64decode(raw_b64)
    if len(png_bytes) > 8 * 1024 * 1024:
        raise ValueError("Cropped image exceeds 8 MiB limit.")

    crop_id = f"{item_key}_{att_label}_p{page}_{uuid.uuid4().hex[:8]}.png"
    crop_path = store.tmp_crops_dir / crop_id
    crop_path.write_bytes(png_bytes)

    return {
        "cropId": crop_id,
        "cropPath": str(crop_path),
        "cropUri": crop_path.as_uri(),
        "sizeBytes": len(png_bytes),
    }


def tool_zotero_app_save_state(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    state = _load_reader_state(store)
    if isinstance(args.get("openTabs"), list):
        state["openTabs"] = args["openTabs"][:12]
    if "activeTabKey" in args:
        state["activeTabKey"] = args["activeTabKey"]
    if "activeWorkspace" in args and args["activeWorkspace"]:
        resolved = str(Path(str(args["activeWorkspace"])).expanduser().resolve())
        state["activeWorkspace"] = resolved
        recent = [w for w in state.get("recentWorkspaces", []) if w != resolved]
        state["recentWorkspaces"] = [resolved, *recent][:8]
    if "zoom" in args and args["zoom"] is not None:
        state["zoom"] = max(0.5, min(float(args["zoom"]), 3.0))
    return _save_reader_state(store, state)


def tool_zotero_app_browse(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    action = str(args.get("action", "list")).strip()
    if action == "search":
        return tool_zotero_search_items(
            store,
            {
                "query": str(args.get("query", "")).strip(),
                "search_fulltext": bool(args.get("search_fulltext", False)),
                "library_id": args.get("library_id"),
                "collection": args.get("collection"),
                "limit": int(args.get("limit", 30)),
            },
        )
    if action == "item":
        return tool_zotero_get_item(
            store,
            {
                "item_key": str(args.get("item_key", "")).strip(),
                "library_id": args.get("library_id"),
                "include_annotations": True,
            },
        )
    return tool_zotero_list_items(
        store,
        {
            "library_id": args.get("library_id"),
            "collection": args.get("collection"),
            "sort_by": args.get("sort_by", "dateModified"),
            "limit": int(args.get("limit", 40)),
            "offset": int(args.get("offset", 0)),
        },
    )


def tool_zotero_app_get_crop_preview(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    workspace_dir = str(args.get("workspace_dir", "")).strip()
    rel_path = str(args.get("rel_path", "")).strip()
    if not workspace_dir or not rel_path:
        raise ValueError("Parameters 'workspace_dir' and 'rel_path' are required.")
    assets_root = (Path(workspace_dir).expanduser().resolve() / "papers" / "assets").resolve()
    target = (Path(workspace_dir).expanduser().resolve() / "papers" / rel_path).resolve()
    if assets_root not in target.parents:
        raise ValueError("Access denied: preview path must reside within papers/assets/.")
    if not target.is_file():
        raise FileNotFoundError(f"Crop asset not found: {rel_path}")
    data_b64 = base64.b64encode(target.read_bytes()).decode("ascii")
    return {
        "relPath": rel_path,
        "dataUrl": f"data:image/png;base64,{data_b64}",
    }


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_open_reader": {
        "name": "zotero_open_reader",
        "title": "Zotero Reader",
        "description": (
            "Open the interactive Zotero PDF Reader in the Antigravity side pane (aux_pane) or global view. "
            "Supports opening with no arguments to browse libraries, or passing item_key/page/workspace_dir "
            "to jump directly to a specific paper and page linked to the current project."
        ),
        "_meta": _READER_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "Optional 8-character Zotero item key to open immediately.",
                },
                "attachment_key": {
                    "type": "string",
                    "description": "Optional attachment key when opening a specific PDF (e.g., supplementary).",
                },
                "page": {
                    "type": "integer",
                    "description": "Optional 1-based page number to jump to.",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection name or key to focus in the library drawer.",
                },
                "workspace_dir": {
                    "type": "string",
                    "description": "Optional absolute path of the current project workspace root to bind papers/ notes.",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_open_reader,
    },
    "zotero_app_get_pdf_chunk": {
        "name": "zotero_app_get_pdf_chunk",
        "description": "App-only tool: stream a base64 chunk of a local Zotero PDF attachment.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "attachment_key": {"type": "string"},
                "library_id": {"type": "integer"},
                "offset": {"type": "integer"},
                "length": {"type": "integer"},
            },
            "required": ["item_key"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_get_pdf_chunk,
    },
    "zotero_app_stage_crop": {
        "name": "zotero_app_stage_crop",
        "description": "App-only tool: save a cropped PDF region PNG to temporary plugin storage for multimodal Q&A.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "png_base64": {"type": "string"},
                "item_key": {"type": "string"},
                "attachment_label": {"type": "string"},
                "page": {"type": "integer"},
            },
            "required": ["png_base64"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_stage_crop,
    },
    "zotero_app_save_state": {
        "name": "zotero_app_save_state",
        "description": "App-only tool: persist open reader tabs, zoom level, and active project workspace.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "openTabs": {"type": "array"},
                "activeTabKey": {"type": ["string", "null"]},
                "activeWorkspace": {"type": ["string", "null"]},
                "zoom": {"type": "number"},
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_save_state,
    },
    "zotero_app_browse": {
        "name": "zotero_app_browse",
        "description": "App-only tool: list, search, or load item details inside the Zotero Reader drawer.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "search", "item"]},
                "library_id": {"type": "integer"},
                "collection": {"type": "string"},
                "query": {"type": "string"},
                "search_fulltext": {"type": "boolean"},
                "item_key": {"type": "string"},
                "sort_by": {"type": "string"},
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_browse,
    },
    "zotero_app_get_crop_preview": {
        "name": "zotero_app_get_crop_preview",
        "description": "App-only tool: read an archived crop PNG from workspace/papers/assets/ as a data URL.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {"type": "string"},
                "rel_path": {"type": "string"},
            },
            "required": ["workspace_dir", "rel_path"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_get_crop_preview,
    },
}
