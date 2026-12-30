"""Page-aware PDF text extraction with bounded resources.

pdfplumber (MIT) is used instead of PyMuPDF because PyMuPDF is AGPL-licensed.
Extraction is bounded by page count and characters per page so one file cannot
consume unbounded memory or CPU.
"""

import io
from dataclasses import dataclass

import pdfplumber

PDF_MAGIC = b"%PDF-"


class ExtractionError(RuntimeError):
    pass


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str


def is_pdf(data: bytes) -> bool:
    return data.startswith(PDF_MAGIC)


def extract_pdf_pages(
    data: bytes,
    max_pages: int,
    max_chars_per_page: int,
) -> list[PageText]:
    if not is_pdf(data):
        raise ExtractionError("File does not start with a PDF header")
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total = len(pdf.pages)
            if total > max_pages:
                raise ExtractionError(f"PDF has {total} pages, above the {max_pages} page limit")
            pages: list[PageText] = []
            for index, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                pages.append(PageText(index, text[:max_chars_per_page]))
            return pages
    except ExtractionError:
        raise
    except Exception as exc:  # parsing libraries raise many concrete error types
        raise ExtractionError("PDF text extraction failed") from exc
