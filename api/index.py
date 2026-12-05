"""Keyword Research Tool — FastAPI backend. $0 data only, NO fake volume.
Sources tested live 2026-12-06 from build VM:
 - Google Suggest (client=firefox): WORKED (200, suggestions)
 - YouTube Suggest (ds=yt): WORKED (200, suggestions, sparse)
 - Bing osjson: MIXED — urllib probe returned 204 empty, but via the app httpx client it returned suggestions in the live smoke test; handled gracefully either way, never crashes search.
 - DuckDuckGo ac (v3): WORKED (200, suggestions) — wired in as the 4th source on a bounded subset of queries, same graceful-failure handling.
v3 additions: optional "deep" research (full A-Z letter expansion, ~103 upstream calls max vs 63 normal); GET /api/trends from the Google Trends daily RSS (US) — a headlines panel only, traffic strings exactly as published, cached 30 min, failure returns an empty list; SoloBiz RSS integration — research rows gain "covered_by" when a published SoloBiz post already covers the keyword, and /api/brief gains "internal_links" with real published post titles/URLs (feed cached 30 min, failure silently disables both).
Security hardening (2026-12-06): NO CORS middleware (same-origin app; local dev via Vite proxy); per-IP in-memory rate limits (research 10/min, brief 20/min, 429) + 16 KB body cap (413) — serverless per-instance best-effort; seed/keyword capped at 100 chars; feed fetches capped at 1 MB / 200 items and parsed with DOCTYPE/ENTITY rejection (XXE / billion-laughs guard); feed post URLs are sanitised in the backend — only https://solobizaitools.blogspot.com links are ever returned in covered_by / internal_links; a global handler returns generic error messages (no exception text). Response security headers (CSP, nosniff, frame denial, etc.) are set at the edge in deploy/vercel.json. No user-supplied URL is ever fetched: upstreams are fixed hosts only (Google/YouTube/Bing/DuckDuckGo suggest, Google Trends RSS, SoloBiz Blogger RSS) — no SSRF surface.
Heuristics v2 (documented, estimates only) — fixes v1's flat scores, missing relevance and broken clusters:
 Difficulty 0-100 (varies per keyword, never one value per type): base by word count (1:88,2:74,3:60,4:48,5:38,6:31,7:26,8+:22), minus specificity (each content word beyond 2: -2, cap -6), plus competition signals: +4 per extra source (cap +8), commercial modifier +10/+6/+3 by length, year term +4, transactional +5, navigational +12, question -6, comparison -8, head-term likeness (seed + <=1 extra word +14, +2 words +6), autocomplete rank (best suggestion slot: +4 at rank 0 down to +0 at rank 4+); clamp 5-95.
 Relevance 0-100 (new): start 55; +6 exact seed-phrase containment (+3 all seed words, -8 partial, -18 none); +7 per extra source (cap +14); autocomplete rank (+6 at rank 0 down to +0 at rank 6+); blog-fit words +5 each (cap +20) and phrases ('worth it' +6, 'how to' +4); year +4; 'for <audience>' +8 known audience / +3 other; product vocab +4 each (cap +8); penalties: off-topic category (sports/gaming/entertainment/emergency) -30 per category UNLESS the seed itself is in that category, geo-specific word -34 (unless seed has one), non-English language word -34 (v2.1, unless the seed names that language — the blog is English), digit+time-unit giveaway phrasing -18, navigational intent -12; clamp 0-100.
 Opportunity 0-100: 0.5*(100-difficulty) + intent fit (Informational +10, Commercial +13, Transactional +3, Navigational -12) + (relevance-55)*0.6 + long-tail bonus (wc>=5: +4, wc>=7: +2) + comparison bonus +6; clamp 0-100.
 Clusters: FIXED taxonomy of 12 names only (see CLUSTER_TAXONOMY); every keyword gets exactly one. v2.1 widened the rule coverage (audiences/sectors, brands & platforms, list/directory phrasing, definitional phrases, plurals) after a real 'ai tools' export put 27% in 'Other' — same 12 names, 'Other' now ~2%.
"""
import asyncio, os, re, ssl, time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
PROXY = os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY') or None
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Keyword Research API", version="3.0.0")
# SECURITY: no CORS middleware at all. The frontend is same-origin in production
# (Vercel serves the SPA and /api from one origin) and local dev goes through the
# Vite proxy, so no cross-origin access is needed — browsers get no
# Access-Control-Allow-Origin back, and cross-origin reads are blocked by default.

# --- Abuse guard: per-IP in-memory rate limits + request-body size cap.
# Serverless caveat: on Vercel each function instance keeps its own counters, so
# this is best-effort throttling per instance, not a global quota (see README).
RL_WINDOW=60.0
RL_LIMITS={"/api/research":10,"/api/brief":20}  # requests per window per IP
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
        clen=request.headers.get("content-length")
        if clen and clen.isdigit() and int(clen)>MAX_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail":"Request body too large."})
        if not _rate_ok(_client_ip(request), request.url.path):
            return JSONResponse(status_code=429, content={"detail":"Too many requests — please wait a minute and try again."})
    return await call_next(request)

