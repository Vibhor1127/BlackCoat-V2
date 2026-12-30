# BlackCoat V2 — requirements traceability matrix

Audit date: 2026-12-14. Baseline commit: `ac0eeec` (branch `feat/m1-application-foundation`).
Source of requirements: Master Legal Intelligence Directive (Parts I–XII) and Advocate
Methodology Baseline v1.0 (`data/professional/advocate_methodology_v1.json`).

## How to read this matrix

| State | Meaning |
| --- | --- |
| Implemented | Works and is covered by an automated test or a verifier. |
| Partial | A real, tested part exists; the requirement is not met end to end. |
| Missing | No implementation. |
| Deferred | Deliberately not built, with a recorded reason and gate. |

Milestones follow directive §53.

- M1 application foundation (complete)
- M2 matter management, documents, notice classification, client interview
- M3 versioned statutory knowledge, legal validity, research
- M4 GST and Income Tax financial investigation
- M5 argument graphs, precedent reasoning, strategy
- M6 appeals, rectification, recovery, stay
- M7 drafting, independent review, approval
- M8 developments monitoring, controlled learning
- M9 advanced learning, hardening, deployment readiness

## Repository audit — what exists at `ac0eeec`

| Area | Implementation | Tests |
| --- | --- | --- |
| Identity and security | Opaque hash sessions, CSRF, login lockout, `auth.py`, `security.py` | `test_auth_and_matters.py`, `test_security.py` |
| Matters and authorization | `matters.py`, `permissions.py`; admin/staff plus owner/contributor/reviewer/viewer | `test_permissions.py` |
| Documents | Immutable versions, exact-hash approvals, storage, quarantine, ClamAV gate | `test_documents_and_audit.py`, `test_uploads_and_extraction.py` |
| Processing | Durable jobs, leases, fencing, backpressure, OCR, metrics | `test_processing_jobs.py`, `test_ocr_and_metrics.py` |
| Legal sources | Governed sources, versions, review, passages, FTS, citations | `test_legal_sources.py`, `test_migrations.py` |
| Corpus | CGST Act 757 passages, IGST Act 113, CGST Rules 774 (187 anchors) | `verify_cgst_rules.py` |
| Retrieval | PostgreSQL FTS with stored `search_vector`, widening, abstention | `test_retrieval_eval.py`, `benchmark_retrieval.py` |
| Vectors | pgvector table, HNSW, RRF; no embedding model approved | `test_vector_store.py`, `verify_pgvector.py` |
| Answers | Extractive claims with exact quotes; separate `verify_answer` | `test_answers.py` |
| Models | NVIDIA NIM registry, six catalogue-verified, all disabled | `test_nim_models.py`, `test_nim.py` |
| Practice | Catalogue, issue keywords, feedback validation, training gate | `test_professional.py` |
| Methodology | Baseline v1.0, loader, verification queue, boundaries | `test_methodology.py` |
| UI | Login, dashboard, matters, documents, legal research, light/dark | `App.test.tsx` |

Totals: 7 backend tables groups (18 tables), 2 API routers for practice, 133 tests before
this batch, 90% coverage, 1633 searchable passages, 49-case retrieval benchmark.

## Part I — reasoning philosophy

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 3 | Structured 20-step investigation, never answer-first | Partial | Baseline records the 20 steps, fact classes and gates; no matter-level engine enforces them | M2 |
| 4 | Legal validity before merits | Missing | Only citation and version checks exist; no jurisdiction, competence, service or natural-justice evaluator | M3 |
| 5 | Temporal legal intelligence and versioned law | Partial | `legal_versions.py` selects current or historical versions and `as_on` search works; no amendment timeline for the Income-tax Act | M3 |

## Part II — GST intelligence

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 6 | GSTR-1/3B/2A/2B/9/9C, ledgers, purchase and sales reconciliation | Partial | `gst_reconciliation.py` (ADRs 0019, 0021): typed records for GSTR-1/3B/9, 2A/2B, sales/purchase registers, invoices, notes, amendments, ledger, e-way bill and payment; duplicate detection, invoice and GSTR-2A/2B/ITC-claimed comparison, credit/debit note linking, period and annual total comparison, demand analysis, workspace UI and audit; no PDF/CSV ingestion, no 9C or ledger parsing, and several Priority 2 edge cases still open | M4 |
| 7 | Clerical error and revenue-impact analysis | Partial | Same-total tax-head mismatch and period shifts are classified as clerical candidates or timing with zero impact; amount differences and missing records carry a separate potential revenue impact; a demand is split into duplicate, matched and unmatched parts and never declared correct or admitted | M4 |
| 8 | GST notice intelligence (ASMT, DRC, scrutiny, detention, recovery) | Missing | Documents are stored but no notice parser or classification | M2 |
| 9 | ITC investigation engine | Partial | One practice issue category with keyword match; no eligibility computation | M4 |
| 10 | Blocked credit under s. 17(5) | Partial | Practice pointer only; no expenditure classification | M4 |
| 11 | Supplier amendment lineage | Partial | A supplier amendment links to its original invoice; both periods and recipient records stay referenced and the Rs 100 to Rs 2 regression scenario reports a Rs 98 difference without deciding entitlement | M4 |
| 12 | E-way bill and goods-movement disputes | Partial | Practice workflow only; no correlation of trip records | M4 |
| 13 | GST appeal intelligence | Partial | Practice workflow and s. 107 pointer; no draft generation or pre-deposit arithmetic | M6 |

