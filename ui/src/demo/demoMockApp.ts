import type {
  AllPapersAnnotationsPayload,
  AnnotationThread,
  ConversationTranscript,
  PaperAnnotation,
  PaperAnnotationsGroup,
  ProjectPaperNotes,
  ReaderInitPayload,
  ReaderPersistedState,
  WorkspaceCandidate,
  ZoteroItemDetail,
} from "../lib/types";
import {
  DEMO_COLLECTIONS,
  DEMO_INITIAL_ANNOTATIONS,
  DEMO_INITIAL_NOTES,
  DEMO_INITIAL_STATE,
  DEMO_INITIAL_TRANSCRIPTS,
  DEMO_ITEMS,
  DEMO_LIBRARIES,
  DEMO_WORKSPACE_DIR,
} from "./demoFixtures";

const STORAGE_KEY = "zotero_demo_state_v1";

export interface DemoStoreSnapshot {
  state: ReaderPersistedState;
  annotationsByPaper: Record<string, PaperAnnotation[]>;
  notesByPaper: Record<string, ProjectPaperNotes>;
  transcripts: Record<string, ConversationTranscript>;
  crops: Record<string, string>;
  conversationOrder: string[];
  conversationTitles: Record<string, string>;
}

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

function randHex(len = 8): string {
  return Math.random().toString(16).slice(2, 2 + len).padEnd(len, "0");
}

function nowIso(): string {
  return new Date().toISOString();
}

