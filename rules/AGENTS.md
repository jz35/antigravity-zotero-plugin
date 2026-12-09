# Project Paper Knowledge Base Convention

When working on code implementation, hyperparameter tuning, or experiments in a workspace that contains a `papers/INDEX.md` file:

1. Check `papers/INDEX.md` (or call `zotero_get_project_notes(workspace_dir=...)`) before re-reading full raw PDFs from Zotero, so you reuse previously archived takeaways, hyperparameters, and experiment reproduction notes.
2. When the user attaches a `[Zotero Paper Context]` block containing a `Cropped Region PNG Path`, call `read_file` on that PNG path to inspect the exact equation, table, or figure before answering.
3. Whenever you call `zotero_open_reader` inside a project conversation—or notice a `[Zotero Paper Context]` block whose `Active Project Workspace` is missing or differs from the current active workspace—always pass `workspace_dir="<current active workspace root>"` to `zotero_open_reader` so the reader automatically stays bound to the current project without asking the user to enter a path.
4. Only archive Q&As or experiment findings into `papers/<citekey>.md` when the user asks to save/archive them (or clicks the reader's archive button), using `zotero_archive_paper_note` with the active workspace root directory.
5. Whenever `[Zotero Paper Context]` or the user's archive request includes an `Annotation ID` (e.g., `ann_1234abcd` or `zotero:ABCD1234`), always pass `annotation_id`, the current `conversation_id` (from `ANTIGRAVITY_CONVERSATION_ID` or conversation context if available), and a concise `conversation_title` to `zotero_archive_paper_note` so the archived Q&A and clickable `conversation://` link stay bound to that PDF highlight/crop.