## Part III — Income Tax intelligence

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 14 | Notice classification across 139(9) to 148A and 154 | Missing | No classifier, no Income-tax corpus | M2/M3 |
| 15 | Financial investigation and reconciliation | Partial | Staff-entered decimal reconciliation items with per-period demand/disputed totals and admitted always `0.00`, the deterministic GST engine with a browser workspace, staff observations and non-admitting advocate reviews (`liability_admitted=false`); no bank statement ingestion or Income Tax classification yet | M4 |
| 16 | Scrutiny investigation | Missing | Depends on 14 and 15 | M4 |
| 17 | Reassessment validity | Missing | Claim recorded in the verification queue only | M6 |
| 18 | Best-judgment and ex parte proceedings | Missing | No service-history or hardship analysis | M6 |
| 19 | Two appeal workflows (no participation; submissions ignored) | Missing | No reply-to-order comparison | M6 |
| 20 | Rectification and alternative remedies | Partial | A verification item records the "apparent from record" test; no engine | M6 |
| 21 | Liability and admission control | Partial | Nine authorization boundaries stored; document approvals exist; no demand admission model | M7 |
| 22 | Tax, interest and penalty analysed separately | Missing | No computation | M4 |
| 23 | NRI tax intelligence | Missing | Claim recorded in the verification queue only | M4 |

## Part IV — recovery, stay and higher appeals

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 24 | Recovery and stay intelligence | Missing | No demand, attachment or stay model; no hardcoded 20% rule exists (good) | M6 |
| 25 | Early fixation engine | Missing | Depends on 24 | M6 |
| 26 | Forum-specific higher appeals | Missing | No forum registry | M6 |
| 27 | Tribunal stay | Missing | Depends on 26 | M6 |

## Part V — research and reasoning

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 28 | Authoritative knowledge engine with versions and treatment | Partial | Statutes and Rules are governed, hash-pinned and reviewed; judgment records can be registered against a governed source but the corpus is empty and no circular or notification source exists | M3 |
| 29 | Structured precedent reasoning (facts, ratio, treatment) | Partial | `JudicialDecision` records court, bench, date, questions, ratio, material facts and append-only treatments against a governed judgment source and exact version; manual and official-host acquisition now preserve the PDF hash, paragraphs and provenance, but the corpus remains unreviewed and there is no similarity model | M5 |
| 30 | Favourable and adverse authority analysis | Partial | `AuthorityAssessment` records role, binding state, similar/differing material facts, statutory version and passage support; adverse or distinguishable requires the differing facts, confirming needs professional authority, and grounds show supporting and adverse counts together; `misleading_hits_at_10` still measures retrieval | M5 |
| 31 | Bona fide intention and mens rea | Partial | Verification item only; no provision-specific test | M5 |
| 32 | Legal argument graph (fact → evidence → issue → provision → authority → relief) | Partial | Relational graph in `reasoning.py`: legal issue → statutory condition (5 states, version-checked) → governed authority link → argument/counterargument (potential/verified/advocate-approved) → ground detail → remedy; no graph database | M5 |
| 33 | Developments monitoring and case impact | Missing | No source monitor | M8 |

## Part VI — drafting and review

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 34 | Interconnected 11-part drafting structure | Implemented (deterministic skeletons) | `drafting.py` builds connected paragraphs from reviewed facts, evidence, issues, verified provisions/authorities, adverse-authority analysis and remedies with the exact 8-step chain; blockers replace unresolved law; ADR 0030 | M7 |
| 35 | Document generation with placeholders | Implemented (governed drafts) | Primary and component templates produce paragraph-level drafts with finding/evidence/authority links; append-only hashed revisions; nothing is filed or sent | M7 |
| 36 | Independent review that challenges the draft | Partial | Exact-version advocate approval, staff comments, advocate corrections, blocker enforcement and source-change invalidation exist; independent statutory/temporal review is still missing | M7 |

