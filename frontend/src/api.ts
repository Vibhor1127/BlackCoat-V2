export interface GuardDecision {
  allowed: boolean
  code: string
  reason: string
}

export interface SourcePassage {
  source_id: string
  authority: string
  title: string
  citation: string
  passage: string
  source_url: string
  verified: boolean
}

export interface ResearchResult {
  query: string
  answer: string
  limitations: string[]
  sources: SourcePassage[]
  guard: GuardDecision
}

interface ApiErrorBody {
  detail?: string
}

export async function runResearch(query: string): Promise<ResearchResult> {
  const response = await fetch('/api/v1/research', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-BlackCoat-Dev-Access': 'synthetic-research-only',
    },
    body: JSON.stringify({ query, data_category: 'synthetic' }),
  })

  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiErrorBody
    throw new Error(body.detail ?? `Research request failed with status ${response.status}`)
  }

  return response.json() as Promise<ResearchResult>
}
