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
  professional_authority?: boolean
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
  text_sha256: string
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

export interface LegalReviewQueueItem {
  source_id: string
  source_title: string
  version_id: string
  version_label: string
  sha256: string
  professional_review_state: string
  pending_passages: number
  passage_count: number
  accepted_passages: number
  rejected_passages: number
  request_review_passages: number
  topic: string
  practical_relevance: string
  version_status: string
  approval_stale: boolean
  review_complete: boolean
}

export function legalReviewQueue(): Promise<LegalReviewQueueItem[]> {
  return api('/api/v1/legal/review-queue')
}

export interface LegalPassageCorrectionView {
  id: string
  passage_id: string
  decision: string
  note: string | null
  correction_reason: string | null
  previous_text_sha256: string
  new_text_sha256: string
  reviewer_user_id: string
  created_at: string
}

export function correctLegalPassage(
  passageId: string,
  payload: {
    expected_text_sha256: string
    corrected_text: string
    correction_reason: string
    note?: string | null
  },
): Promise<LegalPassageCorrectionView> {
  return api(`/api/v1/legal/passages/${passageId}/correct`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function supersedeLegalVersion(
  sourceId: string,
  versionId: string,
  payload: { replacement_version_id: string; reason: string },
): Promise<{
  source_id: string
  superseded_version_id: string
  replacement_version_id: string
  previous_review_state: string
  approval_invalidated: boolean
  replacement_review_state: string
  notice: string
}> {
  return api(`/api/v1/legal/sources/${sourceId}/versions/${versionId}/supersede`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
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

export interface InterviewSessionView {
  id: string
  matter_id: string
  regime: string
  title: string
  status: string
  created_by_id: string
  created_at: string
  question_count: number
  statement_count: number
}

export interface InterviewQuestionView {
  id: string
  code: string
  category: string
  prompt: string
  position: number
  origin: string
  rationale: string | null
  rules_version: string | null
}

export interface StatementEvidenceView {
  id: string
  document_id: string
  document_version_id: string
  page_number: number | null
  relevance: string
  note: string | null
  superseded: boolean
}

export interface InterviewStatementView {
  id: string
  thread_id: string
  version: number
  kind: string
  authority: string
  text: string
  supplied_by: string
  recorded_by_id: string
  question_code: string | null
  contradicts_thread_id: string | null
  correction_reason: string | null
  review_status: string
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  created_at: string
  version_count: number
  evidence: StatementEvidenceView[]
}

export interface InterviewSessionDetail {
  session: InterviewSessionView
  questions: InterviewQuestionView[]
  statements: InterviewStatementView[]
}

export interface InterviewSuggestion {
  rule_id: string
  code: string
  category: string
  prompt: string
  rationale: string
  origin: string
  statutory_pointer: string | null
}

export function listInterviewSessions(matterId: string): Promise<InterviewSessionView[]> {
  return api(`/api/v1/matters/${matterId}/interviews`)
}

export function createInterviewSession(
  matterId: string,
  title: string,
  regime: 'gst' | 'income_tax',
): Promise<InterviewSessionDetail> {
  return api(`/api/v1/matters/${matterId}/interviews`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ title, regime }),
  })
}

export function getInterviewSession(
  matterId: string,
  sessionId: string,
): Promise<InterviewSessionDetail> {
  return api(`/api/v1/matters/${matterId}/interviews/${sessionId}`)
}

export function setInterviewStatus(
  matterId: string,
  sessionId: string,
  status: 'planned' | 'in_progress' | 'completed',
): Promise<InterviewSessionView> {
  return api(`/api/v1/matters/${matterId}/interviews/${sessionId}/status`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ status }),
  })
}

export function addInterviewStatement(
  matterId: string,
  sessionId: string,
  payload: {
    kind: string
    text: string
    supplied_by: 'client' | 'staff'
    question_code?: string | null
    contradicts_thread_id?: string | null
  },
): Promise<InterviewStatementView> {
  return api(`/api/v1/matters/${matterId}/interviews/${sessionId}/statements`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function correctInterviewStatement(
  matterId: string,
  sessionId: string,
  threadId: string,
  text: string,
  reason: string,
): Promise<InterviewStatementView> {
  return api(
    `/api/v1/matters/${matterId}/interviews/${sessionId}/statements/${threadId}/corrections`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...csrfHeader() },
      body: JSON.stringify({ text, reason }),
    },
  )
}

export function statementHistory(
  matterId: string,
  sessionId: string,
  threadId: string,
): Promise<InterviewStatementView[]> {
  return api(
    `/api/v1/matters/${matterId}/interviews/${sessionId}/statements/${threadId}/history`,
  )
}

export function reviewInterviewStatement(
  matterId: string,
  sessionId: string,
  threadId: string,
  status: string,
  note: string | null,
): Promise<InterviewStatementView> {
  return api(
    `/api/v1/matters/${matterId}/interviews/${sessionId}/statements/${threadId}/review`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...csrfHeader() },
      body: JSON.stringify({ status, note }),
    },
  )
}

export function linkStatementEvidence(
  matterId: string,
  sessionId: string,
  threadId: string,
  payload: {
    document_id: string
    document_version_id: string
    page_number: number | null
    relevance: 'supports' | 'contradicts' | 'missing'
    note: string | null
  },
): Promise<StatementEvidenceView> {
  return api(
    `/api/v1/matters/${matterId}/interviews/${sessionId}/statements/${threadId}/evidence`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...csrfHeader() },
      body: JSON.stringify(payload),
    },
  )
}

export function interviewSuggestions(
  matterId: string,
  sessionId: string,
): Promise<{ rules_version: string; provider: string; suggestions: InterviewSuggestion[] }> {
  return api(`/api/v1/matters/${matterId}/interviews/${sessionId}/suggestions`)
}

