# BlackCoat V2 project progress

Updated: 2026-12-13
Branch: `feat/m1-application-foundation`
Remote base: `215cab2` (pushed). This batch is committed on top.

## Completed and verified (earlier batches)

- Milestone 0 remote CI proof; valid Application CI on `main` with SHA-pinned actions.
- Hash-locked `requirements-dev.lock` and exact `frontend/package.json`.
- Opaque hash-stored sessions, CSRF, login lockout, matter-level authorization, immutable
  document versions, audit ledger, disabled-by-default NVIDIA NIM adapter.
- `952789a`: action-level matter permissions and the document-scoped audit timeline.
- `a0f871c`: document screens, version history and exact-version approvals.
- `27be4fe`: secure ingestion, page extraction, storage and cache abstraction, PostgreSQL
  migration verification and browser review.
- `215cab2`: durable PostgreSQL jobs, ClamAV gate, fail-closed processing and polling UI.

## Current batch — bounded infrastructure and governed GST sources

### OCR

- `backend/blackcoat/ocr.py`: Tesseract TSV parsing, bounded DPI and pixel count, per-page
  timeout, `eng+hin`, page-level confidence.
- Only pages under `ocr_min_chars` are OCRed; at most `ocr_max_pages_per_job` per document.
- Pages record `extraction_method`, engine, confidence, `uncertain` and `verified`. OCR text
  is never written as verified. A page is uncertain when confidence is below the threshold
  or OCR fails.
- Missing Tesseract or language data is a retryable configuration error; the file stays
  quarantined.
- Real Tesseract 5.5.3 at `C:/tmp/Tesseract-OCR` verified with `eng`, `hin` and `osd`;
  `scripts/verify_ocr.py` returned confidence 95.93 on a synthetic Hindi and English image.

### Worker safety and observability

- Jobs carry a monotonic `fence`. The worker locks the job and checks worker id, fence and
  lease before every write. A stale worker cannot overwrite a newer lease.
- Expired leases are recovered; the concurrent claim test still uses
  `FOR UPDATE SKIP LOCKED`.
- Upload applies backpressure from the authoritative pending/running count
  (`max_pending_jobs`, default 1000) and returns 503 with `Retry-After`.
- `backend/blackcoat/metrics.py` exposes Prometheus text metrics on a loopback-only port:
  claimed/completed/failed counters, bounded duration quantiles and queue gauges.
- `scripts/processing_worker.py --metrics-port 9101` passed `/healthz` and `/metrics`
  against the real database.

### Real ClamAV and Redis verification

- ClamAV 1.5.5 portable daemon on `127.0.0.1:3310` with a custom EICAR signature.
  `scripts/verify_clamav.py` passed both a clean payload and the EICAR fixture; the fixture
  was identified as `Eicar-Test-Signature.UNOFFICIAL`.
- Unit and integration tests cover scanner outage (retry, file stays quarantined), daemon
  detection failure (fail closed), malware (terminal rejection), and rejected files never
  becoming downloadable.
- Redis 5.0.14.1 on `127.0.0.1:6380`. `scripts/verify_redis.py` passed TTL expiry, explicit
  invalidation, 500 concurrent atomic increments, matter/user key isolation and outage
  behaviour (throttling fails open only; authorization never depends on Redis).
- Redis Cluster readiness is retained in the key design and configuration; no cluster is
  provisioned.

### Governed legal sources (Priority 2)

- `LegalSource`, `LegalSourceVersion` and `LegalPassage` with migration
  `20261212_0008_legal_sources`.
- Immutable versions record SHA-256, storage key, retrieval and effective dates,
  acquisition method, supersession, source verification and separate professional review.
- `backend/blackcoat/citations.py`: deterministic canonical citation identity and section
  resolution. A verified Act source resolves `s. 9` to the `section:9` passage. A missing
  section returns `citation_not_found_in_source`; a missing or unverified source returns
  `not_found` or `source_unverified`.
- `backend/blackcoat/retrieval.py`: PostgreSQL English FTS with a GIN index and rank
  ordering; SQLite fallback for development. Only source-verified, non-rejected versions
  are searchable.
- `backend/blackcoat/legal_sources.py`: list, detail, passage search and citation verify
  endpoints under `/api/v1/legal`.
- Official India Code CGST Act, 2017 PDF (1.21 MB, 131 pages) pinned by SHA-256
  `c4dbd51f0355360e63d8a25560547f9e7e00b3af349d8666265ab60b4610cf24`.
  `scripts/ingest_cgst.py` verifies the hash, stores the original, and ingests **757
  passages covering all 174 sections**. The running API returned `verified` for
  `CGST Act 2017 s. 9` with page and passage provenance.
- Licence status is `official_publication_review_pending`, `reuse_allowed` false, and
  professional review is `pending`. Source authenticity is not legal applicability.

### Documentation

- ADR 0007: bounded OCR, worker fencing and backpressure.
- ADR 0008: encrypted storage and backup/restore evaluation (not implemented).
- ADR 0009: governed source registry, versioning and PostgreSQL FTS.

## Test results (local)

Environment: Windows, Python 3.12.10, Node 24.19.0, Tesseract 5.5.3, ClamAV 1.5.5,
Redis 5.0.14.1, PostgreSQL 17.6 (portable, port 55432).

- Backend: 90 tests pass; coverage 91% (85% gate); ruff check and format clean.
- Frontend: lint, typecheck, 11 Vitest tests and production build pass.
- PostgreSQL verifier passed: 13 tables, no schema drift, downgrade to base, second
  upgrade, all constraints/indexes, OCR and fence columns, duplicate/FK checks, concurrent
  claims (`j1`, `j2`), FTS query returning the seeded passage and the GIN index present.
- SQLite migration test passes from base through 0008.

## Not verified

- Full ClamAV production signature database. The live daemon used only the custom EICAR
  signature, which proves the protocol and fail-closed path, not production malware recall.
- Sustained parallel worker throughput and real queue saturation. Atomic claims, fencing
  and backpressure returns are tested; load is not benchmarked.
- Redis Cluster failover; only a standalone instance is provisioned.
- Encrypted storage, backup and restoration drills. ADR 0008 defines the plan only.
- Browser review of OCR pages and the legal APIs. The API was exercised with authenticated
  requests; no new legal UI was added.
- Remote GitHub Actions for this batch (no Actions access in this session).

## Known limitations and outstanding risks

- Local unencrypted storage only; S3/MinIO remains a fail-closed stub.
- Legal source is hash-verified but professionally unreviewed. Answers must not present it
  as legal advice or a verified interpretation.
- Only one source (CGST Act) is ingested. IGST, SGST, rules, circulars and judgments remain.
- PostgreSQL FTS is lexical; no embeddings or semantic ranking yet.
- Redis is a Windows port for verification, not a production deployment.

## Pending milestones

1. Professional review workflow for source versions and passage-level legal acceptance.
2. Citation-to-answer support checks and retrieval UX over governed passages.
3. Additional authoritative GST sources (IGST, SGST, rules, circulars) with versioning.
4. Encryption at rest, tested backups and a reviewed S3/MinIO adapter.
5. Admin MFA, session management and immutable audit storage.
6. NVIDIA NIM online intelligence behind the provider-independent gateway, with benchmarks.

## Checkpoint — legal integrity, review and research UI

- Source versions now record publication, effective, acquisition and amendment dates, a
  version status, supersession links and exact review metadata. Current search excludes
  superseded versions unless a historical date is requested.
- Version review and passage acceptance use separate `legal_reviewer`/admin permission,
  exact SHA-256 checks, append-only review records, notes, correction reasons and audit
  events. Rejected passages never enter search results.
- Passage extraction now records section, subsection, proviso, explanation and schedule
  units. The CGST rebuild produced 746 passages across all 174 sections and Schedules I–III.
- The official India Code IGST Act, 2017 was added as a second source: SHA-256
  `a4bf7a7a…`, 113 passages, 25 sections, 63 subsections, 8 provisos and 9 explanations.
- A legal research interface was added with full-text and section search, source and review
  filters, `as_on` dates, historical-version control, page references, original-source
  links, citation verification and reviewer controls.
- Backend: 93 tests pass, 91% coverage, ruff clean. Frontend: lint, typecheck, 11 tests and
  production build pass.

## Checkpoint — PostgreSQL verification and measured lexical retrieval

- Migration `0009` was upgraded, downgraded to base and upgraded again on real PostgreSQL
  (15 tables, no drift). The verifier now checks the period, review and provenance columns,
  the review tables and indexes, a superseded duplicate passage and the FTS current-version
  filter. It also reports that the `vector` extension is not available.
- `scripts/verify_legal_api_postgres.py` exercised authenticated legal APIs on PostgreSQL:
  source list and detail, full-text search, `as_of` historical selection, section lookup,
  citation verification, staff refusal on review endpoints, exact-hash review, passage
  acceptance and rejection, review history and audit events. It passed.
- Retrieval was widened and measured. PostgreSQL matches all meaningful words as prefixes,
  ranks with `ts_rank_cd`, then adds partially matching passages ranked with `ts_rank`.
  The SQLite development fallback now requires every word and ranks partial matches by the
  number of matched words.
- `data/legal_sources/retrieval_benchmark.json` holds 25 curated queries with fixed statutory
  anchors. `scripts/benchmark_retrieval.py` reports Recall@K, Precision@K, MRR, nDCG@K and
  latency, and fails when an expectation is missing from the corpus.
- Baseline on real PostgreSQL (859 passages): Recall@10 1.00, Recall@3 0.92, MRR 0.795,
  nDCG@10 0.845, mean latency 203 ms, p95 393 ms.
- `search_with_abstention` returns an explicit `no_matching_passage` or score-floor reason
  and uses exact matches only. Passage hits now carry the source short title and lexical
  score.
- `backend/blackcoat/embeddings.py` registers embedding model identities with revision,
  dimension and status. It fails closed; no embedding exists and no vector database was
  added. ADR 0010 records the measurement, the pgvector gap and the deferred semantic plan.
- The legal research interface was reviewed in a real browser at 1440 px and 390 px.
  Search, passage inspection, citation verification and responsive layout were checked.
  A multi-word search defect in the SQLite development fallback was found and fixed.

## Checkpoint — benchmark design, faster retrieval, pgvector and CGST Rules

- **Benchmark design.** The old Precision@10 of 0.10 was a labelling artefact: each query
  had one relevant passage, so P@10 could not exceed 0.10. The fixture set now has 49 cases:
  multi-relevant cases (several provisions answer one question), misleading-authority cases
  (a plausible but wrong provision, counted separately) and 4 unanswerable cases that measure
  abstention. `judged_precision`, `misleading_hits_at_10` and category recall were added.
- **Retrieval speed.** Migration `0010` stores `legal_passages.search_vector` as a generated
  column with a GIN index. Ranking no longer re-parses candidate rows. Widening excludes exact
  matches in SQL and uses at most six selective words. On 859 passages the same query set went
  from 233.6 ms to 27.7 ms mean (p95 475 -> 53 ms). A ranking probe measured 296-359 ms for the
  expression vector against 1.5-2.3 ms for the stored vector. A three-word budget saved more
  time but lost recall, so it was rejected.
- **Final benchmark** (PostgreSQL 17.6, 1633 passages, 49 queries, 45 answerable): Recall@10
  0.867, judged precision@10 0.867, MRR 0.700, nDCG@10 0.734, 6 misleading authorities in top
  10, mean latency 14.4 ms, p95 28.3 ms. All 4 unanswerable queries abstained; there were no
  false answers. Recall@10 is lower than 1.00 because the new Rules and multi-relevant cases
  are harder; the earlier categories still score 1.00 except the new ones.
