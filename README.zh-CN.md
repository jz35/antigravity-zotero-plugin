<p align="center">
  <img src="assets/banner.svg" alt="Zotero Desktop Plugin for Antigravity" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/jz35/antigravity-zotero-plugin/actions/workflows/ci.yml">
    <img src="https://github.com/jz35/antigravity-zotero-plugin/actions/workflows/ci.yml/badge.svg" alt="CI" />
  </a>
  <a href="https://github.com/jz35/antigravity-zotero-plugin/releases/latest">
    <img src="https://img.shields.io/github/v/release/jz35/antigravity-zotero-plugin?color=e5433e&label=release" alt="Release" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" />
  </a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/MCP-Stdio%20JSON--RPC-111827" alt="MCP Stdio" />
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

---

**Zotero Desktop Plugin for Antigravity** 将 Google Antigravity 直接连接到你本机的 **Zotero Desktop** 文献库。无需云端 API Key、无需手动导出，即可浏览个人文库与群组文库、检索嵌套分类、搜索文献元数据与 PDF 全文、按页阅读论文原文、汇总你的 PDF 高亮与批注，并一键导出规范的 BibTeX 引用。

## ✨ 核心特性

- 🔒 **纯本地只读，隐私安全** — 不上传任何文献数据，不需要配置 Zotero Web API Key，也绝不修改你的 `zotero.sqlite`。
- ⚡ **Zotero 开着或关着都能用** — 采用带 `mtime` 缓存的 WAL 安全只读快照（同步读取 `zotero.sqlite` 与 `zotero.sqlite-wal`），即使 Zotero 桌面端正处于运行独占锁状态，也能实时读取最新文献与批注。
- 📖 **Antigravity 侧栏交互式原版 PDF 阅读器（v2.0 新增）** — 基于 MCP Apps (`ui://`) + 离线 `PDF.js` 直接在右侧辅助面板渲染原版 PDF，支持可折叠文库抽屉、多论文标签页、同条目多 PDF（正文/附录）切换、Zotero 原生高亮叠加、划词提问与**矩形框选公式/图表多模态提问**。
- 🗂️ **实验项目 `papers/` 按需问答沉淀库（v2.0 新增）** — 精读提问与实验复现结论按需归档到当前实验项目的 `papers/<citekey>.md`（三分区：超参速查 / 实验关联 / 问答归档），自动落盘框选截图到 `papers/assets/<citekey>/`，并同步维护 `papers/INDEX.md` 与 `papers/references.bib`；后续开新对话跑实验时自动优先复用已归档结论。
- 📚 **个人库 + 群组库全覆盖** — 同时支持 **My Library**、同步的 **Group Libraries（群组文库）**、多级嵌套分类（`父目录 / 子目录`）、标签以及独立拖入的 PDF 附件，并自动过滤回收站中的条目。
- 🧩 **零强制第三方依赖** — 已预构建离线单文件前端阅读器，终端用户安装后仅依赖 Python 3.10+ 标准库即可开箱运行（无需安装 Node.js 或 pip 包），兼容 Windows、macOS 与 Linux。

## 🏗️ 工作原理

```mermaid
flowchart LR
    A["Antigravity Agent<br/>(Skill + 自然语言指令)"] <-->|"MCP Stdio 协议"| B["zotero_mcp.py<br/>(10 个 zotero_* 工具)"]
    B -->|"自动发现配置"| C["profiles.ini / prefs.js<br/>(或 ZOTERO_DATA_DIR)"]
    B -->|"WAL 安全只读快照"| D["zotero.sqlite + -wal"]
    B -->|"读取 PDF / 全文缓存"| E["storage/&lt;KEY&gt;/ 与链接附件"]
```

## 🚀 快速安装

### 方式一：通过 Antigravity CLI 安装（推荐）

```bash
agy plugin install https://github.com/jz35/antigravity-zotero-plugin
```

### 方式二：手动克隆安装

直接克隆到全局 Antigravity 插件目录即可：

```bash
# macOS / Linux
git clone https://github.com/jz35/antigravity-zotero-plugin.git ~/.gemini/config/plugins/zotero

# Windows (PowerShell)
git clone https://github.com/jz35/antigravity-zotero-plugin.git "$env:USERPROFILE\.gemini\config\plugins\zotero"
```

Antigravity 会自动发现并加载插件，无需重启。

### 可选增强：更精准的 PDF 分页提取

