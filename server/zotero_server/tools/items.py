"""Item listing, search, and detail MCP tool implementations."""

from __future__ import annotations

import re
from typing import Any

from ..bibtex import get_or_make_citekey
from ..constants import ANNOTATION_TYPE_MAP, LINK_MODE_MAP
from ..db import (
    assign_attachment_labels,
    find_item_row,
    get_collections_map,
    hydrate_items,
    parse_annotation_position,
    resolve_collection_ids,
    table_has_column,
    top_level_where_sql,
)
from ..store import ZoteroStore
from ..text import strip_html


def tool_zotero_list_items(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    collection = args.get("collection")
    include_subcollections = bool(args.get("include_subcollections", True))
    tag = args.get("tag")
    item_type = args.get("item_type")
    sort_by = args.get("sort_by", "dateModified")
    limit = max(1, min(int(args.get("limit", 25)), 100))
    offset = max(0, int(args.get("offset", 0)))

    conn = store.connect()
    try:
        where_clauses = [top_level_where_sql()]
        params: list[Any] = []

        if library_id is not None:
            where_clauses.append("i.libraryID = ?")
            params.append(int(library_id))

        if collection is not None and str(collection).strip():
            col_map = get_collections_map(conn)
            cids = resolve_collection_ids(
                col_map,
                collection,
                library_id=int(library_id) if library_id is not None else None,
                include_subcollections=include_subcollections,
            )
            if not cids:
                return {
                    "items": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                    "note": f"No collection matched '{collection}'. Call zotero_list_collections to inspect available collections.",
                }
            ph = ",".join("?" for _ in cids)
            where_clauses.append(f"i.itemID IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({ph}))")
            params.extend(cids)

        if tag is not None and str(tag).strip():
            where_clauses.append(
                "i.itemID IN (SELECT itg.itemID FROM itemTags itg JOIN tags t ON itg.tagID = t.tagID WHERE LOWER(t.name) = LOWER(?))"
            )
            params.append(str(tag).strip())

        if item_type is not None and str(item_type).strip():
            where_clauses.append("LOWER(it.typeName) = LOWER(?)")
            params.append(str(item_type).strip())

        where_sql = " AND ".join(f"({w})" for w in where_clauses)

        order_sql = "i.dateModified DESC"
        if sort_by == "dateAdded":
            order_sql = "i.dateAdded DESC"
        elif sort_by == "title":
            order_sql = """
                LOWER(COALESCE(
                    (SELECT idv.value FROM itemData id JOIN fields f ON id.fieldID=f.fieldID JOIN itemDataValues idv ON id.valueID=idv.valueID WHERE id.itemID=i.itemID AND f.fieldName='title'),
                    ''
                )) ASC
            """
        elif sort_by == "date":
            order_sql = """
                COALESCE(
                    (SELECT idv.value FROM itemData id JOIN fields f ON id.fieldID=f.fieldID JOIN itemDataValues idv ON id.valueID=idv.valueID WHERE id.itemID=i.itemID AND f.fieldName='date'),
                    ''
                ) DESC, i.dateModified DESC
            """

        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT COUNT(*) FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {where_sql}
            """,
            params,
        )
        total = cur.fetchone()[0]

        cur.execute(
            f"""
            SELECT i.itemID FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )
        ids = [r["itemID"] for r in cur.fetchall()]
        items = hydrate_items(conn, ids, include_full_abstract=False)
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": (offset + len(items)) < total,
        }
    finally:
        conn.close()


