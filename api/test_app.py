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
