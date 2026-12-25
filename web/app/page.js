'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, CalendarDays, Check,
  ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Cloud, Ellipsis, ExternalLink, FileText,
  Files, LayoutGrid, Layers3, Link2, LoaderCircle, LogIn, LogOut, Menu, MessageSquare,
  NotebookPen, Plus, Search, Settings, ShieldCheck, Sparkles, ThumbsDown, ThumbsUp, Trash2,
  Upload, X } from 'lucide-react';
import { api, displayDate, examples, json, previewSearch, readEvents, starterQuestions, typeLabels } from './workspace';

const icons = { markdown: FileText, pdf: Files, bookmark: Link2, note: NotebookPen };
const navigation = [
  ['overview', 'Overview', LayoutGrid],
  ['ask', 'Ask your brain', MessageSquare],
  ['library', 'Source library', BookOpen],
];

function Brand() {
  return <><span className="brand-mark"><Layers3 size={21} strokeWidth={1.7} /></span><span>Second Brain</span></>;
}

function DocumentIcon({ type }) {
  const Icon = icons[type] || FileText;
  return <span className={`document-icon ${type}`}><Icon size={18} strokeWidth={1.8} /></span>;
}

function Status({ status = 'ready' }) {
  const statusLabels = { ready: 'Ready', queued: 'Queued', processing: 'Indexing', failed: 'Failed', deleting: 'Removing' };
  return <span className={`status ${status}`}><i />{statusLabels[status] || status}</span>;
}

function Orbit() {
  return <div className="orbit-art" aria-hidden="true">
    <div className="orbit-grid" />
    <span className="orbit orbit-one" /><span className="orbit orbit-two" /><span className="orbit orbit-three" />
    <span className="wire horizontal" /><span className="wire vertical" />
    <span className="orb orb-north" /><span className="orb orb-east" /><span className="orb orb-south" />
    <span className="orbit-node node-link"><Link2 size={19} /></span>
    <span className="orbit-node node-note"><FileText size={20} /></span>
    <span className="orbit-node node-spark"><Sparkles size={20} /></span>
    <span className="orbit-center"><Layers3 size={47} strokeWidth={1.25} /></span>
  </div>;
}

function Dialog({ title, subtitle, close, children }) {
  const ref = useRef(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} className="dialog" onCancel={event => { event.preventDefault(); close(); }}
    onClick={event => { if (event.target === event.currentTarget) close(); }}>
    <div className="dialog-inner">
      <button className="icon-button dialog-close" aria-label="Close dialog" onClick={close}><X size={20} /></button>
      <h2>{title}</h2>
      {subtitle && <p className="muted">{subtitle}</p>}
      {children}
    </div>
  </dialog>;
}

function AuthDialog({ close, onUser, initialMode }) {
  const [mode, setMode] = useState(initialMode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const register = mode === 'register';
  async function submit(event) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const values = Object.fromEntries(new FormData(event.currentTarget));
      const response = await api(`/auth/${mode}`, json(values));
      onUser(await response.json());
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <Dialog close={close} title={register ? 'Create your workspace' : 'Welcome back'}
    subtitle={register ? 'Save and search your own personal sources.' : 'Sign in to open your personal library.'}>
    <form className="dialog-form" onSubmit={submit}>
      {register && <label>Name<input name="name" autoComplete="name" required maxLength={100} /></label>}
      <label>Email<input name="email" type="email" autoComplete="email" required maxLength={254} /></label>
      <label>Password<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'}
        minLength={8} maxLength={128} required /></label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy && <LoaderCircle size={16} className="spin" />}
        {register ? 'Create account' : 'Sign in'}</button>
    </form>
    <p className="dialog-switch">{register ? 'Already have an account?' : 'New to Second Brain?'} <button className="text-button"
      onClick={() => { setMode(register ? 'login' : 'register'); setError(''); }}>{register ? 'Sign in' : 'Create an account'}</button></p>
  </Dialog>;
}

