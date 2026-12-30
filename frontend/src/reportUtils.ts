export const REPORT_SECTIONS: Array<{ key: string; label: string; hint: string }> = [
  { key: '1_notice_authenticity_and_validity', label: 'Notice & validity', hint: 'Original notice, authenticity and validity checks' },
  { key: '2_jurisdiction_and_limitation', label: 'Jurisdiction & limitation', hint: 'Jurisdiction, limitation and condonation checks' },
  { key: '3_departmental_allegations', label: 'Departmental allegations', hint: 'Allegations as stated in the notice or order' },
  { key: '4_client_explanations', label: 'Client explanations', hint: 'What the client stated during interview' },
  { key: '5_verified_and_unverified_facts', label: 'Verified & disputed facts', hint: 'Reviewed facts and unreviewed candidates' },
  { key: '6_documentary_evidence', label: 'Documentary evidence', hint: 'Evidence findings and document anchors' },
  { key: '7_reconciliation', label: 'Financial reconciliation', hint: 'GST reconciliation and Income Tax investigation runs' },
  { key: '8_financial_discrepancies', label: 'Financial discrepancies', hint: 'Departmental errors and taxpayer-side discrepancies' },
  { key: '9_statutory_provisions', label: 'Statutory conditions', hint: 'Legal conditions and provision references' },
  { key: '10_supporting_judicial_authorities', label: 'Supporting authorities', hint: 'Authorities assessed as supporting' },
  { key: '11_adverse_judicial_authorities', label: 'Adverse authorities', hint: 'Adverse authorities and distinguishing facts' },
  { key: '12_potential_grounds', label: 'Potential legal grounds', hint: 'Potential grounds, with review state' },
  { key: '13_available_remedies', label: 'Remedies', hint: 'Proposed remedies from the record' },
  { key: '14_missing_information', label: 'Missing information', hint: 'Missing evidence, conditions and explanation' },
  { key: '15_questions_for_advocate_discussion', label: 'Advocate questions', hint: 'Open questions for point-wise advocate review' },
]

function looksLikeFinding(value: unknown): value is { id: string; text: string; kind?: string; reference?: string } {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as { id?: unknown }).id === 'string' &&
    typeof (value as { text?: unknown }).text === 'string'
  )
}

export function collectSectionFindings(value: unknown): Array<{ id: string; label: string; text: string }> {
  const found = new Map<string, { id: string; label: string; text: string }>()
  function visit(node: unknown) {
    if (Array.isArray(node)) {
      node.forEach(visit)
      return
    }
    if (typeof node !== 'object' || node === null) return
    const record = node as Record<string, unknown>
    if (looksLikeFinding(node)) {
      const kind = String(record.kind ?? record.reference ?? 'finding')
      found.set(node.id, { id: node.id, label: kind.replace(/_/g, ' '), text: node.text })
    } else if (typeof record.finding_id === 'string' && typeof record.text === 'string') {
      found.set(record.finding_id, {
        id: record.finding_id,
        label: String(record.kind ?? 'question').replace(/_/g, ' '),
        text: record.text,
      })
    }
    Object.values(record).forEach(visit)
  }
  visit(value)
  return [...found.values()]
}