export function addInterviewQuestion(
  matterId: string,
  sessionId: string,
  payload: {
    code: string
    category: string
    prompt: string
    rationale?: string | null
    origin?: 'adaptive_rule' | 'advocate'
  },
): Promise<InterviewQuestionView> {
  return api(`/api/v1/matters/${matterId}/interviews/${sessionId}/questions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export interface AllegationView {
  id: string
  reference: string
  text: string
  provision: string
  amount: number | null
  tax_period: string | null
  authority: string
  document_id: string | null
  document_version_id: string | null
  page_number: number | null
  created_by_id: string
  created_at: string
}

export interface FindingEvidenceView {
  id: string
  document_id: string
  document_version_id: string
  page_number: number | null
  relevance: string
  note: string | null
  superseded: boolean
}

export interface FindingReviewView {
  id: string
  decision: string
  note: string | null
  corrected_text: string | null
  bound_finding_version: number
  reviewer_user_id: string
  created_at: string
  stale: boolean
}

export interface InvestigationFindingView {
  id: string
  allegation_id: string | null
  parent_id: string | null
  kind: string
  text: string
  authority: string
  review_state: string
  version: number
  statement_id: string | null
  document_id: string | null
  document_version_id: string | null
  page_number: number | null
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  created_by_id: string
  created_at: string
  evidence: FindingEvidenceView[]
  reviews: FindingReviewView[]
  stale: boolean
}

export interface EvidenceBundleItemView {
  id: string
  document_id: string
  document_version_id: string
  page_number: number | null
  item_type: string
  occurred_on: string
  sequence: number
  authority_level: string
  note: string | null
}

export interface EvidenceBundleView {
  id: string
  matter_id: string
  annexure_reference: string
  title: string
  regime: string
  transaction_reference: string
  transaction_date: string | null
  narrative: string
  reviewer_decision: string
  reviewer_note: string | null
  missing_documents: string[]
  contradictions: string[]
  reviewed_by_id: string | null
  reviewed_at: string | null
  created_at: string
  items: EvidenceBundleItemView[]
}

export interface PreliminaryReport {
  matter_id: string
  stage: string
  notice: string
  generated_at: string
  sections: Record<string, unknown>
  unverified_findings: Array<{ id: string; kind: string; text: string; authority: string }>
  contradictions: Array<{ statement_id: string; text: string; contradicts_thread_id: string }>
  stale_reviews: string[]
  reviewed_facts: Array<{ id: string; text: string }>
}

export function listAllegations(matterId: string): Promise<AllegationView[]> {
  return api(`/api/v1/matters/${matterId}/investigation/allegations`)
}

export function recordAllegation(
  matterId: string,
  payload: {
    reference: string
    text: string
    provision: string
    amount: number | null
    tax_period: string | null
  },
): Promise<AllegationView> {
  return api(`/api/v1/matters/${matterId}/investigation/allegations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export interface StatementRefView {
  id: string
  session_id: string
  kind: string
  authority: string
  text: string
  created_at: string
}

export function investigationStatements(matterId: string): Promise<StatementRefView[]> {
  return api(`/api/v1/matters/${matterId}/investigation/statements`)
}

export function listFindings(matterId: string): Promise<InvestigationFindingView[]> {
  return api(`/api/v1/matters/${matterId}/investigation/findings`)
}

export function addFinding(
  matterId: string,
  payload: {
    kind: string
    text?: string
    allegation_id?: string | null
    parent_id?: string | null
    statement_id?: string | null
    document_id?: string | null
    document_version_id?: string | null
    page_number?: number | null
  },
): Promise<InvestigationFindingView> {
  return api(`/api/v1/matters/${matterId}/investigation/findings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function linkFindingEvidence(
  matterId: string,
  findingId: string,
  payload: {
    document_id: string
    document_version_id: string
    page_number: number | null
    relevance: 'supports' | 'contradicts' | 'missing'
    note: string | null
  },
): Promise<FindingEvidenceView> {
  return api(`/api/v1/matters/${matterId}/investigation/findings/${findingId}/evidence`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function reviewFinding(
  matterId: string,
  findingId: string,
  payload: { decision: string; note: string; corrected_text?: string | null },
): Promise<InvestigationFindingView> {
  return api(`/api/v1/matters/${matterId}/investigation/findings/${findingId}/reviews`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function listBundles(matterId: string): Promise<EvidenceBundleView[]> {
  return api(`/api/v1/matters/${matterId}/investigation/bundles`)
}

export function createBundle(
  matterId: string,
  payload: {
    title: string
    regime: 'gst' | 'income_tax'
    transaction_reference: string
    narrative: string
    missing_documents?: string[]
    contradictions?: string[]
  },
): Promise<EvidenceBundleView> {
  return api(`/api/v1/matters/${matterId}/investigation/bundles`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function addBundleItem(
  matterId: string,
  bundleId: string,
  payload: {
    document_id: string
    document_version_id: string
    item_type: string
    occurred_on: string
    page_number?: number | null
    authority_level?: string
    sequence?: number
    note?: string | null
  },
): Promise<EvidenceBundleView> {
  return api(`/api/v1/matters/${matterId}/investigation/bundles/${bundleId}/items`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export function reviewBundle(
  matterId: string,
  bundleId: string,
  payload: {
    decision: 'accepted' | 'changes_required' | 'rejected'
    note: string
    missing_documents: string[]
    contradictions: string[]
  },
): Promise<EvidenceBundleView> {
  return postJson(`/api/v1/matters/${matterId}/investigation/bundles/${bundleId}/review`, payload)
}

export function preliminaryReport(matterId: string): Promise<PreliminaryReport> {
  return api(`/api/v1/matters/${matterId}/investigation/report`)
}

export interface LegalAuthorityLinkView {
  id: string
  subject_type: string
  subject_id: string
  source_id: string
  source_title: string
  source_version_id: string
  version_label: string
  passage_id: string | null
  citation: string
  canonical_citation: string
  authority_type: string
  anchor: string | null
  page_number: number | null
  paragraph_number: number | null
  jurisdiction: string
  effective_from: string | null
  effective_to: string | null
  applicability_state: string
  current_applicability: string
  verification_state: string
  professional_review_state: string
  passage_exists: boolean
  passage_text: string | null
  link_role: string
  note: string | null
  created_at: string
}

export interface AuthorityAssessmentView {
  id: string
  authority_link_id: string
  role: string
  binding_state: string
  similar_facts: string | null
  differing_facts: string | null
  statutory_version: string | null
  passage_supports: boolean | null
  treatment_known: boolean
  note: string | null
  confirmed_by_id: string | null
  created_at: string
}

export interface LegalConditionView {
  id: string
  issue_finding_id: string
  code: string
  statement: string
  status: string
  authority_link_id: string | null
  evidence_finding_id: string | null
  note: string | null
  version: number
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  created_at: string
}

export interface LegalArgumentView {
  id: string
  ground_finding_id: string
  kind: string
  text: string
  status: string
  basis: string | null
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  authority_count: number
  created_at: string
}

export interface ValidityCheckView {
  check_code: string
  title: string
  category: string
  question: string
  required_evidence: string[]
  status: string
  finding: string
  document_id: string | null
  document_version_id: string | null
  page_number: number | null
  authority_link_id: string | null
  note: string | null
  version: number
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  updated_at: string | null
}

export interface GroundView {
  finding_id: string
  text: string
  review_state: string
  material_facts: string
  defect: string
  distinguishing_factors: string
  missing_information: string
  proposed_argument: string
  version: number
  authorities_supporting: number
  authorities_adverse: number
  conditions_open: number
  remedies: Array<{ remedy_finding_id: string; note: string }>
  arguments: Array<{ id: string; kind: string; status: string }>
}

export interface ReconciliationItemView {
  id: string
  regime: string
  financial_year: string
  tax_period: string
  tax_head: string
  transaction_reference: string
  invoice_reference: string
  return_entry_reference: string
  bank_entry_reference: string
  demand_amount: string | null
  disputed_amount: string | null
  admitted_amount: string | null
  discrepancy: string
  status: string
  created_at: string
}

export interface ReconciliationSummary {
  periods: Array<{ tax_period: string; demand_total: string; disputed_total: string; admitted_total: string }>
  notice: string
}

export interface JudicialDecisionView {
  id: string
  source_id: string
  source_version_id: string
  source_title: string
  version_label: string
  case_name: string
  court: string
  bench: string
  judgment_date: string | null
  citation: string
  jurisdiction: string
  outcome: string
  ratio_decidendi: string
  questions_of_law: string
  material_facts: string
  synthetic: boolean
  verification_state: string
  professional_review_state: string
  reviewed_at: string | null
  treatments: Array<{ id: string; treatment: string; note: string; treated_by_decision_id: string | null; created_at: string }>
  created_at: string
}

const investigationPath = (matterId: string, suffix: string) =>
  `/api/v1/matters/${matterId}/investigation/${suffix}`

function postJson<T>(path: string, body: unknown): Promise<T> {
  return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...csrfHeader() }, body: JSON.stringify(body) })
}

export function listAuthorityLinks(matterId: string): Promise<LegalAuthorityLinkView[]> {
  return api(investigationPath(matterId, 'authorities'))
}

export function linkAuthority(matterId: string, payload: { subject_type: 'finding' | 'condition' | 'argument'; subject_id: string; passage_id?: string | null; citation?: string | null; as_of?: string | null; link_role?: string; note?: string | null }): Promise<LegalAuthorityLinkView> {
  return postJson(investigationPath(matterId, 'authorities'), payload)
}

export function listAuthorityAssessments(matterId: string, linkId: string): Promise<AuthorityAssessmentView[]> {
  return api(investigationPath(matterId, `authorities/${linkId}/assessments`))
}

export function assessAuthority(matterId: string, linkId: string, payload: { role: string; binding_state: string; similar_facts?: string | null; differing_facts?: string | null; statutory_version?: string | null; passage_supports?: boolean | null; treatment_known?: boolean; note?: string | null; confirm?: boolean }): Promise<AuthorityAssessmentView> {
  return postJson(investigationPath(matterId, `authorities/${linkId}/assessments`), payload)
}

export function listConditions(matterId: string): Promise<LegalConditionView[]> {
  return api(investigationPath(matterId, 'conditions'))
}

export function createCondition(matterId: string, payload: { issue_finding_id: string; code: string; statement: string; status?: string; authority_link_id?: string | null; evidence_finding_id?: string | null; note?: string | null }): Promise<LegalConditionView> {
  return postJson(investigationPath(matterId, 'conditions'), payload)
}

export function updateCondition(matterId: string, conditionId: string, payload: { status: string; note?: string | null; expected_version?: number | null }): Promise<LegalConditionView> {
  return postJson(investigationPath(matterId, `conditions/${conditionId}`), payload)
}

export function reviewCondition(matterId: string, conditionId: string, payload: { note: string }): Promise<LegalConditionView> {
  return postJson(investigationPath(matterId, `conditions/${conditionId}/review`), payload)
}

export function listArguments(matterId: string): Promise<LegalArgumentView[]> {
  return api(investigationPath(matterId, 'arguments'))
}

export function createArgument(matterId: string, payload: { ground_finding_id: string; kind: string; text: string; basis?: string | null }): Promise<LegalArgumentView> {
  return postJson(investigationPath(matterId, 'arguments'), payload)
}

export function reviewArgument(matterId: string, argumentId: string, payload: { status: string; note: string; adverse_authority_status: string; adverse_authority_note: string; jurisdiction_note?: string | null }): Promise<LegalArgumentView> {
  return postJson(investigationPath(matterId, `arguments/${argumentId}/review`), payload)
}

export interface ArgumentVerificationView {
  argument_id: string
  status: string
  dimensions: Array<{ key: string; label: string; state: string; detail: string }>
  blocking_reasons: string[]
  ready_for_verification: boolean
  snapshot_current: boolean | null
  notice: string
}

export function fetchArgumentVerification(matterId: string, argumentId: string): Promise<ArgumentVerificationView> {
  return api(investigationPath(matterId, `arguments/${argumentId}/verification`))
}

export function listValidityChecks(matterId: string): Promise<ValidityCheckView[]> {
  return api(investigationPath(matterId, 'validity'))
}

export function updateValidityCheck(matterId: string, checkCode: string, payload: { status: string; finding?: string; document_id?: string | null; document_version_id?: string | null; page_number?: number | null; authority_link_id?: string | null; note?: string | null; expected_version?: number | null }): Promise<ValidityCheckView> {
  return postJson(investigationPath(matterId, `validity/${encodeURIComponent(checkCode)}`), payload)
}

export function listGrounds(matterId: string): Promise<GroundView[]> {
  return api(investigationPath(matterId, 'grounds'))
}

export function saveGroundDetail(matterId: string, findingId: string, payload: { material_facts: string; defect: string; distinguishing_factors: string; missing_information: string; proposed_argument: string }): Promise<GroundView> {
  return postJson(investigationPath(matterId, `grounds/${findingId}/details`), payload)
}

export function linkGroundRemedy(matterId: string, findingId: string, payload: { remedy_finding_id: string; note?: string | null }): Promise<GroundView> {
  return postJson(investigationPath(matterId, `grounds/${findingId}/remedies`), payload)
}

export function listReconciliation(matterId: string): Promise<ReconciliationItemView[]> {
  return api(investigationPath(matterId, 'reconciliation'))
}

export function getReconciliationSummary(matterId: string): Promise<ReconciliationSummary> {
  return api(investigationPath(matterId, 'reconciliation/summary'))
}

export function createReconciliationItem(matterId: string, payload: { regime?: string; financial_year?: string; tax_period?: string; tax_head?: string; transaction_reference?: string; invoice_reference?: string; return_entry_reference?: string; bank_entry_reference?: string; demand_amount?: string | null; disputed_amount?: string | null; discrepancy?: string }): Promise<ReconciliationItemView> {
  return postJson(investigationPath(matterId, 'reconciliation'), payload)
}

export function listDecisions(): Promise<JudicialDecisionView[]> {
  return api('/api/v1/legal/decisions')
}

export function recordDecision(payload: { source_id: string; source_version_id: string; case_name: string; court: string; bench?: string; judgment_date?: string | null; citation?: string; jurisdiction?: string; outcome?: string; ratio_decidendi?: string; questions_of_law?: string; material_facts?: string; synthetic?: boolean }): Promise<JudicialDecisionView> {
  return postJson('/api/v1/legal/decisions', payload)
}

export function addDecisionTreatment(decisionId: string, payload: { treatment: string; note: string; treated_by_decision_id?: string | null }): Promise<JudicialDecisionView> {
  return postJson(`/api/v1/legal/decisions/${decisionId}/treatments`, payload)
}

export function reviewDecision(decisionId: string, payload: { decision: string; note: string }): Promise<JudicialDecisionView> {
  return postJson(`/api/v1/legal/decisions/${decisionId}/review`, payload)
}

export interface GstRecordInput {
  record_id: string
  source_type: string
  tax_period: string
  invoice_no: string
  supplier_gstin?: string
  supplier_name?: string
  recipient_gstin?: string
  document_date?: string | null
  taxable_value?: string
  rate?: string | null
  cgst?: string
  sgst?: string
  igst?: string
  cess?: string
  amendment_of?: string | null
  amendment_kind?: string | null
  document_status?: 'active' | 'cancelled'
  reversal_of?: string | null
  source_reference?: string
}

export interface GstRecordRef {
  record_id: string
  source_type: string
  tax_period: string
  invoice_no: string
  source_reference: string
}

export interface GstDiscrepancyView {
  discrepancy_id: string
  kind: string
  classification: string
  invoice_no: string
  supplier_gstin: string
  tax_periods: string[]
  records: GstRecordRef[]
  differences: Record<string, string>
  potential_revenue_impact: string
  exposure_key?: string
  aggregation_basis?: string
  duplicate_confidence?: 'confirmed' | 'suspected' | null
  gstin_conflict_candidate?: boolean
  requires_investigation?: boolean
  overlaps_with?: string[]
  clerical_candidate: boolean
  timing_only: boolean
  duplicate: boolean
  requires_professional_review: boolean
  explanation: string
}

export interface GstNoteReconciliation {
  note: GstRecordRef
  original: GstRecordRef | null
  differences: Record<string, string>
  status: string
  cross_period: boolean
}

export interface GstDemandAnalysis {
  reference: string
  demand_total: string
  demand_line_count: number
  duplicate_allegation_amount: string
  duplicate_lines: Array<{ kept_line_id: string; duplicate_line_ids: string[]; invoice_no: string; amount: string }>
  matched_to_reconciled_difference: string
  unmatched_demand_amount: string
  unmatched_lines: Array<{ line_id: string; invoice_no: string; amount: string; description: string }>
  reconciled_difference_total: string
  demand_minus_reconciled: string
  demand_correctness_determined: boolean
  notice: string
}

export interface GstReconciliationResult {
  tax_period: string | null
  records: Array<GstRecordRef & { supplier_gstin: string; recipient_gstin: string; document_status?: string; reversal_of?: string | null; taxable_value: string; cgst: string; sgst: string; igst: string; cess: string; total_tax: string }>
  discrepancies: GstDiscrepancyView[]
  notes: GstNoteReconciliation[]
  payments?: Array<Record<string, unknown>>
  itc_reversals?: Array<Record<string, unknown>>
  amendments?: Array<Record<string, unknown>>
  demand?: GstDemandAnalysis
  summary: {
    record_count: number
    discrepancy_count: number
    gross_potential_revenue_impact: string
    unexplained_difference_total: string
    unexplained_count: number
    unallocated_return_difference_total?: string
    overlap_adjusted_total?: string
    suspected_duplicate_total?: string
    suspected_duplicate_count?: number
    gstin_candidate_match_total?: string
    gstin_candidate_match_count?: number
    clerical_candidate_total: string
    timing_difference_total: string
    duplicate_record_total: string
    liability_admitted: boolean
    legal_entitlement_determined: boolean
    notice: string
  }
}

export interface GstReconciliationRunView {
  id: string
  matter_id: string
  tax_period: string | null
  status: string
  created_by_id: string
  created_at: string
  input: {
    tax_period?: string | null
    records: GstRecordInput[]
    demand?: { reference?: string; amount: string; lines?: Array<Record<string, string>> } | null
  }
  result: GstReconciliationResult
}

export interface GstReconciliationNoteView {
  id: string
  run_id: string
  kind: string
  decision: string | null
  text: string
  author_user_id: string
  created_at: string
}

export interface GstScenarioView {
  key: string
  title: string
  notice?: string
  tax_period: string
  records: GstRecordInput[]
  demand?: { reference?: string; amount: string; lines?: Array<Record<string, string>> }
}

const reconciliationPath = (matterId: string, suffix: string) =>
  `/api/v1/matters/${encodeURIComponent(matterId)}/reconciliation/${suffix}`

export function listGstReconciliationRuns(matterId: string): Promise<GstReconciliationRunView[]> {
  return api(reconciliationPath(matterId, 'runs'))
}

export function createGstReconciliationRun(matterId: string, payload: { tax_period?: string | null; records: GstRecordInput[]; demand?: { reference?: string; amount: string; lines?: Array<Record<string, string>> } | null }): Promise<GstReconciliationRunView> {
  return postJson(reconciliationPath(matterId, 'runs'), payload)
}

export function listGstReconciliationNotes(matterId: string, runId: string): Promise<GstReconciliationNoteView[]> {
  return api(reconciliationPath(matterId, `runs/${runId}/notes`))
}

export function addGstReconciliationNote(matterId: string, runId: string, payload: { kind: string; text: string; decision?: string | null }): Promise<GstReconciliationNoteView> {
  return postJson(reconciliationPath(matterId, `runs/${runId}/notes`), payload)
}

export function listGstScenarios(matterId: string): Promise<GstScenarioView[]> {
  return api(reconciliationPath(matterId, 'scenarios'))
}

export interface IncomeTaxScenario {
  key: string
  title: string
  notice?: string
  taxpayer_label: string
  assessment_year?: string
  financial_year: string
  declared_income: string
  bank_transactions: Array<Record<string, string | null>>
  account_statements: Array<{ account_identity: string; opening_balance: string; closing_balance: string; period_from: string; period_to: string; statement_complete?: boolean; source_reference?: string }>
}

export interface IncomeTaxRunView {
  id: string
  matter_id: string
  financial_year: string
  assessment_year: string
  status: string
  created_by_id: string
  created_at: string
  input: Record<string, unknown>
  result: {
    summary: Record<string, string | boolean | number>
    day_book: Array<Record<string, string | boolean | null>>
    bank_reconciliation_statement: Array<Record<string, unknown>>
    receipt_classification_report: Array<Record<string, string | number | boolean>>
    cash_flow_summary: Array<{ month: string; inflow: string; outflow: string; net: string }>
    unexplained_transaction_report: Array<Record<string, string | null>>
    missing_evidence_checklist: Array<{ transaction_id: string | null; issue: string; detail: string }>
    client_clarification_questions: string[]
    review_gate: { state: string; reason: string }
  }
}

export interface IncomeTaxNoteView {
  id: string
  run_id: string
  matter_id: string
  transaction_id: string | null
  kind: string
  decision: string | null
  text: string
  author_user_id: string
  created_at: string
}

const incomeTaxPath = (matterId: string, suffix: string) =>
  `/api/v1/matters/${encodeURIComponent(matterId)}/income-tax/${suffix}`

export function listIncomeTaxRuns(matterId: string): Promise<IncomeTaxRunView[]> {
  return api(incomeTaxPath(matterId, 'runs'))
}

export function listIncomeTaxScenarios(matterId: string): Promise<IncomeTaxScenario[]> {
  return api(incomeTaxPath(matterId, 'scenarios'))
}

export function createIncomeTaxRun(matterId: string, payload: Record<string, unknown>): Promise<IncomeTaxRunView> {
  return postJson(incomeTaxPath(matterId, 'runs'), payload)
}

export function listIncomeTaxNotes(matterId: string, runId: string): Promise<IncomeTaxNoteView[]> {
  return api(incomeTaxPath(matterId, `runs/${runId}/notes`))
}

export function addIncomeTaxNote(matterId: string, runId: string, payload: { kind: string; text: string; transaction_id?: string | null; decision?: string | null }): Promise<IncomeTaxNoteView> {
  return postJson(incomeTaxPath(matterId, `runs/${runId}/notes`), payload)
}

export interface ImportPreview {
  adapter: string
  label: string
  target?: string
  sha256: string
  supported: boolean
  requires_review: boolean
  note: string
  headers: string[]
  mapping: Record<string, string>
  accepted_rows: Array<{ row_number: number; record_id: string; normalized: Record<string, string>; original: Record<string, string>; source_reference: string }>
  rejected_rows: Array<{ row_number: number; reason: string; original: Record<string, string> }>
  duplicate_rows: Array<{ row_number: number; duplicate_of_row: number | null; reason: string }>
  row_count: number
  accepted_count: number
  rejected_count: number
  duplicate_count: number
  ready_to_confirm: boolean
  original_preserved: boolean
  original_not_modified: boolean
}

export interface ImportAdapterView {
  key: string
  label: string
  target: string
  required: string[]
  optional: string[]
  supported: boolean
  requires_review: boolean
  note: string
}

export interface FinancialImportBatchView {
  id: string
  adapter: string
  original_filename: string
  sha256: string
  status: string
  created_at: string
  confirmed_at: string | null
  preview: ImportPreview
}

const importPath = (matterId: string, suffix = '') =>
  `/api/v1/matters/${encodeURIComponent(matterId)}/financial-imports${suffix}`

export function listImportAdapters(matterId: string): Promise<ImportAdapterView[]> {
  return api(importPath(matterId, '/adapters'))
}

export function previewFinancialImport(matterId: string, form: FormData): Promise<ImportPreview> {
  return api(importPath(matterId, '/preview'), { method: 'POST', headers: csrfHeader(), body: form })
}

export function confirmFinancialImport(matterId: string, form: FormData): Promise<{ id: string; sha256: string; accepted_rows: ImportPreview['accepted_rows']; notice: string }> {
  return api(importPath(matterId, '/confirm'), { method: 'POST', headers: csrfHeader(), body: form })
}

export function listFinancialImports(matterId: string): Promise<FinancialImportBatchView[]> {
  return api(importPath(matterId))
}

export interface JudgmentQueueEntry {
  decision_id: string
  source_id: string
  source_version_id: string
  case_name: string
  court: string
  bench: string
  judgment_date: string | null
  citation: string
  sha256: string
  acquisition_method: string
  source_url: string
  review_state: string
  paragraph_count: number
  statutory_provisions: string[]
  topic_candidates: string[]
}

export function judgmentReviewQueue(): Promise<JudgmentQueueEntry[]> {
  return api('/api/v1/legal/judgments/review-queue')
}

export function importJudgmentPdf(form: FormData): Promise<Record<string, unknown>> {
  return api('/api/v1/legal/judgments/import', { method: 'POST', headers: csrfHeader(), body: form })
}

export function fetchOfficialJudgment(payload: { url: string; case_name: string; court: string; bench?: string; judgment_date?: string | null; citation?: string; jurisdiction?: string }): Promise<Record<string, unknown>> {
  return postJson('/api/v1/legal/judgments/fetch-official', payload)
}

export interface NimConfigView {
  provider: string
  enabled: boolean
  emergency_disabled: boolean
  approved_model: string
  model_revision: string
  capabilities: string[]
  embedding_dimensions: number | null
  max_prompt_tokens: number
  max_output_tokens: number
  max_monthly_tokens: number
  max_estimated_cost_usd: string
  rate_limit_per_minute: number
  api_key_configured: boolean
  api_key_returned: boolean
  health: Record<string, unknown>
  notice: string
}

export function getNimConfig(): Promise<NimConfigView> {
  return api('/api/v1/admin/ai/config')
}

export function updateNimConfig(payload: Record<string, unknown>): Promise<NimConfigView> {
  return postJson('/api/v1/admin/ai/config', payload)
}

export interface ReportEvidenceLink {
  id: string
  document_id: string
  document_version_id: string
  page_number: number | null
  relevance: string
  note: string | null
}

export interface ReportAuthorityLink {
  link_id: string
  subject_type: string
  subject_id: string
  citation: string
  authority_type: string
  source_id: string
  source_version_id: string
  passage_id: string | null
  anchor: string | null
  page_number: number | null
  paragraph_number: number | null
  verification_state: string
  professional_review_state: string
  passage_verified: boolean
  assessments: Array<{
    role: string
    binding_state: string
    similar_facts: string | null
    differing_facts: string | null
    treatment_known: boolean
    passage_supports: boolean | null
  }>
}

export interface ReportReviewView {
  id: string
  report_sha256: string
  kind: 'staff_preliminary' | 'advocate_point_review'
  section_key: string
  finding_id: string | null
  decision: string
  note: string
  author_user_id: string
  created_at: string
  stale: boolean
}

export interface IntegratedReportView {
  matter_id: string
  generated_at: string
  report_sha256: string
  bound_financial_runs: {
    gst_run_id: string | null
    gst_result_sha256?: string | null
    gst_bound_at?: string | null
    income_tax_run_id: string | null
    income_tax_result_sha256?: string | null
    income_tax_bound_at?: string | null
  }
  invalidated_reviews: string[]
  invalidation_notice: string
  sections: Record<string, unknown>
  traceability?: {
    evidence_by_finding: Record<string, ReportEvidenceLink[]>
    authority_links: ReportAuthorityLink[]
    document_anchors: Array<{
      entity_type: string
      entity_id: string
      document_id: string | null
      document_version_id: string | null
      page_number: number | null
    }>
  }
  reviews?: ReportReviewView[]
  review_state?: { stale_reviews: number; advocate_reviewed_points: number }
  blockers: string[]
  notice: string
}

export function getInvestigationReport(matterId: string): Promise<IntegratedReportView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/investigation-report`)
}

export function createReportReview(
  matterId: string,
  payload: {
    expected_report_sha256: string
    kind: 'staff_preliminary' | 'advocate_point_review'
    section_key: string
    finding_id?: string | null
    decision: 'prepared' | 'approved_point' | 'clarification_needed' | 'changes_required'
    note: string
  },
): Promise<ReportReviewView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/investigation-report/reviews`, payload)
}

export function getDraftingReadiness(matterId: string): Promise<Record<string, unknown>> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting-readiness`)
}

