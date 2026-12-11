import { Fragment, type ComponentChildren } from "preact";

interface MarkdownViewProps {
  text: string;
  className?: string;
  onOpenLink?: (url: string) => void;
}

const INLINE_TOKEN_RE =
  /(`[^`\n]+`|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|\*[^*\n]+?\*|~~[^~\n]+?~~|\[[^\]]+\]\([^)\s]+\))/g;

function renderInline(
  line: string,
  onOpenLink?: (url: string) => void,
  keyPrefix = "in",
): ComponentChildren[] {
  const out: ComponentChildren[] = [];
  const re = new RegExp(INLINE_TOKEN_RE.source, "g");
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let seq = 0;

  while ((match = re.exec(line)) !== null) {
    if (match.index > lastIdx) {
      out.push(line.slice(lastIdx, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${seq++}`;

    if (token.startsWith("`") && token.endsWith("`") && token.length >= 2) {
      out.push(
        <code key={key} class="md-inline-code">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("***") && token.endsWith("***") && token.length > 6) {
      out.push(
        <strong key={key}>
          <em>{renderInline(token.slice(3, -3), onOpenLink, `${key}-bi`)}</em>
        </strong>,
      );
    } else if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
      out.push(<strong key={key}>{renderInline(token.slice(2, -2), onOpenLink, `${key}-b`)}</strong>);
    } else if (token.startsWith("*") && token.endsWith("*") && token.length > 2) {
      out.push(<em key={key}>{renderInline(token.slice(1, -1), onOpenLink, `${key}-i`)}</em>);
    } else if (token.startsWith("~~") && token.endsWith("~~") && token.length > 4) {
      out.push(<del key={key}>{renderInline(token.slice(2, -2), onOpenLink, `${key}-s`)}</del>);
    } else if (token.startsWith("[")) {
      const mLink = token.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
      if (mLink) {
        const label = mLink[1];
        const url = mLink[2];
        if (url.startsWith("http://") || url.startsWith("https://")) {
          out.push(
            <a
              key={key}
              href={url}
              class="md-link"
              title={url}
              onClick={(e) => {
                if (onOpenLink) {
                  e.preventDefault();
                  onOpenLink(url);
                }
              }}
              target="_blank"
              rel="noopener noreferrer"
            >
              {label}
            </a>,
          );
        } else {
          out.push(
            <span key={key} class="md-link-pill" title={url}>
              {label}
            </span>,
          );
        }
      } else {
        out.push(token);
      }
    } else {
      out.push(token);
    }

    lastIdx = match.index + token.length;
  }

  if (lastIdx < line.length) {
    out.push(line.slice(lastIdx));
  }
  return out;
}

function splitTableRow(row: string): string[] {
  const trimmed = row.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((c) => c.trim());
}

function isTableSeparator(line: string): boolean {
  const t = line.trim();
  if (!t.includes("|") && !t.includes("-")) return false;
  const cells = splitTableRow(t);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function isBlockStarter(line: string, nextLine?: string): boolean {
  const t = line.trim();
  if (!t) return true;
  if (/^```/.test(t)) return true;
  if (/^#{1,4}\s+/.test(t)) return true;
  if (/^(?:---|\*\*\*|___)\s*$/.test(t)) return true;
  if (/^>\s?/.test(t)) return true;
  if (/^[-*+]\s+/.test(t)) return true;
  if (/^\d+\.\s+/.test(t)) return true;
  if (t.includes("|") && nextLine !== undefined && isTableSeparator(nextLine)) return true;
  return false;
}

export function MarkdownView({ text, className, onOpenLink }: MarkdownViewProps) {
  const normalized = (text || "").replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");
  const blocks: ComponentChildren[] = [];

  let i = 0;
  let bIdx = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // 1. Fenced code block
    const fenceMatch = trimmed.match(/^```([a-zA-Z0-9_+-]*)/);
    if (fenceMatch) {
      const lang = fenceMatch[1] || "";
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length && lines[i].trim().startsWith("```")) {
        i++;
      }
      blocks.push(
        <pre key={`b-${bIdx++}`} class="md-pre">
          {lang && <div class="md-code-lang">{lang}</div>}
          <code>{codeLines.join("\n")}</code>
        </pre>,
      );
      continue;
    }

    // 2. Headings (# .. ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (headingMatch) {
      const lvl = headingMatch[1].length;
      const content = renderInline(headingMatch[2], onOpenLink, `h-${bIdx}`);
      const cls = `md-h md-h${lvl}`;
      const k = `b-${bIdx++}`;
      if (lvl === 1) blocks.push(<h1 key={k} class={cls}>{content}</h1>);
      else if (lvl === 2) blocks.push(<h2 key={k} class={cls}>{content}</h2>);
      else if (lvl === 3) blocks.push(<h3 key={k} class={cls}>{content}</h3>);
      else blocks.push(<h4 key={k} class={cls}>{content}</h4>);
      i++;
      continue;
    }

    // 3. Horizontal rule
    if (/^(?:---|\*\*\*|___)\s*$/.test(trimmed)) {
      blocks.push(<hr key={`b-${bIdx++}`} class="md-hr" />);
      i++;
      continue;
    }

    // 4. GFM Table
    if (trimmed.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes("|") && lines[i].trim() !== "") {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      const k = `b-${bIdx++}`;
      blocks.push(
        <div key={k} class="md-table-wrap">
          <table class="md-table">
            <thead>
              <tr>
                {headers.map((h, ci) => (
                  <th key={ci}>{renderInline(h, onOpenLink, `${k}-th-${ci}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci}>{renderInline(r[ci] ?? "", onOpenLink, `${k}-td-${ri}-${ci}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // 5. Blockquote
    if (/^>\s?/.test(trimmed)) {
      const qLines: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
        qLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      const k = `b-${bIdx++}`;
      blocks.push(
        <blockquote key={k} class="md-quote">
          {qLines.map((ql, qi) => (
            <Fragment key={qi}>
              {qi > 0 && <br />}
              {renderInline(ql, onOpenLink, `${k}-q-${qi}`)}
            </Fragment>
          ))}
        </blockquote>,
      );
      continue;
    }

    // 6. Unordered list
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ""));
        i++;
      }
      const k = `b-${bIdx++}`;
      blocks.push(
        <ul key={k} class="md-ul">
          {items.map((it, li) => (
            <li key={li}>{renderInline(it, onOpenLink, `${k}-ul-${li}`)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    // 7. Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i++;
      }
      const k = `b-${bIdx++}`;
      blocks.push(
        <ol key={k} class="md-ol">
          {items.map((it, li) => (
            <li key={li}>{renderInline(it, onOpenLink, `${k}-ol-${li}`)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // 8. Paragraph (preserve soft line breaks cleanly)
    const pLines: string[] = [];
    while (i < lines.length && !isBlockStarter(lines[i], lines[i + 1])) {
      pLines.push(lines[i].trimEnd());
      i++;
    }
    if (pLines.length === 0) {
      pLines.push(raw.trimEnd());
      i++;
    }
    const k = `b-${bIdx++}`;
    blocks.push(
      <p key={k} class="md-p">
        {pLines.map((pl, pi) => (
          <Fragment key={pi}>
            {pi > 0 && <br />}
            {renderInline(pl, onOpenLink, `${k}-p-${pi}`)}
          </Fragment>
        ))}
      </p>,
    );
  }

  return <div class={`md-view ${className ?? ""}`}>{blocks}</div>;
}
