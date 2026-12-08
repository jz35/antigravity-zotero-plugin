# Changelog

All notable changes to this project will be documented in this file.

## [2.0.0] - 2026-12-08

### Added
- **Interactive Zotero PDF Reader (MCP App)**:
  - Upgraded MCP server (`rpc.py`) to expose `ui://zotero/reader.html` (`text/html;profile=mcp-app`), tool `_meta` entrypoints (`aux_pane` and `global`), and `structuredContent`.
  - Built self-contained offline `PDF.js` + Preact reader UI (`ui/` → `server/zotero_server/assets/reader.html`) with collapsible library/collection drawer, multi-paper tabs, multi-PDF attachment switcher (`main`/`supp`/`appendix`), read-only Zotero highlight overlays, text selection, and rectangle formula/figure cropping.
  - Added App-Only streaming tools (`zotero_app_get_pdf_chunk`, `zotero_app_stage_crop`, `zotero_app_save_state`, `zotero_app_browse`, `zotero_app_get_crop_preview`) to stream large PDFs cleanly under the 1 MiB trajectory cap.
- **Project-Scoped `papers/` Archive & Experiment Linking**:
  - Added `zotero_archive_paper_note` and `zotero_get_project_notes` writing structured three-section `papers/<citekey>.md` notes with YAML frontmatter `zotero_key` deduplication, `papers/assets/<citekey>/*.png` crop promotion, and automatic `papers/INDEX.md` + `papers/references.bib` sync.
  - Added right-side collapsible "Project Notes" drawer in the reader with click-to-jump `[main p.X]` page anchors and one-click `.md` file opening.
  - Added `rules/AGENTS.md` and upgraded `skills/zotero-desktop/SKILL.md` so new experiment sessions automatically reuse archived `papers/` notes.

## [1.0.0] - 2026-12-08

### Added
- Initial release of **Zotero Desktop Plugin for Antigravity** (`zotero`).
- Zero-dependency Stdio JSON-RPC 2.0 MCP server (`server/zotero_mcp.py`) with 10 tools:
  - `zotero_status`, `zotero_list_libraries`, `zotero_list_collections`, `zotero_list_items`, `zotero_search_items`, `zotero_get_item`, `zotero_read_paper_fulltext`, `zotero_get_annotations`, `zotero_list_tags`, `zotero_export_bibtex`.
- Automatic cross-platform discovery of Zotero Desktop profiles (`profiles.ini` / `prefs.js`) and `ZOTERO_DATA_DIR` override.
- Lock-safe, `mtime`-cached read-only SQLite + WAL snapshot reader so queries work while Zotero Desktop is open or closed.
- Multi-backend PDF full-text extraction (`PyMuPDF` → `pypdf` → `pdftotext` → `.zotero-ft-cache`).
- Bundled `zotero-desktop` skill (`skills/zotero-desktop/SKILL.md`), SVG logo/banner, self-contained unit tests, and GitHub Actions CI matrix across Windows, macOS, and Linux.
