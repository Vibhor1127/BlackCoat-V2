# ADR 0040 — Verified hybrid generative drafting, legal graph traversal and learning export

Date: 2026-12-19
Status: Accepted for synthetic/public trial evaluation only.

## Context

The deterministic drafting pipeline is evidence-bound and verifiable, but it produces
disconnected template paragraphs and cannot write a coherent professional submission.
The NVIDIA provider gateway, guard and privacy gateway, independent authority verifier,
active-learning queue and relational legal records already exist. A new orchestration
framework or graph database was not justified.

## Decision

1. **One controlled hybrid pipeline** in `backend/blackcoat/hybrid_generation.py`.
   It builds a deterministic case packet from stored reviewed findings, evidence links,
   financial runs, allegations, chronology, verified authorities and adverse assessments;
   calls `nvidia/nemotron-3.5-super-vl-120b-a12b` through the existing provider gateway
   with a strict JSON schema; verifies structured output deterministically; corrects at
   most twice; and persists a `HybridGenerationRun` proposal. It never edits a draft.
2. **Alias-only model packets.** Database UUIDs and hashes are replaced with short aliases
   (`F1`, `E1`, `A1`, `D1`, `V1`, `RUN-*`) before prompt rendering. Real links stay in a
   server-side `_binding` map. This lets the privacy gateway fail closed on unclassified
   opaque identifiers without exposing internal identifiers to the model. Outputs are
   restored through the privacy gateway and mapped back only when a human applies a
   verified proposal.
3. **Independent output verification** checks schema, section completeness, traceable
   finding/evidence/authority references, current statutory version binding, altered
   figures/dates/periods, party identity, statute/case/act-year citation hallucinations,
   chronology contradictions and out-of-order facts, liability admissions, material issue
   coverage, adverse-authority handling, prayer relief and remedy traceability. Failure
   after bounded correction preserves the existing draft and marks the proposal rejected.
4. **Human apply gate.** A verified proposal can create a new draft revision only from
   the latest revision, unchanged matter snapshot and no active section locks. The new
   revision goes through the existing approval and independent verification path; the
   model cannot approve or file.
5. **Legal graph without a graph database.** `legal_graph.py` exposes read-only traversal
   (`GET /matters/{id}/legal-graph`) over existing PostgreSQL foreign keys/link tables:
   matter → findings → evidence → document versions, findings → authority links →
   passages → source versions/sources → assessments. It reports gaps and adverse links.
   This is BlackCoat's legal graph, not Graphify's repository graph.
6. **Gated learning export.** `learning/export` returns instruction, contrastive and
   learning-to-rank views only for training-eligible, consented, anonymized,
   provenance-bearing reviews. Confidential matters are excluded by default; an
   explicit anonymized override needs an approved matter classification record. No
   training starts.
7. **Three-arm synthetic evaluation.** `scripts/evaluate_hybrid_drafting.py` measures
   deterministic, retrieval-assisted and verified hybrid drafting on identical synthetic
   packets in a throwaway SQLite database. Offline runs always measure the first two
   arms. The hybrid arm requires `--confirm-live`. Writing quality and legal
   correctness stay marked unmeasured pending blinded advocate evaluation.

## Consequences

- Migration `20261219_0028` adds `hybrid_generation_runs`; expected tables become 60 and
  head is `20261219_0028`.
- Prompts contain no internal UUIDs or hashes; model-visible packets stay inside the
  provider character and token budgets.
- Deterministic verification is not legal correctness. Unresolved fields and correction
  history remain visible as blockers for advocate review.
- The live hybrid arm was not recorded in the committed offline report: the attempt
  stopped at the privacy gateway before alias packets were introduced and was not re-run
  in this checkpoint. No live latency, token or cost figure is claimed.
- No Neo4j, no training, no deployment, no filing, no TaxOS change.
