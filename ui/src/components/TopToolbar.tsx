import { useState } from "preact/hooks";
import type { ReaderTab, ZoteroAttachment, ZoteroItemDetail } from "../lib/types";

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
  activeWorkspace: string | null;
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
  activeWorkspace,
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
}: TopToolbarProps) {
  const [editingWs, setEditingWs] = useState(false);
  const [wsInput, setWsInput] = useState(activeWorkspace ?? "");

  const pdfAttachments: ZoteroAttachment[] = (activeItem?.attachments ?? []).filter(
    (a) => a.fileExists && (a.contentType === "application/pdf" || (a.filename ?? "").toLowerCase().endsWith(".pdf")),
  );

  const wsShortName = activeWorkspace
    ? activeWorkspace.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || activeWorkspace
    : "未绑定项目";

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
          title="展开/收起本项目归档笔记"
        >
          📝 项目笔记
        </button>
      </div>

      {/* Row 2: PDF Controls, Multi-Attachment Switcher, Crop Mode, Archive Action */}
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

        {editingWs ? (
          <div class="controls-group">
            <input
              class="input"
              style={{ width: "170px" }}
              placeholder="输入项目绝对路径..."
              value={wsInput}
              onInput={(e) => setWsInput((e.target as HTMLInputElement).value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && wsInput.trim()) {
                  onWorkspaceChange(wsInput.trim());
                  setEditingWs(false);
                } else if (e.key === "Escape") {
                  setEditingWs(false);
                }
              }}
            />
            <button
              class="btn primary"
              onClick={() => {
                if (wsInput.trim()) onWorkspaceChange(wsInput.trim());
                setEditingWs(false);
              }}
            >
              确定
            </button>
          </div>
        ) : (
          <button
            class="btn ghost"
            onClick={() => {
              setWsInput(activeWorkspace ?? "");
              setEditingWs(true);
            }}
            title={activeWorkspace ? `当前绑定实验项目: ${activeWorkspace}（点击修改）` : "点击绑定当前实验项目路径"}
          >
            📁 {wsShortName}
          </button>
        )}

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
