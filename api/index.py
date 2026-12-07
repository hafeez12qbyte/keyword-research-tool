"""Keyword Research Tool — FastAPI backend. $0 data only, NO fake volume.
Sources tested live 2026-12-06 from build VM:
 - Google Suggest (client=firefox): WORKED (200, suggestions)
 - YouTube Suggest (ds=yt): WORKED (200, suggestions, sparse)
 - Bing osjson: MIXED — urllib probe returned 204 empty, but via the app httpx client it returned suggestions in the live smoke test; handled gracefully either way, never crashes search.
 - DuckDuckGo ac (v3): WORKED (200, suggestions) — wired in as the 4th source on a bounded subset of queries, same graceful-failure handling.
v3 additions: optional "deep" research (full A-Z letter expansion, ~103 upstream calls max vs 63 normal); GET /api/trends from the Google Trends daily RSS (US) — a headlines panel only, traffic strings exactly as published, cached 30 min, failure returns an empty list; SoloBiz RSS integration — research rows gain "covered_by" when a published SoloBiz post already covers the keyword, and /api/brief gains "internal_links" with real published post titles/URLs (feed cached 30 min, failure silently disables both).
Security hardening (2026-12-06): NO CORS middleware (same-origin app; local dev via Vite proxy); per-IP in-memory rate limits (research 10/min, brief 20/min, 429) + 16 KB body cap (413) — serverless per-instance best-effort; seed/keyword capped at 100 chars; feed fetches capped at 1 MB / 200 items and parsed with DOCTYPE/ENTITY rejection (XXE / billion-laughs guard); feed post URLs are sanitised in the backend — only https://solobizaitools.blogspot.com links are ever returned in covered_by / internal_links; a global handler returns generic error messages (no exception text). Response security headers (CSP, nosniff, frame denial, etc.) are set at the edge in deploy/vercel.json. In v1-v4 no user-supplied URL was ever fetched (upstreams were fixed hosts only). v5's /api/gap is the single exception, and only through its SSRF guard stack — see the v5 notes below.
Heuristics v2 (documented, estimates only) — fixes v1's flat scores, missing relevance and broken clusters:
 Difficulty 0-100 (varies per keyword, never one value per type): base by word count (1:88,2:74,3:60,4:48,5:38,6:31,7:26,8+:22), minus specificity (each content word beyond 2: -2, cap -6), plus competition signals: +4 per extra source (cap +8), commercial modifier +10/+6/+3 by length, year term +4, transactional +5, navigational +12, question -6, comparison -8, head-term likeness (seed + <=1 extra word +14, +2 words +6), autocomplete rank (best suggestion slot: +4 at rank 0 down to +0 at rank 4+); clamp 5-95.
 Relevance 0-100 (new): start 55; +6 exact seed-phrase containment (+3 all seed words, -8 partial, -18 none); +7 per extra source (cap +14); autocomplete rank (+6 at rank 0 down to +0 at rank 6+); blog-fit words +5 each (cap +20) and phrases ('worth it' +6, 'how to' +4); year +4; 'for <audience>' +8 known audience / +3 other; product vocab +4 each (cap +8); penalties: off-topic category (sports/gaming/entertainment/emergency) -30 per category UNLESS the seed itself is in that category, geo-specific word -34 (unless seed has one), non-English language word -34 (v2.1, unless the seed names that language — the blog is English), digit+time-unit giveaway phrasing -18, navigational intent -12; clamp 0-100.
 Opportunity 0-100: 0.5*(100-difficulty) + intent fit (Informational +10, Commercial +13, Transactional +3, Navigational -12) + (relevance-55)*0.6 + long-tail bonus (wc>=5: +4, wc>=7: +2) + comparison bonus +6; clamp 0-100.
 Clusters: FIXED taxonomy of 12 names only (see CLUSTER_TAXONOMY); every keyword gets exactly one. v2.1 widened the rule coverage (audiences/sectors, brands & platforms, list/directory phrasing, definitional phrases, plurals) after a real 'ai tools' export put 27% in 'Other' — same 12 names, 'Other' now ~2%.
v4 additions (2026-12-06):
 - Two new autocomplete sources on the same bounded expansion subset (first 8 queries): Amazon completion API (modern /api/2017/suggestions shape — verified live 200 from the build VM; per-country marketplace id) and Wikipedia opensearch (verified live 200). Research upstream budget: 79 calls max normal, 119 deep.
 - Country selection on /api/research and /api/bulk: country in {US, GB, PK, IN, AE, CA, AU} (unknown -> US), mapped per source (Google/YouTube hl+gl, Bing mkt, DuckDuckGo kl, Amazon marketplace + locale; Wikipedia stays en).
 - POST /api/serp: live SERP difficulty from the REAL top-10 results (Bing HTML first, DuckDuckGo HTML fallback; 8s timeout, 1MB cap, 15-min cache, 20/min rate limit). serp_difficulty 0-100 = clamp(25 + 5.5*big_domain_count + 3.0*title_match_count + 2.0*distinct_domains - 1.5*duplicate_domains, 5, 95) — big domains are a curated ~60-domain authority set shipped in code (BIG_AUTHORITY_DOMAINS). result_count is returned only when the engine page itself prints it, else null. Fetch failure -> 200 {"available": false} (fail soft).
 - POST /api/interest: Google Trends RELATIVE interest (0-100, explicitly NOT search volume) via the public explore -> widgetdata/multiline flow, geo = selected country, 12-month range, 30-min cache, 20/min rate limit. Google 429s datacenter IPs often — any failure returns per-keyword {"available": false} with HTTP 200 (fail soft). HARD DEADLINE, THREAD-ISOLATED: the whole sync flow runs in a worker thread (asyncio.to_thread) under a 12s budget (INTEREST_DEADLINE; per-call httpx timeouts connect 3s / read 5s inside the thread, no retries). From some IPs (Vercel's included) Trends stalls inside the transport instead of failing, and an in-loop asyncio.wait_for around the async client did NOT return there — the deadline was only ever a cooperative request to the same event loop/transport that was stuck. The endpoint now awaits the thread with wait_for: at the deadline it returns {"available": false} whether or not the thread ever finishes (a stuck thread is abandoned, its result discarded); unavailable results are cached 5 min so repeat clicks don't each burn the full budget. HOSTED SHORT-CIRCUIT (added after conclusive live evidence): on Vercel the endpoint never runs that flow at all — POST /api/interest never responded there (30s/45s/75s probes, even for an invalid body, while GET on the same route answered in 0.5s), under BOTH timeout architectures, so Trends' explore/widgetdata endpoints tarpit Vercel's egress in a phase no in-app timeout survives on that runtime. When _on_vercel() is true the endpoint returns HTTP 200 immediately — every keyword {"available": false} plus note "interest unavailable on hosted deployment" — with NO network call and NO thread; the thread-isolated flow runs only when self-hosted/local, where it works.
 - POST /api/bulk: light analysis of up to 50 user-supplied keywords (6/min rate limit): variant/question counts from <=6 Google Suggest calls per keyword, heuristics computed against each keyword itself, covered_by from the SoloBiz index.
v5 additions (2026-12-07):
 - Reddit as a 7th autocomplete-style source (public search.json post titles, bounded first-8 subset like Amazon/Wikipedia; descriptive User-Agent). Reddit 403/429s datacenter IPs (verified 403 from the build VM) — the source fails soft per-source and reports its real status in /api/sources. Research upstream budget: 87 calls max normal, 127 deep.
 - Full SoloBiz inventory: covered_by / internal links / gap now use get_inventory() — the blog's own sitemap (all post URLs, slug-derived titles) merged with the RSS feed (real titles win for the same URL), cached 30 min, fail-soft to RSS-only when the sitemap cannot be fetched. Research/bulk stats report own_posts_count.
 - POST /api/rank: rank checker. Bing SERP pages 1-5 (first= pagination, ~top 50, stop early when found) scanned for the target domain (exact host or any subdomain). 10/min rate limit, 10-min cache. Fail soft when Bing blocks.
 - POST /api/gap: competitor content-gap (lite). Fetches a competitor's sitemap behind a strict SSRF guard stack (see _assert_public_url: http/https only, no IP-literal hosts, DNS resolution checked — ANY private/loopback/link-local/reserved address rejects the URL, re-validated on every redirect, max 3 redirects, ports 80/443 only, 2 MB per file, XML/text content types only). Topics are derived from URL slugs; a topic is a gap when the existing covered-matcher finds no matching own post. 6/min rate limit. This is the ONLY endpoint that fetches a user-supplied URL, and only through that guard stack (the v3 note "no user-supplied URL is ever fetched" applied to v1-v4; v5 supersedes it for this endpoint only). Known residual: DNS is re-resolved by the HTTP client at connect time, so a hostile DNS could in theory rebind between check and connect (TOCTOU) — accepted and documented in the README; the response is only ever parsed as a sitemap, never rendered.
 - POST /api/wikiviews: REAL Wikipedia demand signal — monthly pageviews of the matching English Wikipedia article from the official Wikimedia REST API, last 12 complete months. Labelled everywhere "Wikipedia article views — a demand signal, not search volume". 20/min rate limit, 6h cache, fail soft.
v5.2 fix (2026-12-07): /api/gap latency — a cold sequential crawl (sitemap index -> children one by one -> own-inventory loads) could cross the hosting function limit on slow WordPress sites, and the browser then showed the raw TypeError "Failed to fetch". _walk_sitemap now fetches each BFS level concurrently via asyncio.gather over the SAME fetch_one (for gap, the guarded _fetch_guarded — every SSRF check, incl. per-hop DNS revalidation, still runs per URL exactly as before; caps unchanged: 10 files / 2000 URLs / 2 MB), the gap endpoint overlaps the competitor crawl with the own-inventory load, and the per-fetch gap timeout dropped 10s -> 6s. Frontend: network-level failures now surface one human message ("The request didn't finish — ...") instead of the raw err.message; server JSON error text still passes through.
v5.1 addition (2026-12-07):
 - POST /api/topicnews: latest headlines for an ARBITRARY topic (the news half of the Topic Trends idea; the Wikipedia-trend and related-searches halves were explicitly left out), shown at the top of the Trending view. Primary source Google News RSS search, fallback Bing News RSS (whose item links are http://www.bing.com/news/apiclick.aspx redirectors — the real publisher URL is unwrapped from the url= parameter before validation, the same treatment as _bing_real_url for SERP redirectors). The topic is ONLY ever a query parameter sent to these two fixed hosts — no user-supplied URL is fetched, so no SSRF guard stack is needed here (that remains unique to /api/gap). Links are validated before anything is returned: Google items must be https on news.google.com exactly; Bing items must be https after unwrapping. Parsed with the same defensive _parse_xml (size cap + DOCTYPE/ENTITY rejection). 20/min rate limit, 15-min cache of successful results, fail soft: both engines failing yields HTTP 200 {"available": false, "engine": null}. Headlines are a freshness signal for the topic — not search volume, not a ranking.
v5.3 addition (2026-12-07):
 - GET /api/trends takes an optional ?geo= in the SAME country set as research (US GB PK IN AE CA AU; default US; unknown -> 400). The 30-min trends cache is now PER GEO. Response keeps {"trends": [...]} and adds "geo" + "available" (the fail-soft style of the other endpoints): upstream failure or an empty feed yields 200 {"trends": [], "available": false} — never a 500. No rate-limit change (the route had none).
v5.4 additions (2026-12-07):
 - POST /api/topictrend: completes the Topic Trends idea whose news half shipped in v5.1. For the SAME topic as Topic News: (a) the Wikipedia demand trend — monthly views of the strongly-matching article (SAME wiki_title_matches rule as /api/wikiviews) over the last 12 COMPLETE months. The Wikimedia window necessarily includes the in-progress month as a partial item (verified live: 2026-12 showed ~30k views on Dec 7), so it is filtered OUT of the series here — unlike /api/wikiviews, which keeps it as its labelled latest month. (b) related_searches: top ~10 ideas from the existing Google Suggest expansion of the topic (bare topic + how/what/best/why prefixes + guide/tips/examples/tutorial suffixes via fetch_google; deduped, topic itself excluded). 20/min rate limit, 1h cache, fail soft: no strong article match -> available:false with the related list still returned.
 - POST /api/serp gains "related_searches" + "people_also_ask", extracted ONLY from blocks the fetched engine page actually rendered (Bing li.b_rs / rqna-b_paa containers; DuckDuckGo .related-searches). LIVE EVIDENCE (2026-12-07, this fetcher): the HTML Bing serves the app contains NEITHER block — across 'ai tools', 'best laptops' and the question query 'how to make coffee' the only <li> classes are b_algo/b_msg/b_pag, #b_context and the Explore-More rail arrive EMPTY, and the "Related searches"/"People also ask" strings exist only in the search box's JS localisation config; html.duckduckgo.com answers 202 with a challenge page (no results at all). So both fields are normally [] from this client and the UI hides empty sections — the extractors exist so genuinely-rendered blocks (other egress regions) are used, and NOTHING is ever synthesised or passed off as PAA that the page did not contain.
Complete security review (2026-12-07, closing pass — full re-audit of headers/CORS/rate limits/validation/SSRF/XSS/secrets/dependencies, live + local probes; see the README security section for the evidence table). Three fixes shipped:
 - The 16 KB body cap was enforced from the Content-Length header alone, so a chunked-transfer body bypassed it (chunked 20 KB -> 200). abuse_guard now measures the actual body whenever no trustworthy Content-Length is present (Starlette replays the cached body to the endpoint; verified chunked-oversize -> 413, chunked-normal -> 200).
 - /api/gap returned competitor sitemap post URLs unvalidated: a hostile sitemap could plant javascript:/data:/vbscript: or protocol-relative "post" URLs that the UI renders as hrefs. get_competitor_posts now returns only http(s) URLs with a host (the _safe_post treatment).
 - Wikipedia article URLs (wikiviews/topictrend article_url, rendered as hrefs) are now validated in fetch_wikipedia_candidates: https on en.wikipedia.org only.
 - /api/sources (7-way live upstream fan-out per call, previously unthrottled) joins RL_LIMITS at 30/min.
Everything else re-verified clean: live headers exact on page + API, no ACAO on the API even for an evil Origin (OPTIONS -> 405), the full SSRF battery (incl. decimal/hex/octal IP forms, caught by the DNS check) rejected pre-fetch, forced-error 500 is the generic shape, pip-audit clean for every application package (12 advisories, all in the local venv's own pip installer — not an app dependency), no secrets in repo or live bundle, no dangerouslySetInnerHTML in the frontend source.
"""
import asyncio, base64, datetime, html as html_lib, ipaddress, json, os, re, socket, ssl, time
import xml.etree.ElementTree as ET
from urllib.parse import quote, unquote, urljoin, urlparse
from email.utils import parsedate_to_datetime
PROXY = os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY') or None
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Keyword Research API", version="5.1.0")
# SECURITY: no CORS middleware at all. The frontend is same-origin in production
# (Vercel serves the SPA and /api from one origin) and local dev goes through the
# Vite proxy, so no cross-origin access is needed — browsers get no
# Access-Control-Allow-Origin back, and cross-origin reads are blocked by default.

