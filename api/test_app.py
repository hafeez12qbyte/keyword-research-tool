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
    assert names==["google","youtube","bing","duckduckgo"], names

def test_v3_deep_flag_and_queries(monkeypatch):
    assert len(_m.build_queries("ai tools", deep=True))>len(_m.build_queries("ai tools"))
    assert len(_m.build_queries("ai tools", deep=True))==73
    assert len(_m.build_queries("ai tools"))==33
    async def no_google(client, q, ds=None): return []
    async def no_bing(client, q): return []
    async def no_ddg(client, q): return []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", no_google)
    monkeypatch.setattr(_m, "fetch_bing", no_bing)
    monkeypatch.setattr(_m, "fetch_ddg", no_ddg)
    monkeypatch.setattr(_m, "get_posts", no_posts)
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
    async def fake_trends(client): return _m.parse_trends(SAMPLE_TRENDS_RSS)
    monkeypatch.setattr(_m, "get_trends", fake_trends)
    r=client.get("/api/trends"); assert r.status_code==200
    assert len(r.json()["trends"])==2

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
    async def fake_google(client, q, ds=None):
        return ["chatgpt vs claude vs gemini"] if q=="chatgpt" and ds is None else []
    async def no_other(client, q): return []
    async def fake_posts(client): return list(SAMPLE_POSTS)
    monkeypatch.setattr(_m, "fetch_google", fake_google)
    monkeypatch.setattr(_m, "fetch_bing", no_other)
    monkeypatch.setattr(_m, "fetch_ddg", no_other)
    monkeypatch.setattr(_m, "get_posts", fake_posts)
    r=client.post("/api/research", json={"seed":"chatgpt"})
    assert r.status_code==200
    rows={x["keyword"]:x for x in r.json()["keywords"]}
    row=rows.get("chatgpt vs claude vs gemini")
    assert row is not None and row["covered_by"] is not None
    assert row["covered_by"]["url"]==SAMPLE_POSTS[0]["url"]
    assert r.json()["stats"]["covered"]>=1

def test_v3_brief_internal_links_mocked(monkeypatch):
    async def fake_posts(client): return list(SAMPLE_POSTS)
    monkeypatch.setattr(_m, "get_posts", fake_posts)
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
    async def no_google(client, q, ds=None): return []
    async def no_other(client, q): return []
    async def no_posts(client): return []
    monkeypatch.setattr(_m, "fetch_google", no_google)
    monkeypatch.setattr(_m, "fetch_bing", no_other)
    monkeypatch.setattr(_m, "fetch_ddg", no_other)
    monkeypatch.setattr(_m, "get_posts", no_posts)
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
