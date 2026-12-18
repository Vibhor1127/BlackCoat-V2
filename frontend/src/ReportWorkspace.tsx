import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { AlertTriangle, ArrowLeft, CheckCircle2, Eye, FileSearch, RefreshCw, ShieldAlert } from 'lucide-react'

import {
  createLearningReview,
  createProfessionalEvaluation,
  createReportReview,
  getInvestigationReport,
  getLearningReviewQueue,
  listEvaluationScenarios,
  listLearningReviews,
  listProfessionalEvaluations,
  type EvaluationScenariosView,
  type IntegratedReportView,
  type LearningReviewQueueView,
  type LearningReviewView,
  type MatterView,
  type ProfessionalEvaluationView,
  type ReportEvidenceLink,
  type UserView,
} from './api'
import { REPORT_SECTIONS, collectSectionFindings } from './reportUtils'
import { GroundedAnswerWorkspace } from './GroundedAnswerWorkspace'
import './report-drafting.css'

function GenericValue({ value }: { value: unknown }): ReactNode {
  if (value === null || value === undefined) return <span className="rd-muted">Not recorded</span>
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return <span>{String(value)}</span>
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="rd-muted">None recorded</span>
    return (
      <ul className="rd-generic-list">
        {value.map((item, index) => (
          <li key={index}>
            <GenericValue value={item} />
          </li>
        ))}
      </ul>
    )
  }
  if (typeof value === 'object') {
    return (
      <dl className="rd-generic-dl">
        {Object.entries(value as Record<string, unknown>).map(([key, child]) => (
          <div key={key}>
            <dt>{key.replace(/_/g, ' ')}</dt>
            <dd><GenericValue value={child} /></dd>
          </div>
        ))}
      </dl>
    )
  }
  return <span>{String(value)}</span>
}

