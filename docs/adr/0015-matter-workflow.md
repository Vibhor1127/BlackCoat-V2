# ADR 0015 — Matter lifecycle, checklist and bound approvals

- Status: accepted
- Date: 2026-12-14
- Related: ADR 0014 (advocate methodology baseline)

## Context

The methodology defines a nineteen-stage matter lifecycle and a twenty-step investigation. Until
now a matter had no stage, so progress lived in people's heads. Two risks follow: work can move
to drafting before the facts are checked, and an approval can outlive the facts it approved.

## Decision

1. Stage is stored on the matter, and every change is appended to `matter_stage_transitions`
   with actor, from-stage, to-stage, kind and reason. A stage change is also an audit event.
2. Transition kinds are derived, never supplied by the caller: `advance` to the next stage,
   `return` to an earlier stage, `exception` when stages are skipped.
3. Returns require a reason and are not blocked by entry prerequisites. If they were, a matter
   could never be reopened after new evidence. Entry prerequisites apply to advances.
4. Exceptions require a reason and are audited. Staff contributors may move a matter only up to
   the end of preparation; only an owner or reviewer may take it further.
5. The checklist is the twenty investigation steps, stored per matter. Each item has status,
   evidence text, a reviewer comment and a version. Updates use an expected version so two
   editors cannot silently overwrite each other.
6. An approval stores the SHA-256 of the checklist items it relied on. A later change to status
   or evidence makes the approval stale, and the drafting stage cannot be entered without a
   fresh, matching approval. Approvals are append-only.
7. A reviewer cannot approve a checklist they edited. There is no AI approver.
8. Stage never restricts reading. Any member can inspect the workflow at any stage.

## Consequences

- The lifecycle is visible and auditable, and the drafting gate depends on current facts.
- The stage order is fixed to the baseline. A per-matter variation is a reasoned exception, not
  a separate workflow engine; a future baseline version can change the order with a new file.
- Stage titles and step-to-stage mapping live in the methodology baseline only; the workflow
  module reads them from the cached, validated loader.
- A reasoned exception may bypass checklist prerequisites, never an approval gate.
- A stage change takes a row lock on PostgreSQL, so two changes cannot interleave.
- The workflow screen was reviewed at desktop and mobile widths. Controls are hidden by role,
  but the server remains the only security boundary.
