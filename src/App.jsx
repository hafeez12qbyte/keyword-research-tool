import { useEffect, useMemo, useState } from 'react'

const API = import.meta.env.VITE_API_BASE || '/api'

export default function App() {
  const [seed, setSeed] = useState('')
  const [deep, setDeep] = useState(false)
  const [trends, setTrends] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [data, setData] = useState(null)
  const [sources, setSources] = useState([])
  const [text, setText] = useState('')
  const [intent, setIntent] = useState('All')
  const [type, setType] = useState('All')
  const [minOpp, setMinOpp] = useState(0)
  const [sortKey, setSortKey] = useState('opportunity_score')
  const [sortDir, setSortDir] = useState(-1)
  const [groupByCluster, setGroupByCluster] = useState(false)
  const [saved, setSaved] = useState(() => { try { return JSON.parse(localStorage.getItem('kw-saved') || '[]') } catch { return [] } })
  const [showSaved, setShowSaved] = useState(false)
  const [brief, setBrief] = useState(null)
  const [briefLoading, setBriefLoading] = useState(false)

  useEffect(() => { fetch(`${API}/sources`).then(r => r.json()).then(d => setSources(d.sources || [])).catch(() => {}) }, [])
  useEffect(() => { fetch(`${API}/trends`).then(r => r.json()).then(d => setTrends(d.trends || [])).catch(() => {}) }, [])
  useEffect(() => { localStorage.setItem('kw-saved', JSON.stringify(saved)) }, [saved])

  async function doResearch(s) {
    setError(''); setBrief(null)
    if (s.length < 3) { setError('Seed keyword must be at least 3 characters.'); return }
    setLoading(true)
    try {
      const r = await fetch(`${API}/research`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ seed: s, deep }) })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || 'Search failed')
      setData(d)
    } catch (err) { setError(err.message || 'Search failed — is the backend running?') }
    setLoading(false)
  }

  function research(e) { e.preventDefault(); doResearch(seed.trim()) }
  function trendClick(t) { setSeed(t.title); doResearch(t.title) }

  const rows = useMemo(() => {
    if (!data) return []
    let out = data.keywords.filter(k =>
      (!showSaved || saved.includes(k.keyword)) &&
      (intent === 'All' || k.intent === intent) &&
      (type === 'All' || k.type === type) &&
      k.opportunity_score >= Number(minOpp) &&
      k.keyword.toLowerCase().includes(text.toLowerCase()))
    out = [...out].sort((a, b) => {
      const av = a[sortKey], bv = b[sortKey]
      return (typeof av === 'string' ? av.localeCompare(bv) : av - bv) * sortDir
    })
    return out
  }, [data, text, intent, type, minOpp, sortKey, sortDir, showSaved, saved])

  function toggleSort(k) { if (sortKey === k) setSortDir(d => -d); else { setSortKey(k); setSortDir(k === 'keyword' ? 1 : -1) } }
  function toggleSave(kw) { setSaved(s => s.includes(kw) ? s.filter(x => x !== kw) : [...s, kw]) }

  function exportCsv() {
    const head = 'keyword,sources,type,intent,word_count,difficulty,opportunity_score,relevance_score,cluster,covered_by_url\n'
    const body = rows.map(r => [r.keyword, r.sources.join('|'), r.type, r.intent, r.word_count, r.difficulty, r.opportunity_score, r.relevance_score, r.cluster, r.covered_by ? r.covered_by.url : ''].map(v => `"${String(v).replaceAll('"', '""')}"`).join(',')).join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([head + body], { type: 'text/csv' }))
    a.download = 'keywords.csv'; a.click(); URL.revokeObjectURL(a.href)
  }

  async function makeBrief(kw) {
    setBriefLoading(true); setBrief(null)
    const qs = data ? data.keywords.filter(k => k.type === 'question').slice(0, 10).map(k => k.keyword) : []
    try {
      const r = await fetch(`${API}/brief`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keyword: kw, related_questions: qs }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Brief failed')
      setBrief(d)
    } catch (err) { setError(err.message) }
    setBriefLoading(false)
  }

  const grouped = useMemo(() => {
    const m = {}
    rows.forEach(r => { (m[r.cluster] = m[r.cluster] || []).push(r) })
    return Object.entries(m).sort((a, b) => a[0].localeCompare(b[0]))
  }, [rows])

  const table = (list) => (
    <div className="tableWrap"><table>
      <thead><tr>
        <th onClick={() => toggleSort('keyword')}>Keyword ↕</th><th>Source</th><th>Type</th><th>Intent</th>
        <th onClick={() => toggleSort('difficulty')}>Difficulty (est.) ↕</th>
        <th onClick={() => toggleSort('opportunity_score')}>Opportunity ↕</th>
        <th onClick={() => toggleSort('relevance_score')}>Relevance ↕</th><th>Cluster</th><th></th>
      </tr></thead>
      <tbody>{list.map(r => (
        <tr key={r.keyword}>
          <td><button className="kw" onClick={() => makeBrief(r.keyword)}>{r.keyword}</button>
            {r.covered_by && <a className="covered" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}>Covered</a>}</td>
          <td>{r.sources.join(', ')}</td><td>{r.type}</td><td>{r.intent}</td>
          <td>{r.difficulty}</td><td><span className="badge">{r.opportunity_score}</span></td><td>{r.relevance_score}</td><td>{r.cluster}</td>
          <td><button className="saveBtn" onClick={() => toggleSave(r.keyword)}>{saved.includes(r.keyword) ? '★ Saved' : '☆ Save'}</button></td>
        </tr>))}
      </tbody></table></div>
  )

  return (
    <div className="page">
      <header><h1>Keyword Research Tool</h1><p>Free keyword ideas for blogging — built for SoloBiz AI Tools.</p>
        <p className="note">No fake volume — scores are estimates from free signals.</p>
        {sources.length > 0 && <p className="sources">Sources: {sources.map(s => `${s.name}: ${s.live ? 'live ✓' : 'down ✗'}`).join(' · ')}</p>}
      </header>
      <form onSubmit={research} className="searchBar">
        <input value={seed} onChange={e => setSeed(e.target.value)} placeholder="Seed keyword, e.g. ai tools for freelancers" aria-label="Seed keyword" />
        <label className="deepToggle"><input type="checkbox" checked={deep} onChange={e => setDeep(e.target.checked)} /> Deep expansion (A–Z, slower)</label>
        <button type="submit" disabled={loading}>{loading ? 'Researching…' : 'Research'}</button>
      </form>
      {trends.length > 0 && <section className="trends">
        <h2>Trending in the US today</h2>
        <div className="trendList">{trends.map(t => (
          <button key={t.title} type="button" className="trend" onClick={() => trendClick(t)}>{t.title}{t.approx_traffic && <span> · {t.approx_traffic} searches</span>}</button>
        ))}</div>
      </section>}
      {error && <div className="error" role="alert">{error}</div>}
      {loading && <p className="loading">Fetching suggestions from free sources…</p>}
      {data && <>
        <section className="stats">
          <div><strong>{data.stats.total}</strong><span>Total keywords</span></div>
          <div><strong>{data.stats.questions}</strong><span>Questions</span></div>
          <div><strong>{data.stats.avg_opportunity}</strong><span>Avg opportunity</span></div>
          <div><strong>{data.stats.clusters}</strong><span>Clusters</span></div>
          <div><strong>{saved.length}</strong><span>Saved</span></div>
        </section>
        <section className="filters">
          <input value={text} onChange={e => setText(e.target.value)} placeholder="Filter keywords…" aria-label="Filter keywords" />
          <select value={intent} onChange={e => setIntent(e.target.value)} aria-label="Intent filter">
            <option>All</option><option>Informational</option><option>Commercial</option><option>Transactional</option><option>Navigational</option>
          </select>
          <select value={type} onChange={e => setType(e.target.value)} aria-label="Type filter">
            <option>All</option><option>seed</option><option>question</option><option>long-tail</option><option>commercial</option><option>comparison</option><option>core</option>
          </select>
          <label>Min opportunity <input type="number" min="0" max="100" value={minOpp} onChange={e => setMinOpp(e.target.value)} /></label>
          <label><input type="checkbox" checked={groupByCluster} onChange={e => setGroupByCluster(e.target.checked)} /> Group by cluster</label>
          <label><input type="checkbox" checked={showSaved} onChange={e => setShowSaved(e.target.checked)} /> Saved only</label>
          <button onClick={exportCsv} type="button">Export CSV ({rows.length})</button>
        </section>
        <p className="count">Showing {rows.length} of {data.stats.total} keywords. Click a keyword for a blog brief.</p>
        {groupByCluster ? grouped.map(([c, list]) => <div key={c}><h2 className="clusterTitle">{c} ({list.length})</h2>{table(list)}</div>) : table(rows)}
        {rows.length === 0 && <p>No keywords match these filters.</p>}
      </>}
      {briefLoading && <p className="loading">Building brief…</p>}
      {brief && <section className="brief">
        <h2>Blog Brief: {brief.keyword}</h2>
        <h3>Title options</h3><ul>{brief.titles.map(t => <li key={t}>{t}</li>)}</ul>
        <h3>Meta description ({brief.meta_description.length} chars)</h3><p>{brief.meta_description}</p>
        <h3>H1</h3><p>{brief.h1}</p>
        <h3>H2 outline</h3><ol>{brief.outline.map(o => <li key={o}>{o}</li>)}</ol>
        <h3>FAQ questions</h3><ul>{brief.faqs.map(f => <li key={f}>{f}</li>)}</ul>
        {brief.internal_links && brief.internal_links.length > 0 && <>
          <h3>Internal links — published SoloBiz posts</h3>
          <ul>{brief.internal_links.map(l => <li key={l.url}><a href={l.url} target="_blank" rel="noreferrer">{l.title}</a></li>)}</ul>
        </>}
        <h3>Internal linking</h3><p>{brief.internal_link_note}</p>
      </section>}
      <footer><p>Data: Google / YouTube / Bing / DuckDuckGo autocomplete (free) · US daily trends via Google Trends RSS · coverage &amp; internal links from the SoloBiz RSS feed. Difficulty &amp; opportunity are heuristic estimates, not search volume.</p></footer>
    </div>
  )
}
