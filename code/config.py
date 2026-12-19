"""Runtime configuration loaded from environment variables.

Contains only project infrastructure settings (paths, logging, and LLM mode).
Dataset schema rules and campaign constraints are intentionally omitted until
the original challenge dataset and instructions are recovered.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .exceptions import ConfigurationError
from .logging_config import VALID_LOG_LEVELS

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ALLOWED_LLM_PROVIDERS = frozenset({"auto", "gemini", "openai", "ollama", "off"})


def _load_dotenv_if_available(env_path: Path) -> None:
    """Load variables from .env via python-dotenv if installed and file exists."""
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(dotenv_path=env_path, override=False)


def _parse_bool(value: str, *, default: bool = False) -> bool:
    normalized = value.strip().lower()
    if not normalized:
        return default
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(
        f"Invalid boolean value {value!r}. Expected true/false.",
        context={"value": value},
    )


def _parse_int(value: str, *, name: str, minimum: int = 0) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigurationError(
            f"Environment variable {name} must be an integer, got {value!r}.",
            context={"variable": name, "value": value},
        ) from exc
    if parsed < minimum:
        raise ConfigurationError(
            f"Environment variable {name} must be >= {minimum}, got {parsed}.",
            context={"variable": name, "value": parsed, "minimum": minimum},
        )
    return parsed


def _resolve_path(raw_path: str, base_dir: Path) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else (base_dir / path).resolve()


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable application settings."""

    project_root: Path
    dataset_dir: Path
    media_dir: Path
    output_dir: Path
    output_csv_path: Path
    log_dir: Path
    log_level: str
    log_json: bool
    log_file: str | None
    llm_provider: str
    llm_timeout_seconds: int
    llm_max_retries: int
    gemini_api_key: str | None
    gemini_model: str
    openai_api_key: str | None
    openai_model: str
    ollama_host: str
    ollama_model: str

    @property
    def ollama_base_url(self) -> str:
        """Alias for ``ollama_host`` for backward compatibility."""
        return self.ollama_host


def load_settings(env_file: Path | None = None) -> Settings:
    """Load and validate application settings from environment variables."""
    target_env = env_file if env_file is not None else (PROJECT_ROOT / ".env")
    _load_dotenv_if_available(target_env)

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigurationError(
            f"Invalid LOG_LEVEL {log_level!r}. Expected one of {sorted(VALID_LOG_LEVELS)}.",
            context={"LOG_LEVEL": log_level},
        )

    llm_provider = os.getenv("LLM_PROVIDER", "auto").strip().lower()
    if llm_provider not in ALLOWED_LLM_PROVIDERS:
        raise ConfigurationError(
            f"Invalid LLM_PROVIDER {llm_provider!r}. "
            f"Expected one of {sorted(ALLOWED_LLM_PROVIDERS)}.",
            context={"LLM_PROVIDER": llm_provider},
        )

    log_json = _parse_bool(os.getenv("LOG_JSON", "false"), default=False)
    log_file_raw = os.getenv("LOG_FILE", "app.log").strip()
    log_file = log_file_raw or None

    llm_timeout_seconds = _parse_int(
        os.getenv("LLM_TIMEOUT_SECONDS", "30"),
        name="LLM_TIMEOUT_SECONDS",
        minimum=1,
    )
    llm_max_retries = _parse_int(
        os.getenv("LLM_MAX_RETRIES", "2"),
        name="LLM_MAX_RETRIES",
        minimum=0,
    )

    dataset_dir = _resolve_path(os.getenv("DATASET_DIR", "dataset"), PROJECT_ROOT)
    media_dir = _resolve_path(os.getenv("MEDIA_DIR", "media"), PROJECT_ROOT)
    output_dir = _resolve_path(os.getenv("OUTPUT_DIR", "output"), PROJECT_ROOT)
    output_csv_path = _resolve_path(os.getenv("OUTPUT_CSV_PATH", "output.csv"), PROJECT_ROOT)
    log_dir = _resolve_path(os.getenv("LOG_DIR", "logs"), PROJECT_ROOT)
    ollama_host = (
        os.getenv("OLLAMA_HOST")
        or os.getenv("OLLAMA_BASE_URL")
        or "http://localhost:11434"
    ).strip()

    return Settings(
        project_root=PROJECT_ROOT,
        dataset_dir=dataset_dir,
        media_dir=media_dir,
        output_dir=output_dir,
        output_csv_path=output_csv_path,
        log_dir=log_dir,
        log_level=log_level,
        log_json=log_json,
        log_file=log_file,
        llm_provider=llm_provider,
        llm_timeout_seconds=llm_timeout_seconds,
        llm_max_retries=llm_max_retries,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip() or None,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip() or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        ollama_host=ollama_host,
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
    )
