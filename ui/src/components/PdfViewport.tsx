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
  const [highlightBoxes, setHighlightBoxes] = useState<
    Array<{
      key: string;
      ann: ZoteroAnnotation;
      left: number;
      top: number;
      width: number;
      height: number;
      color: string;
      title: string;
      isFirst: boolean;
      threadCount: number;
    }>
  >([]);
  const [localBoxes, setLocalBoxes] = useState<
    Array<{
      key: string;
      ann: PaperAnnotation;
      left: number;
      top: number;
      width: number;
      height: number;
      color: string;
      title: string;
      isFirst: boolean;
      threadCount: number;
    }>
  >([]);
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
        const textContent = await page.getTextContent();
        if (cancelled) return;
        for (const rawItem of textContent.items) {
          const item = rawItem as { str?: string; transform?: number[] };
          if (!item.str || !item.transform) continue;
          const tx = pdfjsLib.Util.transform(viewport.transform, item.transform);
          const fontHeight = Math.hypot(tx[2], tx[3]) || 12;
          const span = document.createElement("span");
          span.textContent = item.str;
          span.style.left = `${tx[4]}px`;
          span.style.top = `${tx[5] - fontHeight}px`;
          span.style.fontSize = `${fontHeight}px`;
          textLayerDiv.appendChild(span);
        }
      }
      if (!cancelled) {
        setRenderSeq((s) => s + 1);
      }
    })();

    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pdfDoc, pageNumber, zoom, visible]);

  // Effect 2: Compute Zotero native & local sidecar highlight overlay boxes independently.
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || pageAnnotations.length === 0) {
      setHighlightBoxes([]);
    } else {
      const boxes: typeof highlightBoxes = [];
      for (const ann of pageAnnotations) {
        const rects = ann.position?.rects;
        if (!rects) continue;
        const threadCount = zoteroThreadsByKey[ann.annotationKey.toUpperCase()] || 0;
        let firstPlaced = false;
        rects.forEach((r, idx) => {
          const vr = viewport.convertToViewportRectangle(r);
          const left = Math.min(vr[0], vr[2]);
          const top = Math.min(vr[1], vr[3]);
          const width = Math.abs(vr[2] - vr[0]);
          const height = Math.abs(vr[3] - vr[1]);
          if (width > 1 && height > 1) {
            boxes.push({
              key: `${ann.annotationKey}-${idx}`,
              ann,
              left,
              top,
              width,
              height,
              color: ann.color || "#ffd400",
              title: [
                ann.comment ? `批注: ${ann.comment}` : "",
                ann.text ? `原文: ${ann.text}` : "",
                threadCount > 0 ? `已关联 ${threadCount} 段对话` : "点击可关联对话",
              ]
                .filter(Boolean)
                .join("\n"),
              isFirst: !firstPlaced,
              threadCount,
            });
            firstPlaced = true;
          }
        });
      }
      setHighlightBoxes(boxes);
    }

    if (!viewport || pageLocalAnnotations.length === 0) {
      setLocalBoxes([]);
    } else {
      const lBoxes: typeof localBoxes = [];
      for (const ann of pageLocalAnnotations) {
        const rects = ann.rects || [];
        let firstPlaced = false;
        rects.forEach((r, idx) => {
          if (!Array.isArray(r) || r.length !== 4) return;
          const vr = viewport.convertToViewportRectangle(r);
          const left = Math.min(vr[0], vr[2]);
          const top = Math.min(vr[1], vr[3]);
          const width = Math.abs(vr[2] - vr[0]);
          const height = Math.abs(vr[3] - vr[1]);
          if (width > 1 && height > 1) {
            lBoxes.push({
              key: `${ann.id}-${idx}`,
              ann,
              left,
              top,
              width,
              height,
              color: ann.color || "#ffd400",
              title: [
                ann.comment ? `备注: ${ann.comment}` : "",
                ann.text ? `原文: ${ann.text}` : ann.kind === "crop" ? "框选区域" : "",
                ann.threads.length > 0 ? `已关联 ${ann.threads.length} 段对话` : "点击查看批注",
              ]
                .filter(Boolean)
                .join("\n"),
              isFirst: !firstPlaced,
              threadCount: ann.threads.length,
            });
            firstPlaced = true;
          }
        });
      }
      setLocalBoxes(lBoxes);
    }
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
        {highlightBoxes.map((box) => {
          const zId = `zotero:${box.ann.annotationKey.toUpperCase()}`;
          const isFocused = focusedAnnotationId === zId;
          return (
            <div
              key={box.key}
              class={`zotero-highlight-rect ${isFocused ? "focused-annot-pulse" : ""}`}
              style={{
                left: `${box.left}px`,
                top: `${box.top}px`,
                width: `${box.width}px`,
                height: `${box.height}px`,
                backgroundColor: box.color,
              }}
              title={box.title}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => {
                e.stopPropagation();
                onSelectAnnotation({
                  id: zId,
                  source: "zotero",
                  zoteroAnnotation: box.ann,
                });
              }}
            >
              {box.isFirst && box.threadCount > 0 && (
                <span class="annot-thread-badge" title={`${box.threadCount} 段关联对话`}>
                  💬 {box.threadCount}
                </span>
              )}
            </div>
          );
        })}

        {localBoxes.map((box) => {
          const isFocused = focusedAnnotationId === box.ann.id;
          const isCrop = box.ann.kind === "crop";
          return (
            <div
              key={box.key}
              class={`${isCrop ? "local-crop-box" : "local-highlight-rect"} ${isFocused ? "focused-annot-pulse" : ""}`}
              style={
                isCrop
                  ? {
                      left: `${box.left}px`,
                      top: `${box.top}px`,
                      width: `${box.width}px`,
                      height: `${box.height}px`,
                      borderColor: box.color,
                      backgroundColor: `${box.color}1a`,
                    }
                  : {
                      left: `${box.left}px`,
                      top: `${box.top}px`,
                      width: `${box.width}px`,
                      height: `${box.height}px`,
                      backgroundColor: box.color,
                    }
              }
              title={box.title}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => {
                e.stopPropagation();
                onSelectAnnotation({
                  id: box.ann.id,
                  source: "local",
                  localAnnotation: box.ann,
                });
              }}
            >
              {box.isFirst && box.threadCount > 0 && (
                <span class="annot-thread-badge" title={`${box.threadCount} 段关联对话`}>
                  💬 {box.threadCount}
                </span>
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

    // Capture exact visual highlight rects relative to the page wrapper so the highlight stays visible
    const highlightRects: HighlightRect[] = [];
    if (pageEl) {
      const pageBox = pageEl.getBoundingClientRect();
      const range = sel.getRangeAt(0);
      const clientRects = range.getClientRects();
      for (let i = 0; i < clientRects.length; i++) {
        const r = clientRects[i];
        if (r.width < 1 || r.height < 1) continue;
        highlightRects.push({
          left: r.left - pageBox.left,
          top: r.top - pageBox.top,
          width: r.width,
          height: r.height,
        });
      }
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
