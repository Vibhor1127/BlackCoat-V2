"""Line-based rule extraction for consolidated subordinate legislation.

The official CGST Rules PDF interleaves exemption annexures with rule numbering.
Annexure items restart at 1, so a plain "next number" reader mistakes them for
rules. This module keeps the decision explicit:

- A heading is accepted only when its number is greater than the current rule,
  its body starts with a title (not a tariff code), and a ``.-`` separator is
  present in the heading window, or the manifest lists the number as explicit.
- Once an ``ANNEXURE`` marker is seen, numbering is ignored until a heading that
  carries the separator itself resumes the sequence.
- A rejected higher-number heading is recorded as a warning. It is never guessed
  into a rule.
- Page ranges that hold annexures are skipped by a reviewed manifest range.

Layout hints are data from the source review, not scores or heuristics learned
from retrieval.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .legal_ingest import (
    PAGE_FOOTER,
    LegalIngestError,
    SectionPassage,
    _chunks,
    _section_passage,
    validate_statutory_structure,
)

RULE_HEADING = re.compile(r"^\s*\[?(\d{1,3}[A-Z]?)\.\s*(\S.*)$")
ANNEXURE_MARKER = re.compile(r"^\s*ANNEXURE\b", re.IGNORECASE)
# Some headings print ". -" or ".–" instead of ".-".
SEPARATOR = re.compile(r"\.\s*[-\u2013\u2014]")
LOOKAHEAD_LINES = 4


@dataclass
class RuleParseResult:
    passages: list[SectionPassage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _base(number: str) -> int:
    digits = re.sub(r"\D", "", number)
    return int(digits) if digits else 0


def _order(number: str) -> tuple[int, str]:
    """Ordering key so an inserted rule 2A follows rule 2 and precedes rule 3."""
    letters = re.sub(r"\d", "", number).upper()
    return _base(number), letters


def _flush_rule_buffer(
    result: RuleParseResult,
    *,
    buffer: list[str],
    current: str | None,
    page_number: int,
    paragraph_number: int,
    rules_label: str,
) -> int:
    """Move buffered text into passages and return the next paragraph number."""
    body = "\n".join(buffer).strip()
    buffer.clear()
    if not body or current is None:
        return paragraph_number
    for chunk in _chunks(body):
        paragraph_number += 1
        result.passages.append(
            _section_passage(
                page_number=page_number,
                paragraph_number=paragraph_number,
                section=current,
                schedule=None,
                act_label=rules_label,
                body=chunk,
                unit="rule",
            )
        )
    return paragraph_number


def parse_rule_pages(
    pages: Iterable[tuple[int, Sequence[str]]],
    *,
    rules_label: str,
    expected_rules: int,
    explicit_rules: Sequence[int] = (),
    omitted_rules: Sequence[int] = (),
) -> RuleParseResult:
    """Parse numbered rules from page text. Pure: no file or database access."""
    explicit = set(explicit_rules)
    result = RuleParseResult()
    current: str | None = None
    in_annexure = False

    for page_number, lines in pages:
        buffer: list[str] = []
        paragraph_number = 0

        for index, line in enumerate(lines):
            if PAGE_FOOTER.match(line):
                continue
            if ANNEXURE_MARKER.match(line):
                paragraph_number = _flush_rule_buffer(
                    result,
                    buffer=buffer,
                    current=current,
                    page_number=page_number,
                    paragraph_number=paragraph_number,
                    rules_label=rules_label,
                )
                in_annexure = True
                continue
            window = " ".join(lines[index : index + LOOKAHEAD_LINES])
            heading = RULE_HEADING.match(line)
            if heading:
                number = heading.group(1)
                body = heading.group(2)
                base = _base(number)
                ahead = _order(number) > (_order(current) if current else (0, ""))
                titled = bool(body) and not body[0].isdigit()
                separator = bool(SEPARATOR.search(window))
                if in_annexure:
                    resumes = (bool(SEPARATOR.search(line)) or base in explicit) and titled
                    if resumes and ahead:
                        in_annexure = False
                    else:
                        continue
                if separator or base in explicit:
                    if titled and ahead and base <= expected_rules:
                        paragraph_number = _flush_rule_buffer(
                            result,
                            buffer=buffer,
                            current=current,
                            page_number=page_number,
                            paragraph_number=paragraph_number,
                            rules_label=rules_label,
                        )
                        current = number
                        buffer.append(body.strip())
                        continue
                    if titled and ahead:
                        result.warnings.append(
                            f"page {page_number}: ambiguous heading {number!r} rejected"
                        )
                elif titled and ahead and not in_annexure:
                    result.warnings.append(
                        f"page {page_number}: heading {number!r} has no separator in its"
                        " window; add it to explicit_rules after review"
                    )
            if current is None:
                continue
            buffer.append(line)
            if line.rstrip().endswith((".", ";", ":")) and len("\n".join(buffer)) > 500:
                paragraph_number = _flush_rule_buffer(
                    result,
                    buffer=buffer,
                    current=current,
                    page_number=page_number,
                    paragraph_number=paragraph_number,
                    rules_label=rules_label,
                )
        paragraph_number = _flush_rule_buffer(
            result,
            buffer=buffer,
            current=current,
            page_number=page_number,
            paragraph_number=paragraph_number,
            rules_label=rules_label,
        )

    if not result.passages:
        raise LegalIngestError("No rules were recognised")
    report = validate_statutory_structure(
        result.passages, expected_sections=expected_rules, omitted=omitted_rules
    )
    result.warnings.extend(report.warnings)
    if not report.ok:
        raise LegalIngestError(
            "Incomplete rule structure; missing rules: " + ", ".join(report.missing_sections)
        )
    found_omitted = [str(number) for number in omitted_rules if str(number) in report.sections]
    if found_omitted:
        raise LegalIngestError("Rules declared omitted were extracted: " + ", ".join(found_omitted))
    return result
