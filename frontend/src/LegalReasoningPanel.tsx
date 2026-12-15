import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  GitFork,
  Scale,
  ShieldCheck,
} from 'lucide-react'

import {
  addDecisionTreatment,
  assessAuthority,
  createArgument,
  createCondition,
  createReconciliationItem,
  getReconciliationSummary,
  linkAuthority,
  linkGroundRemedy,
  listArguments,
  listAuthorityAssessments,
  listAuthorityLinks,
  listConditions,
  listDecisions,
  listGrounds,
  listReconciliation,
  listValidityChecks,
  reviewArgument,
  reviewCondition,
  reviewDecision,
  saveGroundDetail,
  updateCondition,
  updateValidityCheck,
  type AuthorityAssessmentView,
  type DocumentView,
  type GroundView,
  type InvestigationFindingView,
  type JudicialDecisionView,
  type LegalArgumentView,
  type LegalAuthorityLinkView,
  type LegalConditionView,
  type MatterView,
  type ReconciliationItemView,
  type ReconciliationSummary,
  type UserView,
  type ValidityCheckView,
} from './api'

const CONDITION_STATES = ['satisfied', 'not_satisfied', 'disputed', 'unknown', 'not_applicable']
const VALIDITY_STATES = [
  'not_examined',
  'potential_objection',
  'confirmed_defect',
  'verified_requirement',
  'unresolved_interpretation',
  'no_defect_found',
  'advocate_approved',
]
const ASSESSMENT_ROLES = ['supporting', 'adverse', 'distinguishable', 'binding', 'persuasive', 'unresolved']

function label(value: string): string {
  return value.replaceAll('_', ' ')
}

