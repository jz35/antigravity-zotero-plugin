"""Self-contained tests for the Zotero Desktop MCP server using a synthetic Zotero SQLite fixture."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_SCRIPT = REPO_ROOT / "server" / "zotero_mcp.py"


def build_mock_zotero_dir(root: Path) -> None:
    """Create a minimal realistic Zotero data directory with My Library + Group Library."""
    db_path = root / "zotero.sqlite"
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE libraries (libraryID INTEGER PRIMARY KEY, type TEXT, editable INTEGER);
        CREATE TABLE groups (groupID INTEGER PRIMARY KEY, libraryID INTEGER, name TEXT, description TEXT);
        CREATE TABLE feeds (libraryID INTEGER PRIMARY KEY, name TEXT, url TEXT);
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items (
            itemID INTEGER PRIMARY KEY,
            itemTypeID INTEGER,
            dateAdded TEXT,
            dateModified TEXT,
            libraryID INTEGER,
            key TEXT
        );
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE collections (
            collectionID INTEGER PRIMARY KEY,
            collectionName TEXT,
            parentCollectionID INTEGER,
            libraryID INTEGER,
            key TEXT
        );
        CREATE TABLE deletedCollections (collectionID INTEGER PRIMARY KEY);
        CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER);
        CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, creatorTypeID INTEGER, orderIndex INTEGER);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
        CREATE TABLE itemAttachments (
            itemID INTEGER PRIMARY KEY,
            parentItemID INTEGER,
            linkMode INTEGER,
            contentType TEXT,
            path TEXT
        );
        CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, note TEXT, title TEXT);
        CREATE TABLE itemAnnotations (
            itemID INTEGER PRIMARY KEY,
            parentItemID INTEGER,
            type INTEGER,
            authorName TEXT,
            text TEXT,
            comment TEXT,
            color TEXT,
            pageLabel TEXT,
            sortIndex TEXT
        );
        """
    )

    # Libraries
    cur.execute("INSERT INTO libraries VALUES (1, 'user', 1)")
    cur.execute("INSERT INTO libraries VALUES (2, 'group', 1)")
    cur.execute("INSERT INTO groups VALUES (1001, 2, 'Lab-Reading-Group', 'Shared lab papers')")

    # Item types
    cur.executemany(
        "INSERT INTO itemTypes VALUES (?, ?)",
        [(1, "journalArticle"), (2, "preprint"), (3, "attachment"), (4, "note"), (5, "annotation")],
    )

    # Collections
    cur.executemany(
        "INSERT INTO collections VALUES (?, ?, ?, ?, ?)",
        [
            (10, "Research", None, 1, "COLROOT1"),
            (11, "Agents", 10, 1, "COLSUB01"),
            (20, "Weekly Papers", None, 2, "COLGRP01"),
        ],
    )

    # Active paper (itemID=100), its attachment (101), note (102), annotation (103)
    # Plus a trashed paper (200) and its orphaned attachment (201)
    cur.executemany(
        "INSERT INTO items VALUES (?, ?, ?, ?, ?, ?)",
        [
            (100, 2, "2026-01-01 10:00:00", "2026-01-02 10:00:00", 1, "PAPER001"),
            (101, 3, "2026-01-01 10:01:00", "2026-01-01 10:01:00", 1, "ATTCH001"),
            (102, 4, "2026-01-01 10:02:00", "2026-01-01 10:02:00", 1, "NOTE0001"),
            (103, 5, "2026-01-01 10:03:00", "2026-01-01 10:03:00", 1, "ANNOT001"),
            (200, 1, "2025-01-01 10:00:00", "2025-01-01 10:00:00", 1, "TRASH001"),
            (201, 3, "2025-01-01 10:01:00", "2025-01-01 10:01:00", 1, "TRATT001"),
            (300, 1, "2026-02-01 10:00:00", "2026-02-02 10:00:00", 2, "GRPPAP01"),
        ],
    )
    cur.execute("INSERT INTO deletedItems VALUES (200)")
    cur.executemany("INSERT INTO collectionItems VALUES (?, ?)", [(11, 100), (20, 300)])

    # Fields & metadata
    cur.executemany(
        "INSERT INTO fields VALUES (?, ?)",
        [(1, "title"), (2, "abstractNote"), (3, "date"), (4, "DOI"), (5, "repository"), (6, "archiveID")],
    )
    cur.executemany(
        "INSERT INTO itemDataValues VALUES (?, ?)",
        [
            (1, "Structured Memory for Autonomous Agents"),
            (2, "We study episodic and semantic memory retrieval for long-horizon tasks."),
            (3, "2026-01-01"),
            (4, "10.48550/arXiv.2601.00001"),
            (5, "arXiv"),
            (6, "arXiv:2601.00001"),
            (7, "Group Survey on Multimodal Benchmarks"),
            (8, "2026-02-01"),
        ],
    )
    cur.executemany(
        "INSERT INTO itemData VALUES (?, ?, ?)",
        [
            (100, 1, 1),
            (100, 2, 2),
            (100, 3, 3),
            (100, 4, 4),
            (100, 5, 5),
            (100, 6, 6),
            (300, 1, 7),
            (300, 3, 8),
        ],
    )

    # Creators & tags
    cur.execute("INSERT INTO creatorTypes VALUES (1, 'author')")
    cur.execute("INSERT INTO creators VALUES (1, 'Ada', 'Lovelace', 0)")
    cur.execute("INSERT INTO itemCreators VALUES (100, 1, 1, 0)")
    cur.execute("INSERT INTO tags VALUES (1, 'memory')")
    cur.execute("INSERT INTO itemTags VALUES (100, 1)")

    # Attachments, notes, annotations
    cur.execute("INSERT INTO itemAttachments VALUES (101, 100, 0, 'application/pdf', 'storage:paper.pdf')")
    cur.execute("INSERT INTO itemAttachments VALUES (201, 200, 0, 'application/pdf', 'storage:deleted.pdf')")
    cur.execute("INSERT INTO itemNotes VALUES (102, 100, '<p>Key takeaway: <b>hierarchical retrieval</b> works well.</p>', 'Summary')")
    cur.execute(
        "INSERT INTO itemAnnotations VALUES (103, 101, 1, 'jz35', 'Episodic retrieval reduces horizon drift.', 'Important result', '#ffd400', '4', '00004|000001')"
    )

    conn.commit()
    conn.close()

    # Storage fulltext cache for ATTCH001
    att_dir = root / "storage" / "ATTCH001"
    att_dir.mkdir(parents=True, exist_ok=True)
    (att_dir / ".zotero-ft-cache").write_text(
        "Structured Memory for Autonomous Agents\nSection 3: Experience Replay Buffer and Ablation Study.",
        encoding="utf-8",
    )


class ZoteroMCPServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.zotero_dir = Path(self._tmp.name)
        build_mock_zotero_dir(self.zotero_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_rpc(self, requests: list[dict]) -> list[dict]:
        env = os.environ.copy()
        env["ZOTERO_DATA_DIR"] = str(self.zotero_dir)
        payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, "-u", str(SERVER_SCRIPT)],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Server failed: {proc.stderr}")
        return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]

    def test_end_to_end_tools(self) -> None:
        responses = self._run_rpc(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "zotero_status", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "zotero_list_collections", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "zotero_list_items", "arguments": {"collection": "Research"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "zotero_search_items", "arguments": {"query": "Replay Buffer", "search_fulltext": True}}},
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "zotero_get_item", "arguments": {"item_key": "PAPER001"}}},
                {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "zotero_read_paper_fulltext", "arguments": {"item_key": "PAPER001"}}},
                {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "zotero_get_annotations", "arguments": {"item_key": "PAPER001"}}},
                {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "zotero_export_bibtex", "arguments": {"item_keys": ["PAPER001"]}}},
            ]
        )
        by_id = {r["id"]: r for r in responses}

        self.assertEqual(len(by_id[2]["result"]["tools"]), 21)
        self.assertIn("zotero_app_annotations", {t["name"] for t in by_id[2]["result"]["tools"]})

        status = json.loads(by_id[3]["result"]["content"][0]["text"])
        self.assertTrue(status["connected"])
        self.assertEqual(status["summary"]["totalTopLevelPapers"], 2)  # excludes trashed item 200
        self.assertEqual(status["summary"]["totalActiveAttachments"], 1)  # excludes trashed parent attachment 201

        cols = json.loads(by_id[4]["result"]["content"][0]["text"])
        paths = [c["path"] for c in cols["collections"]]
        self.assertIn("Research / Agents", paths)

        listed = json.loads(by_id[5]["result"]["content"][0]["text"])
        self.assertEqual([it["key"] for it in listed["items"]], ["PAPER001"])

        searched = json.loads(by_id[6]["result"]["content"][0]["text"])
        self.assertEqual(searched["results"][0]["key"], "PAPER001")
        self.assertIn("fulltext", searched["results"][0]["matchedIn"])

        detail = json.loads(by_id[7]["result"]["content"][0]["text"])
        self.assertEqual(len(detail["notes"]), 1)
        self.assertEqual(len(detail["annotations"]), 1)

        ft = json.loads(by_id[8]["result"]["content"][0]["text"])
        self.assertIn("Ablation Study", ft["text"])

        anns = json.loads(by_id[9]["result"]["content"][0]["text"])
        self.assertEqual(anns["annotations"][0]["pageLabel"], "4")

        bib = json.loads(by_id[10]["result"]["content"][0]["text"])
        self.assertIn("@article{lovelace2026structured", bib["bibtex"])


if __name__ == "__main__":
    unittest.main()
