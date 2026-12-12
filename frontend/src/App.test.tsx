import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from './App'

const user = { id: 'user-1', email: 'staff@example.test', display_name: 'Test Staff', role: 'staff' }
const matter = { id: 'matter-1', reference: 'GST-TEST-1', title: 'Synthetic GST appeal', jurisdiction: 'UP GST' }
const documentRecord = { id: 'doc-1', matter_id: 'matter-1', title: 'Synthetic DRC-01', approval_state: 'unreviewed', versions: [{ id: 'v-1', version_number: 1, original_filename: 'drc-01.pdf', media_type: 'application/pdf', size_bytes: 2048, sha256: 'a'.repeat(64), processing_state: 'pending', uploaded_by_id: 'user-2', approvals: [] }, { id: 'v-2', version_number: 2, original_filename: 'drc-01-reply.pdf', media_type: 'application/pdf', size_bytes: 4096, sha256: 'b'.repeat(64), processing_state: 'available', uploaded_by_id: 'user-2', approvals: [] }] }
const reviewerMatter = { ...matter, matter_role: 'reviewer' }
const reviewableDocument = { id: 'doc-2', matter_id: 'matter-1', title: 'Synthetic adjudication order', approval_state: 'unreviewed', versions: [{ id: 'r-1', version_number: 1, original_filename: 'order.pdf', media_type: 'application/pdf', size_bytes: 512, sha256: 'c'.repeat(64), processing_state: 'pending', uploaded_by_id: 'user-2', approvals: [] }] }
const approvalRecord = { id: 'appr-1', version_id: 'r-1', version_number: 1, decision: 'approved', note: null, approver_user_id: 'user-1', created_at: '2026-12-12T10:00:00Z', superseded: false }
const timelineEvents = [{ id: 'e-1', event_type: 'document.created', actor_user_id: 'user-1', subject_type: 'document', subject_id: 'doc-1', detail: { version: 1 } }, { id: 'e-2', event_type: 'document.version_created', actor_user_id: 'user-1', subject_type: 'document_version', subject_id: 'v-2', detail: { version: 2 } }]
const result = { query: 'Identify missing evidence', answer: 'A development-only evidence analysis.', limitations: ['Professional verification is mandatory.'], sources: [{ source_id: 'source-1', authority: 'Synthetic source', title: 'Illustrative procedure', citation: 'Demo § 1', passage: 'Identify each allegation.', source_url: 'urn:test', verified: false }], guard: { allowed: true, code: 'LOCAL_RESEARCH_ALLOWED', reason: 'Allowed' } }

function json(body: unknown, status = 200) { return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })) }

