export interface UserView {
  id: string
  email: string
  display_name: string
  role: string
}

export interface MatterView {
  id: string
  reference: string
  title: string
  jurisdiction: string
  stage?: string
  matter_role?: string | null
}

export interface GuardDecision {
  allowed: boolean
  code: string
  reason: string
}

export interface SourcePassage {
  source_id: string
  authority: string
  title: string
  citation: string
  passage: string
  source_url: string
  verified: boolean
}

export interface ResearchResult {
  query: string
  answer: string
  limitations: string[]
  sources: SourcePassage[]
  guard: GuardDecision
}

export interface ApprovalView {
  id: string
  version_id: string
  version_number: number
  decision: string
  note: string | null
  approver_user_id: string
  created_at: string
  superseded: boolean
}

export interface DocumentVersionView {
  id: string
  version_number: number
  original_filename: string
  media_type: string
  size_bytes: number
  sha256: string
  processing_state: string
  uploaded_by_id: string
  approvals: ApprovalView[]
}

export interface DocumentView {
  id: string
  matter_id: string
  title: string
  approval_state: string
  versions: DocumentVersionView[]
}

export interface DocumentTimelineEvent {
  id: string
  event_type: string
  actor_user_id: string | null
  subject_type: string
  subject_id: string
  detail: Record<string, string | number>
}

interface ApiErrorBody { detail?: string }

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: 'include', ...init })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiErrorBody
    throw new Error(body.detail ?? `Request failed with status ${response.status}`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function cookie(name: string): string | undefined {
  return document.cookie.split('; ').find((item) => item.startsWith(`${name}=`))?.split('=')[1]
}

export function currentUser(): Promise<UserView> {
  return api('/api/v1/auth/me')
}

export function login(email: string, password: string): Promise<UserView> {
  return api('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
}

export function logout(): Promise<void> {
  return api('/api/v1/auth/logout', {
    method: 'POST',
    headers: { 'X-CSRF-Token': decodeURIComponent(cookie('blackcoat_csrf') ?? '') },
  })
}

export function listMatters(): Promise<MatterView[]> {
  return api('/api/v1/matters')
}

export function runResearch(query: string): Promise<ResearchResult> {
  return api('/api/v1/research', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-BlackCoat-Dev-Access': 'synthetic-research-only',
    },
    body: JSON.stringify({ query, data_category: 'synthetic' }),
  })
}

export function listDocuments(matterId: string): Promise<DocumentView[]> {
  return api(`/api/v1/matters/${matterId}/documents`)
}

export function getDocument(matterId: string, documentId: string): Promise<DocumentView> {
  return api(`/api/v1/matters/${matterId}/documents/${documentId}`)
}

export function documentTimeline(
  matterId: string,
  documentId: string,
): Promise<DocumentTimelineEvent[]> {
  return api(`/api/v1/matters/${matterId}/documents/${documentId}/timeline`)
}

export interface ProcessingView {
  job_id: string
  state: string
  attempts: number
  max_attempts: number
  last_error: string | null
  updated_at: string
}

export interface DocumentPageView {
  page_number: number
  text: string
  char_count: number
  extraction_method: string
  ocr_confidence: number | null
  uncertain: boolean
  verified: boolean
}

function csrfHeader(): Record<string, string> {
  return { 'X-CSRF-Token': decodeURIComponent(cookie('blackcoat_csrf') ?? '') }
}

export function uploadDocument(
  matterId: string,
  title: string,
  file: File,
): Promise<DocumentView> {
  const body = new FormData()
  body.append('title', title)
  body.append('file', file)
  return api(`/api/v1/matters/${matterId}/documents/upload`, {
    method: 'POST',
    headers: csrfHeader(),
    body,
  })
}

export function uploadVersion(
  matterId: string,
  documentId: string,
  file: File,
): Promise<DocumentVersionView> {
  const body = new FormData()
  body.append('file', file)
  return api(`/api/v1/matters/${matterId}/documents/${documentId}/versions/upload`, {
    method: 'POST',
    headers: csrfHeader(),
    body,
  })
}

