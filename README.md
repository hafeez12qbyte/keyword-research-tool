# Keyword Research Tool — $0 MVP (v2.1 scoring)

Free keyword research for blogging, built for the SoloBiz AI Tools blog. **No fake numbers:** there is NO exact search volume or CPC anywhere — those require paid databases (Ahrefs/Semrush/DataForSEO). Difficulty and Opportunity are documented heuristic *estimates* from free signals.

## Run locally
Backend:
```
cd backend
pip install -r requirements.txt
uvicorn app:app --port 8000
```
Frontend (new terminal):
```
cd frontend
npm install
npm run dev   # http://localhost:5173, proxies /api -> :8000
```
Deploy copy: `deploy/` is a self-contained Vercel app (Vite root + `api/index.py`, `vercel.json` rewrites `/api/(.*)` -> `/api/index`, SPA fallback, maxDuration 60). It is what the GitHub repo holds and is LIVE on Vercel (auto-redeploys on push to main).

## Data sources — tested live 2026-12-06 from the build VM
| Source | Endpoint | Result |
|---|---|---|
| Google Suggest | suggestqueries.google.com/complete/search?client=firefox | ✅ WORKED (200) |
| YouTube Suggest | same, ds=yt | ✅ WORKED (200, sparse) |
| Bing | api.bing.com/osjson.aspx | ⚠️ MIXED — plain urllib probe returned 204/empty; through the app's httpx client it returned suggestions in the live smoke test. Handled gracefully either way. |
| DuckDuckGo ac | duckduckgo.com/ac | ✅ also responded in probing, not wired in (kept to the three specified sources) |
| Google Trends | — | ❌ Omitted: no reliable lightweight $0 endpoint responded quickly. Opportunity Score therefore uses heuristics only. |

Expansion per search (bounded, 55 upstream calls max, concurrent via httpx, 6s per-call timeout, per-source failure never crashes the search): seed + 8 question prefixes (how/what/why/when/which/best/can/is) + 12 modifiers (best/free/top/tutorial/examples/checklist/guide/tips/vs/alternative/2026/for beginners) + 12 a–z letter samples = 33 Google queries, first 14 also to YouTube, first 8 also to Bing.

Note on this VM: its egress proxy uses a self-signed cert chain and a NO_PROXY value httpx cannot parse, so the backend passes the env proxy explicitly with the system CA bundle (`ssl.create_default_context()`). On a normal machine / Vercel the proxy env is unset and it connects directly — same code path.

## Scoring v2 (documented heuristics, estimates only)
v1's scoring had three proven flaws (from a real 495-row export, seed `chatgpt`): 95 keywords tied at opportunity 89, every question had difficulty exactly 18, and clustering produced 119 clusters including 1-item junk names. v2 fixes all three:

- **Difficulty 0–100 — varies per keyword:** base by word count (1:88, 2:74, 3:60, 4:48, 5:38, 6:31, 7:26, 8+:22); specificity (each content word beyond 2: −2, cap −6); competition signals: +4 per extra source (cap +8), commercial modifier +10/+6/+3 by length, year term +4, transactional +5, navigational +12, question −6, comparison −8, head-term likeness (seed + ≤1 extra word: +14; +2 words: +6), autocomplete rank (+4 at rank 0 → +0 at rank 4+); clamped 5–95.
- **Relevance 0–100 (new, returned as `relevance_score`):** start 55; +6 exact seed-phrase containment (+3 all seed words, −8 partial, −18 none); +7 per extra source (cap +14); autocomplete rank (+6 at rank 0 → +0 at rank 6+); blog-fit words +5 each (cap +20) plus phrases ("worth it" +6, "how to" +4); year +4; "for \<audience\>" +8 for a known audience / +3 otherwise; product vocab +4 each (cap +8). Penalties: off-topic category (sports / gaming / entertainment / emergency services) −30 per category **unless the seed itself belongs to that category**, geo-specific word −34 (unless the seed has one), digit+time-unit giveaway phrasing ("\<n\> year free …") −18, navigational intent −12; clamped 0–100. **v2.1 adds:** a non-English language word (hindi, urdu, spanish, bangla, arabic, korean, ~70 names) −34 **unless the seed names that language** — the blog is English, so e.g. "ai tools tutorial for beginners in hindi" no longer rides its tutorial/beginner bonuses into the top ranks.
- **Opportunity 0–100:** 0.5×(100−difficulty) + intent fit (Informational +10, Commercial +13, Transactional +3, Navigational −12) + (relevance−55)×0.6 + long-tail bonus (≥5 words: +4; ≥7: +2) + comparison bonus +6; clamped 0–100.
- **Intent:** rule-based (Transactional / Commercial / Navigational / Informational). **Type:** seed / question / comparison / commercial / long-tail / core.
- **Clusters — FIXED taxonomy of exactly 12 names:** Questions & How-To · Comparisons · Best & Top Picks · Pricing & Plans · Free & Alternatives · Guides & Tutorials · Business & Work · Models & Features · Downloads & Access · Prompts & Use Cases · News & 2026 · Other. Every keyword gets exactly one cluster, chosen by the first matching rule in that priority order (access → pricing → comparison → free → business → prompts → guides → models → news → best/lists → question → other). **v2.1 widened coverage inside the same 12 names** (no new clusters): audiences & sectors (students, teachers, healthcare, interviews, customer service…), brands & platforms (chatgpt, claude, gemini, excel, capcut… — ignored when the word is part of the seed itself), list/directory phrasing (list, directory, marketplace, "starting with"…), definitional phrases ("what is/are", meaning, explained), comparison forms (similar to, like X, comparison), sale events (black friday, gift, discounts), and plurals throughout. On Hafeez's real v2 export (seed `ai tools`, 442 rows) 'Other' was 120 rows (27%); re-scored with v2.1 rules it is 8 rows (1.8%).