# --- Abuse guard: per-IP in-memory rate limits + request-body size cap.
# Serverless caveat: on Vercel each function instance keeps its own counters, so
# this is best-effort throttling per instance, not a global quota (see README).
RL_WINDOW=60.0
RL_LIMITS={"/api/research":10,"/api/brief":20,"/api/serp":20,"/api/interest":20,"/api/bulk":6,"/api/rank":10,"/api/gap":6,"/api/wikiviews":20,"/api/topicnews":20,"/api/topictrend":20,"/api/sources":30}  # requests per window per IP; /api/sources joined in the complete security review (2026-12-07): each call fans out to 7 live upstream checks, so it is throttled like the other fan-out routes
MAX_BODY_BYTES=16384
_rl_hits={}
def _client_ip(request):
    fwd=request.headers.get("x-forwarded-for","")
    if fwd: return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
def _rate_ok(ip, path):
    limit=RL_LIMITS.get(path)
    if not limit: return True
    now=time.time(); key=(ip,path)
    hits=[t for t in _rl_hits.get(key,[]) if now-t<RL_WINDOW]
    if len(hits)>=limit:
        _rl_hits[key]=hits; return False
    hits.append(now); _rl_hits[key]=hits; return True

@app.middleware("http")
async def abuse_guard(request: Request, call_next):
    if request.url.path in RL_LIMITS:
        if request.method in ("POST","PUT","PATCH"):
            clen=request.headers.get("content-length")
            if clen and clen.isdigit() and int(clen)>MAX_BODY_BYTES:
                return JSONResponse(status_code=413, content={"detail":"Request body too large."})
            if not (clen and clen.isdigit()):
                # No trustworthy Content-Length — chunked transfer encoding
                # or a missing/garbled header. The header check alone was
                # bypassable (complete security review, 2026-12-07: a
                # chunked 20 KB body previously passed with a 200), so
                # measure the ACTUAL body. Starlette's middleware wrapper
                # caches a body read via request.body() and replays it to
                # the endpoint, so downstream JSON parsing is unaffected;
                # on the hosted deployment the platform's own request-size
                # ceiling bounds what can arrive here at all.
                try:
                    body=await request.body()
                except Exception:
                    return JSONResponse(status_code=400, content={"detail":"Request body could not be read."})
                if len(body)>MAX_BODY_BYTES:
                    return JSONResponse(status_code=413, content={"detail":"Request body too large."})
        if not _rate_ok(_client_ip(request), request.url.path):
            return JSONResponse(status_code=429, content={"detail":"Too many requests — please wait a minute and try again."})
    return await call_next(request)

@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Generic message only — never leak exception text or tracebacks to clients.
    return JSONResponse(status_code=500, content={"detail":"Something went wrong. Please try again."})
UA={"User-Agent":"Mozilla/5.0 (KeywordResearchTool/1.0)"}
BROWSER_UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36","Accept-Language":"en-US,en;q=0.9"}
TIMEOUT=6.0

# --- v4: country selection. One allowed set; per-source parameter mapping.
# Google/YouTube suggest take hl+gl, Bing osjson takes mkt, DuckDuckGo ac takes
# kl, Amazon takes a marketplace id (mid) + locale (lop). Wikipedia stays en.
# PK has no Amazon marketplace of its own -> falls back to .com (US mid).
COUNTRIES={
    "US":{"hl":"en","gl":"us","bing_mkt":"en-US","ddg_kl":"us-en","amazon_mid":"ATVPDKIKX0DER","amazon_lop":"en_US","trends_geo":"US"},
    "GB":{"hl":"en","gl":"uk","bing_mkt":"en-GB","ddg_kl":"uk-en","amazon_mid":"A1F83G8C2ARO7P","amazon_lop":"en_GB","trends_geo":"GB"},
    "PK":{"hl":"en","gl":"pk","bing_mkt":"en-PK","ddg_kl":"pk-en","amazon_mid":"ATVPDKIKX0DER","amazon_lop":"en_US","trends_geo":"PK"},
    "IN":{"hl":"en","gl":"in","bing_mkt":"en-IN","ddg_kl":"in-en","amazon_mid":"A21TJRUUN4KGV","amazon_lop":"en_IN","trends_geo":"IN"},
    "AE":{"hl":"en","gl":"ae","bing_mkt":"en-AE","ddg_kl":"ae-en","amazon_mid":"A2VIGQ35RCS4UG","amazon_lop":"en_AE","trends_geo":"AE"},
    "CA":{"hl":"en","gl":"ca","bing_mkt":"en-CA","ddg_kl":"ca-en","amazon_mid":"A2EUQ1WTGCTBG2","amazon_lop":"en_CA","trends_geo":"CA"},
    "AU":{"hl":"en","gl":"au","bing_mkt":"en-AU","ddg_kl":"au-en","amazon_mid":"A39IBJ37TRP1C6","amazon_lop":"en_AU","trends_geo":"AU"},
}
def country_cfg(code):
    return COUNTRIES.get(str(code or "US").upper(), COUNTRIES["US"])
def country_code(code):
    code=str(code or "US").upper()
    return code if code in COUNTRIES else "US"
QUESTION_PREFIXES=["how","what","why","when","which","best","can","is"]
MODIFIERS=["best","free","top","tutorial","examples","checklist","guide","tips","vs","alternative","2026","for beginners"]
LETTERS=["a","b","c","e","f","g","h","m","p","s","t","w"]
ALL_LETTERS=[chr(c) for c in range(ord("a"),ord("z")+1)]

def build_queries(seed, deep=False):
    qs=[seed]
    qs += [f"{p} {seed}" for p in QUESTION_PREFIXES]
    qs += [f"{seed} {m}" for m in MODIFIERS]
    if deep:
        # Full A-Z: seed+letter AND letter+seed sampling (73 queries total)
        qs += [f"{seed} {l}" for l in ALL_LETTERS]
        qs += [f"{l} {seed}" for l in ALL_LETTERS]
    else:
        qs += [f"{seed} {l}" for l in LETTERS]
    # dedupe preserve order
    seen=set(); out=[]
    for q in qs:
        if q not in seen: seen.add(q); out.append(q)
    return out  # 33 queries normal, 73 deep

