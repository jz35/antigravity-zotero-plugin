---
name: zotero-desktop
description: Connect to the user's local Zotero Desktop to inspect My Library and Group Libraries, browse collections and tags, search papers (metadata, notes, annotations, and PDF full text), open an interactive PDF reader in the Antigravity side pane, read attached PDFs page-by-page, extract PDF highlights and comments, archive paper Q&As and experiment notes into the current project's papers/ directory, and export BibTeX citations. Trigger whenever the user mentions Zotero, asks about papers saved in their Zotero folders/collections/groups, wants to read a Zotero PDF in Antigravity, asks to archive paper Q&As/hyperparameters into the current project, or wants BibTeX citations from their library.
---

# Zotero Desktop Integration & Interactive Paper Reader

Use the `zotero-desktop` MCP server tools (`zotero_*`) to browse libraries, open PDFs in the interactive **Zotero Reader** side pane, inspect cropped equations/figures, and archive distilled Q&As and experiment links directly into the active project's `papers/` directory.

> **Read-only & lock-safe by design:** The MCP server reads Zotero's SQLite database (`zotero.sqlite` + live `zotero.sqlite-wal` transactions) via an mtime-cached read-only snapshot, so every tool works seamlessly whether Zotero Desktop is currently open or closed without locking or altering the user's database.

## Available Tools

| Tool | Purpose |
| :--- | :--- |
| `zotero_open_reader` | Open or focus the interactive **Zotero Reader** (`PDF.js` MCP App) in the Antigravity side pane (`aux_pane`) or sidebar (`global`). Pass `item_key`, optional `page`, `attachment_key`, and `workspace_dir` to jump directly to a paper and bind the active project's `papers/` notes. |
| `zotero_archive_paper_note` | On-demand archive of a paper Q&A entry, hyperparameter summary bullet, or experiment reproduction finding into `<workspace_dir>/papers/<citekey>.md`, promoting any referenced crop PNG into `papers/assets/<citekey>/` and syncing `papers/INDEX.md` and `papers/references.bib`. |
| `zotero_get_project_notes` | Read archived notes (`papers/INDEX.md` or a specific `papers/<citekey>.md`) from the active project workspace. |
| `zotero_status` | Verify connection, check discovered Zotero data directory, see Personal + Group libraries, and view active counts of papers, collections, PDFs, and annotations. |
| `zotero_list_libraries` | List **My Library** (`libraryID=1`), **Group Libraries**, and RSS feeds with paper and collection counts. |
| `zotero_list_collections` | List folders and nested subcollections (`path` like `Parent / Child`), their `key`, `libraryID`, and item counts. |
| `zotero_list_items` | Browse papers filtered by `library_id`, `collection`, `tag`, or `item_type`. |
| `zotero_search_items` | Search papers across titles, authors, abstracts, venues, DOIs, arXiv IDs, tags, notes, and annotations. Pass `search_fulltext: true` to also search inside attached PDF full-text caches. |
| `zotero_get_item` | Fetch complete bibliographic metadata, `citekey`, ordered authors, notes, PDF highlights/annotations (with bounding-box positions), and all local attachments (`main`, `supp`, etc.) by `item_key`. |
| `zotero_read_paper_fulltext` | Extract full text from a paper's attached PDF (supports optional `attachment_key` for supplementary PDFs) using `start_page` / `end_page` pagination or `search_term` across all pages. |
| `zotero_get_annotations` | Read or search PDF highlights, sticky notes, underlines, and user comments for a single `item_key`, an entire `collection`, or across a `library_id`. |
| `zotero_list_tags` | List tags used across active Zotero papers sorted by frequency. |
| `zotero_export_bibtex` | Export ready-to-cite BibTeX entries for `item_keys` or an entire `collection`. |

## Recommended Workflows

### 1. Opening a Paper in the Interactive Side-Pane Reader
1. Find the paper via `zotero_search_items` or `zotero_list_items` if you do not yet have its `item_key`.
2. Call `zotero_open_reader(item_key="...", page=1, workspace_dir="<current workspace root>")`.
   - Always pass `workspace_dir` so the reader binds to the active project's `papers/` folder and shows archived Q&A cards alongside the PDF.
   - To jump to a specific page or supplementary PDF later, call `zotero_open_reader` again with the new `page` or `attachment_key`.

### 2. Answering Grounded Questions from Reader Selections & Crops
- When the user attaches a `[Zotero Paper Context]` block from the reader:
  1. If it includes a `Cropped Region PNG Path`, call `read_file` on that PNG path immediately to inspect the cropped equation, diagram, or table visually.
  2. If broader surrounding context is needed, call `zotero_read_paper_fulltext(item_key="...", attachment_key="...", start_page=p-1, end_page=p+1)`.
  3. When comparing against or modifying the current project, inspect the relevant workspace files directly and cite concrete file paths and line numbers.

### 3. Auto-Archiving Annotated Q&As & On-Demand Archiving into `<workspace>/papers/`
- **With `Annotation ID` (automatic)**: Whenever a user message contains `[Zotero Paper Context]` with an `Annotation ID`, automatically call `zotero_archive_paper_note` after answering (passing `annotation_id`, current `conversation_id`, and `conversation_title`) so the conversation is automatically bound to the PDF highlight/crop and updated in-place on follow-up turns.
- **Without `Annotation ID` (on-demand)**: Archive when the user asks (e.g., *"归档一下"*, *"记到项目笔记里"*) or clicks **「归档上次问答」** in the reader.
- Call `zotero_archive_paper_note` with:
  - `workspace_dir`: current active project root path
  - `item_key`: Zotero 8-character paper key
  - `question` & `answer`: concise question title and distilled Markdown conclusion
  - `excerpt`, `page`, `attachment_label` (`main` / `supp` / etc.) when anchored to a specific PDF location
  - `crop_id` or `crop_path` if the Q&A referenced a staged PDF crop PNG (it will be copied into `papers/assets/<citekey>/`)
  - `annotation_id` if `[Zotero Paper Context]` or the prompt includes an `Annotation ID` (`ann_*` or `zotero:*`), plus `conversation_id` and concise `conversation_title` so the archived Q&A and clickable `conversation://` link attach to that PDF annotation's thread list
  - `summary_bullet`: optional key takeaway or hyperparameter bullet for Section 1
  - `experiment_note` & `code_links`: optional reproduction findings and linked workspace code paths for Section 2 and `papers/INDEX.md`
  - `one_line_summary`: optional short summary for `papers/INDEX.md`

### 4. Reusing Archived Paper Notes in New Experiment Conversations
- Before re-reading a long PDF from scratch while writing or debugging experiment code, check `zotero_get_project_notes(workspace_dir="<current workspace root>")` or read `papers/INDEX.md` to pull already-verified hyperparameters and prior reproduction notes.
