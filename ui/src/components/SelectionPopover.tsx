import type { ActiveSelection, ZoteroItemDetail } from "../lib/types";

interface SelectionPopoverProps {
  selection: ActiveSelection;
  item: ZoteroItemDetail;
  canUpdateContext: boolean;
  canSendMessage: boolean;
  onAttachContext: () => void;
  onQuickAction: (action: "explain" | "hyperparams" | "compare_code") => void;
  onClose: () => void;
}

export function SelectionPopover({
  selection,
  item,
  canUpdateContext,
  canSendMessage,
  onAttachContext,
  onQuickAction,
  onClose,
}: SelectionPopoverProps) {
  const anchorLabel = `[${selection.attachmentLabel} p.${selection.page}]`;
  const left = Math.max(12, Math.min(selection.x, window.innerWidth - 324));
  const top = Math.max(48, Math.min(selection.y, window.innerHeight - 220));

  return (
    <div
      class="selection-popover"
      style={{ left: `${left}px`, top: `${top}px` }}
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <span style={{ fontWeight: 600, fontSize: "12px" }}>
          {selection.kind === "crop" ? "框选区域" : "已选原文"} · {item.citekey || item.key} {anchorLabel}
        </span>
        <button class="tab-close" onClick={onClose} title="关闭">
          ×
        </button>
      </div>

      {selection.kind === "text" && selection.text && (
        <div class="popover-preview-text">{selection.text}</div>
      )}
      {selection.kind === "crop" && selection.cropDataUrl && (
        <img class="popover-preview-img" src={selection.cropDataUrl} alt="Cropped region" />
      )}

      <div class="popover-actions">
        {canUpdateContext && (
          <button class="btn primary" onClick={onAttachContext}>
            + 挂载到输入框
          </button>
        )}
        {canSendMessage && (
          <>
            <button class="btn" onClick={() => onQuickAction("explain")}>
              解释公式/段落
            </button>
            <button class="btn" onClick={() => onQuickAction("hyperparams")}>
              提取超参与实现细节
            </button>
            <button class="btn" onClick={() => onQuickAction("compare_code")}>
              对照当前项目代码
            </button>
          </>
        )}
      </div>
    </div>
  );
}
