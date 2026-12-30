import { useEffect, useState, type FormEvent } from 'react'
import { AlertTriangle, CheckCircle2, Gavel, RefreshCw, ShieldAlert } from 'lucide-react'

import {
  calculatePreDeposit,
  createDelayCondonation,
  createRemedyAssessment,
  decideRemedyAssessment,
  listAppealBranches,
  listDelayCondonation,
  listPreDeposit,
  listRemedyAssessments,
  type AppealBranchesView,
  type AppealRegime,
  type DelayCondonationView,
  type MatterView,
  type PreDepositCalculationView,
  type PreDepositRecordView,
  type RemedyAssessmentView,
  type UserView,
} from './api'
import './brief-appeal.css'

const REGIMES: Array<{ value: AppealRegime; label: string }> = [
  { value: 'gst', label: 'GST (CGST/SGST/IGST)' },
  { value: 'income_tax_1961', label: 'Income-tax Act, 1961' },
  { value: 'income_tax_2025', label: 'Income-tax Act, 2025' },
]

const REMEDY_OPTIONS = [
  'rectification',
  'first_appeal',
  'gstat_appeal',
  'further_judicial_remedy',
  'delay_condonation',
  'stay_application',
  'early_hearing',
  'additional_evidence',
  'pre_deposit_refund_followup',
  'other',
]

const TAX_HEADS = ['cgst', 'sgst', 'utgst', 'igst', 'cess', 'tax', 'interest', 'penalty']
const COMPONENTS = ['tax', 'interest', 'penalty', 'fee', 'other']

