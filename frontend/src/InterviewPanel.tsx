import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  FileSearch,
  History,
  Link2,
  Lock,
  MessageSquarePlus,
  Mic,
  Plus,
  ShieldQuestion,
  Sparkles,
} from 'lucide-react'

import {
  addInterviewQuestion,
  addInterviewStatement,
  correctInterviewStatement,
  createInterviewSession,
  getInterviewSession,
  interviewSuggestions,
  linkStatementEvidence,
  listDocuments,
  listInterviewSessions,
  reviewInterviewStatement,
  setInterviewStatus,
  type DocumentView,
  type InterviewSessionDetail,
  type InterviewSessionView,
  type InterviewStatementView,
  type InterviewSuggestion,
  type MatterView,
  type UserView,
} from './api'
import './interview.css'

const KIND_LABEL: Record<string, string> = {
  client_explanation: 'Client explanation',
  transaction_narration: 'Transaction narration',
  business_circumstance: 'Business circumstance',
  discrepancy_reason: 'Discrepancy reason',
  compliance_reason: 'Compliance reason',
  supplier_issue: 'Supplier issue',
  bona_fide: 'Bona fide explanation',
  client_follow_up: 'Client follow-up',
  missing_document: 'Missing document',
  staff_observation: 'Staff observation',
  staff_preliminary_conclusion: 'Staff preliminary conclusion',
  contradiction: 'Contradiction',
  departmental_allegation: 'Departmental allegation',
  ai_hypothesis: 'AI hypothesis',
}

const AUTHORITY_LABEL: Record<string, string> = {
  client_reported_fact: 'Client-reported · not proof',
  staff_observation: 'Observation only',
  staff_preliminary_conclusion: 'Preliminary conclusion · not a fact',
  departmental_allegation: 'Departmental allegation · unproven',
  unresolved_question: 'Unresolved question',
  ai_hypothesis: 'AI hypothesis · to test',
  documentary_evidence: 'Documentary evidence',
  verified_fact: 'Verified fact',
}

const REVIEW_LABEL: Record<string, string> = {
  unreviewed: 'Not reviewed',
  supported: 'Supported by the record',
  contradicted: 'Contradicted by the record',
  needs_clarification: 'Needs client clarification',
  accepted: 'Accepted by the advocate',
  rejected: 'Rejected',
}

