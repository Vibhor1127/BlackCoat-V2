import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  DraftDocumentView,
  EvidenceBundleView,
  GroundedAnswerView,
  LegalPassageHit,
  LegalSourceDetail,
  MatterView,
  ProfessionalEvaluationView,
  UserView,
  WorkflowView,
} from './api'

vi.mock('./api', () => ({
  addBundleItem: vi.fn(),
  addDraftComment: vi.fn(),
  changeStage: vi.fn(),
  correctLegalPassage: vi.fn(),
  createBundle: vi.fn(),
  createDraft: vi.fn(),
  createDraftRevision: vi.fn(),
  createProfessionalEvaluation: vi.fn(),
  createReportReview: vi.fn(),
  exportAnnexures: vi.fn(),
  exportDraft: vi.fn(),
  getDraft: vi.fn(),
  getDraftTemplates: vi.fn(),
  getInvestigationReport: vi.fn(),
  getLegalSource: vi.fn(),
  getWorkflow: vi.fn(),
  legalSection: vi.fn(),
  legalSourceDocumentUrl: vi.fn((versionId: string) => `/api/v1/legal/versions/${versionId}/document`),
  listBundles: vi.fn(),
  listDocuments: vi.fn(),
  listDrafts: vi.fn(),
  listEvaluationScenarios: vi.fn(),
  listLegalSources: vi.fn(),
  listProfessionalEvaluations: vi.fn(),
  recordWorkflowApproval: vi.fn(),
  requestDraftAiAssist: vi.fn(),
  requestGroundedAnswer: vi.fn(),
  reviewBundle: vi.fn(),
  reviewDraftRevision: vi.fn(),
  reviewLegalPassage: vi.fn(),
  reviewLegalVersion: vi.fn(),
  searchLegalPassages: vi.fn(),
  supersedeLegalVersion: vi.fn(),
  updateChecklistItem: vi.fn(),
  verifyLegalCitation: vi.fn(),
}))

import {
  correctLegalPassage,
  createProfessionalEvaluation,
  exportAnnexures,
  exportDraft,
  getDraftTemplates,
  getLegalSource,
  getWorkflow,
  listBundles,
  listDocuments,
  listDrafts,
  listEvaluationScenarios,
  listLegalSources,
  listProfessionalEvaluations,
  requestGroundedAnswer,
  searchLegalPassages,
  supersedeLegalVersion,
} from './api'
import { DraftingWorkspace } from './DraftingWorkspace'
import { GroundedAnswerWorkspace } from './GroundedAnswerWorkspace'
import { LegalResearch } from './LegalResearch'
import { ProfessionalEvaluationCard } from './ReportWorkspace'
import { WorkflowPanel } from './WorkflowPanel'

const advocate: UserView = {
  id: 'u1',
  email: 'advocate@example.test',
  display_name: 'Advocate',
  role: 'admin',
}
const matter: MatterView = {
  id: 'm1',
  reference: 'GST-1',
  title: 'ITC mismatch',
  jurisdiction: 'UP GST',
  stage: 'notice_received',
  matter_role: 'owner',
  professional_authority: true,
}
const SHA = 'a'.repeat(64)

beforeEach(() => {
  vi.clearAllMocks()
})