## Part VII — workflow and roles

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 37 | Staff investigation checklist | Partial | Checklist API, workflow screen and staff observation/conclusion statement kinds exist; no single staff workspace yet | M2 |
| 38 | Client interview system | Partial | Matter-scoped sessions, versioned GST and Income Tax questionnaires, immutable statements, corrections with reasons, exact-version evidence links and audit; no interview screen yet | M2 |
| 39 | AI investigation after staff preparation | Partial | Retrieval and extractive answers; no consistency or reconciliation pass | M4 |
| 40 | Advocate discussion workspace | Partial | Document panel, research UI and approvals; no issue-by-issue decisions | M7 |
| 41 | Configurable 19-stage lifecycle with returns to earlier stages | Partial | Stage, audited transitions, prerequisite gates, reasoned returns and exceptions, plus a workflow screen; stages fixed to the baseline order | M2 |
| 42 | Role-based access, least privilege | Partial | Server-side deny-by-default matrix, workflow actions and stage limits for staff; no MFA-gated admin | M2 |

## Part VIII — AI architecture and learning

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 43 | Hybrid intelligence: hybrid retrieval, graphs, deterministic rules | Partial | Lexical retrieval plus pgvector storage and RRF verified; no embeddings, no graph, no rule engine | M4/M5 |
| 44 | Documented ML research with baselines | Partial | Registry and fail-closed gate; no experiment record | M9 |
| 45 | Advocate feedback learning | Partial | Catalogue, validation and a closed gate (0 approved, 0 feedback); no feedback store | M8 |
| 46 | Learning from case outcomes | Missing | No outcome record | M8 |
| 47 | NIM-first provider architecture with routing and limits | Partial | Two adapters, six registered models, all disabled; health checks, revision tracking, timeouts, bounded retries, token and cost budgets and contract validation are implemented; no routing, live authorization or usage monitor | M9 |

## Part IX — security and privacy

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 48 | Authentication, MFA, encryption, audit, retention, tenant isolation | Partial | Sessions, CSRF, lockout, audit ledger, quarantine, least privilege; no MFA, no encryption at rest, no retention policy | M9 |
| 49 | AI guardrails against injection and cross-matter leakage | Partial | `guard.py` policy and tests; documents are untrusted; no live model to attack yet | M9 |
| 50 | Mandatory human authorization for consequential acts | Partial | Nine boundaries stored and non-executable; document approval and checklist-bound workflow approvals exist; approval now needs explicit professional authority, not matter ownership | M7 |

## Part X — interface

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 51 | Professional workspaces, light/dark, evidence and risk indicators | Partial | Added Report and Drafting workspaces with annexure tab, blockers, hashes and role gates; light/dark; browser-checked at 1440 px and 390 px with no horizontal overflow; learning screen still missing | M2/M7 |
| 52 | Matter workspace with source-level traceability | Implemented (report and drafts) | Report traceability maps findings to exact document versions/pages and governed authority passages; draft paragraphs carry finding/evidence/authority ids; browser navigation verified | M2 |

## Part XI — delivery and quality

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 53 | Milestone-based delivery with documented deviations | Implemented | This matrix and `project-progress.md` | continuous |
| 54 | Unit, integration, API, authz, migration, financial, parsing, retrieval, citation, temporal, injection, isolation tests | Partial | Backend tests and PostgreSQL verifier, including cross-matter isolation, statement immutability, evidence integrity, unauthorized approval, authority-grant regression, nine-dimension argument verification, narrow approval invalidation, governed authority, validity, exact-decimal GST reconciliation with overlap and duplicate-allegation regressions, judgment hash/provenance and review-queue tests, Income Tax Rs 50 lakh/Rs 8 lakh scenario, NIM budget/retry tests, five real PostgreSQL concurrency tests and the two advocate-derived scenarios; temporal suite still missing | M4 |
| 55 | 18 legal scenario evaluations with ten metrics | Partial | Only retrieval is measured (49 cases, 8 metrics); no scenario evaluation set | M5 |
| 56 | Architecture, schema, API, security, limitations, requirements record | Partial | ADRs, progress log, baseline; no schema or API reference | M9 |

## Part XII — legal verification

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 57 | Verify practitioner claims before encoding law | Implemented as a control | 13 claims sit in the queue at `unverified`; a claim cannot become `verified` without a governed source reference | M3 |
| 58 | Decision support with explicit uncertainty; no outcome guarantees | Partial | Answers carry limitations and abstain; no strategy or probability output exists (good) | M7 |

## Next bounded slices, in dependency order

1. **M2e** — professional draft workspace: approved facts and grounds only, with an
   adverse-authority slot that must be answered before a draft can be marked complete.
2. **M3a** — temporal rules: version interval table, `as_on` enforcement in answer and draft
   paths, and a temporal test suite against pinned versions.
3. **M4b** — Income Tax bank statement foundation: CSV import with row traceability,
   deterministic categorisation, own-account and reversal matching, no narrations invented.
4. **M6a** — annexure generation from a transaction bundle, with page numbering checked against
   the exact versions.

Rules that hold for every slice: PostgreSQL authoritative, no paid service, no external
transmission, no model training, advocate approval before any external act.

## Part XIII — financial investigation programme (16 December 2026)

