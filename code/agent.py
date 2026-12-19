"""Main Marketing Budget Optimization Agent orchestrator.

Coordinates:
1. Data retrieval (read-only SQLite + CSV)
2. Performance analysis & evidence lifecycle classification
3. Eligibility filtering (scope, ad flag, confirmed evidence, secondary caps)
4. Deterministic optimization (greedy + fixed-cost bundle solver in hybrid mode)
5. Statistical A/B testing evaluation & feasibility sizing
6. Evidence-based creative media analysis
7. Hybrid LLM rationale rewrite with strict numerical consistency validation
8. Exact 8-column UTF-8 compact-JSON ``output.csv`` serialization
"""

from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ab_testing import analyze_case_ab_tests
from .config import Settings
from .creative_analyzer import analyze_ad_creative, load_scene_catalog
from .data_retrieval import DataRepository, load_marketing_requests
from .exceptions import AppError
from .llm_client import HybridLLMClient
from .logging_config import get_logger
from .models import (
    OFFICIAL_OUTPUT_COLUMNS,
    ABTestAnalysis,
    AdPerformanceSummary,
    CampaignRequest,
    CaseBundle,
    CreativeAnalysisResult,
    LLMMetadata,
    OptimizationResult,
    OutputRow,
)
from .optimizer import optimize_campaign_budget
from .performance_engine import analyze_case_performance

logger = get_logger(__name__)


def _compact_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


@dataclass(slots=True)
class CaseExecutionReport:
    """Complete structured execution artifact for a single campaign request."""

    request: CampaignRequest
    bundle: CaseBundle
    performance_summaries: list[AdPerformanceSummary]
    optimization: OptimizationResult
    ab_tests: list[ABTestAnalysis]
    creative_results: list[CreativeAnalysisResult]
    rationale: str
    llm_metadata: LLMMetadata
    output_row: OutputRow
    execution_ms: float
    errors: list[str] = field(default_factory=list)


