# Competitive legal intelligence benchmark programme

Status: framework and draft development seed only. No comparative results exist and no superiority claim is made.

## Objective

Compare BlackCoat V2 and Taxonation.ai on expert-validated GST and Income Tax legal answer quality for the professional practice areas of Advocate Subodh Kumar Srivastava. Comparison is valid only with fair, independently reviewed, blinded evidence.

## Systems in scope

1. Existing lexical retrieval.
2. Semantic retrieval.
3. Hybrid RAG.
4. Applicability-ranked retrieval.
5. Verifier-guided legal answers.
6. Future trained ranking models (blocked until reviewed data and approval exist).
7. Taxonation.ai responses obtained only through authorized normal product usage.

Do not scrape, extract or imitate Taxonation.ai's proprietary database, prompts or source code.

## Question programme

- Target: at least 200 independently reviewed questions, built progressively from a smaller development set.
- Categories: GST reconciliation and clerical discrepancies, ITC mismatch, supplier amendments, blocked-credit disputes, e-way bill disputes, notice validity, appeal limitation, Income Tax scrutiny and reassessment, natural justice, rectification, recovery and stay, penalty and interest, NRI taxation.
- Splits: `dev`, `validation`, `held_out`. Families and case/document identities must not cross splits.
- The final `held_out` comparison set is never used for tuning. It requires two independent reviewers per item.
- Draft seed: `data/evaluation/competitive_benchmark_questions.json` (13 draft development prompts, unreviewed, no reference answers; validation and held-out splits empty).
- Methodology pilot: `data/evaluation/advocate_methodology_pilot_v1.json` (24 synthetic questions: 12 dev, 12 held-out, disjoint scenario families, reference-answer templates pending independent professional review; no reference answers or scores fabricated).

## Equalization and blinding

- Use the same question wording, relevant dates, procedural posture and available evidence for every system.
- Capture responses before revealing system identity where possible; score records must carry `blinded: true` to be aggregated by `backend/blackcoat/competitive_eval.py`.
- Score with a rubric, not an overall impression. Record professional omissions, unsupported propositions and incorrect abstention separately.
- Taxonation.ai runs must be authorized, lawful normal usage, documented with date, plan and prompt text so the comparison is reproducible.

## Measures

Legal answer correctness; material omission rate; citation authenticity; citation-to-claim support; temporal applicability; jurisdictional applicability; financial calculation accuracy; adverse-authority coverage; unsupported proposition rate; correct abstention; answer coverage; professional drafting quality; cost and latency.

Report by legal category and difficulty, with paired bootstrap uncertainty. A measured difference is an estimate on the reviewed set, not a superiority claim and not legal certainty.

## Current limits

- No authenticated Taxonation.ai comparative data.
- No professionally reviewed benchmark labels or expert reference answers.
- No final held-out set.
- No comparative result has been computed. Synthetic retrieval metrics elsewhere in the repository are not legal accuracy evidence.
- V2 dev benchmark (`data/evaluation/legal_benchmark_report_v2.json`) is dev-only diagnostic evidence: lexical coverage 0.8462/abstention 0.1538; applicability and verifier-guided misleading fraction 0.0923; all verifier claims withheld pending professional review; 2 Income Tax questions abstain for missing corpus. Semantic/hybrid synthetic fixture evidence is in `data/evaluation/semantic_retrieval_report_v2.json` and is not a legal-accuracy claim.
