from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class ScannedPdfError(Exception):
    pass


@dataclass(slots=True)
class ParsedPdfResult:
    markdown: str
    page_count: int
    char_count: int
    truncated_for_llm: bool


def parse_pdf_to_markdown(
    pdf_path: Path,
    min_chars: int = 200,
    max_chars: int = 120000,
) -> ParsedPdfResult:
    import fitz
    import pymupdf4llm

    if not pdf_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file PDF tại {pdf_path}")

    doc = fitz.open(str(pdf_path))
    try:
        page_count = len(doc)
        plain_chars = sum(len(page.get_text("text").strip()) for page in doc)
    finally:
        doc.close()

    if plain_chars < min_chars:
        raise ScannedPdfError(
            "PDF dạng ảnh quét hoặc không đủ lớp văn bản: Cần OCR (hỗ trợ ở Phase 2)."
        )

    md_raw = pymupdf4llm.to_markdown(str(pdf_path))
    md_text = str(md_raw).strip()
    if len(md_text) < min_chars:
        raise ScannedPdfError(
            "Nội dung Markdown trích xuất quá ngắn: Cần OCR (hỗ trợ ở Phase 2)."
        )

    truncated = False
    if len(md_text) > max_chars:
        md_text = md_text[:max_chars]
        truncated = True

    return ParsedPdfResult(
        markdown=md_text,
        page_count=page_count,
        char_count=len(md_text),
        truncated_for_llm=truncated,
    )
