"""Multi-LLM provider registry with health checks, fallback, and usage tracking."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import BackendSettings
from ..database.db import Database, utc_now
from ..security.auth import redact_secrets

RATES_PER_1M: dict[str, tuple[float, float]] = {
    "gemini": (0.15, 0.60),
    "openai": (0.15, 0.60),
    "openai_compatible": (0.20, 0.80),
    "ollama": (0.0, 0.0),
    "deterministic": (0.0, 0.0),
}


@dataclass(slots=True)
class LLMResult:
    text: str
    provider: str
    model: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    fallback_used: bool
    citations: list[dict[str, str]]
    error_reason: str | None = None


def _est_cost(provider: str, p_tok: int, c_tok: int) -> float:
    in_r, out_r = RATES_PER_1M.get(provider, (0.0, 0.0))
    return round((p_tok * in_r + c_tok * out_r) / 1_000_000.0, 6)


def _deterministic_synthesis(prompt: str, context: str = "") -> str:
    """Offline fallback answer strictly summarizing supplied context without hallucinating."""
    if context.strip():
        snippet = context.strip()[:4500]
        return (
            f"[Offline deterministic mode — no live LLM provider configured/reachable]\n\n"
            f"Execution summary:\n\n{snippet}"
        )
    return (
        f"[Offline deterministic mode — no live LLM provider configured/reachable]\n\n"
        f"Received request: \"{prompt[:240]}\". Configure GEMINI_API_KEY, OPENAI_API_KEY, "
        f"OPENAI_COMPAT_BASE_URL, or a running local Ollama instance in `.env` to enable live model reasoning."
    )


class MultiLLMRegistry:
    """Unified interface for Gemini, OpenAI, Ollama, and OpenAI-compatible providers."""

    def __init__(self, settings: BackendSettings, db: Database) -> None:
        self.settings = settings
        self.db = db

    def list_models(self) -> list[dict[str, Any]]:
        s = self.settings
        models = [
            {
                "id": f"gemini:{s.gemini_model}",
                "provider": "gemini",
                "model": s.gemini_model,
                "configured": bool(s.gemini_api_key),
                "description": "Google Gemini via official google-genai SDK (supports Search grounding)",
            },
            {
                "id": f"openai:{s.openai_model}",
                "provider": "openai",
                "model": s.openai_model,
                "configured": bool(s.openai_api_key),
                "description": "OpenAI GPT-4 / Chat Completions API (configurable via OPENAI_MODEL)",
            },
            {
                "id": "openai:gpt-4o-mini",
                "provider": "openai",
                "model": "gpt-4o-mini",
                "configured": bool(s.openai_api_key),
                "description": "OpenAI GPT-4o mini (fast, lower-cost GPT-4 family model)",
            },
            {
                "id": f"ollama:{s.ollama_model}",
                "provider": "ollama",
                "model": s.ollama_model,
                "configured": bool(s.ollama_host and s.ollama_model),
                "base_url": s.ollama_host,
                "description": "Local Ollama server",
            },
        ]
        if s.openai_compat_base_url and s.openai_compat_model:
            models.append(
                {
                    "id": f"openai_compatible:{s.openai_compat_model}",
                    "provider": "openai_compatible",
                    "model": s.openai_compat_model,
                    "configured": True,
                    "base_url": s.openai_compat_base_url,
                    "description": "Custom OpenAI-compatible endpoint",
                }
            )
        models.append(
            {
                "id": "deterministic:offline",
                "provider": "deterministic",
                "model": "offline-fallback",
                "configured": True,
                "description": "Deterministic offline fallback (no external API calls)",
            }
        )
        return models

    def _secrets(self) -> list[str | None]:
        return [
            self.settings.gemini_api_key,
            self.settings.openai_api_key,
            self.settings.openai_compat_api_key,
        ]

    def _candidate_order(self, preferred: str | None) -> list[tuple[str, str]]:
        s = self.settings
        if preferred and ":" in preferred:
            prov, mod = preferred.split(":", 1)
            prov = prov.strip().lower()
            mod = mod.strip()
            if prov == "deterministic":
                return []
            ordered = [(prov, mod)]
        elif preferred and preferred.lower() == "off":
            return []
        else:
            ordered = []

        defaults: list[tuple[str, str]] = []
        if s.gemini_api_key:
            defaults.append(("gemini", s.gemini_model))
        if s.openai_api_key:
            defaults.append(("openai", s.openai_model))
        if s.openai_compat_base_url and s.openai_compat_model:
            defaults.append(("openai_compatible", s.openai_compat_model))
        if s.ollama_host and s.ollama_model:
            defaults.append(("ollama", s.ollama_model))

        for pair in defaults:
            if pair not in ordered:
                ordered.append(pair)
        return ordered

    def _record_usage(
        self,
        *,
        task_id: str | None,
        provider: str,
        model: str,
        p_tok: int,
        c_tok: int,
        latency_ms: float,
        success: bool,
        error_type: str | None = None,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO usage_metrics
            (id, task_id, provider, model, prompt_tokens, completion_tokens, total_tokens,
             estimated_cost_usd, latency_ms, success, error_type, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                task_id,
                provider,
                model,
                p_tok,
                c_tok,
                p_tok + c_tok,
                _est_cost(provider, p_tok, c_tok),
                round(latency_ms, 2),
                1 if success else 0,
                error_type,
                utc_now(),
            ),
        )

    def _call_gemini(self, model: str, prompt: str, system: str, use_search: bool) -> tuple[str, int, int, list[dict[str, str]]]:
        if not self.settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY not configured")
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=self.settings.llm_timeout_seconds * 1000),
        )
        cfg_kwargs: dict[str, Any] = {"temperature": 0.2}
        if system:
            cfg_kwargs["system_instruction"] = system
        if use_search:
            cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        resp = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        text = getattr(resp, "text", "") or ""
        usage = getattr(resp, "usage_metadata", None)
        p_tok = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        c_tok = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        citations: list[dict[str, str]] = []
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            gm = getattr(cand, "grounding_metadata", None)
            chunks = getattr(gm, "grounding_chunks", None) or [] if gm else []
            for ch in chunks:
                web = getattr(ch, "web", None)
                uri = getattr(web, "uri", None) if web else None
                title = getattr(web, "title", None) if web else None
                if uri:
                    citations.append({"url": str(uri), "title": str(title or uri), "source": "gemini_google_search"})
        return text, p_tok, c_tok, citations

    def _call_openai_rest(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        prompt: str,
        system: str,
    ) -> tuple[str, int, int, list[dict[str, str]]]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        url = base_url.rstrip("/") + "/chat/completions"
        with httpx.Client(timeout=float(self.settings.llm_timeout_seconds)) as client:
            r = client.post(url, headers=headers, json={"model": model, "messages": messages, "temperature": 0.2})
            r.raise_for_status()
            data = r.json()
        text = str(data["choices"][0]["message"]["content"] or "")
        usage = data.get("usage") or {}
        return text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)), []

    def _call_ollama(self, model: str, prompt: str, system: str) -> tuple[str, int, int, list[dict[str, str]]]:
        url = self.settings.ollama_host.rstrip("/") + "/api/generate"
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        with httpx.Client(timeout=float(self.settings.llm_timeout_seconds)) as client:
            r = client.post(url, json={"model": model, "prompt": full_prompt, "stream": False})
            r.raise_for_status()
            data = r.json()
        return (
            str(data.get("response", "")),
            int(data.get("prompt_eval_count", 0) or 0),
            int(data.get("eval_count", 0) or 0),
            [],
        )

    def generate(
        self,
        prompt: str,
        *,
        system: str = "",
        preferred_model: str | None = None,
        task_id: str | None = None,
        context_for_fallback: str = "",
        use_google_search: bool = False,
    ) -> LLMResult:
        """Call preferred/available LLM with fallback chain and record usage."""
        candidates = self._candidate_order(preferred_model)
        provider_errors: list[str] = []
        attempted_any = False

        for idx, (provider, model) in enumerate(candidates):
            attempted_any = True
            start = time.perf_counter()
            try:
                if provider == "gemini":
                    text, p_tok, c_tok, cites = self._call_gemini(model, prompt, system, use_google_search)
                elif provider == "openai":
                    if not self.settings.openai_api_key:
                        raise RuntimeError("OPENAI_API_KEY not configured")
                    text, p_tok, c_tok, cites = self._call_openai_rest(
                        base_url="https://api.openai.com/v1",
                        api_key=self.settings.openai_api_key,
                        model=model,
                        prompt=prompt,
                        system=system,
                    )
                elif provider == "openai_compatible":
                    if not self.settings.openai_compat_base_url:
                        raise RuntimeError("OPENAI_COMPAT_BASE_URL not configured")
                    text, p_tok, c_tok, cites = self._call_openai_rest(
                        base_url=self.settings.openai_compat_base_url,
                        api_key=self.settings.openai_compat_api_key,
                        model=model,
                        prompt=prompt,
                        system=system,
                    )
                elif provider == "ollama":
                    text, p_tok, c_tok, cites = self._call_ollama(model, prompt, system)
                else:
                    raise RuntimeError(f"Unsupported provider '{provider}'")

                latency = round((time.perf_counter() - start) * 1000.0, 2)
                self._record_usage(
                    task_id=task_id,
                    provider=provider,
                    model=model,
                    p_tok=p_tok,
                    c_tok=c_tok,
                    latency_ms=latency,
                    success=True,
                )
                return LLMResult(
                    text=text,
                    provider=provider,
                    model=model,
                    latency_ms=latency,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                    estimated_cost_usd=_est_cost(provider, p_tok, c_tok),
                    fallback_used=idx > 0,
                    citations=cites,
                )
            except Exception as exc:
                latency = round((time.perf_counter() - start) * 1000.0, 2)
                provider_errors.append(redact_secrets(f"{provider}:{model} -> {exc}", self._secrets()))
                self._record_usage(
                    task_id=task_id,
                    provider=provider,
                    model=model,
                    p_tok=0,
                    c_tok=0,
                    latency_ms=latency,
                    success=False,
                    error_type=type(exc).__name__,
                )

        fallback_text = _deterministic_synthesis(prompt, context_for_fallback)
        return LLMResult(
            text=fallback_text,
            provider="deterministic",
            model="offline-fallback",
            latency_ms=0.0,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            estimated_cost_usd=0.0,
            fallback_used=attempted_any or bool(preferred_model),
            citations=[],
            error_reason=" | ".join(provider_errors) if provider_errors else None,
        )

    def check_health(self, provider: str) -> dict[str, Any]:
        """Honest health check without fabricating online connectivity."""
        p = provider.strip().lower()
        start = time.perf_counter()
        if p == "gemini":
            if not self.settings.gemini_api_key:
                return {"provider": "gemini", "status": "not_configured", "message": "GEMINI_API_KEY not set"}
            try:
                self._call_gemini(self.settings.gemini_model, "Reply with OK.", "", False)
                return {"provider": "gemini", "status": "healthy", "latency_ms": round((time.perf_counter() - start) * 1000, 2)}
            except Exception as exc:
                return {"provider": "gemini", "status": "error", "message": redact_secrets(str(exc), self._secrets())}
        if p == "openai":
            if not self.settings.openai_api_key:
                return {"provider": "openai", "status": "not_configured", "message": "OPENAI_API_KEY not set"}
            try:
                self._call_openai_rest(
                    base_url="https://api.openai.com/v1",
                    api_key=self.settings.openai_api_key,
                    model=self.settings.openai_model,
                    prompt="Reply OK.",
                    system="",
                )
                return {"provider": "openai", "status": "healthy", "latency_ms": round((time.perf_counter() - start) * 1000, 2)}
            except Exception as exc:
                return {"provider": "openai", "status": "error", "message": redact_secrets(str(exc), self._secrets())}
        if p == "ollama":
            try:
                with httpx.Client(timeout=3.0) as client:
                    r = client.get(self.settings.ollama_host.rstrip("/") + "/api/tags")
                    r.raise_for_status()
                    models = [m.get("name") for m in r.json().get("models", [])]
                return {"provider": "ollama", "status": "healthy", "models": models, "latency_ms": round((time.perf_counter() - start) * 1000, 2)}
            except Exception as exc:
                return {"provider": "ollama", "status": "unreachable", "message": str(exc)}
        return {"provider": p, "status": "unknown"}
