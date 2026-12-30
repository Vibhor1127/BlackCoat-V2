# ADR 0018 — Governed legal reasoning and argument intelligence

Date: 2026-12-14
Status: Accepted

## Context

After M2b, a matter record held client explanations, evidence, facts, issues,
grounds and remedies, but no governed link from a legal issue to an exact
statutory passage or judicial decision. Citations could exist as free text,
professional experience could be mistaken for verified law, and a workflow
approval was withdrawn wholesale by any material change, whatever it touched.

## Decision

1. **Authority is a governed link, not a string.** `LegalAuthorityLink`
   snapshots the source, exact version, passage, anchor, page, paragraph,
   jurisdiction, effective period, snapshot applicability, verification state,
   professional-review state and link role (`supports`, `contradicts`,
   `distinguishes`, `neutral`). It binds a finding, a statutory condition or an
   argument. A link is created from a passage id or from a citation that
   resolves to a governed passage; a citation with no passage is refused with
   422. The read path re-checks the source version and reports current
   applicability beside the snapshot, so identity, applicability and support
   are never conflated.

2. **Favourable and adverse are assessed, never filtered.** An
   `AuthorityAssessment` records a role (`supporting`, `adverse`,
   `distinguishable`, `binding`, `persuasive`, `unresolved`), binding state,
   similar and differing material facts, the statutory version read, whether
   the passage supports, and whether later treatment is known. Treating an
   authority as adverse or distinguishable requires the differing facts in
   writing. Confirming an assessment needs professional authority. Grounds
   report supporting and adverse counts together.

3. **Statutory conditions are decided by people, versioned.** A
   `LegalCondition` belongs to a recorded legal issue and carries one of
   `satisfied`, `not_satisfied`, `disputed`, `unknown`, `not_applicable`. A
   decided state needs linked evidence or a governed authority; a disputed
   state needs a written note. Updates carry `expected_version` and return 409
   on a stale write. Professional review is a separate act by a holder of
   professional authority.

4. **Arguments are potential until approved.** A `LegalArgument` attaches to a
   recorded ground or remedy and starts `potential`. Review can mark it
   `verified`, or `advocate_approved` — both need professional authority and
   at least one governed supporting authority link (tightened on 2026-12-15 so
   no unsupported argument can be labelled verified), and a counterargument
   can never be advocate-approved as the office case. No argument level may be
   derived from professional experience alone.

5. **Validity checks never declare invalidity.** The 11-check framework in
   `data/professional/legal_validity_checks.json` declares
   `professional_experience` authority and cannot promote itself to law. A
   check result is one of `not_examined`, `confirmed_defect`,
   `potential_objection`, `verified_requirement`,
   `unresolved_interpretation`, `advocate_approved`, `no_defect_found`.
   `confirmed_defect` and `potential_objection` need the exact document
   version or a governed authority link. `advocate_approved` needs
   professional authority. No endpoint returns a declaration that a proceeding
   is void; that legal conclusion stays with the advocate.

6. **Precedents are records tied to governed sources.** A `JudicialDecision`
   requires a governed source of type `judgment`, `reuse_allowed`, and the
   exact source version. It is created `unverified`/`pending`. Treatments are
   append-only. Review is limited to the system administrator, and a
   `synthetic=true` scenario can be recorded for tests but the review endpoint
   always refuses to approve it. No case law is fabricated and no proprietary
   judgement text is stored.

7. **Grounds and remedies are separate records.** `GroundDetail` holds
   material facts, defect, distinguishing factors, missing information and the
   proposed argument beside the finding, with its own version.
   `GroundRemedyLink` joins one recorded ground to one recorded remedy.

8. **Reconciliation is decimal and never admits liability.** A
   `ReconciliationItem` stores demand and disputed amounts as exact decimals.
   `admitted_amount` is always `None` on create, whatever the payload says,
   and the summary reports `admitted_total` as `0.00`. No LLM is used as a
   calculator and no disputed amount becomes an admitted liability.

9. **Invalidation is narrow, with named broad triggers.** At approval time the
   workflow snapshots explicit `ApprovalDependency` rows (subject type and id)
   for evidence links, finding reviews, statements, documents in bundles, and
   the M2d subjects (authority links, assessments, conditions, arguments,
   validity checks, ground remedies, reconciliation items). A later change
   withdraws only approvals that depend on the changed subject, unless the
   change is one of the broad triggers: a new allegation, contradictory
   evidence, a rejected finding review, a contradicting authority link, a
   condition becoming disputed or not satisfied, or a confirmed validity
   defect. Nothing is deleted; `invalidated_at` is stamped.

10. **Adaptive questions are bound to the rules version.** The deterministic
    rule file carries a `version`. `InterviewQuestion.rules_version` stores
    the exact version at creation for `adaptive_rule` origin questions, and an
    unknown rule code is refused with 422. Suggestions return the real file
    version, not a hardcoded string. The NIM question provider still returns
    501 and stays closed.

## Consequences

- A ground can carry a checked citation and its adverse authority together,
  which is the precondition for the M2e draft workspace.
- The judgment corpus remains empty until reviewed, reusable sources are
  supplied; `data/legal_sources/judgments/README.md` records the ingestion
  rules and the 11 priority issues.
- Research programme items stay candidates only; nothing here promotes them.
- PostgreSQL remains authoritative; migration `0017` adds 11 tables and one
  column and satisfies the no-drift check.

## Rejected alternatives

- Storing citations as free text on a finding: unverifiable and unversioned.
- Treating a validity defect as a system declaration of invalidity: a legal
  conclusion the advocate must own.
- Approving a synthetic precedent for convenience in tests: would let a
  fabricated case enter authority.
- Broad invalidation on every change: safe but unusable; narrow invalidation
  with named broad triggers keeps approvals meaningful.
