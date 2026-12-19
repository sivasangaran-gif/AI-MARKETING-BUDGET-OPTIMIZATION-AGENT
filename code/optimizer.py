"""Deterministic budget optimization engine (Greedy + Fixed-Cost Bundle Solver).

Guarantees:
- Never exceeds global budget, per-ad cap, per-scope cap, or capacity limit.
- Always respects secondary metric and evidence-status eligibility computed by
  ``performance_engine``.
- Never forces allocation of the full budget when valid opportunities run out.
- Reconciles ``unallocated_budget_usd = total_budget_usd - total_allocated_usd``.
- Claims exact global optimality ONLY when the bundle solver exhaustively
  evaluates the entire feasible discrete search space within its cap.

Known limitations of greedy allocation:
- Greedy picks the highest marginal efficiency ad sequentially; it can miss a
  higher-total-outcome feasible combination when ads have fixed booking costs,
  minimum spend thresholds, or indivisible bundles.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
import math
from typing import Any

from .exceptions import OptimizationError
from .models import (
    AdPerformanceSummary,
    AllocationItem,
    BundleOption,
    CaseBundle,
    OptimizationResult,
    ScopeRecord,
)

MAX_EXACT_BUNDLE_ITEMS = 16
EPS = 1e-9


def _round_money(value: float) -> float:
    return round(float(value), 2)


def _floor_money(value: float) -> float:
    """Floor spend to the nearest cent so rounded allocations never exceed caps."""
    if value <= 0:
        return 0.0
    return math.floor(float(value) * 100.0 + 1e-9) / 100.0


def _capacity_spend_cap(summary: AdPerformanceSummary) -> float | None:
    """Convert remaining outcome capacity into an equivalent USD spend cap."""
    if summary.remaining_capacity is None:
        return None
    if summary.cpo_usd is None or summary.cpo_usd <= 0:
        return None
    return summary.remaining_capacity * summary.cpo_usd


def _effective_ad_cap(
    summary: AdPerformanceSummary,
    *,
    remaining_global_budget: float,
    remaining_scope_budget: float | None,
) -> tuple[float, str]:
    """Return the tightest applicable spend cap and its label."""
    candidates: list[tuple[float, str]] = [(remaining_global_budget, "global_budget")]
    if summary.max_spend_usd is not None:
        candidates.append((summary.max_spend_usd, "per_ad_cap"))
    if remaining_scope_budget is not None:
        candidates.append((remaining_scope_budget, "per_scope_cap"))
    cap_from_units = _capacity_spend_cap(summary)
    if cap_from_units is not None:
        candidates.append((cap_from_units, "remaining_capacity"))
    # Deterministic tie-break by constraint name.
    best_value, best_name = min(candidates, key=lambda pair: (pair[0], pair[1]))
    return max(0.0, best_value), best_name


def _ranking_key(summary: AdPerformanceSummary) -> tuple[float, float, str]:
    """Deterministic rank: lowest CPO (highest efficiency), then net value/spend, then ad_id."""
    cpo = summary.cpo_usd if (summary.cpo_usd is not None and summary.cpo_usd > 0) else float("inf")
    eff = -(summary.efficiency_score or 0.0)
    return (cpo, eff, summary.ad_id)


def _deadline_expired(bundle: CaseBundle) -> bool:
    req = bundle.request
    return (
        req.deadline_date is not None
        and req.reporting_cutoff_date is not None
        and req.deadline_date < req.reporting_cutoff_date
    )


def _expected_outcomes_for_spend(summary: AdPerformanceSummary, spend_usd: float) -> float | None:
    if summary.cpo_usd is not None and summary.cpo_usd > 0:
        return round(spend_usd / summary.cpo_usd, 4)
    return None


def _evidence_refs_for(summary: AdPerformanceSummary) -> list[str]:
    return sorted({item.ref_id for item in summary.evidence_items if item.ref_id})


def _reconcile_totals(total_budget: float, allocations: list[AllocationItem]) -> tuple[float, float]:
    total_allocated = _round_money(sum(a.allocated_usd for a in allocations))
    if total_allocated > _round_money(total_budget) + 0.01:
        raise OptimizationError(
            "Allocated total exceeds campaign budget.",
            context={"total_allocated_usd": total_allocated, "total_budget_usd": total_budget},
        )
    unallocated = _round_money(max(0.0, total_budget - total_allocated))
    return total_allocated, unallocated


def run_greedy_optimizer(
    bundle: CaseBundle,
    summaries: list[AdPerformanceSummary],
) -> OptimizationResult:
    """Allocate budget sequentially to highest-efficiency eligible ads."""
    req = bundle.request
    total_budget = float(req.budget_usd)
    warnings: list[str] = []
    rejected: dict[str, list[str]] = {}

    if _deadline_expired(bundle):
        for s in summaries:
            rejected[s.ad_id] = [*s.rejection_reasons, "campaign_deadline_expired"]
        return OptimizationResult(
            case_id=req.case_id,
            total_budget_usd=_round_money(total_budget),
            total_allocated_usd=0.0,
            unallocated_budget_usd=_round_money(total_budget),
            strategy_used="greedy",
            allocations=[],
            rejected_ads=rejected,
            scope_spend_usd={},
            warnings=["Campaign deadline precedes reporting cutoff; no budget allocated."],
            exact_global_optimality_claimed=False,
        )

    scopes_by_id: dict[str, ScopeRecord] = {s.scope_id: s for s in bundle.scopes}
    remaining_scope: dict[str, float] = {
        s.scope_id: float(s.scope_cap_usd)
        for s in bundle.scopes
        if s.scope_cap_usd is not None
    }
    scope_spend: dict[str, float] = defaultdict(float)

    eligible: list[AdPerformanceSummary] = []
    for s in summaries:
        if s.eligible_for_allocation:
            eligible.append(s)
        else:
            rejected[s.ad_id] = list(s.rejection_reasons)

    eligible.sort(key=_ranking_key)

    remaining_budget = total_budget
    allocations: list[AllocationItem] = []

    for s in eligible:
        if remaining_budget <= 0.009:
            rejected[s.ad_id] = ["global_budget_exhausted"]
            continue

        # If an ad has a fixed booking cost, greedy only books it in full if it fits.
        if s.fixed_cost_usd is not None and s.fixed_cost_usd > 0:
            scope_rem = remaining_scope.get(s.scope_id) if s.scope_id else None
            cap, constraint = _effective_ad_cap(
                s,
                remaining_global_budget=remaining_budget,
                remaining_scope_budget=scope_rem,
            )
            if s.fixed_cost_usd > cap + EPS:
                rejected[s.ad_id] = [f"fixed_cost_exceeds_{constraint}"]
                continue
            alloc = _round_money(s.fixed_cost_usd)
            limiting = "fixed_booking_cost"
        else:
            scope_rem = remaining_scope.get(s.scope_id) if s.scope_id else None
            cap, limiting = _effective_ad_cap(
                s,
                remaining_global_budget=remaining_budget,
                remaining_scope_budget=scope_rem,
            )
            alloc = _floor_money(cap)
            if alloc <= 0:
                rejected[s.ad_id] = [f"zero_available_under_{limiting}"]
                continue
            if s.min_spend_usd is not None and alloc + EPS < s.min_spend_usd:
                rejected[s.ad_id] = [f"below_min_spend_usd:{s.min_spend_usd:.2f}"]
                continue

        # Re-verify scope eligibility defensively.
        if s.scope_id and s.scope_id in scopes_by_id and not scopes_by_id[s.scope_id].eligible:
            rejected[s.ad_id] = [f"scope_ineligible:{s.scope_id}"]
            continue

        # Commit allocation.
        remaining_budget = max(0.0, remaining_budget - alloc)
        if s.scope_id and s.scope_id in remaining_scope:
            remaining_scope[s.scope_id] = max(0.0, remaining_scope[s.scope_id] - alloc)
        if s.scope_id:
            scope_spend[s.scope_id] = _round_money(scope_spend[s.scope_id] + alloc)

        allocations.append(
            AllocationItem(
                ad_id=s.ad_id,
                scope_id=s.scope_id,
                allocated_usd=alloc,
                strategy="greedy",
                limiting_constraint=limiting,
                expected_outcomes=_expected_outcomes_for_spend(s, alloc),
                expected_cpo_usd=s.cpo_usd,
                evidence_status=s.evidence_status,
                evidence_refs=_evidence_refs_for(s),
            )
        )

    total_allocated, unallocated = _reconcile_totals(total_budget, allocations)
    return OptimizationResult(
        case_id=req.case_id,
        total_budget_usd=_round_money(total_budget),
        total_allocated_usd=total_allocated,
        unallocated_budget_usd=unallocated,
        strategy_used="greedy",
        allocations=allocations,
        rejected_ads=rejected,
        scope_spend_usd={k: _round_money(v) for k, v in sorted(scope_spend.items())},
        warnings=warnings,
        exact_global_optimality_claimed=False,
    )


def _group_fixed_booking_options(
    summaries: list[AdPerformanceSummary],
) -> list[tuple[str, list[AdPerformanceSummary], float, float]]:
    """Build discrete booking units from eligible ads with fixed costs or min_spend."""
    groups: dict[str, list[AdPerformanceSummary]] = defaultdict(list)
    singles: list[AdPerformanceSummary] = []

    for s in summaries:
        if not s.eligible_for_allocation:
            continue
        if s.bundle_group:
            groups[s.bundle_group].append(s)
        elif s.fixed_cost_usd is not None and s.fixed_cost_usd > 0:
            singles.append(s)
        elif s.min_spend_usd is not None and s.min_spend_usd > 0:
            singles.append(s)

    options: list[tuple[str, list[AdPerformanceSummary], float, float]] = []
    for group_id, members in sorted(groups.items()):
        seen_members: set[str] = set()
        dedup_members: list[AdPerformanceSummary] = []
        for m in members:
            if m.ad_id not in seen_members:
                seen_members.add(m.ad_id)
                dedup_members.append(m)
        cost = 0.0
        outcomes = 0.0
        valid = True
        for m in dedup_members:
            unit_cost = m.fixed_cost_usd if (m.fixed_cost_usd and m.fixed_cost_usd > 0) else (m.min_spend_usd or 0.0)
            if unit_cost <= 0:
                valid = False
                break
            if m.max_spend_usd is not None and unit_cost > m.max_spend_usd + EPS:
                valid = False
                break
            cap_units = _capacity_spend_cap(m)
            if cap_units is not None and unit_cost > cap_units + EPS:
                valid = False
                break
            cost += unit_cost
            exp = _expected_outcomes_for_spend(m, unit_cost)
            if exp is None:
                valid = False
                break
            outcomes += exp
        if valid and cost > 0:
            options.append((f"bundle:{group_id}", sorted(dedup_members, key=lambda x: x.ad_id), cost, outcomes))

    for m in sorted(singles, key=lambda x: x.ad_id):
        unit_cost = m.fixed_cost_usd if (m.fixed_cost_usd and m.fixed_cost_usd > 0) else (m.min_spend_usd or 0.0)
        if m.max_spend_usd is not None and unit_cost > m.max_spend_usd + EPS:
            continue
        cap_units = _capacity_spend_cap(m)
        if cap_units is not None and unit_cost > cap_units + EPS:
            continue
        exp = _expected_outcomes_for_spend(m, unit_cost)
        if exp is None:
            continue
        options.append((f"fixed:{m.ad_id}", [m], unit_cost, exp))

    return options


def run_bundle_solver(
    bundle: CaseBundle,
    summaries: list[AdPerformanceSummary],
    *,
    max_exact_items: int = MAX_EXACT_BUNDLE_ITEMS,
) -> OptimizationResult:
    """Solve fixed-cost / bundle combinations subject to budget and scope caps.

    Uses exact exhaustive subset evaluation when ``len(options) <= max_exact_items``.
    Above that threshold, falls back to a deterministic value-density heuristic
    and explicitly sets ``exact_global_optimality_claimed=False``.
    """
    req = bundle.request
    total_budget = float(req.budget_usd)
    warnings: list[str] = []
    rejected: dict[str, list[str]] = {
        s.ad_id: list(s.rejection_reasons) for s in summaries if not s.eligible_for_allocation
    }

    if _deadline_expired(bundle):
        for s in summaries:
            rejected[s.ad_id] = [*s.rejection_reasons, "campaign_deadline_expired"]
        return OptimizationResult(
            case_id=req.case_id,
            total_budget_usd=_round_money(total_budget),
            total_allocated_usd=0.0,
            unallocated_budget_usd=_round_money(total_budget),
            strategy_used="bundle",
            allocations=[],
            rejected_ads=rejected,
            scope_spend_usd={},
            warnings=["Campaign deadline precedes reporting cutoff; no bundle allocated."],
            exact_global_optimality_claimed=True,
        )

    scope_caps: dict[str, float] = {
        s.scope_id: float(s.scope_cap_usd)
        for s in bundle.scopes
        if s.scope_cap_usd is not None
    }
    options = _group_fixed_booking_options(summaries)
    if not options:
        warnings.append("No eligible fixed-cost or bundled booking options found.")
        for s in summaries:
            if s.eligible_for_allocation:
                rejected[s.ad_id] = ["not_a_fixed_booking_option"]
        return OptimizationResult(
            case_id=req.case_id,
            total_budget_usd=_round_money(total_budget),
            total_allocated_usd=0.0,
            unallocated_budget_usd=_round_money(total_budget),
            strategy_used="bundle",
            allocations=[],
            rejected_ads=rejected,
            scope_spend_usd={},
            warnings=warnings,
            exact_global_optimality_claimed=False,
        )

    def _subset_feasible(subset: tuple[tuple[str, list[AdPerformanceSummary], float, float], ...]) -> bool:
        cost_sum = sum(opt[2] for opt in subset)
        if cost_sum > total_budget + EPS:
            return False
        s_spend: dict[str, float] = defaultdict(float)
        for _, members, _, _ in subset:
            for m in members:
                unit_cost = (
                    m.fixed_cost_usd
                    if (m.fixed_cost_usd and m.fixed_cost_usd > 0)
                    else (m.min_spend_usd or 0.0)
                )
                if m.scope_id:
                    s_spend[m.scope_id] += unit_cost
                    if m.scope_id in scope_caps and s_spend[m.scope_id] > scope_caps[m.scope_id] + EPS:
                        return False
        return True

    best_subset: tuple[tuple[str, list[AdPerformanceSummary], float, float], ...] = ()
    best_key: tuple[float, float, str] = (0.0, 0.0, "")
    evaluated_count = 0
    feasible_count = 0
    exact = False

    if len(options) <= max_exact_items:
        exact = True
        for r in range(1, len(options) + 1):
            for subset in combinations(options, r):
                evaluated_count += 1
                if not _subset_feasible(subset):
                    continue
                feasible_count += 1
                tot_outcomes = sum(opt[3] for opt in subset)
                tot_cost = sum(opt[2] for opt in subset)
                tie = ",".join(opt[0] for opt in subset)
                cand_key = (round(tot_outcomes, 6), -round(tot_cost, 2), tie)
                if cand_key > best_key:
                    best_key = cand_key
                    best_subset = subset
    else:
        exact = False
        warnings.append(
            f"Bundle option count ({len(options)}) exceeds exact search cap ({max_exact_items}); "
            "using deterministic density heuristic (global optimality NOT guaranteed)."
        )
        ranked = sorted(options, key=lambda o: (-(o[3] / o[2] if o[2] > 0 else 0.0), o[0]))
        chosen: list[tuple[str, list[AdPerformanceSummary], float, float]] = []
        for opt in ranked:
            evaluated_count += 1
            trial = tuple([*chosen, opt])
            if _subset_feasible(trial):
                chosen.append(opt)
                feasible_count += 1
        best_subset = tuple(chosen)

    chosen_ad_ids: set[str] = set()
    allocations: list[AllocationItem] = []
    scope_spend: dict[str, float] = defaultdict(float)

    for opt_id, members, _, _ in best_subset:
        for m in members:
            unit_cost = _round_money(
                m.fixed_cost_usd
                if (m.fixed_cost_usd and m.fixed_cost_usd > 0)
                else (m.min_spend_usd or 0.0)
            )
            chosen_ad_ids.add(m.ad_id)
            if m.scope_id:
                scope_spend[m.scope_id] = _round_money(scope_spend[m.scope_id] + unit_cost)
            allocations.append(
                AllocationItem(
                    ad_id=m.ad_id,
                    scope_id=m.scope_id,
                    allocated_usd=unit_cost,
                    strategy="bundle",
                    limiting_constraint=f"bundle_selection:{opt_id}",
                    expected_outcomes=_expected_outcomes_for_spend(m, unit_cost),
                    expected_cpo_usd=m.cpo_usd,
                    evidence_status=m.evidence_status,
                    evidence_refs=_evidence_refs_for(m),
                )
            )

    for s in summaries:
        if s.eligible_for_allocation and s.ad_id not in chosen_ad_ids:
            rejected[s.ad_id] = ["not_selected_by_bundle_solver"]

    total_allocated, unallocated = _reconcile_totals(total_budget, allocations)
    return OptimizationResult(
        case_id=req.case_id,
        total_budget_usd=_round_money(total_budget),
        total_allocated_usd=total_allocated,
        unallocated_budget_usd=unallocated,
        strategy_used="bundle",
        allocations=sorted(allocations, key=lambda a: a.ad_id),
        rejected_ads=rejected,
        scope_spend_usd={k: _round_money(v) for k, v in sorted(scope_spend.items())},
        comparisons={
            "bundle_search": {
                "options_count": len(options),
                "evaluated_combinations": evaluated_count,
                "feasible_combinations": feasible_count,
                "exact_search": exact,
                "selected_options": [o[0] for o in best_subset],
            }
        },
        warnings=warnings,
        exact_global_optimality_claimed=exact,
    )


def evaluate_bundle_options(
    bundle: CaseBundle,
    summaries: list[AdPerformanceSummary],
    options: list[BundleOption],
) -> list[BundleOption]:
    """Validate an explicit list of ``BundleOption`` objects against constraints."""
    by_id = {s.ad_id: s for s in summaries}
    scope_caps = {
        s.scope_id: float(s.scope_cap_usd)
        for s in bundle.scopes
        if s.scope_cap_usd is not None
    }
    evaluated: list[BundleOption] = []
    for opt in options:
        reasons: list[str] = []
        if opt.fixed_cost_usd > bundle.request.budget_usd + EPS:
            reasons.append("exceeds_global_budget")
        for ad_id in opt.ad_ids:
            s = by_id.get(ad_id)
            if s is None:
                reasons.append(f"missing_ad:{ad_id}")
            elif not s.eligible_for_allocation:
                reasons.append(f"ineligible_ad:{ad_id}")
        for scope_id in opt.scope_ids:
            if scope_id in scope_caps and opt.fixed_cost_usd > scope_caps[scope_id] + EPS:
                reasons.append(f"exceeds_scope_cap:{scope_id}")
        evaluated.append(
            opt.model_copy(update={"feasible": len(reasons) == 0, "rejection_reasons": reasons})
        )
    return evaluated


def _total_expected_outcomes(result: OptimizationResult) -> float:
    return round(sum(a.expected_outcomes or 0.0 for a in result.allocations), 4)


def optimize_campaign_budget(
    bundle: CaseBundle,
    summaries: list[AdPerformanceSummary],
    *,
    mode: str = "hybrid",
) -> OptimizationResult:
    """Run ``greedy``, ``bundle``, or ``hybrid`` optimization deterministically."""
    normalized = mode.strip().lower()
    if normalized == "greedy":
        return run_greedy_optimizer(bundle, summaries)
    if normalized == "bundle":
        return run_bundle_solver(bundle, summaries)
    if normalized != "hybrid":
        raise OptimizationError(
            f"Unknown optimization mode {mode!r}. Expected greedy, bundle, or hybrid.",
            context={"mode": mode},
        )

    greedy_res = run_greedy_optimizer(bundle, summaries)
    has_discrete = any(
        s.eligible_for_allocation
        and (s.bundle_group or (s.fixed_cost_usd is not None and s.fixed_cost_usd > 0))
        for s in summaries
    )
    if not has_discrete:
        greedy_res.comparisons["strategies"] = {
            "greedy": {
                "total_allocated_usd": greedy_res.total_allocated_usd,
                "expected_outcomes": _total_expected_outcomes(greedy_res),
            },
            "bundle": None,
            "selected": "greedy",
            "reason": "No eligible fixed-cost or grouped bundle options present.",
        }
        return greedy_res

    bundle_res = run_bundle_solver(bundle, summaries)
    g_out = _total_expected_outcomes(greedy_res)
    b_out = _total_expected_outcomes(bundle_res)

    comparison: dict[str, Any] = {
        "greedy": {
            "total_allocated_usd": greedy_res.total_allocated_usd,
            "unallocated_budget_usd": greedy_res.unallocated_budget_usd,
            "expected_outcomes": g_out,
        },
        "bundle": {
            "total_allocated_usd": bundle_res.total_allocated_usd,
            "unallocated_budget_usd": bundle_res.unallocated_budget_usd,
            "expected_outcomes": b_out,
            "exact_search": bundle_res.exact_global_optimality_claimed,
        },
    }

    if b_out > g_out + 1e-6 or (
        abs(b_out - g_out) <= 1e-6 and bundle_res.total_allocated_usd < greedy_res.total_allocated_usd
    ):
        comparison["selected"] = "bundle"
        comparison["reason"] = "Bundle solver achieved higher (or tied cheaper) expected outcomes."
        bundle_res.comparisons["strategies"] = comparison
        return bundle_res

    comparison["selected"] = "greedy"
    comparison["reason"] = "Greedy allocation matched or outperformed discrete bundle selection."
    greedy_res.comparisons["strategies"] = comparison
    return greedy_res
