# TaxOS integration contract (draft, not implemented)

Date: 2026-12-19
Status: design only. TaxOS Core is not modified or integrated by this slice.

## Boundary

TaxOS Core owns central client management, staff management, compliance,
communication and general office operations.

BlackCoat owns legal investigation, legal knowledge, litigation matters,
professional drafting and legal approvals.

Integration must never bypass BlackCoat authorization, matter access,
BlackCoat Guard or the privacy gateway. No confidential matter text leaves the
approved boundary.

## Identifiers

| Field | Meaning |
| --- | --- |
| `external_client_id` | Client identifier owned by TaxOS |
| `organization_id` | Organization/tenant identifier owned by TaxOS |
| `external_matter_id` | Matter identifier owned by TaxOS, unique per organization |
| `blackcoat_matter_id` | BlackCoat matter UUID returned on creation |
| `document_version_ref` | `{ document_id, version_id, sha256 }` from BlackCoat |

## Draft request/response contracts

### Create matter

`POST /api/v1/integration/matters` (future, authorized service identity)

Request: `organization_id`, `external_client_id`, `external_matter_id`,
`title`, `jurisdiction`, `regime`, `idempotency_key`, `data_classification`.

Response: `blackcoat_matter_id`, `status`, `created` (bool, false on
idempotent replay), `stage`, `authorization_scope`.

Rules: unknown classification is refused; client-confidential matters are
created with local-only processing; a replay with the same `idempotency_key`
returns the same matter without creating a duplicate.

### Matter status

`GET /api/v1/integration/matters/{blackcoat_matter_id}`

Response: `status`, `stage`, `missing_documents`, `open_staff_tasks`,
`pending_professional_reviews`, `draft_statuses`, `approved_export_refs`,
`deadline_proposals` (all `not_concluded` until verified), `updated_at`.

### Missing-document request

`POST /api/v1/integration/matters/{id}/missing-documents` records a request
for a document. It carries `requested_items` with reason and source. It never
creates legal findings or admissions.

### Staff task suggestion

Response object only: `task_type`, `title`, `reason`, `stage`,
`requires_professional_approval` (bool). A suggestion never executes an action.

### Professional review request

`professional_review_request`: `subject_type` (`finding`, `draft_revision`,
`remedy_assessment`, `statement`), `subject_id`, `content_sha256`, `reason`,
`requested_by`. Only a BlackCoat user with professional authority may decide;
TaxOS cannot approve on behalf of an advocate.

### Deadline proposal

`deadline_proposal`: `label`, `proposed_date`, `basis`, `statutory_version`,
`verification_state` (`blocked` until a governed source is professionally
verified), `requires_advocate_approval=true`.

### Draft status and approved export

`draft_status`: `draft_id`, `revision_number`, `status`, `content_sha256`,
`source_snapshot_sha256`, `blocking_reasons`, `approval_state`.

`approved_export_ref`: `export_id`, `draft_id`, `revision_id`,
`content_sha256`, `format`, `generated_at`, `sha256`. An outdated or
invalidated revision is never returned as an approved export.

## Authorization

- Service identity authenticates; it is mapped to a BlackCoat organization.
- Matter scope is explicit: the service may read/write only matters linked to
  its `organization_id`.
- Professional approval requires a mapped advocate with professional authority;
  the integration cannot grant that flag or change permissions.
- Privacy: confidential matters stay local; only approved public/synthetic
  classification may reach an authorized external provider.
- All writes are idempotent (`idempotency_key`) and audited in the BlackCoat
  audit ledger.

## Event schemas

Envelope: `event_id`, `event_type`, `occurred_at`, `organization_id`,
`external_matter_id`, `blackcoat_matter_id`, `actor_id`, `payload_sha256`.

Events: `matter.created`, `document.version_available`,
`document.extraction_issue`, `understanding.updated`, `report.updated`,
`remedy.assessment_recorded`, `condonation.recorded`,
`predeposit.blocked`, `draft.revision_created`, `draft.verification_blocked`,
`draft.approved`, `draft.invalidated`, `export.approved_generated`.

## Errors

| HTTP | Code | Meaning |
| --- | --- | --- |
| 400 | `invalid_contract` | Missing or invalid field |
| 401 | `unauthenticated` | No valid service session |
| 403 | `not_permitted` | Action outside role/scope |
| 404 | `not_found` | Matter outside organization scope |
| 409 | `state_conflict` | Stale version, invalidated approval, blocked calculation |
| 422 | `policy_refused` | Classification, privacy or professional gate refusal |
| 429 | `rate_limited` | Backpressure or throttle |
| 503 | `temporarily_unavailable` | Dependency outage; retry with backoff |

## Not done in this slice

No integration endpoints, service identity or TaxOS changes exist yet. This
document is the contract to review before implementation.
