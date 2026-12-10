import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { PDFDocumentProxy, PageViewport } from "pdfjs-dist";
import { pdfjsLib } from "../lib/pdfLoader";
import type { ActiveSelection, HighlightRect, PaperAnnotation, ZoteroAnnotation } from "../lib/types";

export interface SelectedAnnotationEvent {
  id: string;
  source: "local" | "zotero";
  zoteroAnnotation?: ZoteroAnnotation;
  localAnnotation?: PaperAnnotation;
}

interface PdfViewportProps {
  pdfDoc: PDFDocumentProxy | null;
  zoom: number;
  cropMode: boolean;
  jumpRequest: { page: number; seq: number } | null;
  annotations: ZoteroAnnotation[];
  localAnnotations: PaperAnnotation[];
  zoteroThreadsByKey: Record<string, number>;
  focusedAnnotationId: string | null;
  attachmentLabel: string;
  attachmentKey: string | null;
  activeSelection: ActiveSelection | null;
  onCurrentPageChange: (page: number) => void;
  onSelectAnnotation: (payload: SelectedAnnotationEvent) => void;
  onTextSelected: (payload: {
    page: number;
    text: string;
    highlightRects: HighlightRect[];
    pdfRects: number[][];
    x: number;
    y: number;
  }) => void;
  onRegionCropped: (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
    pdfRects: number[][];
    x: number;
    y: number;
  }) => void;
}

interface PageCardProps {
  pdfDoc: PDFDocumentProxy;
  pageNumber: number;
  zoom: number;
  cropMode: boolean;
  pageAnnotations: ZoteroAnnotation[];
  pageLocalAnnotations: PaperAnnotation[];
  zoteroThreadsByKey: Record<string, number>;
  focusedAnnotationId: string | null;
  activeSelectionRects: HighlightRect[] | null;
  onViewportReady: (pageNumber: number, viewport: PageViewport) => void;
  onSelectAnnotation: (payload: SelectedAnnotationEvent) => void;
  onRegionCropped: (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
    pdfRects: number[][];
    x: number;
    y: number;
  }) => void;
}

const EMPTY_ANNOTATIONS: ZoteroAnnotation[] = [];
const EMPTY_LOCAL_ANNOTATIONS: PaperAnnotation[] = [];

function rectToPdfCoords(viewport: PageViewport, r: HighlightRect): number[] {
  const p1 = viewport.convertToPdfPoint(r.left, r.top);
  const p2 = viewport.convertToPdfPoint(r.left + r.width, r.top + r.height);
  return [
    Math.min(p1[0], p2[0]),
    Math.min(p1[1], p2[1]),
    Math.max(p1[0], p2[0]),
    Math.max(p1[1], p2[1]),
  ];
}

function mergeSelectionRects(raw: HighlightRect[], maxW: number, maxH: number): HighlightRect[] {
  const clamped = raw
    .map((r) => {
      const left = Math.max(0, Math.min(maxW, r.left));
      const top = Math.max(0, Math.min(maxH, r.top));
      const right = Math.max(left, Math.min(maxW, r.left + r.width));
      const bottom = Math.max(top, Math.min(maxH, r.top + r.height));
      return { left, top, width: right - left, height: bottom - top };
    })
    .filter((r) => r.width >= 1.5 && r.height >= 2);

  clamped.sort((a, b) => a.top - b.top || a.left - b.left);
  const merged: HighlightRect[] = [];
  for (const r of clamped) {
    const prev = merged[merged.length - 1];
    if (prev) {
      const overlapY = Math.min(prev.top + prev.height, r.top + r.height) - Math.max(prev.top, r.top);
      const minH = Math.min(prev.height, r.height);
      const sameLine = minH > 0 && overlapY / minH >= 0.55;
      const horizGap = r.left - (prev.left + prev.width);
      if (sameLine && horizGap <= 4) {
        const left = Math.min(prev.left, r.left);
        const top = Math.min(prev.top, r.top);
        const right = Math.max(prev.left + prev.width, r.left + r.width);
        const bottom = Math.max(prev.top + prev.height, r.top + r.height);
        prev.left = left;
        prev.top = top;
        prev.width = right - left;
        prev.height = bottom - top;
        continue;
      }
    }
    merged.push({ ...r });
  }
  return merged;
}

