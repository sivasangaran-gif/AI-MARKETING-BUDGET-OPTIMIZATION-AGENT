"""Environment-driven configuration for SUPER WEB FastAPI backend."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)


def _csv_list(raw: str, default: list[str]) -> list[str]:
    items = [x.strip() for x in raw.split(",") if x.strip()]
    return items or default


@dataclass(frozen=True, slots=True)
class BackendSettings:
    project_root: Path
    db_path: Path
    uploads_dir: Path
    charts_dir: Path
    secret_key: str
    cors_origins: list[str]
    rate_limit_per_min: int
    max_upload_mb: int
    max_agent_iterations: int
    task_timeout_seconds: int
    llm_timeout_seconds: int
    llm_max_retries: int
    default_llm_provider: str
    gemini_api_key: str | None
    gemini_model: str
    openai_api_key: str | None
    openai_model: str
    openai_compat_base_url: str | None
    openai_compat_api_key: str | None
    openai_compat_model: str | None
    ollama_host: str
    ollama_model: str
    session_ttl_hours: int


def get_backend_settings() -> BackendSettings:
    load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)
    is_vercel = os.getenv("VERCEL") == "1"
    data_dir = Path("/tmp/superweb_data") if is_vercel else (PROJECT_ROOT / "data")
    db_raw = os.getenv("SUPERWEB_DB_PATH", str(data_dir / "superweb.sqlite")).strip()
    db_path = Path(db_raw)
    if not db_path.is_absolute():
        db_path = (data_dir / db_path.name) if is_vercel else (PROJECT_ROOT / db_path).resolve()

    uploads_dir = Path(os.getenv("SUPERWEB_UPLOADS_DIR", str(data_dir / "uploads")))
    if not uploads_dir.is_absolute():
        uploads_dir = (data_dir / "uploads") if is_vercel else (PROJECT_ROOT / uploads_dir).resolve()
    charts_dir = Path(os.getenv("SUPERWEB_CHARTS_DIR", str(data_dir / "charts")))
    if not charts_dir.is_absolute():
        charts_dir = (data_dir / "charts") if is_vercel else (PROJECT_ROOT / charts_dir).resolve()

    secret_key = os.getenv("SUPERWEB_SECRET_KEY", "").strip()
    if not secret_key:
        # Ephemeral dev fallback; set SUPERWEB_SECRET_KEY in production.
        secret_key = secrets.token_hex(32)

    return BackendSettings(
        project_root=PROJECT_ROOT,
        db_path=db_path,
        uploads_dir=uploads_dir,
        charts_dir=charts_dir,
        secret_key=secret_key,
        cors_origins=_csv_list(
            os.getenv("SUPERWEB_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"),
            ["http://localhost:3000", "http://127.0.0.1:3000"],
        ),
        rate_limit_per_min=max(10, int(os.getenv("SUPERWEB_RATE_LIMIT_PER_MIN", "120"))),
        max_upload_mb=max(1, int(os.getenv("SUPERWEB_MAX_UPLOAD_MB", "15"))),
        max_agent_iterations=max(1, min(20, int(os.getenv("SUPERWEB_MAX_AGENT_ITERATIONS", "8")))),
        task_timeout_seconds=max(5, int(os.getenv("SUPERWEB_TASK_TIMEOUT_SECONDS", "90"))),
        llm_timeout_seconds=max(5, int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))),
        llm_max_retries=max(0, min(4, int(os.getenv("LLM_MAX_RETRIES", "2")))),
        default_llm_provider=os.getenv("LLM_PROVIDER", "auto").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip() or None,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip() or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o").strip(),
        openai_compat_base_url=os.getenv("OPENAI_COMPAT_BASE_URL", "").strip() or None,
        openai_compat_api_key=os.getenv("OPENAI_COMPAT_API_KEY", "").strip() or None,
        openai_compat_model=os.getenv("OPENAI_COMPAT_MODEL", "").strip() or None,
        ollama_host=(os.getenv("OLLAMA_HOST") or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
        session_ttl_hours=max(1, int(os.getenv("SUPERWEB_SESSION_TTL_HOURS", "72"))),
    )
