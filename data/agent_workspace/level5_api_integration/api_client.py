"""Hardened HTTP API client with retries, timeouts, auth checks, and health tracking."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from api_validator import classify_http_error


class APIClient:
    def __init__(self, *, timeout_seconds: float = 10.0, max_retries: int = 1) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.stats: dict[str, dict[str, Any]] = {}

    def request(
        self,
        url: str,
        *,
        method: str = "GET",
        json_body: dict[str, Any] | None = None,
        auth_env_var: str | None = None,
        requires_auth: bool = False,
    ) -> dict[str, Any]:
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return {"ok": False, "error_type": "invalid_url", "error": f"Invalid URL: {url}"}

        headers: dict[str, str] = {}
        if requires_auth:
            token = os.getenv(auth_env_var or "", "").strip()
            if not token:
                return {"ok": False, "error_type": "missing_credentials", "error": f"Env var '{auth_env_var}' not set."}
            headers["Authorization"] = f"Bearer {token}"

        last_err: dict[str, Any] = {"ok": False, "error_type": "unknown", "error": "No attempt made"}
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    if method.upper() == "POST":
                        resp = client.post(url, json=json_body, headers=headers)
                    else:
                        resp = client.get(url, headers=headers)
                lat = round((time.perf_counter() - start) * 1000, 2)
                if 300 <= resp.status_code < 400:
                    return {
                        "ok": False,
                        "status_code": resp.status_code,
                        "error_type": "redirect",
                        "location": resp.headers.get("location"),
                        "latency_ms": lat,
                    }
                if resp.status_code >= 400:
                    last_err = {
                        "ok": False,
                        "status_code": resp.status_code,
                        "error_type": classify_http_error(resp.status_code),
                        "latency_ms": lat,
                    }
                    if resp.status_code in {429, 502, 503, 504} and attempt < self.max_retries:
                        continue
                    return last_err
                try:
                    data = resp.json()
                except Exception:
                    return {
                        "ok": False,
                        "status_code": resp.status_code,
                        "error_type": "invalid_json",
                        "latency_ms": lat,
                    }
                return {"ok": True, "status_code": resp.status_code, "data": data, "latency_ms": lat, "error_type": "ok"}
            except httpx.TimeoutException as exc:
                last_err = {"ok": False, "error_type": "timeout", "error": str(exc)}
            except httpx.RequestError as exc:
                last_err = {"ok": False, "error_type": "network_error", "error": str(exc)}
        return last_err