export function versionProcessing(
  matterId: string,
  documentId: string,
  versionId: string,
): Promise<ProcessingView> {
  return api(
    `/api/v1/matters/${matterId}/documents/${documentId}/versions/${versionId}/processing`,
  )
}

export function documentPages(
  matterId: string,
  documentId: string,
  versionId: string,
): Promise<DocumentPageView[]> {
  return api(
    `/api/v1/matters/${matterId}/documents/${documentId}/versions/${versionId}/pages`,
  )
}

export function versionContentUrl(
  matterId: string,
  documentId: string,
  versionId: string,
): string {
  return `/api/v1/matters/${matterId}/documents/${documentId}/versions/${versionId}/content`
}

export interface LegalVersionView {
  id: string
  version_label: string
  sha256: string
  source_url: string
  retrieved_at: string
  published_at: string | null
  effective_from: string | null
  effective_to: string | null
  amended_at: string | null
  version_status: string
  verification_state: string
  professional_review_state: string
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  correction_reason: string | null
  superseded_by_id: string | null
}

export interface LegalSourceView {
  id: string
  source_key: string
  source_type: string
  title: string
  short_title: string
  issuing_authority: string
  jurisdiction: string
  citation: string
  canonical_url: string
  license_status: string
  reuse_allowed: boolean
  verification_state: string
  passage_count: number
  latest_version: LegalVersionView | null
}

export interface LegalSourceDetail extends LegalSourceView {
  versions: LegalVersionView[]
}

export interface LegalPassageHit {
  passage_id: string
  source_id: string
  source_title: string
  source_short_title: string
  source_type: string
  citation: string
  anchor: string
  kind: string
  section_number: string | null
  schedule_label: string | null
  page_number: number
  paragraph_number: number
  text: string
  version_id: string
  version_label: string
  version_sha256: string
  version_status: string
  applicability_state: string
  effective_from: string | null
  effective_to: string | null
  published_at: string | null
  amended_at: string | null
  retrieved_at: string | null
  source_authenticated: boolean
  professional_review_state: string
  passage_review_state: string
  professional_reviewed: boolean
  source_url: string
  score: number
}

export interface LegalCitationView {
  status: string
  citation: string
  canonical: string
  source_id: string | null
  source_title: string | null
  version_id: string | null
  version_label: string | null
  version_status: string | null
  applicability_state: string | null
  professional_review_state: string | null
  source_authenticated: boolean
  professional_reviewed: boolean
  passage_review_state: string | null
  published_at: string | null
  effective_from: string | null
  effective_to: string | null
  retrieved_at: string | null
  amended_at: string | null
  as_of: string | null
  anchor: string | null
  passage_id: string | null
  reason: string
}

export interface LegalReviewView {
  id: string
  reviewer_user_id: string
  decision: string
  note: string | null
  correction_reason: string | null
  created_at: string
  reviewed_sha256: string | null
}

function legalQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') search.set(key, String(value))
  })
  const encoded = search.toString()
  return encoded ? `?${encoded}` : ''
}

export function listLegalSources(params: { as_of?: string; review_state?: string } = {}): Promise<LegalSourceView[]> {
  return api(`/api/v1/legal/sources${legalQuery(params)}`)
}

export function getLegalSource(sourceId: string): Promise<LegalSourceDetail> {
  return api(`/api/v1/legal/sources/${sourceId}`)
}

export function searchLegalPassages(params: {
  q: string
  source_id?: string
  version_id?: string
  as_of?: string
  include_historical?: boolean
  review_state?: string
  limit?: number
  offset?: number
}): Promise<LegalPassageHit[]> {
  return api(`/api/v1/legal/sources/search${legalQuery(params)}`)
}

export function legalSection(
  sourceId: string,
  section: string,
  asOf?: string,
): Promise<LegalPassageHit[]> {
  return api(`/api/v1/legal/sources/${sourceId}/sections/${encodeURIComponent(section)}${legalQuery({ as_of: asOf })}`)
}