function draft(status = 'advocate_approved', invalidatedReason: string | null = null): DraftDocumentView {
  return {
    id: 'draft-1',
    matter_id: 'm1',
    draft_type: 'gst_notice_reply',
    template_label: 'GST notice reply',
    title: 'Reply to synthetic notice',
    status,
    current_revision_number: 1,
    created_by_id: 'u1',
    created_at: '2026-12-18T10:00:00Z',
    updated_at: '2026-12-18T10:00:00Z',
    source_snapshot_sha256: SHA,
    filing_ready: false,
    filing_permitted: false,
    notice: 'Draft is not filed.',
    revisions: [
      {
        id: 'rev-1',
        draft_id: 'draft-1',
        revision_number: 1,
        status,
        stored_status: status,
        template_key: 'gst_notice_reply',
        content_sha256: SHA,
        source_current: true,
        blockers: [],
        warnings: [],
        reviewed_by_id: 'u1',
        reviewed_at: '2026-12-18T10:00:00Z',
        review_note: 'Reviewed synthetic facts.',
        invalidated_at: invalidatedReason ? '2026-12-18T11:00:00Z' : null,
        invalidated_reason: invalidatedReason,
        created_by_id: 'u1',
        created_at: '2026-12-18T10:00:00Z',
        paragraphs: [
          {
            id: 'p1',
            position: 1,
            section_key: 'preliminary',
            section_title: 'Preliminary',
            heading: 'Introduction',
            chain_step: 'facts',
            text: 'The notice is challenged on synthetic grounds.',
            finding_ids: [],
            evidence_links: [],
            authority_link_ids: [],
            blocked: false,
          },
        ],
        comments: [],
      },
    ],
  }
}

const bundle: EvidenceBundleView = {
  id: 'bundle-1',
  matter_id: 'm1',
  annexure_reference: 'ANNEXURE-1',
  title: 'Synthetic invoice bundle',
  regime: 'GST',
  transaction_reference: 'INV-1',
  transaction_date: '2026-04-01',
  narrative: 'Synthetic transaction.',
  reviewer_decision: 'accepted',
  reviewer_note: null,
  missing_documents: [],
  contradictions: [],
  reviewed_by_id: 'u1',
  reviewed_at: null,
  created_at: '2026-12-18T10:00:00Z',
  items: [],
}

function setupDrafting(workspaceDraft: DraftDocumentView) {
  vi.mocked(getDraftTemplates).mockResolvedValue({
    required_chain: [],
    templates: [
      {
        key: 'gst_notice_reply',
        label: 'GST notice reply',
        family: 'primary',
        description: 'Synthetic template',
        sections: ['preliminary'],
        blocked_by_default: false,
      },
    ],
    notice: 'Synthetic templates only.',
  })
  vi.mocked(listDrafts).mockResolvedValue([workspaceDraft])
  vi.mocked(listBundles).mockResolvedValue([bundle])
  vi.mocked(listDocuments).mockResolvedValue([])
}

