"""Keyword Research Tool — FastAPI backend. $0 data only, NO fake volume.
Sources tested live 2026-12-06 from build VM:
 - Google Suggest (client=firefox): WORKED (200, suggestions)
 - YouTube Suggest (ds=yt): WORKED (200, suggestions, sparse)
 - Bing osjson: MIXED — urllib probe returned 204 empty, but via the app httpx client it returned suggestions in the live smoke test; handled gracefully either way, never crashes search.
Trend/Google Trends: omitted — no reliable lightweight $0 endpoint responded quickly; Opportunity Score uses documented heuristics only.
Heuristics (documented, estimates only):
 Difficulty 0-100: base by word count (1:85,2:70,3:55,4:40,5+:28), question -10, comparison -5, commercial head term (best/top/buy/price + short) +12, clamp 5-95.
 Opportunity 0-100: 0.65*(100-difficulty) + intent fit (Informational +18, Commercial +12, Transactional +2, Navigational -12) + long-tail bonus (wc>=4: +10) + question bonus +8, clamp 0-100.
"""
import asyncio, os, re, ssl
PROXY = os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY') or None
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="Keyword Research API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:4173","http://127.0.0.1:4173"], allow_methods=["*"], allow_headers=["*"])
UA={"User-Agent":"Mozilla/5.0 (KeywordResearchTool/1.0)"}
TIMEOUT=6.0
QUESTION_PREFIXES=["how","what","why","when","which","best","can","is"]
MODIFIERS=["best","free","top","tutorial","examples","checklist","guide","tips","vs","alternative","2026","for beginners"]
LETTERS=["a","b","c","e","f","g","h","m","p","s","t","w"]

def build_queries(seed):
    qs=[seed]
    qs += [f"{p} {seed}" for p in QUESTION_PREFIXES]
    qs += [f"{seed} {m}" for m in MODIFIERS]
    qs += [f"{seed} {l}" for l in LETTERS]
    # dedupe preserve order
    seen=set(); out=[]
    for q in qs:
        if q not in seen: seen.add(q); out.append(q)
    return out  # 33 queries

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

async def check_source(client,name):
    try:
        if name=="bing":
            res=await fetch_bing(client,"ai tools")
        elif name=="youtube":
            res=await fetch_google(client,"ai tools",ds="yt")
        else:
            res=await fetch_google(client,"ai tools")
        return bool(res)
    except Exception:
        return False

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

def difficulty(kw, typ, intent):
    wc=len(kw.split())
    base={1:85,2:70,3:55,4:40}.get(wc,28)
    d=base
    if typ=="question": d-=10
    if typ=="comparison": d-=5
    if typ=="commercial" and wc<=4: d+=12
    if intent=="Transactional": d+=5
    return max(5,min(95,d))

def opportunity(diff, typ, intent, wc):
    fit={"Informational":18,"Commercial":12,"Transactional":2,"Navigational":-12}.get(intent,0)
    score=0.65*(100-diff)+fit+(10 if wc>=4 else 0)+(8 if typ=="question" else 0)
    return max(0,min(100,round(score)))

STOP={"the","a","an","for","and","or","to","of","in","on","with","your","you"}
def cluster_for(kw, seed):
    low=kw.lower(); words=low.split()
    if low==seed.lower(): return "Core Topic"
    if words and words[0] in QUESTION_WORDS: return "Questions & How-To"
    if " vs " in f" {low} " or "alternative" in words: return "Comparisons"
    if "free" in words: return "Free"
    if "best" in words or "top" in words: return "Best / Top Picks"
    if "2026" in low or "2025" in low: return "Fresh / 2026"
    if "tutorial" in low or "guide" in low or "checklist" in low or "examples" in low or "tips" in low: return "Guides & Tutorials"
    if " for " in f" {low} ":
        tail=low.split(" for ",1)[1].strip()
        if tail: return "For " + tail.title()
    seed_words=set(seed.lower().split())
    extra=[w for w in low.split() if w not in seed_words and w not in STOP]
    if extra: return extra[0].title()
    return "Core Topic"

class ResearchIn(BaseModel):
    seed: str
class BriefIn(BaseModel):
    keyword: str
    related_questions: list[str] | None = None

@app.get("/api/health")
def health(): return {"ok":True,"service":"keyword-research"}

