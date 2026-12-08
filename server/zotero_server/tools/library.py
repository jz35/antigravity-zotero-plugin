"""Library, collection, tag, and status MCP tool implementations."""

from __future__ import annotations

import urllib.request
from typing import Any

from ..db import get_collections_map, get_library_names, top_level_where_sql
from ..store import ZoteroStore


def tool_zotero_status(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    cfg = store.refresh_config()
    data_dir = store.data_dir

    # Optional non-intrusive probe of Zotero Desktop Local HTTP API
    port = cfg.get("httpPort", 23119)
    local_api_live = False
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/connector/ping", method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            local_api_live = resp.status == 200
    except Exception:
        local_api_live = False

    wal_file = data_dir / "zotero.sqlite-wal"
    zotero_running_wal = wal_file.is_file() and wal_file.stat().st_size > 0

    conn = store.connect()
    try:
        libs = get_library_names(conn)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT COUNT(*) FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {top_level_where_sql()}
            """
        )
        paper_count = cur.fetchone()[0]

        cur.execute(
            "SELECT COUNT(*) FROM collections WHERE collectionID NOT IN (SELECT collectionID FROM deletedCollections)"
        )
        col_count = cur.fetchone()[0]

        cur.execute(
            """
            SELECT COUNT(*) FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND (ia.parentItemID IS NULL OR ia.parentItemID NOT IN (SELECT itemID FROM deletedItems))
            """
        )
        att_count = cur.fetchone()[0]

        cur.execute(
            """
            SELECT COUNT(*) FROM itemAnnotations ann
            JOIN items ann_i ON ann.itemID = ann_i.itemID
            JOIN itemAttachments att ON ann.parentItemID = att.itemID
            JOIN items att_i ON att.itemID = att_i.itemID
            WHERE ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND (att.parentItemID IS NULL OR att.parentItemID NOT IN (SELECT itemID FROM deletedItems))
            """
        )
        ann_count = cur.fetchone()[0]
    finally:
        conn.close()

    return {
        "connected": True,
        "dataDir": str(data_dir),
        "discoverySource": cfg.get("source"),
        "zoteroVersion": cfg.get("appVersion"),
        "zoteroDesktopActive": bool(local_api_live or zotero_running_wal),
        "localHttpApiEnabledInPrefs": cfg.get("localApiEnabledPref"),
        "localHttpApiReachable": local_api_live,
        "readMode": "wal_safe_sqlite_snapshot",
        "summary": {
            "libraries": list(libs.values()),
            "totalTopLevelPapers": paper_count,
            "totalCollections": col_count,
            "totalActiveAttachments": att_count,
            "totalActiveAnnotations": ann_count,
        },
    }


def tool_zotero_list_libraries(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    conn = store.connect()
    try:
        libs = get_library_names(conn)
        cur = conn.cursor()

        cur.execute(
            f"""
            SELECT i.libraryID, COUNT(*) AS cnt
            FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {top_level_where_sql()}
            GROUP BY i.libraryID
            """
        )
        paper_counts = {r["libraryID"]: r["cnt"] for r in cur.fetchall()}

        cur.execute(
            """
            SELECT libraryID, COUNT(*) AS cnt
            FROM collections
            WHERE collectionID NOT IN (SELECT collectionID FROM deletedCollections)
            GROUP BY libraryID
            """
        )
        col_counts = {r["libraryID"]: r["cnt"] for r in cur.fetchall()}

        out = []
        for lid, info in libs.items():
            out.append(
                {
                    **info,
                    "paperCount": paper_counts.get(lid, 0),
                    "collectionCount": col_counts.get(lid, 0),
                }
            )
        return {"libraries": out}
    finally:
        conn.close()


def tool_zotero_list_collections(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    conn = store.connect()
    try:
        col_map = get_collections_map(conn)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT ci.collectionID, COUNT(*) AS cnt
            FROM collectionItems ci
            JOIN items i ON ci.itemID = i.itemID
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {top_level_where_sql()}
            GROUP BY ci.collectionID
            """
        )
        direct_counts = {r["collectionID"]: r["cnt"] for r in cur.fetchall()}

        cols = []
        for cid, entry in col_map.items():
            if library_id is not None and entry["libraryID"] != int(library_id):
                continue
            cols.append(
                {
                    "collectionID": cid,
                    "key": entry["key"],
                    "name": entry["name"],
                    "path": entry["path"],
                    "parentKey": entry["parentKey"],
                    "libraryID": entry["libraryID"],
                    "libraryName": entry["libraryName"],
                    "itemCount": direct_counts.get(cid, 0),
                }
            )
        cols.sort(key=lambda c: (c["libraryID"], c["path"].lower()))
        return {"collections": cols, "total": len(cols)}
    finally:
        conn.close()


def tool_zotero_list_tags(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    query = str(args.get("query", "")).strip().lower()
    limit = max(1, min(int(args.get("limit", 100)), 500))

    conn = store.connect()
    try:
        where_clauses = [top_level_where_sql()]
        params: list[Any] = []
        if library_id is not None:
            where_clauses.append("i.libraryID = ?")
            params.append(int(library_id))

        where_sql = " AND ".join(f"({w})" for w in where_clauses)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT t.name, COUNT(DISTINCT i.itemID) AS itemCount
            FROM itemTags itg
            JOIN tags t ON itg.tagID = t.tagID
            JOIN items i ON itg.itemID = i.itemID
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {where_sql}
            GROUP BY t.tagID, t.name
            ORDER BY itemCount DESC, LOWER(t.name) ASC
            """,
            params,
        )
        tags = []
        for r in cur.fetchall():
            if query and query not in r["name"].lower():
                continue
            tags.append({"tag": r["name"], "count": r["itemCount"]})
        return {"total": len(tags), "tags": tags[:limit]}
    finally:
        conn.close()


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_status": {
        "name": "zotero_status",
        "description": "Check Zotero Desktop connection status, discovered data directory, running state, libraries (My Library + Group Libraries), and total counts of papers, collections, attachments, and annotations.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_status,
    },
    "zotero_list_libraries": {
        "name": "zotero_list_libraries",
        "description": "List all libraries in Zotero Desktop (My Library, Group Libraries, and Feeds) with paper and collection counts.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_list_libraries,
    },
    "zotero_list_collections": {
        "name": "zotero_list_collections",
        "description": "List collections (folders and nested subcollections) in Zotero Desktop with their hierarchical path, collection key, library ID, and active paper counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter (e.g., 1 for My Library, or a group library ID from zotero_list_libraries).",
                }
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_list_collections,
    },
    "zotero_list_tags": {
        "name": "zotero_list_tags",
        "description": "List tags used on active papers in Zotero Desktop, sorted by frequency.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional case-insensitive substring filter for tag names.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum tags to return (1-500, default: 100).",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_list_tags,
    },
}