class MarketingOptimizationAgent:
    """End-to-end deterministic marketing budget optimization agent."""

    def __init__(
        self,
        settings: Settings,
        *,
        llm_client: HybridLLMClient | None = None,
        scene_catalog_path: Path | None = None,
        optimization_mode: str = "hybrid",
    ) -> None:
        self.settings = settings
        self.llm_client = llm_client or HybridLLMClient(settings)
        self.scene_catalog = load_scene_catalog(scene_catalog_path)
        self.optimization_mode = optimization_mode

    def process_case(
        self,
        bundle: CaseBundle,
        *,
        media_dir: Path | None = None,
    ) -> CaseExecutionReport:
        """Run all analysis, optimization, creative, A/B, and rationale steps for one case."""
        start = time.perf_counter()
        req = bundle.request
        target_media_dir = media_dir if media_dir is not None else self.settings.media_dir

        # 1. Performance & evidence analysis
        summaries = analyze_case_performance(bundle)

        # 2. Deterministic optimization (greedy / bundle / hybrid)
        optimization = optimize_campaign_budget(
            bundle,
            summaries,
            mode=self.optimization_mode,
        )

        # 3. A/B testing analysis (baseline rates derived only from confirmed CVRs)
        confirmed_cvrs = {
            s.ad_id: s.cvr
            for s in summaries
            if s.evidence_status.value == "confirmed" and s.cvr is not None
        }
        ab_tests = analyze_case_ab_tests(
            bundle,
            default_baseline_rates=confirmed_cvrs,
            available_budget_usd=optimization.unallocated_budget_usd or req.budget_usd,
        )

        # 4. Creative media analysis (local assets + video segment metrics + scene catalog)
        segs_by_ad: dict[str, list[Any]] = {}
        for seg in bundle.video_segments:
            segs_by_ad.setdefault(seg.ad_id, []).append(seg)

        creative_results = [
            analyze_ad_creative(
                ad,
                media_dir=target_media_dir,
                video_segments=segs_by_ad.get(ad.ad_id, []),
                scene_catalog=self.scene_catalog,
            )
            for ad in sorted(bundle.ads, key=lambda a: a.ad_id)
        ]

        # 5. Hybrid LLM rationale (optimizer output is strictly immutable)
        rationale, llm_meta = self.llm_client.generate_rationale(
            optimization,
            summaries,
            ab_tests,
            creative_results,
        )

        # 6. Build exact 8-column output row
        allocations_payload = [
            {
                "ad_id": a.ad_id,
                "scope_id": a.scope_id,
                "allocated_usd": a.allocated_usd,
                "strategy": a.strategy,
                "limiting_constraint": a.limiting_constraint,
                "expected_outcomes": a.expected_outcomes,
                "expected_cpo_usd": a.expected_cpo_usd,
                "evidence_status": a.evidence_status.value,
            }
            for a in optimization.allocations
        ]

        decision_metrics_payload = {
            "total_budget_usd": optimization.total_budget_usd,
            "total_allocated_usd": optimization.total_allocated_usd,
            "strategy_used": optimization.strategy_used,
            "exact_global_optimality_claimed": optimization.exact_global_optimality_claimed,
            "scope_spend_usd": optimization.scope_spend_usd,
            "ad_metrics": [
                {
                    "ad_id": s.ad_id,
                    "scope_id": s.scope_id,
                    "cpo_usd": s.cpo_usd,
                    "ctr": s.ctr,
                    "cpc_usd": s.cpc_usd,
                    "cvr": s.cvr,
                    "confirmed_outcomes": s.confirmed_outcomes,
                    "net_value_usd": s.net_value_usd,
                    "secondary_metric_name": s.secondary_metric_name,
                    "secondary_rate": s.secondary_rate,
                    "secondary_violated": s.secondary_violated,
                    "evidence_status": s.evidence_status.value,
                    "eligible_for_allocation": s.eligible_for_allocation,
                    "rejection_reasons": s.rejection_reasons,
                }
                for s in summaries
            ],
            "ab_tests": [t.model_dump(mode="json") for t in ab_tests],
            "rejected_ads": optimization.rejected_ads,
            "warnings": [*bundle.warnings, *optimization.warnings],
            "data_source_label": bundle.data_source_label,
        }

        creative_payload = [
            {
                "ad_id": c.ad_id,
                "media_type": c.media_type,
                "analyzed": c.analyzed,
                "brightness_mean": c.brightness_mean,
                "luminance_mean": c.luminance_mean,
                "scene_count": c.scene_count,
                "language": c.language,
                "recommendations": c.recommendations,
                "notes": c.notes,
            }
            for c in creative_results
        ]

        comparisons_payload = {
            **optimization.comparisons,
            "ab_test_count": len(ab_tests),
            "llm": llm_meta.model_dump(mode="json"),
        }

        evidence_refs_payload: dict[str, Any] = {
            "allocated_evidence_refs": sorted(
                {ref for a in optimization.allocations for ref in a.evidence_refs}
            ),
            "by_ad": {
                s.ad_id: [
                    {
                        "ref_id": e.ref_id,
                        "source_table": e.source_table,
                        "status": e.status.value,
                        "explanation": e.explanation,
                    }
                    for e in s.evidence_items
                ]
                for s in summaries
            },
        }

        row = OutputRow(
            case_id=req.case_id,
            allocations_json=_compact_json(allocations_payload),
            unallocated_budget_usd=optimization.unallocated_budget_usd,
            decision_metrics_json=_compact_json(decision_metrics_payload),
            creative_recommendations_json=_compact_json(creative_payload),
            comparisons_json=_compact_json(comparisons_payload),
            evidence_refs_json=_compact_json(evidence_refs_payload),
            rationale=rationale,
        )

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CaseExecutionReport(
            request=req,
            bundle=bundle,
            performance_summaries=summaries,
            optimization=optimization,
            ab_tests=ab_tests,
            creative_results=creative_results,
            rationale=rationale,
            llm_metadata=llm_meta,
            output_row=row,
            execution_ms=elapsed_ms,
        )

    def run_batch(
        self,
        *,
        requests_csv: Path,
        db_path: Path,
        output_csv: Path,
        data_source_label: str = "unspecified",
    ) -> tuple[list[CaseExecutionReport], list[str]]:
        """Process all campaign requests independently and write ``output.csv``."""
        requests, csv_warnings = load_marketing_requests(requests_csv)
        repo = DataRepository(db_path, data_source_label=data_source_label)
        batch_warnings = list(csv_warnings)
        reports: list[CaseExecutionReport] = []

        for req in requests:
            try:
                bundle = repo.load_case_bundle(req)
                report = self.process_case(bundle)
                reports.append(report)
            except AppError as exc:
                msg = f"Case {req.case_id} failed: {exc}"
                logger.error(msg)
                batch_warnings.append(msg)
            except Exception as exc:
                msg = f"Case {req.case_id} unexpected error: {exc}"
                logger.exception(msg)
                batch_warnings.append(msg)

        write_output_csv([r.output_row for r in reports], output_csv)
        return reports, batch_warnings


def write_output_csv(rows: list[OutputRow], output_path: Path) -> None:
    """Write ``OutputRow`` objects in exact 8-column UTF-8 format."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(OFFICIAL_OUTPUT_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "case_id": row.case_id,
                    "allocations_json": row.allocations_json,
                    "unallocated_budget_usd": f"{row.unallocated_budget_usd:.2f}",
                    "decision_metrics_json": row.decision_metrics_json,
                    "creative_recommendations_json": row.creative_recommendations_json,
                    "comparisons_json": row.comparisons_json,
                    "evidence_refs_json": row.evidence_refs_json,
                    "rationale": row.rationale,
                }
            )