export interface DraftTemplateView {
  key: string
  label: string
  family: 'primary' | 'component' | 'additional'
  description: string
  sections: string[]
  blocked_by_default: boolean
}

export interface DraftParagraphView {
  id: string
  position: number
  section_key: string
  section_title: string
  heading: string
  chain_step: string
  text: string
  finding_ids: string[]
  evidence_links: Array<{
    document_id: string
    document_version_id: string
    page_number: number | null
    relevance: string
    note: string | null
  }>
  authority_link_ids: string[]
  blocked: boolean
  state_sha256: string
}

export interface DraftParagraphReviewView {
  id: string
  paragraph_id: string
  decision: 'approved' | 'changes_requested' | 'rejected'
  note: string
  paragraph_state_sha256: string
  revision_content_sha256: string
  reviewer_user_id: string
  created_at: string
  stale: boolean
  stale_reasons: string[]
}

export interface DraftSectionLockView {
  id: string
  section_key: string
  locked_by_id: string
  locked_at: string
}

export interface DraftCommentView {
  id: string
  revision_id: string
  paragraph_id: string | null
  kind: string
  text: string
  author_user_id: string
  created_at: string
}

export interface DraftRevisionView {
  id: string
  draft_id: string
  revision_number: number
  status: string
  stored_status: string
  template_key: string
  content_sha256: string
  source_current: boolean
  blockers: string[]
  warnings: string[]
  reviewed_by_id: string | null
  reviewed_at: string | null
  review_note: string | null
  invalidated_at: string | null
  invalidated_reason: string | null
  created_by_id: string
  created_at: string
  paragraphs: DraftParagraphView[]
  paragraph_reviews: DraftParagraphReviewView[]
  comments: DraftCommentView[]
}

