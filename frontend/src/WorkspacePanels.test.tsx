import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppealWorkspace } from './AppealWorkspace'
import { MatterBriefPanel } from './MatterBriefPanel'

const user = { id: 'u1', email: 'advocate@example.test', display_name: 'Test Advocate', role: 'advocate' }
const matter = {
  id: 'm1',
  reference: 'GST-BRIEF-1',
  title: 'Synthetic GST matter',
  jurisdiction: 'UP GST',
  stage: 'adjudication',
  matter_role: 'owner',
  professional_authority: true,
}

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}

const brief = {
  matter_id: 'm1',
  generated_at: '2026-12-19T10:00:00Z',
  progressive_disclosure: true,
  provenance_classes: ['departmental_allegation', 'documentary_evidence'],
  notice: 'Preliminary, locally processed case understanding.',
  human_review_required: true,
  legal_conclusions_made: false,
  overview: {
    '1_what_the_case_is_about': { summary: 'Notices identified: DRC-01.', provenance: 'documentary_evidence' },
    '4_amount_involved': { summary: 'Recorded allegation amounts total 100.0. No liability is admitted.', provenance: 'departmental_allegation' },
  },
  details: {
    allegations: [{ reference: 'ALG-1', text: 'Excess input tax credit alleged.', provenance: 'departmental_allegation' }],
    missing_information: ['Bank statement page 2'],
  },
}

const manifest = {
  matter_id: 'm1',
  generated_at: '2026-12-19T10:00:00Z',
  documents: [
    {
      document_id: 'd1',
      document_version_id: 'v1',
      version_number: 1,
      original_filename: 'drc01.pdf',
      page_number: 1,
      extraction_method: 'ocr',
      extractor: 'tesseract',
      extraction_confidence: 0.4,
      processing_status: 'unreadable',
      evidence_references: [],
      unresolved_problems: ['empty_text', 'ocr_uncertain'],
    },
  ],
  summary: {
    document_count: 1,
    version_count: 1,
    page_rows: 1,
    pages_needing_review: 1,
    by_status: { unreadable: 1 },
  },
  never_silently_ignore_page: true,
}

const understanding = {
  matter_id: 'm1',
  generated_at: '2026-12-19T10:00:00Z',
  provenance_classes: ['documentary_evidence'],
  identities: {
    taxpayer: {
      names: ['Synthetic Traders'],
      gstins: ['09ABCDE1234F1Z5'],
      pans: [],
      extraction_state: 'unverified_extraction',
    },
  },
  periods: { recorded_periods: ['2024-25'] },
  proceedings: [],
  departmental_allegations: [],
  chronology: [],
  demand_breakup: {},
  documentary_evidence: { finding_evidence: [], bundle_item_count: 0 },
  contradictions: [],
  missing_information: ['Bank statement page 2'],
  potential_issues: { procedural: [], substantive: [] },
  financial_reconciliation: {},
  page_manifest_summary: manifest.summary,
  unresolved_extraction_problems: [],
  checklist_open_items: [],
  local_processing_only: true,
  external_model_used: false,
  human_review_required: true,
  legal_conclusions_made: false,
}

const gstBranches = {
  regime: 'gst',
  branches: { gst: [{ key: 'first_appeal', label: 'First appeal', stage: 'appeal' }] },
  sequence_is_mandatory: false,
  notice: 'Possible procedural branches only. Not every branch applies.',
}

const incomeBranches = {
  regime: 'income_tax',
  branches: {
    income_tax_1961: [{ key: 'first_appeal', label: 'First appeal', stage: 'appeal' }],
    income_tax_2025: [{ key: 'first_appeal', label: 'First appeal', stage: 'appeal' }],
  },
  sequence_is_mandatory: false,
  notice: 'Possible procedural branches only. Not every branch applies.',
}

describe('case brief and appeal workspaces', () => {
  beforeEach(() => { vi.stubGlobal('fetch', vi.fn()) })
  afterEach(() => { vi.unstubAllGlobals() })

  it('shows case brief overview, unreadable pages and unverified extraction labels', async () => {
    vi.mocked(fetch).mockImplementation((input) => {
      const path = String(input)
      if (path.includes('/case-brief')) return json(brief)
      if (path.includes('/understanding')) return json(understanding)
      if (path.includes('/processing-manifest')) return json(manifest)
      return json({ detail: 'Not found' }, 404)
    })
    render(<MatterBriefPanel matter={matter} user={user} />)
    expect(await screen.findByText('Notices identified: DRC-01.')).toBeInTheDocument()
    expect(screen.getByText(/No liability is admitted/)).toBeInTheDocument()
    expect(screen.getByText(/Preliminary, locally processed case understanding/)).toBeInTheDocument()
    expect(screen.getAllByText(/empty_text, ocr_uncertain/).length).toBeGreaterThan(0)
    expect(screen.getByText(/No page or version is silently hidden/)).toBeInTheDocument()
    expect(screen.getByText(/Identities come from unverified extraction/)).toBeInTheDocument()
    expect(screen.getByText(/Departmental Allegation/)).toBeInTheDocument()
  })

  it('keeps GST pre-deposit blocked and shows the Income Tax corpus limitation', async () => {
    vi.mocked(fetch).mockImplementation((input) => {
      const path = String(input)
      if (path.includes('/branches')) {
        return json(path.includes('income_tax') ? incomeBranches : gstBranches)
      }
      if (path.includes('/remedy-assessments')) return json([])
      if (path.includes('/delay-condonation')) return json([])
      if (path.includes('/pre-deposit')) return json([])
      return json({ detail: 'Not found' }, 404)
    })
    render(<AppealWorkspace matter={matter} user={user} />)
    expect(await screen.findByText('First appeal')).toBeInTheDocument()
    expect(screen.getByText(/GST statutory authority limitation/)).toBeInTheDocument()
    expect(screen.getByText(/Pre-deposit · blocked by design/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Applicable legislation'), { target: { value: 'income_tax_1961' } })
    expect(await screen.findByText(/Legal verification limitation/)).toBeInTheDocument()
    expect(screen.getByText(/Provisions from the other\s+Act are never substituted/)).toBeInTheDocument()
  })
})
