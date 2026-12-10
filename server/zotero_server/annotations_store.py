"""Sidecar storage for PDF annotations (highlights/crops) and linked conversation threads.

Supports dual-layer persistence without ever modifying Zotero's SQLite database:
1. Project-scoped (when workspace_dir is provided):
   - <workspace>/papers/annotations/<citekey>.json
   - <workspace>/papers/assets/<citekey>/<att_label>-p<page>-ann-<nn>.png
2. Local fallback (when workspace_dir is omitted/empty):
   - <plugin_data_dir>/annotations/<item_key>.json
   - <plugin_data_dir>/annotations/assets/<item_key>/<att_label>-p<page>-ann-<nn>.png
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .bibtex import get_or_make_citekey, sanitize_citekey
from .store import ZoteroStore
from .workspace_notes import resolve_paper_note_path

ANNOTATION_COLORS = (
    "#ffd400",
    "#5fb236",
    "#2ea8e5",
    "#a28ae5",
    "#ff6666",
)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _clean_workspace(workspace_dir: str | Path | None) -> Path | None:
    if not workspace_dir:
        return None
    raw = str(workspace_dir).strip()
    if not raw:
        return None
    ws = Path(raw).expanduser().resolve()
    if not ws.exists() or not ws.is_dir():
        raise FileNotFoundError(f"Workspace directory does not exist: {ws}")
    return ws


def _resolve_storage_paths(
    store: ZoteroStore,
    *,
    item_key: str,
    citekey: str | None = None,
    item_detail: dict[str, Any] | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Resolve JSON path, assets root, crop subdir, and canonical citekey."""
    norm_key = str(item_key or (item_detail or {}).get("key") or "").strip().upper()
    if not norm_key:
        raise ValueError("item_key is required.")

    ws = _clean_workspace(workspace_dir)
    if ws is not None:
        pdir = ws / "papers"
        if item_detail is not None:
            resolved_ck, _, _ = resolve_paper_note_path(ws, item_detail)
        elif citekey and citekey.strip():
            resolved_ck = sanitize_citekey(citekey.strip())
        else:
            # Try scanning existing annotation JSON files for matching itemKey
            resolved_ck = ""
            ann_dir = pdir / "annotations"
            if ann_dir.is_dir():
                for jf in sorted(ann_dir.glob("*.json")):
                    try:
                        data = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
                        if str(data.get("itemKey") or "").strip().upper() == norm_key:
                            resolved_ck = str(data.get("citekey") or jf.stem)
                            break
                    except Exception:
                        continue
            if not resolved_ck:
                resolved_ck = sanitize_citekey(norm_key)

        json_path = pdir / "annotations" / f"{resolved_ck}.json"
        assets_root = (pdir / "assets").resolve()
        crop_dir = pdir / "assets" / resolved_ck
        crop_rel_prefix = f"assets/{resolved_ck}"
        return {
            "scope": "project",
            "itemKey": norm_key,
            "citekey": resolved_ck,
            "jsonPath": json_path,
            "assetsRoot": assets_root,
            "cropDir": crop_dir,
            "cropRelPrefix": crop_rel_prefix,
        }

    resolved_ck = sanitize_citekey(
        citekey.strip()
        if citekey and citekey.strip()
        else (
            str((item_detail or {}).get("citekey") or "")
            or (get_or_make_citekey(item_detail) if item_detail else norm_key)
        )
    )
    local_root = store.plugin_data_dir / "annotations"
    json_path = local_root / f"{norm_key}.json"
    assets_root = (local_root / "assets").resolve()
    crop_dir = local_root / "assets" / norm_key
    crop_rel_prefix = f"assets/{norm_key}"
    return {
        "scope": "local",
        "itemKey": norm_key,
        "citekey": resolved_ck,
        "jsonPath": json_path,
        "assetsRoot": assets_root,
        "cropDir": crop_dir,
        "cropRelPrefix": crop_rel_prefix,
    }


