import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from fastapi.testclient import TestClient
try:
    import app as _m
except Exception:
    import index as _m
_a=_m.app
client=TestClient(_a)

def test_health():
    r=client.get("/api/health"); assert r.status_code==200 and r.json()["ok"] is True

def test_bad_input():
    assert client.post("/api/research", json={"seed":""}).status_code in (400,422)
    assert client.post("/api/research", json={"seed":"ab"}).status_code in (400,422)
    assert client.post("/api/research", json={}).status_code==422
    assert client.post("/api/brief", json={"keyword":"x"}).status_code in (400,422)

def test_research_shape_and_reconcile(monkeypatch=None):
    r=client.post("/api/research", json={"seed":"ai tools for freelancers"})
    assert r.status_code==200
    d=r.json(); rows=d["keywords"]; s=d["stats"]
    assert s["total"]==len(rows)
    assert s["questions"]==sum(1 for x in rows if x["type"]=="question")
    assert s["clusters"]==len(set(x["cluster"] for x in rows))
    if rows: assert abs(s["avg_opportunity"]-round(sum(x["opportunity_score"] for x in rows)/len(rows),1))<0.11
    for x in rows:
        assert 0<=x["opportunity_score"]<=100 and 0<=x["difficulty"]<=100
        assert 0<=x["relevance_score"]<=100
        assert x["cluster"] in _m.CLUSTER_TAXONOMY
        assert x["word_count"]==len(x["keyword"].split())
        assert x["intent"] in ("Informational","Commercial","Transactional","Navigational")
        assert x["sources"]
    assert s["clusters"]<=14

def _score(kw, seed="chatgpt", sources=("google",)):
    typ,intent=_m.classify(kw,seed)
    n=len(sources)
    diff=_m.difficulty(kw,typ,intent,n,seed,None)
    rel=_m.relevance(kw,seed,typ,intent,n,None)
    return diff, rel, _m.opportunity(diff,typ,intent,len(kw.split()),rel)

def test_v2_question_difficulty_varies():
    # v1 flaw: every question had difficulty 18. v2 must spread questions widely.
    qs=["can chatgpt write code","how chatgpt works","what chatgpt plus costs in 2026",
        "is chatgpt better than gemini for writing long business reports","can chatgpt help",
        "how to use chatgpt for seo content briefs and marketing plans","is chatgpt free",
        "which chatgpt model is best for coding","what is chatgpt","how chatgpt makes money from subscriptions"]
    vals={_score(q)[0] for q in qs}
    assert len(vals)>=5, vals

def test_v2_relevance_junk_below_good():
    junk=["can chatgpt call the police","can chatgpt win the ucl","can chatgpt win the world cup",
          "can chatgpt make a roblox game","what chatgpt 1 year free give malta"]
    good=["is chatgpt plus worth it 2026","chatgpt vs claude vs gemini",
          "best chatgpt prompts for business","chatgpt free vs paid"]
    junk_opp=[_score(k)[2] for k in junk]; good_opp=[_score(k)[2] for k in good]
    assert max(junk_opp) < min(good_opp), (junk_opp, good_opp)

def test_v2_seed_category_guard():
    # A keyword in the seed's own category must not be punished as off-topic.
    in_cat=_score("best football boots for winter matches", seed="football")[1]
    off_cat=_score("best football boots for winter matches", seed="chatgpt")[1]
    assert in_cat > off_cat

def test_v2_clusters_fixed_taxonomy():
    samples=["chatgpt","how chatgpt works","chatgpt vs gemini","best chatgpt prompts","chatgpt pricing plans",
             "chatgpt free alternative","chatgpt tutorial guide","chatgpt for business marketing","chatgpt image model",
             "chatgpt download for windows","chatgpt news 2026 update","chatgpt zqx wobble"]
    for kw in samples:
        assert _m.cluster_for(kw,"chatgpt") in _m.CLUSTER_TAXONOMY, kw
    assert len(_m.CLUSTER_TAXONOMY)<=14

def test_v21_language_penalty():
    # v2.1: a non-English language the seed does not name costs heavy relevance.
    plain=_score("ai tools tutorial for beginners", seed="ai tools")[1]
    hindi=_score("ai tools tutorial for beginners in hindi", seed="ai tools")[1]
    assert plain-hindi>=30, (plain,hindi)
    for lang in ["urdu","spanish","bangla","arabic","korean"]:
        rel=_score(f"ai tools tutorial in {lang}", seed="ai tools")[1]
        assert rel<plain, (lang,rel,plain)

def test_v21_language_seed_guard():
    # Seed naming the language itself must NOT be penalised for it.
    guarded=_score("ai tools tutorial in hindi", seed="ai tools in hindi")[1]
    unguarded=_score("ai tools tutorial in hindi", seed="ai tools")[1]
    assert guarded>unguarded+20, (guarded,unguarded)

def test_v21_clusters_wider_coverage():
    # Real 'Other' residents from the v2 'ai tools' export must now land in the taxonomy buckets.
    cases={
        "ai tools list pdf":"Best & Top Picks",
        "ai tools list website":"Best & Top Picks",
        "ai tools directory":"Best & Top Picks",
        "ai tools for students":"Business & Work",
        "ai tools for teachers":"Business & Work",
        "ai tools in healthcare":"Business & Work",
        "ai tools similar to chatgpt":"Comparisons",
        "ai tools like chatgpt":"Comparisons",
        "ai tools comparison chart":"Comparisons",
        "ai tools black friday deals":"Pricing & Plans",
        "ai tools with student discounts":"Pricing & Plans",
        "ai tools meaning":"Guides & Tutorials",
        "ai tools explained":"Guides & Tutorials",
        "ai tools chatgpt":"Models & Features",
        "ai tools by google":"Models & Features",
        "ai tools except chatgpt":"Free & Alternatives",
        "chatgpt tips":"Guides & Tutorials",
        "chatgpt gift card":"Pricing & Plans",
        "chatgpt 5":"Models & Features",
        "chatgpt chrome extension":"Models & Features",
        "chatgpt error in message stream":"Downloads & Access",
    }
    for kw, want in cases.items():
        got=_m.cluster_for(kw,"ai tools")
        assert got==want, (kw,got,want)
    assert len(_m.CLUSTER_TAXONOMY)<=14

def test_brief():
    r=client.post("/api/brief", json={"keyword":"ai tools for freelancers","related_questions":["how ai tools for freelancers work"]})
    assert r.status_code==200; d=r.json()
    assert len(d["meta_description"])<=155
    assert len(d["titles"])>=3 and 6<=len(d["outline"])<=8 and len(d["faqs"])>=3

# ---------------- v3 tests (all network mocked) ----------------
import asyncio

class _Resp:
    def __init__(self, code=200, data=None, text=""):
        self.status_code=code; self._data=data; self.text=text; self.content=b"x" if text else b""
    def json(self): return self._data
class _StubClient:
    def __init__(self, resp): self._resp=resp
    async def get(self, url, **kw): return self._resp

SAMPLE_POSTS=[
    {"title":"ChatGPT vs Claude vs Gemini: Which AI Assistant Should a Small Business Pay For in 2026?",
     "url":"https://solobizaitools.blogspot.com/2026/12/chatgpt-vs-claude-vs-gemini.html"},
    {"title":"Best Free AI Tools for Freelancers in 2026 (Tested in Real Work)",
     "url":"https://solobizaitools.blogspot.com/2026/12/best-free-ai-tools-for-freelancers.html"},
    {"title":"Best Free CRM Tools for Small Businesses in 2026 (Honest Limits)",
     "url":"https://solobizaitools.blogspot.com/2026/12/best-free-crm-tools.html"},
]
SAMPLE_RSS="""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:ht="https://trends.google.com/trending/rss"><channel>
<item><title>ChatGPT vs Claude vs Gemini: Which AI Assistant Should a Small Business Pay For in 2026?</title><link>https://solobizaitools.blogspot.com/2026/12/chatgpt-vs-claude-vs-gemini.html</link></item>
<item><title>Best Free AI Tools for Freelancers in 2026 (Tested in Real Work)</title><link>https://solobizaitools.blogspot.com/2026/12/best-free-ai-tools-for-freelancers.html</link></item>
</channel></rss>"""
SAMPLE_TRENDS_RSS="""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:ht="https://trends.google.com/trending/rss"><channel>
<item><title>alpha topic</title><ht:approx_traffic>2000+</ht:approx_traffic><link>https://trends.google.com/trending/rss?geo=US</link></item>
<item><title>beta topic</title><ht:approx_traffic>500+</ht:approx_traffic><link>https://trends.google.com/trending/rss?geo=US</link></item>
<item><title></title><ht:approx_traffic>100+</ht:approx_traffic><link>x</link></item>
</channel></rss>"""

def test_v3_ddg_fetch_parse_and_graceful():
    ok=_StubClient(_Resp(200, ["ai tools", ["ai tools free", "ai tools list"]]))
    assert asyncio.run(_m.fetch_ddg(ok, "ai tools"))==["ai tools free", "ai tools list"]
    bad=_StubClient(_Resp(503, None))
    assert asyncio.run(_m.fetch_ddg(bad, "ai tools"))==[]
    class _Boom:
        async def get(self, url, **kw): raise RuntimeError("network down")
    assert asyncio.run(_m.fetch_ddg(_Boom(), "ai tools"))==[]

def test_v3_sources_include_duckduckgo(monkeypatch):
    async def fake_check(client, name): return True
    monkeypatch.setattr(_m, "check_source", fake_check)
    r=client.get("/api/sources"); assert r.status_code==200
    names=[s["name"] for s in r.json()["sources"]]
    # v4: amazon + wikipedia joined the original four (incl. duckduckgo);
    # v5: reddit joined as the 7th source.
    assert names==["google","youtube","bing","duckduckgo","amazon","wikipedia","reddit"], names

def test_v3_deep_flag_and_queries(monkeypatch):
    assert len(_m.build_queries("ai tools", deep=True))>len(_m.build_queries("ai tools"))
    assert len(_m.build_queries("ai tools", deep=True))==73
    assert len(_m.build_queries("ai tools"))==33
    async def no_google(client, q, ds=None, **kw): return []
    async def no_bing(client, q, **kw): return []
    async def no_ddg(client, q, **kw): return []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", no_google)
    monkeypatch.setattr(_m, "fetch_bing", no_bing)
    monkeypatch.setattr(_m, "fetch_ddg", no_ddg)
    monkeypatch.setattr(_m, "fetch_amazon", no_bing)
    monkeypatch.setattr(_m, "fetch_wikipedia", no_ddg)
    monkeypatch.setattr(_m, "fetch_reddit", no_ddg)
    monkeypatch.setattr(_m, "get_inventory", no_posts)
    r=client.post("/api/research", json={"seed":"ai tools","deep":True})
    assert r.status_code==200 and r.json()["deep"] is True
    r2=client.post("/api/research", json={"seed":"ai tools"})
    assert r2.status_code==200 and r2.json()["deep"] is False

