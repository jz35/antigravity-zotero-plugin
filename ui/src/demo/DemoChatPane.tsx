import { useEffect, useRef, useState } from "preact/hooks";
import { MarkdownView } from "../components/MarkdownView";
import type { DemoMockApp } from "./demoMockApp";

interface DemoChatPaneProps {
  demoApp: DemoMockApp;
}

export function DemoChatPane({ demoApp }: DemoChatPaneProps) {
  const [, setTick] = useState(0);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    return demoApp.subscribe(() => setTick((t) => t + 1));
  }, [demoApp]);

  const conversations = demoApp.getConversations();
  const activeConvId = demoApp.getActiveConversationId();
  const transcript = demoApp.getActiveTranscript();
  const attachedContext = demoApp.getAttachedContext();

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [transcript.turns.length, activeConvId]);

  const handleSend = async (e?: Event) => {
    e?.preventDefault();
    const text = input.trim();
    if (!text && !attachedContext) return;
    setSending(true);
    setInput("");
    try {
      await demoApp.submitChatInput(text || "请结合这段选区内容进行解析。");
    } finally {
      setSending(false);
    }
  };

  const contextSummary = (() => {
    if (!attachedContext) return null;
    const citeMatch = attachedContext.match(/Citekey:\s*([^\s|]+)/);
    const locMatch = attachedContext.match(/Location:\s*(\[[^\]]+\])/);
    const annMatch = attachedContext.match(/Annotation ID:\s*(\S+)/);
    return [
      citeMatch ? citeMatch[1] : "论文选区",
      locMatch ? locMatch[1] : "",
      annMatch ? annMatch[1] : "",
    ]
      .filter(Boolean)
      .join(" · ");
  })();

  return (
    <aside class="demo-chat-pane">
      <div class="demo-chat-header">
        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <span class="demo-dot" />
          <span style={{ fontWeight: 600, fontSize: "12.5px" }}>Antigravity Chat (模拟宿主)</span>
        </div>
        <select
          class="select demo-conv-select"
          value={activeConvId}
          onChange={(e) => demoApp.setActiveConversationId((e.target as HTMLSelectElement).value)}
          title="切换模拟会话（右侧点「🚀 新对话提问」会自动创建新会话）"
        >
          {conversations.map((c) => (
            <option key={c.id} value={c.id}>
              {c.title} ({Math.ceil(c.turnCount / 2)}轮)
            </option>
          ))}
        </select>
      </div>

      <div class="demo-chat-scroll" ref={scrollRef}>
        {transcript.turns.length === 0 ? (
          <div class="demo-chat-empty">
            在右侧 PDF 上划词或框选公式，点击快捷提问或挂载到输入框，即可体验批注关联与自动归档闭环。
          </div>
        ) : (
          transcript.turns.map((turn, idx) => (
            <div key={idx} class={`demo-chat-msg ${turn.role}`}>
              <div class="demo-chat-role">{turn.role === "user" ? "你" : "Antigravity Agent"}</div>
              <MarkdownView
                text={turn.text}
                onOpenLink={(url) => {
                  demoApp.openLink({ url });
                }}
              />
            </div>
          ))
        )}
      </div>

      <form class="demo-chat-composer" onSubmit={handleSend}>
        {attachedContext && (
          <div class="demo-context-pill" title={attachedContext}>
            <span class="demo-context-pill-text">📎 {contextSummary}</span>
            <button
              type="button"
              class="tab-close"
              onClick={() => demoApp.clearAttachedContext()}
              title="移除挂载上下文"
            >
              ×
            </button>
          </div>
        )}
        <div class="demo-chat-input-row">
          <input
            class="input"
            style={{ flex: 1, minWidth: 0 }}
            type="text"
            placeholder={attachedContext ? "输入针对该选区的问题..." : "输入问题（或直接在右侧划词/框选提问）..."}
            value={input}
            disabled={sending}
            onInput={(e) => setInput((e.target as HTMLInputElement).value)}
          />
          <button type="submit" class="btn primary" disabled={sending || (!input.trim() && !attachedContext)}>
            发送
          </button>
        </div>
      </form>
    </aside>
  );
}