- **pgvector.** Official Windows instructions require an `nmake` build against server headers,
  which the portable 17.6 install lacks. pgvector 1.0.0 was installed from the official PGDG apt
  repository on PostgreSQL 17.12 inside the existing WSL Ubuntu (the README's apt route).
  `scripts/verify_pgvector.py` passed: extension version, `legal_passage_embeddings`,
  `vector(1024)`, HNSW cosine index, cosine ordering and RRF. Migration `0011` creates the table
  only where the extension exists; the portable 17.6 cluster still reports `vector: False`.
- **CGST Rules ingested.** CBIC consolidated text as amended up to 2022-01-01, SHA-256
  `9b617a65...`, 774 passages across 187 rule anchors: 161 base rules, 26 inserted rules (for
  example 10A, 31A, 142A) and rule 80 omitted. Anchors are `rule:<n>`; citation `CGST Rules
  2017 r. 36` resolves to `rule:36`. The PDF interleaves an e-way bill annexure whose commodity
  numbering collides with rule numbers; pages 155-161 are skipped by an explicit, reviewed
  range. The dedicated line parser lives in `backend/blackcoat/rules_parser.py` with a pure
  `parse_rule_pages` function and regression tests for annexure restarts, headings without a
  space after the dot, wrapped titles, the four explicit layout hints, inserted-rule suffixes
  and a rejected ambiguous heading (fail closed, never guessed). Rule 80 has no readable
  heading in this PDF and is recorded as an omission, not invented.
  `scripts/verify_cgst_rules.py` checks counts, anchors, inserted rules, page provenance, the
  annexure skip and citation resolution against the pinned document. The CBIC text is a
  convenience copy with no legal force; professional review is pending.
- **NIM model registry.** Six models verified in the official NVIDIA catalogue (two answer, two
  embedding, two rerank). All are `catalog_verified` and disabled; `require_enabled` raises for
  every one. Live inference stays off.
- **Answer boundary.** `answers.py` produces extractive answers whose claims quote exact
  passages. A separate `verify_answer` re-resolves each citation and compares the resolved
  passage id. Tampered citations are reported as unsupported. Endpoints:
  `GET /legal/answers/draft`, `POST /legal/answers/verify`. No generative model runs.
- **Professional practice layer.** Practice workflows, issue categories, drafting guidelines,
  reference examples and feedback channels live in `data/professional/practice_catalog.json`,
  behind `professional.py`. Authority is `professional_experience`; items are never citable as
  law and never appear in statutory retrieval. Feedback requires consent, de-identification and
  an accepted reviewer role. The fine-tuning gate is closed (0 approved items, 0 feedback).
- ADRs 0011 (retrieval performance and pgvector), 0012 (answer and model boundary) and 0013
  (professional practice layer) record these decisions.
- Backend: 133 tests pass, coverage 90% (85% gate), ruff check and format clean. Frontend:
  lint, typecheck, 11 Vitest tests and production build pass. PostgreSQL migration verification
  passed on the portable 17.6 instance (0010 applied, 0011 skipped with a notice) and
  downgrade to base was re-checked. The legal API verification passed on PostgreSQL. pgvector
  verification passed on PostgreSQL 17.12 with extension 1.0.0 (the WSL instance must be
  running; it stops when idle).

## Checkpoint — advocate methodology baseline and requirements traceability

- **Repository audit.** `docs/traceability-matrix.md` maps directive §§3–58 to a state
  (implemented, partial, missing, deferred), the evidence or gap, a milestone and a test
  requirement. It also records the current module, test and corpus inventory. Summary: M1 is
  complete; M2, M3, M4 and M7 have partial foundations; M5, M6, M8 and M9 have no
  implementation. Nothing in the matrix claims more than the code and tests show.
- **Advocate Methodology Baseline v1.0.** `data/professional/advocate_methodology_v1.json`
  records the 2026-12-13 interview with Advocate Subodh Kumar Srivastava: 20 ordered
  investigation steps with dependencies, 7 fact classes, 19 matter stages, 15 review
  dimensions and 9 authorization boundaries. Authority is `professional_experience`; status is
  `draft_pending_advocate_signoff`.
- **Verification queue.** 13 practitioner claims (reassessment limitation and approval,
  provision versions, rectification maintainability, remand powers, additional evidence,
  pre-deposit, administrative stay, tribunal stay, penalty waiver, mens rea, NRI exemptions,
  retrospective applicability) are stored as `unverified`. They block authoritative drafting
  until a governed source and a reviewer settle them. The baseline does not encode them as law.
- **Loader and endpoints.** `backend/blackcoat/methodology.py` fails closed: a reordered or
  missing step, fewer than 20 steps, a dangling dependency, a missing fact class, stage or
  review dimension, a boundary that does not require advocate approval, or a `verified` claim
  without a governed source raises `MethodologyError`. `GET /api/v1/practice/methodology` and
  `GET /api/v1/practice/methodology/verification-queue` are authenticated read-only endpoints.
  No boundary is executable by the AI.
- ADR 0014 records the decision and its limits.
- Backend: 144 tests pass, coverage 91% (85% gate), ruff check and format clean.

## Checkpoint — M2a matter lifecycle and workflow engine

- **Persistent stages.** Migration `0012` adds `matters.stage` (default `notice_received`) and
  `stage_changed_at`, plus three tables: `matter_stage_transitions` (append-only), 
  `matter_checklist_items` and `matter_workflow_approvals`. The 19 stages come from Advocate
  Methodology Baseline v1.0.
- **Controlled transitions.** `backend/blackcoat/workflow.py` derives the transition kind:
  advance to the next stage, return to an earlier stage, or exception that skips stages. A
  return needs a reason and is never blocked by entry prerequisites, so new evidence can always
  reopen work. An exception needs a reason and, for a staff contributor, is refused past the
  preparation stages. Unknown stages, same-stage moves, missing prerequisites and short reasons
  are rejected with explicit status codes.
- **Checklist.** Twenty items derived from the investigation sequence, each with status, evidence,
  reviewer comment, editor and a version used for optimistic concurrency (`expected_version`).
  Staff write status and evidence; only a reviewer can add a review comment or mark an item not
  applicable. A reviewer cannot approve a checklist they edited.
- **Bound approvals.** An approval stores the SHA-256 of the checklist items it relied on. When
  status or evidence changes, the approval reports `stale` and `professional_drafting` cannot be
  entered until a fresh approval exists. Approvals are append-only and audited.
- **Authorization.** New actions: `matter.stage_change`, `checklist.write`, `checklist.review`,
  `workflow.approve`. The matrix stays deny by default; a viewer or outsider can read but not
  act; an outsider gets 404, not 403. Reading the workflow is allowed at every stage, so a stage
  restriction never hides evidence or blocks a deadline.
- **API.** `GET /api/v1/matters/{id}/workflow`, `POST .../transition`,
  `PUT .../checklist/{item_id}`, `POST .../approvals`. Matter views now include `stage`.
- Not built in this slice: the staff workspace screen, client interview, evidence mapping and the
  advocate discussion UI. The workflow is backend-only and was not inspected in a browser.
- Backend: 156 tests pass, coverage 91% (85% gate), ruff check and format clean. Workflow module
  coverage is 97%.
- PostgreSQL: migration verifier passed on PostgreSQL 17.12 with pgvector 1.0.0 (upgrade,
  downgrade to base, second upgrade, no drift, 18 tables). The legal API verifier passed on the
  same instance.

## Checkpoint — M2a hardening and workflow workspace

- **One source of truth.** Stage titles and the step-to-stage mapping moved into
  `advocate_methodology_v1.json`. `workflow.py` no longer copies either. Titles and stages were
  removed from the module; the loader validates that every step names a real stage and that
  every stage has a title.
- **In-process cache.** `load_methodology()` caches the validated baseline by path, modification
  time and size (`lru_cache`, four entries). An edited file is read again without a restart; a
  broken edit still fails closed. Redis is not used for static configuration.
- **Narrow exception handling.** A checklist insert conflict catches only `IntegrityError` and
  returns 409. Any other `SQLAlchemyError` is logged with `logger.exception` and returns 500
  “The checklist update failed and was not saved”, so a real fault is never shown as a
  conflict.
- **Concurrency.** A stage change locks the matter row with `SELECT … FOR UPDATE` on
  PostgreSQL; SQLite serialises writes. A repeat move from a stale view returns 409, not a
  second transition. Checklist edits keep the `expected_version` check. An approval stores the
  checklist hash, so a concurrent edit makes it stale rather than silently valid.
- **Approval gates cannot be skipped.** A reasoned exception may bypass checklist prerequisites
  but never an `approval:*` gate; the attempt returns 409. Returns remain allowed with a reason.
- **Workflow workspace (React).** `WorkflowPanel.tsx` with `workflow.css`: current stage and
  1-of-19 position, progress bar, 20-step checklist grouped in collapsible rows, status and
  evidence editing, reviewer comments, missing-prerequisite list, reasoned returns and
  exceptions, approval history with stale warnings, and the audited stage timeline. Controls
  are hidden for roles that cannot use them; the server still enforces every action.
- **Browser review.** Checked against a local SQLite database with a synthetic matter at
  1440 px and 390 px. Login, matter selection, stage header, checklist, progress, transition
  options with missing prerequisites, and approval panel rendered. No console errors after
  login; no horizontal overflow at 375 px. The stage-label capitalisation defect found in the
  first pass was fixed.
- Not built in this slice: M2b client interviews, evidence and legal-issue mapping, and
  point-wise advocate review of findings. Those remain the next slices.
- Backend: 159 tests pass, coverage 91%, ruff clean. Frontend: lint, typecheck, 11 Vitest tests
  and production build pass.

## Checkpoint — workflow gates closed and client interview core

- **Approval gate closed.** An approval is refused with 409 while any investigation step up to the
  current stage is neither done nor not applicable. The refusal lists the outstanding steps. A
  reasoned exception still cannot pass an `approval:*` gate. A reviewer cannot approve a
  checklist they edited; the matter owner may, because the advocate is the final decision-maker.
- **Version binding.** `matter_workflow_approvals.methodology_version` (migration `0013`) records
  the baseline version an approval relied on. An approval from another version shows as stale
  even when the checklist hash matches.
- **Atomicity.** The approval endpoint locks the matter row before it reads the checklist and
  the prerequisite set, so a concurrent edit cannot slip between the check and the approval.
- **Vitest.** `WorkflowPanel.test.tsx` covers a blocked transition with a missing approval, a
  stale-approval warning, and a read-only viewer who sees no save or approve controls. 14
  frontend tests pass.
- **Client interviews (backend).** Migration `0014` adds `interview_sessions`,
  `interview_questions`, `interview_statements` and `statement_evidence`. A session copies a
  versioned GST or Income Tax questionnaire (`data/professional/interview_questionnaires.json`,
  13 and 14 prompts). Statements are immutable: a correction appends a new version with its own
  reason, recorder and `supersedes_id`, and history keeps every version.
- **Authority boundary.** Every statement carries an authority taken from the method's fact
  classes: client explanations are `client_reported_fact`, staff notes are `staff_observation`,
  follow-ups and missing documents are `unresolved_question`. A statement can never be created
  as `verified_fact` or `advocate_approved_conclusion`; document evidence does not promote it.
- **Evidence integrity.** Evidence links store the matter, document, exact version and optional
  page. A document from another matter returns 404, and an unknown version returns 422. A newer
  document version marks earlier evidence as superseded in the response; nothing is deleted.
- **Audit and isolation.** Interview creation, statements, corrections and evidence links are
  audited. Outsiders get 404 on every interview route; a viewer can read but not write.
- Not built: the interview screen, allegation-to-evidence mapping with legal issues, the
  preliminary report, point-wise advocate review of findings and learning capture.
- Backend: 168 tests pass (9 new interview tests, 2 new workflow gate tests), coverage 91%,
  ruff clean. Frontend: lint, typecheck, 14 tests and production build pass.
- PostgreSQL 17.12: migration verification passed through `0014` (22 tables, downgrade to base,
  no drift).

## M2b — statement authority, interview workspace and investigation chain

Migrations `0015` and `0016` add professional authority, review state, adaptive question origin,
approval invalidation, allegations, the finding chain, finding evidence, point-wise reviews and
evidence bundles. ADR 0017 records the reasoning.

- **A preliminary conclusion is its own class.** `staff_preliminary_conclusion` no longer maps to
  `staff_observation`. `departmental_allegation`, `documentary_evidence`, `candidate_fact` and
  `ai_hypothesis` are separate classes, and the baseline lists ten fact classes while the loader
  still requires the original seven.
- **Professional authority is granted.** `matter_memberships.professional_authority` is set
  explicitly. Workflow approvals, statement reviews and finding reviews require it. An owner
  without the flag gets 403 with a clear message; an admin keeps authority. `MatterView` exposes
  the flag so the interface explains the refusal.
- **Statements are reviewed, not rewritten.** A review status sits beside the immutable
  statement text, with reviewer, time and note. `needs_clarification` needs a written note.
- **Scanning the notice first.** Versioned rules in
  `data/professional/interview_adaptive_rules.json` select additional questions from the regime,
  allegation count, provision text, amount, missing documents, contradictions, recorded kinds,
  document count and completed investigation steps. Each suggestion returns the rule id and the
  signal that fired. The `nim_assisted` provider is exposed and returns 501, so no matter text
  leaves the machine.
- **The chain is explicit.** Allegation → client explanation (copied from a recorded statement
  version) → documentary evidence (exact version) → candidate fact → reviewed fact → legal issue
  → potential ground → remedy. A legal step must follow a recorded fact; a factual node cannot
  hang below a legal conclusion. A reviewed fact appears only when an authorised professional
  accepts a candidate fact that has evidence.
- **Review is bound and append-only.** Each decision stores the finding version and a SHA-256 of
  the finding text and its sorted evidence. A later change marks the decision stale. A correction
  appends a new version and marks the old one superseded.
- **Material change withdraws approvals.** A new allegation, new finding evidence or a review
  decision stamps `invalidated_at` on live workflow approvals. The record stays; the approval is
  no longer current and grants no gate bypass.
- **Transaction bundles.** Evidence bundles place each document at the date staff recorded. The
  list is ordered by that date only. A similar amount or date never creates a link, and a
  document from another matter is refused.
- **Preliminary report.** Twelve sections from the record: allegations, procedural points, client
  position, supporting and contradictory evidence, missing information, discrepancies, legal
  issues, candidate grounds, remedies, staff conclusions and questions for the advocate. It marks
  unverified findings, stale reviews and contradictions, and states that it is not a reply.
- **Interface.** `InterviewPanel` covers sessions, the GST and Income Tax questionnaires,
  statement capture, corrections with reasons, evidence picker with exact version and page,
  superseded markers, contradiction flags, review status and suggested questions.
  `InvestigationPanel` covers allegations, the chain with per-finding review, evidence linking,
  bundles and the report. Browser-checked at 1440 px and 390 px; no horizontal overflow.
- **Checked.** Backend 179 tests, coverage 92%, ruff clean. Frontend lint, typecheck, 14 tests and
  production build pass. PostgreSQL 17.12 migration verification passed through `0016`
  (28 tables, downgrade to base, no drift).
- **Not built.** Statutory and precedent citation on a legal issue, drafting, annexure generation
  and learning capture.
- **Bug found and fixed during the browser check.** A form reset ran after an `await` on a React
  synthetic event, so the reset read a null target. The reference is now captured before the
  await.


## M2d — governed legal reasoning and argument intelligence

Migration `0017` and ADR 0018 add governed authority links, authority
assessments, statutory conditions, arguments, validity checks, the judicial
precedent registry, ground details, ground-remedy links and reconciliation
items — 11 tables, 39 in total. `backend/blackcoat/reasoning.py` carries the
matter routes; `precedents.py` the `/legal/decisions` registry.

- **P0 hardening.** The adaptive-question rule file now carries a real version;
  `rules_version()` reads it instead of a hardcoded `"1.0"`.
  `InterviewQuestion.rules_version` binds an `adaptive_rule` question to that
  exact version at creation, and an unknown rule code is refused with 422.
  Approval invalidation is narrow: at approval time the workflow snapshots
  explicit `ApprovalDependency` rows, and a later change withdraws only the
  approvals that depend on the changed subject. Broad invalidation is kept
  only for a new allegation, contradictory evidence, a rejected finding
  review, a contradicting authority link, a condition becoming disputed or
  not satisfied, and a confirmed validity defect. Contradictory evidence
  invalidates the approvals of the affected finding and, as a named broad
  trigger, the live approvals of the matter. Nothing deletes records.
- **P1 governed authority links.** A link binds a finding, condition or
  argument to one exact source version and passage, snapshotting citation,
  canonical citation, authority type, anchor, page, paragraph, jurisdiction,
  effective period, snapshot applicability, verification and professional
  review states, and link role. A citation with no governed passage is refused
  with 422. The read path re-checks the version and reports current
  applicability beside the snapshot.
- **P2 argument graph.** Fact → evidence → issue → condition → authority →
  argument → counterargument → remedy is held relationally. A condition is
  `satisfied`, `not_satisfied`, `disputed`, `unknown` or `not_applicable`; a
  decided state needs linked evidence or a governed authority; updates carry
  `expected_version` (409 on a stale write) and professional review is a
  separate act. An argument starts `potential`; `advocate_approved` needs
  professional authority and a governed supporting authority, and a
  counterargument is answered, never approved as the office case.
- **P3 legal validity.** The 11-check framework in
  `data/professional/legal_validity_checks.json` declares
  `professional_experience` authority. A defect needs the exact document
  version or a governed authority link; `advocate_approved` needs professional
  authority. No endpoint declares a proceeding invalid.
- **P4 precedents.** A decision needs a governed `judgment` source with
  `reuse_allowed` and the exact version, and is created unverified/pending.
  Treatments are append-only. Review is admin-only and a synthetic scenario
  can never be approved (422). No case law is fabricated; corpus rules and the
  11 priority issues are recorded in `data/legal_sources/judgments/README.md`.
- **P5 favourable and adverse.** An assessment records role, binding state,
  similar and differing material facts, the statutory version read, passage
  support and known later treatment. Adverse or distinguishable needs the
  differing facts in writing; confirming needs professional authority. Grounds
  report supporting and adverse counts together, so adverse binding authority
  is never suppressed.
- **P6 grounds and remedies.** `GroundDetail` (material facts, defect,
  distinguishing factors, missing information, proposed argument) sits beside
  the finding at its own version, and `GroundRemedyLink` joins one recorded
  ground to one recorded remedy.
- **P7 interface.** `LegalReasoningPanel` extends the investigation screen:
  authority links with assessments, conditions with state edits and review,
  arguments with review, the 11 validity checks with exact-version and
  authority pickers, ground details with remedy linking, reconciliation with
  per-period totals, and the precedent registry with treatments and admin
  review. Viewer and outsider behaviour is unchanged: viewers read, outsiders
  get 404.
- **P8 reconciliation interface.** Staff enter demand and disputed amounts as
  exact decimals; `admitted_amount` is always `None` on create and the summary
  reports admitted `0.00` with a notice that no figure replaces a professional
  computation. No LLM is used as a calculator.
- **P9 research programme.** Items remain candidates only; nothing in M2d
  promotes a research candidate to authority.
- **Legal verification queue.** The 13 methodology claims stay `unverified`.
  The validity framework is labelled `professional_experience` and is refused
  by the loader if it claims any other authority, so practitioner experience
  is never encoded as verified law. No new claim was verified in this slice.
- **Evaluation.** `backend/tests/test_legal_reasoning.py` adds 10 tests:
  authority snapshot and passage refusal, assessment rules, condition support,
  stale-version 409 and review authority, argument approval needing authority
  and professional power, the validity catalogue and defect requirements,
  ground details and remedies, decimal reconciliation totals with admitted
  `0.00`, narrow invalidation withdrawing only the dependent approval,
  synthetic precedent refusal, adaptive-question rules-version binding, and
  viewer/outsider access. Retrieval remains the only measured evaluation (49
  cases, 8 metrics); the 18-scenario set is still outstanding.
- **Checked.** Backend 189 tests (10 new), coverage 91%, ruff clean. Frontend lint,
  typecheck, 14 tests and production build pass. PostgreSQL 17.12
  migration verification passed through `0017` (39 tables, no drift,
  downgrade to base and re-upgrade, concurrent job-claim check).
  Migration `0017` was also applied to the local development database.
- **Browser.** Checked in the local browser with separate accounts on the
  development database: the advocate (owner with professional authority) sees
  write and review controls; the junior contributor sees write controls but
  no professional review forms; the viewer reads without write controls.
  No action-refused banner appeared after the API was restarted on the new
  code, and the 11 validity checks render with exact-version and authority
  pickers. A mobile-width (390 px) pass was interrupted when the browser tab
  closed, so the mobile layout of the new panels is not yet verified.
- **Not built.** A judgment corpus, embeddings, drafting and annexure generation.

## Checkpoint — M2d verification close-out and deterministic GST reconciliation

**P0 verification.** Repository state checked: branch `feat/m1-application-foundation`,
HEAD `fbe96a3` in sync with origin. The interrupted 390 px browser pass was repeated
with the advocate account on the development database after starting the API and
Vite servers fresh: all 11 M2d panel headings render, the document width equals the
viewport (no horizontal overflow), no input, select, textarea or button extends past
the viewport, 18 forms are present for the advocate, and no console error appears
after login. Authorization review: no route in the OpenAPI schema grants or changes
matter membership or `professional_authority`; only the seed script and tests set
the flag. Argument review was tightened so `verified`, like `advocate_approved`,
needs at least one governed supporting authority link, and a new regression test
covers the refusal, the no-grant schema check, an owner without the flag (403) and
an admin retaining authority.

**GST reconciliation engine (Priority 4, ADR 0019).** `gst_reconciliation.py` is a
pure deterministic engine with exact Decimal money (max two places, non-negative).
It accepts normalized records for GSTR-1/3B/9, GSTR-2A/2B, sales and purchase
registers, supplier invoices, credit and debit notes, supplier amendments, ledger,
e-way bill and payment records. It detects duplicate records, matches sales
register against GSTR-1 and purchase register against GSTR-2B, links supplier
amendments to the original invoice, compares GSTR-1 against GSTR-3B per period
and against GSTR-9 per financial year. Same-total tax-head mismatches and period
shifts are clerical candidates or timing differences with zero revenue impact;
other amount differences and missing records are unexplained with a potential
revenue impact. When a demand with lines is supplied it separates duplicated
allegations, matched differences and unmatched demand amounts; it always reports
`liability_admitted=false`, `legal_entitlement_determined=false` and
`demand_correctness_determined=false`. Every discrepancy carries the original
record ids, source types, periods and source references.

- Migration `0018` adds `gst_reconciliation_runs` (40 tables total). Routes:
  `POST/GET /api/v1/matters/{id}/reconciliation/runs` and `GET .../runs/{run_id}`;
  create needs finding write and writes an audit event, read needs matter access,
  outsiders get 404.
- `data/evaluation/gst_reconciliation_scenarios.json` holds the two synthetic
  advocate-derived scenarios: demand Rs 5,64,000 against a Rs 562 difference with
  GSTR-9 clerical reporting errors and a repeated demand allegation (duplicate
  Rs 562, matched Rs 562, unmatched Rs 5,62,876); and the Rs 100 to Rs 2 supplier
  amendment (difference Rs 98, periods 2024-07 and 2024-09 preserved).
- Not built in this slice: PDF/CSV ingestion, GSTR-9C, ledger and e-way bill
  parsers, and a reconciliation screen. The engine is backend-only; its API was
  tested with TestClient, not in a browser.

**Checked.** Backend 194 tests (5 new reconciliation tests plus 1 new authority
regression test), coverage 92% (85% gate), ruff format and check clean on
`backend`. Frontend lint, typecheck, 14 Vitest tests and production build pass.
PostgreSQL 17.12 verification passed through `0018` (40 tables, no drift,
downgrade to base, re-upgrade, concurrent job claims). Migration `0018` was applied
to a temp SQLite database (upgrade, downgrade base, re-upgrade) and to the local
development database. Remote CI status was not accessible in this session.

**Blocked and not done.** The judicial judgment corpus is still empty: official
Supreme Court and India Code hosts did not respond from this machine in this
session (only the Allahabad High Court host answered), so no verified judgment
was fetched or ingested and no case law was invented. NVIDIA NIM embeddings and
semantic retrieval remain disabled for the same reason (no authorized key) and
were not changed. The 13 verification-queue claims remain `unverified`.

## Checkpoint — verification dimensions, PostgreSQL concurrency and reconciliation workspace

**P0 verification review (ADR 0020).** Argument review now checks nine independent
dimensions: citation identity, passage authenticity, proposition support,
statutory applicability, temporal applicability, jurisdictional applicability,
factual similarity, adverse authority and professional approval. A supporting
link alone is refused with 409; the verification endpoint reports each
dimension, blocking reasons and whether the stored snapshot is still current.
The review payload must give an adverse-authority result and written note;
`none_found_documented` is recorded as a documented search, not proof that no
adverse authority exists. A linked contrary authority requires
`adverse_assessed`. Migration `0019` stores the snapshot on `legal_arguments`.
The UI argument review form now collects these fields.

**Concurrency fix and real PostgreSQL tests.** `invalidate_approvals` now locks
the matter row before scanning live approvals; workflow approval, checklist
update, finding evidence change and finding review lock the same row. A finding
cannot receive a second current review for the same version and evidence hash.
Five tests in `backend/tests/test_postgres_concurrency.py` ran against
PostgreSQL 17.12 and passed: simultaneous finding reviews (one 201, one 409),
evidence change with finding review, checklist change with workflow approval,
argument approval with a contrary-authority link, and approval with
invalidation. No outdated approval stayed active.

**Reconciliation workspace and engine expansion (ADR 0021).**
`ReconciliationWorkspace.tsx` adds the matter-scoped workspace: financial year
and tax period, structured records, demand and demand lines, labelled synthetic
scenarios, saved runs, evidence traceability, classification key, demand
duplicate warning, staff observations, advocate review decisions and CSV report
download. Results show comparison sections, tax-head differences and review
tags without ever admitting an amount. Migration `0020` adds append-only
`gst_reconciliation_notes`; staff observations need finding write, advocate
reviews need professional authority and a decision, and no decision admits
liability. The engine now compares GSTR-2A with GSTR-2B and ITC claimed with
GSTR-2A when both sources are present, and links credit/debit notes to their
original invoice (missing original becomes a missing-record discrepancy).

**Browser verification.** Logged in as the advocate on the development
database, loaded the Rs 5,64,000 synthetic scenario, ran reconciliation, saw
2 discrepancies and gross potential impact Rs 562 (not admitted), demand split
(duplicate Rs 562, matched Rs 562, unmatched Rs 5,62,876), GSTR-1 vs GSTR-9
clerical candidate and duplicate allegation warning. Recorded a staff
observation and an advocate review through the UI. At 390 px viewport the page
width equals the viewport (375 px client/scroll width); wide tables scroll
inside their own container and no page-level horizontal overflow occurs.
Console had only the two pre-login `/auth/me` 502 messages recorded while the
API restarted; no errors appeared after login.

**Checked.** Backend: ruff format/check clean, 196 tests pass on SQLite (the 5
PostgreSQL concurrency tests are skipped without the env var and passed
separately against PostgreSQL 17.12), including 2 new GST tests, coverage 92%.
Frontend: lint, typecheck, 14 Vitest tests, production build pass. PostgreSQL
verification passed through `0020` (41 tables, no drift, downgrade to base,
re-upgrade, concurrent job claims). Migration `0020` passed temp SQLite
upgrade/downgrade/re-upgrade and was applied to `var/dev.db`. Remote CI checked
through the public GitHub API: the workflow triggers on `workflow_dispatch` and
pull requests to `main`, so branch pushes do not create runs; no run exists for
`9a89b00`, and the latest run observed was run 18 on `952789a` (success).

**Not done or blocked.** Priority 2 still lacks some requested edge cases:
partial payments, cancelled invoices, wrong-GSTIN detection, rounding
differences, partial ITC reversals, multiple amendments to the same invoice and
incomplete-record reports. Priority 3 judgment corpus remains empty because the
Supreme Court and India Code hosts were still unreachable; no acquisition
pipeline was added yet. Priority 5 NIM has no authorized key. Priorities 6 and 7
and the Income Tax engine (Priority 4) are not started. The 13 queue claims
remain `unverified`.

## Exact next engineering tasks

1. **M2e** — professional draft workspace: approved facts and grounds only, with an
   adverse-authority slot that must be answered before a draft is marked complete.
2. **M3a** — temporal rules: version intervals, `as_on` enforcement on answer and draft paths,
   and a temporal test suite against pinned versions.
3. **M4b** — Income Tax bank statement foundation: CSV import with row traceability,
   deterministic categorisation, own-account and reversal matching, and the Rs 50 lakh
   credits against Rs 8 lakh declared income scenario.
4. Judgment corpus: fetch, hash-pin and register reusable judgments from accessible
   official sources with professional review pending; no fabrication.
5. Ingest the IGST Rules and the UP SGST Act and rules with the same hash, structure and review
   controls. When an embedding model revision is pinned and an API key is authorized, embed the
   corpus, store vectors keyed by model fingerprint and compare lexical, semantic and hybrid
   retrieval on the 49-case fixture set before enabling any hybrid default.

## Checkpoint — financial corrections, governed judgments, Income Tax and NIM readiness

**P0 financial and database corrections (ADR 0022).** The PostgreSQL concurrency
fixture now uses the isolated schema `blackcoat_concurrency_tests` and drops it
on teardown. The migration verifier refuses non-test database names unless
`BLACKCOAT_POSTGRES_ALLOW_NON_TEST_DATABASE=1` and resets `public` before each
run. Running it twice gave identical results: 41 tables, no drift, downgrade to
base, re-upgrade, constraints, seed rows, duplicate rejection, foreign keys and
concurrent job claims all passed.

**P0/P1 reconciliation engine.** Every discrepancy now has a deterministic
identity, exposure key, aggregation basis and overlap links. Invoice-level
differences count the maximum involved tax once per exposure key. GSTR-1 vs
GSTR-3B and GSTR-1 vs GSTR-9 differences stay in
`unallocated_return_difference_total` and are never added to transaction
exposure. Duplicate demand lines are keyed by invoice number regardless of
GSTIN, so a repeated allegation cannot inflate exposure. New regression tests
cover overlapping supplier amendment and GSTR-2B differences, duplicate demand
allegations, cancelled invoices, wrong GSTIN, rounding, partial payments,
partial and excess ITC reversals, multiple amendments, duplicate notes,
incomplete records and exact Decimal arithmetic.

**P2 governed judgment acquisition (ADR 0023).** `judgments.py` adds manual PDF
import and official-host fetch. The original PDF is stored, SHA-256 is checked,
duplicate PDFs and duplicate case/court records are refused, and paragraphs are
page-anchored with exact text hashes. Citation, date and bench are suggestions
only. Statutory provisions and priority topics are keyword candidates. Decisions
and passages stay `pending`; administrator review remains mandatory. A review
queue lists pending decisions with source hash, provenance and candidates. The
official fetch allowlist, HTTPS check, redirect check, timeout, retries, byte
limit and manual fallback are tested with a mock transport.

**P3 Income Tax investigation (ADR 0024).** `income_tax.py` normalizes bank
transactions and produces a day book, per-account movement statement, receipt
classification report, cash flow summary, unexplained transaction report,
missing evidence checklist and client clarification questions. In the synthetic
Rs 50 lakh credit / Rs 8 lakh declared income scenario, the Rs 42 lakh difference
is reported as an investigation lead. Only the unsupported Rs 5 lakh cash
deposit is counted as an unexplained credit. The result states that
classification is not taxability, no addition is determined and no liability is
admitted.

**P4 NIM readiness (ADR 0025).** The provider now reports health without a
network call, tracks model revision, enforces prompt/output/usage token budgets
and an estimated cost budget, retries only bounded transient failures, handles
429 with a bounded `Retry-After`, and validates the response contract. No model
is approved and no key exists, so live inference, semantic retrieval and hybrid
retrieval remain disabled.

**P5 CI and P6 drafting.** The workflow is unchanged and still requires
`workflow_dispatch` or a PR to `main`; a feature-branch push does not trigger it.
Manual trigger steps are in `docs/runbooks/trigger-application-ci.md`. Drafting
was not started because the legal corpus is still unreviewed and the financial
engine needs professional feedback first.

**Checked.** Backend: 223 tests collected; 218 pass and the 5 PostgreSQL
concurrency tests skip without the environment variable. With the PostgreSQL URL,
those 5 tests pass. Coverage 91.51% (85% gate). Ruff format and check are clean.
Frontend: lint, typecheck, 14 Vitest tests and production build pass. PostgreSQL
migration verification passed twice. No frontend interface changed in this
checkpoint, so no browser verification was needed.

**Remote CI.** Application CI run 19 was manually dispatched on branch
`feat/m1-application-foundation` at commit `559bf42` and completed successfully.
Both the backend and frontend jobs passed with the 85% coverage gate unchanged.

**Still blocked.** No official judgment PDF was downloaded in this session. No
authorized NIM key or approved model exists.

## 16 December 2026 — Financial integrity, Income Tax workspace, imports and administration

**Priority 0 financial integrity (ADR 0026).** GST duplicate identity now uses
document type, supplier identity, invoice number, financial year and amendment
lineage. Confirmed and suspected duplicates are separated. Same invoice under
different GSTINs is a candidate match, never merged. Transaction exposure counts
the largest difference once per exposure key; return totals remain unallocated
by financial year. Income Tax now separates candidate and verified
classification; narration alone never proves source, verified classification
needs evidence, bank statement balances/completeness/missing periods are checked,
own-account legs are paired and counted once, and a matched credit is not
automatically explained for taxation. Nine regression tests were added.

**Priority 1 Income Tax workspace (ADR 0027).** Matter-scoped income tax runs and
notes, API and frontend: year selection, multiple accounts, manual input,
synthetic Rs 50 lakh credit / Rs 8 lakh declared income scenario, day book with
original/proposed narrations, candidate/verified classification, balances, cash
flow, unexplained credits, missing evidence, client questions, evidence-linked
inspection, staff observations, advocate corrections and CSV export. The Rs 42
lakh difference is shown as an investigation lead, not income. Browser-verified.

**Priority 2 import foundation (ADR 0027).** Deterministic CSV/XLSX bank statement
import and structured CSV adapters for GSTR-1/3B/9/2A/2B, AIS, TIS and Form
26AS. Required mapping/date format, Decimal and date validation, rejected rows,
duplicate detection, non-saving preview, SHA-bound explicit confirmation,
original preservation, batch history. PDF statement is an OCR/manual adapter only.

**Priority 3 GST workspace.** New cards and sections for unallocated return
differences, suspected duplicates, GSTIN candidate matches, overlap-adjusted
totals, exposure keys/overlaps, partial payments, ITC reversals, amendment
lineage and cancelled invoice tags. Third synthetic edge-case scenario added.
Browser-verified.

**Priority 4–5 administration (ADR 0028).** Judgment upload/fetch, queue,
inspection and review in admin workspace; resolved-address and redirect SSRF
checks; scanner quarantine path. NIM configuration stores model identity,
revision, capabilities, budgets and emergency disablement; API keys stay
server-side and are never returned; live enablement requires key and approved
registry model. Controlled evaluation script added; no live inference activated.

**Priorities 6–8 foundations (ADR 0028).** 15-section integrated report bound to
financial runs with older-run review invalidation; deterministic drafting
skeleton with FACT→EVIDENCE→LEGAL ISSUE→SECTION→JUDGMENT→APPLICATION→
COUNTERARGUMENT→RELIEF chain that remains blocked and never files; learning
examples with correctness category, authorization and automatic training off.

**Checked.** Backend full pytest with coverage passed (91.10%, 85% gate); five
PostgreSQL concurrency tests skipped because no PostgreSQL server was running.
Ruff format/check passed. New migration 20261216_0021 upgraded a clean temporary
SQLite database to head; PostgreSQL verification could not run. Frontend lint,
typecheck, 14 Vitest tests and build passed. Browser verification on a temporary
database confirmed the Income Tax workspace scenario, Administration screens and
GST edge-case scenario. Temporary servers and database removed.

**Still blocked.** No official judgment PDF supplied or downloaded. No NIM API
key or approved model. Priority 6–8 have backend foundations only; no training.

## 16 December 2026 — PostgreSQL verification, report workspace, governed drafting and annexures

**Priority 0 PostgreSQL and hardening (ADR 0029).** Verified PostgreSQL 17.12 and
pgvector 1.0.0 on isolated test databases. Upgrade, downgrade to base, re-upgrade,
schema drift, upgrade from `0020` with data preserved, constraints, FTS and
concurrent job claims passed. The migration chain has one head,
`20261216_0020 -> 0021 -> 0022`; no duplicate `0021` exists. Five real PostgreSQL
concurrency tests passed. Argument-review locking and contrary-authority
invalidation were fixed; new financial runs and confirmed imports now withdraw
dependent approvals. Judgment redirects are validated before connection on
HTTPS port 443, quarantined sources cannot be reviewed or downloaded, and CSV/XLSX
imports enforce strict parsing, row/column/decompression limits and formula guards.

**Priority 1 report workspace (ADR 0030).** The 15-section report now returns a
report hash, exact run/result hashes, evidence-by-finding traceability with exact
document version and page, governed authority passages with assessment roles and
findings, and point-wise reviews. Staff record preliminary findings; an authorised
advocate records point-wise approval bound to the report hash. Material changes
make earlier reviews stale. The Report screen shows all sections, blockers,
stale-review state and finding-to-evidence navigation.

**Priorities 2–4 governed drafting and annexures (ADR 0030).** Deterministic
templates cover GST/Income Tax replies and appeals, preliminary objections,
statement of facts, grounds, written submissions, annexure index and prayer.
Rectification, condonation, stay, early fixation and additional submissions are
structural templates with jurisdiction conclusions blocked. Every ground uses
FACT → EVIDENCE → LEGAL_ISSUE → STATUTORY_PROVISION → VERIFIED_AUTHORITY →
APPLICATION_TO_FACTS → COUNTERARGUMENT → REMEDY. Revisions carry content and
source hashes, block approval while blockers remain, require exact-version
professional approval and are invalidated by material record or annexure changes.
Annexures carry a stable reference, exact versions/pages, transaction dates,
authority levels, missing documents, contradictions and reviewer decisions.

**Priorities 5–7 knowledge, NIM and learning (ADR 0030).** Research categories and
official ITAT/Income Tax hosts were added without inventing judgments. NIM
readiness covers embeddings, semantic/FTS/hybrid retrieval, reranking,
claim-to-passage checks, abstention and adversarial authority cases (13 synthetic
cases, 12 categories); live inference stays disabled. Learning examples now
capture staff findings, advocate corrections, rejected arguments, missing
evidentiary links, structure, citation and reasoning corrections, preferences and
counterarguments; training eligibility requires authorization and anonymization.

**Checked.** Backend: 243 collected; 238 passed and 5 PostgreSQL concurrency tests
skipped without the URL; with the URL all 5 passed. Coverage 91.07% (85% gate);
Ruff format/check clean for changed backend and migration code. Migration 0022
passed SQLite and real PostgreSQL verification. Frontend lint, typecheck, 17
Vitest tests and production build passed. Browser verification on a temporary
SQLite database (desktop 1440 px and mobile 390 px) covered report sections,
evidence/authority navigation, staff preliminary review, advocate point review,
draft creation, exact-hash approval, annexure item addition and dependent draft
invalidation, revision recreation, and contributor/viewer permissions. Temporary
servers and database were removed. Application CI run 22 was dispatched for
commit `2fde035` and completed successfully.

**Still blocked.** No official judgment PDF was acquired. No authorized NIM key or
approved model exists, so live inference and embeddings remain disabled.

## 17 December 2026 — NVIDIA NIM trial, privacy gateway, semantic retrieval, grounded answers and drafting assistance

**Priority 0 live capability verification (ADR 0031).** Bounded live probe on
public/synthetic inputs recorded in `data/evaluation/nim_live_probe.json`: 33
listed models, 13 requests, 643 tokens, no raw reasoning stored. Text returned
`pong`; synthetic image OCR returned `742`; JSON schema returned
`{"status":"ok","count":3}`; reasoning low used 64 reasoning tokens with 67
completion tokens; embeddings returned L2-normalized 2048 and 4096 dimensions.
`llama-3.2-nv-embedqa-1b-v1` and the safety guard endpoint returned 404;
GLiNER2 PII is listed but its endpoint was not verified. This proves
connectivity and bounded controls, not multimodal legal accuracy. Usage is
limited to the free prototyping allowance; no paid usage was incurred.

**Priority 1 privacy gateway (ADR 0031).** Deterministic local detection and
sanitization for PAN, GSTIN, Aadhaar, bank accounts, names, businesses, phones,
emails, addresses, financial identifiers and property/doc metadata. Matter-scoped
placeholders use encrypted local mappings in `privacy_placeholder_mappings`.
Guard default-denies confidential and restricted data for all external AI
operations, permits public/synthetic in trial, and requires explicit approval
for authorized anonymized data. Existing matters default to
`confidential_client`. Pseudonymization is not treated as guaranteed anonymity.

**Priority 2 model selection (ADR 0032).** `data/evaluation/model_selection_matrix.json`
records official model cards, endpoint status, measured latency and decisions.
Only Super VL (trial wording assistance) and embed-1b (opt-in retrieval
embedding) are enabled for public/synthetic evaluation. Ultra, Lightning,
embed-8b and translate remain off until measured need. 404 endpoints are marked
unsupported. No external PII API is used; deterministic rules keep
authorization, financial calculation and professional approval.

**Priority 3 semantic and hybrid retrieval (ADR 0032).** New versioned
`legal_passage_embeddings_v2` stores native `vector(2048)`, model
identity/revision/dimension/strategy and content hash with a halfvec expression
HNSW index; the old 1024 table is preserved. Synthetic benchmark on 21 passages
and 14 queries (35 live embedding requests, 990 passage tokens, 136 query
tokens, mean query embedding latency 1258.6 ms): lexical MRR 0.7917,
semantic 0.9615, hybrid 0.9038; nDCG@10 0.842, 0.9716, 0.9278;
misleading-authority hits at 10 were 6, 9, 9; recall@10 1.0 for all. At
threshold 0.25 the unanswerable query abstained with no false abstentions;
0.40 produced two false abstentions. Lexical FTS remains default. Temporal
`as_of` and jurisdiction filters passed.

**Priority 4 evidence-grounded answer boundary.** Structured FACT → EVIDENCE →
LEGAL ISSUE → STATUTORY PROVISION → VERIFIED AUTHORITY → APPLICATION →
COUNTERARGUMENT → REMEDY output with independent citation verification,
explicit uncertainty, blockers and abstention. Exposed at
`GET /api/v1/legal/answers/grounded`. No judicial corpus exists, so no
conclusion is fabricated or claimed.

**Priority 5 notice intelligence.** Deterministic GST and Income Tax notice
classification, section/date/amount/authority extraction, prior-submission
comparison, missing-evidence prompts and limitation review flags. Synthetic
tests confirm no invalidity declaration and no binding deadline calculation.
Backend only; no notice-analysis UI was added.

**Priority 6 controlled drafting assistance (ADR 0032).** Drafting workspace and
backend endpoint accept suggestion-only AI wording help for public/synthetic
matters. Confidential/restricted matters are refused before any provider call;
blocked revisions are refused; protected numbers, amounts, dates, citations and
names are checked; suggestions are not applied or approved and do not change
exact-hash approvals. Frontend shows suggestion comparison and refusal states.
No filing, communication, payment, settlement or liability admission.

**Priority 7 advanced ML programme.** `docs/constitution.md` now preserves the
full research list (supervised/deep, transfer, domain adaptation, active,
contrastive, self/semi-supervised, multi-task, learning-to-rank, distillation,
continual, preference learning, LoRA/QLoRA, neuro-symbolic, GNN, RL research,
Bayesian, conformal/selective prediction, calibration). No training started;
feedback requires consent, anonymization and reviewer approval.

**Checked.** Backend full suite passed with coverage 89.90% (85% gate); 266
passed and 5 PostgreSQL tests skipped without the URL. The 5 PostgreSQL
concurrency tests passed separately against PostgreSQL 17.12. Ruff format and
check passed for `backend`. Migration `20261217_0023` passed SQLite drift test
and real PostgreSQL verification: 52 tables, single head, clean downgrade,
upgrade from 0020 preserving matter data with fail-closed classification,
constraints, FTS and concurrent job claims. Frontend lint, typecheck, 17 Vitest
tests and production build passed. Browser verification on a temporary SQLite
database confirmed login, opening the confidential synthetic drafting matter,
and the Drafting AI suggestion refusal state after a 409 response. Temporary
servers and database were removed.

**Still blocked or unverified.** No reviewed real statutory corpus was ingested
(the earlier India Code download was an error page); the full-corpus benchmark
and real judgment evaluation cannot run. Synthetic retrieval metrics are not
legal accuracy claims. No live positive AI suggestion was run in the browser;
the positive path is covered by a fake-provider backend test, and no paid usage
or training was authorized.


## 17 December 2026 — live synthetic verification, privacy review and governed legal knowledge

**Priority 0 live verification.** `scripts/verify_live_end_to_end.py` ran a bounded synthetic positive path through the real NIM provider, privacy gateway, grounded answer boundary and drafting assist API. Evidence is in `data/evaluation/live_end_to_end_report.json`: Super VL selected, 1 provider request, 241 prompt / 119 completion tokens, structured validation, sanitization/restoration, dates/amounts/names/statutory references preserved, exact citation verified, unsupported proposition rejected, correct abstention, confidential refusal with zero network calls, timeout/provider errors handled. A real browser positive test on a temporary SQLite database confirmed the Drafting AI suggestion panel shows fidelity checks passed, human review required, sanitized entities and the live token counts; the suggestion was not applied. Route-level tests in `backend/tests/test_grounded_route.py` cover GET rejection, auth/CSRF, exact citations, unsupported propositions, abstention and matter-scoped context.

**Priority 1 privacy security review (ADR 0033).** Migration `20261217_0024` adds audited classification approval provenance; non-confidential classification needs owner-with-professional-authority or administrator approval. Drafting refuses unapproved or forged labels. Public legal text with identifiers is refused, Unicode NFKC and separator variants fail closed, placeholder restoration is strict and matter-scoped. Vision rejects unsafe categories, non-local or active content and metadata; image pixel identifiers remain a documented limitation. Logs, errors and audit avoid raw text and keys; encrypted local mappings use a server-side key never returned in responses. External confidential processing remains disabled. The grounded answer contract is POST-only with authentication and CSRF; sensitive research inputs do not travel in URLs.

**Priority 2 statutory corpus reconciliation.** `scripts/inventory_legal_corpus.py` and `data/legal_sources/corpus_inventory.json` record the actual local state: 3 sources, 3 versions, 1,633 passages (CGST Act 746, CGST Rules 774, IGST Act 113), originals present, zero version or passage professional review records, zero judgments. Present limits are incomplete source governance/professional review and missing sources, not missing local ingestion for those three. `data/legal_sources/acquisition_queue.json` records pending lawful acquisition for CGST amendments/current consolidation, IGST Rules, UP GST Act and Rules, official notifications/circulars, Income Tax Act and Rules/procedural instructions. No duplicate ingestion was performed.

**Priority 3 authentic judicial knowledge.** No judgment text is stored. `data/legal_sources/judgments/acquisition_queue.json` records ten research categories from the advocate methodology and office priorities, official court/tribunal portals, required provenance fields and manual verification status. No case name, citation, holding or outcome was fabricated.

**Priority 4 retrieval quality.** `data/evaluation/semantic_retrieval_benchmark_v2.json` expands the synthetic fixture to 33 passages and 26 queries (14 dev, 12 held-out) covering misleading and adverse authorities, historical versions, jurisdiction, multi-relevant questions and unanswerable questions. Live report `data/evaluation/semantic_retrieval_report_v2.json` (59 embedding requests, 1597 passage prompt tokens, 290 query tokens): held-out recall@10 lexical 0.9545, semantic 1.0, hybrid 1.0; held-out misleading-authority hits at 10 were lexical 6, semantic 8, hybrid 8. Misleading-authority retrieval remains a critical failure, so lexical FTS stays the default and no threshold is tuned on held-out cases. Historical version checks for section 10 and appeal limitation passed.

**Priority 5 grounded answer workspace.** `frontend/src/GroundedAnswerWorkspace.tsx` is embedded in the report workspace and linked to drafting. It shows established and disputed facts, evidence, exact passages, supporting and adverse authorities, temporal/jurisdictional applicability, missing information, uncertainty, blockers, proposition rejection and advocate review, with visible separation of retrieved evidence, AI/staff hypotheses and professionally reviewed records. The grounded route accepts optional matter context only after matter access checks.

**Priority 6 integrated workflow.** Existing route tests cover stage progression, prerequisites, point-wise review, stale approvals on record changes, investigation evidence invalidation, grounded findings, report reviews, drafting approval and source invalidation, annexure preparation and permissions. These were rerun with the full backend suite; no autonomous liability admission or filing path exists.

**Priority 7 professional evaluation preparation.** `data/evaluation/professional_evaluation_scenarios.json` and `docs/professional-evaluation-scenarios.md` provide six reusable synthetic scenarios (GST reconciliation discrepancy, supplier ITC amendment, Income Tax bank credit, notice validity, procedural objections, preliminary reply/appeal drafting) with a 100-point scoring rubric, critical failures and advocate review gates. All training remains disabled.

**Checks.** Backend targeted tests passed, PostgreSQL migration verification passed to single head `20261217_0024` with classification provenance columns, frontend typecheck/lint/17 tests/build passed. Final full backend coverage, Ruff and CI results are recorded in the handover message.

**Remaining blockers and limitations.** No professionally reviewed statutory corpus, no authentic judgment corpus, no UP GST/IGST Rules/Income Tax/notifications ingested, image-embedded identifiers cannot be detected from pixels, adverse-authority search is incomplete, and retrieval misleading-authority hits remain a critical safety limitation. This is not production or legal-accuracy approval.

## 18 December 2026 — applicability labels, governed exports, evaluation workspace and hardening

**Applicability.** `backend/blackcoat/applicability.py` adds deterministic metadata and concept rules (soft labels such as `eligible`, `adverse_authority`, `arguably_inapplicable`, `professional_review_pending`, `exception_provision`; hard labels for superseded, jurisdiction, instrument, off-point and proceeding mismatches). Adverse authorities stay visible with labels. Grounded answers include per-passage labels/reasons and add adverse/arguably blockers. `scripts/evaluate_applicability_ranking.py` re-evaluated the synthetic v2 benchmark (33 passages, 26 queries): dev/held-out recall@10 1.0 for lexical and applicability-ranked; misleading hits at 10 dropped from 5 to 0 on dev and 7 to 0 on held-out. Lexical FTS stays default; no rule was tuned on held-out queries. Report: `data/evaluation/applicability_ranking_report.json`. ADR 0034.

**Governed exports.** `backend/blackcoat/exports.py` provides draft and annexure DOCX/PDF export without external libraries. Approved export requires the exact current, un-invalidated advocate-approved revision bound to the current snapshot (409 otherwise); previews carry `UNAPPROVED INTERNAL PREVIEW`; every export is audited.

**Professional evaluation.** `backend/blackcoat/evaluation.py` records advocate scores for the synthetic scenarios across ten criteria (0–10, 100 total) with critical failures below 7, point corrections and separated experience/learning/law notes. `training_triggered` is always false; professional authority is required.

**Hardening and legal review.** Migration `20261217_0025_evaluation_hardening_audit_chain.py` adds `professional_evaluations`, `matter_retention_policies`, audit hash-chain columns, MFA fields and passage original-text fields. `hardening.py` adds audit integrity verification, TOTP MFA setup/confirm/disable, revoke-other-sessions, and matter retention with audited purge; MFA login is wired in `auth.py`. `legal_sources.py` adds the reviewer queue, passage correction (preserves original text/hash, returns review to pending) and version supersession (old approval withdrawn, replacement pending).

**Report staleness.** The integrated report SHA-256 now binds evidence and authority traceability, so late evidence stales point-wise report reviews.

**End-to-end workflow test.** `backend/tests/test_full_gst_workflow.py` covers synthetic notice upload through allegation, interview, reconciliation, grounded answer, findings, authorities, report reviews, checklist, stage change, zero-blocker draft approval, stale-export 409, late-evidence invalidation, independent review and viewer denial.

**Checks.** Ruff clean on touched backend files; `test_applicability.py`, `test_full_gst_workflow.py`, `test_report_reviews_are_point_wise_and_stale_after_record_change`, `test_migrations.py` and related legal/workflow/security tests passed; PostgreSQL verifier passed to single head `20261217_0025` with no drift, clean downgrade, upgrade from 0020 with existing data, constraint/index checks and stored FTS index. Frontend typecheck, lint, 17 tests and build passed. Application CI run 25 passed on commit `8c4c137` for Backend validation (formatting, lint, tests) and Frontend validation (lint, typecheck, tests, build).

**Remaining blockers and limitations.** Production legal corpus still has zero professional reviews; no authentic judgments; misleading-authority retrieval remains a critical limitation for default lexical search on the production corpus (the synthetic ranked rule layer is not proof of production quality); image-embedded identifiers cannot be read from pixels; exports are minimal controlled documents, not court filings; this is not production or legal-accuracy approval.


## 18 December 2026 — competitive legal intelligence and advanced ML foundation

**Priority 0 hardening review (ADR 0035).** Found and fixed: MFA setup lacked CSRF and used an ad-hoc settings parameter; MFA secret decryption failures could surface as 500; `revoke-others` revoked the current session too; audit-integrity output lacked the privileged-DBA rewriting limit and ignored unchained events. `GET /audit/integrity` now reports `integrity_model: database_hash_chain_only`, `unchained_events` and explicit limitations (no external anchoring, whole-chain rewrite by privileged DBA, tail truncation/pre-chain events not detected). New `backend/tests/test_hardening.py` covers MFA setup/CSRF/confirm/login/disable, revoke-others keeping the current session, admin-only retention/purge with typed confirmation, audit tamper detection and limitations, and viewer/contributor/reviewer-without-authority denials. New `frontend/src/CompetitiveWorkflows.test.tsx` (8 tests) covers preview/approved draft and annexure export payloads, invalidated approvals, hidden viewer export controls, exact passage correction hash and version supersession, professional evaluation scoring, grounded answer boundary and owner-without-authority approval denial.

**Browser render check.** Temporary SQLite database with `scripts/seed_dev.py` synthetic matter GST/2026/0142; frontend dev server and backend on loopback. At 1440×900, login, matter dashboard, Research and Drafting rendered. At 390×844, Report (including Grounded legal answer workspace and Professional evaluation loading) and Legal research rendered with no horizontal overflow (`scrollWidth` 375 ≤ viewport 390). The preview tool's direct pointer clicks did not trigger React handlers, so form submission and navigation used DOM `requestSubmit()`/element `.click()`; full pointer interaction was not confirmed in the browser and remains covered by Vitest. Temporary database and servers were removed.

**Priorities 1–8 frameworks.** Added `competitive_eval.py` (blinded score aggregation, category/difficulty breakdown, equalized paired bootstrap uncertainty, split/family leakage rejection, explicit no-superiority interpretation), 13-question unreviewed development seed, `docs/competitive-benchmark-programme.md`; `acquisition_programme.json` with official portal queue and Papa review workflow; 11 synthetic hard applicability cases with explicit adverse/review-pending reasons; `ranking_research.py` plus `scripts/ltr_experiment.py` and generated `ltr_framework_status.json` (blocked, zero reviewed pairs); `docs/ml-research-programme.md` with dataset/model cards and promotion gates; `verifier.py` independent deterministic layered checks; `active_learning.py` governed selection/calibration; `model_intelligence_evaluation_plan.json` (not run). Constitution, security notes, traceability matrix and ADR 0035 updated. No comparative results, authentic judgments, professional review labels, training, paid usage or new live model evaluations exist.

**Checks.** Ruff check and format check passed for `backend` (110 files formatted) and `scripts/ltr_experiment.py`; focused new backend tests passed; full backend suite passed with coverage 89.26% (85% gate; 5 PostgreSQL tests skipped without URL). Frontend lint, typecheck, 25 Vitest tests and production build passed. PostgreSQL migration verifier was attempted but the WSL test server refused the connection; no schema/migration changed (head remains `20261217_0025`). No paid or live NIM calls were made. Application CI run 26 passed on commit `c53c2b5` for both Frontend validation (lint, typecheck, tests, build) and Backend validation (formatting, lint, tests with coverage gate).

**Still blocked or unverified.** Authenticated Taxonation.ai comparative data, independently reviewed benchmark labels and final held-out set, authentic judicial corpus and statutory professional review, contrastive/transfer or ranking training and paid GPU use, verifier wiring into all answer API responses, mandatory MFA enforcement, external audit anchoring/WORM storage, PostgreSQL re-verification, and full browser pointer interaction.

## 18 December 2026 — verifier integration, active learning, benchmark execution and PostgreSQL/browser verification

**Priority 0 independent verifier integration (ADR 0036).** `verification_integration.py` wires `verifier.py` into grounded answers, draft approval, approved export and structured claims. Grounded answers re-fetch passages, versions and sources and verify citation identity, exact quotations, version hash, status/as-of, jurisdiction, review state, proviso exceptions and adverse IDs. The response separates factual verification, citation authenticity, legal applicability and professional approval and carries a binding hash. Pending-review sources stay visible, but their legal claims are withheld and add `UNRESOLVED_LEGAL_CLAIM_BLOCKS_APPROVAL`. Draft approval and approved-export re-run verification and return 409 on unresolved claims; snapshots and audit records include the verification hash and source/passage state, so source changes invalidate approval/export. Positive, negative and bypass tests are in `test_verification_integration.py`, `test_drafting_and_reports.py` and `test_grounded_route.py`.

**Priority 1 operational active learning.** `learning.py` adds matter-scoped `GET /matters/{id}/learning/review-queue`, `POST /matters/{id}/learning/reviews` and `GET /matters/{id}/learning/reviews`. The queue derives from real findings, authority links, bundle contradictions, draft corrections, argument gaps and professional evaluation corrections/critical failures. Professional authority is required to record reviewed/corrected/rejected/additional-evidence decisions with provenance, consent, anonymization and eligibility in `LearningExample`. `training_eligible` stays false without owner approval; no training is triggered and feedback never becomes authoritative law. The report workspace shows verifier claims/dimensions/blockers and the governed learning queue.

**Priority 2 benchmark execution.** `scripts/run_legal_benchmark.py` ran on a migrated copy of the development database: 13 dev questions, 1,633 passages, 3 sources, dataset SHA-256 `db09c4625f4e2572df02bc8b24c8d5a442d4adaf945809949152b3dfaa9c3993`, corpus SHA-256 `b2be2edc2800b12dceec61615668da53a748c9fb9567ec8ebbeae2af8730f286`. Results (`data/evaluation/legal_benchmark_report.json`): lexical abstention 1.0 (coverage 0); applicability-ranked coverage 1.0 with misleading-authority mean 0.769231; verifier-guided abstention 1.0 (coverage 0); semantic/hybrid unavailable without local query embedder/pgvector; Taxonation arm not run without authorized responses. Legal correctness is not measured. No comparative superiority claim or fake score was generated. Held-out questions were not run.

**Priority 3 lawful acquisition.** Official India Code returned an HTML challenge (not a PDF) and incometaxindia.gov.in returned HTTP 403. No restriction was bypassed. Existing three authentic local sources (CGST Act, IGST Act, CGST Rules; 1,633 passages) remain pending professional review. `data/legal_sources/manual_acquisition_requests.json` records existing provenance and exact manual requests (Income-tax Act current PDF, GST notifications/circulars, priority judgments). No new document is claimed as acquired.

**Priority 4 research readiness.** `scripts/research_pipeline_experiment.py` ran (`data/evaluation/research_pipeline_status.json`): curated relevance records map to the LTR shape as non-professional labels; deterministic ranking baseline runs on curated dev records; supervised LTR, contrastive retrieval, notice-classifier transfer, legal NER and passage classification remain blocked; synthetic smoke is labelled non-performance and real training stays disabled.

**Priority 6 PostgreSQL and browser verification.** WSL PostgreSQL 17 was reachable at `127.0.0.1:55433` while the distro was held open. `scripts/verify_postgres_migrations.py` passed: single head `20261217_0025`, 54 tables, no drift, pgvector extension available, clean downgrade to base and re-upgrade, upgrade from 0020 with data, constraints/indexes/FTS. All 5 `test_postgres_concurrency.py` tests passed (`concurrent job claims returned different rows: j1, j2`). Browser check on temporary SQLite database and loopback dev servers: login, matter GST/2026/0142 and Report rendered; the report showed the Independent Verifier card with approval blocked and governed active learning queue (0 candidates in the seeded empty matter); a grounded answer POST returned 200 and displayed the verifier dimensions and blockers; no console errors. Direct preview pointer/keyboard calls delivered no trusted DOM events, so login/submission/navigation used DOM-triggered actions; full pointer/keyboard interaction remains unverified and is covered by Vitest.

**Checks.** Ruff check and format check passed (120 files formatted). Full backend suite passed with 89.55% coverage (85% gate; 5 PostgreSQL tests skipped without URL in that run). Frontend lint, typecheck, 27 Vitest tests and production build passed. Application CI run 27 passed on commit `99c3c74` for both workflow jobs. No paid usage, external confidential inference, training, main changes or deployment.

**Outstanding blockers.** Authorized Taxonation responses and blinded manual comparison; professionally reviewed labels/reference answers and a separate final held-out set; authentic judicial corpus and statutory professional review; manual official source acquisition; local embedder/pgvector for semantic/hybrid arms; training and owner authorization; full real pointer/keyboard browser verification; mandatory MFA enforcement, external audit anchoring/WORM storage and production storage/deployment controls.

## 18 December 2026 — benchmark diagnosis, retrieval planning and honest stage metrics

**Priority 0 benchmark diagnosis.** The 100% lexical/verifier abstention in the prior slice came from `search_with_abstention` using `widen=False` and exact AND over every question word; natural-language scaffolding never matched. Retrieval now uses deterministic query planning: expanded scaffolding/stopwords, legal synonym groups, phrase-concept bonuses, IDF-weighted bounded OR widening, an unweighted group-coverage floor plus minimum matched groups, and explicit missing-corpus-domain abstention for Income Tax, UP GST and IGST Rules. Independent verification is unchanged: pending professional review still withholds every claim and blocks approval.

**Citation identity fix.** `verify_citation` now accepts lettered CGST Rules (`r. 138D`, `r. 144A`) and CGST Act schedules (`Schedule III`), and paragraph identity is verified at source/version/anchor level rather than requiring the first paragraph of a multi-paragraph anchor. Grounded-answer citation identity verification reached 1.0 on the 11 answer-bearing dev questions (2 missing-corpus questions abstain). This fixes false negatives; it does not approve any claim.

**V2 benchmark results (dev only, migrated SQLite copy; 13 questions, 1,633 passages, 3 sources; dataset sha `db09c462...`, corpus sha `b2be2edc...`).**

| Arm | Abstention | Coverage | Citation identity | Approved claims | Misleading fraction (mean) | Misleading count (mean) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Lexical retrieval | 0.1538 (2/13) | 0.8462 | n/a | n/a | n/a | n/a |
| Applicability-ranked | 0.2308 (3/13) | 0.7692 | n/a | n/a | 0.0923 | 0.4615 |
| Verifier-guided answers | 0.1538 (2/13) | 0.8462 | 1.0000 | 0.0 | 0.0923 | 0.4615 |

Lexical abstention improved from 1.0 to 0.1538 and coverage from 0.0 to 0.8462. The remaining two abstentions are dev-008/dev-013, Income Tax questions that correctly abstain because the local corpus has no Income Tax source. Verifier-guided failures: `applicability_failure` 3, `missing_income_tax_corpus` 2, `missing_professional_review` 8. All claims remain withheld because professional review is pending; citation identity is not claim approval. Adverse-authority coverage remains unmeasured (`not_measured_no_professional_labels`). Legal correctness is not measured.

**Priority 1 acquisition.** No new official source was acquired in this pass. Existing automatic-acquisition blockers remain recorded in `data/legal_sources/manual_acquisition_requests.json` (India Code HTML challenge; incometaxindia.gov.in HTTP 403); no access restriction was bypassed. Existing three authentic local sources remain pending professional review.

**Priority 2 semantic/hybrid environment.** Local PostgreSQL/pgvector ports were closed in this pass, so semantic/hybrid benchmark arms were not rerun. The bounded synthetic NIM report `data/evaluation/semantic_retrieval_report_v2.json` remains the available synthetic evidence: 33 synthetic passages, 26 queries, 59 embedding requests, model `nvidia/nemotron-3.5-embed-1b@preview-api-2026-10-20:2048`; lexical MRR 0.8347, semantic MRR 0.9722, hybrid MRR 0.9421; misleading hits at 10 were 10, 12 and 13 respectively. These are synthetic fixture measurements only, not legal-accuracy or superiority evidence.

**Priority 3 pilot.** Created `data/evaluation/advocate_methodology_pilot_v1.json`: 24 synthetic questions (12 dev, 12 held-out, disjoint family names) with reference-answer templates and required metrics for independent professional review. Templates are pending review; no reference answer or score is fabricated. Held-out families remain unused for tuning.

**Priority 4–5.** No training, fine-tuning, LTR fitting or new dataset authorization was triggered. Workflow, notice, drafting and grounded-answer boundaries are unchanged; the new retrieval ranking only reorders or labels candidates and still withholds unverified claims.

**Checks.** Backend full suite and Ruff are recorded after the final test fix; frontend lint, typecheck, 27 Vitest tests and production build passed. PostgreSQL migration/concurrency verification could not rerun because the local PostgreSQL ports were closed; prior verification on the same migration head remains historical evidence only.

**Outstanding blockers.** Authorized Taxonation responses and blinded review; professionally reviewed reference answers/labels; authentic judgments; Income Tax and other missing statutory corpora with professional review; local PostgreSQL/pgvector for semantic/hybrid reruns; training/owner authorization; full real pointer/keyboard browser verification.

## 19 December 2026 — complete document understanding, appeal intelligence and editable draft workspace

**P0 verification.** Branch `feat/m1-application-foundation`, HEAD `2b723e0` in sync with origin,
clean working tree at start. Full backend suite, Ruff and frontend checks rerun after this slice.
Remote Application CI trigger not available from this environment (no `gh` CLI); the workflow
still requires `workflow_dispatch` or a pull request to `main` per the earlier observation, so a
branch push alone may not create a run. No CI result is claimed for this commit.

**Priority 1 — complete document understanding (ADR 0038).** `backend/blackcoat/matter_understanding.py`
adds `GET /matters/{id}/processing-manifest`, `/understanding` and `/case-brief`. The manifest lists
every document version and every page, including a version that is available without page rows and
unreadable or uncertain OCR pages, with extraction method, extractor, confidence, processing status,
evidence references and explicit unresolved problems. Matter understanding runs local deterministic
notice extraction over extracted page text, extracts GSTIN/PAN/name candidates labelled
`unverified_extraction`, and combines recorded allegations, statements, evidence links, bundles,
validity checks, authority links and saved reconciliation runs. It reports
`local_processing_only=true`, `external_model_used=false`, `legal_conclusions_made=false`.
No confidential text is sent to an external model.

**Priority 2 — case brief.** `GET /matters/{id}/case-brief` returns a 12-item concise overview plus
expandable details with explicit provenance classes: departmental allegation, client-reported fact,
documentary evidence, verified fact, staff observation, AI hypothesis and advocate-approved
conclusion. It shows missing evidence, open investigation checklist items, potential issues and
decisions needing advocate approval, and preserves page references through the manifest.

**Priorities 3 and 4 — GST and Income Tax appeal intelligence.** Migration `20261218_0026` adds
`remedy_assessments`, `delay_condonation_records` and `pre_deposit_records` (55 tables total).
`backend/blackcoat/appeal_intelligence.py` adds `/matters/{id}/appeal-intelligence` routes:
possible procedural branches per regime (GST; separate `income_tax_1961` and `income_tax_2025`),
remedy assessments that are never auto-selected (advocate decision needs professional authority and
`expected_version`), delay-condonation records with calendar delay days and explicit missing
information (no invented cause or affidavit fact; limitation stays `not_concluded`, no presumption
that rectification extends limitation), and exact Decimal pre-deposit records by tax head and
component. Because the pre-deposit rate/limit/conditions are not professionally verified in the
governed corpus, the calculation returns `blocked` with the missing authority named (for example
CGST Act 2017 s. 107(6)). No practitioner statement is hard-coded as law.

**Priorities 5, 6 and 7 — editable draft workspace and consistency verification.**
`backend/blackcoat/drafting_workspace.py` adds paragraph edits (new immutable revision; earlier
approved revision invalidated and old approved export refused with 409), section regeneration,
persistent section locks that block edit/regeneration until unlocked, revision comparison,
`returned_to_staff` review decision, and `section_locks` in the draft view.
`backend/blackcoat/draft_consistency.py` runs inside `verify_draft_revision` and blocks approval on:
multiple GSTINs/PANs, a stated FY/AY not recorded in the matter, a currency amount absent from the
recorded reconciliation/source record, out-of-order statement-of-facts dates, prayer relief that
does not match the draft type, liability-admission language, or a missing annexure reference.
Independent authority verification is unchanged and combined with these consistency blockers.

**Priority 8 — synthetic fixtures.** `data/evaluation/synthetic_matter_scenarios_v2.json` records the
eight reusable synthetic matters (labelled synthetic, no authentic authority). Existing end-to-end
workflow tests and new negative tests cover invalidation, locks, wrong figures/year, wrong prayer,
unsupported quotation and contradictory new evidence.

**Priority 9 — TaxOS integration readiness.** `docs/taxos-integration-contract.md` records the draft
contract (identifiers, idempotency, authorization, privacy, event schemas, errors). No TaxOS code
was touched and no integration endpoints exist yet.

**Priority 10 — lawful source acquisition research.** `data/legal_sources/acquisition_research_2026-12-18.json`
records official URLs, public access, format and reuse notes for the Income-tax Act 1961, Income-tax
Rules 1962, Income-tax Act 2025, UP GST Act/Rules, IGST Rules, CBIC notifications/circulars and
official judgment sources, plus two AWS Open Data judgment datasets (CC BY 4.0 candidate mirrors,
provenance review pending). No access control was bypassed and no legal source was ingested in this
slice. The UP GST Rules consolidated text and a current IGST Rules text were not verified; India
Code reuse is restricted. Manual acquisition and professional review remain required.

**Known limits in this slice.** The new backend routes are not yet wired into the React workspace.
Point-wise paragraph approval (as distinct from whole-revision approval) and full prayer/relief
reconciliation against every reconciliation line remain partial. Draft types still include the
existing deterministic skeletons; the deterministic path is not claimed as client-ready generative
drafting quality. Pre-deposit and limitation calculations stay blocked until sources are verified.

**Verification results for this slice (19 December 2026).** Backend: 368 tests collected;
363 passed and 5 PostgreSQL concurrency tests skipped on SQLite; coverage 89.36% (85% gate);
Ruff check and format clean on `backend`. The 5 concurrency tests passed separately against
WSL PostgreSQL 17 on 127.0.0.1:55433. `scripts/verify_postgres_migrations.py` passed on the
same instance after updating the expected head to `20261218_0026`: upgrade with 58 tables and
no drift, downgrade to base, second upgrade, upgrade from 0020 with data preserved, constraints
and indexes, concurrent job claims, and PostgreSQL FTS. Frontend: lint, typecheck, 27 Vitest
tests and production build passed. Remote Application CI was not triggered by this environment
(no `gh` CLI; workflow triggers only on `workflow_dispatch` or a pull request to `main`).

## 19 December 2026 — professional workspace integration, drafting and consistency hardening

**Matter brief and processing manifest UI.** `frontend/src/MatterBriefPanel.tsx` loads
`/case-brief`, `/understanding` and `/processing-manifest`. It answers the twelve overview
questions, expands provenance-classified details, labels extracted identities as unverified,
and lists every document version and page including unreadable pages and versions without page
rows. Local-only and no-legal-conclusion flags stay visible on every view.

**GST and Income Tax appeal workspace.** `frontend/src/AppealWorkspace.tsx` connects the
`appeal-intelligence` routes. Regime selection is explicit: GST, Income-tax Act 1961 or
Income-tax Act 2025. Procedural branches remain advisory; remedy assessments are not concluded
until an advocate decides on the exact version; delay records show missing information and no
limitation conclusion; pre-deposit component totals render with blocked status and named missing
authority. The Income Tax view shows the missing governed-corpus limitation and never shares
provisions between the two Acts.

**Draft generation and editor.** Added template `gst_show_cause_reply` (16 templates) and a
`financial_reconciliation` section that reproduces only scalar fields from saved GST/Income runs
without certifying correctness. Blocked paragraphs carry `[UNRESOLVED]` markers and keep server
blockers. `DraftingWorkspace.tsx` now wires paragraph edit, section lock/unlock, section
regeneration, revision comparison, point-wise paragraph review and `returned_to_staff`. Server
authorization and exact-hash checks remain authoritative.

**Point-wise review persistence.** Migration `20261219_0027` adds `draft_paragraph_reviews`.
Each review stores `paragraph_state_sha256` (text plus finding/evidence/authority links) and
`revision_content_sha256`. Reviews become stale on paragraph change, revision invalidation or a
newer revision. A current `changes_requested` or `rejected` paragraph review adds
`paragraph_review_<decision>:<paragraph_id>` to the independent verifier's approval blockers.
Staff receive 403 and wrong-state submissions receive 409.

**Financial consistency hardening.** `draft_consistency_v2` extracts currency-prefixed
(`₹`, `Rs.`, `INR`), `5,64,000/-` suffix, two-decimal and financial-keyword-context amounts.
Dates, section/rule numbers, invoice identifiers, page numbers and ordinary integers are
excluded. Structured saved-run JSON figures are accepted; differences are blockers, never
liability admissions. Regression tests cover valid formats and non-amount exclusions.

**Source access recheck and TaxOS contract.** A HEAD-only recheck on 2026-12-19 recorded:
Income Tax host 403, recorded Gazette URL 404, UP GST and CBIC hostname timeouts, AWS Open Data
registry 200. No document was downloaded or ingested and no access control was bypassed. The
TaxOS contract now reflects paragraph reviews, `returned_to_staff`, the new template/section
and blocked appeal records; no TaxOS code changed.

**Verification (19 December 2026).** Backend full suite: 370 tests collected; 365 passed and
5 PostgreSQL-only concurrency tests skipped on SQLite; exit 0; coverage 89.36% (85% gate).
Ruff check and format clean on `backend`. PostgreSQL 17 (WSL, 127.0.0.1:55433):
`scripts/verify_postgres_migrations.py` passed with 59 tables, no drift, downgrade/re-upgrade,
upgrade from 0020 with data, constraints/indexes and FTS, single head `20261219_0027`; the 5
concurrency tests passed against the same instance. Frontend: lint, typecheck, 29 Vitest tests
(2 new panel tests) and production build passed.

**Limits and remaining work.** Browser verification of the three integrated synthetic matters
(upload through export, desktop and mobile, separate advocate/contributor/viewer accounts) was
not performed in this slice; UI behavior was checked by component tests and build only.
Draft generation remains deterministic evidence-bound generation; condonation, rectification,
stay, early-hearing and additional-submission templates stay blocked by default pending governed
law. Application CI dispatch was not available (no `gh` CLI or token) and a branch push does not
trigger the workflow. Lawful source ingestion remains blocked; pre-deposit and limitation
conclusions remain blocked.

## Checkpoint — verified hybrid generative drafting foundation (2026-12-19)

**Hybrid pipeline.** `hybrid_generation.py` builds a deterministic case packet from reviewed
findings, evidence links, allegations, chronology, financial runs, verified authorities and
adverse assessments; sends an alias-only JSON packet (UUIDs and hashes replaced by short
aliases with a server-side `_binding` map) to `nvidia/nemotron-3.5-super-vl-120b-a12b` via
the existing NVIDIA gateway; validates strict structured output; corrects at most twice; and
persists an immutable `HybridGenerationRun` proposal. It never writes the draft directly.
Routes cover generate, list, get, reject and apply. Apply requires verified output, latest
revision, unchanged snapshot and no active locks, then creates a new revision through the
existing workspace path and normal review/approval gates.

**Independent output verification.** Deterministic checks cover schema, section completeness,
traceable finding/evidence/authority ids, current version binding, altered figures, dates and
periods, incorrect party identity, statute/case/act-year citation hallucinations, chronology
contradictions, liability admissions, material issue coverage, adverse-authority handling,
prayer relief and remedy traceability. Failure after bounded correction preserves the draft;
model approval remains impossible.

**Legal knowledge graph.** `legal_graph.py` exposes read-only traversal over existing
relational links (matter → findings → evidence → versions, findings → authority links →
passages → source versions/sources → assessments) with adverse-authority and gap reporting.
No Neo4j or new graph store was added; this is not Graphify's repository graph.

**Learning export.** `learning_export.py` exposes `/matters/{id}/learning/export` with
instruction-tuning, contrastive-retrieval and learning-to-rank views gated on training
eligibility, consent, anonymization and provenance. Confidential matters are excluded by
default; override needs approved classification. No training or fine-tuning is triggered.

**Synthetic three-arm evaluation.** `scripts/evaluate_hybrid_drafting.py` and
`data/evaluation/hybrid_drafting_scenarios_v1.json` compare deterministic, retrieval-assisted
and verified hybrid drafting on two identical synthetic GST packets. Offline report
`data/evaluation/hybrid_drafting_report.json`: deterministic draft completeness 0.0 (missing
verified judicial authority), retrieval-assisted completeness 1.0 after 2 retrieval-added
links per scenario, both with factual fidelity 1.0, unsupported claim rate 0.0, financial
consistency 1.0, citation support 1.0, issue coverage 1.0, contradiction rate 0.0 and
verification rejection rate 0.0. Verified hybrid arm is marked `blocked_requires_confirm_live`
in the committed report because the live attempt stopped at the privacy gateway before the
alias-only packet change and was not re-run; live latency, tokens and cost are **not**
measured and no hybrid quality advantage is claimed. Writing quality and legal correctness
remain unmeasured pending blinded advocate evaluation.

**Verification in this checkpoint.** Focused backend tests: `test_hybrid_generation.py`,
`test_legal_graph_and_learning_export.py` and `test_migrations.py` passed (12 tests including
7 hybrid route/pipeline/verifier tests, 4 graph/export tests and 1 migration test); Ruff check passed on
`backend` and the evaluation script; migration drift check passed after aligning the
`decided_by_id` FK to `ON DELETE SET NULL`. Full backend suite, PostgreSQL migration and
concurrency rerun, frontend checks and browser review were not rerun in this checkpoint.

**Limits and unfinished work.** Frontend DraftingWorkspace hybrid panel and API wiring are
not implemented; browser workflows for desktop/mobile and advocate/contributor/viewer accounts
were not run; live NVIDIA hybrid generation and measurement are still pending; AWS Open Data
candidate evaluation record is not added yet; Application CI dispatch remains unavailable
(no `gh` CLI or token); legal-source acquisition for Income Tax/UP GST/IGST stays blocked;
no main merge, deployment, TaxOS modification, confidential inference, paid overuse, training
or autonomous filing occurred.

