import { type FormEvent, useEffect, useState } from 'react'
import { BookOpen, BriefcaseBusiness, Calculator, CircleUserRound, ClipboardList, LogOut, Moon, PenLine, Scale, Search, ShieldCheck, Sparkles, Sun } from 'lucide-react'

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
type PrimaryWorkspace = 'ask' | 'legal' | 'cases' | 'drafting' | 'finance' | 'admin'
type CaseTab = 'brief' | 'documents' | 'interview' | 'investigation' | 'appeals' | 'workflow' | 'report' | 'drafting' | 'reconciliation' | 'income_tax' | 'research'
type FinanceTab = 'gst' | 'income_tax'

export function App() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem('blackcoat-theme') as Theme) || 'dark')
  const [user, setUser] = useState<UserView | null>(null)
  const [matters, setMatters] = useState<MatterView[]>([])
  const [matter, setMatter] = useState<MatterView | null>(null)
  const [workspace, setWorkspace] = useState<PrimaryWorkspace>('ask')
  const [caseTab, setCaseTab] = useState<CaseTab>('brief')
  const [financeTab, setFinanceTab] = useState<FinanceTab>('gst')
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
    setWorkspace('ask')
    setCaseTab('brief')
    setResult(null)
  }

  function openMatter(selected: MatterView, nextTab: CaseTab = 'brief') {
    setMatter(selected)
    setCaseTab(nextTab)
    setWorkspace('cases')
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

  const caseTabLabels: Record<CaseTab, string> = {
    brief: 'Case brief',
    documents: 'Documents',
    interview: 'Interview',
    investigation: 'Investigation',
    appeals: 'Appeals',
    workflow: 'Workflow',
    report: 'Report',
    drafting: 'Drafting',
    reconciliation: 'GST recon',
    income_tax: 'Income Tax',
    research: 'Research',
  }

  const crumb =
    workspace === 'ask' ? (matter ? `Ask BlackCoat · ${matter.reference}` : 'Ask BlackCoat')
    : workspace === 'legal' ? 'Legal research'
    : workspace === 'drafting' ? (matter ? `Drafting · ${matter.reference}` : 'Drafting')
    : workspace === 'finance' ? (matter ? `Financial tools · ${matter.reference}` : 'Financial tools')
    : workspace === 'admin' ? (matter ? `Administration · ${matter.reference}` : 'Administration')
    : matter ? `My Cases / ${matter.reference} / ${caseTabLabels[caseTab]}` : 'My Cases'

  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to workspace</a>
    <aside className="sidebar" aria-label="Primary navigation">
      <div className="brand"><div className="brand-mark"><Scale size={20}/></div><div><strong>BlackCoat</strong><span>Legal intelligence</span></div></div>
      <nav>
        <p className="nav-label">Workspaces</p>
        <button className={`nav-item ${workspace === 'ask' ? 'active' : ''}`} onClick={() => setWorkspace('ask')}><Sparkles size={18}/>Ask BlackCoat</button>
        <button className={`nav-item ${workspace === 'legal' ? 'active' : ''}`} onClick={() => setWorkspace('legal')}><BookOpen size={18}/>Legal Research</button>
        <button className={`nav-item ${workspace === 'cases' ? 'active' : ''}`} onClick={() => setWorkspace('cases')}><BriefcaseBusiness size={18}/>My Cases</button>
        <button className={`nav-item ${workspace === 'drafting' ? 'active' : ''}`} onClick={() => setWorkspace('drafting')}><PenLine size={18}/>Drafting</button>
        <button className={`nav-item ${workspace === 'finance' ? 'active' : ''}`} onClick={() => setWorkspace('finance')}><Calculator size={18}/>Financial Tools</button>
        <p className="nav-label">System</p>
        <button className={`nav-item ${workspace === 'admin' ? 'active' : ''}`} onClick={() => setWorkspace('admin')}><ShieldCheck size={18}/>Administration</button>
      </nav>
      <div className="guard-card"><ShieldCheck size={19}/><div><strong>BlackCoat Guard</strong><span>Human authority enforced</span></div><i>Active</i></div>
      <div className="sidebar-foot"><div className="profile"><CircleUserRound/><span><strong>{user.display_name}</strong><small>{user.role} · {user.email}</small></span></div><button className="signout" onClick={signOut}><LogOut size={15}/>Sign out</button></div>
    </aside>
    <main id="main">
      <header><div className="crumb"><span>{crumb}</span></div><div className="header-actions"><span className="environment">Development</span><button className="icon" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} aria-label="Toggle theme">{theme === 'dark' ? <Sun/> : <Moon/>}</button></div></header>

      {workspace === 'ask' && <AskWorkspace matters={matters} matter={matter} setMatter={setMatter} onOpenMatter={(m) => openMatter(m, 'research')} query={query} setQuery={setQuery} submit={submit} loading={loading} error={error} result={result} />}

      {workspace === 'legal' && <LegalResearch user={user} />}

      {workspace === 'cases' && !matter && <MatterDashboard matters={matters} select={(m) => openMatter(m, 'brief')} />}

      {workspace === 'cases' && matter && <section className="workspace">
        <div className="matter-context" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div><span>{matter.jurisdiction}</span><strong>{matter.reference}</strong><p>{matter.title}</p></div>
          <button onClick={() => setMatter(null)}>All cases</button>
        </div>
        <div role="tablist" aria-label="Case workflow stages" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem', margin: '0.75rem 0 1.25rem' }}>
          {(Object.keys(caseTabLabels) as CaseTab[]).map((tab) => (
            <button key={tab} role="tab" aria-selected={caseTab === tab} className={`nav-item ${caseTab === tab ? 'active' : ''}`} style={{ width: 'auto', padding: '0.4rem 0.75rem' }} onClick={() => setCaseTab(tab)}>
              {caseTabLabels[tab]}
            </button>
          ))}
        </div>
        {caseTab === 'brief' && <MatterBriefPanel key={matter.id} matter={matter} user={user} />}
        {caseTab === 'documents' && <DocumentPanel key={matter.id} matter={matter} currentUserId={user.id} />}
        {caseTab === 'interview' && <InterviewPanel key={matter.id} matter={matter} user={user} />}
        {caseTab === 'investigation' && <InvestigationPanel key={matter.id} matter={matter} user={user} />}
        {caseTab === 'appeals' && <AppealWorkspace key={matter.id} matter={matter} user={user} />}
        {caseTab === 'workflow' && <WorkflowPanel key={matter.id} matter={matter} user={user} />}
        {caseTab === 'report' && <ReportWorkspace key={matter.id} matter={matter} user={user} onOpenDrafting={() => setCaseTab('drafting')} />}
        {caseTab === 'drafting' && <DraftingWorkspace key={matter.id} matter={matter} user={user} />}
        {caseTab === 'reconciliation' && <ReconciliationWorkspace key={matter.id} matter={matter} user={user} />}
        {caseTab === 'income_tax' && <IncomeTaxWorkspace key={matter.id} matter={matter} user={user} />}
        {caseTab === 'research' && <ResearchWorkspace matter={matter} query={query} setQuery={setQuery} submit={submit} loading={loading} error={error} result={result} />}
      </section>}

      {workspace === 'drafting' && (!matter
        ? <MatterPicker title="Select a case to open Drafting" description="Choose an authorized matter to prepare, review, or export evidence-bound drafts." matters={matters} onSelect={(m) => { setMatter(m) }} />
        : <DraftingWorkspace key={matter.id} matter={matter} user={user} />)}

      {workspace === 'finance' && (!matter
        ? <MatterPicker title="Select a case for Financial Tools" description="Choose an authorized matter to run deterministic GST reconciliation or Income Tax bank investigation." matters={matters} onSelect={(m) => { setMatter(m) }} />
        : <section className="workspace">
            <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem' }}>
              <button className={`nav-item ${financeTab === 'gst' ? 'active' : ''}`} style={{ width: 'auto' }} onClick={() => setFinanceTab('gst')}><Calculator size={16}/>GST Reconciliation</button>
              <button className={`nav-item ${financeTab === 'income_tax' ? 'active' : ''}`} style={{ width: 'auto' }} onClick={() => setFinanceTab('income_tax')}><ClipboardList size={16}/>Income Tax</button>
            </div>
            {financeTab === 'gst' ? <ReconciliationWorkspace key={matter.id} matter={matter} user={user} /> : <IncomeTaxWorkspace key={matter.id} matter={matter} user={user} />}
          </section>)}

      {workspace === 'admin' && (!matter
        ? <MatterPicker title="Select a case for Administration" description="Choose an authorized matter to manage roles, classifications, and audit controls." matters={matters} onSelect={(m) => { setMatter(m) }} />
        : <AdminWorkspace key={matter.id} matter={matter} user={user} />)}
    </main>
  </div>
}