export interface DraftDocumentView {
  id: string
  matter_id: string
  draft_type: string
  template_label: string
  title: string
  status: string
  current_revision_number: number
  created_by_id: string
  created_at: string
  updated_at: string
  source_snapshot_sha256: string
  filing_ready: boolean
  filing_permitted: boolean
  notice: string
  section_locks?: DraftSectionLockView[]
  revisions: DraftRevisionView[]
}

export function getDraftTemplates(matterId: string): Promise<{ required_chain: string[]; templates: DraftTemplateView[]; notice: string }> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/templates`)
}

export function listDrafts(matterId: string): Promise<DraftDocumentView[]> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts`)
}

export function createDraft(matterId: string, payload: { draft_type: string; title?: string | null }): Promise<DraftDocumentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts`, payload)
}

export function getDraft(matterId: string, draftId: string): Promise<DraftDocumentView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}`)
}

export function createDraftRevision(matterId: string, draftId: string): Promise<DraftDocumentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/revisions`, {})
}

export function reviewDraftRevision(
  matterId: string,
  draftId: string,
  revisionId: string,
  payload: { decision: 'advocate_approved' | 'changes_requested' | 'rejected' | 'returned_to_staff'; note: string; expected_content_sha256: string },
): Promise<DraftDocumentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/revisions/${revisionId}/review`, payload)
}

