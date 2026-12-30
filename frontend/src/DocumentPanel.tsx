import { type FormEvent, useEffect, useState } from 'react'
import { Check, ChevronLeft, Download, FileText, History, ShieldAlert, Upload, X } from 'lucide-react'

import {
  documentPages,
  documentTimeline,
  getDocument,
  listDocuments,
  recordApproval,
  uploadDocument,
  uploadVersion,
  versionContentUrl,
  versionProcessing,
  type DocumentPageView,
  type DocumentTimelineEvent,
  type DocumentView,
  type MatterView,
  type ProcessingView,
} from './api'
import './documents.css'

function message(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function latestVersion(document: DocumentView) {
  return document.versions[document.versions.length - 1]
}

export function DocumentPanel({
  matter,
  currentUserId,
}: {
  matter: MatterView
  currentUserId: string
}) {
  const [documents, setDocuments] = useState<DocumentView[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [selected, setSelected] = useState<DocumentView | null>(null)
  const [events, setEvents] = useState<DocumentTimelineEvent[] | null>(null)
  const [timelineNotice, setTimelineNotice] = useState<string | null>(null)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [decisionError, setDecisionError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [pages, setPages] = useState<DocumentPageView[]>([])
  const [title, setTitle] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [versionFile, setVersionFile] = useState<File | null>(null)
  const [versionUploading, setVersionUploading] = useState(false)
  const [versionError, setVersionError] = useState<string | null>(null)
  const [jobStatus, setJobStatus] = useState<ProcessingView | null>(null)
  const [jobNotice, setJobNotice] = useState<string | null>(null)
  const [pollTick, setPollTick] = useState(0)

  // The panel is keyed by matter id, so it remounts with fresh state per matter.
  useEffect(() => {
    let active = true
    listDocuments(matter.id)
      .then((loaded) => {
        if (active) setDocuments(loaded)
      })
      .catch((caught: unknown) => {
        if (active) setListError(message(caught, 'Document list is unavailable'))
      })
    return () => {
      active = false
    }
  }, [matter.id])

  async function open(documentId: string) {
    setBusy(true)
    setDetailError(null)
    setTimelineNotice(null)
    setEvents(null)
    setPages([])
    setNote('')
    setDecisionError(null)
    setJobStatus(null)
    setJobNotice(null)
    let detail: DocumentView
    try {
      detail = await getDocument(matter.id, documentId)
      setSelected(detail)
    } catch (caught) {
      setDetailError(message(caught, 'Document detail is unavailable'))
      setBusy(false)
      return
    }
    try {
      setEvents(await documentTimeline(matter.id, documentId))
    } catch {
      setTimelineNotice('Audit history is restricted for your matter role.')
    }
    const latest = detail.versions[detail.versions.length - 1]
    if (latest && latest.processing_state === 'available') {
      try {
        setPages(await documentPages(matter.id, documentId, latest.id))
      } catch {
        setPages([])
      }
    }
    setBusy(false)
  }

  async function submitVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || !versionFile || versionUploading) return
    const form = event.currentTarget
    setVersionUploading(true)
    setVersionError(null)
    try {
      await uploadVersion(matter.id, selected.id, versionFile)
      setVersionFile(null)
      form.reset()
      await open(selected.id)
    } catch (caught) {
      setVersionError(message(caught, 'Version upload failed'))
    } finally {
      setVersionUploading(false)
    }
  }

  async function submitUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!file || title.trim().length === 0 || uploading) return
    const form = event.currentTarget
    setUploading(true)
    setUploadError(null)
    try {
      const created = await uploadDocument(matter.id, title.trim(), file)
      setDocuments((current) => (current ? [created, ...current] : [created]))
      setTitle('')
      setFile(null)
      form.reset()
      await open(created.id)
    } catch (caught) {
      setUploadError(message(caught, 'Upload failed'))
    } finally {
      setUploading(false)
    }
  }

  const latest = selected ? latestVersion(selected) : undefined
  const latestId = latest?.id
  const latestState = latest?.processing_state

  useEffect(() => {
    if (!selected || !latestId || !latestState) return
    if (latestState !== 'quarantined' && latestState !== 'pending') return
    let active = true
    const timer = window.setTimeout(() => {
      versionProcessing(matter.id, selected.id, latestId)
        .then(async (job) => {
          if (!active) return
          setJobStatus(job)
          setJobNotice(null)
          if (job.state === 'succeeded' || job.state === 'failed') {
            await open(selected.id)
          } else {
            setPollTick((tick) => tick + 1)
          }
        })
        .catch(() => {
          if (active) setJobNotice('Processing status is unavailable. Refresh to retry.')
        })
    }, 2000)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
    // open is stable enough for this refresh; the values below decide when to poll.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matter.id, selected?.id, latestId, latestState, pollTick])

  const reviewHistory = selected
    ? selected.versions.flatMap((version) =>
        version.approvals.map((approval) => ({ ...approval, version: version.version_number })),
      )
    : []
  const canWrite = matter.matter_role === 'owner' || matter.matter_role === 'contributor'
  const canReview =
    selected !== null &&
    latest !== undefined &&
    latest.processing_state === 'available' &&
    (matter.matter_role === 'owner' || matter.matter_role === 'reviewer') &&
    latest.uploaded_by_id !== currentUserId &&
    !latest.approvals.some((item) => item.approver_user_id === currentUserId)

  async function decide(decision: 'approved' | 'rejected') {
    if (!selected || !latest || saving) return
    setSaving(true)
    setDecisionError(null)
    try {
      await recordApproval(matter.id, selected.id, latest.id, decision, note.trim() || null)
      const refreshed = await getDocument(matter.id, selected.id)
      setSelected(refreshed)
      setDocuments((current) =>
        current ? current.map((item) => (item.id === refreshed.id ? refreshed : item)) : current,
      )
      setNote('')
      try {
        setEvents(await documentTimeline(matter.id, selected.id))
      } catch {
        setTimelineNotice('Audit history is restricted for your matter role.')
      }
    } catch (caught) {
      setDecisionError(message(caught, 'Review decision was not recorded'))
    } finally {
      setSaving(false)
    }
  }

  if (selected) {
    return (
      <section className="workspace documents" aria-label="Document detail">
        <button className="back-link" onClick={() => setSelected(null)}>
          <ChevronLeft size={16} />
          All documents
        </button>
        <div className="intro compact">
          <span className="eyebrow">
            <FileText size={14} />
            Document detail
          </span>
          <h1>{selected.title}</h1>
          <p>
            Immutable version history with recorded hashes. {selected.versions.length} version
            {selected.versions.length === 1 ? '' : 's'} on record.
          </p>
          <span className={`state state-${selected.approval_state}`}>
            {selected.approval_state}
          </span>
        </div>

        <section className="doc-block" aria-label="Version history">
          <h2>
            <History size={16} /> Version history
          </h2>
          <table className="doc-table">
            <caption className="visually-hidden">Immutable document versions</caption>
            <thead>
              <tr>
                <th scope="col">Version</th>
                <th scope="col">File</th>
                <th scope="col">Size</th>
                <th scope="col">SHA-256</th>
                <th scope="col">Processing</th>
                <th scope="col">Review</th>
              </tr>
            </thead>
            <tbody>
              {selected.versions.map((item) => (
                <tr key={item.id}>
                  <th scope="row">v{item.version_number}</th>
                  <td>
                    <span className="file-name">{item.original_filename}</span>
                    <small>{item.media_type}</small>
                  </td>
                  <td>{formatBytes(item.size_bytes)}</td>
                  <td>
                    <code>{item.sha256.slice(0, 16)}…</code>
                  </td>
                  <td>
                    <span className={`state state-${item.processing_state}`}>
                      {item.processing_state}
                    </span>
                    {item.processing_state === 'available' && (
                      <a
                        className="download-link"
                        href={versionContentUrl(selected.matter_id, selected.id, item.id)}
                        download
                      >
                        <Download size={13} /> Original
                      </a>
                    )}
                  </td>
                  <td>
                    {item.approvals.length === 0 && <span className="doc-note">Unreviewed</span>}
                    {item.approvals.map((approval) => (
                      <span
                        key={approval.id}
                        className={`state state-${approval.decision}${approval.superseded ? ' is-superseded' : ''}`}
                      >
                        {approval.decision}
                        {approval.superseded ? ' · superseded' : ''}
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {latest && (
            <p className="doc-note">
              Latest version is v{latest.version_number}. Versions are append-only; earlier
              records are never overwritten. An approval applies to one exact version and is
              superseded by a newer version.
            </p>
          )}
          {canWrite && (
            <form
              className="upload-form inline"
              onSubmit={submitVersion}
              aria-label="Upload new version"
            >
              <h3>Upload a new version</h3>
              <label htmlFor="version-file">PDF file</label>
              <input
                id="version-file"
                type="file"
                accept="application/pdf,.pdf"
                required
                onChange={(event) => setVersionFile(event.target.files?.[0] ?? null)}
              />
              <button disabled={!versionFile || versionUploading}>
                {versionUploading ? 'Uploading…' : 'Add version'}
              </button>
              {versionError && (
                <div className="error-state" role="alert">
                  <strong>Version rejected</strong>
                  <p>{versionError}</p>
                </div>
              )}
            </form>
          )}
        </section>

        {canReview && latest && (
          <section className="doc-block review-block" aria-label="Review decision">
            <h2>
              <Check size={16} /> Review v{latest.version_number}
            </h2>
            <label htmlFor="decision-note">Review note (optional)</label>
            <textarea
              id="decision-note"
              value={note}
              maxLength={2000}
              onChange={(event) => setNote(event.target.value)}
              placeholder="Record the reason for this decision…"
            />
            <div className="review-actions">
              <button onClick={() => void decide('approved')} disabled={saving}>
                <Check size={16} /> {saving ? 'Saving…' : 'Approve version'}
              </button>
              <button className="secondary" onClick={() => void decide('rejected')} disabled={saving}>
                <X size={16} /> Reject version
              </button>
            </div>
            {decisionError && (
              <div className="error-state" role="alert">
                {decisionError}
              </div>
            )}
          </section>
        )}

        <section className="doc-block" aria-label="Extracted text">
          <h2>
            <FileText size={16} /> Extracted text
          </h2>
          {latest && latest.processing_state !== 'available' && (
            <div className="notice" role="status">
              <ShieldAlert size={16} />
              {latest.processing_state === 'rejected'
                ? 'This file is quarantined. Scanning or text extraction failed.'
                : 'This file is still in quarantine. Background scanning and extraction are in progress.'}
            </div>
          )}
          {jobStatus && (
            <p className="doc-note">
              Processing attempt {jobStatus.attempts} of {jobStatus.max_attempts}.
              {jobStatus.last_error ? ` ${jobStatus.last_error}` : ''}
            </p>
          )}
          {jobNotice && (
            <div className="notice" role="status">
              <ShieldAlert size={16} />
              {jobNotice}
            </div>
          )}
          {latest && latest.processing_state === 'available' && pages.length === 0 && (
            <p className="doc-note">No extracted pages are available for this version.</p>
          )}
          {latest && latest.processing_state === 'available' && pages.length > 0 && (
            <ol className="page-list">
              {pages.map((page) => (
                <li key={page.page_number}>
                  <strong>Page {page.page_number}</strong>
                  <small>
                    {page.char_count} characters ·{' '}
                    {page.extraction_method === 'ocr'
                      ? `OCR${page.ocr_confidence == null ? '' : ` ${page.ocr_confidence}% confidence`}`
                      : 'PDF text layer'}
                  </small>
                  {page.uncertain && (
                    <span className="state state-quarantined">OCR uncertain · unverified</span>
                  )}
                  <p>{page.text || 'No machine-readable text on this page.'}</p>
                </li>
              ))}
            </ol>
          )}
        </section>

        {reviewHistory.length > 0 && (
          <section className="doc-block" aria-label="Professional review">
            <h2>
              <Check size={16} /> Professional review
            </h2>
            <ul className="timeline">
              {reviewHistory.map((approval) => (
                <li key={approval.id}>
                  <strong>
                    v{approval.version} {approval.decision}
                    {approval.superseded ? ' (superseded)' : ''}
                  </strong>
                  {approval.note && <span>{approval.note}</span>}
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="doc-block" aria-label="Audit timeline">
          <h2>
            <History size={16} /> Audit timeline
          </h2>
          {timelineNotice && (
            <div className="notice" role="status">
              <ShieldAlert size={16} />
              {timelineNotice}
            </div>
          )}
          {!timelineNotice && events === null && (
            <div className="loading-state" role="status">
              Loading audit events…
            </div>
          )}
          {!timelineNotice && events !== null && events.length === 0 && (
            <p className="doc-note">No audit events are recorded for this document.</p>
          )}
          {!timelineNotice && events !== null && events.length > 0 && (
            <ol className="timeline">
              {events.map((event) => (
                <li key={event.id}>
                  <strong>{event.event_type}</strong>
                  <span>
                    {Object.entries(event.detail)
                      .map(([key, value]) => `${key}: ${value}`)
                      .join(' · ')}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </section>
    )
  }

  return (
    <section className="workspace documents" aria-label="Matter documents">
      <div className="intro compact">
        <span className="eyebrow">
          <FileText size={14} />
          Document intelligence
        </span>
        <h1>
          Every version stays
          <br />
          <em>on the record.</em>
        </h1>
        <p>
          Documents are scoped to this matter. The server checks your matter role on each request.
        </p>
      </div>

      {canWrite && (
        <form className="upload-form" onSubmit={submitUpload} aria-label="Upload document">
          <h2>
            <Upload size={16} /> Upload a PDF
          </h2>
          <label htmlFor="upload-title">Document title</label>
          <input
            id="upload-title"
            value={title}
            maxLength={240}
            required
            onChange={(event) => setTitle(event.target.value)}
            placeholder="ASMT-10 for FY 2023-24"
          />
          <label htmlFor="upload-file">PDF file</label>
          <input
            id="upload-file"
            type="file"
            accept="application/pdf,.pdf"
            required
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
          <small>
            The server hashes the file and holds it in quarantine. A background worker scans
            and extracts it before it becomes available. Original files are never changed.
          </small>
          <button disabled={!file || title.trim().length === 0 || uploading}>
            {uploading ? 'Uploading…' : 'Upload document'}
          </button>
          {uploadError && (
            <div className="error-state" role="alert">
              <strong>Upload rejected</strong>
              <p>{uploadError}</p>
            </div>
          )}
        </form>
      )}

      {listError && (
        <div className="error-state" role="alert">
          <strong>Documents unavailable</strong>
          <p>{listError}</p>
        </div>
      )}
      {!listError && documents === null && (
        <div className="loading-state" role="status">
          Loading documents…
        </div>
      )}
      {!listError && documents !== null && documents.length === 0 && (
        <div className="empty-state">
          No documents are recorded for this matter yet. Upload a PDF above to start the record.
        </div>
      )}
      {!listError && documents !== null && documents.length > 0 && (
        <ul className="doc-list">
          {documents.map((document) => {
            const version = latestVersion(document)
            return (
              <li key={document.id}>
                <button
                  onClick={() => {
                    void open(document.id)
                  }}
                  disabled={busy}
                >
                  <span className="doc-list-head">
                    <FileText size={18} />
                    <strong>{document.title}</strong>
                    {version && (
                      <span className={`state state-${version.processing_state}`}>
                        {version.processing_state}
                      </span>
                    )}
                  </span>
                  {version && (
                    <span className="doc-meta">
                      {version.original_filename} · v{version.version_number} ·{' '}
                      {formatBytes(version.size_bytes)}
                    </span>
                  )}
                  <small>
                    Open document · {document.versions.length} version
                    {document.versions.length === 1 ? '' : 's'} · {document.approval_state}
                  </small>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {detailError && (
        <div className="error-state" role="alert">
          <strong>Document unavailable</strong>
          <p>{detailError}</p>
        </div>
      )}
    </section>
  )
}
