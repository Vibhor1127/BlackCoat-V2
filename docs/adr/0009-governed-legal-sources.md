# ADR 0009 — Governed legal sources, immutable versions and PostgreSQL FTS

Date: 2026-12-12
Status: accepted

## Context

Legal answers must be grounded in an authoritative source, not model memory.
The first substantive dataset is the Central Goods and Services Tax Act, 2017,
published by India Code. We need stable citation identity, exact page anchors
and a clear line between source authenticity and legal applicability.

## Decision

- `legal_sources` holds one governed authority with a stable `source_key`, a
  canonical citation, issuing authority, jurisdiction, URL, licence status,
  reuse flag and verification state.
- `legal_source_versions` is append-only. A version records the SHA-256 of the
  exact source file, retrieval time, effective period, acquisition method,
  supersession link, source verification and a separate professional review
  state. A changed source creates a new version; it never overwrites the old
  one.
- `legal_passages` stores exact text with page number, paragraph number,
  section anchor, citation, text hash and `source_verified`. It does not store
  model summaries.
- Source authenticity is established by the pinned hash of the official PDF.
  Professional review remains `pending`. Search results expose this state, so
  an authentic source is not confused with a professionally accepted
  interpretation.
- Citation identity uses a deterministic canonical form and SHA-256. A
  section citation resolves through the Act-level source to a passage with a
  matching `section:{n}` anchor. A missing section returns
  `citation_not_found_in_source`, not a fabricated result.
- PostgreSQL full-text search uses `to_tsvector('english', text)` with a GIN
  index. SQLite uses a bounded case-insensitive fallback for development.
  Only source-verified, non-rejected versions are searchable.
- The initial dataset is the official CGST Act, 2017, India Code version
  `as on 2026-06-11`, hash `c4dbd51f…`, 131 pages, 757 passages, all 174
  sections. The PDF is stored through the storage abstraction.
- Licence status is `official_publication_review_pending` and
  `reuse_allowed` is false. The text is used for internal research only until
  redistribution rights are reviewed.

## Consequences

- Every retrieved passage can be traced to a source, version, hash and page.
- The dataset is useful now, but professional review and applicability logic
  are still required before answers are treated as verified legal advice.
- PostgreSQL is the production search path; SQLite is a development fallback
  and does not prove full-text ranking quality.
- Adding judgments or circulars uses the same registry and version model.
