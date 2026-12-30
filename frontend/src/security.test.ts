import '@testing-library/jest-dom/vitest'
import { describe, expect, it } from 'vitest'

import { csvCell } from './csv'
import { collectSectionFindings } from './reportUtils'

describe('spreadsheet formula injection guard', () => {
  it('prefixes cells that spreadsheet programs could execute', () => {
    expect(csvCell('=1+1')).toBe('"\'=1+1"')
    expect(csvCell('+SUM(A1:A2)')).toBe('"\'+SUM(A1:A2)"')
    expect(csvCell('-2+3')).toBe('"\'-2+3"')
    expect(csvCell('@cmd')).toBe('"\'@cmd"')
    expect(csvCell('\t=1+1')).toBe('"\'\t=1+1"')
    expect(csvCell('\r=1+1')).toBe('"\'\r=1+1"')
  })

  it('quotes normal cells and doubles embedded quotes', () => {
    expect(csvCell('Invoice "A"')).toBe('"Invoice ""A"""')
    expect(csvCell(1180)).toBe('"1180"')
  })
})

describe('report traceability findings', () => {
  it('collects nested findings and finding references from a report section', () => {
    const findings = collectSectionFindings({
      reviewed: [{ id: 'finding-1', kind: 'reviewed_fact', text: 'Invoice on record.' }],
      questions: [{ finding_id: 'finding-2', kind: 'legal_issue', text: 'Is notice valid?' }],
    })
    expect(findings).toEqual([
      { id: 'finding-1', label: 'reviewed fact', text: 'Invoice on record.' },
      { id: 'finding-2', label: 'legal issue', text: 'Is notice valid?' },
    ])
  })
})
