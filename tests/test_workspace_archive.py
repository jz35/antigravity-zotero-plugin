"""Tests for workspace papers/ archiving, INDEX.md/references.bib sync, crop promotion, and collision handling."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = str(REPO_ROOT / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from test_server import build_mock_zotero_dir  # noqa: E402
from zotero_server.rpc import handle_rpc  # noqa: E402
from zotero_server.store import ZoteroStore  # noqa: E402
from zotero_server.workspace_notes import archive_paper_note, read_project_paper_notes  # noqa: E402

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class WorkspaceArchiveTests(unittest.TestCase):
    def test_archive_qa_crop_index_bib_and_readback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zotero_dir = root / "zotero"
            zotero_dir.mkdir()
            build_mock_zotero_dir(zotero_dir)

            workspace = root / "my_exp_repo"
            workspace.mkdir()
            plugin_data = root / "plugin_data"

            store = ZoteroStore(
                config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119},
                plugin_data_dir=plugin_data,
            )
            try:
                # Stage a crop first
                staged = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_app_stage_crop",
                            "arguments": {
                                "png_base64": base64.b64encode(_TINY_PNG).decode("ascii"),
                                "item_key": "PAPER001",
                                "attachment_label": "main",
                                "page": 4,
                            },
                        },
                    },
                    store,
                )
                crop_id = json.loads(staged["result"]["content"][0]["text"])["cropId"]

                # Archive first Q&A with summary bullet, code link, and crop
                res1 = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_archive_paper_note",
                            "arguments": {
                                "workspace_dir": str(workspace),
                                "item_key": "PAPER001",
                                "question": "How does replay priority decay work?",
                                "answer": "Priority decays exponentially with step count.",
                                "excerpt": "Experience replay improves sample efficiency.",
                                "page": 4,
                                "attachment_label": "main",
                                "crop_id": crop_id,
                                "summary_bullet": "Replay buffer size = 100k, lr = 3e-4",
                                "code_links": ["src/replay.py"],
                                "one_line_summary": "Memory replay for embodied agents",
                            },
                        },
                    },
                    store,
                )
                info1 = json.loads(res1["result"]["content"][0]["text"])
                self.assertTrue(info1["created"])
                self.assertEqual(info1["qaCount"], 1)
                self.assertIsNotNone(info1["savedCropPath"])
                self.assertTrue(Path(info1["savedCropPath"]).is_file())

                # Archive second entry (experiment reproduction note + follow-up Q&A on supp p.2)
                res2 = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_archive_paper_note",
                            "arguments": {
                                "workspace_dir": str(workspace),
                                "item_key": "PAPER001",
                                "question": "Batch size sensitivity in appendix?",
                                "answer": "Batch size 64 matches 256 when warmup is enabled.",
                                "page": 2,
                                "attachment_label": "supp",
                                "experiment_note": "Verified on our env: warmup=1000 stabilizes training.",
                                "code_links": ["configs/exp1.yaml"],
                            },
                        },
                    },
                    store,
                )
                info2 = json.loads(res2["result"]["content"][0]["text"])
                self.assertFalse(info2["created"])
                self.assertEqual(info2["citekey"], info1["citekey"])
                self.assertEqual(info2["qaCount"], 2)

                # Verify INDEX.md & references.bib
                index_text = (workspace / "papers" / "INDEX.md").read_text(encoding="utf-8")
                self.assertIn(f"`{info1['citekey']}`", index_text)
                self.assertIn("`src/replay.py`", index_text)
                self.assertIn("`configs/exp1.yaml`", index_text)

                bib_text = (workspace / "papers" / "references.bib").read_text(encoding="utf-8")
                self.assertIn(f"{{{info1['citekey']},", bib_text)
                self.assertEqual(bib_text.count(f"{{{info1['citekey']},"), 1)

                # Read back structured notes via MCP tool
                read_resp = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_get_project_notes",
                            "arguments": {"workspace_dir": str(workspace), "item_key": "PAPER001"},
                        },
                    },
                    store,
                )
                parsed = json.loads(read_resp["result"]["content"][0]["text"])
                self.assertTrue(parsed["exists"])
                self.assertEqual(len(parsed["qaEntries"]), 2)
                self.assertEqual(parsed["qaEntries"][0]["attachmentLabel"], "main")
                self.assertEqual(parsed["qaEntries"][0]["page"], 4)
                self.assertEqual(parsed["qaEntries"][1]["attachmentLabel"], "supp")
                self.assertEqual(parsed["qaEntries"][1]["page"], 2)
                self.assertIn("Replay buffer size = 100k", parsed["summary"])
                self.assertIn("warmup=1000", parsed["experiments"])

                # Preview archived crop works and blocks traversal
                prev_ok = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_app_get_crop_preview",
                            "arguments": {
                                "workspace_dir": str(workspace),
                                "rel_path": info1["savedCropRelPath"],
                            },
                        },
                    },
                    store,
                )
                self.assertFalse(prev_ok["result"].get("isError", False))
                self.assertTrue(
                    json.loads(prev_ok["result"]["content"][0]["text"])["dataUrl"].startswith("data:image/png;base64,")
                )

                prev_bad = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_app_get_crop_preview",
                            "arguments": {
                                "workspace_dir": str(workspace),
                                "rel_path": "../INDEX.md",
                            },
                        },
                    },
                    store,
                )
                self.assertTrue(prev_bad["result"].get("isError", False))
            finally:
                store.close()

    def test_citekey_collision_creates_suffixed_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            item_a = {
                "key": "AAAA1111",
                "libraryID": 1,
                "citekey": "smith2025agents",
                "title": "Agents Paper A",
                "authors": ["Jane Smith"],
                "year": "2025",
                "itemType": "preprint",
                "allFields": {},
                "creatorsDetailed": [{"firstName": "Jane", "lastName": "Smith", "name": "Jane Smith", "creatorType": "author"}],
            }
            item_b = {
                **item_a,
                "key": "BBBB2222",
                "title": "Agents Paper B",
            }
            out_a = archive_paper_note(ws, item_a, question="Q1", answer="A1")
            out_b = archive_paper_note(ws, item_b, question="Q2", answer="A2")
            self.assertEqual(out_a["citekey"], "smith2025agents")
            self.assertEqual(out_b["citekey"], "smith2025agentsa")

            listing = read_project_paper_notes(ws)
            self.assertEqual(len(listing["papers"]), 2)


if __name__ == "__main__":
    unittest.main()
