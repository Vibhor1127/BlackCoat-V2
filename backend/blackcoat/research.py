"""Synthetic evidence-backed research service for the first vertical slice."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SourcePassage:
    source_id: str
    authority: str
    title: str
    citation: str
    passage: str
    source_url: str
    verified: bool


@dataclass(frozen=True)
class ResearchResult:
    query: str
    answer: str
    limitations: tuple[str, ...]
    sources: tuple[SourcePassage, ...]


_SYNTHETIC_SOURCE = SourcePassage(
    source_id="synthetic-gst-001",
    authority="Synthetic demonstration source",
    title="Illustrative GST Notice Procedure",
    citation="Demo § 1",
    passage=(
        "A response should identify each allegation, the evidence relied upon, "
        "and any missing material before a professional determines the legal position."
    ),
    source_url="urn:blackcoat:synthetic:gst-001",
    verified=False,
)


def research(query: str) -> ResearchResult:
    cleaned = " ".join(query.split())
    if len(cleaned) < 8:
        raise ValueError("query must contain at least 8 characters")
    return ResearchResult(
        query=cleaned,
        answer=(
            "This development result organises the question into allegations, evidence "
            "and missing information. It is not verified legal research and must not be "
            "used for filing."
        ),
        limitations=(
            "The current source is synthetic and not a legal authority.",
            "No external AI provider or confidential client data is used.",
            "Professional verification is mandatory.",
        ),
        sources=(_SYNTHETIC_SOURCE,),
    )