export function addDraftComment(
  matterId: string,
  draftId: string,
  revisionId: string,
  payload: { kind: 'staff_comment' | 'advocate_correction'; paragraph_id?: string | null; text: string },
): Promise<DraftCommentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/revisions/${revisionId}/comments`, payload)
}

export interface DraftAiSuggestionParagraph {
  position: number
  section: string
  original_text: string
  suggested_text: string
  fidelity_failures: string[]
}

export interface DraftAiSuggestion {
  status: 'suggestion_only_not_applied'
  validated: boolean
  revision_id: string
  source_content_sha256: string
  suggestion_sha256: string
  paragraphs: DraftAiSuggestionParagraph[]
  changes: string[]
  model: string
  requested_model: string
  latency_ms: number
  prompt_tokens: number | null
  completion_tokens: number | null
  sanitized: boolean
  privacy_entities: string[]
  notice: string
}

export function requestDraftAiAssist(matterId: string, draftId: string, revisionId: string): Promise<DraftAiSuggestion> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${encodeURIComponent(draftId)}/revisions/${encodeURIComponent(revisionId)}/ai-assist`, {})
}

export function createLearningExample(matterId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/learning-examples`, payload)
}

export interface GroundedAuthorityItem {
  kind?: string
  citation?: string
  passage_id?: string
  source_title?: string
  anchor?: string
  version_label?: string
  verification?: string
  professional_review_state?: string
  professional_reviewed?: boolean
  link_role?: string
  note?: string | null
}

export interface GroundedEvidenceItem {
  evidence_type?: string
  document_id?: string
  document_title?: string
  document_version_id?: string
  page_number?: number | null
  relevance?: string
  note?: string | null
  verification?: string
}

export interface GroundedExactPassage {
  passage_id: string
  citation: string
  source_title: string
  anchor: string
  version_label: string
  version_sha256: string
  exact_text: string
  citation_verified: boolean
  professional_reviewed: boolean
  jurisdiction: string
  independent_verification_status?: string
  evidence_binding_sha256?: string
  verification_issues?: string[]
}

export interface GroundedAnswerView {
  question: string
  answer_state: string
  legal_issue: string
  established_facts: string[]
  disputed_facts: string[]
  relevant_evidence: GroundedEvidenceItem[]
  exact_passages: GroundedExactPassage[]
  applicable_legal_period: {
    as_of?: string | null
    version_labels?: string[]
    jurisdictions?: string[]
    jurisdiction_filter?: string | null
    note?: string
  }
  jurisdictional_considerations: string[]
  supporting_authorities: GroundedAuthorityItem[]
  adverse_authorities: GroundedAuthorityItem[]
  statutory_chain: Array<{ step: string; state: string; value?: string; citations?: string[] }>
  missing_information: string[]
  uncertainty: string[]
  professional_review_required: boolean
  citation_verified: boolean
  blockers: string[]
  limitations: string[]
  proposition_checks: Array<{ text: string; citation: string; supported: boolean; reason: string }>
  unsupported_propositions: string[]
  propositions_verified: boolean
  generated_by: string
  approval_blocked?: boolean
  approval_blockers?: string[]
  independent_verification?: {
    engine?: string
    claims?: Array<{
      claim_id: string
      status: string
      citation?: string
      passage_id?: string
      checks?: string[]
      issues?: Array<{ code: string; detail: string }>
      evidence_binding_sha256?: string
    }>
    withheld_claim_ids?: string[]
    unresolved_claims?: Array<{ claim_id: string; citation?: string; issues: string[] }>
    adverse_authorities_preserved?: string[]
    approval_blocked?: boolean
    approval_blockers?: string[]
    dimensions?: Record<string, { state?: string; [key: string]: unknown }>
  }
}

export interface GroundedAnswerRequest {
  question: string
  as_of?: string | null
  jurisdiction?: string | null
  matter_id?: string | null
  propositions?: Array<{ text: string; citation: string }>
}

export function requestGroundedAnswer(payload: GroundedAnswerRequest): Promise<GroundedAnswerView> {
  return postJson('/api/v1/legal/answers/grounded', payload)
}

export type ExportFormat = 'docx' | 'pdf'
export type ExportStatus = 'preview' | 'approved'

async function downloadExport(
  path: string,
  payload: Record<string, unknown>,
): Promise<string> {
  const response = await fetch(path, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiErrorBody
    throw new Error(body.detail ?? `Export failed with status ${response.status}`)
  }
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? 'blackcoat-export'
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
  return filename
}

export function exportDraft(
  matterId: string,
  payload: {
    draft_id: string
    revision_id: string
    format: ExportFormat
    status: ExportStatus
  },
): Promise<string> {
  return downloadExport(`/api/v1/matters/${matterId}/exports/draft`, payload)
}

export function exportAnnexures(
  matterId: string,
  payload: { format: ExportFormat; status: ExportStatus; bundle_ids?: string[] },
): Promise<string> {
  return downloadExport(`/api/v1/matters/${matterId}/exports/annexures`, payload)
}

export interface EvaluationCriterion {
  key: string
  label: string
  max_score: number
}

export interface EvaluationScenario {
  id: string
  title?: string
  description?: string
  [key: string]: unknown
}

export interface EvaluationScenariosView {
  version: string
  notice: string
  criteria: EvaluationCriterion[]
  critical_criteria: string[]
  scenarios: EvaluationScenario[]
  training_enabled: boolean
}

export interface ProfessionalEvaluationView {
  id: string
  matter_id: string
  scenario_id: string
  scenario_version: string
  reviewer_user_id: string
  reviewer_role: string
  scores: Record<string, number>
  total_score: number
  critical_failures: string[]
  point_corrections: Array<{
    criterion: string
    point: string
    correction: string
    explanation: string
  }>
  explanation: string
  experience_notes: string
  learning_example_notes: string
  authoritative_law_notes: string
  training_triggered: boolean
  created_at: string
  knowledge_separation_notice: string
}

export function listEvaluationScenarios(): Promise<EvaluationScenariosView> {
  return api('/api/v1/professional-evaluations/scenarios')
}

export function listProfessionalEvaluations(matterId: string): Promise<ProfessionalEvaluationView[]> {
  return api(`/api/v1/matters/${matterId}/professional-evaluations`)
}

export function createProfessionalEvaluation(
  matterId: string,
  payload: {
    scenario_id: string
    scores: Record<string, number>
    point_corrections?: Array<{
      criterion: string
      point: string
      correction: string
      explanation?: string
    }>
    explanation?: string
    experience_notes?: string
    learning_example_notes?: string
    authoritative_law_notes?: string
    reviewer_role?: string
  },
): Promise<ProfessionalEvaluationView> {
  return api(`/api/v1/matters/${matterId}/professional-evaluations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify(payload),
  })
}

