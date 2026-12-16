import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Download, FileUp, Plus, RefreshCw, Search } from 'lucide-react'

import {
  addIncomeTaxNote,
  confirmFinancialImport,
  createIncomeTaxRun,
  listIncomeTaxNotes,
  listIncomeTaxRuns,
  listIncomeTaxScenarios,
  previewFinancialImport,
  type ImportPreview,
  type IncomeTaxNoteView,
  type IncomeTaxRunView,
  type IncomeTaxScenario,
  type MatterView,
  type UserView,
} from './api'
import './reconciliation.css'

const CLASSIFICATIONS = [
  ['business_receipts', 'Business receipts'],
  ['loans', 'Loan receipts'],
  ['loan_repayments', 'Loan repayments'],
  ['own_account_transfers', 'Own-account transfers'],
  ['refunds', 'Refunds'],
  ['reversals', 'Reversals'],
  ['capital_contributions', 'Capital receipts'],
  ['advances', 'Advances received'],
  ['returned_advances', 'Returned advances'],
  ['investments', 'Investments'],
  ['interest_receipts', 'Interest receipts'],
  ['unexplained_transaction', 'Unexplained transaction'],
  ['unclassified', 'Unclassified'],
] as const

type TxnRow = Record<string, string>

const DEFAULT_MAPPING = JSON.stringify(
  {
    transaction_date: 'Date',
    narration: 'Narration',
    debit: 'Debit',
    credit: 'Credit',
    account_identity: 'Account',
    transaction_reference: 'Reference',
  },
  null,
  2,
)

