import { useEffect, useRef, useState } from "preact/hooks";
import type { ReaderTab, WorkspaceCandidate, ZoteroAttachment, ZoteroItemDetail } from "../lib/types";

interface TopToolbarProps {
  tabs: ReaderTab[];
  activeTabKey: string | null;
  activeItem: ZoteroItemDetail | null;
  activeAttachmentKey: string | null;
  currentPage: number;
  totalPages: number;
  zoom: number;
  cropMode: boolean;
  libraryDrawerOpen: boolean;
  notesDrawerOpen: boolean;
  annotationCount?: number;
  activeWorkspace: string | null;
  availableWorkspaces: WorkspaceCandidate[];
  canSendMessage: boolean;
  onToggleLibraryDrawer: () => void;
  onToggleNotesDrawer: () => void;
  onSelectTab: (itemKey: string) => void;
  onCloseTab: (itemKey: string) => void;
  onSelectAttachment: (attKey: string) => void;
  onJumpPage: (page: number) => void;
  onZoomChange: (zoom: number) => void;
  onToggleCropMode: () => void;
  onArchiveLastQA: () => void;
  onWorkspaceChange: (ws: string) => void;
  onPickWorkspaceNative: () => void;
  onBindCurrentChatWorkspace: () => void;
  onRefreshWorkspaces: () => void;
}

