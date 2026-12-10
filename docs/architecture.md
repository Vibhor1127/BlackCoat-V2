# Architecture

## Initial shape

BlackCoat V2 begins as a modular monolith: a React and TypeScript web client, a FastAPI application, PostgreSQL for transactional and search metadata, object storage for immutable originals, and a bounded worker for parsing and inference.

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
