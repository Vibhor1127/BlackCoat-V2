import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Download, FileText, Plus, RefreshCw, Scale, Trash2 } from 'lucide-react'

import {
  addGstReconciliationNote,
  createGstReconciliationRun,
  listGstReconciliationNotes,
  listGstReconciliationRuns,
  listGstScenarios,
  type GstDiscrepancyView,
  type GstReconciliationNoteView,
  type GstReconciliationRunView,
  type GstRecordInput,
  type GstScenarioView,
  type MatterView,
  type UserView,
} from './api'
import './reconciliation.css'

const SOURCE_TYPES = [
  ['gstr1', 'GSTR-1'],
  ['gstr3b', 'GSTR-3B'],
  ['gstr9', 'GSTR-9'],
  ['gstr2a', 'GSTR-2A'],
  ['gstr2b', 'GSTR-2B'],
  ['sales_register', 'Sales register'],
  ['purchase_register', 'Purchase register / ITC claimed'],
  ['supplier_invoice', 'Supplier invoice'],
  ['credit_note', 'Credit note'],
  ['debit_note', 'Debit note'],
  ['supplier_amendment', 'Supplier amendment'],
  ['electronic_ledger', 'Electronic ledger'],
  ['eway_bill', 'E-way bill'],
  ['payment_record', 'Payment record'],
] as const

const SOURCE_LABEL: Record<string, string> = Object.fromEntries(SOURCE_TYPES)

const ADVOCATE_DECISIONS = [
  ['reviewed_with_observations', 'Reviewed with observations recorded'],
  ['clarification_needed', 'Client clarification needed'],
  ['further_evidence_required', 'Further evidence required'],
  ['no_liability_admitted', 'No amount is admitted at this stage'],
] as const

const KIND_LABEL: Record<string, string> = {
  duplicate_record: 'Duplicate record',
  tax_head_misallocation: 'Tax head misallocation',
  reporting_period_difference: 'Reported in another period',
  amount_difference: 'Amount difference',
  missing_record: 'Missing record',
  amendment_without_original: 'Amendment without original invoice',
  supplier_amendment_difference: 'Supplier amendment difference',
  period_return_difference: 'Period return difference (GSTR-1 vs GSTR-3B)',
  annual_return_difference: 'Annual return difference (GSTR-1 vs GSTR-9)',
  credit_note_without_original: 'Credit note without original invoice',
  debit_note_without_original: 'Debit note without original invoice',
  gstin_mismatch: 'GSTIN mismatch candidate',
  gstin_candidate_match: 'Same invoice under different GSTINs',
  suspected_duplicate_record: 'Suspected duplicate record',
  cancelled_invoice_mismatch: 'Cancelled invoice mismatch',
  payment_without_invoice: 'Payment without invoice',
  itc_reversal_excess: 'ITC reversal exceeds purchase credit',
  itc_reversal_without_invoice: 'ITC reversal without invoice',
  rounding_difference: 'Rounding difference',
}

const REVIEW_TAGS: Array<[string, (row: GstDiscrepancyView) => boolean]> = [
  ['Reporting mismatch', (row) => row.kind === 'duplicate_record' || row.classification === 'reporting_period_difference'],
  ['Potential clerical error', (row) => row.clerical_candidate],
  ['Timing difference', (row) => row.timing_only],
  ['Missing record', (row) => row.kind.includes('without_original') || row.kind === 'missing_record'],
  ['Duplicate record', (row) => row.duplicate && row.duplicate_confidence === 'confirmed'],
  ['Suspected duplicate / investigate', (row) => row.duplicate_confidence === 'suspected'],
  ['GSTIN candidate match / investigate', (row) => Boolean(row.gstin_conflict_candidate || row.requires_investigation || row.kind === 'gstin_mismatch')],
  ['Overlaps another discrepancy view', (row) => (row.overlaps_with?.length ?? 0) > 0],
  ['Partial payment / reversal / note', (row) => ['payment_without_invoice', 'itc_reversal_excess', 'itc_reversal_without_invoice'].includes(row.kind)],
  ['Cancelled invoice', (row) => row.kind === 'cancelled_invoice_mismatch'],
  [
    'Unexplained discrepancy / possible unpaid tax (not decided)',
    (row) => row.classification === 'amount_difference' || row.kind === 'supplier_amendment_difference',
  ],
]

const SECTIONS = [
  'Sales register vs GSTR-1',
  'Purchase register (ITC claimed) vs GSTR-2A',
  'Purchase register (ITC claimed) vs GSTR-2B',
  'GSTR-2A vs GSTR-2B',
  'GSTR-1 vs GSTR-3B',
  'GSTR-1 vs GSTR-9',
  'Credit and debit notes',
  'Supplier amendments',
  'Duplicate records',
  'Other checks',
]