def test_v3_trends_parse():
    out=_m.parse_trends(SAMPLE_TRENDS_RSS)
    assert len(out)==2  # empty-title item skipped
    assert out[0]=={"title":"alpha topic","approx_traffic":"2000+","link":"https://trends.google.com/trending/rss?geo=US"}
    assert _m.parse_trends("not xml at all")==[]

def test_v3_trends_endpoint_mocked(monkeypatch):
    async def fake_trends(client, geo="US"): return _m.parse_trends(SAMPLE_TRENDS_RSS)
    monkeypatch.setattr(_m, "get_trends", fake_trends)
    r=client.get("/api/trends"); assert r.status_code==200
    assert len(r.json()["trends"])==2

def test_v53_trends_endpoint_default_us_and_geo(monkeypatch):
    seen=[]
    async def fake_trends(client, geo="US"):
        seen.append(geo); return _m.parse_trends(SAMPLE_TRENDS_RSS)
    monkeypatch.setattr(_m, "get_trends", fake_trends)
    r=client.get("/api/trends"); assert r.status_code==200
    d=r.json(); assert d["geo"]=="US" and d["available"] is True and len(d["trends"])==2
    r=client.get("/api/trends", params={"geo":"pk"}); assert r.status_code==200
    assert r.json()["geo"]=="PK"  # lowercase input normalised
    assert seen==["US","PK"]  # no param defaults to US; geo passed through

def test_v53_trends_unknown_geo_400():
    r=client.get("/api/trends", params={"geo":"XX"})
    assert r.status_code==400 and "Unknown country" in r.json()["detail"]
    assert client.get("/api/trends", params={"geo":"France"}).status_code==400

def test_v53_trends_geo_reaches_upstream_url():
    # Every allowed geo is sent to the Google Trends RSS as ?geo=<CODE>.
    class Rec:
        def __init__(self): self.calls=[]
        async def get(self, url, **kw):
            self.calls.append((url, kw.get("params") or {}))
            return _Resp(200, text=SAMPLE_TRENDS_RSS)
    for code in ["US","GB","PK","IN","AE","CA","AU"]:
        _m._trends_cache.clear()
        rec=Rec()
        out=asyncio.run(_m.get_trends(rec, code))
        assert len(out)==2
        assert rec.calls and rec.calls[0][0]==_m.TRENDS_RSS_URL
        assert rec.calls[0][1].get("geo")==code, (code, rec.calls)

def test_v53_trends_cache_is_per_geo():
    class Rec:
        def __init__(self): self.calls=[]
        async def get(self, url, **kw):
            geo=(kw.get("params") or {}).get("geo")
            self.calls.append(geo)
            return _Resp(200, text=SAMPLE_TRENDS_RSS.replace("alpha topic", f"{geo} alpha"))
    _m._trends_cache.clear()
    rec=Rec()
    pk1=asyncio.run(_m.get_trends(rec, "PK"))
    pk2=asyncio.run(_m.get_trends(rec, "PK"))  # fresh cache hit: no 2nd fetch
    assert rec.calls==["PK"]
    assert pk1==pk2 and pk1[0]["title"]=="PK alpha"
    in1=asyncio.run(_m.get_trends(rec, "IN"))  # another geo: its own entry
    assert rec.calls==["PK","IN"]
    assert in1[0]["title"]=="IN alpha" and in1!=pk1

def test_v53_trends_upstream_failure_failsoft(monkeypatch):
    # Upstream failure -> HTTP 200 {"trends": [], "available": false}, no 500.
    class Boom:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw): raise RuntimeError("network down")
    _m._trends_cache.clear()
    monkeypatch.setattr(_m, "_new_client", lambda: Boom())
    r=client.get("/api/trends", params={"geo":"PK"})
    assert r.status_code==200
    d=r.json(); assert d["trends"]==[] and d["available"] is False and d["geo"]=="PK"
    # get_trends itself never raises: exception and HTTP 500 both yield [].
    _m._trends_cache.clear()
    assert asyncio.run(_m.get_trends(Boom(), "AE"))==[]
    assert asyncio.run(_m.get_trends(_StubClient(_Resp(500, text="err")), "AE"))==[]

def test_v3_covered_match_positive_and_negative():
    hit=_m.covered_for("chatgpt vs claude vs gemini", SAMPLE_POSTS)
    assert hit is not None and hit["url"]==SAMPLE_POSTS[0]["url"]
    hit2=_m.covered_for("ai tools for freelancers", SAMPLE_POSTS)
    assert hit2 is not None and hit2["url"]==SAMPLE_POSTS[1]["url"]
    # unrelated / off-topic keywords must NOT match
    assert _m.covered_for("ai tools for stock trading", SAMPLE_POSTS) is None
    assert _m.covered_for("best pizza ovens for home", SAMPLE_POSTS) is None
    assert _m.covered_for("chatgpt", SAMPLE_POSTS) is None  # bare head term: <2 content tokens guard
    posts=_m.parse_posts(SAMPLE_RSS)
    assert len(posts)==2 and posts[0]["url"].endswith("chatgpt-vs-claude-vs-gemini.html")

def test_v3_research_covered_by_mocked(monkeypatch):
    async def fake_google(client, q, ds=None, **kw):
        return ["chatgpt vs claude vs gemini"] if q=="chatgpt" and ds is None else []
    async def no_other(client, q, **kw): return []
    async def fake_posts(client): return list(SAMPLE_POSTS)
    monkeypatch.setattr(_m, "fetch_google", fake_google)
    monkeypatch.setattr(_m, "fetch_bing", no_other)
    monkeypatch.setattr(_m, "fetch_ddg", no_other)
    monkeypatch.setattr(_m, "fetch_amazon", no_other)
    monkeypatch.setattr(_m, "fetch_wikipedia", no_other)
    monkeypatch.setattr(_m, "fetch_reddit", no_other)
    monkeypatch.setattr(_m, "get_inventory", fake_posts)
    r=client.post("/api/research", json={"seed":"chatgpt"})
    assert r.status_code==200
    rows={x["keyword"]:x for x in r.json()["keywords"]}
    row=rows.get("chatgpt vs claude vs gemini")
    assert row is not None and row["covered_by"] is not None
    assert row["covered_by"]["url"]==SAMPLE_POSTS[0]["url"]
    assert r.json()["stats"]["covered"]>=1

def test_v3_brief_internal_links_mocked(monkeypatch):
    async def fake_posts(client): return list(SAMPLE_POSTS)
    monkeypatch.setattr(_m, "get_inventory", fake_posts)
    r=client.post("/api/brief", json={"keyword":"chatgpt vs claude vs gemini"})
    assert r.status_code==200; d=r.json()
    assert "internal_links" in d and len(d["internal_links"])>=1
    top=d["internal_links"][0]
    assert top["url"]==SAMPLE_POSTS[0]["url"] and "ChatGPT vs Claude" in top["title"]
    for link in d["internal_links"]:
        assert set(link.keys())=={"title","url"} and link["url"].startswith("https://solobizaitools.blogspot.com/")
    r2=client.post("/api/brief", json={"keyword":"best pizza ovens for home"})
    assert r2.json()["internal_links"]==[]

# ---------------- security hardening tests ----------------
MALICIOUS_RSS="""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title>Good Post About AI Tools</title><link>https://solobizaitools.blogspot.com/2026/12/good-post.html</link></item>
<item><title>JS Scheme Post</title><link>javascript:alert(1)</link></item>
<item><title>Evil Host Post</title><link>https://evil.example.com/phish</link></item>
<item><title>Lookalike Host Post</title><link>https://solobizaitools.blogspot.com.evil.example.com/x</link></item>
<item><title>HTTP Downgrade Post</title><link>http://solobizaitools.blogspot.com/2026/12/x.html</link></item>
<item><title>&lt;script&gt;alert(1)&lt;/script&gt; AI Tools Guide</title><link>https://solobizaitools.blogspot.com/2026/12/html-title.html</link></item>
<item><title>Protocol Relative</title><link>//solobizaitools.blogspot.com/x</link></item>
</channel></rss>"""

def test_sec_feed_url_sanitisation():
    posts=_m.parse_posts(MALICIOUS_RSS)
    urls=[p["url"] for p in posts]
    # Only https URLs on the exact SoloBiz host survive — javascript:, evil host,
    # lookalike subdomain, http downgrade and protocol-relative are all dropped.
    assert urls==["https://solobizaitools.blogspot.com/2026/12/good-post.html",
                  "https://solobizaitools.blogspot.com/2026/12/html-title.html"], urls
    for p in posts:
        assert p["url"].startswith("https://solobizaitools.blogspot.com/")
    # HTML in a title is kept as inert plain text (React escapes on render), never markup.
    html_post=[p for p in posts if "html-title" in p["url"]][0]
    assert "<script>alert(1)</script>" in html_post["title"]
    # covered/internal links can therefore only ever point at the real blog.
    hit=_m.covered_for("good post about ai tools", posts)
    assert hit is not None and hit["url"].startswith("https://solobizaitools.blogspot.com/")
    for link in _m.internal_links_for("good post about ai tools", posts):
        assert link["url"].startswith("https://solobizaitools.blogspot.com/")

def test_sec_feed_xxe_and_size_guards():
    xxe="""<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<rss version="2.0"><channel><item><title>&xxe;</title><link>https://solobizaitools.blogspot.com/a</link></item></channel></rss>"""
    assert _m.parse_posts(xxe)==[]
    laughs="""<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lollollollollollollollollol">]>
<rss version="2.0"><channel><item><title>&lol;</title><link>https://solobizaitools.blogspot.com/a</link></item></channel></rss>"""
    assert _m.parse_posts(laughs)==[]
    assert _m.parse_trends(xxe)==[]
    assert _m.parse_posts("x"*(1_000_001))==[]  # oversized payload rejected
    many="<rss version='2.0'><channel>"+ "".join(
        f"<item><title>Post Number {i} About AI Tools</title><link>https://solobizaitools.blogspot.com/p{i}</link></item>" for i in range(500))+"</channel></rss>"
    assert len(_m.parse_posts(many))<=200  # item cap

def test_sec_cors_no_wildcard():
    r=client.get("/api/health", headers={"Origin":"https://evil.example.com"})
    assert r.status_code==200
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers.keys()}
    r2=client.options("/api/research", headers={"Origin":"https://evil.example.com","Access-Control-Request-Method":"POST"})
    assert "access-control-allow-origin" not in {k.lower() for k in r2.headers.keys()}

def test_sec_oversized_inputs():
    assert client.post("/api/research", json={"seed":"a"*101}).status_code in (400,422)
    assert client.post("/api/brief", json={"keyword":"a"*101}).status_code in (400,422)
    big=client.post("/api/research", content=b'{"seed":"' + b"a"*20000 + b'"}', headers={"Content-Type":"application/json"})
    assert big.status_code==413, big.status_code

