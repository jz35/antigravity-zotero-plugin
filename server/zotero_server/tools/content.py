"""Paper full-text reading, PDF annotations, and BibTeX export MCP tool implementations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..bibtex import make_bibtex_entry
from ..constants import ANNOTATION_TYPE_MAP
from ..db import (
    find_item_row,
    get_collections_map,
    hydrate_items,
    resolve_collection_ids,
    top_level_where_sql,
)
from ..store import ZoteroStore
from ..text import extract_pdf_pages, strip_html


def tool_zotero_read_paper_fulltext(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    attachment_key = str(args.get("attachment_key", "")).strip().upper() or None
    library_id = args.get("library_id")
    start_page = max(1, int(args.get("start_page", 1)))
    end_page = max(start_page, int(args.get("end_page", start_page + 9)))
    max_chars = max(1000, min(int(args.get("max_chars", 30000)), 100000))
    search_term = str(args.get("search_term", "")).strip() or None

    conn = store.connect()
    try:
        row = find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
        iid = row["itemID"]
        cur = conn.cursor()

        # Get paper title
        cur.execute(
            """
            SELECT idv.value FROM itemData id
            JOIN fields f ON id.fieldID = f.fieldID
            JOIN itemDataValues idv ON id.valueID = idv.valueID
            WHERE id.itemID = ? AND f.fieldName = 'title'
            """,
            (iid,),
        )
        t_row = cur.fetchone()
        paper_title = t_row[0] if t_row else item_key

        cur.execute(
            """
            SELECT att_i.key, ia.linkMode, ia.contentType, ia.path
            FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE (ia.parentItemID = ? OR ia.itemID = ?)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY
                CASE
                    WHEN ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf' THEN 0
                    WHEN ia.contentType LIKE 'text/%' THEN 1
                    ELSE 2
                END,
                att_i.itemID ASC
            """,
            (iid, iid),
        )
        att_rows = cur.fetchall()
    finally:
        conn.close()

    if not att_rows:
        raise ValueError(
            f"Item '{item_key}' ({paper_title}) has no attached PDF or document files in Zotero."
        )

    # Pick first attachment that exists on disk or has .zotero-ft-cache
    chosen_key: str | None = None
    chosen_file: Path | None = None
    chosen_mime: str | None = None
    chosen_ft: Path | None = None

    for r in att_rows:
        if attachment_key and str(r["key"]).upper() != attachment_key:
            continue
        f_path = store.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
        ft_path = store.get_ft_cache_path(r["key"])
        if (f_path and f_path.is_file()) or ft_path:
            chosen_key = r["key"]
            chosen_file = f_path
            chosen_mime = r["contentType"]
            chosen_ft = ft_path
            break

    if chosen_key is None:
        raise FileNotFoundError(
            f"Attachment metadata exists for '{item_key}', but local files are missing from Zotero storage "
            "(they may not be synced/downloaded locally yet)."
        )

    # Case 1: PDF file available -> extract paginated page text
    is_pdf = chosen_file is not None and (
        chosen_mime == "application/pdf" or chosen_file.suffix.lower() == ".pdf"
    )
    if is_pdf and chosen_file is not None:
        try:
            pages, engine = extract_pdf_pages(chosen_file)
            total_pages = len(pages)

            if search_term:
                term_low = search_term.lower()
                matches: list[dict[str, Any]] = []
                total_len = 0
                for idx, p_text in enumerate(pages, start=1):
                    if term_low in p_text.lower():
                        excerpt = p_text.strip()
                        if total_len + len(excerpt) > max_chars:
                            remaining = max(0, max_chars - total_len)
                            excerpt = excerpt[:remaining] + "\n...[truncated by max_chars]..."
                        matches.append({"page": idx, "text": excerpt})
                        total_len += len(excerpt)
                        if total_len >= max_chars:
                            break
                return {
                    "itemKey": item_key,
                    "attachmentKey": chosen_key,
                    "title": paper_title,
                    "localFilePath": str(chosen_file),
                    "extractor": engine,
                    "totalPages": total_pages,
                    "searchTerm": search_term,
                    "matchingPageCount": len(matches),
                    "matchingPages": matches,
                }

            actual_end = min(end_page, total_pages)
            if start_page > total_pages and total_pages > 0:
                raise ValueError(f"Requested start_page={start_page}, but PDF has only {total_pages} pages.")

            chunks: list[str] = []
            char_count = 0
            truncated = False
            last_included_page = start_page - 1
            for pno in range(start_page, actual_end + 1):
                header = f"--- Page {pno} of {total_pages} ---\n"
                body = pages[pno - 1].strip()
                block = header + body + "\n\n"
                if char_count + len(block) > max_chars:
                    avail = max(0, max_chars - char_count)
                    if avail > len(header) + 80:
                        chunks.append(block[:avail] + "\n...[truncated by max_chars]...")
                        last_included_page = pno
                    truncated = True
                    break
                chunks.append(block)
                char_count += len(block)
                last_included_page = pno

            return {
                "itemKey": item_key,
                "attachmentKey": chosen_key,
                "title": paper_title,
                "localFilePath": str(chosen_file),
                "extractor": engine,
                "totalPages": total_pages,
                "startPage": start_page,
                "endPageReturned": last_included_page,
                "hasMorePages": last_included_page < total_pages,
                "truncatedByMaxChars": truncated,
                "text": "".join(chunks).strip(),
            }
        except ValueError:
            raise
        except Exception:
            # Fall through to .zotero-ft-cache if PDF parser failed
            pass

    # Case 2: HTML / TXT / Markdown file
    if chosen_file is not None and chosen_file.suffix.lower() in (".html", ".htm", ".txt", ".md"):
        raw = chosen_file.read_text(encoding="utf-8", errors="replace")
        text = strip_html(raw) if chosen_file.suffix.lower() in (".html", ".htm") else raw
        truncated = len(text) > max_chars
        return {
            "itemKey": item_key,
            "attachmentKey": chosen_key,
            "title": paper_title,
            "localFilePath": str(chosen_file),
            "extractor": "text_or_html",
            "truncatedByMaxChars": truncated,
            "text": text[:max_chars],
        }

    # Case 3: Zotero's .zotero-ft-cache fallback
    if chosen_ft is not None:
        raw = chosen_ft.read_text(encoding="utf-8", errors="replace")
        truncated = len(raw) > max_chars
        return {
            "itemKey": item_key,
            "attachmentKey": chosen_key,
            "title": paper_title,
            "localFilePath": str(chosen_file) if chosen_file else None,
            "extractor": "zotero_ft_cache",
            "truncatedByMaxChars": truncated,
            "text": raw[:max_chars],
        }

    raise RuntimeError(f"Unable to extract text from attachment '{chosen_key}' ({chosen_file}).")


def tool_zotero_get_annotations(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = args.get("item_key")
    library_id = args.get("library_id")
    collection = args.get("collection")
    query = str(args.get("query", "")).strip().lower()
    color = str(args.get("color", "")).strip().lower()
    limit = max(1, min(int(args.get("limit", 50)), 200))

    conn = store.connect()
    try:
        where_clauses = [
            "ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)",
            "att_i.itemID NOT IN (SELECT itemID FROM deletedItems)",
            "(att.parentItemID IS NULL OR att.parentItemID NOT IN (SELECT itemID FROM deletedItems))",
        ]
        params: list[Any] = []

        if item_key and str(item_key).strip():
            row = find_item_row(conn, str(item_key), int(library_id) if library_id is not None else None)
            iid = row["itemID"]
            where_clauses.append("(att.parentItemID = ? OR att.itemID = ?)")
            params.extend([iid, iid])
        else:
            if library_id is not None:
                where_clauses.append("ann_i.libraryID = ?")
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
                    return {"annotations": [], "total": 0}
                ph = ",".join("?" for _ in cids)
                where_clauses.append(
                    f"COALESCE(att.parentItemID, att.itemID) IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({ph}))"
                )
                params.extend(cids)

        if color:
            where_clauses.append("LOWER(COALESCE(ann.color, '')) = ?")
            params.append(color)

        where_sql = " AND ".join(where_clauses)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT ann_i.key AS annotationKey,
                   COALESCE(p_i.key, att_i.key) AS paperKey,
                   COALESCE(
                       (SELECT idv.value FROM itemData id JOIN fields f ON id.fieldID=f.fieldID JOIN itemDataValues idv ON id.valueID=idv.valueID WHERE id.itemID=COALESCE(att.parentItemID, att.itemID) AND f.fieldName='title'),
                       att.path
                   ) AS paperTitle,
                   ann.type, ann.text, ann.comment, ann.color, ann.pageLabel, ann_i.dateModified
            FROM itemAnnotations ann
            JOIN items ann_i ON ann.itemID = ann_i.itemID
            JOIN itemAttachments att ON ann.parentItemID = att.itemID
            JOIN items att_i ON att.itemID = att_i.itemID
            LEFT JOIN items p_i ON att.parentItemID = p_i.itemID
            WHERE {where_sql}
            ORDER BY COALESCE(att.parentItemID, att.itemID), ann.sortIndex ASC, ann_i.itemID ASC
            """,
            params,
        )
        all_rows = cur.fetchall()
        filtered = []
        for r in all_rows:
            if query:
                hay = " ".join(str(x or "") for x in (r["text"], r["comment"], r["paperTitle"])).lower()
                if query not in hay:
                    continue
            filtered.append(
                {
                    "annotationKey": r["annotationKey"],
                    "paperKey": r["paperKey"],
                    "paperTitle": (r["paperTitle"] or "").replace("storage:", ""),
                    "type": ANNOTATION_TYPE_MAP.get(r["type"], str(r["type"])),
                    "text": r["text"],
                    "comment": r["comment"],
                    "color": r["color"],
                    "pageLabel": r["pageLabel"],
                    "dateModified": r["dateModified"],
                }
            )

        return {
            "total": len(filtered),
            "annotations": filtered[:limit],
            "hasMore": len(filtered) > limit,
        }
    finally:
        conn.close()


