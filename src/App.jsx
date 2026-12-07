import { useEffect, useMemo, useRef, useState } from 'react'

const API = import.meta.env.VITE_API_BASE || '/api'
const COUNTRIES = [
  ['US', 'United States'], ['GB', 'United Kingdom'], ['PK', 'Pakistan'], ['IN', 'India'],
  ['AE', 'UAE'], ['CA', 'Canada'], ['AU', 'Australia'],
]
// Place names for the daily-trends heading/note ("Trending in the US today").
const TREND_PLACES = { US: 'the US', GB: 'the UK', PK: 'Pakistan', IN: 'India', AE: 'the UAE', CA: 'Canada', AU: 'Australia' }

function Sparkline({ values }) {
  if (!values || values.length < 2) return null
  const w = 168, h = 38
  const step = w / (values.length - 1)
  const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(h - 3 - (Math.max(0, Math.min(100, v)) / 100) * (h - 6)).toFixed(1)}`).join(' ')
  return (
    <svg className="spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Google Trends interest sparkline">
      <polyline points={pts} fill="none" stroke="#fbbf24" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
function monthLabel(ym) {
  const [y, m] = String(ym || '').split('-')
  const name = MONTH_NAMES[Number(m) - 1]
  return name ? `${name} ${y}` : ym
}

function WikiBars({ monthly }) {
  if (!monthly || monthly.length === 0) return null
  const max = Math.max(...monthly.map(m => m.views), 1)
  return (
    <>
      <div className="wikiBars" role="img" aria-label="Monthly Wikipedia article views, last 12 complete months">
        {monthly.map(m => (
          <div key={m.month} className="wikiBarCol" title={`${monthLabel(m.month)}: ${m.views.toLocaleString()} views`}>
            <div className="wikiBar" style={{ height: `${Math.max(4, Math.round((m.views / max) * 100))}%` }} />
            <span className="wikiBarMonth">{MONTH_NAMES[Number(m.month.slice(5)) - 1] || ''}</span>
          </div>
        ))}
      </div>
      <ul className="wikiMonthList">
        {monthly.map(m => <li key={m.month}>{monthLabel(m.month)} · <strong>{m.views.toLocaleString()}</strong></li>)}
      </ul>
    </>
  )
}

function relTime(iso) {
  if (!iso) return ''
  const then = Date.parse(iso)
  if (Number.isNaN(then)) return iso
  const mins = Math.max(0, Math.round((Date.now() - then) / 60000))
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  const hrs = Math.round(mins / 60)
  if (hrs < 24) return `${hrs}h ago`
  const days = Math.round(hrs / 24)
  if (days < 30) return `${days}d ago`
  return new Date(then).toLocaleDateString()
}

// Error text for the views: a network-level failure (the browser's raw
// TypeError 'Failed to fetch', an aborted request, a dropped connection)
// gets one clear human message; server JSON errors (thrown as plain Errors
// carrying the API's detail text) pass through unchanged.
const NETWORK_ERROR_TEXT = "The request didn't finish — the site may be slow or the connection dropped. Please try again."
function errText(err, fallback) {
  if (err instanceof TypeError || (err && err.name === 'AbortError') || (err && /failed to fetch|networkerror|load failed/i.test(err.message || ''))) return NETWORK_ERROR_TEXT
  return (err && err.message) || fallback
}

// Sidebar nav icons: tiny inline SVGs, one consistent stroke style, currentColor
// so each icon tints with its nav item's state (muted / hover / amber active).
const NAV_ICONS = {
  research: (<><circle cx="11" cy="11" r="7" /><line x1="21" y1="21" x2="16.5" y2="16.5" /></>),
  bulk: (<><polygon points="12 2 2 7 12 12 22 7" /><polyline points="2 17 12 22 22 17" /><polyline points="2 12 12 17 22 12" /></>),
  rank: (<><line x1="18" y1="20" x2="18" y2="10" /><line x1="12" y1="20" x2="12" y2="4" /><line x1="6" y1="20" x2="6" y2="14" /></>),
  gap: (<><rect x="3" y="4" width="6" height="16" rx="1" /><rect x="15" y="4" width="6" height="16" rx="1" /></>),
  saved: (<><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" /></>),
  trending: (<><polyline points="23 6 13.5 15.5 8.5 10.5 1 18" /><polyline points="17 6 23 6 23 12" /></>),
}

function NavGlyph({ name }) {
  return (
    <svg className="navIcon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{NAV_ICONS[name]}</svg>
  )
}

function Bar({ value, tone }) {
  return (
    <span className="barWrap">
      <span className={`bar ${tone || ''}`}><span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></span>
      <span className="barVal">{value}</span>
    </span>
  )
}

export default function App() {
  const [mode, setMode] = useState('research')
  const [seed, setSeed] = useState('')
  const [deep, setDeep] = useState(false)
  const [country, setCountry] = useState(() => { try { return localStorage.getItem('kw-country') || 'US' } catch { return 'US' } })
  const [trends, setTrends] = useState([])
  // Daily-trends country: independent of the research country, not persisted.
  const [trendsGeo, setTrendsGeo] = useState('US')
  const [trendsLoading, setTrendsLoading] = useState(true)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [data, setData] = useState(null)
  const [sources, setSources] = useState([])
  const [text, setText] = useState('')
  const [intent, setIntent] = useState('All')
  const [type, setType] = useState('All')
  const [sourceFilter, setSourceFilter] = useState('All')
  const [minOpp, setMinOpp] = useState(0)
  const [sortKey, setSortKey] = useState('opportunity_score')
  const [sortDir, setSortDir] = useState(-1)
  const [groupByCluster, setGroupByCluster] = useState(false)
  const [saved, setSaved] = useState(() => { try { return JSON.parse(localStorage.getItem('kw-saved') || '[]') } catch { return [] } })
  const [showSaved, setShowSaved] = useState(false)
  const [brief, setBrief] = useState(null)
  const [briefLoading, setBriefLoading] = useState(false)
  // v4 state
  const [selected, setSelected] = useState([])
  const [serp, setSerp] = useState(null)
  const [interest, setInterest] = useState(null)
  const [interestLoading, setInterestLoading] = useState(false)
  const [bulkText, setBulkText] = useState('')
  const [bulkData, setBulkData] = useState(null)
  const [bulkLoading, setBulkLoading] = useState(false)
  const [bulkSortKey, setBulkSortKey] = useState('opportunity_score')
  const [bulkSortDir, setBulkSortDir] = useState(-1)
  // v5 state
  const [wiki, setWiki] = useState(null)
  const [wikiLoading, setWikiLoading] = useState(false)
  const [rankKw, setRankKw] = useState('')
  const [rankDomain, setRankDomain] = useState(() => { try { return localStorage.getItem('kw-rank-domain') || '' } catch { return '' } })
  const [rankData, setRankData] = useState(null)
  const [rankLoading, setRankLoading] = useState(false)
  const [gapUrl, setGapUrl] = useState('')
  const [gapData, setGapData] = useState(null)
  const [gapLoading, setGapLoading] = useState(false)
  // v5.1 state — topic news (Trending view)
  const [newsTopic, setNewsTopic] = useState('')
  const [newsData, setNewsData] = useState(null)
  const [newsLoading, setNewsLoading] = useState(false)
  // v5.4 state — topic trend: Wikipedia demand trend + related searches
  const [topicTrend, setTopicTrend] = useState(null)
  const [topicTrendLoading, setTopicTrendLoading] = useState(false)
  // phone drawer sidebar (<=920px): always starts closed, never persisted
  const [navOpen, setNavOpen] = useState(false)
  const [isPhone, setIsPhone] = useState(() => typeof window !== 'undefined' && window.matchMedia('(max-width: 920px)').matches)
  const burgerRef = useRef(null)
  const closeNavRef = useRef(null)
  const sidenavRef = useRef(null)

  useEffect(() => { fetch(`${API}/sources`).then(r => r.json()).then(d => setSources(d.sources || [])).catch(() => {}) }, [])
  useEffect(() => {
    let live = true
    setTrendsLoading(true)
    fetch(`${API}/trends?geo=${trendsGeo}`)
      .then(r => r.json())
      .then(d => { if (live) { setTrends(d.trends || []); setTrendsLoading(false) } })
      .catch(() => { if (live) { setTrends([]); setTrendsLoading(false) } })
    return () => { live = false }
  }, [trendsGeo])
  useEffect(() => { localStorage.setItem('kw-saved', JSON.stringify(saved)) }, [saved])
  useEffect(() => { try { localStorage.setItem('kw-country', country) } catch {} }, [country])
  useEffect(() => { try { localStorage.setItem('kw-rank-domain', rankDomain) } catch {} }, [rankDomain])

  // Phone drawer: track the <=920px breakpoint; growing past it closes the drawer.
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 920px)')
    const onChange = e => { setIsPhone(e.matches); if (!e.matches) setNavOpen(false) }
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  // While the drawer is open: lock body scroll and move focus to its close
  // button; while it is closed on a phone, keep it inert (unreachable).
  useEffect(() => {
    document.body.classList.toggle('navLocked', navOpen)
    if (sidenavRef.current) sidenavRef.current.inert = isPhone && !navOpen
    if (navOpen) closeNavRef.current?.focus()
    return () => document.body.classList.remove('navLocked')
  }, [navOpen, isPhone])
  // ESC closes the drawer.
  useEffect(() => {
    if (!navOpen) return
    const onKey = e => { if (e.key === 'Escape') closeNav() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navOpen, isPhone])

  function closeNav() {
    setNavOpen(false)
    if (isPhone) burgerRef.current?.focus()
  }

  async function doResearch(s, ctry) {
    setError(''); setBrief(null); setSerp(null); setInterest(null); setSelected([])
    if (s.length < 3) { setError('Seed keyword must be at least 3 characters.'); return }
    setLoading(true)
    try {
      const r = await fetch(`${API}/research`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ seed: s, deep, country: ctry || country }) })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || 'Search failed')
      setData(d)
    } catch (err) { setError(errText(err, 'Search failed — is the backend running?')) }
    setLoading(false)
  }

  function research(e) { e.preventDefault(); doResearch(seed.trim(), country) }
  function trendClick(t) { setMode('research'); setSeed(t.title); doResearch(t.title, country) }
  // Plain-text research trigger (related-search chips, SERP extras):
  // same behaviour as a daily-trend chip click — doResearch also clears
  // the open drawers, so a SERP extra click closes the SERP sheet.
  function researchQuery(q) { setMode('research'); setSeed(q); doResearch(q, country) }

  const rows = useMemo(() => {
    if (!data) return []
    let out = data.keywords.filter(k =>
      (!showSaved || saved.includes(k.keyword)) &&
      (intent === 'All' || k.intent === intent) &&
      (type === 'All' || k.type === type) &&
      (sourceFilter === 'All' || k.sources.includes(sourceFilter)) &&
      k.opportunity_score >= Number(minOpp) &&
      k.keyword.toLowerCase().includes(text.toLowerCase()))
    out = [...out].sort((a, b) => {
      const av = a[sortKey], bv = b[sortKey]
      return (typeof av === 'string' ? av.localeCompare(bv) : av - bv) * sortDir
    })
    return out
  }, [data, text, intent, type, sourceFilter, minOpp, sortKey, sortDir, showSaved, saved])

  const topOpps = useMemo(() => {
    if (!data) return []
    return [...data.keywords].sort((a, b) => b.opportunity_score - a.opportunity_score).slice(0, 3)
  }, [data])

  function toggleSort(k) { if (sortKey === k) setSortDir(d => -d); else { setSortKey(k); setSortDir(k === 'keyword' ? 1 : -1) } }
  function toggleSave(kw) { setSaved(s => s.includes(kw) ? s.filter(x => x !== kw) : [...s, kw]) }
  function toggleSelect(kw) {
    setSelected(s => {
      if (s.includes(kw)) return s.filter(x => x !== kw)
      if (s.length >= 5) { setError('Interest comparison is limited to 5 keywords — unselect one first.'); return s }
      setError(''); return [...s, kw]
    })
  }

  function downloadCsv(head, body, name) {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([head + body], { type: 'text/csv' }))
    a.download = name; a.click(); URL.revokeObjectURL(a.href)
  }
  const esc = v => `"${String(v).replaceAll('"', '""')}"`

  function exportCsv() {
    const head = 'keyword,sources,type,intent,word_count,difficulty,opportunity_score,relevance_score,cluster,covered_by_url\n'
    const body = rows.map(r => [r.keyword, r.sources.join('|'), r.type, r.intent, r.word_count, r.difficulty, r.opportunity_score, r.relevance_score, r.cluster, r.covered_by ? r.covered_by.url : ''].map(esc).join(',')).join('\n')
    downloadCsv(head, body, 'keywords.csv')
  }

  async function makeBrief(kw) {
    setBriefLoading(true); setBrief(null)
    const qs = data ? data.keywords.filter(k => k.type === 'question').slice(0, 10).map(k => k.keyword) : []
    try {
      const r = await fetch(`${API}/brief`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keyword: kw, related_questions: qs }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Brief failed')
      setBrief(d)
    } catch (err) { setError(errText(err, 'Brief failed')) }
    setBriefLoading(false)
  }

  async function openSerp(kw) {
    setWiki(null)
    setSerp({ keyword: kw, loading: true })
    try {
      const r = await fetch(`${API}/serp`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keyword: kw }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'SERP lookup failed')
      setSerp({ keyword: kw, loading: false, data: d })
    } catch (err) { setSerp({ keyword: kw, loading: false, data: { available: false, reason: 'Live search results could not be fetched right now — try again shortly.' } }) }
  }

  async function compareInterest() {
    if (!selected.length) return
    setInterestLoading(true); setInterest(null)
    try {
      const r = await fetch(`${API}/interest`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keywords: selected, country }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Interest lookup failed')
      setInterest(d)
    } catch (err) { setInterest({ available: false, results: {}, keywords: selected }) }
    setInterestLoading(false)
  }

  async function loadWiki(kw) {
    setWikiLoading(true); setWiki(null)
    try {
      const r = await fetch(`${API}/wikiviews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keyword: kw }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Wikipedia lookup failed')
      setWiki(d)
    } catch (err) { setWiki({ available: false, reason: 'pageview data unavailable' }) }
    setWikiLoading(false)
  }

  async function doRank(e) {
    e.preventDefault(); setError('')
    const kw = rankKw.trim(), dom = rankDomain.trim()
    if (kw.length < 3) { setError('Keyword must be at least 3 characters.'); return }
    if (!dom) { setError('Enter your domain, e.g. solobizaitools.blogspot.com'); return }
    setRankLoading(true); setRankData(null)
    try {
      const r = await fetch(`${API}/rank`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keyword: kw, domain: dom, country }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Rank check failed')
      setRankData(d)
    } catch (err) { setError(errText(err, 'Rank check failed')) }
    setRankLoading(false)
  }

  async function doGap(e) {
    e.preventDefault(); setError('')
    if (gapUrl.trim().length < 4) { setError('Enter a competitor website URL.'); return }
    setGapLoading(true); setGapData(null)
    try {
      const r = await fetch(`${API}/gap`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: gapUrl.trim() }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Content gap check failed')
      setGapData(d)
    } catch (err) { setError(errText(err, 'Content gap check failed')) }
    setGapLoading(false)
  }

  async function loadTopicTrend(t) {
    setTopicTrendLoading(true); setTopicTrend(null)
    try {
      const r = await fetch(`${API}/topictrend`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ topic: t }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Topic trend failed')
      setTopicTrend(d)
    } catch { setTopicTrend(null) }
    setTopicTrendLoading(false)
  }

  async function doNews(e) {
    e.preventDefault(); setError('')
    const t = newsTopic.trim()
    if (!t) { setError('Enter a topic to get its latest news.'); return }
    setNewsLoading(true); setNewsData(null)
    loadTopicTrend(t)
    try {
      const r = await fetch(`${API}/topicnews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ topic: t, country }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'News lookup failed')
      setNewsData(d)
    } catch (err) { setError(errText(err, 'News lookup failed')) }
    setNewsLoading(false)
  }

  async function doBulk() {
    setError('')
    const kws = bulkText.split('\n').map(s => s.trim()).filter(Boolean)
    if (!kws.length) { setError('Paste at least one keyword (one per line).'); return }
    setBulkLoading(true); setBulkData(null)
    try {
      const r = await fetch(`${API}/bulk`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keywords: kws, country }) })
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Bulk analysis failed')
      setBulkData(d)
    } catch (err) { setError(errText(err, 'Bulk analysis failed')) }
    setBulkLoading(false)
  }

  const bulkRows = useMemo(() => {
    if (!bulkData) return []
    return [...bulkData.keywords].sort((a, b) => {
      const av = a[bulkSortKey], bv = b[bulkSortKey]
      return (typeof av === 'string' ? av.localeCompare(bv) : av - bv) * bulkSortDir
    })
  }, [bulkData, bulkSortKey, bulkSortDir])

  function toggleBulkSort(k) { if (bulkSortKey === k) setBulkSortDir(d => -d); else { setBulkSortKey(k); setBulkSortDir(k === 'keyword' ? 1 : -1) } }

  function exportBulkCsv() {
    const head = 'keyword,variant_count,question_count,type,intent,word_count,difficulty,opportunity_score,relevance_score,cluster,covered_by_url\n'
    const body = bulkRows.map(r => [r.keyword, r.variant_count, r.question_count, r.type, r.intent, r.word_count, r.difficulty, r.opportunity_score, r.relevance_score, r.cluster, r.covered_by ? r.covered_by.url : ''].map(esc).join(',')).join('\n')
    downloadCsv(head, body, 'bulk-keywords.csv')
  }

  const grouped = useMemo(() => {
    const m = {}
    rows.forEach(r => { (m[r.cluster] = m[r.cluster] || []).push(r) })
    return Object.entries(m).sort((a, b) => a[0].localeCompare(b[0]))
  }, [rows])

  const table = (list) => (
    <div className="tableWrap kwTableWrap"><table>
      <thead><tr>
        <th className="selCol" title="Select up to 5 keywords to compare Google Trends interest">✓</th>
        <th onClick={() => toggleSort('keyword')}>Keyword ↕</th><th>Source</th><th>Type</th><th>Intent</th>
        <th className="num" onClick={() => toggleSort('difficulty')}>Difficulty (est.) ↕</th>
        <th className="num" onClick={() => toggleSort('opportunity_score')}>Opportunity ↕</th>
        <th className="num" onClick={() => toggleSort('relevance_score')}>Relevance ↕</th><th>Cluster</th><th></th>
      </tr></thead>
      <tbody>{list.map(r => (
        <tr key={r.keyword}>
          <td className="selCol"><input type="checkbox" checked={selected.includes(r.keyword)} onChange={() => toggleSelect(r.keyword)} aria-label={`Select ${r.keyword} for interest comparison`} /></td>
          <td><button className="kw" onClick={() => makeBrief(r.keyword)}>{r.keyword}</button>
            {r.covered_by && <a className="coveredLink" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}><span className="covered">Covered</span><span className="coveredTitle">{r.covered_by.title}</span></a>}</td>
          <td className="srcCell">{r.sources.join(', ')}</td>
          <td><span className="pill pillType">{r.type}</span></td>
          <td><span className={`pill pill-${r.intent.toLowerCase()}`}>{r.intent}</span></td>
          <td className="num"><Bar value={r.difficulty} tone="barDiff" /></td>
          <td className="num"><Bar value={r.opportunity_score} tone="barOpp" /></td>
          <td className="num">{r.relevance_score}</td><td>{r.cluster}</td>
          <td className="actions">
            <button className="miniBtn" onClick={() => openSerp(r.keyword)} title="Live top-10 SERP analysis">SERP</button>
            <button className="saveBtn" onClick={() => toggleSave(r.keyword)}>{saved.includes(r.keyword) ? '★ Saved' : '☆ Save'}</button>
          </td>
        </tr>))}
      </tbody></table></div>
  )

  // Mobile (<=640px) card rendering of the same rows — same data, same handlers;
  // CSS hides the wide table and shows these cards instead (and vice versa on desktop).
  const cards = (list) => (
    <div className="kwCards">{list.map(r => (
      <article key={r.keyword} className="kwCard">
        <div className="kwCardHead">
          <span className="pill pillType">{r.type}</span>
          <span className={`pill pill-${r.intent.toLowerCase()}`}>{r.intent}</span>
          <span className="kwCardCluster">{r.cluster}</span>
        </div>
        <div className="kwCardKwRow">
          <button className="kw kwCardKw" onClick={() => makeBrief(r.keyword)}>{r.keyword}</button>
          {r.covered_by && <a className="coveredLink" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}><span className="covered">Covered</span><span className="coveredTitle">{r.covered_by.title}</span></a>}
        </div>
        <div className="kwMetrics">
          <div className="kwMetric"><span>Opportunity</span><Bar value={r.opportunity_score} tone="barOpp" /></div>
          <div className="kwMetric"><span>Difficulty (est.)</span><Bar value={r.difficulty} tone="barDiff" /></div>
          <div className="kwMetric"><span>Relevance</span><strong className="kwMetricVal">{r.relevance_score}</strong></div>
          <div className="kwMetric"><span>Words</span><strong className="kwMetricVal">{r.word_count}</strong></div>
        </div>
        <p className="kwSources">Sources: {r.sources.join(', ')}</p>
        <div className="kwCardFoot">
          <label className="kwSel"><input type="checkbox" checked={selected.includes(r.keyword)} onChange={() => toggleSelect(r.keyword)} aria-label={`Select ${r.keyword} for interest comparison`} /> Compare</label>
          <div className="kwActions">
            <button className="miniBtn" onClick={() => openSerp(r.keyword)} title="Live top-10 SERP analysis">SERP</button>
            <button className="saveBtn" onClick={() => toggleSave(r.keyword)}>{saved.includes(r.keyword) ? '★ Saved' : '☆ Save'}</button>
          </div>
        </div>
      </article>))}
    </div>
  )

  const liveCount = sources.filter(s => s.live).length
  const VIEW_TITLES = { research: 'Keyword Research', bulk: 'Bulk Analysis', rank: 'Rank Checker', gap: 'Content Gap', trending: 'Trending Now' }
  const viewTitle = mode === 'research' && showSaved ? 'Saved Keywords' : (VIEW_TITLES[mode] || 'Keyword Research')

  return (
    <div className="shell">
      <div className="mobileBar">
        <button type="button" className="burger" ref={burgerRef} aria-label="Open menu" aria-expanded={navOpen} aria-controls="sidenav" onClick={() => setNavOpen(true)}>
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><line x1="4" y1="7" x2="20" y2="7" /><line x1="4" y1="12" x2="20" y2="12" /><line x1="4" y1="17" x2="20" y2="17" /></svg>
        </button>
        <div className="mobileBrand">
          <img className="brandMark" src="/logo.svg" alt="Keyword Research" />
          <span className="mobileBrandName">Keyword Research</span>
        </div>
        <span className={sources.length && liveCount < sources.length ? 'liveDot partial' : 'liveDot'} role="img" aria-label={sources.length ? `${liveCount} of ${sources.length} sources live` : 'Sources status loading'} title={sources.length ? `${liveCount}/${sources.length} sources live` : 'Sources status loading'}><i aria-hidden="true" /><span>{sources.length ? `${liveCount}/${sources.length}` : '…'}</span></span>
      </div>
      <aside className={navOpen ? 'sidenav open' : 'sidenav'} id="sidenav" ref={sidenavRef} aria-hidden={isPhone && !navOpen ? true : undefined}>
        <button type="button" className="drawerClose" ref={closeNavRef} aria-label="Close menu" onClick={closeNav}>
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></svg>
        </button>
        <div className="brand">
          <img className="brandMark" src="/logo.svg" alt="Keyword Research" />
          <div className="brandText">
            <p className="brandName">Keyword Research</p>
            <p className="brandSub">SoloBiz AI Tools</p>
          </div>
        </div>
        <p className="brandTag">Free keyword ideas for blogging — built for SoloBiz AI Tools.</p>
        <p className="brandNote">No fake volume — scores are estimates from free signals.</p>
        <nav className="sideNav" aria-label="Primary">
          <p className="navLabel">Tools</p>
          <button type="button" className={mode === 'research' && !showSaved ? 'navItem active' : 'navItem'} aria-current={mode === 'research' && !showSaved ? 'page' : undefined} onClick={() => { setMode('research'); setShowSaved(false); closeNav() }}><span className="navItemMain"><NavGlyph name="research" />Research</span></button>
          <button type="button" className={mode === 'bulk' ? 'navItem active' : 'navItem'} aria-current={mode === 'bulk' ? 'page' : undefined} onClick={() => { setMode('bulk'); closeNav() }}><span className="navItemMain"><NavGlyph name="bulk" />Bulk Analysis</span></button>
          <button type="button" className={mode === 'rank' ? 'navItem active' : 'navItem'} aria-current={mode === 'rank' ? 'page' : undefined} onClick={() => { setMode('rank'); closeNav() }}><span className="navItemMain"><NavGlyph name="rank" />Rank Checker</span></button>
          <button type="button" className={mode === 'gap' ? 'navItem active' : 'navItem'} aria-current={mode === 'gap' ? 'page' : undefined} onClick={() => { setMode('gap'); closeNav() }}><span className="navItemMain"><NavGlyph name="gap" />Content Gap</span></button>
          <button type="button" className={mode === 'research' && showSaved ? 'navItem active' : 'navItem'} aria-current={mode === 'research' && showSaved ? 'page' : undefined} onClick={() => { setMode('research'); setShowSaved(true); closeNav() }}><span className="navItemMain"><NavGlyph name="saved" />Saved Keywords</span> <span className="navCount">{saved.length}</span></button>
          <p className="navLabel">Discover</p>
          <button type="button" className={mode === 'trending' ? 'navItem active' : 'navItem'} aria-current={mode === 'trending' ? 'page' : undefined} onClick={() => { setMode('trending'); closeNav() }}><span className="navItemMain"><NavGlyph name="trending" />Trending Now</span></button>
        </nav>
        <div className="sideFoot">
          <p className="sideFootCount"><strong>{sources.length ? `${liveCount}/${sources.length}` : '…'}</strong><span>Sources live</span></p>
          {sources.length > 0 && <p className="sideSources">Sources: {sources.map(s => `${s.name}: ${s.live ? 'live ✓' : 'down ✗'}`).join(' · ')}</p>}
        </div>
      </aside>
      <div className={navOpen ? 'navOverlay open' : 'navOverlay'} onClick={closeNav} aria-hidden="true" />
      <div className="main">
        <div className="topbar">
          <div className="topTitle">
            <p className="crumb">Tools / Keyword Research</p>
            <h2 className="viewTitle">{viewTitle}</h2>
          </div>
        {mode === 'research' && (
          <form onSubmit={research} className="searchBar">
            <input value={seed} onChange={e => setSeed(e.target.value)} placeholder="Seed keyword, e.g. ai tools for freelancers" aria-label="Seed keyword" />
            <select value={country} onChange={e => setCountry(e.target.value)} aria-label="Country" className="countrySel">
              {COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
            <label className="deepToggle"><input type="checkbox" checked={deep} onChange={e => setDeep(e.target.checked)} /> Deep expansion (A–Z, slower)</label>
            <button type="submit" disabled={loading}>{loading ? 'Researching…' : 'Research'}</button>
          </form>
        )}
        {mode === 'rank' && (
          <form onSubmit={doRank} className="searchBar">
            <input value={rankKw} onChange={e => setRankKw(e.target.value)} placeholder="Keyword, e.g. best free ai tools" aria-label="Rank keyword" />
            <input value={rankDomain} onChange={e => setRankDomain(e.target.value)} placeholder="Your domain, e.g. solobizaitools.blogspot.com" aria-label="Your domain" />
            <select value={country} onChange={e => setCountry(e.target.value)} aria-label="Country" className="countrySel">
              {COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
            <button type="submit" disabled={rankLoading}>{rankLoading ? 'Checking…' : 'Check rank'}</button>
          </form>
        )}
        {mode === 'gap' && (
          <form onSubmit={doGap} className="searchBar">
            <input value={gapUrl} onChange={e => setGapUrl(e.target.value)} placeholder="Competitor website, e.g. https://example-blog.com" aria-label="Competitor website URL" />
            <button type="submit" disabled={gapLoading}>{gapLoading ? 'Comparing…' : 'Find gaps'}</button>
          </form>
        )}
        </div>
        <main className="content">
        {mode === 'bulk' && (
          <div className="bulkBox">
            <textarea value={bulkText} onChange={e => setBulkText(e.target.value)} rows={7}
              placeholder={'One keyword per line (max 50), e.g.\nai tools for freelancers\nbest free crm software\nchatgpt vs claude'} aria-label="Bulk keywords" />
            <div className="bulkControls">
              <select value={country} onChange={e => setCountry(e.target.value)} aria-label="Country" className="countrySel">
                {COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
              </select>
              <span className="bulkHint">Light analysis: autocomplete variant counts + the usual estimate scores, per keyword.</span>
              <button type="button" onClick={doBulk} disabled={bulkLoading}>{bulkLoading ? 'Analysing…' : 'Analyse keywords'}</button>
            </div>
          </div>
        )}

      {mode === 'trending' && <section className="topicNews">
        <h2>Topic News</h2>
        <form onSubmit={doNews} className="newsForm">
          <input value={newsTopic} onChange={e => setNewsTopic(e.target.value)} placeholder="Topic, e.g. ai tools" aria-label="News topic" />
          <select value={country} onChange={e => setCountry(e.target.value)} aria-label="Country" className="countrySel">
            {COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
          <button type="submit" disabled={newsLoading}>{newsLoading ? 'Fetching…' : 'Get news'}</button>
        </form>
        {newsLoading && <p className="loading">Fetching the latest headlines…</p>}
        {newsData && !newsData.available && <p className="quietNote">Topic news is unavailable right now — try again shortly.</p>}
        {newsData && newsData.available && <>
          {newsData.items.length > 0 ? <ul className="newsList">{newsData.items.map(n => (
            <li key={n.link}>
              <a href={n.link} target="_blank" rel="noreferrer">{n.title}</a>
              <span className="newsMeta">{[n.source, relTime(n.published)].filter(Boolean).join(' • ')}</span>
            </li>))}
          </ul> : <p className="emptyNote">No news found for this topic.</p>}
          <p className="quietNote">{newsData.note}</p>
        </>}
        {topicTrendLoading && <p className="loading">Checking the topic trend…</p>}
        {topicTrend && topicTrend.available && <div className="topicTrend">
          <h3>Wikipedia demand — last 12 months</h3>
          <p className="quietNote">Article: <a href={topicTrend.article_url} target="_blank" rel="noreferrer">{topicTrend.title}</a> · <strong>{topicTrend.total_12mo.toLocaleString()}</strong> views over the last 12 complete months · {topicTrend.label}.</p>
          <WikiBars monthly={topicTrend.monthly} />
        </div>}
        {topicTrend && topicTrend.related_searches && topicTrend.related_searches.length > 0 && <div className="topicRelated">
          <h3>Related searches</h3>
          <div className="trendList">{topicTrend.related_searches.map(q => (
            <button key={q} type="button" className="trend" onClick={() => researchQuery(q)}>{q}</button>
          ))}</div>
          <p className="quietNote">Related searches for this topic, from free autocomplete signals (Google Suggest).</p>
        </div>}
      </section>}

      {(mode === 'research' || mode === 'trending') && (trends.length > 0 || mode === 'trending') && <section className="trends">
        <div className="trendsHead">
          <h2>Trending in {TREND_PLACES[trendsGeo]} today</h2>
          <select value={trendsGeo} onChange={e => setTrendsGeo(e.target.value)} aria-label="Trending country" className="countrySel trendsSel">
            {COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </div>
        {trends.length > 0 ? <div className="trendList">{trends.map(t => (
          <button key={t.title} type="button" className="trend" onClick={() => trendClick(t)}>{t.title}{t.approx_traffic && <span> · {t.approx_traffic} searches</span>}</button>
        ))}</div>
        : trendsLoading ? <p className="quietNote">Loading today's trends…</p>
        : <p className="quietNote">No daily trends available for {TREND_PLACES[trendsGeo]} right now.</p>}
      </section>}

      {error && <div className="error" role="alert">{error}</div>}

      {mode === 'research' && loading && <div className="skeleton" aria-live="polite">
        <p className="loading">Fetching suggestions from free sources — this takes a few seconds…</p>
        <div className="skelRow" /><div className="skelRow" /><div className="skelRow short" />
      </div>}

      {mode === 'research' && !loading && !data && <section className="emptyState">
        <h2>Start with a seed keyword</h2>
        <p>Type a topic like <em>ai tools for freelancers</em>, pick a country, and hit Research. You get hundreds of keyword ideas from seven free sources, with estimate scores, clusters, a live SERP check per keyword, and a blog brief for any row you click.</p>
      </section>}

      {mode === 'research' && data && <>
        <section className="metricGrid" aria-label="Run summary">
          <div className="metricCard"><span>Total keywords</span><strong>{data.stats.total}</strong></div>
          <div className="metricCard"><span>Questions</span><strong>{data.stats.questions}</strong></div>
          <div className="metricCard"><span>Avg opportunity</span><strong>{data.stats.avg_opportunity}</strong></div>
          <div className="metricCard"><span>Covered by blog</span><strong>{data.stats.covered ?? '—'}</strong></div>
          <div className="metricCard"><span>Sources used</span><strong>{data.stats.sources_used ? data.stats.sources_used.length : '—'}</strong></div>
          <div className="metricCard"><span>Clusters</span><strong>{data.stats.clusters}</strong></div>
          <div className="metricCard"><span>Blog posts tracked</span><strong>{data.stats.own_posts_count ?? '—'}</strong></div>
          <div className="metricCard"><span>Saved</span><strong>{saved.length}</strong></div>
        </section>
        {topOpps.length > 0 && <section className="topOpps">
          <h2>Top opportunities</h2>
          <div className="oppCards">{topOpps.map(r => (
            <article key={r.keyword} className="oppCard">
              <button className="kw oppKw" onClick={() => makeBrief(r.keyword)}>{r.keyword}</button>
              {r.covered_by && <a className="coveredLink" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}><span className="covered">Covered</span><span className="coveredTitle">{r.covered_by.title}</span></a>}
              <div className="oppMeta"><span className="badge">{r.opportunity_score}</span><span className="oppCluster">{r.cluster}</span></div>
              <label className="barLabel">Difficulty (est.)</label><Bar value={r.difficulty} tone="barDiff" />
              <label className="barLabel">Opportunity</label><Bar value={r.opportunity_score} tone="barOpp" />
              <div className="oppActions">
                <button className="miniBtn" onClick={() => openSerp(r.keyword)}>SERP</button>
                <button className="saveBtn" onClick={() => toggleSave(r.keyword)}>{saved.includes(r.keyword) ? '★ Saved' : '☆ Save'}</button>
              </div>
            </article>
          ))}</div>
        </section>}
        <section className="filters">
          <input value={text} onChange={e => setText(e.target.value)} placeholder="Filter keywords…" aria-label="Filter keywords" />
          <select value={intent} onChange={e => setIntent(e.target.value)} aria-label="Intent filter">
            <option>All</option><option>Informational</option><option>Commercial</option><option>Transactional</option><option>Navigational</option>
          </select>
          <select value={type} onChange={e => setType(e.target.value)} aria-label="Type filter">
            <option>All</option><option>seed</option><option>question</option><option>long-tail</option><option>commercial</option><option>comparison</option><option>core</option>
          </select>
          <select value={sourceFilter} onChange={e => setSourceFilter(e.target.value)} aria-label="Source filter">
            <option>All</option><option>google</option><option>youtube</option><option>bing</option><option>duckduckgo</option><option>amazon</option><option>wikipedia</option><option>reddit</option>
          </select>
          <label>Min opportunity <input type="number" min="0" max="100" value={minOpp} onChange={e => setMinOpp(e.target.value)} /></label>
          <label><input type="checkbox" checked={groupByCluster} onChange={e => setGroupByCluster(e.target.checked)} /> Group by cluster</label>
          <label><input type="checkbox" checked={showSaved} onChange={e => setShowSaved(e.target.checked)} /> Saved only</label>
          <button onClick={exportCsv} type="button">Export CSV ({rows.length})</button>
          <button onClick={compareInterest} type="button" disabled={!selected.length || interestLoading} title="Compare Google Trends relative interest for the ticked keywords (max 5)">
            {interestLoading ? 'Loading interest…' : `Compare interest (${selected.length}/5)`}
          </button>
        </section>
        <p className="count">Showing {rows.length} of {data.stats.total} keywords. Click a keyword for a blog brief · tick up to 5 to compare Trends interest · SERP = live top-10 check.</p>
        {groupByCluster ? grouped.map(([c, list]) => <div key={c}><h2 className="clusterTitle">{c} ({list.length})</h2>{table(list)}{cards(list)}</div>) : <>{table(rows)}{cards(rows)}</>}
        {rows.length === 0 && <p className="emptyNote">No keywords match these filters — loosen the filters or lower the minimum opportunity.</p>}
      </>}

      {serp && <section className="drawer" aria-live="polite">
        <div className="drawerHead">
          <h2>Live SERP: {serp.keyword}</h2>
          <button className="miniBtn" onClick={() => setSerp(null)}>Close ✕</button>
        </div>
        {serp.loading && <p className="loading">Fetching the live top 10…</p>}
        {!serp.loading && serp.data && !serp.data.available && <p className="quietNote">{serp.data.reason || 'Live search results are unavailable right now.'}</p>}
        {!serp.loading && serp.data && serp.data.available && <>
          <div className="serpStats">
            <div><strong>{serp.data.serp_difficulty}</strong><span>SERP difficulty (live top-10)</span></div>
            <div><strong>{serp.data.big_domain_count}/10</strong><span>Big-authority domains</span></div>
            <div><strong>{serp.data.title_match_count}/10</strong><span>Titles matching keyword</span></div>
            <div><strong>{serp.data.result_count ? serp.data.result_count.toLocaleString() : '—'}</strong><span>Results reported by {serp.data.engine}</span></div>
          </div>
          <p className="quietNote">Based on live top-10 results from {serp.data.engine} — not the estimate column in the table.</p>
          <ol className="serpList">{serp.data.results.map(r => (
            <li key={r.position}><span className="serpPos">{r.position}</span>
              <span className="serpMain"><a href={r.url} target="_blank" rel="noreferrer">{r.title}</a><span className="serpDomain">{r.domain}</span></span>
            </li>))}
          </ol>
          <p className="quietNote">{serp.data.note}</p>
          {serp.data.people_also_ask && serp.data.people_also_ask.length > 0 && <>
            <h3 className="subHead">People also ask</h3>
            <ul className="paaList">{serp.data.people_also_ask.map(q => (
              <li key={q}><button type="button" className="paaBtn" onClick={() => researchQuery(q)}>{q}</button></li>
            ))}</ul>
          </>}
          {serp.data.related_searches && serp.data.related_searches.length > 0 && <>
            <h3 className="subHead">Related searches</h3>
            <div className="trendList">{serp.data.related_searches.map(q => (
              <button key={q} type="button" className="trend" onClick={() => researchQuery(q)}>{q}</button>
            ))}</div>
          </>}
          <div className="wikiBox">
            <button className="miniBtn" onClick={() => loadWiki(serp.keyword)} disabled={wikiLoading}>
              {wikiLoading ? 'Loading Wikipedia views…' : 'Wiki views — real demand signal'}
            </button>
            {wiki && !wiki.available && <p className="quietNote">{wiki.reason === 'no matching article' ? 'No matching Wikipedia article for this keyword.' : 'Wikipedia pageview data is unavailable right now.'}</p>}
            {wiki && wiki.available && <>
              <div className="serpStats">
                <div><strong>{Math.round(wiki.avg_monthly).toLocaleString()}</strong><span>Avg views / month</span></div>
                <div><strong>{wiki.total_12mo.toLocaleString()}</strong><span>Total, last 12 months</span></div>
                <div><strong>{wiki.latest_month.views.toLocaleString()}</strong><span>Latest month ({wiki.latest_month.month})</span></div>
                <div><strong className={`dir-${wiki.direction}`}>{wiki.direction}</strong><span>Trend</span></div>
              </div>
              <p className="quietNote">Article: <a href={wiki.article_url} target="_blank" rel="noreferrer">{wiki.article}</a> · {wiki.label}.</p>
            </>}
          </div>
        </>}
      </section>}

      {interest && <section className="drawer" aria-live="polite">
        <div className="drawerHead">
          <h2>Trends interest comparison</h2>
          <button className="miniBtn" onClick={() => setInterest(null)}>Close ✕</button>
        </div>
        <p className="quietNote">Relative interest 0–100 — Google Trends (not search volume) · last 12 months · {interest.geo || country}</p>
        {!interest.available && <p className="quietNote">Trends unavailable right now — Google Trends often rate-limits this server. Try again later; nothing else is affected.</p>}
        {interest.available && <div className="interestGrid">{interest.keywords.map(kw => {
          const s = interest.results[kw]
          if (!s || !s.available) return <div key={kw} className="interestCard"><h3>{kw}</h3><p className="quietNote">Trends unavailable right now for this keyword.</p></div>
          return <div key={kw} className="interestCard">
            <h3>{kw}</h3>
            <Sparkline values={s.series} />
            <p className="interestNums">Latest <strong>{s.latest}</strong> · Average <strong>{s.average}</strong> · Trend <strong className={`dir-${s.direction}`}>{s.direction}</strong></p>
          </div>
        })}</div>}
      </section>}

      {mode === 'bulk' && bulkLoading && <div className="skeleton" aria-live="polite">
        <p className="loading">Running light analysis — a few seconds for a full list…</p>
        <div className="skelRow" /><div className="skelRow" /><div className="skelRow short" />
      </div>}
      {mode === 'bulk' && !bulkLoading && !bulkData && <section className="emptyState">
        <h2>Analyse a list you already have</h2>
        <p>Paste up to 50 keywords, one per line. Each gets autocomplete variant counts plus the same documented estimate scores as Research — handy for checking a list from a spreadsheet or a client brief.</p>
      </section>}
      {mode === 'bulk' && bulkData && <>
        <p className="count">Analysed {bulkData.stats.total} keywords ({bulkData.country}). Scores are estimates computed against each keyword itself — no volume/CPC.</p>
        <section className="filters"><button onClick={exportBulkCsv} type="button">Export bulk CSV ({bulkRows.length})</button></section>
        <div className="tableWrap bulkTableWrap"><table>
          <thead><tr>
            <th onClick={() => toggleBulkSort('keyword')}>Keyword ↕</th>
            <th className="num" onClick={() => toggleBulkSort('variant_count')}>Variants ↕</th>
            <th className="num" onClick={() => toggleBulkSort('question_count')}>Questions ↕</th>
            <th>Type</th><th>Intent</th>
            <th className="num" onClick={() => toggleBulkSort('difficulty')}>Difficulty (est.) ↕</th>
            <th className="num" onClick={() => toggleBulkSort('opportunity_score')}>Opportunity ↕</th>
            <th className="num" onClick={() => toggleBulkSort('relevance_score')}>Relevance ↕</th><th>Cluster</th><th>Actions</th>
          </tr></thead>
          <tbody>{bulkRows.map(r => (
            <tr key={r.keyword}>
              <td><button className="kw" onClick={() => makeBrief(r.keyword)}>{r.keyword}</button>
                {r.covered_by && <a className="coveredLink" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}><span className="covered">Covered</span><span className="coveredTitle">{r.covered_by.title}</span></a>}</td>
              <td className="num">{r.variant_count}</td><td className="num">{r.question_count}</td>
              <td><span className="pill pillType">{r.type}</span></td>
              <td><span className={`pill pill-${r.intent.toLowerCase()}`}>{r.intent}</span></td>
              <td className="num"><Bar value={r.difficulty} tone="barDiff" /></td>
              <td className="num"><Bar value={r.opportunity_score} tone="barOpp" /></td>
              <td className="num">{r.relevance_score}</td><td>{r.cluster}</td>
              <td className="actions"><button className="miniBtn" onClick={() => makeBrief(r.keyword)} title="Blog brief — title options, outline and FAQs">Brief</button></td>
            </tr>))}
          </tbody></table></div>
        <div className="kwCards bulkCards">{bulkRows.map(r => (
          <article key={r.keyword} className="kwCard">
            <div className="kwCardHead">
              <span className="pill pillType">{r.type}</span>
              <span className={`pill pill-${r.intent.toLowerCase()}`}>{r.intent}</span>
              <span className="kwCardCluster">{r.cluster}</span>
            </div>
            <div className="kwCardKwRow">
              <span className="kwText kwCardKwText">{r.keyword}</span>
              {r.covered_by && <a className="coveredLink" href={r.covered_by.url} target="_blank" rel="noreferrer" title={r.covered_by.title}><span className="covered">Covered</span><span className="coveredTitle">{r.covered_by.title}</span></a>}
            </div>
            <div className="kwMetrics">
              <div className="kwMetric"><span>Opportunity</span><Bar value={r.opportunity_score} tone="barOpp" /></div>
              <div className="kwMetric"><span>Difficulty (est.)</span><Bar value={r.difficulty} tone="barDiff" /></div>
              <div className="kwMetric"><span>Variants</span><strong className="kwMetricVal">{r.variant_count}</strong></div>
              <div className="kwMetric"><span>Questions</span><strong className="kwMetricVal">{r.question_count}</strong></div>
              <div className="kwMetric"><span>Relevance</span><strong className="kwMetricVal">{r.relevance_score}</strong></div>
              <div className="kwMetric"><span>Words</span><strong className="kwMetricVal">{r.word_count}</strong></div>
            </div>
            <div className="kwCardFoot">
              <button className="miniBtn bulkBriefBtn" onClick={() => makeBrief(r.keyword)}>Brief — titles & outline</button>
            </div>
          </article>))}
        </div>
      </>}

      {mode === 'rank' && rankLoading && <div className="skeleton" aria-live="polite">
        <p className="loading">Scanning up to 5 result pages for your domain…</p>
        <div className="skelRow" /><div className="skelRow" /><div className="skelRow short" />
      </div>}
      {mode === 'rank' && !rankLoading && !rankData && <section className="emptyState">
        <h2>Where do you rank?</h2>
        <p>Enter a keyword and your domain. The tool scans the live top 50 Bing results and tells you your position — a point-in-time public signal, not a tracked ranking history.</p>
      </section>}
      {mode === 'rank' && rankData && <section className="drawer" aria-live="polite">
        <div className="drawerHead"><h2>Rank: “{rankData.keyword}” — {rankData.domain}</h2><button className="miniBtn sheetClose" onClick={() => setRankData(null)}>Close ✕</button></div>
        {!rankData.available && <p className="quietNote">{rankData.reason || 'Live search results are unavailable right now.'}</p>}
        {rankData.available && <>
          {rankData.found ? <>
            <p className="rankBig">#{rankData.position}</p>
            <p className="quietNote">Page {rankData.page} · <a href={rankData.url} target="_blank" rel="noreferrer">{rankData.title}</a></p>
          </> : <>
            <p className="rankBig">Not in top {rankData.checked}</p>
            <p className="quietNote">{rankData.domain} does not appear in the first {rankData.checked} results for this keyword right now (up to 50 are scanned when the search engine honours pagination).</p>
          </>}
          <h3 className="subHead">Page 1 right now</h3>
          <ol className="serpList">{rankData.top10.map(r => (
            <li key={r.position}><span className="serpPos">{r.position}</span>
              <span className="serpMain"><a href={r.url} target="_blank" rel="noreferrer">{r.title}</a><span className="serpDomain">{r.domain}</span></span>
            </li>))}
          </ol>
          <p className="quietNote">{rankData.note}</p>
        </>}
      </section>}

      {mode === 'gap' && gapLoading && <div className="skeleton" aria-live="polite">
        <p className="loading">Reading the competitor sitemap and comparing it with your blog — a few seconds…</p>
        <div className="skelRow" /><div className="skelRow" /><div className="skelRow short" />
      </div>}
      {mode === 'gap' && !gapLoading && !gapData && <section className="emptyState">
        <h2>What has a competitor covered that you haven't?</h2>
        <p>Paste a competitor blog's URL. The tool reads its sitemap, derives the topic of every post, and lists the topics your own blog (SoloBiz AI Tools) has not covered yet.</p>
      </section>}
      {mode === 'gap' && gapData && <section aria-live="polite">
        <div className="serpStats">
          <div><strong>{gapData.competitor.posts_found}</strong><span>Competitor posts found</span></div>
          <div><strong>{gapData.own_posts_count}</strong><span>Your published posts</span></div>
          <div><strong>{gapData.gaps_total}</strong><span>Topics you haven't covered</span></div>
        </div>
        {gapData.competitor.sample.length > 0 && <p className="count">Competitor topics include: {gapData.competitor.sample.join(' · ')}</p>}
        {gapData.gaps.length > 0 ? <div className="tableWrap gapTableWrap"><table>
          <thead><tr><th>Gap topic — covered by them, not by you</th><th>Competitor post</th></tr></thead>
          <tbody>{gapData.gaps.map(g => (
            <tr key={g.url}><td><span className="kwText">{g.topic}</span></td>
              <td><a href={g.url} target="_blank" rel="noreferrer">View post ↗</a></td></tr>))}
          </tbody></table></div>
        : <p className="emptyNote">No gaps found — every competitor topic matches one of your posts.</p>}
        <p className="quietNote">{gapData.note}</p>
      </section>}

      {briefLoading && <p className="loading">Building brief…</p>}
      {brief && <section className="brief">
        <div className="drawerHead"><h2>Blog Brief: {brief.keyword}</h2><button className="miniBtn briefClose" onClick={() => setBrief(null)}>Close ✕</button></div>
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
      <footer>
        <p>Data: Google / YouTube / Bing / DuckDuckGo / Amazon / Wikipedia autocomplete (free) · Reddit post titles · daily trends by country via Google Trends RSS · topic news via Google News RSS (Bing News fallback) · topic trend (Wikipedia monthly views + Google Suggest related searches) · live SERP &amp; rank checks via Bing/DuckDuckGo result pages · Trends interest via Google Trends · coverage &amp; internal links from the full SoloBiz sitemap + RSS feed · content gaps from competitor sitemaps · Wikipedia article views from the Wikimedia REST API.</p>
        <p className="disclaimer">Estimates from free public signals — not measured volume/CPC. Difficulty &amp; opportunity are heuristic estimates for prioritising topics; SERP difficulty is computed from the live top 10 at click time.</p>
        <p className="disclaimer">Rank positions, content gaps and Wikipedia views are live public signals at check time — still not measured search volume/CPC.</p>
      </footer>
    </main>
    </div>
    </div>
  )
}
