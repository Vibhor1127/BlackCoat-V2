"""Controlled model-assisted wording suggestions for governed drafts.

Suggestions never replace a draft revision and never change figures, dates,
amounts, citations or proper names. Confidential matters are refused before any
external call. The service returns a suggestion for human review only.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from typing import Any

from .guard import DataCategory
from .models import DraftParagraph, DraftRevision

NUMBER_RE = re.compile(r"\d[\d,.\-/]*\d|\d")
CITATION_RE = re.compile(r"(?i)\b(?:section|sec\.?|rule|s\.)\s*\d{1,3}[A-Z]?(?:\s*\([^)]{1,20}\))?")
PROPER_RE = re.compile(r"\b[A-Z][A-Za-z0-9&.'-]{2,}\b")
SENTENCE_STARTERS = {
    "The",
    "This",
    "These",
    "That",
    "In",
    "It",
    "For",
    "An",
    "If",
    "Under",
    "However",
    "Accordingly",
    "Therefore",
    "Subject",
    "Without",
    "With",
    "On",
    "At",
    "As",
    "A",
}
MAX_SUGGESTION_CHARS = 6000


class DraftAssistBlockedError(RuntimeError):
    """The matter or revision cannot use external assistance."""


class DraftAssistRejectedError(RuntimeError):
    """The model suggestion failed deterministic fidelity checks."""


def _protected_tokens(text: str) -> dict[str, list[str]]:
    numbers = NUMBER_RE.findall(text)
    citations = [match.group(0).casefold() for match in CITATION_RE.finditer(text)]
    proper = sorted(
        {
            match.group(0)
            for match in PROPER_RE.finditer(text)
            if match.group(0) not in SENTENCE_STARTERS
        }
    )
    return {"numbers": numbers, "citations": citations, "proper_names": proper}


def validate_suggestion(original: str, suggested: str) -> list[str]:
    """Return deterministic fidelity failures for one paragraph suggestion."""
    failures: list[str] = []
    if not suggested.strip():
        return ["suggested paragraph is empty"]
    if len(suggested) > MAX_SUGGESTION_CHARS:
        failures.append("suggested paragraph exceeds the length limit")
    original_tokens = _protected_tokens(original)
    suggested_tokens = _protected_tokens(suggested)
    if original_tokens["numbers"] != suggested_tokens["numbers"]:
        failures.append("numbers, amounts or dates changed")
    if original_tokens["citations"] != suggested_tokens["citations"]:
        failures.append("citation or statutory reference changed")
    for name in original_tokens["proper_names"]:
        if name not in suggested:
            failures.append(f"protected name or term changed: {name}")
    return failures


def _content_sha(paragraphs: list[dict[str, Any]]) -> str:
    encoded = json.dumps(paragraphs, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_prompt(paragraphs: list[dict[str, Any]]) -> str:
    return (
        "You are assisting a lawyer with wording only. Use the supplied synthetic or "
        "public paragraphs. Improve clarity and grammar only; keep the same legal meaning. "
        "Do not add facts, law, conclusions, citations, dates, amounts or names. Do not "
        "change any number, amount, date, statutory reference, citation or proper name. "
        "Keep the same legal meaning and the same number of paragraphs. "
        "Return JSON only with this shape: "
        '{"paragraphs":[{"position":1,"text":"..."}],"changes":["brief note"]}. '
        "Never claim that approval, filing or liability has occurred.\n\n"
        "Paragraphs:\n" + json.dumps(paragraphs, ensure_ascii=True)
    )


def assist_draft_revision(
    provider: Any,
    *,
    revision: DraftRevision,
    paragraphs: list[DraftParagraph],
    matter_id: str,
    data_category: DataCategory,
    gateway: Any | None = None,
    approved_anonymized_external: bool = False,
) -> dict[str, Any]:
    blockers = json.loads(revision.blockers_json or "[]")
    if blockers:
        raise DraftAssistBlockedError(
            "The revision has blockers. Resolve them before requesting wording assistance."
        )
    eligible = [row for row in paragraphs if not row.blocked]
    if not eligible:
        raise DraftAssistBlockedError("No unblocked paragraph is available for assistance.")
    if data_category in {
        DataCategory.CONFIDENTIAL_CLIENT,
        DataCategory.RESTRICTED_FINANCIAL_IDENTITY,
    }:
        raise DraftAssistBlockedError(
            "AI wording assistance is denied for confidential or restricted matters "
            "in the current trial."
        )
    source_rows = [
        {"position": row.position, "section": row.section_key, "text": row.text}
        for row in sorted(eligible, key=lambda row: row.position)
    ]
    schema = {
        "type": "object",
        "properties": {
            "paragraphs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"position": {"type": "integer"}, "text": {"type": "string"}},
                    "required": ["position", "text"],
                    "additionalProperties": False,
                },
            },
            "changes": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["paragraphs", "changes"],
        "additionalProperties": False,
    }
    generation = provider.generate(
        build_prompt(source_rows),
        data_category=data_category,
        matter_id=matter_id,
        # Only the Super VL trial model is approved for drafting assistance.
        # Do not silently route legal wording to an unbenchmarked model.
        task="legal_document_intelligence",
        reasoning_effort="none",
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "draft_wording_suggestion", "strict": True, "schema": schema},
        },
        max_tokens=1200,
        purpose="inference",
        approved_anonymized_external=approved_anonymized_external,
    )
    raw = generation.text.strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DraftAssistRejectedError("The model did not return valid JSON.") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("paragraphs"), list):
        raise DraftAssistRejectedError("The model response did not match the suggestion contract.")
    by_position = {
        item.get("position"): item.get("text")
        for item in parsed["paragraphs"]
        if isinstance(item, dict)
    }
    if set(by_position) != {row["position"] for row in source_rows}:
        raise DraftAssistRejectedError("The model changed the paragraph set.")
    suggestions: list[dict[str, Any]] = []
    all_failures: list[str] = []
    for row in source_rows:
        text = by_position.get(row["position"])
        if not isinstance(text, str):
            all_failures.append(f"paragraph {row['position']} has no text")
            continue
        if gateway is not None:
            try:
                text = gateway.restore(text, matter_id=matter_id, strict=True)
            except Exception as exc:
                raise DraftAssistRejectedError(
                    "model output contained cross-matter or unknown placeholders"
                ) from exc
        failures = validate_suggestion(row["text"], text)
        for failure in failures:
            all_failures.append(f"paragraph {row['position']}: {failure}")
        suggestions.append(
            {
                "position": row["position"],
                "section": row["section"],
                "original_text": row["text"],
                "suggested_text": text,
                "fidelity_failures": failures,
            }
        )
    if all_failures:
        raise DraftAssistRejectedError("; ".join(all_failures))
    changes = parsed.get("changes", [])
    if not isinstance(changes, list):
        changes = []
    return {
        "status": "suggestion_only_not_applied",
        "validated": True,
        "revision_id": revision.id,
        "source_content_sha256": revision.content_sha256,
        "suggestion_sha256": _content_sha(
            [{"position": row["position"], "text": row["suggested_text"]} for row in suggestions]
        ),
        "paragraphs": suggestions,
        "changes": [str(item)[:300] for item in changes[:20]],
        "model": asdict(generation).get("returned_model") or generation.model,
        "requested_model": generation.requested_model,
        "latency_ms": generation.latency_ms,
        "prompt_tokens": generation.prompt_tokens,
        "completion_tokens": generation.completion_tokens,
        "sanitized": generation.sanitized,
        "privacy_entities": list(generation.privacy_entities),
        "notice": (
            "This is a wording suggestion only. It is not applied, not approved and not filed. "
            "A human must compare it with the exact source revision before any new revision."
        ),
    }
