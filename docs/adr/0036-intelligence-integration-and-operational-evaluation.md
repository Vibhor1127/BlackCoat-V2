# ADR 0036 — Operational verifier integration, active learning and benchmark execution

Status: Accepted (integration slice). Date: 2026-12-18.
Branch: `feat/m1-application-foundation`.

## Context

ADR 0035 established the independent verifier, active-learning foundation and research frameworks, but most of them were modules or plans. This slice wires the verifier into existing answer, drafting and export paths; exposes a governed active-learning queue through existing matters; and executes the supported local benchmark and research status runners without fabricating unavailable results.

## Decision

1. **Verifier integration.** `verification_integration.py` is the shared adapter over `verifier.py`.
   - Grounded answers re-fetch each passage, version and source, verify citation identity, exact quotations, version hash, current status/as-of, jurisdiction, professional review, proviso exceptions and adverse IDs. The response separates factual verification, citation authenticity, legal applicability and professional approval, and includes a binding hash over question, as-of, jurisdiction, passage/version hashes, quote hash, claim status and issues.
   - Passages that fail authenticity are excluded from claims. A pending-review passage remains visible as a source with citation authenticity verified, but its legal claim is withheld and adds `UNRESOLVED_LEGAL_CLAIM_BLOCKS_APPROVAL`.
   - Draft approval and approved-export both re-run verification against the current draft revision and block with 409 on unresolved claims. The draft snapshot and audit record bind the verification hash, passage evidence state and version SHA-256, so a later source/version change invalidates approval and export.
   - Legacy synthetic fixtures with a non-hash `citation_key` are accepted only when the source and version are verified, the passage is source-authenticated, and the citation text matches the governed source citation. Real lookup still uses `verify_citation`.
   - No alternative answer or export path bypasses the gate.
2. **Active learning.** `learning.py` exposes `GET /matters/{id}/learning/review-queue`, `POST /matters/{id}/learning/reviews` and `GET /matters/{id}/learning/reviews`. The queue is derived from existing matter findings, authority links, bundle contradictions, draft corrections, argument/ground data and professional evaluation corrections or critical failures. Professional authority is required to record a decision (`reviewed_verified`, `corrected`, `rejected`, `additional_evidence_requested`). Decisions store provenance, consent, anonymization and eligibility in `LearningExample` with `subject_type="active_learning_review"`. `training_eligible` stays false without owner approval; professional feedback never becomes authoritative law and no training is triggered.
3. **Benchmark execution.** `benchmark_runner.py` and `scripts/run_legal_benchmark.py` execute local supported systems and record dataset/config/corpus/output hashes. On a migrated copy of the development database (13 dev questions, 1,633 passages, 3 sources): lexical and verifier-guided answers abstained on all 13 (coverage 0); applicability-ranked returned coverage 1.0 with misleading-authority mean 0.769231; semantic, hybrid and authorized Taxonation arms did not run because no local query embedder/pgvector or authorized Taxonation responses exist. Legal correctness is not measured without reviewed reference answers.
4. **Research readiness.** `research_pipelines.py` and `scripts/research_pipeline_experiment.py` connect curated relevance records to the LTR shape as non-professional labels. The deterministic baseline runs on curated dev records; supervised LTR, contrastive retrieval, notice-classifier transfer, legal NER and passage classification remain blocked. Synthetic smoke only checks pipeline execution and is labelled non-performance.
5. **Lawful acquisition.** Automated India Code and incometaxindia.gov.in requests failed (HTML challenge and HTTP 403); no access control was bypassed. `data/legal_sources/manual_acquisition_requests.json` records existing authentic local sources (pending professional review) and exact manual acquisition requests. No new document is claimed as acquired.

## Consequences

- Grounded answers, draft approval and approved export now share one independent verification boundary and binding hash.
- The workspace shows verifier dimensions/blockers and the governed learning queue in the existing report workspace.
- Benchmark and research outputs are reproducible and honest about unavailable systems and unmeasured legal correctness.
- Remaining blockers: authorized Taxonation responses, professionally reviewed labels/reference answers, authentic judgments, statutory professional review, local embedder/pgvector for semantic/hybrid, and training/owner authorization.