## API
- `GET /api/health` · `GET /api/sources` (live check of upstream sources)
- `POST /api/research {seed}` → keywords[] + stats (total / questions / avg_opportunity / clusters — computed from the same rows, so they reconcile) · seed <3 chars → 400
- `POST /api/brief {keyword, related_questions?}` → 3 title options, meta description (≤155 chars), H1, 8-point H2 outline, 5 FAQ questions, SoloBiz internal-link note

## Frontend features
Seed search with loading/error states; stats header; filters (text, intent, type, min opportunity); sortable table (including a **Relevance column, v2.1** — v2 computed `relevance_score` but the UI never showed it); cluster grouping toggle; save keywords (localStorage); CSV export of filtered rows (**now including `relevance_score`, after `opportunity_score`**); click a keyword → blog brief panel; honest UI note: "No fake volume — scores are estimates from free signals." Design: deep indigo #1e1b4b + amber #fbbf24, responsive/mobile layout.

## QA results
**v1 (2026-12-06):** Backend pytest 4/4 in `backend/` and `deploy/`; live smoke `ai tools for freelancers`: 84 keywords, avg opportunity 72.1; `npm run build` ✅ frontend/ and deploy/.

**v2 (2026-12-06):** Backend pytest **8/8 passed** in `backend/` AND **8/8 passed** against `deploy/api/index.py` (original 4 + new v2 tests: question difficulty varies, junk scores below good, seed-category guard, clusters ⊆ taxonomy). Regression on a fresh live `chatgpt` research run (493 rows, TestClient):
- Distinct difficulty values among question keywords: **44** (v1: effectively 1 dominant value, 18) — requirement ≥5 ✅
- Share of rows at the single most common opportunity score: **8.1%** (v1: 95/495 = 19.2% at 89) — requirement <15% ✅
- Cluster count: **exactly 12**, all from the fixed taxonomy (v1: 119) ✅
- Named junk examples all in the **bottom half** by opportunity (live ranks 251–311 of ~494): "can chatgpt call the police" (opp 34), "can chatgpt win the ucl" (34), "can chatgpt win the world cup" (38), "can chatgpt make a roblox game" (40), "what chatgpt 1 year free give malta" (35). Named good examples all in the **top ~11%**: "is chatgpt plus worth it 2026" (66), "chatgpt vs claude vs gemini" (68), "best chatgpt prompts for business" (60), "chatgpt free vs paid" (61) ✅
- Stats header still reconciles with rows; all scores within 0–100; avg opportunity 40.8 ✅
- `npm run build`: ✅ deploy/ (frontend unchanged by v2).

**v2.1 (2026-12-06):** Driven by Hafeez's second real export (seed `ai tools`, 442 rows), which exposed three v2 leftovers: `relevance_score` was computed but never shown/exported, a Hindi tutorial keyword ranked ~7th (opp 74) on an English blog, and 'Other' held 27% of rows. Backend pytest **11/11 passed** in `backend/` AND **11/11** in `deploy/` (v2's 8 + 3 new: language penalty ≥30 relevance points, seed-language guard, wider cluster coverage cases). Live TestClient regressions:
- Seed `ai tools` (441–442 rows): **'Other' 2.3%** (requirement <15%), 11 clusters used of the 12-name taxonomy; "ai tools tutorial for beginners in hindi" fell from opp 74 / rank ~7 to **opp 54 / rank 228 of 441 — out of the top 25%** ✅, and **zero** language-named keywords remain in the top 25%.
- Seed `chatgpt` (495–496 rows): **12 clusters** (≤14 ✅), 'Other' also down to 10.1%; the v2 junk set is still all in the bottom half (ranks 250–310: police 34, ucl 34, world cup 38, roblox 40, malta 35) and the good set still in the top ~11% (ranks 13–56: vs claude vs gemini 68, plus worth it 2026 66, free vs paid 61, prompts for business 60) ✅; 43 distinct difficulty values among questions; most-common opportunity share 8.3%.
- `npm run build`: ✅ `frontend/` and `deploy/` (bundle verified to contain the Relevance column and the new CSV header).

## Limitations
- No search volume / CPC (paid data — deliberately not faked). No Google Trends signal.
- Autocomplete results vary by time/region and are not personalised; Bing availability is inconsistent (see above).
- Difficulty/Opportunity are relative heuristics for prioritising blog topics, not SERP measurements.
- Saved list is per-browser localStorage only; no accounts/backend storage.
