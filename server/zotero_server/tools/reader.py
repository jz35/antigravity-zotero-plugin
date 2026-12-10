"""MCP App interactive PDF reader entrypoint and App-Only helper tools."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from ..annotations_store import (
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
from ..constants import READER_RESOURCE_URI
from ..db import find_item_row
from ..store import ZoteroStore
from ..workspace_notes import read_project_paper_notes
from .items import tool_zotero_get_item, tool_zotero_list_items, tool_zotero_search_items
from .library import tool_zotero_list_collections, tool_zotero_list_libraries

_READER_META = {
    "ui": {
        "resourceUri": READER_RESOURCE_URI,
    },
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Zotero Reader"},
            {"type": "global", "title": "Zotero Reader"},
        ]
    },
}

_APP_ONLY_META = {
    "ui": {
        "visibility": ["app"],
    }
}


def _clamp_drawer_width(val: Any) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return 340
    return max(240, min(num, 960))


def _load_reader_state(store: ZoteroStore) -> dict[str, Any]:
    path = store.reader_state_path
    if not path.is_file():
        return {
            "openTabs": [],
            "activeTabKey": None,
            "activeWorkspace": None,
            "recentWorkspaces": [],
            "zoom": 1.15,
            "rightDrawerWidth": 340,
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "openTabs": data.get("openTabs") if isinstance(data.get("openTabs"), list) else [],
                "activeTabKey": data.get("activeTabKey"),
                "activeWorkspace": data.get("activeWorkspace"),
                "recentWorkspaces": data.get("recentWorkspaces") if isinstance(data.get("recentWorkspaces"), list) else [],
                "zoom": float(data.get("zoom", 1.15)),
                "rightDrawerWidth": _clamp_drawer_width(data.get("rightDrawerWidth", 340)),
            }
    except Exception:
        pass
    return {
        "openTabs": [],
        "activeTabKey": None,
        "activeWorkspace": None,
        "recentWorkspaces": [],
        "zoom": 1.15,
        "rightDrawerWidth": 340,
    }


def _save_reader_state(store: ZoteroStore, state: dict[str, Any]) -> dict[str, Any]:
    path = store.reader_state_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state


def discover_local_workspaces(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Discover recent and local project directories (git repos or folders with papers/) for dropdown selection."""
    seen: set[str] = set()
    results: list[dict[str, Any]] = []

    def add_candidate(p: Path, *, is_recent: bool = False) -> None:
        try:
            resolved = p.expanduser().resolve()
        except OSError:
            return
        if not resolved.is_dir():
            return
        key = str(resolved).lower() if sys.platform == "win32" else str(resolved)
        if key in seen:
            return
        seen.add(key)
        results.append(
            {
                "path": str(resolved),
                "name": resolved.name or str(resolved),
                "hasPapers": (resolved / "papers").is_dir(),
                "isRecent": is_recent,
            }
        )

    active_ws = state.get("activeWorkspace")
    if active_ws:
        add_candidate(Path(str(active_ws)), is_recent=True)
    for rw in state.get("recentWorkspaces") or []:
        if rw:
            add_candidate(Path(str(rw)), is_recent=True)

    # Scan parent directories of recent workspaces + common project roots
    scan_roots: list[Path] = []
    for item in list(results):
        parent = Path(item["path"]).parent
        if parent != Path(item["path"]) and parent not in scan_roots:
            scan_roots.append(parent)

    env_roots = os.environ.get("ZOTERO_WORKSPACES_ROOT", "").strip()
    if env_roots:
        for seg in env_roots.split(os.pathsep):
            if seg.strip():
                scan_roots.append(Path(seg.strip()).expanduser())

    home = Path.home()
    for default_root in (
        home / "Projects",
        home / "projects",
        home / "code",
        home / "workspace",
        home / "Documents" / "Projects",
        Path("D:/Projects"),
        Path("C:/Projects"),
        Path("E:/Projects"),
    ):
        if default_root.is_dir() and default_root not in scan_roots:
            scan_roots.append(default_root)

    for root in scan_roots:
        if len(results) >= 30:
            break
        try:
            entries = sorted(root.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            continue
        for child in entries:
            if len(results) >= 30:
                break
            if not child.is_dir() or child.name.startswith("."):
                continue
            if (child / ".git").exists() or (child / "papers").is_dir():
                add_candidate(child, is_recent=False)

    return results


def _open_native_folder_dialog(initial_dir: str | None = None) -> str | None:
    """Open an OS-native folder chooser dialog so the user never needs to type a path."""
    if sys.platform == "darwin":
        script = 'POSIX path of (choose folder with prompt "Select Experiment Project Folder")'
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
        out = (proc.stdout or "").strip()
        return out if proc.returncode == 0 and out else None

    # Prefer Python stdlib tkinter (cross-platform on Windows/Linux/macOS)
    tk_code = (
        "import sys, tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        "init = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None; "
        "p = filedialog.askdirectory(title='选择实验项目目录 (Select Project Folder)', initialdir=init); "
        "r.destroy(); print(p or '')"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", tk_code, initial_dir or ""],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        out = (proc.stdout or "").strip()
        if proc.returncode == 0:
            return out or None
    except Exception:
        pass

    if sys.platform.startswith("linux"):
        for cmd in (
            ["zenity", "--file-selection", "--directory", "--title=Select Project Folder"],
            ["kdialog", "--getexistingdirectory", initial_dir or str(Path.home())],
        ):
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                out = (proc.stdout or "").strip()
                if proc.returncode == 0 and out:
                    return out
            except FileNotFoundError:
                continue
    return None


def _pick_pdf_attachment(
    store: ZoteroStore,
    item_key: str,
    attachment_key: str | None = None,
    library_id: int | None = None,
) -> tuple[str, Path, str]:
    conn = store.connect()
    try:
        row = find_item_row(conn, item_key, int(library_id) if library_id is not None else None)
        iid = row["itemID"]
        cur = conn.cursor()
        cur.execute(
            """
            SELECT att_i.key, ia.linkMode, ia.contentType, ia.path
            FROM itemAttachments ia
            JOIN items att_i ON ia.itemID = att_i.itemID
            WHERE (ia.parentItemID = ? OR ia.itemID = ?)
              AND att_i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY CASE WHEN ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf' THEN 0 ELSE 1 END,
                     att_i.itemID ASC
            """,
            (iid, iid),
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    target_att = attachment_key.strip().upper() if attachment_key else None
    for r in rows:
        if target_att and str(r["key"]).upper() != target_att:
            continue
        f_path = store.resolve_attachment_path(r["key"], r["linkMode"], r["path"])
        if f_path and f_path.is_file():
            is_pdf = r["contentType"] == "application/pdf" or f_path.suffix.lower() == ".pdf"
            if is_pdf:
                return r["key"], f_path, f_path.name

    raise FileNotFoundError(
        f"No readable local PDF attachment found for item '{item_key}'"
        + (f" (attachment '{attachment_key}')" if attachment_key else "")
        + "."
    )


def tool_zotero_open_reader(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip() or None
    attachment_key = str(args.get("attachment_key", "")).strip() or None
    library_id = args.get("library_id")
    collection = str(args.get("collection", "")).strip() or None
    page_raw = args.get("page")
    page = max(1, int(page_raw)) if page_raw is not None else None
    workspace_dir = str(args.get("workspace_dir", "")).strip() or None

    state = _load_reader_state(store)
    if not workspace_dir and not state.get("activeWorkspace"):
        env_ws = (
            os.environ.get("ANTIGRAVITY_WORKSPACE_DIR", "").strip()
            or os.environ.get("WORKSPACE_DIR", "").strip()
        )
        if env_ws and Path(env_ws).is_dir():
            workspace_dir = env_ws

    if workspace_dir:
        resolved_ws = str(Path(workspace_dir).expanduser().resolve())
        state["activeWorkspace"] = resolved_ws
        recent = [w for w in state.get("recentWorkspaces", []) if w != resolved_ws]
        state["recentWorkspaces"] = [resolved_ws, *recent][:8]

    active_item: dict[str, Any] | None = None
    if item_key:
        active_item = tool_zotero_get_item(
            store,
            {
                "item_key": item_key,
                "library_id": library_id,
                "include_annotations": True,
            },
        )
        pdf_atts = [
            a for a in (active_item.get("attachments") or [])
            if a.get("fileExists") and (
                a.get("contentType") == "application/pdf" or str(a.get("filename") or "").lower().endswith(".pdf")
            )
        ]
        chosen_att = attachment_key or (pdf_atts[0]["attachmentKey"] if pdf_atts else None)
        tabs = [t for t in state.get("openTabs", []) if str(t.get("itemKey", "")).upper() != active_item["key"].upper()]
        existing_tab = next(
            (t for t in state.get("openTabs", []) if str(t.get("itemKey", "")).upper() == active_item["key"].upper()),
            None,
        )
        tab_entry = {
            "itemKey": active_item["key"],
            "libraryID": active_item["libraryID"],
            "title": active_item["title"],
            "citekey": active_item.get("citekey") or active_item["key"],
            "attachmentKey": chosen_att or (existing_tab.get("attachmentKey") if existing_tab else None),
            "page": page or (existing_tab.get("page") if existing_tab else 1),
        }
        state["openTabs"] = [tab_entry, *tabs][:12]
        state["activeTabKey"] = active_item["key"]
    elif state.get("activeTabKey"):
        try:
            active_tab = next(
                (t for t in state.get("openTabs", []) if t.get("itemKey") == state["activeTabKey"]),
                None,
            )
            active_item = tool_zotero_get_item(
                store,
                {
                    "item_key": state["activeTabKey"],
                    "library_id": active_tab.get("libraryID") if active_tab else None,
                    "include_annotations": True,
                },
            )
        except Exception:
            active_item = None

    _save_reader_state(store, state)

    libraries = tool_zotero_list_libraries(store, {})["libraries"]
    collections = tool_zotero_list_collections(store, {})["collections"]
    initial_items = tool_zotero_list_items(
        store,
        {
            "library_id": library_id,
            "collection": collection,
            "limit": 40,
        },
    )

    active_notes: dict[str, Any] | None = None
    active_annotations: dict[str, Any] | None = None
    active_ws = state.get("activeWorkspace")
    if active_ws and active_item:
        try:
            active_notes = read_project_paper_notes(active_ws, item_key=active_item["key"], citekey=active_item.get("citekey"))
        except Exception:
            active_notes = None
    if active_item:
        try:
            active_annotations = load_paper_annotations(
                store,
                active_item["key"],
                citekey=active_item.get("citekey"),
                workspace_dir=active_ws,
            )
        except Exception:
            active_annotations = None

    structured = {
        "libraries": libraries,
        "collections": collections,
        "initialItems": initial_items,
        "selectedCollection": collection,
        "state": state,
        "availableWorkspaces": discover_local_workspaces(state),
        "activeItem": active_item,
        "targetPage": page,
        "targetAttachmentKey": attachment_key,
        "activeProjectNotes": active_notes,
        "activeAnnotations": active_annotations,
    }

    if active_item:
        summary_msg = (
            f"Opened '{active_item['title']}' (key={active_item['key']}, citekey={active_item.get('citekey')}) "
            f"in Zotero Reader"
            + (f" at page {page}" if page else "")
            + (f" (workspace: {active_ws})" if active_ws else "")
            + "."
        )
    else:
        summary_msg = (
            f"Opened Zotero Reader with {len(libraries)} libraries and {len(collections)} collections."
        )

    return {
        "_mcp_result": True,
        "content": [{"type": "text", "text": summary_msg}],
        "structuredContent": structured,
    }


def tool_zotero_app_get_pdf_chunk(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    item_key = str(args.get("item_key", "")).strip()
    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")
    attachment_key = str(args.get("attachment_key", "")).strip() or None
    library_id = args.get("library_id")
    offset = max(0, int(args.get("offset", 0)))
    length = max(16384, min(int(args.get("length", 524288)), 786432))

    chosen_att_key, pdf_path, filename = _pick_pdf_attachment(store, item_key, attachment_key, library_id)
    total_bytes = pdf_path.stat().st_size
    with pdf_path.open("rb") as fh:
        fh.seek(offset)
        chunk = fh.read(length)

    bytes_read = len(chunk)
    return {
        "itemKey": item_key,
        "attachmentKey": chosen_att_key,
        "filename": filename,
        "totalBytes": total_bytes,
        "offset": offset,
        "bytesRead": bytes_read,
        "hasMore": (offset + bytes_read) < total_bytes,
        "base64": base64.b64encode(chunk).decode("ascii"),
    }


def tool_zotero_app_stage_crop(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    raw_b64 = str(args.get("png_base64", "")).strip()
    if not raw_b64:
        raise ValueError("Parameter 'png_base64' is required.")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]

    item_key = re.sub(r"[^a-zA-Z0-9_-]", "", str(args.get("item_key", "paper"))) or "paper"
    att_label = re.sub(r"[^a-zA-Z0-9_-]", "", str(args.get("attachment_label", "main"))) or "main"
    page = max(1, int(args.get("page", 1)))

    png_bytes = base64.b64decode(raw_b64)
    if len(png_bytes) > 8 * 1024 * 1024:
        raise ValueError("Cropped image exceeds 8 MiB limit.")

    crop_id = f"{item_key}_{att_label}_p{page}_{uuid.uuid4().hex[:8]}.png"
    crop_path = store.tmp_crops_dir / crop_id
    crop_path.write_bytes(png_bytes)

    return {
        "cropId": crop_id,
        "cropPath": str(crop_path),
        "cropUri": crop_path.as_uri(),
        "sizeBytes": len(png_bytes),
    }


def tool_zotero_app_save_state(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    state = _load_reader_state(store)
    if isinstance(args.get("openTabs"), list):
        state["openTabs"] = args["openTabs"][:12]
    if "activeTabKey" in args:
        state["activeTabKey"] = args["activeTabKey"]
    if "activeWorkspace" in args and args["activeWorkspace"]:
        resolved = str(Path(str(args["activeWorkspace"])).expanduser().resolve())
        state["activeWorkspace"] = resolved
        recent = [w for w in state.get("recentWorkspaces", []) if w != resolved]
        state["recentWorkspaces"] = [resolved, *recent][:8]
    if "zoom" in args and args["zoom"] is not None:
        state["zoom"] = max(0.5, min(float(args["zoom"]), 3.0))
    if "rightDrawerWidth" in args and args["rightDrawerWidth"] is not None:
        state["rightDrawerWidth"] = _clamp_drawer_width(args["rightDrawerWidth"])
    return _save_reader_state(store, state)


def tool_zotero_app_browse(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    action = str(args.get("action", "list")).strip()
    if action == "search":
        return tool_zotero_search_items(
            store,
            {
                "query": str(args.get("query", "")).strip(),
                "search_fulltext": bool(args.get("search_fulltext", False)),
                "library_id": args.get("library_id"),
                "collection": args.get("collection"),
                "limit": int(args.get("limit", 30)),
            },
        )
    if action == "item":
        return tool_zotero_get_item(
            store,
            {
                "item_key": str(args.get("item_key", "")).strip(),
                "library_id": args.get("library_id"),
                "include_annotations": True,
            },
        )
    return tool_zotero_list_items(
        store,
        {
            "library_id": args.get("library_id"),
            "collection": args.get("collection"),
            "sort_by": args.get("sort_by", "dateModified"),
            "limit": int(args.get("limit", 40)),
            "offset": int(args.get("offset", 0)),
        },
    )


def tool_zotero_app_list_workspaces(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    state = _load_reader_state(store)
    return {
        "activeWorkspace": state.get("activeWorkspace"),
        "workspaces": discover_local_workspaces(state),
    }


def tool_zotero_app_pick_workspace(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    state = _load_reader_state(store)
    initial_dir = state.get("activeWorkspace") or (
        str(Path(state["recentWorkspaces"][0]).parent) if state.get("recentWorkspaces") else None
    )
    selected = _open_native_folder_dialog(initial_dir)
    if not selected:
        return {"cancelled": True, "activeWorkspace": state.get("activeWorkspace")}
    resolved = str(Path(selected).expanduser().resolve())
    state["activeWorkspace"] = resolved
    recent = [w for w in state.get("recentWorkspaces", []) if w != resolved]
    state["recentWorkspaces"] = [resolved, *recent][:8]
    _save_reader_state(store, state)
    return {
        "cancelled": False,
        "activeWorkspace": resolved,
        "workspaces": discover_local_workspaces(state),
    }


def tool_zotero_app_get_crop_preview(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    workspace_dir = str(args.get("workspace_dir", "")).strip()
    rel_path = str(args.get("rel_path", "")).strip()
    if not workspace_dir or not rel_path:
        raise ValueError("Parameters 'workspace_dir' and 'rel_path' are required.")
    assets_root = (Path(workspace_dir).expanduser().resolve() / "papers" / "assets").resolve()
    target = (Path(workspace_dir).expanduser().resolve() / "papers" / rel_path).resolve()
    if assets_root not in target.parents:
        raise ValueError("Access denied: preview path must reside within papers/assets/.")
    if not target.is_file():
        raise FileNotFoundError(f"Crop asset not found: {rel_path}")
    data_b64 = base64.b64encode(target.read_bytes()).decode("ascii")
    return {
        "relPath": rel_path,
        "dataUrl": f"data:image/png;base64,{data_b64}",
    }


def _resolve_staged_crop(store: ZoteroStore, crop_path: str | None, crop_id: str | None) -> Path | None:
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


def tool_zotero_app_annotations(store: ZoteroStore, args: dict[str, Any]) -> dict[str, Any]:
    action = str(args.get("action", "list")).strip()
    workspace_dir = str(args.get("workspace_dir", "")).strip() or None
    item_key = str(args.get("item_key", "")).strip()
    citekey = str(args.get("citekey", "")).strip() or None
    library_id = args.get("library_id")

    if action == "crop_preview":
        rel_path = str(args.get("rel_path", "")).strip()
        return get_annotation_crop_preview(store, rel_path, workspace_dir=workspace_dir)

    if action == "read_transcript":
        conv_id = str(args.get("conversation_id", "")).strip()
        return read_conversation_transcript(conv_id)

    if action == "list_all":
        res = list_all_papers_annotations(store, workspace_dir=workspace_dir)
        for p in res.get("papers") or []:
            if not p.get("title") or p.get("title") == p.get("citekey"):
                try:
                    detail = tool_zotero_get_item(
                        store,
                        {
                            "item_key": p["itemKey"],
                            "library_id": p.get("libraryID"),
                            "include_annotations": False,
                        },
                    )
                    if detail.get("title"):
                        p["title"] = detail["title"]
                except Exception:
                    pass
        return res

    if not item_key:
        raise ValueError("Parameter 'item_key' is required.")

    if action == "list":
        return load_paper_annotations(store, item_key, citekey=citekey, workspace_dir=workspace_dir)

    if action == "create":
        item_detail = tool_zotero_get_item(
            store,
            {"item_key": item_key, "library_id": library_id, "include_annotations": False},
        )
        kind = str(args.get("kind", "text")).strip()
        page = int(args.get("page", 1))
        rects = args.get("rects") if isinstance(args.get("rects"), list) else []
        crop_src = _resolve_staged_crop(
            store,
            str(args.get("crop_path", "")).strip() or None,
            str(args.get("crop_id", "")).strip() or None,
        )
        return create_local_annotation(
            store,
            item_detail,
            kind=kind,
            page=page,
            rects=rects,
            color=str(args.get("color") or "#ffd400"),
            attachment_key=str(args.get("attachment_key", "")).strip() or None,
            attachment_label=str(args.get("attachment_label") or "main"),
            text=args.get("text"),
            comment=args.get("comment"),
            crop_src_path=crop_src,
            workspace_dir=workspace_dir,
        )

    if action == "ensure_zotero":
        item_detail = tool_zotero_get_item(
            store,
            {"item_key": item_key, "library_id": library_id, "include_annotations": False},
        )
        z_key = str(args.get("zotero_annotation_key", "")).strip()
        page = int(args.get("page", 1))
        rects = args.get("rects") if isinstance(args.get("rects"), list) else None
        return ensure_zotero_annotation_anchor(
            store,
            item_detail,
            zotero_annotation_key=z_key,
            page=page,
            attachment_key=str(args.get("attachment_key", "")).strip() or None,
            attachment_label=str(args.get("attachment_label") or "main"),
            text=args.get("text"),
            comment=args.get("comment"),
            color=str(args.get("color") or "#ffd400"),
            rects=rects,
            workspace_dir=workspace_dir,
        )

    if action == "update":
        ann_id = str(args.get("annotation_id", "")).strip()
        if not ann_id:
            raise ValueError("Parameter 'annotation_id' is required.")
        return update_annotation(
            store,
            item_key,
            ann_id,
            color=args.get("color"),
            comment=args.get("comment"),
            citekey=citekey,
            workspace_dir=workspace_dir,
        )

    if action == "delete":
        ann_id = str(args.get("annotation_id", "")).strip()
        if not ann_id:
            raise ValueError("Parameter 'annotation_id' is required.")
        return delete_annotation(
            store,
            item_key,
            ann_id,
            citekey=citekey,
            workspace_dir=workspace_dir,
        )

    if action == "add_thread":
        ann_id = str(args.get("annotation_id", "")).strip()
        if not ann_id:
            raise ValueError("Parameter 'annotation_id' is required.")
        raw_links = args.get("code_links")
        code_links = [str(x) for x in raw_links] if isinstance(raw_links, list) else None
        return add_annotation_thread(
            store,
            item_key,
            ann_id,
            title=str(args.get("title") or "关联对话"),
            mode=str(args.get("mode") or "linked_chat"),
            conversation_id=args.get("conversation_id"),
            conversation_title=args.get("conversation_title"),
            answer=args.get("answer"),
            code_links=code_links,
            citekey=citekey,
            workspace_dir=workspace_dir,
            upsert_linked_chat=bool(args.get("upsert_linked_chat", False)),
        )

    if action == "delete_thread":
        ann_id = str(args.get("annotation_id", "")).strip()
        thread_id = str(args.get("thread_id", "")).strip()
        if not ann_id or not thread_id:
            raise ValueError("Parameters 'annotation_id' and 'thread_id' are required.")
        return delete_annotation_thread(
            store,
            item_key,
            ann_id,
            thread_id,
            citekey=citekey,
            workspace_dir=workspace_dir,
        )

    raise ValueError(f"Unsupported annotations action: {action}")


TOOL_DEFS: dict[str, dict[str, Any]] = {
    "zotero_open_reader": {
        "name": "zotero_open_reader",
        "title": "Zotero Reader",
        "description": (
            "Open the interactive Zotero PDF Reader in the Antigravity side pane (aux_pane) or global view. "
            "Supports opening with no arguments to browse libraries, or passing item_key/page/workspace_dir "
            "to jump directly to a specific paper and page linked to the current project."
        ),
        "_meta": _READER_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {
                    "type": "string",
                    "description": "Optional 8-character Zotero item key to open immediately.",
                },
                "attachment_key": {
                    "type": "string",
                    "description": "Optional attachment key when opening a specific PDF (e.g., supplementary).",
                },
                "page": {
                    "type": "integer",
                    "description": "Optional 1-based page number to jump to.",
                },
                "library_id": {
                    "type": "integer",
                    "description": "Optional library ID filter.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection name or key to focus in the library drawer.",
                },
                "workspace_dir": {
                    "type": "string",
                    "description": "Optional absolute path of the current project workspace root to bind papers/ notes.",
                },
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_open_reader,
    },
    "zotero_app_get_pdf_chunk": {
        "name": "zotero_app_get_pdf_chunk",
        "description": "App-only tool: stream a base64 chunk of a local Zotero PDF attachment.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "attachment_key": {"type": "string"},
                "library_id": {"type": "integer"},
                "offset": {"type": "integer"},
                "length": {"type": "integer"},
            },
            "required": ["item_key"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_get_pdf_chunk,
    },
    "zotero_app_stage_crop": {
        "name": "zotero_app_stage_crop",
        "description": "App-only tool: save a cropped PDF region PNG to temporary plugin storage for multimodal Q&A.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "png_base64": {"type": "string"},
                "item_key": {"type": "string"},
                "attachment_label": {"type": "string"},
                "page": {"type": "integer"},
            },
            "required": ["png_base64"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_stage_crop,
    },
    "zotero_app_save_state": {
        "name": "zotero_app_save_state",
        "description": "App-only tool: persist open reader tabs, zoom level, and active project workspace.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "openTabs": {"type": "array"},
                "activeTabKey": {"type": ["string", "null"]},
                "activeWorkspace": {"type": ["string", "null"]},
                "zoom": {"type": "number"},
                "rightDrawerWidth": {"type": "number"},
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_save_state,
    },
    "zotero_app_browse": {
        "name": "zotero_app_browse",
        "description": "App-only tool: list, search, or load item details inside the Zotero Reader drawer.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "search", "item"]},
                "library_id": {"type": "integer"},
                "collection": {"type": "string"},
                "query": {"type": "string"},
                "search_fulltext": {"type": "boolean"},
                "item_key": {"type": "string"},
                "sort_by": {"type": "string"},
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
            },
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_browse,
    },
    "zotero_app_get_crop_preview": {
        "name": "zotero_app_get_crop_preview",
        "description": "App-only tool: read an archived crop PNG from workspace/papers/assets/ as a data URL.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {"type": "string"},
                "rel_path": {"type": "string"},
            },
            "required": ["workspace_dir", "rel_path"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_get_crop_preview,
    },
    "zotero_app_list_workspaces": {
        "name": "zotero_app_list_workspaces",
        "description": "App-only tool: list recent and discovered local project workspaces for selection.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_list_workspaces,
    },
    "zotero_app_pick_workspace": {
        "name": "zotero_app_pick_workspace",
        "description": "App-only tool: open a native folder picker dialog to choose a project workspace.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_pick_workspace,
    },
    "zotero_app_annotations": {
        "name": "zotero_app_annotations",
        "description": "App-only tool: manage sidecar PDF annotations (highlights/crops) and linked conversation threads.",
        "_meta": _APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "list",
                        "list_all",
                        "create",
                        "ensure_zotero",
                        "update",
                        "delete",
                        "add_thread",
                        "delete_thread",
                        "crop_preview",
                        "read_transcript",
                    ],
                },
                "workspace_dir": {"type": ["string", "null"]},
                "item_key": {"type": "string"},
                "citekey": {"type": ["string", "null"]},
                "library_id": {"type": ["integer", "null"]},
                "annotation_id": {"type": "string"},
                "zotero_annotation_key": {"type": "string"},
                "kind": {"type": "string", "enum": ["text", "crop"]},
                "page": {"type": "integer"},
                "rects": {"type": "array"},
                "color": {"type": ["string", "null"]},
                "attachment_key": {"type": ["string", "null"]},
                "attachment_label": {"type": ["string", "null"]},
                "text": {"type": ["string", "null"]},
                "comment": {"type": ["string", "null"]},
                "crop_path": {"type": ["string", "null"]},
                "crop_id": {"type": ["string", "null"]},
                "rel_path": {"type": "string"},
                "thread_id": {"type": "string"},
                "title": {"type": "string"},
                "mode": {"type": "string", "enum": ["archived_qa", "linked_chat"]},
                "conversation_id": {"type": ["string", "null"]},
                "conversation_title": {"type": ["string", "null"]},
                "answer": {"type": ["string", "null"]},
                "code_links": {"type": ["array", "null"]},
                "upsert_linked_chat": {"type": "boolean"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "handler": tool_zotero_app_annotations,
    },
}
