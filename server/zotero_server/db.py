"""SQLite query helpers for Zotero libraries, collections, and item hydration."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any


def table_has_column(conn: sqlite3.Connection, table_name: str, column_name: str) -> bool:
    """Return True if the given SQLite table contains the named column."""
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table_name})")
    return any(row["name"] == column_name for row in cur.fetchall())


def parse_annotation_position(raw: str | None) -> dict[str, Any] | None:
    """Safely parse Zotero's itemAnnotations.position JSON payload."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    page_index = parsed.get("pageIndex")
    rects = parsed.get("rects")
    out: dict[str, Any] = {}
    if isinstance(page_index, int):
        out["pageIndex"] = page_index
    if isinstance(rects, list):
        clean_rects: list[list[float]] = []
        for r in rects:
            if isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r):
                clean_rects.append([float(v) for v in r])
        if clean_rects:
            out["rects"] = clean_rects
    return out or None


def assign_attachment_labels(attachments: list[dict[str, Any]]) -> None:
    """Assign short, stable labels ('main', 'supp', 'appendix', 'pdf2', ...) to PDF attachments."""
    used: set[str] = set()
    pdf_index = 0
    for att in attachments:
        is_pdf = att.get("contentType") == "application/pdf" or str(att.get("filename") or "").lower().endswith(".pdf")
        if not is_pdf:
            att.setdefault("label", "file")
            continue
        fname = str(att.get("filename") or "").lower()
        if pdf_index == 0 and not any(k in fname for k in ("supp", "appendix", "si_", "_si", "supplementary")):
            base = "main"
        elif any(k in fname for k in ("supp", "supplementary")):
            base = "supp"
        elif "appendix" in fname:
            base = "appendix"
        elif pdf_index == 0:
            base = "main"
        else:
            base = f"pdf{pdf_index + 1}"
        pdf_index += 1

        label = base
        counter = 2
        while label in used:
            label = f"{base}{counter}"
            counter += 1
        used.add(label)
        att["label"] = label


