"""Interactive CLI demo for inspecting campaign optimization decisions.

Uses ONLY actual available data files. If the dataset directory is empty,
prints a clear message instead of fabricating campaign results.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agent import CaseExecutionReport, MarketingOptimizationAgent
from .config import load_settings
from .data_retrieval import DataRepository, discover_dataset_files, load_marketing_requests
from .logging_config import configure_logging


def format_case_report(report: CaseExecutionReport) -> str:
    """Render a human-readable summary of a single ``CaseExecutionReport``."""
    req = report.request
    opt = report.optimization
    llm = report.llm_metadata
    lines: list[str] = [
        "=" * 72,
        f"CASE: {req.case_id}" + (f" ({req.campaign_name})" if req.campaign_name else ""),
        f"Objective: {req.primary_objective} | Budget: ${opt.total_budget_usd:.2f}",
        f"Data source label: {report.bundle.data_source_label}",
        "-" * 72,
        "Eligible scopes:",
    ]
    if report.bundle.scopes:
        for s in report.bundle.scopes:
            cap_txt = f"${s.scope_cap_usd:.2f}" if s.scope_cap_usd is not None else "uncapped"
            flag = "ELIGIBLE" if s.eligible else "INELIGIBLE"
            lines.append(f"  - {s.scope_id} [{flag}] cap={cap_txt}")
    else:
        lines.append("  (none provided)")

    lines.append("Ad performance & evidence:")
    for s in report.performance_summaries:
        cpo = f"${s.cpo_usd:.2f}" if s.cpo_usd is not None else "N/A"
        sec = f"{s.secondary_rate:.4f}" if s.secondary_rate is not None else "N/A"
        lines.append(
            f"  - {s.ad_id} (scope={s.scope_id or 'none'}): status={s.evidence_status.value} "
            f"CPO={cpo} sec={sec} eligible={s.eligible_for_allocation}"
        )
        if s.secondary_violated:
            lines.append(f"      ! secondary constraint violated (max={s.secondary_threshold})")

    lines.append(f"Selected allocations ({opt.strategy_used}):")
    if opt.allocations:
        for a in opt.allocations:
            lines.append(
                f"  - {a.ad_id}: ${a.allocated_usd:.2f} "
                f"(scope={a.scope_id or 'none'}, limit={a.limiting_constraint}, status={a.evidence_status.value})"
            )
    else:
        lines.append("  (no allocations)")

    lines.append(
        f"Totals: allocated=${opt.total_allocated_usd:.2f} | unallocated=${opt.unallocated_budget_usd:.2f}"
    )

    if opt.rejected_ads:
        lines.append("Rejected/unselected ads:")
        for ad_id, reasons in sorted(opt.rejected_ads.items()):
            lines.append(f"  - {ad_id}: {', '.join(reasons)}")

    lines.append("A/B testing:")
    if report.ab_tests:
        for t in report.ab_tests:
            sig = f"sig={t.statistically_significant}" if t.status.value == "completed" else f"n={t.required_total_sample}"
            lines.append(
                f"  - {t.control_ad_id} vs {t.treatment_ad_id} [{t.status.value}] {sig}"
            )
    else:
        lines.append("  (none)")

    lines.append("Creative analysis:")
    if report.creative_results:
        for c in report.creative_results:
            rec = c.recommendations[0] if c.recommendations else "no recommendation"
            lines.append(
                f"  - {c.ad_id} ({c.media_type}, analyzed={c.analyzed}): {rec}"
            )
    else:
        lines.append("  (none)")

    lines.extend(
        [
            "-" * 72,
            f"LLM provider mode={llm.provider_mode} used={llm.provider_used} "
            f"fallback={llm.fallback_triggered} numerical_ok={llm.numerical_consistency_passed}",
            f"Tokens: {llm.total_tokens if llm.total_tokens is not None else 'N/A'} | "
            f"Est. cost: {f'${llm.estimated_cost_usd:.6f}' if llm.estimated_cost_usd is not None else 'N/A'} | "
            f"Execution time: {report.execution_ms:.2f} ms",
            f"Rationale: {report.rationale}",
            "=" * 72,
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Interactive Marketing Optimizer Demo.")
    parser.add_argument("--dataset-dir", type=Path, default=None)
    parser.add_argument("--requests-csv", type=Path, default=None)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--case-id", type=str, default=None, help="Select a specific case_id non-interactively.")
    parser.add_argument("--mode", choices=("hybrid", "greedy", "bundle"), default="hybrid")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    configure_logging(level=settings.log_level, log_dir=None, log_file=None)

    dataset_dir = args.dataset_dir or settings.dataset_dir
    discovered_csv, discovered_db = discover_dataset_files(dataset_dir)
    requests_csv = args.requests_csv or discovered_csv
    db_path = args.db_path or discovered_db

    if requests_csv is None or db_path is None:
        print(
            "Demo unavailable: no dataset CSV/SQLite database found.\n"
            f"Searched directory: {dataset_dir}\n"
            "No synthetic campaign results are invented by the demo. "
            "Restore the original dataset or pass --requests-csv and --db-path.",
            file=sys.stderr,
        )
        return 2

    requests, warnings = load_marketing_requests(requests_csv)
    for w in warnings:
        print(f"[WARN] {w}")
    if not requests:
        print("No valid campaign requests found in CSV.", file=sys.stderr)
        return 1

    repo = DataRepository(db_path, data_source_label="demo_source")
    agent = MarketingOptimizationAgent(settings, optimization_mode=args.mode)

    selected_req = None
    if args.case_id:
        selected_req = next((r for r in requests if r.case_id == args.case_id), None)
        if selected_req is None:
            print(f"Case ID '{args.case_id}' not found.", file=sys.stderr)
            return 1
    else:
        print("Available campaigns:")
        for idx, req in enumerate(requests, start=1):
            print(f"  [{idx}] {req.case_id} — ${req.budget_usd:.2f} ({req.primary_objective})")
        try:
            choice = input("Select campaign number (default 1): ").strip()
        except EOFError:
            choice = "1"
        index = int(choice) - 1 if choice.isdigit() else 0
        if not (0 <= index < len(requests)):
            print("Selection out of range.", file=sys.stderr)
            return 1
        selected_req = requests[index]

    bundle = repo.load_case_bundle(selected_req)
    report = agent.process_case(bundle)
    print(format_case_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
