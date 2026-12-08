import type { App } from "@modelcontextprotocol/ext-apps";
import * as pdfjsLib from "pdfjs-dist/legacy/build/pdf.mjs";
import * as pdfjsWorker from "pdfjs-dist/legacy/build/pdf.worker.mjs";

// Run pdf.js in-process inside the singlefile iframe to avoid CSP worker-src blocks.
(globalThis as unknown as { pdfjsWorker?: unknown }).pdfjsWorker = pdfjsWorker;

export { pdfjsLib };

const pdfByteCache = new Map<string, Uint8Array>();

function parseToolJson<T>(res: unknown): T {
  const result = res as { isError?: boolean; content?: Array<{ type: string; text?: string }> };
  const text = result?.content?.find((c) => c.type === "text")?.text ?? "";
  if (result?.isError) {
    throw new Error(text || "Tool call failed");
  }
  return JSON.parse(text) as T;
}

export async function callJsonTool<T>(
  app: App,
  name: string,
  args: Record<string, unknown>,
): Promise<T> {
  const res = await app.callServerTool({ name, arguments: args });
  return parseToolJson<T>(res);
}

function base64ToUint8Array(b64: string): Uint8Array {
  const bin = atob(b64);
  const len = bin.length;
  const out = new Uint8Array(len);
  for (let i = 0; i < len; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

export async function loadPdfBytes(
  app: App,
  itemKey: string,
  attachmentKey: string | null,
  libraryId: number | undefined,
  onProgress?: (loaded: number, total: number) => void,
): Promise<Uint8Array> {
  const cacheKey = `${itemKey}::${attachmentKey ?? "default"}`;
  const cached = pdfByteCache.get(cacheKey);
  if (cached) {
    onProgress?.(cached.byteLength, cached.byteLength);
    return cached;
  }

  const chunkSize = 524_288; // 512 KiB per app-only RPC call
  const parts: Uint8Array[] = [];
  let offset = 0;
  let totalBytes = 0;

  while (true) {
    const chunk = await callJsonTool<{
      totalBytes: number;
      bytesRead: number;
      hasMore: boolean;
      base64: string;
    }>(app, "zotero_app_get_pdf_chunk", {
      item_key: itemKey,
      ...(attachmentKey ? { attachment_key: attachmentKey } : {}),
      ...(libraryId !== undefined ? { library_id: libraryId } : {}),
      offset,
      length: chunkSize,
    });

    totalBytes = chunk.totalBytes;
    const bytes = base64ToUint8Array(chunk.base64);
    parts.push(bytes);
    offset += chunk.bytesRead;
    onProgress?.(offset, totalBytes);

    if (!chunk.hasMore || chunk.bytesRead === 0) {
      break;
    }
  }

  const full = new Uint8Array(offset);
  let cursor = 0;
  for (const part of parts) {
    full.set(part, cursor);
    cursor += part.byteLength;
  }

  // Keep memory bounded to last 5 PDFs
  if (pdfByteCache.size >= 5) {
    const oldest = pdfByteCache.keys().next().value;
    if (oldest) pdfByteCache.delete(oldest);
  }
  pdfByteCache.set(cacheKey, full);
  return full;
}
