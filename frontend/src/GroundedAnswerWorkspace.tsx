import { useState, type FormEvent } from 'react'
import { AlertTriangle, BookOpen, CheckCircle2, FileText, PenLine, ShieldAlert } from 'lucide-react'

import {
  requestGroundedAnswer,
  type GroundedAnswerView,
  type MatterView,
} from './api'

function ListBlock({ title, items, empty }: { title: string; items: string[]; empty: string }) {
  return (
    <div className="rd-card grounded-card">
      <div className="rd-card-head">
        <div><span className="rd-kicker">Matter record</span><h3>{title}</h3></div>
        <span className="rd-pill">{items.length}</span>
      </div>
      {items.length === 0
        ? <p className="rd-muted">{empty}</p>
        : <ul className="rd-generic-list">{items.map((item, index) => <li key={index}>{item}</li>)}</ul>}
    </div>
  )
}

export function GroundedAnswerWorkspace({
  matter,
  initialQuestion,
  onOpenDrafting,
}: {
  matter: MatterView
  initialQuestion: string
  onOpenDrafting: () => void
}) {
  const [question, setQuestion] = useState(initialQuestion)
  const [asOf, setAsOf] = useState('')
  const [jurisdiction, setJurisdiction] = useState(matter.jurisdiction)
  const [propositionText, setPropositionText] = useState('')
  const [propositionCitation, setPropositionCitation] = useState('')
  const [answer, setAnswer] = useState<GroundedAnswerView | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (question.trim().length < 8 || loading) return
    setLoading(true)
    setError(null)
    try {
      const propositions = propositionText.trim() && propositionCitation.trim()
        ? [{ text: propositionText.trim(), citation: propositionCitation.trim() }]
        : []
      setAnswer(await requestGroundedAnswer({
        question: question.trim(),
        matter_id: matter.id,
        jurisdiction: jurisdiction.trim() || null,
        as_of: asOf || null,
        propositions,
      }))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not build the grounded answer')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="rd-card grounded-workspace" aria-label="Grounded legal answer workspace">
      <div className="rd-card-head">
        <div>
          <span className="rd-kicker">Evidence-bound legal research</span>
          <h2>Grounded legal answer workspace</h2>
        </div>
        <span className="rd-pill">{answer ? answer.answer_state : 'Not requested'}</span>
      </div>
      <p className="rd-muted">
        Retrieved statutory text is separated from matter facts, staff hypotheses and professionally reviewed findings.
        This boundary never applies law to facts or approves a legal conclusion. The question is sent in a protected
        request body with matter access checked on the server.
      </p>
      <div className="grounded-legend" aria-label="Authority labels">
        <span className="grounded-tag evidence">Retrieved evidence</span>
        <span className="grounded-tag hypothesis">AI hypothesis / unreviewed fact</span>
        <span className="grounded-tag approved">Professionally reviewed record</span>
      </div>
      <form className="rd-form" onSubmit={submit}>
        <label>
          Legal issue or research question
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="State the legal issue to test against governed passages…"
            maxLength={500}
            rows={3}
          />
        </label>
        <div className="rd-form-row">
          <label>
            Jurisdiction filter (optional)
            <input value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)} maxLength={120} />
          </label>
          <label>
            Law as on date (optional)
            <input type="date" value={asOf} onChange={(event) => setAsOf(event.target.value)} />
          </label>
        </div>
        <details className="grounded-proposition">
          <summary>Test a proposed legal proposition (optional)</summary>
          <div className="rd-form-row">
            <label>
              Proposed proposition
              <input
                value={propositionText}
                onChange={(event) => setPropositionText(event.target.value)}
                placeholder="A proposition that must be supported by an exact returned passage"
                maxLength={500}
              />
            </label>
            <label>
              Exact citation
              <input
                value={propositionCitation}
                onChange={(event) => setPropositionCitation(event.target.value)}
                placeholder="e.g. statute short title and section"
                maxLength={300}
              />
            </label>
          </div>
        </details>
        {error && <div className="rd-alert" role="alert"><AlertTriangle size={16}/><div><strong>Grounded answer unavailable</strong><p>{error}</p></div></div>}
        <div className="grounded-actions">
          <button type="submit" disabled={loading || question.trim().length < 8}>
            <BookOpen size={15}/>{loading ? 'Checking governed passages…' : 'Build grounded answer'}
          </button>
          <button type="button" className="secondary" onClick={onOpenDrafting}>
            <PenLine size={15}/>Open drafting workspace
          </button>
        </div>
      </form>

      {answer && (
        <div className="grounded-result" aria-live="polite">
          <div className="grounded-summary">
            <div>
              <span className="rd-kicker">Legal issue framed from matter context</span>
              <h3>{answer.legal_issue}</h3>
            </div>
            <div className="grounded-status">
              <span className={answer.citation_verified ? 'grounded-tag approved' : 'grounded-tag hypothesis'}>
                <CheckCircle2 size={13}/>{answer.citation_verified ? 'All returned citations verified' : 'Citation verification incomplete'}
              </span>
              {answer.professional_review_required && (
                <span className="grounded-tag hypothesis"><ShieldAlert size={13}/>Advocate review required</span>
              )}
              {answer.answer_state === 'abstained' && (
                <span className="grounded-tag hypothesis">Abstained — no governed passage matched</span>
              )}
            </div>
          </div>

          {answer.independent_verification && (
            <div className="rd-card grounded-card" aria-label="Independent verification">
              <div className="rd-card-head">
                <div><span className="rd-kicker">Independent verifier</span><h3>Claim verification and approval boundary</h3></div>
                <span className={answer.independent_verification.approval_blocked ? 'grounded-tag hypothesis' : 'grounded-tag approved'}>
                  {answer.independent_verification.approval_blocked ? 'Approval blocked' : 'Claims approved'}
                </span>
              </div>
              <div className="grounded-grid">
                <ListBlock
                  title="Verified claims"
                  items={(answer.independent_verification.claims ?? [])
                    .filter((claim) => claim.status === 'approved')
                    .map((claim) => `${claim.citation ?? claim.passage_id ?? claim.claim_id}`)}
                  empty="No claim passed every verification check."
                />
                <ListBlock
                  title="Rejected or withheld claims"
                  items={(answer.independent_verification.unresolved_claims ?? []).map(
                    (claim) => `${claim.citation ?? claim.claim_id}: ${claim.issues.join(', ')}`,
                  )}
                  empty="No claim was withheld."
                />
              </div>
              <ul className="rd-generic-list">
                {Object.entries(answer.independent_verification.dimensions ?? {}).map(([key, value]) => (
                  <li key={key}><strong>{key.replace(/_/g, ' ')}</strong>: {value.state?.replace(/_/g, ' ') ?? 'checked'}</li>
                ))}
                <li><strong>Adverse authorities preserved</strong>: {(answer.independent_verification.adverse_authorities_preserved ?? []).length}</li>
                <li><strong>Verification binding</strong>: <code>{answer.independent_verification.claims?.[0]?.evidence_binding_sha256?.slice(0, 16) ?? 'not available'}…</code></li>
              </ul>
              {(answer.approval_blockers ?? []).length > 0 && (
                <div className="rd-alert blocked" role="alert">
                  <AlertTriangle size={16}/>
                  <div><strong>Professional approval blocked</strong><ul>{answer.approval_blockers?.map((item) => <li key={item}>{item}</li>)}</ul></div>
                </div>
              )}
            </div>
          )}

          <div className="grounded-grid">
            <ListBlock
              title="Established facts (professionally reviewed)"
              items={answer.established_facts}
              empty="No professionally reviewed fact is recorded for this matter."
            />
            <ListBlock
              title="Disputed or unreviewed facts (AI/staff hypotheses)"
              items={answer.disputed_facts}
              empty="No unreviewed candidate fact or contradiction is recorded."
            />
          </div>

          <div className="rd-card grounded-card">
            <div className="rd-card-head">
              <div><span className="rd-kicker">Matter record · unapproved evidence links</span><h3>Supporting evidence</h3></div>
              <span className="rd-pill">{answer.relevant_evidence.length}</span>
            </div>
            {answer.relevant_evidence.length === 0
              ? <p className="rd-muted">No linked documentary evidence is recorded for this matter.</p>
              : <ul className="rd-generic-list">
                {answer.relevant_evidence.map((item, index) => (
                  <li key={index}>
                    <strong>{item.document_title ?? 'Document'}</strong>
                    {item.page_number ? ` · page ${item.page_number}` : ''} · {item.relevance ?? 'supports'}
                    {item.note ? ` — ${item.note}` : ''}
                    <small> · version {item.document_version_id?.slice(0, 8) ?? 'unknown'}… · {item.verification ?? 'unreviewed'}</small>
                  </li>
                ))}
              </ul>}
          </div>

          <div className="rd-card grounded-card">
            <div className="rd-card-head">
              <div><span className="rd-kicker">Retrieved governed evidence</span><h3>Exact statutory passages</h3></div>
              <span className="rd-pill">{answer.exact_passages.length}</span>
            </div>
            {answer.exact_passages.length === 0
              ? <p className="rd-muted">No governed passage was returned. The boundary abstained rather than inventing authority.</p>
              : answer.exact_passages.map((passage) => (
                <article key={passage.passage_id} className="grounded-passage">
                  <div className="grounded-passage-head">
                    <strong>{passage.citation}</strong>
                    <span className="grounded-tag evidence">Source authenticated</span>
                    {passage.professional_reviewed
                      ? <span className="grounded-tag approved">Professionally reviewed passage</span>
                      : <span className="grounded-tag hypothesis">Professional review pending</span>}
                    {passage.independent_verification_status && (
                      <span className={passage.independent_verification_status === 'approved' ? 'grounded-tag approved' : 'grounded-tag hypothesis'}>
                        {passage.independent_verification_status === 'approved' ? 'Independent verifier approved' : `Independent verifier withheld${passage.verification_issues?.length ? ': ' + passage.verification_issues.join(', ') : ''}`}
                      </span>
                    )}
                  </div>
                  <small>
                    {passage.source_title} · {passage.anchor} · {passage.jurisdiction || 'jurisdiction not stated'} · version {passage.version_label}
                  </small>
                  <blockquote>“{passage.exact_text}”</blockquote>
                  <small className="grounded-hash">Version SHA-256 {passage.version_sha256}</small>
                </article>
              ))}
          </div>

          <div className="grounded-grid">
            <div className="rd-card grounded-card">
              <div className="rd-card-head">
                <div><span className="rd-kicker">Retrieved statutory text and matter links</span><h3>Supporting authorities</h3></div>
                <span className="rd-pill">{answer.supporting_authorities.length}</span>
              </div>
              {answer.supporting_authorities.length === 0
                ? <p className="rd-muted">No supporting authority link is recorded.</p>
                : <ul className="rd-generic-list">{answer.supporting_authorities.map((item, index) => (
                  <li key={index}>
                    <strong>{item.citation}</strong>
                    {item.source_title ? ` · ${item.source_title}` : ''}
                    {item.verification ? ` · ${item.verification}` : ''}
                    {item.professional_review_state ? ` · review ${item.professional_review_state}` : ''}
                    {item.note ? ` — ${item.note}` : ''}
                  </li>
                ))}</ul>}
            </div>
            <div className="rd-card grounded-card">
              <div className="rd-card-head">
                <div><span className="rd-kicker">Matter authority links</span><h3>Adverse authorities</h3></div>
                <span className="rd-pill">{answer.adverse_authorities.length}</span>
              </div>
              {answer.adverse_authorities.length === 0
                ? <p className="rd-muted">No adverse authority is linked in the matter record. Adversarial search is not complete.</p>
                : <ul className="rd-generic-list">{answer.adverse_authorities.map((item, index) => (
                  <li key={index}>
                    <strong>{item.citation}</strong>
                    {item.verification ? ` · ${item.verification}` : ''}
                    {item.professional_review_state ? ` · review ${item.professional_review_state}` : ''}
                    {item.note ? ` — ${item.note}` : ''}
                  </li>
                ))}</ul>}
            </div>
          </div>

          <div className="grounded-grid">
            <div className="rd-card grounded-card">
              <div className="rd-card-head"><div><span className="rd-kicker">Version and date controlled</span><h3>Temporal and jurisdictional applicability</h3></div></div>
              <p className="rd-muted">{answer.applicable_legal_period.note ?? 'No applicability note returned.'}</p>
              <ul className="rd-generic-list">
                <li>As on date: {answer.applicable_legal_period.as_of ?? 'not specified'}</li>
                <li>Jurisdiction filter: {answer.applicable_legal_period.jurisdiction_filter ?? 'none'}</li>
                <li>Jurisdictions in returned passages: {answer.jurisdictional_considerations.join(', ') || 'not stated'}</li>
                <li>Version labels: {(answer.applicable_legal_period.version_labels ?? []).join('; ') || 'not stated'}</li>
              </ul>
            </div>
            <ListBlock
              title="Missing documents and information"
              items={answer.missing_information}
              empty="No missing-information blocker was returned."
            />
          </div>

          <div className="grounded-grid">
            <ListBlock title="Uncertainty and abstention" items={answer.uncertainty} empty="No uncertainty note returned." />
            <ListBlock title="Blockers" items={answer.blockers} empty="No blocker returned." />
          </div>

          {answer.proposition_checks.length > 0 && (
            <div className="rd-card grounded-card">
              <div className="rd-card-head">
                <div><span className="rd-kicker">Deterministic support test</span><h3>Proposed legal propositions</h3></div>
                <span className="rd-pill">{answer.propositions_verified ? 'Verified' : 'Not verified'}</span>
              </div>
              <ul className="rd-generic-list">
                {answer.proposition_checks.map((check, index) => (
                  <li key={index}>
                    <span className={check.supported ? 'grounded-tag approved' : 'grounded-tag hypothesis'}>
                      {check.supported ? 'Supported by exact passage' : 'Rejected'}
                    </span>{' '}
                    {check.text} — {check.citation}
                    <small> · {check.reason}</small>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="rd-card grounded-card">
            <div className="rd-card-head"><div><span className="rd-kicker">Fact-to-remedy boundary</span><h3>Authority chain</h3></div></div>
            <ol className="grounded-chain">
              {answer.statutory_chain.map((step) => (
                <li key={step.step}>
                  <strong>{step.step.replace(/_/g, ' ')}</strong>
                  <span className="grounded-tag hypothesis">{step.state.replace(/_/g, ' ')}</span>
                  {step.value && <p>{step.value}</p>}
                  {step.citations && <p>{step.citations.join('; ')}</p>}
                </li>
              ))}
            </ol>
          </div>

          <div className="rd-alert">
            <FileText size={16}/>
            <div>
              <strong>Advocate review required before use</strong>
              <p>This is a research boundary, not legal advice, a finding or a filing. Carry only reviewed findings into the investigation report and drafting workflow. Any change to facts, evidence or financial records must invalidate affected approvals.</p>
              <ul className="rd-generic-list">{answer.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}