function when(value: string | null | undefined): string {
  if (!value) return '—'
  return new Date(value).toLocaleString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function ReportWorkspace({ matter, user, onOpenDrafting }: { matter: MatterView; user: UserView; onOpenDrafting?: () => void }) {
  const [report, setReport] = useState<IntegratedReportView | null>(null)
  const [section, setSection] = useState(REPORT_SECTIONS[0].key)
  const [traceFindingId, setTraceFindingId] = useState<string | null>(null)
  const [showAllTrace, setShowAllTrace] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [reviewNote, setReviewNote] = useState('')
  const [reviewDecision, setReviewDecision] = useState<'approved_point' | 'clarification_needed' | 'changes_required'>('approved_point')
  const [reviewFindingId, setReviewFindingId] = useState('')
  const [staffNote, setStaffNote] = useState('')
  const [staffFindingId, setStaffFindingId] = useState('')

  const isViewer = matter.matter_role === 'viewer'
  const canPrepare = !isViewer
  const canAdvocate = Boolean(matter.professional_authority) && !isViewer

  async function load() {
    setLoading(true)
    setError(null)
    try {
      setReport(await getInvestigationReport(matter.id))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load the investigation report')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    getInvestigationReport(matter.id)
      .then((data) => { if (active) { setReport(data); setError(null) } })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load the investigation report') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [matter.id])

  const sectionFindings = useMemo(() => {
    if (!report) return []
    return collectSectionFindings(report.sections[section])
  }, [report, section])
  const allFindings = useMemo(() => {
    if (!report) return []
    const merged = new Map<string, { id: string; label: string; text: string }>()
    Object.values(report.sections).forEach((value) => {
      collectSectionFindings(value).forEach((item) => merged.set(item.id, item))
    })
    return [...merged.values()]
  }, [report])
  const activeTraceFindings = showAllTrace ? allFindings : sectionFindings
  const traceTarget = traceFindingId ?? sectionFindings[0]?.id ?? null
  const traceEvidence: ReportEvidenceLink[] = traceTarget ? report?.traceability?.evidence_by_finding[traceTarget] ?? [] : []
  const traceAuthorities = traceTarget
    ? (report?.traceability?.authority_links ?? []).filter((row) => row.subject_id === traceTarget)
    : []
  const sectionReviews = report?.reviews?.filter((row) => row.section_key === section) ?? []
  const selectedFinding = allFindings.find((row) => row.id === traceFindingId)

  async function submitStaff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!report) return
    if (staffNote.trim().length < 5) {
      setError('Write a preliminary finding of at least five characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      await createReportReview(matter.id, {
        expected_report_sha256: report.report_sha256,
        kind: 'staff_preliminary',
        section_key: section,
        finding_id: staffFindingId || null,
        decision: 'prepared',
        note: staffNote.trim(),
      })
      setStaffNote('')
      setNotice('Staff preliminary finding recorded against the current report snapshot.')
      await load()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the preliminary finding')
    } finally {
      setBusy(false)
    }
  }

  async function submitAdvocate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!report) return
    if (reviewNote.trim().length < 5) {
      setError('Record an advocate review note of at least five characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      await createReportReview(matter.id, {
        expected_report_sha256: report.report_sha256,
        kind: 'advocate_point_review',
        section_key: section,
        finding_id: reviewFindingId || null,
        decision: reviewDecision,
        note: reviewNote.trim(),
      })
      setReviewNote('')
      setNotice('Advocate point-wise review recorded against the exact report hash.')
      await load()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the advocate review')
    } finally {
      setBusy(false)
    }
  }

  function jumpToEvidence(findingId: string) {
    setTraceFindingId(findingId)
    window.setTimeout(() => document.getElementById('report-trace')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 0)
  }

  function jumpToFinding(findingId: string) {
    setShowAllTrace(true)
    window.setTimeout(() => document.getElementById(`finding-anchor-${findingId}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 0)
  }

  if (loading && !report) return <section className="workspace rd-workspace"><div className="loading-state" role="status">Loading the integrated investigation report…</div></section>
  if (!report) return <section className="workspace rd-workspace"><div className="error-state" role="alert"><strong>Report unavailable</strong><p>{error}</p></div></section>

  const runs = report.bound_financial_runs
  const staleCount = report.review_state?.stale_reviews ?? 0

  return (
    <section className="workspace rd-workspace">
      <div className="rd-head">
        <div>
          <span className="eyebrow"><FileSearch size={14}/>Integrated investigation report</span>
          <h1>Findings with their<br/><em>sources in sight.</em></h1>
          <p>{report.notice}</p>
        </div>
        <div className="rd-head-actions">
          <button type="button" className="rd-secondary" onClick={() => { void load() }} disabled={busy}><RefreshCw size={15}/>Refresh report</button>
        </div>
      </div>

      <div className="rd-meta-grid">
        <article><span>Report hash</span><code title={report.report_sha256}>{report.report_sha256.slice(0, 16)}…</code><small>Generated {when(report.generated_at)}</small></article>
        <article><span>GST reconciliation run</span><strong>{runs.gst_run_id ? runs.gst_run_id.slice(0, 12) + '…' : 'Not recorded'}</strong><small>{runs.gst_result_sha256 ? 'Result ' + runs.gst_result_sha256.slice(0, 12) + '…' : 'No bound run'}</small></article>
        <article><span>Income Tax run</span><strong>{runs.income_tax_run_id ? runs.income_tax_run_id.slice(0, 12) + '…' : 'Not recorded'}</strong><small>{runs.income_tax_result_sha256 ? 'Result ' + runs.income_tax_result_sha256.slice(0, 12) + '…' : 'No bound run'}</small></article>
        <article><span>Review state</span><strong>{report.review_state?.advocate_reviewed_points ?? 0} approved points</strong><small>{staleCount} stale review(s) · {report.invalidated_reviews.length} invalidated run note(s)</small></article>
      </div>

      {report.blockers.length > 0 && (
        <div className="rd-alert blocked" role="alert"><AlertTriangle size={17}/><div><strong>Report blockers</strong><ul>{report.blockers.map((item) => <li key={item}>{item}</li>)}</ul></div></div>
      )}
      {report.invalidated_reviews.length > 0 && (
        <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Run-bound notes invalidated</strong><p>{report.invalidation_notice} Invalidated note ids: {report.invalidated_reviews.join(', ')}.</p></div></div>
      )}
      {error && <div className="error-state" role="alert"><strong>Request failed</strong><p>{error}</p></div>}
      {notice && <div className="rd-notice" role="status"><CheckCircle2 size={15}/>{notice}</div>}

      <GroundedAnswerWorkspace
        matter={matter}
        initialQuestion={allFindings.find((item) => /legal issue|statutory|ground/i.test(item.label))?.text ?? `Determine the applicable GST provisions for ${matter.title}`}
        onOpenDrafting={onOpenDrafting ?? (() => undefined)}
      />

      <div className="rd-layout">
        <nav className="rd-section-nav" aria-label="Report sections">
          {REPORT_SECTIONS.map((item, index) => {
            const count = report.reviews?.filter((row) => row.section_key === item.key).length ?? 0
            return (
              <button key={item.key} type="button" className={section === item.key ? 'active' : ''} onClick={() => { setSection(item.key); setTraceFindingId(null); setReviewFindingId(''); setStaffFindingId(''); setNotice(null); setError(null) }}>
                <span className="rd-index">{index + 1}</span>
                <span><strong>{item.label}</strong><small>{item.hint}</small></span>
                {count > 0 && <i>{count}</i>}
              </button>
            )
          })}
        </nav>

        <div className="rd-content">
          <article className="rd-card">
            <div className="rd-card-head">
              <div><span className="rd-kicker">{REPORT_SECTIONS.find((row) => row.key === section)?.hint}</span><h2>{REPORT_SECTIONS.find((row) => row.key === section)?.label}</h2></div>
              <span className="rd-pill">{sectionFindings.length} finding(s)</span>
            </div>
            <div className="rd-section-body"><GenericValue value={report.sections[section]} /></div>
          </article>

          <article className="rd-card">
            <div className="rd-card-head"><div><span className="rd-kicker">Evidence navigation</span><h2>Findings and original evidence</h2></div>
              <label className="rd-check"><input type="checkbox" checked={showAllTrace} onChange={(event) => { setShowAllTrace(event.target.checked); setTraceFindingId(null) }}/>Show all report findings</label>
            </div>
            {activeTraceFindings.length === 0 ? <p className="rd-muted">This section has no finding records with a traceable id. Add reviewed findings in the Investigation workspace.</p> : (
              <div className="rd-finding-list">
                {activeTraceFindings.map((item) => {
                  const links = report.traceability?.evidence_by_finding[item.id] ?? []
                  const authorities = (report.traceability?.authority_links ?? []).filter((row) => row.subject_id === item.id)
                  return (
                    <div key={item.id} id={`finding-anchor-${item.id}`} className={`rd-finding ${traceTarget === item.id ? 'selected' : ''}`}>
                      <div>
                        <span className="rd-tag">{item.label}</span>
                        <p>{item.text}</p>
                        <small>Finding id {item.id.slice(0, 8)}… · {links.length} evidence link(s) · {authorities.length} authority link(s)</small>
                      </div>
                      <button type="button" className="rd-secondary" onClick={() => jumpToEvidence(item.id)}><Eye size={14}/>Open evidence</button>
                    </div>
                  )
                })}
              </div>
            )}
          </article>

          <article className="rd-card" id="report-trace">
            <div className="rd-card-head"><div><span className="rd-kicker">Traceability</span><h2>{selectedFinding ? `Source detail · ${selectedFinding.label}` : 'Select a finding to inspect its sources'}</h2></div>
              {selectedFinding && <button type="button" className="rd-secondary" onClick={() => jumpToFinding(selectedFinding.id)}><ArrowLeft size={14}/>Back to finding</button>}
            </div>
            {selectedFinding ? <p className="rd-quote">{selectedFinding.text}</p> : <p className="rd-muted">Use “Open evidence” on a finding to inspect its exact document version, page, authority passage and adverse-treatment assessment.</p>}
            {selectedFinding && (
              <div className="rd-trace-grid">
                <div>
                  <h3>Document evidence</h3>
                  {traceEvidence.length === 0 ? <p className="rd-muted">No documentary evidence is linked to this finding.</p> : (
                    <ul className="rd-trace-list">
                      {traceEvidence.map((row) => (
                        <li key={row.id}>
                          <strong>Document {row.document_id.slice(0, 10)}… · version {row.document_version_id.slice(0, 10)}…</strong>
                          <span>Page {row.page_number ?? 'not stated'} · {row.relevance}</span>
                          {row.note && <p>{row.note}</p>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <h3>Governed authorities</h3>
                  {traceAuthorities.length === 0 ? <p className="rd-muted">No authority link is attached to this finding.</p> : (
                    <ul className="rd-trace-list">
                      {traceAuthorities.map((row) => (
                        <li key={row.link_id}>
                          <strong>{row.citation || row.link_id}</strong>
                          <span>{row.authority_type} · passage {row.passage_id ? row.passage_id.slice(0, 8) + '…' : 'none'} · {row.passage_verified ? 'source verified' : 'source not verified'}</span>
                          <span>{row.verification_state} · {row.professional_review_state}</span>
                          {row.assessments.map((assessment, index) => (
                            <p key={index}>
                              {assessment.role} · binding {assessment.binding_state}
                              {assessment.differing_facts ? ` · distinguishes: ${assessment.differing_facts}` : ''}
                              {!assessment.treatment_known ? ' · treatment not known' : ''}
                            </p>
                          ))}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </article>

          <article className="rd-card">
            <div className="rd-card-head"><div><span className="rd-kicker">Point-wise review</span><h2>Recorded report reviews</h2></div><span className="rd-pill">{sectionReviews.length} on this section</span></div>
            {sectionReviews.length === 0 ? <p className="rd-muted">No staff preparation or advocate point review has been recorded for this section.</p> : (
              <ul className="rd-review-list">
                {sectionReviews.map((row) => (
                  <li key={row.id} className={row.stale ? 'stale' : ''}>
                    <div><span className="rd-tag">{row.kind.replace(/_/g, ' ')}</span><strong>{row.decision.replace(/_/g, ' ')}</strong>{row.stale && <span className="rd-stale">Stale · report changed</span>}</div>
                    <p>{row.note}</p>
                    <small>{when(row.created_at)} · hash {row.report_sha256.slice(0, 12)}…</small>
                  </li>
                ))}
              </ul>
            )}
          </article>

          {isViewer && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Read-only access</strong><p>Viewer accounts can read the report and its traceability but cannot prepare or review findings.</p></div></div>}

          {canPrepare && (
            <form className="rd-card rd-form" onSubmit={submitStaff}>
              <div className="rd-card-head"><div><span className="rd-kicker">Staff preparation</span><h2>Record a preliminary finding</h2></div></div>
              <label>Linked finding (optional)<select value={staffFindingId} onChange={(event) => setStaffFindingId(event.target.value)}><option value="">Section-level note</option>{allFindings.map((row) => <option key={row.id} value={row.id}>{row.label} · {row.text.slice(0, 70)}</option>)}</select></label>
              <label>Preliminary finding<textarea value={staffNote} onChange={(event) => setStaffNote(event.target.value)} placeholder="State the preliminary finding and the exact evidence still needed…" maxLength={8000}/></label>
              <button type="submit" disabled={busy}>Record staff preliminary finding</button>
            </form>
          )}

          {canAdvocate ? (
            <form className="rd-card rd-form" onSubmit={submitAdvocate}>
              <div className="rd-card-head"><div><span className="rd-kicker">Advocate authority</span><h2>Point-wise advocate review</h2></div><span className="rd-pill">Exact report hash</span></div>
              <div className="rd-form-row">
                <label>Decision<select value={reviewDecision} onChange={(event) => setReviewDecision(event.target.value as typeof reviewDecision)}><option value="approved_point">Approve point</option><option value="clarification_needed">Clarification needed</option><option value="changes_required">Changes required</option></select></label>
                <label>Finding (optional)<select value={reviewFindingId} onChange={(event) => setReviewFindingId(event.target.value)}><option value="">Section-level review</option>{allFindings.map((row) => <option key={row.id} value={row.id}>{row.label} · {row.text.slice(0, 70)}</option>)}</select></label>
              </div>
              <label>Advocate note<textarea value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Record the professional reason for this point-wise decision…" maxLength={8000}/></label>
              <button type="submit" disabled={busy}>Record advocate review</button>
              <small>Review is bound to hash {report.report_sha256.slice(0, 16)}…. Any material record change makes it stale.</small>
            </form>
          ) : !isViewer && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Advocate review locked</strong><p>Your membership does not carry professional authority. Staff can prepare findings; an authorised advocate must record point-wise approval.</p></div></div>}

          {canAdvocate && <ProfessionalEvaluationCard matter={matter} />}
          <LearningReviewQueueCard matter={matter} canReview={canAdvocate} />
        </div>
      </div>
      <p className="rd-footnote">Liability is not admitted. This report is an investigation aid for {user.display_name}; it is not a reply, appeal or filing and does not create an advocate–client communication.</p>
    </section>
  )
}

export function ProfessionalEvaluationCard({ matter }: { matter: MatterView }) {
  const [data, setData] = useState<EvaluationScenariosView | null>(null)
  const [existing, setExisting] = useState<ProfessionalEvaluationView[]>([])
  const [scenarioId, setScenarioId] = useState('')
  const [scores, setScores] = useState<Record<string, string>>({})
  const [explanation, setExplanation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    Promise.all([listEvaluationScenarios(), listProfessionalEvaluations(matter.id)])
      .then(([scenarioData, evaluations]) => {
        if (!active) return
        setData(scenarioData)
        setExisting(evaluations)
        setScenarioId(scenarioData.scenarios[0]?.id ?? '')
        setScores(Object.fromEntries(scenarioData.criteria.map((item) => [item.key, '5'])))
      })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load evaluation scenarios') })
    return () => { active = false }
  }, [matter.id])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!data || !scenarioId) return
    const parsed: Record<string, number> = {}
    for (const criterion of data.criteria) {
      const value = Number(scores[criterion.key] ?? '')
      if (!Number.isInteger(value) || value < 0 || value > 10) {
        setError(`Score for ${criterion.label} must be an integer from 0 to 10.`)
        return
      }
      parsed[criterion.key] = value
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createProfessionalEvaluation(matter.id, {
        scenario_id: scenarioId,
        scores: parsed,
        explanation: explanation.trim(),
      })
      setExisting((rows) => [...rows, created])
      setExplanation('')
      setNotice(
        `Evaluation recorded: ${created.total_score}/100. Critical failures: ${
          created.critical_failures.length === 0 ? 'none' : created.critical_failures.join(', ')
        }. Training was not triggered.`,
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the evaluation')
    } finally {
      setBusy(false)
    }
  }

  if (error && !data) return <div className="rd-alert blocked" role="alert"><AlertTriangle size={17}/><div><strong>Evaluation unavailable</strong><p>{error}</p></div></div>
  return (
    <article className="rd-card">
      <div className="rd-card-head"><div><span className="rd-kicker">Professional evaluation</span><h2>Score a synthetic scenario</h2></div><span className="rd-pill">{existing.length} recorded</span></div>
      {!data ? <p className="rd-muted">Loading evaluation scenarios…</p> : (
        <form className="rd-form" onSubmit={submit}>
          <label>Scenario<select value={scenarioId} onChange={(event) => setScenarioId(event.target.value)}>{data.scenarios.map((row) => <option key={row.id} value={row.id}>{row.title || row.id}</option>)}</select></label>
          <div className="rd-meta-grid compact">
            {data.criteria.map((criterion) => (
              <article key={criterion.key}>
                <span>{criterion.label}</span>
                <input type="number" min={0} max={10} step={1} value={scores[criterion.key] ?? '5'} onChange={(event) => setScores({ ...scores, [criterion.key]: event.target.value })}/>
                <small>0–10{data.critical_criteria.includes(criterion.key) ? ' · critical' : ''}</small>
              </article>
            ))}
          </div>
          <label>Explanation<textarea value={explanation} onChange={(event) => setExplanation(event.target.value)} placeholder="Explain the scores. Experience notes, approved learning examples and authoritative law stay separate." maxLength={8000}/></label>
          {error && <div className="rd-alert blocked" role="alert"><p>{error}</p></div>}
          {notice && <div className="rd-alert ok" role="status"><p>{notice}</p></div>}
          <button type="submit" disabled={busy}>Record professional evaluation</button>
          <small>Each evaluation never starts training and never updates production weights.</small>
        </form>
      )}
      {existing.length > 0 && (
        <ul className="rd-review-list">
          {existing.map((row) => (
            <li key={row.id}>
              <div><strong>{row.scenario_id}</strong><span className="rd-tag">{row.total_score}/100</span></div>
              <small>{when(row.created_at)} · training triggered: {String(row.training_triggered)}</small>
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}

export function LearningReviewQueueCard({ matter, canReview }: { matter: MatterView; canReview: boolean }) {
  const [queue, setQueue] = useState<LearningReviewQueueView | null>(null)
  const [existing, setExisting] = useState<LearningReviewView[]>([])
  const [selected, setSelected] = useState('')
  const [decision, setDecision] = useState<'reviewed_verified' | 'corrected' | 'rejected' | 'additional_evidence_requested'>('corrected')
  const [note, setNote] = useState('')
  const [correction, setCorrection] = useState('')
  const [consent, setConsent] = useState(false)
  const [anonymized, setAnonymized] = useState(false)
  const [markEligible, setMarkEligible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    Promise.all([getLearningReviewQueue(matter.id), listLearningReviews(matter.id)])
      .then(([loadedQueue, reviews]) => {
        if (!active) return
        setQueue(loadedQueue)
        setExisting(reviews)
        setSelected(loadedQueue.items[0]?.example_id ?? '')
      })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load the review queue') })
    return () => { active = false }
  }, [matter.id])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const item = queue?.items.find((row) => row.example_id === selected)
    if (!item) return
    if (note.trim().length < 5) {
      setError('Write a reviewer note of at least five characters.')
      return
    }
    if (decision !== 'reviewed_verified' && correction.trim().length < 2) {
      setError('Record the correction or requested evidence before saving.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createLearningReview(matter.id, {
        example_id: item.example_id,
        category: item.category,
        decision,
        reviewer_note: note.trim(),
        correction: correction.trim(),
        missing_argument: decision === 'additional_evidence_requested' ? correction.trim() : undefined,
        consent,
        anonymized,
        provenance: item.provenance,
        mark_training_eligible: markEligible,
        owner_approved: false,
      })
      setExisting((rows) => [...rows, created])
      setQueue((current) => current ? {
        ...current,
        items: current.items.map((row) => row.example_id === item.example_id ? { ...row, already_reviewed: true } : row),
      } : current)
      setNote(''); setCorrection(''); setConsent(false); setAnonymized(false); setMarkEligible(false)
      setNotice(
        `Review recorded. Training eligible: ${created.training_eligible ? 'yes' : 'no'}. Training triggered: no. ` +
        'Professional feedback is not authoritative law.',
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the learning review')
    } finally {
      setBusy(false)
    }
  }

  return (
    <article className="rd-card" aria-label="Active-learning review queue">
      <div className="rd-card-head">
        <div><span className="rd-kicker">Governed active learning</span><h2>Review priorities from matter records</h2></div>
        <span className="rd-pill">{queue?.items.length ?? 0} queued</span>
      </div>
      {!queue ? <p className="rd-muted">{error ?? 'Loading review priorities…'}</p> : (
        <>
          <p className="rd-muted">{queue.notice}</p>
          {queue.items.length === 0
            ? <p className="rd-muted">No review candidate is recorded for this matter yet.</p>
            : (
              <ul className="rd-review-list">
                {queue.items.map((row) => (
                  <li key={row.example_id}>
                    <div>
                      <strong>{row.category.replace(/_/g, ' ')}</strong>
                      <span className="rd-tag">priority {row.priority}</span>
                      {row.already_reviewed && <span className="rd-tag">reviewed</span>}
                    </div>
                    <p>{row.reviewer_note || row.example_id}</p>
                    <small>Reasons: {row.reasons.join(', ')} · provenance: {row.provenance}</small>
                  </li>
                ))}
              </ul>
            )}
          {canReview && queue.items.length > 0 && (
            <form className="rd-form" onSubmit={submit}>
              <label>Review candidate
                <select value={selected} onChange={(event) => setSelected(event.target.value)}>
                  {queue.items.map((row) => <option key={row.example_id} value={row.example_id}>{row.category} · {row.example_id}</option>)}
                </select>
              </label>
              <label>Decision
                <select value={decision} onChange={(event) => setDecision(event.target.value as typeof decision)}>
                  <option value="corrected">Correct</option>
                  <option value="rejected">Reject</option>
                  <option value="additional_evidence_requested">Request additional evidence</option>
                  <option value="reviewed_verified">Mark reviewed and verified</option>
                </select>
              </label>
              <label>Reviewer note
                <textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="Explain the professional decision…" maxLength={4000}/>
              </label>
              <label>Correction or missing evidence
                <textarea value={correction} onChange={(event) => setCorrection(event.target.value)} placeholder="Record the correction or the evidence still needed…" maxLength={4000}/>
              </label>
              <label className="rd-check"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)}/> Consent to store this feedback</label>
              <label className="rd-check"><input type="checkbox" checked={anonymized} onChange={(event) => setAnonymized(event.target.checked)}/> Anonymized</label>
              <label className="rd-check"><input type="checkbox" checked={markEligible} onChange={(event) => setMarkEligible(event.target.checked)}/> Mark for future training review (owner approval still required)</label>
              {error && <div className="rd-alert blocked" role="alert"><p>{error}</p></div>}
              {notice && <div className="rd-alert ok" role="status"><p>{notice}</p></div>}
              <button type="submit" disabled={busy}>Record active-learning review</button>
              <small>Feedback never changes authoritative law and never starts training.</small>
            </form>
          )}
          {!canReview && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Review locked</strong><p>Your membership does not carry professional authority. Review priorities are visible, but only an authorised advocate can record decisions.</p></div></div>}
          {existing.length > 0 && (
            <ul className="rd-review-list">
              {existing.map((row) => (
                <li key={row.id}>
                  <div><strong>{row.category.replace(/_/g, ' ')}</strong><span className="rd-tag">{row.decision.replace(/_/g, ' ')}</span></div>
                  <p>{row.reviewer_note}</p>
                  <small>{when(row.created_at)} · training triggered: no · training eligible: {String(row.training_eligible)}</small>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </article>
  )
}
