import { type FormEvent, useEffect, useState } from 'react'
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Clock3,
  ExternalLink,
  FileText,
  History,
  Search,
  ShieldCheck,
  X,
} from 'lucide-react'

import {
  correctLegalPassage,
  getLegalSource,
  legalSection,
  legalSourceDocumentUrl,
  listLegalSources,
  reviewLegalPassage,
  reviewLegalVersion,
  supersedeLegalVersion,
  searchLegalPassages,
  verifyLegalCitation,
  type LegalCitationView,
  type LegalPassageHit,
  type LegalSourceDetail,
  type LegalSourceView,
  type UserView,
} from './api'

const STATUS_LABEL: Record<string, string> = {
  professionally_verified: 'Professionally reviewed',
  source_authenticated: 'Source authenticated',
  not_current: 'Not current law',
  not_yet_effective: 'Not yet effective',
  outside_effective_period: 'Outside selected period',
  source_unverified: 'Source not verified',
  citation_not_found_in_source: 'No matching passage',
  not_found: 'Not found',
}

function period(hit: LegalPassageHit): string {
  if (!hit.effective_from && !hit.effective_to) return 'No dated period'
  return `${hit.effective_from ?? 'unknown'} → ${hit.effective_to ?? 'present'}`
}

function reviewLabel(hit: LegalPassageHit): string {
  if (hit.professional_reviewed) return 'Professionally reviewed'
  if (hit.passage_review_state === 'accepted') return 'Passage accepted'
  if (hit.passage_review_state === 'rejected') return 'Passage rejected'
  return 'Source authenticated · review pending'
}