export interface LearningReviewItem {
  example_id: string
  category: string
  priority: number
  reasons: string[]
  training_eligible: boolean
  training_blockers: string[]
  already_reviewed: boolean
  provenance: string
  reviewer_note: string
}

export interface LearningReviewQueueView {
  matter_id: string
  candidate_count: number
  items: LearningReviewItem[]
  training_enabled: boolean
  training_triggered: boolean
  notice: string
}

export interface LearningReviewView {
  id: string
  matter_id: string
  example_id: string
  category: string
  decision: string
  reviewer_note: string
  correction: string
  missing_argument: string
  consent: boolean
  anonymized: boolean
  provenance_note: string
  training_eligible: boolean
  training_triggered: boolean
  created_by_id: string
  created_at: string
  authority_effect: string
  provenance?: string
  training_blockers?: string[]
}

export function getLearningReviewQueue(matterId: string): Promise<LearningReviewQueueView> {
  return api(`/api/v1/matters/${matterId}/learning/review-queue`)
}

export function listLearningReviews(matterId: string): Promise<LearningReviewView[]> {
  return api(`/api/v1/matters/${matterId}/learning/reviews`)
}

export function createLearningReview(
  matterId: string,
  payload: {
    example_id: string
    category: string
    decision: 'reviewed_verified' | 'corrected' | 'rejected' | 'additional_evidence_requested'
    reviewer_note: string
    correction?: string
    missing_argument?: string
    consent?: boolean
    anonymized?: boolean
    provenance: string
    mark_training_eligible?: boolean
    owner_approved?: boolean
  },
): Promise<LearningReviewView> {
  return postJson(`/api/v1/matters/${matterId}/learning/reviews`, payload)
}