def tool_zotero_search_items(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query", "")).strip()
    if not query:
        raise ValueError("Parameter 'query' must be a non-empty search string.")

    search_fulltext = bool(args.get("search_fulltext", False))
    library_id = args.get("library_id")
    collection = args.get("collection")
    tag = args.get("tag")
    limit = max(1, min(int(args.get("limit", 20)), 100))

    terms = [t.lower() for t in re.split(r"\s+", query) if t.strip()]
    phrase_low = query.lower()

    conn = store.connect()
    try:
        where_clauses = [top_level_where_sql()]
        params: list[Any] = []

        if library_id is not None:
            where_clauses.append("i.libraryID = ?")
            params.append(int(library_id))

        if collection is not None and str(collection).strip():
            col_map = get_collections_map(conn)
            cids = resolve_collection_ids(
                col_map,
                collection,
                library_id=int(library_id) if library_id is not None else None,
                include_subcollections=True,
            )
            if not cids:
                return {"query": query, "results": [], "total": 0}
            ph = ",".join("?" for _ in cids)
            where_clauses.append(f"i.itemID IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({ph}))")
            params.extend(cids)

        if tag is not None and str(tag).strip():
            where_clauses.append(
                "i.itemID IN (SELECT itg.itemID FROM itemTags itg JOIN tags t ON itg.tagID = t.tagID WHERE LOWER(t.name) = LOWER(?))"
            )
            params.append(str(tag).strip())

        where_sql = " AND ".join(f"({w})" for w in where_clauses)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT i.itemID, i.key FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {where_sql}
            """,
            params,
        )
        candidate_ids = [r["itemID"] for r in cur.fetchall()]
        if not candidate_ids:
            return {"query": query, "results": [], "total": 0}

        hydrated = hydrate_items(conn, candidate_ids, include_full_abstract=True)
        id_by_key = {
            (row["libraryID"], row["key"]): cid
            for cid, row in zip(candidate_ids, hydrated)
        }

        # Preload child notes, attachment filenames/keys, and annotations for candidate items
        ph_all = ",".join("?" for _ in candidate_ids)
        notes_by_owner: dict[int, list[str]] = {}
        cur.execute(
            f"""
            SELECT COALESCE(ino.parentItemID, ino.itemID) AS ownerID, ino.note
            FROM itemNotes ino
            JOIN items ni ON ino.itemID = ni.itemID
            WHERE COALESCE(ino.parentItemID, ino.itemID) IN ({ph_all})
              AND ni.itemID NOT IN (SELECT itemID FROM deletedItems)
            """,
            candidate_ids,
        )
        for r in cur.fetchall():
            notes_by_owner.setdefault(r["ownerID"], []).append(strip_html(r["note"]))

        atts_by_owner: dict[int, list[tuple[str, str]]] = {}
        cur.execute(
            f"""
            SELECT COALESCE(att.parentItemID, att.itemID) AS ownerID, att_i.key AS attKey, COALESCE(att.path, '') AS path
            FROM itemAttachments att
            JOIN items att_i ON att.itemID = att_i.itemID
            WHERE COALESCE(att.parentItemID, att.itemID) IN ({ph_all})
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            """,
            candidate_ids,
        )
        for r in cur.fetchall():
            atts_by_owner.setdefault(r["ownerID"], []).append((r["attKey"], r["path"]))

        anns_by_owner: dict[int, list[str]] = {}
        cur.execute(
            f"""
            SELECT COALESCE(att.parentItemID, att.itemID) AS ownerID, ann.text, ann.comment
            FROM itemAnnotations ann
            JOIN items ann_i ON ann.itemID = ann_i.itemID
            JOIN itemAttachments att ON ann.parentItemID = att.itemID
            JOIN items att_i ON att.itemID = att_i.itemID
            WHERE COALESCE(att.parentItemID, att.itemID) IN ({ph_all})
              AND ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            """,
            candidate_ids,
        )
        for r in cur.fetchall():
            combined = " ".join(x for x in (r["text"], r["comment"]) if x)
            if combined:
                anns_by_owner.setdefault(r["ownerID"], []).append(combined)

        scored: list[tuple[float, dict[str, Any]]] = []
        for item in hydrated:
            iid = id_by_key[(item["libraryID"], item["key"])]
            title_l = (item.get("title") or "").lower()
            authors_l = " ".join(item.get("authors") or []).lower()
            tags_l = " ".join(item.get("tags") or []).lower()
            abstract_l = (item.get("abstract") or "").lower()
            fields_l = " ".join(str(v) for v in (item.get("allFields") or {}).values()).lower()
            notes_l = "\n".join(notes_by_owner.get(iid, [])).lower()
            anns_l = "\n".join(anns_by_owner.get(iid, [])).lower()
            att_names_l = " ".join(p for _, p in atts_by_owner.get(iid, [])).lower()

            ft_text_l = ""
            ft_raw = ""
            if search_fulltext:
                ft_chunks: list[str] = []
                for att_key, _ in atts_by_owner.get(iid, []):
                    ft_path = store.get_ft_cache_path(att_key)
                    if ft_path:
                        try:
                            ft_chunks.append(ft_path.read_text(encoding="utf-8", errors="replace"))
                        except Exception:
                            pass
                if ft_chunks:
                    ft_raw = "\n".join(ft_chunks)
                    ft_text_l = ft_raw.lower()

            corpus = "\n".join(
                [title_l, authors_l, tags_l, abstract_l, fields_l, notes_l, anns_l, att_names_l, ft_text_l, item["key"].lower()]
            )
            if not all(t in corpus for t in terms):
                continue

            score = 0.0
            matched_in: list[str] = []
            if phrase_low in title_l:
                score += 30.0
                matched_in.append("title")
            elif any(t in title_l for t in terms):
                score += sum(8.0 for t in terms if t in title_l)
                matched_in.append("title")

            if any(t in authors_l for t in terms):
                score += sum(6.0 for t in terms if t in authors_l)
                matched_in.append("authors")

            if any(t in tags_l for t in terms):
                score += sum(6.0 for t in terms if t in tags_l)
                matched_in.append("tags")

            if any(t in abstract_l for t in terms):
                score += sum(3.0 for t in terms if t in abstract_l)
                matched_in.append("abstract")

            if any(t in anns_l for t in terms):
                score += sum(2.5 for t in terms if t in anns_l)
                matched_in.append("annotations")

            if any(t in notes_l for t in terms):
                score += sum(2.5 for t in terms if t in notes_l)
                matched_in.append("notes")

            if any(t in att_names_l for t in terms) and "title" not in matched_in:
                score += 2.0
                matched_in.append("attachment_filename")

            ft_snippet: str | None = None
            if search_fulltext and ft_text_l and any(t in ft_text_l for t in terms):
                score += sum(1.5 for t in terms if t in ft_text_l)
                matched_in.append("fulltext")
                idx = ft_text_l.find(phrase_low)
                if idx < 0:
                    for t in terms:
                        idx = ft_text_l.find(t)
                        if idx >= 0:
                            break
                if idx >= 0:
                    start = max(0, idx - 100)
                    end = min(len(ft_raw), idx + 220)
                    ft_snippet = re.sub(r"\s+", " ", ft_raw[start:end]).strip()

            # Trim verbose fields for compact search output
            out_item = {k: v for k, v in item.items() if k not in ("allFields", "creatorsDetailed")}
            if out_item.get("abstract") and len(out_item["abstract"]) > 350:
                out_item["abstract"] = out_item["abstract"][:347] + "..."
            out_item["matchedIn"] = matched_in or ["metadata"]
            if ft_snippet:
                out_item["fulltextSnippet"] = ft_snippet
            scored.append((score, out_item))

        scored.sort(key=lambda pair: (pair[0], pair[1].get("dateModified") or ""), reverse=True)
        top_items = [it for _, it in scored[:limit]]
        return {
            "query": query,
            "searchFulltext": search_fulltext,
            "total": len(scored),
            "results": top_items,
        }
    finally:
        conn.close()


def tool_zotero_get_item(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    library_id = args.get("library_id")
    include_annotations = bool(args.get("include_annotations", True))

    conn = store.connect()
    try:
        row = find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
        iid = row["itemID"]
        hydrated = hydrate_items(conn, [iid], include_full_abstract=True)
        if not hydrated:
            raise ValueError(f"Could not load metadata for item '{item_key}'.")
        detail = hydrated[0]
        detail["citekey"] = get_or_make_citekey(detail)

        cur = conn.cursor()
        # Attachments (either self if attachment, or children)
        cur.execute(
            """
            SELECT att_i.itemID, att_i.key, ia.linkMode, ia.contentType, ia.path
            FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE (ia.parentItemID = ? OR ia.itemID = ?)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY CASE WHEN ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf' THEN 0 ELSE 1 END, att_i.itemID
            """,
            (iid, iid),
        )
        attachments: list[dict[str, Any]] = []
        att_ids: list[int] = []
        for r in cur.fetchall():
            att_ids.append(r["itemID"])
            resolved = store.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
            ft_cache = store.get_ft_cache_path(r["key"])
            raw_path = r["path"] or ""
            fallback_name = raw_path.replace("storage:", "").replace("attachments:", "").strip()
            filename = resolved.name if resolved else (fallback_name.split("/")[-1].split("\\")[-1] if fallback_name else None)
            attachments.append(
                {
                    "attachmentKey": r["key"],
                    "linkMode": LINK_MODE_MAP.get(r["linkMode"], str(r["linkMode"])),
                    "contentType": r["contentType"],
                    "filename": filename,
                    "rawPath": r["path"],
                    "localFilePath": str(resolved) if resolved else None,
                    "fileExists": resolved is not None and resolved.is_file(),
                    "fileSizeBytes": resolved.stat().st_size if (resolved and resolved.is_file()) else None,
                    "hasFulltextCache": ft_cache is not None,
                }
            )
        assign_attachment_labels(attachments)
        detail["attachments"] = attachments

        # Notes
        cur.execute(
            """
            SELECT ni.key, ino.title, ino.note, ni.dateModified
            FROM itemNotes ino
            JOIN items ni ON ino.itemID = ni.itemID
            WHERE (ino.parentItemID = ? OR ino.itemID = ?)
              AND ni.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY ni.dateModified DESC
            """,
            (iid, iid),
        )
        detail["notes"] = [
            {
                "noteKey": r["key"],
                "title": r["title"],
                "text": strip_html(r["note"]),
                "dateModified": r["dateModified"],
            }
            for r in cur.fetchall()
        ]

        # Annotations
        if include_annotations and att_ids:
            ph = ",".join("?" for _ in att_ids)
            has_pos = table_has_column(conn, "itemAnnotations", "position")
            pos_select = ", ann.position" if has_pos else ", NULL AS position"
            cur.execute(
                f"""
                SELECT ann_i.key AS annotationKey, att_i.key AS attachmentKey,
                       ann.type, ann.authorName, ann.text, ann.comment, ann.color, ann.pageLabel, ann.sortIndex{pos_select}
                FROM itemAnnotations ann
                JOIN items ann_i ON ann.itemID = ann_i.itemID
                JOIN items att_i ON ann.parentItemID = att_i.itemID
                WHERE ann.parentItemID IN ({ph})
                  AND ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)
                ORDER BY ann.sortIndex ASC, ann_i.itemID ASC
                """,
                att_ids,
            )
            detail["annotations"] = [
                {
                    "annotationKey": r["annotationKey"],
                    "attachmentKey": r["attachmentKey"],
                    "type": ANNOTATION_TYPE_MAP.get(r["type"], str(r["type"])),
                    "text": r["text"],
                    "comment": r["comment"],
                    "color": r["color"],
                    "pageLabel": r["pageLabel"],
                    "authorName": r["authorName"],
                    "position": parse_annotation_position(r["position"]),
                }
                for r in cur.fetchall()
            ]
        else:
            detail["annotations"] = []

        return detail
    finally:
        conn.close()


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_list_items": {
        "name": "zotero_list_items",
        "description": "Browse papers and top-level items in Zotero Desktop with optional filtering by library, collection (key, ID, or folder name), tag, or item type, with sorting and pagination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID (e.g., 1 for My Library).",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection key (e.g., 'NCM89UEM'), collection ID, or collection name/path (e.g., 'Robot Memory').",
                },
                "include_subcollections": {
                    "type": "boolean",
                    "description": "Include papers in nested subcollections when filtering by collection (default: true).",
                },
                "tag": {
                    "type": "string",
                    "description": "Optional exact tag filter (case-insensitive).",
                },
                "item_type": {
                    "type": "string",
                    "description": "Optional Zotero item type filter (e.g., 'journalArticle', 'preprint', 'conferencePaper', 'book', 'attachment').",
                },
                "sort_by": {
                    "type": "string",
                    "enum": ["dateModified", "dateAdded", "date", "title"],
                    "description": "Sort order (default: 'dateModified').",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of papers to return (1-100, default: 25).",
                },
                "offset": {
                    "type": "integer",
                    "description": "Pagination offset (default: 0).",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_list_items,
    },
    "zotero_search_items": {
        "name": "zotero_search_items",
        "description": "Search papers across Zotero Desktop by title, authors, abstract, venue, DOI, arXiv ID, tags, notes, PDF highlights/annotations, and optionally full-text PDF content.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search keywords or phrase (all space-separated terms must match across metadata, notes, annotations, or full text).",
                },
                "search_fulltext": {
                    "type": "boolean",
                    "description": "When true, also searches inside Zotero's indexed full-text cache (.zotero-ft-cache) of attached PDFs and returns matching snippets (default: false).",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection key, ID, or name filter.",
                },
                "tag": {
                    "type": "string",
                    "description": "Optional tag filter.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum results to return (1-100, default: 20).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_search_items,
    },
    "zotero_get_item": {
        "name": "zotero_get_item",
        "description": "Retrieve full metadata for a specific Zotero paper/item by item_key, including all bibliographic fields, ordered creators, collections, tags, notes, local PDF attachment file paths, and PDF highlights/annotations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "8-character Zotero item key (e.g., '3TKANQM4').",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID if disambiguating across libraries.",
                },
                "include_annotations": {
                    "type": "boolean",
                    "description": "Whether to include PDF highlights and annotations on child attachments (default: true).",
                },
            },
            "required": ["item_key"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_get_item,
    },
}