function groupFor(row: GstDiscrepancyView): string {
  const sources = new Set(row.records.map((record) => record.source_type))
  if (sources.has('sales_register') && sources.has('gstr1')) return 'Sales register vs GSTR-1'
  if (sources.has('purchase_register') && sources.has('gstr2a'))
    return 'Purchase register (ITC claimed) vs GSTR-2A'
  if (sources.has('purchase_register') && sources.has('gstr2b'))
    return 'Purchase register (ITC claimed) vs GSTR-2B'
  if (sources.has('gstr2a') && sources.has('gstr2b')) return 'GSTR-2A vs GSTR-2B'
  if (sources.has('gstr1') && sources.has('gstr3b')) return 'GSTR-1 vs GSTR-3B'
  if (sources.has('gstr1') && sources.has('gstr9')) return 'GSTR-1 vs GSTR-9'
  if (row.kind.includes('credit_note') || row.kind.includes('debit_note'))
    return 'Credit and debit notes'
  if (row.kind.includes('amendment')) return 'Supplier amendments'
  if (row.kind === 'duplicate_record') return 'Duplicate records'
  return 'Other checks'
}

function financialYearOf(period: string): string {
  const [year, month] = period.split('-').map(Number)
  if (!year || !month) return '2022-23'
  return month >= 4 ? `${year}-${String((year + 1) % 100).padStart(2, '0')}` : `${year - 1}-${String(year % 100).padStart(2, '0')}`
}

function monthsForYear(year: string): Array<[string, string]> {
  const start = Number(year.split('-')[0])
  const names = ['April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December', 'January', 'February', 'March']
  return names.map((name, index) => {
    const monthNumber = ((3 + index) % 12) + 1
    const calendarYear = monthNumber >= 4 ? start : start + 1
    const value = `${calendarYear}-${String(monthNumber).padStart(2, '0')}`
    return [value, `${name} ${calendarYear}`]
  })
}

