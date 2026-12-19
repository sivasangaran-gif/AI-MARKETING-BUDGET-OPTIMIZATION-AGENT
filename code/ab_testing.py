"""Statistical A/B testing evaluation and experiment feasibility engine.

Pure Python stdlib implementation (two-proportion z-test, normal CDF via
``math.erf``, Acklam rational approximation for inverse normal CDF) so no heavy
scientific dependency is required.

Distinguishes strictly between:
- ``completed``: Observed sample counts exist for both control and treatment.
- ``proposed``: Valid plan meets sample, budget, and deadline constraints.
- ``blocked``: Missing baseline/parameters or insufficient upstream evidence.
- ``infeasible``: Required sample exceeds available budget or deadline.
"""

from __future__ import annotations

import math

from .models import ABTestAnalysis, ABTestRecord, CaseBundle, ExperimentStatus


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (Acklam's approximation, |err| < 1.15e-9)."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"Probability p must be strictly in (0, 1), got {p}.")

    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )

    p_low = 0.02425
    p_high = 1.0 - p_low
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    )


def estimate_sample_size_per_arm(
    baseline_rate: float,
    mde_absolute: float,
    *,
    alpha: float = 0.05,
    power: float = 0.80,
) -> int:
    """Estimate sample size per arm for a two-sided two-proportion z-test."""
    if not (0.0 < baseline_rate < 1.0):
        raise ValueError("baseline_rate must be strictly between 0 and 1.")
    p2 = baseline_rate + mde_absolute
    if mde_absolute <= 0 or not (0.0 < p2 < 1.0):
        raise ValueError("baseline_rate + mde_absolute must be strictly between 0 and 1.")
    if not (0.0 < alpha < 1.0) or not (0.0 < power < 1.0):
        raise ValueError("alpha and power must be strictly between 0 and 1.")

    z_alpha = norm_ppf(1.0 - alpha / 2.0)
    z_beta = norm_ppf(power)
    p_bar = 0.5 * (baseline_rate + p2)
    term_null = z_alpha * math.sqrt(2.0 * p_bar * (1.0 - p_bar))
    term_alt = z_beta * math.sqrt(baseline_rate * (1.0 - baseline_rate) + p2 * (1.0 - p2))
    n = ((term_null + term_alt) / mde_absolute) ** 2
    return int(math.ceil(n))


def analyze_completed_ab_test(
    record: ABTestRecord,
    *,
    alpha: float = 0.05,
    power: float = 0.80,
) -> ABTestAnalysis:
    """Evaluate a completed two-arm experiment using pooled two-proportion z-test."""
    c_conv = record.control_conversions
    c_tot = record.control_total
    t_conv = record.treatment_conversions
    t_tot = record.treatment_total
    refs = [record.evidence_ref] if record.evidence_ref else []

    if (
        c_conv is None
        or c_tot is None
        or t_conv is None
        or t_tot is None
        or c_tot <= 0
        or t_tot <= 0
    ):
        return ABTestAnalysis(
            test_id=record.test_id,
            control_ad_id=record.control_ad_id,
            treatment_ad_id=record.treatment_ad_id,
            changed_element=record.changed_element,
            status=ExperimentStatus.BLOCKED,
            alpha=alpha,
            power=power,
            reasons=["Incomplete or zero-denominator sample counts."],
            evidence_refs=refs,
            is_projected_plan=False,
        )

    if c_conv > c_tot or t_conv > t_tot:
        return ABTestAnalysis(
            test_id=record.test_id,
            control_ad_id=record.control_ad_id,
            treatment_ad_id=record.treatment_ad_id,
            changed_element=record.changed_element,
            status=ExperimentStatus.BLOCKED,
            alpha=alpha,
            power=power,
            reasons=["Invalid counts: conversions exceed total observations."],
            evidence_refs=refs,
            is_projected_plan=False,
        )

    p_c = c_conv / c_tot
    p_t = t_conv / t_tot
    diff = p_t - p_c
    rel_lift = (diff / p_c) if p_c > 0 else None

    pooled = (c_conv + t_conv) / (c_tot + t_tot)
    se_pooled = math.sqrt(pooled * (1.0 - pooled) * (1.0 / c_tot + 1.0 / t_tot))
    if se_pooled == 0:
        z_score = 0.0
        p_value = 1.0
    else:
        z_score = diff / se_pooled
        p_value = 2.0 * (1.0 - norm_cdf(abs(z_score)))

    # Unpooled Wald 95% CI for difference in proportions, clamped to valid [-1, 1] bounds.
    z_ci = norm_ppf(0.975)
    se_diff = math.sqrt((p_c * (1.0 - p_c) / c_tot) + (p_t * (1.0 - p_t) / t_tot))
    ci_low = max(-1.0, diff - z_ci * se_diff)
    ci_high = min(1.0, diff + z_ci * se_diff)

    significant = p_value < alpha
    reasons: list[str] = []
    if c_tot < 30 or t_tot < 30:
        reasons.append("Small sample size (<30 per arm); normal approximation may be unreliable.")
        significant = False
    if significant:
        reasons.append(f"Statistically significant lift detected (p={p_value:.4g} < alpha={alpha}).")
    else:
        reasons.append(
            f"Not statistically significant at alpha={alpha} (p={p_value:.4g})."
        )

    return ABTestAnalysis(
        test_id=record.test_id,
        control_ad_id=record.control_ad_id,
        treatment_ad_id=record.treatment_ad_id,
        changed_element=record.changed_element,
        status=ExperimentStatus.COMPLETED,
        alpha=alpha,
        power=power,
        baseline_rate=round(p_c, 6),
        treatment_rate=round(p_t, 6),
        absolute_lift=round(diff, 6),
        relative_lift=round(rel_lift, 6) if rel_lift is not None else None,
        z_score=round(z_score, 4),
        p_value=round(p_value, 6),
        confidence_interval_95=(round(ci_low, 6), round(ci_high, 6)),
        statistically_significant=significant,
        reasons=reasons,
        evidence_refs=refs,
        is_projected_plan=False,
    )


