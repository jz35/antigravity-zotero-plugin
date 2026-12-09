import { useEffect, useState } from "preact/hooks";
import type { App } from "@modelcontextprotocol/ext-apps";
import { callJsonTool } from "../lib/pdfLoader";
import type { ArchivedQAEntry, ProjectPaperNotes } from "../lib/types";

interface ProjectNotesDrawerProps {
  app: App;
  workspaceDir: string | null;
  notes: ProjectPaperNotes | null;
  loading: boolean;
  canUpdateContext: boolean;
  canSendMessage: boolean;
  onRefresh: () => void;
  onPickWorkspaceNative: () => void;
  onBindCurrentChatWorkspace: () => void;
  onOpenMarkdownFile: (uri: string) => void;
  onJumpToAnchor: (attachmentLabel: string | null, page: number) => void;
  onAttachArchivedQA: (entry: ArchivedQAEntry) => void;
  onOpenAnnotation?: (annotationId: string) => void;
  onCopyConversationLink?: (conversationId: string) => void;
  onClose: () => void;
}

export function ProjectNotesDrawer({
  app,
  workspaceDir,
  notes,
  loading,
  canUpdateContext,
  canSendMessage,
  onRefresh,
  onPickWorkspaceNative,
  onBindCurrentChatWorkspace,
  onOpenMarkdownFile,
  onJumpToAnchor,
  onAttachArchivedQA,
  onOpenAnnotation,
  onCopyConversationLink,
  onClose,
}: ProjectNotesDrawerProps) {
  const [previews, setPreviews] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!workspaceDir || !notes?.exists) return;
    const relPaths = notes.qaEntries
      .map((q) => q.imageRelPath)
      .filter((p): p is string => Boolean(p && p.startsWith("assets/")));

    let cancelled = false;
    for (const rel of relPaths) {
      if (previews[rel]) continue;
      callJsonTool<{ dataUrl: string }>(app, "zotero_app_get_crop_preview", {
        workspace_dir: workspaceDir,
        rel_path: rel,
      })
        .then((res) => {
          if (!cancelled && res.dataUrl) {
            setPreviews((prev) => ({ ...prev, [rel]: res.dataUrl }));
          }
        })
        .catch(() => {
          // Ignore missing previews
        });
    }
    return () => {
      cancelled = true;
    };
  }, [app, workspaceDir, notes]);

  return (
    <>
      <div class="drawer-header">
        <span>本项目笔记</span>
        <div class="controls-group">
          <button class="btn ghost" onClick={onRefresh} title="刷新项目笔记">
            ↻
          </button>
          {notes?.exists && notes.noteFileUri && (
            <button
              class="btn"
              onClick={() => onOpenMarkdownFile(notes.noteFileUri!)}
              title="在 Antigravity 侧栏打开原始 Markdown 文件"
            >
              打开 .md
            </button>
          )}
          <button class="tab-close" onClick={onClose} title="收起">
            ×
          </button>
        </div>
      </div>

      <div class="drawer-scroll">
        {!workspaceDir ? (
          <div style={{ color: "var(--text-secondary)", fontSize: "12px", padding: "12px 6px", lineHeight: 1.5, display: "flex", flexDirection: "column", gap: "8px" }}>
            <div>尚未绑定当前实验项目目录。无需手动输入路径，可直接选择：</div>
            {canSendMessage && (
              <button class="btn primary" onClick={onBindCurrentChatWorkspace}>
                ⚡ 自动绑定当前对话项目
              </button>
            )}
            <button class="btn" onClick={onPickWorkspaceNative}>
              📂 浏览并选择本地文件夹...
            </button>
          </div>
        ) : loading ? (
          <div style={{ color: "var(--text-tertiary)", padding: "12px 6px" }}>正在读取项目笔记...</div>
        ) : !notes || !notes.exists ? (
          <div style={{ color: "var(--text-secondary)", fontSize: "12px", padding: "12px 6px", lineHeight: 1.5 }}>
            当前项目下尚未归档该论文的笔记（<code>papers/&lt;citekey&gt;.md</code>）。
            <br />
            <br />
            划词或框选公式提问后，点击顶部「归档上次问答」或在聊天中说“归档一下”，即可沉淀到当前项目仓库。
          </div>
        ) : (
          <>
            {notes.summary && (
              <>
                <div class="section-label">1. 核心摘要与超参速查</div>
                <div class="note-section-box">{notes.summary}</div>
              </>
            )}

            {notes.experiments && (
              <>
                <div class="section-label">2. 实验关联与复现记录</div>
                <div class="note-section-box">{notes.experiments}</div>
              </>
            )}

            <div class="section-label">3. 精读问答归档 ({notes.qaEntries.length})</div>
            {notes.qaEntries.length === 0 ? (
              <div style={{ color: "var(--text-tertiary)", fontSize: "12px", padding: "4px 2px" }}>
                暂无问答条目。
              </div>
            ) : (
              notes.qaEntries.map((entry, idx) => (
                <div class="qa-card" key={`${entry.timestamp}-${idx}`}>
                  <div class="qa-card-header">
                    <div class="qa-card-q">{entry.question}</div>
                    {entry.page !== null && (
                      <button
                        class="qa-anchor-btn"
                        onClick={() => onJumpToAnchor(entry.attachmentLabel, entry.page!)}
                        title="点击跳回 PDF 对应页"
                      >
                        {entry.attachmentLabel ? `${entry.attachmentLabel} ` : ""}p.{entry.page}
                      </button>
                    )}
                  </div>
                  <div class="qa-card-body">{entry.body}</div>
                  {entry.imageRelPath && previews[entry.imageRelPath] && (
                    <img
                      class="qa-crop-thumb"
                      src={previews[entry.imageRelPath]}
                      alt="Archived crop"
                    />
                  )}
                  {(entry.annotationId || entry.conversationId) && (
                    <div class="qa-meta-pills">
                      {entry.annotationId && onOpenAnnotation && (
                        <button
                          class="btn ghost"
                          style={{ padding: "2px 6px", fontSize: "11px" }}
                          onClick={() => onOpenAnnotation(entry.annotationId!)}
                          title="跳到对应 PDF 批注与多段对话"
                        >
                          🔖 {entry.annotationId}
                        </button>
                      )}
                      {entry.conversationId && onCopyConversationLink && (
                        <button
                          class="btn ghost"
                          style={{ padding: "2px 6px", fontSize: "11px" }}
                          onClick={() => onCopyConversationLink(entry.conversationId!)}
                          title={`复制 conversation://${entry.conversationId}`}
                        >
                          💬 {entry.conversationId.slice(0, 8)}
                        </button>
                      )}
                    </div>
                  )}
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "6px" }}>
                    <span style={{ fontSize: "10.5px", color: "var(--text-tertiary)" }}>{entry.timestamp}</span>
                    {canUpdateContext && (
                      <button
                        class="btn ghost"
                        style={{ padding: "2px 6px", fontSize: "11px" }}
                        onClick={() => onAttachArchivedQA(entry)}
                        title="将此历史结论挂载到新实验对话中"
                      >
                        + 复用结论
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </>
        )}
      </div>
    </>
  );
}
