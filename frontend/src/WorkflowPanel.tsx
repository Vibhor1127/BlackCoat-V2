import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CircleDashed,
  ClipboardList,
  History,
  Lock,
  MessageSquare,
  RotateCcw,
  ShieldCheck,
  SkipForward,
  XCircle,
} from 'lucide-react'

import {
  changeStage,
  getWorkflow,
  recordWorkflowApproval,
  updateChecklistItem,
  type ChecklistItemView,
  type MatterView,
  type UserView,
  type WorkflowView,
} from './api'
import './workflow.css'

const STATUS_LABEL: Record<ChecklistItemView['status'], string> = {
  open: 'Open',
  in_progress: 'In progress',
  done: 'Done',
  not_applicable: 'Not applicable',
}

function initials(value: string): string {
  return value.slice(0, 8)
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

export function WorkflowPanel({ matter, user }: { matter: MatterView; user: UserView }) {
  const [workflow, setWorkflow] = useState<WorkflowView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [target, setTarget] = useState('')
  const [reason, setReason] = useState('')
  const [approvalNote, setApprovalNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [drafts, setDrafts] = useState<Record<string, { status: string; evidence: string }>>({})

  const role = user.role === 'admin' ? 'owner' : matter.matter_role ?? 'viewer'
  const canWrite = role === 'owner' || role === 'contributor' || role === 'reviewer'
  const canReview = role === 'owner' || role === 'reviewer'
  // Owning a matter is administrative. Professional authority is set separately.
  const canApprove =
    canReview && (user.role === 'admin' || Boolean(matter.professional_authority))
  const canMove = role === 'owner' || role === 'reviewer' || role === 'contributor'

  useEffect(() => {
    getWorkflow(matter.id).then(setWorkflow).catch((caught) => {
      setError(caught instanceof Error ? caught.message : 'Could not load the workflow')
    })
  }, [matter.id])

  const counts = useMemo(() => {
    const items = workflow?.checklist ?? []
    return {
      done: items.filter((item) => item.status === 'done').length,
      applicable: items.filter((item) => item.status !== 'not_applicable').length,
      total: items.length,
    }
  }, [workflow])

  const stageLabels: Record<string, string> = {
    [workflow?.stage ?? '']: workflow?.stage_title ?? '',
    ...Object.fromEntries((workflow?.transitions ?? []).map((option) => [option.stage, option.title])),
  }
  const selected = workflow?.transitions.find((option) => option.stage === target)
  const needsReason = selected?.kind === 'return' || selected?.kind === 'exception'
  const stale = (workflow?.approvals ?? []).filter((item) => item.stale)

  async function refresh() {
    setWorkflow(await getWorkflow(matter.id))
  }

  async function save(item: ChecklistItemView) {
    const draft = drafts[item.item_id] ?? { status: item.status, evidence: item.evidence }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await updateChecklistItem(matter.id, item.item_id, {
        status: draft.status as ChecklistItemView['status'],
        evidence: draft.evidence,
        expected_version: item.version,
      })
      await refresh()
      setNotice(`Saved “${item.title}”. An approval that relied on the old text is now stale.`)
      setDrafts((current) => {
        const next = { ...current }
        delete next[item.item_id]
        return next
      })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The checklist item was not saved')
    } finally {
      setBusy(false)
    }
  }

  async function comment(item: ChecklistItemView, text: string) {
    setBusy(true)
    setError(null)
    try {
      await updateChecklistItem(matter.id, item.item_id, {
        reviewer_comment: text,
        expected_version: item.version,
      })
      await refresh()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The comment was not saved')
    } finally {
      setBusy(false)
    }
  }

  async function move() {
    if (!target) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      setWorkflow(await changeStage(matter.id, target, reason.trim() || null))
      setNotice('Stage changed and recorded in the audit trail.')
      setTarget('')
      setReason('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The stage was not changed')
    } finally {
      setBusy(false)
    }
  }

  async function approve(decision: 'approved' | 'rejected') {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await recordWorkflowApproval(matter.id, decision, approvalNote.trim() || null)
      await refresh()
      setApprovalNote('')
      setNotice(
        decision === 'approved'
          ? 'Investigation approved for this exact checklist. Any later change will make it stale.'
          : 'Investigation returned. The reason is recorded in the approval history.',
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The decision was not recorded')
    } finally {
      setBusy(false)
    }
  }

  if (!workflow) {
    return (
      <section className="workspace">
        <div className="empty-state">{error ?? 'Loading the matter workflow…'}</div>
      </section>
    )
  }

  const percent = counts.applicable ? Math.round((counts.done / counts.applicable) * 100) : 0

  return (
    <section className="workspace workflow">
      <div className="matter-context">
        <span>{matter.jurisdiction}</span>
        <strong>{matter.reference}</strong>
        <p>{matter.title}</p>
      </div>

      <div className="workflow-head">
        <div>
          <span className="eyebrow">
            <ClipboardList size={14} />
            Stage {workflow.stage_index + 1} of 19
          </span>
          <h1>{workflow.stage_title}</h1>
          <p className="workflow-role">
            Your matter role: <strong>{role}</strong>. The server checks every action.
          </p>
        </div>
        <div className="progress-card" aria-label="Investigation progress">
          <div className="progress-top">
            <strong>
              {counts.done}/{counts.applicable}
            </strong>
            <span>investigation steps done</span>
          </div>
          <div
            className="progress-track"
            role="progressbar"
            aria-valuenow={percent}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <i style={{ width: `${percent}%` }} />
          </div>
        </div>
      </div>

      {stale.length > 0 && (
        <div className="policy-banner warn" role="status">
          <AlertTriangle size={18} />
          <div>
            <strong>{stale.length} approval is stale</strong>
            <p>
              Facts or evidence changed after the review. A fresh approval is needed before
              drafting.
            </p>
          </div>
        </div>
      )}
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

      <div className="workflow-columns">
        <div className="workflow-main">
          <h2>Investigation checklist</h2>
          <p className="hint">
            Each step needs evidence text. Status and evidence are editable; a reviewer comment
            needs the reviewer role.
          </p>
          <ol className="checklist">
            {workflow.checklist.map((item) => {
              const draft = drafts[item.item_id] ?? {
                status: item.status,
                evidence: item.evidence,
              }
              const dirty =
                draft.status !== item.status || draft.evidence !== item.evidence
              return (
                <li key={item.item_id} className={`check-item ${item.status}`}>
                  <details>
                    <summary>
                      <span className="step-number">{item.step}</span>
                      <span className="step-body">
                        <strong>{item.title}</strong>
                        <small>
                          {stageLabels[item.stage] ?? item.stage} · {STATUS_LABEL[item.status]}
                        </small>
                      </span>
                      {item.status === 'done' ? (
                        <CheckCircle2 className="state done" size={18} aria-label="Done" />
                      ) : item.status === 'not_applicable' ? (
                        <SkipForward className="state" size={18} aria-label="Not applicable" />
                      ) : item.status === 'in_progress' ? (
                        <CircleDashed className="state progress" size={18} aria-label="In progress" />
                      ) : (
                        <CircleDashed className="state" size={18} aria-label="Open" />
                      )}
                    </summary>
                    <div className="check-body">
                      {item.evidence && <p className="evidence">“{item.evidence}”</p>}
                      {item.reviewer_comment && (
                        <p className="comment">
                          <MessageSquare size={14} /> {item.reviewer_comment}
                        </p>
                      )}
                      {!item.updated_by_id && <p className="hint">Not started.</p>}
                      {canWrite ? (
                        <>
                          <label>
                            Status
                            <select
                              value={draft.status}
                              onChange={(event) =>
                                setDrafts((current) => ({
                                  ...current,
                                  [item.item_id]: { ...draft, status: event.target.value },
                                }))
                              }
                            >
                              {Object.entries(STATUS_LABEL).map(([value, label]) => (
                                <option key={value} value={value} disabled={value === 'not_applicable' && !canReview}>
                                  {label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Evidence reference
                            <textarea
                              value={draft.evidence}
                              rows={2}
                              maxLength={8000}
                              placeholder="Document, version and page that support this step"
                              onChange={(event) =>
                                setDrafts((current) => ({
                                  ...current,
                                  [item.item_id]: { ...draft, evidence: event.target.value },
                                }))
                              }
                            />
                          </label>
                          <div className="row-actions">
                            <button disabled={!dirty || busy} onClick={() => save(item)}>
                              Save step
                            </button>
                            {item.updated_by_id && (
                              <small>Version {item.version}</small>
                            )}
                          </div>
                        </>
                      ) : (
                        <p className="hint">
                          <Lock size={13} /> Read only for your role.
                        </p>
                      )}
                      {canReview && (
                        <details className="comment-box">
                          <summary>Add reviewer comment</summary>
                          <form
                            onSubmit={(event) => {
                              event.preventDefault()
                              const data = new FormData(event.currentTarget)
                              comment(item, String(data.get('comment') ?? '')).then(() =>
                                event.currentTarget.reset(),
                              )
                            }}
                          >
                            <textarea
                              name="comment"
                              rows={2}
                              maxLength={4000}
                              required
                              placeholder="What did you check, and what is still missing?"
                            />
                            <button disabled={busy}>Record comment</button>
                          </form>
                        </details>
                      )}
                    </div>
                  </details>
                </li>
              )
            })}
          </ol>
        </div>

        <aside className="workflow-side">
          <section className="side-card">
            <h2>
              <ArrowRight size={16} /> Move the matter
            </h2>
            {canMove ? (
              <>
                <label>
                  Target stage
                  <select value={target} onChange={(event) => setTarget(event.target.value)}>
                    <option value="">Choose a stage</option>
                    {workflow.transitions.map((option) => (
                      <option key={option.stage} value={option.stage}>
                        {option.title} · {option.kind}
                        {option.allowed ? '' : ` · missing: ${option.missing.join(', ')}`}
                      </option>
                    ))}
                  </select>
                </label>
                {selected && (
                  <div className={`transition-note ${selected.allowed ? 'ok' : 'blocked'}`}>
                    {selected.kind === 'return' && (
                      <p>
                        <RotateCcw size={14} /> Returning reopens earlier work. A reason is
                        required.
                      </p>
                    )}
                    {selected.kind === 'exception' && (
                      <p>
                        <SkipForward size={14} /> This skips stages. The reason is audited and an
                        approval gate still applies.
                      </p>
                    )}
                    {selected.missing.length > 0 && (
                      <p>
                        <AlertTriangle size={14} /> Missing: {selected.missing.join(', ')}
                      </p>
                    )}
                  </div>
                )}
                <label>
                  Reason {needsReason ? '(required)' : '(optional)'}
                  <textarea
                    value={reason}
                    rows={3}
                    maxLength={2000}
                    placeholder="Why is the matter moving?"
                    onChange={(event) => setReason(event.target.value)}
                  />
                </label>
                <button
                  disabled={
                    !target ||
                    busy ||
                    (needsReason && reason.trim().length < 10) ||
                    (selected?.kind === 'advance' && !selected.allowed)
                  }
                  onClick={move}
                >
                  Record stage change
                </button>
              </>
            ) : (
              <p className="hint">
                <Lock size={13} /> Your role cannot change the stage.
              </p>
            )}
          </section>

          <section className="side-card">
            <h2>
              <ShieldCheck size={16} /> Advocate review
            </h2>
            {canApprove ? (
              <>
                <label>
                  Review note
                  <textarea
                    value={approvalNote}
                    rows={2}
                    maxLength={2000}
                    placeholder="What did you review?"
                    onChange={(event) => setApprovalNote(event.target.value)}
                  />
                </label>
                <div className="row-actions">
                  <button disabled={busy} onClick={() => approve('approved')}>
                    <CheckCircle2 size={15} /> Approve findings
                  </button>
                  <button className="secondary" disabled={busy} onClick={() => approve('rejected')}>
                    <XCircle size={15} /> Return to staff
                  </button>
                </div>
                <p className="hint">
                  An approval is bound to this exact checklist. Editing evidence invalidates it.
                </p>
              </>
            ) : (
              <p className="hint">
                <Lock size={13} />
                {canReview
                  ? 'Matter ownership alone does not permit approval. Ask an admin to grant professional authority.'
                  : 'Only an authorised advocate can approve the investigation.'}
              </p>
            )}
            <ul className="approval-list">
              {workflow.approvals.length === 0 && <li className="hint">No decisions yet.</li>}
              {workflow.approvals.map((item) => (
                <li key={item.id} className={item.stale ? 'stale' : ''}>
                  <strong>
                    {item.decision === 'approved' ? 'Approved' : 'Returned'} · {item.stage}
                  </strong>
                  <small>
                    {when(item.created_at)} · reviewer {initials(item.approver_user_id)}
                  </small>
                  {item.note && <p>{item.note}</p>}
                  {item.stale && <span className="stale-tag">Stale · facts changed</span>}
                </li>
              ))}
            </ul>
          </section>

          <section className="side-card">
            <h2>
              <History size={16} /> Audited history
            </h2>
            <ol className="timeline">
              {workflow.history.length === 0 && <li className="hint">No stage changes yet.</li>}
              {workflow.history.map((event) => (
                <li key={event.id}>
                  <strong>
                    {stageLabels[event.from_stage] ?? event.from_stage} →
                    {stageLabels[event.to_stage] ?? event.to_stage}
                  </strong>
                  <small>
                    {when(event.created_at)} · {event.kind} · {initials(event.actor_user_id)}
                  </small>
                  {event.reason && <p>{event.reason}</p>}
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
    </section>
  )
}