describe('draft and annexure exports', () => {
  it('calls preview and approved exports with the exact revisions and bundle ids', async () => {
    setupDrafting(draft())
    vi.mocked(exportDraft).mockResolvedValue('synthetic-appeal-preview.pdf')
    vi.mocked(exportAnnexures).mockResolvedValue('annexure-index-preview.pdf')
    render(<DraftingWorkspace matter={matter} user={advocate} />)

    const preview = await screen.findByRole('button', { name: 'Preview PDF' })
    fireEvent.click(preview)
    await waitFor(() =>
      expect(exportDraft).toHaveBeenCalledWith('m1', {
        draft_id: 'draft-1',
        revision_id: 'rev-1',
        format: 'pdf',
        status: 'preview',
      }),
    )
    expect(await screen.findByText(/Export generated: synthetic-appeal-preview.pdf/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Export approved PDF' }))
    await waitFor(() =>
      expect(exportDraft).toHaveBeenLastCalledWith('m1', {
        draft_id: 'draft-1',
        revision_id: 'rev-1',
        format: 'pdf',
        status: 'approved',
      }),
    )

    fireEvent.click(screen.getByRole('tab', { name: /Annexures & chronology/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Preview annexure index PDF' }))
    await waitFor(() =>
      expect(exportAnnexures).toHaveBeenCalledWith('m1', {
        format: 'pdf',
        status: 'preview',
        bundle_ids: ['bundle-1'],
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Export approved annexure index PDF' }))
    await waitFor(() =>
      expect(exportAnnexures).toHaveBeenLastCalledWith('m1', {
        format: 'pdf',
        status: 'approved',
        bundle_ids: ['bundle-1'],
      }),
    )
  })

  it('shows an invalidated approval so the advocate must review again', async () => {
    setupDrafting(draft('invalidated', 'Late synthetic evidence changed the facts.'))
    render(<DraftingWorkspace matter={matter} user={advocate} />)
    expect(await screen.findByText(/Late synthetic evidence changed the facts/)).toBeTruthy()
    expect(screen.getByText(/Approval invalidated/i)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Export approved PDF' })).toBeNull()
  })

  it('hides approved export controls from a viewer', async () => {
    setupDrafting(draft())
    render(<DraftingWorkspace matter={{ ...matter, matter_role: 'viewer', professional_authority: false }} user={advocate} />)
    await screen.findByRole('button', { name: 'Preview PDF' }).catch(() => null)
    expect(screen.queryByRole('button', { name: 'Export approved PDF' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Preview PDF' })).toBeNull()
  })
})

function legalVersion(id: string, label: string) {
  return {
    id,
    version_label: label,
    sha256: SHA,
    source_url: 'https://example.gov.in/synthetic',
    retrieved_at: '2026-12-01T00:00:00Z',
    published_at: '2017-04-12T00:00:00Z',
    effective_from: '2017-07-01T00:00:00Z',
    effective_to: null,
    amended_at: null,
    version_status: 'current',
    verification_state: 'authenticated',
    professional_review_state: 'pending',
    reviewed_by_id: null,
    reviewed_at: null,
    review_note: null,
    correction_reason: null,
    superseded_by_id: null,
  }
}

describe('passage correction and source supersession', () => {
  it('sends exact text hash for correction and replacement version for supersession', async () => {
    const version = legalVersion('v-1', 'Original 2017')
    const replacement = legalVersion('v-2', 'Amended 2026')
    const source: LegalSourceDetail = {
      id: 'src-1',
      source_key: 'synthetic_cgst',
      source_type: 'statute',
      title: 'Synthetic Central Tax Code',
      short_title: 'Synthetic Central Tax Code',
      issuing_authority: 'Synthetic Legislature',
      jurisdiction: 'India',
      citation: 'Synthetic Act 2017',
      canonical_url: 'https://example.gov.in/synthetic',
      license_status: 'official_text',
      reuse_allowed: true,
      verification_state: 'authenticated',
      passage_count: 1,
      latest_version: version,
      versions: [version, replacement],
    }
    const hit: LegalPassageHit = {
      passage_id: 'passage-1',
      source_id: 'src-1',
      source_title: source.title,
      source_short_title: source.short_title,
      source_type: 'statute',
      citation: 'Synthetic Act 2017 s. 16',
      anchor: 's16',
      kind: 'section',
      section_number: '16',
      schedule_label: null,
      page_number: 3,
      paragraph_number: 1,
      text: 'Input tax credit is available subject to synthetic conditions.',
      version_id: 'v-1',
      version_label: 'Original 2017',
      version_sha256: SHA,
      version_status: 'current',
      applicability_state: 'applicable',
      effective_from: '2017-07-01T00:00:00Z',
      effective_to: null,
      published_at: '2017-04-12T00:00:00Z',
      amended_at: null,
      retrieved_at: '2026-12-01T00:00:00Z',
      source_authenticated: true,
      professional_review_state: 'pending',
      passage_review_state: 'pending',
      professional_reviewed: false,
      source_url: 'https://example.gov.in/synthetic',
      score: 1,
      text_sha256: 'b'.repeat(64),
    }
    vi.mocked(listLegalSources).mockResolvedValue([source])
    vi.mocked(getLegalSource).mockResolvedValue(source)
    vi.mocked(searchLegalPassages).mockResolvedValue([hit])
    vi.mocked(correctLegalPassage).mockResolvedValue({
      notice: 'Correction recorded with a new revision.',
      passage_id: 'passage-1',
    } as never)
    vi.mocked(supersedeLegalVersion).mockResolvedValue({
      source_id: 'src-1',
      superseded_version_id: 'v-1',
      replacement_version_id: 'v-2',
      previous_review_state: 'approved',
      approval_invalidated: true,
      replacement_review_state: 'pending',
      notice: 'Version superseded.',
    })

    render(<LegalResearch user={advocate} />)
    fireEvent.click(await screen.findByRole('button', { name: /Synthetic Central Tax Code/ }))
    await waitFor(() => expect(getLegalSource).toHaveBeenCalledWith('src-1'))

    fireEvent.change(screen.getByLabelText(/Search statutory language/), {
      target: { value: 'input tax credit' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Search record/ }))
    expect((await screen.findAllByText('Synthetic Act 2017 s. 16')).length).toBeGreaterThan(0)

    fireEvent.change(screen.getByLabelText(/Corrected passage text/), {
      target: { value: 'Input tax credit is available subject to corrected synthetic conditions.' },
    })
    fireEvent.change(screen.getByLabelText(/Correction reason/), {
      target: { value: 'Compare with authenticated source page.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Record passage correction' }))
    await waitFor(() =>
      expect(correctLegalPassage).toHaveBeenCalledWith('passage-1', {
        expected_text_sha256: 'b'.repeat(64),
        corrected_text: 'Input tax credit is available subject to corrected synthetic conditions.',
        correction_reason: 'Compare with authenticated source page.',
        note: null,
      }),
    )

    fireEvent.change(screen.getByLabelText(/Replacement version/), { target: { value: 'v-2' } })
    fireEvent.change(screen.getByLabelText(/Supersession reason/), {
      target: { value: 'Official amended version replaces original text.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Supersede selected version' }))
    await waitFor(() =>
      expect(supersedeLegalVersion).toHaveBeenCalledWith('src-1', 'v-1', {
        replacement_version_id: 'v-2',
        reason: 'Official amended version replaces original text.',
      }),
    )
    expect(await screen.findByText(/Old approval invalidated: yes/)).toBeTruthy()
  })
})

describe('professional evaluation scoring', () => {
  it('submits integer scores and never triggers training', async () => {
    const created: ProfessionalEvaluationView = {
      id: 'eval-1',
      matter_id: 'm1',
      scenario_id: 'scn-1',
      scenario_version: '1.0',
      reviewer_user_id: 'u1',
      reviewer_role: 'advocate',
      scores: { factual_integrity: 9, legal_support: 5 },
      total_score: 80,
      critical_failures: [],
      point_corrections: [],
      explanation: 'Synthetic evaluation.',
      experience_notes: '',
      learning_example_notes: '',
      authoritative_law_notes: '',
      training_triggered: false,
      created_at: '2026-12-18T10:00:00Z',
      knowledge_separation_notice: 'Training is never triggered by an evaluation.',
    }
    vi.mocked(listEvaluationScenarios).mockResolvedValue({
      version: '1.0',
      notice: 'Synthetic criteria.',
      criteria: [
        { key: 'factual_integrity', label: 'Factual integrity', max_score: 10 },
        { key: 'legal_support', label: 'Legal support', max_score: 10 },
      ],
      critical_criteria: ['factual_integrity'],
      scenarios: [{ id: 'scn-1', title: 'Synthetic scenario' }],
      training_enabled: false,
    })
    vi.mocked(listProfessionalEvaluations).mockResolvedValue([])
    vi.mocked(createProfessionalEvaluation).mockResolvedValue(created)

    render(<ProfessionalEvaluationCard matter={matter} />)
    const inputs = await screen.findAllByRole('spinbutton')
    fireEvent.change(inputs[0], { target: { value: '9' } })
    fireEvent.change(screen.getAllByRole('textbox')[0], {
      target: { value: 'Synthetic evaluation.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Record professional evaluation' }))
    await waitFor(() =>
      expect(createProfessionalEvaluation).toHaveBeenCalledWith('m1', {
        scenario_id: 'scn-1',
        scores: { factual_integrity: 9, legal_support: 5 },
        explanation: 'Synthetic evaluation.',
      }),
    )
    expect(await screen.findByText(/Evaluation recorded: 80\/100/)).toBeTruthy()
    expect(screen.getByText(/Training was not triggered/)).toBeTruthy()
  })
})

describe('grounded legal answer workspace', () => {
  it('shows exact passage, blockers and advocate-review boundary', async () => {
    const answer: GroundedAnswerView = {
      question: 'May input credit be denied without receipt proof?',
      answer_state: 'evidence_boundary',
      legal_issue: 'Input tax credit documentation',
      established_facts: ['Synthetic invoice is available.'],
      disputed_facts: ['Receipt of synthetic services is disputed.'],
      relevant_evidence: [],
      exact_passages: [
        {
          passage_id: 'passage-1',
          citation: 'Synthetic Act 2017 s. 16',
          source_title: 'Synthetic Central Tax Code',
          anchor: 's16',
          version_label: 'Original 2017',
          version_sha256: SHA,
          exact_text: 'Input tax credit is available subject to synthetic conditions.',
          citation_verified: true,
          professional_reviewed: false,
          jurisdiction: 'India',
        },
      ],
      applicable_legal_period: {
        as_of: '2026-04-01',
        version_labels: ['Original 2017'],
        jurisdictions: ['India'],
        jurisdiction_filter: 'UP GST',
        note: 'Synthetic period boundary.',
      },
      jurisdictional_considerations: ['India'],
      supporting_authorities: [],
      adverse_authorities: [],
      statutory_chain: [{ step: 'facts', state: 'established', value: 'Synthetic facts.' }],
      missing_information: ['Proof of receipt for the synthetic service.'],
      uncertainty: ['Professional review is pending.'],
      professional_review_required: true,
      citation_verified: true,
      blockers: ['Unverified receipt evidence must not be treated as admitted.'],
      limitations: ['This is a research boundary, not legal advice.'],
      proposition_checks: [],
      unsupported_propositions: ['Input credit is automatically denied.'],
      propositions_verified: false,
      generated_by: 'deterministic_grounding',
    }
    vi.mocked(requestGroundedAnswer).mockResolvedValue(answer)
    render(
      <GroundedAnswerWorkspace
        matter={matter}
        initialQuestion="May input credit be denied without receipt proof?"
        onOpenDrafting={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /Build grounded answer/ }))
    await waitFor(() =>
      expect(requestGroundedAnswer).toHaveBeenCalledWith({
        question: 'May input credit be denied without receipt proof?',
        matter_id: 'm1',
        jurisdiction: 'UP GST',
        as_of: null,
        propositions: [],
      }),
    )
    expect((await screen.findAllByText('Synthetic Act 2017 s. 16')).length).toBeGreaterThan(0)
    expect(
      screen.getByText('Unverified receipt evidence must not be treated as admitted.'),
    ).toBeTruthy()
    expect(screen.getByText(/Advocate review required before use/)).toBeTruthy()
  })
})

describe('independent review and approval authority', () => {
  it('blocks approval for an owner without professional authority', async () => {
    const workflow: WorkflowView = {
      matter_id: 'm1',
      stage: 'notice_received',
      stage_title: 'Notice received',
      stage_index: 0,
      methodology_version: '1.0',
      checklist: [],
      transitions: [],
      approvals: [],
      history: [],
    }
    vi.mocked(getWorkflow).mockResolvedValue(workflow)
    render(
      <WorkflowPanel
        matter={{ ...matter, matter_role: 'owner', professional_authority: false }}
        user={{ ...advocate, role: 'staff' }}
      />,
    )
    expect(await screen.findByText(/Matter ownership alone does not permit approval/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Approve findings/i })).toBeNull()
  })

  it('requires an approved revision before approved draft export', async () => {
    setupDrafting(draft('advocate_review_pending'))
    render(<DraftingWorkspace matter={matter} user={advocate} />)
    await screen.findByRole('button', { name: 'Preview PDF' })
    expect(screen.queryByRole('button', { name: 'Export approved PDF' })).toBeNull()
  })
})
