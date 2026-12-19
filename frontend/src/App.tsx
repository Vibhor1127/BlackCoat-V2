import { type FormEvent, useEffect, useState } from 'react'
import { BookOpen, BriefcaseBusiness, Calculator, CircleUserRound, ClipboardList, FileCheck2, FileText, GitBranch, LogOut, Mic, Moon, PenLine, Scale, Search, ShieldCheck, Sparkles, Sun } from 'lucide-react'

import { currentUser, listMatters, login, logout, type MatterView, type ResearchResult, type UserView, runResearch } from './api'
import { DocumentPanel } from './DocumentPanel'
import { CitationVerifier, LegalResearch } from './LegalResearch'
import { WorkflowPanel } from './WorkflowPanel'
import { InterviewPanel } from './InterviewPanel'
import { InvestigationPanel } from './InvestigationPanel'
import { ReconciliationWorkspace } from './ReconciliationWorkspace'
import { IncomeTaxWorkspace } from './IncomeTaxWorkspace'
import { AdminWorkspace } from './AdminWorkspace'
import { ReportWorkspace } from './ReportWorkspace'
import { DraftingWorkspace } from './DraftingWorkspace'
import { MatterBriefPanel } from './MatterBriefPanel'
import { AppealWorkspace } from './AppealWorkspace'

type Theme = 'light' | 'dark'
type MatterViewName = 'research' | 'brief' | 'appeals' | 'documents' | 'legal' | 'workflow' | 'interview' | 'investigation' | 'report' | 'drafting' | 'reconciliation' | 'income_tax' | 'admin'

