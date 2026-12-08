#!/usr/bin/env python3
"""
Zotero Desktop MCP Server (stdio JSON-RPC 2.0)

Connects to a local Zotero Desktop installation (Windows, macOS, Linux) by:
1. Auto-discovering Zotero's active profile (`profiles.ini` -> `prefs.js`) and data directory
   (or reading `ZOTERO_DATA_DIR`).
2. Reading Zotero's SQLite database (`zotero.sqlite` + `zotero.sqlite-wal`) via a lock-safe,
   mtime-cached read-only snapshot so queries work whether Zotero Desktop is currently open
   (holding an exclusive lock) or closed, without ever locking or modifying user data.
3. Reading stored & linked PDFs, HTML snapshots, `.zotero-ft-cache` full-text indexes,
   notes, collections, group libraries, tags, and PDF highlights/annotations.
"""

from __future__ import annotations

import atexit
import configparser
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SERVER_NAME = "zotero-desktop"
SERVER_VERSION = "1.0.0"

ANNOTATION_TYPE_MAP = {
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

LINK_MODE_MAP = {
    0: "imported_file",
    1: "imported_url",
    2: "linked_file",
    3: "linked_url",
}


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "blockquote"):
            self._parts.append("\n")
        if tag == "li":
            self._parts.append("- ")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        raw = html.unescape("".join(self._parts))
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        cleaned: list[str] = []
        blank_count = 0
        for line in lines:
            if not line:
                blank_count += 1
                if blank_count <= 1 and cleaned:
                    cleaned.append("")
            else:
                blank_count = 0
                cleaned.append(line)
        return "\n".join(cleaned).strip()


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(value)
        parser.close()
        return parser.get_text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", value).strip()


def discover_zotero_config() -> dict[str, Any]:
    """Auto-discover Zotero profile settings and data directory."""
    info: dict[str, Any] = {
        "dataDir": None,
        "profileDir": None,
        "baseAttachmentPath": None,
        "localApiEnabledPref": None,
        "httpPort": 23119,
        "appVersion": None,
        "source": None,
    }

    env_dir = os.environ.get("ZOTERO_DATA_DIR", "").strip()
    if env_dir and Path(env_dir).expanduser().exists():
        info["dataDir"] = str(Path(env_dir).expanduser().resolve())
        info["source"] = "ZOTERO_DATA_DIR"

    # Candidate Zotero profile root directories across OSes
    candidates: list[Path] = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "Zotero" / "Zotero")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library" / "Application Support" / "Zotero")
    else:
        candidates.append(Path.home() / ".zotero" / "zotero")

    profile_dir: Path | None = None
    for root in candidates:
        profiles_ini = root / "profiles.ini"
        if profiles_ini.is_file():
            cp = configparser.RawConfigParser()
            try:
                cp.read(profiles_ini, encoding="utf-8")
                chosen_path: Path | None = None
                for section in cp.sections():
                    if not section.lower().startswith("profile"):
                        continue
                    rel = cp.get(section, "IsRelative", fallback="1").strip() == "1"
                    raw_path = cp.get(section, "Path", fallback="").strip()
                    if not raw_path:
                        continue
                    p = (root / raw_path) if rel else Path(raw_path)
                    if p.is_dir():
                        if cp.get(section, "Default", fallback="0").strip() == "1" or chosen_path is None:
                            chosen_path = p
                profile_dir = chosen_path
            except Exception:
                pass
        if profile_dir is None and (root / "Profiles").is_dir():
            subdirs = [d for d in (root / "Profiles").iterdir() if d.is_dir()]
            if subdirs:
                profile_dir = max(subdirs, key=lambda d: d.stat().st_mtime)
        if profile_dir is not None:
            break

    if profile_dir is not None:
        info["profileDir"] = str(profile_dir)
        prefs_js = profile_dir / "prefs.js"
        if prefs_js.is_file():
            try:
                prefs_text = prefs_js.read_text(encoding="utf-8", errors="replace")
                prefs: dict[str, Any] = {}
                for m in re.finditer(r'user_pref\(\s*"([^"]+)"\s*,\s*(.+?)\s*\)\s*;', prefs_text):
                    key, raw_val = m.group(1), m.group(2)
                    try:
                        prefs[key] = json.loads(raw_val)
                    except Exception:
                        prefs[key] = raw_val.strip('"')

                if info["dataDir"] is None:
                    use_custom = prefs.get("extensions.zotero.useDataDir", False)
                    custom_dir = prefs.get("extensions.zotero.dataDir")
                    if use_custom and isinstance(custom_dir, str) and custom_dir.strip():
                        p = Path(custom_dir)
                        if p.is_dir():
                            info["dataDir"] = str(p)
                            info["source"] = "prefs.js (extensions.zotero.dataDir)"

                base_att = prefs.get("extensions.zotero.baseAttachmentPath")
                if isinstance(base_att, str) and base_att.strip():
                    info["baseAttachmentPath"] = base_att.strip()

                if "extensions.zotero.httpServer.localAPI.enabled" in prefs:
                    info["localApiEnabledPref"] = bool(prefs["extensions.zotero.httpServer.localAPI.enabled"])

                port_val = prefs.get("extensions.zotero.httpServer.port")
                if isinstance(port_val, int) and 1 <= port_val <= 65535:
                    info["httpPort"] = port_val

                ver = prefs.get("extensions.lastAppVersion")
                if isinstance(ver, str):
                    info["appVersion"] = ver
            except Exception:
                pass

    if info["dataDir"] is None:
        default_home = Path.home() / "Zotero"
        if default_home.is_dir():
            info["dataDir"] = str(default_home)
            info["source"] = "default (~/Zotero)"

    return info