def test_sec_rate_limit_429(monkeypatch):
    async def no_google(client, q, ds=None, **kw): return []
    async def no_other(client, q, **kw): return []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", no_google)
    monkeypatch.setattr(_m, "fetch_bing", no_other)
    monkeypatch.setattr(_m, "fetch_ddg", no_other)
    monkeypatch.setattr(_m, "fetch_amazon", no_other)
    monkeypatch.setattr(_m, "fetch_wikipedia", no_other)
    monkeypatch.setattr(_m, "fetch_reddit", no_other)
    monkeypatch.setattr(_m, "get_inventory", no_posts)
    _m._rl_hits.clear()
    hdr={"X-Forwarded-For":"203.0.113.99"}
    codes=[client.post("/api/research", json={"seed":"ai tools"}, headers=hdr).status_code for _ in range(12)]
    assert codes[:10]==[200]*10, codes
    assert codes[10]==429 and codes[11]==429, codes
    r=client.post("/api/research", json={"seed":"ai tools"}, headers=hdr)
    assert "wait" in r.json()["detail"].lower()
    # a different IP is unaffected
    assert client.post("/api/research", json={"seed":"ai tools"}, headers={"X-Forwarded-For":"203.0.113.100"}).status_code==200
    _m._rl_hits.clear()

def test_sec_generic_error_shape():
    r=client.post("/api/research", content=b"{not valid json", headers={"Content-Type":"application/json"})
    assert r.status_code==422
    body=r.text.lower()
    assert "traceback" not in body and "exception" not in body
    r2=client.get("/api/does-not-exist")
    assert r2.status_code==404 and "traceback" not in r2.text.lower()

# ---------------- v4 tests (all network mocked) ----------------
import base64 as _b64

def _bing_url(real):
    return "https://www.bing.com/ck/a?!&&p=xx&u=a1" + _b64.urlsafe_b64encode(real.encode()).decode().rstrip("=")

def _bing_fixture(pairs, count_text=None):
    blocks=""
    for title, url in pairs:
        blocks += ('<li class="b_algo" data-id iid="SERP.1"><h2><a target="_blank" href="'
                   + _bing_url(url) + '">' + title + '</a></h2>'
                   '<div class="b_caption"><p>snippet</p></div></li>')
    cnt = f'<span class="sb_count">{count_text}</span>' if count_text else ""
    return f"<html><body>{cnt}<ol id='b_results'>{blocks}</ol></body></html>"

BIG_FIXTURE=_bing_fixture([
    ("AI Tools - Wikipedia", "https://en.wikipedia.org/wiki/AI_tools"),
    ("AI Tools - YouTube", "https://www.youtube.com/results?search_query=ai+tools"),
    ("Best AI Tools | Amazon.com", "https://www.amazon.com/s?k=ai+tools"),
    ("AI tools discussion - Reddit", "https://www.reddit.com/r/ai_tools"),
    ("AI Tools Guide - Forbes", "https://www.forbes.com/ai-tools"),
    ("AI Tools - Quora", "https://www.quora.com/topic/AI-Tools"),
    ("AI tools | Microsoft", "https://www.microsoft.com/en-us/ai/tools"),
    ("AI Tools - LinkedIn", "https://www.linkedin.com/pulse/ai-tools"),
    ("AI Tools News - BBC", "https://www.bbc.com/news/ai-tools"),
    ("AI Tools - Wikipedia mirror", "https://en.wikipedia.org/wiki/Artificial_intelligence"),
], count_text="234,000 results")
WEAK_FIXTURE=_bing_fixture([
    ("my weekend project notes", "https://tinysite-one.example.com/notes"),
    ("random thoughts", "https://smallblog-two.example.org/post/3"),
    ("a page about stuff", "https://quiet-corner.example.net/a"),
    ("untitled document", "https://old-forum.example.com/thread/9"),
    ("misc links", "https://tinywiki.example.org/links"),
])
DDG_FIXTURE="""<html><body><div class="results">
<div class="result"><h2 class="result__title"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample-blog.com%2Fai-tools-guide&amp;rut=abc">AI Tools Guide for Beginners</a></h2></div>
<div class="result"><h2 class="result__title"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FAI_tools&amp;rut=def">AI Tools - Wikipedia</a></h2></div>
</div></body></html>"""

def test_v4_serp_bing_parse_and_difficulty_bands():
    results,count=_m.parse_bing_serp(BIG_FIXTURE)
    assert len(results)==10 and count==234000
    assert results[0]["domain"]=="en.wikipedia.org" and results[0]["position"]==1
    assert results[0]["url"].startswith("https://en.wikipedia.org/")
    big,tm,distinct=_m.serp_signals(results,"ai tools")
    assert big>=8 and tm>=5
    d_big=_m.serp_difficulty(results,"ai tools")
    weak,_=_m.parse_bing_serp(WEAK_FIXTURE)
    assert len(weak)==5
    d_weak=_m.serp_difficulty(weak,"ai tools")
    assert d_big is not None and d_weak is not None
    assert d_big>=75, d_big
    assert d_weak<=45, d_weak
    assert d_big>d_weak+25

def test_v4_serp_ddg_parse():
    results,count=_m.parse_ddg_serp(DDG_FIXTURE)
    assert count is None
    assert len(results)==2
    assert results[0]["domain"]=="example-blog.com" and results[0]["url"]=="https://example-blog.com/ai-tools-guide"
    assert results[1]["domain"]=="en.wikipedia.org"
    # subdomain of a big-authority domain still counts as big in the signals
    big,_,_=_m.serp_signals(results, "ai tools")
    assert big==1

def test_v4_serp_fail_soft_and_endpoint(monkeypatch):
    class _FailResp:
        status_code=503; content=b""; text=""
    class _FailClient:
        async def get(self, url, **kw): return _FailResp()
    out=asyncio.run(_m.fetch_serp(_FailClient(), "ai tools"))
    assert out["available"] is False and "reason" in out
    async def fake_serp(client, kw):
        return {"keyword":kw,"available":True,"engine":"bing","results":[],"result_count":None,
                "big_domain_count":0,"title_match_count":0,"serp_difficulty":40,"note":"x"}
    monkeypatch.setattr(_m, "fetch_serp", fake_serp)
    _m._serp_cache.clear()
    r=client.post("/api/serp", json={"keyword":"ai tools"})
    assert r.status_code==200 and r.json()["available"] is True
    assert client.post("/api/serp", json={"keyword":"ab"}).status_code in (400,422)
    assert client.post("/api/serp", json={"keyword":"a"*101}).status_code in (400,422)

def test_v4_serp_rate_limit(monkeypatch):
    async def fake_serp(client, kw):
        return {"keyword":kw,"available":False,"reason":"mocked"}
    monkeypatch.setattr(_m, "fetch_serp", fake_serp)
    _m._rl_hits.clear(); _m._serp_cache.clear()
    hdr={"X-Forwarded-For":"203.0.113.77"}
    codes=[client.post("/api/serp", json={"keyword":"ai tools"}, headers=hdr).status_code for _ in range(21)]
    assert codes[:20]==[200]*20, codes
    assert codes[20]==429, codes
    _m._rl_hits.clear()

def test_v4_interest_parse_and_stats():
    payload=")]}',\n" + '{"default":{"timelineData":[{"value":[10,20]},{"value":[50,40]},{"value":[90,60]}]}}'
    matrix=_m.parse_trends_series(payload)
    assert matrix==[[10,20],[50,40],[90,60]]
    stats=_m._interest_stats([10,50,90])
    assert stats["latest"]==90 and stats["direction"]=="rising" and stats["average"]==50.0
    assert _m._interest_stats([90,50,10])["direction"]=="falling"
    assert _m._interest_stats([50,52,49])["direction"]=="flat"
    assert _m.parse_trends_series("not json")==None
    assert _m.parse_trends_series("")==None

def test_v4_interest_fail_soft_429(monkeypatch):
    class _R429:
        status_code=429; text="Too Many Requests"; content=b"x"
    class _C429:
        def get(self, url, **kw): return _R429()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(_m, "_new_sync_client", lambda: _C429())
    assert _m._fetch_interest_sync(["ai tools"], "US") is None
    # the async thread-isolated wrapper surfaces the same failure as None
    assert asyncio.run(_m.fetch_interest(["ai tools"], "US")) is None
    async def no_interest(kws, geo): return None
    monkeypatch.setattr(_m, "fetch_interest", no_interest)
    _m._interest_cache.clear()
    r=client.post("/api/interest", json={"keywords":["ai tools","chatgpt"]})
    assert r.status_code==200
    d=r.json(); assert d["available"] is False
    assert d["results"]["ai tools"]=={"available":False}
    assert client.post("/api/interest", json={"keywords":["a","b","c","d","e","f"]}).status_code in (400,422)
    assert client.post("/api/interest", json={"keywords":[]}).status_code in (400,422)

def test_v4_interest_hanging_transport_fails_fast(monkeypatch):
    # Simulates the live Vercel hang: the Trends transport stalls inside the
    # (sync, in-thread) explore call instead of answering. The endpoint's
    # deadline is enforced from the event loop against the worker thread, so
    # it must still return available:false fast and never start widgetdata;
    # the failure is then cached briefly so a repeat click burns no second
    # upstream call. The hanging get blocks on an Event (not a 30s sleep) so
    # the test can release the abandoned thread instead of stalling exit.
    import threading as _threading, time as _time
    calls=[]; release=_threading.Event()
    class _Hang:
        def get(self, url, **kw):
            calls.append(url)
            release.wait(30)
            raise RuntimeError("released")
    class _HangClient:
        def __enter__(self): return _Hang()
        def __exit__(self, *a): return False
    monkeypatch.setattr(_m, "INTEREST_DEADLINE", 0.3)
    monkeypatch.setattr(_m, "_new_sync_client", lambda: _HangClient())
    _m._interest_cache.clear(); _m._rl_hits.clear()
    # The endpoint answers at the 0.3s deadline, but TestClient's per-request
    # portal shuts its loop down with shutdown_default_executor, which joins
    # the abandoned worker thread — so release that thread via a timer, or
    # the harness (not the app) would hold the response until it wakes. The
    # sharp end-to-end timing proof lives in the blackhole test below, which
    # bypasses the portal entirely.
    _threading.Timer(2.0, release.set).start()
    try:
        t0=_time.monotonic()
        r=client.post("/api/interest", json={"keywords":["hanging kw one","hanging kw two"]})
        elapsed=_time.monotonic()-t0
        assert r.status_code==200 and r.json()["available"] is False
        assert r.json()["results"]["hanging kw one"]=={"available":False}
        assert elapsed<5, elapsed
        assert len(calls)==1, calls  # explore only — widgetdata never started
        t0=_time.monotonic()
        r2=client.post("/api/interest", json={"keywords":["hanging kw one","hanging kw two"]})
        assert r2.status_code==200 and r2.json()["available"] is False
        assert _time.monotonic()-t0<2  # served from the brief failure cache
        assert len(calls)==1, calls  # no second upstream burn
    finally:
        release.set(); _m._rl_hits.clear()