function LoginScreen({ onSubmit, error, theme, setTheme }: { onSubmit: (event: FormEvent<HTMLFormElement>) => void; error: string | null; theme: Theme; setTheme: (theme: Theme) => void }) {
  return <main className="login-page"><section className="login-panel"><div className="brand login-brand"><div className="brand-mark"><Scale/></div><div><strong>BlackCoat</strong><span>Professional legal intelligence</span></div></div><span className="eyebrow"><ShieldCheck size={14}/>Private workspace</span><h1>Sign in to your<br/><em>legal workspace.</em></h1><p>Sessions are time-limited. Matter access is checked by the server on every request.</p><form onSubmit={onSubmit} className="login-form"><label>Email<input name="email" type="email" autoComplete="username" required/></label><label>Password<input name="password" type="password" autoComplete="current-password" minLength={12} required/></label>{error && <div role="alert" className="error-state">{error}</div>}<button>Sign in securely</button></form><button className="theme-link" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>Switch to {theme === 'dark' ? 'light' : 'dark'} theme</button></section><aside className="login-art"><Scale/><blockquote>Evidence first.<br/>Authority always human.</blockquote><p>BlackCoat never approves, files or communicates legal work independently.</p></aside></main>
}

function MatterDashboard({ matters, select }: { matters: MatterView[]; select: (matter: MatterView) => void }) {
  return <section className="workspace"><div className="intro compact"><span className="eyebrow"><BriefcaseBusiness size={14}/>My Cases</span><h1>Authorized matters</h1><p>Select a case to open its brief, documents, investigation, report, and draft.</p></div>{matters.length === 0 ? <div className="empty-state">No matters are assigned to this account.</div> : <div className="matter-grid">{matters.map((item) => <button key={item.id} onClick={() => select(item)}><span>{item.jurisdiction}</span><strong>{item.reference}</strong><p>{item.title}</p><small>Open case workspace →</small></button>)}</div>}</section>
}

