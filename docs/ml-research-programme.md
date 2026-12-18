# Advanced ML research programme

Status: frameworks and research governance only. No supervised, contrastive or transfer training has started. No paid GPU usage is authorized.

## Learning-to-rank framework (Priority 4)

`backend/blackcoat/ranking_research.py` defines:

- feature schema: lexical overlap, embedding similarity, exact section match, temporal compatibility, jurisdiction, proceeding type, material factual similarity, verified citation support, authority hierarchy;
- a transparent deterministic baseline that ranks candidates and never drops adverse authorities;
- a professionally judged dataset validator that rejects duplicate pairs, non-professional labels, invalid relevance grades and case-family split leakage;
- training blockers requiring explicit owner approval, at least 50 professionally reviewed pairs, a held-out split, no leakage and valid reviewer provenance;
- evaluation of MRR, nDCG@K, Recall@K, misleading-authority rate and adverse false-rejection rate.

`scripts/ltr_experiment.py` reports readiness to `data/evaluation/ltr_framework_status.json`. Its current status is blocked because no professionally judged dataset exists. The deterministic metric smoke check is not a research result.

## Contrastive and transfer research (Priority 5)

No trainable encoder is selected or downloaded. Candidate Indian legal-domain encoders must pass licence, architecture, data-protection and local deployment review before use. Do not assume the hosted NVIDIA inference endpoint supports fine-tuning.

Planned pipelines (skeletons only, no training code):

- legal entity recognition;
- notice classification;
- passage relevance classification;
- contrastive legal retrieval with hard-negative mining;
- domain adaptation and transfer learning.

Contrastive examples must separate genuinely relevant legal passages from superficially similar but legally inapplicable passages. Hard negatives may include authentic-but-inapplicable, superseded or different-jurisdiction authorities, but genuine adverse authority that remains legally relevant is never labelled a negative merely because it weakens an argument.

### Dataset card requirements

Every future dataset records: purpose, source/provenance, consent and anonymization status, licence, annotation guidelines, reviewer qualifications, inter-reviewer agreement, label distributions, family grouping for split separation, excluded material and known bias. Splits are grouped by case or document family, not shuffled by passage.

### Model card requirements

Every future model records: base encoder and licence, training data version, task, metrics on dev/validation/held-out, subgroup results, misleading-authority and adverse-rejection behaviour, latency and hardware, calibration/limitations, failure modes, privacy review and rollback plan.

### Promotion gates

1. Reviewed, leak-free dataset with documented consent and provenance.
2. Deterministic baseline comparison using the same splits and metrics.
3. Improvement that survives held-out evaluation and uncertainty reporting.
4. No regression in adverse-authority preservation, citation support or privacy.
5. Explicit owner approval for compute/training and independent review.
6. Registered experiment record, model card and rollback path.

## Model intelligence evaluation (Priority 8)

`data/evaluation/model_intelligence_evaluation_plan.json` freezes the selective plan for verified NVIDIA candidates (Nemotron 3.5 Super VL, Nemotron 3 Ultra, Nemotron 3.5 Lightning, Nemotron 3.5 Embed 1B and 8B). No new live comparison was run. Existing activation decisions remain in `data/evaluation/model_selection_matrix.json`. The largest model is not selected automatically, cascades require measured benefit, paid usage needs explicit approval, and confidential external inference stays disabled behind BlackCoat Guard.

## Active learning and calibration (Priority 7)

`backend/blackcoat/active_learning.py` prioritizes examples for review when retrieval confidence is low, authorities conflict, classifications disagree, conclusions are unsupported, drafting quality is poor or reviewers disagree. Training eligibility requires recorded consent, anonymization, provenance, an explicit eligibility mark, an explanation for reviewer disagreement and owner approval. Calibration reports Brier score, expected calibration error and selective-prediction curves only on labelled data; conformal readiness requires at least 200 calibration examples. No certainty percentages or probabilities of winning a case are produced.

## Independent verification (Priority 6)

`backend/blackcoat/verifier.py` deterministically checks facts against evidence, amounts against reconciliation, citation identity, exact passage support, version hash and status, jurisdiction, professional review, exceptions, contradictory evidence, inappropriate admissions and remedy predicates. Unresolved claims are withheld; adverse authorities stay visible. The drafting model is never the sole judge of its own answer.
