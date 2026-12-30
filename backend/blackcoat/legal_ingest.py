"""Deterministic extraction of statutory sections, schedules and legal units.

The parser keeps page numbers, section or schedule anchors and exact text. It
does not interpret the law. Professional review stays separate from the source
hash check.
"""

import hashlib
import io
import re
from dataclasses import dataclass, field

import pdfplumber

from .extract import is_pdf

SECTION_HEADING = re.compile(r"^\s*(?:\d+\[)?(\d{1,3}[A-Z]?)\.\s+(.{3,240})$")
SCHEDULE_HEADING = re.compile(r"^\s*(?:THE\s+)?SCHEDULE\s+([IVX]+)\s*$", re.IGNORECASE)
SUBSECTION = re.compile(r"^\s*\((\d{1,3}[A-Z]?|[a-z])\)")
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
    kind: str = "section"
    section_number: str | None = None
    subsection_label: str | None = None
    schedule_label: str | None = None
    extraction_state: str = "machine_extracted"

    @property
    def text_sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


@dataclass(frozen=True)
class StructureReport:
    passage_count: int
    sections: list[str]
    missing_sections: list[str]
    schedules: list[str]
    subsections: int
    provisos: int
    explanations: int
    first_page: int
    last_page: int
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing_sections


PAGE_FOOTER = re.compile(r"^\s*Page \d+( of \d+)?\s*$", re.IGNORECASE)


def extract_statutory_passages(
    data: bytes,
    *,
    act_label: str,
    max_pages: int = 500,
    expected_sections: int | None = None,
    required_schedules: tuple[str, ...] = (),
) -> list[SectionPassage]:
    if not is_pdf(data):
        raise LegalIngestError("Source is not a PDF")
    passages: list[SectionPassage] = []
    state: dict[str, object] = {
        "section": None,
        "schedule": None,
        "started": False,
    }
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

    report = validate_statutory_structure(
        passages,
        expected_sections=expected_sections,
        required_schedules=required_schedules,
    )
    if not report.ok:
        raise LegalIngestError(
            "Incomplete statutory structure; missing sections: "
            + ", ".join(report.missing_sections)
        )
    return passages


def extract_rule_passages(
    data: bytes,
    *,
    rules_label: str,
    expected_rules: int,
    explicit_rules: tuple[int, ...] = (),
    omitted_rules: tuple[int, ...] = (),
    skip_pages: tuple[tuple[int, int], ...] = (),
    max_pages: int = 500,
) -> list[SectionPassage]:
    """Extract numbered rules from a subordinate-legislation PDF.

    Rule number order is monotonic, but several layout hazards exist in the
    consolidated text: amendment annexures restart their own numbering, some
    headings have no space after the dot, and some titles wrap before the
    ``.-`` separator. Annexure blocks are skipped until a heading with a ``.-``
    separator resumes the sequence. ``explicit_rules`` lists headings whose
    separator sits outside the look-ahead window; the manifest records them so
    the choice is reviewable, not guessed.

    The rule number is stored in ``section_number`` so the same structure check
    applies. The anchor is ``rule:<n>``, which keeps a rule distinct from a
    section with the same number in the parent Act.
    """
    from .rules_parser import parse_rule_pages

    if not is_pdf(data):
        raise LegalIngestError("Source is not a PDF")
    pages: list[tuple[int, list[str]]] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > max_pages:
                raise LegalIngestError("Source exceeds the page limit")
            for page in pdf.pages:
                if any(start <= page.page_number <= end for start, end in skip_pages):
                    # Annexure pages carry restarted lists. The manifest records
                    # the exact page range so the skip is reviewable.
                    continue
                pages.append((page.page_number, (page.extract_text() or "").splitlines()))
    except LegalIngestError:
        raise
    except Exception as exc:
        raise LegalIngestError("Rule text extraction failed") from exc
    return parse_rule_pages(
        pages,
        rules_label=rules_label,
        expected_rules=expected_rules,
        explicit_rules=explicit_rules,
        omitted_rules=omitted_rules,
    ).passages


