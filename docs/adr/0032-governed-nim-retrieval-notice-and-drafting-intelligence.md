# ADR 0032 — Governed NIM retrieval, grounded answers, notice analysis and drafting assistance

- Status: Accepted
- Date: 17 December 2026

## Context

The NIM trial key made live evaluation possible, but the existing schema used
`vector(1024)`. The prior embedding candidates return different dimensions, and
truncating, padding or mixing vectors would corrupt distance comparisons.
Judicial sources remain absent, and no model can supply missing legal authority.
The drafting workspace is deterministic and professionally approved.

## Decision

### Model selection

Record the measured matrix in `data/evaluation/model_selection_matrix.json`.
Only `nvidia/nemotron-3.5-super-vl-120b-a12b` (trial wording assistance) and
`nvidia/nemotron-3.5-embed-1b` (opt-in retrieval embeddings) are enabled for
public/synthetic evaluation. Ultra, Lightning, embed-8b and translate remain
disabled pending measurable need. Endpoints returning 404 (`llama-3.2-nv-embedqa`
and safety guard) are marked unsupported. External PII detection is not used.
Deterministic rules keep authorization, financial calculations and professional
approval.

### Embedding schema and retrieval

Add versioned table `legal_passage_embeddings_v2` with native `vector(2048)`,
model fingerprint/revision/dimension/strategy/content hash and a pgvector
halfvec expression HNSW index. Preserve the old 1024 table. Evaluate lexical
FTS, semantic and RRF hybrid on a synthetic corpus. Keep lexical as the default
because semantic and hybrid had more misleading-authority hits and higher
latency, despite higher MRR/nDCG.

### Grounded answer and notice intelligence

Add a structured evidence-grounded answer contract that connects facts,
evidence, legal issue, statutory provision, verified authority, application,
counterargument and remedy. It abstains when governed passages are insufficient
and verifies citations independently. Add deterministic GST and Income Tax
notice classification/extraction/comparison with explicit uncertainty: no
invalidity declaration and no binding deadline calculation without verified
applicable sources and professional review.

### Controlled drafting assistance

Add suggestion-only wording assistance for draft revisions. It is denied for
confidential/restricted matters, blocked while blockers exist, requires the
privacy gateway, uses verified source snapshots and rejects changed numbers,
amounts, dates, citations or protected names. Suggestions are not applied,
approved or saved as a revision; the advocate keeps final authority. No
autonomous filing, communication, payment, settlement or liability admission.

## Consequences

- Migration `20261217_0023` adds the privacy table, matter classification and
  embedding v2 (PostgreSQL only for pgvector).
- Full-corpus evaluation is still blocked until an authorized statutory and
  judicial corpus is ingested. Synthetic metrics are not legal accuracy claims.
- ML research programme is preserved in the constitution without training on
  confidential matters.