def _read_store_doc(paths: dict[str, Any], library_id: int | None = None) -> dict[str, Any]:
    json_path: Path = paths["jsonPath"]
    if json_path.is_file():
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                anns = raw.get("annotations")
                return {
                    "version": int(raw.get("version", 1)),
                    "itemKey": str(raw.get("itemKey") or paths["itemKey"]).upper(),
                    "citekey": str(raw.get("citekey") or paths["citekey"]),
                    "title": raw.get("title"),
                    "libraryID": raw.get("libraryID", library_id),
                    "updatedAt": raw.get("updatedAt") or _now_iso(),
                    "annotations": anns if isinstance(anns, list) else [],
                }
        except Exception:
            pass

    return {
        "version": 1,
        "itemKey": paths["itemKey"],
        "citekey": paths["citekey"],
        "title": None,
        "libraryID": library_id,
        "updatedAt": _now_iso(),
        "annotations": [],
    }


def _write_store_doc(paths: dict[str, Any], doc: dict[str, Any]) -> None:
    json_path: Path = paths["jsonPath"]
    json_path.parent.mkdir(parents=True, exist_ok=True)
    doc["updatedAt"] = _now_iso()
    json_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _hydrate_annotation(ann: dict[str, Any], paths: dict[str, Any]) -> dict[str, Any]:
    item = dict(ann)
    rel = item.get("cropRelPath")
    if rel and isinstance(rel, str):
        base_parent = paths["assetsRoot"].parent
        candidate = (base_parent / rel).resolve()
        if paths["assetsRoot"] in candidate.parents and candidate.is_file():
            item["cropAbsPath"] = str(candidate)
        else:
            item["cropAbsPath"] = None
    else:
        item["cropAbsPath"] = None
    if not isinstance(item.get("threads"), list):
        item["threads"] = []
    return item


def _build_payload(paths: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    hydrated = [_hydrate_annotation(a, paths) for a in (doc.get("annotations") or [])]
    return {
        "storageScope": paths["scope"],
        "filePath": str(paths["jsonPath"]),
        "itemKey": doc["itemKey"],
        "citekey": doc["citekey"],
        "annotations": hydrated,
    }


def _normalize_rects(rects: list[Any] | None) -> list[list[float]]:
    out: list[list[float]] = []
    if not isinstance(rects, list):
        return out
    for r in rects:
        if isinstance(r, (list, tuple)) and len(r) == 4:
            try:
                x1, y1, x2, y2 = float(r[0]), float(r[1]), float(r[2]), float(r[3])
            except (TypeError, ValueError):
                continue
            out.append([min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)])
    return out


def _promote_crop_image(
    paths: dict[str, Any],
    crop_src_path: Path,
    *,
    attachment_label: str,
    page: int,
) -> str:
    crop_dir: Path = paths["cropDir"]
    crop_dir.mkdir(parents=True, exist_ok=True)
    safe_lbl = re.sub(r"[^a-zA-Z0-9_-]", "", attachment_label or "main") or "main"
    prefix = f"{safe_lbl}-p{page}-ann-"
    existing_nums: list[int] = []
    for f in crop_dir.glob(f"{prefix}*.png"):
        m = re.search(r"-ann-(\d+)\.png$", f.name)
        if m:
            existing_nums.append(int(m.group(1)))
    next_num = (max(existing_nums) + 1) if existing_nums else 1
    dst_name = f"{prefix}{next_num:02d}.png"
    dst_path = crop_dir / dst_name
    shutil.copy2(crop_src_path, dst_path)
    return f"{paths['cropRelPrefix']}/{dst_name}"