def test_v4_interest_blackhole_real_transport(monkeypatch):
    # REAL transport against a REAL blackhole — no fake client at all. A
    # local TCP server accepts the connection and never sends a single byte,
    # so the sync flow's TLS handshake stalls mid-flight (the peer never
    # answers the ClientHello). The transport's own timeouts are additionally
    # neutralised (60s), so the ONLY thing that can return the endpoint at
    # the monkeypatched 1s deadline is the thread isolation: the event loop
    # abandons the parked worker thread and answers available:false itself.
    # The request is driven through httpx.ASGITransport on a hand-managed
    # loop, NOT TestClient: TestClient's per-request portal exits via
    # asyncio.run, whose shutdown_default_executor joins the abandoned
    # worker thread and would mask the app's true response time (verified
    # during development: the ASGI app sent the full response at ~1.0s
    # while TestClient delivered it only when the blackhole let go).
    import asyncio as _asyncio, socket as _socket, threading as _threading, time as _time
    srv=_socket.socket(); srv.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0)); srv.listen(4); port=srv.getsockname()[1]
    stop=_threading.Event(); accepted=[]
    def serve():
        srv.settimeout(0.25)
        while not stop.is_set():
            try:
                conn, _addr=srv.accept(); accepted.append(conn)
                stop.wait(30); conn.close()  # hold open, send nothing, until test ends
            except Exception:
                pass
    _threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(_m, "TRENDS_EXPLORE_URL", f"https://127.0.0.1:{port}/trends/api/explore")
    monkeypatch.setattr(_m, "PROXY", None)  # never route the blackhole via an env proxy
    monkeypatch.setattr(_m, "_interest_call_timeout", lambda remaining: _m.httpx.Timeout(60.0))
    monkeypatch.setattr(_m, "INTEREST_DEADLINE", 1.0)
    _m._interest_cache.clear(); _m._rl_hits.clear()
    async def do_post():
        transport=_m.httpx.ASGITransport(app=_m.app)
        async with _m.httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await c.post("/api/interest", json={"keywords":["blackhole kw"]})
    loop=_asyncio.new_event_loop()  # deliberately never closed: closing joins the executor
    try:
        t0=_time.monotonic()
        r=loop.run_until_complete(do_post())
        elapsed=_time.monotonic()-t0
        assert r.status_code==200 and r.json()["available"] is False
        assert r.json()["results"]["blackhole kw"]=={"available":False}
        assert accepted, "request never reached the blackhole server"
        assert elapsed<2.5, elapsed  # ~2x the 1s deadline — not the transport's 60s
    finally:
        stop.set(); srv.close(); _m._rl_hits.clear()

def test_v4_on_vercel_env_detection(monkeypatch):
    # The helper reads the environment live: Vercel sets VERCEL=1 (and
    # VERCEL_ENV) in every function environment; a plain local run has
    # neither and must read as not-on-Vercel.
    monkeypatch.delenv("VERCEL", raising=False); monkeypatch.delenv("VERCEL_ENV", raising=False)
    assert _m._on_vercel() is False
    monkeypatch.setenv("VERCEL", "1")
    assert _m._on_vercel() is True
    monkeypatch.delenv("VERCEL"); monkeypatch.setenv("VERCEL_ENV", "production")
    assert _m._on_vercel() is True

def test_v4_interest_vercel_short_circuit(monkeypatch):
    # On Vercel the endpoint answers instantly with ZERO upstream calls:
    # Trends' data endpoints tarpit Vercel's egress in a phase no in-app
    # timeout survived live (POST never responded there under either
    # timeout architecture). Both layers of the live flow are tripwired —
    # any call records itself, and the async wrapper also raises, which
    # would surface as a 500 instead of the expected clean 200.
    import time as _time
    calls=[]
    def tripwire_sync(*a, **kw):
        calls.append("sync"); raise AssertionError("upstream flow called on Vercel")
    async def tripwire_async(*a, **kw):
        calls.append("async"); raise AssertionError("upstream flow called on Vercel")
    monkeypatch.setattr(_m, "_fetch_interest_sync", tripwire_sync)
    monkeypatch.setattr(_m, "fetch_interest", tripwire_async)
    monkeypatch.setattr(_m, "_on_vercel", lambda: True)
    _m._interest_cache.clear(); _m._rl_hits.clear()
    t0=_time.monotonic()
    r=client.post("/api/interest", json={"keywords":["vercel kw one","vercel kw two"]})
    elapsed=_time.monotonic()-t0
    assert r.status_code==200
    assert elapsed<2, elapsed  # instant — no thread, no network, no deadline wait
    d=r.json(); assert d["available"] is False
    assert d["results"]=={"vercel kw one":{"available":False},"vercel kw two":{"available":False}}
    assert d["note"]=="interest unavailable on hosted deployment"
    assert calls==[], calls  # the live flow was never touched
    _m._rl_hits.clear()

def test_v4_interest_off_vercel_uses_live_flow(monkeypatch):
    # Off Vercel (local/self-hosted) the endpoint keeps the existing
    # thread-isolated behaviour: fetch_interest is invoked with the
    # requested keywords + geo and its stats flow into the response.
    called={}
    async def fake_interest(kws, geo):
        called["kws"]=kws; called["geo"]=geo
        return {kws[0]:{"latest":42,"average":30.0,"direction":"rising","series":[10,42]}}
    monkeypatch.setattr(_m, "_on_vercel", lambda: False)
    monkeypatch.setattr(_m, "fetch_interest", fake_interest)
    _m._interest_cache.clear(); _m._rl_hits.clear()
    r=client.post("/api/interest", json={"keywords":["local kw"]})
    assert r.status_code==200
    d=r.json(); assert d["available"] is True
    assert d["results"]["local kw"]["latest"]==42
    assert d["results"]["local kw"]["direction"]=="rising"
    assert called["kws"]==["local kw"] and called["geo"]=="US"
    _m._rl_hits.clear()

def test_v4_country_mapping():
    assert _m.country_code("XX")=="US"
    assert _m.country_code("gb")=="GB"
    assert _m.country_code(None)=="US"
    us=_m.country_cfg("US"); gb=_m.country_cfg("GB"); pk=_m.country_cfg("PK"); xx=_m.country_cfg("nonsense")
    assert us["bing_mkt"]=="en-US" and us["ddg_kl"]=="us-en" and us["gl"]=="us"
    assert gb["bing_mkt"]=="en-GB" and gb["ddg_kl"]=="uk-en" and gb["amazon_mid"]=="A1F83G8C2ARO7P"
    assert pk["bing_mkt"]=="en-PK" and pk["amazon_mid"]==us["amazon_mid"]  # PK falls back to .com
    assert xx==us
    assert set(_m.COUNTRIES)=={"US","GB","PK","IN","AE","CA","AU"}

def test_v4_amazon_wikipedia_parsers():
    amz={"alias":"aps","prefix":"ai tools","suggestions":[{"value":"ai tools","type":"KEYWORD"},{"value":"ai tools for work","type":"KEYWORD"},{"bad":1},"junk"]}
    assert _m.parse_amazon(amz)==["ai tools","ai tools for work"]
    assert _m.parse_amazon(None)==[] and _m.parse_amazon({})==[]
    wiki=["ai tools",["AI boom","Ai tool"],[],[]]
    assert _m.parse_wikipedia(wiki)==["AI boom","Ai tool"]
    assert _m.parse_wikipedia(["x"])==[] and _m.parse_wikipedia(None)==[]

def test_v4_amazon_wikipedia_fetch_mocked():
    ok=_StubClient(_Resp(200, {"suggestions":[{"value":"ai tools for work"}]}))
    assert asyncio.run(_m.fetch_amazon(ok, "ai tools"))==["ai tools for work"]
    okw=_StubClient(_Resp(200, ["ai tools", ["AI boom","Ai tool"], [], []]))
    assert asyncio.run(_m.fetch_wikipedia(okw, "ai tools"))==["AI boom","Ai tool"]
    bad=_StubClient(_Resp(503, None))
    assert asyncio.run(_m.fetch_amazon(bad, "ai tools"))==[]
    assert asyncio.run(_m.fetch_wikipedia(bad, "ai tools"))==[]

def test_v4_bulk_caps_and_dedupe(monkeypatch):
    async def fake_google(client, q, ds=None, cfg=None):
        return [q+" ideas", "how "+q+" works"] if ds is None else []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", fake_google)
    monkeypatch.setattr(_m, "get_inventory", no_posts)
    too_many=[f"keyword number {i}" for i in range(51)]
    assert client.post("/api/bulk", json={"keywords":too_many}).status_code in (400,422)
    assert client.post("/api/bulk", json={"keywords":[]}).status_code in (400,422)
    assert client.post("/api/bulk", json={"keywords":["a"*101]}).status_code in (400,422)
    r=client.post("/api/bulk", json={"keywords":["Ai Tools","ai tools","AI TOOLS ","  ","chatgpt"]})
    assert r.status_code==200
    d=r.json(); assert d["stats"]["total"]==2
    kws={x["keyword"] for x in d["keywords"]}
    assert kws=={"Ai Tools","chatgpt"}
    row=[x for x in d["keywords"] if x["keyword"]=="Ai Tools"][0]
    assert row["variant_count"]>=1 and "question_count" in row and "covered_by" in row
    assert 0<=row["difficulty"]<=100 and row["cluster"] in _m.CLUSTER_TAXONOMY

def test_v4_research_country_echo(monkeypatch):
    async def no_google(client, q, ds=None, cfg=None): return []
    async def no_other(client, q, cfg=None): return []
    async def no_amz(client, q, cfg=None): return []
    async def no_wiki(client, q): return []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", no_google)
    monkeypatch.setattr(_m, "fetch_bing", no_other)
    monkeypatch.setattr(_m, "fetch_ddg", no_other)
    monkeypatch.setattr(_m, "fetch_amazon", no_amz)
    monkeypatch.setattr(_m, "fetch_wikipedia", no_wiki)
    monkeypatch.setattr(_m, "fetch_reddit", no_wiki)
    monkeypatch.setattr(_m, "get_inventory", no_posts)
    r=client.post("/api/research", json={"seed":"ai tools","country":"PK"})
    assert r.status_code==200 and r.json()["country"]=="PK"
    r2=client.post("/api/research", json={"seed":"ai tools","country":"ZZ"})
    assert r2.status_code==200 and r2.json()["country"]=="US"


# ---------------- v5 tests (all network mocked) ----------------
class _MapResp:
    def __init__(self, code=200, text=""):
        self.status_code=code; self.text=text; self.content=text.encode()
class _BingPageClient:
    # Serves a different mocked Bing page per first= offset.
    def __init__(self, pages): self._pages=pages  # {first_int: html}
    async def get(self, url, params=None, **kw):
        first=int((params or {}).get("first","1"))
        return _MapResp(200, self._pages.get(first,"<html><body></body></html>"))

def _rank_pages(match_first=None, match_index=None, target="example.com"):
    pages={}
    for page in range(5):
        first=page*10+1
        pairs=[]
        for i in range(10):
            if match_first==first and match_index==i:
                pairs.append((f"Target page {i}", f"https://{target}/post-{i}"))
            else:
                pairs.append((f"Result {first+i} about ai tools", f"https://site-{first+i}.example.org/ai-tools-{i}"))
        pages[first]=_bing_fixture(pairs)
    return pages