def _section_passage(
    *,
    page_number: int,
    paragraph_number: int,
    section: str | None,
    schedule: str | None,
    act_label: str,
    body: str,
    unit: str = "section",
) -> SectionPassage:
    if schedule is not None:
        return SectionPassage(
            page_number=page_number,
            paragraph_number=paragraph_number,
            anchor=f"schedule:{schedule}",
            citation=f"{act_label}, Schedule {schedule}",
            text=body,
            kind="schedule",
            schedule_label=schedule,
        )
    assert section is not None
    text = body.lstrip()
    base_kind = "rule" if unit == "rule" else "section"
    unit_word = "rule" if unit == "rule" else "subsection"
    kind = base_kind
    subsection = None
    if text.startswith("Provided"):
        kind = "proviso"
    elif text.startswith("Explanation"):
        kind = "explanation"
    else:
        match = re.search(r"(?m)^\s*\((\d{1,3}[A-Z]?|[a-z])\)", text[:400])
        if match:
            kind = unit_word
            subsection = match.group(1)
    abbreviation = "r." if unit == "rule" else "s."
    return SectionPassage(
        page_number=page_number,
        paragraph_number=paragraph_number,
        anchor=f"{base_kind}:{section}",
        citation=f"{act_label}, {abbreviation} {section}",
        text=body,
        kind=kind,
        section_number=section,
        subsection_label=subsection,
    )


def _consume_page(
    text: str,
    page_number: int,
    state: dict[str, object],
    act_label: str,
    passages: list[SectionPassage],
) -> None:
    paragraph_number = 0
    buffer: list[str] = []
    current_section = state.get("section")
    current_schedule = state.get("schedule")
    started = bool(state.get("started"))
    unit = str(state.get("unit", "section"))

    def flush() -> None:
        nonlocal paragraph_number
        body = "\n".join(buffer).strip()
        buffer.clear()
        if not body:
            return
        for chunk in _chunks(body):
            paragraph_number += 1
            passages.append(
                _section_passage(
                    page_number=page_number,
                    paragraph_number=paragraph_number,
                    section=str(current_section) if current_section else None,
                    schedule=str(current_schedule) if current_schedule else None,
                    act_label=act_label,
                    body=chunk,
                    unit=unit,
                )
            )

    for line in text.splitlines():
        if "BE it enacted by Parliament" in line:
            started = True
            continue
        if PAGE_FOOTER.match(line):
            continue
        schedule_heading = SCHEDULE_HEADING.match(line)
        if schedule_heading and started and unit == "section":
            flush()
            current_section = None
            current_schedule = schedule_heading.group(1).upper()
            continue
        heading = SECTION_HEADING.match(line)
        if heading and unit == "rule" and re.match(r"\d{4}\b", heading.group(2)):
            # Annexure commodity lists restart their own numbering and can
            # continue the rule sequence by accident. A goods entry begins with
            # a tariff code, so it is body text, not a rule heading.
            heading = None
        if heading and started and current_schedule is None:
            number = heading.group(1)
            expected = (
                int(str(current_section).rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")) + 1
                if current_section
                else 1
            )
            if number.isdigit() and int(number) == expected and int(number) <= MAX_SECTION:
                flush()
                current_section = number.upper()
                buffer.append(heading.group(2).strip())
                continue
        if current_section is None and current_schedule is None:
            # Skip front matter, the table of contents and amendment lists.
            continue
        if line.strip().isdigit():
            continue
        buffer.append(line)
        if (
            current_section is not None
            and line.rstrip().endswith((".", ";", ":"))
            and len("\n".join(buffer)) > 500
        ):
            flush()
    flush()
    state["section"] = current_section
    state["schedule"] = current_schedule
    state["started"] = started


def validate_statutory_structure(
    passages: list[SectionPassage],
    *,
    expected_sections: int | None = None,
    required_schedules: tuple[str, ...] = (),
    omitted: tuple[int, ...] = (),
) -> StructureReport:
    sections = sorted(
        {item.section_number for item in passages if item.section_number},
        key=lambda value: (int(re.sub(r"\D", "", value) or 0), value),
    )
    schedules = sorted({item.schedule_label for item in passages if item.schedule_label})
    missing: list[str] = []
    warnings: list[str] = []
    if expected_sections is not None:
        found = set(sections)
        skip = {str(number) for number in omitted}
        missing = [
            str(number)
            for number in range(1, expected_sections + 1)
            if str(number) not in found and str(number) not in skip
        ]
    for label in required_schedules:
        if label not in schedules:
            warnings.append(f"required schedule {label} was not found")
    if not passages:
        warnings.append("no passages were extracted")
    if any(not item.text.strip() for item in passages):
        warnings.append("one or more passages are empty")
    return StructureReport(
        passage_count=len(passages),
        sections=sections,
        missing_sections=missing,
        schedules=schedules,
        subsections=sum(item.kind == "subsection" for item in passages),
        provisos=sum(item.kind == "proviso" for item in passages),
        explanations=sum(item.kind == "explanation" for item in passages),
        first_page=min((item.page_number for item in passages), default=0),
        last_page=max((item.page_number for item in passages), default=0),
        warnings=warnings,
    )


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
