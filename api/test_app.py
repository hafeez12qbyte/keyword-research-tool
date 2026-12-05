import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from fastapi.testclient import TestClient
try:
    from app import app as _a
except Exception:
    from index import app as _a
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
        assert x["word_count"]==len(x["keyword"].split())
        assert x["intent"] in ("Informational","Commercial","Transactional","Navigational")
        assert x["sources"]

def test_brief():
    r=client.post("/api/brief", json={"keyword":"ai tools for freelancers","related_questions":["how ai tools for freelancers work"]})
    assert r.status_code==200; d=r.json()
    assert len(d["meta_description"])<=155
    assert len(d["titles"])>=3 and 6<=len(d["outline"])<=8 and len(d["faqs"])>=3
