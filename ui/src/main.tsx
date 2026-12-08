import { render } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { z } from "zod";
import { LibraryDrawer } from "./components/LibraryDrawer";
import { PdfViewport } from "./components/PdfViewport";
import { ProjectNotesDrawer } from "./components/ProjectNotesDrawer";
import { SelectionPopover } from "./components/SelectionPopover";
import { TopToolbar } from "./components/TopToolbar";
import { callJsonTool, loadPdfBytes, pdfjsLib } from "./lib/pdfLoader";
import type {
  ActiveSelection,
  ArchivedQAEntry,
  HighlightRect,
  ProjectPaperNotes,
  ReaderInitPayload,
  ReaderPersistedState,
  ReaderTab,
  WorkspaceCandidate,
  ZoteroCollection,
  ZoteroItemDetail,
  ZoteroItemSummary,
  ZoteroLibrary,
} from "./lib/types";
import "./styles.css";

const mcpApp = new App({ name: "Zotero Paper Reader", version: "2.0.0" }, {});

function ZoteroReaderApp() {
  const [connected, setConnected] = useState(false);
  const [canUpdateContext, setCanUpdateContext] = useState(false);
  const [canSendMessage, setCanSendMessage] = useState(false);

  const [libraries, setLibraries] = useState<ZoteroLibrary[]>([]);
  const [collections, setCollections] = useState<ZoteroCollection[]>([]);
  const [browseItems, setBrowseItems] = useState<ZoteroItemSummary[]>([]);
  const [browseLoading, setBrowseLoading] = useState(false);

  const [tabs, setTabs] = useState<ReaderTab[]>([]);
  const [activeTabKey, setActiveTabKey] = useState<string | null>(null);
  const [activeItem, setActiveItem] = useState<ZoteroItemDetail | null>(null);
  const [activeAttachmentKey, setActiveAttachmentKey] = useState<string | null>(null);

  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [pdfLoadingMsg, setPdfLoadingMsg] = useState<string | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);
  const [zoom, setZoom] = useState(1.15);
  const [jumpRequest, setJumpRequest] = useState<{ page: number; seq: number } | null>(null);

  const [cropMode, setCropMode] = useState(false);
  const [libraryDrawerOpen, setLibraryDrawerOpen] = useState(true);
  const [notesDrawerOpen, setNotesDrawerOpen] = useState(false);
  const [activeWorkspace, setActiveWorkspace] = useState<string | null>(null);
  const [availableWorkspaces, setAvailableWorkspaces] = useState<WorkspaceCandidate[]>([]);
  const [projectNotes, setProjectNotes] = useState<ProjectPaperNotes | null>(null);
  const [notesLoading, setNotesLoading] = useState(false);

  const [selection, setSelection] = useState<ActiveSelection | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const jumpSeqRef = useRef(0);
  const pdfDocRef = useRef<PDFDocumentProxy | null>(null);

  const clearSelection = useCallback(() => {
    setSelection(null);
    try {
      window.getSelection()?.removeAllRanges();
    } catch {
      // Ignore selection clear errors
    }
  }, []);

  // Dismiss both the persistent highlight overlay and the floating popover when clicking elsewhere or pressing Escape
  useEffect(() => {
    if (!selection) return;
    const onDocMouseDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest(".selection-popover")) return;
      clearSelection();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") clearSelection();
    };
    document.addEventListener("mousedown", onDocMouseDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocMouseDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [selection, clearSelection]);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 2800);
  }, []);

  const persistState = useCallback(
    (patch: Partial<ReaderPersistedState>) => {
      if (!connected) return;
      callJsonTool(mcpApp, "zotero_app_save_state", patch as Record<string, unknown>).catch(() => {
        // Non-fatal background state save
      });
    },
    [connected],
  );

  const refreshProjectNotes = useCallback(
    async (ws: string | null, item: ZoteroItemDetail | null) => {
      if (!ws || !item) {
        setProjectNotes(null);
        return;
      }
      setNotesLoading(true);
      try {
        const res = await callJsonTool<ProjectPaperNotes>(mcpApp, "zotero_get_project_notes", {
          workspace_dir: ws,
          item_key: item.key,
          citekey: item.citekey,
        });
        setProjectNotes(res);
      } catch {
        setProjectNotes(null);
      } finally {
        setNotesLoading(false);
      }
    },
    [],
  );

  const loadPdfForItem = useCallback(
    async (item: ZoteroItemDetail, attKey: string | null, targetPage?: number | null) => {
      setPdfError(null);
      setSelection(null);
      setPdfLoadingMsg("正在加载 PDF...");
      try {
        const bytes = await loadPdfBytes(mcpApp, item.key, attKey, item.libraryID, (loaded, total) => {
          if (total > 0) {
            const pct = Math.min(100, Math.round((loaded / total) * 100));
            setPdfLoadingMsg(`正在流式加载 PDF (${pct}%)...`);
          }
        });
        const loadingTask = pdfjsLib.getDocument({
          data: bytes.slice(),
          useWorkerFetch: false,
          isEvalSupported: false,
        });
        const doc = await loadingTask.promise;
        if (pdfDocRef.current && pdfDocRef.current !== doc) {
          pdfDocRef.current.destroy().catch(() => {});
        }
        pdfDocRef.current = doc;
        setPdfDoc(doc);
        setTotalPages(doc.numPages);
        const startPage = Math.max(1, Math.min(targetPage || 1, doc.numPages));
        setCurrentPage(startPage);
        setPdfLoadingMsg(null);
        if (startPage > 1) {
          jumpSeqRef.current += 1;
          setJumpRequest({ page: startPage, seq: jumpSeqRef.current });
        }
      } catch (err) {
        setPdfDoc(null);
        setTotalPages(0);
        setPdfLoadingMsg(null);
        setPdfError(err instanceof Error ? err.message : String(err));
      }
    },
    [],
  );

  const applyInitPayload = useCallback(
    (payload: ReaderInitPayload) => {
      setLibraries(payload.libraries ?? []);
      setCollections(payload.collections ?? []);
      setBrowseItems(payload.initialItems?.items ?? []);
      const st = payload.state;
      if (st) {
        setTabs(st.openTabs ?? []);
        setActiveTabKey(st.activeTabKey ?? null);
        setActiveWorkspace(st.activeWorkspace ?? null);
        if (st.zoom) setZoom(st.zoom);
      }
      if (Array.isArray(payload.availableWorkspaces)) {
        setAvailableWorkspaces(payload.availableWorkspaces);
      }
      if (payload.activeItem) {
        const item = payload.activeItem;
        setActiveItem(item);
        setLibraryDrawerOpen(false);
        const pdfAtts = (item.attachments ?? []).filter(
          (a) => a.fileExists && (a.contentType === "application/pdf" || (a.filename ?? "").toLowerCase().endsWith(".pdf")),
        );
        const tabMatch = st?.openTabs?.find((t) => t.itemKey === item.key);
        const chosenAtt = payload.targetAttachmentKey || tabMatch?.attachmentKey || pdfAtts[0]?.attachmentKey || null;
        setActiveAttachmentKey(chosenAtt);
        setProjectNotes(payload.activeProjectNotes ?? null);
        loadPdfForItem(item, chosenAtt, payload.targetPage || tabMatch?.page || 1);
      }
    },
    [loadPdfForItem],
  );

  useEffect(() => {
    mcpApp.ontoolinput = () => {
      setPdfLoadingMsg("正在连接 Zotero 文库...");
    };
    mcpApp.ontoolresult = (result) => {
      const sc = result?.structuredContent as ReaderInitPayload | undefined;
      if (sc && Array.isArray(sc.libraries)) {
        applyInitPayload(sc);
      }
    };
    mcpApp.onhostcontextchanged = (ctx) => {
      if (ctx.theme) applyDocumentTheme(ctx.theme);
      if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    };

    mcpApp.connect().then(() => {
      setConnected(true);
      const ctx = mcpApp.getHostContext();
      if (ctx?.theme) applyDocumentTheme(ctx.theme);
      if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
      const caps = mcpApp.getHostCapabilities();
      setCanUpdateContext(Boolean(caps?.updateModelContext));
      setCanSendMessage(Boolean(caps?.message));
    });
  }, [applyInitPayload]);

  const openPaperByKey = async (itemKey: string, libraryId?: number, targetPage?: number) => {
    setSelection(null);
    setPdfLoadingMsg("正在获取论文详情...");
    try {
      const detail = await callJsonTool<ZoteroItemDetail>(mcpApp, "zotero_app_browse", {
        action: "item",
        item_key: itemKey,
        ...(libraryId !== undefined ? { library_id: libraryId } : {}),
      });
      const pdfAtts = (detail.attachments ?? []).filter(
        (a) => a.fileExists && (a.contentType === "application/pdf" || (a.filename ?? "").toLowerCase().endsWith(".pdf")),
      );
      const existingTab = tabs.find((t) => t.itemKey === detail.key);
      const chosenAtt = existingTab?.attachmentKey || pdfAtts[0]?.attachmentKey || null;
      const page = targetPage || existingTab?.page || 1;

      const nextTab: ReaderTab = {
        itemKey: detail.key,
        libraryID: detail.libraryID,
        title: detail.title,
        citekey: detail.citekey || detail.key,
        attachmentKey: chosenAtt,
        page,
      };
      const nextTabs = [nextTab, ...tabs.filter((t) => t.itemKey !== detail.key)].slice(0, 12);
      setTabs(nextTabs);
      setActiveTabKey(detail.key);
      setActiveItem(detail);
      setActiveAttachmentKey(chosenAtt);
      setLibraryDrawerOpen(false);
      persistState({ openTabs: nextTabs, activeTabKey: detail.key });

      refreshProjectNotes(activeWorkspace, detail);
      await loadPdfForItem(detail, chosenAtt, page);
    } catch (err) {
      setPdfLoadingMsg(null);
      setPdfError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCloseTab = (itemKey: string) => {
    const remaining = tabs.filter((t) => t.itemKey !== itemKey);
    setTabs(remaining);
    if (activeTabKey === itemKey) {
      const next = remaining[0] ?? null;
      setActiveTabKey(next ? next.itemKey : null);
      persistState({ openTabs: remaining, activeTabKey: next ? next.itemKey : null });
      if (next) {
        openPaperByKey(next.itemKey, next.libraryID, next.page);
      } else {
        setActiveItem(null);
        setPdfDoc(null);
        setTotalPages(0);
        setLibraryDrawerOpen(true);
      }
    } else {
      persistState({ openTabs: remaining });
    }
  };

  const handleFilterChange = async (opts: {
    libraryId?: number;
    collection?: string;
    query?: string;
    searchFulltext?: boolean;
  }) => {
    setBrowseLoading(true);
    try {
      if (opts.query) {
        const res = await callJsonTool<{ results: ZoteroItemSummary[] }>(mcpApp, "zotero_app_browse", {
          action: "search",
          query: opts.query,
          search_fulltext: Boolean(opts.searchFulltext),
          ...(opts.libraryId !== undefined ? { library_id: opts.libraryId } : {}),
          ...(opts.collection ? { collection: opts.collection } : {}),
          limit: 40,
        });
        setBrowseItems(res.results ?? []);
      } else {
        const res = await callJsonTool<{ items: ZoteroItemSummary[] }>(mcpApp, "zotero_app_browse", {
          action: "list",
          ...(opts.libraryId !== undefined ? { library_id: opts.libraryId } : {}),
          ...(opts.collection ? { collection: opts.collection } : {}),
          limit: 40,
        });
        setBrowseItems(res.items ?? []);
      }
    } catch (err) {
      showToast(`检索失败: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBrowseLoading(false);
    }
  };

  const currentAttachmentLabel = (() => {
    if (!activeItem) return "main";
    const match = (activeItem.attachments ?? []).find((a) => a.attachmentKey === activeAttachmentKey);
    return match?.label || "main";
  })();

  const buildSelectionContextBlock = (sel: ActiveSelection, item: ZoteroItemDetail): string => {
    const lines = [
      `[Zotero Paper Context]`,
      `Title: ${item.title}`,
      `Citekey: ${item.citekey || item.key} | Zotero Key: ${item.key} | Library ID: ${item.libraryID}`,
      `Location: [${sel.attachmentLabel} p.${sel.page}]` + (sel.attachmentKey ? ` (attachment_key=${sel.attachmentKey})` : ""),
    ];
    if (activeWorkspace) {
      lines.push(`Active Project Workspace: ${activeWorkspace}`);
    }
    if (sel.kind === "text" && sel.text) {
      lines.push(`Selected Excerpt:\n"""\n${sel.text}\n"""`);
    }
    if (sel.kind === "crop" && sel.cropPath) {
      lines.push(
        `Cropped Region PNG Path: ${sel.cropPath} (crop_id=${sel.cropId})`,
        `Note: Use read_file on the PNG path above to inspect the cropped equation/figure directly.`,
      );
    }
    return lines.join("\n");
  };

  const handleAttachContext = async () => {
    if (!selection || !activeItem) return;
    try {
      await mcpApp.updateModelContext({
        content: [{ type: "text", text: buildSelectionContextBlock(selection, activeItem) }],
      });
      clearSelection();
      showToast("已挂载到左侧聊天输入框，可直接打字提问");
    } catch (err) {
      showToast(`挂载失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleQuickAction = async (action: "explain" | "hyperparams" | "compare_code") => {
    if (!selection || !activeItem) return;
    const prompts: Record<typeof action, string> = {
      explain: "请结合论文上下文，通俗准确地解释这段选区中的核心公式、机制或推导过程。",
      hyperparams: "请从这段选区及周边上下文中提取所有关键超参数、训练设定与复现实现细节（并注明页码）。",
      compare_code: "请对照我当前项目代码库的实现，指出论文这段设计与现有代码的异同，以及如果要按论文复现需要改哪些文件。",
    };
    const fullText = `${buildSelectionContextBlock(selection, activeItem)}\n\n${prompts[action]}`;
    try {
      await mcpApp.sendMessage({
        role: "user",
        content: [{ type: "text", text: fullText }],
      });
      clearSelection();
      showToast("已发送快捷提问到左侧对话");
    } catch (err) {
      showToast(`发送失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRegionCropped = async (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
    x: number;
    y: number;
  }) => {
    if (!activeItem) return;
    try {
      const staged = await callJsonTool<{ cropId: string; cropPath: string }>(mcpApp, "zotero_app_stage_crop", {
        png_base64: payload.pngDataUrl,
        item_key: activeItem.key,
        attachment_label: currentAttachmentLabel,
        page: payload.page,
      });
      setSelection({
        kind: "crop",
        page: payload.page,
        attachmentLabel: currentAttachmentLabel,
        attachmentKey: activeAttachmentKey,
        highlightRects: payload.highlightRects,
        cropId: staged.cropId,
        cropPath: staged.cropPath,
        cropDataUrl: payload.pngDataUrl,
        x: payload.x,
        y: payload.y,
      });
      setCropMode(false);
    } catch (err) {
      showToast(`截图暂存失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRefreshWorkspaces = async () => {
    try {
      const res = await callJsonTool<{ activeWorkspace: string | null; workspaces: WorkspaceCandidate[] }>(
        mcpApp,
        "zotero_app_list_workspaces",
        {},
      );
      if (Array.isArray(res.workspaces)) {
        setAvailableWorkspaces(res.workspaces);
      }
      if (res.activeWorkspace && res.activeWorkspace !== activeWorkspace) {
        setActiveWorkspace(res.activeWorkspace);
      }
    } catch {
      // Non-fatal
    }
  };

  const handlePickWorkspaceNative = async () => {
    try {
      const res = await callJsonTool<{
        cancelled: boolean;
        activeWorkspace: string | null;
        workspaces?: WorkspaceCandidate[];
      }>(mcpApp, "zotero_app_pick_workspace", {});
      if (!res.cancelled && res.activeWorkspace) {
        setActiveWorkspace(res.activeWorkspace);
        if (Array.isArray(res.workspaces)) setAvailableWorkspaces(res.workspaces);
        if (activeItem) refreshProjectNotes(res.activeWorkspace, activeItem);
        showToast("已绑定所选实验项目目录");
      }
    } catch (err) {
      showToast(`打开文件夹选择器失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleBindCurrentChatWorkspace = async () => {
    const itemHint = activeItem ? `（保持当前论文 item_key=${activeItem.key}, page=${currentPage}）` : "";
    try {
      await mcpApp.sendMessage({
        role: "user",
        content: [
          {
            type: "text",
            text: `请立即调用 zotero_open_reader，传入当前对话所在的 workspace_dir 将 Zotero Reader 自动绑定到当前项目${itemHint}。`,
          },
        ],
      });
      showToast("正在自动绑定当前对话项目...");
    } catch (err) {
      showToast(`自动绑定失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleArchiveLastQA = async () => {
    if (!activeItem) return;
    const msg = [
      `请调用 zotero_archive_paper_note，将我们刚才围绕论文《${activeItem.title}》(item_key=${activeItem.key}, citekey=${activeItem.citekey || activeItem.key}, 位置=[${currentAttachmentLabel} p.${currentPage}]) 讨论的问答与结论按需归档到当前实验项目的 papers/<citekey>.md 中。`,
      `如果刚才的讨论包含框选截图 crop_id/crop_path、提取的超参或关联的当前项目代码路径，请一并归档并更新 papers/INDEX.md 与 papers/references.bib。`,
    ].join("\n");
    try {
      await mcpApp.sendMessage({ role: "user", content: [{ type: "text", text: msg }] });
      showToast("已通知 Agent 归档本次问答到项目 papers/");
    } catch (err) {
      showToast(`触发归档失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleOpenMarkdownFile = async (uri: string) => {
    try {
      await mcpApp.request(
        {
          method: "com.google.antigravity/toggle-aux-pane",
          params: { tabType: "fileView", uri },
        } as unknown as Parameters<typeof mcpApp.request>[0],
        z.object({ isError: z.boolean().optional() }).passthrough(),
      );
    } catch {
      showToast("当前视图不支持侧栏打开文件");
    }
  };

  const handleJumpToAnchor = async (attLabel: string | null, page: number) => {
    if (!activeItem) return;
    if (attLabel) {
      const targetAtt = (activeItem.attachments ?? []).find((a) => a.label === attLabel);
      if (targetAtt && targetAtt.attachmentKey !== activeAttachmentKey) {
        setActiveAttachmentKey(targetAtt.attachmentKey);
        await loadPdfForItem(activeItem, targetAtt.attachmentKey, page);
        return;
      }
    }
    setCurrentPage(page);
    jumpSeqRef.current += 1;
    setJumpRequest({ page, seq: jumpSeqRef.current });
  };

  const handleAttachArchivedQA = async (entry: ArchivedQAEntry) => {
    if (!activeItem) return;
    const anchor = entry.page ? `[${entry.attachmentLabel || "main"} p.${entry.page}]` : "";
    const text = [
      `[Archived Project Paper Note]`,
      `Paper: ${activeItem.title} (${activeItem.citekey || activeItem.key}) ${anchor}`,
      `Question: ${entry.question}`,
      `Notes:\n${entry.body}`,
    ].join("\n");
    try {
      await mcpApp.updateModelContext({ content: [{ type: "text", text }] });
      showToast("已将历史归档结论挂载到聊天输入框");
    } catch (err) {
      showToast(`挂载失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  return (
    <div class="reader-shell">
      <TopToolbar
        tabs={tabs}
        activeTabKey={activeTabKey}
        activeItem={activeItem}
        activeAttachmentKey={activeAttachmentKey}
        currentPage={currentPage}
        totalPages={totalPages}
        zoom={zoom}
        cropMode={cropMode}
        libraryDrawerOpen={libraryDrawerOpen}
        notesDrawerOpen={notesDrawerOpen}
        activeWorkspace={activeWorkspace}
        availableWorkspaces={availableWorkspaces}
        canSendMessage={canSendMessage}
        onToggleLibraryDrawer={() => setLibraryDrawerOpen((v) => !v)}
        onToggleNotesDrawer={() => {
          setNotesDrawerOpen((v) => {
            if (!v && activeWorkspace && activeItem) {
              refreshProjectNotes(activeWorkspace, activeItem);
            }
            return !v;
          });
        }}
        onSelectTab={(key) => {
          const tab = tabs.find((t) => t.itemKey === key);
          if (tab) openPaperByKey(tab.itemKey, tab.libraryID, tab.page);
        }}
        onCloseTab={handleCloseTab}
        onSelectAttachment={(attKey) => {
          if (!activeItem) return;
          setActiveAttachmentKey(attKey);
          const nextTabs = tabs.map((t) =>
            t.itemKey === activeItem.key ? { ...t, attachmentKey: attKey, page: 1 } : t,
          );
          setTabs(nextTabs);
          persistState({ openTabs: nextTabs });
          loadPdfForItem(activeItem, attKey, 1);
        }}
        onJumpPage={(p) => {
          setCurrentPage(p);
          jumpSeqRef.current += 1;
          setJumpRequest({ page: p, seq: jumpSeqRef.current });
        }}
        onZoomChange={(zVal) => {
          setZoom(zVal);
          persistState({ zoom: zVal });
        }}
        onToggleCropMode={() => {
          setSelection(null);
          setCropMode((v) => !v);
        }}
        onArchiveLastQA={handleArchiveLastQA}
        onWorkspaceChange={(ws) => {
          setActiveWorkspace(ws);
          persistState({ activeWorkspace: ws });
          if (activeItem) refreshProjectNotes(ws, activeItem);
          showToast("已切换实验项目目录");
        }}
        onPickWorkspaceNative={handlePickWorkspaceNative}
        onBindCurrentChatWorkspace={handleBindCurrentChatWorkspace}
        onRefreshWorkspaces={handleRefreshWorkspaces}
      />

      <div class="reader-body">
        {libraryDrawerOpen && (
          <LibraryDrawer
            libraries={libraries}
            collections={collections}
            items={browseItems}
            activeItemKey={activeTabKey}
            loading={browseLoading}
            onFilterChange={handleFilterChange}
            onOpenPaper={(it) => openPaperByKey(it.key, it.libraryID)}
            onClose={() => setLibraryDrawerOpen(false)}
          />
        )}

        <main style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
          {pdfLoadingMsg ? (
            <div class="empty-state">{pdfLoadingMsg}</div>
          ) : pdfError ? (
            <div class="empty-state">
              <div style={{ color: "var(--danger)", fontWeight: 600 }}>无法加载 PDF</div>
              <div style={{ maxWidth: "420px", fontSize: "12px" }}>{pdfError}</div>
            </div>
          ) : pdfDoc && activeItem ? (
            <PdfViewport
              pdfDoc={pdfDoc}
              zoom={zoom}
              cropMode={cropMode}
              jumpRequest={jumpRequest}
              annotations={activeItem.annotations ?? []}
              attachmentLabel={currentAttachmentLabel}
              attachmentKey={activeAttachmentKey}
              activeSelection={selection}
              onCurrentPageChange={setCurrentPage}
              onTextSelected={(p) =>
                setSelection({
                  kind: "text",
                  page: p.page,
                  attachmentLabel: currentAttachmentLabel,
                  attachmentKey: activeAttachmentKey,
                  text: p.text,
                  highlightRects: p.highlightRects,
                  x: p.x,
                  y: p.y,
                })
              }
              onRegionCropped={handleRegionCropped}
            />
          ) : (
            <div class="empty-state">
              <div style={{ fontSize: "15px", fontWeight: 600 }}>Zotero Paper Reader</div>
              <div style={{ maxWidth: "360px", lineHeight: 1.5 }}>
                点击左上角「📚 文库」浏览或搜索你的 Zotero 论文，或直接在左侧对话中让 Agent 打开任意论文并跳到指定页码。
              </div>
              {!libraryDrawerOpen && (
                <button class="btn primary" onClick={() => setLibraryDrawerOpen(true)}>
                  打开 Zotero 文库
                </button>
              )}
            </div>
          )}
        </main>

        {notesDrawerOpen && (
          <ProjectNotesDrawer
            app={mcpApp}
            workspaceDir={activeWorkspace}
            notes={projectNotes}
            loading={notesLoading}
            canUpdateContext={canUpdateContext}
            canSendMessage={canSendMessage}
            onRefresh={() => refreshProjectNotes(activeWorkspace, activeItem)}
            onPickWorkspaceNative={handlePickWorkspaceNative}
            onBindCurrentChatWorkspace={handleBindCurrentChatWorkspace}
            onOpenMarkdownFile={handleOpenMarkdownFile}
            onJumpToAnchor={handleJumpToAnchor}
            onAttachArchivedQA={handleAttachArchivedQA}
            onClose={() => setNotesDrawerOpen(false)}
          />
        )}
      </div>

      {selection && activeItem && (
        <SelectionPopover
          selection={selection}
          item={activeItem}
          canUpdateContext={canUpdateContext}
          canSendMessage={canSendMessage}
          onAttachContext={handleAttachContext}
          onQuickAction={handleQuickAction}
          onClose={clearSelection}
        />
      )}

      {toast && <div class="toast">{toast}</div>}
    </div>
  );
}

render(<ZoteroReaderApp />, document.getElementById("app")!);