class ZoteroStore:
    """Manages lock-safe read-only snapshots of Zotero's SQLite database and file resolution."""

    def __init__(self) -> None:
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="zotero_mcp_"))
        atexit.register(self._cleanup)
        self._cached_sig: tuple[Any, ...] | None = None
        self._snapshot_db: Path = self._tmp_dir / "zotero.sqlite"
        self._config: dict[str, Any] = discover_zotero_config()

    def _cleanup(self) -> None:
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def refresh_config(self) -> dict[str, Any]:
        self._config = discover_zotero_config()
        return self._config

    @property
    def data_dir(self) -> Path:
        cfg = self._config
        if not cfg.get("dataDir"):
            cfg = self.refresh_config()
        data_dir = cfg.get("dataDir")
        if not data_dir:
            raise FileNotFoundError(
                "Could not locate Zotero data directory. Ensure Zotero Desktop is installed "
                "or set the ZOTERO_DATA_DIR environment variable to the folder containing zotero.sqlite."
            )
        p = Path(data_dir)
        if not (p / "zotero.sqlite").is_file():
            raise FileNotFoundError(f"zotero.sqlite not found in Zotero data directory: {p}")
        return p

    def _ensure_snapshot(self) -> Path:
        data_dir = self.data_dir
        src_db = data_dir / "zotero.sqlite"
        src_wal = data_dir / "zotero.sqlite-wal"

        db_stat = src_db.stat()
        wal_sig = (src_wal.stat().st_mtime_ns, src_wal.stat().st_size) if src_wal.is_file() else (0, 0)
        sig = (str(src_db), db_stat.st_mtime_ns, db_stat.st_size, wal_sig[0], wal_sig[1])

        if self._cached_sig != sig or not self._snapshot_db.is_file():
            dst_wal = self._tmp_dir / "zotero.sqlite-wal"
            dst_shm = self._tmp_dir / "zotero.sqlite-shm"
            for f in (dst_wal, dst_shm):
                if f.exists():
                    try:
                        f.unlink()
                    except OSError:
                        pass
            shutil.copy2(src_db, self._snapshot_db)
            if src_wal.is_file() and wal_sig[1] > 0:
                shutil.copy2(src_wal, dst_wal)
            self._cached_sig = sig

        return self._snapshot_db

    def connect(self) -> sqlite3.Connection:
        snap = self._ensure_snapshot()
        conn = sqlite3.connect(str(snap))
        conn.row_factory = sqlite3.Row
        return conn

    def resolve_attachment_path(self, att_key: str, link_mode: int | None, raw_path: str | None) -> Path | None:
        data_dir = self.data_dir
        storage_folder = data_dir / "storage" / att_key

        if raw_path:
            if raw_path.startswith("storage:"):
                rel_name = raw_path[len("storage:") :]
                candidate = storage_folder / rel_name
                if candidate.is_file():
                    return candidate
            elif raw_path.startswith("attachments:"):
                rel_name = raw_path[len("attachments:") :].lstrip("/\\")
                base = self._config.get("baseAttachmentPath")
                if base:
                    candidate = Path(base) / rel_name
                    if candidate.is_file():
                        return candidate
            else:
                p = Path(raw_path)
                if p.is_file():
                    return p

        # Fallback: scan storage/<key>/ for non-hidden document files
        if storage_folder.is_dir():
            files = [f for f in storage_folder.iterdir() if f.is_file() and not f.name.startswith(".")]
            pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
            if pdfs:
                return pdfs[0]
            if files:
                return files[0]
        return None

    def get_ft_cache_path(self, att_key: str) -> Path | None:
        ft = self.data_dir / "storage" / att_key / ".zotero-ft-cache"
        return ft if ft.is_file() else None


