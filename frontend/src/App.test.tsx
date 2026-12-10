import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from './App'

const user = { id: 'user-1', email: 'staff@example.test', display_name: 'Test Staff', role: 'staff' }
const matter = { id: 'matter-1', reference: 'GST-TEST-1', title: 'Synthetic GST appeal', jurisdiction: 'UP GST' }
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
})
