"""Pydantic v2 domain models for the Marketing Budget Optimization Agent.

IMPORTANT:
    These models define the internal development framework schema. Because the
    original HackerRank Orchestrate challenge dataset and official instructions
    are not present in this workspace, column mappings are configurable and MUST
    be verified against the real dataset before claiming official compatibility.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceStatus(str, Enum):
    """Explicit evidence lifecycle status for observations and metrics.

    - ``confirmed``: Valid, settled observation within the reporting cutoff.
    - ``pending``: Report exists but has not settled (never treated as zero).
    - ``partial_window``: Observation window is incomplete at cutoff.
    - ``unavailable``: No usable evidence record exists.
    - ``projected``: Calculated estimate/forecast (never assigned without an
      explicit projection calculation).
    """

    CONFIRMED = "confirmed"
    PENDING = "pending"
    PARTIAL_WINDOW = "partial_window"
    UNAVAILABLE = "unavailable"
    PROJECTED = "projected"


class ExperimentStatus(str, Enum):
    """Classification of A/B experiment records and proposals."""

    COMPLETED = "completed"
    PROPOSED = "proposed"
    BLOCKED = "blocked"
    INFEASIBLE = "infeasible"


class CampaignRequest(BaseModel):
    """Normalized marketing campaign budget optimization request."""

    model_config = ConfigDict(extra="allow")

    case_id: str = Field(..., min_length=1)
    campaign_name: str | None = None
    budget_usd: float = Field(..., ge=0.0)
    primary_objective: str = "acquisition"
    secondary_metric_name: str | None = None
    secondary_max_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    reporting_cutoff_date: date | None = None
    deadline_date: date | None = None
    notes: str | None = None


class ScopeRecord(BaseModel):
    """Eligible geographical or channel scope for a campaign case."""

    model_config = ConfigDict(extra="allow")

    case_id: str
    scope_id: str
    scope_name: str | None = None
    eligible: bool = True
    scope_cap_usd: float | None = Field(default=None, ge=0.0)
    evidence_ref: str | None = None


class AdRecord(BaseModel):
    """Advertisement entity metadata."""

    model_config = ConfigDict(extra="allow")

    ad_id: str
    case_id: str | None = None
    scope_id: str | None = None
    ad_name: str | None = None
    channel: str | None = None
    eligible: bool = True
    media_path: str | None = None
    language: str | None = None
    script_text: str | None = None
    fixed_cost_usd: float | None = Field(default=None, ge=0.0)
    bundle_group: str | None = None
    evidence_ref: str | None = None


class AdLimitRecord(BaseModel):
    """Spending cap and capacity constraints for an advertisement."""

    model_config = ConfigDict(extra="allow")

    ad_id: str
    case_id: str | None = None
    max_spend_usd: float | None = Field(default=None, ge=0.0)
    min_spend_usd: float | None = Field(default=None, ge=0.0)
    remaining_capacity: float | None = Field(default=None, ge=0.0)
    estimated_cost_per_unit: float | None = Field(default=None, ge=0.0)
    evidence_ref: str | None = None


class DeliveryReport(BaseModel):
    """Historical delivery report record (spend, impressions, clicks)."""

    model_config = ConfigDict(extra="allow")

    report_id: str | None = None
    ad_id: str
    case_id: str | None = None
    report_date: date | None = None
    window_start: date | None = None
    window_end: date | None = None
    status: str | None = None
    spend_usd: float | None = Field(default=None, ge=0.0)
    impressions: int | None = Field(default=None, ge=0)
    clicks: int | None = Field(default=None, ge=0)
    evidence_ref: str | None = None


class OutcomeReport(BaseModel):
    """Primary outcome report record."""

    model_config = ConfigDict(extra="allow")

    report_id: str | None = None
    ad_id: str
    case_id: str | None = None
    report_date: date | None = None
    window_start: date | None = None
    window_end: date | None = None
    status: str | None = None
    metric_name: str | None = None
    outcomes: float | None = Field(default=None, ge=0.0)
    gross_value_usd: float | None = None
    net_value_usd: float | None = None
    evidence_ref: str | None = None


class SecondaryReport(BaseModel):
    """Protected secondary metric report record (returns, uninstalls, failures, etc.)."""

    model_config = ConfigDict(extra="allow")

    report_id: str | None = None
    ad_id: str
    case_id: str | None = None
    report_date: date | None = None
    window_start: date | None = None
    window_end: date | None = None
    status: str | None = None
    metric_name: str | None = None
    numerator: float | None = Field(default=None, ge=0.0)
    denominator: float | None = Field(default=None, ge=0.0)
    rate: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_ref: str | None = None


class ABTestRecord(BaseModel):
    """Historical or planned A/B test record."""

    model_config = ConfigDict(extra="allow")

    test_id: str | None = None
    case_id: str | None = None
    control_ad_id: str
    treatment_ad_id: str
    changed_element: str | None = None
    status: str | None = None
    control_conversions: int | None = Field(default=None, ge=0)
    control_total: int | None = Field(default=None, ge=0)
    treatment_conversions: int | None = Field(default=None, ge=0)
    treatment_total: int | None = Field(default=None, ge=0)
    daily_sample_capacity: float | None = Field(default=None, ge=0.0)
    cost_per_sample_usd: float | None = Field(default=None, ge=0.0)
    evidence_ref: str | None = None


class VideoSegmentMetric(BaseModel):
    """Time-segmented video engagement metrics."""

    model_config = ConfigDict(extra="allow")

    ad_id: str
    segment_id: str | None = None
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    retention_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    drop_off_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    ctr: float | None = Field(default=None, ge=0.0, le=1.0)
    scene_label: str | None = None
    evidence_ref: str | None = None


class EvidenceItem(BaseModel):
    """Traceable evidence citation bound to a specific metric or decision."""

    ref_id: str
    source_table: str
    status: EvidenceStatus
    explanation: str
    record_date: str | None = None
    raw_status: str | None = None
    ad_id: str | None = None
    case_id: str | None = None


class CaseBundle(BaseModel):
    """All raw retrieved records for a single campaign request."""

    request: CampaignRequest
    scopes: list[ScopeRecord] = Field(default_factory=list)
    ads: list[AdRecord] = Field(default_factory=list)
    ad_limits: list[AdLimitRecord] = Field(default_factory=list)
    delivery_reports: list[DeliveryReport] = Field(default_factory=list)
    outcome_reports: list[OutcomeReport] = Field(default_factory=list)
    secondary_reports: list[SecondaryReport] = Field(default_factory=list)
    ab_tests: list[ABTestRecord] = Field(default_factory=list)
    video_segments: list[VideoSegmentMetric] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_source_label: str = "unknown"


class AdPerformanceSummary(BaseModel):
    """Computed performance, evidence status, and constraint eligibility for an ad."""

    ad_id: str
    scope_id: str | None = None
    primary_objective: str
    spend_usd: float | None = None
    impressions: int | None = None
    clicks: int | None = None
    confirmed_outcomes: float | None = None
    net_value_usd: float | None = None
    cpo_usd: float | None = None
    ctr: float | None = None
    cpc_usd: float | None = None
    cvr: float | None = None
    secondary_metric_name: str | None = None
    secondary_rate: float | None = None
    secondary_threshold: float | None = None
    secondary_violated: bool = False
    remaining_capacity: float | None = None
    max_spend_usd: float | None = None
    min_spend_usd: float | None = None
    fixed_cost_usd: float | None = None
    bundle_group: str | None = None
    evidence_status: EvidenceStatus = EvidenceStatus.UNAVAILABLE
    primary_evidence_status: EvidenceStatus = EvidenceStatus.UNAVAILABLE
    secondary_evidence_status: EvidenceStatus = EvidenceStatus.UNAVAILABLE
    delivery_evidence_status: EvidenceStatus = EvidenceStatus.UNAVAILABLE
    projected_outcomes_per_usd: float | None = None
    efficiency_score: float | None = None
    eligible_for_allocation: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    data_quality_notes: list[str] = Field(default_factory=list)


class AllocationItem(BaseModel):
    """A single deterministic budget allocation decision."""

    ad_id: str
    scope_id: str | None = None
    allocated_usd: float = Field(..., ge=0.0)
    strategy: str
    limiting_constraint: str
    expected_outcomes: float | None = None
    expected_cpo_usd: float | None = None
    evidence_status: EvidenceStatus
    evidence_refs: list[str] = Field(default_factory=list)


class BundleOption(BaseModel):
    """A fixed-cost booking bundle evaluated by the bundle solver."""

    bundle_id: str
    ad_ids: list[str]
    scope_ids: list[str] = Field(default_factory=list)
    fixed_cost_usd: float = Field(..., ge=0.0)
    expected_outcomes: float = Field(..., ge=0.0)
    expected_net_value_usd: float | None = None
    feasible: bool = True
    rejection_reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class OptimizationResult(BaseModel):
    """Final deterministic optimizer output for a campaign case."""

    case_id: str
    total_budget_usd: float = Field(..., ge=0.0)
    total_allocated_usd: float = Field(..., ge=0.0)
    unallocated_budget_usd: float = Field(..., ge=0.0)
    strategy_used: str
    allocations: list[AllocationItem] = Field(default_factory=list)
    rejected_ads: dict[str, list[str]] = Field(default_factory=dict)
    scope_spend_usd: dict[str, float] = Field(default_factory=dict)
    comparisons: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    exact_global_optimality_claimed: bool = False

    @field_validator("unallocated_budget_usd")
    @classmethod
    def _non_negative_unallocated(cls, v: float) -> float:
        if v < -1e-6:
            raise ValueError("unallocated_budget_usd cannot be negative")
        return max(0.0, round(v, 2))


class ABTestAnalysis(BaseModel):
    """Statistical evaluation or feasibility plan for an A/B experiment."""

    test_id: str | None = None
    control_ad_id: str
    treatment_ad_id: str
    changed_element: str | None = None
    status: ExperimentStatus
    alpha: float = 0.05
    power: float = 0.80
    minimum_detectable_effect: float | None = None
    baseline_rate: float | None = None
    treatment_rate: float | None = None
    absolute_lift: float | None = None
    relative_lift: float | None = None
    z_score: float | None = None
    p_value: float | None = None
    confidence_interval_95: tuple[float, float] | None = None
    statistically_significant: bool = False
    required_sample_per_arm: int | None = None
    required_total_sample: int | None = None
    estimated_duration_days: float | None = None
    estimated_budget_usd: float | None = None
    budget_feasible: bool | None = None
    deadline_feasible: bool | None = None
    reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    is_projected_plan: bool = False


class CreativeAnalysisResult(BaseModel):
    """Evidence-backed analysis for an image or video creative asset."""

    ad_id: str
    media_path: str | None = None
    media_type: str = "missing"
    analyzed: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    brightness_mean: float | None = None
    luminance_mean: float | None = None
    contrast_std: float | None = None
    scene_count: int | None = None
    scene_transitions_sec: list[float] = Field(default_factory=list)
    opening_scene_brightness: float | None = None
    language: str | None = None
    script_present: bool = False
    scene_catalog_matches: list[dict[str, Any]] = Field(default_factory=list)
    video_segment_summary: dict[str, Any] = Field(default_factory=dict)
    recommendations: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class LLMMetadata(BaseModel):
    """Telemetry and safety audit metadata for hybrid LLM usage."""

    provider_mode: str = "off"
    provider_used: str = "deterministic"
    model: str | None = None
    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    fallback_triggered: bool = False
    fallback_reason: str | None = None
    numerical_consistency_passed: bool = True
    numerical_consistency_issues: list[str] = Field(default_factory=list)
    retries: int = 0


class OutputRow(BaseModel):
    """Exact 8-column output contract (confirm against official rules once recovered)."""

    case_id: str
    allocations_json: str
    unallocated_budget_usd: float
    decision_metrics_json: str
    creative_recommendations_json: str
    comparisons_json: str
    evidence_refs_json: str
    rationale: str


OFFICIAL_OUTPUT_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)