interface GroupedHighlight {
  id: string;
  source: "zotero" | "local";
  kind: "text" | "crop";
  color: string;
  title: string;
  threadCount: number;
  rects: HighlightRect[];
  zoteroAnn?: ZoteroAnnotation;
  localAnn?: PaperAnnotation;
}

function PdfPageCard({
  pdfDoc,
  pageNumber,
  zoom,
  cropMode,
  pageAnnotations,
  pageLocalAnnotations,
  zoteroThreadsByKey,
  focusedAnnotationId,
  activeSelectionRects,
  onViewportReady,
  onSelectAnnotation,
  onRegionCropped,
}: PageCardProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const textLayerRef = useRef<HTMLDivElement>(null);
  const viewportRef = useRef<PageViewport | null>(null);

  const [visible, setVisible] = useState(pageNumber <= 2);
  const [dims, setDims] = useState<{ width: number; height: number }>({ width: 620, height: 840 });
  const [renderSeq, setRenderSeq] = useState(0);
  const [annotGroups, setAnnotGroups] = useState<GroupedHighlight[]>([]);
  const [dragBox, setDragBox] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisible(true);
        }
      },
      { rootMargin: "500px 0px" },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  // Effect 1: Render PDF canvas & selectable text layer ONLY when doc/page/zoom/visibility changes.
  // Never re-runs on selection, scrolling, or drawer toggles, preserving native browser text selection.
  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    let renderTask: { cancel: () => void; promise: Promise<void> } | null = null;
    let textLayerTask: { cancel: () => void } | null = null;

    (async () => {
      const page = await pdfDoc.getPage(pageNumber);
      if (cancelled) return;
      const viewport = page.getViewport({ scale: zoom });
      viewportRef.current = viewport;
      onViewportReady(pageNumber, viewport);
      setDims({ width: viewport.width, height: viewport.height });

      const canvas = canvasRef.current;
      if (!canvas) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(viewport.width * dpr);
      canvas.height = Math.floor(viewport.height * dpr);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      renderTask = page.render({ canvasContext: ctx, viewport }) as unknown as {
        cancel: () => void;
        promise: Promise<void>;
      };
      try {
        await renderTask.promise;
      } catch {
        return;
      }
      if (cancelled) return;

      const textLayerDiv = textLayerRef.current;
      if (textLayerDiv) {
        textLayerDiv.innerHTML = "";
        textLayerDiv.style.setProperty("--scale-factor", String(zoom));
        const textContent = await page.getTextContent();
        if (cancelled) return;
        const tl = new pdfjsLib.TextLayer({
          textContentSource: textContent,
          container: textLayerDiv,
          viewport,
        });
        textLayerTask = tl;
        try {
          await tl.render();
        } catch {
          return;
        }
        if (cancelled) return;
      }
      if (!cancelled) {
        setRenderSeq((s) => s + 1);
      }
    })();

    return () => {
      cancelled = true;
      renderTask?.cancel();
      textLayerTask?.cancel();
    };
  }, [pdfDoc, pageNumber, zoom, visible]);

  // Effect 2: Compute grouped Zotero native & local sidecar highlight overlays with uniform opacity.
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || (pageAnnotations.length === 0 && pageLocalAnnotations.length === 0)) {
      setAnnotGroups([]);
      return;
    }

    const groups: GroupedHighlight[] = [];

    for (const ann of pageAnnotations) {
      const rawRects = ann.position?.rects;
      if (!rawRects || rawRects.length === 0) continue;
      const rects: HighlightRect[] = [];
      for (const r of rawRects) {
        const vr = viewport.convertToViewportRectangle(r);
        const left = Math.min(vr[0], vr[2]);
        const top = Math.min(vr[1], vr[3]);
        const width = Math.abs(vr[2] - vr[0]);
        const height = Math.abs(vr[3] - vr[1]);
        if (width > 1 && height > 1) {
          rects.push({ left, top, width, height });
        }
      }
      if (rects.length === 0) continue;
      const threadCount = zoteroThreadsByKey[ann.annotationKey.toUpperCase()] || 0;
      groups.push({
        id: `zotero:${ann.annotationKey.toUpperCase()}`,
        source: "zotero",
        kind: "text",
        color: ann.color || "#ffd400",
        title: [
          ann.comment ? `批注: ${ann.comment}` : "",
          ann.text ? `原文: ${ann.text}` : "",
          threadCount > 0 ? `已关联 ${threadCount} 段对话` : "点击可关联对话",
        ]
          .filter(Boolean)
          .join("\n"),
        threadCount,
        rects,
        zoteroAnn: ann,
      });
    }

    for (const ann of pageLocalAnnotations) {
      const rawRects = ann.rects || [];
      if (rawRects.length === 0) continue;
      const rects: HighlightRect[] = [];
      for (const r of rawRects) {
        if (!Array.isArray(r) || r.length !== 4) continue;
        const vr = viewport.convertToViewportRectangle(r);
        const left = Math.min(vr[0], vr[2]);
        const top = Math.min(vr[1], vr[3]);
        const width = Math.abs(vr[2] - vr[0]);
        const height = Math.abs(vr[3] - vr[1]);
        if (width > 1 && height > 1) {
          rects.push({ left, top, width, height });
        }
      }
      if (rects.length === 0) continue;
      groups.push({
        id: ann.id,
        source: "local",
        kind: ann.kind,
        color: ann.color || "#ffd400",
        title: [
          ann.comment ? `备注: ${ann.comment}` : "",
          ann.text ? `原文: ${ann.text}` : ann.kind === "crop" ? "框选区域" : "",
          ann.threads.length > 0 ? `已关联 ${ann.threads.length} 段对话` : "点击查看批注",
        ]
          .filter(Boolean)
          .join("\n"),
        threadCount: ann.threads.length,
        rects,
        localAnn: ann,
      });
    }

    setAnnotGroups(groups);
  }, [renderSeq, pageAnnotations, pageLocalAnnotations, zoteroThreadsByKey]);

  const handleMouseDown = (e: MouseEvent) => {
    if (!cropMode || !wrapRef.current) return;
    const rect = wrapRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    setDragBox({ x0: x, y0: y, x1: x, y1: y });
  };

  const handleMouseMove = (e: MouseEvent) => {
    if (!cropMode || !dragBox || !wrapRef.current) return;
    const rect = wrapRef.current.getBoundingClientRect();
    setDragBox({
      ...dragBox,
      x1: Math.max(0, Math.min(rect.width, e.clientX - rect.left)),
      y1: Math.max(0, Math.min(rect.height, e.clientY - rect.top)),
    });
  };

  const handleMouseUp = (e: MouseEvent) => {
    if (!cropMode || !dragBox || !canvasRef.current || !wrapRef.current) return;
    const left = Math.min(dragBox.x0, dragBox.x1);
    const top = Math.min(dragBox.y0, dragBox.y1);
    const width = Math.abs(dragBox.x1 - dragBox.x0);
    const height = Math.abs(dragBox.y1 - dragBox.y0);
    setDragBox(null);

    if (width < 12 || height < 12) return;

    const srcCanvas = canvasRef.current;
    const scaleX = srcCanvas.width / dims.width;
    const scaleY = srcCanvas.height / dims.height;

    const out = document.createElement("canvas");
    out.width = Math.max(1, Math.round(width * scaleX));
    out.height = Math.max(1, Math.round(height * scaleY));
    const outCtx = out.getContext("2d");
    if (!outCtx) return;
    outCtx.drawImage(
      srcCanvas,
      Math.round(left * scaleX),
      Math.round(top * scaleY),
      out.width,
      out.height,
      0,
      0,
      out.width,
      out.height,
    );
    const vp = viewportRef.current;
    const hr: HighlightRect = { left, top, width, height };
    const pdfRects = vp ? [rectToPdfCoords(vp, hr)] : [];

    onRegionCropped({
      page: pageNumber,
      pngDataUrl: out.toDataURL("image/png"),
      highlightRects: [hr],
      pdfRects,
      x: e.clientX,
      y: e.clientY + 10,
    });
  };

  const normBox = dragBox
    ? {
        left: Math.min(dragBox.x0, dragBox.x1),
        top: Math.min(dragBox.y0, dragBox.y1),
        width: Math.abs(dragBox.x1 - dragBox.x0),
        height: Math.abs(dragBox.y1 - dragBox.y0),
      }
    : null;

  return (
    <div
      ref={wrapRef}
      data-page={pageNumber}
      class={`pdf-page-wrap ${cropMode ? "crop-mode" : ""}`}
      style={{ width: `${dims.width}px`, height: `${dims.height}px` }}
      onMouseDown={handleMouseDown}
      onMouseMove={handleMouseMove}
      onMouseUp={handleMouseUp}
    >
      <canvas ref={canvasRef} class="pdf-page-canvas" />
      <div
        ref={textLayerRef}
        class="pdf-text-layer"
        style={{ pointerEvents: cropMode ? "none" : "auto" }}
      />
      <div class="pdf-annot-layer">
        {annotGroups.map((group) => {
          const isFocused = focusedAnnotationId === group.id;
          const first = group.rects[0];
          const handleClick = (e: MouseEvent) => {
            e.stopPropagation();
            onSelectAnnotation({
              id: group.id,
              source: group.source,
              zoteroAnnotation: group.zoteroAnn,
              localAnnotation: group.localAnn,
            });
          };

          return (
            <div key={group.id} class="annot-group-wrapper">
              <div
                class={
                  group.kind === "crop"
                    ? "annot-crop-group"
                    : `annot-highlight-group ${isFocused ? "focused-annot-group" : ""}`
                }
              >
                {group.rects.map((r, idx) => (
                  <div
                    key={`${group.id}-${idx}`}
                    class={
                      group.kind === "crop"
                        ? `local-crop-box ${isFocused ? "focused-annot-pulse" : ""}`
                        : "annot-highlight-rect"
                    }
                    style={
                      group.kind === "crop"
                        ? {
                            left: `${r.left}px`,
                            top: `${r.top}px`,
                            width: `${r.width}px`,
                            height: `${r.height}px`,
                            borderColor: group.color,
                            backgroundColor: `${group.color}1a`,
                          }
                        : {
                            left: `${r.left}px`,
                            top: `${r.top}px`,
                            width: `${r.width}px`,
                            height: `${r.height}px`,
                            backgroundColor: group.color,
                          }
                    }
                    title={group.title}
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={handleClick}
                  />
                ))}
              </div>
              {group.threadCount > 0 && first && (
                <button
                  type="button"
                  class="annot-thread-badge"
                  style={{
                    left: `${Math.max(4, first.left + first.width - 14)}px`,
                    top: `${Math.max(2, first.top - 15)}px`,
                  }}
                  title={`${group.threadCount} 段关联对话（点击查看）`}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={handleClick}
                >
                  💬 {group.threadCount}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {activeSelectionRects && activeSelectionRects.length > 0 && (
        <div class="pdf-selection-layer">
          {activeSelectionRects.map((r, i) => (
            <div
              key={i}
              class="active-selection-rect"
              style={{
                left: `${r.left}px`,
                top: `${r.top}px`,
                width: `${r.width}px`,
                height: `${r.height}px`,
              }}
            />
          ))}
        </div>
      )}
      {normBox && (
        <div
          class="crop-rect-box"
          style={{
            left: `${normBox.left}px`,
            top: `${normBox.top}px`,
            width: `${normBox.width}px`,
            height: `${normBox.height}px`,
          }}
        />
      )}
    </div>
  );
}

export function PdfViewport({
  pdfDoc,
  zoom,
  cropMode,
  jumpRequest,
  annotations,
  localAnnotations,
  zoteroThreadsByKey,
  focusedAnnotationId,
  attachmentKey,
  activeSelection,
  onCurrentPageChange,
  onSelectAnnotation,
  onTextSelected,
  onRegionCropped,
}: PdfViewportProps) {
  const stageRef = useRef<HTMLDivElement>(null);
  const viewportsRef = useRef<Map<number, PageViewport>>(new Map());

  const handleViewportReady = (pno: number, vp: PageViewport) => {
    viewportsRef.current.set(pno, vp);
  };

  // Memoize per-page annotations so PdfPageCard receives stable array references across re-renders
  const annotationsByPage = useMemo(() => {
    const map = new Map<number, ZoteroAnnotation[]>();
    for (const a of annotations) {
      if (attachmentKey && a.attachmentKey.toUpperCase() !== attachmentKey.toUpperCase()) {
        continue;
      }
      const pIdx = a.position?.pageIndex;
      if (typeof pIdx === "number") {
        const pno = pIdx + 1;
        const list = map.get(pno);
        if (list) list.push(a);
        else map.set(pno, [a]);
      }
    }
    return map;
  }, [annotations, attachmentKey]);

  const localAnnotationsByPage = useMemo(() => {
    const map = new Map<number, PaperAnnotation[]>();
    for (const a of localAnnotations) {
      if (a.source !== "local") continue;
      if (attachmentKey && a.attachmentKey && a.attachmentKey.toUpperCase() !== attachmentKey.toUpperCase()) {
        continue;
      }
      const list = map.get(a.page);
      if (list) list.push(a);
      else map.set(a.page, [a]);
    }
    return map;
  }, [localAnnotations, attachmentKey]);

  useEffect(() => {
    if (!jumpRequest || !stageRef.current) return;
    const target = stageRef.current.querySelector(`[data-page="${jumpRequest.page}"]`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [jumpRequest]);

  const handleScroll = () => {
    const stage = stageRef.current;
    if (!stage) return;
    const midY = stage.getBoundingClientRect().top + stage.clientHeight * 0.3;
    const pages = stage.querySelectorAll<HTMLElement>("[data-page]");
    for (const el of pages) {
      const r = el.getBoundingClientRect();
      if (r.top <= midY && r.bottom >= midY) {
        const pno = parseInt(el.dataset.page || "1", 10);
        if (!Number.isNaN(pno)) onCurrentPageChange(pno);
        break;
      }
    }
  };

  const handleMouseUp = (e: MouseEvent) => {
    if (cropMode) return;
    const sel = window.getSelection();
    const text = sel?.toString().trim() ?? "";
    if (!text || text.length < 2 || !sel || sel.rangeCount === 0) return;

    let node: Node | null = sel.anchorNode ?? null;
    let pageEl: HTMLElement | null = null;
    while (node) {
      if (node instanceof HTMLElement && node.dataset.page) {
        pageEl = node;
        break;
      }
      node = node.parentNode;
    }
    const pageNum = pageEl ? parseInt(pageEl.dataset.page || "1", 10) || 1 : 1;

    // Capture exact visual highlight rects relative to the page wrapper, merged per line
    const rawRects: HighlightRect[] = [];
    let highlightRects: HighlightRect[] = [];
    if (pageEl) {
      const pageBox = pageEl.getBoundingClientRect();
      const range = sel.getRangeAt(0);
      const clientRects = range.getClientRects();
      for (let i = 0; i < clientRects.length; i++) {
        const r = clientRects[i];
        if (r.width < 1 || r.height < 1) continue;
        rawRects.push({
          left: r.left - pageBox.left,
          top: r.top - pageBox.top,
          width: r.width,
          height: r.height,
        });
      }
      highlightRects = mergeSelectionRects(rawRects, pageBox.width, pageBox.height);
    }

    const vp = viewportsRef.current.get(pageNum);
    const pdfRects = vp ? highlightRects.map((hr) => rectToPdfCoords(vp, hr)) : [];

    onTextSelected({ page: pageNum, text, highlightRects, pdfRects, x: e.clientX, y: e.clientY + 12 });
  };

  if (!pdfDoc) {
    return null;
  }

  const pageNums = Array.from({ length: pdfDoc.numPages }, (_, i) => i + 1);

  return (
    <div ref={stageRef} class="pdf-stage" onScroll={handleScroll} onMouseUp={handleMouseUp}>
      {pageNums.map((pno) => (
        <PdfPageCard
          key={`${attachmentKey ?? "pdf"}-${pno}`}
          pdfDoc={pdfDoc}
          pageNumber={pno}
          zoom={zoom}
          cropMode={cropMode}
          pageAnnotations={annotationsByPage.get(pno) ?? EMPTY_ANNOTATIONS}
          pageLocalAnnotations={localAnnotationsByPage.get(pno) ?? EMPTY_LOCAL_ANNOTATIONS}
          zoteroThreadsByKey={zoteroThreadsByKey}
          focusedAnnotationId={focusedAnnotationId}
          activeSelectionRects={
            activeSelection && activeSelection.page === pno ? activeSelection.highlightRects ?? null : null
          }
          onViewportReady={handleViewportReady}
          onSelectAnnotation={onSelectAnnotation}
          onRegionCropped={onRegionCropped}
        />
      ))}
    </div>
  );
}
