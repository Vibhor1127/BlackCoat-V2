import { useEffect, useState } from 'react'
import { BookOpen, ChevronRight, CircleUserRound, FileCheck2, History, Menu, Moon, PanelLeftClose, Scale, Search, ShieldCheck, Sparkles, Sun, X } from 'lucide-react'

type Theme = 'light' | 'dark'

const source = {
  authority: 'Synthetic demonstration source',
  title: 'Illustrative GST Notice Procedure',
  citation: 'Demo § 1',
  passage: 'A response should identify each allegation, the evidence relied upon, and any missing material before a professional determines the legal position.',
}

export function App() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem('blackcoat-theme') as Theme) || 'dark')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [submitted, setSubmitted] = useState(false)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('blackcoat-theme', theme)
  }, [theme])

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (query.trim().length >= 8) setSubmitted(true)
  }

  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to research workspace</a>
    <aside className={`sidebar ${mobileOpen ? 'sidebar-open' : ''}`} aria-label="Primary navigation">
      <div className="brand"><div className="brand-mark"><Scale size={20} /></div><div><strong>BlackCoat</strong><span>Legal intelligence</span></div><button className="icon mobile-close" onClick={() => setMobileOpen(false)} aria-label="Close menu"><X /></button></div>
      <nav>
        <p className="nav-label">Workspace</p>
        <a className="nav-item active" href="#research"><Search size={18}/>Research</a>
        <a className="nav-item" href="#documents"><FileCheck2 size={18}/>Documents<span className="soon">Soon</span></a>
        <a className="nav-item" href="#history"><History size={18}/>History<span className="soon">Soon</span></a>
        <p className="nav-label">Knowledge</p>
        <a className="nav-item" href="#sources"><BookOpen size={18}/>Source registry<span className="soon">Soon</span></a>
      </nav>
      <div className="guard-card"><ShieldCheck size={19}/><div><strong>BlackCoat Guard</strong><span>Development-safe mode</span></div><i>Active</i></div>
      <div className="sidebar-foot"><button className="profile"><CircleUserRound/><span><strong>Development user</strong><small>Synthetic data only</small></span><ChevronRight size={16}/></button></div>
    </aside>
    <main id="main">
      <header><button className="icon menu" onClick={() => setMobileOpen(true)} aria-label="Open menu"><Menu/></button><div className="crumb"><PanelLeftClose size={17}/><span>Research workspace</span></div><div className="header-actions"><span className="environment">Development</span><button className="icon" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}>{theme === 'dark' ? <Sun/> : <Moon/>}</button></div></header>
      <section className="workspace" id="research">
        <div className="intro"><span className="eyebrow"><Sparkles size={14}/>Evidence before legal claims</span><h1>Research with the record<br/><em>in plain sight.</em></h1><p>Ask a legal research question. BlackCoat organises candidate evidence and makes every limitation visible for professional review.</p></div>
        <form className="query-box" onSubmit={submit}>
          <label htmlFor="question">Research question</label>
          <textarea id="question" value={query} onChange={e => setQuery(e.target.value)} placeholder="e.g. Identify the allegations, available evidence and missing information in this GST notice…" maxLength={2000}/>
          <div className="query-actions"><span>{query.length} / 2,000 · Synthetic sources only</span><button disabled={query.trim().length < 8}>Research <Search size={17}/></button></div>
        </form>
        {!submitted ? <div className="principles"><article><ShieldCheck/><h2>Guarded by design</h2><p>External actions and professional approvals remain human-only.</p></article><article><BookOpen/><h2>Passage-level evidence</h2><p>Answers show the text relied upon, not merely a document title.</p></article><article><FileCheck2/><h2>Honest limitations</h2><p>Synthetic and unverified material is labelled before you read it.</p></article></div> : <section className="result" aria-live="polite"><div className="result-head"><span>Development result</span><b>Professional review required</b></div><h2>Evidence analysis</h2><p>This development result organises the question into allegations, evidence and missing information. It is not verified legal research and must not be used for filing.</p><div className="source-card"><div><span className="unverified">Unverified · synthetic</span><strong>{source.title}</strong><small>{source.authority} · {source.citation}</small></div><blockquote>“{source.passage}”</blockquote></div><div className="limits"><strong>Known limitations</strong><ul><li>The current source is synthetic and not a legal authority.</li><li>No external AI provider or confidential client data is used.</li><li>Professional verification is mandatory.</li></ul></div></section>}
      </section>
    </main>
  </div>
}