function UploadDialog({ close, onAdded, model }) {
  const [kind, setKind] = useState('upload');
  const [file, setFile] = useState(null);
  const [hover, setHover] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault();
    setError('');
    const values = new FormData(event.currentTarget);
    if (kind === 'upload') {
      if (!file) { setError('Choose a file to upload.'); return; }
      if (file.size > 10 * 1024 * 1024) { setError('The file exceeds 10 MB.'); return; }
      values.set('file', file);
    }
    setBusy(true);
    try {
      const response = await api('/documents', { method: 'POST', body: values });
      onAdded(await response.json());
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <Dialog close={close} title="Add a source" subtitle="Bring something new into your library.">
    <div className="tabs" aria-label="Source type">
      {[['upload', Upload, 'File'], ['note', NotebookPen, 'Note'], ['bookmark', Link2, 'Bookmark']].map(([id, Icon, title]) =>
        <button key={id} aria-pressed={kind === id} className={kind === id ? 'selected' : ''} onClick={() => { setKind(id); setError(''); }}>
          <Icon size={16} />{title}</button>)}
    </div>
    <form className="dialog-form" onSubmit={submit}>
      {kind === 'upload' && <label className={`drop-zone ${hover ? 'dragging' : ''}`}
        onDragOver={event => { event.preventDefault(); setHover(true); }} onDragLeave={() => setHover(false)}
        onDrop={event => { event.preventDefault(); setHover(false); setFile(event.dataTransfer.files[0]); }}>
        <Upload size={22} /><strong>{file?.name || 'Choose a file or drag it here'}</strong><small>PDF, Markdown, or TXT · Up to 10 MB</small>
        <input aria-label="Choose source file" type="file" accept=".pdf,.md,.markdown,.txt" onChange={event => setFile(event.target.files[0])} />
      </label>}
      {kind === 'bookmark' && <label>Article URL<input name="url" type="url" placeholder="https://example.com/article" required maxLength={2048} /></label>}
      <label>Title {kind !== 'note' && <small>Optional</small>}<input name="title" required={kind === 'note'} maxLength={250} placeholder="Source title" /></label>
      {kind === 'note' && <label>Note<textarea name="note" placeholder="Write or paste your note…" required rows={5} maxLength={100000} /></label>}
      <label>Source date <small>Optional</small><input name="source_date" type="date" /></label>
      {model === 'gemini' && <p className="notice"><Cloud size={16} /> Cloud mode sends source text to Google for indexing and answering questions.</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Plus size={17} />}Add source</button>
    </form>
  </Dialog>;
}

function SourceTable({ docs, open, add, loading, compact = false }) {
  if (!docs.length) return <div className="empty"><BookOpen size={26} /><strong>{loading ? 'Loading sources…' : 'No sources to show'}</strong>
    {!loading && <button className="secondary" onClick={add}><Plus size={16} /> Add source</button>}</div>;
  return <div className="table-scroll"><table className={compact ? 'source-table compact' : 'source-table'}>
    <thead><tr><th>Source</th><th>Type</th><th>Date <ArrowDown size={12} /></th><th>Status</th><th aria-label="Actions" /></tr></thead>
    <tbody>{docs.map(doc => <tr key={doc.id}>
      <td><button className="source-name" onClick={() => open(doc)}><DocumentIcon type={doc.type} /><span>{doc.title}</span></button></td>
      <td><span className="type-label">{typeLabels[doc.type]}</span></td>
      <td>{displayDate(doc.source_date || doc.ingested_at)}</td>
      <td><Status status={doc.status} /></td>
      <td><button className="icon-button row-action" aria-label={`View ${doc.title}`} onClick={() => open(doc)}><Ellipsis size={19} /></button></td>
    </tr>)}</tbody>
  </table></div>;
}

function SourceDialog({ doc, close, remove, reindexed, user }) {
  const [details, setDetails] = useState(doc);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const id = doc.document_id || doc.id;
  useEffect(() => {
    if (!user || doc.label) return;
    let live = true;
    setLoading(true);
    api(`/documents/${id}`).then(response => response.json()).then(result => {
      if (live) setDetails({ ...doc, ...result });
    }).catch(error => { if (live) setError(error.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [id, user, doc]);
  async function erase() {
    setBusy(true);
    setError('');
    try {
      await api(`/documents/${id}`, { method: 'DELETE' });
      remove(id);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  async function reindex() {
    setBusy(true);
    setError('');
    try {
      await api(`/documents/${id}/reindex`, { method: 'POST' });
      reindexed(doc.title);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  const excerpts = details.excerpts || (details.text ? [details] : []);
  return <Dialog title={doc.title} subtitle={`${typeLabels[doc.type] || 'Source'}${doc.label ? ` · Citation [${doc.label}]` : ''}`}
    close={close}>
    <div className="source-details">
      <div className="detail-meta"><DocumentIcon type={doc.type} /><Status status={details.status} />
        <span><CalendarDays size={15} />{displayDate(doc.date || doc.source_date || doc.ingested_at)}</span></div>
      {details.url && /^https?:\/\//i.test(details.url) && <a className="text-button external" href={details.url}
        target="_blank" rel="noopener noreferrer">Open original <ExternalLink size={15} /></a>}
      {details.last_error && <p className="notice">{details.last_error}</p>}
      {loading && <p className="muted">Loading source…</p>}
      {!loading && !excerpts.length && !error && <p className="muted">Extracted text will appear after the source is indexed.</p>}
      {user && !doc.label && (details.status === 'failed' || (details.status === 'ready' && doc.type === 'bookmark')) &&
        <div><button className="secondary" disabled={busy} onClick={reindex}>{details.status === 'failed' ? 'Retry indexing' : 'Refresh article'}</button></div>}
      {excerpts.map((excerpt, index) => <div className="excerpt" key={index}>
        {(excerpt.heading || excerpt.page) && <strong>{excerpt.heading || `Page ${excerpt.page}`}</strong>}
        <p>{excerpt.text}</p></div>)}
      {error && <p className="form-error" role="alert">{error}</p>}
      {user && !doc.label && <div className="delete-area">{confirm ? <><p>Remove this source and its indexed text?</p>
        <button className="secondary" onClick={() => setConfirm(false)}>Cancel</button><button className="danger" disabled={busy}
          onClick={erase}>{busy ? 'Removing…' : 'Remove source'}</button></> :
        <button className="text-button delete-button" onClick={() => setConfirm(true)}><Trash2 size={16} /> Remove source</button>}</div>}
    </div>
  </Dialog>;
}

function AnswerText({ text, sources, open }) {
  return text.split(/(\[\d+\])/).map((part, index) => {
    const source = part.startsWith('[') && sources.find(source => `[${source.label}]` === part);
    return source ? <button className="citation" key={index} onClick={() => open(source)} aria-label={`Citation ${source.label}, ${source.title}`}>{source.label}</button>
      : <span key={index}>{part}</span>;
  });
}

export default function Workspace() {
  const [view, setView] = useState('overview');
  const [user, setUser] = useState(null);
  const [docs, setDocs] = useState(examples);
  const [loading, setLoading] = useState(false);
  const [modal, setModal] = useState(null);
  const [selected, setSelected] = useState(null);
  const [mobile, setMobile] = useState(false);
  const [notice, setNotice] = useState('');
  const [listError, setListError] = useState('');
  const [search, setSearch] = useState('');
  const [libraryType, setLibraryType] = useState('');
  const [queryType, setQueryType] = useState('');
  const [page, setPage] = useState(0);
  const [question, setQuestion] = useState('');
  const [turns, setTurns] = useState([]);
  const [pending, setPending] = useState(false);
  const [sort, setSort] = useState('recent');
  const controller = useRef(null);
  const accountId = useRef(null);
  const askInput = useRef(null);
  const askEnd = useRef(null);
  const postAuth = useRef(null);

  function navigate(next) {
    setView(next);
    setMobile(false);
    if (window.location.hash !== `#${next}`) window.location.hash = next;
  }

  async function loadDocuments(showLoading = false) {
    const owner = accountId.current;
    if (!owner) return;
    if (showLoading) setLoading(true);
    try {
      const items = [];
      for (let offset = 0;; offset += 100) {
        const response = await api(`/documents?limit=100&offset=${offset}`);
        const data = await response.json();
        items.push(...data.items);
        if (!data.items.length || items.length >= data.total) break;
      }
      if (accountId.current === owner) {
        setDocs(items);
        setListError('');
      }
    } catch (error) {
      if (accountId.current === owner) setListError(error.message);
    } finally {
      if (showLoading && accountId.current === owner) setLoading(false);
    }
  }

  useEffect(() => {
    const sync = () => {
      const next = location.hash.slice(1);
      setView(['overview', 'ask', 'library', 'settings'].includes(next) ? next : 'overview');
    };
    sync();
    window.addEventListener('hashchange', sync);
    api('/me').then(response => response.json()).then(account => {
      if (accountId.current) return;
      accountId.current = account.id;
      setUser(account);
      setDocs([]);
    }).catch(() => {});
    return () => window.removeEventListener('hashchange', sync);
  }, []);

  useEffect(() => {
    if (user) loadDocuments(true);
  }, [user]);

  const working = docs.some(doc => ['queued', 'processing', 'deleting'].includes(doc.status));
  useEffect(() => {
    if (!user || !working) return;
    const interval = setInterval(() => loadDocuments(), 1600);
    return () => clearInterval(interval);
  }, [user, working]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(''), 4200);
    return () => clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    if (view === 'ask' && turns.length) askEnd.current?.scrollIntoView({ block: 'nearest' });
  }, [turns, view]);

  function auth(mode, after = null) {
    postAuth.current = after;
    setModal(mode);
  }

  function acceptUser(account) {
    controller.current?.abort();
    controller.current = null;
    setPending(false);
    setTurns([]);
    setDocs([]);
    accountId.current = account.id;
    setUser(account);
    setModal(postAuth.current);
    postAuth.current = null;
    setNotice(`Welcome, ${account.name.split(' ')[0]}.`);
  }

  function addSource() {
    if (user) setModal('upload');
    else auth('register', 'upload');
  }

  async function signOut() {
    try {
      await api('/auth/logout', { method: 'POST' });
      controller.current?.abort();
      controller.current = null;
      setPending(false);
      accountId.current = null;
      setLoading(false);
      setUser(null);
      setDocs(examples);
      setListError('');
      setTurns([]);
      navigate('overview');
      setNotice('Signed out.');
    } catch (error) {
      setNotice(error.message);
    }
  }

  function openSource(doc) {
    setSelected(doc);
    setModal('source');
  }

  async function ask(value) {
    const text = value.trim();
    if (text.length < 2 || controller.current) return;
    const request = new AbortController();
    controller.current = request;
    const id = globalThis.crypto?.randomUUID?.() || String(Date.now());
    const previous = turns.at(-1)?.question;
    setQuestion('');
    setPending(true);
    setTurns(current => [...current, { id, question: text, answer: '', sources: [], state: 'loading' }]);
    navigate('ask');
    const update = transform => setTurns(current => current.map(turn => turn.id === id ? transform(turn) : turn));
    try {
      if (!user) {
        const sources = previewSearch(text, queryType);
        const answer = sources.length ? sources.map(source => `${source.text} [${source.label}]`).join('\n\n')
          : 'I couldn’t find a matching passage in the sample library. Try asking about design research, product strategy, or weekly planning.';
        update(turn => ({ ...turn, sources, answer, state: 'done' }));
      } else {
        const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
        const response = await api('/query', { ...json({ question: text, timezone: zone, type: queryType || null,
          previous_question: previous || null }), signal: request.signal });
        let ended = false;
        await readEvents(response, (event, data) => {
          if (event === 'metadata') update(turn => ({ ...turn, sources: data.sources, requestId: data.request_id }));
          if (event === 'token') update(turn => ({ ...turn, answer: turn.answer + data.text }));
          if (event === 'done') { ended = true; update(turn => ({ ...turn, state: 'done' })); }
          if (event === 'error') { ended = true; update(turn => ({ ...turn, state: 'error', error: data.message })); }
        });
        if (!ended) throw new Error('The response ended early. Please try again.');
      }
    } catch (error) {
      update(turn => ({ ...turn, state: error.name === 'AbortError' ? 'stopped' : 'error',
        error: error.name === 'AbortError' ? 'Response stopped.' : error.message }));
    } finally {
      if (controller.current === request) {
        controller.current = null;
        setPending(false);
      }
    }
  }

  async function rate(turn, rating) {
    try {
      await api('/feedback', json({ request_id: turn.requestId, rating }));
      setTurns(current => current.map(item => item.id === turn.id ? { ...item, rating } : item));
      setNotice('Feedback saved.');
    } catch (error) {
      setNotice(error.message);
    }
  }

  function newChat() {
    controller.current?.abort();
    controller.current = null;
    setPending(false);
    setTurns([]);
    setQuestion('');
    navigate('ask');
    setTimeout(() => askInput.current?.focus(), 30);
  }

  const recent = docs.slice(0, 4);
  const filtered = docs.filter(doc => (!libraryType || libraryType === doc.type) && doc.title.toLowerCase().includes(search.trim().toLowerCase()));
  if (sort === 'title') filtered.sort((a, b) => a.title.localeCompare(b.title));
  else filtered.sort((a, b) => String(b.source_date || b.ingested_at || '').localeCompare(String(a.source_date || a.ingested_at || '')));
  const pageSize = 10;
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filtered.length / pageSize) - 1));
  const ready = docs.filter(doc => (doc.status || 'ready') === 'ready').length;
  const currentTitle = navigation.find(([id]) => id === view)?.[1] || 'Settings';

  return <div className="app-shell">
    {mobile && <button className="mobile-overlay" onClick={() => setMobile(false)} aria-label="Close navigation" />}
    <aside className={`sidebar ${mobile ? 'mobile-open' : ''}`}>
      <button className="brand" onClick={() => navigate('overview')}><Brand /></button>
      <div className="workspace-label"><span className="workspace-icon"><Layers3 size={15} /></span><div><strong>Personal workspace</strong>
        <small>{user ? 'Private library' : 'Sample library'}</small></div></div>
      <nav aria-label="Main navigation">
        <div className="nav-caption">WORKSPACE</div>
        {navigation.map(([id, label, Icon]) => <button key={id} className={view === id ? 'nav selected' : 'nav'}
          aria-current={view === id ? 'page' : undefined} onClick={() => navigate(id)}><Icon size={19} strokeWidth={1.75} />
          <span>{label}</span>{id === 'library' && <small>{docs.length}</small>}</button>)}
      </nav>
      <div className="sidebar-bottom">
        <button className={view === 'settings' ? 'nav selected' : 'nav'} onClick={() => navigate('settings')}><Settings size={19} strokeWidth={1.75} />Settings</button>
        <button className="nav" onClick={() => setModal('help')}><CircleHelp size={19} strokeWidth={1.75} />Help &amp; tips</button>
        <div className="profile">
          <span className="avatar">{user ? user.name.slice(0, 1).toUpperCase() : 'G'}</span>
          <div><strong>{user ? user.name : 'Guest workspace'}</strong><small>{user ? user.email : 'Preview mode'}</small></div>
          <button className="icon-button" onClick={user ? signOut : () => auth('login')} aria-label={user ? 'Sign out' : 'Sign in'}>
            {user ? <LogOut size={17} /> : <LogIn size={17} />}</button>
        </div>
      </div>
    </aside>

    <div className="main-shell">
      <header className="topbar">
        <div className="breadcrumbs"><button className="icon-button mobile-menu" onClick={() => setMobile(true)} aria-label="Open navigation"><Menu size={22} /></button>
          <span className="breadcrumb-root">Workspace</span><ChevronRight className="breadcrumb-arrow" size={14} /><strong>{currentTitle}</strong></div>
        <div className="top-actions">
          {!user && <button className="text-button top-signin" onClick={() => auth('login')}>Sign in</button>}
          <button className="primary top-add" onClick={addSource}><Plus size={18} /> Add source</button>
        </div>
      </header>
      <main className={`main-content ${view === 'ask' ? 'ask-page' : ''}`}>
        {listError && user && <p className="notice" role="alert">{listError} <button className="text-button" onClick={() => loadDocuments(true)}>Retry</button></p>}
        {view === 'overview' && <>
          <div className="section-intro"><h1>Overview</h1><p>A home for the things you want to remember.</p></div>
          <section className="hero">
            <Orbit />
            <div className="hero-content">
              <span className="hero-tag"><Sparkles size={14} /> YOUR KNOWLEDGE WORKSPACE</span>
              <h2>Meet your second brain.</h2>
              <p>Save what matters. Ask questions and find answers you can trace back to your sources.</p>
              <form className="hero-form" onSubmit={event => { event.preventDefault(); ask(question); }}>
                <Search size={20} /><input aria-label="Ask your library" value={question} maxLength={4000}
                  onChange={event => setQuestion(event.target.value)} placeholder="Ask anything about your sources…" />
                <button aria-label="Ask question" type="submit"><ArrowUpRight size={21} /></button>
              </form>
              <div className="hero-examples"><span>Try asking</span><button onClick={() => ask(starterQuestions[0])}>{starterQuestions[0]} <ArrowUpRight size={13} /></button></div>
            </div>
          </section>
          <div className="quick-grid">
            <button className="quick-card" onClick={() => navigate('library')}><span className="quick-icon green"><BookOpen size={19} /></span>
              <span><strong>Source library</strong><small>{docs.length} {docs.length === 1 ? 'source' : 'sources'} · {ready} ready</small></span><ArrowRight className="quick-arrow" size={17} /></button>
            <button className="quick-card" onClick={newChat}><span className="quick-icon violet"><MessageSquare size={18} /></span>
              <span><strong>Ask your brain</strong><small>Chat with your sources</small></span><ArrowRight className="quick-arrow" size={17} /></button>
            <button className="quick-card" onClick={addSource}><span className="quick-icon gold"><Plus size={21} /></span>
              <span><strong>Add a source</strong><small>Files, notes, and bookmarks</small></span><ArrowRight className="quick-arrow" size={17} /></button>
          </div>
          <section className="recent-section">
            <div className="section-heading"><div><h2>Recent sources</h2><p>{user ? 'The latest additions to your library.' : 'Explore the sources in this sample library.'}</p></div>
              <button className="secondary" onClick={() => navigate('library')}>View library <ArrowRight size={15} /></button></div>
            <SourceTable docs={recent} open={openSource} add={addSource} loading={loading} compact />
          </section>
        </>}

        {view === 'library' && <>
          <div className="section-intro"><h1>Source library</h1><p>Find, review, and manage the material your brain can search.</p></div>
          <div className="library-tools">
            <label className="search-field"><Search size={18} /><input aria-label="Search sources" placeholder="Search sources…" value={search}
              onChange={event => { setSearch(event.target.value); setPage(0); }} /></label>
            <label className="select-field"><span className="sr-only">Source type</span><select value={libraryType}
              onChange={event => { setLibraryType(event.target.value); setPage(0); }}><option value="">All types</option>
              {Object.entries(typeLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select><ChevronDown size={15} /></label>
            <label className="select-field"><span className="sr-only">Sort sources</span><select value={sort}
              onChange={event => { setSort(event.target.value); setPage(0); }}><option value="recent">Newest first</option><option value="title">Title A–Z</option></select><ChevronDown size={15} /></label>
          </div>
          <SourceTable docs={filtered.slice(currentPage * pageSize, (currentPage + 1) * pageSize)} open={openSource} add={addSource} loading={loading} />
          <div className="pagination"><span>{filtered.length ? `${currentPage * pageSize + 1}–${Math.min(filtered.length, (currentPage + 1) * pageSize)} of ${filtered.length}` : '0'} sources</span>
            <button className="icon-button" aria-label="Previous page" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}><ChevronLeft size={18} /></button>
            <button className="icon-button" aria-label="Next page" disabled={(currentPage + 1) * pageSize >= filtered.length} onClick={() => setPage(currentPage + 1)}><ChevronRight size={18} /></button>
          </div>
        </>}

        {view === 'ask' && <>
          <div className="section-intro chat-intro"><div><h1>Ask your brain</h1><p>Explore your library through questions and cited answers.</p></div>
            {turns.length > 0 && <button className="secondary" onClick={newChat}><Plus size={16} /> New chat</button>}</div>
          {turns.length === 0 ? <section className="chat-empty"><span className="chat-mark"><Sparkles size={29} strokeWidth={1.55} /></span>
            <h2>What’s on your mind?</h2><p>{user ? 'Ask a question about the sources you’ve saved.' : 'Try a question about the sample library.'}</p>
            <div className="suggestions">{starterQuestions.map(prompt => <button className="secondary" key={prompt} onClick={() => ask(prompt)}>{prompt}<ArrowUpRight size={15} /></button>)}</div>
          </section> : <div className="conversation" aria-live="polite">
            {turns.map(turn => <section className="turn" key={turn.id}><div className="question-bubble">{turn.question}</div>
              <div className="answer"><span className="answer-icon"><Sparkles size={19} /></span><div className="answer-content">
                <strong className="answer-by">Second Brain</strong>
                {turn.answer && <div className="answer-text"><AnswerText text={turn.answer} sources={turn.sources} open={openSource} /></div>}
                {turn.state === 'loading' && <span className="thinking"><LoaderCircle size={16} className="spin" />{turn.answer ? 'Writing…' : 'Searching your sources…'}</span>}
                {turn.error && <p className={turn.state === 'error' ? 'form-error' : 'muted'}>{turn.error}</p>}
                {turn.state === 'done' && turn.sources.length > 0 && <div className="citations-list">{turn.sources.map(source =>
                  <button key={source.id} onClick={() => openSource(source)}><span>{source.label}</span>{source.title}{source.page ? ` · p. ${source.page}` : ''}<ArrowUpRight size={13} /></button>)}</div>}
                {user && turn.state === 'done' && turn.requestId && <div className="rating">
                  <button className={`icon-button ${turn.rating === 1 ? 'rated' : ''}`} aria-label="Helpful answer" aria-pressed={turn.rating === 1} onClick={() => rate(turn, 1)}><ThumbsUp size={16} /></button>
                  <button className={`icon-button ${turn.rating === -1 ? 'rated' : ''}`} aria-label="Unhelpful answer" aria-pressed={turn.rating === -1} onClick={() => rate(turn, -1)}><ThumbsDown size={16} /></button></div>}
              </div></div></section>)}
            <div ref={askEnd} />
          </div>}
          <div className="composer-area">
            <form className="composer" onSubmit={event => { event.preventDefault(); ask(question); }}>
              <textarea rows={2} ref={askInput} aria-label="Your question" placeholder="Ask your sources a question…" value={question}
                maxLength={4000} onChange={event => setQuestion(event.target.value)}
                onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); ask(question); } }} />
              <div className="composer-actions">
                <label className="select-field"><span className="sr-only">Search source type</span><select value={queryType}
                  onChange={event => setQueryType(event.target.value)}><option value="">All sources</option>
                  {Object.entries(typeLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select><ChevronDown size={14} /></label>
                {pending ? <button type="button" className="secondary" onClick={() => controller.current?.abort()}>Stop</button>
                  : <button className="primary" disabled={question.trim().length < 2}>Ask <ArrowRight size={16} /></button>}
              </div>
            </form>
            <p className="composer-note"><ShieldCheck size={14} />{user?.model_mode === 'gemini'
              ? 'Cloud mode sends retrieved source text to Google.' : user ? 'Answers are grounded in your indexed sources.' : 'You’re searching sample sources.'}</p>
          </div>
        </>}

        {view === 'settings' && <>
          <div className="section-intro"><h1>Settings</h1><p>Manage your workspace access and see where your source data is processed.</p></div>
          <div className="settings-card"><h2>Account</h2>{user ? <><p>{user.name} · {user.email}</p><button className="secondary" onClick={signOut}><LogOut size={16} /> Sign out</button></>
            : <><p>Sign in to access your personal library, or create an account to start saving sources.</p><button className="primary" onClick={() => auth('login')}>Sign in</button>
            <button className="text-button" onClick={() => auth('register')}>Create account</button></>}</div>
          <div className="settings-card"><h2>Source processing</h2><p>{user?.model_mode === 'gemini' ?
            'Cloud mode uses Gemini. Source text goes to Google when indexing and when retrieved for answers.' : user?.model_mode === 'ollama' ?
            'Self-hosted mode uses Ollama for embeddings and answers.' : 'Local mode answers with excerpts from matching sources. A model provider is optional.'}</p></div>
        </>}
      </main>
    </div>
    {notice && <div className="toast" role="status"><Check size={18} />{notice}<button className="icon-button" aria-label="Dismiss message" onClick={() => setNotice('')}><X size={16} /></button></div>}
    {(modal === 'login' || modal === 'register') && <AuthDialog initialMode={modal} close={() => setModal(null)} onUser={acceptUser} />}
    {modal === 'upload' && <UploadDialog close={() => setModal(null)} model={user?.model_mode} onAdded={job => {
      setModal(null); setNotice(job.state === 'ready' ? 'This source is already indexed.' : `Added ${job.title}.`);
      navigate('library'); loadDocuments(true);
    }} />}
    {modal === 'source' && selected && <SourceDialog doc={selected} user={user} close={() => setModal(null)} reindexed={title => {
      setModal(null); setNotice(`Indexing ${title}.`); loadDocuments(true);
    }} remove={id => {
      setDocs(current => current.filter(doc => doc.id !== id)); setModal(null); setNotice('Source removed.');
    }} />}
    {modal === 'help' && <Dialog title="Using Second Brain" close={() => setModal(null)}>
      <div className="help"><p><strong>Add a source.</strong> Save a note, public article link, or document to your account. Wait for its status to say Ready.</p>
        <p><strong>Ask a question.</strong> Use the full title or a specific detail. You can narrow your search with phrases such as “last week” or an ISO date.</p>
        <p><strong>Follow the citations.</strong> Open a numbered citation to read the source passage behind an answer.</p></div>
      <button className="secondary" onClick={() => setModal(null)}><ArrowLeft size={16} /> Back to workspace</button></Dialog>}
  </div>;
}
