"""Response validation helpers for Universal API Client."""

from __future__ import annotations

from typing import Any


def validate_json_keys(payload: Any, required_keys: list[str]) -> tuple[bool, list[str]]:
    if not isinstance(payload, dict):
        return False, ["Expected JSON object response."]
    missing = [k for k in required_keys if k not in payload]
    return (len(missing) == 0), [f"Missing key: {k}" for k in missing]


def classify_http_error(status_code: int) -> str:
    if status_code == 401:
        return "unauthorized"
    if status_code == 403:
        return "forbidden"
    if status_code == 404:
        return "not_found"
    if status_code == 429:
        return "rate_limit"
    if 500 <= status_code < 600:
        return "server_error"
    if status_code >= 400:
        return "client_error"
    return "ok"
