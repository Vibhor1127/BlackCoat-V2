import { useEffect, useState, type FormEvent } from 'react'
import { AlertTriangle, BookText, CheckCircle2, FileStack, GitCompare, Lock, Pencil, RefreshCw, ShieldAlert, Unlock } from 'lucide-react'

import {
  addBundleItem,
  addDraftComment,
  compareDraftRevisions,
  createBundle,
  createDraft,
  createDraftRevision,
  editDraftParagraph,
  exportAnnexures,
  exportDraft,
  getDraft,
  getDraftTemplates,
  listBundles,
  listDocuments,
  listDrafts,
  lockDraftSection,
  regenerateDraftSection,
  requestDraftAiAssist,
  reviewBundle,
  reviewDraftParagraph,
  reviewDraftRevision,
  unlockDraftSection,
  type DocumentView,
  type DraftAiSuggestion,
  type DraftCompareView,
  type DraftDocumentView,
  type DraftParagraphView,
  type DraftTemplateView,
  type EvidenceBundleView,
  type MatterView,
  type UserView,
} from './api'
import './report-drafting.css'

const ITEM_TYPES = [
  'supplier_invoice',
  'purchase_order',
  'bank_payment',
  'e_way_bill',
  'goods_receipt',
  'communication',
  'supplier_amendment',
  'gstr_2b',
  'gstr_1',
  'gstr_3b',
  'ledger',
  'loan_confirmation',
  'account_transfer',
  'return_of_income',
  'other_financial_record',
]

const AUTHORITY_LEVELS = [
  'staff_listed',
  'party_record',
  'third_party_record',
  'government_record',
  'statutory_filing',
  'bank_record',
  'unverified_copy',
]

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

function statusLabel(status: string): string {
  return status.replace(/_/g, ' ')
}