def test_v5_domain_normalisation():
    assert _m.normalize_domain("example.com")=="example.com"
    assert _m.normalize_domain("https://www.Example.com/some/path?x=1")=="example.com"
    assert _m.normalize_domain("www.example.co.uk")=="example.co.uk"
    assert _m.normalize_domain("blog.example.com:8080/x")=="blog.example.com"
    assert _m.normalize_domain("not a domain") is None
    assert _m.normalize_domain("example") is None
    assert _m.normalize_domain("") is None
    assert _m.normalize_domain("http://127.0.0.1/x") is None  # no TLD -> not a domain

def test_v5_rank_found_on_page3_and_subdomain():
    # Match is the 3rd result (index 2) of page 3 -> absolute position 23.
    pages=_rank_pages(match_first=21, match_index=2)
    out=asyncio.run(_m.fetch_rank(_BingPageClient(pages), "ai tools", "example.com"))
    assert out["available"] is True and out["found"] is True
    assert out["position"]==23 and out["page"]==3
    assert out["url"]=="https://example.com/post-2"
    assert len(out["top10"])==10 and out["checked"]>=23
    # Subdomain of the target also matches.
    pages2=_rank_pages(match_first=1, match_index=0, target="blog.example.com")
    out2=asyncio.run(_m.fetch_rank(_BingPageClient(pages2), "ai tools", "example.com"))
    assert out2["found"] is True and out2["position"]==1

def test_v5_rank_not_found_and_endpoint(monkeypatch):
    pages=_rank_pages()  # no match anywhere in 5 pages
    out=asyncio.run(_m.fetch_rank(_BingPageClient(pages), "ai tools", "example.com"))
    assert out["available"] is True and out["found"] is False
    assert out["position"] is None and out["checked"]==50
    class _FailClient:
        async def get(self, url, **kw): raise RuntimeError("blocked")
    out2=asyncio.run(_m.fetch_rank(_FailClient(), "ai tools", "example.com"))
    assert out2["available"] is False
    async def fake_rank(client, kw, target, cfg=None):
        return {"keyword":kw,"domain":target,"available":True,"found":True,"position":7,"page":1,
                "url":"https://example.com/x","title":"X","checked":10,"top10":[],"note":"n"}
    monkeypatch.setattr(_m, "fetch_rank", fake_rank)
    _m._rank_cache.clear()
    r=client.post("/api/rank", json={"keyword":"ai tools","domain":"https://www.example.com/blog"})
    assert r.status_code==200 and r.json()["position"]==7
    assert client.post("/api/rank", json={"keyword":"ai tools","domain":"not a domain"}).status_code in (400,422)
    assert client.post("/api/rank", json={"keyword":"ab","domain":"example.com"}).status_code in (400,422)

SITEMAP_INDEX="""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://comp.example.com/sitemap-1.xml</loc></sitemap>
<sitemap><loc>https://comp.example.com/sitemap-2.xml</loc></sitemap>
</sitemapindex>"""
SITEMAP_CHILD1="""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://comp.example.com/2026/12/chatgpt-vs-claude-vs-gemini.html</loc></url>
<url><loc>https://comp.example.com/2026/12/best-pizza-oven-for-home-bakers.html</loc></url>
<url><loc>https://comp.example.com/tag/ai/</loc></url>
<url><loc>https://comp.example.com/</loc></url>
</urlset>"""
SITEMAP_CHILD2="""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://comp.example.com/2026/11/ai-meal-planner-guide.html</loc></url>
<url><loc>https://comp.example.com/p/about.html</loc></url>
<url><loc>https://comp.example.com/logo.png</loc></url>
</urlset>"""

def test_v5_sitemap_parse_and_topic_derivation():
    urls, children=_m.parse_sitemap(SITEMAP_INDEX)
    assert urls==[] and len(children)==2
    urls2, children2=_m.parse_sitemap(SITEMAP_CHILD1)
    assert len(urls2)==4 and children2==[]
    assert _m.topic_from_url("https://comp.example.com/2026/12/best-pizza-oven-for-home-bakers.html")=="best pizza oven for home bakers"
    assert _m.topic_from_url("https://x.com/blog/my_post-name")=="my post name"
    assert _m.topic_from_url("https://x.com/")==""
    assert _m.is_post_url("https://comp.example.com/2026/12/post.html") is True
    assert _m.is_post_url("https://comp.example.com/tag/ai/") is False
    assert _m.is_post_url("https://comp.example.com/page/2/") is False
    assert _m.is_post_url("https://comp.example.com/") is False
    assert _m.is_post_url("https://comp.example.com/p/about.html") is False
    assert _m.is_post_url("https://comp.example.com/logo.png") is False
    xxe="<?xml version='1.0'?><!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><urlset></urlset>"
    assert _m.parse_sitemap(xxe)==([],[])

def test_v5_gap_endpoint_mocked(monkeypatch):
    pages={"https://comp.example.com/sitemap.xml":SITEMAP_INDEX,
           "https://comp.example.com/sitemap-1.xml":SITEMAP_CHILD1,
           "https://comp.example.com/sitemap-2.xml":SITEMAP_CHILD2}
    async def fake_guarded(client, url, **kw):
        if url in pages: return pages[url]
        raise ValueError("not found")
    async def fake_inventory(client): return list(SAMPLE_POSTS)
    async def public_ok(url): return _m.urlparse(url)
    monkeypatch.setattr(_m, "_fetch_guarded", fake_guarded)
    monkeypatch.setattr(_m, "_assert_public_url", public_ok)
    monkeypatch.setattr(_m, "get_inventory", fake_inventory)
    _m._gap_cache.clear(); _m._rl_hits.clear()
    r=client.post("/api/gap", json={"url":"https://comp.example.com"})
    assert r.status_code==200, r.text
    d=r.json()
    # 7 sitemap URLs -> 3 post-like (tag/, homepage, /p/ page and logo.png skipped)
    assert d["competitor"]["posts_found"]==3, d["competitor"]
    assert d["own_posts_count"]==len(SAMPLE_POSTS)
    topics={g["topic"] for g in d["gaps"]}
    # 'chatgpt vs claude vs gemini' is covered by the own blog -> NOT a gap.
    assert "chatgpt vs claude vs gemini" not in topics
    assert topics=={"best pizza oven for home bakers","ai meal planner guide"}, topics
    # multi-word topics sort first
    assert d["gaps"][0]["topic"]=="best pizza oven for home bakers"
    assert d["gaps_total"]==2

def test_v5_ssrf_ip_literals_and_localhost():
    # IP literals (private AND public) and localhost are rejected before any fetch.
    _m._rl_hits.clear()
    for bad in ["http://127.0.0.1/sitemap.xml","http://192.168.1.1/","http://8.8.8.8/sitemap.xml",
                "http://localhost/sitemap.xml","https://10.0.0.5/","ftp://example.com/sitemap.xml"]:
        r=client.post("/api/gap", json={"url":bad})
        assert r.status_code==400, (bad, r.status_code, r.text)
        assert "traceback" not in r.text.lower()

def test_v5_ssrf_private_dns_resolution(monkeypatch):
    # A public-looking domain whose DNS resolves to a private address is rejected.
    _m._rl_hits.clear()
    async def fake_ips(host, port): return ["10.0.0.5"]
    monkeypatch.setattr(_m, "_host_ips", fake_ips)
    r=client.post("/api/gap", json={"url":"https://evil.example.com/sitemap.xml"})
    assert r.status_code==400 and "not allowed" in r.json()["detail"]
    # Mixed answers: ANY private address in the set rejects the URL.
    async def mixed_ips(host, port): return ["93.184.216.34","172.16.0.9"]
    monkeypatch.setattr(_m, "_host_ips", mixed_ips)
    r2=client.post("/api/gap", json={"url":"https://mixed.example.com/"})
    assert r2.status_code==400

class _StreamResp:
    def __init__(self, code=200, headers=None, chunks=()):
        self.status_code=code; self.headers=headers or {}; self._chunks=chunks
    async def aiter_bytes(self):
        for c in self._chunks: yield c
class _StreamCM:
    def __init__(self, resp): self._resp=resp
    async def __aenter__(self): return self._resp
    async def __aexit__(self, *a): return False
class _RedirectClient:
    def __init__(self, routes): self._routes=routes  # {url: _StreamResp}
    def stream(self, method, url, **kw): return _StreamCM(self._routes[url])

def test_v5_ssrf_redirect_to_private_blocked(monkeypatch):
    async def public_ips(host, port): return ["93.184.216.34"]
    monkeypatch.setattr(_m, "_host_ips", public_ips)
    routes={"https://good.example.com/sitemap.xml": _StreamResp(302, {"location":"http://127.0.0.1/admin"})}
    # The redirect target is an IP literal -> re-validation on the hop blocks it.
    try:
        asyncio.run(_m._fetch_guarded(_RedirectClient(routes), "https://good.example.com/sitemap.xml"))
        raise AssertionError("redirect to private host was not blocked")
    except ValueError as e:
        assert "not allowed" in str(e) or "IP addresses" in str(e)
    # A public->public redirect IS followed and the body returned.
    routes2={"https://good.example.com/sitemap.xml": _StreamResp(301, {"location":"https://cdn.example.com/sm.xml"}),
             "https://cdn.example.com/sm.xml": _StreamResp(200, {"content-type":"application/xml"}, [b"<urlset/>"])}
    out=asyncio.run(_m._fetch_guarded(_RedirectClient(routes2), "https://good.example.com/sitemap.xml"))
    assert out=="<urlset/>"
    # Non-XML content types are refused.
    routes3={"https://good.example.com/sitemap.xml": _StreamResp(200, {"content-type":"application/octet-stream"}, [b"zz"])}
    try:
        asyncio.run(_m._fetch_guarded(_RedirectClient(routes3), "https://good.example.com/sitemap.xml"))
        raise AssertionError("binary content was not blocked")
    except ValueError:
        pass

BLOGGER_SITEMAP="""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://solobizaitools.blogspot.com/2026/12/chatgpt-vs-claude-vs-gemini.html</loc></url>
<url><loc>https://solobizaitools.blogspot.com/2026/11/an-older-post-about-crm-tools.html</loc></url>
</urlset>"""

def test_v5_inventory_merge_rss_title_wins(monkeypatch):
    async def fake_rss(client): return list(SAMPLE_POSTS)
    async def fake_fetch_one_factory(): pass
    class _SMClient:
        async def get(self, url, **kw):
            if url==_m.SOLOBIZ_SITEMAP_URL: return _MapResp(200, BLOGGER_SITEMAP)
            return _MapResp(404, "")
    monkeypatch.setattr(_m, "get_posts", fake_rss)
    _m._inventory_cache.update({"at":0.0,"data":[]})
    inv=asyncio.run(_m.get_inventory(_SMClient()))
    by_url={p["url"]:p["title"] for p in inv}
    # RSS title wins for the URL present in both sources...
    assert by_url[SAMPLE_POSTS[0]["url"]]==SAMPLE_POSTS[0]["title"]
    # ...and the older sitemap-only post joins with a slug-derived title.
    assert by_url["https://solobizaitools.blogspot.com/2026/11/an-older-post-about-crm-tools.html"]=="an older post about crm tools"
    # The known regression still flags through the merged inventory.
    hit=_m.covered_for("chatgpt vs claude vs gemini", inv)
    assert hit is not None and hit["url"]==SAMPLE_POSTS[0]["url"]
    _m._inventory_cache.update({"at":0.0,"data":[]})