function MatterPicker({ title, description, matters, onSelect }: { title: string; description: string; matters: MatterView[]; onSelect: (matter: MatterView) => void }) {
  return <section className="workspace"><div className="intro compact"><h2>{title}</h2><p>{description}</p></div>{matters.length === 0 ? <div className="empty-state">No matters are assigned to this account.</div> : <div className="matter-grid">{matters.map((item) => <button key={item.id} onClick={() => onSelect(item)}><span>{item.jurisdiction}</span><strong>{item.reference}</strong><p>{item.title}</p><small>Select case →</small></button>)}</div>}</section>
}

function AskWorkspace({ matters, matter, setMatter, onOpenMatter, query, setQuery, submit, loading, error, result }: { matters: MatterView[]; matter: MatterView | null; setMatter: (m: MatterView | null) => void; onOpenMatter: (m: MatterView) => void; query: string; setQuery: (value: string) => void; submit: (event: FormEvent<HTMLFormElement>) => void; loading: boolean; error: string | null; result: ResearchResult | null }) {
  return <section className="workspace">
    <div className="intro compact">
      <span className="eyebrow"><Sparkles size={14}/>Ask BlackCoat</span>
      <h1>Ask a legal question</h1>
      <p>Grounded research without needing to open a case first. Optionally attach a case context below.</p>
    </div>
    {matters.length > 0 && (
      <div style={{ marginBottom: '1rem' }}>
        <label htmlFor="ask-matter" style={{ marginRight: '0.5rem' }}>Case context (optional):</label>
        <select id="ask-matter" value={matter?.id ?? ''} onChange={(e) => setMatter(matters.find((m) => m.id === e.target.value) ?? null)}>
          <option value="">General question (no case)</option>
          {matters.map((m) => <option key={m.id} value={m.id}>{m.reference} — {m.title}</option>)}
        </select>
      </div>
    )}
    <form className="query-box" onSubmit={submit}>
      <label htmlFor="question">Research question</label>
      <textarea id="question" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Ask about a GST notice, ITC mismatch, appeal limitation, or Income Tax issue…" maxLength={2000}/>
      <div className="query-actions">
        <span>{query.length} / 2,000 · Synthetic / unreviewed sources only</span>
        <button disabled={query.trim().length < 8 || loading}>{loading ? 'Researching…' : 'Ask'} <Search size={17}/></button>
      </div>
    </form>
    <CitationVerifier compact/>
    {error && <div className="error-state" role="alert"><strong>Research unavailable</strong><p>{error}</p></div>}
    {loading && <div className="loading-state" role="status">Reviewing the development evidence set…</div>}
    {result && <section className="result" aria-live="polite"><div className="result-head"><span>Development result</span><b>Professional review required</b></div><h2>Evidence analysis</h2><p>{result.answer}</p>{result.sources.map((source) => <div className="source-card" key={source.source_id}><span className="unverified">{source.verified ? 'Verified source' : 'Unverified · synthetic'}</span><strong>{source.title}</strong><small>{source.authority} · {source.citation}</small><blockquote>“{source.passage}”</blockquote></div>)}<div className="limits"><strong>Known limitations</strong><ul>{result.limitations.map((item) => <li key={item}>{item}</li>)}</ul></div></section>}
    {matters.length > 0 && (
      <div style={{ marginTop: '1.75rem' }}>
        <p className="nav-label">Authorized cases</p>
        <div className="matter-grid">
          {matters.map((item) => (
            <button key={item.id} onClick={() => onOpenMatter(item)}>
              <span>{item.jurisdiction}</span>
              <strong>{item.reference}</strong>
              <p>{item.title}</p>
              <small>Open case ?</small>
            </button>
          ))}
        </div>
      </div>
    )}
  </section>
}