function money(value: unknown): string {
  const number = Number(value ?? 0)
  if (!Number.isFinite(number)) return String(value ?? '')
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

function downloadCsv(run: IncomeTaxRunView, notes: IncomeTaxNoteView[]) {
  const result = run.result
  const rows: Array<Array<string>> = [
    ['BlackCoat Income Tax bank-credit investigation report'],
    ['Run id', run.id],
    ['Financial year', run.financial_year],
    ['Assessment year', run.assessment_year],
    ['Notice', String(result.review_gate.reason)],
    ['Taxability determined', 'No'],
    ['Liability admitted', 'No'],
    [],
    ['Summary (amounts are accounting classifications, not taxability findings)'],
    ...Object.entries(result.summary).map(([key, value]) => [key, String(value)]),
    [],
    ['Day book'],
    [
      'Transaction',
      'Date',
      'Account',
      'Counterparty',
      'Original narration',
      'Proposed narration',
      'Debit',
      'Credit',
      'Candidate classification',
      'Verified classification',
      'Verification status',
      'Evidence',
      'Own-account pair',
      'Explained for taxation',
    ],
    ...result.day_book.map((row) => [
      String(row.transaction_id ?? ''),
      String(row.transaction_date ?? ''),
      String(row.account_identity ?? ''),
      String(row.counterparty ?? ''),
      String(row.original_narration ?? ''),
      String(row.proposed_narration ?? ''),
      String(row.debit ?? ''),
      String(row.credit ?? ''),
      String(row.candidate_classification ?? ''),
      String(row.verified_classification ?? ''),
      String(row.verification_status ?? ''),
      String(row.supporting_evidence ?? ''),
      String(row.own_account_transfer_pair_id ?? ''),
      'No',
    ]),
    [],
    ['Bank reconciliation statement'],
    [
      'Account',
      'Opening',
      'Credits',
      'Debits',
      'Expected closing',
      'Declared closing',
      'Difference',
      'Status',
      'Missing periods',
    ],
    ...result.bank_reconciliation_statement.map((row) => [
      String(row.account_identity ?? ''),
      String(row.opening_balance ?? ''),
      String(row.total_credits ?? ''),
      String(row.total_debits ?? ''),
      String(row.expected_closing_balance ?? ''),
      String(row.declared_closing_balance ?? ''),
      String(row.balance_difference ?? ''),
      String(row.status ?? ''),
      Array.isArray(row.missing_periods) ? row.missing_periods.join(' / ') : '',
    ]),
    [],
    ['Receipt classification'],
    ['Classification', 'Count', 'Total credit', 'Total debit', 'Review required'],
    ...result.receipt_classification_report.map((row) => [
      String(row.classification),
      String(row.transaction_count),
      String(row.total_credit),
      String(row.total_debit),
      String(row.professional_review_required),
    ]),
    [],
    ['Unexplained credits'],
    ['Transaction', 'Date', 'Credit', 'Narration', 'Reason'],
    ...result.unexplained_transaction_report.map((row) => [
      String(row.transaction_id ?? ''),
      String(row.transaction_date ?? ''),
      String(row.credit ?? ''),
      String(row.narration ?? ''),
      String(row.reason_unresolved ?? ''),
    ]),
    [],
    ['Missing evidence and questions'],
    ['Transaction', 'Issue', 'Detail'],
    ...result.missing_evidence_checklist.map((row) => [
      String(row.transaction_id ?? 'General'),
      row.issue,
      row.detail,
    ]),
    ...result.client_clarification_questions.map((question) => ['Question', question, '']),
    [],
    ['Staff observations and advocate corrections'],
    ['Kind', 'Transaction', 'Decision', 'Created at', 'Text'],
    ...notes.map((note) => [
      note.kind,
      note.transaction_id ?? '',
      note.decision ?? '',
      note.created_at,
      note.text,
    ]),
  ]
  const csv = rows
    .map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(','))
    .join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `blackcoat-income-tax-${run.id.slice(0, 8)}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

export function IncomeTaxWorkspace({ matter, user }: { matter: MatterView; user: UserView }) {
  const [runs, setRuns] = useState<IncomeTaxRunView[]>([])
  const [selected, setSelected] = useState<IncomeTaxRunView | null>(null)
  const [notes, setNotes] = useState<IncomeTaxNoteView[]>([])
  const [scenarios, setScenarios] = useState<IncomeTaxScenario[]>([])
  const [transactions, setTransactions] = useState<TxnRow[]>([])
  const [statements, setStatements] = useState<Array<Record<string, unknown>>>([])
  const [taxpayerLabel, setTaxpayerLabel] = useState('Synthetic taxpayer')
  const [financialYear, setFinancialYear] = useState('2024-25')
  const [assessmentYear, setAssessmentYear] = useState('2025-26')
  const [declaredIncome, setDeclaredIncome] = useState('800000.00')
  const [inspectId, setInspectId] = useState<string | null>(null)
  const [noteKind, setNoteKind] = useState('staff_observation')
  const [noteTransaction, setNoteTransaction] = useState('')
  const [noteText, setNoteText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [importAdapter, setImportAdapter] = useState('bank_statement_csv')
  const [mappingText, setMappingText] = useState(DEFAULT_MAPPING)
  const [dateFormat, setDateFormat] = useState('%d-%m-%Y')
  const [importFile, setImportFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [txnForm, setTxnForm] = useState({
    transaction_date: '2024-05-01',
    narration: '',
    original_narration: '',
    debit: '0.00',
    credit: '0.00',
    account_identity: 'ACC-1',
    counterparty: '',
    transaction_reference: '',
    supporting_evidence: '',
    proposed_classification: 'unclassified',
    verification_status: 'unverified',
  })

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canCorrect =
    (role === 'owner' || role === 'reviewer') &&
    Boolean(user.role === 'admin' || matter.professional_authority)

  useEffect(() => {
    Promise.all([listIncomeTaxRuns(matter.id), listIncomeTaxScenarios(matter.id)])
      .then(([loadedRuns, loadedScenarios]) => {
        setRuns(loadedRuns)
        setScenarios(loadedScenarios)
        if (loadedRuns.length > 0) setSelected(loadedRuns[loadedRuns.length - 1])
      })
      .catch((caught) =>
        setError(caught instanceof Error ? caught.message : 'Could not load Income Tax workspace'),
      )
  }, [matter.id])

  useEffect(() => {
    if (!selected) return
    listIncomeTaxNotes(matter.id, selected.id)
      .then(setNotes)
      .catch((caught) =>
        setError(caught instanceof Error ? caught.message : 'Could not load run notes'),
      )
  }, [matter.id, selected])

  function loadScenario(scenario: IncomeTaxScenario) {
    setError(null)
    setTaxpayerLabel(scenario.taxpayer_label)
    setFinancialYear(scenario.financial_year)
    setAssessmentYear(scenario.assessment_year ?? '')
    setDeclaredIncome(scenario.declared_income)
    setTransactions(
      scenario.bank_transactions.map((row) =>
        Object.fromEntries(Object.entries(row).map(([key, value]) => [key, value ?? ''])),
      ),
    )
    setStatements(scenario.account_statements as unknown as Array<Record<string, unknown>>)
    setNotice(
      `Loaded the synthetic scenario "${scenario.title}". The Rs 42 lakh credit difference is an investigation lead, not taxable income.`,
    )
  }

  function addTransaction(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!txnForm.narration.trim()) {
      setError('Enter the bank narration. Original narrations are never invented.')
      return
    }
    setTransactions((current) => [
      ...current,
      { ...txnForm, transaction_id: `T-${current.length + 1}-${Date.now().toString().slice(-4)}` },
    ])
    setTxnForm((current) => ({ ...current, narration: '', original_narration: '', debit: '0.00', credit: '0.00' }))
    setNotice('Normalized transaction added to the working set. Nothing is saved until you run the investigation.')
  }

  async function runPreview() {
    setBusy(true)
    setError(null)
    setPreview(null)
    try {
      if (!importFile) throw new Error('Choose an import file first.')
      const form = new FormData()
      form.append('file', importFile)
      form.append('adapter', importAdapter)
      form.append('column_mapping', mappingText)
      form.append('date_format', dateFormat)
      const result = await previewFinancialImport(matter.id, form)
      setPreview(result)
      setNotice(
        `Preview ready: ${result.accepted_count} accepted, ${result.rejected_count} rejected, ${result.duplicate_count} duplicate. Nothing is saved yet.`,
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Import preview failed')
    } finally {
      setBusy(false)
    }
  }

  async function confirmImport() {
    setBusy(true)
    setError(null)
    try {
      if (!importFile || !preview) throw new Error('Run a preview before confirming.')
      const form = new FormData()
      form.append('file', importFile)
      form.append('filename', importFile.name)
      form.append('adapter', preview.adapter)
      form.append('sha256', preview.sha256)
      form.append('column_mapping', mappingText)
      form.append('date_format', dateFormat)
      form.append('confirmed', 'true')
      const saved = await confirmFinancialImport(matter.id, form)
      const imported = saved.accepted_rows
        .map((row) => row.normalized)
        .filter((row) => Boolean(row.transaction_date))
      setTransactions((current) => [
        ...current,
        ...imported.map((row) => Object.fromEntries(Object.entries(row).map(([k, v]) => [k, String(v)]))),
      ])
      setNotice(
        `Import saved with original file (SHA-256 ${saved.sha256.slice(0, 12)}…). ${imported.length} row(s) added to the working set. Values remain candidate data until reviewed.`,
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Import confirmation failed')
    } finally {
      setBusy(false)
    }
  }

  async function runInvestigation() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      if (transactions.length === 0) throw new Error('Load the synthetic scenario, add a transaction or import a statement.')
      const payload: Record<string, unknown> = {
        taxpayer_label: taxpayerLabel,
        assessment_year: assessmentYear,
        financial_year: financialYear,
        declared_income: declaredIncome,
        bank_transactions: transactions.map((row) => {
          const clean: Record<string, unknown> = {}
          Object.entries(row).forEach(([key, value]) => {
            if (value !== '' && value !== null && value !== undefined) clean[key] = value
          })
          return clean
        }),
        account_statements: statements,
      }
      const run = await createIncomeTaxRun(matter.id, payload)
      const loaded = await listIncomeTaxRuns(matter.id)
      setRuns(loaded)
      setSelected(run)
      setInspectId(null)
      setNotice('Investigation run saved. Classification is not taxability and no amount is admitted.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Income Tax investigation failed')
    } finally {
      setBusy(false)
    }
  }

  async function submitNote(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected) return
    setBusy(true)
    setError(null)
    try {
      if (noteText.trim().length < 5) throw new Error('Write at least 5 characters.')
      const saved = await addIncomeTaxNote(matter.id, selected.id, {
        kind: noteKind,
        text: noteText.trim(),
        transaction_id: noteTransaction || null,
        decision: noteKind === 'advocate_review' ? 'correction_recorded' : null,
      })
      setNotes((current) => [...current, saved])
      setNoteText('')
      setNotice('Recorded. The advocate remains the final decision-maker.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not save the note')
    } finally {
      setBusy(false)
    }
  }

  const inspected = useMemo(() => {
    if (!selected || !inspectId) return null
    return selected.result.day_book.find((row) => row.transaction_id === inspectId) ?? null
  }, [selected, inspectId])
  const targetTransactions = useMemo(
    () => (selected?.result.day_book ?? []).map((row) => String(row.transaction_id ?? '')),
    [selected],
  )
  const transactionNotes = useMemo(
    () => notes.filter((note) => Boolean(inspectId) && note.transaction_id === inspectId),
    [notes, inspectId],
  )

  return (
    <section className="recon-workspace" aria-label="Income Tax investigation workspace">
      <header className="recon-head">
        <div>
          <span className="eyebrow"><Search size={14} /> Deterministic Income Tax bank-credit investigation</span>
          <h1>Income Tax workspace</h1>
          <p>
            Reconstruct the complete financial story before any taxability view. Bank credits, declared
            income, loans, capital, own-account transfers and unexplained receipts are kept separate.
            The narration is only a candidate classification, not the source of funds.
          </p>
        </div>
        {selected && (
          <button className="recon-secondary" onClick={() => downloadCsv(selected, notes)}>
            <Download size={15} /> Download report (CSV)
          </button>
        )}
      </header>

      {error && <div className="error-state" role="alert"><strong>Check the input</strong><p>{error}</p></div>}
      {notice && <div className="recon-notice" role="status"><AlertTriangle size={15} /> {notice}</div>}

      <div className="recon-grid">
        <section className="panel recon-input">
          <h2>Scope and normalized transactions</h2>
          <div className="form-row">
            <label>Taxpayer label<input value={taxpayerLabel} onChange={(event) => setTaxpayerLabel(event.target.value)} /></label>
            <label>Financial year
              <select value={financialYear} onChange={(event) => setFinancialYear(event.target.value)}>
                {['2022-23', '2023-24', '2024-25', '2025-26', '2026-27'].map((year) => <option key={year} value={year}>{year}</option>)}
              </select>
            </label>
            <label>Assessment year
              <select value={assessmentYear} onChange={(event) => setAssessmentYear(event.target.value)}>
                {['2023-24', '2024-25', '2025-26', '2026-27', '2027-28'].map((year) => <option key={year} value={year}>{year}</option>)}
              </select>
            </label>
            <label>Declared income (₹)<input value={declaredIncome} onChange={(event) => setDeclaredIncome(event.target.value)} inputMode="decimal" /></label>
          </div>

          <div className="recon-scenarios">
            <strong>Labelled synthetic scenario</strong>
            <div className="recon-chips">
              {scenarios.map((scenario) => (
                <button key={scenario.key} type="button" onClick={() => loadScenario(scenario)}>
                  Rs 50 lakh credits / Rs 8 lakh declared income
                </button>
              ))}
            </div>
            <small>Synthetic fixture only. The ₹42 lakh difference is an investigation lead, never established taxable income.</small>
          </div>

          <details className="recon-details" open={false}>
            <summary><FileUp size={14} /> Import bank transactions (CSV / Excel) with preview</summary>
            <div className="stack-form">
              <div className="form-row">
                <label>Adapter
                  <select value={importAdapter} onChange={(event) => setImportAdapter(event.target.value)}>
                    <option value="bank_statement_csv">Bank statement (CSV)</option>
                    <option value="bank_statement_xlsx">Bank statement (Excel .xlsx)</option>
                  </select>
                </label>
                <label>Date format<input value={dateFormat} onChange={(event) => setDateFormat(event.target.value)} /></label>
                <label>File<input type="file" accept=".csv,.xlsx" onChange={(event) => { setImportFile(event.target.files?.[0] ?? null); setPreview(null) }} /></label>
              </div>
              <label>Column mapping (JSON; required, nothing is guessed)
                <textarea rows={7} value={mappingText} onChange={(event) => setMappingText(event.target.value)} />
              </label>
              <div className="recon-run-row">
                <button type="button" onClick={runPreview} disabled={busy || !canWrite || !importFile}><FileUp size={14} /> Preview import</button>
                <button type="button" onClick={confirmImport} disabled={busy || !canWrite || !preview || !preview.ready_to_confirm}>Confirm import and preserve original</button>
              </div>
              {preview && (
                <div className="recon-table-wrap">
                  <p className="hint">{preview.note}</p>
                  <table className="recon-table">
                    <thead><tr><th>Outcome</th><th>Rows</th></tr></thead>
                    <tbody>
                      <tr><td>Accepted (not saved yet)</td><td>{preview.accepted_count}</td></tr>
                      <tr><td>Rejected with reasons</td><td>{preview.rejected_count}</td></tr>
                      <tr><td>Duplicate rows reported</td><td>{preview.duplicate_count}</td></tr>
                      <tr><td>SHA-256</td><td><code>{preview.sha256.slice(0, 16)}…</code></td></tr>
                    </tbody>
                  </table>
                  {preview.accepted_rows.slice(0, 5).map((row) => (
                    <small key={row.record_id}>Row {row.row_number}: {row.normalized.transaction_date} · {row.normalized.narration} · credit {row.normalized.credit ?? '0.00'} · debit {row.normalized.debit ?? '0.00'}</small>
                  ))}
                  {preview.rejected_rows.map((row) => (
                    <small key={row.row_number}>Rejected row {row.row_number}: {row.reason}</small>
                  ))}
                  {preview.duplicate_rows.map((row) => (
                    <small key={row.row_number}>Duplicate row {row.row_number}: {row.reason}</small>
                  ))}
                </div>
              )}
            </div>
          </details>

          <details className="recon-details" open={transactions.length === 0}>
            <summary>Add a normalized bank transaction manually</summary>
            <form className="stack-form" onSubmit={addTransaction}>
              <div className="form-row">
                <label>Date<input type="date" value={txnForm.transaction_date} onChange={(event) => setTxnForm({ ...txnForm, transaction_date: event.target.value })} required /></label>
                <label>Account<input value={txnForm.account_identity} onChange={(event) => setTxnForm({ ...txnForm, account_identity: event.target.value })} required /></label>
                <label>Counterparty<input value={txnForm.counterparty} onChange={(event) => setTxnForm({ ...txnForm, counterparty: event.target.value })} /></label>
              </div>
              <div className="form-row">
                <label>Original narration<input value={txnForm.original_narration} onChange={(event) => setTxnForm({ ...txnForm, original_narration: event.target.value })} placeholder="As printed by the bank" /></label>
                <label>Proposed narration<input value={txnForm.narration} onChange={(event) => setTxnForm({ ...txnForm, narration: event.target.value })} required /></label>
              </div>
              <div className="form-row">
                <label>Debit<input value={txnForm.debit} onChange={(event) => setTxnForm({ ...txnForm, debit: event.target.value })} inputMode="decimal" /></label>
                <label>Credit<input value={txnForm.credit} onChange={(event) => setTxnForm({ ...txnForm, credit: event.target.value })} inputMode="decimal" /></label>
                <label>Reference<input value={txnForm.transaction_reference} onChange={(event) => setTxnForm({ ...txnForm, transaction_reference: event.target.value })} /></label>
              </div>
              <div className="form-row">
                <label>Candidate classification
                  <select value={txnForm.proposed_classification} onChange={(event) => setTxnForm({ ...txnForm, proposed_classification: event.target.value })}>
                    {CLASSIFICATIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label>Supporting evidence<input value={txnForm.supporting_evidence} onChange={(event) => setTxnForm({ ...txnForm, supporting_evidence: event.target.value })} placeholder="Invoice, agreement, bank advice, page" /></label>
              </div>
              <button type="submit" disabled={!canWrite}><Plus size={14} /> Add transaction</button>
            </form>
          </details>

          <div className="recon-records-head">
            <strong>Working set ({transactions.length} transactions)</strong>
            {transactions.length > 0 && canWrite && (
              <button type="button" className="recon-link" onClick={() => { setTransactions([]); setStatements([]) }}>Clear all</button>
            )}
          </div>
          {transactions.length > 0 && (
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead><tr><th>Date</th><th>Account</th><th>Narration</th><th>Debit</th><th>Credit</th></tr></thead>
                <tbody>
                  {transactions.map((row, index) => (
                    <tr key={`${row.transaction_id ?? 'row'}-${index}`}>
                      <td>{row.transaction_date}</td>
                      <td>{row.account_identity}</td>
                      <td>{row.narration}</td>
                      <td>{money(row.debit)}</td>
                      <td>{money(row.credit)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="recon-run-row">
            <button className="recon-primary" onClick={runInvestigation} disabled={busy || !canWrite || transactions.length === 0}>
              {busy ? <RefreshCw size={15} /> : <Search size={15} />} Run Income Tax investigation
            </button>
            <small>Stored with the full input and result. Requires investigation write access.</small>
          </div>
        </section>

        <section className="panel recon-history">
          <h2>Saved investigation runs</h2>
          {runs.length === 0 ? (
            <p className="hint">No Income Tax run is stored for this matter yet.</p>
          ) : (
            <ul className="recon-run-list">
              {runs.slice().reverse().map((run) => (
                <li key={run.id}>
                  <button type="button" className={selected?.id === run.id ? 'active' : ''} onClick={() => setSelected(run)}>
                    <strong>FY {run.financial_year || '—'} · {String(run.result.summary.bank_credit_total)} credits</strong>
                    <small>{when(run.created_at)} · unexplained {String(run.result.summary.unexplained_credit_total)} (not income)</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {selected && (
        <section className="recon-result" aria-label="Income Tax investigation result">
          <div className="recon-banner" role="note">
            <AlertTriangle size={17} />
            <div>
              <strong>Human review required. Classification is not taxability.</strong>
              <p>{selected.result.review_gate.reason}</p>
            </div>
          </div>

          <div className="recon-cards">
            <article><span>Gross bank credits</span><strong>₹ {money(selected.result.summary.bank_credit_total)}</strong></article>
            <article><span>Own-account transfers (one side only)</span><strong>₹ {money(selected.result.summary.own_account_transfer_credit_total)}</strong></article>
            <article><span>External bank credits</span><strong>₹ {money(selected.result.summary.external_bank_credits)}</strong></article>
            <article><span>Business receipts (candidate/verified)</span><strong>₹ {money(selected.result.summary.business_receipts_total)}</strong></article>
            <article><span>Loan receipts</span><strong>₹ {money(selected.result.summary.loan_receipts_total)}</strong></article>
            <article><span>Capital receipts</span><strong>₹ {money(selected.result.summary.capital_receipts_total)}</strong></article>
            <article><span>Returned advances</span><strong>₹ {money(selected.result.summary.returned_advances_total)}</strong></article>
            <article><span>Refunds</span><strong>₹ {money(selected.result.summary.refund_receipts_total)}</strong></article>
            <article><span>Declared income</span><strong>₹ {money(selected.result.summary.declared_income)}</strong></article>
            <article><span>Credits over declared income · not income</span><strong>₹ {money(selected.result.summary.difference_credits_over_declared_income)}</strong></article>
            <article><span>Unexplained credits (not addition)</span><strong>₹ {money(selected.result.summary.unexplained_credit_total)}</strong></article>
            <article><span>Unresolved taxability</span><strong>₹ {money(selected.result.summary.unresolved_taxability_total)}</strong></article>
          </div>

          <section className="recon-section">
            <h3>Bank reconciliation statement <span>{selected.result.bank_reconciliation_statement.length} account(s)</span></h3>
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead>
                  <tr><th>Account</th><th>Opening</th><th>Credits</th><th>Debits</th><th>Expected closing</th><th>Declared closing</th><th>Difference</th><th>Status</th><th>Missing periods</th></tr>
                </thead>
                <tbody>
                  {selected.result.bank_reconciliation_statement.map((row) => (
                    <tr key={String(row.account_identity)}>
                      <td>{String(row.account_identity)}</td>
                      <td>{row.opening_balance === null ? 'Not supplied' : money(row.opening_balance)}</td>
                      <td>{money(row.total_credits)}</td>
                      <td>{money(row.total_debits)}</td>
                      <td>{row.expected_closing_balance === null ? '—' : money(row.expected_closing_balance)}</td>
                      <td>{row.declared_closing_balance === null ? '—' : money(row.declared_closing_balance)}</td>
                      <td>{row.balance_difference === null ? '—' : money(row.balance_difference)}</td>
                      <td>{String(row.status)}</td>
                      <td>{Array.isArray(row.missing_periods) && row.missing_periods.length > 0 ? row.missing_periods.join(' / ') : 'None'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="recon-section">
            <h3>Transaction-wise day book <span>{selected.result.day_book.length}</span></h3>
            <p className="hint">Select a row to inspect its evidence. Original and proposed narrations are kept side by side.</p>
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead>
                  <tr><th>Transaction</th><th>Date / account</th><th>Narration (original → proposed)</th><th>Debit</th><th>Credit</th><th>Candidate / verified</th><th>Status</th><th>Own-account pair</th></tr>
                </thead>
                <tbody>
                  {selected.result.day_book.map((row) => {
                    const id = String(row.transaction_id ?? '')
                    return (
                      <tr key={id} className={inspectId === id ? 'active' : ''}>
                        <td>
                          <button type="button" className="recon-link" onClick={() => setInspectId(id)}>{id}</button>
                        </td>
                        <td>{String(row.transaction_date ?? '')}<small>{String(row.account_identity ?? '')}</small></td>
                        <td>{String(row.original_narration ?? '')}<small>{String(row.proposed_narration ?? '')}</small></td>
                        <td>{money(row.debit)}</td>
                        <td>{money(row.credit)}</td>
                        <td>{String(row.candidate_classification ?? '')}<small>{row.verified_classification ? `Verified: ${String(row.verified_classification)}` : 'Candidate only'}</small></td>
                        <td>{String(row.verification_status ?? '')}<small>{row.explained_for_taxation ? '' : 'Not automatically explained for taxation'}</small></td>
                        <td>{String(row.own_account_transfer_pair_id ?? '—')}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {inspected && (
            <section className="recon-section">
              <h3>Evidence-linked transaction inspection <span>{inspectId}</span></h3>
              <div className="recon-demand-grid">
                <article><span>Counterparty</span><strong>{String(inspected.counterparty || 'Not identified')}</strong></article>
                <article><span>Reference</span><strong>{String(inspected.transaction_reference || 'Missing')}</strong></article>
                <article><span>Supporting evidence</span><strong>{String(inspected.supporting_evidence || 'Not recorded')}</strong></article>
                <article><span>Classification source</span><strong>{String(inspected.classification_source ?? '')}</strong></article>
                <article><span>Staff observation</span><strong>{String(inspected.staff_observation || 'None')}</strong></article>
                <article><span>Reviewed by</span><strong>{String(inspected.reviewed_by || 'Not reviewed')}</strong></article>
              </div>
              {transactionNotes.length > 0 && (
                <ul className="recon-notes">
                  {transactionNotes.map((note) => (
                    <li key={note.id} className={note.kind.startsWith('advocate') ? 'advocate' : ''}>
                      <span>{note.kind} · {when(note.created_at)}</span>
                      <p>{note.text}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          <section className="recon-section">
            <h3>Receipt classification report <span>{selected.result.receipt_classification_report.length}</span></h3>
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead><tr><th>Classification</th><th>Transactions</th><th>Total credit</th><th>Total debit</th><th>Verified / candidate</th><th>Review required</th></tr></thead>
                <tbody>
                  {selected.result.receipt_classification_report.map((row) => (
                    <tr key={String(row.classification)}>
                      <td>{String(row.classification)}</td>
                      <td>{String(row.transaction_count)}</td>
                      <td>{money(row.total_credit)}</td>
                      <td>{money(row.total_debit)}</td>
                      <td>{String(row.verified_transaction_count)} / {String(row.candidate_transaction_count)}</td>
                      <td>{row.professional_review_required ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="recon-section">
            <h3>Cash flow summary</h3>
            <div className="recon-table-wrap">
              <table className="recon-table">
                <thead><tr><th>Month</th><th>Inflow</th><th>Outflow</th><th>Net</th></tr></thead>
                <tbody>
                  {selected.result.cash_flow_summary.map((row) => (
                    <tr key={row.month}><td>{row.month}</td><td>{money(row.inflow)}</td><td>{money(row.outflow)}</td><td>{money(row.net)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="recon-section">
            <h3>Unexplained credit report <span>{selected.result.unexplained_transaction_report.length}</span></h3>
            {selected.result.unexplained_transaction_report.length === 0 ? (
              <p className="hint">No unexplained credit is recorded. That does not mean the other credits are taxable or explained.</p>
            ) : (
              <div className="recon-table-wrap">
                <table className="recon-table">
                  <thead><tr><th>Transaction</th><th>Date</th><th>Credit</th><th>Narration</th><th>Reason unresolved</th></tr></thead>
                  <tbody>
                    {selected.result.unexplained_transaction_report.map((row) => (
                      <tr key={String(row.transaction_id)}>
                        <td>{String(row.transaction_id)}</td>
                        <td>{String(row.transaction_date)}</td>
                        <td>{money(row.credit)}</td>
                        <td>{String(row.narration)}</td>
                        <td>{String(row.reason_unresolved)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="recon-section">
            <h3>Missing evidence, client clarification and notes</h3>
            <div className="recon-alert">
              <AlertTriangle size={15} />
              <div>
                <strong>Missing evidence checklist</strong>
                <ul>
                  {selected.result.missing_evidence_checklist.map((item, index) => (
                    <li key={`${item.transaction_id ?? 'general'}-${index}`}>
                      <b>{item.transaction_id ?? 'General'}:</b> {item.issue} — {item.detail}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
            <details className="recon-key" open>
              <summary>Client clarification questions</summary>
              <ul>
                {selected.result.client_clarification_questions.map((question) => <li key={question}>{question}</li>)}
              </ul>
            </details>
            {notes.length > 0 && (
              <ul className="recon-notes">
                {notes.map((note) => (
                  <li key={note.id} className={note.kind.startsWith('advocate') ? 'advocate' : ''}>
                    <span>{note.kind} · {note.transaction_id ?? 'General'} · {when(note.created_at)}</span>
                    {note.decision && <strong>{note.decision}</strong>}
                    <p>{note.text}</p>
                  </li>
                ))}
              </ul>
            )}
            {canWrite && (
              <form className="inline-form" onSubmit={submitNote}>
                <div className="form-row">
                  <label>Note type
                    <select value={noteKind} onChange={(event) => setNoteKind(event.target.value)}>
                      <option value="staff_observation">Staff observation</option>
                      {canCorrect && <option value="advocate_correction">Advocate correction</option>}
                      {canCorrect && <option value="advocate_review">Advocate review</option>}
                    </select>
                  </label>
                  <label>Transaction (optional)
                    <select value={noteTransaction} onChange={(event) => setNoteTransaction(event.target.value)}>
                      <option value="">General / run level</option>
                      {targetTransactions.map((id) => <option key={id} value={id}>{id}</option>)}
                    </select>
                  </label>
                </div>
                <label>Observation or correction (facts, evidence and reasons; no automatic taxability conclusion)
                  <textarea value={noteText} onChange={(event) => setNoteText(event.target.value)} rows={2} minLength={5} maxLength={8000} required />
                </label>
                <button disabled={busy}>Record note</button>
                {!canCorrect && <small>An advocate with professional authority can record corrections and reviews.</small>}
              </form>
            )}
          </section>
        </section>
      )}
    </section>
  )
}