function money(value: unknown): string {
  const number = Number(value)
  if (!Number.isFinite(number)) return String(value)
  return number.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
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

function downloadCsv(run: GstReconciliationRunView, notes: GstReconciliationNoteView[]) {
  const rows: Array<Array<string>> = [
    ['BlackCoat GST reconciliation report'],
    ['Run id', run.id],
    ['Tax period', run.tax_period ?? ''],
    ['Created at', run.created_at],
    ['Notice', run.result.summary.notice],
    ['Liability admitted', 'No'],
    ['Legal entitlement determined', 'No'],
    [],
    ['Summary'],
    ['Records', String(run.result.summary.record_count)],
    ['Discrepancies', String(run.result.summary.discrepancy_count)],
    ['Gross potential revenue impact (not admitted)', run.result.summary.gross_potential_revenue_impact],
    ['Potential clerical candidate total', run.result.summary.clerical_candidate_total],
    ['Timing difference total', run.result.summary.timing_difference_total],
    ['Duplicate record total (confirmed)', run.result.summary.duplicate_record_total],
    ['Suspected duplicate total', run.result.summary.suspected_duplicate_total ?? '0.00'],
    ['GSTIN candidate match total', run.result.summary.gstin_candidate_match_total ?? '0.00'],
    ['Unallocated return difference total', run.result.summary.unallocated_return_difference_total ?? '0.00'],
    ['Overlap adjusted total', run.result.summary.overlap_adjusted_total ?? '0.00'],
    [],
    ['Discrepancies'],
    ['Kind', 'Classification', 'Invoice', 'GSTIN', 'Periods', 'Exposure key', 'Overlaps with', 'Duplicate confidence', 'Source references', 'Tax differences', 'Potential impact', 'Explanation'],
    ...run.result.discrepancies.map((row) => [
      row.kind,
      row.classification,
      row.invoice_no,
      row.supplier_gstin,
      row.tax_periods.join(' / '),
      row.exposure_key ?? '',
      (row.overlaps_with ?? []).join(' | '),
      row.duplicate_confidence ?? '',
      row.records.map((record) => `${record.source_type}:${record.record_id}:${record.source_reference}`).join(' | '),
      Object.entries(row.differences).map(([key, value]) => `${key}=${value}`).join('; '),
      row.potential_revenue_impact,
      row.explanation,
    ]),
  ]
  if (run.result.demand) {
    rows.push(
      [],
      ['Departmental demand analysis'],
      ['Reference', run.result.demand.reference],
      ['Demand total', run.result.demand.demand_total],
      ['Duplicate allegation amount', run.result.demand.duplicate_allegation_amount],
      ['Matched to reconciled difference', run.result.demand.matched_to_reconciled_difference],
      ['Unmatched demand amount', run.result.demand.unmatched_demand_amount],
      ['Demand minus reconciled', run.result.demand.demand_minus_reconciled],
      ['Demand correctness determined', 'No'],
    )
  }
  if (run.result.notes.length > 0) {
    rows.push([], ['Credit and debit note reconciliation'])
    for (const row of run.result.notes) {
      rows.push([
        row.note.source_type,
        row.note.record_id,
        row.note.invoice_no,
        row.status,
        row.original ? `${row.original.source_type}:${row.original.record_id}` : 'missing',
        row.cross_period ? 'cross-period' : '',
      ])
    }
  }
  if (notes.length > 0) {
    rows.push([], ['Staff observations and advocate review'])
    for (const note of notes) {
      rows.push([note.kind, note.decision ?? '', note.created_at, note.text])
    }
  }
  const csv = rows
    .map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(','))
    .join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `blackcoat-reconciliation-${run.id.slice(0, 8)}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

export function ReconciliationWorkspace({ matter, user }: { matter: MatterView; user: UserView }) {
  const [runs, setRuns] = useState<GstReconciliationRunView[]>([])
  const [selected, setSelected] = useState<GstReconciliationRunView | null>(null)
  const [notes, setNotes] = useState<GstReconciliationNoteView[]>([])
  const [scenarios, setScenarios] = useState<GstScenarioView[]>([])
  const [records, setRecords] = useState<GstRecordInput[]>([])
  const [financialYear, setFinancialYear] = useState('2022-23')
  const [taxPeriod, setTaxPeriod] = useState('2022-04')
  const [demandReference, setDemandReference] = useState('')
  const [demandAmount, setDemandAmount] = useState('')
  const [demandLines, setDemandLines] = useState<Array<Record<string, string>>>([])
  const [recordForm, setRecordForm] = useState({
    source_type: 'sales_register',
    invoice_no: '',
    supplier_gstin: '',
    recipient_gstin: '',
    taxable_value: '0.00',
    rate: '',
    cgst: '0.00',
    sgst: '0.00',
    igst: '0.00',
    amendment_of: '',
    source_reference: '',
  })
  const [lineForm, setLineForm] = useState({ invoice_no: '', supplier_gstin: '', amount: '', description: '' })
  const [observation, setObservation] = useState('')
  const [reviewDecision, setReviewDecision] = useState('reviewed_with_observations')
  const [reviewText, setReviewText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canReview =
    (role === 'owner' || role === 'reviewer') &&
    Boolean(user.role === 'admin' || matter.professional_authority)

  const months = useMemo(() => monthsForYear(financialYear), [financialYear])

  useEffect(() => {
    Promise.all([listGstReconciliationRuns(matter.id), listGstScenarios(matter.id)])
      .then(([loadedRuns, loadedScenarios]) => {
        setRuns(loadedRuns)
        setScenarios(loadedScenarios)
        if (loadedRuns.length > 0) setSelected(loadedRuns[loadedRuns.length - 1])
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : 'Could not load reconciliation runs'))
  }, [matter.id])

  useEffect(() => {
    if (!selected) return
    listGstReconciliationNotes(matter.id, selected.id)
      .then(setNotes)
      .catch((caught) => setError(caught instanceof Error ? caught.message : 'Could not load run notes'))
  }, [matter.id, selected])

  async function refreshRuns() {
    const loaded = await listGstReconciliationRuns(matter.id)
    setRuns(loaded)
    return loaded
  }

  function changeFinancialYear(year: string) {
    setFinancialYear(year)
    const first = monthsForYear(year)[0][0]
    setTaxPeriod(first)
  }

  function addRecord(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    if (!recordForm.invoice_no.trim()) {
      setError('Enter the invoice or return reference.')
      return
    }
    const row: GstRecordInput = {
      record_id: `rec-${records.length + 1}-${Date.now().toString().slice(-5)}`,
      source_type: recordForm.source_type,
      tax_period: taxPeriod,
      invoice_no: recordForm.invoice_no.trim(),
      supplier_gstin: recordForm.supplier_gstin.trim(),
      recipient_gstin: recordForm.recipient_gstin.trim(),
      taxable_value: recordForm.taxable_value || '0.00',
      cgst: recordForm.cgst || '0.00',
      sgst: recordForm.sgst || '0.00',
      igst: recordForm.igst || '0.00',
      source_reference: recordForm.source_reference.trim(),
    }
    if (recordForm.rate.trim()) row.rate = recordForm.rate.trim()
    if (recordForm.amendment_of.trim()) row.amendment_of = recordForm.amendment_of.trim()
    if (recordForm.source_type === 'supplier_amendment' && row.amendment_of) {
      row.amendment_kind = 'other'
    }
    setRecords((current) => [...current, row])
    setNotice('Normalized record added to the working set. Nothing is saved until you run reconciliation.')
    setRecordForm((current) => ({
      ...current,
      invoice_no: '',
      taxable_value: '0.00',
      cgst: '0.00',
      sgst: '0.00',
      igst: '0.00',
      amendment_of: '',
      source_reference: '',
    }))
  }

  function addDemandLine(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!lineForm.amount.trim()) {
      setError('Enter the demand line amount.')
      return
    }
    setDemandLines((current) => [
      ...current,
      {
        line_id: `dl-${current.length + 1}`,
        invoice_no: lineForm.invoice_no.trim(),
        supplier_gstin: lineForm.supplier_gstin.trim(),
        amount: lineForm.amount.trim(),
        description: lineForm.description.trim(),
      },
    ])
    setLineForm({ invoice_no: '', supplier_gstin: '', amount: '', description: '' })
  }

  function loadScenario(scenario: GstScenarioView) {
    setError(null)
    setRecords(scenario.records)
    setTaxPeriod(scenario.tax_period)
    setFinancialYear(financialYearOf(scenario.tax_period))
    setDemandReference(scenario.demand?.reference ?? '')
    setDemandAmount(scenario.demand?.amount ?? '')
    setDemandLines(
      (scenario.demand?.lines ?? []).map((line, index) => ({
        line_id: line.line_id ?? `dl-${index + 1}`,
        invoice_no: line.invoice_no ?? '',
        supplier_gstin: line.supplier_gstin ?? '',
        amount: line.amount ?? '0.00',
        description: line.description ?? '',
      })),
    )
    setNotice(`Loaded the synthetic scenario "${scenario.title}". It is not legal authority.`)
  }

  async function runReconciliation() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      if (records.length === 0) throw new Error('Add at least one normalized record or load a synthetic scenario.')
      const demand = demandAmount.trim()
        ? {
            reference: demandReference.trim(),
            amount: demandAmount.trim(),
            lines: demandLines.map((line) => ({
              line_id: line.line_id,
              invoice_no: line.invoice_no ?? '',
              supplier_gstin: line.supplier_gstin ?? '',
              tax_period: '',
              amount: line.amount,
              description: line.description ?? '',
            })),
          }
        : null
      const run = await createGstReconciliationRun(matter.id, {
        tax_period: taxPeriod,
        records,
        demand,
      })
      await refreshRuns()
      setSelected(run)
      setNotice('Reconciliation run saved. Review the classifications with the advocate before any conclusion.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Reconciliation failed')
    } finally {
      setBusy(false)
    }
  }

  async function submitNote(kind: 'staff_observation' | 'advocate_review', event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected) return
    setBusy(true)
    setError(null)
    try {
      const text = kind === 'staff_observation' ? observation.trim() : reviewText.trim()
      if (text.length < 10) throw new Error('Write at least 10 characters.')
      const saved = await addGstReconciliationNote(matter.id, selected.id, {
        kind,
        text,
        decision: kind === 'advocate_review' ? reviewDecision : null,
      })
      setNotes((current) => [...current, saved])
      if (kind === 'staff_observation') setObservation('')
      else setReviewText('')
      setNotice(
        kind === 'staff_observation'
          ? 'Staff observation recorded.'
          : 'Advocate review recorded. No amount is admitted unless the advocate later records a separate professional decision.',
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the note')
    } finally {
      setBusy(false)
    }
  }

  const grouped = useMemo(() => {
    const groups = new Map<string, GstDiscrepancyView[]>()
    for (const row of selected?.result.discrepancies ?? []) {
      const key = groupFor(row)
      groups.set(key, [...(groups.get(key) ?? []), row])
    }
    return groups
  }, [selected])

  return (
    <section className="recon-workspace" aria-label="GST reconciliation workspace">
      <header className="recon-head">
        <div>
          <span className="eyebrow"><Scale size={14} /> Deterministic GST reconciliation</span>
          <h1>Reconciliation workspace</h1>
          <p>
            Investigate before concluding. The engine compares recorded figures with exact decimal arithmetic.
            It never admits liability, decides input tax credit entitlement or declares a demand correct.
          </p>
        </div>
        {selected && (
          <button className="recon-secondary" onClick={() => downloadCsv(selected, notes)}>
            <Download size={15} /> Download report (CSV)
          </button>
        )}
      </header>

      {error && <div className="error-state" role="alert"><strong>Check the input</strong><p>{error}</p></div>}
      {notice && <div className="recon-notice" role="status"><CheckCircle2 size={15} /> {notice}</div>}

      <div className="recon-grid">
        <section className="panel recon-input">
          <h2><FileText size={16} /> Records and period</h2>
          <div className="form-row">
            <label>
              Financial year
              <select value={financialYear} onChange={(event) => changeFinancialYear(event.target.value)}>
                {['2019-20', '2020-21', '2021-22', '2022-23', '2023-24', '2024-25', '2025-26', '2026-27'].map((year) => (
                  <option key={year} value={year}>{year}</option>
                ))}
              </select>
            </label>
            <label>
              Tax period
              <select value={taxPeriod} onChange={(event) => setTaxPeriod(event.target.value)}>
                {months.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>

          <div className="recon-scenarios">
            <strong>Labelled synthetic regression scenarios</strong>
            <div className="recon-chips">
              {scenarios.map((scenario) => (
                <button key={scenario.key} type="button" onClick={() => loadScenario(scenario)}>
                  {scenario.key === 'demand_564000_discrepancy_562'
                    ? 'Demand 5,64,000 with 562 discrepancy'
                    : scenario.key === 'supplier_amendment_100_to_2'
                      ? 'Supplier amendment 100 to 2'
                      : 'Edge cases workspace'}
                </button>
              ))}
            </div>
            <small>Synthetic fixtures from professional experience. They contain no client data and are not legal authority.</small>
          </div>

          <details className="recon-details" open={records.length === 0}>
            <summary>Add a normalized financial record</summary>
            <form className="stack-form" onSubmit={addRecord}>
              <div className="form-row">
                <label>
                  Record source / return
                  <select
                    value={recordForm.source_type}
                    onChange={(event) => setRecordForm({ ...recordForm, source_type: event.target.value })}
                  >
                    {SOURCE_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label>
                  Invoice / return reference
                  <input
                    value={recordForm.invoice_no}
                    onChange={(event) => setRecordForm({ ...recordForm, invoice_no: event.target.value })}
                    placeholder="INV-1001"
                    required
                  />
                </label>
              </div>
              <div className="form-row">
                <label>
                  Supplier GSTIN
                  <input value={recordForm.supplier_gstin} onChange={(event) => setRecordForm({ ...recordForm, supplier_gstin: event.target.value })} />
                </label>
                <label>
                  Recipient GSTIN
                  <input value={recordForm.recipient_gstin} onChange={(event) => setRecordForm({ ...recordForm, recipient_gstin: event.target.value })} />
                </label>
              </div>
              <div className="form-row">
                <label>Taxable value<input value={recordForm.taxable_value} onChange={(event) => setRecordForm({ ...recordForm, taxable_value: event.target.value })} inputMode="decimal" /></label>
                <label>Rate %<input value={recordForm.rate} onChange={(event) => setRecordForm({ ...recordForm, rate: event.target.value })} inputMode="decimal" /></label>
                <label>CGST<input value={recordForm.cgst} onChange={(event) => setRecordForm({ ...recordForm, cgst: event.target.value })} inputMode="decimal" /></label>
                <label>SGST<input value={recordForm.sgst} onChange={(event) => setRecordForm({ ...recordForm, sgst: event.target.value })} inputMode="decimal" /></label>
                <label>IGST<input value={recordForm.igst} onChange={(event) => setRecordForm({ ...recordForm, igst: event.target.value })} inputMode="decimal" /></label>
              </div>
              <div className="form-row">
                <label>
                  Amendment of invoice (optional)
                  <input value={recordForm.amendment_of} onChange={(event) => setRecordForm({ ...recordForm, amendment_of: event.target.value })} />
                </label>
                <label>
                  Document / evidence reference
                  <input
                    value={recordForm.source_reference}
                    onChange={(event) => setRecordForm({ ...recordForm, source_reference: event.target.value })}
                    placeholder="Ledger page, GSTR table row, PDF page"
                  />
                </label>
              </div>
              <button type="submit" disabled={!canWrite || busy}><Plus size={14} /> Add record to working set</button>
              {!canWrite && <small>Your role can read reconciliation runs but cannot change the working set.</small>}
            </form>
          </details>

          <div className="recon-records-head">
            <strong>Working set ({records.length} records)</strong>
            {records.length > 0 && canWrite && (
              <button type="button" className="recon-link" onClick={() => setRecords([])}>Clear all</button>
            )}
          </div>
          {records.length === 0 ? (
            <p className="hint">No records yet. Add a normalized record or load a synthetic scenario.</p>
          ) : (
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead>
                  <tr><th>Source</th><th>Period</th><th>Invoice</th><th>Tax</th><th>Reference</th><th /></tr>
                </thead>
                <tbody>
                  {records.map((record) => (
                    <tr key={record.record_id}>
                      <td>{SOURCE_LABEL[record.source_type] ?? record.source_type}</td>
                      <td>{record.tax_period}</td>
                      <td>{record.invoice_no}</td>
                      <td>{money(String(Number(record.cgst ?? 0) + Number(record.sgst ?? 0) + Number(record.igst ?? 0)))}</td>
                      <td>{record.source_reference || '—'}</td>
                      <td>
                        {canWrite && (
                          <button
                            type="button"
                            className="recon-icon"
                            aria-label={`Remove record ${record.record_id}`}
                            onClick={() => setRecords((current) => current.filter((row) => row.record_id !== record.record_id))}
                          >
                            <Trash2 size={14} />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <details className="recon-details">
            <summary>Departmental demand analysis input</summary>
            <div className="stack-form">
              <div className="form-row">
                <label>Demand / notice reference<input value={demandReference} onChange={(event) => setDemandReference(event.target.value)} placeholder="DRC-07/2026/0142" /></label>
                <label>Demand amount<input value={demandAmount} onChange={(event) => setDemandAmount(event.target.value)} placeholder="564000.00" inputMode="decimal" /></label>
              </div>
              <form className="stack-form" onSubmit={addDemandLine}>
                <div className="form-row">
                  <label>Line invoice<input value={lineForm.invoice_no} onChange={(event) => setLineForm({ ...lineForm, invoice_no: event.target.value })} /></label>
                  <label>Supplier GSTIN<input value={lineForm.supplier_gstin} onChange={(event) => setLineForm({ ...lineForm, supplier_gstin: event.target.value })} /></label>
                  <label>Line amount<input value={lineForm.amount} onChange={(event) => setLineForm({ ...lineForm, amount: event.target.value })} inputMode="decimal" /></label>
                </div>
                <label>Description<input value={lineForm.description} onChange={(event) => setLineForm({ ...lineForm, description: event.target.value })} /></label>
                <button type="submit" disabled={!canWrite || busy}><Plus size={14} /> Add demand line</button>
              </form>
              {demandLines.length > 0 && (
                <ul className="recon-demand-lines">
                  {demandLines.map((line) => (
                    <li key={line.line_id}>
                      <span>{line.line_id} · {line.invoice_no || 'general'} · {money(line.amount)}</span>
                      <button type="button" className="recon-icon" aria-label={`Remove demand line ${line.line_id}`} onClick={() => setDemandLines((current) => current.filter((row) => row.line_id !== line.line_id))}>
                        <Trash2 size={13} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <small>Demand lines let the engine detect repeated allegations on the same invoice. The engine never confirms that a demand is correct or admitted.</small>
            </div>
          </details>

          <div className="recon-run-row">
            <button className="recon-primary" onClick={runReconciliation} disabled={busy || !canWrite || records.length === 0}>
              {busy ? <RefreshCw size={15} /> : <Scale size={15} />} Run deterministic reconciliation
            </button>
            <small>Stored append-only with the input and result. Requires investigation write access.</small>
          </div>
        </section>

        <section className="panel recon-history">
          <h2><FileText size={16} /> Saved runs</h2>
          {runs.length === 0 ? (
            <p className="hint">No reconciliation run is stored for this matter yet.</p>
          ) : (
            <ul className="recon-run-list">
              {runs.slice().reverse().map((run) => (
                <li key={run.id}>
                  <button
                    type="button"
                    className={selected?.id === run.id ? 'active' : ''}
                    onClick={() => setSelected(run)}
                  >
                    <strong>{run.tax_period ?? 'No period'} · {run.result.summary.discrepancy_count} discrepancies</strong>
                    <small>{when(run.created_at)} · impact {money(run.result.summary.gross_potential_revenue_impact)} (not admitted)</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {selected && (
        <section className="recon-result" aria-label="Reconciliation result">
          <div className="recon-banner" role="note">
            <AlertTriangle size={17} />
            <div>
              <strong>Human review required. No amount is admitted.</strong>
              <p>{selected.result.summary.notice}</p>
            </div>
          </div>

          <div className="recon-cards">
            <article><span>Records checked</span><strong>{selected.result.summary.record_count}</strong></article>
            <article><span>Discrepancy lines</span><strong>{selected.result.summary.discrepancy_count}</strong></article>
            <article><span>Gross potential revenue impact · not admitted</span><strong>₹ {money(selected.result.summary.gross_potential_revenue_impact)}</strong></article>
            <article><span>Potential clerical candidate</span><strong>₹ {money(selected.result.summary.clerical_candidate_total)}</strong></article>
            <article><span>Timing difference</span><strong>₹ {money(selected.result.summary.timing_difference_total)}</strong></article>
            <article><span>Duplicate records (confirmed)</span><strong>₹ {money(selected.result.summary.duplicate_record_total)}</strong></article>
            <article><span>Suspected duplicates · investigate</span><strong>₹ {money(selected.result.summary.suspected_duplicate_total ?? '0.00')}</strong></article>
            <article><span>GSTIN candidate matches</span><strong>₹ {money(selected.result.summary.gstin_candidate_match_total ?? '0.00')}</strong></article>
            <article><span>Unallocated return differences</span><strong>₹ {money(selected.result.summary.unallocated_return_difference_total ?? '0.00')}</strong></article>
            <article><span>Overlap-adjusted difference view</span><strong>₹ {money(selected.result.summary.overlap_adjusted_total ?? '0.00')}</strong></article>
            <article className="wide"><span>Unexplained difference · unresolved legal liability</span><strong>₹ {money(selected.result.summary.unexplained_difference_total)}</strong></article>
          </div>

          <details className="recon-key" open>
            <summary>How to read the classifications</summary>
            <ul>
              <li><b>Reporting mismatch</b> — the same transaction is represented differently across records or returns.</li>
              <li><b>Potential clerical error</b> — a tax head or total presentation issue, not a liability finding.</li>
              <li><b>Timing difference</b> — the same amount is reported in another period.</li>
              <li><b>Possible unpaid tax</b> — an unexplained difference that may be under-reported or over-reported. Not decided.</li>
              <li><b>Duplicate departmental demand</b> — repeated allegations on the same invoice; compare without adding them twice.</li>
              <li><b>Unexplained discrepancy</b> — needs documents, client clarification and professional review.</li>
              <li><b>Unresolved legal liability</b> — no amount is legally admitted until the advocate records an explicit decision.</li>
            </ul>
          </details>

          {SECTIONS.map((section) => {
            const rows = grouped.get(section)
            if (!rows || rows.length === 0) return null
            return (
              <section className="recon-section" key={section}>
                <h3>{section} <span>{rows.length}</span></h3>
                <div className="recon-table-wrap">
                  <table className="recon-table recon-discrepancy-table">
                    <thead>
                      <tr>
                        <th>Invoice / reference</th>
                        <th>Periods</th>
                        <th>Tax differences (₹)</th>
                        <th>Potential impact</th>
                        <th>Review tags</th>
                        <th>Evidence traceability</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((row, index) => (
                        <tr key={`${row.kind}-${row.invoice_no}-${index}`}>
                          <td>
                            <strong>{KIND_LABEL[row.kind] ?? row.kind}</strong>
                            <small>{row.invoice_no || 'Financial-year total'} {row.supplier_gstin ? `· ${row.supplier_gstin}` : ''}</small>
                            <p>{row.explanation}</p>
                            {row.exposure_key && (
                              <small>Exposure key: {row.exposure_key} · basis: {row.aggregation_basis ?? 'transaction'} · overlaps: {(row.overlaps_with ?? []).length}</small>
                            )}
                          </td>
                          <td>{row.tax_periods.join(' / ')}</td>
                          <td>
                            {Object.entries(row.differences)
                              .filter(([key, value]) => key !== 'taxable_value' && Number(value) !== 0)
                              .map(([key, value]) => (
                                <div key={key}><small>{key.toUpperCase()}</small> {money(value)}</div>
                              ))}
                            {row.differences.taxable_value && Number(row.differences.taxable_value) !== 0 && (
                              <div><small>TAXABLE</small> {money(row.differences.taxable_value)}</div>
                            )}
                          </td>
                          <td>{money(row.potential_revenue_impact)}</td>
                          <td>
                            <div className="recon-tags">
                              {REVIEW_TAGS.filter(([, test]) => test(row)).map(([label]) => (
                                <span key={label}>{label}</span>
                              ))}
                            </div>
                          </td>
                          <td>
                            <ul className="recon-evidence">
                              {row.records.map((record) => (
                                <li key={record.record_id}>
                                  <b>{SOURCE_LABEL[record.source_type] ?? record.source_type}</b>
                                  <small>{record.invoice_no} · {record.tax_period}</small>
                                  <small>{record.source_reference || 'No source reference recorded'} ({record.record_id})</small>
                                </li>
                              ))}
                            </ul>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )
          })}

          {selected.result.notes.length > 0 && (
            <section className="recon-section">
              <h3>Credit and debit note reconciliation <span>{selected.result.notes.length}</span></h3>
              <div className="recon-table-wrap">
                <table className="recon-table">
                  <thead><tr><th>Note</th><th>Original invoice</th><th>Status</th><th>Cross-period</th><th>Tax difference (₹)</th></tr></thead>
                  <tbody>
                    {selected.result.notes.map((row) => (
                      <tr key={row.note.record_id}>
                        <td>{SOURCE_LABEL[row.note.source_type] ?? row.note.source_type} · {row.note.invoice_no}<small>{row.note.record_id} · {row.note.source_reference || 'no source reference'}</small></td>
                        <td>{row.original ? `${SOURCE_LABEL[row.original.source_type] ?? row.original.source_type} · ${row.original.invoice_no}` : 'Missing from record set'}</td>
                        <td>{row.status === 'matched_original' ? 'Linked to original' : 'Missing original invoice'}</td>
                        <td>{row.cross_period ? 'Yes' : 'No'}</td>
                        <td>{money(row.differences.total_tax)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {(selected.result.payments?.length ?? 0) > 0 && (
            <section className="recon-section">
              <h3>Payment reconciliation (partial payments) <span>{selected.result.payments?.length}</span></h3>
              <div className="recon-table-wrap">
                <table className="recon-table">
                  <thead><tr><th>Invoice</th><th>Payment records</th><th>Paid to date</th><th>Invoice amount</th><th>Remaining</th><th>Status</th></tr></thead>
                  <tbody>
                    {(selected.result.payments ?? []).map((row, index) => (
                      <tr key={`pay-${index}`}>
                        <td>{row.invoice ? `${String((row.invoice as Record<string, string>).source_type)} · ${String((row.invoice as Record<string, string>).invoice_no)}` : 'Unlinked payment'}</td>
                        <td>{Array.isArray(row.payment_record_ids) ? (row.payment_record_ids as string[]).join(', ') : String((row.payment as Record<string, string> | undefined)?.record_id ?? '')}</td>
                        <td>{money(row.paid_to_date)}</td>
                        <td>{row.invoice_amount == null ? '—' : money(row.invoice_amount)}</td>
                        <td>{row.remaining_amount == null ? '—' : money(row.remaining_amount)}</td>
                        <td>{String(row.status ?? '')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {(selected.result.itc_reversals?.length ?? 0) > 0 && (
            <section className="recon-section">
              <h3>Partial and excess ITC reversals <span>{selected.result.itc_reversals?.length}</span></h3>
              <div className="recon-table-wrap">
                <table className="recon-table">
                  <thead><tr><th>Reversal records</th><th>Invoice</th><th>Gross ITC</th><th>Reversed</th><th>Net ITC</th><th>Excess</th><th>Status</th></tr></thead>
                  <tbody>
                    {(selected.result.itc_reversals ?? []).map((row, index) => (
                      <tr key={`rev-${index}`}>
                        <td>{Array.isArray(row.reversal_record_ids) ? (row.reversal_record_ids as string[]).join(', ') : String((row.reversal as Record<string, string> | undefined)?.record_id ?? '')}</td>
                        <td>{row.invoice ? String((row.invoice as Record<string, string>).invoice_no) : 'Unlinked reversal'}</td>
                        <td>{row.gross_itc == null ? '—' : money(row.gross_itc)}</td>
                        <td>{money(row.partial_reversal)}</td>
                        <td>{row.net_itc == null ? '—' : money(row.net_itc)}</td>
                        <td>{row.excess_reversal == null ? '—' : money(row.excess_reversal)}</td>
                        <td>{String(row.status ?? '')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {(selected.result.amendments?.length ?? 0) > 0 && (
            <section className="recon-section">
              <h3>Supplier amendment lineage <span>{selected.result.amendments?.length}</span></h3>
              {selected.result.amendments?.map((row, index) => {
                const amendments = (row.amendments as Array<Record<string, unknown>> | undefined) ?? []
                return (
                  <article key={`am-${index}`} className="recon-demand">
                    <strong>{String(row.invoice_no ?? '')} · {String(row.supplier_gstin ?? '')} · lineage {row.lineage_complete ? 'complete' : 'incomplete'}</strong>
                    <div className="recon-table-wrap">
                      <table className="recon-table">
                        <thead><tr><th>Amendment</th><th>Period</th><th>Tax total</th><th>Difference from original</th></tr></thead>
                        <tbody>
                          {amendments.map((am, amIndex) => {
                            const diff = (am.difference_from_original as Record<string, string> | null) ?? null
                            return (
                              <tr key={amIndex}>
                                <td>{String((am.record as Record<string, string> | undefined)?.record_id ?? '')}</td>
                                <td>{String(am.tax_period ?? '')}</td>
                                <td>{money(am.tax_total)}</td>
                                <td>{diff ? money(diff.total_tax) : 'Original missing'}</td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  </article>
                )
              })}
            </section>
          )}

          {selected.result.demand && (
            <section className="recon-section recon-demand">
              <h3>Departmental demand analysis <span>not admitted</span></h3>
              <p className="hint">{selected.result.demand.notice}</p>
              <div className="recon-demand-grid">
                <article><span>Demand total</span><strong>₹ {money(selected.result.demand.demand_total)}</strong></article>
                <article><span>Duplicate allegation amount</span><strong>₹ {money(selected.result.demand.duplicate_allegation_amount)}</strong></article>
                <article><span>Matched to reconciled difference</span><strong>₹ {money(selected.result.demand.matched_to_reconciled_difference)}</strong></article>
                <article><span>Unmatched demand amount</span><strong>₹ {money(selected.result.demand.unmatched_demand_amount)}</strong></article>
                <article><span>Demand minus reconciled</span><strong>₹ {money(selected.result.demand.demand_minus_reconciled)}</strong></article>
                <article><span>Demand correctness determined</span><strong>No</strong></article>
              </div>
              {selected.result.demand.duplicate_lines.length > 0 && (
                <div className="recon-alert">
                  <AlertTriangle size={15} />
                  <div>
                    <strong>Duplicate allegation warning</strong>
                    {selected.result.demand.duplicate_lines.map((line) => (
                      <p key={line.kept_line_id}>
                        {line.invoice_no || 'General'}: kept {line.kept_line_id}, repeated {line.duplicate_line_ids.join(', ')} for ₹ {money(line.amount)}. Do not add repeated allegations as separate liabilities.
                      </p>
                    ))}
                  </div>
                </div>
              )}
              {selected.result.demand.unmatched_lines.length > 0 && (
                <div className="recon-table-wrap">
                  <table className="recon-table">
                    <thead><tr><th>Unmatched line</th><th>Invoice</th><th>Amount (₹)</th><th>Description</th></tr></thead>
                    <tbody>
                      {selected.result.demand.unmatched_lines.map((line) => (
                        <tr key={line.line_id}>
                          <td>{line.line_id}</td>
                          <td>{line.invoice_no || '—'}</td>
                          <td>{money(line.amount)}</td>
                          <td>{line.description || 'No description'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          <section className="recon-section">
            <h3>Staff observations and advocate review <span>{notes.length}</span></h3>
            {notes.length === 0 ? (
              <p className="hint">No observation or review is recorded for this run.</p>
            ) : (
              <ul className="recon-notes">
                {notes.map((note) => (
                  <li key={note.id} className={note.kind === 'advocate_review' ? 'advocate' : ''}>
                    <span>{note.kind === 'advocate_review' ? 'Advocate review' : 'Staff observation'} · {when(note.created_at)}</span>
                    {note.decision && <strong>{ADVOCATE_DECISIONS.find(([value]) => value === note.decision)?.[1] ?? note.decision}</strong>}
                    <p>{note.text}</p>
                  </li>
                ))}
              </ul>
            )}
            {canWrite && (
              <form className="inline-form" onSubmit={(event) => submitNote('staff_observation', event)}>
                <label>
                  Staff observation (facts, gaps, questions; never a liability admission)
                  <textarea value={observation} onChange={(event) => setObservation(event.target.value)} rows={2} minLength={10} maxLength={8000} required />
                </label>
                <button disabled={busy}>Record staff observation</button>
              </form>
            )}
            {canReview ? (
              <form className="inline-form recon-review-form" onSubmit={(event) => submitNote('advocate_review', event)}>
                <label>
                  Advocate review decision
                  <select value={reviewDecision} onChange={(event) => setReviewDecision(event.target.value)}>
                    {ADVOCATE_DECISIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label>
                  Advocate review note (required)
                  <textarea value={reviewText} onChange={(event) => setReviewText(event.target.value)} rows={2} minLength={10} maxLength={8000} required />
                </label>
                <button disabled={busy}>Record advocate review</button>
                <small>No option admits an amount as legally due. The advocate remains the final decision-maker.</small>
              </form>
            ) : (
              <p className="hint">An advocate with professional authority can record the review decision.</p>
            )}
          </section>

          <details className="recon-key">
            <summary>Evidence traceability · all {selected.result.records.length} source records</summary>
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead><tr><th>Record</th><th>Source</th><th>Period</th><th>Invoice</th><th>GSTIN</th><th>Status / reversal</th><th>Tax (₹)</th><th>Source reference</th></tr></thead>
                <tbody>
                  {selected.result.records.map((record) => (
                    <tr key={record.record_id}>
                      <td>{record.record_id}</td>
                      <td>{SOURCE_LABEL[record.source_type] ?? record.source_type}</td>
                      <td>{record.tax_period}</td>
                      <td>{record.invoice_no}</td>
                      <td>{record.supplier_gstin || '—'}</td>
                      <td>{record.document_status ?? 'active'}{(record as typeof record & { reversal_of?: string | null }).reversal_of ? ` · reversal of ${(record as typeof record & { reversal_of?: string | null }).reversal_of}` : ''}</td>
                      <td>{money(record.total_tax)}</td>
                      <td>{record.source_reference || 'No source reference recorded'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </section>
      )}
    </section>
  )
}