| § | Requirement | State | Evidence or gap | Milestone |
| --- | --- | --- | --- | --- |
| 59 | Financial integrity review | Implemented | ADR 0026; duplicate identity, confirmed vs suspected, GSTIN candidate match, overlap-aware exposure, candidate vs verified Income Tax classification, balances, missing periods, own-account pairing; regressions | M4 |
| 60 | Income Tax workspace | Implemented (API + UI) | Runs/notes, scenario, day book, narrations, classifications, balances, cash flow, unexplained report, questions, observations, advocate corrections, inspection, CSV export; browser-verified | M2/M4 |
| 61 | Financial import foundation | Implemented (CSV/XLSX API + bank UI) | Required mapping, validation, preview, rejects, duplicates, original preservation, SHA confirmation, audit history; return adapters backend-only, PDF OCR placeholder | M4 |
| 62 | GST workspace edge cases | Implemented | Payments, ITC reversals, amendment lineage, cancelled invoice, GSTIN candidates, overlaps, unallocated differences; browser-verified | M2 |
| 63 | Judicial knowledge import workspace | Implemented (API + UI) | Upload/fetch/queue/review/inspection, SSRF resolved-address checks, scanner quarantine path; no authentic judgment acquired | M3 |
| 64 | NIM configuration and evaluation | Controlled readiness | Admin config, secret never returned, emergency disable, approved-model gate, synthetic evaluation script; live inference blocked | M5 |
| 65 | Integrated report, drafting readiness, learning foundation | Implemented (UI + backend foundations) | Hashed 15-section report with evidence/authority traceability and point-wise reviews; deterministic drafting and annexure workspaces with exact-hash approval and invalidation; learning capture with authorization/anonymization; no training | M6/M7 |
| 66 | PostgreSQL verification and security hardening | Implemented | PostgreSQL 17.12 + pgvector verification, single head 0022, concurrency locking, quarantine gates, redirect SSRF checks, import limits and formula guards; ADR 0029 | M4 |
| 67 | Professional drafting methodology and annexure engine | Implemented (deterministic) | Papa baseline chain enforced in draft paragraphs; stable annexure references, chronology ordering, evidence authority levels, missing/contradicted documents and reviewer decisions; no generative draft or filing | M7 |
| 68 | NIM retrieval evaluation and governed learning | Controlled readiness | 13 synthetic cases across 12 categories with abstention/citation/conclusion checks; learning categories and authorization/anonymization gates; no live inference or training | M8/M9 |
| 69 | NVIDIA trial capability verification | Verified (synthetic/public) | Live probe of 33 listed models; text, synthetic image OCR, JSON schema, reasoning low/none, embed-1b 2048 and embed-8b 4096; 13 requests, 643 tokens; 404s recorded; no raw reasoning stored; ADR 0031 | M5 |
| 70 | Deterministic AI privacy gateway | Implemented | PAN/GSTIN/Aadhaar/bank/email/phone/address/name/business/financial ID detection, matter-scoped encrypted mappings, fail-closed Guard policy across inference/JSON/vision/embedding; confidential/restricted external ops denied; ADR 0031 | M5 |
| 71 | Governed model selection matrix | Recorded | `data/evaluation/model_selection_matrix.json`; Super VL and embed-1b opt-in for trial; Ultra/Lightning/embed-8b/translate disabled; legacy embed and safety guard 404 unsupported; no external PII API | M5 |
| 72 | Semantic and hybrid retrieval with versioned embeddings | Implemented (opt-in) | `legal_passage_embeddings_v2` native `vector(2048)` + halfvec expression HNSW; model fingerprint/hash; synthetic benchmark lexical MRR 0.7917 vs semantic 0.9615 vs hybrid 0.9038, misleading hits 6 vs 9 vs 9; lexical stays default; threshold 0.25 calibration; ADR 0032 | M3/M4/M8 |
| 73 | Evidence-grounded answer boundary and notice intelligence | Implemented (backend) | FACT→REMEDY structured boundary with independent citation verification and abstention; deterministic GST/Income Tax notice classification, date/section/amount extraction, prior-submission comparison, limitation review flagged not calculated; no invalidity declaration; ADR 0032 | M6 |
| 74 | Controlled AI drafting assistance | Implemented (API + UI suggestion only) | Public/synthetic trial only; confidential/restricted refused before network; blocked drafts refused; protected numbers/citations/names checked; suggestion-only not applied; exact-version approval unchanged; browser-verified refusal path | M7 |
| 75 | Advanced ML research programme preservation | Preserved (no training) | Constitution expanded with supervised/unsupervised/ranking/LoRA/neuro-symbolic/GNN/RL/Bayesian/conformal/calibration research areas; reproducible baselines and consent/anonymization/reviewer gates; no training on confidential matters | M9 |
| 76 | Live synthetic end-to-end inference verification | Verified (trial, synthetic only) | Real NIM provider through Super VL, privacy gateway, grounded boundary and drafting assist; 1 request, 241 prompt/119 completion tokens; structured validation, sanitization/restoration, preservation checks, refusal before network, timeout/error, exact citation, proposition rejection and abstention; browser positive test confirmed suggestion-only result; ADR 0033 | M5/M7 |
| 77 | Privacy gateway security review and classification provenance | Implemented/tested | POST-only grounded contract, audited classification approval provenance via migration 0024, NFKC/separator fail-closed checks, public-legal identifier refusal, strict matter-scoped restore, vision metadata/active-content checks; image pixel identifiers documented limitation; external confidential processing disabled; ADR 0033 | M5 |
| 78 | Governed statutory corpus reconciliation and acquisition queue | Reconciled / queued | Actual registry: 3 sources, 1,633 passages, originals present, zero professional reviews; missing UP GST, IGST Rules, notifications/circulars and Income Tax queued in `data/legal_sources/acquisition_queue.json`; no duplicate ingestion | M3 |
| 79 | Authentic judicial acquisition queue | Queued (no judgments stored) | Ten research categories with official portals and required provenance fields in `data/legal_sources/judgments/acquisition_queue.json`; no fabricated cases or holdings | M3 |
| 80 | Expanded dev/held-out synthetic retrieval benchmark | Evaluated (lexical remains default) | 33 synthetic passages, 26 queries (14 dev, 12 held-out), 59 embedding requests; held-out misleading-authority hits at 10: lexical 6, semantic 8, hybrid 8, a critical failure; lexical stays default; ADR 0033 | M8 |
| 81 | Grounded legal answer workspace | Implemented (UI integrated) | Report-embedded workspace with matter-scoped context, exact passages, authorities, temporal/jurisdiction, evidence, missing information, uncertainty/abstention, proposition rejection and advocate review; linked to drafting; no generic chatbot | M6/M7 |
| 82 | Professional evaluation scenarios and scoring | Prepared for advocate review | Six synthetic scenarios (GST reconciliation, supplier amendment, Income Tax bank credit, notice validity, procedural objections, reply/appeal drafting) with 100-point rubric, critical failures and review gates; training disabled | M7/M9 |
| 83 | Deterministic applicability labels and rule-based ranking | Implemented (evaluated) | `applicability.py` deterministic metadata/concept rules with soft and hard labels; adverse authorities labelled and kept visible; grounded answers carry per-passage labels and adverse/arguably blockers; synthetic v2 benchmark (33 passages, 26 queries): dev/held-out recall@10 1.0 lexical and ranked, misleading hits dev 5→0, held-out 7→0; lexical stays default; ADR 0034 | M3/M4/M8 |
| 84 | Governed draft and annexure export | Implemented (API + UI) | Preview or approved DOCX/PDF generation without external libraries; approved export requires current, un-invalidated advocate-approved revision (409 otherwise); previews carry UNAPPROVED INTERNAL PREVIEW banner; audit event per export; ADR 0034 | M6/M7 |
| 85 | Professional evaluation workspace API | Implemented (backend) | Ten weighted criteria scored 0–10 (total 100), three critical criteria fail below 7, point corrections, explanation, separated experience/learning/law notes; `training_triggered` always false; professional authority required; ADR 0034 | M7/M9 |
| 86 | Audit hash chain, MFA, session revocation and retention | Implemented (API + migration 0025) | Append-only audit `previous_hash`/`entry_hash` with integrity endpoint; TOTP MFA setup/confirm/disable with encrypted secret; revoke-other-sessions; per-matter retention policy and approved purge; ADR 0034 | M4/M5 |
| 87 | Legal review queue, passage correction and version supersession | Implemented (API + migration 0025) | Reviewer-gated queue; passage correction preserves original text and hash, resets review to pending; supersession marks old version superseded, withdraws old approval and starts replacement pending; append-only review history; ADR 0034 | M3 |
| 88 | Full synthetic GST workflow and downstream staleness | Implemented/tested | End-to-end HTTP test from upload through allegation, interview, reconciliation, grounded answer, findings, authorities, report reviews, checklist, stage change, zero-blocker draft approval, stale export 409, late-evidence invalidation, independent review and viewer denial; report hash binds evidence/authority traceability so late evidence stales point reviews | M1–M7 |
| 89 | Hardening review: MFA CSRF, revoke-others and audit-chain limits | Implemented/tested | MFA setup requires CSRF and DI settings; decrypt failure returns 503; revoke-others keeps current session; audit integrity reports `database_hash_chain_only`, unchained count and DBA chain-rewrite/non-anchoring limits; admin-only retention purge tested; ADR 0035 | M4/M5 |
| 90 | Competitive benchmark framework and draft seed | Framework only (no results) | `competitive_eval.py` validates split/family separation, blinded score aggregation, equalized paired bootstrap uncertainty and no-superiority interpretation; 13 draft dev questions in `competitive_benchmark_questions.json` are unreviewed and contain no reference answers; Taxonation.ai arm absent; ADR 0035 | M8/M9 |
| 91 | Governed legal acquisition programme and review queue design | Queued | Prioritized official portal programme `acquisition_programme.json` with provenance, manual import queue states and Papa review workflow; zero authentic judgments and no automatic legal approval; ADR 0035 | M3 |
| 92 | Harder retrieval applicability cases | Implemented/tested (synthetic) | 11 synthetic metadata cases cover superseded/out-of-period, jurisdiction, proceeding, off-point section, proviso, concept mismatch, weak facts, unreviewed and adverse-but-relevant authority; adverse and review-pending reasons explicit; adverse remains visible and ranks ahead of hard-ineligible; ADR 0035 | M3/M4 |
| 93 | Learning-to-rank experiment framework | Framework only (training blocked) | Deterministic feature baseline and metrics; judged-dataset validation rejects unreviewed labels and family leakage; owner/50-pair/held-out gates block training; `ltr_framework_status.json` records blocked with 0 reviewed pairs; ADR 0035 | M8/M9 |
| 94 | Contrastive/transfer research governance | Framework/docs only (no training) | Dataset-card, model-card and promotion gates; case/document family leakage separation; licence/architecture review required for legal encoders; no paid GPU or training; ADR 0035 | M8/M9 |
| 95 | Independent layered legal verifier | Implemented (module/tested) | Deterministic checks for facts, amounts, citation identity, exact quote, version hash/status, jurisdiction, professional review, exceptions, contradictions, admissions and remedy predicates; unresolved claims withheld; adverse authorities preserved; not yet wired into every API response; ADR 0035 | M6/M7 |
| 96 | Active learning and uncertainty calibration foundation | Implemented (module/tested) | Priority selection for low confidence, conflict, disagreement, unsupported conclusions and poor drafting; consent/anonymization/provenance/owner gates; Brier/ECE/selective curves with conformal minimum 200 samples; no case-win certainty claims; ADR 0035 | M8/M9 |
| 97 | Model intelligence evaluation plan | Plan only (not run) | Selective plan for Super VL, Ultra, Lightning and Embed 1B/8B with fidelity, schema, verification, abstention, latency/token metrics and promotion gates; no new live inference, cascade or automatic largest-model selection; ADR 0035 | M5/M9 |
| 98 | Priority 0 frontend regression tests | Implemented/tested | 8 tests cover preview/approved draft and annexure export payloads, invalidated approval display, viewer hidden controls, exact passage correction hash and version supersession, professional evaluation scoring, grounded workspace boundary and owner-without-authority approval denial | M6/M7 |
| 99 | Independent verifier API integration | Implemented/tested | `verification_integration.py` re-verifies grounded passages, draft revisions and structured claims; exact quote/citation/version/jurisdiction/review checks; unresolved legal claims withheld and block draft approval and approved export; binding hash in snapshot/audit; source change invalidates; ADR 0036 | M6/M7 |
| 100 | Operational active learning workspace | Implemented/tested | Matter-scoped review queue from findings, authority links, bundle contradictions, drafting corrections, argument gaps and professional evaluation feedback; professional-authority decisions record provenance/consent/anonymization/eligibility in `LearningExample`; `training_eligible` false without owner approval; never trains; report workspace card; ADR 0036 | M8/M9 |
| 101 | Reproducible benchmark runner | Executed (dev-only) | Local lexical, applicability-ranked and verifier-guided arms ran on migrated dev copy (13 questions/1,633 passages); semantic/hybrid unavailable without local embedder/pgvector; authorized Taxonation arm not run; no legal-correctness claim; output `data/evaluation/legal_benchmark_report.json`; ADR 0036 | M5/M9 |
| 102 | LTR/research readiness runner | Status and synthetic smoke executed | Curated relevance records connected to LTR shape as non-professional labels; deterministic baseline runs on curated dev records; supervised LTR/contrastive/transfer/NER/passage classification blocked; synthetic smoke labelled non-performance; output `data/evaluation/research_pipeline_status.json`; ADR 0036 | M8/M9 |
| 103 | Lawful source acquisition execution | Partially blocked | Official India Code returned HTML challenge and incometaxindia.gov.in HTTP 403; no bypass; existing 3 authentic local sources remain pending professional review; exact manual acquisition requests recorded in `data/legal_sources/manual_acquisition_requests.json`; no new document claimed | M4/M9 |
| 104 | PostgreSQL and browser verification for integration slice | Verified with disclosed browser limitation | WSL PostgreSQL 17 reachable at 127.0.0.1:55433 while distro kept open: migration verifier passed (single head `20261217_0025`, clean downgrade/re-upgrade, constraints, FTS) and 5 real concurrency tests passed. Browser: logged in, opened matter GST/2026/0142, Report showed independent verifier card with blocked approval and governed active-learning queue; direct preview pointer/key clicks delivered no trusted events, so login/submission/navigation used DOM-triggered actions; full pointer/keyboard interaction remains unverified and covered by Vitest | M6/M7 |
| 105 | Benchmark abstention root-cause fix and deterministic query planning | Implemented/evaluated | Expanded scaffolding removal, legal synonyms, phrase-concept bonuses, IDF-weighted bounded OR widening, coverage/group gate and explicit missing-corpus-domain abstention; dev lexical abstention 1.0→0.1538, coverage 0→0.8462; 2 remaining abstentions are missing Income Tax corpus; independent verifier unchanged; ADR 0037 | M3/M5/M8 |
| 106 | Citation identity for lettered rules, schedules and multi-paragraph anchors | Fixed/tested | `verify_citation` canonicalizes/anchors CGST Rules suffixes (138D, 144A) and CGST Act schedules; source/version/anchor identity accepts later paragraphs; grounded citation identity rate 1.0 on answer-bearing dev questions; no claim approval weakened; ADR 0037 | M3/M5 |
| 107 | Stage-level benchmark diagnostics and honest metrics | Implemented/evaluated | Per-run stages, failure categories, weighted coverage diagnostics, misleading fraction and count, citation identity vs approved-claim coverage, adverse coverage explicitly unmeasured without labels; v2 report `data/evaluation/legal_benchmark_report_v2.json`; ADR 0037 | M8 |
| 108 | Applicability-aware grounded-answer reranking | Implemented/evaluated | Grounded answers retrieve a bounded candidate pool and rerank with deterministic applicability rules; verifier misleading fraction 0.1538→0.0923 on dev; claims still withheld for pending review; ADR 0037 | M3/M5/M6 |
| 109 | Advocate-methodology synthetic pilot with templates | Prepared (pending professional review) | 24 questions (12 dev, 12 held-out; disjoint families) with reference-answer templates, required metrics and abstention rules in `data/evaluation/advocate_methodology_pilot_v1.json`; no answer/score fabricated; held-out unused for tuning | M8/M9 |
| 110 | Complete page-level processing manifest and matter understanding | Implemented/verified | `matter_understanding.py`; every version/page listed including available-without-pages, unreadable/uncertain OCR, status, confidence, evidence refs, unresolved problems; local deterministic extraction; no external model; tests `test_matter_understanding.py`; ADR 0038 | M2/M4 |
| 111 | Progressive 12-point case brief with provenance separation | Implemented/verified | `/matters/{id}/case-brief` returns concise overview + expandable details; separates departmental allegation, client fact, documentary evidence, verified fact, staff observation, AI hypothesis, advocate-approved conclusion; page refs preserved; tests | M2/M7 |
| 112 | GST and Income Tax procedural branches and remedy assessment | Implemented/verified | `appeal_intelligence.py`; branches per regime (GST, income_tax_1961, income_tax_2025); remedy assessment never auto-selected; advocate decision needs authority; migration 0026; tests | M6 |
| 113 | Delay-condonation investigation with calendar dates | Implemented/verified | Records order/communication/filing dates, calendar delay days, reasons, evidence, affidavit facts, missing information; no invented cause; limitation not_concluded; tests | M6 |
| 114 | Pre-deposit investigation with exact Decimal and blocked rate | Implemented/verified | Exact component records by tax head (CGST/SGST/UTGST/IGST/cess/tax/interest/penalty); totals exact; calculation always blocked with named missing authority until verified; tests | M4/M6 |
| 115 | Editable draft workspace, section locks, regeneration, comparison and supersession | Implemented/verified | `drafting_workspace.py`; edits create new revision; approved superseded; old approved export 409; locks block edit/regenerate; compare endpoint; returned_to_staff; tests `test_draft_workspace_and_consistency.py` | M7 |
| 116 | Cross-paragraph consistency verifier and negative regression tests | Implemented/verified | `draft_consistency.py` integrated in `verify_draft_revision`: identity, FY/AY, figures vs record, chronology, prayer relief, liability admission, annexure refs; unsupported quote test; tests | M7 |
| 117 | TaxOS integration readiness contract | Documentation only | `docs/taxos-integration-contract.md`; identifiers, idempotency, authorization, privacy, events, errors; no endpoints or TaxOS changes | M9 |
| 118 | Lawful legal source acquisition research | Research recorded; blocked for ingestion | `data/legal_sources/acquisition_research_2026-12-18.json`; official URLs/access/reuse for Income-tax Acts/Rules, UP GST, IGST Rules, CBIC, judgments, open datasets (CC BY 4.0 candidates); no bypass; manual acquisition pending | M4/M9 |
| 119 | Synthetic matter scenario fixtures and negative workflow tests | Implemented | `data/evaluation/synthetic_matter_scenarios_v2.json` (8 synthetic matters); negative tests for invalidation, locks, figures/year, prayer, quote, contradictory evidence | M8 |
| 120 | Matter brief and processing manifest frontend | Implemented (component tested; browser not run) | `MatterBriefPanel.tsx` loads `/case-brief`, `/understanding`, `/processing-manifest`; overview answers, expandable provenance details, unverified extraction label, full page manifest with unreadable pages and unresolved problems visible; local-only flags; 2 Vitest cases; browser not viewed | M6/M7 |
| 121 | GST and Income Tax appeal workspace frontend | Implemented (component tested; browser not run) | `AppealWorkspace.tsx`; explicit regime selector (GST, IT 1961, IT 2025), advisory branches, remedy assessment + versioned advocate decision, delay records, pre-deposit blocked calculation showing missing authority; Income Tax governed-corpus limitation visible; viewer/non-advocate gates shown; browser not viewed | M6/M7 |
| 122 | Evidence-bound draft generation extensions | Implemented/tested | `gst_show_cause_reply` template (16 total); `financial_reconciliation` section from saved GST/Income runs without certifying correctness; blocked paragraphs marked `[UNRESOLVED]`; deterministic path only, no fabricated facts or authorities | M6 |
| 123 | Draft editor connections and point-wise review UI | Implemented (component tested in existing suite) | `DraftingWorkspace.tsx` connects paragraph edit, section lock/unlock, section regenerate, revision compare, paragraph review and `returned_to_staff`; server gates remain authoritative; earlier approval invalidated by new revisions | M6/M7 |
| 124 | Financial consistency extraction hardening | Implemented/tested | `draft_consistency_v2`: detects ₹/Rs./INR prefixed, `5,64,000/-`, two-decimal and keyword-context amounts; excludes dates, section/rule numbers, invoice ids, page numbers, ordinary integers; accepted figures include structured reconciliation JSON; differences are blockers not liability admissions; regression tests | M6 |
| 125 | Point-wise paragraph review persistence | Implemented/verified | `draft_paragraph_reviews` migration `20261219_0027`; review bound to paragraph state hash and revision content hash; stale on paragraph change, invalidated revision or newer revision; stale ignored; current changes_requested/rejected adds verifier approval blocker; staff 403; wrong state 409; SQLite + PostgreSQL verified | M6/M7 |
| 126 | Source access recheck and TaxOS contract sync | Recorded; acquisition still blocked | HEAD-only recheck 2026-12-19: Income Tax host 403, Gazette URL 404, UP GST and CBIC timeout, AWS Open Data registry 200; no download/ingestion/bypass; TaxOS contract synchronized with paragraph reviews, returned_to_staff, new template/section and blocked appeal records; no TaxOS changes | M4/M9 |

