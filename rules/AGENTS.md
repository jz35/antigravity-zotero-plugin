# Project Paper Knowledge Base Convention

When working on code implementation, hyperparameter tuning, or experiments in a workspace that contains a `papers/INDEX.md` file:

1. Check `papers/INDEX.md` (or call `zotero_get_project_notes(workspace_dir=...)`) before re-reading full raw PDFs from Zotero, so you reuse previously archived takeaways, hyperparameters, and experiment reproduction notes.
2. When the user attaches a `[Zotero Paper Context]` block containing a `Cropped Region PNG Path`, call `read_file` on that PNG path to inspect the exact equation, table, or figure before answering.
3. Only archive Q&As or experiment findings into `papers/<citekey>.md` when the user asks to save/archive them (or clicks the reader's archive button), using `zotero_archive_paper_note` with the active workspace root directory.
