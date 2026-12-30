# ADR 0033: Privacy security review, live synthetic verification and grounded answer workspace

Date: 17 December 2026
Status: Accepted

## Context

Commit `f7bb321` delivered the deterministic privacy gateway, model matrix, trial NIM provider, semantic retrieval and grounded answer boundary. Before advancing to broader legal knowledge work, the gateway needed an independent bypass review and the positive AI path needed live verification through the real provider. The grounded answer boundary also needed to connect to the matter report and drafting workflow without becoming a generic chatbot.

## Decisions

### 1. Protected grounded-answer request contract

`POST /api/v1/legal/answers/grounded` is the only grounded-answer contract. The former GET endpoint was removed (405). Research questions travel in a JSON body with authentication and CSRF protection, so they do not enter query strings, browser history or access logs. Optional `propositions` are checked deterministically against exact passages returned by the boundary and independently verified citations. Unsupported propositions are rejected and recorded; they do not become findings.

### 2. Classification change needs audited approval provenance

A matter cannot be treated as non-confidential merely because a caller writes a label on it. New columns `data_classification_basis`, `data_classification_approved_by_id` and `data_classification_approved_at` (migration `20261217_0024`) record who approved the change, the basis and the time. Only an owner with professional authority or an administrator may call the audited classification endpoint. Drafting assistance refuses matters without stored approval provenance. Existing matters default to `confidential_client`.

### 3. Privacy gateway fail-closed hardening

- Public legal text containing personal identifiers is refused, not silently sanitized.
- Unicode compatibility forms (NFKC) are normalized before identifier checks; full-width or compatibility variants fail closed.
- Identifier checks cover case and separator variants for PAN, GSTIN, phone numbers and related patterns.
- Placeholder restoration is strict: unknown, cross-matter or duplicated placeholders are rejected rather than restored.
- Matter identifiers are bounded in placeholder scope.
- External confidential processing remains disabled. Forged synthetic labels on direct provider calls do not bypass the guard policy; trusted paths still sanitize and restore only within the allowed matter scope.
- Vision safety checks reject unapproved categories, non-local/non-image URLs, SVG or active markup and embedded metadata. Image-embedded pixel identifiers cannot be read by this gateway; this remains an explicit limitation controlled by category refusal, source attestation and metadata checks.
- Indirect identification from rare financial values and dates is reduced by deterministic detection and matter-scoped placeholders but cannot be guaranteed by pseudonymization; no claim of guaranteed anonymity is made.
- Logging and error responses use stable codes and do not include raw matter text or keys. Audit events record tokens, hashes and decisions, not raw text. Identity mappings remain encrypted locally; the key is server-side configuration and never returned to callers.
- Embedding, translation and inference share the guard. Translation and disabled model routes remain off. Direct gateway invocation is reviewed through tests that call handlers/services and exercise mixed content, classification forgery and unusual identifier formats.

### 4. Live synthetic verification evidence

`scripts/verify_live_end_to_end.py` ran one bounded positive request through the actual NIM provider, guard, grounded boundary and drafting assist path using only synthetic data. The evidence is in `data/evaluation/live_end_to_end_report.json`: Super VL model selection, 1 provider request, 241 prompt and 119 completion tokens, structured output validation, sanitization and restoration, preservation of amount/date/name/PAN/section reference, confidential refusal with zero network calls, timeout/provider-error handling, exact citation preservation, rejected unsupported proposition and correct abstention.

A real browser positive test on a temporary SQLite database then opened an approved synthetic matter, loaded a draft revision and requested wording assistance. The UI showed `Fidelity checks passed`, `Human review required`, sanitized entities and 241 prompt / 119 completion tokens from the live Super VL call. The suggestion was not applied, saved or approved.

### 5. Grounded answer workspace integrated with report and drafting

`GroundedAnswerWorkspace` is embedded in `ReportWorkspace`, pre-filled from report issues and linked to `DraftingWorkspace`; no separate chatbot exists. It displays:

- established facts, disputed/unreviewed facts and linked evidence;
- exact statutory passages with version hash, applicability and professional review state;
- supporting authorities, adverse authorities and the authority chain;
- temporal and jurisdictional applicability, missing documents, uncertainty, abstention, blockers and advocate review;
- clear labels separating retrieved evidence, AI/staff hypotheses and professionally reviewed records.

The grounded route accepts optional `matter_id` only after the same matter-access check as other matter routes. It reads findings, evidence links and authority links as unreviewed context unless a finding already carries a recorded review. It never turns matter facts into a legal conclusion.

### 6. Retrieval evaluation expanded but not promoted

`data/evaluation/semantic_retrieval_benchmark_v2.json` has 33 synthetic passages and 26 queries split into 14 dev and 12 held-out cases, covering misleading and adverse authorities, historical versions, jurisdiction, multi-relevant and unanswerable questions. Live evaluation (`data/evaluation/semantic_retrieval_report_v2.json`, 59 embedding requests, 1597 passage prompt tokens, 290 query tokens) shows recall@10 1.0 for semantic and hybrid, but misleading-authority hits at depth 10 remain high for every retriever (held-out: lexical 6, semantic 8, hybrid 8). Misleading-authority retrieval is a critical evaluation failure, so lexical FTS remains the default and semantic/hybrid stay opt-in. No threshold is tuned from held-out cases.

## Consequences and limitations

- The local registry contains ingested CGST Act, IGST Act and CGST Rules originals with hashes, but zero professional review records; professional verification is not claimed.
- UP GST, IGST Rules, notifications, circulars, Income Tax legislation and procedural instructions are queued for lawful manual acquisition in `data/legal_sources/acquisition_queue.json`.
- No authentic judgment corpus is stored. Ten research categories are queued for manual official acquisition in `data/legal_sources/judgments/acquisition_queue.json`; no case name, citation or holding is invented.
- Image-embedded identifiers, indirect inference and completeness of adverse-authority search remain limitations.
- Live verification consumed trial allowance on synthetic data only; no confidential external inference, paid usage, training, merge or deployment occurred.