def test_v5_inventory_failsoft_to_rss(monkeypatch):
    async def fake_rss(client): return list(SAMPLE_POSTS)
    class _DeadClient:
        async def get(self, url, **kw): raise RuntimeError("network down")
    monkeypatch.setattr(_m, "get_posts", fake_rss)
    _m._inventory_cache.update({"at":0.0,"data":[]})
    inv=asyncio.run(_m.get_inventory(_DeadClient()))
    assert inv==list(SAMPLE_POSTS)
    _m._inventory_cache.update({"at":0.0,"data":[]})

WIKI_METRICS={"items":[
    {"article":"Artificial_intelligence","timestamp":"2025010100","views":100},
    {"article":"Artificial_intelligence","timestamp":"2025020100","views":200},
    {"article":"Artificial_intelligence","timestamp":"2025030100","views":300},
    {"article":"Artificial_intelligence","timestamp":"2025040100","views":400},
    {"article":"Artificial_intelligence","timestamp":"2025050100","views":500},
    {"article":"Artificial_intelligence","timestamp":"2025060100","views":600},
    {"article":"Artificial_intelligence","timestamp":"2025070100","views":700},
    {"article":"Artificial_intelligence","timestamp":"2025080100","views":800},
    {"article":"Artificial_intelligence","timestamp":"2025090100","views":900},
    {"article":"Artificial_intelligence","timestamp":"2025100100","views":1000},
    {"article":"Artificial_intelligence","timestamp":"2025110100","views":1100},
    {"article":"Artificial_intelligence","timestamp":"2025120100","views":1200},
]}

def test_v5_wikiviews_match_rules():
    assert _m.wiki_title_matches("artificial intelligence","Artificial intelligence") is True
    assert _m.wiki_title_matches("artificial intelligence","Artificial intelligence in healthcare") is True
    assert _m.wiki_title_matches("intelligence","Artificial intelligence") is True
    assert _m.wiki_title_matches("ai tools","Artificial intelligence") is False
    assert _m.wiki_title_matches("quantum computing","Banana bread") is False
    months=_m.parse_pageviews(WIKI_METRICS)
    assert len(months)==12 and months[0]=={"month":"2025-01","views":100} and months[-1]["views"]==1200

def test_v5_wikiviews_fetch_mocked():
    class _WikiClient:
        async def get(self, url, **kw):
            if (kw.get("params") or {}).get("action")=="opensearch":
                return _Resp(200, ["artificial intelligence", ["Artificial intelligence"], [], ["https://en.wikipedia.org/wiki/Artificial_intelligence"]])
            if "wikimedia.org" in url:
                return _Resp(200, WIKI_METRICS)
            return _Resp(404, None)
    out=asyncio.run(_m.fetch_wikiviews(_WikiClient(), "artificial intelligence"))
    assert out["available"] is True and out["article"]=="Artificial intelligence"
    assert out["total_12mo"]==7800 and out["avg_monthly"]==650.0
    assert out["latest_month"]=={"month":"2025-12","views":1200}
    assert out["direction"]=="rising"
    assert "not search volume" in out["label"]
    class _NoMatchClient:
        async def get(self, url, **kw):
            return _Resp(200, ["zzzz", ["Banana bread"], [], ["https://en.wikipedia.org/wiki/Banana_bread"]])
    out2=asyncio.run(_m.fetch_wikiviews(_NoMatchClient(), "quantum computing tools"))
    assert out2["available"] is False and out2["reason"]=="no matching article"

def test_v5_wikiviews_endpoint(monkeypatch):
    async def fake_wv(client, kw):
        return {"keyword":kw,"available":True,"article":"AI","article_url":"https://en.wikipedia.org/wiki/AI",
                "months":[],"total_12mo":10,"avg_monthly":1.0,"latest_month":{"month":"2026-11","views":2},
                "direction":"flat","label":_m.WIKIVIEWS_LABEL}
    monkeypatch.setattr(_m, "fetch_wikiviews", fake_wv)
    _m._wikiviews_cache.clear()
    r=client.post("/api/wikiviews", json={"keyword":"artificial intelligence"})
    assert r.status_code==200 and r.json()["available"] is True
    assert client.post("/api/wikiviews", json={"keyword":"ab"}).status_code in (400,422)
    assert client.post("/api/wikiviews", json={"keyword":"a"*101}).status_code in (400,422)

REDDIT_PAYLOAD={"data":{"children":[
    {"data":{"title":"What AI tools do you actually use every day?"}},
    {"data":{"title":"I tested 10 ai tools for freelancers so you don't have to"}},
    {"data":{"title":"ab"}},
    {"data":{"title":"x"*200}},
    {"data":{"title":42}},
    {"data":{}},
]}}

def test_v5_reddit_parser_and_failsoft():
    titles=_m.parse_reddit(REDDIT_PAYLOAD)
    assert titles==["What AI tools do you actually use every day?","I tested 10 ai tools for freelancers so you don't have to"]
    assert _m.parse_reddit(None)==[] and _m.parse_reddit({})==[]
    ok=_StubClient(_Resp(200, REDDIT_PAYLOAD))
    assert asyncio.run(_m.fetch_reddit(ok, "ai tools"))==titles
    blocked=_StubClient(_Resp(403, None))
    assert asyncio.run(_m.fetch_reddit(blocked, "ai tools"))==[]
    ratelimited=_StubClient(_Resp(429, None))
    assert asyncio.run(_m.fetch_reddit(ratelimited, "ai tools"))==[]

# ================= v5.1: topic news =================
GOOGLE_NEWS_RSS="""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title>Big AI launch shakes the market - NPR</title><link>https://news.google.com/rss/articles/AAA1?oc=5</link><pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate><source url="https://www.npr.org">NPR</source></item>
<item><title>Freelancers adopt new ai tools - TechDaily</title><link>https://news.google.com/rss/articles/BBB2?oc=5</link><pubDate>Sun, 06 Dec 2026 08:30:00 GMT</pubDate></item>
<item><title>Insecure mirror story - Sketchy</title><link>http://news.google.com/rss/articles/CCC3?oc=5</link><pubDate>Sun, 06 Dec 2026 07:00:00 GMT</pubDate><source url="https://sketchy.example">Sketchy</source></item>
<item><title>Off-host story - Evil</title><link>https://evil.example.com/rss/articles/DDD4</link><pubDate>Sun, 06 Dec 2026 06:00:00 GMT</pubDate><source url="https://evil.example.com">Evil</source></item>
</channel></rss>"""

BING_NEWS_RSS="""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:News="https://www.bing.com/news/search?q=ai+tools&amp;format=rss"><channel>
<item><title>The best AI tools of 2026</title><link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=abc&amp;url=https%3a%2f%2fwww.digitaltrends.com%2fcomputing%2fbest-ai-tools%2f&amp;c=123</link><pubDate>Wed, 14 Oct 2026 07:00:00 GMT</pubDate><News:Source>Digital Trends</News:Source></item>
<item><title>Plain http publisher piece</title><link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=http%3a%2f%2foldsite.example.com%2fstory&amp;c=9</link><pubDate>Tue, 13 Oct 2026 07:00:00 GMT</pubDate></item>
<item><title>Chipmakers race ahead - Wire Service</title><link>https://www.reuters.com/technology/chips-race/</link><pubDate>Mon, 07 Dec 2026 09:15:00 GMT</pubDate></item>
</channel></rss>"""

EMPTY_NEWS_RSS="""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>none</title></channel></rss>"""

def test_v51_topicnews_google_fixture_parse():
    items=_m.parse_news_items(GOOGLE_NEWS_RSS, "google")
    # http:// link and non-Google host are both dropped; 2 valid items remain.
    assert len(items)==2, items
    assert items[0]=={"title":"Big AI launch shakes the market","source":"NPR",
                      "published":"2026-12-07T10:00:00Z","link":"https://news.google.com/rss/articles/AAA1?oc=5"}
    # No <source> element: the source comes from the title suffix, which is stripped.
    assert items[1]["title"]=="Freelancers adopt new ai tools" and items[1]["source"]=="TechDaily"
    assert items[1]["published"]=="2026-12-06T08:30:00Z"
    assert _m._news_iso("not a date") is None and _m._news_iso("") is None
    assert _m.parse_news_items("<rss><channel><item>", "google")==[]

def test_v51_topicnews_bing_fixture_parse():
    items=_m.parse_news_items(BING_NEWS_RSS, "bing")
    # The http-publisher item is dropped after unwrapping; 2 valid items remain.
    assert len(items)==2, items
    assert items[0]["title"]=="The best AI tools of 2026"
    assert items[0]["source"]=="Digital Trends"  # namespaced <News:Source>
    assert items[0]["link"]=="https://www.digitaltrends.com/computing/best-ai-tools/"  # apiclick redirector unwrapped
    assert items[0]["published"]=="2026-10-14T07:00:00Z"
    assert items[1]["title"]=="Chipmakers race ahead" and items[1]["source"]=="Wire Service"
    assert items[1]["link"]=="https://www.reuters.com/technology/chips-race/"

def test_v51_topicnews_locale_mapping():
    assert _m.news_locale("US")==("en-US","US","US:en")
    assert _m.news_locale("pk")==("en-PK","PK","PK:en")
    assert _m.news_locale("GB")==("en-GB","GB","GB:en")
    assert _m.news_locale("XX")==("en-US","US","US:en")  # unknown -> US

class _NewsStub:
    def __init__(self, google_resp, bing_resp):
        self._g=google_resp; self._b=bing_resp; self.calls=[]
    async def get(self, url, **kw):
        if "news.google.com" in url: self.calls.append("google"); return self._g
        if "bing.com" in url: self.calls.append("bing"); return self._b
        return _Resp(404, None)

def test_v51_topicnews_fallback_order():
    # Google errors -> Bing serves, and Google was tried first.
    stub=_NewsStub(_Resp(500, None), _Resp(200, None, BING_NEWS_RSS))
    out=asyncio.run(_m.fetch_topic_news(stub, "ai tools", "US"))
    assert stub.calls==["google","bing"] and out["available"] is True and out["engine"]=="bing" and len(out["items"])==2
    # Google answers but with zero usable items -> Bing serves.
    stub2=_NewsStub(_Resp(200, None, EMPTY_NEWS_RSS), _Resp(200, None, BING_NEWS_RSS))
    out2=asyncio.run(_m.fetch_topic_news(stub2, "ai tools", "US"))
    assert stub2.calls==["google","bing"] and out2["engine"]=="bing"
    # Google serves -> Bing is never called.
    stub3=_NewsStub(_Resp(200, None, GOOGLE_NEWS_RSS), _Resp(500, None))
    out3=asyncio.run(_m.fetch_topic_news(stub3, "ai tools", "US"))
    assert stub3.calls==["google"] and out3["engine"]=="google" and len(out3["items"])==2
    # Both fail -> fail soft with engine null, still a well-formed payload.
    stub4=_NewsStub(_Resp(503, None), _Resp(500, None))
    out4=asyncio.run(_m.fetch_topic_news(stub4, "ai tools", "US"))
    assert out4["available"] is False and out4["engine"] is None and out4["items"]==[]

