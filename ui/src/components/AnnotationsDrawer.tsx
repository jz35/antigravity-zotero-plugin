import { useEffect, useMemo, useState } from "preact/hooks";
import type { App } from "@modelcontextprotocol/ext-apps";
import { callJsonTool } from "../lib/pdfLoader";
import {
  ANNOTATION_COLORS,
  type AllPapersAnnotationsPayload,
  type AnnotationThread,
  type ConversationTranscript,
  type PaperAnnotation,
} from "../lib/types";
import { MarkdownView } from "./MarkdownView";

export type AnnotationFilter = "all" | "with_threads" | "local" | "zotero";
export type AnnotationScope = "current" | "all";

interface AnnotationsDrawerProps {
  app: App;
  workspaceDir: string | null;
  storageScope: "project" | "local";
  scope: AnnotationScope;
  onScopeChange: (scope: AnnotationScope) => void;
  activeItemKey: string | null;
  annotations: PaperAnnotation[];
  selectedAnnotationId: string | null;
  loading: boolean;
  allPapersData: AllPapersAnnotationsPayload | null;
  allPapersLoading: boolean;
  canUpdateContext: boolean;
  canSendMessage: boolean;
  onSelectAnnotation: (id: string | null) => void;
  onJumpToAnnotation: (ann: PaperAnnotation) => void;
  onOpenPaperAnnotation: (itemKey: string, libraryId: number | null, ann: PaperAnnotation) => void;
  onUpdateAnnotation: (ann: PaperAnnotation, patch: { color?: string; comment?: string }) => Promise<void>;
  onDeleteAnnotation: (ann: PaperAnnotation) => Promise<void>;
  onDeleteThread: (ann: PaperAnnotation, threadId: string) => Promise<void>;
  onFollowUpInCurrentChat: (ann: PaperAnnotation) => void;
  onStartNewChatForAnnotation: (ann: PaperAnnotation) => void;
  onArchiveToAnnotation: (ann: PaperAnnotation) => void;
  onReuseThreadContent: (ann: PaperAnnotation, thread: AnnotationThread, content: string) => void;
  onOpenExternalLink?: (url: string) => void;
  onRefresh: () => void;
  onRefreshAllPapers: () => void;
}