def plan_ab_experiment(
    record: ABTestRecord,
    *,
    baseline_rate: float | None,
    mde_absolute: float = 0.02,
    alpha: float = 0.05,
    power: float = 0.80,
    available_budget_usd: float | None = None,
    remaining_days: float | None = None,
) -> ABTestAnalysis:
    """Estimate sample size, duration, budget, and deadline feasibility for a planned test."""
    refs = [record.evidence_ref] if record.evidence_ref else []
    if baseline_rate is None or not (0.0 < baseline_rate < 1.0):
        return ABTestAnalysis(
            test_id=record.test_id,
            control_ad_id=record.control_ad_id,
            treatment_ad_id=record.treatment_ad_id,
            changed_element=record.changed_element,
            status=ExperimentStatus.BLOCKED,
            alpha=alpha,
            power=power,
            minimum_detectable_effect=mde_absolute,
            reasons=["Missing or invalid baseline conversion rate; cannot size experiment."],
            evidence_refs=refs,
            is_projected_plan=True,
        )

    if baseline_rate + mde_absolute >= 1.0 or mde_absolute <= 0:
        return ABTestAnalysis(
            test_id=record.test_id,
            control_ad_id=record.control_ad_id,
            treatment_ad_id=record.treatment_ad_id,
            changed_element=record.changed_element,
            status=ExperimentStatus.BLOCKED,
            alpha=alpha,
            power=power,
            baseline_rate=round(baseline_rate, 6),
            minimum_detectable_effect=mde_absolute,
            reasons=["Invalid MDE for baseline rate (baseline + MDE must be in (0, 1))."],
            evidence_refs=refs,
            is_projected_plan=True,
        )

    if not (0.0 < alpha < 1.0) or not (0.0 < power < 1.0):
        return ABTestAnalysis(
            test_id=record.test_id,
            control_ad_id=record.control_ad_id,
            treatment_ad_id=record.treatment_ad_id,
            changed_element=record.changed_element,
            status=ExperimentStatus.BLOCKED,
            alpha=alpha,
            power=power,
            baseline_rate=round(baseline_rate, 6),
            minimum_detectable_effect=mde_absolute,
            reasons=["alpha and power must be strictly between 0 and 1."],
            evidence_refs=refs,
            is_projected_plan=True,
        )

    n_arm = estimate_sample_size_per_arm(baseline_rate, mde_absolute, alpha=alpha, power=power)
    n_total = n_arm * 2

    est_days: float | None = None
    deadline_feasible: bool | None = None
    if record.daily_sample_capacity and record.daily_sample_capacity > 0:
        est_days = round(n_total / record.daily_sample_capacity, 2)
        if remaining_days is not None:
            deadline_feasible = est_days <= remaining_days

    est_budget: float | None = None
    budget_feasible: bool | None = None
    if record.cost_per_sample_usd is not None and record.cost_per_sample_usd >= 0:
        est_budget = round(n_total * record.cost_per_sample_usd, 2)
        if available_budget_usd is not None:
            budget_feasible = est_budget <= available_budget_usd

    reasons: list[str] = []
    if budget_feasible is False:
        reasons.append(
            f"Estimated test budget (${est_budget:.2f}) exceeds available budget (${available_budget_usd:.2f})."
        )
    if deadline_feasible is False:
        reasons.append(
            f"Estimated duration ({est_days:.1f}d) exceeds remaining deadline ({remaining_days:.1f}d)."
        )

    if budget_feasible is False or deadline_feasible is False:
        status = ExperimentStatus.INFEASIBLE
    elif record.daily_sample_capacity is None and record.cost_per_sample_usd is None:
        status = ExperimentStatus.PROPOSED
        reasons.append("Sample size calculated; duration/cost capacity inputs not provided.")
    else:
        status = ExperimentStatus.PROPOSED
        reasons.append("Planned experiment appears feasible under provided budget/deadline inputs.")

    return ABTestAnalysis(
        test_id=record.test_id,
        control_ad_id=record.control_ad_id,
        treatment_ad_id=record.treatment_ad_id,
        changed_element=record.changed_element,
        status=status,
        alpha=alpha,
        power=power,
        minimum_detectable_effect=mde_absolute,
        baseline_rate=round(baseline_rate, 6),
        required_sample_per_arm=n_arm,
        required_total_sample=n_total,
        estimated_duration_days=est_days,
        estimated_budget_usd=est_budget,
        budget_feasible=budget_feasible,
        deadline_feasible=deadline_feasible,
        reasons=reasons,
        evidence_refs=refs,
        is_projected_plan=True,
    )


