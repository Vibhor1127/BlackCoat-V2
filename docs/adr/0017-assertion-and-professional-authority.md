# ADR 0017 — Assertion authority, professional authority and the evidence chain

- Status: accepted
- Date: 2026-12-14
- Context: M2b client interviews (backend only) and the M2 directive of 2026-12-14.

## Problem

Three confusions can turn preparation into a false record:

1. A staff view formed during preparation is filed as an ordinary observation, so a
   preliminary conclusion later reads like something the office saw.
2. Being the owner of a matter is treated as professional authority, so an
   administrative role can approve a legal strategy.
3. The existence of a document is treated as proof of a legal proposition, so a
   document list quietly becomes a set of findings.

## Decision

### Assertion authority is a property of the kind

`staff_preliminary_conclusion` is its own fact class with its own authority. It is
not `staff_observation`. `departmental_allegation`, `documentary_evidence`,
`candidate_fact` and `ai_hypothesis` are separate classes too. The methodology
baseline now lists ten classes; the loader still requires the original seven, so
an old baseline remains valid.

A statement can never be created with `verified_fact` or
`advocate_approved_conclusion`. Verification is a separate act by an authorised
professional. A review status (`supported`, `contradicted`, `needs_clarification`,
`accepted`, `rejected`) sits beside the statement; it never edits the client's
words.

### Professional authority is granted, never inferred

`matter_memberships.professional_authority` (migration `0015`) is set explicitly.
`has_professional_authority` requires a membership with that flag and an action the
membership role allows. Workflow approvals, statement reviews and finding reviews
require it. Matter ownership alone returns 403 with a message that says so. An
administrator keeps authority, because the flag cannot be granted without one.

Matter views expose `professional_authority`, so the interface explains the
refusal instead of hiding the button for an unexplained reason.

### The chain is explicit and ordered

`investigation_findings` stores one node per step:

    departmental allegation -> client explanation -> documentary evidence ->
    candidate fact -> reviewed fact -> legal issue -> potential ground -> remedy

An allegation is `departmental_allegation`. A client explanation must cite one
recorded statement version, and its text is copied from that version, never typed
again. Documentary evidence must name an exact version. A legal issue must follow a
recorded fact; a ground must follow a fact, issue or ground; a remedy must follow an
issue or ground. A factual node cannot hang below a legal conclusion.

`reviewed_fact` cannot be created directly. It appears only when an authorised
professional accepts a candidate fact that has at least one evidence link. Evidence
links (`finding_evidence`) name the matter, document, exact version, page and
whether the evidence supports or contradicts.

### Review is point-wise and bound

`finding_reviews` is append-only. Each decision stores the finding version and a
SHA-256 hash of the finding text and its sorted evidence set. A later change makes
the earlier decision `stale` in every view; nothing is rewritten.

Decisions: accept, reject, correct, request evidence, request clarification, request
research, return to staff. A correction appends a new finding version with the
corrected text and marks the old one `superseded`.

### Material change withdraws approvals

`workflow.invalidate_approvals` stamps `invalidated_at` and a reason on live
`matter_workflow_approvals` after a material change: a new allegation, new finding
evidence, or a review decision. An invalidated approval is never current, adds no
gate bypass, and stays in the history. `_current_approval` ignores it.

### Adaptive questions are rules, not inference

`data/professional/interview_adaptive_rules.json` holds versioned rules. Each rule
names a condition over deterministic signals: regime, allegation count, provision
text, amount, missing documents, contradictions, statement kinds, document count
and completed investigation steps. Each suggestion returns the rule id and the
signal that fired. The deterministic provider is the only active provider; the
`nim_assisted` provider answers 501 and states that external inference is not
active. A suggestion is added to the session explicitly and records its origin.

### Preliminary report

`GET /matters/{id}/investigation/report` assembles twelve sections from the record.
It marks unverified findings, stale reviews, contradictions and missing documents.
It never produces a reply, an appeal or a recommendation that depends on an
unverified fact.

## Consequences

- The chain can be incomplete. That is visible: the report lists what is missing
  rather than filling it.
- Staff cannot verify their own conclusions. They can propose a candidate fact with
  evidence and ask for a review.
- An approval can be withdrawn without deleting the record of who approved what.
- A matter with no professional-authority member cannot reach drafting. The fix is
  an explicit grant, not a role change.

## Verification

`test_investigation.py` covers authority per kind, the prohibition on direct
reviewed facts, evidence requirements, the 403 for an owner without authority, stale
binding after a change, approval invalidation, correction versions, bundle ordering,
cross-matter isolation, the report and the adaptive rules. `test_workflow.py` adds
the ownership-versus-authority test. `test_interviews.py` adds the preliminary
conclusion class and the statement review boundary.
