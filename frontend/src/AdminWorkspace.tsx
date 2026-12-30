import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, FileUp, Globe, RefreshCw, ShieldCheck } from 'lucide-react'

import {
  fetchOfficialJudgment,
  getNimConfig,
  importJudgmentPdf,
  judgmentReviewQueue,
  reviewDecision,
  reviewLegalVersion,
  updateNimConfig,
  type JudgmentQueueEntry,
  type MatterView,
  type NimConfigView,
  type UserView,
} from './api'
import './reconciliation.css'

export function AdminWorkspace({ matter, user }: { matter: MatterView; user: UserView }) {
  const isAdmin = user.role === 'admin'
  const isReviewer = user.role === 'admin' || user.role === 'legal_reviewer'
  const [queue, setQueue] = useState<JudgmentQueueEntry[]>([])
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [uploadFile, setUploadFile] = useState<File | null>(null)
  const [upload, setUpload] = useState({
    case_name: '',
    court: '',
    bench: '',
    judgment_date: '',
    citation: '',
    jurisdiction: 'India',
    source_url: '',
  })
  const [official, setOfficial] = useState({
    url: '',
    case_name: '',
    court: '',
    bench: '',
    judgment_date: '',
    citation: '',
    jurisdiction: 'India',
  })
  const [config, setConfig] = useState<NimConfigView | null>(null)
  const [configForm, setConfigForm] = useState({
    approved_model: '',
    model_revision: '',
    capabilities: '',
    embedding_dimensions: '',
    max_prompt_tokens: '4000',
    max_output_tokens: '1000',
    max_monthly_tokens: '1000000',
    max_estimated_cost_usd: '0.00',
    rate_limit_per_minute: '20',
  })

  async function refreshQueue() {
    if (!isReviewer) return
    try {
      setQueue(await judgmentReviewQueue())
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load the judgment queue')
    }
  }

  useEffect(() => {
    let active = true
    if (isReviewer) {
      judgmentReviewQueue()
        .then((rows) => { if (active) setQueue(rows) })
        .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load the judgment queue') })
    }
    if (isAdmin) {
      getNimConfig()
        .then((loaded) => {
          if (!active) return
          setConfig(loaded)
          setConfigForm({
            approved_model: loaded.approved_model,
            model_revision: loaded.model_revision,
            capabilities: loaded.capabilities.join(', '),
            embedding_dimensions: loaded.embedding_dimensions ? String(loaded.embedding_dimensions) : '',
            max_prompt_tokens: String(loaded.max_prompt_tokens),
            max_output_tokens: String(loaded.max_output_tokens),
            max_monthly_tokens: String(loaded.max_monthly_tokens),
            max_estimated_cost_usd: loaded.max_estimated_cost_usd,
            rate_limit_per_minute: String(loaded.rate_limit_per_minute),
          })
        })
        .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load model configuration') })
    }
    return () => { active = false }
  }, [isReviewer, isAdmin])

  async function uploadJudgment(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!uploadFile) {
      setError('Choose an official judgment PDF.')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const form = new FormData()
      form.append('file', uploadFile)
      Object.entries(upload).forEach(([key, value]) => form.append(key, value))
      form.append('acquisition_method', 'manual_upload')
      const result = await importJudgmentPdf(form)
      setNotice(
        `Imported ${String(result.case_name)} with SHA-256 ${String(result.sha256).slice(0, 16)}…. Review remains pending; it is not an approved authority.`,
      )
      setUploadFile(null)
      await refreshQueue()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Judgment import failed')
    } finally {
      setBusy(false)
    }
  }

  async function fetchOfficial(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const result = await fetchOfficialJudgment({
        ...official,
        judgment_date: official.judgment_date || null,
      })
      setNotice(
        `Official download imported with SHA-256 ${String(result.sha256).slice(0, 16)}…. Review remains pending; it is not an approved authority.`,
      )
      await refreshQueue()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Official URL import failed')
    } finally {
      setBusy(false)
    }
  }

  async function decide(entry: JudgmentQueueEntry, decision: 'approved' | 'rejected') {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const note = (notes[entry.decision_id] ?? '').trim()
      if (note.length < 5) throw new Error('Record a professional reviewer note before deciding.')
      await reviewLegalVersion(entry.source_version_id, decision, entry.sha256, note, null)
      if (isAdmin) {
        await reviewDecision(entry.decision_id, { decision, note })
      }
      setNotice(
        isAdmin
          ? `Decision recorded: ${decision}. The reviewer note and provenance are preserved.`
          : `Source version review recorded as ${decision}. Final decision approval requires the administrator role.`,
      )
      await refreshQueue()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the review decision')
    } finally {
      setBusy(false)
    }
  }

  async function saveConfig(enabled?: boolean) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const payload: Record<string, unknown> = {
        approved_model: configForm.approved_model.trim(),
        model_revision: configForm.model_revision.trim(),
        capabilities: configForm.capabilities.split(',').map((item) => item.trim()).filter(Boolean),
        max_prompt_tokens: Number(configForm.max_prompt_tokens),
        max_output_tokens: Number(configForm.max_output_tokens),
        max_monthly_tokens: Number(configForm.max_monthly_tokens),
        max_estimated_cost_usd: configForm.max_estimated_cost_usd,
        rate_limit_per_minute: Number(configForm.rate_limit_per_minute),
      }
      if (configForm.embedding_dimensions.trim()) {
        payload.embedding_dimensions = Number(configForm.embedding_dimensions)
      }
      if (enabled !== undefined) payload.enabled = enabled
      const saved = await updateNimConfig(payload)
      setConfig(saved)
      setNotice(saved.enabled ? 'Live inference enabled for the approved configuration.' : 'Model configuration saved. Live inference is not active.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not update model configuration')
    } finally {
      setBusy(false)
    }
  }

  async function emergencyDisable() {
    setBusy(true)
    setError(null)
    try {
      const saved = await updateNimConfig({ emergency_disable: true })
      setConfig(saved)
      setNotice('Emergency disablement is active. Live inference is off.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not disable the provider')
    } finally {
      setBusy(false)
    }
  }

  if (!isReviewer && !isAdmin) {
    return (
      <section className="recon-workspace">
        <div className="error-state" role="alert">
          <strong>Restricted</strong>
          <p>Judicial knowledge import and model configuration need a legal reviewer or admin role.</p>
        </div>
      </section>
    )
  }

  return (
    <section className="recon-workspace" aria-label="Administration workspace">
      <header className="recon-head">
        <div>
          <span className="eyebrow"><ShieldCheck size={14} /> Governed knowledge and model administration</span>
          <h1>Administration workspace</h1>
          <p>
            Import authentic official judgment PDFs into a mandatory review queue. Nothing imported becomes
            an approved legal authority automatically. API keys stay server-side and are never returned here.
          </p>
        </div>
      </header>

      {error && <div className="error-state" role="alert"><strong>Check the input</strong><p>{error}</p></div>}
      {notice && <div className="recon-notice" role="status"><CheckCircle2 size={15} /> {notice}</div>}

      <div className="recon-grid">
        <section className="panel recon-input">
          <h2><FileUp size={16} /> Manual judgment PDF upload</h2>
          <form className="stack-form" onSubmit={uploadJudgment}>
            <div className="form-row">
              <label>Case name<input value={upload.case_name} onChange={(event) => setUpload({ ...upload, case_name: event.target.value })} required minLength={3} /></label>
              <label>Court<input value={upload.court} onChange={(event) => setUpload({ ...upload, court: event.target.value })} required minLength={2} /></label>
            </div>
            <div className="form-row">
              <label>Bench<input value={upload.bench} onChange={(event) => setUpload({ ...upload, bench: event.target.value })} /></label>
              <label>Judgment date<input type="date" value={upload.judgment_date} onChange={(event) => setUpload({ ...upload, judgment_date: event.target.value })} /></label>
              <label>Citation<input value={upload.citation} onChange={(event) => setUpload({ ...upload, citation: event.target.value })} /></label>
            </div>
            <div className="form-row">
              <label>Jurisdiction<input value={upload.jurisdiction} onChange={(event) => setUpload({ ...upload, jurisdiction: event.target.value })} /></label>
              <label>Official source URL (optional)<input value={upload.source_url} onChange={(event) => setUpload({ ...upload, source_url: event.target.value })} placeholder="https://www.allahabadhighcourt.in/..." /></label>
            </div>
            <label>Original judgment PDF<input type="file" accept="application/pdf" onChange={(event) => setUploadFile(event.target.files?.[0] ?? null)} required /></label>
            <button type="submit" disabled={busy || !uploadFile}><FileUp size={14} /> Import PDF to review queue</button>
            <small>The pipeline checks the PDF, computes SHA-256, refuses duplicates, stores the original and keeps review pending. Scanned PDFs without text need manual OCR review.</small>
          </form>
        </section>

        <section className="panel recon-input">
          <h2><Globe size={16} /> Authorized official URL import</h2>
          <form className="stack-form" onSubmit={fetchOfficial}>
            <div className="form-row">
              <label>Official URL<input value={official.url} onChange={(event) => setOfficial({ ...official, url: event.target.value })} placeholder="https://www.allahabadhighcourt.in/..." required minLength={10} /></label>
              <label>Case name<input value={official.case_name} onChange={(event) => setOfficial({ ...official, case_name: event.target.value })} required minLength={3} /></label>
            </div>
            <div className="form-row">
              <label>Court<input value={official.court} onChange={(event) => setOfficial({ ...official, court: event.target.value })} required /></label>
              <label>Bench<input value={official.bench} onChange={(event) => setOfficial({ ...official, bench: event.target.value })} /></label>
              <label>Judgment date<input type="date" value={official.judgment_date} onChange={(event) => setOfficial({ ...official, judgment_date: event.target.value })} /></label>
            </div>
            <div className="form-row">
              <label>Citation<input value={official.citation} onChange={(event) => setOfficial({ ...official, citation: event.target.value })} /></label>
              <label>Jurisdiction<input value={official.jurisdiction} onChange={(event) => setOfficial({ ...official, jurisdiction: event.target.value })} /></label>
            </div>
            <button type="submit" disabled={busy}><Globe size={14} /> Fetch and import official PDF</button>
            <small>HTTPS official allowlist only. Hostnames are resolved and non-public addresses are blocked to prevent SSRF. Manual PDF upload remains the fallback.</small>
          </form>
        </section>
      </div>

      <section className="recon-section">
        <h2><RefreshCw size={16} /> Judgment review queue <span>{queue.length}</span></h2>
        {queue.length === 0 ? (
          <p className="hint">No judgment is pending review. Imported judgments stay here until a reviewer decides.</p>
        ) : (
          queue.map((entry) => (
            <article key={entry.decision_id} className="recon-demand">
              <h3>{entry.case_name} <span>{entry.review_state}</span></h3>
              <p className="hint">{entry.court} · {entry.bench || 'Bench not recorded'} · {entry.judgment_date ?? 'Date not recorded'} · {entry.citation || 'Citation not recorded'}</p>
              <div className="recon-demand-grid">
                <article><span>SHA-256</span><strong><code>{entry.sha256.slice(0, 20)}…</code></strong></article>
                <article><span>Acquisition</span><strong>{entry.acquisition_method}</strong></article>
                <article><span>Paragraphs</span><strong>{entry.paragraph_count}</strong></article>
                <article><span>Suggested provisions</span><strong>{entry.statutory_provisions.join('; ') || 'None recognised'}</strong></article>
                <article><span>Suggested topics</span><strong>{entry.topic_candidates.join(', ') || 'None'}</strong></article>
                <article><span>Source URL</span><strong>{entry.source_url || 'Manual upload'}</strong></article>
              </div>
              <p>
                <a href={`/api/v1/legal/versions/${entry.source_version_id}/source`} target="_blank" rel="noreferrer">
                  Inspect original document
                </a>
              </p>
              <div className="form-row">
                <label>Reviewer note (required before acceptance or rejection)
                  <textarea value={notes[entry.decision_id] ?? ''} onChange={(event) => setNotes({ ...notes, [entry.decision_id]: event.target.value })} rows={2} minLength={5} />
                </label>
              </div>
              <div className="recon-run-row">
                <button type="button" className="recon-primary" disabled={busy} onClick={() => decide(entry, 'approved')}><CheckCircle2 size={14} /> Accept as reviewed authority</button>
                <button type="button" className="recon-secondary" disabled={busy} onClick={() => decide(entry, 'rejected')}><AlertTriangle size={14} /> Reject</button>
              </div>
              {!isAdmin && <small>Acceptance of the source version is recorded, but final precedent approval requires the administrator role.</small>}
            </article>
          ))
        )}
      </section>

      {isAdmin && (
        <section className="recon-section">
          <h2>NVIDIA NIM model configuration and health</h2>
          {!config ? (
            <p className="hint">Loading configuration…</p>
          ) : (
            <>
              <div className="recon-demand-grid">
                <article><span>Provider</span><strong>{config.provider}</strong></article>
                <article><span>Live inference enabled</span><strong>{config.enabled ? 'Yes' : 'No'}</strong></article>
                <article><span>Emergency disabled</span><strong>{config.emergency_disabled ? 'Yes' : 'No'}</strong></article>
                <article><span>API key configured (server-side)</span><strong>{config.api_key_configured ? 'Yes' : 'No'}</strong></article>
                <article><span>API key returned to UI</span><strong>{config.api_key_returned ? 'Yes' : 'No'}</strong></article>
                <article><span>Catalog verification</span><strong>{String(config.health.catalog_verified ?? false)}</strong></article>
                <article><span>Model approved in registry</span><strong>{String(config.health.model_approved ?? false)}</strong></article>
              </div>
              <p className="hint">{config.notice}</p>
              <div className="stack-form">
                <div className="form-row">
                  <label>Approved model identity<input value={configForm.approved_model} onChange={(event) => setConfigForm({ ...configForm, approved_model: event.target.value })} /></label>
                  <label>Model revision<input value={configForm.model_revision} onChange={(event) => setConfigForm({ ...configForm, model_revision: event.target.value })} /></label>
                </div>
                <div className="form-row">
                  <label>Capabilities (comma separated)<input value={configForm.capabilities} onChange={(event) => setConfigForm({ ...configForm, capabilities: event.target.value })} placeholder="structured_extraction, embeddings" /></label>
                  <label>Embedding dimensions<input value={configForm.embedding_dimensions} onChange={(event) => setConfigForm({ ...configForm, embedding_dimensions: event.target.value })} inputMode="numeric" /></label>
                </div>
                <div className="form-row">
                  <label>Max prompt tokens<input value={configForm.max_prompt_tokens} onChange={(event) => setConfigForm({ ...configForm, max_prompt_tokens: event.target.value })} inputMode="numeric" /></label>
                  <label>Max output tokens<input value={configForm.max_output_tokens} onChange={(event) => setConfigForm({ ...configForm, max_output_tokens: event.target.value })} inputMode="numeric" /></label>
                  <label>Max monthly tokens<input value={configForm.max_monthly_tokens} onChange={(event) => setConfigForm({ ...configForm, max_monthly_tokens: event.target.value })} inputMode="numeric" /></label>
                </div>
                <div className="form-row">
                  <label>Max estimated cost (USD)<input value={configForm.max_estimated_cost_usd} onChange={(event) => setConfigForm({ ...configForm, max_estimated_cost_usd: event.target.value })} inputMode="decimal" /></label>
                  <label>Rate limit per minute<input value={configForm.rate_limit_per_minute} onChange={(event) => setConfigForm({ ...configForm, rate_limit_per_minute: event.target.value })} inputMode="numeric" /></label>
                </div>
                <div className="recon-run-row">
                  <button type="button" className="recon-primary" disabled={busy} onClick={() => saveConfig(undefined)}>Save configuration</button>
                  <button type="button" className="recon-secondary" disabled={busy} onClick={() => saveConfig(true)}>Request live enablement</button>
                  <button type="button" className="recon-secondary" disabled={busy} onClick={emergencyDisable}>Emergency disable</button>
                </div>
                <small>Enabling fails unless a server-side key exists, the model is approved in the server registry, the revision is recorded and emergency disablement is off.</small>
              </div>
            </>
          )}
        </section>
      )}
      <p className="hint">Matter context: {matter.reference}. Judgment import is global knowledge and is limited to reviewer/admin roles.</p>
    </section>
  )
}