function nowStamp(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function base64ToUint8Array(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function uint8ArrayToBase64(bytes: Uint8Array): string {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function buildInitialSnapshot(): DemoStoreSnapshot {
  return {
    state: clone(DEMO_INITIAL_STATE),
    annotationsByPaper: clone(DEMO_INITIAL_ANNOTATIONS),
    notesByPaper: clone(DEMO_INITIAL_NOTES),
    transcripts: clone(DEMO_INITIAL_TRANSCRIPTS),
    crops: {},
    conversationOrder: ["demo-conv-main", "demo-conv-eq1a", "demo-conv-eq1b", "demo-conv-lin1"],
    conversationTitles: {
      "demo-conv-main": "当前主对话 · MemoDistill 精读",
      "demo-conv-eq1a": "检索注意力温度系数分析",
      "demo-conv-eq1b": "代码对照：Memory Retriever",
      "demo-conv-lin1": "AdaBlock 稀疏预算损失解析",
    },
  };
}

export class DemoMockApp {
  ontoolinput?: (params: unknown) => void;
  ontoolresult?: (result: { structuredContent?: ReaderInitPayload }) => void;
  onhostcontextchanged?: (ctx: {
    theme?: "light" | "dark";
    styles?: { variables?: Record<string, string> };
  }) => void;

  private db: DemoStoreSnapshot;
  private pdfCache = new Map<string, Uint8Array>();
  private theme: "light" | "dark" = "dark";
  private attachedContextText: string | null = null;
  private activeConversationId = "demo-conv-main";
  private listeners = new Set<() => void>();
  private mdPreviewHandler?: (title: string, markdown: string) => void;

  constructor() {
    this.db = this.loadFromStorage();
  }

  private loadFromStorage(): DemoStoreSnapshot {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<DemoStoreSnapshot>;
        if (parsed && parsed.state && parsed.annotationsByPaper && parsed.transcripts) {
          const base = buildInitialSnapshot();
          return {
            ...base,
            ...parsed,
            conversationOrder: parsed.conversationOrder ?? base.conversationOrder,
            conversationTitles: parsed.conversationTitles ?? base.conversationTitles,
          };
        }
      }
    } catch {
      // Ignore storage errors
    }
    return buildInitialSnapshot();
  }

  private saveToStorage(): void {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(this.db));
    } catch {
      // Ignore quota errors in demo mode
    }
    this.notify();
  }

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private notify(): void {
    for (const fn of this.listeners) fn();
  }

  setMarkdownPreviewHandler(fn: (title: string, markdown: string) => void): void {
    this.mdPreviewHandler = fn;
  }

  getTheme(): "light" | "dark" {
    return this.theme;
  }

  setTheme(next: "light" | "dark"): void {
    this.theme = next;
    this.onhostcontextchanged?.({ theme: next });
    this.notify();
  }

  getAttachedContext(): string | null {
    return this.attachedContextText;
  }

  clearAttachedContext(): void {
    this.attachedContextText = null;
    this.notify();
  }

  getActiveConversationId(): string {
    return this.activeConversationId;
  }

  setActiveConversationId(cid: string): void {
    this.activeConversationId = cid;
    this.notify();
  }

  getConversations(): Array<{ id: string; title: string; turnCount: number }> {
    return this.db.conversationOrder
      .filter((id) => Boolean(this.db.transcripts[id]))
      .map((id) => ({
        id,
        title: this.db.conversationTitles[id] || id,
        turnCount: this.db.transcripts[id]?.turns.length ?? 0,
      }));
  }

  getActiveTranscript(): ConversationTranscript {
    return (
      this.db.transcripts[this.activeConversationId] ?? {
        conversationId: this.activeConversationId,
        found: true,
        turns: [],
      }
    );
  }

  resetDemo(): void {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore
    }
    this.db = buildInitialSnapshot();
    this.attachedContextText = null;
    this.activeConversationId = "demo-conv-main";
    this.saveToStorage();
    this.emitInitPayload();
  }

  async connect(): Promise<void> {
    this.ontoolinput?.({ arguments: {} });
    window.setTimeout(() => {
      this.emitInitPayload();
    }, 60);
  }

  private emitInitPayload(): void {
    const activeKey = this.db.state.activeTabKey || DEMO_ITEMS[0].key;
    const activeItem = DEMO_ITEMS.find((i) => i.key === activeKey) ?? DEMO_ITEMS[0];
    const ws = this.db.state.activeWorkspace;
    const payload: ReaderInitPayload = {
      libraries: DEMO_LIBRARIES,
      collections: DEMO_COLLECTIONS,
      initialItems: {
        items: DEMO_ITEMS,
        total: DEMO_ITEMS.length,
        hasMore: false,
      },
      state: clone(this.db.state),
      availableWorkspaces: this.getWorkspaceCandidates(),
      activeItem: clone(activeItem),
      targetPage: this.db.state.openTabs.find((t) => t.itemKey === activeItem.key)?.page ?? 1,
      activeProjectNotes: ws ? clone(this.db.notesByPaper[activeItem.key] ?? { exists: false, qaEntries: [] }) : null,
      activeAnnotations: this.buildPaperAnnotationsPayload(activeItem.key, activeItem.citekey),
    };
    this.ontoolresult?.({ structuredContent: payload });
  }

  getHostCapabilities(): Record<string, unknown> {
    return {
      serverTools: {},
      message: {},
      updateModelContext: {},
      openLinks: {},
    };
  }

  getHostContext(): { theme: "light" | "dark"; styles: { variables: Record<string, string> } } {
    return {
      theme: this.theme,
      styles: { variables: {} },
    };
  }

  private getWorkspaceCandidates(): WorkspaceCandidate[] {
    return [
      {
        path: DEMO_WORKSPACE_DIR,
        name: "embodied-memory-agent",
        hasPapers: true,
        isRecent: true,
      },
      {
        path: "/workspace/edge-vit-inference",
        name: "edge-vit-inference",
        hasPapers: false,
        isRecent: true,
      },
    ];
  }

  private findItem(itemKey: string): ZoteroItemDetail {
    const norm = itemKey.trim().toUpperCase();
    const found = DEMO_ITEMS.find((i) => i.key.toUpperCase() === norm);
    if (!found) throw new Error(`Demo item '${itemKey}' not found.`);
    return found;
  }

  private buildPaperAnnotationsPayload(itemKey: string, citekey?: string) {
    const item = DEMO_ITEMS.find((i) => i.key.toUpperCase() === itemKey.toUpperCase());
    const ck = citekey || item?.citekey || itemKey;
    const scope = this.db.state.activeWorkspace ? "project" : "local";
    const list = clone(this.db.annotationsByPaper[itemKey.toUpperCase()] ?? []);
    return {
      storageScope: scope as "project" | "local",
      filePath:
        scope === "project"
          ? `${this.db.state.activeWorkspace}/papers/annotations/${ck}.json`
          : `~/.gemini/antigravity/zotero_plugin_data/annotations/${itemKey}.json`,
      itemKey: itemKey.toUpperCase(),
      citekey: ck,
      annotations: list,
    };
  }

  private buildAllPapersPayload(): AllPapersAnnotationsPayload {
    const scope = this.db.state.activeWorkspace ? "project" : "local";
    const papers: PaperAnnotationsGroup[] = [];
    let totalAnnotations = 0;
    let totalThreads = 0;

    for (const item of DEMO_ITEMS) {
      const anns = clone(this.db.annotationsByPaper[item.key] ?? []);
      if (anns.length === 0) continue;
      const thrCount = anns.reduce((acc, a) => acc + (a.threads?.length ?? 0), 0);
      totalAnnotations += anns.length;
      totalThreads += thrCount;
      const latest = anns.reduce((m, a) => (a.updatedAt > m ? a.updatedAt : m), "");
      papers.push({
        itemKey: item.key,
        libraryID: item.libraryID,
        citekey: item.citekey || item.key,
        title: item.title,
        updatedAt: latest,
        annotationCount: anns.length,
        threadCount: thrCount,
        annotations: anns,
      });
    }
    papers.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    return {
      storageScope: scope,
      totalPapers: papers.length,
      totalAnnotations,
      totalThreads,
      papers,
    };
  }

  private okResult(data: unknown) {
    return {
      isError: false,
      content: [{ type: "text", text: JSON.stringify(data) }],
    };
  }

  async callServerTool(params: { name: string; arguments?: Record<string, unknown> }) {
    const name = params.name;
    const args = params.arguments ?? {};

    try {
      if (name === "zotero_app_browse") {
        const action = String(args.action ?? "list");
        if (action === "item") {
          return this.okResult(clone(this.findItem(String(args.item_key ?? ""))));
        }
        const libId = args.library_id as number | undefined;
        const col = String(args.collection ?? "").toLowerCase();
        const q = String(args.query ?? "").trim().toLowerCase();
        const filtered = DEMO_ITEMS.filter((it) => {
          if (libId !== undefined && it.libraryID !== libId) return false;
          if (col === "colatt01" && it.key !== "LIN2025") return false;
          if (col === "colgrp01" && it.key !== "LIN2025") return false;
          if (q) {
            const hay = `${it.title} ${it.authors.join(" ")} ${it.abstract ?? ""} ${it.citekey ?? ""}`.toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });
        if (action === "search") {
          return this.okResult({ results: clone(filtered) });
        }
        return this.okResult({ items: clone(filtered), total: filtered.length });
      }

      if (name === "zotero_app_get_pdf_chunk") {
        const item = this.findItem(String(args.item_key ?? ""));
        const att = item.attachments[0];
        const cacheKey = `${item.key}::${att.attachmentKey}`;
        let bytes = this.pdfCache.get(cacheKey);
        if (!bytes) {
          const url = `./${att.localFilePath}`;
          const resp = await fetch(url);
          if (!resp.ok) throw new Error(`Failed to fetch sample PDF (${resp.status}): ${url}`);
          bytes = new Uint8Array(await resp.arrayBuffer());
          this.pdfCache.set(cacheKey, bytes);
        }
        const offset = Math.max(0, Number(args.offset ?? 0));
        const length = Math.max(16384, Number(args.length ?? 524288));
        const slice = bytes.subarray(offset, offset + length);
        return this.okResult({
          itemKey: item.key,
          attachmentKey: att.attachmentKey,
          filename: att.filename,
          totalBytes: bytes.byteLength,
          offset,
          bytesRead: slice.byteLength,
          hasMore: offset + slice.byteLength < bytes.byteLength,
          base64: uint8ArrayToBase64(slice),
        });
      }

      if (name === "zotero_app_stage_crop") {
        let raw = String(args.png_base64 ?? "");
        if (raw.includes(",") && raw.startsWith("data:")) {
          raw = raw.split(",", 1)[1];
        }
        const cropId = `${args.item_key ?? "paper"}_p${args.page ?? 1}_${randHex(6)}.png`;
        this.db.crops[cropId] = `data:image/png;base64,${raw}`;
        this.saveToStorage();
        return this.okResult({
          cropId,
          cropPath: `demo://crops/${cropId}`,
          sizeBytes: base64ToUint8Array(raw).byteLength,
        });
      }

      if (name === "zotero_app_save_state") {
        if (Array.isArray(args.openTabs)) this.db.state.openTabs = args.openTabs as ReaderPersistedState["openTabs"];
        if ("activeTabKey" in args) this.db.state.activeTabKey = (args.activeTabKey as string | null) ?? null;
        if ("activeWorkspace" in args && args.activeWorkspace) {
          this.db.state.activeWorkspace = String(args.activeWorkspace);
        }
        if ("zoom" in args && typeof args.zoom === "number") this.db.state.zoom = args.zoom;
        if ("rightDrawerWidth" in args && typeof args.rightDrawerWidth === "number") {
          this.db.state.rightDrawerWidth = Math.max(240, Math.min(960, Math.round(args.rightDrawerWidth)));
        }
        this.saveToStorage();
        return this.okResult(clone(this.db.state));
      }

      if (name === "zotero_app_list_workspaces") {
        return this.okResult({
          activeWorkspace: this.db.state.activeWorkspace,
          workspaces: this.getWorkspaceCandidates(),
        });
      }

      if (name === "zotero_app_pick_workspace") {
        const next =
          this.db.state.activeWorkspace === DEMO_WORKSPACE_DIR
            ? "/workspace/edge-vit-inference"
            : DEMO_WORKSPACE_DIR;
        this.db.state.activeWorkspace = next;
        this.saveToStorage();
        return this.okResult({
          cancelled: false,
          activeWorkspace: next,
          workspaces: this.getWorkspaceCandidates(),
        });
      }

      if (name === "zotero_get_project_notes") {
        const itemKey = String(args.item_key ?? "").toUpperCase();
        const note = this.db.notesByPaper[itemKey];
        return this.okResult(clone(note ?? { exists: false, qaEntries: [] }));
      }

      if (name === "zotero_app_get_crop_preview" || (name === "zotero_app_annotations" && args.action === "crop_preview")) {
        const rel = String(args.rel_path ?? "");
        const id = rel.split("/").pop() ?? "";
        const dataUrl = this.db.crops[id] || this.db.crops[rel];
        if (!dataUrl) throw new Error(`Crop preview not found: ${rel}`);
        return this.okResult({ relPath: rel, dataUrl });
      }

      if (name === "zotero_app_annotations") {
        const action = String(args.action ?? "list");
        if (action === "list_all") {
          return this.okResult(this.buildAllPapersPayload());
        }
        if (action === "read_transcript") {
          const cid = String(args.conversation_id ?? "");
          return this.okResult(
            clone(this.db.transcripts[cid] ?? { conversationId: cid, found: false, turns: [] }),
          );
        }

        const itemKey = String(args.item_key ?? "").toUpperCase();
        const item = this.findItem(itemKey);
        const list = (this.db.annotationsByPaper[itemKey] ??= []);

        if (action === "list") {
          return this.okResult(this.buildPaperAnnotationsPayload(itemKey, item.citekey));
        }

        if (action === "create") {
          const now = nowIso();
          const cropId = String(args.crop_id ?? "");
          const cropRel = cropId ? `assets/${item.citekey}/${cropId}` : null;
          if (cropId && this.db.crops[cropId] && cropRel) {
            this.db.crops[cropRel] = this.db.crops[cropId];
          }
          const ann: PaperAnnotation = {
            id: `ann_${randHex(8)}`,
            source: "local",
            zoteroAnnotationKey: null,
            kind: (args.kind as "text" | "crop") || "text",
            attachmentKey: (args.attachment_key as string | null) ?? item.attachments[0]?.attachmentKey ?? null,
            attachmentLabel: String(args.attachment_label || "main"),
            page: Math.max(1, Number(args.page ?? 1)),
            color: String(args.color || "#ffd400"),
            rects: Array.isArray(args.rects) ? (args.rects as number[][]) : [],
            text: typeof args.text === "string" && args.text.trim() ? args.text.trim() : null,
            comment: typeof args.comment === "string" && args.comment.trim() ? args.comment.trim() : null,
            cropRelPath: cropRel,
            cropAbsPath: cropRel ? `demo://${cropRel}` : null,
            createdAt: now,
            updatedAt: now,
            threads: [],
          };
          list.push(ann);
          this.saveToStorage();
          return this.okResult({
            annotation: clone(ann),
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
          });
        }

        if (action === "ensure_zotero") {
          const zk = String(args.zotero_annotation_key ?? "").toUpperCase();
          const annId = `zotero:${zk}`;
          const existing = list.find((a) => a.id === annId);
          if (existing) {
            return this.okResult({
              annotation: clone(existing),
              payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
              created: false,
            });
          }
          const now = nowIso();
          const ann: PaperAnnotation = {
            id: annId,
            source: "zotero",
            zoteroAnnotationKey: zk,
            kind: "text",
            attachmentKey: (args.attachment_key as string | null) ?? null,
            attachmentLabel: String(args.attachment_label || "main"),
            page: Math.max(1, Number(args.page ?? 1)),
            color: String(args.color || "#ffd400"),
            rects: Array.isArray(args.rects) ? (args.rects as number[][]) : [],
            text: typeof args.text === "string" ? args.text : null,
            comment: typeof args.comment === "string" ? args.comment : null,
            cropRelPath: null,
            cropAbsPath: null,
            createdAt: now,
            updatedAt: now,
            threads: [],
          };
          list.push(ann);
          this.saveToStorage();
          return this.okResult({
            annotation: clone(ann),
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
            created: true,
          });
        }

        if (action === "update") {
          const annId = String(args.annotation_id ?? "");
          const target = list.find((a) => a.id === annId);
          if (!target) throw new Error(`Annotation '${annId}' not found.`);
          if (typeof args.color === "string" && args.color) target.color = args.color;
          if ("comment" in args) {
            target.comment = typeof args.comment === "string" && args.comment.trim() ? args.comment.trim() : null;
          }
          target.updatedAt = nowIso();
          this.saveToStorage();
          return this.okResult({
            annotation: clone(target),
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
          });
        }

        if (action === "delete") {
          const annId = String(args.annotation_id ?? "");
          const before = list.length;
          this.db.annotationsByPaper[itemKey] = list.filter((a) => a.id !== annId);
          this.saveToStorage();
          return this.okResult({
            deleted: this.db.annotationsByPaper[itemKey].length !== before,
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
          });
        }

        if (action === "add_thread") {
          const annId = String(args.annotation_id ?? "");
          const target = list.find((a) => a.id === annId);
          if (!target) throw new Error(`Annotation '${annId}' not found.`);
          const thr: AnnotationThread = {
            threadId: `thr_${randHex(8)}`,
            title: String(args.title || "关联对话"),
            mode: (args.mode as "archived_qa" | "linked_chat") || "linked_chat",
            conversationId: (args.conversation_id as string | null) ?? null,
            conversationTitle: (args.conversation_title as string | null) ?? null,
            answer: (args.answer as string | null) ?? null,
            codeLinks: Array.isArray(args.code_links) ? (args.code_links as string[]) : [],
            createdAt: nowIso(),
            updatedAt: nowIso(),
          };
          target.threads.push(thr);
          target.updatedAt = nowIso();
          this.saveToStorage();
          return this.okResult({
            thread: clone(thr),
            annotation: clone(target),
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
          });
        }

        if (action === "delete_thread") {
          const annId = String(args.annotation_id ?? "");
          const thrId = String(args.thread_id ?? "");
          const target = list.find((a) => a.id === annId);
          if (!target) throw new Error(`Annotation '${annId}' not found.`);
          const before = target.threads.length;
          target.threads = target.threads.filter((t) => t.threadId !== thrId);
          target.updatedAt = nowIso();
          this.saveToStorage();
          return this.okResult({
            deleted: target.threads.length !== before,
            annotation: clone(target),
            payload: this.buildPaperAnnotationsPayload(itemKey, item.citekey),
          });
        }
      }

      throw new Error(`Unsupported demo tool: ${name}`);
    } catch (err) {
      return {
        isError: true,
        content: [{ type: "text", text: err instanceof Error ? err.message : String(err) }],
      };
    }
  }

  async updateModelContext(params: { content?: Array<{ type: string; text?: string }> }): Promise<Record<string, unknown>> {
    const text = params.content?.find((c) => c.type === "text")?.text ?? "";
    this.attachedContextText = text || null;
    this.notify();
    return {};
  }

  async sendMessage(params: {
    role: "user";
    content: Array<{ type: string; text?: string }>;
    _meta?: Record<string, unknown>;
  }): Promise<Record<string, unknown>> {
    const rawText = params.content?.map((c) => c.text ?? "").join("\n").trim() ?? "";
    const metaTarget = (
      params._meta?.["com.google.antigravity/message"] as { target?: string } | undefined
    )?.target;
    const isNewChat = metaTarget === "new";
    const convId = isNewChat ? `demo-conv-${randHex(8)}` : this.activeConversationId;

    if (isNewChat) {
      this.activeConversationId = convId;
      if (!this.db.conversationOrder.includes(convId)) {
        this.db.conversationOrder.unshift(convId);
      }
      this.db.transcripts[convId] = { conversationId: convId, found: true, turns: [] };
      const titleMatch = rawText.match(/Title:\s*(.+)/);
      const shortTitle = titleMatch ? titleMatch[1].slice(0, 26) : "新精读对话";
      this.db.conversationTitles[convId] = `${shortTitle} · #${convId.slice(-4)}`;
    }

    await this.processSimulatedTurn(convId, rawText);

    return {
      isError: false,
      _meta: {
        "com.google.antigravity/message": {
          conversationId: convId,
        },
      },
    };
  }

  async submitChatInput(userPrompt: string): Promise<void> {
    const trimmed = userPrompt.trim();
    if (!trimmed) return;
    const fullText = this.attachedContextText
      ? `${this.attachedContextText}\n\n${trimmed}`
      : trimmed;
    this.attachedContextText = null;
    await this.processSimulatedTurn(this.activeConversationId, fullText);
  }

  private async processSimulatedTurn(convId: string, fullText: string): Promise<void> {
    const transcript = (this.db.transcripts[convId] ??= {
      conversationId: convId,
      found: true,
      turns: [],
    });

    const userVisible = this.stripContextPreamble(fullText);
    transcript.turns.push({ role: "user", text: userVisible, createdAt: nowIso() });

    const reply = this.generateGroundedReply(fullText, userVisible);
    transcript.turns.push({ role: "assistant", text: reply, createdAt: nowIso() });

    // Auto-archive/upsert if Annotation ID is present in context
    const annIdMatch = fullText.match(/Annotation ID:\s*(\S+)/);
    const keyMatch = fullText.match(/Zotero Key:\s*([A-Z0-9]+)/i);
    if (annIdMatch && keyMatch) {
      this.autoArchiveIntoAnnotationAndNotes(
        keyMatch[1].toUpperCase(),
        annIdMatch[1].trim(),
        convId,
        userVisible,
        reply,
        fullText,
      );
    }

    this.saveToStorage();
    // Trigger ReaderApp's focus listener so the right drawer refreshes automatically
    window.dispatchEvent(new Event("focus"));
  }

  private stripContextPreamble(raw: string): string {
    if (!raw.startsWith("[Zotero Paper Context]")) return raw;
    const idx = raw.indexOf("\n\n");
    return idx >= 0 ? raw.slice(idx + 2).trim() : raw;
  }

  private generateGroundedReply(fullText: string, question: string): string {
    const isCrop = fullText.includes("Cropped Region PNG Path:");
    const locMatch = fullText.match(/Location:\s*(\[[^\]]+\])/);
    const loc = locMatch ? locMatch[1] : "[main p.1]";
    const excerptMatch = fullText.match(/Selected Excerpt:\s*"""\s*([\s\S]*?)\s*"""/);
    const excerpt = excerptMatch ? excerptMatch[1].trim() : "";

    if (isCrop) {
      return [
        `### 框选区域视觉解析 ${loc}`,
        "",
        "已通过多模态识图读取你框选的公式 / 架构图区域：",
        "- **核心数据流**：视觉编码器提取特征后，先经记忆库按 `Top-K = 8` 做相似度检索，再将上下文向量拼接到 Diffusion Head 进行 `16` 步去噪。",
        "- **工程复现要点**：在训练阶段需要开启教师注意力对齐损失（`lambda = 0.35`），推理阶段可冻结记忆投影层。",
        "",
        "> 提示：在真实的 Antigravity 环境中，Agent 会直接调用 `read_file` 查看你的高清 PNG 截图并对照当前仓库源码。",
      ].join("\n");
    }

    if (question.includes("超参") || fullText.includes("lambda") || fullText.includes("tau")) {
      return [
        `### 提取的关键超参数与实现细节 ${loc}`,
        "",
        "| 参数 | 建议取值 | 说明 |",
        "| :--- | :---: | :--- |",
        "| 温度系数 `tau` | `0.07` | 锐化记忆库 softmax 检索权重 |",
        "| 记忆槽位 `K` | `8` | 保留高新颖度历史关键帧 |",
        "| 蒸馏权重 `lambda` | `0.35` | 平衡动作回归与检索对齐 |",
        "| 动作块长度 `H` | `16` | 搭配 DDIM 16 步推理 |",
        "",
        "```yaml",
        "# configs/train_distill.yaml",
        "memory:",
        "  top_k: 8",
        "  temperature: 0.07",
        "  kl_weight: 0.35",
        "```",
      ].join("\n");
    }

    if (question.includes("代码") || question.includes("复现")) {
      return [
        `### 与当前项目代码的对照分析 ${loc}`,
        "",
        "检查当前工作区实现后，建议重点调整以下两处：",
        "1. 在 `src/models/memory_retriever.py` 中引入温度缩放 `tau = 0.07` 与 `novelty_threshold = 0.88`；",
        "2. 在训练循环中追加 `KL(alpha_teacher || alpha_student)` 辅助监督项，防止早期检索坍塌。",
      ].join("\n");
    }

    const snippetHint = excerpt ? `围绕摘录 *“${excerpt.slice(0, 72)}${excerpt.length > 72 ? "..." : ""}”*：` : "";
    return [
      `### 精读解答 ${loc}`,
      "",
      snippetHint,
      "- **核心机制**：该方法通过稀疏关键帧检索与联合蒸馏目标，在不增加单帧推理延迟的前提下保留长程任务状态。",
      "- **自动归档**：本次问答已自动关联到当前批注，并同步更新至项目 `papers/` 笔记中；你可以在右侧 **「🔖 批注 & 笔记」** 展开查看完整记录。",
    ]
      .filter(Boolean)
      .join("\n");
  }

  private autoArchiveIntoAnnotationAndNotes(
    itemKey: string,
    annId: string,
    convId: string,
    question: string,
    answer: string,
    fullText: string,
  ): void {
    const item = DEMO_ITEMS.find((i) => i.key.toUpperCase() === itemKey);
    if (!item) return;
    const list = (this.db.annotationsByPaper[itemKey] ??= []);
    const ann = list.find((a) => a.id === annId);
    const shortQ = question.replace(/\s+/g, " ").slice(0, 42) || "批注精读问答";

    if (ann) {
      const existing = ann.threads.find((t) => t.conversationId === convId);
      if (existing) {
        existing.mode = "archived_qa";
        existing.title = shortQ;
        existing.answer = answer;
        existing.updatedAt = nowIso();
      } else {
        ann.threads.push({
          threadId: `thr_${randHex(8)}`,
          title: shortQ,
          mode: "archived_qa",
          conversationId: convId,
          conversationTitle: this.db.conversationTitles[convId] ?? shortQ,
          answer,
          codeLinks: [],
          createdAt: nowIso(),
          updatedAt: nowIso(),
        });
      }
      ann.updatedAt = nowIso();
    }

    const ws = this.db.state.activeWorkspace;
    if (ws) {
      const note = (this.db.notesByPaper[itemKey] ??= {
        exists: true,
        workspaceDir: ws,
        citekey: item.citekey,
        zoteroKey: item.key,
        title: item.title,
        noteFilePath: `${ws}/papers/${item.citekey}.md`,
        noteFileUri: `file://${ws}/papers/${item.citekey}.md`,
        summary: "",
        experiments: "",
        qaEntries: [],
      });
      const existingEntry = note.qaEntries.find(
        (e) => e.annotationId === annId && e.conversationId === convId,
      );
      const page = ann?.page ?? 1;
      const attLbl = ann?.attachmentLabel ?? "main";
      const excerptMatch = fullText.match(/Selected Excerpt:\s*"""\s*([\s\S]*?)\s*"""/);
      const body = [
        excerptMatch ? `> **原文摘录**：${excerptMatch[1].trim()}\n` : "",
        answer,
      ]
        .filter(Boolean)
        .join("\n");

      if (existingEntry) {
        existingEntry.timestamp = nowStamp();
        existingEntry.question = shortQ;
        existingEntry.body = body;
      } else {
        note.qaEntries.push({
          timestamp: nowStamp(),
          question: shortQ,
          attachmentLabel: attLbl,
          page,
          imageRelPath: ann?.cropRelPath ?? null,
          annotationId: annId,
          conversationId: convId,
          conversationTitle: this.db.conversationTitles[convId] ?? shortQ,
          body,
        });
      }
    }
  }

  async openLink({ url }: { url: string }): Promise<{ isError?: boolean }> {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      window.open(url, "_blank", "noopener,noreferrer");
      return { isError: false };
    }
    return { isError: true };
  }

  async request(req: { method: string; params?: Record<string, unknown> }): Promise<{ isError?: boolean }> {
    if (req.method === "com.google.antigravity/toggle-aux-pane") {
      const uri = String(req.params?.uri ?? "");
      const ckMatch = uri.match(/\/([^/]+)\.md$/);
      const ck = ckMatch ? ckMatch[1] : "";
      const item = DEMO_ITEMS.find((i) => i.citekey === ck);
      const note = item ? this.db.notesByPaper[item.key] : undefined;
      if (note && this.mdPreviewHandler) {
        const mdLines = [
          `# ${note.title} (\`${note.citekey}\`)`,
          "",
          "## 1. 核心摘要与超参速查",
          note.summary || "_暂无_",
          "",
          "## 2. 实验关联与复现记录",
          note.experiments || "_暂无_",
          "",
          "## 3. 精读问答归档",
          ...note.qaEntries.map(
            (q) =>
              `### [${q.timestamp}] ${q.question}\n` +
              (q.annotationId ? `> **关联批注**：\`${q.annotationId}\`\n\n` : "\n") +
              q.body,
          ),
        ];
        this.mdPreviewHandler(`${ck}.md`, mdLines.join("\n"));
        return { isError: false };
      }
    }
    return { isError: true };
  }
}