| 127 | Controlled hybrid generative drafting pipeline | Implemented/tested (live arm not measured) | `hybrid_generation.py`; alias-only packet with `_binding`; strict JSON schema prompt to `nvidia/nemotron-3.5-super-vl-120b-a12b`; persistent `HybridGenerationRun` migration `20261219_0028`; generate/list/get/reject/apply routes; apply requires verified output, latest revision, unchanged snapshot, no locks; never writes draft directly; tests `test_hybrid_generation.py`; ADR 0040 | M7 |
| 128 | Independent verification of generated submissions | Implemented/tested | Deterministic verifier checks schema, sections, traceable ids, version binding, altered figures/dates/periods, party identity, statute/case/act-year hallucinations, chronology contradictions, admissions, issue coverage, adverse authority, prayer/remedy traceability; max 2 bounded corrections; rejected output preserves draft; 15 defect classes tested | M7 |
| 129 | Relational legal knowledge-graph traversal | Implemented/tested | `legal_graph.py` read-only `/legal-graph` traversal over existing matter/finding/evidence/document/authority/passage/source/assessment relations; adverse and gap reporting; no Neo4j; distinct from Graphify repo graph; tests | M5/M8 |
| 130 | Gated learning-data export for future experiments | Implemented/tested | `learning_export.py` instruction, contrastive and LTR views; gates on training eligibility, consent, anonymization, provenance; confidential excluded by default; override requires approved classification; training never triggered; tests | M8/M9 |
| 131 | Three-arm synthetic drafting evaluation | Implemented; offline measured, hybrid live unmeasured | `scripts/evaluate_hybrid_drafting.py`; 2 synthetic GST packets; deterministic completeness 0.0, retrieval-assisted 1.0, fidelity/citation/financial/issue/contradiction metrics recorded in `hybrid_drafting_report.json`; hybrid arm blocked pending live run; writing quality/legal correctness unmeasured | M8/M9 |
| 132 | Hybrid checkpoint limits | Recorded | Frontend panel, browser workflows, live hybrid measurement, AWS Open Data candidate record and CI dispatch unfinished; full PG/concurrency and frontend checks not rerun in checkpoint; no merge/deploy/TaxOS/training/filing | M8/M9 |
