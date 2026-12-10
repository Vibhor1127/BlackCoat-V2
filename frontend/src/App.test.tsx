import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from './App'

const response = {
  query: 'Identify missing evidence',
  answer: 'A development-only evidence analysis.',
  limitations: ['Professional verification is mandatory.'],
  sources: [{
    source_id: 'synthetic-gst-001',
    authority: 'Synthetic demonstration source',
    title: 'Illustrative GST Notice Procedure',
    citation: 'Demo § 1',
    passage: 'Identify each allegation and supporting evidence.',
    source_url: 'urn:blackcoat:synthetic:gst-001',
    verified: false,
  }],
  guard: { allowed: true, code: 'LOCAL_RESEARCH_ALLOWED', reason: 'Allowed' },
}

describe('research workspace', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('labels development-safe synthetic mode', () => {
    render(<App />)
    expect(screen.getByText('Development-safe mode')).toBeInTheDocument()
    expect(screen.getByText(/Synthetic sources only/)).toBeInTheDocument()
  })

  it('submits the question to the backend and renders its evidence', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    render(<App />)
    const button = screen.getByRole('button', { name: /research/i })
    expect(button).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Research question'), {
      target: { value: 'Identify missing evidence' },
    })
    fireEvent.click(button)
    expect(screen.getByRole('status')).toHaveTextContent(/reviewing/i)
    await waitFor(() => expect(screen.getByText('Evidence analysis')).toBeInTheDocument())
    expect(fetch).toHaveBeenCalledWith('/api/v1/research', expect.objectContaining({ method: 'POST' }))
    expect(screen.getByText('Unverified · synthetic')).toBeInTheDocument()
  })

  it('shows an accessible error when the backend rejects the request', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Development access header required' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    render(<App />)
    fireEvent.change(screen.getByLabelText('Research question'), {
      target: { value: 'Identify missing evidence' },
    })
    fireEvent.click(screen.getByRole('button', { name: /research/i }))
    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument())
    expect(screen.getByText('Development access header required')).toBeInTheDocument()
  })
})
