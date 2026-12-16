# ADR 0028 — Administration, integrated report, drafting readiness and learning foundation

## Status

Accepted — 16 December 2026.

## Decision

### Judicial acquisition hardening

- Official judgment fetch validates the allowlist, HTTPS scheme, credentials,
  resolved IP addresses and redirect destination. Any non-public resolved
  address is blocked to prevent SSRF.
- Judgment import runs the configured malware scanner. ClamAV-confirmed
  infection or an unavailable configured scanner rejects the file. In
  development without a scanner, the import stays quarantined and unreviewed
  and the warning is recorded; it is never an approved authority.
- The administrator workspace exposes manual PDF upload, authorized official
  URL import, SHA-256, metadata/provision/topic candidates, duplicate errors,
  review queue, original document inspection, acceptance/rejection with a
  reviewer note and provenance.

### Model configuration

- `model_configurations` stores enablement, emergency disablement, approved
  model identity, revision, capabilities, embedding dimensions, token/cost/rate
  limits and usage-related settings.
- API keys stay server-side environment secrets. The configuration API returns
  only whether a key is configured. Live enablement fails unless the key is
  present, the model is approved in the server registry, the revision is
  recorded and emergency disablement is off.
- A controlled live evaluation script exists with synthetic queries and
  synthetic/public passages. It refuses live calls without explicit
  confirmation and does not assume fine-tuning rights.

### Integrated report and drafting

- The integrated matter report has 15 connected sections from notice validity
  and limitation through evidence, reconciliation, authorities, grounds,
  remedies, missing information and advocate questions. It binds conclusions to
  the latest GST/Income Tax run and flags advocate notes on older runs as
  invalidated when a newer financial run exists.
- Drafting readiness produces deterministic skeletons with the required chain
  FACT → EVIDENCE → LEGAL ISSUE → STATUTORY PROVISION → JUDICIAL AUTHORITY →
  APPLICATION → COUNTERARGUMENT → RELIEF. It stays blocked while facts,
  authorities, reviews or adverse-authority analysis are unresolved and never
  permits filing.

### Learning dataset foundation

- `learning_examples` captures original classification, factual interpretation,
  AI suggestion, staff/advocate corrections, reason, evidence, law, accepted or
  rejected arguments, correctness category, training eligibility and explicit
  data authorization.
- Training eligibility requires explicit authorization. Advocate corrections
  require professional authority. Automatic training remains disabled until
  sufficient authorized data, evaluation and approval exist.

## Consequences

These are foundations, not autonomous acts. The advocate remains the final
decision-maker and BlackCoat never files, sends or trains automatically.
