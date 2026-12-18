# ADR 0037 — Retrieval query planning, citation identity fixes and honest benchmark diagnostics

- Status: Accepted
- Date: 2026-12-18
- Branch: `feat/m1-application-foundation`

## Context

The first operational benchmark showed 100% lexical and verifier-guided abstention on natural-language dev questions. The cause was mechanical: `search_with_abstention` ran an exact AND query over every question word with widening disabled. Synthetic scaffolding words and natural-language phrasing therefore matched no passage. A second defect made citation identity appear to fail for later paragraphs of a multi-paragraph anchor, for lettered CGST Rules (`r. 138D`, `r. 144A`) and for CGST Act schedules (`Schedule III`). The prior misleading-authority figure also reported raw counts as a "rate", and adverse-authority preservation was hard-coded without labels.

## Decision

1. **Deterministic query planning.** `retrieval.py` expands scaffolding/stopword removal, applies explicit legal synonym groups and phrase-concept bonuses, and uses bounded OR widening. Candidate ranking uses inverse-document-frequency weights over the candidate pool. The acceptance gate still requires an unweighted group-coverage floor (`0.2`) and at least two matched term groups (or one when the query has one group), so widening cannot return a single incidental word match.
2. **Explicit corpus boundaries.** Queries that name Income Tax, UP GST or IGST Rules abstain with `missing_requested_corpus_domain` when the local registry lacks that regime. A GST corpus is never presented as authority for an Income Tax question.
3. **Citation identity.** `canonical_citation` and `verify_citation` accept lettered rule suffixes and schedules. Identity checks resolve source, version and anchor; a hit in a later paragraph of the verified anchor is a valid identity match. This fixes false negatives only: claim verification still requires exact quote/passage and pending professional review still withholds approval.
4. **Applicability-aware reranking in grounded answers.** The grounded boundary retrieves a bounded candidate pool (up to 15) and orders it with existing deterministic applicability rules before taking the requested limit. Ineligible or arguably inapplicable passages remain labelled and are not silently erased; blockers still record the limitation.
5. **Honest stage metrics.** `benchmark_runner.py` records per-run stage diagnostics (`retrieval`, `applicability`, `citation_verification`, `professional_review`), `failure_category`, citation identity verification rate separately from approved-claim coverage, misleading fraction plus count, and adverse coverage as `not_measured_no_professional_labels` when no reviewed adverse labels exist. Legal correctness remains unmeasured without reviewed reference answers.
6. **Pilot for independent review.** `data/evaluation/advocate_methodology_pilot_v1.json` adds 24 synthetic questions with disjoint dev/held-out families and reference-answer templates. Templates are not answers; they state the elements, authority concepts, factual checks and calculation checks an independent reviewer must verify.

## Consequences

- Dev lexical abstention dropped from 1.0 to 0.1538 and coverage rose from 0 to 0.8462. The two remaining abstentions are dev-008/dev-013, Income Tax questions correctly blocked by the corpus boundary.
- On the 11 answer-bearing dev questions, grounded citation identity rate is 1.0. Approved claims remain 0 because all sources are pending professional review; citation identity is not claim approval.
- Applicability-ranked and verifier-guided misleading fraction on dev is 0.0923 with mean misleading count 0.4615; failures are reported by category (`applicability_failure` 3, `missing_income_tax_corpus` 2, `missing_professional_review` 8).
- No claim of legal correctness, adverse coverage, or superiority is made. No Taxonation response, reviewed label, authentic judgment or training data was fabricated. No training or paid usage was triggered.
- Remaining blockers: authorized Taxonation responses and blinded review; professionally reviewed reference answers and held-out set; authentic judgments and statutory professional review; manual acquisition of Income Tax and other official sources; local PostgreSQL/pgvector environment for semantic/hybrid reruns; full pointer/keyboard browser verification.
