"""HTML text cleanup and multi-backend PDF full-text extraction."""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "blockquote"):
            self._parts.append("\n")
        if tag == "li":
            self._parts.append("- ")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        raw = html.unescape("".join(self._parts))
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        cleaned: list[str] = []
        blank_count = 0
        for line in lines:
            if not line:
                blank_count += 1
                if blank_count <= 1 and cleaned:
                    cleaned.append("")
            else:
                blank_count = 0
                cleaned.append(line)
        return "\n".join(cleaned).strip()


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(value)
        parser.close()
        return parser.get_text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", value).strip()


def extract_pdf_pages(pdf_path: Path) -> tuple[list[str], str]:
    """Extract per-page text from a PDF using PyMuPDF (fitz), pypdf, or pdftotext."""
    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = [doc[p].get_text("text") for p in range(len(doc))]
        doc.close()
        return pages, "pymupdf"
    except Exception:
        pass

    # 2. Try pypdf
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return pages, "pypdf"
    except Exception:
        pass

    # 3. Try poppler pdftotext (copy to ASCII temp path if filename has non-ASCII chars on Windows)
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        tmp_pdf: Path | None = None
        try:
            target_pdf = pdf_path
            if sys.platform == "win32" and not str(pdf_path).isascii():
                fd, tmp_name = tempfile.mkstemp(suffix=".pdf", prefix="zotero_pdf_")
                os.close(fd)
                tmp_pdf = Path(tmp_name)
                shutil.copy2(pdf_path, tmp_pdf)
                target_pdf = tmp_pdf
            proc = subprocess.run(
                [pdftotext_bin, "-enc", "UTF-8", str(target_pdf), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                pages = proc.stdout.split("\f")
                if pages and not pages[-1].strip():
                    pages.pop()
                return pages, "pdftotext"
        except Exception:
            pass
        finally:
            if tmp_pdf and tmp_pdf.exists():
                try:
                    tmp_pdf.unlink()
                except OSError:
                    pass

    raise RuntimeError("No PDF parser succeeded (tried pymupdf, pypdf, pdftotext).")
