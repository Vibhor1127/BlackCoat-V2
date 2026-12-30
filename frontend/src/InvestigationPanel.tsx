import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileWarning,
  GitBranch,
  Layers,
  Link2,
  Plus,
  ScrollText,
  ShieldCheck,
  XCircle,
} from 'lucide-react'

import {
  addBundleItem,
  addFinding,
  createBundle,
  linkFindingEvidence,
  listAllegations,
  listBundles,
  listDocuments,
  investigationStatements,
  listFindings,
  preliminaryReport,
  recordAllegation,
  reviewFinding,
  type AllegationView,
  type DocumentView,
  type EvidenceBundleView,
  type InvestigationFindingView,
  type MatterView,
  type StatementRefView,
  type PreliminaryReport,
  type UserView,
} from './api'
import { LegalReasoningPanel } from './LegalReasoningPanel'
import './interview.css'

const KIND_LABEL: Record<string, string> = {
  client_explanation: 'Client explanation',
  documentary_evidence: 'Documentary evidence',
  candidate_fact: 'Candidate fact',
  reviewed_fact: 'Reviewed fact',
  legal_issue: 'Legal issue',
  potential_ground: 'Potential ground',
  remedy: 'Available remedy',
}

const KIND_ORDER = Object.keys(KIND_LABEL)

const AUTHORITY_LABEL: Record<string, string> = {
  client_reported_fact: 'Client-reported · not proof',
  documentary_evidence: 'Document exists · not proof of a legal point',
  candidate_fact: 'Candidate fact · unverified',
  verified_fact: 'Reviewed fact',
  unresolved_question: 'Unresolved question',
  staff_preliminary_conclusion: 'Staff preliminary conclusion',
}

const DECISIONS = [
  ['accept', 'Accept'],
  ['reject', 'Reject'],
  ['correct', 'Correct'],
  ['request_evidence', 'Request evidence'],
  ['request_clarification', 'Request clarification'],
  ['request_research', 'Request legal research'],
  ['return_to_staff', 'Return to staff'],
] as const

const BUNDLE_TYPES = [
  'communication',
  'quotation',
  'purchase_order',
  'supplier_invoice',
  'bank_payment',
  'e_way_bill',
  'goods_receipt',
  'gstr_2a',
  'gstr_2b',
  'gstr_3b',
  'supplier_amendment',
  'follow_up',
  'ledger',
  'loan_confirmation',
  'account_transfer',
  'refund',
  'investment_record',
  'other_financial_record',
]

function when(value: string): string {
  return new Date(value).toLocaleDateString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  })
}

function authorityClass(authority: string): string {
  if (authority === 'client_reported_fact') return 'authority client'
  if (authority === 'staff_preliminary_conclusion') return 'authority preliminary'
  if (authority === 'unresolved_question') return 'authority open'
  if (authority === 'verified_fact') return 'authority verified'
  return 'authority staff'
}

