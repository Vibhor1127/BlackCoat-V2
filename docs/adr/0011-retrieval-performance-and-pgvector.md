# ADR 0011: Retrieval performance, benchmark design and pgvector availability

Status: accepted

Date: 2026-12-13

## Context

The first lexical benchmark reported Precision@10 of 0.10 next to Recall@10 of
1.00. That looked like weak retrieval. It was mainly a labelling artefact: each
query had exactly one relevant passage, so Precision@10 could never exceed
0.10 whatever the retriever did. The same benchmark also measured 203-233 ms
mean latency, almost all of it in the widening pass.

Separately, pgvector was absent from the portable PostgreSQL 17.6 instance.
The official Windows instructions build pgvector with `nmake` against server
headers, and that portable install ships only client headers
(`include/server/postgres.h` is missing). There are no official Windows
binaries, and no other vector database is permitted.

## Decision

### 1. Benchmark design

- A case may list several relevant passages. `judged_precision` divides by the
  number of judged passages, so a small label set cannot cap the score.
- A case may name misleading authorities. These are plausible but wrong
  provisions. They are counted separately (`misleading_hits_at_10`) and never
  count as relevant.
- Unanswerable cases have no expected key. They measure abstention with
  `search_with_abstention`; they are excluded from recall, MRR and nDCG.
- Relevance stays fixed in `data/legal_sources/retrieval_benchmark.json` and is
  never derived from a score.

### 2. Retrieval performance

- Migration `20261213_0010` adds a stored generated column
  `legal_passages.search_vector` and a GIN index on it, replacing the
  expression index. Ranking no longer re-parses every candidate row.
- The widening pass excludes exact matches in SQL (`NOT vector @@ exact`) and
  returns only `remaining` rows instead of fetching `remaining + seen + 10` and
  filtering in Python.
- Widening uses at most six of the longest query words. Six keeps recall; a
  three-word budget saved latency but lost recall, so it was rejected.

Measured on PostgreSQL 17.6, 859 passages, same 39-query set before the Rules
corpus was added:

| Variant | Mean | p95 |
| --- | --- | --- |
| Before (d3567f5) | 233.6 ms | 475.0 ms |
| Exact matches only, no widening | 11.6 ms | 25.7 ms |
| Stored vector, widening enabled | 27.7 ms | 52.7 ms |

Ranking probe on 859 rows: expression vector 296-359 ms; stored vector 1.5-2.3 ms.

Final benchmark after the Rules corpus was added (1633 passages, 49 queries,
45 answerable):

| Metric | Value |
| --- | --- |
| Recall@10 | 0.867 |
| Judged precision@10 | 0.867 |
| Precision@10 (K-based) | 0.098 |
| MRR | 0.699 |
| nDCG@10 | 0.733 |
| Misleading authorities in top 10 | 6 |
| Abstention | 13/49; all 4 unanswerable cases abstained; no false answers |
| Mean latency | 14.4 ms |
| p95 latency | 28.3 ms |

Recall@10 fell from 1.00 because the fixture set now includes harder queries
(Rules lookups and multi-relevant cases), not because ranking got worse: exact
matches and all previous categories still reach 1.00 except the new hard cases.

### 3. pgvector

Verified on PostgreSQL 17.12 with pgvector 1.0.0, installed from the official
PGDG apt repository inside the existing WSL Ubuntu distribution. This follows
the pgvector README's apt method and the official PostgreSQL repository. It is
free local infrastructure and does not add a vector database product.

- `CREATE EXTENSION vector` succeeds; `pg_extension.extversion` is `1.0.0`.
- Migration `20261213_0011` creates `legal_passage_embeddings` with
  `embedding vector(1024)`, a unique `(passage_id, model_fingerprint)` key and
  an HNSW cosine index. The migration is skipped, with a printed notice, where
  the extension is absent, so the portable 17.6 instance still upgrades.
- `scripts/verify_pgvector.py` passed: extension version, table, `vector(1024)`
  type, HNSW index, cosine ordering with synthetic vectors, and RRF fusion.

The existing portable 17.6 development cluster still has no `vector`
extension. That is recorded, not hidden: the verifier prints
`pgvector extension available: False` for it.

## Consequences

- Retrieval is 8.5x faster with the same recall on the original queries.
- Precision@10 close to 0.10 is now read together with judged precision and
  misleading hits, never alone.
- Vector storage exists and is tested, but no vector is produced or stored for
  production because no embedding model is approved. Semantic retrieval stays
  closed until a model is pinned and benchmarked on the same fixtures.
- HNSW index build time and recall on a large corpus remain unmeasured; the
  corpus has only 1633 passages.
