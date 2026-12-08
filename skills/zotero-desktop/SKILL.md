---
name: zotero-desktop
description: Connect to the user's local Zotero Desktop to inspect My Library and Group Libraries, browse collections and tags, search papers (metadata, notes, annotations, and PDF full text), read attached PDFs page-by-page, extract PDF highlights and comments, and export BibTeX citations. Trigger whenever the user mentions Zotero, asks about papers saved in their Zotero folders/collections/groups, asks to read or summarize highlights/notes on their Zotero papers, or wants BibTeX citations from their library.
---

# Zotero Desktop Integration

Use the `zotero-desktop` MCP server tools (`zotero_*`) to read libraries, collections, papers, PDF full texts, notes, and highlights directly from the user's local Zotero Desktop installation.

> **Read-only & lock-safe by design:** The MCP server reads Zotero's SQLite database (`zotero.sqlite` + live `zotero.sqlite-wal` transactions) via an mtime-cached read-only snapshot, so every tool works seamlessly whether Zotero Desktop is currently open or closed without locking or altering the user's database.

## Available Tools

| Tool | Purpose |
| :--- | :--- |
| `zotero_status` | Verify connection, check discovered Zotero data directory, see Personal + Group libraries, and view active counts of papers, collections, PDFs, and annotations. |
| `zotero_list_libraries` | List **My Library** (`libraryID=1`), **Group Libraries** (e.g., shared lab/team libraries), and RSS feeds with paper and collection counts. |
| `zotero_list_collections` | List folders and nested subcollections (`path` like `Parent / Child`), their `key`, `libraryID`, and item counts. |
| `zotero_list_items` | Browse papers filtered by `library_id`, `collection` (key, ID, or folder name, with recursive subcollections by default), `tag`, or `item_type`. |
| `zotero_search_items` | Search papers across titles, authors, abstracts, venues, DOIs, arXiv IDs, tags, notes, and annotations. Pass `search_fulltext: true` to also search inside attached PDF full-text caches and get matching snippets. |
| `zotero_get_item` | Fetch complete bibliographic metadata, ordered authors, notes, PDF highlights/annotations, and resolved local file paths (`localFilePath`) for a paper's attachments by `item_key`. |
| `zotero_read_paper_fulltext` | Extract full text from a paper's attached PDF (or HTML/text snapshot) using `start_page` / `end_page` pagination or `search_term` across all pages. |
| `zotero_get_annotations` | Read or search PDF highlights, sticky notes, underlines, and user comments for a single `item_key`, an entire `collection`, or across a `library_id` (optionally filtered by `query` or `color`). |
| `zotero_list_tags` | List tags used across active Zotero papers sorted by frequency. |
| `zotero_export_bibtex` | Export ready-to-cite BibTeX entries for `item_keys` or an entire `collection` (preserving Better BibTeX `Citation Key:` values when present). |

## Recommended Workflows

### 1. Exploring Libraries & Collections
1. Call `zotero_list_libraries` or `zotero_list_collections` first when the user refers to a folder name, project, or shared group library. Users often keep papers in **Group Libraries** (`libraryID > 1`) in addition to **My Library** (`libraryID = 1`).
2. Call `zotero_list_items(collection="<name or key>")` to inspect papers inside that collection (nested subcollections are included automatically unless `include_subcollections: false` is set).

### 2. Finding Specific Papers or Topics
1. Start with `zotero_search_items(query="...")` for fast title/author/abstract/note/annotation matching.
2. If metadata search returns too few matches or the user is looking for a specific method, benchmark, dataset, or equation mentioned inside paper bodies, re-run with `zotero_search_items(query="...", search_fulltext=true)`.

### 3. Reading Papers & Synthesizing Evidence
1. Call `zotero_get_item(item_key="...")` first to inspect the full abstract, authors, notes, existing PDF highlights/comments, and attachment details.
2. To read the paper itself:
   - Read the introduction/method first with `zotero_read_paper_fulltext(item_key="...", start_page=1, end_page=6)`.
   - Jump directly to specific experiments, tables, or ablations across long PDFs with `zotero_read_paper_fulltext(item_key="...", search_term="ablation")`.
   - Continue reading further pages (`start_page=7, end_page=14`) when `hasMorePages` is `true`.
3. When referencing a local PDF from Zotero storage in your response, link to its `localFilePath` using a clickable `file:///` Markdown link.

### 4. Reviewing User Highlights & Notes
- For a single paper: call `zotero_get_item(item_key="...")` or `zotero_get_annotations(item_key="...")`.
- Across a project folder: call `zotero_get_annotations(collection="<folder name>")` to gather every highlight, page number (`pageLabel`), highlight color, and user comment in one step.