def test_v51_topicnews_endpoint_and_cache(monkeypatch):
    calls=[]
    async def fake_tn(client, topic, code):
        calls.append((topic, code))
        return {"topic":topic,"country":code,"available":True,"engine":"google",
                "items":[{"title":"H","source":"S","published":"2026-12-07T10:00:00Z","link":"https://news.google.com/x"}],"note":"n"}
    monkeypatch.setattr(_m, "fetch_topic_news", fake_tn)
    _m._topicnews_cache.clear(); _m._rl_hits.clear()
    r1=client.post("/api/topicnews", json={"topic":"ai tools"})
    assert r1.status_code==200 and r1.json()["engine"]=="google" and r1.json()["available"] is True
    r2=client.post("/api/topicnews", json={"topic":"AI Tools"})  # same lowercased cache key
    assert r2.status_code==200 and r2.json()==r1.json() and len(calls)==1  # cache hit: no second upstream call
    r3=client.post("/api/topicnews", json={"topic":"ai tools","country":"GB"})
    assert r3.status_code==200 and len(calls)==2 and r3.json()["country"]=="GB"
    assert client.post("/api/topicnews", json={"topic":"a"*101}).status_code in (400,422)
    assert client.post("/api/topicnews", json={"topic":"   "}).status_code in (400,422)
    assert client.post("/api/topicnews", json={}).status_code==422
    _m._rl_hits.clear()

def test_v51_topicnews_rate_limit(monkeypatch):
    async def fake_tn(client, topic, code):
        return {"topic":topic,"country":code,"available":False,"engine":None,"items":[],"note":"mocked"}
    monkeypatch.setattr(_m, "fetch_topic_news", fake_tn)
    _m._rl_hits.clear(); _m._topicnews_cache.clear()
    hdr={"X-Forwarded-For":"203.0.113.91"}
    codes=[client.post("/api/topicnews", json={"topic":"ai tools"}, headers=hdr).status_code for _ in range(21)]
    assert codes[:20]==[200]*20, codes
    assert codes[20]==429, codes
    _m._rl_hits.clear()


# ---------------- v5.4 tests: topic trend + SERP extras (network mocked) ----------------
# BING_SERP_CAPTURED is a VERBATIM excerpt of the results area of the page
# Bing actually served this app's fetcher for "ai tools" on 2026-12-07
# (two real b_algo blocks + pagination + the empty #b_context rail). It
# contains NO related-searches or People-Also-Ask block — that absence is
# the live evidence the extractors are tested against below.
BING_SERP_CAPTURED = '<ol id="b_results" class="sb_results"><li class="b_algo" data-id iid=SERP.5293><link rel="stylesheet" href="https://r.bing.com/rp/vlzlb9l5G2c23fVqamzc_M4u4oI.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/zmBd2UCUPQFUbcfurW-YtgcjL-Q.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/FNdYfmGphggooOk7yUVKTCZJsmw.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/TvuZueBh7rbuYeyAFALlljn8Vyk.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/vTcfIG8Y7IfykMPRiyz4591fU5M.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/USBppf5zlAv5Q2LBo81cHU2Qd9g.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/se8PXLl8RCxbC_NP6qaL7k_67p8.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/1CjKDb3xRPaGpa43TUy6iy7xNZc.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/33-CpS25Z6MwiJRTFTioH1M5gUw.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/4wldoLQejKmgWpY64MrJ-TXyFdQ.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/VTSueAlROYDObHZQplYjr1WLw1E.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/wsdESPLCxy1ZYSHNAdsGFqksXR4.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/YOyKNb9NkH0tFJWsIcDl09fgUPI.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/JwO8973_vO41dbX3--08T1KG73g.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/fsb3HATq5I3NvvnMuS-r7EOoctY.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/vp58XrHzBM_DzT7hRyFp0n9K38c.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/akSrtLuIW3v6D_j4uDD1lN9vC44.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/D_TlUuoXi6TBx56AFo0O6oAN064.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/HR6EOv-MPnoSToImfYAf4HLOTsE.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/XDFYXIqMDzFKCvOGL0cs9belLz0.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/bpeNABcEbw29w0NC4GS46U3lPL4.gz.css" type="text/css"/><link rel="stylesheet" href="https://r.bing.com/rp/qEbE30-VOnc3Q8P0zqAerYXg6NM.gz.css" type="text/css"/><div class="b_tpcn"><a class="tilk" aria-label="free.ai" RedirectUrl="" tabindex="-1" target="_blank" href="https://www.bing.com/ck/a?!&amp;&amp;p=c32e45f891bd21bc42cfa1528488ff02c8900495b185eb018def9209d64341c1JmltdHM9MTc5NjYwMTYwMA&amp;ptn=3&amp;ver=2&amp;hsh=4&amp;fclid=3fa119a5-0670-6dd0-3d8a-018d076a6c0a&amp;u=a1aHR0cHM6Ly9mcmVlLmFpL3Rvb2xzLw&amp;ntb=1" h="ID=SERP,5127.1"><div class="tpic"><div class="wr_fav" data-priority="2"><div class="cico siteicon" style="width:32px;height:32px;"><div class="rms_iac" style="height:32px;line-height:32px;width:32px;" data-height="32" data-width="32" data-alt="Global web icon" data-class="rms_img" data-src="//th.bing.com/th/id/ODLS.A2450BEC-5595-40BA-9F13-D9EC6AB74B9F?w=32&amp;h=32&amp;qlt=90&amp;pcl=fffffa&amp;o=6&amp;pid=1.2"></div></div></div></div><div class="tptxt"><div class="tptt">free.ai</div><div class="tpmeta"><div class="b_attribution" tabindex="-1"><cite>https://free.ai › tools</cite></div></div></div></a></div><h2><a target="_blank" href="https://www.bing.com/ck/a?!&amp;&amp;p=c32e45f891bd21bc42cfa1528488ff02c8900495b185eb018def9209d64341c1JmltdHM9MTc5NjYwMTYwMA&amp;ptn=3&amp;ver=2&amp;hsh=4&amp;fclid=3fa119a5-0670-6dd0-3d8a-018d076a6c0a&amp;u=a1aHR0cHM6Ly9mcmVlLmFpL3Rvb2xzLw&amp;ntb=1" h="ID=SERP,5127.2">All Free <strong>AI Tools</strong></a></h2><div class="b_caption"><p class="b_lineclamp2" data-rslinkclamp-iid="">Browse all 482 free AI tools on Free.ai in 20 categories: chat, image and video generation, text to speech, transcription, writing, code …</p></div><div elementtiming=frp.MiddleOfPage aria-hidden="true" style="pointer-events:none;margin-top:-1px;height:1px;width:1px;font-size:1px;position:absolute;top:0;right:0;" tabindex="-1"> &nbsp; </div></li><li class="b_algo" data-id iid=SERP.5294><div class="b_tpcn"><a class="tilk" aria-label="builtin.com" RedirectUrl="" tabindex="-1" target="_blank" href="https://www.bing.com/ck/a?!&amp;&amp;p=0dc472bbe7fec6ccbb3dc627b70ec970ee9bc12be31e89b915146ab0b0e86a34JmltdHM9MTc5NjYwMTYwMA&amp;ptn=3&amp;ver=2&amp;hsh=4&amp;fclid=3fa119a5-0670-6dd0-3d8a-018d076a6c0a&amp;u=a1aHR0cHM6Ly9idWlsdGluLmNvbS9hcnRpZmljaWFsLWludGVsbGlnZW5jZS9haS10b29scw&amp;ntb=1" h="ID=SERP,5145.1"><div class="tpic"><div class="wr_fav" data-priority="2"><div class="cico siteicon" style="width:32px;height:32px;"><div class="rms_iac" style="height:32px;line-height:32px;width:32px;" data-height="32" data-width="32" data-alt="Global web icon" data-class="rms_img" data-src="//th.bing.com/th/id/ODLS.A2450BEC-5595-40BA-9F13-D9EC6AB74B9F?w=32&amp;h=32&amp;qlt=91&amp;pcl=fffffa&amp;o=6&amp;pid=1.2"></div></div></div></div><div class="tptxt"><div class="tptt">builtin.com</div><div class="tpmeta"><div class="b_attribution" tabindex="-1"><cite>https://builtin.com › artificial-intelligence › ai-tools</cite></div></div></div></a></div><h2><a target="_blank" href="https://www.bing.com/ck/a?!&amp;&amp;p=0dc472bbe7fec6ccbb3dc627b70ec970ee9bc12be31e89b915146ab0b0e86a34JmltdHM9MTc5NjYwMTYwMA&amp;ptn=3&amp;ver=2&amp;hsh=4&amp;fclid=3fa119a5-0670-6dd0-3d8a-018d076a6c0a&amp;u=a1aHR0cHM6Ly9idWlsdGluLmNvbS9hcnRpZmljaWFsLWludGVsbGlnZW5jZS9haS10b29scw&amp;ntb=1" h="ID=SERP,5145.2">62 Best <strong>AI Tools</strong> to Know - Built In</a></h2><div class="b_caption"><p class="b_lineclamp2" data-rslinkclamp-iid=""><span class="news_dt">Nov 30, 2026</span>&nbsp;&#0183;&#32;Explore top AI tools for writing, coding, image generation, research and business automation, with features and …</p></div></li><li class="b_pag"><link rel="stylesheet" href="https://r.bing.com/rb/3B/cc,nc/bw9iz05i2wBmN1_HskSQxpNZDrg.css?bu=BI0CvAJvbw&or=w" type="text/css"/><nav role="navigation" aria-label="More results for ai tools"><h4 class="b_hide">Pagination</h4><ul class="sb_pagF"><li><a aria-label="Page 1"\n                                               class="sb_pagS sb_pagS_bp b_widePag sb_bp sb_pag_first">1</a></li></ol>'

# SYNTHETIC fragments in Bing's browser-served markup for the two blocks
# (li.b_rs related searches; the rqna accordion whose item headers carry
# the questions). NOT captured from this fetcher — Bing does not serve
# these blocks to it — they exist only to unit-test the positive
# extraction path honestly.
BING_RS_SYNTHETIC = """<ol id="b_results" class="sb_results"><li class="b_algo"><h2><a href="https://example.com/x">X</a></h2></li>
<li class="b_rs"><h2 class="b_lh">Related searches</h2><ul class="b_vList">
<li><a href="/search?q=ai+tools+for+business&amp;FORM=QSRE">ai tools for business</a></li>
<li><a href="/search?q=best+ai+tools+2026&amp;FORM=QSRE">best ai tools 2026</a></li>
<li><a href="/search?q=ai+tools&amp;FORM=QSRE">ai tools</a></li>
<li><a href="/search?q=best+ai+tools+2026&amp;FORM=QSRE2">best ai tools 2026</a></li>
</ul></li>
<li class="b_algo"><h2><a href="https://example.org/y">Y</a></h2></li></ol>"""

