"""Performance analysis and evidence management engine.

Core safety rules:
- ``pending``, ``partial_window``, and ``unavailable`` evidence are NEVER
  silently converted into zero or treated as ``confirmed``.
- ``projected`` is NEVER assigned unless an explicit projection calculation is
  invoked.
- Low primary Cost Per Outcome (CPO) never overrides a violated protected
  secondary metric constraint.
- Every computed metric preserves traceable ``EvidenceItem`` references.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from .data_retrieval import (
    CONFIRMED_STATUS_TOKENS,
    PARTIAL_STATUS_TOKENS,
    PENDING_STATUS_TOKENS,
)
from .models import (
    AdLimitRecord,
    AdPerformanceSummary,
    AdRecord,
    CaseBundle,
    DeliveryReport,
    EvidenceItem,
    EvidenceStatus,
    OutcomeReport,
    ScopeRecord,
    SecondaryReport,
)


def classify_record_status(
    raw_status: str | None,
    *,
    window_end: date | None,
    cutoff_date: date | None,
    has_usable_value: bool,
) -> tuple[EvidenceStatus, str]:
    """Determine evidence lifecycle status for a single report record."""
    if not has_usable_value:
        return (
            EvidenceStatus.UNAVAILABLE,
            "Record contains no usable numeric measurement.",
        )

    token = (raw_status or "").strip().lower()
    if token in PENDING_STATUS_TOKENS:
        return (
            EvidenceStatus.PENDING,
            f"Report status is '{raw_status}'; observation has not settled yet.",
        )
    if token in PARTIAL_STATUS_TOKENS:
        return (
            EvidenceStatus.PARTIAL_WINDOW,
            f"Report status is '{raw_status}'; observation window is incomplete.",
        )
    if window_end is not None and cutoff_date is not None and window_end > cutoff_date:
        return (
            EvidenceStatus.PARTIAL_WINDOW,
            f"Observation window ends {window_end.isoformat()} after cutoff {cutoff_date.isoformat()}.",
        )
    if not token or token in CONFIRMED_STATUS_TOKENS:
        return (
            EvidenceStatus.CONFIRMED,
            "Settled observation within the reporting cutoff.",
        )
    return (
        EvidenceStatus.PENDING,
        f"Unrecognized report status '{raw_status}'; treated cautiously as pending.",
    )


def _aggregate_group_status(statuses: list[EvidenceStatus]) -> EvidenceStatus:
    """Summarize multiple record statuses without promoting unconfirmed to confirmed."""
    if not statuses:
        return EvidenceStatus.UNAVAILABLE
    if EvidenceStatus.CONFIRMED in statuses:
        return EvidenceStatus.CONFIRMED
    if EvidenceStatus.PENDING in statuses:
        return EvidenceStatus.PENDING
    if EvidenceStatus.PARTIAL_WINDOW in statuses:
        return EvidenceStatus.PARTIAL_WINDOW
    return EvidenceStatus.UNAVAILABLE


def _safe_div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _evaluate_secondary(
    reports: list[SecondaryReport],
    *,
    cutoff_date: date | None,
    target_metric_name: str | None,
    ad_id: str,
    case_id: str,
) -> tuple[str | None, float | None, EvidenceStatus, list[EvidenceItem], list[str]]:
    """Aggregate confirmed secondary metric reports using exact numerator/denominator weighting."""
    notes: list[str] = []
    evidence: list[EvidenceItem] = []

    matching = reports
    if target_metric_name:
        target_norm = target_metric_name.strip().lower()
        exact = [
            r for r in reports if (r.metric_name or "").strip().lower() == target_norm
        ]
        if exact:
            matching = exact

    statuses: list[EvidenceStatus] = []
    total_num = 0.0
    total_den = 0.0
    has_num_den = False
    confirmed_rates: list[float] = []
    metric_name = target_metric_name

    for r in matching:
        usable = (r.numerator is not None and r.denominator is not None) or r.rate is not None
        status, explanation = classify_record_status(
            r.status,
            window_end=r.window_end,
            cutoff_date=cutoff_date,
            has_usable_value=usable,
        )
        statuses.append(status)
        evidence.append(
            EvidenceItem(
                ref_id=r.evidence_ref or f"secondary_reports:{ad_id}",
                source_table="secondary_reports",
                status=status,
                explanation=explanation,
                record_date=r.report_date.isoformat() if r.report_date else None,
                raw_status=r.status,
                ad_id=ad_id,
                case_id=case_id,
            )
        )
        if status is not EvidenceStatus.CONFIRMED:
            continue
        if metric_name is None and r.metric_name:
            metric_name = r.metric_name
        if r.numerator is not None and r.denominator is not None and r.denominator > 0:
            total_num += r.numerator
            total_den += r.denominator
            has_num_den = True
        elif r.rate is not None:
            confirmed_rates.append(r.rate)

    overall_status = _aggregate_group_status(statuses)
    if has_num_den and total_den > 0:
        return metric_name, total_num / total_den, overall_status, evidence, notes
    if confirmed_rates:
        if len(confirmed_rates) > 1:
            notes.append(
                "Multiple confirmed secondary rates lacked denominators; used arithmetic mean."
            )
        return (
            metric_name,
            sum(confirmed_rates) / len(confirmed_rates),
            overall_status,
            evidence,
            notes,
        )
    return metric_name, None, overall_status, evidence, notes


def estimate_projected_performance(
    summary: AdPerformanceSummary,
    *,
    historical_cpo_usd: float,
    assumption_note: str,
) -> AdPerformanceSummary:
    """Create an explicit ``projected`` estimate without overwriting confirmed observations.

    Only call this helper when a real assumption-based projection is explicitly
    requested. Returns a copy marked ``EvidenceStatus.PROJECTED`` so callers
    never confuse a projection with an observed outcome.
    """
    if historical_cpo_usd <= 0:
        raise ValueError("historical_cpo_usd must be positive for projection.")
    projected_rate = 1.0 / historical_cpo_usd
    item = EvidenceItem(
        ref_id=f"projection:{summary.ad_id}",
        source_table="projection_model",
        status=EvidenceStatus.PROJECTED,
        explanation=f"Projected outcomes/USD = 1 / {historical_cpo_usd:.4f} ({assumption_note}).",
        ad_id=summary.ad_id,
    )
    return summary.model_copy(
        update={
            "evidence_status": EvidenceStatus.PROJECTED,
            "projected_outcomes_per_usd": projected_rate,
            "evidence_items": [*summary.evidence_items, item],
            "data_quality_notes": [
                *summary.data_quality_notes,
                f"Projected estimate attached (NOT confirmed observation): {assumption_note}",
            ],
        }
    )


def analyze_case_performance(
    bundle: CaseBundle,
    *,
    require_confirmed_secondary_when_constrained: bool = True,
) -> list[AdPerformanceSummary]:
    """Compute per-ad performance metrics, evidence statuses, and eligibility."""
    req = bundle.request
    cutoff = req.reporting_cutoff_date

    scopes_by_id: dict[str, ScopeRecord] = {s.scope_id: s for s in bundle.scopes}
    limits_by_ad: dict[str, AdLimitRecord] = {}
    for lim in bundle.ad_limits:
        # Keep the tightest cap if duplicate limit rows exist for the same ad.
        existing = limits_by_ad.get(lim.ad_id)
        if existing is None:
            limits_by_ad[lim.ad_id] = lim
        else:
            limits_by_ad[lim.ad_id] = AdLimitRecord(
                ad_id=lim.ad_id,
                case_id=lim.case_id or existing.case_id,
                max_spend_usd=_min_optional(existing.max_spend_usd, lim.max_spend_usd),
                min_spend_usd=_max_optional(existing.min_spend_usd, lim.min_spend_usd),
                remaining_capacity=_min_optional(
                    existing.remaining_capacity, lim.remaining_capacity
                ),
                estimated_cost_per_unit=_min_optional(
                    existing.estimated_cost_per_unit, lim.estimated_cost_per_unit
                ),
                evidence_ref=existing.evidence_ref or lim.evidence_ref,
            )

    delivery_by_ad: dict[str, list[DeliveryReport]] = defaultdict(list)
    for d in bundle.delivery_reports:
        delivery_by_ad[d.ad_id].append(d)

    outcomes_by_ad: dict[str, list[OutcomeReport]] = defaultdict(list)
    for o in bundle.outcome_reports:
        outcomes_by_ad[o.ad_id].append(o)

    secondary_by_ad: dict[str, list[SecondaryReport]] = defaultdict(list)
    for s in bundle.secondary_reports:
        secondary_by_ad[s.ad_id].append(s)

    summaries: list[AdPerformanceSummary] = []
    for ad in sorted(bundle.ads, key=lambda a: a.ad_id):
        summaries.append(
            _analyze_single_ad(
                ad=ad,
                req_case_id=req.case_id,
                primary_objective=req.primary_objective,
                secondary_metric_name=req.secondary_metric_name,
                secondary_max_rate=req.secondary_max_rate,
                cutoff=cutoff,
                scopes_by_id=scopes_by_id,
                limit=limits_by_ad.get(ad.ad_id),
                deliveries=delivery_by_ad.get(ad.ad_id, []),
                outcomes=outcomes_by_ad.get(ad.ad_id, []),
                secondaries=secondary_by_ad.get(ad.ad_id, []),
                require_confirmed_secondary=require_confirmed_secondary_when_constrained,
            )
        )
    return summaries


def _min_optional(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def _max_optional(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _analyze_single_ad(
    *,
    ad: AdRecord,
    req_case_id: str,
    primary_objective: str,
    secondary_metric_name: str | None,
    secondary_max_rate: float | None,
    cutoff: date | None,
    scopes_by_id: dict[str, ScopeRecord],
    limit: AdLimitRecord | None,
    deliveries: list[DeliveryReport],
    outcomes: list[OutcomeReport],
    secondaries: list[SecondaryReport],
    require_confirmed_secondary: bool,
) -> AdPerformanceSummary:
    evidence_items: list[EvidenceItem] = []
    notes: list[str] = []
    rejection_reasons: list[str] = []

    if ad.evidence_ref:
        evidence_items.append(
            EvidenceItem(
                ref_id=ad.evidence_ref,
                source_table="ads",
                status=EvidenceStatus.CONFIRMED,
                explanation="Advertisement metadata record.",
                ad_id=ad.ad_id,
                case_id=req_case_id,
            )
        )

    # Delivery aggregation (confirmed only)
    delivery_statuses: list[EvidenceStatus] = []
    spend_sum = 0.0
    has_spend = False
    impressions_sum = 0
    has_impressions = False
    clicks_sum = 0
    has_clicks = False

    for d in deliveries:
        usable = d.spend_usd is not None or d.impressions is not None or d.clicks is not None
        status, explanation = classify_record_status(
            d.status,
            window_end=d.window_end,
            cutoff_date=cutoff,
            has_usable_value=usable,
        )
        delivery_statuses.append(status)
        evidence_items.append(
            EvidenceItem(
                ref_id=d.evidence_ref or f"delivery_report:{ad.ad_id}",
                source_table="delivery_report",
                status=status,
                explanation=explanation,
                record_date=d.report_date.isoformat() if d.report_date else None,
                raw_status=d.status,
                ad_id=ad.ad_id,
                case_id=req_case_id,
            )
        )
        if status is EvidenceStatus.CONFIRMED:
            if d.spend_usd is not None:
                spend_sum += d.spend_usd
                has_spend = True
            if d.impressions is not None:
                impressions_sum += d.impressions
                has_impressions = True
            if d.clicks is not None:
                clicks_sum += d.clicks
                has_clicks = True

    delivery_status = _aggregate_group_status(delivery_statuses)

    # Primary outcome aggregation (confirmed only)
    outcome_statuses: list[EvidenceStatus] = []
    outcomes_sum = 0.0
    has_outcomes = False
    net_value_sum = 0.0
    has_net_value = False

    for o in outcomes:
        usable = o.outcomes is not None or o.net_value_usd is not None
        status, explanation = classify_record_status(
            o.status,
            window_end=o.window_end,
            cutoff_date=cutoff,
            has_usable_value=usable,
        )
        outcome_statuses.append(status)
        evidence_items.append(
            EvidenceItem(
                ref_id=o.evidence_ref or f"outcome_reports:{ad.ad_id}",
                source_table="outcome_reports",
                status=status,
                explanation=explanation,
                record_date=o.report_date.isoformat() if o.report_date else None,
                raw_status=o.status,
                ad_id=ad.ad_id,
                case_id=req_case_id,
            )
        )
        if status is EvidenceStatus.CONFIRMED:
            if o.outcomes is not None:
                outcomes_sum += o.outcomes
                has_outcomes = True
            if o.net_value_usd is not None:
                net_value_sum += o.net_value_usd
                has_net_value = True

    primary_status = _aggregate_group_status(outcome_statuses)

    # Secondary metrics (confirmed only)
    sec_name, sec_rate, sec_status, sec_evidence, sec_notes = _evaluate_secondary(
        secondaries,
        cutoff_date=cutoff,
        target_metric_name=secondary_metric_name,
        ad_id=ad.ad_id,
        case_id=req_case_id,
    )
    evidence_items.extend(sec_evidence)
    notes.extend(sec_notes)

    if limit and limit.evidence_ref:
        evidence_items.append(
            EvidenceItem(
                ref_id=limit.evidence_ref,
                source_table="ad_limits",
                status=EvidenceStatus.CONFIRMED,
                explanation="Advertisement spending limit and capacity record.",
                ad_id=ad.ad_id,
                case_id=req_case_id,
            )
        )

    spend_usd = spend_sum if has_spend else None
    impressions = impressions_sum if has_impressions else None
    clicks = clicks_sum if has_clicks else None
    confirmed_outcomes = outcomes_sum if has_outcomes else None
    net_value_usd = net_value_sum if has_net_value else None

    cpo_usd = _safe_div(spend_usd, confirmed_outcomes) if (confirmed_outcomes and confirmed_outcomes > 0) else None
    ctr = _safe_div(float(clicks) if clicks is not None else None, float(impressions) if impressions is not None else None)
    cpc_usd = _safe_div(spend_usd, float(clicks) if clicks is not None else None)
    cvr = _safe_div(confirmed_outcomes, float(clicks) if clicks is not None else None)

    # Efficiency score: confirmed outcomes per USD (higher is better; net value ratio if outcomes absent)
    efficiency_score: float | None = None
    if cpo_usd is not None and cpo_usd > 0:
        efficiency_score = 1.0 / cpo_usd
    elif net_value_usd is not None and spend_usd is not None and spend_usd > 0:
        efficiency_score = net_value_usd / spend_usd

    # Combined primary/delivery status — never upgrade unconfirmed evidence to confirmed.
    if (
        delivery_status is EvidenceStatus.CONFIRMED
        and primary_status is EvidenceStatus.CONFIRMED
    ):
        overall_status = EvidenceStatus.CONFIRMED
    elif EvidenceStatus.PENDING in (delivery_status, primary_status):
        overall_status = EvidenceStatus.PENDING
    elif EvidenceStatus.PARTIAL_WINDOW in (delivery_status, primary_status):
        overall_status = EvidenceStatus.PARTIAL_WINDOW
    else:
        overall_status = EvidenceStatus.UNAVAILABLE

    # Eligibility checks
    if not ad.eligible:
        rejection_reasons.append("ad_marked_ineligible")

    if scopes_by_id:
        if not ad.scope_id:
            rejection_reasons.append("missing_scope_id")
        else:
            scope = scopes_by_id.get(ad.scope_id)
            if scope is None:
                rejection_reasons.append(f"scope_not_found:{ad.scope_id}")
            elif not scope.eligible:
                rejection_reasons.append(f"scope_ineligible:{ad.scope_id}")

    if delivery_status is not EvidenceStatus.CONFIRMED or spend_usd is None:
        rejection_reasons.append(f"delivery_evidence_{delivery_status.value}")

    if primary_status is not EvidenceStatus.CONFIRMED or confirmed_outcomes is None:
        rejection_reasons.append(f"primary_evidence_{primary_status.value}")
    elif confirmed_outcomes <= 0:
        rejection_reasons.append("zero_confirmed_outcomes")

    secondary_violated = False
    if secondary_max_rate is not None:
        if sec_status is EvidenceStatus.CONFIRMED and sec_rate is not None:
            if sec_rate > secondary_max_rate:
                secondary_violated = True
                rejection_reasons.append(
                    f"secondary_constraint_violated:{sec_name or 'secondary'}="
                    f"{sec_rate:.4f}>{secondary_max_rate:.4f}"
                )
        elif require_confirmed_secondary:
            rejection_reasons.append(f"secondary_evidence_{sec_status.value}")
        else:
            notes.append(
                f"Secondary metric evidence is {sec_status.value}; not verified against max {secondary_max_rate:.4f}."
            )

    remaining_capacity = limit.remaining_capacity if limit else None
    max_spend_usd = limit.max_spend_usd if limit else None
    min_spend_usd = limit.min_spend_usd if limit else None

    if remaining_capacity is not None and remaining_capacity <= 0:
        rejection_reasons.append("no_remaining_capacity")
    if max_spend_usd is not None and max_spend_usd <= 0:
        rejection_reasons.append("zero_ad_spend_cap")
    if (
        min_spend_usd is not None
        and max_spend_usd is not None
        and min_spend_usd > max_spend_usd
    ):
        rejection_reasons.append("min_spend_exceeds_max_spend")

    eligible_for_allocation = len(rejection_reasons) == 0

    return AdPerformanceSummary(
        ad_id=ad.ad_id,
        scope_id=ad.scope_id,
        primary_objective=primary_objective,
        spend_usd=round(spend_usd, 4) if spend_usd is not None else None,
        impressions=impressions,
        clicks=clicks,
        confirmed_outcomes=round(confirmed_outcomes, 4) if confirmed_outcomes is not None else None,
        net_value_usd=round(net_value_usd, 4) if net_value_usd is not None else None,
        cpo_usd=round(cpo_usd, 4) if cpo_usd is not None else None,
        ctr=round(ctr, 6) if ctr is not None else None,
        cpc_usd=round(cpc_usd, 4) if cpc_usd is not None else None,
        cvr=round(cvr, 6) if cvr is not None else None,
        secondary_metric_name=sec_name,
        secondary_rate=round(sec_rate, 6) if sec_rate is not None else None,
        secondary_threshold=secondary_max_rate,
        secondary_violated=secondary_violated,
        remaining_capacity=remaining_capacity,
        max_spend_usd=max_spend_usd,
        min_spend_usd=min_spend_usd,
        fixed_cost_usd=ad.fixed_cost_usd,
        bundle_group=ad.bundle_group,
        evidence_status=overall_status,
        primary_evidence_status=primary_status,
        secondary_evidence_status=sec_status,
        delivery_evidence_status=delivery_status,
        efficiency_score=round(efficiency_score, 6) if efficiency_score is not None else None,
        eligible_for_allocation=eligible_for_allocation,
        rejection_reasons=rejection_reasons,
        evidence_items=evidence_items,
        data_quality_notes=notes,
    )
