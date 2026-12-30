# ADR 0010: Lexical retrieval baseline and semantic readiness

Status: accepted, semantic retrieval deferred

Date: 2026-12-13

## Context

Legal answers need evidence that is inspectable. Retrieval is the first
boundary that can fail silently, so it must be measured before any semantic
layer is added. The corpus is the CGST Act, 2017 and IGST Act, 2017: 859
passages, professional review pending.

The local PostgreSQL 17.6 instance does not provide the `vector` extension.
`pg_available_extensions` returns `pg_trgm` but no `vector` row. No external
vector database is permitted or necessary at this size.

## Decision

1. Lexical retrieval is the measured baseline. PostgreSQL uses an English GIN
   tsvector index. A query is first matched with all meaningful words as
   prefixes (`AND`), ranked with `ts_rank_cd`. If fewer than the requested
   number of passages match, a widening pass adds partial matches ranked with
   the cheaper `ts_rank`. Exact matches always stay above widened matches.
2. Stop words and one-character tokens are removed before matching. Text
   search over the SQLite development fallback requires every word, so a
   natural multi-word query no longer fails when the words are not adjacent.
3. A curated fixture set (`data/legal_sources/retrieval_benchmark.json`) fixes
   relevance by source and statutory anchor. Relevance is never inferred from
   the retrieval score.
4. `scripts/benchmark_retrieval.py` reports Recall@K, Precision@K, MRR, nDCG@K,
   mean and p95 latency, and fails when a fixture expectation is absent from
   the searchable corpus.
5. Retrieval abstention is explicit. `search_with_abstention` uses only exact
   matches and returns `no_matching_passage` or a score-floor reason instead of
   presenting weak widening results as evidence.
6. Embedding models are registered with a pinned revision, dimension and
   status in `backend/blackcoat/embeddings.py`. The registry fails closed. No
   embedding is computed and no vector is stored until a model is approved and
   the database can store the vector.

## Baseline measurement

Measured on the real PostgreSQL database, 859 passages, 25 fixture queries:

| Metric | Value |
| --- | --- |
| Recall@1 | 0.68 |
| Recall@3 | 0.92 |
| Recall@10 | 1.00 |
| Precision@10 | 0.10 |
| MRR | 0.795 |
| nDCG@10 | 0.845 |
| Mean latency | 203 ms |
| p95 latency | 393 ms |

The high Recall@10 with low Precision@10 reflects a small corpus and a wide
widening pass. It is a lexical baseline, not a relevance model. Widening costs
most of the latency and will be bounded or replaced by semantic candidates
before the corpus grows.

## Deferred work

- Install and review the `vector` extension on the target PostgreSQL.
- Approve one embedding model with a pinned revision and measured dimension.
- Add a passage embedding table keyed by model fingerprint and text hash.
- Compare lexical, semantic and hybrid retrieval with the same fixture set.
- Add reciprocal rank fusion, relevance thresholds and reranking only when the
  measurement justifies them.
- Keep evaluation, jurisdiction and period filters in every retrieval path.
