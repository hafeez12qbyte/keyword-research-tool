# Keyword Research Tool — $0 MVP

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
Deploy copy: `deploy/` is a self-contained Vercel app (Vite root + `api/index.py`, `vercel.json` rewrites `/api/(.*)` -> `/api/index`, SPA fallback, maxDuration 60). Not deployed yet — deploy only on Hafeez's word.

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

## Scoring (documented heuristics, estimates only)
- **Difficulty 0–100:** base by word count (1:85, 2:70, 3:55, 4:40, 5+:28); question −10; comparison −5; commercial head term (best/top/buy/price, ≤4 words) +12; transactional +5; clamped 5–95.
- **Opportunity 0–100:** 0.65×(100−difficulty) + intent fit (Informational +18, Commercial +12, Transactional +2, Navigational −12) + long-tail bonus (≥4 words: +10) + question bonus +8; clamped 0–100.
- **Intent:** rule-based (Transactional / Commercial / Navigational / Informational). **Type:** seed / question / comparison / commercial / long-tail / core. **Cluster:** grouped by theme (Questions & How-To, Comparisons, Free, Best/Top Picks, Guides & Tutorials, Fresh/2026, "For <audience>", else first non-seed theme word, seed itself = Core Topic).

## API
- `GET /api/health` · `GET /api/sources` (live check of upstream sources)
- `POST /api/research {seed}` → keywords[] + stats (total / questions / avg_opportunity / clusters — computed from the same rows, so they reconcile) · seed <3 chars → 400
- `POST /api/brief {keyword, related_questions?}` → 3 title options, meta description (≤155 chars), H1, 8-point H2 outline, 5 FAQ questions, SoloBiz internal-link note

## Frontend features
Seed search with loading/error states; stats header; filters (text, intent, type, min opportunity); sortable table; cluster grouping toggle; save keywords (localStorage); CSV export of filtered rows; click a keyword → blog brief panel; honest UI note: "No fake volume — scores are estimates from free signals." Design: deep indigo #1e1b4b + amber #fbbf24, responsive/mobile layout.

## QA results (2026-12-06)
- Backend pytest: **4/4 passed** in `backend/` AND **4/4 passed** against `deploy/api/index.py` (health, research shape + scoring bounds + stats↔rows reconcile, brief shape + meta ≤155, bad input 400/422).
- Live smoke, seed `ai tools for freelancers` (~3s): **84 keywords** — sources google + youtube + bing; 21 questions; avg opportunity 72.1; types: commercial 31, long-tail 28, question 21, core 3, seed 1. (Counts vary slightly run to run — autocomplete is live data.)
- Live uvicorn smoke: /api/health, /api/sources (all 3 live), /api/brief, and 400 on short seed all verified.
- `npm run build`: ✅ frontend/ and ✅ deploy/.

## Limitations
- No search volume / CPC (paid data — deliberately not faked). No Google Trends signal.
- Autocomplete results vary by time/region and are not personalised; Bing availability is inconsistent (see above).
- Difficulty/Opportunity are relative heuristics for prioritising blog topics, not SERP measurements.
- Saved list is per-browser localStorage only; no accounts/backend storage.
