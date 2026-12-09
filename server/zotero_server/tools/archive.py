"""MCP tools for archiving paper Q&As, summaries, and experiment records into the active project's papers/ directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..annotations_store import (
    add_annotation_thread,
    ensure_zotero_annotation_anchor,
    load_paper_annotations,
)
from ..store import ZoteroStore
from ..workspace_notes import archive_paper_note, read_project_paper_notes
from .items import tool_zotero_get_item
from .reader import _load_reader_state, _save_reader_state


def _resolve_crop_source(store: ZoteroStore, crop_path: str | None, crop_id: str | None) -> Path | None:
    if crop_path:
        p = Path(crop_path).expanduser()
        if p.is_file():
            return p
    if crop_id:
        safe_id = Path(str(crop_id)).name
        cand = store.tmp_crops_dir / safe_id
        if cand.is_file():
            return cand
        if not safe_id.endswith(".png"):
            cand_png = store.tmp_crops_dir / f"{safe_id}.png"
            if cand_png.is_file():
                return cand_png
    return None


def tool_zotero_archive_paper_note(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    workspace_dir = str(args.get("workspace_dir", "")).strip()
    if not workspace_dir:
        raise ValueError("Parameter 'workspace_dir' (absolute path to the current project root) is required.")
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")

    annotation_id = str(args.get("annotation_id", "")).strip() or None
    conversation_id = str(args.get("conversation_id", "")).strip() or None
    conversation_title = str(args.get("conversation_title", "")).strip() or None

    library_id = args.get("library_id")
    item_detail = tool_zotero_get_item(
        store,
        {
            "item_key": item_key,
            "library_id": library_id,
            "include_annotations": bool(annotation_id and annotation_id.lower().startswith("zotero:")),
        },
    )

    attachment_key = str(args.get("attachment_key", "")).strip().upper() or None
    attachment_label = str(args.get("attachment_label", "")).strip() or None
    if attachment_key and not attachment_label:
        for att in item_detail.get("attachments") or []:
            if str(att.get("attachmentKey", "")).upper() == attachment_key:
                attachment_label = att.get("label") or "main"
                break

    page_raw = args.get("page")
    page = int(page_raw) if page_raw is not None else None

    crop_src = _resolve_crop_source(
        store,
        str(args.get("crop_path", "")).strip() or None,
        str(args.get("crop_id", "")).strip() or None,
    )

    raw_links = args.get("code_links")
    code_links = [str(x) for x in raw_links] if isinstance(raw_links, list) else []

    result = archive_paper_note(
        workspace_dir=workspace_dir,
        item_detail=item_detail,
        question=args.get("question"),
        answer=args.get("answer"),
        excerpt=args.get("excerpt"),
        page=page,
        attachment_label=attachment_label,
        crop_src_path=crop_src,
        summary_bullet=args.get("summary_bullet"),
        experiment_note=args.get("experiment_note"),
        code_links=code_links,
        one_line_summary=args.get("one_line_summary"),
        annotation_id=annotation_id,
        conversation_id=conversation_id,
        conversation_title=conversation_title,
    )

    if annotation_id:
        try:
            ann_id_actual = annotation_id
            if annotation_id.lower().startswith("zotero:"):
                z_key = annotation_id.split(":", 1)[1].strip().upper()
                ann_id_actual = f"zotero:{z_key}"
                z_match = next(
                    (
                        a
                        for a in (item_detail.get("annotations") or [])
                        if str(a.get("annotationKey", "")).upper() == z_key
                    ),
                    None,
                )
                z_page = page
                if z_page is None and z_match:
                    pos_idx = (z_match.get("position") or {}).get("pageIndex")
                    if isinstance(pos_idx, int):
                        z_page = pos_idx + 1
                    elif str(z_match.get("pageLabel") or "").isdigit():
                        z_page = int(z_match["pageLabel"])
                z_att_key = attachment_key or (z_match.get("attachmentKey") if z_match else None)
                z_att_lbl = attachment_label or "main"
                if z_att_key and not attachment_label:
                    for att in item_detail.get("attachments") or []:
                        if str(att.get("attachmentKey", "")).upper() == str(z_att_key).upper():
                            z_att_lbl = att.get("label") or "main"
                            break
                ensure_zotero_annotation_anchor(
                    store,
                    item_detail,
                    zotero_annotation_key=z_key,
                    page=z_page or 1,
                    attachment_key=z_att_key,
                    attachment_label=z_att_lbl,
                    text=(z_match.get("text") if z_match else None) or args.get("excerpt"),
                    comment=z_match.get("comment") if z_match else None,
                    color=(z_match.get("color") if z_match else None) or "#ffd400",
                    rects=(z_match.get("position") or {}).get("rects") if z_match else None,
                    workspace_dir=workspace_dir,
                )

            thr_res = add_annotation_thread(
                store,
                item_key=item_detail["key"],
                annotation_id=ann_id_actual,
                title=str(args.get("question") or conversation_title or "精读笔记").strip(),
                mode="archived_qa",
                conversation_id=conversation_id,
                conversation_title=conversation_title,
                answer=args.get("answer"),
                code_links=code_links,
                citekey=result.get("citekey"),
                workspace_dir=workspace_dir,
                upsert_linked_chat=True,
            )
            result["annotationId"] = ann_id_actual
            result["threadId"] = thr_res["thread"]["threadId"]
        except KeyError:
            pass

    try:
        resolved_ws = str(Path(workspace_dir).expanduser().resolve())
        st = _load_reader_state(store)
        st["activeWorkspace"] = resolved_ws
        st["recentWorkspaces"] = [resolved_ws, *[w for w in st.get("recentWorkspaces", []) if w != resolved_ws]][:8]
        _save_reader_state(store, st)
    except Exception:
        pass
    return result


def tool_zotero_get_project_notes(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    workspace_dir = str(args.get("workspace_dir", "")).strip()
    if not workspace_dir:
        raise ValueError("Parameter 'workspace_dir' is required.")
    item_key = str(args.get("item_key", "")).strip() or None
    citekey = str(args.get("citekey", "")).strip() or None
    res = read_project_paper_notes(workspace_dir=workspace_dir, item_key=item_key, citekey=citekey)
    if item_key or citekey:
        resolved_key = str(res.get("zoteroKey") or item_key or "").strip()
        resolved_ck = str(res.get("citekey") or citekey or "").strip() or None
        if resolved_key:
            try:
                ann_payload = load_paper_annotations(
                    store,
                    resolved_key,
                    citekey=resolved_ck,
                    workspace_dir=workspace_dir,
                )
                res["annotations"] = ann_payload.get("annotations", [])
            except Exception:
                res["annotations"] = []
    return res


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_archive_paper_note": {
        "name": "zotero_archive_paper_note",
        "title": "Archive Paper Q&A to Project",
        "description": (
            "Save a paper Q&A entry, hyperparameter summary bullet, or experiment reproduction record into "
            "<workspace_dir>/papers/<citekey>.md, copying any referenced PDF crop PNG into papers/assets/<citekey>/ "
            "and automatically updating papers/INDEX.md and papers/references.bib."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {
                    "type": "string",
                    "description": "Absolute path of the current experiment project workspace root.",
                },
                "item_key": {
                    "type": "string",
                    "description": "8-character Zotero item key of the paper.",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional Zotero library ID.",
                },
                "question": {
                    "type": "string",
                    "description": "Concise question title for the archived Q&A entry.",
                },
                "answer": {
                    "type": "string",
                    "description": "Distilled Markdown answer/conclusion to archive.",
                },
                "excerpt": {
                    "type": "string",
                    "description": "Optional verbatim quote or selected PDF text anchored to this Q&A.",
                },
                "page": {
                    "type": "integer",
                    "description": "Optional 1-based PDF page number for click-to-jump anchoring.",
                },
                "attachment_key": {
                    "type": "string",
                    "description": "Optional attachment key when the paper has multiple PDFs (main vs supplementary).",
                },
                "attachment_label": {
                    "type": "string",
                    "description": "Optional short attachment label (e.g., 'main', 'supp', 'appendix').",
                },
                "crop_path": {
                    "type": "string",
                    "description": "Optional local path to a staged PNG crop from the PDF reader to copy into papers/assets/<citekey>/.",
                },
                "crop_id": {
                    "type": "string",
                    "description": "Optional staged crop ID filename inside the plugin temporary crops folder.",
                },
                "summary_bullet": {
                    "type": "string",
                    "description": "Optional key takeaway or hyperparameter bullet to append to Section 1 (Summary & Hyperparameters).",
                },
                "experiment_note": {
                    "type": "string",
                    "description": "Optional experiment reproduction finding or comparison note to append to Section 2 (Experiments & Code Links).",
                },
                "code_links": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of related workspace code file paths (e.g., ['src/models/attention.py']).",
                },
                "one_line_summary": {
                    "type": "string",
                    "description": "Optional short one-line summary for papers/INDEX.md.",
                },
                "annotation_id": {
                    "type": "string",
                    "description": "Optional PDF annotation ID (e.g., 'ann_1234abcd' or 'zotero:ABCD1234') to bind this Q&A as a thread on that highlight/crop.",
                },
                "conversation_id": {
                    "type": "string",
                    "description": "Optional Antigravity conversation ID to create a clickable conversation://<id> entry link.",
                },
                "conversation_title": {
                    "type": "string",
                    "description": "Optional human-readable title for the linked Antigravity conversation.",
                },
            },
            "required": ["workspace_dir", "item_key"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_archive_paper_note,
    },
    "zotero_get_project_notes": {
        "name": "zotero_get_project_notes",
        "title": "Read Project Paper Notes",
        "description": (
            "Read archived paper reading notes, hyperparameter summaries, and experiment records from "
            "<workspace_dir>/papers/ for either a specific paper (by item_key or citekey) or the full project index."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {
                    "type": "string",
                    "description": "Absolute path of the current project workspace root.",
                },
                "item_key": {
                    "type": "string",
                    "description": "Optional Zotero item key to load notes for one paper.",
                },
                "citekey": {
                    "type": "string",
                    "description": "Optional citekey (filename stem without .md) to load notes for one paper.",
                },
            },
            "required": ["workspace_dir"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_get_project_notes,
    },
}
