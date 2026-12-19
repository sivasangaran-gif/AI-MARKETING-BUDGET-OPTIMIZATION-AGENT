"""SYNTHETIC DEVELOPMENT TESTS for greedy optimizer and bundle solver.

Includes an explicit example demonstrating when greedy allocation misses a
better feasible fixed-cost combination found by the exact bundle solver.
"""

from __future__ import annotations

from datetime import date

import pytest

from code.models import (
    AdPerformanceSummary,
    BundleOption,
    CampaignRequest,
    CaseBundle,
    EvidenceStatus,
    ScopeRecord,
)
from code.optimizer import (
    evaluate_bundle_options,
    optimize_campaign_budget,
    run_bundle_solver,
    run_greedy_optimizer,
)


def _summary(
    ad_id: str,
    *,
    scope_id: str = "US",
    cpo: float = 10.0,
    max_spend: float | None = None,
    min_spend: float | None = None,
    remaining_capacity: float | None = None,
    fixed_cost: float | None = None,
    bundle_group: str | None = None,
    eligible: bool = True,
    reasons: list[str] | None = None,
) -> AdPerformanceSummary:
    return AdPerformanceSummary(
        ad_id=ad_id,
        scope_id=scope_id,
        primary_objective="purchases",
        spend_usd=100.0,
        confirmed_outcomes=100.0 / cpo,
        cpo_usd=cpo,
        efficiency_score=1.0 / cpo,
        max_spend_usd=max_spend,
        min_spend_usd=min_spend,
        remaining_capacity=remaining_capacity,
        fixed_cost_usd=fixed_cost,
        bundle_group=bundle_group,
        evidence_status=EvidenceStatus.CONFIRMED,
        primary_evidence_status=EvidenceStatus.CONFIRMED,
        delivery_evidence_status=EvidenceStatus.CONFIRMED,
        eligible_for_allocation=eligible,
        rejection_reasons=reasons or [],
    )


def test_greedy_respects_all_caps_and_leaves_unallocated() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(case_id="G1", budget_usd=1000.0),
        scopes=[ScopeRecord(case_id="G1", scope_id="US", eligible=True, scope_cap_usd=450.0)],
    )
    summaries = [
        # Best CPO ($5), capped by remaining_capacity=40 -> $200 spend cap.
        _summary("AD_CAP", scope_id="US", cpo=5.0, max_spend=500.0, remaining_capacity=40.0),
        # Second best ($8), capped by remaining US scope cap ($250 left).
        _summary("AD_SCOPE", scope_id="US", cpo=8.0, max_spend=600.0),
        # Third ad is ineligible due to secondary violation -> skipped.
        _summary("AD_BAD", scope_id="US", cpo=2.0, eligible=False, reasons=["secondary_constraint_violated"]),
    ]
    res = run_greedy_optimizer(bundle, summaries)
    alloc_map = {a.ad_id: a for a in res.allocations}
    assert alloc_map["AD_CAP"].allocated_usd == pytest.approx(200.0)
    assert alloc_map["AD_CAP"].limiting_constraint == "remaining_capacity"
    assert alloc_map["AD_SCOPE"].allocated_usd == pytest.approx(250.0)
    assert alloc_map["AD_SCOPE"].limiting_constraint == "per_scope_cap"
    assert "AD_BAD" not in alloc_map
    assert res.total_allocated_usd == pytest.approx(450.0)
    assert res.unallocated_budget_usd == pytest.approx(550.0)


