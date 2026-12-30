# ADR 0016 — Immutable client statements and exact evidence links

- Status: accepted
- Date: 2026-12-14
- Related: ADR 0014 (methodology baseline), ADR 0015 (matter workflow)

## Context

The advocate interviews the client before facts are settled. An interview record must show who
said what, who recorded it, what changed later and why. It must not let a client assertion become
a verified fact, and it must not lose an earlier version when the client corrects the account.

## Decision

1. Interviews are matter-scoped sessions with a regime (`gst` or `income_tax`). At creation, the
   session copies its questionnaire from the versioned file, so later edits to the template do not
   silently change an interview that already happened.
2. Statements are immutable rows. A correction inserts a new row with `version + 1`,
   `supersedes_id`, the recorder and a mandatory reason. History returns every version.
3. Each statement carries an authority derived from its kind, restricted to the method's fact
   classes. `verified_fact` and `advocate_approved_conclusion` cannot be set at creation. Attaching
   a document does not promote a statement.
4. Evidence links store matter, document, exact document version and an optional page. A version
   from another matter is refused. A newer document version marks the older link as superseded in
   the response; the row is kept.
5. All writes need `interview.write`; reading needs matter read access. Reviewing is a separate
   action for a later slice.

## Consequences

- The interview record is auditable and honest about uncertainty.
- Statements do not silently become facts, so the advocate still decides what is established.
- The template is professional experience, not law; it is stored with a version and an authority
  label and is not returned by legal retrieval.