export function LegalResearch({ user }: { user: UserView }) {
  const [sources, setSources] = useState<LegalSourceView[]>([])
  const [source, setSource] = useState<LegalSourceDetail | null>(null)
  const [sourceId, setSourceId] = useState('')
  const [mode, setMode] = useState<'text' | 'section'>('text')
  const [query, setQuery] = useState('')
  const [section, setSection] = useState('')
  const [asOf, setAsOf] = useState('')
  const [reviewFilter, setReviewFilter] = useState('all')
  const [includeHistorical, setIncludeHistorical] = useState(false)
  const [results, setResults] = useState<LegalPassageHit[]>([])
  const [selected, setSelected] = useState<LegalPassageHit | null>(null)
  const [citation, setCitation] = useState('')
  const [citationResult, setCitationResult] = useState<LegalCitationView | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const [correcting, setCorrecting] = useState(false)
  const [correctionText, setCorrectionText] = useState('')
  const [correctionReason, setCorrectionReason] = useState('')
  const [replacementVersionId, setReplacementVersionId] = useState('')
  const [supersedeReason, setSupersedeReason] = useState('')
  const canReview = user.role === 'admin' || user.role === 'legal_reviewer'
  const lastQuery = query

  useEffect(() => {
    listLegalSources({ as_of: asOf || undefined, review_state: reviewFilter })
      .then(setSources)
      .catch((caught) => setError(caught instanceof Error ? caught.message : 'Could not load sources'))
  }, [asOf, reviewFilter])

  useEffect(() => {
    if (!sourceId) return
    let active = true
    getLegalSource(sourceId)
      .then((loaded) => { if (active) setSource(loaded) })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : 'Could not load source') })
    return () => { active = false }
  }, [sourceId])

  function chooseSource(id: string) {
    setSourceId(id)
    setSource(null)
  }

  async function runSearch(queryText = lastQuery) {
    if (mode === 'text' && queryText.trim().length < 2) {
      setError('Enter at least two characters for full-text search.')
      return
    }
    if (mode === 'section' && (!sourceId || !section.trim())) {
      setError('Choose a source and enter a section number.')
      return
    }
    setLoading(true)
    setError(null)
    setNotice(null)
    try {
      const hits =
        mode === 'section'
          ? await legalSection(sourceId, section.trim(), asOf || undefined)
          : await searchLegalPassages({
              q: queryText.trim(),
              source_id: sourceId || undefined,
              as_of: asOf || undefined,
              include_historical: includeHistorical,
              review_state: reviewFilter === 'pending' || reviewFilter === 'accepted' ? reviewFilter : 'all',
              limit: 30,
            })
      setResults(hits)
      setSelected(hits[0] ?? null)
      if (hits.length === 0) setNotice('No passage matched these filters.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Legal search failed')
    } finally {
      setLoading(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await runSearch()
  }

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (citation.trim().length < 3) return
    setLoading(true)
    setError(null)
    try {
      setCitationResult(await verifyLegalCitation(citation.trim(), asOf || undefined))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Citation check failed')
    } finally {
      setLoading(false)
    }
  }

  async function reviewVersion(decision: 'approved' | 'rejected') {
    if (!selected) return
    setReviewing(true)
    setError(null)
    try {
      await reviewLegalVersion(
        selected.version_id,
        decision,
        selected.version_sha256,
        note || null,
        decision === 'rejected' ? note || null : null,
      )
      setNotice(`Version ${decision}. The exact hash was checked.`)
      setSelected({ ...selected, professional_review_state: decision })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Version review failed')
    } finally {
      setReviewing(false)
    }
  }

  async function reviewPassage(decision: 'accepted' | 'rejected') {
    if (!selected) return
    setReviewing(true)
    setError(null)
    try {
      await reviewLegalPassage(
        selected.passage_id,
        decision,
        note || null,
        decision === 'rejected' ? note || null : null,
      )
      setNotice(`Passage ${decision}.`)
      setSelected({ ...selected, passage_review_state: decision })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Passage review failed')
    } finally {
      setReviewing(false)
    }
  }

  async function correctPassage() {
    if (!selected) return
    if (correctionText.trim().length < 5 || correctionReason.trim().length < 5) {
      setError('Enter corrected text and a correction reason of at least five characters each.')
      return
    }
    setCorrecting(true); setError(null); setNotice(null)
    try {
      const result = await correctLegalPassage(selected.passage_id, {
        expected_text_sha256: selected.text_sha256,
        corrected_text: correctionText.trim(),
        correction_reason: correctionReason.trim(),
        note: note || null,
      })
      setNotice(`Passage corrected. Original text and hash are preserved; review returned to pending. New hash ${result.new_text_sha256.slice(0, 12)}….`)
      setSelected({
        ...selected,
        text: correctionText.trim(),
        text_sha256: result.new_text_sha256,
        passage_review_state: 'pending',
        professional_reviewed: false,
      })
      setCorrectionText('')
      setCorrectionReason('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Passage correction failed')
    } finally {
      setCorrecting(false)
    }
  }

  async function supersedeVersion() {
    if (!selected || !replacementVersionId) return
    if (supersedeReason.trim().length < 5) {
      setError('Enter a supersession reason of at least five characters.')
      return
    }
    setCorrecting(true); setError(null); setNotice(null)
    try {
      const result = await supersedeLegalVersion(selected.source_id, selected.version_id, {
        replacement_version_id: replacementVersionId,
        reason: supersedeReason.trim(),
      })
      setNotice(`${result.notice} Old approval invalidated: ${result.approval_invalidated ? 'yes' : 'no'}.`)
      setSupersedeReason('')
      if (sourceId) setSource(await getLegalSource(sourceId))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Version supersession failed')
    } finally {
      setCorrecting(false)
    }
  }

  return (
    <section className="workspace legal-workspace">
      <div className="intro compact legal-intro">
        <span className="eyebrow"><BookOpen size={14}/>Governed legal knowledge</span>
        <h1>Read the authority.<br/><em>Check the period.</em></h1>
        <p>Search exact statutory text. Review status, source authenticity and legal applicability are shown separately.</p>
      </div>

      <div className="legal-layout">
        <aside className="source-rail" aria-label="Source filters">
          <div className="rail-head"><span>Source registry</span><b>{sources.length}</b></div>
          <button className={`source-option ${!sourceId ? 'active' : ''}`} onClick={() => chooseSource('')}>
            <span>All governed sources</span><small>Cross-source retrieval</small>
          </button>
          {sources.map((item) => (
            <button
              key={item.id}
              className={`source-option ${sourceId === item.id ? 'active' : ''}`}
              onClick={() => chooseSource(item.id)}
            >
              <span>{item.short_title}</span>
              <small>{item.issuing_authority} · {item.passage_count} passages</small>
              {item.latest_version && (
                <i className={`legal-chip ${item.latest_version.version_status}`}>{item.latest_version.version_status}</i>
              )}
            </button>
          ))}
          {source && (
            <div className="source-facts">
              <span>Current source</span>
              <strong>{source.title}</strong>
              <small>{source.license_status.replaceAll('_', ' ')}</small>
              {source.latest_version && (
                <>
                  <small>Published {source.latest_version.published_at?.slice(0, 10) ?? 'not recorded'}</small>
                  <small>Effective {source.latest_version.effective_from?.slice(0, 10) ?? 'not recorded'}</small>
                  <small>Acquired {source.latest_version.retrieved_at.slice(0, 10)}</small>
                </>
              )}
            </div>
          )}
        </aside>

        <div className="legal-main">
          <div className="legal-tabs" role="tablist" aria-label="Search mode">
            <button role="tab" aria-selected={mode === 'text'} className={mode === 'text' ? 'active' : ''} onClick={() => setMode('text')}>Full text</button>
            <button role="tab" aria-selected={mode === 'section'} className={mode === 'section' ? 'active' : ''} onClick={() => setMode('section')}>Statutory section</button>
          </div>

          <form className="legal-search" onSubmit={submit}>
            {mode === 'text' ? (
              <label htmlFor="legal-query">Search statutory language
                <input id="legal-query" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="e.g. input tax credit, time of supply, burden of proof" maxLength={300}/>
              </label>
            ) : (
              <label htmlFor="legal-section">Find an exact section
                <input id="legal-section" value={section} onChange={(event) => setSection(event.target.value)} placeholder="e.g. 16, 73, 158A" maxLength={10}/>
                {!sourceId && <small>Choose a source first.</small>}
              </label>
            )}
            <div className="legal-controls">
              <label>As on date<input type="date" value={asOf} onChange={(event) => setAsOf(event.target.value)}/></label>
              <label>Review status<select value={reviewFilter} onChange={(event) => setReviewFilter(event.target.value)}><option value="all">All non-rejected</option><option value="pending">Pending review</option><option value="accepted">Accepted passages</option><option value="rejected">Rejected passages</option></select></label>
              <label className="legal-check"><input type="checkbox" checked={includeHistorical} onChange={(event) => setIncludeHistorical(event.target.checked)}/> Include historical versions</label>
              <button className="legal-submit" disabled={loading}>{loading ? 'Searching…' : 'Search record'} <Search size={16}/></button>
            </div>
          </form>

          {error && <div className="error-state" role="alert"><strong>Search issue</strong><p>{error}</p></div>}
          {notice && <div className="legal-notice" role="status">{notice}</div>}

          <div className="legal-results-head">
            <span>{results.length} passage{results.length === 1 ? '' : 's'}</span>
            <small>Source text is not legal advice. Check the review state and period.</small>
          </div>

          <div className="legal-results">
            <div className="result-list" aria-live="polite">
              {results.map((hit) => (
                <button key={hit.passage_id} className={`legal-result ${selected?.passage_id === hit.passage_id ? 'active' : ''}`} onClick={() => { setSelected(hit); setNotice(null) }}>
                  <div className="legal-result-top">
                    <span>{hit.citation}</span>
                    <i className={`legal-chip ${hit.applicability_state}`}>{hit.applicability_state}</i>
                  </div>
                  <p>{hit.text.slice(0, 360)}{hit.text.length > 360 ? '…' : ''}</p>
                  <div className="legal-result-meta">
                    <span>Page {hit.page_number}</span>
                    <span>{hit.kind}{hit.section_number ? ` · s. ${hit.section_number}` : ''}</span>
                    <span>{reviewLabel(hit)}</span>
                  </div>
                </button>
              ))}
              {results.length === 0 && !loading && <div className="legal-empty"><FileText size={18}/><strong>No passage selected</strong><span>Run a search over the governed record.</span></div>}
            </div>

            <aside className="passage-inspector" aria-label="Passage inspection">
              {selected ? (
                <>
                  <div className="inspector-head">
                    <div><span className="eyebrow"><ShieldCheck size={13}/>Exact passage</span><h2>{selected.citation}</h2></div>
                    <button className="close-inspector" onClick={() => setSelected(null)} aria-label="Close passage"><X size={16}/></button>
                  </div>
                  <div className="legal-badges">
                    <span className={`legal-chip ${selected.applicability_state}`}>{selected.applicability_state}</span>
                    <span className={`legal-chip ${selected.professional_reviewed ? 'reviewed' : 'pending'}`}>{reviewLabel(selected)}</span>
                    <span className="legal-chip neutral">Machine extracted</span>
                  </div>
                  <blockquote>{selected.text}</blockquote>
                  <dl className="legal-meta">
                    <div><dt>Applicable period</dt><dd>{period(selected)}</dd></div>
                    <div><dt>Version</dt><dd>{selected.version_label} · {selected.version_status}</dd></div>
                    <div><dt>Published</dt><dd>{selected.published_at ?? 'Not recorded'}</dd></div>
                    <div><dt>Amended</dt><dd>{selected.amended_at ?? 'Not recorded'}</dd></div>
                    <div><dt>Acquired</dt><dd>{selected.retrieved_at ?? 'Not recorded'}</dd></div>
                    <div><dt>Page reference</dt><dd>Page {selected.page_number}, paragraph {selected.paragraph_number}</dd></div>
                  </dl>
                  <a className="source-link" href={legalSourceDocumentUrl(selected.version_id)} target="_blank" rel="noreferrer">Inspect original source <ExternalLink size={14}/></a>
                  {selected.source_url && <a className="source-link quiet" href={selected.source_url} target="_blank" rel="noreferrer">Publisher record <ExternalLink size={14}/></a>}
                  {canReview && (
                    <div className="legal-review">
                      <span className="eyebrow"><Clock3 size={13}/>Professional review</span>
                      <label htmlFor="review-note">Review note or correction reason<textarea id="review-note" value={note} onChange={(event) => setNote(event.target.value)} maxLength={4000}/></label>
                      <div className="review-grid">
                        <button disabled={reviewing} onClick={() => reviewVersion('approved')}><CheckCircle2 size={14}/>Approve exact version</button>
                        <button className="reject" disabled={reviewing} onClick={() => reviewVersion('rejected')}><X size={14}/>Reject version</button>
                        <button disabled={reviewing} onClick={() => reviewPassage('accepted')}><CheckCircle2 size={14}/>Accept passage</button>
                        <button className="reject" disabled={reviewing} onClick={() => reviewPassage('rejected')}><X size={14}/>Reject passage</button>
                      </div>
                      <small>Version review checks SHA-256 <code>{selected.version_sha256.slice(0, 12)}…</code>. Approval is exact to this version.</small>
                      <label htmlFor="correction-text">Corrected passage text<textarea id="correction-text" value={correctionText} onChange={(event) => setCorrectionText(event.target.value)} placeholder={selected.text} maxLength={20000}/></label>
                      <label htmlFor="correction-reason">Correction reason<input id="correction-reason" value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} placeholder="Why the extracted text needs correction" maxLength={4000}/></label>
                      <button disabled={correcting || correctionText.trim().length < 5 || correctionReason.trim().length < 5} onClick={() => { void correctPassage() }}>Record passage correction</button>
                      {source && source.versions.some((row) => row.id !== selected.version_id) && (
                        <>
                          <label htmlFor="replacement-version">Replacement version<select id="replacement-version" value={replacementVersionId} onChange={(event) => setReplacementVersionId(event.target.value)}><option value="">Select replacement version</option>{source.versions.filter((row) => row.id !== selected.version_id).map((row) => <option key={row.id} value={row.id}>{row.version_label} · {row.version_status} · {row.sha256.slice(0, 10)}…</option>)}</select></label>
                          <label htmlFor="supersede-reason">Supersession reason<input id="supersede-reason" value={supersedeReason} onChange={(event) => setSupersedeReason(event.target.value)} placeholder="Why this version is replaced" maxLength={4000}/></label>
                          <button className="reject" disabled={correcting || !replacementVersionId || supersedeReason.trim().length < 5} onClick={() => { void supersedeVersion() }}>Supersede selected version</button>
                        </>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <div className="legal-empty inspector-empty"><BookOpen size={20}/><strong>Inspect a passage</strong><span>Select a result to see text, period, page and source.</span></div>
              )}
            </aside>
          </div>

          <form className="citation-check" onSubmit={verify}>
            <div><span className="eyebrow"><History size={13}/>Citation identity</span><h2>Verify a citation for a legal period.</h2><p>Checks the canonical identity, exact passage, version and review state. A hash match is not a finding that the law applies.</p></div>
            <label htmlFor="citation-input">Citation<input id="citation-input" value={citation} onChange={(event) => setCitation(event.target.value)} placeholder="CGST Act 2017 s. 16" maxLength={500}/></label>
            <button disabled={loading || citation.trim().length < 3}>Verify <ShieldCheck size={15}/></button>
          </form>
          {citationResult && (
            <div className={`citation-result ${citationResult.status}`} aria-live="polite">
              <div><span className={`legal-chip ${citationResult.status === 'professionally_verified' ? 'reviewed' : 'pending'}`}>{STATUS_LABEL[citationResult.status] ?? citationResult.status}</span><strong>{citationResult.citation}</strong></div>
              <p>{citationResult.reason}</p>
              <small>{citationResult.applicability_state ?? 'unknown period'} · {citationResult.effective_from ?? 'unknown'} → {citationResult.effective_to ?? 'present'} · {citationResult.version_label ?? 'no version'}</small>
              {citationResult.status === 'source_authenticated' && <span className="citation-warning"><AlertTriangle size={14}/>The text is authentic, but professional review is incomplete.</span>}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

export function CitationVerifier({ compact = false }: { compact?: boolean }) {
  const [citation, setCitation] = useState('')
  const [result, setResult] = useState<LegalCitationView | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (citation.trim().length < 3) return
    setError(null)
    try {
      setResult(await verifyLegalCitation(citation.trim()))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Citation check failed')
    }
  }

  return (
    <div className={`matter-citation ${compact ? 'compact' : ''}`}>
      <form onSubmit={submit}>
        <label htmlFor="matter-citation-input">Check a citation in this matter</label>
        <div><input id="matter-citation-input" value={citation} onChange={(event) => setCitation(event.target.value)} placeholder="CGST Act 2017 s. 16"/><button disabled={citation.trim().length < 3}><ShieldCheck size={15}/>Verify</button></div>
      </form>
      {error && <small role="alert">{error}</small>}
      {result && <div className={`citation-inline ${result.status}`}><span>{STATUS_LABEL[result.status] ?? result.status}</span><p>{result.citation} · {result.applicability_state ?? 'unknown period'} · {result.reason}</p></div>}
    </div>
  )
}