def test_bundle_solver_beats_greedy_on_fixed_cost_knapsack() -> None:
    """Classic discrete packing case where greedy underperforms exact bundle solver."""
    bundle = CaseBundle(
        request=CampaignRequest(case_id="B1", budget_usd=1000.0),
        scopes=[ScopeRecord(case_id="B1", scope_id="US", eligible=True, scope_cap_usd=1000.0)],
    )
    summaries = [
        # Greedy picks A first (best CPO=$10), spending $600 -> 60 outcomes; $400 left can't buy B or C.
        _summary("AD_A", cpo=10.0, fixed_cost=600.0),
        # Bundle solver pairs B+C for $1000 -> 90 outcomes!
        _summary("AD_B", cpo=11.1111, fixed_cost=500.0),
        _summary("AD_C", cpo=11.1111, fixed_cost=500.0),
    ]

    greedy = run_greedy_optimizer(bundle, summaries)
    bundle_res = run_bundle_solver(bundle, summaries)
    hybrid = optimize_campaign_budget(bundle, summaries, mode="hybrid")

    assert sum(a.expected_outcomes or 0.0 for a in greedy.allocations) == pytest.approx(60.0, abs=0.1)
    assert sum(a.expected_outcomes or 0.0 for a in bundle_res.allocations) == pytest.approx(90.0, abs=0.1)
    assert bundle_res.exact_global_optimality_claimed is True
    assert hybrid.strategy_used == "bundle"
    assert hybrid.comparisons["strategies"]["selected"] == "bundle"
    assert hybrid.total_allocated_usd == pytest.approx(1000.0)
    assert hybrid.unallocated_budget_usd == pytest.approx(0.0)


def test_bundle_solver_disables_exact_claim_above_threshold() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(case_id="B2", budget_usd=500.0),
        scopes=[ScopeRecord(case_id="B2", scope_id="US", eligible=True)],
    )
    summaries = [_summary(f"AD_{i:02d}", cpo=10.0 + i, fixed_cost=100.0) for i in range(6)]
    res = run_bundle_solver(bundle, summaries, max_exact_items=4)
    assert res.exact_global_optimality_claimed is False
    assert any("NOT guaranteed" in w for w in res.warnings)
    assert res.total_allocated_usd <= 500.0


def test_deadline_expired_blocks_allocation() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(
            case_id="D_EXP",
            budget_usd=500.0,
            reporting_cutoff_date=date(2026, 12, 15),
            deadline_date=date(2026, 12, 10),
        )
    )
    res = optimize_campaign_budget(bundle, [_summary("A1", cpo=5.0)])
    assert res.allocations == []
    assert res.unallocated_budget_usd == pytest.approx(500.0)


def test_explicit_bundle_option_validation() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(case_id="BO1", budget_usd=500.0),
        scopes=[ScopeRecord(case_id="BO1", scope_id="US", eligible=True, scope_cap_usd=400.0)],
    )
    summaries = [
        _summary("A1", scope_id="US", eligible=True),
        _summary("A2", scope_id="US", eligible=False, reasons=["secondary_constraint_violated"]),
    ]
    evaluated = evaluate_bundle_options(
        bundle,
        summaries,
        [
            BundleOption(bundle_id="OK", ad_ids=["A1"], scope_ids=["US"], fixed_cost_usd=350.0, expected_outcomes=30.0),
            BundleOption(bundle_id="BAD", ad_ids=["A1", "A2"], scope_ids=["US"], fixed_cost_usd=450.0, expected_outcomes=50.0),
        ],
    )
    assert evaluated[0].feasible is True
    assert evaluated[1].feasible is False
    assert "ineligible_ad:A2" in evaluated[1].rejection_reasons
    assert "exceeds_scope_cap:US" in evaluated[1].rejection_reasons


def test_greedy_floors_fractional_caps_never_exceeds_limit() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(case_id="FRAC", budget_usd=1000.0),
        scopes=[ScopeRecord(case_id="FRAC", scope_id="US", eligible=True, scope_cap_usd=333.336)],
    )
    summaries = [_summary("A1", scope_id="US", cpo=10.0, max_spend=333.336)]
    res = run_greedy_optimizer(bundle, summaries)
    assert res.allocations[0].allocated_usd == pytest.approx(333.33)
    assert res.allocations[0].allocated_usd <= 333.336
    assert res.total_allocated_usd + res.unallocated_budget_usd == pytest.approx(1000.0)