export function InvestigationPanel({ matter, user }: { matter: MatterView; user: UserView }) {
  const [allegations, setAllegations] = useState<AllegationView[]>([])
  const [findings, setFindings] = useState<InvestigationFindingView[]>([])
  const [bundles, setBundles] = useState<EvidenceBundleView[]>([])
  const [statements, setStatements] = useState<StatementRefView[]>([])
  const [statementId, setStatementId] = useState('')
  const [documents, setDocuments] = useState<DocumentView[]>([])
  const [report, setReport] = useState<PreliminaryReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [findingKind, setFindingKind] = useState('candidate_fact')
  const [allegationId, setAllegationId] = useState('')
  const [parentId, setParentId] = useState('')
  const [findingText, setFindingText] = useState('')
  const [reviewFor, setReviewFor] = useState<string | null>(null)
  const [decision, setDecision] = useState<string>('accept')
  const [note, setNote] = useState('')
  const [correctedText, setCorrectedText] = useState('')
  const [evidenceFor, setEvidenceFor] = useState<string | null>(null)
  const [documentId, setDocumentId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [relevance, setRelevance] = useState<'supports' | 'contradicts' | 'missing'>('supports')
  const [bundleFor, setBundleFor] = useState<string | null>(null)
  const [itemType, setItemType] = useState('supplier_invoice')
  const [occurredOn, setOccurredOn] = useState('')

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canReview =
    (role === 'owner' || role === 'reviewer') &&
    Boolean(user.role === 'admin' || matter.professional_authority)

  const selectedDocument = documents.find((row) => row.id === documentId)

  useEffect(() => {
    Promise.all([
      listAllegations(matter.id),
      listFindings(matter.id),
      listBundles(matter.id),
      listDocuments(matter.id),
      investigationStatements(matter.id),
    ])
      .then(([allegationRows, findingRows, bundleRows, docs, statementRows]) => {
        setAllegations(allegationRows)
        setFindings(findingRows)
        setBundles(bundleRows)
        setDocuments(docs)
        setStatements(statementRows)
        if (allegationRows.length > 0) setAllegationId(allegationRows[0].id)
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : 'Load failed'))
  }, [matter.id])

  async function refresh() {
    const [allegationRows, findingRows, bundleRows] = await Promise.all([
      listAllegations(matter.id),
      listFindings(matter.id),
      listBundles(matter.id),
    ])
    setAllegations(allegationRows)
    setFindings(findingRows)
    setBundles(bundleRows)
  }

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

  async function addAllegation(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const amount = String(data.get('amount') ?? '').trim()
    await run(async () => {
      const created = await recordAllegation(matter.id, {
        reference: String(data.get('reference')),
        text: String(data.get('text')),
        provision: String(data.get('provision') ?? ''),
        amount: amount ? Number(amount) : null,
        tax_period: String(data.get('tax_period') ?? '') || null,
      })
      setAllegationId(created.id)
      form.reset()
    }, 'Allegation recorded as a departmental allegation. It is not an established fact.')
  }

  async function addNode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await run(async () => {
      if (findingKind === 'documentary_evidence') {
        if (!documentId || !versionId) throw new Error('Choose the exact document version')
        await addFinding(matter.id, {
          kind: 'documentary_evidence',
          allegation_id: allegationId,
          parent_id: parentId || null,
          document_id: documentId,
          document_version_id: versionId,
        })
      } else if (findingKind === 'client_explanation') {
        if (!statementId) throw new Error('Choose the recorded client statement to cite')
        await addFinding(matter.id, {
          kind: 'client_explanation',
          allegation_id: allegationId,
          statement_id: statementId,
        })
      } else {
        await addFinding(matter.id, {
          kind: findingKind,
          allegation_id: allegationId,
          parent_id: parentId || null,
          text: findingText,
        })
      }
    }, 'Finding recorded with its own authority. Nothing is verified by this step.')
  }

  async function saveReview(finding: InvestigationFindingView) {
    await run(async () => {
      await reviewFinding(matter.id, finding.id, {
        decision,
        note,
        corrected_text: decision === 'correct' ? correctedText : null,
      })
      setReviewFor(null)
      setNote('')
      setCorrectedText('')
    }, 'Review bound to the exact finding and evidence you read. Earlier approvals are withdrawn.')
  }

  async function attachEvidence(findingId: string) {
    if (!documentId || !versionId) return
    await run(
      () =>
        linkFindingEvidence(matter.id, findingId, {
          document_id: documentId,
          document_version_id: versionId,
          page_number: null,
          relevance,
          note: null,
        }),
      'Evidence linked to an exact document version. Live approvals are withdrawn.',
    )
    setEvidenceFor(null)
  }

  async function addItem(bundle: EvidenceBundleView, event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!documentId || !versionId || !occurredOn) return
    await run(async () => {
      await addBundleItem(matter.id, bundle.id, {
        document_id: documentId,
        document_version_id: versionId,
        item_type: itemType,
        occurred_on: new Date(`${occurredOn}T00:00:00Z`).toISOString(),
      })
      setBundleFor(null)
    }, 'Document placed at the date you recorded. No date or amount was inferred.')
  }

  const counts = useMemo(
    () => ({
      reviewed: findings.filter((row) => row.authority === 'verified_fact').length,
      unverified: findings.filter((row) => row.authority !== 'verified_fact').length,
      stale: findings.filter((row) => row.stale).length,
    }),
    [findings],
  )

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
            <GitBranch size={14} /> Investigation
          </span>
          <h1>Allegation to remedy,<br /><em>one evidence step at a time.</em></h1>
          <p className="workflow-role">
            {counts.unverified} findings remain unverified. {counts.reviewed} reviewed.{' '}
            {counts.stale} review decisions went stale after a change.
          </p>
        </div>
        <div className="progress-card">
          <div className="progress-top">
            <strong>{allegations.length}</strong>
            <span>departmental allegations</span>
          </div>
          <div className="progress-top">
            <strong>{findings.length}</strong>
            <span>chain findings</span>
          </div>
          <div className="progress-top">
            <strong>{bundles.length}</strong>
            <span>transaction bundles</span>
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

      <section className="panel">
        <h2>
          <FileWarning size={16} /> Departmental allegations
        </h2>
        <ul className="allegation-list">
          {allegations.length === 0 && <li className="hint">No allegation is recorded yet.</li>}
          {allegations.map((row) => (
            <li key={row.id}>
              <div className="statement-head">
                <span className="authority allegation">Departmental allegation</span>
                <strong>{row.reference}</strong>
                <small>
                  {row.provision || 'No provision stated'}
                  {row.amount !== null ? ` · ₹${row.amount.toLocaleString('en-IN')}` : ''}
                  {row.tax_period ? ` · ${row.tax_period}` : ''}
                </small>
              </div>
              <p className="statement-text">{row.text}</p>
            </li>
          ))}
        </ul>
        {canWrite && (
          <form className="stack-form" onSubmit={addAllegation}>
            <div className="form-row">
              <label>
                Notice paragraph
                <input name="reference" required maxLength={80} placeholder="Para 4" />
              </label>
              <label>
                Provision stated
                <input name="provision" maxLength={240} placeholder="CGST Act, 2017, s. 16" />
              </label>
              <label>
                Amount
                <input name="amount" type="number" min={0} step="0.01" />
              </label>
              <label>
                Tax period
                <input name="tax_period" maxLength={60} placeholder="FY 2022-23" />
              </label>
            </div>
            <label>
              What the department alleges
              <textarea name="text" rows={3} required minLength={10} maxLength={20000} />
            </label>
            <button disabled={busy}>Record allegation</button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <GitBranch size={16} /> Evidence chain
        </h2>
        <p className="hint">
          Explanation → evidence → candidate fact → reviewed fact → issue → ground → remedy. A
          reviewed fact appears only when an authorised advocate accepts a candidate fact.
        </p>
        <ul className="finding-list">
          {findings.length === 0 && <li className="hint">No chain node yet.</li>}
          {findings.map((finding) => (
            <li key={finding.id} className={finding.stale ? 'stale' : ''}>
              <div className="statement-head">
                <span className={authorityClass(finding.authority)}>
                  {AUTHORITY_LABEL[finding.authority] ?? finding.authority}
                </span>
                <strong>{KIND_LABEL[finding.kind] ?? finding.kind}</strong>
                <small>
                  v{finding.version} · {finding.review_state} ·{' '}
                  {allegations.find((row) => row.id === finding.allegation_id)?.reference ?? 'no allegation'}
                </small>
              </div>
              <p className="statement-text">{finding.text}</p>
              <div className="evidence-list">
                {finding.evidence.map((link) => (
                  <span key={link.id} className={link.superseded ? 'evidence-tag stale' : 'evidence-tag'}>
                    <Link2 size={12} /> {link.relevance} · version{' '}
                    {link.document_version_id.slice(0, 6)}
                    {link.page_number ? ` p.${link.page_number}` : ''}
                    {link.superseded ? ' · superseded' : ''}
                  </span>
                ))}
              </div>
              {finding.reviews.length > 0 && (
                <ul className="review-history">
                  {finding.reviews.map((review) => (
                    <li key={review.id} className={review.stale ? 'stale' : ''}>
                      <strong>{review.decision.replaceAll('_', ' ')}</strong>
                      <small>{when(review.created_at)}</small>
                      {review.note && <p>{review.note}</p>}
                      {review.stale && <em>Stale · the finding or its evidence changed</em>}
                    </li>
                  ))}
                </ul>
              )}
              {canReview && finding.kind !== 'reviewed_fact' && (
                <div className="row-actions">
                  <button
                    className="secondary"
                    onClick={() => {
                      setReviewFor(reviewFor === finding.id ? null : finding.id)
                      setDecision('accept')
                      setNote('')
                      setCorrectedText(finding.text)
                    }}
                  >
                    <ShieldCheck size={14} /> Review this finding
                  </button>
                  {canWrite && (
                    <button
                      className="secondary"
                      onClick={() => {
                        setEvidenceFor(evidenceFor === finding.id ? null : finding.id)
                        setDocumentId('')
                        setVersionId('')
                      }}
                    >
                      <Link2 size={14} /> Link evidence
                    </button>
                  )}
                </div>
              )}
              {!canReview && canWrite && (
                <div className="row-actions">
                  <button
                    className="secondary"
                    onClick={() => {
                      setEvidenceFor(evidenceFor === finding.id ? null : finding.id)
                      setDocumentId('')
                      setVersionId('')
                    }}
                  >
                    <Link2 size={14} /> Link evidence
                  </button>
                </div>
              )}
              {reviewFor === finding.id && (
                <div className="inline-form">
                  <label>
                    Decision
                    <select value={decision} onChange={(event) => setDecision(event.target.value)}>
                      {DECISIONS.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  {decision === 'correct' && (
                    <label>
                      Corrected text
                      <textarea
                        rows={3}
                        value={correctedText}
                        onChange={(event) => setCorrectedText(event.target.value)}
                      />
                    </label>
                  )}
                  <label>
                    Reason (required)
                    <textarea
                      rows={2}
                      minLength={10}
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                    />
                  </label>
                  <button disabled={busy || note.trim().length < 10} onClick={() => saveReview(finding)}>
                    Record decision
                  </button>
                </div>
              )}
              {evidenceFor === finding.id && (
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
                  <button disabled={busy || !documentId || !versionId} onClick={() => attachEvidence(finding.id)}>
                    Attach
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
        {canWrite && (
          <form className="stack-form" onSubmit={addNode}>
            <div className="form-row">
              <label>
                Step
                <select value={findingKind} onChange={(event) => setFindingKind(event.target.value)}>
                  {KIND_ORDER.filter((kind) => kind !== 'reviewed_fact').map((kind) => (
                    <option key={kind} value={kind}>
                      {KIND_LABEL[kind]}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Allegation
                <select value={allegationId} onChange={(event) => setAllegationId(event.target.value)}>
                  <option value="">Choose an allegation</option>
                  {allegations.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.reference}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Follows
                <select value={parentId} onChange={(event) => setParentId(event.target.value)}>
                  <option value="">Starts the chain</option>
                  {findings.map((row) => (
                    <option key={row.id} value={row.id}>
                      {KIND_LABEL[row.kind] ?? row.kind}: {row.text.slice(0, 30)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {findingKind === 'client_explanation' ? (
              <label>
                Recorded client statement
                <select value={statementId} onChange={(event) => setStatementId(event.target.value)}>
                  <option value="">Choose a statement</option>
                  {statements
                    .filter((row) => row.authority === 'client_reported_fact')
                    .map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.kind.replaceAll('_', ' ')}: {row.text.slice(0, 60)}
                      </option>
                    ))}
                </select>
              </label>
            ) : findingKind === 'documentary_evidence' ? (
              <div className="form-row">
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
              </div>
            ) : (
              <label>
                Finding
                <textarea
                  rows={3}
                  value={findingText}
                  maxLength={20000}
                  minLength={findingKind === 'client_explanation' ? 0 : 10}
                  onChange={(event) => setFindingText(event.target.value)}
                />
              </label>
            )}
            <button disabled={busy || !allegationId}>
              <Plus size={15} /> Record {KIND_LABEL[findingKind] ?? findingKind}
            </button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <Layers size={16} /> Transaction-wise bundles
        </h2>
        <p className="hint">
          Evidence is placed around the transaction by staff. A similar amount or date never links
          a document by itself.
        </p>
        <ul className="bundle-list">
          {bundles.map((bundle) => (
            <li key={bundle.id}>
              <div className="statement-head">
                <span className="authority staff">{bundle.regime === 'gst' ? 'GST' : 'Income tax'}</span>
                <strong>{bundle.title}</strong>
                <small>
                  {bundle.transaction_reference || 'No reference'} · {bundle.items.length} documents
                </small>
              </div>
              {bundle.narrative && <p className="hint">{bundle.narrative}</p>}
              <ol className="bundle-timeline">
                {bundle.items.map((item) => (
                  <li key={item.id}>
                    <span>{when(item.occurred_on)}</span>
                    <strong>{item.item_type.replaceAll('_', ' ')}</strong>
                    <small>
                      version {item.document_version_id.slice(0, 6)}
                      {item.page_number ? ` p.${item.page_number}` : ''}
                    </small>
                  </li>
                ))}
              </ol>
              {canWrite && (
                <button
                  className="secondary"
                  onClick={() => {
                    setBundleFor(bundleFor === bundle.id ? null : bundle.id)
                    setOccurredOn('')
                  }}
                >
                  <Plus size={14} /> Add document
                </button>
              )}
              {bundleFor === bundle.id && (
                <form className="inline-form" onSubmit={(event) => addItem(bundle, event)}>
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
                    Type
                    <select value={itemType} onChange={(event) => setItemType(event.target.value)}>
                      {BUNDLE_TYPES.map((type) => (
                        <option key={type} value={type}>
                          {type.replaceAll('_', ' ')}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Date on the document
                    <input
                      type="date"
                      value={occurredOn}
                      required
                      onChange={(event) => setOccurredOn(event.target.value)}
                    />
                  </label>
                  <button disabled={busy || !documentId || !versionId || !occurredOn}>Add</button>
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
              const form = event.currentTarget
              const data = new FormData(form)
              run(async () => {
                await createBundle(matter.id, {
                  title: String(data.get('title')),
                  regime: String(data.get('regime')) === 'income_tax' ? 'income_tax' : 'gst',
                  transaction_reference: String(data.get('reference') ?? ''),
                  narrative: String(data.get('narrative') ?? ''),
                })
                form.reset()
              }, 'Bundle created. Add each document at the date it bears.')
            }}
          >
            <div className="form-row">
              <label>
                Transaction title
                <input name="title" required minLength={3} maxLength={240} />
              </label>
              <label>
                Regime
                <select name="regime" defaultValue="gst">
                  <option value="gst">GST</option>
                  <option value="income_tax">Income tax</option>
                </select>
              </label>
              <label>
                Reference
                <input name="reference" maxLength={120} />
              </label>
            </div>
            <label>
              Transaction narrative
              <textarea name="narrative" rows={2} maxLength={8000} />
            </label>
            <button disabled={busy}>
              <Plus size={15} /> Create bundle
            </button>
          </form>
        )}
      </section>

      <section className="panel">
        <h2>
          <ScrollText size={16} /> Preliminary investigation report
        </h2>
        <p className="hint">
          Twelve sections. This is not a reply and not an appeal. Every unverified finding stays
          marked.
        </p>
        <button
          disabled={busy}
          onClick={() =>
            run(async () => setReport(await preliminaryReport(matter.id)), 'Report assembled from the record.')
          }
        >
          <ArrowRight size={15} /> Assemble preliminary report
        </button>
        {report && (
          <div className="report">
            <div className="policy-banner warn">
              <AlertTriangle size={18} />
              <p>{report.notice}</p>
            </div>
            <h3>Departmental allegations</h3>
            <ul>
              {(report.sections['2_departmental_allegations'] as Array<Record<string, unknown>>).map(
                (row) => (
                  <li key={String(row.reference)}>
                    <strong>{String(row.reference)}</strong> · {String(row.text)}
                    {row.amount !== null && <> · ₹{Number(row.amount).toLocaleString('en-IN')}</>}
                  </li>
                ),
              )}
            </ul>
            <h3>Financial discrepancies</h3>
            <ul>
              {(report.sections['7_financial_discrepancies'] as Array<Record<string, unknown>>).map(
                (row) => (
                  <li key={String(row.reference)}>
                    {String(row.reference)}: {row.explained ? 'explained by the client' : 'not explained yet'} ·{' '}
                    {String(row.evidence_links)} evidence links
                  </li>
                ),
              )}
            </ul>
            <h3>Missing information</h3>
            <ul>
              {(report.sections['6_missing_information'] as Array<Record<string, unknown>>).map((row) => (
                <li key={String(row.statement_id)}>{String(row.text)}</li>
              ))}
            </ul>
            <h3>Questions requiring advocate discussion</h3>
            <ul>
              {(report.sections['12_questions_for_advocate'] as Array<Record<string, unknown>>).map(
                (row) => (
                  <li key={String(row.finding_id)}>{String(row.question)}</li>
                ),
              )}
            </ul>
            <h3>Reviewed facts</h3>
            <ul>
              {report.reviewed_facts.length === 0 && <li>No fact is verified yet.</li>}
              {report.reviewed_facts.map((row) => (
                <li key={row.id}>{row.text}</li>
              ))}
            </ul>
            <h3>Still unverified</h3>
            <ul>
              {report.unverified_findings.map((row) => (
                <li key={row.id}>
                  <span className="review muted">{row.authority}</span> {row.text}
                </li>
              ))}
            </ul>
            {report.contradictions.length > 0 && (
              <>
                <h3>Contradictions</h3>
                <ul>
                  {report.contradictions.map((row) => (
                    <li key={row.statement_id}>
                      <XCircle size={13} /> {row.text}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {report.stale_reviews.length > 0 && (
              <p className="hint">
                <AlertTriangle size={13} /> {report.stale_reviews.length} review decisions are stale.
              </p>
            )}
          </div>
        )}
      </section>

      <LegalReasoningPanel matter={matter} user={user} findings={findings} documents={documents} />
    </section>
  )
}
