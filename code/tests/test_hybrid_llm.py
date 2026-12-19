"""SYNTHETIC DEVELOPMENT TESTS for HybridLLMClient and numerical protection."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from code.config import load_settings
from code.llm_client import (
    HybridLLMClient,
    collect_allowed_dollar_values,
    extract_dollar_values,
    validate_rationale_numbers,
)
from code.models import (
    AdPerformanceSummary,
    AllocationItem,
    EvidenceStatus,
    OptimizationResult,
)


def _sample_opt_and_summaries() -> tuple[OptimizationResult, list[AdPerformanceSummary]]:
    opt = OptimizationResult(
        case_id="L1",
        total_budget_usd=1000.0,
        total_allocated_usd=600.0,
        unallocated_budget_usd=400.0,
        strategy_used="greedy",
        allocations=[
            AllocationItem(
                ad_id="AD1",
                scope_id="US",
                allocated_usd=600.0,
                strategy="greedy",
                limiting_constraint="per_ad_cap",
                expected_outcomes=60.0,
                expected_cpo_usd=10.0,
                evidence_status=EvidenceStatus.CONFIRMED,
                evidence_refs=["outcome_reports:O1"],
            )
        ],
        rejected_ads={"AD2": ["secondary_constraint_violated"]},
        scope_spend_usd={"US": 600.0},
    )
    summaries = [
        AdPerformanceSummary(
            ad_id="AD1",
            scope_id="US",
            primary_objective="purchases",
            spend_usd=200.0,
            confirmed_outcomes=20.0,
            cpo_usd=10.0,
            evidence_status=EvidenceStatus.CONFIRMED,
            eligible_for_allocation=True,
        ),
        AdPerformanceSummary(
            ad_id="AD2",
            scope_id="US",
            primary_objective="purchases",
            spend_usd=100.0,
            confirmed_outcomes=20.0,
            cpo_usd=5.0,
            secondary_violated=True,
            evidence_status=EvidenceStatus.CONFIRMED,
            eligible_for_allocation=False,
        ),
    ]
    return opt, summaries


def test_dollar_extraction_and_validation() -> None:
    opt, summaries = _sample_opt_and_summaries()
    allowed = collect_allowed_dollar_values(opt, summaries)
    assert extract_dollar_values("Spent $600.00 of $1,000 budget, leaving 400 USD.") == [600.0, 1000.0, 400.0]

    ok, issues = validate_rationale_numbers("Allocated $600.00 of $1,000.00; unallocated $400.00 (CPO $10.00).", allowed)
    assert ok is True
    assert issues == []

    bad_ok, bad_issues = validate_rationale_numbers("Allocated $750.00 of $1,000.00 budget.", allowed)
    assert bad_ok is False
    assert any("750.00" in i for i in bad_issues)


def test_llm_off_mode_is_deterministic() -> None:
    opt, summaries = _sample_opt_and_summaries()
    settings = replace(load_settings(), llm_provider="off")
    client = HybridLLMClient(settings)
    rationale, meta = client.generate_rationale(opt, summaries)
    assert meta.provider_mode == "off"
    assert meta.provider_used == "deterministic"
    assert meta.fallback_triggered is False
    assert "$600.00" in rationale
    assert "$400.00" in rationale


def test_auto_mode_uses_mock_provider_with_valid_numbers() -> None:
    opt, summaries = _sample_opt_and_summaries()
    settings = replace(load_settings(), llm_provider="auto", gemini_api_key="fake-key-for-unit-test", llm_max_retries=0)

    def fake_gemini(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        return (
            json.dumps(
                {
                    "rationale": "Allocated $600.00 to AD1 (CPO $10.00) out of $1,000.00 budget, leaving $400.00 unallocated."
                }
            ),
            100,
            30,
            "gemini-mock",
        )

    client = HybridLLMClient(settings, provider_callables={"gemini": fake_gemini})
    rationale, meta = client.generate_rationale(opt, summaries)
    assert meta.provider_used == "gemini"
    assert meta.fallback_triggered is False
    assert meta.numerical_consistency_passed is True
    assert meta.total_tokens == 130
    assert meta.estimated_cost_usd is not None and meta.estimated_cost_usd > 0
    assert "AD1" in rationale


def test_hallucinated_dollar_amount_triggers_deterministic_fallback() -> None:
    opt, summaries = _sample_opt_and_summaries()
    settings = replace(load_settings(), llm_provider="openai", openai_api_key="fake-key", llm_max_retries=1)

    calls = 0

    def bad_openai(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        nonlocal calls
        calls += 1
        return (
            json.dumps({"rationale": "Allocated $850.00 to AD1 out of $1,000.00 budget."}),
            80,
            20,
            "gpt-mock",
        )

    client = HybridLLMClient(settings, provider_callables={"openai": bad_openai})
    rationale, meta = client.generate_rationale(opt, summaries)
    assert calls == 2  # initial attempt + 1 retry
    assert meta.provider_used == "deterministic"
    assert meta.fallback_triggered is True
    assert meta.numerical_consistency_passed is False
    assert "$850.00" not in rationale
    assert "$600.00" in rationale
    # Optimizer result object remains untouched.
    assert opt.total_allocated_usd == pytest.approx(600.0)


def test_provider_exception_falls_back_gracefully() -> None:
    opt, summaries = _sample_opt_and_summaries()
    settings = replace(load_settings(), llm_provider="ollama", ollama_model="llama3.1", llm_max_retries=0)

    def failing_ollama(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        raise RuntimeError("connection refused")

    client = HybridLLMClient(settings, provider_callables={"ollama": failing_ollama})
    rationale, meta = client.generate_rationale(opt, summaries)
    assert meta.provider_used == "deterministic"
    assert meta.fallback_triggered is True
    assert "connection refused" in (meta.fallback_reason or "")
    assert "$600.00" in rationale


def test_gemini_smoke_test_missing_key() -> None:
    from code.llm_client import test_gemini_connection

    settings = replace(load_settings(), gemini_api_key=None)
    res = test_gemini_connection(settings)
    assert res["status"] == "NOT_CONFIGURED"
    assert "GEMINI_API_KEY" in res["message"]


def test_gemini_invalid_key_redacts_secret_and_stops_retrying() -> None:
    opt, summaries = _sample_opt_and_summaries()
    secret = "AIzaSyFAKE_SECRET_KEY_123456789"
    settings = replace(load_settings(), llm_provider="gemini", gemini_api_key=secret, llm_max_retries=2)
    calls = 0

    def invalid_key_gemini(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        nonlocal calls
        calls += 1
        raise RuntimeError(f"403 API_KEY_INVALID for key={secret}")

    client = HybridLLMClient(settings, provider_callables={"gemini": invalid_key_gemini})
    rationale, meta = client.generate_rationale(opt, summaries)
    assert calls == 1  # invalid key does NOT waste retries
    assert meta.provider_used == "deterministic"
    assert meta.fallback_triggered is True
    assert "invalid_api_key" in (meta.fallback_reason or "")
    assert secret not in (meta.fallback_reason or "")
    assert "[REDACTED]" in (meta.fallback_reason or "")
    assert "$600.00" in rationale


def test_gemini_rate_limit_and_timeout_fallback() -> None:
    opt, summaries = _sample_opt_and_summaries()
    settings = replace(load_settings(), llm_provider="gemini", gemini_api_key="fake-key", llm_max_retries=1)

    def rate_limit_gemini(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit exceeded")

    _, meta_rl = HybridLLMClient(settings, provider_callables={"gemini": rate_limit_gemini}).generate_rationale(opt, summaries)
    assert meta_rl.fallback_triggered is True
    assert "rate_limit" in (meta_rl.fallback_reason or "")

    def timeout_gemini(prompt: str, cfg: object) -> tuple[str, int | None, int | None, str]:
        raise TimeoutError("Request timed out after 30s")

    _, meta_to = HybridLLMClient(settings, provider_callables={"gemini": timeout_gemini}).generate_rationale(opt, summaries)
    assert meta_to.fallback_triggered is True
    assert "timeout" in (meta_to.fallback_reason or "")