STORE = ZoteroStore()


# ---------------------------------------------------------------------------
# Database Query Helpers
# ---------------------------------------------------------------------------

def _get_library_names(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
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


def _get_collections_map(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    libs = _get_library_names(conn)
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


def _resolve_collection_ids(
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


def _extract_year(date_val: str | None) -> str | None:
    if not date_val:
        return None
    m = re.search(r"\b(18|19|20)\d{2}\b", date_val)
    return m.group(0) if m else None


def _hydrate_items(
    conn: sqlite3.Connection,
    item_ids: list[int],
    include_full_abstract: bool = False,
) -> list[dict[str, Any]]:
    if not item_ids:
        return []

    libs = _get_library_names(conn)
    col_map = _get_collections_map(conn)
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
            "year": _extract_year(f.get("date")),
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


def _top_level_where_sql() -> str:
    """SQL WHERE predicate selecting active top-level papers & standalone attachments/notes."""
    return """
        i.itemID NOT IN (SELECT itemID FROM deletedItems)
        AND it.typeName != 'annotation'
        AND (ia.itemID IS NULL OR ia.parentItemID IS NULL)
        AND (ino.itemID IS NULL OR ino.parentItemID IS NULL)
    """


# ---------------------------------------------------------------------------
# PDF / Document Full-Text Extraction
# ---------------------------------------------------------------------------

def _extract_pdf_pages(pdf_path: Path) -> tuple[list[str], str]:
    """Extract per-page text from a PDF using PyMuPDF (fitz), pypdf, or pdftotext."""
    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = [doc[p].get_text("text") for p in range(len(doc))]
        doc.close()
        return pages, "pymupdf"
    except Exception:
        pass

    # 2. Try pypdf
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return pages, "pypdf"
    except Exception:
        pass

    # 3. Try poppler pdftotext (copy to ASCII temp path if filename has non-ASCII chars on Windows)
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        tmp_pdf: Path | None = None
        try:
            target_pdf = pdf_path
            if sys.platform == "win32" and not str(pdf_path).isascii():
                fd, tmp_name = tempfile.mkstemp(suffix=".pdf", prefix="zotero_pdf_")
                os.close(fd)
                tmp_pdf = Path(tmp_name)
                shutil.copy2(pdf_path, tmp_pdf)
                target_pdf = tmp_pdf
            proc = subprocess.run(
                [pdftotext_bin, "-enc", "UTF-8", str(target_pdf), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                pages = proc.stdout.split("\f")
                if pages and not pages[-1].strip():
                    pages.pop()
                return pages, "pdftotext"
        except Exception:
            pass
        finally:
            if tmp_pdf and tmp_pdf.exists():
                try:
                    tmp_pdf.unlink()
                except OSError:
                    pass

    raise RuntimeError("No PDF parser succeeded (tried pymupdf, pypdf, pdftotext).")


# ---------------------------------------------------------------------------
# Tool Implementations
# ---------------------------------------------------------------------------

def tool_zotero_status(args: dict[str, Any]) -> dict[str, Any]:
    cfg = STORE.refresh_config()
    data_dir = STORE.data_dir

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

    conn = STORE.connect()
    try:
        libs = _get_library_names(conn)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT COUNT(*) FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {_top_level_where_sql()}
            """
        )
        paper_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM collections WHERE collectionID NOT IN (SELECT collectionID FROM deletedCollections)")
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


def tool_zotero_list_libraries(args: dict[str, Any]) -> dict[str, Any]:
    conn = STORE.connect()
    try:
        libs = _get_library_names(conn)
        cur = conn.cursor()

        cur.execute(
            f"""
            SELECT i.libraryID, COUNT(*) AS cnt
            FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {_top_level_where_sql()}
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


def tool_zotero_list_collections(args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    conn = STORE.connect()
    try:
        col_map = _get_collections_map(conn)
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT ci.collectionID, COUNT(*) AS cnt
            FROM collectionItems ci
            JOIN items i ON ci.itemID = i.itemID
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            LEFT JOIN itemAttachments ia ON i.itemID = ia.itemID
            LEFT JOIN itemNotes ino ON i.itemID = ino.itemID
            WHERE {_top_level_where_sql()}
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


def tool_zotero_list_items(args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    collection = args.get("collection")
    include_subcollections = bool(args.get("include_subcollections", True))
    tag = args.get("tag")
    item_type = args.get("item_type")
    sort_by = args.get("sort_by", "dateModified")
    limit = max(1, min(int(args.get("limit", 25)), 100))
    offset = max(0, int(args.get("offset", 0)))

    conn = STORE.connect()
    try:
        where_clauses = [_top_level_where_sql()]
        params: list[Any] = []

        if library_id is not None:
            where_clauses.append("i.libraryID = ?")
            params.append(int(library_id))

        if collection is not None and str(collection).strip():
            col_map = _get_collections_map(conn)
            cids = _resolve_collection_ids(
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
        items = _hydrate_items(conn, ids, include_full_abstract=False)
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": (offset + len(items)) < total,
        }
    finally:
        conn.close()


def tool_zotero_search_items(args: dict[str, Any]) -> dict[str, Any]:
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

    conn = STORE.connect()
    try:
        where_clauses = [_top_level_where_sql()]
        params: list[Any] = []

        if library_id is not None:
            where_clauses.append("i.libraryID = ?")
            params.append(int(library_id))

        if collection is not None and str(collection).strip():
            col_map = _get_collections_map(conn)
            cids = _resolve_collection_ids(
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

        hydrated = _hydrate_items(conn, candidate_ids, include_full_abstract=True)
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
                    ft_path = STORE.get_ft_cache_path(att_key)
                    if ft_path:
                        try:
                            ft_chunks.append(ft_path.read_text(encoding="utf-8", errors="replace"))
                        except Exception:
                            pass
                if ft_chunks:
                    ft_raw = "\n".join(ft_chunks)
                    ft_text_l = ft_raw.lower()

            corpus = "\n".join([title_l, authors_l, tags_l, abstract_l, fields_l, notes_l, anns_l, att_names_l, ft_text_l, item["key"].lower()])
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


def _find_item_row(conn: sqlite3.Connection, item_key: str, library_id: int | None = None) -> sqlite3.Row:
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


def tool_zotero_get_item(args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    library_id = args.get("library_id")
    include_annotations = bool(args.get("include_annotations", True))

    conn = STORE.connect()
    try:
        row = _find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
        iid = row["itemID"]
        hydrated = _hydrate_items(conn, [iid], include_full_abstract=True)
        if not hydrated:
            raise ValueError(f"Could not load metadata for item '{item_key}'.")
        detail = hydrated[0]

        cur = conn.cursor()
        # Attachments (either self if attachment, or children)
        cur.execute(
            """
            SELECT att_i.itemID, att_i.key, ia.linkMode, ia.contentType, ia.path
            FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE (ia.parentItemID = ? OR ia.itemID = ?)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY CASE WHEN ia.contentType = 'application/pdf' THEN 0 ELSE 1 END, att_i.itemID
            """,
            (iid, iid),
        )
        attachments: list[dict[str, Any]] = []
        att_ids: list[int] = []
        for r in cur.fetchall():
            att_ids.append(r["itemID"])
            resolved = STORE.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
            ft_cache = STORE.get_ft_cache_path(r["key"])
            attachments.append(
                {
                    "attachmentKey": r["key"],
                    "linkMode": LINK_MODE_MAP.get(r["linkMode"], str(r["linkMode"])),
                    "contentType": r["contentType"],
                    "rawPath": r["path"],
                    "localFilePath": str(resolved) if resolved else None,
                    "fileExists": resolved is not None and resolved.is_file(),
                    "fileSizeBytes": resolved.stat().st_size if (resolved and resolved.is_file()) else None,
                    "hasFulltextCache": ft_cache is not None,
                }
            )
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
            cur.execute(
                f"""
                SELECT ann_i.key AS annotationKey, att_i.key AS attachmentKey,
                       ann.type, ann.authorName, ann.text, ann.comment, ann.color, ann.pageLabel, ann.sortIndex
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
                }
                for r in cur.fetchall()
            ]
        else:
            detail["annotations"] = []

        return detail
    finally:
        conn.close()


def tool_zotero_read_paper_fulltext(args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    library_id = args.get("library_id")
    start_page = max(1, int(args.get("start_page", 1)))
    end_page = max(start_page, int(args.get("end_page", start_page + 9)))
    max_chars = max(1000, min(int(args.get("max_chars", 30000)), 100000))
    search_term = str(args.get("search_term", "")).strip() or None

    conn = STORE.connect()
    try:
        row = _find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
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
        f_path = STORE.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
        ft_path = STORE.get_ft_cache_path(r["key"])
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
            pages, engine = _extract_pdf_pages(chosen_file)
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


def tool_zotero_get_annotations(args: dict[str, Any]) -> dict[str, Any]:
    item_key = args.get("item_key")
    library_id = args.get("library_id")
    collection = args.get("collection")
    query = str(args.get("query", "")).strip().lower()
    color = str(args.get("color", "")).strip().lower()
    limit = max(1, min(int(args.get("limit", 50)), 200))

    conn = STORE.connect()
    try:
        where_clauses = [
            "ann_i.itemID NOT IN (SELECT itemID FROM deletedItems)",
            "att_i.itemID NOT IN (SELECT itemID FROM deletedItems)",
            "(att.parentItemID IS NULL OR att.parentItemID NOT IN (SELECT itemID FROM deletedItems))",
        ]
        params: list[Any] = []

        if item_key and str(item_key).strip():
            row = _find_item_row(conn, str(item_key), int(library_id) if library_id is not None else None)
            iid = row["itemID"]
            where_clauses.append("(att.parentItemID = ? OR att.itemID = ?)")
            params.extend([iid, iid])
        else:
            if library_id is not None:
                where_clauses.append("ann_i.libraryID = ?")
                params.append(int(library_id))
            if collection is not None and str(collection).strip():
                col_map = _get_collections_map(conn)
                cids = _resolve_collection_ids(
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


def tool_zotero_list_tags(args: dict[str, Any]) -> dict[str, Any]:
    library_id = args.get("library_id")
    query = str(args.get("query", "")).strip().lower()
    limit = max(1, min(int(args.get("limit", 100)), 500))

    conn = STORE.connect()
    try:
        where_clauses = [_top_level_where_sql()]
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


def _make_bibtex_entry(item: dict[str, Any], used_keys: set[str]) -> str:
    fields = item.get("allFields") or {}
    itype = item.get("itemType", "misc")
    bib_type_map = {
        "journalArticle": "article",
        "conferencePaper": "inproceedings",
        "book": "book",
        "bookSection": "incollection",
        "thesis": "phdthesis",
        "report": "techreport",
        "preprint": "article",
    }
    bib_type = bib_type_map.get(itype, "misc")

    # Prefer Better BibTeX citation key in Extra if present
    cite_key: str | None = None
    extra = fields.get("extra", "")
    m = re.search(r"Citation Key:\s*([^\s\n]+)", extra)
    if m:
        cite_key = m.group(1).strip()

    if not cite_key:
        creators = item.get("creatorsDetailed") or []
        first_last = "anon"
        if creators:
            raw_last = creators[0].get("lastName") or creators[0].get("name") or "anon"
            first_last = re.sub(r"[^a-zA-Z0-9]", "", raw_last).lower() or "paper"
        year = item.get("year") or "nd"
        words = re.findall(r"[a-zA-Z0-9]{4,}", item.get("title") or "")
        stop = {"with", "from", "that", "this", "into", "towards", "toward", "using", "based"}
        first_word = next((w.lower() for w in words if w.lower() not in stop), "work")
        cite_key = f"{first_last}{year}{first_word}"

    base_key = cite_key
    suffix = ord("a")
    while cite_key in used_keys:
        cite_key = f"{base_key}{chr(suffix)}"
        suffix += 1
    used_keys.add(cite_key)

    def esc(v: str) -> str:
        return v.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")

    creators = item.get("creatorsDetailed") or []
    authors = [c for c in creators if c.get("creatorType") == "author"] or creators
    author_str = " and ".join(
        f"{c['lastName']}, {c['firstName']}" if c.get("firstName") and c.get("lastName") else c["name"]
        for c in authors
    )

    bib_fields: list[tuple[str, str | None]] = [
        ("title", f"{{{esc(item.get('title') or '')}}}"),
        ("author", esc(author_str) if author_str else None),
        ("year", item.get("year")),
    ]
    if bib_type == "inproceedings":
        bib_fields.append(("booktitle", esc(fields.get("proceedingsTitle") or fields.get("publicationTitle") or "")))
    elif itype == "preprint":
        journal_val = fields.get("repository") or (f"arXiv preprint {item['arxivID']}" if item.get("arxivID") else "Preprint")
        bib_fields.append(("journal", esc(journal_val)))
        if item.get("arxivID"):
            bib_fields.append(("eprint", esc(item["arxivID"].replace("arXiv:", ""))))
            bib_fields.append(("archivePrefix", "arXiv"))
    else:
        if fields.get("publicationTitle"):
            bib_fields.append(("journal", esc(fields["publicationTitle"])))

    for z_key, b_key in (
        ("volume", "volume"),
        ("issue", "number"),
        ("pages", "pages"),
        ("publisher", "publisher"),
        ("DOI", "doi"),
        ("url", "url"),
    ):
        if fields.get(z_key):
            bib_fields.append((b_key, esc(fields[z_key])))

    lines = [f"@{bib_type}{{{cite_key},"]
    for k, v in bib_fields:
        if v:
            lines.append(f"  {k} = {{{v}}},")
    lines.append("}")
    return "\n".join(lines)


def tool_zotero_export_bibtex(args: dict[str, Any]) -> dict[str, Any]:
    item_keys = args.get("item_keys") or []
    collection = args.get("collection")
    library_id = args.get("library_id")

    if not item_keys and not collection:
        raise ValueError("Provide either 'item_keys' (array of item keys) or 'collection'.")

    conn = STORE.connect()
    try:
        target_ids: list[int] = []
        if item_keys:
            for k in item_keys:
                row = _find_item_row(conn, str(k), int(library_id) if library_id is not None else None)
                target_ids.append(row["itemID"])
        elif collection:
            col_map = _get_collections_map(conn)
            cids = _resolve_collection_ids(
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
                    WHERE {_top_level_where_sql()}
                      AND i.itemID IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({ph}))
                    """,
                    cids,
                )
                target_ids = [r["itemID"] for r in cur.fetchall()]

        hydrated = _hydrate_items(conn, target_ids, include_full_abstract=True)
        used_keys: set[str] = set()
        entries = [_make_bibtex_entry(it, used_keys) for it in hydrated]
        return {
            "count": len(entries),
            "bibtex": "\n\n".join(entries),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# MCP Tool Registry & Stdio JSON-RPC 2.0 Loop
# ---------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = [
    {
        "name": "zotero_status",
        "description": "Check Zotero Desktop connection status, discovered data directory, running state, libraries (My Library + Group Libraries), and total counts of papers, collections, attachments, and annotations.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_status,
    },
    {
        "name": "zotero_list_libraries",
        "description": "List all libraries in Zotero Desktop (My Library, Group Libraries, and Feeds) with paper and collection counts.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_list_libraries,
    },
    {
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
    {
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
    {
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
    {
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
    {
        "name": "zotero_read_paper_fulltext",
        "description": "Read the extracted full text of a Zotero paper's attached PDF (or HTML/text snapshot) by page range or search term across pages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "8-character Zotero paper item key (or attachment item key).",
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
    {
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
    {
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
    {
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
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


def _handle_rpc(msg: dict[str, Any]) -> dict[str, Any] | None:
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
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                },
            },
        }

    if method == "tools/list":
        public_tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "inputSchema": t["inputSchema"],
            }
            for t in TOOLS
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": public_tools}}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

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
            result_obj = tool_def["handler"](tool_args)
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


def main() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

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
            resp = _handle_rpc(msg)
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


if __name__ == "__main__":
    main()
