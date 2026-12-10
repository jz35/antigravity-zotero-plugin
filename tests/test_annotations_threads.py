"""Tests for sidecar PDF annotations, multi-thread conversation links, Zotero anchoring, and RPC dispatch."""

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
from zotero_server.annotations_store import (  # noqa: E402
    add_annotation_thread,
    create_local_annotation,
    delete_annotation,
    delete_annotation_thread,
    ensure_zotero_annotation_anchor,
    get_annotation_crop_preview,
    list_all_papers_annotations,
    load_paper_annotations,
    read_conversation_transcript,
    update_annotation,
)
from zotero_server.rpc import handle_rpc  # noqa: E402
from zotero_server.store import ZoteroStore  # noqa: E402

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _rpc(store: ZoteroStore, name: str, arguments: dict, req_id: int = 1) -> dict:
    return handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        store,
    )


class AnnotationsThreadsTests(unittest.TestCase):
    def test_project_and_local_annotation_crud_and_crops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zotero_dir = root / "zotero"
            zotero_dir.mkdir()
            build_mock_zotero_dir(zotero_dir)

            workspace = root / "proj_repo"
            workspace.mkdir()
            plugin_data = root / "plugin_data"

            store = ZoteroStore(
                config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119},
                plugin_data_dir=plugin_data,
            )
            try:
                # Stage crop PNG
                staged = _rpc(
                    store,
                    "zotero_app_stage_crop",
                    {
                        "png_base64": base64.b64encode(_TINY_PNG).decode("ascii"),
                        "item_key": "PAPER001",
                        "attachment_label": "main",
                        "page": 3,
                    },
                    req_id=1,
                )
                crop_id = json.loads(staged["result"]["content"][0]["text"])["cropId"]

                # 1. Create crop annotation in project mode via RPC
                created_crop = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "create",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "kind": "crop",
                        "page": 3,
                        "rects": [[50.0, 100.0, 250.0, 200.0]],
                        "color": "#2ea8e5",
                        "attachment_label": "main",
                        "crop_id": crop_id,
                        "comment": "Loss formulation",
                    },
                    req_id=2,
                )
                self.assertFalse(created_crop["result"].get("isError", False))
                c_data = json.loads(created_crop["result"]["content"][0]["text"])
                ann_crop = c_data["annotation"]
                self.assertTrue(ann_crop["id"].startswith("ann_"))
                self.assertEqual(ann_crop["kind"], "crop")
                self.assertEqual(ann_crop["color"], "#2ea8e5")
                self.assertIsNotNone(ann_crop["cropRelPath"])
                self.assertTrue(Path(ann_crop["cropAbsPath"]).is_file())
                self.assertEqual(c_data["payload"]["storageScope"], "project")
                self.assertTrue(Path(c_data["payload"]["filePath"]).is_file())

                # Preview works and traversal is rejected
                prev_ok = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "crop_preview",
                        "workspace_dir": str(workspace),
                        "rel_path": ann_crop["cropRelPath"],
                    },
                    req_id=3,
                )
                self.assertFalse(prev_ok["result"].get("isError", False))
                self.assertTrue(
                    json.loads(prev_ok["result"]["content"][0]["text"])["dataUrl"].startswith("data:image/png;base64,")
                )

                prev_bad = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "crop_preview",
                        "workspace_dir": str(workspace),
                        "rel_path": "../annotations/paper.json",
                    },
                    req_id=4,
                )
                self.assertTrue(prev_bad["result"].get("isError", False))

                # 2. Update color and comment
                upd = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "update",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "annotation_id": ann_crop["id"],
                        "color": "#5fb236",
                        "comment": "Updated loss note",
                    },
                    req_id=5,
                )
                upd_ann = json.loads(upd["result"]["content"][0]["text"])["annotation"]
                self.assertEqual(upd_ann["color"], "#5fb236")
                self.assertEqual(upd_ann["comment"], "Updated loss note")

                # 3. Local fallback mode (workspace_dir=None)
                local_item = {
                    "key": "PAPER001",
                    "libraryID": 1,
                    "citekey": "vaswani2017attention",
                }
                local_created = create_local_annotation(
                    store,
                    local_item,
                    kind="text",
                    page=2,
                    rects=[[10, 20, 120, 34]],
                    text="Scaled dot-product attention",
                    workspace_dir=None,
                )
                self.assertEqual(local_created["payload"]["storageScope"], "local")
                self.assertTrue(
                    (plugin_data / "annotations" / "PAPER001.json").is_file()
                )
                loaded_local = load_paper_annotations(store, "PAPER001", workspace_dir=None)
                self.assertEqual(len(loaded_local["annotations"]), 1)

                # Local crop preview also works & blocks traversal
                local_crop = create_local_annotation(
                    store,
                    local_item,
                    kind="crop",
                    page=5,
                    rects=[[20, 30, 100, 90]],
                    crop_src_path=Path(ann_crop["cropAbsPath"]),
                    workspace_dir=None,
                )
                prev_local = get_annotation_crop_preview(
                    store,
                    local_crop["annotation"]["cropRelPath"],
                    workspace_dir=None,
                )
                self.assertTrue(prev_local["dataUrl"].startswith("data:image/png;base64,"))
                with self.assertRaises(ValueError):
                    get_annotation_crop_preview(store, "../../reader_state.json", workspace_dir=None)

                # Delete annotation
                del_res = delete_annotation(
                    store,
                    "PAPER001",
                    local_created["annotation"]["id"],
                    workspace_dir=None,
                )
                self.assertTrue(del_res["deleted"])
                self.assertEqual(len(del_res["payload"]["annotations"]), 1)
            finally:
                store.close()

    def test_zotero_native_anchor_multithread_and_archive_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zotero_dir = root / "zotero"
            zotero_dir.mkdir()
            build_mock_zotero_dir(zotero_dir)
            sqlite_mtime_before = (zotero_dir / "zotero.sqlite").stat().st_mtime_ns

            workspace = root / "exp_repo"
            workspace.mkdir()
            plugin_data = root / "plugin_data"

            store = ZoteroStore(
                config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119},
                plugin_data_dir=plugin_data,
            )
            try:
                # 1. Create a local annotation and bind two conversations to it
                created = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "create",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "kind": "text",
                        "page": 4,
                        "rects": [[40.0, 300.0, 420.0, 320.0]],
                        "text": "Experience replay stabilizes value estimation.",
                    },
                    req_id=10,
                )
                ann_id = json.loads(created["result"]["content"][0]["text"])["annotation"]["id"]

                # Bind a linked_chat thread (simulating "🚀 新对话提问")
                t1 = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "add_thread",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "annotation_id": ann_id,
                        "title": "Replay stability mechanism",
                        "mode": "linked_chat",
                        "conversation_id": "conv-1111-aaaa",
                        "conversation_title": "Replay stability discussion",
                    },
                    req_id=11,
                )
                t1_data = json.loads(t1["result"]["content"][0]["text"])
                first_thread_id = t1_data["thread"]["threadId"]

                # Archive Q&A for the same conversation -> upgrades linked_chat in-place!
                arch1 = _rpc(
                    store,
                    "zotero_archive_paper_note",
                    {
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "question": "Why does experience replay stabilize training?",
                        "answer": "It breaks temporal correlation across consecutive batches.",
                        "excerpt": "Experience replay stabilizes value estimation.",
                        "page": 4,
                        "attachment_label": "main",
                        "annotation_id": ann_id,
                        "conversation_id": "conv-1111-aaaa",
                        "conversation_title": "Replay stability discussion",
                        "code_links": ["src/replay_buffer.py"],
                    },
                    req_id=12,
                )
                arch1_info = json.loads(arch1["result"]["content"][0]["text"])
                self.assertEqual(arch1_info["annotationId"], ann_id)
                self.assertEqual(arch1_info["threadId"], first_thread_id)

                # Archive a second, separate conversation onto the SAME annotation
                arch2 = _rpc(
                    store,
                    "zotero_archive_paper_note",
                    {
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "question": "How to implement prioritized sampling in our repo?",
                        "answer": "Use a sum-tree with alpha=0.6 and beta annealing to 1.0.",
                        "page": 4,
                        "attachment_label": "main",
                        "annotation_id": ann_id,
                        "conversation_id": "conv-2222-bbbb",
                        "conversation_title": "Prioritized replay implementation",
                    },
                    req_id=13,
                )
                arch2_info = json.loads(arch2["result"]["content"][0]["text"])
                self.assertNotEqual(arch2_info["threadId"], first_thread_id)

                # Verify Markdown + parse_paper_note_file + zotero_get_project_notes
                notes_resp = _rpc(
                    store,
                    "zotero_get_project_notes",
                    {"workspace_dir": str(workspace), "item_key": "PAPER001"},
                    req_id=14,
                )
                notes_data = json.loads(notes_resp["result"]["content"][0]["text"])
                self.assertEqual(len(notes_data["qaEntries"]), 2)
                self.assertEqual(notes_data["qaEntries"][0]["annotationId"], ann_id)
                self.assertEqual(notes_data["qaEntries"][0]["conversationId"], "conv-1111-aaaa")
                self.assertEqual(notes_data["qaEntries"][1]["conversationId"], "conv-2222-bbbb")
                md_text = notes_data["rawMarkdown"]
                self.assertIn("conversation://conv-1111-aaaa", md_text)
                self.assertIn("conversation://conv-2222-bbbb", md_text)

                # Sidecar annotation has exactly 2 threads (not 3, because first upgraded in-place)
                anns = notes_data["annotations"]
                target_ann = next(a for a in anns if a["id"] == ann_id)
                self.assertEqual(len(target_ann["threads"]), 2)
                self.assertEqual(target_ann["threads"][0]["mode"], "archived_qa")
                self.assertIn("breaks temporal correlation", target_ann["threads"][0]["answer"])

                # 2. Zotero native annotation sidecar anchoring via zotero_archive_paper_note
                arch_z = _rpc(
                    store,
                    "zotero_archive_paper_note",
                    {
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "question": "Explain Zotero highlight on page 2",
                        "answer": "It defines the Bellman target update.",
                        "annotation_id": "zotero:ANNOT001",
                        "conversation_id": "conv-3333-cccc",
                        "conversation_title": "Bellman highlight Q&A",
                    },
                    req_id=15,
                )
                arch_z_info = json.loads(arch_z["result"]["content"][0]["text"])
                self.assertEqual(arch_z_info["annotationId"], "zotero:ANNOT001")

                # zotero_open_reader returns activeAnnotations in structuredContent
                opened = _rpc(
                    store,
                    "zotero_open_reader",
                    {"item_key": "PAPER001", "workspace_dir": str(workspace)},
                    req_id=16,
                )
                sc = opened["result"]["structuredContent"]
                self.assertIn("activeAnnotations", sc)
                ids = {a["id"] for a in sc["activeAnnotations"]["annotations"]}
                self.assertIn(ann_id, ids)
                self.assertIn("zotero:ANNOT001", ids)

                # Delete one thread via RPC
                del_thr = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "delete_thread",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "annotation_id": ann_id,
                        "thread_id": arch2_info["threadId"],
                    },
                    req_id=17,
                )
                del_thr_data = json.loads(del_thr["result"]["content"][0]["text"])
                self.assertTrue(del_thr_data["deleted"])
                self.assertEqual(len(del_thr_data["annotation"]["threads"]), 1)

                # Ensure idempotency of ensure_zotero_annotation_anchor and that zotero.sqlite was NEVER touched
                z_anchor = ensure_zotero_annotation_anchor(
                    store,
                    {"key": "PAPER001", "libraryID": 1, "citekey": arch1_info["citekey"]},
                    zotero_annotation_key="ANNOT001",
                    page=2,
                    workspace_dir=workspace,
                )
                self.assertFalse(z_anchor["created"])
                self.assertEqual(
                    (zotero_dir / "zotero.sqlite").stat().st_mtime_ns,
                    sqlite_mtime_before,
                )

                # Sanity check delete_annotation_thread direct helper on unknown thread returns False
                no_del = delete_annotation_thread(
                    store,
                    "PAPER001",
                    ann_id,
                    "thr_nonexistent",
                    citekey=arch1_info["citekey"],
                    workspace_dir=workspace,
                )
                self.assertFalse(no_del["deleted"])

                # 3. Auto-archive follow-up for the SAME (annotation_id, conversation_id) upserts in-place in both MD and JSON
                arch1_update = _rpc(
                    store,
                    "zotero_archive_paper_note",
                    {
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "question": "Why does experience replay stabilize training? (updated)",
                        "answer": "Updated conclusion: breaks temporal correlation AND improves sample reuse.",
                        "page": 4,
                        "attachment_label": "main",
                        "annotation_id": ann_id,
                        "conversation_id": "conv-1111-aaaa",
                        "conversation_title": "Replay stability discussion",
                        "code_links": ["src/trainer.py"],
                    },
                    req_id=18,
                )
                arch1_upd_info = json.loads(arch1_update["result"]["content"][0]["text"])
                self.assertEqual(arch1_upd_info["threadId"], first_thread_id)
                notes_after = json.loads(
                    _rpc(
                        store,
                        "zotero_get_project_notes",
                        {"workspace_dir": str(workspace), "item_key": "PAPER001"},
                        req_id=19,
                    )["result"]["content"][0]["text"]
                )
                matching_qa = [
                    q for q in notes_after["qaEntries"]
                    if q.get("annotationId") == ann_id and q.get("conversationId") == "conv-1111-aaaa"
                ]
                self.assertEqual(len(matching_qa), 1)
                self.assertIn("improves sample reuse", matching_qa[0]["body"])
            finally:
                store.close()

    def test_read_conversation_transcript_parses_user_and_assistant_turns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_data = Path(tmp)
            cid = "abcd1234-5678-90ef-1234-abcdef567890"
            logs_dir = app_data / "brain" / cid / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            lines = [
                json.dumps(
                    {
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": "2026-12-09T08:00:00Z",
                        "content": "<USER_REQUEST>\n[Zotero Paper Context]\nTitle: HALO\nAnnotation ID: ann_12345678\n\nExplain Eq. (1) clearly.\n</USER_REQUEST>",
                    }
                ),
                json.dumps(
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-09T08:00:02Z",
                        "tool_calls": [{"name": "read_file"}],
                    }
                ),
                json.dumps(
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-09T08:00:05Z",
                        "content": "Equation (1) defines the VQA head conditioned on memory and observation.",
                    }
                ),
            ]
            (logs_dir / "transcript.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = read_conversation_transcript(cid, app_data_dir=app_data)
            self.assertTrue(res["found"])
            self.assertEqual(len(res["turns"]), 2)
            self.assertEqual(res["turns"][0]["role"], "user")
            self.assertEqual(res["turns"][0]["text"], "Explain Eq. (1) clearly.")
            self.assertEqual(res["turns"][1]["role"], "assistant")
            self.assertIn("VQA head", res["turns"][1]["text"])

            # Invalid ID rejected
            with self.assertRaises(ValueError):
                read_conversation_transcript("../evil", app_data_dir=app_data)

    def test_list_all_papers_annotations_and_drawer_width_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zotero_dir = root / "zotero"
            zotero_dir.mkdir()
            build_mock_zotero_dir(zotero_dir)

            workspace = root / "multi_paper_ws"
            workspace.mkdir()
            plugin_data = root / "plugin_data"

            store = ZoteroStore(
                config={"dataDir": str(zotero_dir), "source": "test", "httpPort": 23119},
                plugin_data_dir=plugin_data,
            )
            try:
                # Paper 1 via RPC (exists in mock Zotero DB)
                p1_ann = _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "create",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "kind": "text",
                        "page": 1,
                        "rects": [[10, 20, 100, 40]],
                        "text": "Paper 1 highlight",
                    },
                    req_id=30,
                )
                ann1_id = json.loads(p1_ann["result"]["content"][0]["text"])["annotation"]["id"]
                _rpc(
                    store,
                    "zotero_app_annotations",
                    {
                        "action": "add_thread",
                        "workspace_dir": str(workspace),
                        "item_key": "PAPER001",
                        "annotation_id": ann1_id,
                        "title": "Thread on Paper 1",
                        "mode": "linked_chat",
                        "conversation_id": "conv-aaaa-1111",
                    },
                    req_id=31,
                )

                # Paper 2 directly via store helper (simulates a second annotated paper in project)
                item2 = {
                    "key": "PAPER002",
                    "libraryID": 1,
                    "citekey": "smith2026memory",
                    "title": "Long-Horizon Memory Agents",
                }
                p2_ann = create_local_annotation(
                    store,
                    item2,
                    kind="text",
                    page=3,
                    rects=[[30, 50, 200, 70]],
                    text="Paper 2 highlight",
                    workspace_dir=workspace,
                )
                add_annotation_thread(
                    store,
                    "PAPER002",
                    p2_ann["annotation"]["id"],
                    title="Thread A on Paper 2",
                    mode="linked_chat",
                    conversation_id="conv-bbbb-2222",
                    citekey="smith2026memory",
                    workspace_dir=workspace,
                )
                add_annotation_thread(
                    store,
                    "PAPER002",
                    p2_ann["annotation"]["id"],
                    title="Thread B on Paper 2",
                    mode="archived_qa",
                    answer="Answer B",
                    citekey="smith2026memory",
                    workspace_dir=workspace,
                )

                # RPC list_all aggregates across project papers
                all_proj_resp = _rpc(
                    store,
                    "zotero_app_annotations",
                    {"action": "list_all", "workspace_dir": str(workspace)},
                    req_id=32,
                )
                self.assertFalse(all_proj_resp["result"].get("isError", False))
                all_proj = json.loads(all_proj_resp["result"]["content"][0]["text"])
                self.assertEqual(all_proj["storageScope"], "project")
                self.assertEqual(all_proj["totalPapers"], 2)
                self.assertEqual(all_proj["totalAnnotations"], 2)
                self.assertEqual(all_proj["totalThreads"], 3)
                titles_by_key = {p["itemKey"]: p["title"] for p in all_proj["papers"]}
                self.assertEqual(titles_by_key["PAPER002"], "Long-Horizon Memory Agents")
                self.assertIn("PAPER001", titles_by_key)

                # Local fallback list_all when workspace_dir is None
                create_local_annotation(
                    store,
                    item2,
                    kind="text",
                    page=1,
                    rects=[[5, 5, 50, 20]],
                    text="Local-only note",
                    workspace_dir=None,
                )
                all_local = list_all_papers_annotations(store, workspace_dir=None)
                self.assertEqual(all_local["storageScope"], "local")
                self.assertEqual(all_local["totalPapers"], 1)
                self.assertEqual(all_local["papers"][0]["itemKey"], "PAPER002")

                # Persist & clamp rightDrawerWidth in reader state
                save_ok = _rpc(
                    store,
                    "zotero_app_save_state",
                    {"rightDrawerWidth": 520},
                    req_id=33,
                )
                self.assertEqual(
                    json.loads(save_ok["result"]["content"][0]["text"])["rightDrawerWidth"],
                    520,
                )
                save_clamped = _rpc(
                    store,
                    "zotero_app_save_state",
                    {"rightDrawerWidth": 120},
                    req_id=34,
                )
                self.assertEqual(
                    json.loads(save_clamped["result"]["content"][0]["text"])["rightDrawerWidth"],
                    240,
                )
                opened = _rpc(
                    store,
                    "zotero_open_reader",
                    {"workspace_dir": str(workspace)},
                    req_id=35,
                )
                self.assertEqual(
                    opened["result"]["structuredContent"]["state"]["rightDrawerWidth"],
                    240,
                )
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
