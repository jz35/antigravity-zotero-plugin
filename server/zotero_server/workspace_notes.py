"""Project-scoped papers/ knowledge base engine (Markdown notes, INDEX.md, references.bib, and crop assets)."""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from .bibtex import get_or_make_citekey, make_bibtex_entry, sanitize_citekey

SUMMARY_HEADING = "## 1. 核心摘要与超参速查 (Summary & Hyperparameters)"
EXPERIMENTS_HEADING = "## 2. 本项目实验关联与复现记录 (Experiments & Code Links)"
QA_HEADING = "## 3. 精读问答归档 (Archived Q&A)"

_INDEX_HEADER = """# Papers Index

本项目通过 Antigravity Zotero Reader 归档的论文精读与实验关联索引。

| Citekey | 论文标题 | 年份 | 核心摘要 | 关联代码 / 实验 | 笔记 |
| :--- | :--- | :---: | :--- | :--- | :--- |
"""


def _yaml_escape(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def _format_frontmatter(meta: dict[str, Any]) -> str:
    lines = ["---"]
    for key in ("citekey", "zotero_key", "library_id", "title", "year", "doi", "arxiv_id", "updated_at"):
        val = meta.get(key)
        if val is None or val == "":
            continue
        if isinstance(val, int):
            lines.append(f"{key}: {val}")
        else:
            lines.append(f"{key}: {_yaml_escape(str(val))}")

    authors = meta.get("authors") or []
    if authors:
        formatted_authors = ", ".join(_yaml_escape(str(a)) for a in authors)
        lines.append(f"authors: [{formatted_authors}]")

    attachments = meta.get("attachments") or []
    if attachments:
        lines.append("attachments:")
        for att in attachments:
            lines.append(f"  - key: {_yaml_escape(str(att.get('key', '')))}")
            lines.append(f"    label: {_yaml_escape(str(att.get('label', 'main')))}")
            if att.get("filename"):
                lines.append(f"    filename: {_yaml_escape(str(att['filename']))}")

    lines.append("---")
    return "\n".join(lines)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse lightweight YAML frontmatter from a paper Markdown note."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return {}, text
    lines = text.splitlines()
    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx < 0:
        return {}, text

    meta: dict[str, Any] = {}
    fm_lines = lines[1:end_idx]
    i = 0
    while i < len(fm_lines):
        raw = fm_lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if stripped == "attachments:":
            atts: list[dict[str, str]] = []
            i += 1
            cur_att: dict[str, str] | None = None
            while i < len(fm_lines) and (fm_lines[i].startswith("  ") or not fm_lines[i].strip()):
                sub = fm_lines[i].strip()
                if sub.startswith("- "):
                    if cur_att:
                        atts.append(cur_att)
                    cur_att = {}
                    kv = sub[2:].split(":", 1)
                    if len(kv) == 2:
                        cur_att[kv[0].strip()] = _unquote(kv[1].strip())
                elif ":" in sub and cur_att is not None:
                    k, v = sub.split(":", 1)
                    cur_att[k.strip()] = _unquote(v.strip())
                i += 1
            if cur_att:
                atts.append(cur_att)
            meta["attachments"] = atts
            continue

        if ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip()
            val = v.strip()
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if inner:
                    meta[key] = [_unquote(part.strip()) for part in re.findall(r'"(?:\\.|[^"\\])*"|[^,]+', inner)]
                else:
                    meta[key] = []
            elif key == "library_id" and val.isdigit():
                meta[key] = int(val)
            else:
                meta[key] = _unquote(val)
        i += 1

    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def _unquote(val: str) -> str:
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        inner = val[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return val


def _papers_dir(workspace_dir: str | Path) -> Path:
    ws = Path(workspace_dir).expanduser().resolve()
    if not ws.exists() or not ws.is_dir():
        raise FileNotFoundError(f"Workspace directory does not exist: {ws}")
    return ws / "papers"


def resolve_paper_note_path(
    workspace_dir: str | Path,
    item_detail: dict[str, Any],
) -> tuple[str, Path, bool]:
    """Resolve canonical (citekey, note_path, exists) with zotero_key deduplication."""
    pdir = _papers_dir(workspace_dir)
    zotero_key = str(item_detail.get("key") or "").strip().upper()
    lib_id = item_detail.get("libraryID")

    if pdir.is_dir():
        for md_file in sorted(pdir.glob("*.md")):
            if md_file.name.upper() == "INDEX.MD":
                continue
            try:
                meta, _ = parse_frontmatter(md_file.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            existing_zk = str(meta.get("zotero_key") or "").strip().upper()
            existing_lib = meta.get("library_id")
            if existing_zk and existing_zk == zotero_key and (
                lib_id is None or existing_lib is None or int(existing_lib) == int(lib_id)
            ):
                ck = str(meta.get("citekey") or md_file.stem)
                return ck, md_file, True

    base_ck = sanitize_citekey(str(item_detail.get("citekey") or get_or_make_citekey(item_detail)))
    candidate_ck = base_ck
    suffix = ord("a")
    while True:
        cand_path = pdir / f"{candidate_ck}.md"
        if not cand_path.exists():
            return candidate_ck, cand_path, False
        try:
            meta, _ = parse_frontmatter(cand_path.read_text(encoding="utf-8", errors="replace"))
            existing_zk = str(meta.get("zotero_key") or "").strip().upper()
            if not existing_zk or existing_zk == zotero_key:
                return candidate_ck, cand_path, True
        except OSError:
            pass
        candidate_ck = f"{base_ck}{chr(suffix)}"
        suffix += 1


def _split_sections(body: str) -> tuple[str, str, str, str]:
    """Split note body into (title_header, summary_content, experiments_content, qa_content)."""
    idx_sum = body.find(SUMMARY_HEADING)
    idx_exp = body.find(EXPERIMENTS_HEADING)
    idx_qa = body.find(QA_HEADING)

    if idx_sum == -1 and idx_exp == -1 and idx_qa == -1:
        return body.strip(), "", "", ""

    positions = sorted(
        [(idx, name) for idx, name in ((idx_sum, "sum"), (idx_exp, "exp"), (idx_qa, "qa")) if idx >= 0]
    )
    header = body[: positions[0][0]].strip()
    sections = {"sum": "", "exp": "", "qa": ""}
    heading_map = {"sum": SUMMARY_HEADING, "exp": EXPERIMENTS_HEADING, "qa": QA_HEADING}

    for pos_i, (start, name) in enumerate(positions):
        end = positions[pos_i + 1][0] if pos_i + 1 < len(positions) else len(body)
        raw_chunk = body[start + len(heading_map[name]) : end].strip()
        sections[name] = raw_chunk

    return header, sections["sum"], sections["exp"], sections["qa"]


def _assemble_note(
    meta: dict[str, Any],
    title_header: str,
    summary_content: str,
    experiments_content: str,
    qa_content: str,
) -> str:
    fm = _format_frontmatter(meta)
    parts = [
        fm,
        "",
        title_header.strip(),
        "",
        SUMMARY_HEADING,
        summary_content.strip() or "<!-- 待补充核心摘要与超参速查 -->",
        "",
        EXPERIMENTS_HEADING,
        experiments_content.strip() or "<!-- 待补充本项目关联代码与实验复现记录 -->",
        "",
        QA_HEADING,
        qa_content.strip() or "<!-- 按需归档的精读问答将追加在此 -->",
        "",
    ]
    return "\n".join(parts)


def _strip_placeholder(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not re.match(r"^\s*<!--.*-->\s*$", ln)]
    return "\n".join(lines).strip()


def _upsert_index_md(
    pdir: Path,
    citekey: str,
    title: str,
    year: str,
    one_line_summary: str,
    code_links: list[str],
) -> Path:
    index_path = pdir / "INDEX.md"
    if not index_path.is_file():
        index_path.write_text(_INDEX_HEADER, encoding="utf-8")

    raw = index_path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()

    def clean_cell(s: str) -> str:
        return re.sub(r"\s+", " ", s.replace("|", "\\|")).strip()

    row_prefix = f"| `{citekey}` |"
    existing_idx = -1
    existing_summary = ""
    existing_links = ""
    for i, ln in enumerate(lines):
        if ln.strip().startswith(row_prefix):
            existing_idx = i
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 5:
                existing_summary = cells[3]
                existing_links = cells[4]
            break

    final_summary = clean_cell(one_line_summary) if one_line_summary.strip() else (existing_summary or "—")
    merged_links: list[str] = []
    if existing_links and existing_links != "—":
        for token in re.split(r"[,，]\s*", existing_links):
            t = token.strip()
            if t and t not in merged_links:
                merged_links.append(t)
    for lk in code_links:
        formatted = f"`{lk.strip()}`" if lk.strip() and not lk.strip().startswith("`") else lk.strip()
        if formatted and formatted not in merged_links:
            merged_links.append(formatted)
    final_links = ", ".join(merged_links) if merged_links else "—"

    new_row = (
        f"| `{citekey}` | {clean_cell(title)} | {clean_cell(year or '—')} "
        f"| {final_summary} | {final_links} | [{citekey}.md]({citekey}.md) |"
    )

    if existing_idx >= 0:
        lines[existing_idx] = new_row
    else:
        if lines and not lines[-1].strip():
            lines.append(new_row)
        else:
            lines.append(new_row)

    index_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return index_path


def _upsert_references_bib(pdir: Path, citekey: str, item_detail: dict[str, Any]) -> Path:
    bib_path = pdir / "references.bib"
    # Force exact citekey in BibTeX entry
    patched = dict(item_detail)
    all_fields = dict(item_detail.get("allFields") or {})
    extra = all_fields.get("extra") or ""
    extra_cleaned = re.sub(r"Citation Key:\s*[^\s\n]+", "", extra).strip()
    all_fields["extra"] = f"Citation Key: {citekey}\n{extra_cleaned}".strip()
    patched["allFields"] = all_fields

    entry_text = make_bibtex_entry(patched, set())

    if not bib_path.is_file():
        bib_path.write_text(entry_text + "\n", encoding="utf-8")
        return bib_path

    existing = bib_path.read_text(encoding="utf-8", errors="replace")
    pattern = re.compile(
        rf"@\w+\{{\s*{re.escape(citekey)}\s*,.*?\n\}}",
        re.DOTALL,
    )
    if pattern.search(existing):
        updated = pattern.sub(lambda _: entry_text, existing, count=1)
    else:
        sep = "\n\n" if existing.strip() else ""
        updated = existing.rstrip() + sep + entry_text + "\n"

    bib_path.write_text(updated.rstrip() + "\n", encoding="utf-8")
    return bib_path


def archive_paper_note(
    workspace_dir: str | Path,
    item_detail: dict[str, Any],
    *,
    question: str | None = None,
    answer: str | None = None,
    excerpt: str | None = None,
    page: int | None = None,
    attachment_label: str | None = None,
    crop_src_path: Path | None = None,
    summary_bullet: str | None = None,
    experiment_note: str | None = None,
    code_links: list[str] | None = None,
    one_line_summary: str | None = None,
    annotation_id: str | None = None,
    conversation_id: str | None = None,
    conversation_title: str | None = None,
) -> dict[str, Any]:
    """Create or update papers/<citekey>.md, assets/, INDEX.md, and references.bib."""
    pdir = _papers_dir(workspace_dir)
    pdir.mkdir(parents=True, exist_ok=True)

    citekey, note_path, existed = resolve_paper_note_path(workspace_dir, item_detail)
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    now_stamp = datetime.now().strftime("%Y-%m-%d %H:%M")

    att_list = [
        {
            "key": a.get("attachmentKey", ""),
            "label": a.get("label", "main"),
            "filename": a.get("filename", ""),
        }
        for a in (item_detail.get("attachments") or [])
        if a.get("contentType") == "application/pdf" or str(a.get("filename") or "").lower().endswith(".pdf")
    ]

    meta: dict[str, Any] = {
        "citekey": citekey,
        "zotero_key": item_detail.get("key", ""),
        "library_id": item_detail.get("libraryID", 1),
        "title": item_detail.get("title", citekey),
        "authors": item_detail.get("authors") or [],
        "year": item_detail.get("year") or "",
        "doi": item_detail.get("DOI") or "",
        "arxiv_id": item_detail.get("arxivID") or "",
        "attachments": att_list,
        "updated_at": now_iso,
    }

    if existed:
        old_meta, old_body = parse_frontmatter(note_path.read_text(encoding="utf-8", errors="replace"))
        # Preserve existing frontmatter keys while refreshing metadata
        merged_meta = {**old_meta, **meta}
        meta = merged_meta
        title_header, sum_sec, exp_sec, qa_sec = _split_sections(old_body)
        if not title_header:
            title_header = f"# {meta['title']} (`{citekey}`)"
    else:
        title_header = f"# {meta['title']} (`{citekey}`)"
        sum_sec, exp_sec, qa_sec = "", "", ""

    sum_sec = _strip_placeholder(sum_sec)
    exp_sec = _strip_placeholder(exp_sec)
    qa_sec = _strip_placeholder(qa_sec)

    att_lbl = (attachment_label or (att_list[0]["label"] if att_list else "main")).strip()
    anchor = f"[{att_lbl} p.{page}]" if page is not None else (f"[{att_lbl}]" if attachment_label else "")

    # 1. Optional Summary & Hyperparameters bullet
    if summary_bullet and summary_bullet.strip():
        bullet = summary_bullet.strip()
        if not bullet.startswith(("-", "*")):
            bullet = f"- {bullet}"
        if anchor and anchor not in bullet:
            bullet = f"{bullet} `{anchor}`"
        sum_sec = f"{sum_sec}\n{bullet}".strip() if sum_sec else bullet

    # 2. Optional Experiment & Code link record
    clean_links = [str(c).strip() for c in (code_links or []) if str(c).strip()]
    if experiment_note and experiment_note.strip():
        exp_line = f"- **[{now_stamp}]** {experiment_note.strip()}"
        if clean_links:
            links_md = ", ".join(f"`{c}`" for c in clean_links)
            exp_line += f"（关联代码：{links_md}）"
        exp_sec = f"{exp_sec}\n{exp_line}".strip() if exp_sec else exp_line
    elif clean_links and not (question and answer):
        links_md = ", ".join(f"`{c}`" for c in clean_links)
        exp_line = f"- **[{now_stamp}] 关联代码**：{links_md}"
        exp_sec = f"{exp_sec}\n{exp_line}".strip() if exp_sec else exp_line

    # 3. Optional crop promotion to papers/assets/<citekey>/
    saved_crop_abs: Path | None = None
    saved_crop_rel: str | None = None
    if crop_src_path is not None and crop_src_path.is_file():
        asset_dir = pdir / "assets" / citekey
        asset_dir.mkdir(parents=True, exist_ok=True)
        page_tag = f"p{page}" if page is not None else "crop"
        prefix = f"{att_lbl}-{page_tag}-crop-"
        existing_nums = []
        for f in asset_dir.glob(f"{prefix}*.png"):
            m = re.search(r"-crop-(\d+)\.png$", f.name)
            if m:
                existing_nums.append(int(m.group(1)))
        next_num = (max(existing_nums) + 1) if existing_nums else 1
        dst_name = f"{prefix}{next_num:02d}.png"
        saved_crop_abs = asset_dir / dst_name
        shutil.copy2(crop_src_path, saved_crop_abs)
        saved_crop_rel = f"assets/{citekey}/{dst_name}"

    # 4. Optional Archived Q&A block
    if (question and question.strip()) or (answer and answer.strip()):
        q_title = (question or "精读笔记").strip().replace("\n", " ")
        anchor_suffix = f" `{anchor}`" if anchor else ""
        qa_lines = [f"### [{now_stamp}] {q_title}{anchor_suffix}"]
        meta_parts: list[str] = []
        if annotation_id and annotation_id.strip():
            meta_parts.append(f"**关联批注**：`{annotation_id.strip()}`")
        if conversation_id and conversation_id.strip():
            conv_label = (conversation_title or q_title or "打开关联对话").strip().replace("]", "\\]").replace("\n", " ")
            meta_parts.append(f"**对话入口**：[{conv_label}](conversation://{conversation_id.strip()})")
        if meta_parts:
            qa_lines.append(f"> {' · '.join(meta_parts)}")
        if excerpt and excerpt.strip():
            ex_lines = [f"> {ln}" for ln in excerpt.strip().splitlines()]
            ex_hdr = f"> **原文摘录 / 选区** (`{anchor}`)：" if anchor else "> **原文摘录 / 选区**："
            qa_lines.append(ex_hdr)
            qa_lines.extend(ex_lines)
        if saved_crop_rel:
            alt = f"{anchor or citekey} 框选截图".strip()
            qa_lines.append("")
            qa_lines.append(f"![{alt}]({saved_crop_rel})")
        if answer and answer.strip():
            qa_lines.append("")
            qa_lines.append(answer.strip())
        if clean_links:
            links_md = ", ".join(f"`{c}`" for c in clean_links)
            qa_lines.append("")
            qa_lines.append(f"**关联代码**：{links_md}")

        block = "\n".join(qa_lines)
        replaced = False
        if qa_sec and annotation_id and annotation_id.strip() and conversation_id and conversation_id.strip():
            # Upsert in-place if an entry for the exact same (annotation_id, conversation_id) already exists
            raw_chunks = re.split(r"(?m)^(?=###\s+)", qa_sec)
            target_ann = f"`{annotation_id.strip()}`"
            target_conv = f"(conversation://{conversation_id.strip()})"
            new_chunks: list[str] = []
            for ch in raw_chunks:
                ch_s = ch.strip()
                if not ch_s:
                    continue
                if not replaced and target_ann in ch_s and target_conv in ch_s:
                    new_chunks.append(block)
                    replaced = True
                else:
                    new_chunks.append(ch_s)
            if replaced:
                qa_sec = "\n\n".join(new_chunks).strip()
        if not replaced:
            qa_sec = f"{qa_sec}\n\n{block}".strip() if qa_sec else block

    full_md = _assemble_note(meta, title_header, sum_sec, exp_sec, qa_sec)
    note_path.write_text(full_md, encoding="utf-8")

    # Determine one-line summary for INDEX.md
    derived_summary = (one_line_summary or "").strip()
    if not derived_summary and summary_bullet:
        derived_summary = summary_bullet.strip().lstrip("-* ").splitlines()[0][:120]

    index_path = _upsert_index_md(
        pdir,
        citekey=citekey,
        title=str(meta["title"]),
        year=str(meta.get("year") or ""),
        one_line_summary=derived_summary,
        code_links=clean_links,
    )
    bib_path = _upsert_references_bib(pdir, citekey=citekey, item_detail=item_detail)

    parsed_after = parse_paper_note_file(note_path)
    return {
        "citekey": citekey,
        "zoteroKey": meta["zotero_key"],
        "created": not existed,
        "noteFilePath": str(note_path),
        "noteFileUri": note_path.as_uri(),
        "indexFilePath": str(index_path),
        "bibFilePath": str(bib_path),
        "savedCropPath": str(saved_crop_abs) if saved_crop_abs else None,
        "savedCropRelPath": saved_crop_rel,
        "qaCount": len(parsed_after.get("qaEntries", [])),
    }


def parse_paper_note_file(note_path: Path) -> dict[str, Any]:
    """Parse a papers/<citekey>.md file into structured JSON for the Reader UI and Agent."""
    raw = note_path.read_text(encoding="utf-8", errors="replace")
    meta, body = parse_frontmatter(raw)
    _, sum_sec, exp_sec, qa_sec = _split_sections(body)
    sum_clean = _strip_placeholder(sum_sec)
    exp_clean = _strip_placeholder(exp_sec)
    qa_clean = _strip_placeholder(qa_sec)

    qa_entries: list[dict[str, Any]] = []
    if qa_clean:
        chunks = re.split(r"(?m)^###\s+", qa_clean)
        for chunk in chunks:
            chunk = chunk.strip()
            if not chunk:
                continue
            first_line, *rest_lines = chunk.splitlines()
            rest = "\n".join(rest_lines).strip()

            timestamp = ""
            m_ts = re.match(r"^\[([^\]]+)\]\s*(.*)$", first_line.strip())
            title_part = first_line.strip()
            if m_ts:
                timestamp = m_ts.group(1).strip()
                title_part = m_ts.group(2).strip()

            att_label: str | None = None
            page_num: int | None = None
            m_anchor = re.search(r"`\[([a-zA-Z0-9_-]+)\s+p\.(\d+)\]`\s*$", title_part)
            if m_anchor:
                att_label = m_anchor.group(1)
                page_num = int(m_anchor.group(2))
                title_part = title_part[: m_anchor.start()].strip()
            else:
                m_page = re.search(r"`\[p\.(\d+)\]`\s*$", title_part)
                if m_page:
                    page_num = int(m_page.group(1))
                    title_part = title_part[: m_page.start()].strip()

            img_match = re.search(r"!\[[^\]]*\]\(([^)]+)\)", rest)
            image_rel = img_match.group(1).strip() if img_match else None

            ann_match = re.search(r"\*\*关联批注\*\*：\s*`([^`]+)`", rest)
            ann_id = ann_match.group(1).strip() if ann_match else None

            conv_match = re.search(r"\*\*对话入口\*\*：\s*\[((?:\\\]|[^\]])*)\]\(conversation://([^)]+)\)", rest)
            conv_title = conv_match.group(1).replace("\\]", "]").strip() if conv_match else None
            conv_id = conv_match.group(2).strip() if conv_match else None

            qa_entries.append(
                {
                    "timestamp": timestamp,
                    "question": title_part,
                    "attachmentLabel": att_label,
                    "page": page_num,
                    "imageRelPath": image_rel,
                    "annotationId": ann_id,
                    "conversationId": conv_id,
                    "conversationTitle": conv_title,
                    "body": rest,
                }
            )

    return {
        "exists": True,
        "citekey": meta.get("citekey") or note_path.stem,
        "zoteroKey": meta.get("zotero_key"),
        "libraryID": meta.get("library_id"),
        "title": meta.get("title") or note_path.stem,
        "noteFilePath": str(note_path),
        "noteFileUri": note_path.as_uri(),
        "frontmatter": meta,
        "summary": sum_clean,
        "experiments": exp_clean,
        "qaEntries": qa_entries,
        "rawMarkdown": raw,
    }


def read_project_paper_notes(
    workspace_dir: str | Path,
    item_key: str | None = None,
    citekey: str | None = None,
) -> dict[str, Any]:
    """Read archived notes for a specific paper or list all archived papers in workspace/papers/."""
    pdir = _papers_dir(workspace_dir)
    if not pdir.is_dir():
        if item_key or citekey:
            return {
                "exists": False,
                "workspaceDir": str(Path(workspace_dir).expanduser().resolve()),
                "itemKey": item_key,
                "citekey": citekey,
                "qaEntries": [],
            }
        return {
            "workspaceDir": str(Path(workspace_dir).expanduser().resolve()),
            "papersDirExists": False,
            "papers": [],
            "indexMarkdown": None,
        }

    if item_key or citekey:
        target_zk = (item_key or "").strip().upper()
        target_ck = (citekey or "").strip().lower()
        for md_file in sorted(pdir.glob("*.md")):
            if md_file.name.upper() == "INDEX.MD":
                continue
            parsed = parse_paper_note_file(md_file)
            zk = str(parsed.get("zoteroKey") or "").strip().upper()
            ck = str(parsed.get("citekey") or md_file.stem).strip().lower()
            if (target_zk and zk == target_zk) or (target_ck and ck == target_ck):
                parsed["workspaceDir"] = str(Path(workspace_dir).expanduser().resolve())
                return parsed
        return {
            "exists": False,
            "workspaceDir": str(Path(workspace_dir).expanduser().resolve()),
            "itemKey": item_key,
            "citekey": citekey,
            "qaEntries": [],
        }

    papers: list[dict[str, Any]] = []
    for md_file in sorted(pdir.glob("*.md")):
        if md_file.name.upper() == "INDEX.MD":
            continue
        parsed = parse_paper_note_file(md_file)
        papers.append(
            {
                "citekey": parsed["citekey"],
                "zoteroKey": parsed["zoteroKey"],
                "title": parsed["title"],
                "noteFilePath": parsed["noteFilePath"],
                "noteFileUri": parsed["noteFileUri"],
                "qaCount": len(parsed["qaEntries"]),
                "hasSummary": bool(parsed["summary"]),
                "hasExperiments": bool(parsed["experiments"]),
            }
        )
    index_path = pdir / "INDEX.md"
    return {
        "workspaceDir": str(Path(workspace_dir).expanduser().resolve()),
        "papersDirExists": True,
        "papers": papers,
        "indexMarkdown": index_path.read_text(encoding="utf-8", errors="replace") if index_path.is_file() else None,
    }