def analyze_case_ab_tests(
    bundle: CaseBundle,
    *,
    default_baseline_rates: dict[str, float] | None = None,
    available_budget_usd: float | None = None,
    default_mde: float = 0.02,
    alpha: float = 0.05,
    power: float = 0.80,
) -> list[ABTestAnalysis]:
    """Classify and analyze every A/B test record in a campaign bundle."""
    req = bundle.request
    remaining_days: float | None = None
    if req.deadline_date is not None and req.reporting_cutoff_date is not None:
        remaining_days = float((req.deadline_date - req.reporting_cutoff_date).days)
    budget = available_budget_usd if available_budget_usd is not None else req.budget_usd
    baselines = default_baseline_rates or {}

    results: list[ABTestAnalysis] = []
    for rec in bundle.ab_tests:
        raw_status = (rec.status or "").strip().lower()
        has_counts = (
            rec.control_conversions is not None
            and rec.control_total is not None
            and rec.treatment_conversions is not None
            and rec.treatment_total is not None
        )
        if raw_status == "blocked":
            results.append(
                ABTestAnalysis(
                    test_id=rec.test_id,
                    control_ad_id=rec.control_ad_id,
                    treatment_ad_id=rec.treatment_ad_id,
                    changed_element=rec.changed_element,
                    status=ExperimentStatus.BLOCKED,
                    alpha=alpha,
                    power=power,
                    reasons=["Experiment explicitly marked blocked in source data."],
                    evidence_refs=[rec.evidence_ref] if rec.evidence_ref else [],
                    is_projected_plan=False,
                )
            )
        elif has_counts or raw_status in {"completed", "complete", "finished"}:
            results.append(analyze_completed_ab_test(rec, alpha=alpha, power=power))
        else:
            base = baselines.get(rec.control_ad_id)
            if base is None and rec.control_conversions is not None and rec.control_total:
                base = rec.control_conversions / rec.control_total
            results.append(
                plan_ab_experiment(
                    rec,
                    baseline_rate=base,
                    mde_absolute=default_mde,
                    alpha=alpha,
                    power=power,
                    available_budget_usd=budget,
                    remaining_days=remaining_days,
                )
            )
    return results