BING_PAA_SYNTHETIC = """<ol id="b_results" class="sb_results"><li class="b_algo"><h2><a href="https://example.com/x">X</a></h2></li>
<li class="b_ans"><div class="rqna"><div class="acf-accordion">
<div class="acf-accordion-item"><div class="acf-accordion-item__hdr">What are AI tools used for?</div></div>
<div class="acf-accordion-item"><div class="acf-accordion-item__hdr">Are AI tools free to use?</div></div>
<div class="acf-accordion-item"><div class="acf-accordion-item__hdr">Not a question header</div></div>
</div></div></li></ol>"""

DDG_RS_SYNTHETIC = """<div class="related-searches"><div class="related-searches__title">Related searches</div>
<a class="related-searches__link" href="/html/?q=ai+tools+for+writing">ai tools for writing</a>
<a class="related-searches__link" href="/html/?q=ai+tools+free">ai tools free</a></div>"""

def _topictrend_metrics():
    # The 13 month-starts the endpoint requests, ending on the 1st of the
    # current month; the last item is the in-progress month with a small
    # partial value that MUST be excluded from the series.
    import datetime as _dt
    today=_dt.date.today()
    end_first=today.replace(day=1)
    items=[]
    y, m = end_first.year-1, end_first.month
    for i in range(13):
        items.append({"article":"Artificial_intelligence","timestamp":f"{y:04d}{m:02d}0100","views":(i+1)*100})
        m+=1
        if m>12: m=1; y+=1
    return {"items":items}, today.strftime("%Y-%m")

class _TopicTrendClient:
    def __init__(self, metrics=None, match=True, fail=False):
        self._metrics=metrics; self._match=match; self._fail=fail
    async def get(self, url, **kw):
        if self._fail: raise RuntimeError("upstream down")
        if (kw.get("params") or {}).get("action")=="opensearch":
            if self._match:
                return _Resp(200, ["artificial intelligence", ["Artificial intelligence"], [], ["https://en.wikipedia.org/wiki/Artificial_intelligence"]])
            return _Resp(200, ["zzzz", ["Banana bread"], [], ["https://en.wikipedia.org/wiki/Banana_bread"]])
        if "wikimedia.org" in url:
            return _Resp(200, self._metrics)
        if "suggestqueries.google.com" in url:
            q=(kw.get("params") or {}).get("q","")
            if q=="artificial intelligence":
                return _Resp(200, ["artificial intelligence", ["artificial intelligence", "artificial intelligence examples", "artificial intelligence course"]])
            return _Resp(200, [q, [f"{q} ideas"]])
        return _Resp(404, None)

def test_v54_topictrend_match_and_monthly_shape():
    metrics, cur = _topictrend_metrics()
    out=asyncio.run(_m.fetch_topictrend(_TopicTrendClient(metrics=metrics), "artificial intelligence"))
    assert out["available"] is True and out["title"]=="Artificial intelligence"
    assert len(out["monthly"])==12, out["monthly"]
    assert all(mm["month"]<cur for mm in out["monthly"]), "in-progress month leaked into the series"
    assert out["monthly"][0]["views"]==100 and out["monthly"][-1]["views"]==1200
    assert out["total_12mo"]==sum(mm["views"] for mm in out["monthly"])==7800
    assert "not search volume" in out["label"]

def test_v54_topictrend_no_match_failsoft():
    metrics, _cur = _topictrend_metrics()
    out=asyncio.run(_m.fetch_topictrend(_TopicTrendClient(metrics=metrics, match=False), "quantum computing tools"))
    assert out["available"] is False and out["title"] is None and out["monthly"]==[] and out["total_12mo"]==0
    assert isinstance(out["related_searches"], list)  # related still returned

def test_v54_topictrend_upstream_failure_failsoft():
    out=asyncio.run(_m.fetch_topictrend(_TopicTrendClient(fail=True), "artificial intelligence"))
    assert out["available"] is False and out["monthly"]==[] and out["related_searches"]==[]

def test_v54_topic_related_dedupe_and_excludes_topic():
    metrics, _cur = _topictrend_metrics()
    rel=asyncio.run(_m.fetch_topic_related(_TopicTrendClient(metrics=metrics), "artificial intelligence"))
    assert "artificial intelligence" not in [r.lower() for r in rel]
    assert "artificial intelligence examples" in rel and "artificial intelligence course" in rel
    assert len(rel)==len({r.lower() for r in rel}) and len(rel)<=10

def test_v54_topictrend_endpoint(monkeypatch):
    async def fake_tt(client, topic):
        return {"topic":topic,"available":True,"title":"AI","article_url":"https://en.wikipedia.org/wiki/AI",
                "total_12mo":5,"monthly":[{"month":"2026-11","views":5}],"related_searches":["ai examples"],
                "label":_m.WIKIVIEWS_LABEL}
    monkeypatch.setattr(_m, "fetch_topictrend", fake_tt)
    _m._topictrend_cache.clear()
    r=client.post("/api/topictrend", json={"topic":"artificial intelligence"})
    assert r.status_code==200 and r.json()["available"] is True and r.json()["related_searches"]==["ai examples"]
    assert client.post("/api/topictrend", json={"topic":"  "}).status_code in (400,422)
    assert client.post("/api/topictrend", json={"topic":"a"*101}).status_code in (400,422)
    _m._topictrend_cache.clear()

def test_v54_serp_extras_real_capture_has_none():
    # The page Bing genuinely served this fetcher: results parse, extras empty.
    results, _count = _m.parse_bing_serp(BING_SERP_CAPTURED)
    assert len(results)>=2
    related, paa = _m.parse_bing_extras(BING_SERP_CAPTURED, "ai tools")
    assert related==[] and paa==[]

def test_v54_serp_extras_synthetic_blocks():
    related, paa = _m.parse_bing_extras(BING_RS_SYNTHETIC, "ai tools")
    assert related==["ai tools for business", "best ai tools 2026"], related  # topic itself + dupe removed
    assert paa==[]
    related2, paa2 = _m.parse_bing_extras(BING_PAA_SYNTHETIC, "ai tools")
    assert paa2==["What are AI tools used for?", "Are AI tools free to use?"], paa2  # non-questions dropped
    assert related2==[]
    drel, dpaa = _m.parse_ddg_extras(DDG_RS_SYNTHETIC, "ai tools")
    assert drel==["ai tools for writing", "ai tools free"] and dpaa==[]
    assert _m.parse_ddg_extras("<html><body>challenge</body></html>", "ai tools")==([], [])

def test_v54_serp_endpoint_fields(monkeypatch):
    async def fake_serp(client, kw):
        return {"keyword":kw,"available":True,"engine":"bing","results":[],"result_count":None,
                "big_domain_count":0,"title_match_count":0,"serp_difficulty":None,
                "related_searches":[],"people_also_ask":[],"note":"x"}
    monkeypatch.setattr(_m, "fetch_serp", fake_serp)
    _m._serp_cache.clear()
    r=client.post("/api/serp", json={"keyword":"ai tools"})
    assert r.status_code==200 and r.json()["related_searches"]==[] and r.json()["people_also_ask"]==[]
    _m._serp_cache.clear()

# ---------------- complete security review (2026-12-07) ----------------
import json as _json

def test_sec_review_chunked_body_cap():
    # A chunked-transfer body carries no Content-Length, so the original
    # header-only 413 check was bypassable (verified pre-fix: a chunked
    # 20 KB body got a 200). The cap must measure the actual body — and a
    # small chunked body must still reach the endpoint intact (Starlette
    # replays the middleware-cached body downstream).
    _m._rl_hits.clear()
    big=_json.dumps({"keyword":"ai tools","pad":"x"*20000}).encode()
    def gen():
        for i in range(0,len(big),1000): yield big[i:i+1000]
    r=client.post("/api/brief", content=gen(), headers={"Content-Type":"application/json"})
    assert r.status_code==413, r.status_code
    small=_json.dumps({"keyword":"ai tools"}).encode()
    def gen2():
        yield small
    r2=client.post("/api/brief", content=gen2(), headers={"Content-Type":"application/json"})
    assert r2.status_code==200 and r2.json()["keyword"]=="ai tools", r2.status_code
    _m._rl_hits.clear()

def test_sec_review_gap_post_url_schemes(monkeypatch):
    # A hostile competitor sitemap must not be able to plant non-http(s)
    # "post" URLs (javascript:/data:/vbscript:, protocol-relative) — the
    # frontend renders gap URLs as hrefs.
    hostile="""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://comp.example.com/good-post</loc></url>
  <url><loc>http://comp.example.com/plain-http-post</loc></url>
  <url><loc>javascript:alert(document.domain)</loc></url>
  <url><loc>data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==</loc></url>
  <url><loc>vbscript:msgbox(1)</loc></url>
  <url><loc>//protocol-relative.example/sneaky-post</loc></url>
</urlset>"""
    async def fake_guarded(client_, url, **kw): return hostile
    async def fake_inventory(client_): return []
    async def public_ok(url): return _m.urlparse(url)
    monkeypatch.setattr(_m, "_fetch_guarded", fake_guarded)
    monkeypatch.setattr(_m, "_assert_public_url", public_ok)
    monkeypatch.setattr(_m, "get_inventory", fake_inventory)
    _m._gap_cache.clear(); _m._rl_hits.clear()
    r=client.post("/api/gap", json={"url":"https://comp.example.com"})
    assert r.status_code==200, r.text
    urls={g["url"] for g in r.json()["gaps"]}
    assert urls=={"https://comp.example.com/good-post","http://comp.example.com/plain-http-post"}, urls
    _m._rl_hits.clear()

def test_sec_review_wiki_candidate_url_validation():
    # The opensearch article URL is rendered as an href downstream; only
    # https://en.wikipedia.org URLs may survive fetch_wikipedia_candidates.
    class FakeResp:
        status_code=200
        def json(self):
            return ["chatgpt",
                    ["ChatGPT","ChatGPT (poisoned)"],
                    ["d","d"],
                    ["https://en.wikipedia.org/wiki/ChatGPT","javascript:alert(1)"]]
    class FakeClient:
        async def get(self, url, **kw): return FakeResp()
    cands=asyncio.run(_m.fetch_wikipedia_candidates(FakeClient(), "chatgpt"))
    assert cands==[("ChatGPT","https://en.wikipedia.org/wiki/ChatGPT")], cands

def test_sec_review_sources_rate_limit(monkeypatch):
    # /api/sources fans out to 7 live upstream checks per call; it joined
    # the rate-limit map in the complete security review (30/min per IP).
    async def fake_check(client_, name): return True
    monkeypatch.setattr(_m, "check_source", fake_check)
    _m._rl_hits.clear()
    hdr={"X-Forwarded-For":"198.51.100.23"}
    codes=[client.get("/api/sources", headers=hdr).status_code for _ in range(32)]
    assert codes[:30]==[200]*30, codes
    assert codes[30]==429 and codes[31]==429, codes
    _m._rl_hits.clear()
