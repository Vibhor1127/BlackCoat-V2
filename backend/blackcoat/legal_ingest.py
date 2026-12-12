"""Deterministic extraction of statutory sections from an official PDF.

The parser keeps the page number, section anchor and exact text. It does not
interpret the law. A professional review state stays separate from the source
hash check.
"""

import hashlib
import io
import re
from dataclasses import dataclass

import pdfplumber

from .extract import is_pdf

SECTION_HEADING = re.compile(r"^\s*(?:\d+\[)?(\d{1,3}[A-Z]?)\.\s+(.{3,240})$")
MAX_SECTION = 174
MAX_PASSAGE_CHARS = 1600


class LegalIngestError(RuntimeError):
    pass


@dataclass(frozen=True)
class SectionPassage:
    page_number: int
    paragraph_number: int
    anchor: str
    citation: str
    text: str

    @property
    def text_sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


def extract_statutory_passages(
    data: bytes,
    *,
    act_label: str,
    max_pages: int = 500,
) -> list[SectionPassage]:
    if not is_pdf(data):
        raise LegalIngestError("Source is not a PDF")
    passages: list[SectionPassage] = []
    state = {"section": None, "started": False}
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > max_pages:
                raise LegalIngestError("Source exceeds the page limit")
            for page in pdf.pages:
                text = page.extract_text() or ""
                _consume_page(text, page.page_number, state, act_label, passages)
    except LegalIngestError:
        raise
    except Exception as exc:
        raise LegalIngestError("Statutory text extraction failed") from exc
    if not passages:
        raise LegalIngestError("No statutory sections were recognised")
    return passages


def _consume_page(
    text: str,
    page_number: int,
    state: dict[str, object],
    act_label: str,
    passages: list[SectionPassage],
) -> None:
    paragraph_number = 0
    buffer: list[str] = []
    current_section = state["section"]
    started = bool(state["started"])

    def flush(section: str | None) -> None:
        nonlocal paragraph_number
        body = "\n".join(buffer).strip()
        buffer.clear()
        if not section or not body:
            return
        for chunk in _chunks(body):
            paragraph_number += 1
            passages.append(
                SectionPassage(
                    page_number=page_number,
                    paragraph_number=paragraph_number,
                    anchor=f"section:{section}",
                    citation=f"{act_label}, s. {section}",
                    text=chunk,
                )
            )

    for line in text.splitlines():
        if "BE it enacted by Parliament" in line:
            started = True
            continue
        heading = SECTION_HEADING.match(line)
        if heading and started:
            number = heading.group(1)
            expected = (
                int(str(current_section).rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")) + 1
                if current_section
                else 1
            )
            if number.isdigit() and int(number) == expected and int(number) <= MAX_SECTION:
                flush(str(current_section) if current_section else None)
                current_section = number.upper()
                buffer.append(heading.group(2).strip())
                continue
        if current_section is None:
            # Skip front matter, the table of contents and amendment lists.
            continue
        if line.strip().isdigit():
            continue
        buffer.append(line)
        if line.rstrip().endswith((".", ";", ":")) and len("\n".join(buffer)) > 500:
            flush(str(current_section))
    flush(str(current_section) if current_section else None)
    state["section"] = current_section
    state["started"] = started


def _chunks(text: str) -> list[str]:
    if len(text) <= MAX_PASSAGE_CHARS:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= MAX_PASSAGE_CHARS:
            chunks.append(remaining.strip())
            break
        cut = remaining.rfind("\n", 0, MAX_PASSAGE_CHARS)
        if cut < 400:
            cut = remaining.rfind(". ", 0, MAX_PASSAGE_CHARS)
        if cut < 400:
            cut = MAX_PASSAGE_CHARS
        chunks.append(remaining[: cut + 1].strip())
        remaining = remaining[cut + 1 :].lstrip()
    return [chunk for chunk in chunks if chunk]