插件默认使用 Zotero 自带的 `.zotero-ft-cache` 即可直接读取全文；若环境中安装了以下任一工具，会自动升级为带精确页码的 PDF 解析：

```bash
pip install pymupdf   # 推荐：速度最快、分页与排版最准确
# 或：pip install pypdf
# 或：安装 poppler (pdftotext)
```

> **macOS / Linux 提示：** 如果你的系统默认只有 `python3` 而没有 `python` 命令，请将 [mcp_config.json](mcp_config.json) 中的 `"command": "python"` 改为 `"command": "python3"`。

## 🛠️ MCP 工具一览

| 工具名 | 功能说明 |
| :--- | :--- |
| `zotero_open_reader` | 在 Antigravity 右侧辅助面板（或全屏侧栏）打开交互式 PDF 阅读器，支持无参浏览文库或指定 `item_key` / `page` / `workspace_dir` 联动打开。 |
| `zotero_archive_paper_note` | 按需将精读问答、超参速查或实验复现结论归档到当前项目的 `papers/<citekey>.md`，自动迁入截图并同步更新 `papers/INDEX.md` 与 `papers/references.bib`。 |
| `zotero_get_project_notes` | 读取当前实验项目 `papers/` 中已归档的单篇论文笔记或总表 `INDEX.md`。 |
| `zotero_status` | 检查连接状态、自动发现的数据目录、Zotero 版本、文库列表及文献/附件/批注统计。 |
| `zotero_list_libraries` | 列出 **My Library**、所有 **Group Libraries** 与 RSS Feeds 及其文献与分类数量。 |
| `zotero_list_collections` | 列出所有分类目录与多级子目录的完整层级路径（`path`）和条目数。 |
| `zotero_list_items` | 按文库、分类（默认包含子分类）、标签或文献类型分页浏览条目。 |
| `zotero_search_items` | 跨标题、作者、摘要、期刊/会议、DOI、arXiv ID、标签、笔记与批注的加权搜索；开启 `search_fulltext: true` 可同时检索 PDF 全文并返回匹配片段。 |
| `zotero_get_item` | 按 `item_key` 获取单篇论文的完整元数据、作者顺序、笔记、本地附件路径及 PDF 批注。 |
| `zotero_read_paper_fulltext` | 按页码区间（`start_page`–`end_page`）或跨页关键词（`search_term`）读取论文 PDF / HTML / 文本正文。 |
| `zotero_get_annotations` | 按单篇论文、整个分类文件夹或文库提取与检索 PDF 高亮、下划线、便签与评论（支持 `query` 与十六进制颜色筛选）。 |
| `zotero_list_tags` | 列出当前活跃文献中使用的标签并按频次排序。 |
| `zotero_export_bibtex` | 为指定 `item_keys` 或整个 `collection` 生成规范的 BibTeX 引用条目。 |

## 💬 使用示例

启用插件后，直接在 Antigravity 对话中提问即可：

- *“列出我 Zotero 里的所有个人库和群组库，以及每个文件夹里有哪些论文。”*
- *“帮我在 Zotero 里（包括 PDF 全文）搜一下关于 experience replay 的论文，并对比它们的方法。”*
- *“阅读我 Zotero 中论文 `3TKANQM4` 的第 1–6 页，总结核心贡献和局限性。”*
- *“汇总我在 `Robot Memory` 分类下所有黄色高亮和批注笔记。”*
- *“把我 Zotero 中 `Weekly Papers` 文件夹里的所有论文导出为 BibTeX。”*

## ⚙️ 自定义配置（可选）

插件会自动读取 Zotero 的 `profiles.ini` → `prefs.js`（`extensions.zotero.dataDir`），未自定义时默认回退到 `~/Zotero`。

如果你的 `zotero.sqlite` 放在非标准目录，可以在 [mcp_config.json](mcp_config.json) 中通过 `ZOTERO_DATA_DIR` 指定：

```json
{
  "mcpServers": {
    "zotero-desktop": {
      "command": "python",
      "args": ["-u", "server/zotero_mcp.py"],
      "env": {
        "ZOTERO_DATA_DIR": "D:/CustomPath/Zotero"
      }
    }
  }
}
```

## 🧪 本地测试

运行自包含单元测试（使用临时模拟 SQLite 数据库，完全不接触你的真实 Zotero 数据）：

```bash
python -m unittest discover -s tests -v
```

## 📄 开源协议

基于 [MIT License](LICENSE) 开源。Copyright © 2026 [jz35](https://github.com/jz35)。