def get_library_names(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    cur = conn.cursor()
    libs: dict[int, dict[str, Any]] = {}
    cur.execute("SELECT libraryID, type, editable FROM libraries ORDER BY libraryID")
    for row in cur.fetchall():
        lib_id = row["libraryID"]
        ltype = row["type"]
        name = "My Library" if ltype == "user" else f"{ltype.capitalize()} Library {lib_id}"
        libs[lib_id] = {
            "libraryID": lib_id,
            "type": ltype,
            "name": name,
            "editable": bool(row["editable"]),
            "groupID": None,
            "description": None,
        }

    # Group names
    try:
        cur.execute("SELECT groupID, libraryID, name, description FROM groups")
        for row in cur.fetchall():
            lid = row["libraryID"]
            if lid in libs:
                libs[lid]["name"] = row["name"] or libs[lid]["name"]
                libs[lid]["groupID"] = row["groupID"]
                libs[lid]["description"] = row["description"] or None
    except sqlite3.OperationalError:
        pass

    # Feed names
    try:
        cur.execute("SELECT libraryID, name, url FROM feeds")
        for row in cur.fetchall():
            lid = row["libraryID"]
            if lid in libs:
                libs[lid]["name"] = row["name"] or libs[lid]["name"]
                libs[lid]["url"] = row["url"]
    except sqlite3.OperationalError:
        pass

    return libs


def get_collections_map(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    libs = get_library_names(conn)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT collectionID, collectionName, parentCollectionID, libraryID, key
        FROM collections
        WHERE collectionID NOT IN (SELECT collectionID FROM deletedCollections)
        """
    )
    raw: dict[int, dict[str, Any]] = {}
    for row in cur.fetchall():
        cid = row["collectionID"]
        lid = row["libraryID"]
        raw[cid] = {
            "collectionID": cid,
            "key": row["key"],
            "name": row["collectionName"],
            "parentCollectionID": row["parentCollectionID"],
            "libraryID": lid,
            "libraryName": libs.get(lid, {}).get("name", f"Library {lid}"),
        }

    # Compute full hierarchical paths and parent keys
    for cid, entry in raw.items():
        parts = [entry["name"]]
        parent_id = entry["parentCollectionID"]
        entry["parentKey"] = raw[parent_id]["key"] if parent_id in raw else None
        seen = {cid}
        while parent_id and parent_id in raw and parent_id not in seen:
            seen.add(parent_id)
            parts.append(raw[parent_id]["name"])
            parent_id = raw[parent_id]["parentCollectionID"]
        parts.reverse()
        entry["path"] = " / ".join(parts)

    return raw


def resolve_collection_ids(
    collections_map: dict[int, dict[str, Any]],
    collection_filter: str | int,
    library_id: int | None = None,
    include_subcollections: bool = True,
) -> list[int]:
    target_str = str(collection_filter).strip()
    matched: list[int] = []

    # 1. Exact ID or exact key match
    for cid, c in collections_map.items():
        if library_id is not None and c["libraryID"] != library_id:
            continue
        if str(cid) == target_str or c["key"].upper() == target_str.upper():
            matched.append(cid)

    # 2. Exact case-insensitive name or path match
    if not matched:
        t_low = target_str.lower()
        for cid, c in collections_map.items():
            if library_id is not None and c["libraryID"] != library_id:
                continue
            if c["name"].lower() == t_low or c["path"].lower() == t_low:
                matched.append(cid)

    # 3. Substring match on name/path
    if not matched:
        t_low = target_str.lower()
        for cid, c in collections_map.items():
            if library_id is not None and c["libraryID"] != library_id:
                continue
            if t_low in c["name"].lower() or t_low in c["path"].lower():
                matched.append(cid)

    if not matched or not include_subcollections:
        return matched

    # Expand descendants
    expanded = set(matched)
    changed = True
    while changed:
        changed = False
        for cid, c in collections_map.items():
            if c["parentCollectionID"] in expanded and cid not in expanded:
                expanded.add(cid)
                changed = True
    return sorted(expanded)


def extract_year(date_val: str | None) -> str | None:
    if not date_val:
        return None
    m = re.search(r"\b(18|19|20)\d{2}\b", date_val)
    return m.group(0) if m else None


def top_level_where_sql() -> str:
    """SQL WHERE predicate selecting active top-level papers & standalone attachments/notes."""
    return """
        i.itemID NOT IN (SELECT itemID FROM deletedItems)
        AND it.typeName != 'annotation'
        AND (ia.itemID IS NULL OR ia.parentItemID IS NULL)
        AND (ino.itemID IS NULL OR ino.parentItemID IS NULL)
    """


def find_item_row(conn: sqlite3.Connection, item_key: str, library_id: int | None = None) -> sqlite3.Row:
    key_clean = item_key.strip().upper()
    cur = conn.cursor()
    sql = """
        SELECT i.itemID, i.libraryID, i.key, it.typeName
        FROM items i
        JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
        WHERE UPPER(i.key) = ?
          AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
    """
    params: list[Any] = [key_clean]
    if library_id is not None:
        sql += " AND i.libraryID = ?"
        params.append(int(library_id))
    cur.execute(sql, params)
    rows = cur.fetchall()
    if not rows:
        raise ValueError(f"Item with key '{item_key}' was not found (or is in Trash).")
    return rows[0]


def hydrate_items(
    conn: sqlite3.Connection,
    item_ids: list[int],
    include_full_abstract: bool = False,
) -> list[dict[str, Any]]:
    if not item_ids:
        return []

    libs = get_library_names(conn)
    col_map = get_collections_map(conn)
    cur = conn.cursor()
    placeholders = ",".join("?" for _ in item_ids)

    # Base rows
    cur.execute(
        f"""
        SELECT i.itemID, i.libraryID, i.key, i.dateAdded, i.dateModified, it.typeName,
               ia.linkMode, ia.contentType, ia.path AS attPath
        FROM items i
        JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
        LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
        WHERE i.itemID IN ({placeholders})
        """,
        item_ids,
    )
    base_by_id: dict[int, dict[str, Any]] = {}
    for r in cur.fetchall():
        iid = r["itemID"]
        lid = r["libraryID"]
        base_by_id[iid] = {
            "itemID": iid,
            "key": r["key"],
            "libraryID": lid,
            "libraryName": libs.get(lid, {}).get("name", f"Library {lid}"),
            "itemType": r["typeName"],
            "dateAdded": r["dateAdded"],
            "dateModified": r["dateModified"],
            "_att": (
                {
                    "linkMode": r["linkMode"],
                    "contentType": r["contentType"],
                    "path": r["attPath"],
                }
                if r["typeName"] == "attachment"
                else None
            ),
            "fields": {},
            "creators": [],
            "tags": [],
            "collections": [],
            "attachmentCount": 0,
            "hasPdf": False,
            "noteCount": 0,
            "annotationCount": 0,
        }

    # Fields
    cur.execute(
        f"""
        SELECT id.itemID, f.fieldName, idv.value
        FROM itemData id
        JOIN fields f ON id.fieldID = f.fieldID
        JOIN itemDataValues idv ON id.valueID = idv.valueID
        WHERE id.itemID IN ({placeholders})
        """,
        item_ids,
    )
    for r in cur.fetchall():
        base_by_id[r["itemID"]]["fields"][r["fieldName"]] = r["value"]

    # Creators
    cur.execute(
        f"""
        SELECT ic.itemID, c.firstName, c.lastName, c.fieldMode, ct.creatorType
        FROM itemCreators ic
        JOIN creators c ON ic.creatorID = c.creatorID
        JOIN creatorTypes ct ON ic.creatorTypeID = ct.creatorTypeID
        WHERE ic.itemID IN ({placeholders})
        ORDER BY ic.itemID, ic.orderIndex
        """,
        item_ids,
    )
    for r in cur.fetchall():
        first = (r["firstName"] or "").strip()
        last = (r["lastName"] or "").strip()
        full = last if (r["fieldMode"] == 1 or not first) else f"{first} {last}".strip()
        base_by_id[r["itemID"]]["creators"].append(
            {
                "name": full,
                "firstName": first,
                "lastName": last,
                "creatorType": r["creatorType"],
            }
        )

    # Tags
    cur.execute(
        f"""
        SELECT it.itemID, t.name
        FROM itemTags it
        JOIN tags t ON it.tagID = t.tagID
        WHERE it.itemID IN ({placeholders})
        ORDER BY t.name
        """,
        item_ids,
    )
    for r in cur.fetchall():
        base_by_id[r["itemID"]]["tags"].append(r["name"])

    # Collections
    cur.execute(
        f"""
        SELECT ci.itemID, ci.collectionID
        FROM collectionItems ci
        WHERE ci.itemID IN ({placeholders})
        """,
        item_ids,
    )
    for r in cur.fetchall():
        cid = r["collectionID"]
        if cid in col_map:
            base_by_id[r["itemID"]]["collections"].append(
                {
                    "key": col_map[cid]["key"],
                    "name": col_map[cid]["name"],
                    "path": col_map[cid]["path"],
                }
            )

    # Child attachments + annotations counts
    cur.execute(
        f"""
        SELECT ia.parentItemID AS parentID,
               COUNT(*) AS attCount,
               SUM(CASE WHEN ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf' THEN 1 ELSE 0 END) AS pdfCount
        FROM itemAttachments ia
        JOIN items att_i ON ia.itemID = att_i.itemID
        WHERE ia.parentItemID IN ({placeholders})
          AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
        GROUP BY ia.parentItemID
        """,
        item_ids,
    )
    for r in cur.fetchall():
        pid = r["parentID"]
        if pid in base_by_id:
            base_by_id[pid]["attachmentCount"] = r["attCount"]
            base_by_id[pid]["hasPdf"] = bool(r["pdfCount"] and r["pdfCount"] > 0)

    # Child annotations via child attachments OR direct standalone attachment
    cur.execute(
        f"""
        SELECT COALESCE(att.parentItemID, att.itemID) AS ownerID, COUNT(*) AS annCount
        FROM itemAnnotations ann
        JOIN items ann_i ON ann.itemID = ann_i.itemID
        JOIN itemAttachments att ON ann.parentItemID = att.itemID
        JOIN items att_i ON att.itemID = att_i.itemID
        WHERE COALESCE(att.parentItemID, att.itemID) IN ({placeholders})
          AND ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)
          AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
        GROUP BY ownerID
        """,
        item_ids,
    )
    for r in cur.fetchall():
        oid = r["ownerID"]
        if oid in base_by_id:
            base_by_id[oid]["annotationCount"] = r["annCount"]

    # Child notes count
    cur.execute(
        f"""
        SELECT ino.parentItemID AS parentID, COUNT(*) AS noteCount
        FROM itemNotes ino
        JOIN items ni ON ino.itemID = ni.itemID
        WHERE ino.parentItemID IN ({placeholders})
          AND ni.itemID NOT IN (SELECT itemID FROM deletedItems)
        GROUP BY ino.parentItemID
        """,
        item_ids,
    )
    for r in cur.fetchall():
        pid = r["parentID"]
        if pid in base_by_id:
            base_by_id[pid]["noteCount"] = r["noteCount"]

    results: list[dict[str, Any]] = []
    for iid in item_ids:
        entry = base_by_id.get(iid)
        if not entry:
            continue
        f = entry["fields"]
        title = f.get("title")
        if not title and entry["_att"]:
            raw_p = entry["_att"].get("path") or ""
            title = raw_p.replace("storage:", "").replace("attachments:", "") or f"[Attachment {entry['key']}]"
        if entry["itemType"] == "attachment":
            att_info = entry["_att"] or {}
            is_pdf = att_info.get("contentType") == "application/pdf" or (att_info.get("path") or "").lower().endswith(".pdf")
            entry["hasPdf"] = is_pdf
            entry["attachmentCount"] = 1

        authors = [c["name"] for c in entry["creators"] if c["creatorType"] == "author"] or [
            c["name"] for c in entry["creators"]
        ]
        abstract_raw = f.get("abstractNote") or ""
        abstract_out = (
            abstract_raw
            if include_full_abstract or len(abstract_raw) <= 350
            else abstract_raw[:347] + "..."
        )

        # Check arXiv ID from archiveID, extra, or URL
        arxiv_id = f.get("archiveID")
        if not arxiv_id and f.get("extra"):
            m = re.search(r"arXiv:\s*([^\s\n]+)", f["extra"], re.IGNORECASE)
            if m:
                arxiv_id = f"arXiv:{m.group(1)}"

        formatted: dict[str, Any] = {
            "key": entry["key"],
            "libraryID": entry["libraryID"],
            "libraryName": entry["libraryName"],
            "itemType": entry["itemType"],
            "title": title or "(Untitled)",
            "authors": authors,
            "year": extract_year(f.get("date")),
            "date": f.get("date"),
            "publication": f.get("publicationTitle") or f.get("proceedingsTitle") or f.get("bookTitle") or f.get("repository"),
            "DOI": f.get("DOI"),
            "arxivID": arxiv_id,
            "url": f.get("url"),
            "abstract": abstract_out or None,
            "tags": entry["tags"],
            "collections": entry["collections"],
            "hasPdf": entry["hasPdf"],
            "attachmentCount": entry["attachmentCount"],
            "annotationCount": entry["annotationCount"],
            "noteCount": entry["noteCount"],
            "dateAdded": entry["dateAdded"],
            "dateModified": entry["dateModified"],
        }
        if include_full_abstract:
            formatted["allFields"] = f
            formatted["creatorsDetailed"] = entry["creators"]
        results.append(formatted)

    return results
