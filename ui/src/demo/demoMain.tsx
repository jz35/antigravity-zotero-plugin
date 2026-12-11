import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { applyDocumentTheme, type App } from "@modelcontextprotocol/ext-apps";
import { MarkdownView } from "../components/MarkdownView";
import { ZoteroReaderApp } from "../ReaderApp";
import { DemoChatPane } from "./DemoChatPane";
import { DemoMockApp } from "./demoMockApp";
import "./demo.css";

const demoMockApp = new DemoMockApp();
applyDocumentTheme("dark");

function DemoShell() {
  const [showChat, setShowChat] = useState(true);
  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [mdModal, setMdModal] = useState<{ title: string; content: string } | null>(null);

  useEffect(() => {
    demoMockApp.setMarkdownPreviewHandler((title, content) => {
      setMdModal({ title, content });
    });
  }, []);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    applyDocumentTheme(next);
    demoMockApp.setTheme(next);
  };

  return (
    <div class="demo-root">
      <header class="demo-banner">
        <div class="demo-banner-left">
          <span class="demo-badge">LIVE DEMO</span>
          <strong>Zotero Desktop Plugin for Antigravity</strong>
          <span class="demo-subtitle">
            纯前端交互沙箱（含示例 PDF、划词/框选批注、Markdown 多轮对话与项目笔记）
          </span>
        </div>

        <div class="demo-banner-actions">
          <button
            class={`btn ${showChat ? "active" : "ghost"}`}
            onClick={() => setShowChat((v) => !v)}
            title="显示/隐藏左侧模拟 Antigravity 对话栏"
          >
            💬 模拟对话
          </button>
          <button class="btn ghost" onClick={toggleTheme} title="切换深色/浅色主题">
            {theme === "dark" ? "☀️ 浅色" : "🌙 深色"}
          </button>
          <button
            class="btn ghost"
            onClick={() => demoMockApp.resetDemo()}
            title="重置所有演示批注、对话与布局宽度"
          >
            ↺ 重置演示
          </button>
          <a
            class="btn"
            style={{ textDecoration: "none" }}
            href="https://github.com/jz35/antigravity-zotero-plugin"
            target="_blank"
            rel="noopener noreferrer"
          >
            GitHub ↗
          </a>
        </div>
      </header>

      <div class="demo-workspace">
        {showChat && <DemoChatPane demoApp={demoMockApp} />}
        <div class="demo-reader-host">
          <ZoteroReaderApp app={demoMockApp as unknown as App} />
        </div>
      </div>

      {mdModal && (
        <div class="demo-modal-backdrop" onClick={() => setMdModal(null)}>
          <div class="demo-modal" onClick={(e) => e.stopPropagation()}>
            <div class="demo-modal-header">
              <span>📄 papers/{mdModal.title}</span>
              <button class="tab-close" onClick={() => setMdModal(null)}>
                ×
              </button>
            </div>
            <div class="demo-modal-body">
              <MarkdownView
                text={mdModal.content}
                onOpenLink={(url) => demoMockApp.openLink({ url })}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

render(<DemoShell />, document.getElementById("app")!);