function when(value: string): string {
  return new Date(value).toLocaleString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function authorityClass(authority: string): string {
  if (authority === 'client_reported_fact') return 'authority client'
  if (authority === 'staff_preliminary_conclusion') return 'authority preliminary'
  if (authority === 'departmental_allegation') return 'authority allegation'
  if (authority === 'unresolved_question') return 'authority open'
  return 'authority staff'
}

export function InterviewPanel({ matter, user }: { matter: MatterView; user: UserView }) {
  const [sessions, setSessions] = useState<InterviewSessionView[]>([])
  const [active, setActive] = useState<InterviewSessionDetail | null>(null)
  const [documents, setDocuments] = useState<DocumentView[]>([])
  const [suggestions, setSuggestions] = useState<InterviewSuggestion[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [kind, setKind] = useState('client_explanation')
  const [text, setText] = useState('')
  const [suppliedBy, setSuppliedBy] = useState<'client' | 'staff'>('client')
  const [questionCode, setQuestionCode] = useState('')
  const [contradicts, setContradicts] = useState('')
  const [correcting, setCorrecting] = useState<{ thread: string; text: string } | null>(null)
  const [reason, setReason] = useState('')
  const [evidenceFor, setEvidenceFor] = useState<string | null>(null)
  const [documentId, setDocumentId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [page, setPage] = useState('')
  const [relevance, setRelevance] = useState<'supports' | 'contradicts' | 'missing'>('supports')

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canReview =
    (role === 'owner' || role === 'reviewer') &&
    Boolean(user.role === 'admin' || matter.professional_authority)

  const selectedDocument = documents.find((document) => document.id === documentId)
  const statements = active?.statements ?? []
  const contradictions = statements.filter((row) => row.contradicts_thread_id)
  const missing = statements.filter((row) => row.kind === 'missing_document')

  useEffect(() => {
    Promise.all([listInterviewSessions(matter.id), listDocuments(matter.id)])
      .then(async ([rows, docs]) => {
        setSessions(rows)
        setDocuments(docs)
        if (rows.length > 0) setActive(await getInterviewSession(matter.id, rows[0].id))
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : 'Load failed'))
  }, [matter.id])

  async function openSession(sessionId: string) {
    setBusy(true)
    setError(null)
    try {
      const detail = await getInterviewSession(matter.id, sessionId)
      setActive(detail)
      setSuggestions((await interviewSuggestions(matter.id, sessionId)).suggestions)
      setEvidenceFor(null)
      setCorrecting(null)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The session did not load')
    } finally {
      setBusy(false)
    }
  }

  async function createSession(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    setBusy(true)
    setError(null)
    try {
      const detail = await createInterviewSession(
        matter.id,
        String(data.get('title')),
        String(data.get('regime')) === 'income_tax' ? 'income_tax' : 'gst',
      )
      setSessions(await listInterviewSessions(matter.id))
      setActive(detail)
      setSuggestions((await interviewSuggestions(matter.id, detail.session.id)).suggestions)
      form.reset()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The session was not created')
    } finally {
      setBusy(false)
    }
  }

  async function record(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!active) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await addInterviewStatement(matter.id, active.session.id, {
        kind,
        text,
        supplied_by: kind === 'staff_observation' ||
          kind === 'staff_preliminary_conclusion' ||
          kind === 'departmental_allegation' ||
          kind === 'ai_hypothesis'
          ? 'staff'
          : suppliedBy,
        question_code: questionCode || null,
        contradicts_thread_id: contradicts || null,
      })
      setText('')
      setQuestionCode('')
      setContradicts('')
      await refresh(active.session.id)
      setNotice('Recorded. The statement is immutable; a correction adds a new version.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The statement was not saved')
    } finally {
      setBusy(false)
    }
  }

  async function refresh(sessionId: string) {
    setActive(await getInterviewSession(matter.id, sessionId))
    setSuggestions((await interviewSuggestions(matter.id, sessionId)).suggestions)
    setSessions(await listInterviewSessions(matter.id))
  }

  async function correct() {
    if (!active || !correcting) return
    setBusy(true)
    setError(null)
    try {
      await correctInterviewStatement(
        matter.id,
        active.session.id,
        correcting.thread,
        correcting.text,
        reason,
      )
      setCorrecting(null)
      setReason('')
      await refresh(active.session.id)
      setNotice('The correction is a new version. The earlier version stays readable.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The correction was not saved')
    } finally {
      setBusy(false)
    }
  }

  async function addEvidence(thread: string) {
    if (!active || !documentId || !versionId) return
    setBusy(true)
    setError(null)
    try {
      await linkStatementEvidence(matter.id, active.session.id, thread, {
        document_id: documentId,
        document_version_id: versionId,
        page_number: page ? Number(page) : null,
        relevance,
        note: null,
      })
      setEvidenceFor(null)
      setPage('')
      await refresh(active.session.id)
      setNotice('Evidence linked to this exact statement version and page.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The evidence was not linked')
    } finally {
      setBusy(false)
    }
  }

  async function review(statement: InterviewStatementView, status: string, note: string) {
    if (!active) return
    setBusy(true)
    setError(null)
    try {
      await reviewInterviewStatement(matter.id, active.session.id, statement.thread_id, status, note)
      await refresh(active.session.id)
      setNotice('Review recorded. The client words are unchanged.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The review was not recorded')
    } finally {
      setBusy(false)
    }
  }

  async function acceptSuggestion(suggestion: InterviewSuggestion) {
    if (!active) return
    setBusy(true)
    setError(null)
    try {
      await addInterviewQuestion(matter.id, active.session.id, {
        code: suggestion.code,
        category: suggestion.category,
        prompt: suggestion.prompt,
        rationale: suggestion.rationale,
      })
      await refresh(active.session.id)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The question was not added')
    } finally {
      setBusy(false)
    }
  }

  async function changeStatus(status: 'planned' | 'in_progress' | 'completed') {
    if (!active) return
    setBusy(true)
    try {
      await setInterviewStatus(matter.id, active.session.id, status)
      await refresh(active.session.id)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The status was not changed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="workspace interview">
      <div className="matter-context">
        <span>{matter.jurisdiction}</span>
        <strong>{matter.reference}</strong>
        <p>{matter.title}</p>
      </div>

      <div className="workflow-head">
        <div>
          <span className="eyebrow">
            <Mic size={14} /> Client interview
          </span>
          <h1>What the client says,<br /><em>and what is only claimed.</em></h1>
          <p className="workflow-role">
            Your matter role: <strong>{role}</strong>. Statements are immutable and never become
            verified facts on their own.
          </p>
        </div>
        <div className="progress-card">
          <div className="progress-top">
            <strong>{statements.length}</strong>
            <span>recorded statements</span>
          </div>
          <div className="progress-top">
            <strong>{contradictions.length}</strong>
            <span>flagged contradictions</span>
          </div>
          <div className="progress-top">
            <strong>{missing.length}</strong>
            <span>missing documents</span>
          </div>
        </div>
      </div>

      {error && (
        <div className="error-state" role="alert">
          <strong>Action refused</strong>
          <p>{error}</p>
        </div>
      )}
      {notice && (
        <div className="policy-banner" role="status">
          <CheckCircle2 size={18} />
          <p>{notice}</p>
        </div>
      )}

      <div className="interview-columns">
        <aside className="side-card">
          <h2>
            <Mic size={16} /> Sessions
          </h2>
          <ul className="session-list">
            {sessions.length === 0 && <li className="hint">No interview yet.</li>}
            {sessions.map((row) => (
              <li key={row.id}>
                <button
                  className={active?.session.id === row.id ? 'session active' : 'session'}
                  onClick={() => openSession(row.id)}
                  disabled={busy}
                >
                  <strong>{row.title}</strong>
                  <small>
                    {row.regime === 'gst' ? 'GST' : 'Income tax'} · {row.status} ·{' '}
                    {row.statement_count} statements
                  </small>
                </button>
              </li>
            ))}
          </ul>
          {canWrite && (
            <form className="stack-form" onSubmit={createSession}>
              <label>
                New session title
                <input name="title" minLength={3} maxLength={240} required />
              </label>
              <label>
                Regime
                <select name="regime" defaultValue="gst">
                  <option value="gst">GST</option>
                  <option value="income_tax">Income tax</option>
                </select>
              </label>
              <button disabled={busy}>
                <Plus size={15} /> Start session
              </button>
            </form>
          )}
        </aside>

        <div className="interview-main">
          {!active ? (
            <div className="empty-state">Select or start an interview session.</div>
          ) : (
            <>
              <div className="session-head">
                <div>
                  <span className="eyebrow">
                    {active.session.regime === 'gst' ? 'GST' : 'Income tax'} questionnaire
                  </span>
                  <h2>{active.session.title}</h2>
                  <p className="hint">
                    {active.questions.length} questions · baseline template plus selected
                    investigation questions.
                  </p>
                </div>
                {canWrite && (
                  <div className="row-actions">
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => changeStatus('in_progress')}
                    >
                      Start
                    </button>
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => changeStatus('completed')}
                    >
                      Complete
                    </button>
                  </div>
                )}
              </div>

              <details className="panel">
                <summary>
                  <ShieldQuestion size={15} /> Questionnaire · {active.questions.length} prompts
                </summary>
                <ol className="question-list">
                  {active.questions.map((question) => (
                    <li key={question.id}>
                      <span className="step-number">{question.position}</span>
                      <div>
                        <p>{question.prompt}</p>
                        <small>
                          {question.category} · {question.code} · {question.origin.replace('_', ' ')}
                        </small>
                        {question.rationale && <small className="rationale">{question.rationale}</small>}
                      </div>
                      {canWrite && (
                        <button
                          className="secondary"
                          onClick={() => {
                            setQuestionCode(question.code)
                            setText('')
                            document.getElementById('capture')?.scrollIntoView()
                          }}
                        >
                          Answer
                        </button>
                      )}
                    </li>
                  ))}
                </ol>
              </details>

              <section className="panel" aria-label="Capture a statement">
                <h2 id="capture">
                  <MessageSquarePlus size={16} /> Record a statement
                </h2>
                {canWrite ? (
                  <form className="stack-form" onSubmit={record}>
                    <div className="form-row">
                      <label>
                        Kind
                        <select value={kind} onChange={(event) => setKind(event.target.value)}>
                          {Object.entries(KIND_LABEL).map(([value, label]) => (
                            <option key={value} value={value}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Supplied by
                        <select
                          value={suppliedBy}
                          onChange={(event) =>
                            setSuppliedBy(event.target.value === 'staff' ? 'staff' : 'client')
                          }
                        >
                          <option value="client">Client</option>
                          <option value="staff">Staff</option>
                        </select>
                      </label>
                      <label>
                        Question
                        <select
                          value={questionCode}
                          onChange={(event) => setQuestionCode(event.target.value)}
                        >
                          <option value="">Not linked</option>
                          {active.questions.map((question) => (
                            <option key={question.id} value={question.code}>
                              {question.code}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Contradicts
                        <select
                          value={contradicts}
                          onChange={(event) => setContradicts(event.target.value)}
                        >
                          <option value="">Nothing</option>
                          {statements.map((row) => (
                            <option key={row.thread_id} value={row.thread_id}>
                              {KIND_LABEL[row.kind] ?? row.kind}: {row.text.slice(0, 40)}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label>
                      Statement in the client's words
                      <textarea
                        value={text}
                        rows={4}
                        maxLength={20000}
                        required
                        minLength={3}
                        placeholder="Record the account, the transaction and the reason given."
                        onChange={(event) => setText(event.target.value)}
                      />
                    </label>
                    <div className="row-actions">
                      <button disabled={busy || text.trim().length < 3}>Record statement</button>
                      <small className="hint">
                        Client statements carry client-reported authority. Preliminary conclusions
                        stay preliminary.
                      </small>
                    </div>
                  </form>
                ) : (
                  <p className="hint">
                    <Lock size={13} /> Read only for your role.
                  </p>
                )}
              </section>

              <section className="panel">
                <h2>
                  <FileSearch size={16} /> Statements and evidence
                </h2>
                {statements.length === 0 && <p className="hint">Nothing recorded yet.</p>}
                <ul className="statement-list">
                  {statements.map((row) => (
                    <li key={row.id} className={row.contradicts_thread_id ? 'contradicted' : ''}>
                      <div className="statement-head">
                        <span className={authorityClass(row.authority)}>
                          {AUTHORITY_LABEL[row.authority] ?? row.authority}
                        </span>
                        <strong>{KIND_LABEL[row.kind] ?? row.kind}</strong>
                        <small>
                          v{row.version}
                          {row.version_count > 1 ? ` of ${row.version_count}` : ''} ·{' '}
                          {when(row.created_at)}
                        </small>
                      </div>
                      <p className="statement-text">{row.text}</p>
                      {row.correction_reason && (
                        <p className="hint">
                          <History size={13} /> Corrected: {row.correction_reason}
                        </p>
                      )}
                      {row.contradicts_thread_id && (
                        <p className="contradiction-tag">
                          <AlertTriangle size={13} /> Flagged as contradicting an earlier account
                        </p>
                      )}
                      <div className="evidence-list">
                        {row.evidence.map((link) => (
                          <span key={link.id} className={link.superseded ? 'evidence-tag stale' : 'evidence-tag'}>
                            <Link2 size={12} /> {link.relevance} · version {link.document_version_id.slice(0, 6)}
                            {link.page_number ? ` p.${link.page_number}` : ''}
                            {link.superseded ? ' · superseded' : ''}
                          </span>
                        ))}
                      </div>
                      <div className="statement-foot">
                        <span className={row.review_status === 'unreviewed' ? 'review muted' : 'review'}>
                          {REVIEW_LABEL[row.review_status] ?? row.review_status}
                        </span>
                        {row.review_note && <small className="hint">{row.review_note}</small>}
                      </div>
                      {canWrite && (
                        <div className="row-actions">
                          <button
                            className="secondary"
                            onClick={() => {
                              setEvidenceFor(evidenceFor === row.thread_id ? null : row.thread_id)
                              setDocumentId('')
                              setVersionId('')
                            }}
                          >
                            <Link2 size={14} /> Link evidence
                          </button>
                          <button
                            className="secondary"
                            onClick={() => {
                              setCorrecting({ thread: row.thread_id, text: row.text })
                              setReason('')
                            }}
                          >
                            Correct
                          </button>
                        </div>
                      )}
                      {evidenceFor === row.thread_id && (
                        <div className="inline-form">
                          <label>
                            Document
                            <select
                              value={documentId}
                              onChange={(event) => {
                                setDocumentId(event.target.value)
                                setVersionId('')
                              }}
                            >
                              <option value="">Choose a document</option>
                              {documents.map((document) => (
                                <option key={document.id} value={document.id}>
                                  {document.title}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Exact version
                            <select value={versionId} onChange={(event) => setVersionId(event.target.value)}>
                              <option value="">Choose a version</option>
                              {selectedDocument?.versions.map((version) => (
                                <option key={version.id} value={version.id}>
                                  v{version.version_number} · {version.original_filename}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Page
                            <input
                              type="number"
                              min={1}
                              value={page}
                              onChange={(event) => setPage(event.target.value)}
                            />
                          </label>
                          <label>
                            Relevance
                            <select
                              value={relevance}
                              onChange={(event) =>
                                setRelevance(event.target.value as 'supports' | 'contradicts' | 'missing')
                              }
                            >
                              <option value="supports">Supports</option>
                              <option value="contradicts">Contradicts</option>
                              <option value="missing">Missing</option>
                            </select>
                          </label>
                          <button
                            disabled={busy || !documentId || !versionId}
                            onClick={() => addEvidence(row.thread_id)}
                          >
                            Attach to this version
                          </button>
                        </div>
                      )}
                      {correcting?.thread === row.thread_id && (
                        <div className="inline-form">
                          <label>
                            Corrected text
                            <textarea
                              rows={3}
                              value={correcting.text}
                              onChange={(event) =>
                                setCorrecting({ thread: row.thread_id, text: event.target.value })
                              }
                            />
                          </label>
                          <label>
                            Reason for the correction
                            <input
                              value={reason}
                              minLength={10}
                              maxLength={2000}
                              onChange={(event) => setReason(event.target.value)}
                            />
                          </label>
                          <button disabled={busy || reason.trim().length < 10} onClick={correct}>
                            Append correction
                          </button>
                        </div>
                      )}
                      {canReview && (
                        <details className="review-box">
                          <summary>Review this statement</summary>
                          <form
                            onSubmit={(event) => {
                              event.preventDefault()
                              const data = new FormData(event.currentTarget)
                              review(row, String(data.get('status')), String(data.get('note') ?? ''))
                            }}
                          >
                            <label>
                              Decision
                              <select name="status" defaultValue="supported">
                                {Object.entries(REVIEW_LABEL)
                                  .filter(([value]) => value !== 'unreviewed')
                                  .map(([value, label]) => (
                                    <option key={value} value={value}>
                                      {label}
                                    </option>
                                  ))}
                              </select>
                            </label>
                            <label>
                              What did you check?
                              <textarea name="note" rows={2} maxLength={4000} required />
                            </label>
                            <button disabled={busy}>Record review</button>
                          </form>
                        </details>
                      )}
                    </li>
                  ))}
                </ul>
              </section>

              <section className="panel">
                <h2>
                  <Sparkles size={16} /> Suggested investigation questions
                </h2>
                <p className="hint">
                  Selected by written rules from the allegations, the gaps and the answers already
                  given. No external model is used.
                </p>
                {suggestions.length === 0 && <p className="hint">No rule matches yet.</p>}
                <ul className="suggestion-list">
                  {suggestions.map((suggestion) => (
                    <li key={suggestion.rule_id}>
                      <p>{suggestion.prompt}</p>
                      <small>{suggestion.rationale}</small>
                      {suggestion.statutory_pointer && (
                        <small className="pointer">
                          <AlertTriangle size={12} /> {suggestion.statutory_pointer}
                        </small>
                      )}
                      {canWrite && (
                        <button className="secondary" disabled={busy} onClick={() => acceptSuggestion(suggestion)}>
                          <Plus size={14} /> Add to questionnaire
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
