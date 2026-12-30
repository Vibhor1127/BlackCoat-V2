import { useEffect, useState, type ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldAlert } from 'lucide-react'

import {
  getCaseBrief,
  getMatterUnderstanding,
  getProcessingManifest,
  type CaseBriefView,
  type MatterUnderstandingView,
  type MatterView,
  type ProcessingManifestView,
  type UserView,
} from './api'
import './brief-appeal.css'

function labelFromKey(key: string): string {
  return key
    .replace(/^\d+_/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function renderValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  if (Array.isArray(value)) {
    if (value.length === 0) return 'None recorded.'
    return (
      <ul className="mb-list">
        {value.map((item, index) => (
          <li key={index}>{renderValue(item)}</li>
        ))}
      </ul>
    )
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    if (entries.length === 0) return 'None recorded.'
    return (
      <dl className="mb-kv">
        {entries.map(([key, nested]) => (
          <div key={key}>
            <dt>{labelFromKey(key)}</dt>
            <dd>{renderValue(nested)}</dd>
          </div>
        ))}
      </dl>
    )
  }
  return String(value)
}

const DETAIL_SECTIONS: Array<[string, string]> = [
  ['proceedings', 'Notice and proceeding classification'],
  ['allegations', 'Departmental allegations'],
  ['taxpayer_position', 'Taxpayer position (client-reported)'],
  ['documentary_evidence', 'Documentary evidence'],
  ['contradictions', 'Contradictions'],
  ['missing_information', 'Missing information'],
  ['potential_procedural_issues', 'Potential procedural issues'],
  ['potential_substantive_issues', 'Potential substantive issues'],
  ['financial_reconciliation', 'Financial reconciliation references'],
  ['authorities', 'Recorded authorities'],
  ['open_investigation_items', 'Open investigation items'],
  ['unresolved_extraction_problems', 'Unresolved extraction problems'],
]

export function MatterBriefPanel({ matter, user }: { matter: MatterView; user: UserView }) {
  const [brief, setBrief] = useState<CaseBriefView | null>(null)
  const [understanding, setUnderstanding] = useState<MatterUnderstandingView | null>(null)
  const [manifest, setManifest] = useState<ProcessingManifestView | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const [briefData, understandingData, manifestData] = await Promise.all([
        getCaseBrief(matter.id),
        getMatterUnderstanding(matter.id),
        getProcessingManifest(matter.id),
      ])
      setBrief(briefData)
      setUnderstanding(understandingData)
      setManifest(manifestData)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load the case brief')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([getCaseBrief(matter.id), getMatterUnderstanding(matter.id), getProcessingManifest(matter.id)])
      .then(([briefData, understandingData, manifestData]) => {
        if (!active) return
        setBrief(briefData)
        setUnderstanding(understandingData)
        setManifest(manifestData)
      })
      .catch((caught) => {
        if (active) setError(caught instanceof Error ? caught.message : 'Could not load the case brief')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [matter.id])

  if (loading && !brief) {
    return (
      <section className="workspace mb-workspace">
        <div className="loading-state" role="status">
          Loading the matter overview and processing manifest…
        </div>
      </section>
    )
  }

  const versions = new Map<string, ProcessingManifestView['documents']>()
  manifest?.documents.forEach((row) => {
    const list = versions.get(row.document_version_id) ?? []
    list.push(row)
    versions.set(row.document_version_id, list)
  })
  const unresolvedPages = manifest?.documents.filter((row) => row.unresolved_problems.length > 0) ?? []

  return (
    <section className="workspace mb-workspace">
      <div className="rd-head">
        <div>
          <span className="eyebrow">
            <ShieldAlert size={14} /> Case brief · local processing
          </span>
          <h1>
            {matter.reference}
            <br />
            <em>What the record shows.</em>
          </h1>
          <p>{brief?.notice}</p>
        </div>
        <div className="rd-head-actions">
          <button type="button" className="rd-secondary" onClick={() => { void load() }} disabled={loading}>
            <RefreshCw size={15} /> Refresh brief
          </button>
        </div>
      </div>

      {error && (
        <div className="error-state" role="alert">
          <strong>Case brief unavailable</strong>
          <p>{error}</p>
        </div>
      )}

      {brief && (
        <>
          <div className="mb-flags" aria-label="Processing and review state">
            <span><CheckCircle2 size={14} /> Local processing only</span>
            <span><AlertTriangle size={14} /> No legal conclusion made</span>
            <span><ShieldAlert size={14} /> Professional review required</span>
            <span>{user.display_name} · {matter.matter_role ?? 'member'}</span>
          </div>

          <section className="mb-overview" aria-label="Matter overview">
            {Object.entries(brief.overview).map(([key, item]) => (
              <article key={key} className="rd-card mb-overview-card">
                <span className="rd-kicker">{labelFromKey(key)}</span>
                <p>{item.summary}</p>
                {Object.entries(item)
                  .filter(([field]) => !['summary', 'provenance'].includes(field))
                  .map(([field, value]) => (
                    <div key={field} className="mb-extra">
                      <strong>{labelFromKey(field)}:</strong> {renderValue(value)}
                    </div>
                  ))}
                {item.provenance && <span className="mb-provenance">{labelFromKey(item.provenance)}</span>}
              </article>
            ))}
          </section>

          <article className="rd-card">
            <div className="rd-card-head">
              <div>
                <span className="rd-kicker">Progressive disclosure</span>
                <h2>Detailed findings and provenance</h2>
              </div>
              <span className="rd-pill">Unverified extraction stays labelled</span>
            </div>
            {DETAIL_SECTIONS.map(([key, title]) => (
              <details key={key} className="mb-details">
                <summary>{title}</summary>
                <div className="mb-detail-body">{renderValue(brief.details[key])}</div>
              </details>
            ))}
            {understanding && (
              <details className="mb-details">
                <summary>Extracted identities and recorded periods</summary>
                <div className="mb-detail-body">
                  <p className="mb-warning">
                    Identities come from unverified extraction. Confirm them against the original
                    documents before use.
                  </p>
                  {renderValue({ identities: understanding.identities, periods: understanding.periods })}
                </div>
              </details>
            )}
          </article>
        </>
      )}

      <article className="rd-card">
        <div className="rd-card-head">
          <div>
            <span className="rd-kicker">Document processing completeness</span>
            <h2>Page manifest</h2>
          </div>
          {manifest && <span className="rd-pill">{manifest.summary.page_rows} page row(s)</span>}
        </div>
        {manifest && (
          <>
            <div className="rd-meta-grid compact">
              <article><span>Documents</span><strong>{manifest.summary.document_count}</strong><small>{manifest.summary.version_count} version(s)</small></article>
              <article><span>Extracted pages</span><strong>{manifest.summary.page_rows}</strong><small>Every version listed</small></article>
              <article><span>Needs review</span><strong>{manifest.summary.pages_needing_review}</strong><small>Unresolved problems shown</small></article>
              <article><span>Status counts</span><strong>{Object.keys(manifest.summary.by_status).length}</strong><small>{Object.entries(manifest.summary.by_status).map(([key, value]) => `${key}: ${value}`).join(' · ') || 'No pages'}</small></article>
            </div>
            <p className="mb-warning">
              No page or version is silently hidden. A version without page rows and an unreadable
              OCR page are both listed with their problem.
            </p>
            {unresolvedPages.length > 0 && (
              <div className="rd-alert" role="status">
                <AlertTriangle size={17} />
                <div>
                  <strong>{unresolvedPages.length} page row(s) need attention</strong>
                  <p>{unresolvedPages.slice(0, 8).map((row) => `${row.original_filename} v${row.version_number} p.${row.page_number ?? '—'}: ${row.unresolved_problems.join(', ')}`).join('; ')}</p>
                </div>
              </div>
            )}
            {manifest.documents.length === 0 ? (
              <p className="rd-muted">No documents are recorded for this matter.</p>
            ) : (
              <div className="mb-manifest">
                {[...versions.entries()].map(([versionId, rows]) => (
                  <details key={versionId} className="mb-details" open={rows.some((row) => row.page_number === null)}>
                    <summary>
                      {rows[0].original_filename} · version {rows[0].version_number} · {rows.length} row(s)
                    </summary>
                    <table className="mb-table">
                      <thead>
                        <tr>
                          <th scope="col">Page</th>
                          <th scope="col">Status</th>
                          <th scope="col">Method</th>
                          <th scope="col">Problems</th>
                          <th scope="col">Evidence references</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row, index) => (
                          <tr key={`${versionId}-${row.page_number ?? 'none'}-${index}`}>
                            <td>{row.page_number ?? '—'}</td>
                            <td>{labelFromKey(row.processing_status)}</td>
                            <td>{row.extraction_method ?? '—'}{row.extraction_confidence != null ? ` (${row.extraction_confidence})` : ''}</td>
                            <td>{row.unresolved_problems.length > 0 ? row.unresolved_problems.join(', ') : 'None'}</td>
                            <td>{row.evidence_references.length > 0 ? row.evidence_references.join(', ') : '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </details>
                ))}
              </div>
            )}
          </>
        )}
      </article>
    </section>
  )
}