export function App() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem('blackcoat-theme') as Theme) || 'dark')
  const [user, setUser] = useState<UserView | null>(null)
  const [matters, setMatters] = useState<MatterView[]>([])
  const [matter, setMatter] = useState<MatterView | null>(null)
  const [view, setView] = useState<MatterViewName>('research')
  const [checking, setChecking] = useState(true)
  const [authError, setAuthError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [result, setResult] = useState<ResearchResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('blackcoat-theme', theme)
  }, [theme])

  useEffect(() => {
    currentUser().then(async (authenticated) => {
      setUser(authenticated)
      setMatters(await listMatters())
    }).catch(() => undefined).finally(() => setChecking(false))
  }, [])

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setAuthError(null)
    const data = new FormData(event.currentTarget)
    try {
      const authenticated = await login(String(data.get('email')), String(data.get('password')))
      setUser(authenticated)
      setMatters(await listMatters())
    } catch (caught) {
      setAuthError(caught instanceof Error ? caught.message : 'Sign in failed')
    }
  }

  async function signOut() {
    await logout()
    setUser(null)
    setMatters([])
    setMatter(null)
    setView('research')
    setResult(null)
  }

  function openMatter(selected: MatterView) {
    setMatter(selected)
    setView('research')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (query.trim().length < 8 || loading) return
    setLoading(true); setError(null); setResult(null)
    try { setResult(await runResearch(query.trim())) }
    catch (caught) { setError(caught instanceof Error ? caught.message : 'Research request failed') }
    finally { setLoading(false) }
  }

  if (checking) return <div className="splash" role="status">Securing workspace…</div>
  if (!user) return <LoginScreen onSubmit={signIn} error={authError} theme={theme} setTheme={setTheme} />

  const viewTitle: Record<MatterViewName, string> = {
    research: 'Research',
    brief: 'Case brief',
    appeals: 'Appeals',
    documents: 'Documents',
    workflow: 'Workflow',
    interview: 'Client interview',
    investigation: 'Investigation',
    report: 'Investigation report',
    drafting: 'Drafting',
    reconciliation: 'GST reconciliation',
    income_tax: 'Income Tax',
    admin: 'Administration',
    legal: 'Legal research',
  }
  const crumb = matter ? `${matter.reference} / ${viewTitle[view]}` : view === 'legal' ? 'Legal research' : 'Matter dashboard'

  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to workspace</a>
    <aside className="sidebar" aria-label="Primary navigation">
      <div className="brand"><div className="brand-mark"><Scale size={20}/></div><div><strong>BlackCoat</strong><span>Legal intelligence</span></div></div>
      <nav><p className="nav-label">Workspace</p><button className={`nav-item ${!matter ? 'active' : ''}`} onClick={() => setMatter(null)}><BriefcaseBusiness size={18}/>Matters</button><button className={`nav-item ${matter && view === 'research' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('research')}><Search size={18}/>Research</button><button className={`nav-item ${matter && view === 'documents' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('documents')}><FileCheck2 size={18}/>Documents</button><button className={`nav-item ${matter && view === 'brief' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('brief')}><FileText size={18}/>Case brief</button><button className={`nav-item ${matter && view === 'appeals' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('appeals')}><Scale size={18}/>Appeals</button><button className={`nav-item ${matter && view === 'workflow' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('workflow')}><ClipboardList size={18}/>Workflow</button><button className={`nav-item ${matter && view === 'interview' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('interview')}><Mic size={18}/>Interview</button><button className={`nav-item ${matter && view === 'investigation' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('investigation')}><GitBranch size={18}/>Investigation</button><button className={`nav-item ${matter && view === 'report' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('report')}><FileText size={18}/>Report</button><button className={`nav-item ${matter && view === 'drafting' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('drafting')}><PenLine size={18}/>Drafting</button><button className={`nav-item ${matter && view === 'reconciliation' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('reconciliation')}><Calculator size={18}/>Reconciliation</button><button className={`nav-item ${matter && view === 'income_tax' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('income_tax')}><ClipboardList size={18}/>Income Tax</button><p className="nav-label">Knowledge</p><button className={`nav-item ${view === 'legal' ? 'active' : ''}`} onClick={() => setView('legal')}><BookOpen size={18}/>Legal research</button><button className={`nav-item ${matter && view === 'admin' ? 'active' : ''}`} disabled={!matter} onClick={() => setView('admin')}><ShieldCheck size={18}/>Administration</button></nav>
      <div className="guard-card"><ShieldCheck size={19}/><div><strong>BlackCoat Guard</strong><span>Human authority enforced</span></div><i>Active</i></div>
      <div className="sidebar-foot"><div className="profile"><CircleUserRound/><span><strong>{user.display_name}</strong><small>{user.role} · {user.email}</small></span></div><button className="signout" onClick={signOut}><LogOut size={15}/>Sign out</button></div>
    </aside>
    <main id="main"><header><div className="crumb"><span>{crumb}</span></div><div className="header-actions"><span className="environment">Development</span><button className="icon" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} aria-label="Toggle theme">{theme === 'dark' ? <Sun/> : <Moon/>}</button></div></header>
      {view === 'legal' ? <LegalResearch user={user}/> : !matter ? <MatterDashboard matters={matters} select={openMatter}/> : view === 'brief' ? <MatterBriefPanel key={matter.id} matter={matter} user={user}/> : view === 'appeals' ? <AppealWorkspace key={matter.id} matter={matter} user={user}/> : view === 'documents' ? <DocumentPanel key={matter.id} matter={matter} currentUserId={user.id}/> : view === 'workflow' ? <WorkflowPanel key={matter.id} matter={matter} user={user}/> : view === 'interview' ? <InterviewPanel key={matter.id} matter={matter} user={user}/> : view === 'investigation' ? <InvestigationPanel key={matter.id} matter={matter} user={user}/> : view === 'report' ? <ReportWorkspace key={matter.id} matter={matter} user={user} onOpenDrafting={() => setView('drafting')}/> : view === 'drafting' ? <DraftingWorkspace key={matter.id} matter={matter} user={user}/> : view === 'reconciliation' ? <ReconciliationWorkspace key={matter.id} matter={matter} user={user}/> : view === 'income_tax' ? <IncomeTaxWorkspace key={matter.id} matter={matter} user={user}/> : view === 'admin' ? <AdminWorkspace key={matter.id} matter={matter} user={user}/> : <ResearchWorkspace matter={matter} query={query} setQuery={setQuery} submit={submit} loading={loading} error={error} result={result}/>}</main>
  </div>
}

function LoginScreen({ onSubmit, error, theme, setTheme }: { onSubmit: (event: FormEvent<HTMLFormElement>) => void; error: string | null; theme: Theme; setTheme: (theme: Theme) => void }) {
  return <main className="login-page"><section className="login-panel"><div className="brand login-brand"><div className="brand-mark"><Scale/></div><div><strong>BlackCoat</strong><span>Professional legal intelligence</span></div></div><span className="eyebrow"><ShieldCheck size={14}/>Private workspace</span><h1>Sign in to your<br/><em>legal workspace.</em></h1><p>Sessions are time-limited. Matter access is checked by the server on every request.</p><form onSubmit={onSubmit} className="login-form"><label>Email<input name="email" type="email" autoComplete="username" required/></label><label>Password<input name="password" type="password" autoComplete="current-password" minLength={12} required/></label>{error && <div role="alert" className="error-state">{error}</div>}<button>Sign in securely</button></form><button className="theme-link" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>Switch to {theme === 'dark' ? 'light' : 'dark'} theme</button></section><aside className="login-art"><Scale/><blockquote>Evidence first.<br/>Authority always human.</blockquote><p>BlackCoat never approves, files or communicates legal work independently.</p></aside></main>
}

function MatterDashboard({ matters, select }: { matters: MatterView[]; select: (matter: MatterView) => void }) {
  return <section className="workspace"><div className="intro compact"><span className="eyebrow"><BriefcaseBusiness size={14}/>Authorised matters</span><h1>Your matter<br/><em>workspace.</em></h1><p>Select a matter to begin evidence-grounded research. Staff see only matters assigned to them.</p></div>{matters.length === 0 ? <div className="empty-state">No matters are assigned to this account.</div> : <div className="matter-grid">{matters.map((item) => <button key={item.id} onClick={() => select(item)}><span>{item.jurisdiction}</span><strong>{item.reference}</strong><p>{item.title}</p><small>Open research workspace →</small></button>)}</div>}</section>
}

function ResearchWorkspace({ matter, query, setQuery, submit, loading, error, result }: { matter: MatterView; query: string; setQuery: (value: string) => void; submit: (event: FormEvent<HTMLFormElement>) => void; loading: boolean; error: string | null; result: ResearchResult | null }) {
  return <section className="workspace"><div className="matter-context"><span>{matter.jurisdiction}</span><strong>{matter.reference}</strong><p>{matter.title}</p></div><div className="intro compact"><span className="eyebrow"><Sparkles size={14}/>Evidence before legal claims</span><h1>Research with the record<br/><em>in plain sight.</em></h1></div><form className="query-box" onSubmit={submit}><label htmlFor="question">Research question</label><textarea id="question" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Identify the allegations, available evidence and missing information…" maxLength={2000}/><div className="query-actions"><span>{query.length} / 2,000 · Synthetic sources only</span><button disabled={query.trim().length < 8 || loading}>{loading ? 'Researching…' : 'Research'} <Search size={17}/></button></div></form><CitationVerifier compact/>{error && <div className="error-state" role="alert"><strong>Research unavailable</strong><p>{error}</p></div>}{loading && <div className="loading-state" role="status">Reviewing the development evidence set…</div>}{result && <section className="result" aria-live="polite"><div className="result-head"><span>Development result</span><b>Professional review required</b></div><h2>Evidence analysis</h2><p>{result.answer}</p>{result.sources.map((source) => <div className="source-card" key={source.source_id}><span className="unverified">{source.verified ? 'Verified source' : 'Unverified · synthetic'}</span><strong>{source.title}</strong><small>{source.authority} · {source.citation}</small><blockquote>“{source.passage}”</blockquote></div>)}<div className="limits"><strong>Known limitations</strong><ul>{result.limitations.map((item) => <li key={item}>{item}</li>)}</ul></div></section>}</section>
}