@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Generic message only — never leak exception text or tracebacks to clients.
    return JSONResponse(status_code=500, content={"detail":"Something went wrong. Please try again."})
UA={"User-Agent":"Mozilla/5.0 (KeywordResearchTool/1.0)"}
TIMEOUT=6.0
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

async def fetch_google(client,q,ds=None):
    params={"client":"firefox","q":q}
    if ds: params["ds"]=ds
    try:
        r=await client.get("https://suggestqueries.google.com/complete/search",params=params,headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
    except Exception:
        return []

async def fetch_bing(client,q):
    try:
        r=await client.get("https://api.bing.com/osjson.aspx",params={"query":q},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200 or not r.content: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
    except Exception:
        return []

async def fetch_ddg(client,q):
    try:
        r=await client.get("https://duckduckgo.com/ac/",params={"q":q,"type":"list"},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200: return []
        data=r.json()
        return data[1] if len(data)>1 and isinstance(data[1],list) else []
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
        else:
            res=await fetch_google(client,"ai tools")
        return bool(res)
    except Exception:
        return False

# --- v3: Google Trends daily RSS (US) + SoloBiz published-posts RSS. Both are
# parsed defensively, cached in memory for 30 minutes, and NEVER raise: a feed
# failure yields an empty list (trends panel hides; covered/internal-links off).
HT_NS="{https://trends.google.com/trending/rss}"
TRENDS_RSS_URL="https://trends.google.com/trending/rss"
SOLOBIZ_FEED_URL="https://solobizaitools.blogspot.com/feeds/posts/default"
CACHE_TTL=1800.0
_trends_cache={"at":0.0,"data":[]}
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

async def get_trends(client):
    now=time.time()
    if _trends_cache["data"] and now-_trends_cache["at"]<CACHE_TTL: return _trends_cache["data"]
    try:
        r=await client.get(TRENDS_RSS_URL,params={"geo":"US"},headers=UA,timeout=TIMEOUT)
        if r.status_code!=200 or len(r.content)>MAX_FEED_BYTES: return _trends_cache["data"]
        data=parse_trends(r.text)
    except Exception:
        return _trends_cache["data"]
    if data: _trends_cache.update({"at":now,"data":data})
    return _trends_cache["data"]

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
        g,y,b,d = await asyncio.gather(check_source(client,"google"), check_source(client,"youtube"), check_source(client,"bing"), check_source(client,"duckduckgo"))
    return {"sources":[
        {"name":"google","live":g,"note":"Google Suggest autocomplete"},
        {"name":"youtube","live":y,"note":"YouTube Suggest autocomplete"},
        {"name":"bing","live":b,"note":"Bing autocomplete (osjson)"},
        {"name":"duckduckgo","live":d,"note":"DuckDuckGo autocomplete"},
    ]}

@app.get("/api/trends")
async def trends():
    async with _new_client() as client:
        data=await get_trends(client)
    return {"trends":data}

@app.post("/api/research")
async def research(body: ResearchIn):
    seed=" ".join(body.seed.strip().split())
    if len(seed)<3: raise HTTPException(status_code=400, detail="Seed keyword must be at least 3 characters.")
    if len(seed)>100: raise HTTPException(status_code=400, detail="Seed keyword is too long (max 100 characters).")
    queries=build_queries(seed, deep=body.deep)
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
        # Google: all queries; YouTube: first 14; Bing + DuckDuckGo: first 8 each (graceful).
        # Normal (33 queries): 63 upstream max. Deep (73 queries): 103 upstream max.
        for q in queries: tasks.append(("google", fetch_google(client,q)))
        for q in queries[:14]: tasks.append(("youtube", fetch_google(client,q,ds="yt")))
        for q in queries[:8]: tasks.append(("bing", fetch_bing(client,q)))
        for q in queries[:8]: tasks.append(("duckduckgo", fetch_ddg(client,q)))
        gathered=await asyncio.gather(*[t[1] for t in tasks], return_exceptions=True)
        for (source,_), res in zip(tasks, gathered):
            if isinstance(res, list): add(res, source)
        posts=await get_posts(client)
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
    stats={"total":len(rows),"questions":sum(1 for r in rows if r["type"]=="question"),"avg_opportunity":round(sum(r["opportunity_score"] for r in rows)/len(rows),1) if rows else 0,"clusters":len(clusters),"sources_used":sorted(set(s for r in rows for s in r["sources"])),"covered":sum(1 for r in rows if r["covered_by"])}
    return {"seed":seed,"deep":body.deep,"keywords":rows,"stats":stats,"clusters":clusters,"note":"No fake volume — scores are estimates from free signals."}

@app.post("/api/brief")
async def brief(body: BriefIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    if len(kw)>100: raise HTTPException(status_code=400, detail="Keyword is too long (max 100 characters).")
    async with _new_client() as client:
        posts=await get_posts(client)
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
