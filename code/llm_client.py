"""Hybrid LLM explanation client with strict numerical protection.

Supported providers/modes: ``auto``, ``gemini``, ``openai``, ``ollama``, ``off``.

CRITICAL NUMERICAL PROTECTION:
- The optimizer owns ALL allocations, unallocated budget, eligibility, metrics,
  constraints, and evidence references.
- The LLM is only permitted to rewrite the human-readable rationale text.
- ``validate_rationale_numbers()`` extracts every dollar value cited in the LLM
  rationale and rejects any value not matching the optimizer's factual outputs.
- On validation failure, timeout, missing SDK/credentials, or provider error,
  the client falls back to a deterministic rationale generated directly from
  the optimizer's structured output.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from pydantic import BaseModel, Field

from .config import Settings
from .logging_config import get_logger
from .models import (
    ABTestAnalysis,
    AdPerformanceSummary,
    CreativeAnalysisResult,
    LLMMetadata,
    OptimizationResult,
)

logger = get_logger(__name__)

# Matches "$1,234.56", "$500", "USD 120.50", "1,200.00 USD"
DOLLAR_PATTERN = re.compile(
    r"(?:\$\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?))"
    r"|(?:USD\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?))"
    r"|(?:([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*USD\b)",
    re.IGNORECASE,
)

# Rough informational pricing estimates (USD per 1M tokens) when provider omits cost.
APPROX_TOKEN_RATES_PER_1M: dict[str, tuple[float, float]] = {
    "gemini": (0.15, 0.60),
    "openai": (0.15, 0.60),
    "ollama": (0.0, 0.0),
}


class LLMRationalePayload(BaseModel):
    """Structured response schema enforced on LLM explanation outputs."""

    rationale: str = Field(..., min_length=10, max_length=2000)


def collect_allowed_dollar_values(
    result: OptimizationResult,
    summaries: list[AdPerformanceSummary] | None = None,
    ab_tests: list[ABTestAnalysis] | None = None,
) -> set[float]:
    """Build the exact set of dollar figures grounded in optimizer/analysis outputs."""
    allowed: set[float] = {
        round(result.total_budget_usd, 2),
        round(result.total_allocated_usd, 2),
        round(result.unallocated_budget_usd, 2),
    }
    for alloc in result.allocations:
        allowed.add(round(alloc.allocated_usd, 2))
        if alloc.expected_cpo_usd is not None:
            allowed.add(round(alloc.expected_cpo_usd, 2))
    for v in result.scope_spend_usd.values():
        allowed.add(round(v, 2))
    for s in summaries or []:
        for val in (s.spend_usd, s.net_value_usd, s.cpo_usd, s.cpc_usd, s.max_spend_usd, s.min_spend_usd, s.fixed_cost_usd):
            if val is not None:
                allowed.add(round(val, 2))
    for t in ab_tests or []:
        if t.estimated_budget_usd is not None:
            allowed.add(round(t.estimated_budget_usd, 2))
    return allowed


def extract_dollar_values(text: str) -> list[float]:
    """Extract all numeric dollar values mentioned in free-form rationale text."""
    values: list[float] = []
    for match in DOLLAR_PATTERN.finditer(text):
        raw = match.group(1) or match.group(2) or match.group(3)
        if not raw:
            continue
        try:
            values.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return values


def validate_rationale_numbers(
    rationale: str,
    allowed_values: set[float],
    *,
    tolerance: float = 0.02,
) -> tuple[bool, list[str]]:
    """Verify every dollar amount mentioned in ``rationale`` matches allowed facts."""
    mentioned = extract_dollar_values(rationale)
    issues: list[str] = []
    for val in mentioned:
        if not any(abs(val - ref) <= tolerance for ref in allowed_values):
            issues.append(
                f"Unverified dollar amount ${val:.2f} in rationale does not match any optimizer/evidence value."
            )
    return (len(issues) == 0), issues


def build_deterministic_rationale(
    result: OptimizationResult,
    summaries: list[AdPerformanceSummary],
    ab_tests: list[ABTestAnalysis] | None = None,
    creative_results: list[CreativeAnalysisResult] | None = None,
) -> str:
    """Produce a clear, strictly factual explanation directly from optimizer outputs."""
    lines: list[str] = [
        f"Case {result.case_id} ({result.strategy_used} strategy): "
        f"allocated ${result.total_allocated_usd:.2f} of ${result.total_budget_usd:.2f} budget; "
        f"unallocated ${result.unallocated_budget_usd:.2f}."
    ]

    if result.allocations:
        alloc_parts = []
        for a in result.allocations:
            cpo_txt = f", CPO ${a.expected_cpo_usd:.2f}" if a.expected_cpo_usd is not None else ""
            alloc_parts.append(
                f"{a.ad_id}=${a.allocated_usd:.2f} ({a.limiting_constraint}{cpo_txt})"
            )
        lines.append("Allocations: " + "; ".join(alloc_parts) + ".")
    else:
        lines.append("No ads satisfied eligibility and constraint checks for budget allocation.")

    if result.rejected_ads:
        rej_parts = [f"{ad_id} ({', '.join(reasons)})" for ad_id, reasons in sorted(result.rejected_ads.items())]
        lines.append("Rejected/unselected: " + "; ".join(rej_parts[:6]) + ".")

    if ab_tests:
        ab_summary = ", ".join(f"{t.control_ad_id} vs {t.treatment_ad_id}: {t.status.value}" for t in ab_tests[:4])
        lines.append(f"A/B tests: {ab_summary}.")

    if creative_results:
        analyzed_count = sum(1 for c in creative_results if c.analyzed)
        lines.append(
            f"Creative analysis: {analyzed_count}/{len(creative_results)} asset(s) visually inspected."
        )

    return " ".join(lines)


def _estimate_cost(provider: str, prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    if prompt_tokens is None or completion_tokens is None:
        return None
    rates = APPROX_TOKEN_RATES_PER_1M.get(provider)
    if rates is None:
        return None
    in_rate, out_rate = rates
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 6)


def _build_prompt(
    result: OptimizationResult,
    summaries: list[AdPerformanceSummary],
    ab_tests: list[ABTestAnalysis],
) -> str:
    facts = {
        "case_id": result.case_id,
        "strategy_used": result.strategy_used,
        "total_budget_usd": result.total_budget_usd,
        "total_allocated_usd": result.total_allocated_usd,
        "unallocated_budget_usd": result.unallocated_budget_usd,
        "allocations": [
            {
                "ad_id": a.ad_id,
                "scope_id": a.scope_id,
                "allocated_usd": a.allocated_usd,
                "limiting_constraint": a.limiting_constraint,
                "expected_cpo_usd": a.expected_cpo_usd,
                "evidence_status": a.evidence_status.value,
            }
            for a in result.allocations
        ],
        "rejected_ads": result.rejected_ads,
        "ab_tests": [
            {
                "control_ad_id": t.control_ad_id,
                "treatment_ad_id": t.treatment_ad_id,
                "status": t.status.value,
                "statistically_significant": t.statistically_significant,
            }
            for t in ab_tests
        ],
        "secondary_violations": [
            s.ad_id for s in summaries if s.secondary_violated
        ],
    }
    return (
        "Write a concise, factual marketing budget allocation rationale using ONLY the JSON facts below. "
        "Do NOT alter, round differently, or invent any dollar amount, metric, or eligibility decision. "
        "Return strict JSON matching {\"rationale\": \"...\"}.\n\n"
        f"FACTS:\n{json.dumps(facts, separators=(',', ':'))}"
    )


def _extract_json_rationale(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    data = json.loads(text)
    payload = LLMRationalePayload.model_validate(data)
    return payload.rationale.strip()


ProviderCallable = Callable[[str, Settings], tuple[str, int | None, int | None, str]]


def _classify_gemini_error(exc: Exception) -> str:
    """Classify common Gemini API errors without exposing credentials."""
    msg = str(exc)
    lower = msg.lower()
    if "api_key_invalid" in lower or "invalid api key" in lower or "401" in lower or "403" in lower or "permission" in lower:
        return "invalid_api_key"
    if "429" in lower or "resource_exhausted" in lower or "rate limit" in lower or "quota" in lower:
        return "rate_limit"
    if "timeout" in lower or "timed out" in lower or "deadline" in lower:
        return "timeout"
    if "connection" in lower or "network" in lower or "dns" in lower:
        return "network_error"
    return "api_error"


def _call_gemini(prompt: str, settings: Settings) -> tuple[str, int | None, int | None, str]:
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    from google import genai
    from google.genai import types

    timeout_ms = max(1000, int(settings.llm_timeout_seconds) * 1000)
    http_opts = types.HttpOptions(timeout=timeout_ms)
    client = genai.Client(api_key=settings.gemini_api_key, http_options=http_opts)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        temperature=0.0,
    )
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=config,
    )
    text = getattr(response, "text", "") or ""
    usage = getattr(response, "usage_metadata", None)
    p_tok = getattr(usage, "prompt_token_count", None) if usage else None
    c_tok = getattr(usage, "candidates_token_count", None) if usage else None
    logger.info(
        "Gemini API call completed: model=%s prompt_tokens=%s completion_tokens=%s",
        settings.gemini_model,
        p_tok,
        c_tok,
    )
    return text, p_tok, c_tok, settings.gemini_model


def test_gemini_connection(settings: Settings) -> dict[str, Any]:
    """Perform a live Gemini API smoke test without requiring any dataset.

    Never logs or returns the API key value.
    """
    if not settings.gemini_api_key:
        return {
            "status": "NOT_CONFIGURED",
            "model": settings.gemini_model,
            "message": "GEMINI_API_KEY is not set in environment or .env file.",
        }
    start = time.perf_counter()
    try:
        prompt = 'Return strictly valid JSON: {"rationale":"Gemini connection smoke test succeeded."}'
        raw_text, p_tok, c_tok, model_name = _call_gemini(prompt, settings)
        parsed = _extract_json_rationale(raw_text)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "status": "CONNECTED",
            "model": model_name,
            "latency_ms": latency_ms,
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "response_preview": parsed[:120],
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        err_kind = _classify_gemini_error(exc)
        safe_msg = str(exc)
        if settings.gemini_api_key and settings.gemini_api_key in safe_msg:
            safe_msg = safe_msg.replace(settings.gemini_api_key, "[REDACTED]")
        return {
            "status": "FAILED",
            "error_type": err_kind,
            "model": settings.gemini_model,
            "latency_ms": latency_ms,
            "message": safe_msg[:300],
        }


def _call_openai(prompt: str, settings: Settings) -> tuple[str, int | None, int | None, str]:
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured.")
    from openai import OpenAI  # type: ignore[import-not-found]

    client = OpenAI(
        api_key=settings.openai_api_key,
        timeout=float(settings.llm_timeout_seconds),
        max_retries=0,
    )
    resp = client.chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.0,
    )
    text = resp.choices[0].message.content or ""
    usage = resp.usage
    p_tok = usage.prompt_tokens if usage else None
    c_tok = usage.completion_tokens if usage else None
    return text, p_tok, c_tok, settings.openai_model


def _call_ollama(prompt: str, settings: Settings) -> tuple[str, int | None, int | None, str]:
    import httpx

    url = settings.ollama_host.rstrip("/") + "/api/generate"
    body = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
    }
    with httpx.Client(timeout=float(settings.llm_timeout_seconds)) as client:
        resp = client.post(url, json=body)
        resp.raise_for_status()
        data = resp.json()
    text = str(data.get("response", ""))
    p_tok = data.get("prompt_eval_count")
    c_tok = data.get("eval_count")
    return text, p_tok, c_tok, settings.ollama_model


class HybridLLMClient:
    """Provider-agnostic explanation client with validation and deterministic fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        provider_callables: dict[str, ProviderCallable] | None = None,
    ) -> None:
        self.settings = settings
        self._providers: dict[str, ProviderCallable] = provider_callables or {
            "gemini": _call_gemini,
            "openai": _call_openai,
            "ollama": _call_ollama,
        }

    def _candidate_providers(self) -> list[str]:
        mode = self.settings.llm_provider
        if mode == "off":
            return []
        if mode == "auto":
            ordered: list[str] = []
            if self.settings.gemini_api_key:
                ordered.append("gemini")
            if self.settings.openai_api_key:
                ordered.append("openai")
            if self.settings.ollama_host and self.settings.ollama_model:
                ordered.append("ollama")
            return ordered
        return [mode]

    def generate_rationale(
        self,
        result: OptimizationResult,
        summaries: list[AdPerformanceSummary],
        ab_tests: list[ABTestAnalysis] | None = None,
        creative_results: list[CreativeAnalysisResult] | None = None,
    ) -> tuple[str, LLMMetadata]:
        """Generate a numerically verified rationale or fall back deterministically."""
        ab_list = ab_tests or []
        deterministic = build_deterministic_rationale(result, summaries, ab_list, creative_results)
        mode = self.settings.llm_provider

        if mode == "off":
            return deterministic, LLMMetadata(
                provider_mode="off",
                provider_used="deterministic",
                fallback_triggered=False,
                numerical_consistency_passed=True,
            )

        candidates = self._candidate_providers()
        if not candidates:
            return deterministic, LLMMetadata(
                provider_mode=mode,
                provider_used="deterministic",
                fallback_triggered=True,
                fallback_reason="No configured LLM providers available.",
                numerical_consistency_passed=True,
            )

        prompt = _build_prompt(result, summaries, ab_list)
        allowed_values = collect_allowed_dollar_values(result, summaries, ab_list)
        last_reason = "All providers failed."
        total_retries = 0
        start_time = time.perf_counter()

        for provider in candidates:
            fn = self._providers.get(provider)
            if fn is None:
                last_reason = f"Unknown provider '{provider}'."
                continue

            for attempt in range(self.settings.llm_max_retries + 1):
                if attempt > 0:
                    total_retries += 1
                try:
                    raw_text, p_tok, c_tok, model_name = fn(prompt, self.settings)
                    rationale = _extract_json_rationale(raw_text)
                    ok, issues = validate_rationale_numbers(rationale, allowed_values)
                    latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
                    if not ok:
                        last_reason = "; ".join(issues)
                        logger.warning(
                            "LLM rationale from '%s' failed numerical consistency check: %s",
                            provider,
                            last_reason,
                        )
                        if attempt < self.settings.llm_max_retries:
                            continue
                        return deterministic, LLMMetadata(
                            provider_mode=mode,
                            provider_used="deterministic",
                            model=model_name,
                            latency_ms=latency_ms,
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=(
                                (p_tok + c_tok)
                                if (p_tok is not None and c_tok is not None)
                                else None
                            ),
                            estimated_cost_usd=_estimate_cost(provider, p_tok, c_tok),
                            fallback_triggered=True,
                            fallback_reason=f"Numerical validation failed: {last_reason}",
                            numerical_consistency_passed=False,
                            numerical_consistency_issues=issues,
                            retries=total_retries,
                        )

                    return rationale, LLMMetadata(
                        provider_mode=mode,
                        provider_used=provider,
                        model=model_name,
                        latency_ms=latency_ms,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=(
                            (p_tok + c_tok)
                            if (p_tok is not None and c_tok is not None)
                            else None
                        ),
                        estimated_cost_usd=_estimate_cost(provider, p_tok, c_tok),
                        fallback_triggered=False,
                        numerical_consistency_passed=True,
                        retries=total_retries,
                    )
                except Exception as exc:
                    err_kind = _classify_gemini_error(exc) if provider == "gemini" else "provider_error"
                    safe_exc = str(exc)
                    if self.settings.gemini_api_key and self.settings.gemini_api_key in safe_exc:
                        safe_exc = safe_exc.replace(self.settings.gemini_api_key, "[REDACTED]")
                    if self.settings.openai_api_key and self.settings.openai_api_key in safe_exc:
                        safe_exc = safe_exc.replace(self.settings.openai_api_key, "[REDACTED]")
                    last_reason = f"{provider} ({err_kind}): {safe_exc}"
                    logger.warning(
                        "LLM provider '%s' attempt %d failed [%s]: %s",
                        provider,
                        attempt + 1,
                        err_kind,
                        safe_exc,
                    )
                    if err_kind == "invalid_api_key":
                        break

        latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        return deterministic, LLMMetadata(
            provider_mode=mode,
            provider_used="deterministic",
            latency_ms=latency_ms,
            fallback_triggered=True,
            fallback_reason=last_reason,
            numerical_consistency_passed=True,
            retries=total_retries,
        )