export function DraftingWorkspace({ matter, user }: { matter: MatterView; user: UserView }) {
  const [tab, setTab] = useState<'drafts' | 'annexures'>('drafts')
  const [templates, setTemplates] = useState<DraftTemplateView[]>([])
  const [requiredChain, setRequiredChain] = useState<string[]>([])
  const [drafts, setDrafts] = useState<DraftDocumentView[]>([])
  const [bundles, setBundles] = useState<EvidenceBundleView[]>([])
  const [documents, setDocuments] = useState<DocumentView[]>([])
  const [selectedDraftId, setSelectedDraftId] = useState<string | null>(null)
  const [selectedRevisionId, setSelectedRevisionId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [aiSuggestion, setAiSuggestion] = useState<DraftAiSuggestion | null>(null)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiBusy, setAiBusy] = useState(false)
  const [exportBusy, setExportBusy] = useState(false)

  const [draftType, setDraftType] = useState('gst_notice_reply')
  const [draftTitle, setDraftTitle] = useState('')
  const [commentKind, setCommentKind] = useState<'staff_comment' | 'advocate_correction'>('staff_comment')
  const [commentParagraphId, setCommentParagraphId] = useState('')
  const [commentText, setCommentText] = useState('')
  const [reviewDecision, setReviewDecision] = useState<'advocate_approved' | 'changes_requested' | 'rejected' | 'returned_to_staff'>('advocate_approved')
  const [reviewNote, setReviewNote] = useState('')
  const [editingParagraphId, setEditingParagraphId] = useState<string | null>(null)
  const [editText, setEditText] = useState('')
  const [compareFrom, setCompareFrom] = useState('')
  const [compareTo, setCompareTo] = useState('')
  const [compareResult, setCompareResult] = useState<DraftCompareView | null>(null)
  const [compareBusy, setCompareBusy] = useState(false)
  const [paragraphReviewFor, setParagraphReviewFor] = useState<string | null>(null)
  const [paragraphReviewDecision, setParagraphReviewDecision] = useState<'approved' | 'changes_requested' | 'rejected'>('approved')
  const [paragraphReviewNote, setParagraphReviewNote] = useState('')

  const [bundleTitle, setBundleTitle] = useState('')
  const [bundleRegime, setBundleRegime] = useState<'gst' | 'income_tax'>('gst')
  const [bundleRef, setBundleRef] = useState('')
  const [bundleNarrative, setBundleNarrative] = useState('')
  const [bundleMissing, setBundleMissing] = useState('')
  const [bundleContradictions, setBundleContradictions] = useState('')
  const [itemBundleId, setItemBundleId] = useState('')
  const [itemDocumentId, setItemDocumentId] = useState('')
  const [itemVersionId, setItemVersionId] = useState('')
  const [itemType, setItemType] = useState('supplier_invoice')
  const [itemDate, setItemDate] = useState('')
  const [itemPage, setItemPage] = useState('')
  const [itemAuthority, setItemAuthority] = useState('party_record')
  const [bundleReviewId, setBundleReviewId] = useState('')
  const [bundleReviewDecision, setBundleReviewDecision] = useState<'accepted' | 'changes_required' | 'rejected'>('accepted')
  const [bundleReviewNote, setBundleReviewNote] = useState('')
  const [bundleReviewMissing, setBundleReviewMissing] = useState('')
  const [bundleReviewContradictions, setBundleReviewContradictions] = useState('')

  const isViewer = matter.matter_role === 'viewer'
  const canWrite = !isViewer
  const canAdvocate = Boolean(matter.professional_authority) && !isViewer
  const selectedDraft = drafts.find((row) => row.id === selectedDraftId) ?? null
  const selectedRevision = selectedDraft?.revisions.find((row) => row.id === selectedRevisionId)
    ?? selectedDraft?.revisions[selectedDraft.revisions.length - 1]
    ?? null
  const itemDocument = documents.find((row) => row.id === itemDocumentId) ?? null
  const lockedSections = new Set((selectedDraft?.section_locks ?? []).map((row) => row.section_key))
  const latestRevisionId = selectedDraft?.revisions[selectedDraft.revisions.length - 1]?.id ?? null
  const isLatestRevision = Boolean(selectedRevision && selectedRevision.id === latestRevisionId)

  function applyWorkspace(
    data: [Awaited<ReturnType<typeof getDraftTemplates>>, DraftDocumentView[], EvidenceBundleView[], DocumentView[]],
    preferredDraftId?: string | null,
  ) {
    const [templateData, draftData, bundleData, documentData] = data
    setTemplates(templateData.templates)
    setRequiredChain(templateData.required_chain)
    setDrafts(draftData)
    setBundles(bundleData)
    setDocuments(documentData)
    const nextId = preferredDraftId ?? draftData[0]?.id ?? null
    const nextDraft = draftData.find((row) => row.id === nextId) ?? draftData[0] ?? null
    setSelectedDraftId(nextDraft?.id ?? null)
    setSelectedRevisionId(nextDraft?.revisions[nextDraft.revisions.length - 1]?.id ?? null)
    setItemBundleId((current) => current || bundleData[0]?.id || '')
    setBundleReviewId((current) => current || bundleData[0]?.id || '')
    setItemDocumentId((current) => current || documentData[0]?.id || '')
    setItemVersionId((current) => {
      if (current) return current
      const first = documentData[0]
      return first?.versions[first.versions.length - 1]?.id ?? ''
    })
  }

  async function fetchWorkspace() {
    return Promise.all([
      getDraftTemplates(matter.id),
      listDrafts(matter.id),
      listBundles(matter.id),
      listDocuments(matter.id),
    ]) as Promise<[Awaited<ReturnType<typeof getDraftTemplates>>, DraftDocumentView[], EvidenceBundleView[], DocumentView[]]>
  }

  async function loadAll(preferredDraftId?: string | null) {
    setLoading(true)
    setError(null)
    try {
      applyWorkspace(await fetchWorkspace(), preferredDraftId ?? selectedDraftId)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load the drafting workspace')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([
      getDraftTemplates(matter.id),
      listDrafts(matter.id),
      listBundles(matter.id),
      listDocuments(matter.id),
    ]).then(([templateData, draftData, bundleData, documentData]) => {
      if (!active) return
      setTemplates(templateData.templates)
      setRequiredChain(templateData.required_chain)
      setDrafts(draftData)
      setBundles(bundleData)
      setDocuments(documentData)
      const nextDraft = draftData[0] ?? null
      setSelectedDraftId(nextDraft?.id ?? null)
      setSelectedRevisionId(nextDraft?.revisions[nextDraft.revisions.length - 1]?.id ?? null)
      if (bundleData[0]) {
        setItemBundleId((current) => current || bundleData[0].id)
        setBundleReviewId((current) => current || bundleData[0].id)
      }
      if (documentData[0]) {
        setItemDocumentId((current) => current || documentData[0].id)
        const latestVersion = documentData[0].versions[documentData[0].versions.length - 1]
        setItemVersionId((current) => current || latestVersion?.id || '')
      }
    }).catch((caught) => {
      if (active) setError(caught instanceof Error ? caught.message : 'Could not load the drafting workspace')
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [matter.id])

  function replaceDraft(updated: DraftDocumentView) {
    setDrafts((current) => current.map((row) => (row.id === updated.id ? updated : row)))
    setSelectedDraftId(updated.id)
    const latest = updated.revisions[updated.revisions.length - 1]
    setSelectedRevisionId(latest?.id ?? null)
  }

  function applyDraftPreservingRevision(updated: DraftDocumentView, revisionId: string | null) {
    setDrafts((current) => current.map((row) => (row.id === updated.id ? updated : row)))
    setSelectedDraftId(updated.id)
    const target = updated.revisions.find((row) => row.id === revisionId)
      ?? updated.revisions[updated.revisions.length - 1]
    setSelectedRevisionId(target?.id ?? null)
  }

  async function saveParagraphEdit(paragraphId: string) {
    if (!selectedDraft || !selectedRevision) return
    if (editText.trim().length === 0) {
      setError('Paragraph text cannot be empty.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await editDraftParagraph(matter.id, selectedDraft.id, selectedRevision.id, paragraphId, {
        text: editText.trim(),
      })
      replaceDraft(updated)
      setEditingParagraphId(null)
      setEditText('')
      setNotice('Paragraph edited. A new revision was created and earlier approvals were invalidated.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not save the paragraph edit')
    } finally {
      setBusy(false)
    }
  }

  async function toggleSectionLock(sectionKey: string, locked: boolean) {
    if (!selectedDraft) return
    setBusy(true); setError(null); setNotice(null)
    try {
      if (locked) await unlockDraftSection(matter.id, selectedDraft.id, sectionKey)
      else await lockDraftSection(matter.id, selectedDraft.id, sectionKey)
      const refreshed = await getDraft(matter.id, selectedDraft.id)
      applyDraftPreservingRevision(refreshed, selectedRevision?.id ?? null)
      setNotice(locked ? `Section ${sectionKey} unlocked.` : `Section ${sectionKey} locked. Edits and regeneration are refused until unlock.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not change the section lock')
    } finally {
      setBusy(false)
    }
  }

  async function regenerateSection(sectionKey: string) {
    if (!selectedDraft) return
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await regenerateDraftSection(matter.id, selectedDraft.id, sectionKey)
      replaceDraft(updated)
      setNotice(`Section ${sectionKey} regenerated as a new revision. Earlier approvals were invalidated.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not regenerate the section')
    } finally {
      setBusy(false)
    }
  }

  async function runCompare() {
    if (!selectedDraft) return
    const revisions = selectedDraft.revisions
    const from = compareFrom || revisions[0]?.id
    const to = compareTo || revisions[revisions.length - 1]?.id
    if (!from || !to) {
      setError('Select two revisions to compare.')
      return
    }
    setCompareBusy(true); setError(null)
    try {
      setCompareResult(await compareDraftRevisions(matter.id, selectedDraft.id, from, to))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not compare the revisions')
    } finally {
      setCompareBusy(false)
    }
  }

  async function submitParagraphReview(event: FormEvent<HTMLFormElement>, paragraph: DraftParagraphView) {
    event.preventDefault()
    if (!selectedDraft || !selectedRevision) return
    if (paragraphReviewNote.trim().length < 3) {
      setError('Write a paragraph review note of at least three characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      await reviewDraftParagraph(matter.id, selectedDraft.id, selectedRevision.id, paragraph.id, {
        decision: paragraphReviewDecision,
        note: paragraphReviewNote.trim(),
        expected_paragraph_state_sha256: paragraph.state_sha256,
      })
      const refreshed = await getDraft(matter.id, selectedDraft.id)
      applyDraftPreservingRevision(refreshed, selectedRevision.id)
      setParagraphReviewFor(null)
      setParagraphReviewNote('')
      setNotice('Point-wise review recorded for this exact paragraph state. A later change makes it stale.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the paragraph review')
    } finally {
      setBusy(false)
    }
  }

  async function submitDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createDraft(matter.id, { draft_type: draftType, title: draftTitle.trim() || null })
      setDrafts((current) => [...current, created])
      setSelectedDraftId(created.id)
      setSelectedRevisionId(created.revisions[created.revisions.length - 1]?.id ?? null)
      setDraftTitle('')
      setTab('drafts')
      setNotice('Deterministic skeleton created. Review the blockers before proposing a new revision.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not create the draft skeleton')
    } finally {
      setBusy(false)
    }
  }

  async function prepareRevision() {
    if (!selectedDraft) return
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await createDraftRevision(matter.id, selectedDraft.id)
      replaceDraft(updated)
      setNotice('New revision prepared from the current record. Earlier revisions remain unchanged.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not prepare a new revision')
    } finally {
      setBusy(false)
    }
  }

  async function requestAiAssist() {
    if (!selectedDraft || !selectedRevision) return
    setAiBusy(true); setAiError(null); setAiSuggestion(null); setNotice(null)
    try {
      const result = await requestDraftAiAssist(matter.id, selectedDraft.id, selectedRevision.id)
      setAiSuggestion(result)
    } catch (caught) {
      setAiError(caught instanceof Error ? caught.message : 'AI wording assistance was refused')
    } finally {
      setAiBusy(false)
    }
  }

  async function runDraftExport(format: 'docx' | 'pdf', status: 'preview' | 'approved') {
    if (!selectedDraft || !selectedRevision) return
    setExportBusy(true); setError(null); setNotice(null)
    try {
      const filename = await exportDraft(matter.id, {
        draft_id: selectedDraft.id,
        revision_id: selectedRevision.id,
        format,
        status,
      })
      setNotice(`Export generated: ${filename}. Approved export requires the exact current approved revision.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Draft export failed')
    } finally {
      setExportBusy(false)
    }
  }

  async function runAnnexureExport(format: 'docx' | 'pdf', status: 'preview' | 'approved') {
    setExportBusy(true); setError(null); setNotice(null)
    try {
      const filename = await exportAnnexures(matter.id, {
        format,
        status,
        bundle_ids: bundles.map((row) => row.id),
      })
      setNotice(`Annexure export generated: ${filename}.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Annexure export failed')
    } finally {
      setExportBusy(false)
    }
  }

  async function submitReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedDraft || !selectedRevision) return
    if (reviewNote.trim().length < 5) {
      setError('Record an advocate review note of at least five characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await reviewDraftRevision(matter.id, selectedDraft.id, selectedRevision.id, {
        decision: reviewDecision,
        note: reviewNote.trim(),
        expected_content_sha256: selectedRevision.content_sha256,
      })
      replaceDraft(updated)
      const latest = updated.revisions.find((row) => row.id === selectedRevision.id)
      setSelectedRevisionId(latest?.id ?? updated.revisions[updated.revisions.length - 1]?.id ?? null)
      setReviewNote('')
      setNotice(`Decision recorded for revision ${selectedRevision.revision_number}. Nothing is filed or sent.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not record the draft review decision')
    } finally {
      setBusy(false)
    }
  }

  async function submitComment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedDraft || !selectedRevision) return
    if (commentText.trim().length < 3) {
      setError('Write a comment of at least three characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      await addDraftComment(matter.id, selectedDraft.id, selectedRevision.id, {
        kind: commentKind,
        paragraph_id: commentParagraphId || null,
        text: commentText.trim(),
      })
      const refreshed = await getDraft(matter.id, selectedDraft.id)
      replaceDraft(refreshed)
      const revision = refreshed.revisions.find((row) => row.id === selectedRevision.id)
      setSelectedRevisionId(revision?.id ?? refreshed.revisions[refreshed.revisions.length - 1]?.id ?? null)
      setCommentText('')
      setCommentParagraphId('')
      setNotice(commentKind === 'advocate_correction' ? 'Advocate correction recorded on this exact revision.' : 'Staff comment recorded.')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not add the comment')
    } finally {
      setBusy(false)
    }
  }

  async function submitBundle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError(null); setNotice(null)
    try {
      const created = await createBundle(matter.id, {
        title: bundleTitle.trim(),
        regime: bundleRegime,
        transaction_reference: bundleRef.trim(),
        narrative: bundleNarrative.trim(),
        missing_documents: bundleMissing.split('\n').map((row) => row.trim()).filter(Boolean),
        contradictions: bundleContradictions.split('\n').map((row) => row.trim()).filter(Boolean),
      })
      setBundles((current) => [...current, created])
      setItemBundleId(created.id)
      setBundleReviewId(created.id)
      setBundleTitle(''); setBundleRef(''); setBundleNarrative(''); setBundleMissing(''); setBundleContradictions('')
      setNotice(`Annexure ${created.annexure_reference} created with a stable reference.`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not create the annexure bundle')
    } finally {
      setBusy(false)
    }
  }

  async function submitBundleItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!itemBundleId || !itemDocumentId || !itemVersionId || !itemDate) {
      setError('Select an annexure, document version and transaction date.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await addBundleItem(matter.id, itemBundleId, {
        document_id: itemDocumentId,
        document_version_id: itemVersionId,
        item_type: itemType,
        occurred_on: `${itemDate}T00:00:00.000Z`,
        page_number: itemPage ? Number(itemPage) : null,
        authority_level: itemAuthority,
      })
      setBundles((current) => current.map((row) => (row.id === updated.id ? updated : row)))
      setNotice(`Item added to ${updated.annexure_reference}. Dependent approvals were invalidated.`)
      const refreshed = await listDrafts(matter.id)
      setDrafts(refreshed)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not add the annexure item')
    } finally {
      setBusy(false)
    }
  }

  async function submitBundleReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!bundleReviewId) return
    if (bundleReviewNote.trim().length < 5) {
      setError('Record an annexure reviewer note of at least five characters.')
      return
    }
    setBusy(true); setError(null); setNotice(null)
    try {
      const updated = await reviewBundle(matter.id, bundleReviewId, {
        decision: bundleReviewDecision,
        note: bundleReviewNote.trim(),
        missing_documents: bundleReviewMissing.split('\n').map((row) => row.trim()).filter(Boolean),
        contradictions: bundleReviewContradictions.split('\n').map((row) => row.trim()).filter(Boolean),
      })
      setBundles((current) => current.map((row) => (row.id === updated.id ? updated : row)))
      setBundleReviewNote('')
      setNotice(`Annexure ${updated.annexure_reference} review recorded as ${statusLabel(updated.reviewer_decision)}.`)
      const refreshed = await listDrafts(matter.id)
      setDrafts(refreshed)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not review the annexure bundle')
    } finally {
      setBusy(false)
    }
  }

  function selectDocument(documentId: string) {
    setItemDocumentId(documentId)
    const document = documents.find((row) => row.id === documentId)
    const latest = document?.versions[document.versions.length - 1]
    setItemVersionId(latest?.id ?? '')
  }

  const groupedParagraphs: Array<{ key: string; title: string; paragraphs: DraftParagraphView[] }> = []
  selectedRevision?.paragraphs.forEach((paragraph) => {
    const existing = groupedParagraphs.find((group) => group.key === paragraph.section_key)
    if (existing) existing.paragraphs.push(paragraph)
    else groupedParagraphs.push({ key: paragraph.section_key, title: paragraph.section_title, paragraphs: [paragraph] })
  })
  const generalComments = selectedRevision?.comments.filter((row) => !row.paragraph_id) ?? []
  const reviewTemplate = templates.find((row) => row.key === draftType)

  if (loading && drafts.length === 0 && bundles.length === 0) {
    return <section className="workspace rd-workspace"><div className="loading-state" role="status">Loading the drafting and annexure workspace…</div></section>
  }

  return (
    <section className="workspace rd-workspace">
      <div className="rd-head">
        <div>
          <span className="eyebrow"><BookText size={14}/>Governed drafting</span>
          <h1>Structured drafts.<br/><em>Advocate authority.</em></h1>
          <p>Deterministic skeletons built only from reviewed findings, exact document versions, governed authorities and recorded annexures. No language model writes the draft, nothing is filed and unresolved legal conclusions stay blocked.</p>
        </div>
        <div className="rd-head-actions">
          <button type="button" className="rd-secondary" onClick={() => { void loadAll(selectedDraftId) }} disabled={busy}><RefreshCw size={15}/>Refresh workspace</button>
        </div>
      </div>

      <div className="rd-tabs" role="tablist" aria-label="Drafting workspace sections">
        <button type="button" role="tab" aria-selected={tab === 'drafts'} className={tab === 'drafts' ? 'active' : ''} onClick={() => setTab('drafts')}><BookText size={15}/>Drafts <span>{drafts.length}</span></button>
        <button type="button" role="tab" aria-selected={tab === 'annexures'} className={tab === 'annexures' ? 'active' : ''} onClick={() => setTab('annexures')}><FileStack size={15}/>Annexures & chronology <span>{bundles.length}</span></button>
      </div>

      <div className="rd-chain" aria-label="Required reasoning chain">
        <span>Required chain</span>
        {requiredChain.map((step, index) => <b key={step}>{step}{index < requiredChain.length - 1 ? ' →' : ''}</b>)}
      </div>

      {error && <div className="error-state" role="alert"><strong>Request failed</strong><p>{error}</p></div>}
      {notice && <div className="rd-notice" role="status"><CheckCircle2 size={15}/>{notice}</div>}

      {tab === 'drafts' ? (
        <div className="rd-draft-layout">
          <aside className="rd-side">
            {canWrite && (
              <form className="rd-card rd-form" onSubmit={submitDraft}>
                <div className="rd-card-head"><div><span className="rd-kicker">New skeleton</span><h2>Create a draft</h2></div></div>
                <label>Template<select value={draftType} onChange={(event) => setDraftType(event.target.value)}>{templates.map((row) => <option key={row.key} value={row.key}>{row.label}{row.blocked_by_default ? ' · blocked template' : ''}</option>)}</select></label>
                {reviewTemplate && <small>{reviewTemplate.description}</small>}
                <label>Title (optional)<input value={draftTitle} onChange={(event) => setDraftTitle(event.target.value)} placeholder={reviewTemplate?.label ?? 'Draft title'} maxLength={240}/></label>
                <button type="submit" disabled={busy}>Generate deterministic skeleton</button>
              </form>
            )}
            <div className="rd-card">
              <div className="rd-card-head"><div><span className="rd-kicker">Saved drafts</span><h2>Matter drafts</h2></div><span className="rd-pill">{drafts.length}</span></div>
              {drafts.length === 0 ? <p className="rd-muted">No draft has been prepared for this matter yet.</p> : (
                <ul className="rd-draft-list">
                  {drafts.map((row) => (
                    <li key={row.id}>
                      <button type="button" className={selectedDraftId === row.id ? 'active' : ''} onClick={() => { setSelectedDraftId(row.id); setSelectedRevisionId(row.revisions[row.revisions.length - 1]?.id ?? null); setNotice(null); setError(null); setAiSuggestion(null); setAiError(null) }}>
                        <strong>{row.title}</strong>
                        <small>{row.template_label} · rev {row.current_revision_number}</small>
                        <span className={`rd-status ${row.status}`}>{statusLabel(row.status)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </aside>

          <div className="rd-content">
            {!selectedDraft || !selectedRevision ? (
              <div className="rd-card"><p className="rd-muted">Select a draft or create a new skeleton to see its blockers, paragraphs, sources and review controls.</p></div>
            ) : (
              <>
                <article className="rd-card">
                  <div className="rd-card-head">
                    <div><span className="rd-kicker">{selectedDraft.template_label}</span><h2>{selectedDraft.title}</h2></div>
                    <span className={`rd-status ${selectedRevision.status}`}>{statusLabel(selectedRevision.status)}</span>
                  </div>
                  <div className="rd-meta-grid compact">
                    <article><span>Revision</span><strong>{selectedRevision.revision_number}</strong><small>Draft type {selectedDraft.draft_type}</small></article>
                    <article><span>Content hash</span><code title={selectedRevision.content_sha256}>{selectedRevision.content_sha256.slice(0, 16)}…</code><small>Exact approval target</small></article>
                    <article><span>Source snapshot</span><code title={selectedDraft.source_snapshot_sha256}>{selectedDraft.source_snapshot_sha256.slice(0, 16)}…</code><small>{selectedRevision.source_current ? 'Current record' : 'Record changed since preparation'}</small></article>
                    <article><span>Review</span><strong>{selectedRevision.reviewed_by_id ? statusLabel(selectedRevision.status) : 'Not reviewed'}</strong><small>{selectedRevision.reviewed_at ? when(selectedRevision.reviewed_at) : 'Awaiting professional decision'}</small></article>
                  </div>
                  <div className="rd-revision-picker">
                    <label>Revision history<select value={selectedRevision.id} onChange={(event) => { setSelectedRevisionId(event.target.value); setCommentParagraphId(''); setNotice(null); setError(null); setAiSuggestion(null); setAiError(null) }}>{[...selectedDraft.revisions].reverse().map((row) => <option key={row.id} value={row.id}>Rev {row.revision_number} · {statusLabel(row.status)} · {when(row.created_at)}</option>)}</select></label>
                    {canWrite && <button type="button" className="rd-secondary" onClick={() => { void prepareRevision() }} disabled={busy}>Prepare new revision from current record</button>}
                    {canWrite && <button type="button" className="rd-secondary" onClick={() => { void requestAiAssist() }} disabled={busy || aiBusy || selectedRevision.blockers.length > 0}>{aiBusy ? 'Checking wording…' : 'Suggest wording (public/synthetic only)'}</button>}
                    {canWrite && <button type="button" className="rd-secondary" onClick={() => { void runDraftExport('pdf', 'preview') }} disabled={busy || exportBusy}>Preview PDF</button>}
                    {canAdvocate && selectedRevision.status === 'advocate_approved' && selectedRevision.source_current && <button type="button" className="rd-secondary" onClick={() => { void runDraftExport('pdf', 'approved') }} disabled={busy || exportBusy}>Export approved PDF</button>}
                  </div>
                  {selectedDraft.revisions.length > 1 && (
                    <div className="rd-revision-picker">
                      <label>Compare from<select value={compareFrom || selectedDraft.revisions[0]?.id || ''} onChange={(event) => setCompareFrom(event.target.value)}>{selectedDraft.revisions.map((row) => <option key={row.id} value={row.id}>Rev {row.revision_number} · {statusLabel(row.status)}</option>)}</select></label>
                      <label>Compare to<select value={compareTo || selectedDraft.revisions[selectedDraft.revisions.length - 1]?.id || ''} onChange={(event) => setCompareTo(event.target.value)}>{selectedDraft.revisions.map((row) => <option key={row.id} value={row.id}>Rev {row.revision_number} · {statusLabel(row.status)}</option>)}</select></label>
                      <button type="button" className="rd-secondary" onClick={() => { void runCompare() }} disabled={compareBusy}><GitCompare size={14}/> {compareBusy ? 'Comparing…' : 'Compare revisions'}</button>
                    </div>
                  )}
                  {compareResult && (
                    <div className="rd-alert">
                      <GitCompare size={17}/>
                      <div>
                        <strong>Revision comparison · rev {compareResult.from_revision_number} → rev {compareResult.to_revision_number}</strong>
                        <p>{compareResult.changed_count} paragraph change(s). Higher revisions supersede earlier approvals.</p>
                        {compareResult.changes.length === 0 ? <p>No paragraph text changed between these revisions.</p> : (
                          <ul>
                            {compareResult.changes.map((change, index) => (
                              <li key={index}>
                                <b>{change.heading ?? change.section_key} · {change.change}</b>
                                {change.from_text && <p>Before: {change.from_text}</p>}
                                {change.to_text && <p>After: {change.to_text}</p>}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  )}
                  {selectedRevision.status === 'preliminary_skeleton' && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Preliminary skeleton — not an approved draft</strong><p>This revision is working material only. An authorised advocate must approve this exact content hash before it is described as an approved professional draft.</p></div></div>}
                  {selectedRevision.status === 'advocate_approved' && <div className="rd-alert ok"><CheckCircle2 size={17}/><div><strong>Advocate-approved professional draft</strong><p>Approved by professional authority for content hash {selectedRevision.content_sha256.slice(0, 16)}… {selectedRevision.review_note ? `Note: ${selectedRevision.review_note}` : ''}</p></div></div>}
                  {selectedRevision.status === 'invalidated' && <div className="rd-alert blocked"><AlertTriangle size={17}/><div><strong>Approval invalidated</strong><p>{selectedRevision.invalidated_reason ?? 'A material record or annexure change withdrew this revision approval.'} Prepare a new revision from the current record.</p></div></div>}
                  {selectedRevision.status !== 'invalidated' && !selectedRevision.source_current && <div className="rd-alert blocked"><AlertTriangle size={17}/><div><strong>Source record changed</strong><p>The saved source snapshot is no longer current. Create a new revision before any approval.</p></div></div>}
                </article>

                {selectedRevision.blockers.length > 0 && (
                  <div className="rd-alert blocked" role="alert"><AlertTriangle size={17}/><div><strong>Approval blockers ({selectedRevision.blockers.length})</strong><ul>{selectedRevision.blockers.map((item) => <li key={item}>{item}</li>)}</ul><p>No legal text is supplied for an unresolved requirement. The blocker must be resolved from the record.</p></div></div>
                )}
                {selectedRevision.warnings.length > 0 && (
                  <div className="rd-alert"><AlertTriangle size={17}/><div><strong>Advocate warnings ({selectedRevision.warnings.length})</strong><ul>{selectedRevision.warnings.map((item) => <li key={item}>{item}</li>)}</ul></div></div>
                )}
                {aiError && <div className="rd-alert blocked" role="alert"><ShieldAlert size={17}/><div><strong>Wording assistance refused</strong><p>{aiError}</p><p>Nothing was sent for confidential or restricted matters. No draft text was changed.</p></div></div>}
                {aiSuggestion && (
                  <article className="rd-card">
                    <div className="rd-card-head"><div><span className="rd-kicker">Suggestion only · not applied</span><h2>AI wording comparison</h2></div><span className="rd-pill">{aiSuggestion.validated ? 'Fidelity checks passed' : 'Unvalidated'}</span></div>
                    <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Human review required</strong><p>{aiSuggestion.notice}</p><p>This suggestion was not saved as a revision and did not change any approval. Compare every paragraph with revision hash {aiSuggestion.source_content_sha256.slice(0, 16)}… before preparing a new revision.</p></div></div>
                    <div className="rd-meta-grid compact">
                      <article><span>Model</span><strong>{aiSuggestion.model}</strong><small>Requested {aiSuggestion.requested_model}</small></article>
                      <article><span>Latency</span><strong>{aiSuggestion.latency_ms} ms</strong><small>{aiSuggestion.prompt_tokens ?? '—'} prompt / {aiSuggestion.completion_tokens ?? '—'} completion tokens</small></article>
                      <article><span>Privacy</span><strong>{aiSuggestion.sanitized ? 'Sanitized' : 'No external call'}</strong><small>{aiSuggestion.privacy_entities.length > 0 ? aiSuggestion.privacy_entities.join(', ') : 'No detected entities in trial text'}</small></article>
                      <article><span>Suggestion hash</span><code title={aiSuggestion.suggestion_sha256}>{aiSuggestion.suggestion_sha256.slice(0, 16)}…</code><small>Not an approval target</small></article>
                    </div>
                    {aiSuggestion.changes.length > 0 && <ul>{aiSuggestion.changes.map((change, index) => <li key={index}>{change}</li>)}</ul>}
                    {aiSuggestion.paragraphs.map((paragraph) => (
                      <section key={paragraph.position} className="rd-draft-section">
                        <h3>Paragraph {paragraph.position} · {paragraph.section.replace(/_/g, ' ')}</h3>
                        <div className="rd-paragraph"><div className="rd-paragraph-head"><strong>Record paragraph</strong></div><p>{paragraph.original_text}</p></div>
                        <div className="rd-paragraph"><div className="rd-paragraph-head"><strong>Suggested wording</strong><span className="rd-tag">Not applied</span></div><p>{paragraph.suggested_text}</p></div>
                      </section>
                    ))}
                  </article>
                )}

                <article className="rd-card">
                  <div className="rd-card-head"><div><span className="rd-kicker">Deterministic text</span><h2>Paragraphs and source links</h2></div><span className="rd-pill">{selectedRevision.paragraphs.length} paragraph(s)</span></div>
                  {groupedParagraphs.map((group) => {
                    const sectionLocked = lockedSections.has(group.key)
                    return (
                      <section key={group.key} className="rd-draft-section">
                        <div className="rd-card-head">
                          <h3>{group.title}</h3>
                          <div className="rd-revision-picker">
                            {sectionLocked && <span className="rd-tag"><Lock size={12}/> Locked</span>}
                            {canWrite && isLatestRevision && (
                              <button type="button" className="rd-secondary" onClick={() => { void toggleSectionLock(group.key, sectionLocked) }} disabled={busy}>
                                {sectionLocked ? <><Unlock size={13}/> Unlock section</> : <><Lock size={13}/> Lock section</>}
                              </button>
                            )}
                            {canWrite && isLatestRevision && !sectionLocked && (
                              <button type="button" className="rd-secondary" onClick={() => { void regenerateSection(group.key) }} disabled={busy}>
                                <RefreshCw size={13}/> Regenerate section
                              </button>
                            )}
                          </div>
                        </div>
                        {group.paragraphs.map((paragraph) => {
                          const paragraphReviews = (selectedRevision.paragraph_reviews ?? []).filter((row) => row.paragraph_id === paragraph.id)
                          return (
                            <div key={paragraph.id} id={`draft-paragraph-${paragraph.id}`} className={`rd-paragraph ${paragraph.blocked ? 'blocked' : ''}`}>
                              <div className="rd-paragraph-head">
                                <strong>{paragraph.heading}</strong>
                                {paragraph.chain_step && <span className="rd-tag">{paragraph.chain_step.replace(/_/g, ' ')}</span>}
                                {paragraph.blocked && <span className="rd-stale">Blocked</span>}
                              </div>
                              {editingParagraphId === paragraph.id ? (
                                <div className="rd-form">
                                  <label>Edit paragraph<textarea value={editText} onChange={(event) => setEditText(event.target.value)} /></label>
                                  <div className="rd-revision-picker">
                                    <button type="button" className="rd-secondary" onClick={() => { void saveParagraphEdit(paragraph.id) }} disabled={busy}>Save as new revision</button>
                                    <button type="button" className="rd-secondary" onClick={() => { setEditingParagraphId(null); setEditText('') }} disabled={busy}>Cancel</button>
                                  </div>
                                </div>
                              ) : (
                                <p>{paragraph.text}</p>
                              )}
                              {(paragraph.finding_ids.length > 0 || paragraph.evidence_links.length > 0 || paragraph.authority_link_ids.length > 0) && (
                                <div className="rd-links">
                                  {paragraph.finding_ids.length > 0 && <span>Findings: {paragraph.finding_ids.map((id) => id.slice(0, 8)).join(', ')}</span>}
                                  {paragraph.evidence_links.map((link, index) => <span key={index}>Evidence: doc {link.document_id.slice(0, 8)}… v{link.document_version_id.slice(0, 8)}… p.{link.page_number ?? '—'}</span>)}
                                  {paragraph.authority_link_ids.length > 0 && <span>Authorities: {paragraph.authority_link_ids.map((id) => id.slice(0, 8)).join(', ')}</span>}
                                </div>
                              )}
                              {canWrite && isLatestRevision && selectedRevision.status !== 'invalidated' && (
                                <div className="rd-revision-picker">
                                  {!sectionLocked && editingParagraphId !== paragraph.id && (
                                    <button type="button" className="rd-secondary" onClick={() => { setEditingParagraphId(paragraph.id); setEditText(paragraph.text); setNotice(null); setError(null) }} disabled={busy}>
                                      <Pencil size={13}/> Edit paragraph
                                    </button>
                                  )}
                                  {canAdvocate && paragraphReviewFor !== paragraph.id && (
                                    <button type="button" className="rd-secondary" onClick={() => { setParagraphReviewFor(paragraph.id); setParagraphReviewNote(''); setParagraphReviewDecision('approved'); setNotice(null); setError(null) }} disabled={busy}>
                                      Review paragraph
                                    </button>
                                  )}
                                </div>
                              )}
                              {paragraphReviews.map((review) => (
                                <div key={review.id} className={`rd-comment ${review.stale ? '' : 'advocate'}`}>
                                  <b>Point-wise: {statusLabel(review.decision)} · {review.stale ? 'stale' : 'current'}</b>
                                  <p>{review.note}</p>
                                  <small>{when(review.created_at)} · state {review.paragraph_state_sha256.slice(0, 10)}…{review.stale && review.stale_reasons.length > 0 ? ` · ${review.stale_reasons.join(', ')}` : ''}</small>
                                </div>
                              ))}
                              {canAdvocate && paragraphReviewFor === paragraph.id && (
                                <form className="rd-form" onSubmit={(event) => { void submitParagraphReview(event, paragraph) }}>
                                  <div className="rd-form-row">
                                    <label>Point-wise decision<select value={paragraphReviewDecision} onChange={(event) => setParagraphReviewDecision(event.target.value as typeof paragraphReviewDecision)}>
                                      <option value="approved">Approved</option>
                                      <option value="changes_requested">Changes requested</option>
                                      <option value="rejected">Rejected</option>
                                    </select></label>
                                  </div>
                                  <label>Paragraph note<textarea value={paragraphReviewNote} onChange={(event) => setParagraphReviewNote(event.target.value)} placeholder="Bind this review to the exact paragraph, evidence and authority state." /></label>
                                  <div className="rd-revision-picker">
                                    <button type="submit" disabled={busy}>Record review on state {paragraph.state_sha256.slice(0, 10)}…</button>
                                    <button type="button" className="rd-secondary" onClick={() => { setParagraphReviewFor(null); setParagraphReviewNote('') }} disabled={busy}>Cancel</button>
                                  </div>
                                </form>
                              )}
                              {selectedRevision.comments.filter((row) => row.paragraph_id === paragraph.id).map((comment) => (
                                <div key={comment.id} className={`rd-comment ${comment.kind === 'advocate_correction' ? 'advocate' : ''}`}><b>{comment.kind === 'advocate_correction' ? 'Advocate correction' : 'Staff comment'}</b><p>{comment.text}</p><small>{when(comment.created_at)}</small></div>
                              ))}
                            </div>
                          )
                        })}
                      </section>
                    )
                  })}
                  {generalComments.length > 0 && (
                    <div className="rd-comments-general">
                      <h3>Revision comments</h3>
                      {generalComments.map((comment) => <div key={comment.id} className={`rd-comment ${comment.kind === 'advocate_correction' ? 'advocate' : ''}`}><b>{comment.kind === 'advocate_correction' ? 'Advocate correction' : 'Staff comment'}</b><p>{comment.text}</p><small>{when(comment.created_at)}</small></div>)}
                    </div>
                  )}
                </article>

                {canWrite && (
                  <form className="rd-card rd-form" onSubmit={submitComment}>
                    <div className="rd-card-head"><div><span className="rd-kicker">Revision notes</span><h2>Add a staff comment{canAdvocate ? ' or advocate correction' : ''}</h2></div></div>
                    <div className="rd-form-row">
                      {canAdvocate && <label>Kind<select value={commentKind} onChange={(event) => setCommentKind(event.target.value as typeof commentKind)}><option value="staff_comment">Staff comment</option><option value="advocate_correction">Advocate correction</option></select></label>}
                      <label>Paragraph (optional)<select value={commentParagraphId} onChange={(event) => setCommentParagraphId(event.target.value)}><option value="">Whole revision</option>{selectedRevision.paragraphs.map((paragraph) => <option key={paragraph.id} value={paragraph.id}>{paragraph.heading}</option>)}</select></label>
                    </div>
                    <label>Comment<textarea value={commentText} onChange={(event) => setCommentText(event.target.value)} placeholder="Record a correction, missing evidentiary link or drafting improvement…" maxLength={8000}/></label>
                    <button type="submit" disabled={busy}>Record comment</button>
                  </form>
                )}

                {canAdvocate ? (
                  <form className="rd-card rd-form" onSubmit={submitReview}>
                    <div className="rd-card-head"><div><span className="rd-kicker">Professional authority</span><h2>Review revision {selectedRevision.revision_number}</h2></div><span className="rd-pill">Exact hash</span></div>
                    <label>Decision<select value={reviewDecision} onChange={(event) => setReviewDecision(event.target.value as typeof reviewDecision)}><option value="advocate_approved">Advocate approved</option><option value="changes_requested">Changes requested</option><option value="rejected">Rejected</option><option value="returned_to_staff">Returned to staff</option></select></label>
                    <label>Advocate note<textarea value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Record the professional reason for approving or returning this exact revision…" maxLength={8000}/></label>
                    <button type="submit" disabled={busy || selectedRevision.status === 'invalidated' || !selectedRevision.source_current}>Record decision on content hash {selectedRevision.content_sha256.slice(0, 12)}…</button>
                    {selectedRevision.blockers.length > 0 && <small>Approval will be refused by the server while blockers remain.</small>}
                  </form>
                ) : !isViewer && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Advocate approval locked</strong><p>Staff and contributor memberships can prepare drafts and comments. Only a member with professional authority can record an exact-version draft approval.</p></div></div>}
                {isViewer && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Read-only access</strong><p>Viewer accounts can read drafts and annexures but cannot prepare revisions, comment or approve.</p></div></div>}
              </>
            )}
          </div>
        </div>
      ) : (
        <div className="rd-content">
          <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Annexures and chronology</strong><p>Group transaction-related records by their recorded transaction date only. Every item keeps its exact document version, page, authority level and date. Missing documents and contradictions stay visible; modifying an annexure invalidates dependent approvals.</p></div></div>
          <div className="rd-annexure-layout">
            {canWrite && (
              <div className="rd-side">
                <form className="rd-card rd-form" onSubmit={submitBundle}>
                  <div className="rd-card-head"><div><span className="rd-kicker">New bundle</span><h2>Create transaction annexure</h2></div></div>
                  <label>Title<input value={bundleTitle} onChange={(event) => setBundleTitle(event.target.value)} placeholder="Disputed purchase — March 2022" required minLength={3} maxLength={240}/></label>
                  <div className="rd-form-row">
                    <label>Regime<select value={bundleRegime} onChange={(event) => setBundleRegime(event.target.value as typeof bundleRegime)}><option value="gst">GST</option><option value="income_tax">Income Tax</option></select></label>
                    <label>Transaction reference<input value={bundleRef} onChange={(event) => setBundleRef(event.target.value)} placeholder="INV/22-23/104" maxLength={120}/></label>
                  </div>
                  <label>Narrative<textarea value={bundleNarrative} onChange={(event) => setBundleNarrative(event.target.value)} placeholder="What this transaction set records and why it is grouped…" maxLength={8000}/></label>
                  <label>Missing documents (one per line)<textarea value={bundleMissing} onChange={(event) => setBundleMissing(event.target.value)} placeholder="Supplier confirmation&#10;Bank statement page 2"/></label>
                  <label>Contradictions (one per line)<textarea value={bundleContradictions} onChange={(event) => setBundleContradictions(event.target.value)} placeholder="Ledger date differs from invoice date"/></label>
                  <button type="submit" disabled={busy}>Create annexure</button>
                </form>
              </div>
            )}
            <div className="rd-content">
              <article className="rd-card">
                <div className="rd-card-head"><div><span className="rd-kicker">Recorded bundles</span><h2>Annexure index</h2></div><span className="rd-pill">{bundles.length} bundle(s)</span></div>
                {bundles.length === 0 ? <p className="rd-muted">No evidence bundle is recorded yet.</p> : (
                  <div className="rd-bundle-list">
                    {bundles.map((bundle) => (
                      <div key={bundle.id} className="rd-bundle">
                        <div className="rd-card-head">
                          <div><span className="rd-kicker">{bundle.annexure_reference} · {bundle.regime.replace('_', ' ')}</span><h3>{bundle.title}</h3></div>
                          <span className={`rd-status ${bundle.reviewer_decision === 'accepted' ? 'advocate_approved' : bundle.reviewer_decision === 'pending' ? 'preliminary_skeleton' : 'invalidated'}`}>{statusLabel(bundle.reviewer_decision)}</span>
                        </div>
                        <small>{bundle.transaction_reference || 'No transaction reference'} · {bundle.transaction_date ? when(bundle.transaction_date) : 'No transaction date'} · {bundle.items.length} item(s)</small>
                        {bundle.narrative && <p>{bundle.narrative}</p>}
                        {bundle.items.length > 0 && (
                          <ol className="rd-bundle-items">
                            {bundle.items.map((item) => (
                              <li key={item.id}>
                                <strong>{item.item_type.replace(/_/g, ' ')}</strong> · {when(item.occurred_on)} · page {item.page_number ?? 'not stated'} · authority {item.authority_level.replace(/_/g, ' ')}
                                <small>Document {item.document_id.slice(0, 10)}… · exact version {item.document_version_id.slice(0, 10)}…</small>
                              </li>
                            ))}
                          </ol>
                        )}
                        {bundle.missing_documents.length > 0 && <div className="rd-trace-note"><b>Missing documents:</b> {bundle.missing_documents.join('; ')}</div>}
                        {bundle.contradictions.length > 0 && <div className="rd-trace-note contradicted"><b>Contradictions:</b> {bundle.contradictions.join('; ')}</div>}
                        {bundle.reviewer_note && <p className="rd-quote">Reviewer note: {bundle.reviewer_note}</p>}
                      </div>
                    ))}
                  </div>
                )}
                {bundles.length > 0 && (
                  <div className="rd-revision-picker">
                    <button type="button" className="rd-secondary" onClick={() => { void runAnnexureExport('pdf', 'preview') }} disabled={exportBusy}>Preview annexure index PDF</button>
                    {canAdvocate && <button type="button" className="rd-secondary" onClick={() => { void runAnnexureExport('pdf', 'approved') }} disabled={exportBusy}>Export approved annexure index PDF</button>}
                  </div>
                )}
              </article>

              {canWrite && (
                <form className="rd-card rd-form" onSubmit={submitBundleItem}>
                  <div className="rd-card-head"><div><span className="rd-kicker">Chronology item</span><h2>Add a record to an annexure</h2></div></div>
                  <div className="rd-form-row">
                    <label>Annexure<select value={itemBundleId} onChange={(event) => setItemBundleId(event.target.value)} required><option value="">Select annexure</option>{bundles.map((row) => <option key={row.id} value={row.id}>{row.annexure_reference} · {row.title}</option>)}</select></label>
                    <label>Item type<select value={itemType} onChange={(event) => setItemType(event.target.value)}>{ITEM_TYPES.map((row) => <option key={row} value={row}>{row.replace(/_/g, ' ')}</option>)}</select></label>
                  </div>
                  <div className="rd-form-row">
                    <label>Document<select value={itemDocumentId} onChange={(event) => selectDocument(event.target.value)} required><option value="">Select document</option>{documents.map((row) => <option key={row.id} value={row.id}>{row.title}</option>)}</select></label>
                    <label>Exact version<select value={itemVersionId} onChange={(event) => setItemVersionId(event.target.value)} required><option value="">Select version</option>{itemDocument?.versions.map((row) => <option key={row.id} value={row.id}>v{row.version_number} · {row.original_filename}</option>)}</select></label>
                  </div>
                  <div className="rd-form-row">
                    <label>Transaction date<input type="date" value={itemDate} onChange={(event) => setItemDate(event.target.value)} required/></label>
                    <label>Page number<input type="number" min={1} max={20000} value={itemPage} onChange={(event) => setItemPage(event.target.value)} placeholder="Page"/></label>
                    <label>Evidence authority<select value={itemAuthority} onChange={(event) => setItemAuthority(event.target.value)}>{AUTHORITY_LEVELS.map((row) => <option key={row} value={row}>{row.replace(/_/g, ' ')}</option>)}</select></label>
                  </div>
                  <button type="submit" disabled={busy || bundles.length === 0 || documents.length === 0}>Add item to annexure</button>
                  {documents.length === 0 && <small>Upload a document in the Documents workspace before adding annexure items.</small>}
                </form>
              )}

              {canAdvocate ? (
                <form className="rd-card rd-form" onSubmit={submitBundleReview}>
                  <div className="rd-card-head"><div><span className="rd-kicker">Professional review</span><h2>Review an annexure</h2></div></div>
                  <div className="rd-form-row">
                    <label>Annexure<select value={bundleReviewId} onChange={(event) => setBundleReviewId(event.target.value)} required><option value="">Select annexure</option>{bundles.map((row) => <option key={row.id} value={row.id}>{row.annexure_reference} · {row.title}</option>)}</select></label>
                    <label>Decision<select value={bundleReviewDecision} onChange={(event) => setBundleReviewDecision(event.target.value as typeof bundleReviewDecision)}><option value="accepted">Accepted</option><option value="changes_required">Changes required</option><option value="rejected">Rejected</option></select></label>
                  </div>
                  <label>Reviewer note<textarea value={bundleReviewNote} onChange={(event) => setBundleReviewNote(event.target.value)} placeholder="Record what was checked against the exact document versions…" maxLength={8000}/></label>
                  <div className="rd-form-row">
                    <label>Missing documents (one per line)<textarea value={bundleReviewMissing} onChange={(event) => setBundleReviewMissing(event.target.value)}/></label>
                    <label>Contradictions (one per line)<textarea value={bundleReviewContradictions} onChange={(event) => setBundleReviewContradictions(event.target.value)}/></label>
                  </div>
                  <button type="submit" disabled={busy || bundles.length === 0}>Record annexure review</button>
                </form>
              ) : !isViewer && <div className="rd-alert"><ShieldAlert size={17}/><div><strong>Annexure review locked</strong><p>Only a member with professional authority can record the reviewer decision on an annexure.</p></div></div>}
            </div>
          </div>
        </div>
      )}

      <p className="rd-footnote">Prepared for {user.display_name}. BlackCoat never files, sends or communicates a draft. Any approved draft is a professional work product that still requires the advocate's final authority before use.</p>
    </section>
  )
}