export function verifyLegalCitation(citation: string, asOf?: string): Promise<LegalCitationView> {
  return api(`/api/v1/legal/citations/verify${legalQuery({ citation, as_of: asOf })}`)
}

export function legalReviewQueue(): Promise<Array<{
  source_id: string
  source_title: string
  version_id: string
  version_label: string
  sha256: string
  professional_review_state: string
  pending_passages: number
  passage_count: number
}>> {
  return api('/api/v1/legal/review-queue')
}

export function reviewLegalVersion(
  versionId: string,
  decision: 'approved' | 'rejected',
  expectedSha256: string,
  note: string | null,
  correctionReason: string | null,
): Promise<LegalReviewView> {
  return api(`/api/v1/legal/versions/${versionId}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({
      decision,
      expected_sha256: expectedSha256,
      note,
      correction_reason: correctionReason,
    }),
  })
}

export function reviewLegalPassage(
  passageId: string,
  decision: 'accepted' | 'rejected',
  note: string | null,
  correctionReason: string | null,
): Promise<LegalReviewView> {
  return api(`/api/v1/legal/passages/${passageId}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ decision, note, correction_reason: correctionReason }),
  })
}

export function legalSourceDocumentUrl(versionId: string): string {
  return `/api/v1/legal/versions/${versionId}/source`
}

export function recordApproval(
  matterId: string,
  documentId: string,
  versionId: string,
  decision: 'approved' | 'rejected',
  note: string | null,
): Promise<ApprovalView> {
  return api(
    `/api/v1/matters/${matterId}/documents/${documentId}/versions/${versionId}/approvals`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': decodeURIComponent(cookie('blackcoat_csrf') ?? ''),
      },
      body: JSON.stringify({ decision, note }),
    },
  )
}

export interface ChecklistItemView {
  item_id: string
  step: number
  title: string
  stage: string
  status: 'open' | 'in_progress' | 'done' | 'not_applicable'
  evidence: string
  reviewer_comment: string | null
  updated_by_id: string | null
  version: number
  updated_at: string | null
}

export interface TransitionOptionView {
  stage: string
  title: string
  kind: 'advance' | 'return' | 'exception'
  allowed: boolean
  missing: string[]
}

export interface WorkflowApprovalView {
  id: string
  stage: string
  decision: string
  checklist_sha256: string
  methodology_version: string
  note: string | null
  approver_user_id: string
  created_at: string
  stale: boolean
}

export interface StageEventView {
  id: string
  from_stage: string
  to_stage: string
  kind: string
  reason: string | null
  actor_user_id: string
  created_at: string
}

export interface WorkflowView {
  matter_id: string
  stage: string
  stage_title: string
  stage_index: number
  methodology_version: string
  checklist: ChecklistItemView[]
  transitions: TransitionOptionView[]
  approvals: WorkflowApprovalView[]
  history: StageEventView[]
}

export function getWorkflow(matterId: string): Promise<WorkflowView> {
  return api(`/api/v1/matters/${matterId}/workflow`)
}

export function changeStage(
  matterId: string,
  toStage: string,
  reason: string | null,
): Promise<WorkflowView> {
  return api(`/api/v1/matters/${matterId}/workflow/transition`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ to_stage: toStage, reason }),
  })
}

export function updateChecklistItem(
  matterId: string,
  itemId: string,
  payload: {
    status?: ChecklistItemView['status']
    evidence?: string
    reviewer_comment?: string
    expected_version?: number
  },
): Promise<ChecklistItemView> {
  return api(`/api/v1/matters/${matterId}/workflow/checklist/${itemId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function recordWorkflowApproval(
  matterId: string,
  decision: 'approved' | 'rejected',
  note: string | null,
): Promise<WorkflowApprovalView> {
  return api(`/api/v1/matters/${matterId}/workflow/approvals`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ decision, note }),
  })
}