function ResearchWorkspace({ matter, query, setQuery, submit, loading, error, result }: { matter: MatterView; query: string; setQuery: (value: string) => void; submit: (event: FormEvent<HTMLFormElement>) => void; loading: boolean; error: string | null; result: ResearchResult | null }) {
  return <section className="workspace"><div className="matter-context"><span>{matter.jurisdiction}</span><strong>{matter.reference}</strong><p>{matter.title}</p></div><div className="intro compact"><span className="eyebrow"><Sparkles size={14}/>Evidence before legal claims</span><h1>Research with the record<br/><em>in plain sight.</em></h1></div><form className="query-box" onSubmit={submit}><label htmlFor="question">Research question</label><textarea id="question" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Identify the allegations, available evidence and missing information…" maxLength={2000}/><div className="query-actions"><span>{query.length} / 2,000 · Synthetic sources only</span><button disabled={query.trim().length < 8 || loading}>{loading ? 'Researching…' : 'Research'} <Search size={17}/></button></div></form><CitationVerifier compact/>{error && <div className="error-state" role="alert"><strong>Research unavailable</strong><p>{error}</p></div>}{loading && <div className="loading-state" role="status">Reviewing the development evidence set…</div>}{result && <section className="result" aria-live="polite"><div className="result-head"><span>Development result</span><b>Professional review required</b></div><h2>Evidence analysis</h2><p>{result.answer}</p>{result.sources.map((source) => <div className="source-card" key={source.source_id}><span className="unverified">{source.verified ? 'Verified source' : 'Unverified · synthetic'}</span><strong>{source.title}</strong><small>{source.authority} · {source.citation}</small><blockquote>“{source.passage}”</blockquote></div>)}<div className="limits"><strong>Known limitations</strong><ul>{result.limitations.map((item) => <li key={item}>{item}</li>)}</ul></div></section>}</section>
}