def tool_zotero_export_bibtex(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_keys = args.get("item_keys") or []
    collection = args.get("collection")
    library_id = args.get("library_id")

    if not item_keys and not collection:
        raise ValueError("Provide either 'item_keys' (array of item keys) or 'collection'.")

    conn = store.connect()
    try:
        target_ids: list[int] = []
        if item_keys:
            for k in item_keys:
                row = find_item_row(conn, str(k), int(library_id) if library_id is not None else None)
                target_ids.append(row["itemID"])
        elif collection:
            col_map = get_collections_map(conn)
            cids = resolve_collection_ids(
                col_map,
                collection,
                library_id=int(library_id) if library_id is not None else None,
                include_subcollections=True,
            )
            if cids:
                ph = ",".join("?" for _ in cids)
                cur = conn.cursor()
                cur.execute(
                    f"""
                    SELECT DISTINCT i.itemID FROM items i
                    JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
                    LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
                    LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
                    WHERE {top_level_where_sql()}
                      AND i.itemID IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({ph}))
                    """,
                    cids,
                )
                target_ids = [r["itemID"] for r in cur.fetchall()]

        hydrated = hydrate_items(conn, target_ids, include_full_abstract=True)
        used_keys: set[str] = set()
        entries = [make_bibtex_entry(it, used_keys) for it in hydrated]
        return {
            "count": len(entries),
            "bibtex": "\n\n".join(entries),
        }
    finally:
        conn.close()


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_read_paper_fulltext": {
        "name": "zotero_read_paper_fulltext",
        "description": "Read the extracted full text of a Zotero paper's attached PDF (or HTML/text snapshot) by page range or search term across pages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "8-character Zotero paper item key (or attachment item key).",
                },
                "attachment_key": {
                    "type": "string",
                    "description": "Optional 8-character attachment key when a paper has multiple PDFs (e.g., main paper vs supplementary).",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID.",
                },
                "start_page": {
                    "type": "integer",
                    "description": "1-based starting PDF page number (default: 1).",
                },
                "end_page": {
                    "type": "integer",
                    "description": "1-based inclusive ending PDF page number (default: start_page + 9).",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "Maximum characters to return in one call (1000-100000, default: 30000).",
                },
                "search_term": {
                    "type": "string",
                    "description": "Optional substring to search across ALL pages of the PDF, returning only matching pages with page numbers.",
                },
            },
            "required": ["item_key"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_read_paper_fulltext,
    },
    "zotero_get_annotations": {
        "name": "zotero_get_annotations",
        "description": "Read or search PDF highlights, sticky notes, underlines, and user comments on papers in Zotero Desktop.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "Optional Zotero paper key or attachment key to fetch annotations for one paper.",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection key, ID, or name to read all annotations inside a folder.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional text filter matching highlight text, user comment, or paper title.",
                },
                "color": {
                    "type": "string",
                    "description": "Optional hex color filter (e.g., '#ffd400' yellow, '#ff6666' red, '#2ea8e5' blue).",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum annotations to return (1-200, default: 50).",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_get_annotations,
    },
    "zotero_export_bibtex": {
        "name": "zotero_export_bibtex",
        "description": "Export formatted BibTeX citation entries for specific Zotero item keys or an entire Zotero collection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of Zotero item keys to export.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection key, ID, or name to export all papers in that collection.",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_export_bibtex,
    },
}