// --- Matter case brief and processing manifest ------------------------------

export interface PageManifestRow {
  document_id: string
  document_version_id: string
  version_number: number
  original_filename: string
  page_number: number | null
  extraction_method: string | null
  extractor: string | null
  extraction_confidence: number | null
  processing_status: string
  evidence_references: string[]
  unresolved_problems: string[]
}

export interface ProcessingManifestView {
  matter_id: string
  generated_at: string
  documents: PageManifestRow[]
  summary: {
    document_count: number
    version_count: number
    page_rows: number
    pages_needing_review: number
    by_status: Record<string, number>
  }
  never_silently_ignore_page: boolean
}

export interface BriefOverviewItem {
  summary: string
  provenance?: string
  [key: string]: unknown
}

export interface CaseBriefView {
  matter_id: string
  generated_at: string
  progressive_disclosure: boolean
  overview: Record<string, BriefOverviewItem>
  details: Record<string, unknown>
  provenance_classes: string[]
  notice: string
  human_review_required: boolean
  legal_conclusions_made: boolean
}

export interface MatterUnderstandingView {
  matter_id: string
  generated_at: string
  provenance_classes: string[]
  identities: Record<string, unknown>
  periods: { recorded_periods: string[] }
  proceedings: Array<Record<string, unknown>>
  departmental_allegations: Array<Record<string, unknown>>
  chronology: Array<Record<string, unknown>>
  demand_breakup: Record<string, unknown>
  documentary_evidence: Record<string, unknown>
  contradictions: Array<Record<string, unknown>>
  missing_information: string[]
  potential_issues: { procedural: Array<Record<string, unknown>>; substantive: Array<Record<string, unknown>> }
  financial_reconciliation: Record<string, unknown>
  page_manifest_summary: Record<string, unknown>
  unresolved_extraction_problems: Array<Record<string, unknown>>
  checklist_open_items: Array<Record<string, unknown>>
  local_processing_only: boolean
  external_model_used: boolean
  human_review_required: boolean
  legal_conclusions_made: boolean
}