export function AnnotationsDrawer({
  app,
  workspaceDir,
  storageScope,
  scope,
  onScopeChange,
  activeItemKey,
  annotations,
  selectedAnnotationId,
  loading,
  allPapersData,
  allPapersLoading,
  canUpdateContext,
  canSendMessage,
  onSelectAnnotation,
  onJumpToAnnotation,
  onOpenPaperAnnotation,
  onUpdateAnnotation,
  onDeleteAnnotation,
  onDeleteThread,
  onFollowUpInCurrentChat,
  onStartNewChatForAnnotation,
  onArchiveToAnnotation,
  onReuseThreadContent,
  onOpenExternalLink,
  onRefresh,
  onRefreshAllPapers,
}: AnnotationsDrawerProps) {
  const [filter, setFilter] = useState<AnnotationFilter>("all");
  const [allSearch, setAllSearch] = useState("");
  const [allOnlyWithThreads, setAllOnlyWithThreads] = useState(false);
  const [collapsedPapers, setCollapsedPapers] = useState<Record<string, boolean>>({});
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [commentDraft, setCommentDraft] = useState("");
  const [expandedThreads, setExpandedThreads] = useState<Record<string, boolean>>({});
  const [transcripts, setTranscripts] = useState<Record<string, ConversationTranscript>>({});
  const [loadingTranscripts, setLoadingTranscripts] = useState<Record<string, boolean>>({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const loadTranscript = async (conversationId: string, force = false) => {
    if (!force && transcripts[conversationId]) return;
    setLoadingTranscripts((prev) => ({ ...prev, [conversationId]: true }));
    try {
      const res = await callJsonTool<ConversationTranscript>(app, "zotero_app_annotations", {
        action: "read_transcript",
        conversation_id: conversationId,
      });
      setTranscripts((prev) => ({ ...prev, [conversationId]: res }));
    } catch {
      setTranscripts((prev) => ({
        ...prev,
        [conversationId]: { conversationId, found: false, turns: [] },
      }));
    } finally {
      setLoadingTranscripts((prev) => ({ ...prev, [conversationId]: false }));
    }
  };

  const toggleThreadOpen = (thr: AnnotationThread) => {
    const currentlyOpen = expandedThreads[thr.threadId] ?? false;
    const nextOpen = !currentlyOpen;
    setExpandedThreads((prev) => ({ ...prev, [thr.threadId]: nextOpen }));
    if (nextOpen && thr.conversationId) {
      loadTranscript(thr.conversationId);
    }
  };

  const selectedAnn = useMemo(
    () => annotations.find((a) => a.id === selectedAnnotationId) ?? null,
    [annotations, selectedAnnotationId],
  );

  useEffect(() => {
    setCommentDraft(selectedAnn?.comment ?? "");
    setConfirmDeleteId(null);
  }, [selectedAnn?.id, selectedAnn?.comment]);

  // Load crop image thumbnails lazily for crop annotations (current & all-papers views)
  useEffect(() => {
    const allList = [
      ...annotations,
      ...(allPapersData?.papers.flatMap((p) => p.annotations) ?? []),
    ];
    const relPaths = Array.from(
      new Set(
        allList
          .map((a) => a.cropRelPath)
          .filter((p): p is string => Boolean(p && p.startsWith("assets/"))),
      ),
    );

    let cancelled = false;
    for (const rel of relPaths) {
      const cacheKey = `${workspaceDir ?? "local"}::${rel}`;
      if (previews[cacheKey]) continue;
      callJsonTool<{ dataUrl: string }>(app, "zotero_app_annotations", {
        action: "crop_preview",
        workspace_dir: workspaceDir,
        rel_path: rel,
      })
        .then((res) => {
          if (!cancelled && res.dataUrl) {
            setPreviews((prev) => ({ ...prev, [cacheKey]: res.dataUrl }));
          }
        })
        .catch(() => {
          // Ignore missing previews
        });
    }
    return () => {
      cancelled = true;
    };
  }, [app, workspaceDir, annotations, allPapersData]);

  const filtered = useMemo(() => {
    const list = annotations.filter((a) => {
      if (filter === "with_threads") return a.threads.length > 0;
      if (filter === "local") return a.source === "local";
      if (filter === "zotero") return a.source === "zotero";
      return true;
    });
    return [...list].sort((a, b) => a.page - b.page || a.createdAt.localeCompare(b.createdAt));
  }, [annotations, filter]);

  const getCropSrc = (ann: PaperAnnotation): string | null => {
    if (!ann.cropRelPath) return null;
    const cacheKey = `${workspaceDir ?? "local"}::${ann.cropRelPath}`;
    return previews[cacheKey] ?? null;
  };

  const scopeBar = (
    <div class="scope-segmented-wrap">
      <div class="scope-segmented">
        <button
          class={`scope-seg-btn ${scope === "current" ? "active" : ""}`}
          onClick={() => onScopeChange("current")}
        >
          当前论文{activeItemKey ? ` (${annotations.length})` : ""}
        </button>
        <button
          class={`scope-seg-btn ${scope === "all" ? "active" : ""}`}
          onClick={() => onScopeChange("all")}
        >
          所有论文{allPapersData ? ` (${allPapersData.totalPapers}篇)` : ""}
        </button>
      </div>
    </div>
  );

  if (scope === "all") {
    const q = allSearch.trim().toLowerCase();
    const rawPapers = allPapersData?.papers ?? [];
    const filteredPapers = rawPapers
      .map((pg) => {
        const paperMatch =
          !q ||
          pg.title.toLowerCase().includes(q) ||
          pg.citekey.toLowerCase().includes(q);
        const matchingAnns = pg.annotations.filter((ann) => {
          if (allOnlyWithThreads && ann.threads.length === 0) return false;
          if (!q || paperMatch) return true;
          const hay = [
            ann.text ?? "",
            ann.comment ?? "",
            ...ann.threads.map((t) => t.title),
          ]
            .join("\n")
            .toLowerCase();
          return hay.includes(q);
        });
        return { ...pg, annotations: matchingAnns };
      })
      .filter((pg) => pg.annotations.length > 0);

    const activeScope = allPapersData?.storageScope ?? storageScope;
    const defaultCollapseAll = filteredPapers.length > 5;

    return (
      <>
        {scopeBar}
        <div class="drawer-header">
          <span style={{ fontSize: "12px" }}>
            {activeScope === "project" ? "本项目全部批注" : "本地全部批注"}
            {allPapersData ? ` (${allPapersData.totalAnnotations})` : ""}
          </span>
          <div class="controls-group">
            <span
              class="scope-pill"
              title={activeScope === "project" ? "来自当前项目 papers/annotations/" : "来自插件本地缓存"}
            >
              {activeScope === "project" ? "项目库" : "本地库"}
            </span>
            <button class="btn ghost" onClick={onRefreshAllPapers} title="刷新全部论文批注">
              ↻
            </button>
          </div>
        </div>

        <div class="all-papers-toolbar">
          <input
            class="input all-papers-search"
            type="text"
            placeholder="搜索论文标题、批注原文或对话..."
            value={allSearch}
            onInput={(e) => setAllSearch((e.target as HTMLInputElement).value)}
          />
          <label class="popover-autosave-toggle" style={{ flexShrink: 0 }}>
            <input
              type="checkbox"
              checked={allOnlyWithThreads}
              onChange={(e) => setAllOnlyWithThreads((e.target as HTMLInputElement).checked)}
            />
            <span>有对话</span>
          </label>
        </div>

        <div class="drawer-scroll">
          {allPapersLoading ? (
            <div style={{ color: "var(--text-tertiary)", padding: "12px 6px" }}>正在汇总项目论文批注...</div>
          ) : filteredPapers.length === 0 ? (
            <div style={{ color: "var(--text-secondary)", fontSize: "12px", padding: "12px 6px", lineHeight: 1.5 }}>
              {rawPapers.length === 0
                ? activeScope === "project"
                  ? "当前项目下还没有已保存的论文批注或关联对话。在任意论文中划词/框选并保存批注后，会按论文自动汇总到这里。"
                  : "本地尚未保存任何批注。绑定项目目录后，批注会同步归档在项目 papers/annotations/ 中。"
                : "没有匹配当前筛选条件的批注。"}
            </div>
          ) : (
            filteredPapers.map((pg) => {
              const isCollapsed = collapsedPapers[pg.itemKey] ?? defaultCollapseAll;
              const isCurrentPaper =
                activeItemKey !== null && pg.itemKey.toUpperCase() === activeItemKey.toUpperCase();
              return (
                <div class="paper-group-card" key={pg.itemKey}>
                  <div
                    class="paper-group-header"
                    onClick={() =>
                      setCollapsedPapers((prev) => ({
                        ...prev,
                        [pg.itemKey]: !isCollapsed,
                      }))
                    }
                  >
                    <div class="paper-group-title-wrap">
                      <div class="paper-group-title" title={pg.title}>
                        {isCollapsed ? "▸ " : "▾ "}
                        {pg.title}
                      </div>
                      <div class="paper-group-sub">
                        <span>{pg.citekey}</span>
                        <span>· {pg.annotations.length} 批注</span>
                        {pg.threadCount > 0 && <span>· 💬 {pg.threadCount}</span>}
                        {isCurrentPaper && <span class="current-paper-pill">当前</span>}
                      </div>
                    </div>
                  </div>

                  {!isCollapsed && (
                    <div class="paper-group-body">
                      {[...pg.annotations]
                        .sort((a, b) => a.page - b.page || a.createdAt.localeCompare(b.createdAt))
                        .map((ann) => {
                          const cropSrc = getCropSrc(ann);
                          return (
                            <div
                              key={ann.id}
                              class="annot-list-card compact"
                              style={{ borderLeftColor: ann.color }}
                              onClick={() => onOpenPaperAnnotation(pg.itemKey, pg.libraryID, ann)}
                            >
                              <div class="annot-list-top">
                                <span class="annot-source-pill">
                                  {ann.source === "zotero"
                                    ? "Zotero"
                                    : ann.kind === "crop"
                                      ? "框选"
                                      : "高亮"}
                                </span>
                                <span class="qa-anchor-btn">
                                  {ann.attachmentLabel} p.{ann.page}
                                </span>
                              </div>
                              {ann.text && <div class="annot-list-excerpt">{ann.text}</div>}
                              {cropSrc && <img class="qa-crop-thumb" src={cropSrc} alt="Crop preview" />}
                              {ann.comment && <div class="annot-list-comment">📝 {ann.comment}</div>}
                              <div class="annot-list-bottom">
                                <span class={ann.threads.length > 0 ? "thread-count-pill active" : "thread-count-pill"}>
                                  {ann.threads.length > 0 ? `💬 ${ann.threads.length} 段对话` : "暂无对话"}
                                </span>
                                <span style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>
                                  {isCurrentPaper ? "点击定位 →" : "打开论文并定位 →"}
                                </span>
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </>
    );
  }

  if (!activeItemKey) {
    return (
      <>
        {scopeBar}
        <div class="drawer-scroll">
          <div style={{ color: "var(--text-secondary)", fontSize: "12px", padding: "12px 6px", lineHeight: 1.5 }}>
            尚未打开论文。请先从左侧「📚 文库」选择一篇论文，或点击上方「所有论文」浏览项目内已保存的全部批注与对话。
          </div>
        </div>
      </>
    );
  }

  if (selectedAnn) {
    const cropSrc = getCropSrc(selectedAnn);
    return (
      <>
        {scopeBar}
        <div class="drawer-header">
          <button class="btn ghost" onClick={() => onSelectAnnotation(null)} title="返回批注列表">
            ← 列表
          </button>
          <div class="controls-group">
            <button
              class="qa-anchor-btn"
              onClick={() => onJumpToAnnotation(selectedAnn)}
              title="定位并高亮 PDF 对应位置"
            >
              {selectedAnn.attachmentLabel} p.{selectedAnn.page}
            </button>
            <button class="btn ghost" onClick={onRefresh} title="刷新批注">
              ↻
            </button>
          </div>
        </div>

        <div class="drawer-scroll">
          <div class="annot-detail-card" style={{ borderLeftColor: selectedAnn.color }}>
            <div class="annot-detail-meta">
              <span class="annot-source-pill">
                {selectedAnn.source === "zotero"
                  ? "Zotero 原生"
                  : selectedAnn.kind === "crop"
                    ? "框选区域"
                    : "文本高亮"}
              </span>
              <span class="annot-id-pill" title={selectedAnn.id}>
                {selectedAnn.id}
              </span>
            </div>

            {selectedAnn.text && <div class="annot-excerpt">{selectedAnn.text}</div>}
            {cropSrc && <img class="qa-crop-thumb" src={cropSrc} alt="批注截图" />}

            {selectedAnn.source === "local" ? (
              <div class="annot-editor">
                <div class="color-swatches">
                  {ANNOTATION_COLORS.map((c) => (
                    <button
                      key={c.hex}
                      type="button"
                      class={`color-swatch ${selectedAnn.color === c.hex ? "active" : ""}`}
                      style={{ backgroundColor: c.hex }}
                      title={c.name}
                      onClick={() => onUpdateAnnotation(selectedAnn, { color: c.hex })}
                    />
                  ))}
                </div>
                <div class="annot-comment-row">
                  <input
                    class="input"
                    style={{ flex: 1, minWidth: 0 }}
                    type="text"
                    placeholder="添加批注标签/备注..."
                    value={commentDraft}
                    onInput={(e) => setCommentDraft((e.target as HTMLInputElement).value)}
                  />
                  <button
                    class="btn"
                    onClick={() => onUpdateAnnotation(selectedAnn, { comment: commentDraft })}
                    title="保存备注"
                  >
                    保存
                  </button>
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end" }}>
                  {confirmDeleteId === selectedAnn.id ? (
                    <div class="controls-group">
                      <button
                        class="btn danger-btn"
                        onClick={() => onDeleteAnnotation(selectedAnn)}
                      >
                        确认删除
                      </button>
                      <button class="btn ghost" onClick={() => setConfirmDeleteId(null)}>
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      class="btn ghost"
                      style={{ color: "var(--danger)", fontSize: "11px" }}
                      onClick={() => setConfirmDeleteId(selectedAnn.id)}
                    >
                      🗑 删除本地批注
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <div style={{ fontSize: "11px", color: "var(--text-tertiary)", marginTop: "6px", lineHeight: 1.4 }}>
                {selectedAnn.comment ? `Zotero 批注：${selectedAnn.comment}` : "Zotero 原生高亮只读；关联对话保存在旁路存储中。"}
              </div>
            )}
          </div>

          <div class="annot-action-bar">
            {canUpdateContext && (
              <button
                class="btn primary"
                onClick={() => onFollowUpInCurrentChat(selectedAnn)}
                title="挂载该批注及已有对话摘要到当前对话输入框"
              >
                + 当前对话追问
              </button>
            )}
            {canSendMessage && (
              <>
                <button
                  class="btn"
                  onClick={() => onStartNewChatForAnnotation(selectedAnn)}
                  title="为该批注开启一段独立新对话并绑定入口"
                >
                  🚀 新对话讨论
                </button>
                <button
                  class="btn"
                  onClick={() => onArchiveToAnnotation(selectedAnn)}
                  title="通知 Agent 将当前对话中的问答归档到此批注下"
                >
                  📥 归档当前问答
                </button>
              </>
            )}
          </div>

          <div class="section-label">关联对话 ({selectedAnn.threads.length})</div>
          {selectedAnn.threads.length === 0 ? (
            <div style={{ color: "var(--text-tertiary)", fontSize: "12px", padding: "6px 2px", lineHeight: 1.45 }}>
              该批注还没有关联对话。可点击上方「+ 当前对话追问」或「🚀 新对话讨论」建立对话关联。
            </div>
          ) : (
            selectedAnn.threads.map((thr) => {
              const isExpanded = expandedThreads[thr.threadId] ?? false;
              const convTranscript = thr.conversationId ? transcripts[thr.conversationId] : undefined;
              const isLoadingConv = thr.conversationId ? Boolean(loadingTranscripts[thr.conversationId]) : false;
              const reusableContent =
                thr.answer ||
                (convTranscript?.turns
                  ?.filter((t) => t.role === "assistant")
                  .slice(-1)[0]?.text ??
                  "");

              return (
                <div class="thread-card" key={thr.threadId}>
                  <div class="thread-card-header" onClick={() => toggleThreadOpen(thr)} style={{ cursor: "pointer" }}>
                    <div class="thread-card-title" title="点击直接查看对话内容">
                      {isExpanded ? "▾ " : "▸ "}
                      {thr.title}
                    </div>
                    <div class="controls-group" onClick={(e) => e.stopPropagation()}>
                      <span class={`thread-mode-pill ${thr.mode}`}>
                        {thr.mode === "archived_qa" ? "已归档" : "关联对话"}
                      </span>
                      {thr.conversationId && isExpanded && (
                        <button
                          class="btn ghost"
                          style={{ padding: "1px 5px", fontSize: "11px" }}
                          onClick={() => loadTranscript(thr.conversationId!, true)}
                          title="刷新最新对话内容"
                        >
                          ↻
                        </button>
                      )}
                      <button
                        class="tab-close"
                        onClick={() => onDeleteThread(selectedAnn, thr.threadId)}
                        title="移除此段对话关联"
                      >
                        ×
                      </button>
                    </div>
                  </div>

                  {!isExpanded && (
                    <div class="thread-collapsed-hint" onClick={() => toggleThreadOpen(thr)}>
                      点击直接查看对话内容{thr.conversationId ? ` (#${thr.conversationId.slice(0, 8)})` : ""}
                    </div>
                  )}

                  {isExpanded && (
                    <div class="thread-detail-body">
                      {thr.answer && (
                        <div class="thread-summary-box">
                          <div class="thread-sub-label">📌 归档结论</div>
                          <div class="thread-answer-body">
                            <MarkdownView text={thr.answer} onOpenLink={onOpenExternalLink} />
                          </div>
                        </div>
                      )}

                      {thr.conversationId && (
                        <div class="thread-transcript-box">
                          <div class="thread-sub-label">
                            💬 完整对话记录 ({thr.conversationId.slice(0, 8)})
                          </div>
                          {isLoadingConv ? (
                            <div style={{ fontSize: "11.5px", color: "var(--text-tertiary)", padding: "4px 0" }}>
                              正在读取对话内容...
                            </div>
                          ) : convTranscript && convTranscript.found && convTranscript.turns.length > 0 ? (
                            <div class="transcript-turns">
                              {convTranscript.turns.map((turn, idx) => (
                                <div key={idx} class={`transcript-turn ${turn.role}`}>
                                  <div class="transcript-role">
                                    {turn.role === "user" ? "你" : "Antigravity"}
                                  </div>
                                  <div class="transcript-text">
                                    <MarkdownView text={turn.text} onOpenLink={onOpenExternalLink} />
                                  </div>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div style={{ fontSize: "11.5px", color: "var(--text-tertiary)", padding: "4px 0" }}>
                              暂未读取到新回复（后台对话可能仍在生成中，点击右上角 ↻ 刷新）。
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {thr.codeLinks && thr.codeLinks.length > 0 && (
                    <div class="thread-code-links">
                      {thr.codeLinks.map((c) => (
                        <code key={c} class="code-link-chip">
                          {c}
                        </code>
                      ))}
                    </div>
                  )}

                  <div class="thread-footer">
                    <span style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>
                      {thr.updatedAt.replace("T", " ").slice(0, 16)}
                    </span>
                    {reusableContent && canUpdateContext && (
                      <button
                        class="btn ghost"
                        style={{ padding: "2px 6px", fontSize: "11px" }}
                        onClick={() => onReuseThreadContent(selectedAnn, thr, reusableContent)}
                        title="将此段对话结论挂载到当前对话输入框继续追问"
                      >
                        + 复用结论
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </>
    );
  }

  return (
    <>
      {scopeBar}
      <div class="drawer-header">
        <span style={{ fontSize: "12px" }}>
          批注与对话 ({annotations.length})
        </span>
        <div class="controls-group">
          <span class="scope-pill" title={storageScope === "project" ? "持久化到项目 papers/annotations/" : "保存在插件本地数据目录"}>
            {storageScope === "project" ? "项目库" : "本地库"}
          </span>
          <button class="btn ghost" onClick={onRefresh} title="刷新批注">
            ↻
          </button>
        </div>
      </div>

      <div class="annot-filter-bar">
        {(
          [
            ["all", "全部"],
            ["with_threads", "有对话"],
            ["local", "本地"],
            ["zotero", "Zotero"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            class={`filter-pill ${filter === key ? "active" : ""}`}
            onClick={() => setFilter(key)}
          >
            {label}
          </button>
        ))}
      </div>

      <div class="drawer-scroll">
        {loading ? (
          <div style={{ color: "var(--text-tertiary)", padding: "12px 6px" }}>正在加载批注...</div>
        ) : filtered.length === 0 ? (
          <div style={{ color: "var(--text-secondary)", fontSize: "12px", padding: "12px 6px", lineHeight: 1.5 }}>
            暂无匹配的批注。
            <br />
            <br />
            在 PDF 上划选原文或框选公式/图表后，可保存为高亮批注并绑定一段或多段对话；也可以直接点击 PDF 上已有的 Zotero 高亮来关联对话。
          </div>
        ) : (
          filtered.map((ann) => {
            const cropSrc = getCropSrc(ann);
            return (
              <div
                key={ann.id}
                class="annot-list-card"
                style={{ borderLeftColor: ann.color }}
                onClick={() => {
                  onSelectAnnotation(ann.id);
                  onJumpToAnnotation(ann);
                }}
              >
                <div class="annot-list-top">
                  <span class="annot-source-pill">
                    {ann.source === "zotero" ? "Zotero" : ann.kind === "crop" ? "框选" : "高亮"}
                  </span>
                  <button
                    class="qa-anchor-btn"
                    onClick={(e) => {
                      e.stopPropagation();
                      onJumpToAnnotation(ann);
                    }}
                    title="跳回 PDF 对应页"
                  >
                    {ann.attachmentLabel} p.{ann.page}
                  </button>
                </div>

                {ann.text && <div class="annot-list-excerpt">{ann.text}</div>}
                {cropSrc && <img class="qa-crop-thumb" src={cropSrc} alt="Crop preview" />}
                {ann.comment && <div class="annot-list-comment">📝 {ann.comment}</div>}

                <div class="annot-list-bottom">
                  <span class={ann.threads.length > 0 ? "thread-count-pill active" : "thread-count-pill"}>
                    {ann.threads.length > 0 ? `💬 ${ann.threads.length} 段对话` : "暂无对话"}
                  </span>
                  <span style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>点击管理 →</span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </>
  );
}