async def fetch_google(client,q,ds=None,cfg=None):
    cfg=cfg or country_cfg("US")
    params={"client":"firefox","q":q,"hl":cfg["hl"],"gl":cfg["gl"]}
    if ds: params["ds"]=ds
    try:
        r=await client.get("https://suggestqueries.google.com/complete/search",params=params,headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
    except Exception:
        return []

async def fetch_bing(client,q,cfg=None):
    cfg=cfg or country_cfg("US")
    try:
        r=await client.get("https://api.bing.com/osjson.aspx",params={"query":q,"mkt":cfg["bing_mkt"]},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200 or not r.content: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
    except Exception:
        return []

async def fetch_ddg(client,q,cfg=None):
    cfg=cfg or country_cfg("US")
    try:
        r=await client.get("https://duckduckgo.com/ac/",params={"q":q,"type":"list","kl":cfg["ddg_kl"]},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
    except Exception:
        return []

def parse_amazon(data):
    # Modern completion API shape: {"suggestions":[{"value": "...", "type": "KEYWORD"}, ...]}
    if not isinstance(data,dict): return []
    out=[]
    for s in data.get("suggestions") or []:
        if isinstance(s,dict) and isinstance(s.get("value"),str) and s["value"].strip():
            out.append(s["value"])
    return out

async def fetch_amazon(client,q,cfg=None):
    cfg=cfg or country_cfg("US")
    params={"session-id":"000-0000000-0000000","customer-id":"","request-id":"KWRESEARCH1","page-type":"Gateway",
            "lop":cfg["amazon_lop"],"site-variant":"desktop","client-info":"amazon-search-ui","mid":cfg["amazon_mid"],
            "alias":"aps","b2b":"0","fresh":"0","prefix":q,"limit":"11","suggestion-type":"KEYWORD"}
    try:
        r=await client.get("https://completion.amazon.com/api/2017/suggestions",params=params,headers=BROWSER_UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        return parse_amazon(r.json())
    except Exception:
        return []

def parse_wikipedia(data):
    # Opensearch shape: [query, [titles...], [descriptions...], [urls...]]
    if isinstance(data,list) and len(data)>1 and isinstance(data[1],list):
        return [x for x in data[1] if isinstance(x,str) and x.strip()]
    return []

async def fetch_wikipedia(client,q):
    try:
        r=await client.get("https://en.wikipedia.org/w/api.php",params={"action":"opensearch","search":q,"limit":10,"namespace":0,"format":"json"},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        return parse_wikipedia(r.json())
    except Exception:
        return []

# --- v5: Reddit as a 7th source. Candidates are post TITLES from the public
# search.json endpoint (Reddit asks for a descriptive, unique User-Agent).
# Reddit frequently answers 403/429 to datacenter IPs (verified 403 from the
# build VM): any non-200 or network error yields [] — the source fails soft
# per-source like the others and /api/sources reports its real status.
REDDIT_UA={"User-Agent":"web:keyword-research-tool:v5.0 (free keyword research for bloggers)"}
def parse_reddit(data):
    if not isinstance(data,dict): return []
    children=((data.get("data") or {}).get("children")) or []
    out=[]
    for ch in children:
        if not isinstance(ch,dict): continue
        title=((ch.get("data") or {}).get("title"))
        if not isinstance(title,str): continue
        title=" ".join(title.split())
        if 3<=len(title)<=120: out.append(title)
    return out

async def fetch_reddit(client,q):
    try:
        r=await client.get("https://www.reddit.com/search.json",params={"q":q,"sort":"relevance","limit":25,"restrict_sr":0},headers=REDDIT_UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        return parse_reddit(r.json())
    except Exception:
        return []

async def check_source(client,name):
    try:
        if name=="bing":
            res=await fetch_bing(client,"ai tools")
        elif name=="duckduckgo":
            res=await fetch_ddg(client,"ai tools")
        elif name=="youtube":
            res=await fetch_google(client,"ai tools",ds="yt")
        elif name=="amazon":
            res=await fetch_amazon(client,"ai tools")
        elif name=="wikipedia":
            res=await fetch_wikipedia(client,"ai tools")
        elif name=="reddit":
            res=await fetch_reddit(client,"ai tools")
        else:
            res=await fetch_google(client,"ai tools")
        return bool(res)
    except Exception:
        return False

# --- v3: Google Trends daily RSS + SoloBiz published-posts RSS. Both are
# parsed defensively, cached in memory for 30 minutes, and NEVER raise: a feed
# failure yields an empty list (trends panel hides; covered/internal-links off).
# v5.3: the daily RSS is fetched per country (?geo=, same set as research) and
# the trends cache is keyed by geo so countries never share entries.
HT_NS="{https://trends.google.com/trending/rss}"
TRENDS_RSS_URL="https://trends.google.com/trending/rss"
SOLOBIZ_FEED_URL="https://solobizaitools.blogspot.com/feeds/posts/default"
CACHE_TTL=1800.0
_trends_cache={}  # geo -> {"at": float, "data": list}
_posts_cache={"at":0.0,"data":[]}

MAX_FEED_BYTES=1_000_000
MAX_FEED_ITEMS=200
def _parse_xml(xml_text):
    # Defensive RSS parsing: reject oversized payloads and any DOCTYPE/ENTITY
    # declarations (kills XXE and billion-laughs entity expansion in stdlib ET).
    if not xml_text or len(xml_text)>MAX_FEED_BYTES: return None
    head=xml_text[:4096].lower()
    if "<!doctype" in head or "<!entity" in head: return None
    try: return ET.fromstring(xml_text)
    except Exception: return None

def parse_trends(xml_text, limit=20):
    root=_parse_xml(xml_text)
    if root is None: return []
    out=[]
    for item in root.iter("item"):
        title=(item.findtext("title") or "").strip()
        if not title: continue
        traffic=(item.findtext(f"{HT_NS}approx_traffic") or "").strip()
        link=(item.findtext("link") or "").strip()
        out.append({"title":title,"approx_traffic":traffic,"link":link})
        if len(out)>=limit: break
    return out

async def get_trends(client, geo="US"):
    # Per-geo cache (v5.3): a fresh entry for THIS geo short-circuits; any
    # upstream failure falls back to this geo's last good data (or []), never
    # to another country's trends and never raises.
    now=time.time()
    entry=_trends_cache.get(geo) or {"at":0.0,"data":[]}
    if entry["data"] and now-entry["at"]<CACHE_TTL: return entry["data"]
    try:
        r=await client.get(TRENDS_RSS_URL,params={"geo":geo},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200 or len(r.content)>MAX_FEED_BYTES: return entry["data"]
        data=parse_trends(r.text)
    except Exception:
        return entry["data"]
    if data: _trends_cache[geo]={"at":now,"data":data}
    return data if data else entry["data"]

FEED_ALLOWED_HOST="solobizaitools.blogspot.com"
def _safe_post(title, link):
    # Feed content is untrusted: a post is only ever returned when its URL is
    # https on the real SoloBiz host. Anything else (javascript:, other hosts,
    # protocol-relative, malformed) is dropped HERE, in the backend, so the
    # frontend can never render a hostile href. Titles stay plain text
    # (React escapes them on render).
    try: u=urlparse(link)
    except Exception: return None
    if u.scheme!="https" or (u.hostname or "")!=FEED_ALLOWED_HOST: return None
    title=" ".join(str(title).split())[:300]
    if not title: return None
    return {"title":title,"url":link}

def parse_posts(xml_text):
    root=_parse_xml(xml_text)
    if root is None: return []
    out=[]
    for item in root.iter("item"):
        title=(item.findtext("title") or "").strip()
        link=(item.findtext("link") or "").strip()
        post=_safe_post(title, link)
        if post: out.append(post)
        if len(out)>=MAX_FEED_ITEMS: break
    return out

async def get_posts(client):
    now=time.time()
    if _posts_cache["data"] and now-_posts_cache["at"]<CACHE_TTL: return _posts_cache["data"]
    try:
        r=await client.get(SOLOBIZ_FEED_URL,params={"alt":"rss","max-results":150},headers=UA,timeout=10.0)
        if r.status_code!=200 or len(r.content)>MAX_FEED_BYTES: return _posts_cache["data"]
        data=parse_posts(r.text)
    except Exception:
        return _posts_cache["data"]
    if data: _posts_cache.update({"at":now,"data":data})
    return _posts_cache["data"]

# --- v5: sitemap machinery + FULL SoloBiz inventory. The RSS feed only ever
# carries recent posts; the blog sitemap lists every published post. The
# inventory merges both: sitemap URLs with titles derived from their slugs,
# with the real RSS title winning whenever the same URL appears in the feed.
# Cached 30 min; if the sitemap cannot be fetched the inventory silently
# degrades to the RSS-only list (the pre-v5 behaviour).
SOLOBIZ_SITEMAP_URL="https://solobizaitools.blogspot.com/sitemap.xml"
MAX_SITEMAP_BYTES=2_000_000
_inventory_cache={"at":0.0,"data":[]}

def parse_sitemap(xml_text):
    # Returns (post_urls, child_sitemap_urls). Parsed with the same defensive
    # _parse_xml as the feeds (size cap + DOCTYPE/ENTITY rejection).
    root=_parse_xml(xml_text)
    if root is None: return [], []
    kind=root.tag.rsplit("}",1)[-1].lower()
    locs=[]
    for el in root.iter():
        if el.tag.rsplit("}",1)[-1].lower()=="loc" and el.text:
            locs.append(el.text.strip())
    if kind=="sitemapindex": return [], locs
    return locs, []

async def _walk_sitemap(fetch_one, start_url, max_files=10, max_urls=2000):
    # fetch_one(url) -> xml text, raising ValueError on failure. A failure on
    # the FIRST file propagates; failures on child sitemaps are skipped.
    # Each BFS level is fetched CONCURRENTLY (asyncio.gather over the same
    # fetch_one, so every per-URL guard inside fetch_one still runs exactly
    # as before — this only removes the serial round trips between sibling
    # sitemaps). The max_files / max_urls caps and the first-file rule are
    # unchanged; gather preserves per-level order, so results stay stable.
    queue=[start_url]; seen=set(); urls=[]; files=0; first=True
    while queue and files<max_files and len(urls)<max_urls:
        batch=[]
        while queue and files+len(batch)<max_files:
            current=queue.pop(0)
            if current in seen: continue
            seen.add(current); batch.append(current)
        if not batch: break
        files+=len(batch)
        results=await asyncio.gather(*(fetch_one(u) for u in batch), return_exceptions=True)
        for text in results:
            if isinstance(text, ValueError):
                if first: raise text
                continue
            if isinstance(text, BaseException): raise text
            first=False
            found, children=parse_sitemap(text)
            for u in found:
                if len(urls)>=max_urls: break
                urls.append(u)
            for c in children:
                if c not in seen: queue.append(c)
    return urls

# Post-like URL filter — skip rules (documented): the homepage itself,
# taxonomy/pagination/feed/search paths (/tag/, /category/, /page/, /feeds/,
# /search/, /author/, /label/), Blogger static pages (/p/...), and file URLs
# ending in a media/XML/code extension. Everything else counts as a post.
SITEMAP_SKIP_SEGMENTS={"tag","category","categories","page","feeds","search","author","label"}
SITEMAP_SKIP_EXTENSIONS=(".xml",".jpg",".jpeg",".png",".gif",".webp",".svg",".css",".js",".ico",".pdf")
def is_post_url(url):
    try: u=urlparse(url)
    except Exception: return False
    path=u.path or "/"
    if path in ("","/"): return False
    low=path.lower()
    if low.endswith(SITEMAP_SKIP_EXTENSIONS): return False
    segments=[s for s in low.split("/") if s]
    if not segments: return False
    if segments[0]=="p": return False  # Blogger static page, not a post
    if any(s in SITEMAP_SKIP_SEGMENTS for s in segments): return False
    return True

def topic_from_url(url):
    # Topic title from the URL slug: last path segment (Blogger date prefixes
    # /2026/12/ are separate segments, so they never reach the slug), minus a
    # .html or other extension, hyphens/underscores -> spaces.
    try: path=urlparse(url).path
    except Exception: return ""
    segments=[s for s in path.split("/") if s]
    if not segments: return ""
    slug=unquote(segments[-1])
    if slug.lower().endswith(".html"): slug=slug[:-5]
    elif "." in slug: slug=slug.rsplit(".",1)[0]
    return " ".join(slug.replace("-"," ").replace("_"," ").split())

async def get_sitemap_posts(client):
    # SoloBiz posts from the blog's own sitemap (fixed trusted host, plain
    # fetch — the SSRF guard stack is for user-supplied URLs in /api/gap).
    async def fetch_one(u):
        r=await client.get(u,headers=UA,timeout=10.0)
        if r.status_code!=200 or len(r.content)>MAX_SITEMAP_BYTES:
            raise ValueError("sitemap fetch failed")
        return r.text
    try:
        urls=await _walk_sitemap(fetch_one, SOLOBIZ_SITEMAP_URL, max_files=12, max_urls=2000)
    except Exception:
        return []
    out=[]
    for u in urls:
        if not is_post_url(u): continue
        post=_safe_post(topic_from_url(u), u)
        if post: out.append(post)
    return out

async def get_inventory(client):
    # Full blog inventory = sitemap posts merged with RSS posts (RSS title
    # wins for the same URL). Fail-soft: any sitemap problem leaves RSS only.
    now=time.time()
    if _inventory_cache["data"] and now-_inventory_cache["at"]<CACHE_TTL: return _inventory_cache["data"]
    rss=await get_posts(client)
    try:
        sitemap_posts=await get_sitemap_posts(client)
    except Exception:
        sitemap_posts=[]
    by_url={}
    for p in sitemap_posts: by_url[p["url"]]=p
    for p in rss: by_url[p["url"]]=p
    data=list(by_url.values())
    if data: _inventory_cache.update({"at":now,"data":data})
    return data

# --- SoloBiz coverage matching. Content tokens = keyword words minus stopwords.
# A keyword is "covered" by a post when >=60% of its (unique) content tokens appear
# in the post title, OR a run of 3+ consecutive keyword content tokens appears
# contiguously in the title's content-token sequence. Requires >=2 content tokens,
# so bare head terms ('chatgpt', 'ai') can never spuriously match.
def _tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())
def _content_tokens(text):
    return [w for w in _tokens(text) if w not in CONTENT_STOP and len(w)>=2]
def _overlap(kw, title):
    kw_content=_content_tokens(kw); kw_set=set(kw_content)
    if len(kw_set)<2: return 0.0, False
    title_content=_content_tokens(title); title_set=set(title_content)
    ratio=len(kw_set & title_set)/len(kw_set)
    phrase=False
    if len(kw_content)>=3:
        title_str=" ".join(title_content)
        for i in range(len(kw_content)-2):
            if " ".join(kw_content[i:i+3]) in title_str: phrase=True; break
    return ratio, phrase
def _match_rank(kw, title):
    ratio, phrase=_overlap(kw, title)
    if ratio>=0.6 or phrase: return ratio+(0.05 if phrase else 0.0)
    return None
def covered_for(kw, posts):
    best=None; best_rank=-1.0
    for p in posts:
        r=_match_rank(kw, p["title"])
        if r is not None and r>best_rank: best=p; best_rank=r
    return {"title":best["title"],"url":best["url"]} if best else None
def internal_links_for(kw, posts, limit=3):
    scored=[]
    for p in posts:
        r=_match_rank(kw, p["title"])
        if r is not None: scored.append((r,p))
    scored.sort(key=lambda x:(-x[0], x[1]["title"]))
    return [{"title":p["title"],"url":p["url"]} for _,p in scored[:limit]]

QUESTION_WORDS={"how","what","why","when","which","who","can","is","are","do","does","should","will"}
COMMERCIAL_WORDS={"best","top","free","cheap","buy","price","pricing","cost","discount","coupon","review","reviews","software","tools","tool","app","apps","service","services"}
TRANSACTIONAL_WORDS={"buy","price","pricing","cost","discount","coupon","download","hire","order","purchase","sign"}
NAV_WORDS={"login","sign in","official","website"}

def classify(kw, seed):
    low=kw.lower(); words=low.split()
    if low==seed.lower(): typ="seed"
    elif " vs " in f" {low} " or "alternative" in low: typ="comparison"
    elif words and words[0] in QUESTION_WORDS: typ="question"
    elif any(w in words for w in ["best","top","free","buy","price","review"]): typ="commercial"
    elif len(words)>=4: typ="long-tail"
    else: typ="core"
    if any(w in words for w in TRANSACTIONAL_WORDS) or "sign up" in low: intent="Transactional"
    elif any(w in low for w in NAV_WORDS): intent="Navigational"
    elif typ in ("commercial","comparison"): intent="Commercial"
    else: intent="Informational"
    return typ,intent

YEAR_WORDS={"2024","2025","2026","2027"}
COMMERCIAL_MODIFIERS={"best","top","buy","price","pricing","cost","cheap","discount","coupon","review","reviews"}
CONTENT_STOP={"the","a","an","for","and","or","to","of","in","on","with","your","you","can","is","are","how","what","why","when","which","who","do","does","should","will","it","its","my","me","i","am","was","were","be","been","get","gets"}
BLOG_FIT_WORDS={"best","top","vs","versus","alternative","alternatives","free","tutorial","guide","guides","how","examples","tips","checklist","review","reviews","prompts","prompt","pricing","price","cost","worth","compare","compared","difference","beginners","step"}
PRODUCT_WORDS={"plus","pro","premium","plan","plans","model","models","app","apps","tool","tools","software","subscription","account","version","features","feature","ai"}
AUDIENCE_WORDS={"business","beginners","students","work","freelancers","freelancer","teachers","writers","writing","coding","developers","marketing","seo","content","creators","school","jobs","productivity"}
# Off-topic-for-blogging categories. A category is only penalised when the SEED itself
# does not belong to it (searching a sports/gaming seed must not punish its own keywords).
OFFTOPIC_WORDS={
    "sports":{"football","soccer","cricket","tennis","basketball","baseball","golf","boxing","ufc","wrestling","olympics","f1","nba","nfl","nhl","ucl","tournament","championship","goalkeeper","striker","racing","marathon"},
    "gaming":{"game","games","gaming","roblox","minecraft","fortnite","pokemon","gta","playstation","xbox","nintendo","chess","stockfish","gamer"},
    "entertainment":{"movie","movies","film","films","song","songs","lyrics","celebrity","celebrities","actor","actress","singer","rapper","anime","netflix","meme","memes"},
    "emergency":{"police","911","ambulance","firefighter","firefighters","arrest","arrested","jail","prison"},
}
OFFTOPIC_PHRASES={"world cup":"sports","champions league":"sports","super bowl":"sports","video game":"gaming","video games":"gaming"}
GEO_WORDS={"india","pakistan","malta","usa","uk","uae","canada","australia","germany","france","italy","spain","portugal","netherlands","belgium","switzerland","austria","ireland","zealand","singapore","malaysia","indonesia","philippines","vietnam","thailand","japan","korea","china","brazil","mexico","argentina","chile","colombia","peru","egypt","nigeria","kenya","morocco","algeria","turkey","iran","iraq","afghanistan","bangladesh","nepal","lanka","dubai","qatar","saudi","kuwait","oman","bahrain","london","paris","york","california","texas","florida","ohio","karachi","lahore","delhi","mumbai","bangalore","hyderabad","chennai","kolkata","pune"}
# Non-English language names (v2.1). The blog is English, so a keyword naming another
# language is off-audience — penalised like a geo word, UNLESS the seed names that language.
LANGUAGE_WORDS={"hindi","urdu","spanish","espanol","español","bangla","bengali","tamil","telugu","marathi","punjabi","gujarati","kannada","malayalam","odia","assamese","arabic","french","german","portuguese","russian","chinese","mandarin","cantonese","japanese","korean","turkish","italian","dutch","vietnamese","indonesian","malay","tagalog","filipino","persian","farsi","swahili","nepali","sinhala","thai","polish","ukrainian","romanian","hungarian","czech","greek","swedish","norwegian","danish","finnish","hebrew","pashto","sindhi","burmese","khmer","lao","mongolian","amharic","hausa","yoruba","igbo","zulu","somali","uzbek","kazakh","azerbaijani","georgian","armenian","serbian","croatian","bulgarian","slovak","slovenian","lithuanian","latvian","estonian","icelandic","irish","welsh","catalan","basque","galician"}

def difficulty(kw, typ, intent, n_sources=1, seed="", best_rank=None):
    words=kw.lower().split(); wc=len(words)
    base={1:88,2:74,3:60,4:48,5:38,6:31,7:26}.get(wc,22)
    d=base
    if best_rank is not None: d+=max(0,4-best_rank)  # top autocomplete slots = most popular = harder
    seed_words=seed.lower().split(); seed_set=set(seed_words)
    content=[w for w in words if w not in CONTENT_STOP and w not in seed_set]
    if len(content)>2: d-=min(6,2*(len(content)-2))  # more specific = less competitive
    d+=min(8,4*max(0,n_sources-1))  # multi-source = more demand/competition
    if typ=="question": d-=6
    if typ=="comparison": d-=8
    if any(w in COMMERCIAL_MODIFIERS for w in words):
        d+= 10 if wc<=3 else 6 if wc<=5 else 3
    if any(w in YEAR_WORDS for w in words): d+=4
    if intent=="Transactional": d+=5
    if intent=="Navigational": d+=12
    extra=[w for w in words if w not in seed_set]
    if len(extra)<=1: d+=14  # head term / seed itself
    elif len(extra)==2: d+=6
    return max(5,min(95,d))

def relevance(kw, seed, typ, intent, n_sources=1, best_rank=None):
    low=kw.lower(); words=low.split(); wset=set(words)
    seed_low=seed.lower(); seed_words=seed_low.split(); seed_set=set(seed_words)
    score=55
    if best_rank is not None: score+=max(0,6-best_rank)  # suggestion order reflects real demand
    if seed_low and seed_low in low: score+=6
    elif seed_set and seed_set<=wset: score+=3
    elif seed_set & wset: score-=8
    else: score-=18
    score+=min(14,7*max(0,n_sources-1))
    score+=min(20,5*len(wset & BLOG_FIT_WORDS))
    if " worth it " in f" {low} ": score+=6
    if " how to " in f" {low} ": score+=4
    if wset & YEAR_WORDS: score+=4
    for_parts=low.split(" for ",1)
    if len(for_parts)>1:
        tail=for_parts[1].split()
        if tail: score+= 8 if tail[0] in AUDIENCE_WORDS else 3
    score+=min(8,4*len(wset & PRODUCT_WORDS))
    hit_cats=set()
    for cat, vocab in OFFTOPIC_WORDS.items():
        if seed_set & vocab: continue  # seed belongs to this category — not off-topic
        if wset & vocab: hit_cats.add(cat)
    for phrase, cat in OFFTOPIC_PHRASES.items():
        if phrase in low and phrase not in seed_low: hit_cats.add(cat)
    score-=30*len(hit_cats)
    if (wset & GEO_WORDS) and not (seed_set & GEO_WORDS): score-=34  # geo-specific promo/localised topic
    if (wset & LANGUAGE_WORDS) - seed_set: score-=34  # non-English language the seed itself does not name
    if any(w.isdigit() and w not in YEAR_WORDS for w in words) and any(w in {"year","years","month","months","day","days"} for w in words):
        score-=18  # giveaway-style phrasing, e.g. '<n> year free ...'
    if intent=="Navigational": score-=12
    return max(0,min(100,score))

def opportunity(diff, typ, intent, wc, rel=55):
    fit={"Informational":10,"Commercial":13,"Transactional":3,"Navigational":-12}.get(intent,0)
    score=0.5*(100-diff)+fit+(rel-55)*0.6+(4 if wc>=5 else 0)+(2 if wc>=7 else 0)+(6 if typ=="comparison" else 0)
    return max(0,min(100,round(score)))

CLUSTER_TAXONOMY=["Questions & How-To","Comparisons","Best & Top Picks","Pricing & Plans","Free & Alternatives","Guides & Tutorials","Business & Work","Models & Features","Downloads & Access","Prompts & Use Cases","News & 2026","Other"]
# Brand / platform names -> Models & Features (unless the word is part of the seed itself,
# otherwise a brand seed like 'chatgpt' would swallow its whole taxonomy).
BRAND_WORDS={"chatgpt","chat","gpt","claude","gemini","grok","copilot","perplexity","google","microsoft","photoshop","capcut","davinci","excel","vscode","github","cursor","freecodecamp","mcp","veo","dall"}
INSTITUTION_WORDS={"stanford","princeton","gatech","wustl","asu","iu"}
def cluster_for(kw, seed):
    low=kw.lower(); words=low.split(); wset=set(words); padded=f" {low} "
    seed_set=set(seed.lower().split())
    if any(w in wset for w in ["download","downloads","install","login","signup","apk","error","status","mac","windows","android","ios","iphone","ipad"]) or "sign in" in low or "sign up" in low or any(p in low for p in ["for pc","for windows","for mac","for android","for ios"]):
        return "Downloads & Access"
    if any(w in wset for w in ["price","pricing","cost","plan","plans","subscription","subscriptions","membership","billing","discount","discounts","coupon","coupons","tiers","buy","plus","premium","sale","deals","gift"]) or "worth it" in low or "black friday" in low or low.rstrip().endswith((" pro"," go")) or " pro " in padded:
        return "Pricing & Plans"
    if " vs " in padded or "versus" in wset or "compared" in wset or "difference" in wset or "comparison" in wset or "comparisons" in wset or "better than" in low or "similar to" in low:
        return "Comparisons"
    if "like" in words:
        i=words.index("like")
        if i+1<len(words) and words[i+1] not in seed_set:
            return "Comparisons"
    if any(w in wset for w in ["free","alternative","alternatives","except","besides","instead"]) or "open source" in low:
        return "Free & Alternatives"
    if any(w in wset for w in ["business","work","job","jobs","resume","marketing","marketers","seo","money","productivity","freelancer","freelancers","enterprise","company","sales","career","customer","customers","service","services","student","students","teacher","teachers","school","education","healthcare","health","interview","interviews","project","management","brand","affiliate","presentation","presentations","research","writing","content","creation","design","market","accounting","finance","financial","data","analysis","architects","architecture","nursing","workplace","trading","testing","ppt","commerce","ecommerce","salary","salaries","studying"]) or (wset & INSTITUTION_WORDS) or "pwc" in low:
        return "Business & Work"
    if any(w in wset for w in ["prompt","prompts","examples","ideas","templates","template","generator","uses","applications"]):
        return "Prompts & Use Cases"
    if any(w in wset for w in ["tutorial","tutorials","guide","guides","guidebook","guidelines","guidance","checklist","course","courses","beginners","learn","learning","tips","tricks","explained","meaning","synonym","certification","proficiency","workshop","study","types","techniques"]) or "how to" in low or "what is" in low or "what are" in low or "how many" in low:
        return "Guides & Tutorials"
    if any(w in wset for w in ["model","models","image","images","photo","photos","video","videos","audio","voice","voices","code","coding","version","versions","feature","features","settings","api","app","apps","editing","music","picture","pictures","search","engineering","restrictions","censorship","humanize","humanizer","genai","extension","extensions","browser","chrome","translate","translation","check","checker","agent","agents","bot","bots"]) or ((wset & BRAND_WORDS) - seed_set) or any(w.isdigit() and w not in YEAR_WORDS for w in words):
        return "Models & Features"
    if (wset & YEAR_WORDS) or any(w in wset for w in ["latest","new","update","updates","release","released","news","announced"]):
        return "News & 2026"
    if any(w in wset for w in ["best","top","review","reviews","recommended","popular","list","lists","directory","marketplace","hub","website","brands","topics","name","available","hunt","technologies","platforms","skills"]) or "starting with" in low or "should know" in low or "people use" in low or "we use" in low:
        return "Best & Top Picks"
    if words and words[0] in QUESTION_WORDS:
        return "Questions & How-To"
    return "Other"

class ResearchIn(BaseModel):
    seed: str
    deep: bool = False
    country: str = "US"
class BriefIn(BaseModel):
    keyword: str
    related_questions: list[str] | None = None

def _new_client():
    return httpx.AsyncClient(trust_env=False, proxy=PROXY, verify=ssl.create_default_context())

@app.get("/api/health")
def health(): return {"ok":True,"service":"keyword-research"}

@app.get("/api/sources")
async def sources():
    async with _new_client() as client:
        g,y,b,d,am,w,rd = await asyncio.gather(check_source(client,"google"), check_source(client,"youtube"), check_source(client,"bing"), check_source(client,"duckduckgo"), check_source(client,"amazon"), check_source(client,"wikipedia"), check_source(client,"reddit"))
    return {"sources":[
        {"name":"google","live":g,"note":"Google Suggest autocomplete"},
        {"name":"youtube","live":y,"note":"YouTube Suggest autocomplete"},
        {"name":"bing","live":b,"note":"Bing autocomplete (osjson)"},
        {"name":"duckduckgo","live":d,"note":"DuckDuckGo autocomplete"},
        {"name":"amazon","live":am,"note":"Amazon completion suggestions"},
        {"name":"wikipedia","live":w,"note":"Wikipedia opensearch titles"},
        {"name":"reddit","live":rd,"note":"Reddit search post titles (often blocked from datacenter IPs)"},
    ]}

@app.get("/api/trends")
async def trends(geo: str = "US"):
    # v5.3: ?geo= selects the country (same allowed set as research); default
    # US keeps the old no-param behaviour. Unknown geo is a client error.
    code=str(geo or "US").upper()
    if code not in COUNTRIES:
        raise HTTPException(status_code=400, detail=f"Unknown country '{geo}'. Use one of: {', '.join(COUNTRIES)}.")
    async with _new_client() as client:
        data=await get_trends(client, COUNTRIES[code]["trends_geo"])
    # Fail soft, the app-wide style: an upstream failure or empty feed is a
    # 200 with an empty list and available:false — never a 500.
    return {"trends":data,"geo":code,"available":bool(data)}

@app.post("/api/research")
async def research(body: ResearchIn):
    seed=" ".join(body.seed.strip().split())
    if len(seed)<3: raise HTTPException(status_code=400, detail="Seed keyword must be at least 3 characters.")
    if len(seed)>100: raise HTTPException(status_code=400, detail="Seed keyword is too long (max 100 characters).")
    queries=build_queries(seed, deep=body.deep)
    cfg=country_cfg(body.country)
    results={}  # normalized -> {keyword, sources set}
    def add(items, source):
        for rank, it in enumerate(items):
            if not isinstance(it,str): continue
            kw=" ".join(it.strip().split())
            if len(kw)<3 or len(kw)>120: continue
            key=kw.lower()
            if key not in results: results[key]={"keyword":kw,"sources":set(),"best_rank":rank}
            results[key]["sources"].add(source)
            if rank<results[key]["best_rank"]: results[key]["best_rank"]=rank
    async with _new_client() as client:
        tasks=[]
        # Google: all queries; YouTube: first 14; Bing, DuckDuckGo, Amazon,
        # Wikipedia and Reddit: first 8 each (all graceful). Normal (33
        # queries): 87 upstream max. Deep (73 queries): 127 upstream max.
        for q in queries: tasks.append(("google", fetch_google(client,q,cfg=cfg)))
        for q in queries[:14]: tasks.append(("youtube", fetch_google(client,q,ds="yt",cfg=cfg)))
        for q in queries[:8]: tasks.append(("bing", fetch_bing(client,q,cfg=cfg)))
        for q in queries[:8]: tasks.append(("duckduckgo", fetch_ddg(client,q,cfg=cfg)))
        for q in queries[:8]: tasks.append(("amazon", fetch_amazon(client,q,cfg=cfg)))
        for q in queries[:8]: tasks.append(("wikipedia", fetch_wikipedia(client,q)))
        for q in queries[:8]: tasks.append(("reddit", fetch_reddit(client,q)))
        gathered=await asyncio.gather(*[t[1] for t in tasks], return_exceptions=True)
        for (source,_), res in zip(tasks, gathered):
            if isinstance(res, list): add(res, source)
        posts=await get_inventory(client)
    add([seed],"google")
    rows=[]
    for key, item in results.items():
        kw=item["keyword"]; wc=len(kw.split())
        typ,intent=classify(kw,seed)
        n_sources=len(item["sources"])
        diff=difficulty(kw,typ,intent,n_sources,seed,item.get("best_rank"))
        rel=relevance(kw,seed,typ,intent,n_sources,item.get("best_rank"))
        opp=opportunity(diff,typ,intent,wc,rel)
        rows.append({"keyword":kw,"sources":sorted(item["sources"]),"type":typ,"intent":intent,"word_count":wc,"difficulty":diff,"opportunity_score":opp,"relevance_score":rel,"cluster":cluster_for(kw,seed),"covered_by":covered_for(kw,posts)})
    rows.sort(key=lambda r:(-r["opportunity_score"], r["keyword"]))
    clusters=sorted(set(r["cluster"] for r in rows))
    stats={"total":len(rows),"questions":sum(1 for r in rows if r["type"]=="question"),"avg_opportunity":round(sum(r["opportunity_score"] for r in rows)/len(rows),1) if rows else 0,"clusters":len(clusters),"sources_used":sorted(set(s for r in rows for s in r["sources"])),"covered":sum(1 for r in rows if r["covered_by"]),"own_posts_count":len(posts)}
    return {"seed":seed,"deep":body.deep,"country":country_code(body.country),"keywords":rows,"stats":stats,"clusters":clusters,"note":"No fake volume — scores are estimates from free signals."}

@app.post("/api/brief")
async def brief(body: BriefIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    if len(kw)>100: raise HTTPException(status_code=400, detail="Keyword is too long (max 100 characters).")
    async with _new_client() as client:
        posts=await get_inventory(client)
    internal_links=internal_links_for(kw, posts)
    title_kw=kw[0].upper()+kw[1:] if kw else kw
    titles=[f"{title_kw}: A Practical Guide for 2026", f"{title_kw} — What Actually Works (With Examples)", f"How to Get Started With {title_kw} (Step-by-Step)"]
    meta=f"Learn about {kw}: what works, what to avoid, real examples and a simple checklist. A practical, no-hype guide for freelancers and small businesses."
    if len(meta)>155: meta=meta[:152].rsplit(" ",1)[0]+"..."
    faqs=[]
    for q in (body.related_questions or [])[:20]:
        qq=" ".join(str(q).strip().split())[:200]
        if qq and qq.lower() not in [f.lower() for f in faqs]:
            faqs.append(qq if qq.endswith("?") else qq+"?")
        if len(faqs)>=5: break
    defaults=[f"What is {kw}?", f"How do I get started with {kw}?", f"What are the best options for {kw}?", f"Is {kw} free or paid?", f"What mistakes should I avoid with {kw}?"]
    for d in defaults:
        if len(faqs)>=5: break
        if d.lower() not in [f.lower() for f in faqs]: faqs.append(d)
    return {"keyword":kw,"titles":titles,"title_options":titles,"meta_description":meta,"h1":titles[0],
      "outline":[f"What {kw} actually means","Why it matters for freelancers and small businesses","Best options compared (with honest pros and cons)","Step-by-step: how to get started","Common mistakes to avoid","Real examples and a simple checklist","FAQ","Conclusion: what to do first"],
      "h2_outline":[f"What {kw} actually means","Why it matters for freelancers and small businesses","Best options compared (with honest pros and cons)","Step-by-step: how to get started","Common mistakes to avoid","Real examples and a simple checklist","FAQ","Conclusion: what to do first"],
      "faqs":faqs,"faq_questions":faqs,
      "internal_links":internal_links,
      "internal_link_note":"Link this post from/to related SoloBiz AI Tools posts on the same cluster (e.g. your AI tools roundups and how-to guides) using the keyword or a close variant as anchor text, and link out from this post to 2-3 existing SoloBiz posts so the cluster builds topical authority."}

# ================= v4: live SERP difficulty + top-10 panel =================
# Curated set of ~60 obvious big-authority domains. A top-10 full of these is
# hard to outrank for a small blog; a top-10 of small/niche domains is not.
# This is a transparent heuristic input to serp_difficulty, NOT an authority
# measurement (no backlink data is fetched or implied).
BIG_AUTHORITY_DOMAINS={
    "wikipedia.org","youtube.com","amazon.com","amazon.co.uk","amazon.in","reddit.com","quora.com",
    "facebook.com","instagram.com","linkedin.com","x.com","twitter.com","tiktok.com","pinterest.com",
    "apple.com","google.com","microsoft.com","netflix.com","spotify.com","github.com","stackoverflow.com",
    "nytimes.com","bbc.com","bbc.co.uk","cnn.com","theguardian.com","forbes.com","bloomberg.com",
    "washingtonpost.com","wsj.com","reuters.com","wired.com","techcrunch.com","theverge.com",
    "businessinsider.com","cnbc.com","medium.com","substack.com","hubspot.com","shopify.com",
    "wordpress.com","wix.com","squarespace.com","canva.com","adobe.com","salesforce.com",
    "investopedia.com","nerdwallet.com","healthline.com","webmd.com","mayoclinic.org","nih.gov",
    "gov.uk","usa.gov","imdb.com","rottentomatoes.com","tripadvisor.com","yelp.com","ebay.com",
    "etsy.com","walmart.com","target.com","bestbuy.com","indeed.com","glassdoor.com","coursera.org",
    "udemy.com","khanacademy.org","britannica.com","wikihow.com","pcmag.com","cnet.com","tomsguide.com",
}
SERP_TIMEOUT=8.0
SERP_MAX_BYTES=1_000_000
SERP_CACHE_TTL=900.0
_serp_cache={}

def _strip_tags(s):
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>"," ",s or "")).split())

def _domain_of(url):
    try: h=urlparse(url).hostname or ""
    except Exception: return ""
    h=h.lower()
    return h[4:] if h.startswith("www.") else h

def _bing_real_url(href):
    # Bing result anchors are redirectors carrying the real URL base64-encoded
    # in the "u=a1..." query parameter; decode it, else keep the href.
    try:
        for part in urlparse(href).query.split("&"):
            if part.startswith("u=a1"):
                b=part[4:]; b+="="*(-len(b)%4)
                decoded=base64.urlsafe_b64decode(b).decode("utf-8","ignore")
                if decoded.startswith("http"): return decoded
    except Exception:
        pass
    return href

def parse_bing_serp(html_text):
    if not html_text or len(html_text)>SERP_MAX_BYTES: return [], None
    results=[]
    for block in re.findall(r'<li class="b_algo".*?</li>', html_text, re.S):
        m=re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m: continue
        url=_bing_real_url(html_lib.unescape(m.group(1)))
        domain=_domain_of(url)
        if not domain or domain=="bing.com" or domain.endswith(".bing.com"): continue
        title=_strip_tags(m.group(2))
        if not title: continue
        results.append({"position":len(results)+1,"title":title,"url":url,"domain":domain})
        if len(results)>=10: break
    count=None
    cm=re.search(r'class="sb_count"[^>]*>\s*([\d,]+)\s+results?', html_text)
    if cm:
        try: count=int(cm.group(1).replace(",",""))
        except Exception: count=None
    return results, count

def parse_ddg_serp(html_text):
    if not html_text or len(html_text)>SERP_MAX_BYTES: return [], None
    results=[]
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html_text, re.S):
        href=html_lib.unescape(m.group(1)); url=href
        try:
            for part in urlparse(href).query.split("&"):
                if part.startswith("uddg="): url=unquote(part[5:]); break
        except Exception:
            pass
        domain=_domain_of(url)
        if not domain or "duckduckgo.com" in domain: continue
        title=_strip_tags(m.group(2))
        if not title: continue
        results.append({"position":len(results)+1,"title":title,"url":url,"domain":domain})
        if len(results)>=10: break
    return results, None

def _serp_extra_clean(items, keyword, cap=8):
    # Shared tidy-up for the SERP extras: plain text only, deduped
    # (case-insensitive), the keyword itself excluded, capped.
    out=[]; seen=set()
    kw=" ".join(str(keyword or "").lower().split())
    if kw: seen.add(kw)
    for s in items:
        if not isinstance(s,str): continue
        s=" ".join(s.split())
        if len(s)<3 or len(s)>160: continue
        k=s.lower()
        if k in seen: continue
        seen.add(k); out.append(s)
        if len(out)>=cap: break
    return out

def _serp_block(html_text, marker_re, size):
    # Slice a bounded window starting at a rendered container marker, cut
    # where the next organic result block begins so neighbouring sections
    # cannot leak in. The search starts at the results list — the <head>
    # and script config (which merely NAMES these sections) are skipped.
    base=html_text.find('id="b_results"')
    m=re.search(marker_re, html_text[base if base>=0 else 0:])
    if not m: return ""
    start=(base if base>=0 else 0)+m.start()
    seg=html_text[start:start+size]
    nxt=seg.find('<li class="b_algo"', 60)
    if nxt>0: seg=seg[:nxt]
    return seg

def parse_bing_extras(html_text, keyword=""):
    # Related searches + People Also Ask from the blocks Bing RENDERED into
    # the page (li.b_rs; the rqna / b_paa accordion). Live evidence
    # (2026-12-07, see module docstring): the HTML served to this fetcher
    # contains neither block, so both lists normally come back [] — the
    # extractors only ever return text the page genuinely contained.
    related=[]; paa=[]
    if not html_text or len(html_text)>SERP_MAX_BYTES: return related, paa
    seg=_serp_block(html_text, r'class="[^"]*\bb_rs\b', 15000)
    if seg:
        texts=[_strip_tags(a) for a in re.findall(r'<a[^>]+href="/search\?[^"]*"[^>]*>(.*?)</a>', seg, re.S)]
        related=_serp_extra_clean(texts, keyword)
    seg=_serp_block(html_text, r'class="[^"]*(\brqna\b|\bb_paa\b)', 25000)
    if seg:
        cands=[_strip_tags(x) for x in re.findall(r'class="[^"]*(?:acf-accordion-item__hdr|b_paaq)[^"]*"[^>]*>(.*?)</[a-z]+>', seg, re.S)]
        if not cands:
            cands=[_strip_tags(a) for a in re.findall(r'<a[^>]+href="/search\?[^"]*"[^>]*>(.*?)</a>', seg, re.S)]
        paa=_serp_extra_clean([c for c in cands if c.endswith("?")], keyword)
    return related, paa

def parse_ddg_extras(html_text, keyword=""):
    # DuckDuckGo's html endpoint renders a .related-searches block when it
    # serves a real results page; it has no People-Also-Ask equivalent
    # there, so paa is always []. (From this fetcher DDG currently answers
    # 202 with a challenge page — no results, no extras.)
    related=[]
    if not html_text or len(html_text)>SERP_MAX_BYTES: return related, []
    m=re.search(r'class="[^"]*related-searches', html_text)
    if m:
        seg=html_text[m.start():m.start()+12000]
        texts=[_strip_tags(a) for a in re.findall(r'<a[^>]+class="[^"]*related-searches__link[^"]*"[^>]*>(.*?)</a>', seg, re.S)]
        if not texts:
            texts=[_strip_tags(a) for a in re.findall(r'<a[^>]+href="[^"]*"[^>]*>(.*?)</a>', seg, re.S)]
        related=_serp_extra_clean(texts, keyword)
    return related, []

def serp_signals(results, keyword):
    kw_tokens=[w for w in _tokens(keyword) if len(w)>=2]
    def _is_big(d):
        return any(d==b or d.endswith("."+b) for b in BIG_AUTHORITY_DOMAINS)
    big=sum(1 for r in results if _is_big(r["domain"]))
    title_matches=0
    for r in results:
        title_tokens=set(_tokens(r["title"]))
        if kw_tokens and all(w in title_tokens for w in kw_tokens): title_matches+=1
    distinct=len({r["domain"] for r in results})
    return big, title_matches, distinct

def serp_difficulty(results, keyword):
    # Documented formula (see README): base 25; +5.5 per big-authority domain in
    # the top 10; +3.0 per result whose title contains every keyword token;
    # +2.0 per distinct domain; -1.5 per repeated (duplicate) domain; clamp 5-95.
    if not results: return None
    big, title_matches, distinct=serp_signals(results, keyword)
    score=25 + 5.5*big + 3.0*title_matches + 2.0*distinct - 1.5*(len(results)-distinct)
    return max(5, min(95, round(score)))

async def fetch_serp(client, kw):
    results=[]; count=None; engine=None; related=[]; paa=[]
    try:
        r=await client.get("https://www.bing.com/search", params={"q":kw,"count":"10"}, headers=BROWSER_UA, timeout=SERP_TIMEOUT)
        if r.status_code==200 and len(r.content)<=SERP_MAX_BYTES:
            results,count=parse_bing_serp(r.text)
            if results:
                engine="bing"
                related,paa=parse_bing_extras(r.text, kw)
    except Exception:
        results=[]
    if not results:
        try:
            r=await client.get("https://html.duckduckgo.com/html/", params={"q":kw}, headers=BROWSER_UA, timeout=SERP_TIMEOUT)
            if r.status_code==200 and len(r.content)<=SERP_MAX_BYTES:
                results,count=parse_ddg_serp(r.text)
                if results:
                    engine="duckduckgo"
                    related,paa=parse_ddg_extras(r.text, kw)
        except Exception:
            results=[]
    if not results:
        return {"keyword":kw,"available":False,"reason":"Live search results could not be fetched right now — try again shortly.",
                "related_searches":[],"people_also_ask":[]}
    big,title_matches,_distinct=serp_signals(results,kw)
    return {"keyword":kw,"available":True,"engine":engine,"results":results,"result_count":count,
            "big_domain_count":big,"title_match_count":title_matches,
            "serp_difficulty":serp_difficulty(results,kw),
            "related_searches":related,"people_also_ask":paa,
            "note":"SERP difficulty is computed from the live top-10 results above (big-authority domains, exact title matches, domain diversity) — it is not a measured ranking score and there is no volume data behind it."}

class SerpIn(BaseModel):
    keyword: str

@app.post("/api/serp")
async def serp(body: SerpIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    if len(kw)>100: raise HTTPException(status_code=400, detail="Keyword is too long (max 100 characters).")
    key=kw.lower(); now=time.time()
    cached=_serp_cache.get(key)
    if cached and now-cached["at"]<SERP_CACHE_TTL: return cached["data"]
    async with _new_client() as client:
        data=await fetch_serp(client, kw)
    if data.get("available"): _serp_cache[key]={"at":now,"data":data}
    return data

# ================= v4: Google Trends relative interest =================
# RELATIVE interest 0-100 exactly as Google Trends publishes it — NOT search
# volume. Uses the public explore -> widgetdata/multiline flow with the same
# client. Google rate-limits (429) datacenter IPs frequently: every failure
# path returns per-keyword {"available": false} with HTTP 200 (fail soft).
# HARD TIME BUDGET, ENFORCED FROM OUTSIDE THE TRANSPORT: from some IPs the
# Trends endpoints stall inside the transport instead of failing. The first
# version of this flow awaited an httpx.AsyncClient in the event loop under
# asyncio.wait_for — on Vercel that deadline never bit (two live curls hung
# 30s/45s with the 12s budget in place): wait_for and the httpx timeouts are
# cooperative requests to the same loop/transport state machine that is
# stuck, so nothing guarantees their delivery. The flow therefore runs as a
# SYNCHRONOUS httpx client inside a worker thread (asyncio.to_thread) and
# the endpoint awaits that thread with wait_for(INTEREST_DEADLINE): the
# coroutine returns available:false at the deadline even if the thread is
# still parked in a stalled connect/TLS/read — the thread is abandoned, not
# joined, and its late result is discarded. Inside the thread the flow keeps
# its own monotonic budget plus per-call httpx timeouts (connect 3s /
# read 5s, no retries) as a second layer, so a merely-slow upstream still
# fails fast and the widgetdata call is never started on an empty budget.
# Failures are cached briefly (INTEREST_FAIL_CACHE_TTL) so repeat clicks
# don't each burn a full budget.
# HOSTED SHORT-CIRCUIT: none of this runs on Vercel — see _on_vercel() and
# the endpoint. Conclusive live evidence showed POST /api/interest never
# responding there under either timeout architecture (Trends tarpits
# Vercel's egress in a phase no in-app timeout survives on that runtime),
# so hosted deployments answer unavailable immediately with no upstream
# call at all; this flow is for self-hosted/local runs, where it works.
INTEREST_CACHE_TTL=1800.0
INTEREST_FAIL_CACHE_TTL=300.0
INTEREST_DEADLINE=12.0  # total seconds for explore + widgetdata; tests monkeypatch this small
TRENDS_EXPLORE_URL="https://trends.google.com/trends/api/explore"
TRENDS_WIDGETDATA_URL="https://trends.google.com/trends/api/widgetdata/multiline"
_interest_cache={}

def _interest_call_timeout(remaining):
    return httpx.Timeout(connect=min(3.0, remaining), read=min(5.0, remaining),
                         write=min(3.0, remaining), pool=min(3.0, remaining))

def parse_trends_series(text):
    if not text: return None
    start=text.find("{")
    if start<0: return None
    try: data=json.loads(text[start:])
    except Exception: return None
    timeline=(data.get("default") or {}).get("timelineData") or []
    series=[]
    for point in timeline:
        vals=point.get("value") or []
        series.append([int(v) if isinstance(v,(int,float)) else 0 for v in vals])
    return series or None

def _interest_stats(values):
    if not values: return None
    n=len(values); third=max(1,n//3)
    first=sum(values[:third])/third; last=sum(values[-third:])/third
    direction="rising" if last-first>=5 else "falling" if first-last>=5 else "flat"
    return {"latest":values[-1],"average":round(sum(values)/n,1),"direction":direction,"series":values}

def _new_sync_client():
    # Synchronous client for the interest flow ONLY — it is created and used
    # entirely inside a worker thread (see fetch_interest), never on the
    # event loop.
    return httpx.Client(trust_env=False, proxy=PROXY, verify=ssl.create_default_context(),
                        timeout=httpx.Timeout(connect=3.0, read=5.0, write=3.0, pool=3.0))

def _fetch_interest_sync(keywords, geo):
    # The whole explore -> widgetdata flow, synchronously, in a worker
    # thread. Keeps its own monotonic budget + per-call timeouts as a second
    # layer (a merely-slow upstream fails fast; widgetdata is never started
    # on an empty budget) — but the endpoint does NOT rely on any of this to
    # return on time; see fetch_interest.
    deadline=time.monotonic()+INTEREST_DEADLINE
    req={"comparisonItem":[{"keyword":k,"geo":geo,"time":"today 12-m"} for k in keywords],"category":0,"property":""}
    try:
        with _new_sync_client() as client:
            remaining=deadline-time.monotonic()
            if remaining<=0.05: return None
            r=client.get(TRENDS_EXPLORE_URL, params={"hl":"en-US","tz":"0","req":json.dumps(req)}, headers=BROWSER_UA, timeout=_interest_call_timeout(remaining))
            if r.status_code!=200: return None
            start=r.text.find("{")
            if start<0: return None
            data=json.loads(r.text[start:])
            widget=None
            for w in data.get("widgets") or []:
                if w.get("id")=="TIMESERIES": widget=w; break
            if not widget: return None
            remaining=deadline-time.monotonic()
            if remaining<=0.05: return None  # explore ate the budget — never start widgetdata
            r=client.get(TRENDS_WIDGETDATA_URL, params={"hl":"en-US","tz":"0","req":json.dumps(widget.get("request") or {}),"token":widget.get("token","")}, headers=BROWSER_UA, timeout=_interest_call_timeout(remaining))
            if r.status_code!=200: return None
            matrix=parse_trends_series(r.text)
    except Exception:
        return None
    if not matrix: return None
    out={}
    for i,kw in enumerate(keywords):
        stats=_interest_stats([row[i] if i<len(row) else 0 for row in matrix][-53:])
        if stats: out[kw]=stats
    return out or None

def _on_vercel():
    # Vercel sets VERCEL=1 in every function environment (VERCEL_ENV is set
    # too). Read at call time, not import time, so tests can monkeypatch
    # either this helper or the environment itself.
    return bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))

async def fetch_interest(keywords, geo):
    # Thread isolation is the actual deadline enforcement: wait_for awaits a
    # future backed by a worker thread, and on timeout it returns WITHOUT
    # waiting for that thread — unlike the previous in-loop structure, its
    # delivery does not depend on the stuck transport cooperating. A stuck
    # thread is abandoned (it ends on its own per-call timeouts, or when the
    # serverless instance is recycled) and its result is discarded.
    try:
        return await asyncio.wait_for(asyncio.to_thread(_fetch_interest_sync, keywords, geo), timeout=INTEREST_DEADLINE)
    except Exception:
        return None

class InterestIn(BaseModel):
    keywords: list[str]
    country: str = "US"

@app.post("/api/interest")
async def interest(body: InterestIn):
    kws=[]; seen=set()
    for k in body.keywords or []:
        kk=" ".join(str(k).strip().split())
        if len(kk)>100: raise HTTPException(status_code=400, detail="Each keyword must be at most 100 characters.")
        if len(kk)>=3 and kk.lower() not in seen:
            seen.add(kk.lower()); kws.append(kk)
    if not kws: raise HTTPException(status_code=400, detail="Give at least one keyword (3-100 characters).")
    if len(kws)>5: raise HTTPException(status_code=400, detail="Compare at most 5 keywords at a time.")
    cfg=country_cfg(body.country); geo=cfg["trends_geo"]
    if _on_vercel():
        # Hosted deployments never reach Trends: its explore/widgetdata
        # endpoints tarpit Vercel's egress in a phase no in-app timeout
        # survived there live (two architectures — in-loop deadlines, then
        # worker-thread isolation — both left POST /api/interest hanging
        # while every other endpoint answered). Answer immediately: no
        # network call, no thread, nothing cached. The frontend already
        # renders available:false quietly; the live flow below still runs
        # when self-hosted/local.
        return {"keywords":kws,"geo":geo,"results":{kw:{"available":False} for kw in kws},"available":False,
                "note":"interest unavailable on hosted deployment"}
    key=(geo, tuple(k.lower() for k in kws)); now=time.time()
    cached=_interest_cache.get(key)
    if cached and now-cached["at"]<cached.get("ttl", INTEREST_CACHE_TTL): return cached["data"]
    stats=await fetch_interest(kws, geo)
    results={}
    for kw in kws:
        s=(stats or {}).get(kw)
        results[kw]=dict({"available":True}, **s) if s else {"available":False}
    data={"keywords":kws,"geo":geo,"results":results,"available":bool(stats),
          "note":"Relative interest 0-100 from Google Trends (last 12 months) — NOT search volume."}
    # Cache successes for the full TTL and failures briefly, so a stalled
    # Trends upstream is not re-burned on every click.
    _interest_cache[key]={"at":now,"data":data,"ttl":INTEREST_CACHE_TTL if stats else INTEREST_FAIL_CACHE_TTL}
    return data

# ================= v4: bulk keyword analysis =================
# Light analysis only: per keyword, <=6 Google Suggest calls (seed + how/best/
# what prefixes + free/vs suffixes) count distinct variants and question
# variants; type/intent/difficulty/relevance/opportunity reuse the research
# heuristics computed against the keyword itself; covered_by reuses the blog
# index. Concurrency is capped and each keyword has a soft timeout — a slow
# keyword degrades to a zero-variant row instead of failing the batch.
class BulkIn(BaseModel):
    keywords: list[str]
    country: str = "US"

def _bulk_row(kw, variant_count, question_count, posts):
    typ,intent=classify(kw,kw)
    diff=difficulty(kw,typ,intent,1,kw,None)
    rel=relevance(kw,kw,typ,intent,1,None)
    opp=opportunity(diff,typ,intent,len(kw.split()),rel)
    return {"keyword":kw,"variant_count":variant_count,"question_count":question_count,"type":typ,"intent":intent,
            "word_count":len(kw.split()),"difficulty":diff,"opportunity_score":opp,"relevance_score":rel,
            "cluster":cluster_for(kw,kw),"covered_by":covered_for(kw,posts)}

async def _bulk_one(client, kw, cfg, posts):
    queries=[kw, f"how {kw}", f"best {kw}", f"what {kw}", f"{kw} free", f"{kw} vs"]
    gathered=await asyncio.gather(*[fetch_google(client,q,cfg=cfg) for q in queries], return_exceptions=True)
    variants=set(); questions=0
    for res in gathered:
        if not isinstance(res,list): continue
        for it in res:
            if not isinstance(it,str): continue
            v=" ".join(it.strip().split())
            if len(v)<3 or len(v)>120: continue
            low=v.lower()
            if low in variants: continue
            variants.add(low)
            parts=low.split()
            if parts and parts[0] in QUESTION_WORDS: questions+=1
    return _bulk_row(kw, len(variants), questions, posts)

@app.post("/api/bulk")
async def bulk(body: BulkIn):
    kws=[]; seen=set()
    for k in body.keywords or []:
        kk=" ".join(str(k).strip().split())
        if not kk: continue
        if len(kk)>100: raise HTTPException(status_code=400, detail="Each keyword must be at most 100 characters.")
        if kk.lower() in seen: continue
        seen.add(kk.lower()); kws.append(kk)
    if not kws: raise HTTPException(status_code=400, detail="Give at least one keyword.")
    if len(kws)>50: raise HTTPException(status_code=400, detail="Bulk analysis is capped at 50 keywords per run.")
    cfg=country_cfg(body.country)
    async with _new_client() as client:
        posts=await get_inventory(client)
        sem=asyncio.Semaphore(5)
        async def run_one(kw):
            async with sem:
                try: return await asyncio.wait_for(_bulk_one(client,kw,cfg,posts), timeout=20.0)
                except Exception: return _bulk_row(kw,0,0,posts)
        rows=await asyncio.gather(*[run_one(k) for k in kws])
    rows=sorted(rows, key=lambda r:(-r["opportunity_score"], r["keyword"]))
    return {"country":country_code(body.country),"keywords":rows,"stats":{"total":len(rows),"own_posts_count":len(posts)},
            "note":"Light analysis: variant counts come from Google autocomplete only; scores are the same documented estimates as research, computed against each keyword itself. No volume/CPC."}


# ================= v5: rank checker =================
# Scans Bing SERP pages 1-5 (first= pagination, ~top 50, stop early when the
# domain is found) for the target domain. A result matches when its host is
# the target domain or any subdomain of it. Positions are counted across
# pages in order (duplicate URLs across pages are counted once). This is a
# live public signal at check time — Bing's results for this server, not a
# tracked ranking history and not Google's results.
RANK_CACHE_TTL=600.0
RANK_MAX_PAGES=5
_rank_cache={}
_DOMAIN_LABEL=r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN_RE=re.compile(r"^(?=.{1,253}$)(?:" + _DOMAIN_LABEL + r"\.)+[a-z]{2,}$")

def normalize_domain(raw):
    # Accepts a bare domain or a pasted URL: strips scheme, credentials,
    # port, path/query and a leading www. Returns None when what remains is
    # not a plausible public domain.
    s=str(raw or "").strip().lower()
    if not s: return None
    if "://" in s:
        try: s=urlparse(s).hostname or ""
        except Exception: return None
    else:
        s=s.split("/")[0].split("?")[0].split("#")[0]
        s=s.rsplit("@",1)[-1]  # drop any userinfo
        s=s.split(":")[0]      # drop any port
    if s.startswith("www."): s=s[4:]
    s=s.strip(".")
    return s if DOMAIN_RE.match(s) else None

def _domain_matches(host, target):
    return host==target or host.endswith("."+target)

async def fetch_rank(client, kw, target, cfg=None):
    cfg=cfg or country_cfg("US")
    seen=set(); results=[]; found=None
    for page in range(RANK_MAX_PAGES):
        first=page*10+1
        page_results=None
        # One retry per page: Bing intermittently serves a soft-block page
        # under rapid paginated requests; a single paused retry recovers
        # most of those without hammering.
        for attempt in range(2):
            try:
                r=await client.get("https://www.bing.com/search", params={"q":kw,"count":"10","first":str(first),"mkt":cfg["bing_mkt"]}, headers=BROWSER_UA, timeout=SERP_TIMEOUT)
                if r.status_code==200 and len(r.content)<=SERP_MAX_BYTES:
                    parsed,_count=parse_bing_serp(r.text)
                    if parsed: page_results=parsed; break
            except Exception:
                pass
            if attempt==0: await asyncio.sleep(1.0)
        if page_results is None:
            if page==0: return {"keyword":kw,"domain":target,"available":False,"reason":"Live search results could not be fetched right now — try again shortly."}
            break
        new_on_page=0
        for item in page_results:
            if item["url"] in seen: continue
            seen.add(item["url"]); new_on_page+=1
            results.append({"position":len(results)+1,"title":item["title"],"url":item["url"],"domain":item["domain"]})
            if found is None and _domain_matches(item["domain"], target):
                found=results[-1]
        if found is not None: break
        # Bing sometimes ignores pagination for datacenter IPs and re-serves
        # page 1 (verified from the build VM): a page with zero NEW urls
        # means deeper pages will repeat too — stop and report the honest
        # checked count instead of pretending 50 were scanned.
        if page>0 and new_on_page==0: break
    if not results:
        return {"keyword":kw,"domain":target,"available":False,"reason":"Live search results could not be fetched right now — try again shortly."}
    out={"keyword":kw,"domain":target,"available":True,"found":found is not None,
         "position":found["position"] if found else None,
         "page":((found["position"]-1)//10)+1 if found else None,
         "url":found["url"] if found else None,
         "title":found["title"] if found else None,
         "checked":len(results),"top10":results[:10],
         "note":"Position in Bing's live results at check time (this server's view) — not a tracked ranking and not Google data."}
    return out

class RankIn(BaseModel):
    keyword: str
    domain: str
    country: str = "US"

@app.post("/api/rank")
async def rank(body: RankIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    if len(kw)>100: raise HTTPException(status_code=400, detail="Keyword is too long (max 100 characters).")
    target=normalize_domain(body.domain)
    if not target: raise HTTPException(status_code=400, detail="Enter a valid domain like example.com (no http:// needed).")
    code=country_code(body.country)
    key=(kw.lower(), target, code); now=time.time()
    cached=_rank_cache.get(key)
    if cached and now-cached["at"]<RANK_CACHE_TTL: return cached["data"]
    async with _new_client() as client:
        data=await fetch_rank(client, kw, target, country_cfg(code))
    data["country"]=code
    if data.get("available"): _rank_cache[key]={"at":now,"data":data}
    return data

# ================= v5: competitor content gap (SSRF-guarded) =================
# This endpoint fetches a USER-SUPPLIED URL from a public tool, so every fetch
# goes through the guard stack in _assert_public_url + _fetch_guarded:
#   - scheme http/https only; ports 80/443 only; no credentials in the URL
#   - the host must NOT be an IP literal (domains only)
#   - the host is resolved and EVERY resolved address must be public — any
#     private / loopback / link-local / reserved / multicast address rejects
#   - redirects are followed manually (max 3) and the target is re-validated
#     (including a fresh DNS check) on every hop
#   - per-file size cap 2 MB (streamed, aborts mid-download), 6 s timeouts
#   - content type must be XML or text
#   - the XML itself goes through the DOCTYPE/ENTITY-rejecting parser
# Residual (documented in README): DNS is checked, then the HTTP client
# resolves again at connect time — a hostile authoritative DNS could rebind
# between the two (TOCTOU). Accepted because the response is only parsed as
# a sitemap and never rendered or executed.
GAP_CACHE_TTL=1800.0
GAP_FETCH_TIMEOUT=6.0
GAP_MAX_BYTES=2_000_000
GAP_MAX_FILES=10
GAP_MAX_URLS=2000
_gap_cache={}

def _is_public_ip(ip_str):
    try: ip=ipaddress.ip_address(ip_str)
    except Exception: return False
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)

async def _host_ips(host, port):
    try:
        infos=await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM), timeout=5.0)
    except Exception:
        return []
    return sorted({info[4][0] for info in infos})

async def _assert_public_url(url):
    # Raises ValueError with a plain, user-safe message when the URL is not
    # an allowed public address. Returns the parsed URL on success.
    try: u=urlparse(url)
    except Exception: raise ValueError("That URL could not be parsed.")
    if u.scheme not in ("http","https"): raise ValueError("Only http(s) URLs are allowed.")
    if u.username or u.password: raise ValueError("URLs with credentials are not allowed.")
    host=(u.hostname or "").lower()
    if not host: raise ValueError("That URL has no host.")
    is_ip=True
    try: ipaddress.ip_address(host)
    except Exception: is_ip=False
    if is_ip: raise ValueError("IP addresses are not allowed — enter a website domain instead.")
    try: port=u.port
    except Exception: raise ValueError("That URL has an invalid port.")
    if port is not None and port not in (80,443): raise ValueError("Only ports 80 and 443 are allowed.")
    ips=await _host_ips(host, port or (443 if u.scheme=="https" else 80))
    if not ips: raise ValueError("That host could not be resolved.")
    for ip in ips:
        if not _is_public_ip(ip): raise ValueError("That address is not allowed.")
    return u

async def _fetch_guarded(client, url, max_bytes=GAP_MAX_BYTES, timeout=10.0):
    # Guarded fetch with manual redirect handling: the target URL is
    # re-validated (scheme/host/port + fresh DNS check) on EVERY hop.
    current=url
    for hop in range(4):  # initial request + up to 3 redirects
        await _assert_public_url(current)
        try:
            async with client.stream("GET", current, headers=BROWSER_UA, timeout=timeout, follow_redirects=False) as r:
                if r.status_code in (301,302,303,307,308):
                    loc=r.headers.get("location")
                    if not loc: raise ValueError("The site redirected without a destination.")
                    if hop==3: raise ValueError("Too many redirects.")
                    current=urljoin(current, loc)
                    continue
                if r.status_code!=200: raise ValueError(f"The site answered with status {r.status_code}.")
                ctype=(r.headers.get("content-type") or "").lower()
                if "xml" not in ctype and "text" not in ctype:
                    raise ValueError("That URL did not return an XML or text document.")
                body=b""
                async for chunk in r.aiter_bytes():
                    body+=chunk
                    if len(body)>max_bytes: raise ValueError("That document is too large.")
                return body.decode("utf-8","ignore")
        except ValueError:
            raise
        except Exception:
            raise ValueError("That site could not be fetched.")
    raise ValueError("Too many redirects.")

async def get_competitor_posts(client, start_url):
    now=time.time()
    cached=_gap_cache.get(start_url)
    if cached and now-cached["at"]<GAP_CACHE_TTL: return cached["data"]
    async def fetch_one(u):
        return await _fetch_guarded(client, u, timeout=GAP_FETCH_TIMEOUT)
    urls=await _walk_sitemap(fetch_one, start_url, max_files=GAP_MAX_FILES, max_urls=GAP_MAX_URLS)
    posts=[]; seen=set()
    for u in urls:
        if u in seen: continue
        seen.add(u)
        if not is_post_url(u): continue
        # Sitemap content is attacker-controlled and the URL is rendered as
        # an href by the frontend, so a post is only ever returned when its
        # URL is a real http(s) URL with a host — javascript:/data:/
        # vbscript: entries and protocol-relative URLs are dropped HERE, in
        # the backend, the same treatment _safe_post gives feed URLs.
        # (Complete security review, 2026-12-07: a hostile sitemap could
        # previously plant a javascript: "post" link in the gap table.)
        try: parsed_u=urlparse(u)
        except Exception: continue
        if parsed_u.scheme not in ("http","https") or not parsed_u.hostname: continue
        topic=topic_from_url(u)
        if topic: posts.append({"topic":topic,"url":u})
    if posts: _gap_cache[start_url]={"at":now,"data":posts}
    return posts

class GapIn(BaseModel):
    url: str
    limit: int | None = None

@app.post("/api/gap")
async def gap(body: GapIn):
    raw=str(body.url or "").strip()
    if len(raw)<4: raise HTTPException(status_code=400, detail="Enter a competitor website URL.")
    if len(raw)>500: raise HTTPException(status_code=400, detail="That URL is too long (max 500 characters).")
    if "://" not in raw: raw="https://"+raw
    try:
        parsed=await _assert_public_url(raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if (parsed.path or "").lower().endswith(".xml"):
        start_url=raw
    else:
        origin=f"{parsed.scheme}://{parsed.hostname}"
        if parsed.port: origin+=f":{parsed.port}"
        start_url=origin+"/sitemap.xml"
    limit=body.limit if isinstance(body.limit,int) else 200
    limit=max(1, min(500, limit))
    async with _new_client() as client:
        # The competitor crawl and the own-inventory load are independent —
        # run them concurrently instead of paying both latencies in series.
        comp_res, own_res = await asyncio.gather(
            get_competitor_posts(client, start_url),
            get_inventory(client),
            return_exceptions=True)
        if isinstance(comp_res, ValueError):
            raise HTTPException(status_code=400, detail=str(comp_res))
        if isinstance(comp_res, BaseException): raise comp_res
        comp_posts=comp_res
        own=[] if isinstance(own_res, BaseException) else own_res
    gaps=[p for p in comp_posts if covered_for(p["topic"], own) is None]
    gaps.sort(key=lambda p:(-len(p["topic"].split()), p["topic"]))
    return {"competitor":{"url":raw,"posts_found":len(comp_posts),"sample":[p["topic"] for p in comp_posts[:10]]},
            "gaps":[{"topic":p["topic"],"url":p["url"]} for p in gaps[:limit]],
            "gaps_total":len(gaps),"own_posts_count":len(own),
            "note":"Topics are derived from the competitor's sitemap URL slugs and matched against your blog's posts with the same coverage matcher as Covered badges — a gap means no own post title matches the topic, not that the topic has search volume."}

# ================= v5: Wikipedia pageviews (real demand signal) =================
# Monthly pageviews of the matching English Wikipedia article, from the
# official Wikimedia REST API — REAL counted views of that article. This is
# a demand signal for the topic, NOT Google search volume for the keyword,
# and it is labelled that way everywhere it appears.
WIKIVIEWS_LABEL="Wikipedia article views — a demand signal, not search volume"
WIKIVIEWS_CACHE_TTL=21600.0
_wikiviews_cache={}

async def fetch_wikipedia_candidates(client, q):
    # Opensearch with URLs: [(title, url), ...] in relevance order.
    try:
        r=await client.get("https://en.wikipedia.org/w/api.php",params={"action":"opensearch","search":q,"limit":10,"namespace":0,"format":"json"},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        data=r.json()
    except Exception:
        return []
    if not (isinstance(data,list) and len(data)>3 and isinstance(data[1],list) and isinstance(data[3],list)):
        return []
    # The article URL is rendered as an href by the frontend, so it is held
    # to the same standard as every other upstream URL in this codebase:
    # https on the real en.wikipedia.org host only — anything else in the
    # opensearch payload is dropped here, never returned. (Complete
    # security review, 2026-12-07.)
    out=[]
    for t,u in zip(data[1],data[3]):
        if not (isinstance(t,str) and isinstance(u,str)): continue
        try: pu=urlparse(u)
        except Exception: continue
        if pu.scheme!="https" or (pu.hostname or "")!="en.wikipedia.org": continue
        out.append((t,u))
    return out

def _wiki_norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", str(text).lower().replace("_"," ")))

def wiki_title_matches(keyword, title):
    # Strong match only: normalised title equals the keyword, or one side's
    # token set contains the other's. Anything weaker returns no data at
    # all — a wrong article's views would be a fake signal.
    nk=_wiki_norm(keyword); nt=_wiki_norm(title)
    if not nk or not nt: return False
    if nk==nt: return True
    kw_set=set(nk.split()); title_set=set(nt.split())
    return kw_set<=title_set or title_set<=kw_set

def parse_pageviews(data):
    items=(data or {}).get("items") if isinstance(data,dict) else None
    if not isinstance(items,list): return []
    months=[]
    for it in items:
        if not isinstance(it,dict): continue
        ts=str(it.get("timestamp") or ""); views=it.get("views")
        if len(ts)>=6 and isinstance(views,(int,float)):
            months.append({"month":f"{ts[:4]}-{ts[4:6]}","views":int(views)})
    months.sort(key=lambda m: m["month"])
    return months

async def fetch_wikiviews(client, kw):
    candidates=await fetch_wikipedia_candidates(client, kw)
    match=None
    for title,url in candidates:
        if wiki_title_matches(kw, title): match=(title,url); break
    if not match:
        return {"keyword":kw,"available":False,"reason":"no matching article","label":WIKIVIEWS_LABEL}
    title,article_url=match
    # Last 12 COMPLETE months: ask for a 13-month window ending on the 1st
    # of the current month, then keep the trailing 12 monthly items.
    today=datetime.date.today()
    end_first=today.replace(day=1)
    start_year=end_first.year-1; start_month=end_first.month
    start_first=datetime.date(start_year, start_month, 1)
    article_path=quote(title.replace(" ","_"), safe="")
    api_url=(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/"
             f"all-access/all-agents/{article_path}/monthly/{start_first.strftime('%Y%m%d')}00/{end_first.strftime('%Y%m%d')}00")
    try:
        r=await client.get(api_url,headers=UA,timeout=10.0)
        if r.status_code!=200:
            return {"keyword":kw,"available":False,"reason":"pageview data unavailable","label":WIKIVIEWS_LABEL}
        months=parse_pageviews(r.json())[-12:]
    except Exception:
        return {"keyword":kw,"available":False,"reason":"pageview data unavailable","label":WIKIVIEWS_LABEL}
    if not months:
        return {"keyword":kw,"available":False,"reason":"pageview data unavailable","label":WIKIVIEWS_LABEL}
    values=[m["views"] for m in months]
    stats=_interest_stats(values)
    return {"keyword":kw,"available":True,"article":title,"article_url":article_url,
            "months":months,"total_12mo":sum(values),"avg_monthly":round(sum(values)/len(values),1),
            "latest_month":months[-1],"direction":stats["direction"] if stats else "flat",
            "label":WIKIVIEWS_LABEL}

class WikiViewsIn(BaseModel):
    keyword: str

@app.post("/api/wikiviews")
async def wikiviews(body: WikiViewsIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    if len(kw)>100: raise HTTPException(status_code=400, detail="Keyword is too long (max 100 characters).")
    key=kw.lower(); now=time.time()
    cached=_wikiviews_cache.get(key)
    if cached and now-cached["at"]<WIKIVIEWS_CACHE_TTL: return cached["data"]
    async with _new_client() as client:
        data=await fetch_wikiviews(client, kw)
    _wikiviews_cache[key]={"at":now,"data":data}
    return data

# ================= v5.1: topic news (Trending view) =================
# Latest headlines for ANY topic the user types — Google News RSS search
# first, Bing News RSS as fallback. The topic is ONLY ever a query parameter
# sent to these two fixed hosts; no user-supplied URL is fetched, so unlike
# /api/gap this endpoint needs no SSRF guard stack. Headlines are a
# freshness signal for the topic — not search volume, not a ranking.
# Google News locale mapping per supported country (all served in English):
# hl = "en-<CODE>" (en-US, en-GB, en-PK, en-IN, en-AE, en-CA, en-AU),
# gl = <CODE>, ceid = "<CODE>:en".
TOPICNEWS_CACHE_TTL=900.0
NEWS_TIMEOUT=8.0
NEWS_MAX_ITEMS=12
_topicnews_cache={}

def news_locale(code):
    code=country_code(code)
    return f"en-{code}", code, f"{code}:en"

def _news_iso(raw):
    # RSS pubDate is RFC 822 ("Mon, 07 Dec 2026 10:00:00 GMT"); normalise to
    # ISO-8601 UTC for the frontend. Unparseable -> None (the item is kept).
    if not raw: return None
    try: dt=parsedate_to_datetime(str(raw).strip())
    except Exception: return None
    if dt is None: return None
    if dt.tzinfo is None: dt=dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc).isoformat().replace("+00:00","Z")

def _split_source_suffix(title):
    # "Headline - Publisher Name" -> ("Headline", "Publisher Name"). Only a
    # short trailing segment counts as a source; anything else stays whole.
    head, sep, tail=title.rpartition(" - ")
    if sep and head.strip() and 0<len(tail.strip())<=80:
        return head.strip(), tail.strip()
    return title, None

def _item_source(item):
    # Google News carries a plain <source> child; Bing News uses a
    # namespaced <News:Source> whose namespace URI varies per query, so
    # fall back to matching on the local tag name.
    src=(item.findtext("source") or "").strip()
    if src: return src
    for child in item:
        if child.tag.rsplit("}",1)[-1].lower()=="source" and child.text:
            return child.text.strip()
    return ""

def _bing_news_real_url(href):
    # Bing News item links are http://www.bing.com/news/apiclick.aspx
    # redirectors carrying the real publisher URL in the url= parameter;
    # unwrap it (the same treatment _bing_real_url gives SERP redirectors).
    # The caller still validates the unwrapped URL like any other link.
    try:
        u=urlparse(href)
        if (u.hostname or "") in ("www.bing.com","bing.com"):
            for part in u.query.split("&"):
                if part.startswith("url="):
                    real=unquote(part[4:])
                    if real.startswith("http"): return real
    except Exception:
        pass
    return href

def _news_link_ok(link, engine):
    # Feed content is untrusted: a link is only ever returned when it is
    # https — and for Google results it must sit on news.google.com itself
    # (Bing items point straight at publishers once unwrapped).
    try: u=urlparse(link)
    except Exception: return False
    if u.scheme!="https" or not u.hostname: return False
    if engine=="google": return u.hostname=="news.google.com"
    return True

def parse_news_items(xml_text, engine, limit=NEWS_MAX_ITEMS):
    # Same defensive parsing as every other feed here (_parse_xml rejects
    # oversized payloads and DOCTYPE/ENTITY declarations).
    root=_parse_xml(xml_text)
    if root is None: return []
    out=[]; seen=set(); scanned=0
    for item in root.iter("item"):
        if len(out)>=limit or scanned>=MAX_FEED_ITEMS: break
        scanned+=1
        title=" ".join((item.findtext("title") or "").split())
        link=(item.findtext("link") or "").strip()
        if not title or not link: continue
        if engine=="bing": link=_bing_news_real_url(link)
        if link in seen or not _news_link_ok(link, engine): continue
        source=_item_source(item)
        if not source:
            title, source=_split_source_suffix(title)
        elif title.endswith(" - "+source):
            title=title[:-(len(source)+3)].strip()
        if not title: continue
        seen.add(link)
        out.append({"title":title,"source":source or "","published":_news_iso(item.findtext("pubDate")),"link":link})
    return out

async def fetch_topic_news(client, topic, code):
    hl, gl, ceid=news_locale(code)
    try:
        r=await client.get("https://news.google.com/rss/search",
                           params={"q":topic,"hl":hl,"gl":gl,"ceid":ceid},
                           headers=UA, timeout=NEWS_TIMEOUT)
        if r.status_code==200 and len(r.content)<=MAX_FEED_BYTES:
            items=parse_news_items(r.text, "google")
            if items:
                return {"topic":topic,"country":code,"available":True,"engine":"google","items":items,
                        "note":"Latest headlines for this topic from Google News — a freshness signal, not search volume."}
    except Exception:
        pass
    try:
        r=await client.get("https://www.bing.com/news/search",
                           params={"q":topic,"format":"rss"},
                           headers=UA, timeout=NEWS_TIMEOUT)
        if r.status_code==200 and len(r.content)<=MAX_FEED_BYTES:
            items=parse_news_items(r.text, "bing")
            if items:
                return {"topic":topic,"country":code,"available":True,"engine":"bing","items":items,
                        "note":"Latest headlines for this topic from Bing News — a freshness signal, not search volume."}
    except Exception:
        pass
    return {"topic":topic,"country":code,"available":False,"engine":None,"items":[],
            "note":"Topic news is unavailable right now — try again shortly."}

class TopicNewsIn(BaseModel):
    topic: str
    country: str = "US"

@app.post("/api/topicnews")
async def topicnews(body: TopicNewsIn):
    topic=" ".join(body.topic.strip().split())
    if not topic: raise HTTPException(status_code=400, detail="Enter a topic to get its latest news.")
    if len(topic)>100: raise HTTPException(status_code=400, detail="Topic is too long (max 100 characters).")
    code=country_code(body.country)
    key=(topic.lower(), code); now=time.time()
    cached=_topicnews_cache.get(key)
    if cached and now-cached["at"]<TOPICNEWS_CACHE_TTL: return cached["data"]
    async with _new_client() as client:
        data=await fetch_topic_news(client, topic, code)
    if data.get("available"): _topicnews_cache[key]={"at":now,"data":data}
    return data

# ================= v5.4: topic trend (Trending view, completes Topic Trends) =================
# The two halves of the Topic Trends idea that v5.1 deferred, for the SAME
# topic the user typed into Topic News: (a) the Wikipedia demand trend and
# (b) related searches from the existing Google Suggest expansion. Like
# topic news, the topic is only ever a query parameter sent to fixed hosts.
TOPICTREND_CACHE_TTL=3600.0
_topictrend_cache={}

async def fetch_topic_related(client, topic):
    # Related searches = the topic's own Google Suggest expansion: the bare
    # topic plus question prefixes and guide-style suffixes, merged in
    # order, deduped, the topic itself excluded, capped at 10.
    queries=[topic]+[f"{p} {topic}" for p in ("how","what","best","why")]+[f"{topic} {m}" for m in ("guide","tips","examples","tutorial")]
    try:
        gathered=await asyncio.gather(*[fetch_google(client,q) for q in queries], return_exceptions=True)
    except Exception:
        return []
    out=[]; seen={" ".join(topic.lower().split())}
    for res in gathered:
        if not isinstance(res,list): continue
        for s in res:
            if not isinstance(s,str): continue
            s=" ".join(s.split())
            if len(s)<3 or len(s)>120: continue
            k=s.lower()
            if k in seen: continue
            seen.add(k); out.append(s)
            if len(out)>=10: return out
    return out

async def fetch_topic_wiki(client, topic):
    # The strongly-matching article's monthly views for the last 12
    # COMPLETE months. Same strong-match rule as /api/wikiviews
    # (wiki_title_matches) — a weak match returns None, never another
    # article's numbers. The Wikimedia window (13 month-starts ending on
    # the 1st of the current month) includes the in-progress month as a
    # partial item, so it is filtered out before the trailing 12 are kept:
    # a partial month must not pose as a full month in the series.
    candidates=await fetch_wikipedia_candidates(client, topic)
    match=None
    for title,url in candidates:
        if wiki_title_matches(topic, title): match=(title,url); break
    if not match: return None
    title,article_url=match
    today=datetime.date.today()
    current_month=today.strftime("%Y-%m")
    end_first=today.replace(day=1)
    start_first=datetime.date(end_first.year-1, end_first.month, 1)
    article_path=quote(title.replace(" ","_"), safe="")
    api_url=(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/"
             f"all-access/all-agents/{article_path}/monthly/{start_first.strftime('%Y%m%d')}00/{end_first.strftime('%Y%m%d')}00")
    try:
        r=await client.get(api_url,headers=UA,timeout=10.0)
        if r.status_code!=200: return None
        months=[m for m in parse_pageviews(r.json()) if m["month"]<current_month][-12:]
    except Exception:
        return None
    if not months: return None
    return {"title":title,"article_url":article_url,"monthly":months,
            "total_12mo":sum(m["views"] for m in months)}

async def fetch_topictrend(client, topic):
    wiki,related=await asyncio.gather(fetch_topic_wiki(client,topic), fetch_topic_related(client,topic),
                                      return_exceptions=True)
    if not isinstance(wiki,dict): wiki=None
    if not isinstance(related,list): related=[]
    return {"topic":topic,
            "available": wiki is not None,
            "title": wiki["title"] if wiki else None,
            "article_url": wiki["article_url"] if wiki else None,
            "total_12mo": wiki["total_12mo"] if wiki else 0,
            "monthly": wiki["monthly"] if wiki else [],
            "related_searches": related,
            "label": WIKIVIEWS_LABEL}

class TopicTrendIn(BaseModel):
    topic: str

@app.post("/api/topictrend")
async def topictrend(body: TopicTrendIn):
    topic=" ".join(body.topic.strip().split())
    if not topic: raise HTTPException(status_code=400, detail="Enter a topic to see its trend.")
    if len(topic)>100: raise HTTPException(status_code=400, detail="Topic is too long (max 100 characters).")
    key=topic.lower(); now=time.time()
    cached=_topictrend_cache.get(key)
    if cached and now-cached["at"]<TOPICTREND_CACHE_TTL: return cached["data"]
    async with _new_client() as client:
        data=await fetch_topictrend(client, topic)
    _topictrend_cache[key]={"at":now,"data":data}
    return data
