"""Project-wide exception hierarchy for structured error handling.

All exceptions derive from ``AppError`` so top-level entrypoints can catch,
log, and report domain failures consistently with contextual metadata.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base exception for all application errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "APP_ERROR",
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.context = dict(context) if context else {}

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of this error."""
        return {
            "error_type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "context": self.context,
        }

    def __str__(self) -> str:
        if not self.context:
            return f"[{self.code}] {self.message}"
        return f"[{self.code}] {self.message} | context={self.context}"


class ConfigurationError(AppError):
    """Raised when environment variables or settings are invalid."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="CONFIG_ERROR", context=context)


class DatasetNotFoundError(AppError):
    """Raised when required source dataset files are missing."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="DATASET_NOT_FOUND", context=context)


class DatabaseError(AppError):
    """Raised when read-only SQLite retrieval or validation fails."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="DATABASE_ERROR", context=context)


class ValidationError(AppError):
    """Raised when input data, schema, or output contracts fail validation."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="VALIDATION_ERROR", context=context)


class OptimizationError(AppError):
    """Raised when budget optimization cannot satisfy execution invariants."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="OPTIMIZATION_ERROR", context=context)


class CreativeAnalysisError(AppError):
    """Raised when image or video analysis encounters an unrecoverable error."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="CREATIVE_ANALYSIS_ERROR", context=context)


class LLMProviderError(AppError):
    """Raised when an LLM provider request fails or returns invalid output."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LLM_PROVIDER_ERROR", context=context)


class AuditError(AppError):
    """Raised when independent audit verification fails."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="AUDIT_ERROR", context=context)
