"""Output evaluation engine checking schema, coverage, JSON, and constraints.

Never fabricates scores. If dataset or output files are missing, reports
``STATUS: BLOCKED`` clearly.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ..config import load_settings
from ..data_retrieval import discover_dataset_files, load_marketing_requests
from ..models import OFFICIAL_OUTPUT_COLUMNS
from .independent_audit import run_independent_audit

JSON_COLUMNS: tuple[str, ...] = (
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
)


def evaluate_output_csv(
    *,
    output_csv: Path,
    requests_csv: Path,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate generated ``output.csv`` against requests and (optionally) SQLite audit."""
    if not output_csv.is_file():
        return {"status": "BLOCKED", "reason": f"Output CSV not found: {output_csv}"}
    if not requests_csv.is_file():
        return {"status": "BLOCKED", "reason": f"Requests CSV not found: {requests_csv}"}

    requests, req_warnings = load_marketing_requests(requests_csv)
    expected_ids = [r.case_id for r in requests]
    budget_by_case = {r.case_id: r.budget_usd for r in requests}

    with output_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        header = tuple(reader.fieldnames or ())
        rows = list(reader)

    schema_errors: list[str] = []
    if header != OFFICIAL_OUTPUT_COLUMNS:
        schema_errors.append(
            f"Header mismatch: expected {list(OFFICIAL_OUTPUT_COLUMNS)}, got {list(header)}"
        )

    seen_ids: list[str] = []
    case_errors: dict[str, list[str]] = {}
    error_categories: Counter[str] = Counter()

    def _add_err(cid: str, category: str, message: str) -> None:
        case_errors.setdefault(cid, []).append(f"[{category}] {message}")
        error_categories[category] += 1

    for idx, row in enumerate(rows, start=1):
        cid = (row.get("case_id") or "").strip()
        if not cid:
            _add_err(f"<row {idx}>", "missing_case_id", "Empty case_id.")
            continue
        if cid in seen_ids:
            _add_err(cid, "duplicate_case_id", f"Duplicate row for case_id '{cid}'.")
        seen_ids.append(cid)

        # JSON validity & single-line compactness check
        parsed_json: dict[str, Any] = {}
        for col in JSON_COLUMNS:
            raw = row.get(col)
            if raw is None or not raw.strip():
                _add_err(cid, "missing_json", f"Column '{col}' is empty.")
                continue
            if "\n" in raw or "\r" in raw:
                _add_err(cid, "multiline_json", f"Column '{col}' contains newline characters.")
            try:
                parsed_json[col] = json.loads(raw)
            except json.JSONDecodeError as exc:
                _add_err(cid, "invalid_json", f"Column '{col}' invalid JSON: {exc}")

        if not (row.get("rationale") or "").strip():
            _add_err(cid, "missing_rationale", "Rationale text is empty.")

        # Budget reconciliation
        try:
            unalloc = float(row.get("unallocated_budget_usd") or "")
        except ValueError:
            _add_err(cid, "invalid_unallocated", "unallocated_budget_usd is not numeric.")
            unalloc = None

        allocs = parsed_json.get("allocations_json")
        if unalloc is not None and isinstance(allocs, list):
            if unalloc < -0.01:
                _add_err(cid, "negative_unallocated", f"Unallocated budget is negative ({unalloc:.2f}).")
            total_alloc = 0.0
            for item in allocs:
                amt = float(item.get("allocated_usd", 0.0))
                if amt < 0:
                    _add_err(cid, "negative_allocation", f"Negative allocation for {item.get('ad_id')}.")
                total_alloc += amt
                if str(item.get("evidence_status", "")).lower() in {"pending", "partial_window", "unavailable"}:
                    _add_err(
                        cid,
                        "unconfirmed_allocation_evidence",
                        f"Ad {item.get('ad_id')} allocated with status '{item.get('evidence_status')}'.",
                    )
            expected_budget = budget_by_case.get(cid)
            if expected_budget is not None:
                if abs((total_alloc + unalloc) - expected_budget) > 0.02:
                    _add_err(
                        cid,
                        "budget_reconciliation",
                        f"allocated ({total_alloc:.2f}) + unallocated ({unalloc:.2f}) != budget ({expected_budget:.2f}).",
                    )

    # Coverage & ordering
    missing_cases = [cid for cid in expected_ids if cid not in seen_ids]
    extra_cases = [cid for cid in seen_ids if cid not in budget_by_case]
    order_ok = seen_ids == expected_ids

    for cid in missing_cases:
        _add_err(cid, "missing_case", "Request case_id missing from output.csv.")
    for cid in extra_cases:
        _add_err(cid, "extra_case", "Unexpected case_id not present in requests CSV.")

    audit_report: dict[str, Any] | None = None
    if db_path is not None and db_path.is_file():
        audit_report = run_independent_audit(
            output_csv=output_csv,
            requests_csv=requests_csv,
            db_path=db_path,
        )
        for finding in audit_report.get("findings", []):
            if finding.get("severity") == "ERROR":
                _add_err(
                    str(finding.get("case_id", "<audit>")),
                    str(finding.get("category", "audit_error")),
                    str(finding.get("message", "")),
                )

    failed_ids = set(case_errors.keys())
    passed_count = sum(1 for cid in expected_ids if cid not in failed_ids)
    failed_count = len(expected_ids) - passed_count

    overall_passed = (
        len(schema_errors) == 0
        and len(missing_cases) == 0
        and len(extra_cases) == 0
        and order_ok
        and len(case_errors) == 0
    )

    return {
        "status": "PASSED" if overall_passed else "FAILED",
        "total_requests": len(expected_ids),
        "output_rows": len(rows),
        "passed_requests": passed_count,
        "failed_requests": failed_count,
        "order_matches": order_ok,
        "schema_errors": schema_errors,
        "missing_cases": missing_cases,
        "extra_cases": extra_cases,
        "error_categories": dict(error_categories),
        "case_errors": case_errors,
        "request_warnings": req_warnings,
        "independent_audit_summary": (
            {
                "status": audit_report["status"],
                "finding_count": len(audit_report.get("findings", [])),
            }
            if audit_report
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate generated output.csv.")
    parser.add_argument("--output-csv", type=Path, default=None)
    parser.add_argument("--requests-csv", type=Path, default=None)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--dataset-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    settings = load_settings()
    dataset_dir = args.dataset_dir or settings.dataset_dir
    disc_csv, disc_db = discover_dataset_files(dataset_dir)
    requests_csv = args.requests_csv or disc_csv
    db_path = args.db_path or disc_db
    output_csv = args.output_csv or settings.output_csv_path

    if requests_csv is None:
        print(
            "STATUS: BLOCKED — No marketing requests CSV found for evaluation.\n"
            f"Searched directory: {dataset_dir}",
            file=sys.stderr,
        )
        return 2

    report = evaluate_output_csv(
        output_csv=output_csv,
        requests_csv=requests_csv,
        db_path=db_path,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASSED" else (2 if report["status"] == "BLOCKED" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
