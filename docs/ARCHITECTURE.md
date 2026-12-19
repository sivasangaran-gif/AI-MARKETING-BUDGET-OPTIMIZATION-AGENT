# SUPER WEB & Marketing Optimizer Architecture

## Integrated Platform Layers

1. **Preserved Deterministic Marketing Budget Optimization Agent (`code/`)**
   - Strictly owns all financial allocations, secondary metric gating, evidence status lifecycle, A/B z-test statistics, and independent SQLite auditing.
   - Exposed to SUPER WEB as a read/execute bridge (`run_marketing_optimizer_tool`) with LLMs forbidden from altering allocations.

2. **SUPER WEB FastAPI Backend (`backend/`)**
   - `config.py`: env-driven runtime settings (no hardcoded secrets)
   - `database/db.py`: thread-safe SQLite store with WAL, FK enforcement, migrations & indexes (PostgreSQL-ready SQL)
   - `security/`: `scrypt` salted password hashing & bearer sessions (`auth.py`), DNS-resolving SSRF protection (`ssrf.py`), sliding-window rate limiter & file upload validation (`rate_limit.py`)
   - `llm/registry.py`: Gemini (`google-genai`), OpenAI, OpenAI-compatible, Ollama, and deterministic offline fallback with usage/cost tracking
   - `search/web_search.py`: Gemini Google Search grounding + SSRF-safe HTML extractor, deduplication, and authority ranking
   - `memory/manager.py`: SQLite persistence + local TF-IDF cosine vector retrieval
   - `tools/registry.py`: REST API connector registry (masked secrets, health stats), document extraction (PDF/DOCX/TXT/CSV/XLSX/JSON/Images), CSV stats + Matplotlib charts, and marketing optimizer bridge
   - `agents/orchestrator.py`: 10 specialized agents (`PlannerAgent`, `ResearchAgent`, `WebAgent`, `ApiAgent`, `CodingAgent`, `DataAnalysisAgent`, `DocumentAgent`, `AutomationAgent`, `VerificationAgent`, `ResponseAgent`) with live SSE event streaming, cancellation, bounded iterations, and timeouts
   - `workflows/engine.py`: Sequential workflows with explicit approval gates

3. **SUPER WEB Next.js Frontend (`frontend/`)**
   - Next.js 15 App Router, TypeScript, Tailwind CSS, Framer Motion, Lucide icons
   - Bright colorful light glassmorphism theme across 12 live routes (`/`, `/chat`, `/agents`, `/research`, `/apis`, `/models`, `/memory`, `/history`, `/workflows`, `/analytics`, `/settings`, `/auth`)