@app.get("/api/sources")
async def sources():
    async with httpx.AsyncClient(trust_env=False, proxy=PROXY, verify=ssl.create_default_context()) as client:
        g,y,b = await asyncio.gather(check_source(client,"google"), check_source(client,"youtube"), check_source(client,"bing"))
    return {"sources":[
        {"name":"google","live":g,"note":"Google Suggest autocomplete"},
        {"name":"youtube","live":y,"note":"YouTube Suggest autocomplete"},
        {"name":"bing","live":b,"note":"Bing autocomplete (osjson)"},
    ]}

@app.post("/api/research")
async def research(body: ResearchIn):
    seed=" ".join(body.seed.strip().split())
    if len(seed)<3: raise HTTPException(status_code=400, detail="Seed keyword must be at least 3 characters.")
    if len(seed)>100: raise HTTPException(status_code=400, detail="Seed keyword is too long (max 100 characters).")
    queries=build_queries(seed)
    results={}  # normalized -> {keyword, sources set}
    def add(items, source):
        for it in items:
            if not isinstance(it,str): continue
            kw=" ".join(it.strip().split())
            if len(kw)<3 or len(kw)>120: continue
            key=kw.lower()
            if key not in results: results[key]={"keyword":kw,"sources":set()}
            results[key]["sources"].add(source)
    async with httpx.AsyncClient(trust_env=False, proxy=PROXY, verify=ssl.create_default_context()) as client:
        tasks=[]
        # Google: all 33 queries; YouTube: first 14; Bing: first 8 (known-empty, graceful) = 55 upstream max
        for q in queries: tasks.append(("google", fetch_google(client,q)))
        for q in queries[:14]: tasks.append(("youtube", fetch_google(client,q,ds="yt")))
        for q in queries[:8]: tasks.append(("bing", fetch_bing(client,q)))
        gathered=await asyncio.gather(*[t[1] for t in tasks], return_exceptions=True)
        for (source,_), res in zip(tasks, gathered):
            if isinstance(res, list): add(res, source)
    add([seed],"google")
    rows=[]
    for key, item in results.items():
        kw=item["keyword"]; wc=len(kw.split())
        typ,intent=classify(kw,seed)
        diff=difficulty(kw,typ,intent)
        opp=opportunity(diff,typ,intent,wc)
        rows.append({"keyword":kw,"sources":sorted(item["sources"]),"type":typ,"intent":intent,"word_count":wc,"difficulty":diff,"opportunity_score":opp,"cluster":cluster_for(kw,seed)})
    rows.sort(key=lambda r:(-r["opportunity_score"], r["keyword"]))
    clusters=sorted(set(r["cluster"] for r in rows))
    stats={"total":len(rows),"questions":sum(1 for r in rows if r["type"]=="question"),"avg_opportunity":round(sum(r["opportunity_score"] for r in rows)/len(rows),1) if rows else 0,"clusters":len(clusters),"sources_used":sorted(set(s for r in rows for s in r["sources"]))}
    return {"seed":seed,"keywords":rows,"stats":stats,"clusters":clusters,"note":"No fake volume — scores are estimates from free signals."}

@app.post("/api/brief")
def brief(body: BriefIn):
    kw=" ".join(body.keyword.strip().split())
    if len(kw)<3: raise HTTPException(status_code=400, detail="Keyword must be at least 3 characters.")
    title_kw=kw[0].upper()+kw[1:] if kw else kw
    titles=[f"{title_kw}: A Practical Guide for 2026", f"{title_kw} — What Actually Works (With Examples)", f"How to Get Started With {title_kw} (Step-by-Step)"]
    meta=f"Learn about {kw}: what works, what to avoid, real examples and a simple checklist. A practical, no-hype guide for freelancers and small businesses."
    if len(meta)>155: meta=meta[:152].rsplit(" ",1)[0]+"..."
    faqs=[]
    for q in (body.related_questions or []):
        qq=" ".join(str(q).strip().split())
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
      "internal_link_note":"Link this post from/to related SoloBiz AI Tools posts on the same cluster (e.g. your AI tools roundups and how-to guides) using the keyword or a close variant as anchor text, and link out from this post to 2-3 existing SoloBiz posts so the cluster builds topical authority."}
