import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MatterView, UserView, WorkflowView } from './api'

vi.mock('./api', () => ({
  getWorkflow: vi.fn(),
  changeStage: vi.fn(),
  updateChecklistItem: vi.fn(),
  recordWorkflowApproval: vi.fn(),
}))

import { getWorkflow } from './api'
import { WorkflowPanel } from './WorkflowPanel'

const matter: MatterView = {
  id: 'm1',
  reference: 'GST-1',
  title: 'ITC mismatch',
  jurisdiction: 'UP GST',
  stage: 'notice_received',
  matter_role: 'owner',
}

const user: UserView = {
  id: 'u1',
  email: 'advocate@example.test',
  display_name: 'Advocate',
  role: 'staff',
}

function workflow(overrides: Partial<WorkflowView> = {}): WorkflowView {
  return {
    matter_id: 'm1',
    stage: 'notice_received',
    stage_title: 'Notice received',
    stage_index: 0,
    methodology_version: '1.0',
    checklist: [
      {
        item_id: 'identify_proceedings',
        step: 1,
        title: 'Identify the nature of the proceedings',
        stage: 'notice_received',
        status: 'open',
        evidence: '',
        reviewer_comment: null,
        updated_by_id: null,
        version: 0,
        updated_at: null,
      },
    ],
    transitions: [
      {
        stage: 'staff_assigned',
        title: 'Staff assigned',
        kind: 'advance',
        allowed: true,
        missing: [],
      },
      {
        stage: 'professional_drafting',
        title: 'Professional drafting',
        kind: 'exception',
        allowed: false,
        missing: ['approval:strategy_approval'],
      },
    ],
    approvals: [],
    history: [],
    ...overrides,
  }
}

describe('WorkflowPanel', () => {
  beforeEach(() => {
    vi.mocked(getWorkflow).mockReset()
  })

  it('shows incomplete prerequisites on a blocked transition', async () => {
    vi.mocked(getWorkflow).mockResolvedValue(workflow())
    render(<WorkflowPanel matter={matter} user={user} />)
    await waitFor(() => expect(getWorkflow).toHaveBeenCalledWith('m1'))
    expect(
      screen.getByText(/missing: approval:strategy_approval/),
    ).toBeTruthy()
  })

  it('warns that an approval is stale after the facts changed', async () => {
    vi.mocked(getWorkflow).mockResolvedValue(
      workflow({
        approvals: [
          {
            id: 'a1',
            stage: 'strategy_approval',
            decision: 'approved',
            checklist_sha256: 'a'.repeat(64),
            methodology_version: '1.0',
            note: null,
            approver_user_id: 'u2',
            created_at: new Date().toISOString(),
            stale: true,
          },
        ],
      }),
    )
    render(<WorkflowPanel matter={matter} user={user} />)
    expect(await screen.findByText(/1 approval is stale/)).toBeTruthy()
    expect(screen.getByText(/Stale · facts changed/)).toBeTruthy()
  })

  it('gives a viewer a read-only checklist', async () => {
    vi.mocked(getWorkflow).mockResolvedValue(workflow())
    render(<WorkflowPanel matter={{ ...matter, matter_role: 'viewer' }} user={user} />)
    expect(await screen.findByText(/Read only for your role/)).toBeTruthy()
    expect(screen.queryByText('Save step')).toBeNull()
    expect(screen.queryByText('Approve findings')).toBeNull()
  })
})