export function LegalReasoningPanel({
  matter,
  user,
  findings,
  documents,
}: {
  matter: MatterView
  user: UserView
  findings: InvestigationFindingView[]
  documents: DocumentView[]
}) {
  const [links, setLinks] = useState<LegalAuthorityLinkView[]>([])
  const [conditions, setConditions] = useState<LegalConditionView[]>([])
  const [argumentsList, setArgumentsList] = useState<LegalArgumentView[]>([])
  const [validity, setValidity] = useState<ValidityCheckView[]>([])
  const [grounds, setGrounds] = useState<GroundView[]>([])
  const [reconItems, setReconItems] = useState<ReconciliationItemView[]>([])
  const [reconSummary, setReconSummary] = useState<ReconciliationSummary | null>(null)
  const [decisions, setDecisions] = useState<JudicialDecisionView[]>([])
  const [assessmentsByLink, setAssessmentsByLink] = useState<Record<string, AuthorityAssessmentView[]>>({})
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // authority form
  const [authSubjectType, setAuthSubjectType] = useState<'finding' | 'condition' | 'argument'>('finding')
  const [authSubjectId, setAuthSubjectId] = useState('')
  const [authCitation, setAuthCitation] = useState('')
  const [authRole, setAuthRole] = useState('supports')

  // condition form
  const [condIssueId, setCondIssueId] = useState('')
  const [condCode, setCondCode] = useState('')
  const [condStatement, setCondStatement] = useState('')
  const [condStatus, setCondStatus] = useState('unknown')
  const [condEvidenceId, setCondEvidenceId] = useState('')
  const [condLinkId, setCondLinkId] = useState('')
  const [condNote, setCondNote] = useState('')

  // argument form
  const [argGroundId, setArgGroundId] = useState('')
  const [argKind, setArgKind] = useState('argument')
  const [argText, setArgText] = useState('')
  const [argBasis, setArgBasis] = useState('')

  // validity edit state keyed by check_code
  const [validityDraft, setValidityDraft] = useState<Record<string, {
    status: string; finding: string; documentId: string; versionId: string; authorityLinkId: string; note: string
  }>>({})

  // ground detail draft keyed by finding_id
  const [groundDraft, setGroundDraft] = useState<Record<string, GroundView>>({})

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canReview =
    (role === 'owner' || role === 'reviewer') &&
    Boolean(user.role === 'admin' || matter.professional_authority)
  const isAdmin = user.role === 'admin'

  async function refresh() {
    const [linkRows, conditionRows, argumentRows, validityRows, groundRows, reconRows, summary, decisionRows] =
      await Promise.all([
        listAuthorityLinks(matter.id),
        listConditions(matter.id),
        listArguments(matter.id),
        listValidityChecks(matter.id),
        listGrounds(matter.id),
        listReconciliation(matter.id),
        getReconciliationSummary(matter.id),
        listDecisions(),
      ])
    setLinks(linkRows)
    setConditions(conditionRows)
    setArgumentsList(argumentRows)
    setValidity(validityRows)
    setGrounds(groundRows)
    setReconItems(reconRows)
    setReconSummary(summary)
    setDecisions(decisionRows)
    setValidityDraft((prev) => {
      const next = { ...prev }
      for (const row of validityRows) {
        if (!next[row.check_code]) {
          next[row.check_code] = {
            status: row.status,
            finding: row.finding,
            documentId: row.document_id ?? '',
            versionId: row.document_version_id ?? '',
            authorityLinkId: row.authority_link_id ?? '',
            note: row.note ?? '',
          }
        }
      }
      return next
    })
    setGroundDraft((prev) => {
      const next = { ...prev }
      for (const row of groundRows) {
        if (!next[row.finding_id]) next[row.finding_id] = row
      }
      return next
    })
  }

  async function load() {
    try {
      await refresh()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Load failed')
    }
  }

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (cancelled) return
      await load()
    })()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matter.id])

  async function run(action: () => Promise<unknown>, message: string) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await action()
      await refresh()
      setNotice(message)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The action was refused')
    } finally {
      setBusy(false)
    }
  }

  async function loadAssessments(linkId: string) {
    setError(null)
    try {
      const rows = await listAuthorityAssessments(matter.id, linkId)
      setAssessmentsByLink((prev) => ({ ...prev, [linkId]: rows }))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Load failed')
    }
  }

  const issueFindings = findings.filter((f) => f.kind === 'legal_issue')
  const groundFindings = findings.filter((f) => f.kind === 'potential_ground')
  const remedyFindings = findings.filter((f) => f.kind === 'remedy')
  const subjectOptions =
    authSubjectType === 'finding'
      ? findings.map((f) => ({ id: f.id, label: `${label(f.kind)}: ${f.text.slice(0, 60)}` }))
      : authSubjectType === 'condition'
        ? conditions.map((c) => ({ id: c.id, label: `${c.code}: ${c.statement.slice(0, 60)}` }))
        : argumentsList.map((a) => ({ id: a.id, label: `${label(a.kind)}: ${a.text.slice(0, 60)}` }))

  return (
    <>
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

      <section className="panel">
        <h2>
          <BookOpen size={16} /> Governed legal authority
        </h2>
        <p className="hint">
          Every link binds one exact source version and passage. A citation with no governed passage is
          refused. Adverse and distinguishing links stay visible and withdraw affected approvals.
        </p>
        <ul className="finding-list">
          {links.length === 0 && <li className="hint">No authority is linked yet.</li>}
          {links.map((link) => (
            <li key={link.id}>
              <div className="statement-head">
                <span className={link.link_role === 'contradicts' ? 'authority allegation' : 'authority verified'}>
                  {label(link.link_role)}
                </span>
                <strong>{link.citation}</strong>
                <small>
                  {link.authority_type} · {link.version_label}
                  {link.anchor ? ` · ${link.anchor}` : ''}
                  {link.page_number ? ` · p.${link.page_number}` : ''} · snapshot {label(link.applicability_state)} ·
                  now {label(link.current_applicability)} · {label(link.verification_state)}
                </small>
              </div>
              <p className="statement-text">
                {link.source_title} — {link.subject_type} {link.subject_id.slice(0, 8)}
              </p>
              {link.passage_text && <p className="hint">{link.passage_text.slice(0, 500)}</p>}
              {link.note && <p className="hint">{link.note}</p>}
              <ul className="evidence-list">
                {(assessmentsByLink[link.id] ?? []).map((row) => (
                  <span key={row.id} className="evidence-tag">
                    {label(row.role)} · {label(row.binding_state)}
                    {row.differing_facts ? ` · differs: ${row.differing_facts.slice(0, 120)}` : ''}
                    {row.confirmed_by_id ? ' · confirmed' : ''}
                  </span>
                ))}
              </ul>
              <div className="row-actions">
                <button className="secondary" onClick={() => loadAssessments(link.id)}>
                  Load assessments
                </button>
              </div>
              {canWrite && (
                <form
                  className="inline-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const form = event.currentTarget
                    const data = new FormData(form)
                    run(
                      () =>
                        assessAuthority(matter.id, link.id, {
                          role: String(data.get('role')),
                          binding_state: String(data.get('binding_state')),
                          similar_facts: String(data.get('similar_facts') ?? '') || null,
                          differing_facts: String(data.get('differing_facts') ?? '') || null,
                          statutory_version: String(data.get('statutory_version') ?? '') || null,
                          treatment_known: data.get('treatment_known') === 'on',
                          note: String(data.get('note') ?? '') || null,
                          confirm: data.get('confirm') === 'on',
                        }),
                      'Authority assessment recorded. Confirming needs professional authority.',
                    )
                  }}
                >
                  <label>
                    Role
                    <select name="role" defaultValue="supporting">
                      {ASSESSMENT_ROLES.map((r) => (
                        <option key={r} value={r}>{label(r)}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Binding
                    <select name="binding_state" defaultValue="unknown">
                      <option value="binding">Binding</option>
                      <option value="persuasive">Persuasive</option>
                      <option value="unknown">Unknown</option>
                    </select>
                  </label>
                  <label>
                    Similar facts
                    <textarea name="similar_facts" rows={2} maxLength={8000} />
                  </label>
                  <label>
                    Differing material facts
                    <textarea name="differing_facts" rows={2} maxLength={8000} />
                  </label>
                  <label>
                    Statutory version read
                    <input name="statutory_version" maxLength={120} />
                  </label>
                  <label>
                    Note
                    <textarea name="note" rows={2} maxLength={8000} />
                  </label>
                  <label>
                    <input type="checkbox" name="treatment_known" /> Later treatment known
                  </label>
                  {canReview && (
                    <label>
                      <input type="checkbox" name="confirm" /> Confirm (professional)
                    </label>
                  )}
                  <button disabled={busy}>Record assessment</button>
                </form>
              )}
            </li>
          ))}
        </ul>
        {canWrite && (
          <form
            className="stack-form"
            onSubmit={(event) => {
              event.preventDefault()
              if (!authSubjectId) return
              run(
                () =>
                  linkAuthority(matter.id, {
                    subject_type: authSubjectType,
                    subject_id: authSubjectId,
                    citation: authCitation.trim() || null,
                    link_role: authRole,
                  }),
                'Authority linked to the exact governed passage.',
              )
            }}
          >
            <div className="form-row">
              <label>
                Subject
                <select
                  value={authSubjectType}
                  onChange={(event) => {
                    setAuthSubjectType(event.target.value as 'finding' | 'condition' | 'argument')
                    setAuthSubjectId('')
                  }}
                >
                  <option value="finding">Finding</option>
                  <option value="condition">Condition</option>
                  <option value="argument">Argument</option>
                </select>
              </label>
              <label>
                Subject record
                <select value={authSubjectId} onChange={(event) => setAuthSubjectId(event.target.value)} required>
                  <option value="">Choose a record</option>
                  {subjectOptions.map((option) => (
                    <option key={option.id} value={option.id}>{option.label}</option>
                  ))}
                </select>
              </label>
              <label>
                Relation
                <select value={authRole} onChange={(event) => setAuthRole(event.target.value)}>
                  <option value="supports">Supports</option>
                  <option value="contradicts">Contradicts</option>
                  <option value="distinguishes">Distinguishes</option>
                  <option value="neutral">Neutral</option>
                </select>
              </label>
            </div>
            <label>
              Citation as governed (for example CGST Act, 2017, s. 16)
              <input value={authCitation} onChange={(event) => setAuthCitation(event.target.value)} required maxLength={500} />
            </label>
            <button disabled={busy || !authSubjectId || !authCitation.trim()}>
              Link governed authority
            </button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <Scale size={16} /> Statutory conditions
        </h2>
        <p className="hint">
          A decided condition needs linked evidence or a governed authority. No state is decided by the system.
        </p>
        <ul className="finding-list">
          {conditions.length === 0 && <li className="hint">No condition is recorded yet.</li>}
          {conditions.map((condition) => (
            <li key={condition.id}>
              <div className="statement-head">
                <span className="authority staff">{label(condition.status)}</span>
                <strong>{condition.code}</strong>
                <small>v{condition.version}{condition.reviewed_by_id ? ' · professionally reviewed' : ''}</small>
              </div>
              <p className="statement-text">{condition.statement}</p>
              {condition.note && <p className="hint">{condition.note}</p>}
              {condition.review_note && <p className="hint">Review: {condition.review_note}</p>}
              {canWrite && (
                <form
                  className="inline-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const data = new FormData(event.currentTarget)
                    run(
                      () =>
                        updateCondition(matter.id, condition.id, {
                          status: String(data.get('status')),
                          note: String(data.get('note') ?? ''),
                          expected_version: condition.version,
                        }),
                      'Condition updated with version check.',
                    )
                  }}
                >
                  <label>
                    State
                    <select name="status" defaultValue={condition.status}>
                      {CONDITION_STATES.map((s) => (
                        <option key={s} value={s}>{label(s)}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Note
                    <textarea name="note" rows={2} defaultValue={condition.note ?? ''} maxLength={4000} />
                  </label>
                  <button disabled={busy}>Update condition</button>
                </form>
              )}
              {canReview && (
                <form
                  className="inline-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const data = new FormData(event.currentTarget)
                    run(
                      () => reviewCondition(matter.id, condition.id, { note: String(data.get('note')) }),
                      'Condition professionally reviewed.',
                    )
                  }}
                >
                  <label>
                    Review note (required)
                    <textarea name="note" rows={2} required minLength={10} maxLength={4000} />
                  </label>
                  <button disabled={busy}>
                    <ShieldCheck size={14} /> Review condition
                  </button>
                </form>
              )}
            </li>
          ))}
        </ul>
        {canWrite && (
          <form
            className="stack-form"
            onSubmit={(event) => {
              event.preventDefault()
              run(
                () =>
                  createCondition(matter.id, {
                    issue_finding_id: condIssueId,
                    code: condCode.trim(),
                    statement: condStatement.trim(),
                    status: condStatus,
                    evidence_finding_id: condEvidenceId || null,
                    authority_link_id: condLinkId || null,
                    note: condNote.trim() || null,
                  }),
                'Condition recorded.',
              )
            }}
          >
            <div className="form-row">
              <label>
                Legal issue
                <select value={condIssueId} onChange={(event) => setCondIssueId(event.target.value)} required>
                  <option value="">Choose a legal issue</option>
                  {issueFindings.map((row) => (
                    <option key={row.id} value={row.id}>{row.text.slice(0, 70)}</option>
                  ))}
                </select>
              </label>
              <label>
                Code
                <input value={condCode} onChange={(event) => setCondCode(event.target.value)} required maxLength={80} placeholder="s16_possession" />
              </label>
              <label>
                State
                <select value={condStatus} onChange={(event) => setCondStatus(event.target.value)}>
                  {CONDITION_STATES.map((s) => (
                    <option key={s} value={s}>{label(s)}</option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              Condition statement
              <textarea value={condStatement} onChange={(event) => setCondStatement(event.target.value)} required minLength={10} rows={3} maxLength={8000} />
            </label>
            <div className="form-row">
              <label>
                Evidence finding
                <select value={condEvidenceId} onChange={(event) => setCondEvidenceId(event.target.value)}>
                  <option value="">None</option>
                  {findings.map((row) => (
                    <option key={row.id} value={row.id}>{label(row.kind)}: {row.text.slice(0, 50)}</option>
                  ))}
                </select>
              </label>
              <label>
                Authority link
                <select value={condLinkId} onChange={(event) => setCondLinkId(event.target.value)}>
                  <option value="">None</option>
                  {links.map((row) => (
                    <option key={row.id} value={row.id}>{row.citation}</option>
                  ))}
                </select>
              </label>
              <label>
                Note
                <input value={condNote} onChange={(event) => setCondNote(event.target.value)} maxLength={4000} />
              </label>
            </div>
            <button disabled={busy || !condIssueId || !condCode.trim() || condStatement.trim().length < 10}>
              Record condition
            </button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <GitFork size={16} /> Arguments and counterarguments
        </h2>
        <p className="hint">
          Arguments start as potential. Advocate approval needs professional authority and at least one
          governed supporting authority. A counterargument is answered, never approved as the office case.
        </p>
        <ul className="finding-list">
          {argumentsList.length === 0 && <li className="hint">No argument is recorded yet.</li>}
          {argumentsList.map((argument) => (
            <li key={argument.id}>
              <div className="statement-head">
                <span className={argument.kind === 'counterargument' ? 'authority allegation' : 'authority staff'}>
                  {label(argument.kind)} · {label(argument.status)}
                </span>
                <small>{argument.authority_count} authority link(s)</small>
              </div>
              <p className="statement-text">{argument.text}</p>
              {argument.basis && <p className="hint">Basis: {argument.basis}</p>}
              {argument.review_note && <p className="hint">Review: {argument.review_note}</p>}
              {canReview && (
                <form
                  className="inline-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const data = new FormData(event.currentTarget)
                    run(
                      () =>
                        reviewArgument(matter.id, argument.id, {
                          status: String(data.get('status')),
                          note: String(data.get('note')),
                          adverse_authority_status: String(data.get('adverse_authority_status')),
                          adverse_authority_note: String(data.get('adverse_authority_note')),
                          jurisdiction_note: String(data.get('jurisdiction_note') || '') || null,
                        }),
                      'Argument reviewed.',
                    )
                  }}
                >
                  <label>
                    Decision
                    <select name="status" defaultValue="verified">
                      <option value="verified">Verified</option>
                      {argument.kind !== 'counterargument' && <option value="advocate_approved">Advocate approved</option>}
                    </select>
                  </label>
                  <label>
                    Reason (required)
                    <textarea name="note" rows={2} required minLength={10} maxLength={4000} />
                  </label>
                  <label>
                    Adverse authority result
                    <select name="adverse_authority_status" defaultValue="unresolved">
                      <option value="none_found_documented">No adverse authority found in a documented search</option>
                      <option value="adverse_assessed">Adverse authority assessed in writing</option>
                      <option value="coverage_insufficient">Research coverage insufficient</option>
                      <option value="unresolved">Applicability unresolved</option>
                    </select>
                  </label>
                  <label>
                    Adverse authority note (required)
                    <textarea name="adverse_authority_note" rows={2} required minLength={10} maxLength={4000} />
                  </label>
                  <label>
                    Jurisdiction note (only when the source jurisdiction differs)
                    <textarea name="jurisdiction_note" rows={1} maxLength={4000} />
                  </label>
                  <button disabled={busy}>Record decision</button>
                </form>
              )}
            </li>
          ))}
        </ul>
        {canWrite && (
          <form
            className="stack-form"
            onSubmit={(event) => {
              event.preventDefault()
              run(
                () =>
                  createArgument(matter.id, {
                    ground_finding_id: argGroundId,
                    kind: argKind,
                    text: argText.trim(),
                    basis: argBasis.trim() || null,
                  }),
                'Argument recorded as potential.',
              )
            }}
          >
            <div className="form-row">
              <label>
                Ground or remedy
                <select value={argGroundId} onChange={(event) => setArgGroundId(event.target.value)} required>
                  <option value="">Choose a ground or remedy</option>
                  {[...groundFindings, ...remedyFindings].map((row) => (
                    <option key={row.id} value={row.id}>{label(row.kind)}: {row.text.slice(0, 60)}</option>
                  ))}
                </select>
              </label>
              <label>
                Kind
                <select value={argKind} onChange={(event) => setArgKind(event.target.value)}>
                  <option value="argument">Argument</option>
                  <option value="counterargument">Counterargument</option>
                </select>
              </label>
            </div>
            <label>
              Argument
              <textarea value={argText} onChange={(event) => setArgText(event.target.value)} required minLength={10} rows={3} maxLength={20000} />
            </label>
            <label>
              Basis
              <textarea value={argBasis} onChange={(event) => setArgBasis(event.target.value)} rows={2} maxLength={8000} />
            </label>
            <button disabled={busy || !argGroundId || argText.trim().length < 10}>Record argument</button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <AlertTriangle size={16} /> Legal-validity checks
        </h2>
        <p className="hint">
          Eleven professional-experience checks. The system never declares a proceeding invalid; a defect
          needs the exact document version or a governed authority it rests on.
        </p>
        <ul className="finding-list">
          {validity.map((check) => {
            const draft = validityDraft[check.check_code] ?? {
              status: check.status, finding: check.finding, documentId: check.document_id ?? '',
              versionId: check.document_version_id ?? '', authorityLinkId: check.authority_link_id ?? '', note: check.note ?? '',
            }
            const selectedDoc = documents.find((d) => d.id === draft.documentId)
            return (
              <li key={check.check_code}>
                <div className="statement-head">
                  <span className={check.status === 'confirmed_defect' ? 'authority allegation' : 'authority staff'}>
                    {label(check.status)}
                  </span>
                  <strong>{check.title}</strong>
                  <small>{check.category} · v{check.version}</small>
                </div>
                <p className="statement-text">{check.question}</p>
                {check.required_evidence.length > 0 && (
                  <p className="hint">Required: {check.required_evidence.join('; ')}</p>
                )}
                {check.finding && <p className="hint">Finding: {check.finding}</p>}
                {canWrite && (
                  <form
                    className="inline-form"
                    onSubmit={(event) => {
                      event.preventDefault()
                      run(
                        () =>
                          updateValidityCheck(matter.id, check.check_code, {
                            status: draft.status,
                            finding: draft.finding,
                            document_id: draft.documentId || null,
                            document_version_id: draft.versionId || null,
                            authority_link_id: draft.authorityLinkId || null,
                            note: draft.note || null,
                            expected_version: check.version > 0 ? check.version : null,
                          }),
                        'Validity check recorded.',
                      )
                    }}
                  >
                    <label>
                      Result
                      <select
                        value={draft.status}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({ ...prev, [check.check_code]: { ...draft, status: event.target.value } }))
                        }
                      >
                        {VALIDITY_STATES.map((s) => (
                          <option key={s} value={s}>{label(s)}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Finding
                      <textarea
                        rows={2} maxLength={20000} value={draft.finding}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({ ...prev, [check.check_code]: { ...draft, finding: event.target.value } }))
                        }
                      />
                    </label>
                    <label>
                      Document
                      <select
                        value={draft.documentId}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({
                            ...prev,
                            [check.check_code]: { ...draft, documentId: event.target.value, versionId: '' },
                          }))
                        }
                      >
                        <option value="">None</option>
                        {documents.map((d) => (
                          <option key={d.id} value={d.id}>{d.title}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Exact version
                      <select
                        value={draft.versionId}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({ ...prev, [check.check_code]: { ...draft, versionId: event.target.value } }))
                        }
                      >
                        <option value="">None</option>
                        {selectedDoc?.versions.map((v) => (
                          <option key={v.id} value={v.id}>v{v.version_number} · {v.original_filename}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Authority link
                      <select
                        value={draft.authorityLinkId}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({ ...prev, [check.check_code]: { ...draft, authorityLinkId: event.target.value } }))
                        }
                      >
                        <option value="">None</option>
                        {links.map((link) => (
                          <option key={link.id} value={link.id}>{link.citation}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Note
                      <textarea
                        rows={2} maxLength={4000} value={draft.note}
                        onChange={(event) =>
                          setValidityDraft((prev) => ({ ...prev, [check.check_code]: { ...draft, note: event.target.value } }))
                        }
                      />
                    </label>
                    <button disabled={busy}>Record check</button>
                  </form>
                )}
              </li>
            )
          })}
        </ul>
      </section>

      <section className="panel">
        <h2>
          <Scale size={16} /> Grounds and remedies
        </h2>
        <p className="hint">
          Ground detail is separate from the finding. Supporting and adverse counts stay together; nothing
          favourable is shown by suppressing adverse authority.
        </p>
        <ul className="finding-list">
          {grounds.length === 0 && <li className="hint">No potential ground is recorded yet.</li>}
          {grounds.map((ground) => {
            const draft = groundDraft[ground.finding_id] ?? ground
            return (
              <li key={ground.finding_id}>
                <div className="statement-head">
                  <span className="authority staff">{label(ground.review_state)}</span>
                  <small>
                    supporting {ground.authorities_supporting} · adverse {ground.authorities_adverse} · open conditions{' '}
                    {ground.conditions_open}
                  </small>
                </div>
                <p className="statement-text">{ground.text}</p>
                {ground.defect && <p className="hint">Defect: {ground.defect}</p>}
                {ground.remedies.length > 0 && (
                  <p className="hint">Remedies: {ground.remedies.length} linked</p>
                )}
                {canWrite && (
                  <>
                    <form
                      className="inline-form"
                      onSubmit={(event) => {
                        event.preventDefault()
                        run(() => saveGroundDetail(matter.id, ground.finding_id, draft), 'Ground detail saved.')
                      }}
                    >
                      {(
                        [
                          ['material_facts', 'Material facts'],
                          ['defect', 'Defect'],
                          ['distinguishing_factors', 'Distinguishing factors'],
                          ['missing_information', 'Missing information'],
                          ['proposed_argument', 'Proposed argument'],
                        ] as const
                      ).map(([field, text]) => (
                        <label key={field}>
                          {text}
                          <textarea
                            rows={2} maxLength={20000} value={draft[field]}
                            onChange={(event) =>
                              setGroundDraft((prev) => ({
                                ...prev,
                                [ground.finding_id]: { ...draft, [field]: event.target.value },
                              }))
                            }
                          />
                        </label>
                      ))}
                      <button disabled={busy}>Save ground detail</button>
                    </form>
                    <form
                      className="inline-form"
                      onSubmit={(event) => {
                        event.preventDefault()
                        const data = new FormData(event.currentTarget)
                        run(
                          () =>
                            linkGroundRemedy(matter.id, ground.finding_id, {
                              remedy_finding_id: String(data.get('remedy_finding_id')),
                              note: String(data.get('note') ?? '') || null,
                            }),
                          'Ground linked to remedy.',
                        )
                      }}
                    >
                      <label>
                        Remedy
                        <select name="remedy_finding_id" required>
                          <option value="">Choose a remedy</option>
                          {remedyFindings.map((row) => (
                            <option key={row.id} value={row.id}>{row.text.slice(0, 70)}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Note
                        <input name="note" maxLength={4000} />
                      </label>
                      <button disabled={busy}>Link remedy</button>
                    </form>
                  </>
                )}
              </li>
            )
          })}
        </ul>
      </section>

      <section className="panel">
        <h2>
          <BookOpen size={16} /> Financial reconciliation
        </h2>
        <p className="hint">
          Exact decimal figures entered by staff. A disputed amount is never an admitted liability; admitted
          is always recorded separately and stays unset here.
        </p>
        {reconSummary && (
          <>
            <ul className="evidence-list">
              {reconSummary.periods.map((period) => (
                <span key={period.tax_period} className="evidence-tag">
                  {period.tax_period || 'unspecified'}: demand ₹{period.demand_total} · disputed ₹{period.disputed_total} ·
                  admitted ₹{period.admitted_total}
                </span>
              ))}
            </ul>
            <p className="hint">{reconSummary.notice}</p>
          </>
        )}
        <ul className="finding-list">
          {reconItems.length === 0 && <li className="hint">No reconciliation item is recorded yet.</li>}
          {reconItems.map((item) => (
            <li key={item.id}>
              <div className="statement-head">
                <span className="authority staff">{item.regime === 'gst' ? 'GST' : 'Income tax'}</span>
                <strong>{item.tax_period || 'No period'}</strong>
                <small>
                  demand {item.demand_amount ?? '—'} · disputed {item.disputed_amount ?? '—'} · admitted{' '}
                  {item.admitted_amount ?? 'not admitted'}
                </small>
              </div>
              <p className="hint">
                {[item.financial_year, item.tax_head, item.transaction_reference, item.invoice_reference]
                  .filter(Boolean)
                  .join(' · ')}
              </p>
              {item.discrepancy && <p className="statement-text">{item.discrepancy}</p>}
            </li>
          ))}
        </ul>
        {canWrite && (
          <form
            className="stack-form"
            onSubmit={(event) => {
              event.preventDefault()
              const form = event.currentTarget
              const data = new FormData(form)
              const amount = (name: string) => {
                const value = String(data.get(name) ?? '').trim()
                return value || null
              }
              run(
                () =>
                  createReconciliationItem(matter.id, {
                    regime: String(data.get('regime')) === 'income_tax' ? 'income_tax' : 'gst',
                    financial_year: String(data.get('financial_year') ?? ''),
                    tax_period: String(data.get('tax_period') ?? ''),
                    tax_head: String(data.get('tax_head') ?? ''),
                    transaction_reference: String(data.get('transaction_reference') ?? ''),
                    invoice_reference: String(data.get('invoice_reference') ?? ''),
                    return_entry_reference: String(data.get('return_entry_reference') ?? ''),
                    bank_entry_reference: String(data.get('bank_entry_reference') ?? ''),
                    demand_amount: amount('demand_amount'),
                    disputed_amount: amount('disputed_amount'),
                    discrepancy: String(data.get('discrepancy') ?? ''),
                  }),
                'Reconciliation item recorded. Nothing is admitted.',
              )
              form.reset()
            }}
          >
            <div className="form-row">
              <label>
                Regime
                <select name="regime" defaultValue="gst">
                  <option value="gst">GST</option>
                  <option value="income_tax">Income tax</option>
                </select>
              </label>
              <label>
                Financial year
                <input name="financial_year" maxLength={20} placeholder="2022-23" />
              </label>
              <label>
                Tax period
                <input name="tax_period" maxLength={40} placeholder="Apr 2022" />
              </label>
              <label>
                Tax head
                <input name="tax_head" maxLength={20} placeholder="IGST" />
              </label>
            </div>
            <div className="form-row">
              <label>
                Transaction reference
                <input name="transaction_reference" maxLength={120} />
              </label>
              <label>
                Invoice reference
                <input name="invoice_reference" maxLength={120} />
              </label>
              <label>
                Return entry
                <input name="return_entry_reference" maxLength={120} />
              </label>
              <label>
                Bank entry
                <input name="bank_entry_reference" maxLength={120} />
              </label>
            </div>
            <div className="form-row">
              <label>
                Demand amount
                <input name="demand_amount" type="number" min={0} step="0.01" />
              </label>
              <label>
                Disputed amount
                <input name="disputed_amount" type="number" min={0} step="0.01" />
              </label>
            </div>
            <label>
              Discrepancy
              <textarea name="discrepancy" rows={3} maxLength={8000} />
            </label>
            <button disabled={busy}>Record reconciliation item</button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <BookOpen size={16} /> Judicial precedents
        </h2>
        <p className="hint">
          Decisions are tied to a governed judgment source and exact version. Nothing is verified until an
          administrator reviews it, and a synthetic scenario can never be approved.
        </p>
        <ul className="finding-list">
          {decisions.length === 0 && <li className="hint">No decision is recorded yet.</li>}
          {filteredDecisions(decisions, matter).map((decision) => (
            <li key={decision.id}>
              <div className="statement-head">
                <span className={decision.synthetic ? 'authority allegation' : 'authority staff'}>
                  {decision.synthetic ? 'Synthetic scenario' : label(decision.professional_review_state)}
                </span>
                <strong>{decision.case_name}</strong>
                <small>
                  {decision.court} · {decision.version_label} · {label(decision.verification_state)}
                </small>
              </div>
              {decision.citation && <p className="hint">{decision.citation}</p>}
              {decision.ratio_decidendi && <p className="statement-text">{decision.ratio_decidendi}</p>}
              <ul className="evidence-list">
                {decision.treatments.map((treatment) => (
                  <span key={treatment.id} className="evidence-tag">
                    {label(treatment.treatment)}: {treatment.note.slice(0, 120)}
                  </span>
                ))}
              </ul>
              <form
                className="inline-form"
                onSubmit={(event) => {
                  event.preventDefault()
                  const data = new FormData(event.currentTarget)
                  run(
                    () =>
                      addDecisionTreatment(decision.id, {
                        treatment: String(data.get('treatment')),
                        note: String(data.get('note')),
                      }),
                    'Treatment recorded.',
                  )
                }}
              >
                <label>
                  Treatment
                  <select name="treatment" defaultValue="unknown">
                    {['unknown', 'followed', 'distinguished', 'overruled', 'stayed', 'affirmed', 'reversed', 'referred'].map(
                      (t) => (
                        <option key={t} value={t}>{label(t)}</option>
                      ),
                    )}
                  </select>
                </label>
                <label>
                  Note (required)
                  <textarea name="note" rows={2} required minLength={10} maxLength={8000} />
                </label>
                <button disabled={busy}>Record treatment</button>
              </form>
              {isAdmin && !decision.synthetic && (
                <form
                  className="inline-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const data = new FormData(event.currentTarget)
                    run(
                      () =>
                        reviewDecision(decision.id, {
                          decision: String(data.get('decision')),
                          note: String(data.get('note')),
                        }),
                      'Precedent reviewed.',
                    )
                  }}
                >
                  <label>
                    Review
                    <select name="decision" defaultValue="approved">
                      <option value="approved">Approve</option>
                      <option value="rejected">Reject</option>
                    </select>
                  </label>
                  <label>
                    Reason (required)
                    <textarea name="note" rows={2} required minLength={10} maxLength={4000} />
                  </label>
                  <button disabled={busy}>Record review</button>
                </form>
              )}
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}

function filteredDecisions(decisions: JudicialDecisionView[], matter: MatterView): JudicialDecisionView[] {
  void matter
  return decisions
}