def load_paper_annotations(
    store: ZoteroStore,
    item_key: str,
    *,
    citekey: str | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Load sidecar annotations and linked threads for a paper."""
    paths = _resolve_storage_paths(
        store,
        item_key=item_key,
        citekey=citekey,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths)
    return _build_payload(paths, doc)


def create_local_annotation(
    store: ZoteroStore,
    item_detail: dict[str, Any],
    *,
    kind: str,
    page: int,
    rects: list[list[float]],
    color: str = "#ffd400",
    attachment_key: str | None = None,
    attachment_label: str = "main",
    text: str | None = None,
    comment: str | None = None,
    crop_src_path: Path | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Create a new local PDF highlight/crop annotation and return (annotation, payload)."""
    if kind not in ("text", "crop"):
        raise ValueError("kind must be 'text' or 'crop'.")
    paths = _resolve_storage_paths(
        store,
        item_key=str(item_detail.get("key") or ""),
        citekey=item_detail.get("citekey"),
        item_detail=item_detail,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths, library_id=item_detail.get("libraryID"))
    doc["citekey"] = paths["citekey"]
    if item_detail.get("title"):
        doc["title"] = str(item_detail["title"])
    if item_detail.get("libraryID") is not None:
        doc["libraryID"] = item_detail.get("libraryID")

    norm_page = max(1, int(page))
    norm_lbl = (attachment_label or "main").strip() or "main"
    norm_color = (color or "#ffd400").strip() or "#ffd400"

    crop_rel: str | None = None
    if kind == "crop" and crop_src_path is not None and crop_src_path.is_file():
        crop_rel = _promote_crop_image(
            paths,
            crop_src_path,
            attachment_label=norm_lbl,
            page=norm_page,
        )

    now = _now_iso()
    ann: dict[str, Any] = {
        "id": f"ann_{uuid.uuid4().hex[:8]}",
        "source": "local",
        "zoteroAnnotationKey": None,
        "kind": kind,
        "attachmentKey": attachment_key.strip().upper() if attachment_key else None,
        "attachmentLabel": norm_lbl,
        "page": norm_page,
        "color": norm_color,
        "rects": _normalize_rects(rects),
        "text": text.strip() if isinstance(text, str) and text.strip() else None,
        "comment": comment.strip() if isinstance(comment, str) and comment.strip() else None,
        "cropRelPath": crop_rel,
        "createdAt": now,
        "updatedAt": now,
        "threads": [],
    }
    doc["annotations"].append(ann)
    _write_store_doc(paths, doc)
    return {
        "annotation": _hydrate_annotation(ann, paths),
        "payload": _build_payload(paths, doc),
    }


def ensure_zotero_annotation_anchor(
    store: ZoteroStore,
    item_detail: dict[str, Any],
    *,
    zotero_annotation_key: str,
    page: int,
    attachment_key: str | None = None,
    attachment_label: str = "main",
    text: str | None = None,
    comment: str | None = None,
    color: str = "#ffd400",
    rects: list[list[float]] | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Idempotently ensure a sidecar anchor exists for a Zotero native annotation."""
    z_key = str(zotero_annotation_key or "").strip().upper()
    if not z_key:
        raise ValueError("zotero_annotation_key is required.")
    ann_id = f"zotero:{z_key}"

    paths = _resolve_storage_paths(
        store,
        item_key=str(item_detail.get("key") or ""),
        citekey=item_detail.get("citekey"),
        item_detail=item_detail,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths, library_id=item_detail.get("libraryID"))
    doc["citekey"] = paths["citekey"]
    if item_detail.get("title"):
        doc["title"] = str(item_detail["title"])
    if item_detail.get("libraryID") is not None:
        doc["libraryID"] = item_detail.get("libraryID")

    existing = next((a for a in doc["annotations"] if a.get("id") == ann_id), None)
    if existing is not None:
        return {
            "annotation": _hydrate_annotation(existing, paths),
            "payload": _build_payload(paths, doc),
            "created": False,
        }

    now = _now_iso()
    ann: dict[str, Any] = {
        "id": ann_id,
        "source": "zotero",
        "zoteroAnnotationKey": z_key,
        "kind": "text",
        "attachmentKey": attachment_key.strip().upper() if attachment_key else None,
        "attachmentLabel": (attachment_label or "main").strip() or "main",
        "page": max(1, int(page)),
        "color": (color or "#ffd400").strip() or "#ffd400",
        "rects": _normalize_rects(rects),
        "text": text.strip() if isinstance(text, str) and text.strip() else None,
        "comment": comment.strip() if isinstance(comment, str) and comment.strip() else None,
        "cropRelPath": None,
        "createdAt": now,
        "updatedAt": now,
        "threads": [],
    }
    doc["annotations"].append(ann)
    _write_store_doc(paths, doc)
    return {
        "annotation": _hydrate_annotation(ann, paths),
        "payload": _build_payload(paths, doc),
        "created": True,
    }


def update_annotation(
    store: ZoteroStore,
    item_key: str,
    annotation_id: str,
    *,
    color: str | None = None,
    comment: str | None = None,
    citekey: str | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Update color or comment on an existing sidecar annotation."""
    paths = _resolve_storage_paths(
        store,
        item_key=item_key,
        citekey=citekey,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths)
    target = next((a for a in doc["annotations"] if a.get("id") == annotation_id), None)
    if target is None:
        raise KeyError(f"Annotation '{annotation_id}' not found.")

    if color is not None and str(color).strip():
        target["color"] = str(color).strip()
    if comment is not None:
        cleaned = str(comment).strip()
        target["comment"] = cleaned if cleaned else None
    target["updatedAt"] = _now_iso()
    _write_store_doc(paths, doc)
    return {
        "annotation": _hydrate_annotation(target, paths),
        "payload": _build_payload(paths, doc),
    }


def delete_annotation(
    store: ZoteroStore,
    item_key: str,
    annotation_id: str,
    *,
    citekey: str | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Remove an annotation record from the sidecar JSON (never touches zotero.sqlite)."""
    paths = _resolve_storage_paths(
        store,
        item_key=item_key,
        citekey=citekey,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths)
    before = len(doc["annotations"])
    doc["annotations"] = [a for a in doc["annotations"] if a.get("id") != annotation_id]
    deleted = len(doc["annotations"]) != before
    if deleted:
        _write_store_doc(paths, doc)
    return {
        "deleted": deleted,
        "payload": _build_payload(paths, doc),
    }


def add_annotation_thread(
    store: ZoteroStore,
    item_key: str,
    annotation_id: str,
    *,
    title: str,
    mode: str = "linked_chat",
    conversation_id: str | None = None,
    conversation_title: str | None = None,
    answer: str | None = None,
    code_links: list[str] | None = None,
    citekey: str | None = None,
    workspace_dir: str | Path | None = None,
    upsert_linked_chat: bool = False,
) -> dict[str, Any]:
    """Attach or upgrade a conversation thread on an annotation."""
    if mode not in ("archived_qa", "linked_chat"):
        raise ValueError("mode must be 'archived_qa' or 'linked_chat'.")

    paths = _resolve_storage_paths(
        store,
        item_key=item_key,
        citekey=citekey,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths)
    target = next((a for a in doc["annotations"] if a.get("id") == annotation_id), None)
    if target is None:
        raise KeyError(f"Annotation '{annotation_id}' not found.")

    threads = target.setdefault("threads", [])
    now = _now_iso()
    clean_conv_id = conversation_id.strip() if isinstance(conversation_id, str) and conversation_id.strip() else None
    clean_conv_title = (
        conversation_title.strip() if isinstance(conversation_title, str) and conversation_title.strip() else None
    )
    clean_title = (title or clean_conv_title or "关联对话").strip()
    clean_answer = answer.strip() if isinstance(answer, str) and answer.strip() else None
    clean_links = [str(c).strip() for c in (code_links or []) if str(c).strip()]

    upgraded: dict[str, Any] | None = None
    if upsert_linked_chat and mode == "archived_qa" and clean_conv_id:
        for thr in threads:
            if thr.get("conversationId") == clean_conv_id:
                thr["mode"] = "archived_qa"
                thr["title"] = clean_title
                if clean_conv_title:
                    thr["conversationTitle"] = clean_conv_title
                if clean_answer:
                    thr["answer"] = clean_answer
                if clean_links:
                    existing_links = list(thr.get("codeLinks") or [])
                    for lk in clean_links:
                        if lk not in existing_links:
                            existing_links.append(lk)
                    thr["codeLinks"] = existing_links
                thr["updatedAt"] = now
                upgraded = thr
                break

    if upgraded is None:
        upgraded = {
            "threadId": f"thr_{uuid.uuid4().hex[:8]}",
            "title": clean_title,
            "mode": mode,
            "conversationId": clean_conv_id,
            "conversationTitle": clean_conv_title,
            "answer": clean_answer,
            "codeLinks": clean_links,
            "createdAt": now,
            "updatedAt": now,
        }
        threads.append(upgraded)

    target["updatedAt"] = now
    _write_store_doc(paths, doc)
    return {
        "thread": upgraded,
        "annotation": _hydrate_annotation(target, paths),
        "payload": _build_payload(paths, doc),
    }


def delete_annotation_thread(
    store: ZoteroStore,
    item_key: str,
    annotation_id: str,
    thread_id: str,
    *,
    citekey: str | None = None,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Delete a conversation thread from an annotation."""
    paths = _resolve_storage_paths(
        store,
        item_key=item_key,
        citekey=citekey,
        workspace_dir=workspace_dir,
    )
    doc = _read_store_doc(paths)
    target = next((a for a in doc["annotations"] if a.get("id") == annotation_id), None)
    if target is None:
        raise KeyError(f"Annotation '{annotation_id}' not found.")

    threads = target.get("threads") or []
    remaining = [t for t in threads if t.get("threadId") != thread_id]
    deleted = len(remaining) != len(threads)
    if deleted:
        target["threads"] = remaining
        target["updatedAt"] = _now_iso()
        _write_store_doc(paths, doc)

    return {
        "deleted": deleted,
        "annotation": _hydrate_annotation(target, paths),
        "payload": _build_payload(paths, doc),
    }


def get_annotation_crop_preview(
    store: ZoteroStore,
    rel_path: str,
    *,
    workspace_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Read an annotation crop PNG from project or local assets as a data URL."""
    rel = str(rel_path or "").strip()
    if not rel:
        raise ValueError("rel_path is required.")

    ws = _clean_workspace(workspace_dir)
    if ws is not None:
        base_parent = (ws / "papers").resolve()
        assets_root = (base_parent / "assets").resolve()
    else:
        base_parent = (store.plugin_data_dir / "annotations").resolve()
        assets_root = (base_parent / "assets").resolve()

    target = (base_parent / rel).resolve()
    if assets_root not in target.parents:
        raise ValueError("Access denied: preview path must reside within annotation assets/.")
    if not target.is_file():
        raise FileNotFoundError(f"Annotation crop asset not found: {rel}")

    data_b64 = base64.b64encode(target.read_bytes()).decode("ascii")
    return {
        "relPath": rel,
        "dataUrl": f"data:image/png;base64,{data_b64}",
    }


_CONV_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,128}$")


def _clean_user_transcript_text(raw: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    text = m.group(1).strip() if m else raw.strip()
    # Collapse verbose [Zotero Paper Context] preamble so the user's question stands out cleanly
    if text.startswith("[Zotero Paper Context]"):
        parts = re.split(r"\n{2,}", text, maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            return parts[1].strip()
    return text


def read_conversation_transcript(
    conversation_id: str,
    *,
    app_data_dir: str | Path | None = None,
    max_turns: int = 40,
) -> dict[str, Any]:
    """Read user/assistant turns from Antigravity's local transcript.jsonl for a conversation."""
    cid = str(conversation_id or "").strip()
    if not cid or not _CONV_ID_RE.match(cid):
        raise ValueError("Invalid conversation_id format.")

    if app_data_dir is not None:
        base_dir = Path(app_data_dir).expanduser().resolve()
    else:
        env_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
        base_dir = Path(env_dir).expanduser().resolve() if env_dir else (Path.home() / ".gemini" / "antigravity")

    logs_dir = base_dir / "brain" / cid / ".system_generated" / "logs"
    transcript_path = logs_dir / "transcript.jsonl"
    if not transcript_path.is_file():
        transcript_path = logs_dir / "transcript_full.jsonl"

    if not transcript_path.is_file():
        return {
            "conversationId": cid,
            "found": False,
            "turns": [],
        }

    turns: list[dict[str, str]] = []
    try:
        with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                etype = entry.get("type")
                source = entry.get("source")
                content = entry.get("content")
                created_at = str(entry.get("created_at") or "")
                if etype == "USER_INPUT" and source == "USER_EXPLICIT" and isinstance(content, str):
                    cleaned = _clean_user_transcript_text(content)
                    if cleaned:
                        turns.append({"role": "user", "text": cleaned, "createdAt": created_at})
                elif etype == "PLANNER_RESPONSE" and source == "MODEL" and isinstance(content, str) and content.strip():
                    turns.append({"role": "assistant", "text": content.strip(), "createdAt": created_at})
    except OSError:
        return {
            "conversationId": cid,
            "found": False,
            "turns": [],
        }

    if max_turns > 0 and len(turns) > max_turns:
        turns = turns[-max_turns:]

    return {
        "conversationId": cid,
        "found": True,
        "turns": turns,
    }


def list_all_papers_annotations(
    store: ZoteroStore,
    *,
    workspace_dir: str | Path | None = None,
    title_lookup: dict[str, str] | None = None,
) -> dict[str, Any]:
    """List annotations grouped across all annotated papers in the active project or local store."""
    ws = _clean_workspace(workspace_dir)
    if ws is not None:
        scope = "project"
        ann_dir = ws / "papers" / "annotations"
        assets_root = (ws / "papers" / "assets").resolve()
    else:
        scope = "local"
        ann_dir = store.plugin_data_dir / "annotations"
        assets_root = (ann_dir / "assets").resolve()

    papers: list[dict[str, Any]] = []
    total_annotations = 0
    total_threads = 0

    if ann_dir.is_dir():
        for jf in sorted(ann_dir.glob("*.json")):
            try:
                raw = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(raw, dict):
                continue
            anns_raw = raw.get("annotations")
            if not isinstance(anns_raw, list) or len(anns_raw) == 0:
                continue

            item_key = str(raw.get("itemKey") or jf.stem).strip().upper()
            citekey = str(raw.get("citekey") or jf.stem).strip()
            paths_stub = {"assetsRoot": assets_root}
            hydrated = [_hydrate_annotation(a, paths_stub) for a in anns_raw if isinstance(a, dict)]
            if not hydrated:
                continue

            thr_count = sum(len(a.get("threads") or []) for a in hydrated)
            total_annotations += len(hydrated)
            total_threads += thr_count

            raw_title = str(raw.get("title") or "").strip()
            resolved_title = raw_title or (title_lookup or {}).get(item_key) or citekey
            papers.append(
                {
                    "itemKey": item_key,
                    "libraryID": raw.get("libraryID"),
                    "citekey": citekey,
                    "title": resolved_title,
                    "updatedAt": str(raw.get("updatedAt") or ""),
                    "annotationCount": len(hydrated),
                    "threadCount": thr_count,
                    "annotations": hydrated,
                }
            )

    papers.sort(key=lambda p: p.get("updatedAt") or "", reverse=True)
    return {
        "storageScope": scope,
        "totalPapers": len(papers),
        "totalAnnotations": total_annotations,
        "totalThreads": total_threads,
        "papers": papers,
    }
