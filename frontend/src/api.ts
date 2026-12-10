export interface UserView {
  id: string
  email: string
  display_name: string
  role: string
}

export interface MatterView {
  id: string
  reference: string
  title: string
  jurisdiction: string
}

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

interface ApiErrorBody { detail?: string }

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: 'include', ...init })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiErrorBody
    throw new Error(body.detail ?? `Request failed with status ${response.status}`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function cookie(name: string): string | undefined {
  return document.cookie.split('; ').find((item) => item.startsWith(`${name}=`))?.split('=')[1]
}

export function currentUser(): Promise<UserView> {
  return api('/api/v1/auth/me')
}

export function login(email: string, password: string): Promise<UserView> {
  return api('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
}

export function logout(): Promise<void> {
  return api('/api/v1/auth/logout', {
    method: 'POST',
    headers: { 'X-CSRF-Token': decodeURIComponent(cookie('blackcoat_csrf') ?? '') },
  })
}

export function listMatters(): Promise<MatterView[]> {
  return api('/api/v1/matters')
}

export function runResearch(query: string): Promise<ResearchResult> {
  return api('/api/v1/research', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-BlackCoat-Dev-Access': 'synthetic-research-only',
    },
    body: JSON.stringify({ query, data_category: 'synthetic' }),
  })
}
