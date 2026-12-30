# ADR 0012: Structured answers, citation verification and the NIM model registry

Status: accepted, live inference disabled

Date: 2026-12-13

## Context

The project needs structured legal answers before any generative model can be
trusted. Two failure modes matter most: an answer with a citation that does not
exist, and an answer that presents an unreviewed interpretation as law. A model
catalogue also needs to be checked against official vendor documentation
instead of memory.

## Decision

### Model registry

`backend/blackcoat/nim_models.py` records six models that were present in the
official NVIDIA NIM catalogue on 2026-12-13:

| Kind | Model |
| --- | --- |
| answer | `nvidia/nemotron-nano-9b-v2` |
| answer | `microsoft/phi-4-mini-flash-reasoning` |
| embedding | `nvidia/nv-embedqa-e5-v5` (1024 dimensions, 512 tokens) |
| embedding | `nvidia/llama-3.2-nv-embedqa-1b-v2` (configurable up to 2048, 8192 tokens) |
| rerank | `nvidia/llama-3.2-nv-rerankqa-1b-v2` |
| rerank | `nvidia/llama-3.2-nemoretriever-500m-rerank-v2` |

Every entry has status `catalog_verified` and `enabled=False`.
`require_enabled` raises for every model. Catalog presence is not quality,
approval or legal fitness.

### Structured answer

`backend/blackcoat/answers.py` builds an extractive answer:

- Retrieval runs with abstention (exact matches only). No match means
  `answer_state="abstained"`, no claims, and an explicit reason.
- Each claim quotes one governed passage exactly, with its citation, passage id
  and version hash.
- `verify_answer` is a separate step. It re-resolves every citation through the
  source registry and checks that the resolved passage id equals the claimed
  one. A tampered or missing citation is reported as unsupported. The answer is
  `citation_verified=True` only when every claim passes.
- Limitations always travel with the answer: not legal advice, machine-extracted
  text, no interpretation, no notification-based rates or dates.
- `POST /api/v1/legal/answers/verify` re-checks caller-supplied claims,
  independently of any answer.

No generative model runs in this path. The drafting boundary is ready for a
provider, but the provider stays disabled.

## Consequences

- An answer cannot invent a citation: claims are built from retrieved passages,
  then independently re-resolved.
- Professional review state is reported per answer, not assumed.
- Live inference requires credentials, data authorization, an approved model
  and a measured evaluation for that exact model. None exist yet.
