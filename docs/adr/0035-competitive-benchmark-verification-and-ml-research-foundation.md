# ADR 0035 — Competitive legal intelligence, independent verification and ML research foundation

Status: Accepted (framework slice). Date: 2026-12-18.
Branch: `feat/m1-application-foundation`.

## Context

The competitive legal intelligence directive requires honest comparative evaluation against Taxonation.ai, governed legal knowledge growth, retrieval and ranking research, a layered independent verifier and active-learning/calibration foundations, without fabricated legal data, training on unreviewed labels, confidential external inference or superiority claims without evidence.

A Priority 0 review of the latest hardening slice found real issues: MFA setup lacked CSRF protection, "revoke other sessions" actually revoked the current session too, and audit-integrity output did not state that a database hash chain alone cannot resist a privileged DBA who rewrites the whole chain.

## Decision

1. Hardening fixes:
   - `POST /auth/mfa/setup` now requires CSRF and resolves settings through dependency injection.
   - Decryption `ValueError` on MFA confirm/disable returns 503 instead of an unhandled 500.
   - `POST /auth/sessions/revoke-others` excludes the current session and records the event as `auth.other_sessions_revoked`.
   - `GET /audit/integrity` reports `integrity_model: "database_hash_chain_only"`, `unchained_events`, and explicit limitations: a privileged database administrator can rewrite all rows and recompute the complete chain; there is no external anchoring; newest-row truncation and pre-chain events are not detected.
2. Competitive benchmark framework (`backend/blackcoat/competitive_eval.py`, `docs/competitive-benchmark-programme.md`): blinded score records, category/difficulty aggregation, paired bootstrap uncertainty, question-bank validation with split/family leakage rejection, explicit no-superiority interpretation, and a draft 13-question development seed with no reference labels. Taxonation.ai responses remain absent pending authorized normal usage.
3. Legal acquisition programme (`data/legal_sources/acquisition_programme.json`, `docs/legal-acquisition-programme.md`): prioritized official portal queue and professional review workflow for Papa. No authentic judgments, no automatic approval and no scraping.
4. Harder applicability cases (`data/evaluation/hard_applicability_cases.json`, `test_applicability_hard_cases.py`): synthetic cases distinguish superseded, out-of-period, different-jurisdiction, off-point, different-proceeding, proviso/exception, concept-mismatch, weak-fact and adverse-but-relevant/unreviewed authority. Adverse and pending-review decisions now carry explicit reasons.
5. Learning-to-rank framework (`backend/blackcoat/ranking_research.py`, `scripts/ltr_experiment.py`): deterministic baseline, judged-dataset validation, leakage rejection and blocked training. Generated status report is blocked with zero judged pairs.
6. Contrastive/transfer programme (`docs/ml-research-programme.md`): dataset/model card and promotion gates; no encoder selected, downloaded or trained.
7. Independent verifier (`backend/blackcoat/verifier.py`): deterministic layered checks for facts, amounts, citation identity, exact quote, version hash/status, jurisdiction, professional review, exceptions, contradictions, admissions and remedy predicates; unresolved claims are withheld and adverse authority is preserved.
8. Active learning and calibration (`backend/blackcoat/active_learning.py`): deterministic review-priority selection, fail-closed training eligibility with consent/anonymization/provenance/owner approval, Brier/ECE calibration and selective-prediction curves without case-win certainty claims.
9. Selective model intelligence evaluation plan (`data/evaluation/model_intelligence_evaluation_plan.json`): no new live inference; largest-model and cascade choices require measured benefit and owner budget approval.
10. Frontend regression tests cover draft/annexure exports, passage correction/source supersession, professional evaluation scoring, grounded answer workspace and approval authority/invalidated-revision display.

## Consequences

- No schema migration is added; PostgreSQL head remains `20261217_0025`.
- New modules are framework/test code; the verifier is not yet wired into all answer API responses, and no trained ranking model exists.
- Comparative evidence, authentic judgments, professional review labels and live model comparisons remain blocked and must not be represented as complete.
- Browser verification of this slice is not recorded unless separately observed.

## Verification

- Ruff check/format passed on backend and the LTR script.
- New backend tests passed: hardening/MFA/retention/roles, competitive evaluation, independent verifier, ranking research, active learning and hard applicability cases.
- Full backend test suite passed with coverage above the 85% gate.
- Frontend lint, typecheck, 25 Vitest tests and production build passed.
- PostgreSQL migration verifier was attempted against the WSL test instance, but the server refused the connection (service not running). No migration or model schema changed; migration head remains `20261217_0025`.
