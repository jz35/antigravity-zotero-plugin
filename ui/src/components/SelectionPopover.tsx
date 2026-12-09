import { useState } from "preact/hooks";
import { ANNOTATION_COLORS, type ActiveSelection, type ZoteroItemDetail } from "../lib/types";

interface SelectionPopoverProps {
  selection: ActiveSelection;
  item: ZoteroItemDetail;
  canUpdateContext: boolean;
  canSendMessage: boolean;
  onSaveAnnotation: (color: string) => void;
  onAttachContext: (color: string, autoSave: boolean) => void;
  onQuickAction: (action: "explain" | "hyperparams" | "compare_code", color: string, autoSave: boolean) => void;
  onAskInNewChat: (color: string) => void;
  onClose: () => void;
}

export function SelectionPopover({
  selection,
  item,
  canUpdateContext,
  canSendMessage,
  onSaveAnnotation,
  onAttachContext,
  onQuickAction,
  onAskInNewChat,
  onClose,
}: SelectionPopoverProps) {
  const [selectedColor, setSelectedColor] = useState<string>(ANNOTATION_COLORS[0].hex);
  const [autoSave, setAutoSave] = useState(true);

  const anchorLabel = `[${selection.attachmentLabel} p.${selection.page}]`;
  const left = Math.max(12, Math.min(selection.x, window.innerWidth - 332));
  const top = Math.max(48, Math.min(selection.y, window.innerHeight - 295));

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
        <div class="popover-preview-text" style={{ borderLeftColor: selectedColor }}>
          {selection.text}
        </div>
      )}
      {selection.kind === "crop" && selection.cropDataUrl && (
        <img class="popover-preview-img" src={selection.cropDataUrl} alt="Cropped region" />
      )}

      <div class="popover-annot-bar">
        <div class="color-swatches" title="选择批注高亮颜色">
          {ANNOTATION_COLORS.map((c) => (
            <button
              key={c.hex}
              type="button"
              class={`color-swatch ${selectedColor === c.hex ? "active" : ""}`}
              style={{ backgroundColor: c.hex }}
              title={c.name}
              onClick={() => setSelectedColor(c.hex)}
            />
          ))}
        </div>
        <label class="popover-autosave-toggle" title="提问或挂载上下文时自动在 PDF 上保存批注并记录对话关联">
          <input
            type="checkbox"
            checked={autoSave}
            onChange={(e) => setAutoSave((e.target as HTMLInputElement).checked)}
          />
          <span>自动存为批注</span>
        </label>
      </div>

      <div class="popover-actions">
        <button class="btn" onClick={() => onSaveAnnotation(selectedColor)} title="保存为持久 PDF 高亮/框选批注">
          🔖 仅保存批注
        </button>
        {canUpdateContext && (
          <button class="btn primary" onClick={() => onAttachContext(selectedColor, autoSave)}>
            + 挂载到输入框
          </button>
        )}
        {canSendMessage && (
          <>
            <button class="btn" onClick={() => onAskInNewChat(selectedColor)} title="为该批注新开一段独立对话并自动绑定">
              🚀 新对话提问
            </button>
            <button class="btn" onClick={() => onQuickAction("explain", selectedColor, autoSave)}>
              解释公式/段落
            </button>
            <button class="btn" onClick={() => onQuickAction("hyperparams", selectedColor, autoSave)}>
              提取超参与实现细节
            </button>
            <button class="btn" onClick={() => onQuickAction("compare_code", selectedColor, autoSave)}>
              对照当前项目代码
            </button>
          </>
        )}
      </div>
    </div>
  );
}
