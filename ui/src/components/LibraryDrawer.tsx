import { useState } from "preact/hooks";
import type { ZoteroCollection, ZoteroItemSummary, ZoteroLibrary } from "../lib/types";

interface LibraryDrawerProps {
  libraries: ZoteroLibrary[];
  collections: ZoteroCollection[];
  items: ZoteroItemSummary[];
  activeItemKey: string | null;
  loading: boolean;
  onFilterChange: (opts: {
    libraryId?: number;
    collection?: string;
    query?: string;
    searchFulltext?: boolean;
  }) => void;
  onOpenPaper: (item: ZoteroItemSummary) => void;
  onClose: () => void;
}

export function LibraryDrawer({
  libraries,
  collections,
  items,
  activeItemKey,
  loading,
  onFilterChange,
  onOpenPaper,
  onClose,
}: LibraryDrawerProps) {
  const [libraryId, setLibraryId] = useState<number | undefined>(undefined);
  const [collection, setCollection] = useState<string | undefined>(undefined);
  const [query, setQuery] = useState("");
  const [searchFulltext, setSearchFulltext] = useState(false);

  const visibleCollections = collections.filter(
    (c) => libraryId === undefined || c.libraryID === libraryId,
  );

  const triggerSearch = (overrides?: {
    lib?: number | undefined;
    col?: string | undefined;
    q?: string;
    ft?: boolean;
  }) => {
    const nextLib = overrides && "lib" in overrides ? overrides.lib : libraryId;
    const nextCol = overrides && "col" in overrides ? overrides.col : collection;
    const nextQ = overrides && "q" in overrides ? overrides.q ?? "" : query;
    const nextFt = overrides && "ft" in overrides ? !!overrides.ft : searchFulltext;
    onFilterChange({
      libraryId: nextLib,
      collection: nextCol,
      query: nextQ.trim() || undefined,
      searchFulltext: nextFt,
    });
  };

  return (
    <aside class="drawer">
      <div class="drawer-header">
        <span>Zotero 文库</span>
        <button class="tab-close" onClick={onClose} title="收起抽屉">
          ×
        </button>
      </div>

      <div class="drawer-controls">
        <select
          class="select"
          value={libraryId ?? ""}
          onChange={(e) => {
            const raw = (e.target as HTMLSelectElement).value;
            const nextLib = raw ? parseInt(raw, 10) : undefined;
            setLibraryId(nextLib);
            setCollection(undefined);
            triggerSearch({ lib: nextLib, col: undefined });
          }}
        >
          <option value="">全部文库 ({libraries.reduce((s, l) => s + l.paperCount, 0)})</option>
          {libraries.map((lib) => (
            <option key={lib.libraryID} value={lib.libraryID}>
              {lib.name} ({lib.paperCount})
            </option>
          ))}
        </select>

        <div style={{ display: "flex", gap: "4px" }}>
          <input
            class="input"
            style={{ flex: 1 }}
            placeholder="搜标题 / 作者 / 关键词..."
            value={query}
            onInput={(e) => setQuery((e.target as HTMLInputElement).value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") triggerSearch();
            }}
          />
          <button class="btn" onClick={() => triggerSearch()}>
            搜
          </button>
        </div>

        <label style={{ display: "flex", alignItems: "center", gap: "5px", fontSize: "11.5px", color: "var(--text-secondary)" }}>
          <input
            type="checkbox"
            checked={searchFulltext}
            onChange={(e) => {
              const checked = (e.target as HTMLInputElement).checked;
              setSearchFulltext(checked);
              if (query.trim()) triggerSearch({ ft: checked });
            }}
          />
          包含 PDF 全文检索
        </label>
      </div>

      <div class="drawer-scroll">
        {visibleCollections.length > 0 && (
          <>
            <div class="section-label">分类目录</div>
            <button
              class={`col-item ${collection === undefined ? "active" : ""}`}
              onClick={() => {
                setCollection(undefined);
                triggerSearch({ col: undefined });
              }}
            >
              <span>全部文献</span>
            </button>
            {visibleCollections.map((c) => (
              <button
                key={`${c.libraryID}-${c.key}`}
                class={`col-item ${collection === c.key ? "active" : ""}`}
                onClick={() => {
                  setCollection(c.key);
                  triggerSearch({ col: c.key });
                }}
                title={c.path}
              >
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {c.path}
                </span>
                <span style={{ color: "var(--text-tertiary)", fontSize: "11px" }}>{c.paperCount}</span>
              </button>
            ))}
          </>
        )}

        <div class="section-label">
          文献列表 {loading ? "(加载中...)" : `(${items.length})`}
        </div>
        {items.length === 0 && !loading ? (
          <div style={{ color: "var(--text-tertiary)", fontSize: "12px", padding: "8px 4px" }}>
            当前筛选条件下没有论文。
          </div>
        ) : (
          items.map((item) => (
            <button
              key={`${item.libraryID}-${item.key}`}
              class={`paper-card ${item.key === activeItemKey ? "active" : ""}`}
              onClick={() => onOpenPaper(item)}
            >
              <div class="paper-card-title">{item.title}</div>
              <div class="paper-card-meta">
                {item.authors.length > 0 && <span>{item.authors[0]}{item.authors.length > 1 ? " et al." : ""}</span>}
                {item.year && <span>{item.year}</span>}
                {item.hasPdf && <span class="badge pdf">PDF</span>}
                {item.annotationCount > 0 && <span class="badge">🖍 {item.annotationCount}</span>}
              </div>
              {item.fulltextSnippet && (
                <div style={{ marginTop: "4px", fontSize: "11px", color: "var(--text-tertiary)" }}>
                  …{item.fulltextSnippet.slice(0, 120)}…
                </div>
              )}
            </button>
          ))
        )}
      </div>
    </aside>
  );
}