export function TopToolbar({
  tabs,
  activeTabKey,
  activeItem,
  activeAttachmentKey,
  currentPage,
  totalPages,
  zoom,
  cropMode,
  libraryDrawerOpen,
  notesDrawerOpen,
  annotationCount = 0,
  activeWorkspace,
  availableWorkspaces,
  canSendMessage,
  onToggleLibraryDrawer,
  onToggleNotesDrawer,
  onSelectTab,
  onCloseTab,
  onSelectAttachment,
  onJumpPage,
  onZoomChange,
  onToggleCropMode,
  onArchiveLastQA,
  onWorkspaceChange,
  onPickWorkspaceNative,
  onBindCurrentChatWorkspace,
  onRefreshWorkspaces,
}: TopToolbarProps) {
  const [wsMenuOpen, setWsMenuOpen] = useState(false);
  const wsWrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!wsMenuOpen) return;
    const onDocDown = (e: MouseEvent) => {
      if (wsWrapRef.current && !wsWrapRef.current.contains(e.target as Node)) {
        setWsMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocDown);
    return () => document.removeEventListener("mousedown", onDocDown);
  }, [wsMenuOpen]);

  const pdfAttachments: ZoteroAttachment[] = (activeItem?.attachments ?? []).filter(
    (a) => a.fileExists && (a.contentType === "application/pdf" || (a.filename ?? "").toLowerCase().endsWith(".pdf")),
  );

  const wsShortName = activeWorkspace
    ? activeWorkspace.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || activeWorkspace
    : "选择项目";

  return (
    <div>
      {/* Row 1: Library Toggle + Multi-Paper Tabs + Project Notes Toggle */}
      <div class="tabs-bar">
        <button
          class={`btn ${libraryDrawerOpen ? "active" : "ghost"}`}
          onClick={onToggleLibraryDrawer}
          title="展开/收起 Zotero 文库抽屉"
        >
          📚 文库
        </button>

        <div class="tabs-scroll">
          {tabs.length === 0 ? (
            <span style={{ color: "var(--text-tertiary)", fontSize: "12px", paddingLeft: "4px" }}>
              从左侧文库选择论文打开阅读
            </span>
          ) : (
            tabs.map((tab) => (
              <div
                key={tab.itemKey}
                class={`tab-chip ${tab.itemKey === activeTabKey ? "active" : ""}`}
                onClick={() => onSelectTab(tab.itemKey)}
                title={tab.title}
              >
                <span class="tab-chip-title">{tab.citekey || tab.title}</span>
                <button
                  class="tab-close"
                  onClick={(e) => {
                    e.stopPropagation();
                    onCloseTab(tab.itemKey);
                  }}
                  title="关闭标签页"
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>

        <button
          class={`btn ${notesDrawerOpen ? "active" : "ghost"}`}
          onClick={onToggleNotesDrawer}
          title="展开/收起批注对话与项目归档笔记"
        >
          🔖 批注 & 笔记{annotationCount > 0 ? ` (${annotationCount})` : ""}
        </button>
      </div>

      {/* Row 2: PDF Controls, Multi-Attachment Switcher, Crop Mode, Workspace Picker, Archive Action */}
      <div class="controls-bar">
        {pdfAttachments.length > 1 && (
          <select
            class="select"
            value={activeAttachmentKey ?? pdfAttachments[0].attachmentKey}
            onChange={(e) => onSelectAttachment((e.target as HTMLSelectElement).value)}
            title="切换同一文献下的不同 PDF 附件（正文 / 附录）"
          >
            {pdfAttachments.map((att) => (
              <option key={att.attachmentKey} value={att.attachmentKey}>
                [{att.label || "pdf"}] {att.filename || att.attachmentKey}
              </option>
            ))}
          </select>
        )}

        {activeItem && (
          <>
            <div class="controls-group">
              <button
                class="btn"
                disabled={currentPage <= 1}
                onClick={() => onJumpPage(Math.max(1, currentPage - 1))}
                title="上一页"
              >
                ‹
              </button>
              <input
                class="input page-input"
                type="number"
                min={1}
                max={Math.max(1, totalPages)}
                value={currentPage}
                onChange={(e) => {
                  const val = parseInt((e.target as HTMLInputElement).value, 10);
                  if (!Number.isNaN(val) && val >= 1 && val <= Math.max(1, totalPages)) {
                    onJumpPage(val);
                  }
                }}
              />
              <span style={{ color: "var(--text-secondary)" }}>/ {totalPages || "–"}</span>
              <button
                class="btn"
                disabled={totalPages > 0 && currentPage >= totalPages}
                onClick={() => onJumpPage(Math.min(totalPages, currentPage + 1))}
                title="下一页"
              >
                ›
              </button>
            </div>

            <div class="controls-group">
              <button class="btn" onClick={() => onZoomChange(Math.max(0.6, +(zoom - 0.15).toFixed(2)))} title="缩小">
                −
              </button>
              <span style={{ minWidth: "38px", textAlign: "center", color: "var(--text-secondary)" }}>
                {Math.round(zoom * 100)}%
              </span>
              <button class="btn" onClick={() => onZoomChange(Math.min(2.4, +(zoom + 0.15).toFixed(2)))} title="放大">
                +
              </button>
            </div>

            <button
              class={`btn ${cropMode ? "active" : ""}`}
              onClick={onToggleCropMode}
              title={cropMode ? "当前为框选截图模式，点击切回文本划词" : "切换为矩形框选截图（公式/图表）"}
            >
              {cropMode ? "⊞ 框选截图中" : "⊞ 框选公式/图"}
            </button>
          </>
        )}

        <div class="spacer" />

        <div class="ws-picker-wrap" ref={wsWrapRef}>
          <button
            class={`btn ${wsMenuOpen ? "active" : "ghost"}`}
            onClick={() => {
              const opening = !wsMenuOpen;
              setWsMenuOpen(opening);
              if (opening) onRefreshWorkspaces();
            }}
            title={activeWorkspace ? `当前绑定项目: ${activeWorkspace}（点击切换）` : "选择要绑定 papers/ 笔记的项目"}
          >
            📁 {wsShortName} ▾
          </button>

          {wsMenuOpen && (
            <div class="ws-menu">
              {canSendMessage && (
                <button
                  class="ws-menu-item"
                  onClick={() => {
                    setWsMenuOpen(false);
                    onBindCurrentChatWorkspace();
                  }}
                >
                  <span>⚡ 自动绑定当前对话项目</span>
                </button>
              )}
              <button
                class="ws-menu-item"
                onClick={() => {
                  setWsMenuOpen(false);
                  onPickWorkspaceNative();
                }}
              >
                <span>📂 浏览并选择本地文件夹...</span>
              </button>

              {availableWorkspaces.length > 0 && (
                <>
                  <div class="ws-menu-divider" />
                  <div class="ws-menu-label">可切换的本地项目</div>
                  {availableWorkspaces.map((ws) => {
                    const isActive = activeWorkspace?.toLowerCase() === ws.path.toLowerCase();
                    return (
                      <button
                        key={ws.path}
                        class={`ws-menu-item ${isActive ? "active" : ""}`}
                        title={ws.path}
                        onClick={() => {
                          setWsMenuOpen(false);
                          onWorkspaceChange(ws.path);
                        }}
                      >
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {isActive ? "✓ " : ""}{ws.name}
                        </span>
                        <span style={{ fontSize: "10.5px", color: "var(--text-tertiary)", flexShrink: 0 }}>
                          {ws.hasPapers ? "papers/" : ws.isRecent ? "最近" : ""}
                        </span>
                      </button>
                    );
                  })}
                </>
              )}
            </div>
          )}
        </div>

        {activeItem && canSendMessage && (
          <button
            class="btn primary"
            onClick={onArchiveLastQA}
            title="通知 Agent 将刚才的精读问答按需归档到当前项目 papers/<citekey>.md"
          >
            归档上次问答
          </button>
        )}
      </div>
    </div>
  );
}