export function getProcessingManifest(matterId: string): Promise<ProcessingManifestView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/processing-manifest`)
}

export function getCaseBrief(matterId: string): Promise<CaseBriefView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/case-brief`)
}

export function getMatterUnderstanding(matterId: string): Promise<MatterUnderstandingView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/understanding`)
}

// --- Appeal intelligence ----------------------------------------------------

export type AppealRegime = 'gst' | 'income_tax_1961' | 'income_tax_2025'

export interface AppealBranch {
  key: string
  label: string
  stage: string
}

export interface AppealBranchesView {
  regime: string
  branches: Record<string, AppealBranch[]>
  sequence_is_mandatory: boolean
  notice: string
}

export interface RemedyAssessmentView {
  id: string
  matter_id: string
  regime: string
  proceeding_stage: string
  remedy_option: string
  suitability: string
  reasons: string[]
  supporting_evidence: string[]
  unresolved_requirements: string[]
  professional_decision: string
  decision_note: string | null
  decided_by_id: string | null
  decided_at: string | null
  version: number
  created_by_id: string
  created_at: string
  remedy_selected_automatically: boolean
}

export interface DelayCondonationView {
  id: string
  remedy_assessment_id: string | null
  order_date: string
  communication_date: string
  statutory_version: string
  actual_filing_date: string
  proposed_filing_date: string
  delay_days: number | null
  delay_basis: string
  reasons: string[]
  supporting_evidence: string[]
  affidavit_required: boolean
  affidavit_facts_recorded: boolean
  advocate_review_state: string
  missing_information: string[]
  limitation_conclusion: string
  rectification_does_not_extend_limitation_presumed: boolean
  created_at: string
}

export interface PreDepositRecordView {
  id: string
  regime: string
  proceeding_stage: string
  tax_period: string
  tax_head: string
  component: string
  admitted_amount: string
  disputed_amount: string
  previous_deposit_amount: string
  demand_total: string
  calculated_deposit: string | null
  calculation_status: string
  missing_authority: string[]
  created_at: string
}

export interface PreDepositCalculationView {
  regime: string
  proceeding_stage: string
  tax_period: string
  calculation_status: string
  calculated_deposit: string | null
  missing_authority: string[]
  totals: {
    admitted_amount: string
    disputed_amount: string
    previous_deposit_amount: string
    demand_total: string
    by_tax_head: Record<string, string>
    by_component: Record<string, string>
  }
  records: PreDepositRecordView[]
  notice: string
}

export function listAppealBranches(matterId: string, regime: AppealRegime): Promise<AppealBranchesView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/branches?regime=${encodeURIComponent(regime)}`)
}

export function listRemedyAssessments(matterId: string): Promise<RemedyAssessmentView[]> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/remedy-assessments`)
}

export function createRemedyAssessment(
  matterId: string,
  payload: {
    regime: AppealRegime
    proceeding_stage: string
    remedy_option: string
    reasons: string[]
    supporting_evidence: string[]
    unresolved_requirements: string[]
  },
): Promise<RemedyAssessmentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/remedy-assessments`, payload)
}

export function decideRemedyAssessment(
  matterId: string,
  assessmentId: string,
  payload: { decision: 'supported_by_advocate' | 'not_preferred' | 'deferred'; note: string; expected_version: number },
): Promise<RemedyAssessmentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/remedy-assessments/${assessmentId}/decision`, payload)
}

export function listDelayCondonation(matterId: string): Promise<DelayCondonationView[]> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/delay-condonation`)
}

export function createDelayCondonation(
  matterId: string,
  payload: {
    remedy_assessment_id?: string | null
    order_date: string
    communication_date: string
    statutory_version: string
    actual_filing_date: string
    proposed_filing_date: string
    reasons: string[]
    supporting_evidence: string[]
    affidavit_facts_recorded: boolean
  },
): Promise<DelayCondonationView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/delay-condonation`, payload)
}

export function listPreDeposit(matterId: string): Promise<PreDepositRecordView[]> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/pre-deposit`)
}

export function calculatePreDeposit(
  matterId: string,
  payload: {
    regime: AppealRegime
    proceeding_stage: string
    tax_period: string
    lines: Array<{
      tax_head: string
      component: string
      admitted_amount: string
      disputed_amount: string
      previous_deposit_amount: string
    }>
  },
): Promise<PreDepositCalculationView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/appeal-intelligence/pre-deposit/calculate`, payload)
}

// --- Draft workspace: edits, locks, regeneration, compare, paragraph review --

export interface DraftCompareChange {
  section_key: string
  occurrence: number
  heading: string | null
  from_text: string | null
  to_text: string | null
  change: 'added' | 'removed' | 'changed'
}

export interface DraftCompareView {
  draft_id: string
  from_revision_id: string
  to_revision_id: string
  from_revision_number: number
  to_revision_number: number
  changed_count: number
  changes: DraftCompareChange[]
}

export function editDraftParagraph(
  matterId: string,
  draftId: string,
  revisionId: string,
  paragraphId: string,
  payload: { text: string; note?: string | null },
): Promise<DraftDocumentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/revisions/${revisionId}/paragraphs/${paragraphId}/edit`, payload)
}

export function regenerateDraftSection(matterId: string, draftId: string, sectionKey: string): Promise<DraftDocumentView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/sections/${encodeURIComponent(sectionKey)}/regenerate`, {})
}

export function lockDraftSection(matterId: string, draftId: string, sectionKey: string): Promise<{ id: string; section_key: string; already_locked: boolean }> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/sections/${encodeURIComponent(sectionKey)}/lock`, {})
}

export function unlockDraftSection(matterId: string, draftId: string, sectionKey: string): Promise<{ id: string; section_key: string; locked: boolean }> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/sections/${encodeURIComponent(sectionKey)}/unlock`, {})
}

export function compareDraftRevisions(matterId: string, draftId: string, fromRevision: string, toRevision: string): Promise<DraftCompareView> {
  return api(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/compare?from_revision=${encodeURIComponent(fromRevision)}&to_revision=${encodeURIComponent(toRevision)}`)
}

export function reviewDraftParagraph(
  matterId: string,
  draftId: string,
  revisionId: string,
  paragraphId: string,
  payload: { decision: 'approved' | 'changes_requested' | 'rejected'; note: string; expected_paragraph_state_sha256: string },
): Promise<DraftParagraphReviewView> {
  return postJson(`/api/v1/matters/${encodeURIComponent(matterId)}/drafting/drafts/${draftId}/revisions/${revisionId}/paragraphs/${paragraphId}/reviews`, payload)
}