function lines(value: string): string[] {
  return value
    .split('\n')
    .map((row) => row.trim())
    .filter(Boolean)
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

function readable(value: string): string {
  return value.replace(/_/g, ' ')
}

export function AppealWorkspace({ matter, user }: { matter: MatterView; user: UserView }) {
  const initialRegime: AppealRegime = matter.jurisdiction.toLowerCase().includes('income')
    ? 'income_tax_1961'
    : 'gst'
  const [regime, setRegime] = useState<AppealRegime>(initialRegime)
  const [branches, setBranches] = useState<AppealBranchesView | null>(null)
  const [remedies, setRemedies] = useState<RemedyAssessmentView[]>([])
  const [delays, setDelays] = useState<DelayCondonationView[]>([])
  const [preDeposits, setPreDeposits] = useState<PreDepositRecordView[]>([])
  const [calculation, setCalculation] = useState<PreDepositCalculationView | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [stage, setStage] = useState('')
  const [remedyOption, setRemedyOption] = useState('first_appeal')
  const [reasons, setReasons] = useState('')
  const [unresolved, setUnresolved] = useState('')

  const [decisionFor, setDecisionFor] = useState<string | null>(null)
  const [decisionValue, setDecisionValue] = useState<'supported_by_advocate' | 'not_preferred' | 'deferred'>('deferred')
  const [decisionNote, setDecisionNote] = useState('')

  const [orderDate, setOrderDate] = useState('')
  const [communicationDate, setCommunicationDate] = useState('')
  const [statutoryVersion, setStatutoryVersion] = useState('')
  const [filingDate, setFilingDate] = useState('')
  const [delayReasons, setDelayReasons] = useState('')
  const [delayEvidence, setDelayEvidence] = useState('')
  const [affidavitRecorded, setAffidavitRecorded] = useState(false)

  const [pdStage, setPdStage] = useState('')
  const [pdPeriod, setPdPeriod] = useState('')
  const [pdHead, setPdHead] = useState('cgst')
  const [pdComponent, setPdComponent] = useState('tax')
  const [pdAdmitted, setPdAdmitted] = useState('0')
  const [pdDisputed, setPdDisputed] = useState('0')
  const [pdPrevious, setPdPrevious] = useState('0')

  const isViewer = matter.matter_role === 'viewer'
  const canWrite = !isViewer
  const canAdvocate = Boolean(matter.professional_authority) && !isViewer
  const isIncomeTax = regime !== 'gst'

  async function loadAll() {
    setLoading(true)
    setError(null)
    try {
      const [branchData, remedyData, delayData, depositData] = await Promise.all([
        listAppealBranches(matter.id, regime),
        listRemedyAssessments(matter.id),
        listDelayCondonation(matter.id),
        listPreDeposit(matter.id),
      ])
      setBranches(branchData)
      setRemedies(remedyData)
      setDelays(delayData)
      setPreDeposits(depositData)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load the appeal workspace')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([
      listAppealBranches(matter.id, regime),
      listRemedyAssessments(matter.id),
      listDelayCondonation(matter.id),
      listPreDeposit(matter.id),
    ])
      .then(([branchData, remedyData, delayData, depositData]) => {
        if (!active) return
        setBranches(branchData)
        setRemedies(remedyData)
        setDelays(delayData)
        setPreDeposits(depositData)
      })
      .catch((caught) => {
        if (active) setError(caught instanceof Error ? caught.message : 'Could not load the appeal workspace')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [matter.id, regime])

  async function submitRemedy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createRemedyAssessment(matter.id, {
        regime,
        proceeding_stage: stage.trim(),
        remedy_option: remedyOption,
        reasons: lines(reasons),
        supporting_evidence: [],
        unresolved_requirements: lines(unresolved),
      })
      setRemedies((current) => [...current, created])
      setStage(''); setReasons(''); setUnresolved('')
      setNotice('Remedy assessment recorded. Suitability is not concluded and no remedy is selected automatically.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the remedy assessment')
    } finally {
      setBusy(false)
    }
  }

  async function submitDecision(event: FormEvent<HTMLFormElement>, row: RemedyAssessmentView) {
    event.preventDefault()
    if (decisionNote.trim().length < 3) {
      setError('Record an advocate note of at least three characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await decideRemedyAssessment(matter.id, row.id, {
        decision: decisionValue,
        note: decisionNote.trim(),
        expected_version: row.version,
      })
      setRemedies((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setDecisionFor(null); setDecisionNote('')
      setNotice('Advocate decision recorded on the exact assessment version.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the decision')
    } finally {
      setBusy(false)
    }
  }

  async function submitDelay(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createDelayCondonation(matter.id, {
        order_date: orderDate,
        communication_date: communicationDate,
        statutory_version: statutoryVersion.trim(),
        actual_filing_date: '',
        proposed_filing_date: filingDate,
        reasons: lines(delayReasons),
        supporting_evidence: lines(delayEvidence),
        affidavit_facts_recorded: affidavitRecorded,
      })
      setDelays((current) => [...current, created])
      setOrderDate(''); setCommunicationDate(''); setStatutoryVersion(''); setFilingDate('')
      setDelayReasons(''); setDelayEvidence(''); setAffidavitRecorded(false)
      setNotice('Delay record saved. Limitation is not concluded; missing information stays visible.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the delay condonation details')
    } finally {
      setBusy(false)
    }
  }

  async function submitPreDeposit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(null); setNotice(null)
    try {
      const result = await calculatePreDeposit(matter.id, {
        regime,
        proceeding_stage: pdStage.trim(),
        tax_period: pdPeriod.trim(),
        lines: [
          {
            tax_head: pdHead,
            component: pdComponent,
            admitted_amount: pdAdmitted || '0',
            disputed_amount: pdDisputed || '0',
            previous_deposit_amount: pdPrevious || '0',
          },
        ],
      })
      setCalculation(result)
      setPreDeposits((current) => [...current, ...result.records])
      setPdAdmitted('0'); setPdDisputed('0'); setPdPrevious('0')
      setNotice('Component totals recorded. The pre-deposit calculation remains blocked until the governing authority is verified.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the pre-deposit figures')
    } finally {
      setBusy(false)
    }
  }

  if (loading && !branches) {
    return (
      <section className="workspace ap-workspace">
        <div className="loading-state" role="status">Loading appeal workspace…</div>
      </section>
    )
  }

  return (
    <section className="workspace ap-workspace">
      <div className="rd-head">
        <div>
          <span className="eyebrow"><Gavel size={14} /> Appeal and remedy workspace</span>
          <h1>{matter.reference}<br /><em>Branches, records and blocked calculations.</em></h1>
          <p>
            Possible procedural branches are shown for this matter. Not every branch applies and no
            remedy is selected automatically. Statutory calculations stay blocked until the governing
            authority is verified.
          </p>
          <small>Signed in as {user.display_name} · {matter.matter_role ?? 'member'}</small>
        </div>
        <div className="rd-head-actions">
          <label className="ap-regime">
            Applicable legislation
            <select value={regime} onChange={(event) => setRegime(event.target.value as AppealRegime)}>
              {REGIMES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </label>
          <button type="button" className="rd-secondary" onClick={() => { void loadAll() }} disabled={busy}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      {isIncomeTax && (
        <div className="rd-alert blocked" role="status">
          <AlertTriangle size={17} />
          <div>
            <strong>Legal verification limitation · {REGIMES.find((item) => item.value === regime)?.label}</strong>
            <p>
              The governed corpus does not contain professionally verified Income-tax Act,{' '}
              {regime === 'income_tax_1961' ? '1961' : '2025'} provisions. Provisions from the other
              Act are never substituted. Limitation, stay and recovery conclusions remain unresolved.
            </p>
          </div>
        </div>
      )}
      {!isIncomeTax && (
        <div className="rd-alert" role="status">
          <ShieldAlert size={17} />
          <div>
            <strong>GST statutory authority limitation</strong>
            <p>
              CGST Act, 2017, s. 107(6) pre-deposit rates and conditions, IGST Rules and current
              notifications are not professionally verified in the governed corpus. No pre-deposit
              amount or limitation deadline is computed as law.
            </p>
          </div>
        </div>
      )}

      {error && <div className="error-state" role="alert"><strong>Request failed</strong><p>{error}</p></div>}
      {notice && <div className="rd-notice" role="status"><CheckCircle2 size={15} />{notice}</div>}

      <div className="ap-legend" aria-label="Information classes">
        <span className="ap-chip verified">Verified statutory requirement</span>
        <span className="ap-chip methodology">Practitioner methodology</span>
        <span className="ap-chip potential">Potential remedy</span>
        <span className="ap-chip unresolved">Unresolved question</span>
        <span className="ap-chip approved">Professionally approved decision</span>
      </div>

      <article className="rd-card">
        <div className="rd-card-head">
          <div>
            <span className="rd-kicker">Procedural branches · not a mandatory sequence</span>
            <h2>Available branches for {REGIMES.find((item) => item.value === regime)?.label}</h2>
          </div>
        </div>
        {branches?.notice && <p className="mb-warning">{branches.notice}</p>}
        {branches && Object.entries(branches.branches).map(([branchRegime, list]) => (
          <div key={branchRegime} className="ap-branch-group">
            {Object.keys(branches.branches).length > 1 && <h3>{REGIMES.find((item) => item.value === branchRegime)?.label ?? readable(branchRegime)}</h3>}
            <div className="ap-branch-grid">
              {list.map((branch) => (
                <div key={branch.key} className="ap-branch">
                  <strong>{branch.label}</strong>
                  <small>{readable(branch.stage)} · {branch.key}</small>
                  {canWrite && (
                    <button
                      type="button"
                      className="rd-secondary"
                      onClick={() => { setRemedyOption(REMEDY_OPTIONS.includes(branch.key) ? branch.key : 'other'); setStage(branch.stage) }}
                    >
                      Use in assessment
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
      </article>

      <div className="ap-columns">
        <div className="ap-column">
          <article className="rd-card">
            <div className="rd-card-head">
              <div>
                <span className="rd-kicker">Potential remedies</span>
                <h2>Remedy assessments</h2>
              </div>
              <span className="rd-pill">{remedies.length}</span>
            </div>
            {canWrite && (
              <form className="rd-form ap-form" onSubmit={submitRemedy}>
                <div className="rd-form-row">
                  <label>Proceeding stage<input value={stage} onChange={(event) => setStage(event.target.value)} placeholder="e.g. adjudication" maxLength={80} /></label>
                  <label>Potential remedy
                    <select value={remedyOption} onChange={(event) => setRemedyOption(event.target.value)}>
                      {REMEDY_OPTIONS.map((option) => <option key={option} value={option}>{readable(option)}</option>)}
                    </select>
                  </label>
                </div>
                <label>Reasons (one per line)<textarea value={reasons} onChange={(event) => setReasons(event.target.value)} placeholder="Record the factual basis for considering this remedy." /></label>
                <label>Unresolved requirements (one per line)<textarea value={unresolved} onChange={(event) => setUnresolved(event.target.value)} placeholder="Missing evidence, authority or conditions still to verify." /></label>
                <button type="submit" disabled={busy || isViewer}>Record potential remedy</button>
              </form>
            )}
            {remedies.length === 0 ? <p className="rd-muted">No remedy assessment is recorded yet.</p> : (
              <ul className="ap-list">
                {remedies.map((row) => (
                  <li key={row.id} className="ap-item">
                    <div className="rd-card-head">
                      <div>
                        <strong>{readable(row.remedy_option)}</strong>
                        <small>{row.regime} · {row.proceeding_stage || 'stage not stated'} · version {row.version}</small>
                      </div>
                      <span className={`rd-status ${row.professional_decision === 'pending' ? 'preliminary_skeleton' : 'advocate_approved'}`}>{readable(row.professional_decision)}</span>
                    </div>
                    <p><b>Suitability:</b> {readable(row.suitability)}</p>
                    {row.reasons.length > 0 && <p><b>Reasons:</b> {row.reasons.join('; ')}</p>}
                    {row.unresolved_requirements.length > 0 && <p className="mb-warning"><b>Unresolved:</b> {row.unresolved_requirements.join('; ')}</p>}
                    {row.decision_note && <p className="rd-quote">Advocate: {row.decision_note} · {when(row.decided_at)}</p>}
                    {canAdvocate && (decisionFor === row.id ? (
                      <form className="rd-form" onSubmit={(event) => { void submitDecision(event, row) }}>
                        <div className="rd-form-row">
                          <label>Decision
                            <select value={decisionValue} onChange={(event) => setDecisionValue(event.target.value as typeof decisionValue)}>
                              <option value="supported_by_advocate">Supported by advocate</option>
                              <option value="not_preferred">Not preferred</option>
                              <option value="deferred">Deferred</option>
                            </select>
                          </label>
                        </div>
                        <label>Advocate note<textarea value={decisionNote} onChange={(event) => setDecisionNote(event.target.value)} /></label>
                        <button type="submit" disabled={busy}>Record decision on version {row.version}</button>
                      </form>
                    ) : (
                      <button type="button" className="rd-secondary" onClick={() => { setDecisionFor(row.id); setDecisionNote(''); setDecisionValue('deferred') }}>Advocate decision</button>
                    ))}
                  </li>
                ))}
              </ul>
            )}
          </article>

          <article className="rd-card">
            <div className="rd-card-head">
              <div>
                <span className="rd-kicker">Delay condonation</span>
                <h2>Delay investigation records</h2>
              </div>
              <span className="rd-pill">{delays.length}</span>
            </div>
            {canWrite && (
              <form className="rd-form ap-form" onSubmit={submitDelay}>
                <div className="rd-form-row">
                  <label>Order date<input type="date" value={orderDate} onChange={(event) => setOrderDate(event.target.value)} /></label>
                  <label>Communication / service date<input type="date" value={communicationDate} onChange={(event) => setCommunicationDate(event.target.value)} /></label>
                  <label>Proposed filing date<input type="date" value={filingDate} onChange={(event) => setFilingDate(event.target.value)} /></label>
                </div>
                <label>Statutory version stated<input value={statutoryVersion} onChange={(event) => setStatutoryVersion(event.target.value)} placeholder="Version label recorded by staff" maxLength={200} /></label>
                <label>Reasons for delay (one per line)<textarea value={delayReasons} onChange={(event) => setDelayReasons(event.target.value)} /></label>
                <label>Supporting evidence (one per line)<textarea value={delayEvidence} onChange={(event) => setDelayEvidence(event.target.value)} /></label>
                <label className="ap-check"><input type="checkbox" checked={affidavitRecorded} onChange={(event) => setAffidavitRecorded(event.target.checked)} /> Affidavit facts are recorded and verified</label>
                <button type="submit" disabled={busy}>Record delay details</button>
              </form>
            )}
            {delays.length === 0 ? <p className="rd-muted">No delay record is recorded yet.</p> : (
              <ul className="ap-list">
                {delays.map((row) => (
                  <li key={row.id} className="ap-item">
                    <strong>Delay days: {row.delay_days ?? 'not calculated'}</strong>
                    <small>{readable(row.delay_basis)} · limitation {readable(row.limitation_conclusion)}</small>
                    <p>Order {row.order_date || '—'} · communication {row.communication_date || '—'} · filing {row.actual_filing_date || row.proposed_filing_date || '—'} · statutory version {row.statutory_version || 'not recorded'}</p>
                    {row.reasons.length > 0 && <p><b>Reasons:</b> {row.reasons.join('; ')}</p>}
                    {row.affidavit_required && <p className={row.affidavit_facts_recorded ? '' : 'mb-warning'}><b>Affidavit:</b> required · facts {row.affidavit_facts_recorded ? 'recorded' : 'not recorded'}</p>}
                    {row.missing_information.length > 0 && <p className="mb-warning"><b>Unresolved:</b> {row.missing_information.join(' ')}</p>}
                  </li>
                ))}
              </ul>
            )}
          </article>
        </div>

        <div className="ap-column">
          <article className="rd-card">
            <div className="rd-card-head">
              <div>
                <span className="rd-kicker">Pre-deposit · blocked by design</span>
                <h2>Pre-deposit records</h2>
              </div>
              <span className="rd-pill">{preDeposits.length}</span>
            </div>
            {canWrite && (
              <form className="rd-form ap-form" onSubmit={submitPreDeposit}>
                <div className="rd-form-row">
                  <label>Proceeding stage<input value={pdStage} onChange={(event) => setPdStage(event.target.value)} maxLength={80} /></label>
                  <label>Tax period<input value={pdPeriod} onChange={(event) => setPdPeriod(event.target.value)} maxLength={40} /></label>
                </div>
                <div className="rd-form-row">
                  <label>Tax head<select value={pdHead} onChange={(event) => setPdHead(event.target.value)}>{TAX_HEADS.map((head) => <option key={head} value={head}>{head.toUpperCase()}</option>)}</select></label>
                  <label>Component<select value={pdComponent} onChange={(event) => setPdComponent(event.target.value)}>{COMPONENTS.map((item) => <option key={item} value={item}>{readable(item)}</option>)}</select></label>
                </div>
                <div className="rd-form-row">
                  <label>Admitted amount<input inputMode="decimal" value={pdAdmitted} onChange={(event) => setPdAdmitted(event.target.value)} /></label>
                  <label>Disputed amount<input inputMode="decimal" value={pdDisputed} onChange={(event) => setPdDisputed(event.target.value)} /></label>
                  <label>Previous deposit<input inputMode="decimal" value={pdPrevious} onChange={(event) => setPdPrevious(event.target.value)} /></label>
                </div>
                <button type="submit" disabled={busy}>Record exact component figures</button>
                <small>Figures are exact decimals. Recording an amount does not admit liability.</small>
              </form>
            )}
            {calculation && (
              <div className="rd-alert blocked" role="status">
                <AlertTriangle size={17} />
                <div>
                  <strong>Pre-deposit calculation: {readable(calculation.calculation_status)}</strong>
                  <p>Calculated deposit: {calculation.calculated_deposit ?? 'not calculated (blocked)'}</p>
                  <p>Totals recorded: demand {calculation.totals.demand_total}, admitted {calculation.totals.admitted_amount}, disputed {calculation.totals.disputed_amount}, previous {calculation.totals.previous_deposit_amount}</p>
                  <p><b>Missing authority:</b> {calculation.missing_authority.join('; ')}</p>
                  <p>{calculation.notice}</p>
                </div>
              </div>
            )}
            {preDeposits.length === 0 ? <p className="rd-muted">No pre-deposit component figures are recorded yet.</p> : (
              <ul className="ap-list">
                {preDeposits.map((row) => (
                  <li key={row.id} className="ap-item">
                    <strong>{row.tax_head.toUpperCase()} · {readable(row.component)} · demand {row.demand_total}</strong>
                    <small>{row.regime} · {row.proceeding_stage || 'stage not stated'} · period {row.tax_period || 'not stated'}</small>
                    <p>Admitted {row.admitted_amount} · disputed {row.disputed_amount} · previous {row.previous_deposit_amount}</p>
                    <p className="mb-warning"><b>Calculation {row.calculation_status}:</b> calculated deposit {row.calculated_deposit ?? 'not calculated'}. Missing: {row.missing_authority.join('; ')}</p>
                  </li>
                ))}
              </ul>
            )}
          </article>

          <article className="rd-card">
            <div className="rd-card-head">
              <div>
                <span className="rd-kicker">Matter state</span>
                <h2>Appeal workspace notes</h2>
              </div>
            </div>
            <ul className="ap-notes">
              <li>Post-order follow-up, GSTAT preparation, ITAT matters, early hearing, additional evidence and stay applications are drafted as separate documents from the Drafting workspace.</li>
              <li>No filing, notice dispatch or communication is performed by this workspace.</li>
              <li>Income-tax Act, 1961 and Income-tax Act, 2025 views stay separate; no provision is shared between them.</li>
              {!canAdvocate && <li>Only a member with professional authority can record a remedy decision.</li>}
              {isViewer && <li>Viewer access is read-only in this workspace.</li>}
            </ul>
          </article>
        </div>
      </div>
    </section>
  )
}
