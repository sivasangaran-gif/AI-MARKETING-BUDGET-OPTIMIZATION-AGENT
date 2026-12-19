"""Centralized logging configuration and boundary error handling helpers."""

from __future__ import annotations

import json
import logging
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterator

from .exceptions import AppError

DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class JsonLogFormatter(logging.Formatter):
    """Single-line JSON log formatter for structured logs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _build_formatter(json_output: bool) -> logging.Formatter:
    if json_output:
        return JsonLogFormatter()
    return logging.Formatter(fmt=DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)


def configure_logging(
    *,
    level: str = "INFO",
    log_dir: Path | None = None,
    log_file: str | None = None,
    json_output: bool = False,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> logging.Logger:
    """Configure the root logger idempotently for console and optional file output."""
    normalized_level = level.strip().upper()
    if normalized_level not in VALID_LOG_LEVELS:
        raise ValueError(
            f"Unsupported log level {level!r}. Expected one of: {sorted(VALID_LOG_LEVELS)}"
        )

    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, normalized_level))

    # Remove previously attached project handlers so repeated calls stay idempotent.
    for handler in list(root_logger.handlers):
        if getattr(handler, "_hac_managed", False):
            root_logger.removeHandler(handler)
            handler.close()

    formatter = _build_formatter(json_output)

    console_handler = logging.StreamHandler(stream=sys.stderr)
    console_handler.setFormatter(formatter)
    console_handler._hac_managed = True  # type: ignore[attr-defined]
    root_logger.addHandler(console_handler)

    if log_dir is not None and log_file:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_path = log_dir / log_file
        file_handler = RotatingFileHandler(
            file_path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler._hac_managed = True  # type: ignore[attr-defined]
        root_logger.addHandler(file_handler)

    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger."""
    return logging.getLogger(name)


def install_exception_hook(logger: logging.Logger | None = None) -> None:
    """Install a global sys.excepthook that logs uncaught exceptions."""
    target_logger = logger or logging.getLogger("app.uncaught")

    def _hook(exc_type: type[BaseException], exc_value: BaseException, exc_tb: object) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)  # type: ignore[arg-type]
            return
        if isinstance(exc_value, AppError):
            target_logger.error(
                "Unhandled application error: %s",
                exc_value,
                exc_info=(exc_type, exc_value, exc_tb),  # type: ignore[arg-type]
            )
        else:
            target_logger.critical(
                "Unhandled unexpected exception: %s",
                exc_value,
                exc_info=(exc_type, exc_value, exc_tb),  # type: ignore[arg-type]
            )

    sys.excepthook = _hook


@contextmanager
def error_boundary(operation: str, logger: logging.Logger) -> Iterator[None]:
    """Log and re-raise errors occurring inside a named operation boundary."""
    try:
        yield
    except AppError as exc:
        logger.error("Operation %r failed with %s: %s", operation, exc.code, exc.message)
        raise
    except Exception:
        logger.exception("Operation %r failed with an unexpected error.", operation)
        raise
