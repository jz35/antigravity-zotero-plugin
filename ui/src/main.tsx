import { render } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { z } from "zod";
import { AnnotationsDrawer, type AnnotationScope } from "./components/AnnotationsDrawer";
import { LibraryDrawer } from "./components/LibraryDrawer";
import { PdfViewport, type SelectedAnnotationEvent } from "./components/PdfViewport";
import { ProjectNotesDrawer } from "./components/ProjectNotesDrawer";
import { SelectionPopover } from "./components/SelectionPopover";
import { TopToolbar } from "./components/TopToolbar";
import { callJsonTool, loadPdfBytes, pdfjsLib } from "./lib/pdfLoader";
import type {
  ActiveSelection,
  AllPapersAnnotationsPayload,
  AnnotationThread,
  ArchivedQAEntry,
  HighlightRect,
  PaperAnnotation,
  PaperAnnotationsPayload,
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
  const [rightDrawerTab, setRightDrawerTab] = useState<"annotations" | "notes">("annotations");
  const [rightDrawerWidth, setRightDrawerWidth] = useState(340);
  const [isResizingRightDrawer, setIsResizingRightDrawer] = useState(false);
  const [annotationScope, setAnnotationScope] = useState<AnnotationScope>("current");
  const [activeWorkspace, setActiveWorkspace] = useState<string | null>(null);
  const [availableWorkspaces, setAvailableWorkspaces] = useState<WorkspaceCandidate[]>([]);
  const [projectNotes, setProjectNotes] = useState<ProjectPaperNotes | null>(null);
  const [notesLoading, setNotesLoading] = useState(false);
  const [paperAnnotations, setPaperAnnotations] = useState<PaperAnnotationsPayload | null>(null);
  const [annotationsLoading, setAnnotationsLoading] = useState(false);
  const [allPapersAnnotations, setAllPapersAnnotations] = useState<AllPapersAnnotationsPayload | null>(null);
  const [allAnnotationsLoading, setAllAnnotationsLoading] = useState(false);
  const [selectedAnnotationId, setSelectedAnnotationId] = useState<string | null>(null);
  const [focusedAnnotationId, setFocusedAnnotationId] = useState<string | null>(null);

  const [selection, setSelection] = useState<ActiveSelection | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const jumpSeqRef = useRef(0);
  const pdfDocRef = useRef<PDFDocumentProxy | null>(null);
  const focusTimerRef = useRef<number | null>(null);
  const rightDrawerWidthRef = useRef(340);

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

  const flashFocusAnnotation = useCallback((id: string) => {
    if (focusTimerRef.current !== null) {
      window.clearTimeout(focusTimerRef.current);
    }
    setFocusedAnnotationId(id);
    focusTimerRef.current = window.setTimeout(() => {
      setFocusedAnnotationId((cur) => (cur === id ? null : cur));
    }, 2400);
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

  const refreshPaperAnnotations = useCallback(
    async (ws: string | null, item: ZoteroItemDetail | null) => {
      if (!item) {
        setPaperAnnotations(null);
        return;
      }
      setAnnotationsLoading(true);
      try {
        const res = await callJsonTool<PaperAnnotationsPayload>(mcpApp, "zotero_app_annotations", {
          action: "list",
          workspace_dir: ws,
          item_key: item.key,
          citekey: item.citekey,
        });
        setPaperAnnotations(res);
      } catch {
        setPaperAnnotations(null);
      } finally {
        setAnnotationsLoading(false);
      }
    },
    [],
  );

  const refreshAllPapersAnnotations = useCallback(async (ws: string | null) => {
    setAllAnnotationsLoading(true);
    try {
      const res = await callJsonTool<AllPapersAnnotationsPayload>(mcpApp, "zotero_app_annotations", {
        action: "list_all",
        workspace_dir: ws,
      });
      setAllPapersAnnotations(res);
    } catch {
      setAllPapersAnnotations(null);
    } finally {
      setAllAnnotationsLoading(false);
    }
  }, []);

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
        if (st.rightDrawerWidth) {
          const w = Math.max(240, Math.min(st.rightDrawerWidth, 960));
          setRightDrawerWidth(w);
          rightDrawerWidthRef.current = w;
        }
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
        setPaperAnnotations(payload.activeAnnotations ?? null);
        setSelectedAnnotationId(null);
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

  const openPaperByKey = async (
    itemKey: string,
    libraryId?: number,
    targetPage?: number,
    targetAttachmentKey?: string,
    selectAnnotationId?: string | null,
  ) => {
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
      const chosenAtt = targetAttachmentKey || existingTab?.attachmentKey || pdfAtts[0]?.attachmentKey || null;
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

      setSelectedAnnotationId(selectAnnotationId ?? null);
      if (selectAnnotationId) {
        flashFocusAnnotation(selectAnnotationId);
      }
      refreshProjectNotes(activeWorkspace, detail);
      refreshPaperAnnotations(activeWorkspace, detail);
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

  // Merge sidecar annotations (local + anchored Zotero) with remaining Zotero native highlights
  const { mergedAnnotations, zoteroThreadsByKey } = (() => {
    const sidecar = paperAnnotations?.annotations ?? [];
    const threadsMap: Record<string, number> = {};
    const sidecarIds = new Set<string>();
    for (const a of sidecar) {
      sidecarIds.add(a.id);
      if (a.source === "zotero" && a.zoteroAnnotationKey) {
        threadsMap[a.zoteroAnnotationKey.toUpperCase()] = a.threads.length;
      }
    }
    const merged: PaperAnnotation[] = [...sidecar];
    if (activeItem?.annotations) {
      for (const za of activeItem.annotations) {
        const zk = za.annotationKey.toUpperCase();
        const zid = `zotero:${zk}`;
        if (sidecarIds.has(zid)) continue;
        const attMatch = (activeItem.attachments ?? []).find(
          (att) => att.attachmentKey.toUpperCase() === za.attachmentKey.toUpperCase(),
        );
        const pageNum =
          typeof za.position?.pageIndex === "number"
            ? za.position.pageIndex + 1
            : parseInt(za.pageLabel || "1", 10) || 1;
        merged.push({
          id: zid,
          source: "zotero",
          zoteroAnnotationKey: zk,
          kind: "text",
          attachmentKey: za.attachmentKey,
          attachmentLabel: attMatch?.label || "main",
          page: pageNum,
          color: za.color || "#ffd400",
          rects: za.position?.rects ?? [],
          text: za.text,
          comment: za.comment,
          cropRelPath: null,
          cropAbsPath: null,
          createdAt: "",
          updatedAt: "",
          threads: [],
        });
      }
    }
    return { mergedAnnotations: merged, zoteroThreadsByKey: threadsMap };
  })();

  const buildSelectionContextBlock = (
    sel: ActiveSelection,
    item: ZoteroItemDetail,
    annotationId?: string | null,
    overrideCropPath?: string | null,
  ): string => {
    const lines = [
      `[Zotero Paper Context]`,
      `Title: ${item.title}`,
      `Citekey: ${item.citekey || item.key} | Zotero Key: ${item.key} | Library ID: ${item.libraryID}`,
      `Location: [${sel.attachmentLabel} p.${sel.page}]` + (sel.attachmentKey ? ` (attachment_key=${sel.attachmentKey})` : ""),
    ];
    if (annotationId) {
      lines.push(`Annotation ID: ${annotationId}`);
      lines.push(`Auto-Archive: enabled (after answering, automatically bind conversation_id and archive/update the distilled conclusion via zotero_archive_paper_note)`);
    }
    if (activeWorkspace) {
      lines.push(`Active Project Workspace: ${activeWorkspace}`);
    }
    if (sel.kind === "text" && sel.text) {
      lines.push(`Selected Excerpt:\n"""\n${sel.text}\n"""`);
    }
    const finalCropPath = overrideCropPath || sel.cropPath;
    if (sel.kind === "crop" && finalCropPath) {
      lines.push(
        `Cropped Region PNG Path: ${finalCropPath} (crop_id=${sel.cropId})`,
        `Note: Use read_file on the PNG path above to inspect the cropped equation/figure directly.`,
      );
    }
    return lines.join("\n");
  };

  const buildAnnotationContextBlock = (ann: PaperAnnotation, item: ZoteroItemDetail): string => {
    const lines = [
      `[Zotero Paper Context]`,
      `Title: ${item.title}`,
      `Citekey: ${item.citekey || item.key} | Zotero Key: ${item.key} | Library ID: ${item.libraryID}`,
      `Location: [${ann.attachmentLabel} p.${ann.page}]` + (ann.attachmentKey ? ` (attachment_key=${ann.attachmentKey})` : ""),
      `Annotation ID: ${ann.id}`,
      `Auto-Archive: enabled (after answering, automatically bind conversation_id and archive/update the distilled conclusion via zotero_archive_paper_note)`,
    ];
    if (activeWorkspace) {
      lines.push(`Active Project Workspace: ${activeWorkspace}`);
    }
    if (ann.text) {
      lines.push(`Selected Excerpt:\n"""\n${ann.text}\n"""`);
    }
    if (ann.cropAbsPath) {
      lines.push(
        `Cropped Region PNG Path: ${ann.cropAbsPath}`,
        `Note: Use read_file on the PNG path above to inspect the cropped equation/figure directly.`,
      );
    }
    if (ann.comment) {
      lines.push(`Annotation Note: ${ann.comment}`);
    }
    if (ann.threads.length > 0) {
      lines.push(`Prior Linked Threads (${ann.threads.length}):`);
      for (const thr of ann.threads.slice(0, 5)) {
        const snippet = thr.answer ? ` — ${thr.answer.replace(/\s+/g, " ").slice(0, 160)}` : "";
        const conv = thr.conversationId ? ` [conversation://${thr.conversationId}]` : "";
        lines.push(`- ${thr.title}${conv}${snippet}`);
      }
    }
    return lines.join("\n");
  };

  const createAnnotationFromSelection = async (
    sel: ActiveSelection,
    item: ZoteroItemDetail,
    color: string,
  ): Promise<PaperAnnotation> => {
    const res = await callJsonTool<{ annotation: PaperAnnotation; payload: PaperAnnotationsPayload }>(
      mcpApp,
      "zotero_app_annotations",
      {
        action: "create",
        workspace_dir: activeWorkspace,
        item_key: item.key,
        library_id: item.libraryID,
        kind: sel.kind,
        page: sel.page,
        rects: sel.pdfRects ?? [],
        color,
        attachment_key: sel.attachmentKey,
        attachment_label: sel.attachmentLabel,
        text: sel.text ?? null,
        crop_id: sel.cropId ?? null,
        crop_path: sel.cropPath ?? null,
      },
    );
    setPaperAnnotations(res.payload);
    return res.annotation;
  };

  const ensurePersistedAnnotation = async (ann: PaperAnnotation): Promise<PaperAnnotation> => {
    if (ann.source !== "zotero" || !activeItem) return ann;
    const alreadySaved = (paperAnnotations?.annotations ?? []).some((a) => a.id === ann.id);
    if (alreadySaved) return ann;
    const res = await callJsonTool<{ annotation: PaperAnnotation; payload: PaperAnnotationsPayload }>(
      mcpApp,
      "zotero_app_annotations",
      {
        action: "ensure_zotero",
        workspace_dir: activeWorkspace,
        item_key: activeItem.key,
        library_id: activeItem.libraryID,
        zotero_annotation_key: ann.zoteroAnnotationKey || ann.id.replace(/^zotero:/i, ""),
        page: ann.page,
        attachment_key: ann.attachmentKey,
        attachment_label: ann.attachmentLabel,
        text: ann.text,
        comment: ann.comment,
        color: ann.color,
        rects: ann.rects,
      },
    );
    setPaperAnnotations(res.payload);
    return res.annotation;
  };

  const extractConversationIdFromMessageResult = (res: unknown): string | null => {
    if (!res || typeof res !== "object") return null;
    const meta = (res as Record<string, unknown>)._meta as Record<string, unknown> | undefined;
    const agyMsg = meta?.["com.google.antigravity/message"] as Record<string, unknown> | undefined;
    const cid = agyMsg?.conversationId;
    return typeof cid === "string" && cid.trim() ? cid.trim() : null;
  };

  const handleSaveAnnotationOnly = async (color: string) => {
    if (!selection || !activeItem) return;
    try {
      const ann = await createAnnotationFromSelection(selection, activeItem, color);
      clearSelection();
      setNotesDrawerOpen(true);
      setRightDrawerTab("annotations");
      setSelectedAnnotationId(ann.id);
      flashFocusAnnotation(ann.id);
      showToast("已保存为持久 PDF 批注");
    } catch (err) {
      showToast(`保存批注失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleAttachContext = async (color: string, autoSave: boolean) => {
    if (!selection || !activeItem) return;
    try {
      let annId: string | null = null;
      let cropAbs: string | null = null;
      if (autoSave) {
        const ann = await createAnnotationFromSelection(selection, activeItem, color);
        annId = ann.id;
        cropAbs = ann.cropAbsPath;
        setSelectedAnnotationId(ann.id);
      }
      await mcpApp.updateModelContext({
        content: [
          {
            type: "text",
            text: buildSelectionContextBlock(selection, activeItem, annId, cropAbs),
          },
        ],
      });
      clearSelection();
      showToast(annId ? "已保存批注并挂载到左侧输入框" : "已挂载到左侧聊天输入框，可直接打字提问");
    } catch (err) {
      showToast(`挂载失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleQuickAction = async (
    action: "explain" | "hyperparams" | "compare_code",
    color: string,
    autoSave: boolean,
  ) => {
    if (!selection || !activeItem) return;
    const prompts: Record<typeof action, string> = {
      explain: "请结合论文上下文，通俗准确地解释这段选区中的核心公式、机制或推导过程。",
      hyperparams: "请从这段选区及周边上下文中提取所有关键超参数、训练设定与复现实现细节（并注明页码）。",
      compare_code: "请对照我当前项目代码库的实现，指出论文这段设计与现有代码的异同，以及如果要按论文复现需要改哪些文件。",
    };
    const actionTitles: Record<typeof action, string> = {
      explain: "解释公式/段落",
      hyperparams: "提取超参与实现细节",
      compare_code: "对照当前项目代码",
    };
    try {
      let ann: PaperAnnotation | null = null;
      if (autoSave) {
        ann = await createAnnotationFromSelection(selection, activeItem, color);
        setSelectedAnnotationId(ann.id);
      }
      const fullText = `${buildSelectionContextBlock(selection, activeItem, ann?.id, ann?.cropAbsPath)}\n\n${prompts[action]}`;
      const msgRes = await mcpApp.sendMessage({
        role: "user",
        content: [{ type: "text", text: fullText }],
      });
      if (ann) {
        const convId = extractConversationIdFromMessageResult(msgRes);
        const threadTitle = selection.text
          ? `${actionTitles[action]}：${selection.text.slice(0, 28)}`
          : `${actionTitles[action]} (p.${selection.page})`;
        const thrRes = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
          mcpApp,
          "zotero_app_annotations",
          {
            action: "add_thread",
            workspace_dir: activeWorkspace,
            item_key: activeItem.key,
            citekey: activeItem.citekey,
            annotation_id: ann.id,
            title: threadTitle,
            mode: "linked_chat",
            conversation_id: convId,
            conversation_title: threadTitle,
          },
        );
        setPaperAnnotations(thrRes.payload);
      }
      clearSelection();
      showToast(ann ? "已保存批注并发送快捷提问" : "已发送快捷提问到左侧对话");
    } catch (err) {
      showToast(`发送失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleAskInNewChat = async (color: string) => {
    if (!selection || !activeItem) return;
    try {
      const ann = await createAnnotationFromSelection(selection, activeItem, color);
      const ctxBlock = buildSelectionContextBlock(selection, activeItem, ann.id, ann.cropAbsPath);
      const prompt = `${ctxBlock}\n\n请围绕以上论文选区进行深入精读与解答。`;
      const msgRes = await mcpApp.sendMessage({
        role: "user",
        content: [{ type: "text", text: prompt }],
        _meta: { "com.google.antigravity/message": { target: "new" } },
      } as unknown as Parameters<typeof mcpApp.sendMessage>[0]);
      const convId = extractConversationIdFromMessageResult(msgRes);
      const title = selection.text
        ? selection.text.replace(/\s+/g, " ").slice(0, 36)
        : `p.${selection.page} 框选区域讨论`;
      const thrRes = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
        mcpApp,
        "zotero_app_annotations",
        {
          action: "add_thread",
          workspace_dir: activeWorkspace,
          item_key: activeItem.key,
          citekey: activeItem.citekey,
          annotation_id: ann.id,
          title,
          mode: "linked_chat",
          conversation_id: convId,
          conversation_title: title,
        },
      );
      setPaperAnnotations(thrRes.payload);
      clearSelection();
      setNotesDrawerOpen(true);
      setRightDrawerTab("annotations");
      setSelectedAnnotationId(ann.id);
      flashFocusAnnotation(ann.id);
      showToast(convId ? "已开启新对话并绑定到该批注" : "已保存批注并在新对话中发起提问");
    } catch (err) {
      showToast(`开启新对话失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRegionCropped = async (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
    pdfRects: number[][];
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
        pdfRects: payload.pdfRects,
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
        if (activeItem) {
          refreshProjectNotes(res.activeWorkspace, activeItem);
          refreshPaperAnnotations(res.activeWorkspace, activeItem);
        }
        refreshAllPapersAnnotations(res.activeWorkspace);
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
    const annHint = selectedAnnotationId ? `, annotation_id=${selectedAnnotationId}` : "";
    const msg = [
      `请调用 zotero_archive_paper_note，将我们刚才围绕论文《${activeItem.title}》(item_key=${activeItem.key}, citekey=${activeItem.citekey || activeItem.key}, 位置=[${currentAttachmentLabel} p.${currentPage}]${annHint}) 讨论的问答与结论按需归档到当前实验项目的 papers/<citekey>.md 中。`,
      `如果上下文中包含 Annotation ID 或当前对话 ID，请一并传入 annotation_id 与 conversation_id；如果包含框选截图、超参或关联代码路径，也请一并归档并更新 papers/INDEX.md 与 papers/references.bib。`,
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

  const handleSelectPdfAnnotation = (ev: SelectedAnnotationEvent) => {
    clearSelection();
    setNotesDrawerOpen(true);
    setRightDrawerTab("annotations");
    setAnnotationScope("current");
    setSelectedAnnotationId(ev.id);
    flashFocusAnnotation(ev.id);
  };

  const handleOpenPaperAnnotation = async (
    itemKey: string,
    libraryId: number | null,
    ann: PaperAnnotation,
  ) => {
    setNotesDrawerOpen(true);
    setRightDrawerTab("annotations");
    setAnnotationScope("current");
    if (activeItem && activeItem.key.toUpperCase() === itemKey.toUpperCase()) {
      setSelectedAnnotationId(ann.id);
      await handleJumpToAnnotation(ann);
      return;
    }
    await openPaperByKey(
      itemKey,
      libraryId ?? undefined,
      ann.page,
      ann.attachmentKey ?? undefined,
      ann.id,
    );
  };

  const handleOpenExternalLink = useCallback(
    async (url: string) => {
      try {
        await mcpApp.openLink({ url });
      } catch {
        showToast(`链接：${url}`);
      }
    },
    [showToast],
  );

  const handleStartResizeRightDrawer = (e: MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = rightDrawerWidthRef.current;
    setIsResizingRightDrawer(true);

    const onMouseMove = (ev: MouseEvent) => {
      const maxW = Math.min(960, Math.floor(window.innerWidth * 0.78));
      const nextW = Math.max(240, Math.min(maxW, Math.round(startWidth + (startX - ev.clientX))));
      rightDrawerWidthRef.current = nextW;
      setRightDrawerWidth(nextW);
    };

    const onMouseUp = () => {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      setIsResizingRightDrawer(false);
      persistState({ rightDrawerWidth: rightDrawerWidthRef.current });
    };

    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
  };

  const handleJumpToAnnotation = async (ann: PaperAnnotation) => {
    await handleJumpToAnchor(ann.attachmentLabel, ann.page);
    flashFocusAnnotation(ann.id);
  };

  const handleUpdateAnnotation = async (
    ann: PaperAnnotation,
    patch: { color?: string; comment?: string },
  ) => {
    if (!activeItem) return;
    try {
      const persisted = await ensurePersistedAnnotation(ann);
      const res = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
        mcpApp,
        "zotero_app_annotations",
        {
          action: "update",
          workspace_dir: activeWorkspace,
          item_key: activeItem.key,
          citekey: activeItem.citekey,
          annotation_id: persisted.id,
          ...patch,
        },
      );
      setPaperAnnotations(res.payload);
      showToast("已更新批注");
    } catch (err) {
      showToast(`更新批注失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDeleteAnnotation = async (ann: PaperAnnotation) => {
    if (!activeItem) return;
    try {
      const res = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
        mcpApp,
        "zotero_app_annotations",
        {
          action: "delete",
          workspace_dir: activeWorkspace,
          item_key: activeItem.key,
          citekey: activeItem.citekey,
          annotation_id: ann.id,
        },
      );
      setPaperAnnotations(res.payload);
      setSelectedAnnotationId(null);
      showToast("已删除本地批注");
    } catch (err) {
      showToast(`删除失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDeleteThread = async (ann: PaperAnnotation, threadId: string) => {
    if (!activeItem) return;
    try {
      const res = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
        mcpApp,
        "zotero_app_annotations",
        {
          action: "delete_thread",
          workspace_dir: activeWorkspace,
          item_key: activeItem.key,
          citekey: activeItem.citekey,
          annotation_id: ann.id,
          thread_id: threadId,
        },
      );
      setPaperAnnotations(res.payload);
      showToast("已移除对话关联");
    } catch (err) {
      showToast(`移除失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleFollowUpInCurrentChat = async (ann: PaperAnnotation) => {
    if (!activeItem) return;
    try {
      const persisted = await ensurePersistedAnnotation(ann);
      const text = buildAnnotationContextBlock(persisted, activeItem);
      await mcpApp.updateModelContext({ content: [{ type: "text", text }] });
      showToast("已挂载该批注及关联对话到聊天输入框");
    } catch (err) {
      showToast(`挂载失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleStartNewChatForAnnotation = async (ann: PaperAnnotation) => {
    if (!activeItem) return;
    try {
      const persisted = await ensurePersistedAnnotation(ann);
      const ctx = buildAnnotationContextBlock(persisted, activeItem);
      const prompt = `${ctx}\n\n请围绕该批注开启一段新的讨论。`;
      const msgRes = await mcpApp.sendMessage({
        role: "user",
        content: [{ type: "text", text: prompt }],
        _meta: { "com.google.antigravity/message": { target: "new" } },
      } as unknown as Parameters<typeof mcpApp.sendMessage>[0]);
      const convId = extractConversationIdFromMessageResult(msgRes);
      const idx = persisted.threads.length + 1;
      const title = persisted.comment
        ? `${persisted.comment} · 讨论 #${idx}`
        : persisted.text
          ? `${persisted.text.replace(/\s+/g, " ").slice(0, 28)} · #${idx}`
          : `p.${persisted.page} 讨论 #${idx}`;
      const thrRes = await callJsonTool<{ payload: PaperAnnotationsPayload }>(
        mcpApp,
        "zotero_app_annotations",
        {
          action: "add_thread",
          workspace_dir: activeWorkspace,
          item_key: activeItem.key,
          citekey: activeItem.citekey,
          annotation_id: persisted.id,
          title,
          mode: "linked_chat",
          conversation_id: convId,
          conversation_title: title,
        },
      );
      setPaperAnnotations(thrRes.payload);
      setSelectedAnnotationId(persisted.id);
      showToast(convId ? "已开启新对话并关联到此批注" : "已发送新对话并记录关联");
    } catch (err) {
      showToast(`开启新对话失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleArchiveToAnnotation = async (ann: PaperAnnotation) => {
    if (!activeItem) return;
    try {
      const persisted = await ensurePersistedAnnotation(ann);
      const msg = [
        `请调用 zotero_archive_paper_note，将我们当前对话中围绕论文《${activeItem.title}》讨论的问答结论归档到以下批注下：`,
        `- item_key: ${activeItem.key}`,
        `- annotation_id: ${persisted.id}`,
        `- location: [${persisted.attachmentLabel} p.${persisted.page}]`,
        `请同时传入当前对话的 conversation_id 与简短 conversation_title，以便在批注下保留可跳转的对话入口。`,
      ].join("\n");
      await mcpApp.sendMessage({ role: "user", content: [{ type: "text", text: msg }] });
      showToast("已通知 Agent 将当前问答归档到此批注");
    } catch (err) {
      showToast(`触发归档失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleReuseThreadContent = async (ann: PaperAnnotation, thr: AnnotationThread, content: string) => {
    if (!activeItem || !content) return;
    const text = [
      `[Archived Annotation Thread]`,
      `Paper: ${activeItem.title} (${activeItem.citekey || activeItem.key}) [${ann.attachmentLabel} p.${ann.page}]`,
      `Annotation ID: ${ann.id}`,
      `Thread: ${thr.title}`,
      `Conclusion:\n${content}`,
    ].join("\n");
    try {
      await mcpApp.updateModelContext({ content: [{ type: "text", text }] });
      showToast("已将该段对话结论挂载到输入框");
    } catch (err) {
      showToast(`挂载失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  // Auto-refresh annotations & notes when returning focus to the reader after Agent auto-archives
  useEffect(() => {
    const onFocus = () => {
      if (!connected) return;
      if (activeItem) {
        refreshPaperAnnotations(activeWorkspace, activeItem);
      }
      if (notesDrawerOpen && annotationScope === "all") {
        refreshAllPapersAnnotations(activeWorkspace);
      }
      if (activeWorkspace && activeItem && notesDrawerOpen) {
        refreshProjectNotes(activeWorkspace, activeItem);
      }
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [
    connected,
    activeItem,
    activeWorkspace,
    notesDrawerOpen,
    annotationScope,
    refreshPaperAnnotations,
    refreshAllPapersAnnotations,
    refreshProjectNotes,
  ]);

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
        annotationCount={mergedAnnotations.length}
        activeWorkspace={activeWorkspace}
        availableWorkspaces={availableWorkspaces}
        canSendMessage={canSendMessage}
        onToggleLibraryDrawer={() => setLibraryDrawerOpen((v) => !v)}
        onToggleNotesDrawer={() => {
          setNotesDrawerOpen((v) => {
            const opening = !v;
            if (opening) {
              if (activeItem) refreshPaperAnnotations(activeWorkspace, activeItem);
              if (annotationScope === "all" || !activeItem) {
                refreshAllPapersAnnotations(activeWorkspace);
              }
              if (activeWorkspace && activeItem) refreshProjectNotes(activeWorkspace, activeItem);
            }
            return opening;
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
          if (activeItem) {
            refreshProjectNotes(ws, activeItem);
            refreshPaperAnnotations(ws, activeItem);
          }
          refreshAllPapersAnnotations(ws);
          showToast("已切换实验项目目录");
        }}
        onPickWorkspaceNative={handlePickWorkspaceNative}
        onBindCurrentChatWorkspace={handleBindCurrentChatWorkspace}
        onRefreshWorkspaces={handleRefreshWorkspaces}
      />

      <div class={`reader-body ${isResizingRightDrawer ? "is-resizing" : ""}`}>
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
              localAnnotations={paperAnnotations?.annotations ?? []}
              zoteroThreadsByKey={zoteroThreadsByKey}
              focusedAnnotationId={focusedAnnotationId}
              attachmentLabel={currentAttachmentLabel}
              attachmentKey={activeAttachmentKey}
              activeSelection={selection}
              onCurrentPageChange={setCurrentPage}
              onSelectAnnotation={handleSelectPdfAnnotation}
              onTextSelected={(p) =>
                setSelection({
                  kind: "text",
                  page: p.page,
                  attachmentLabel: currentAttachmentLabel,
                  attachmentKey: activeAttachmentKey,
                  text: p.text,
                  highlightRects: p.highlightRects,
                  pdfRects: p.pdfRects,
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
          <aside
            class="drawer right"
            style={{ width: `${rightDrawerWidth}px` }}
          >
            <div
              class={`drawer-resizer ${isResizingRightDrawer ? "active" : ""}`}
              title="拖动调整侧边栏宽度（双击重置）"
              onMouseDown={handleStartResizeRightDrawer}
              onDblClick={() => {
                rightDrawerWidthRef.current = 380;
                setRightDrawerWidth(380);
                persistState({ rightDrawerWidth: 380 });
              }}
            />
            <div class="drawer-tabs">
              <button
                class={`drawer-tab-btn ${rightDrawerTab === "annotations" ? "active" : ""}`}
                onClick={() => setRightDrawerTab("annotations")}
              >
                🔖 批注对话 ({mergedAnnotations.length})
              </button>
              <button
                class={`drawer-tab-btn ${rightDrawerTab === "notes" ? "active" : ""}`}
                onClick={() => {
                  setRightDrawerTab("notes");
                  if (activeWorkspace && activeItem) refreshProjectNotes(activeWorkspace, activeItem);
                }}
              >
                📝 项目笔记
              </button>
              <button
                class="tab-close"
                style={{ marginLeft: "auto" }}
                onClick={() => setNotesDrawerOpen(false)}
                title="收起右侧抽屉"
              >
                ×
              </button>
            </div>

            {rightDrawerTab === "annotations" ? (
              <AnnotationsDrawer
                app={mcpApp}
                workspaceDir={activeWorkspace}
                storageScope={paperAnnotations?.storageScope ?? (activeWorkspace ? "project" : "local")}
                scope={annotationScope}
                onScopeChange={(nextScope) => {
                  setAnnotationScope(nextScope);
                  if (nextScope === "all") {
                    refreshAllPapersAnnotations(activeWorkspace);
                  }
                }}
                activeItemKey={activeItem?.key ?? null}
                annotations={mergedAnnotations}
                selectedAnnotationId={selectedAnnotationId}
                loading={annotationsLoading}
                allPapersData={allPapersAnnotations}
                allPapersLoading={allAnnotationsLoading}
                canUpdateContext={canUpdateContext}
                canSendMessage={canSendMessage}
                onSelectAnnotation={(id) => {
                  setSelectedAnnotationId(id);
                  if (id) flashFocusAnnotation(id);
                }}
                onJumpToAnnotation={handleJumpToAnnotation}
                onOpenPaperAnnotation={handleOpenPaperAnnotation}
                onUpdateAnnotation={handleUpdateAnnotation}
                onDeleteAnnotation={handleDeleteAnnotation}
                onDeleteThread={handleDeleteThread}
                onFollowUpInCurrentChat={handleFollowUpInCurrentChat}
                onStartNewChatForAnnotation={handleStartNewChatForAnnotation}
                onArchiveToAnnotation={handleArchiveToAnnotation}
                onReuseThreadContent={handleReuseThreadContent}
                onOpenExternalLink={handleOpenExternalLink}
                onRefresh={() => refreshPaperAnnotations(activeWorkspace, activeItem)}
                onRefreshAllPapers={() => refreshAllPapersAnnotations(activeWorkspace)}
              />
            ) : (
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
                onOpenAnnotation={(annId) => {
                  setRightDrawerTab("annotations");
                  setAnnotationScope("current");
                  setSelectedAnnotationId(annId);
                  flashFocusAnnotation(annId);
                }}
                onOpenExternalLink={handleOpenExternalLink}
                onClose={() => setNotesDrawerOpen(false)}
              />
            )}
          </aside>
        )}
      </div>

      {selection && activeItem && (
        <SelectionPopover
          selection={selection}
          item={activeItem}
          canUpdateContext={canUpdateContext}
          canSendMessage={canSendMessage}
          onSaveAnnotation={handleSaveAnnotationOnly}
          onAttachContext={handleAttachContext}
          onQuickAction={handleQuickAction}
          onAskInNewChat={handleAskInNewChat}
          onClose={clearSelection}
        />
      )}

      {toast && <div class="toast">{toast}</div>}
    </div>
  );
}

render(<ZoteroReaderApp />, document.getElementById("app")!);
