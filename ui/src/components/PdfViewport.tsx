import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { PDFDocumentProxy, PageViewport } from "pdfjs-dist";
import { pdfjsLib } from "../lib/pdfLoader";
import type { ActiveSelection, HighlightRect, ZoteroAnnotation } from "../lib/types";

interface PdfViewportProps {
  pdfDoc: PDFDocumentProxy | null;
  zoom: number;
  cropMode: boolean;
  jumpRequest: { page: number; seq: number } | null;
  annotations: ZoteroAnnotation[];
  attachmentLabel: string;
  attachmentKey: string | null;
  activeSelection: ActiveSelection | null;
  onCurrentPageChange: (page: number) => void;
  onTextSelected: (payload: {
    page: number;
    text: string;
    highlightRects: HighlightRect[];
    x: number;
    y: number;
  }) => void;
  onRegionCropped: (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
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
  activeSelectionRects: HighlightRect[] | null;
  onRegionCropped: (payload: {
    page: number;
    pngDataUrl: string;
    highlightRects: HighlightRect[];
    x: number;
    y: number;
  }) => void;
}

const EMPTY_ANNOTATIONS: ZoteroAnnotation[] = [];

function PdfPageCard({
  pdfDoc,
  pageNumber,
  zoom,
  cropMode,
  pageAnnotations,
  activeSelectionRects,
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
    Array<{ key: string; left: number; top: number; width: number; height: number; color: string; title: string }>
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

  // Effect 2: Compute Zotero native highlight overlay boxes independently without clearing the text layer.
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || pageAnnotations.length === 0) {
      setHighlightBoxes([]);
      return;
    }
    const boxes: Array<{
      key: string;
      left: number;
      top: number;
      width: number;
      height: number;
      color: string;
      title: string;
    }> = [];
    for (const ann of pageAnnotations) {
      const rects = ann.position?.rects;
      if (!rects) continue;
      rects.forEach((r, idx) => {
        const vr = viewport.convertToViewportRectangle(r);
        const left = Math.min(vr[0], vr[2]);
        const top = Math.min(vr[1], vr[3]);
        const width = Math.abs(vr[2] - vr[0]);
        const height = Math.abs(vr[3] - vr[1]);
        if (width > 1 && height > 1) {
          boxes.push({
            key: `${ann.annotationKey}-${idx}`,
            left,
            top,
            width,
            height,
            color: ann.color || "#ffd400",
            title: [ann.comment ? `批注: ${ann.comment}` : "", ann.text ? `原文: ${ann.text}` : ""]
              .filter(Boolean)
              .join("\n"),
          });
        }
      });
    }
    setHighlightBoxes(boxes);
  }, [renderSeq, pageAnnotations]);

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
    onRegionCropped({
      page: pageNumber,
      pngDataUrl: out.toDataURL("image/png"),
      highlightRects: [{ left, top, width, height }],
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
        {highlightBoxes.map((box) => (
          <div
            key={box.key}
            class="zotero-highlight-rect"
            style={{
              left: `${box.left}px`,
              top: `${box.top}px`,
              width: `${box.width}px`,
              height: `${box.height}px`,
              backgroundColor: box.color,
            }}
            title={box.title}
          />
        ))}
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
  attachmentKey,
  activeSelection,
  onCurrentPageChange,
  onTextSelected,
  onRegionCropped,
}: PdfViewportProps) {
  const stageRef = useRef<HTMLDivElement>(null);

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

    onTextSelected({ page: pageNum, text, highlightRects, x: e.clientX, y: e.clientY + 12 });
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
          activeSelectionRects={
            activeSelection && activeSelection.page === pno ? activeSelection.highlightRects ?? null : null
          }
          onRegionCropped={onRegionCropped}
        />
      ))}
    </div>
  );
}
