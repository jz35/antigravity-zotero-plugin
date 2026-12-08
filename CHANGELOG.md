# Changelog

All notable changes to this project will be documented in this file.

## [1.0.0] - 2026-12-08

### Added
- Initial release of **Zotero Desktop Plugin for Antigravity** (`zotero`).
- Zero-dependency Stdio JSON-RPC 2.0 MCP server (`server/zotero_mcp.py`) with 10 tools:
  - `zotero_status`, `zotero_list_libraries`, `zotero_list_collections`, `zotero_list_items`, `zotero_search_items`, `zotero_get_item`, `zotero_read_paper_fulltext`, `zotero_get_annotations`, `zotero_list_tags`, `zotero_export_bibtex`.
- Automatic cross-platform discovery of Zotero Desktop profiles (`profiles.ini` / `prefs.js`) and `ZOTERO_DATA_DIR` override.
- Lock-safe, `mtime`-cached read-only SQLite + WAL snapshot reader so queries work while Zotero Desktop is open or closed.
- Multi-backend PDF full-text extraction (`PyMuPDF` → `pypdf` → `pdftotext` → `.zotero-ft-cache`).
- Bundled `zotero-desktop` skill (`skills/zotero-desktop/SKILL.md`), SVG logo/banner, self-contained unit tests, and GitHub Actions CI matrix across Windows, macOS, and Linux.
