"""Tests for MCP App reader entrypoint, PDF chunk streaming, crop staging, and state persistence."""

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
from zotero_server.constants import READER_RESOURCE_URI  # noqa: E402
from zotero_server.rpc import handle_rpc  # noqa: E402
from zotero_server.store import ZoteroStore  # noqa: E402

# Minimal valid 1x1 PNG bytes
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class ZoteroReaderRPCTests(unittest.TestCase):
    def test_reader_tools_metadata_and_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zotero_dir = root / "zotero"
            zotero_dir.mkdir()
            build_mock_zotero_dir(zotero_dir)

            # Write a synthetic 40 KB PDF file into storage/ATTCH001/
            att_dir = zotero_dir / "storage" / "ATTCH001"
            att_dir.mkdir(parents=True, exist_ok=True)
            pdf_payload = b"%PDF-1.4\n" + (b"0123456789ABCDEF" * 2500) + b"\n%%EOF"
            (att_dir / "paper.pdf").write_bytes(pdf_payload)

            plugin_data = root / "plugin_data"
            workspace = root / "exp_workspace"
            workspace.mkdir()

            store = ZoteroStore(
                config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119},
                plugin_data_dir=plugin_data,
            )
            try:
                # 1. Verify tools/list exposes _meta for reader & app-only tools
                listed = handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, store)
                tools_by_name = {t["name"]: t for t in listed["result"]["tools"]}
                self.assertIn("zotero_open_reader", tools_by_name)
                open_meta = tools_by_name["zotero_open_reader"]["_meta"]
                self.assertEqual(open_meta["ui"]["resourceUri"], READER_RESOURCE_URI)
                entrypoints = [e["type"] for e in open_meta["com.google.antigravity/ui"]["entrypoints"]]
                self.assertEqual(entrypoints, ["aux_pane", "global"])
                self.assertEqual(
                    tools_by_name["zotero_app_get_pdf_chunk"]["_meta"]["ui"]["visibility"],
                    ["app"],
                )

                # 2. Empty-arg entrypoint launch works cleanly
                empty_open = handle_rpc(
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "zotero_open_reader", "arguments": {}}},
                    store,
                )
                self.assertFalse(empty_open["result"].get("isError", False))
                self.assertIn("structuredContent", empty_open["result"])
                self.assertEqual(len(empty_open["result"]["structuredContent"]["libraries"]), 2)

                # 3. Open specific paper with workspace_dir and page
                opened = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_open_reader",
                            "arguments": {
                                "item_key": "PAPER001",
                                "page": 3,
                                "workspace_dir": str(workspace),
                            },
                        },
                    },
                    store,
                )
                sc = opened["result"]["structuredContent"]
                self.assertEqual(sc["activeItem"]["key"], "PAPER001")
                self.assertEqual(sc["targetPage"], 3)
                self.assertEqual(sc["state"]["activeTabKey"], "PAPER001")
                self.assertEqual(Path(sc["state"]["activeWorkspace"]).resolve(), workspace.resolve())

                # 4. Chunked PDF streaming reconstructs exact bytes
                reassembled = bytearray()
                offset = 0
                chunks_seen = 0
                while True:
                    resp = handle_rpc(
                        {
                            "jsonrpc": "2.0",
                            "id": 10 + chunks_seen,
                            "method": "tools/call",
                            "params": {
                                "name": "zotero_app_get_pdf_chunk",
                                "arguments": {"item_key": "PAPER001", "offset": offset, "length": 16384},
                            },
                        },
                        store,
                    )
                    payload = json.loads(resp["result"]["content"][0]["text"])
                    raw_part = base64.b64decode(payload["base64"])
                    reassembled.extend(raw_part)
                    chunks_seen += 1
                    if not payload["hasMore"]:
                        break
                    offset += payload["bytesRead"]

                self.assertGreaterEqual(chunks_seen, 2)
                self.assertEqual(bytes(reassembled), pdf_payload)

                # 5. Stage a cropped PNG in temporary plugin storage
                crop_resp = handle_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": 20,
                        "method": "tools/call",
                        "params": {
                            "name": "zotero_app_stage_crop",
                            "arguments": {
                                "png_base64": "data:image/png;base64," + base64.b64encode(_TINY_PNG).decode("ascii"),
                                "item_key": "PAPER001",
                                "attachment_label": "main",
                                "page": 4,
                            },
                        },
                    },
                    store,
                )
                crop_info = json.loads(crop_resp["result"]["content"][0]["text"])
                crop_file = Path(crop_info["cropPath"])
                self.assertTrue(crop_file.is_file())
                self.assertEqual(crop_file.read_bytes(), _TINY_PNG)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
