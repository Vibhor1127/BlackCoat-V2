# Architecture

## Initial shape

BlackCoat V2 begins as a modular monolith: a React and TypeScript web client, a FastAPI application, PostgreSQL for transactional and search metadata, object storage for immutable originals, and a bounded worker for parsing, OCR and inference.

## Module boundaries

- Identity and access
- BlackCoat Guard
- Source registry and ingestion
- Research and retrieval
- Evidence and citation verification
- Document intelligence
- Provider adapters
- Evaluation and audit

The first slice deliberately uses synthetic evidence and no external inference. NVIDIA NIM is represented only by configuration boundaries until model availability, pricing, privacy and access are verified.

## Request boundary

Browser → authenticated API → deterministic guard → application service → governed repository/provider adapter → structured response with passages, provenance and limitations.

## Document processing

Upload stores the original and creates a durable PostgreSQL job in the same
transaction. The worker claims a job with `FOR UPDATE SKIP LOCKED`, scans with
ClamAV, extracts the text layer, OCRs only pages below the text threshold, and
publishes the version only after all pages are bounded and accounted for. Each
page records its extractor, OCR confidence and uncertainty. A job fence and
lease check prevent a stale worker from overwriting a newer claim. No broker is
required.

## Legal knowledge

The governed registry separates authority (`legal_sources`), immutable exact
versions (`legal_source_versions`) and exact excerpts (`legal_passages`). The
source PDF hash establishes authenticity; professional review is a separate
state. Citation identity is a deterministic canonical string. PostgreSQL FTS
ranks passages with an English GIN index; SQLite has a development fallback.
Retrieved passages carry page, section, version and review provenance.
