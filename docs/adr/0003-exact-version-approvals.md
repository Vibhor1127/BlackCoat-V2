# ADR 0003 — Exact-version approvals with separation of duty

Date: 2026-12-12
Status: accepted

## Context

Document versions are immutable, but a professional decision must attach to one exact
version. A decision recorded against a document in general would silently carry over to a
newer file, which is unsafe for legal work.

The matter roles are owner, contributor, reviewer and viewer. Contributors produce document
versions; reviewers approve or reject them.

## Decision

1. A `document_approval` row records `document_id`, `version_id`, `version_number`,
   `approver_user_id`, `decision` (`approved` or `rejected`), an optional note and a timestamp.
2. One decision per approver per version (`uq_document_approval_reviewer`). A repeat decision
   returns `409`.
3. Only the latest version can be reviewed. A review of an older version returns `409`.
4. A reviewer cannot approve a version they uploaded. This includes the matter owner, who
   returns `403` for a self-review.
5. Approvals of an older version stay in the record but are marked `superseded` in API
   responses. The document `approval_state` reflects only the latest version, therefore a new
   version resets the state to `unreviewed`.
6. `document.approve` is a separate matter action. Contributors do not have it; owners and
   reviewers do. Every decision writes an audit event (`document.version_approved` or
   `document.version_rejected`).

## Consequences

- The frontend hides review controls unless the server-reported matter role allows approval
  and the latest version was uploaded by another user. The server re-checks both conditions.
- Approval is professional review of a document version, not professional approval of a legal
  conclusion. BlackCoat Guard still blocks professional approval and external communication as
  model operations.
- Stale approvals must never be presented as current approval of a newer file.