describe('authenticated workspace', () => {
  beforeEach(() => { vi.stubGlobal('fetch', vi.fn()) })
  afterEach(() => { vi.unstubAllGlobals() })

  it('shows login when no valid session exists', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(await json({ detail: 'Authentication required' }, 401))
    render(<App />)
    expect(await screen.findByRole('heading', { name: /sign in to your/i })).toBeInTheDocument()
    expect(screen.getByText(/Matter access is checked/)).toBeInTheDocument()
  })

  it('logs in and shows only server-authorised matters', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json({ detail: 'Authentication required' }, 401))
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([matter]))
    render(<App />)
    await screen.findByRole('heading', { name: /sign in to your/i })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: user.email } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'staff-test-password' } })
    fireEvent.click(screen.getByRole('button', { name: /sign in securely/i }))
    expect(await screen.findByText('GST-TEST-1')).toBeInTheDocument()
    expect(screen.getByText('Synthetic GST appeal')).toBeInTheDocument()
  })

  it('selects a matter and runs synthetic research', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([matter]))
      .mockResolvedValueOnce(await json(result))
    render(<App />)
    fireEvent.click(await screen.findByText('GST-TEST-1'))
    const question = screen.getByLabelText('Research question')
    fireEvent.change(question, { target: { value: 'Identify missing evidence' } })
    const researchForm = question.closest('form')
    expect(researchForm).not.toBeNull()
    fireEvent.click(within(researchForm as HTMLFormElement).getByRole('button', { name: /^research$/i }))
    await waitFor(() => expect(screen.getByText('Evidence analysis')).toBeInTheDocument())
    expect(screen.getByText('Unverified · synthetic')).toBeInTheDocument()
  })

  it('logs out with credentials and CSRF header', async () => {
    document.cookie = 'blackcoat_csrf=test-csrf-token'
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([matter]))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: /sign out/i }))
    await screen.findByRole('heading', { name: /sign in to your/i })
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/auth/logout', expect.objectContaining({ method: 'POST', credentials: 'include', headers: { 'X-CSRF-Token': 'test-csrf-token' } }))
  })

  it('lists matter documents and shows version history and audit timeline', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([matter]))
      .mockResolvedValueOnce(await json([documentRecord]))
      .mockResolvedValueOnce(await json(documentRecord))
      .mockResolvedValueOnce(await json(timelineEvents))
    render(<App />)
    fireEvent.click(await screen.findByText('GST-TEST-1'))
    fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: /documents/i }))
    const entry = await screen.findByRole('button', { name: /synthetic drc-01/i })
    expect(within(entry).getByText(/2 versions/)).toBeInTheDocument()
    fireEvent.click(entry)
    expect(await screen.findByRole('heading', { name: 'Version history' })).toBeInTheDocument()
    expect(screen.getByRole('rowheader', { name: 'v2' })).toBeInTheDocument()
    expect(screen.getByText('document.version_created')).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/api/v1/matters/matter-1/documents/doc-1/timeline', expect.objectContaining({ credentials: 'include' }))
  })

  it('shows a restricted notice when the matter role cannot read the audit timeline', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([matter]))
      .mockResolvedValueOnce(await json([documentRecord]))
      .mockResolvedValueOnce(await json(documentRecord))
      .mockResolvedValueOnce(await json({ detail: 'Action not permitted for matter role' }, 403))
    render(<App />)
    fireEvent.click(await screen.findByText('GST-TEST-1'))
    fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: /documents/i }))
    fireEvent.click(await screen.findByRole('button', { name: /synthetic drc-01/i }))
    expect(await screen.findByText(/Audit history is restricted for your matter role/)).toBeInTheDocument()
    expect(screen.queryByText('document.created')).not.toBeInTheDocument()
  })

  it('lets a reviewer approve the latest version with CSRF protection', async () => {
    document.cookie = 'blackcoat_csrf=csrf-token'
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([reviewerMatter]))
      .mockResolvedValueOnce(await json([reviewableDocument]))
      .mockResolvedValueOnce(await json(reviewableDocument))
      .mockResolvedValueOnce(await json([]))
      .mockResolvedValueOnce(await json(approvalRecord, 201))
      .mockResolvedValueOnce(await json({ ...reviewableDocument, approval_state: 'approved', versions: [{ ...reviewableDocument.versions[0], approvals: [approvalRecord] }] }))
    render(<App />)
    fireEvent.click(await screen.findByText('GST-TEST-1'))
    fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: /documents/i }))
    fireEvent.click(await screen.findByRole('button', { name: /synthetic adjudication order/i }))
    fireEvent.click(await screen.findByRole('button', { name: /approve version/i }))
    await waitFor(() => expect(screen.queryByRole('button', { name: /approve version/i })).not.toBeInTheDocument())
    expect(fetch).toHaveBeenCalledWith('/api/v1/matters/matter-1/documents/doc-2/versions/r-1/approvals', expect.objectContaining({ method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': 'csrf-token' }, body: JSON.stringify({ decision: 'approved', note: null }) }))
    expect(screen.getByText(/An approval applies to one exact version/)).toBeInTheDocument()
  })

  it('does not offer review controls to a viewer role', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(await json(user))
      .mockResolvedValueOnce(await json([{ ...matter, matter_role: 'viewer' }]))
      .mockResolvedValueOnce(await json([reviewableDocument]))
      .mockResolvedValueOnce(await json(reviewableDocument))
      .mockResolvedValueOnce(await json([]))
    render(<App />)
    fireEvent.click(await screen.findByText('GST-TEST-1'))
    fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: /documents/i }))
    fireEvent.click(await screen.findByRole('button', { name: /synthetic adjudication order/i }))
    expect(await screen.findByRole('heading', { name: 'Version history' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /approve version/i })).not.toBeInTheDocument()
  })
})
