# SUPER WEB & AI Marketing Budget Optimization Agent (`hac2.0`)

WEB URL:   https://super-web-marketing-agent.vercel.app

Two integrated systems in one workspace:
1. **AI Marketing Budget Optimization Agent (`code/`)** — deterministic SQLite/CSV budget optimizer with greedy + exact/heuristic bundle solver, evidence status tracking, A/B testing statistics, Pillow/OpenCV creative analysis, independent SQLite audit, and `google-genai` Gemini rationale rewriting with strict dollar-consistency validation.
2. **SUPER WEB (`backend/` + `frontend/`)** — autonomous multi-LLM AI agent platform built with FastAPI, SQLite, SSE/WebSocket streaming, SSRF-safe web research, REST API connector registry, TF-IDF vector memory, document/CSV intelligence, workflow approval gates, and a colorful Next.js 15 frontend with 12 routes.

> **Live Status:**
> - **Google Gemini API Connection:** **`CONNECTED`** (`gemini-3.5-flash-lite`, verified via `python -m code.gemini_check` with key stored safely in gitignored `.env`).
> - **Official HackerRank Orchestrate Dataset & Evaluation:** **`BLOCKED`** (`dataset/` is empty; no synthetic official results generated).

## Quick Setup (Windows PowerShell)

### 1. Environment Variables
```powershell
Copy-Item .env.example .env
# Edit .env and add your own GEMINI_API_KEY (never commit .env!)
```
`.env` is excluded in `.gitignore`.

### 2. Backend & Marketing Optimizer Dependencies
```powershell
# Virtual environment already exists at .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

### 3. Google Gemini API Setup & Smoke Test
Set `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-2.5-flash` in `.env`, then test live connectivity without needing any dataset:
```powershell
.\.venv\Scripts\python.exe -m code.gemini_check
# or:
.\.venv\Scripts\python.exe -m code.main --test-gemini
```
- Exit `0` / `CONNECTED`: live Gemini API succeeded.
- Exit `2` / `NOT_CONFIGURED`: `GEMINI_API_KEY` missing.
- Exit `1` / `FAILED`: classified error (`invalid_api_key`, `rate_limit`, `timeout`, `network_error`, `api_error`) with key redaction.

**Online vs Offline Execution:**
- Online Gemini mode: set `LLM_PROVIDER=gemini` (or `auto`) with `GEMINI_API_KEY` configured.
- Offline deterministic fallback: set `LLM_PROVIDER=off` (no external calls; deterministic rationale only).

**Troubleshooting:**
- `invalid_api_key`: verify key in Google AI Studio and ensure no trailing quotes/spaces in `.env`.
- `rate_limit`: retry later or reduce concurrency; agent falls back deterministically.
- `timeout`: raise `LLM_TIMEOUT_SECONDS` in `.env`.
- `npm` blocked by PowerShell execution policy: invoke `npm.cmd` instead of `npm`.

### 4. Start SUPER WEB (Backend + Frontend)
```powershell
# Terminal 1 — FastAPI Backend (http://127.0.0.1:8000, Swagger docs at /docs)
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Next.js Frontend (http://localhost:3000)
cd frontend
npm.cmd install
npm.cmd run dev
```

Or via Docker Compose:
```powershell
docker compose up --build
```

## Automated Tests

```powershell
# Marketing Budget Optimization Agent + Gemini tests (24 tests)
.\.venv\Scripts\python.exe -m pytest code/tests -v

# SUPER WEB Backend + SSRF + Auth + Memory + Workflows + Orchestrator tests (8 tests)
.\.venv\Scripts\python.exe -m pytest backend/tests -v

# Frontend production build check
cd frontend; npm.cmd run build
```

## Marketing Agent Commands
```powershell
.\.venv\Scripts\python.exe -m code.main --mode hybrid
.\.venv\Scripts\python.exe -m code.demo
.\.venv\Scripts\python.exe -m code.evaluation.main
.\.venv\Scripts\python.exe -m code.evaluation.independent_audit
```

## Key Safety Guarantees
- **Financial authority:** Deterministic optimizer (`code/optimizer.py`) owns all allocations; LLMs cannot modify budget numbers.
- **No fabricated data:** Missing evidence remains `unavailable` / `pending`; official evaluation stays `BLOCKED` while `dataset/` is empty.
- **SSRF protection:** Blocks localhost, loopback, private, link-local, metadata, reserved IPs, non-HTTP(S) schemes, and unsafe redirects.
- **Code & workflow safety:** Arbitrary generated code is never executed on the host; workflows enforce explicit user approval gates before external actions.
- **No secret exposure:** API keys live only in `.env`/environment and are redacted from error messages and never returned to the frontend.
