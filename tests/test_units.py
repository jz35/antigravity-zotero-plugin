"""Direct unit tests for modular zotero_server components (no subprocess required)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = str(REPO_ROOT / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from test_server import build_mock_zotero_dir  # noqa: E402
from zotero_server.bibtex import get_or_make_citekey, make_bibtex_entry  # noqa: E402
from zotero_server.constants import READER_MIME_TYPE, READER_RESOURCE_URI  # noqa: E402
from zotero_server.db import (  # noqa: E402
    assign_attachment_labels,
    extract_year,
    parse_annotation_position,
    resolve_collection_ids,
)
from zotero_server.rpc import handle_rpc  # noqa: E402
from zotero_server.store import ZoteroStore  # noqa: E402
from zotero_server.text import strip_html  # noqa: E402
from zotero_server.tools.library import tool_zotero_list_libraries, tool_zotero_list_tags  # noqa: E402


class ZoteroServerUnitTests(unittest.TestCase):
    def test_strip_html(self) -> None:
        raw = "<div><p>Hello &amp; <b>world</b></p><ul><li>First</li><li>Second</li></ul></div>"
        self.assertEqual(strip_html(raw), "Hello & world\n- First\n- Second")
        self.assertEqual(strip_html(None), "")

    def test_extract_year(self) -> None:
        self.assertEqual(extract_year("2026-01-15"), "2026")
        self.assertEqual(extract_year("May 1998"), "1998")
        self.assertIsNone(extract_year("no date"))

    def test_resolve_collection_ids(self) -> None:
        col_map = {
            10: {"collectionID": 10, "key": "COLROOT1", "name": "Research", "parentCollectionID": None, "libraryID": 1, "path": "Research"},
            11: {"collectionID": 11, "key": "COLSUB01", "name": "Agents", "parentCollectionID": 10, "libraryID": 1, "path": "Research / Agents"},
            20: {"collectionID": 20, "key": "COLGRP01", "name": "Weekly Papers", "parentCollectionID": None, "libraryID": 2, "path": "Weekly Papers"},
        }
        self.assertEqual(resolve_collection_ids(col_map, "Research", include_subcollections=True), [10, 11])
        self.assertEqual(resolve_collection_ids(col_map, "Research", include_subcollections=False), [10])
        self.assertEqual(resolve_collection_ids(col_map, "COLGRP01"), [20])
        self.assertEqual(resolve_collection_ids(col_map, "Weekly", library_id=1), [])

    def test_make_bibtex_entry_prefers_better_bibtex_and_deduplicates(self) -> None:
        item = {
            "itemType": "preprint",
            "title": "Structured Memory for Agents",
            "year": "2026",
            "arxivID": "arXiv:2601.00001",
            "creatorsDetailed": [{"firstName": "Ada", "lastName": "Lovelace", "name": "Ada Lovelace", "creatorType": "author"}],
            "allFields": {"extra": "Citation Key: customKey2026\nOther: val", "DOI": "10.1234/test"},
        }
        used: set[str] = set()
        first = make_bibtex_entry(item, used)
        second = make_bibtex_entry(item, used)
        self.assertIn("@article{customKey2026,", first)
        self.assertIn("@article{customKey2026a,", second)
        self.assertIn("archivePrefix = {arXiv}", first)

    def test_injected_store_and_direct_rpc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zotero_dir = Path(tmp)
            build_mock_zotero_dir(zotero_dir)
            store = ZoteroStore(config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119})
            try:
                libs = tool_zotero_list_libraries(store, {})
                self.assertEqual(len(libs["libraries"]), 2)

                tags = tool_zotero_list_tags(store, {"query": "mem"})
                self.assertEqual(tags["tags"], [{"tag": "memory", "count": 1}])

                ping = handle_rpc({"jsonrpc": "2.0", "id": 99, "method": "ping"}, store)
                self.assertEqual(ping, {"jsonrpc": "2.0", "id": 99, "result": {}})

                unknown = handle_rpc({"jsonrpc": "2.0", "id": 100, "method": "tools/call", "params": {"name": "nope"}}, store)
                self.assertEqual(unknown["error"]["code"], -32602)

                init = handle_rpc({"jsonrpc": "2.0", "id": 101, "method": "initialize", "params": {}}, store)
                self.assertIn("resources", init["result"]["capabilities"])

                res_list = handle_rpc({"jsonrpc": "2.0", "id": 102, "method": "resources/list"}, store)
                uris = [r["uri"] for r in res_list["result"]["resources"]]
                self.assertIn(READER_RESOURCE_URI, uris)

                res_read = handle_rpc(
                    {"jsonrpc": "2.0", "id": 103, "method": "resources/read", "params": {"uri": READER_RESOURCE_URI}},
                    store,
                )
                self.assertEqual(res_read["result"]["contents"][0]["mimeType"], READER_MIME_TYPE)
                self.assertIn("<html", res_read["result"]["contents"][0]["text"].lower())
            finally:
                store.close()

    def test_annotation_position_and_attachment_labels(self) -> None:
        pos = parse_annotation_position('{"pageIndex": 2, "rects": [[10, 20, 300, 40]]}')
        self.assertEqual(pos, {"pageIndex": 2, "rects": [[10.0, 20.0, 300.0, 40.0]]})
        self.assertIsNone(parse_annotation_position("not-json"))

        atts = [
            {"contentType": "application/pdf", "filename": "Vaswani_2017_Attention.pdf"},
            {"contentType": "application/pdf", "filename": "Supplementary_Material.pdf"},
            {"contentType": "application/pdf", "filename": "Appendix_Proofs.pdf"},
        ]
        assign_attachment_labels(atts)
        self.assertEqual([a["label"] for a in atts], ["main", "supp", "appendix"])

        ck = get_or_make_citekey(
            {
                "title": "Attention Is All You Need",
                "year": "2017",
                "authors": ["Ashish Vaswani"],
                "allFields": {},
            }
        )
        self.assertEqual(ck, "vaswani2017attention")


if __name__ == "__main__":
    unittest.main()
