"""Independent SQLite audit verifying ``output.csv`` directly against source data.

Deliberately does NOT import ``performance_engine`` or ``optimizer`` so that
bugs in those modules cannot mask themselves during auditing.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..config import load_settings
from ..data_retrieval import discover_dataset_files
from ..models import OFFICIAL_OUTPUT_COLUMNS


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    posix = db_path.resolve().as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    uri = f"file:{quote(posix, safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def _get_tables_and_columns(conn: sqlite3.Connection) -> dict[str, set[str]]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    info: dict[str, set[str]] = {}
    for row in cur.fetchall():
        t = str(row[0])
        quoted = t.replace('"', '""')
        cols = {str(c[1]) for c in conn.execute(f'PRAGMA table_info("{quoted}")').fetchall()}
        info[t] = cols
    return info


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val).strip().lower() not in {"0", "false", "no", "n", "ineligible", "inactive", "blocked"}


def run_independent_audit(
    *,
    output_csv: Path,
    requests_csv: Path,
    db_path: Path,
) -> dict[str, Any]:
    """Audit ``output.csv`` independently via direct read-only SQL queries."""
    if not output_csv.is_file() or not requests_csv.is_file() or not db_path.is_file():
        return {
            "status": "BLOCKED",
            "reason": "Missing output_csv, requests_csv, or db_path.",
            "findings": [],
        }

    findings: list[dict[str, str]] = []

    def _record(severity: str, case_id: str, category: str, message: str) -> None:
        findings.append(
            {
                "severity": severity,
                "case_id": case_id,
                "category": category,
                "message": message,
            }
        )

    # Read request budgets and secondary thresholds directly via csv module.
    req_map: dict[str, dict[str, str]] = {}
    with requests_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            cid = (row.get("case_id") or "").strip()
            if cid and cid not in req_map:
                req_map[cid] = row

    with output_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        header = tuple(reader.fieldnames or ())
        out_rows = list(reader)

    if header != OFFICIAL_OUTPUT_COLUMNS:
        _record("ERROR", "<global>", "schema_mismatch", f"Unexpected CSV header: {header}")

    conn = _open_readonly_sqlite(db_path)
    try:
        schema = _get_tables_and_columns(conn)
        seen_case_ids: set[str] = set()

        for row in out_rows:
            cid = (row.get("case_id") or "").strip()
            if cid in seen_case_ids:
                _record("ERROR", cid, "duplicate_request", f"Duplicate case_id '{cid}' in output.")
            seen_case_ids.add(cid)

            req = req_map.get(cid)
            if req is None:
                _record("ERROR", cid, "unknown_case", f"case_id '{cid}' not in requests CSV.")
                continue

            try:
                budget = float(req.get("budget_usd") or 0.0)
            except ValueError:
                _record("ERROR", cid, "invalid_request_budget", "Request budget_usd is not numeric.")
                continue

            raw_sec_max = (req.get("secondary_max_rate") or "").strip()
            try:
                sec_max = float(raw_sec_max) if raw_sec_max else None
            except ValueError:
                _record("ERROR", cid, "invalid_secondary_threshold", "secondary_max_rate is not numeric.")
                sec_max = None

            try:
                allocs = json.loads(row.get("allocations_json") or "null")
                evidence_obj = json.loads(row.get("evidence_refs_json") or "null")
            except json.JSONDecodeError as exc:
                _record("ERROR", cid, "invalid_json", f"Invalid JSON column: {exc}")
                continue

            if not isinstance(allocs, list):
                _record("ERROR", cid, "invalid_allocations_type", "allocations_json must be a JSON array.")
                continue

            try:
                unalloc = float(row.get("unallocated_budget_usd") or "")
            except ValueError:
                _record("ERROR", cid, "invalid_unallocated", "unallocated_budget_usd is not numeric.")
                continue

            alloc_sum = 0.0
            bad_alloc_entry = False
            for a in allocs:
                try:
                    amt = float(a.get("allocated_usd", 0.0))
                except (TypeError, ValueError):
                    _record("ERROR", cid, "invalid_allocation_amount", f"Non-numeric allocated_usd in {a}.")
                    bad_alloc_entry = True
                    continue
                if amt < 0:
                    _record(
                        "ERROR",
                        cid,
                        "negative_allocation",
                        f"Negative allocation ${amt:.2f} for ad '{a.get('ad_id')}'.",
                    )
                alloc_sum += amt
            if bad_alloc_entry:
                continue
            if alloc_sum > budget + 0.01:
                _record(
                    "ERROR",
                    cid,
                    "budget_violation",
                    f"Allocated total ${alloc_sum:.2f} exceeds budget ${budget:.2f}.",
                )
            if abs((alloc_sum + unalloc) - budget) > 0.02:
                _record(
                    "ERROR",
                    cid,
                    "reconciliation_mismatch",
                    f"${alloc_sum:.2f} + ${unalloc:.2f} != ${budget:.2f}.",
                )

            scope_totals: dict[str, float] = defaultdict(float)
            ad_totals: dict[str, float] = defaultdict(float)
            seen_ads_in_case: set[str] = set()

            # Query scopes independently.
            scope_rows: dict[str, sqlite3.Row] = {}
            if "case_scopes" in schema and "case_id" in schema["case_scopes"]:
                for sr in conn.execute(
                    'SELECT * FROM "case_scopes" WHERE "case_id" = ?', (cid,)
                ).fetchall():
                    scope_rows[str(sr["scope_id"])] = sr

            cutoff = (req.get("reporting_cutoff_date") or "").strip()
            for alloc in allocs:
                ad_id = str(alloc.get("ad_id") or "")
                amt = float(alloc.get("allocated_usd", 0.0))
                if ad_id in seen_ads_in_case:
                    _record(
                        "ERROR",
                        cid,
                        "duplicate_ad_allocation",
                        f"Ad '{ad_id}' appears multiple times in allocations_json.",
                    )
                seen_ads_in_case.add(ad_id)
                ad_totals[ad_id] += amt
                scope_id = str(alloc.get("scope_id") or "") if alloc.get("scope_id") is not None else ""
                if scope_id:
                    scope_totals[scope_id] += amt

                # Verify ad exists and is eligible.
                if "ads" in schema:
                    if "case_id" in schema["ads"]:
                        ad_row = conn.execute(
                            'SELECT * FROM "ads" WHERE "case_id" = ? AND "ad_id" = ?',
                            (cid, ad_id),
                        ).fetchone()
                    else:
                        ad_row = conn.execute(
                            'SELECT * FROM "ads" WHERE "ad_id" = ?', (ad_id,)
                        ).fetchone()
                    if ad_row is None:
                        _record("ERROR", cid, "invalid_ad", f"Allocated ad '{ad_id}' not found in SQLite ads table.")
                    elif "eligible" in schema["ads"] and not _to_bool(ad_row["eligible"]):
                        _record("ERROR", cid, "ineligible_ad", f"Allocated ad '{ad_id}' is marked ineligible in SQLite.")

                # Verify scope exists and is eligible.
                if scope_rows:
                    if scope_id not in scope_rows:
                        _record("ERROR", cid, "invalid_scope", f"Scope '{scope_id}' not in case_scopes for '{cid}'.")
                    elif "eligible" in schema["case_scopes"] and not _to_bool(scope_rows[scope_id]["eligible"]):
                        _record("ERROR", cid, "ineligible_scope", f"Scope '{scope_id}' is ineligible in case_scopes.")

                # Verify ad_limits caps and capacity.
                if "ad_limits" in schema:
                    if "case_id" in schema["ad_limits"]:
                        lim = conn.execute(
                            'SELECT * FROM "ad_limits" WHERE "case_id" = ? AND "ad_id" = ?',
                            (cid, ad_id),
                        ).fetchone()
                    else:
                        lim = conn.execute(
                            'SELECT * FROM "ad_limits" WHERE "ad_id" = ?', (ad_id,)
                        ).fetchone()
                    if lim is not None:
                        if "max_spend_usd" in schema["ad_limits"] and lim["max_spend_usd"] is not None:
                            if ad_totals[ad_id] > float(lim["max_spend_usd"]) + 0.01:
                                _record(
                                    "ERROR",
                                    cid,
                                    "ad_limit_violation",
                                    f"Ad '{ad_id}' total allocated ${ad_totals[ad_id]:.2f} > max_spend_usd ${float(lim['max_spend_usd']):.2f}.",
                                )
                        if "remaining_capacity" in schema["ad_limits"] and lim["remaining_capacity"] is not None:
                            cap = float(lim["remaining_capacity"])
                            if cap <= 0 and amt > 0:
                                _record(
                                    "ERROR",
                                    cid,
                                    "capacity_violation",
                                    f"Ad '{ad_id}' allocated ${amt:.2f} with zero remaining capacity.",
                                )

                # Verify outcome_reports has at least one confirmed record within cutoff & window_end.
                if "outcome_reports" in schema and "status" in schema["outcome_reports"]:
                    has_we = "window_end" in schema["outcome_reports"]
                    cols_sql = "status, report_date, outcomes" + (", window_end" if has_we else "")
                    if "case_id" in schema["outcome_reports"]:
                        out_recs = conn.execute(
                            f'SELECT {cols_sql} FROM "outcome_reports" WHERE "case_id" = ? AND "ad_id" = ?',
                            (cid, ad_id),
                        ).fetchall()
                    else:
                        out_recs = conn.execute(
                            f'SELECT {cols_sql} FROM "outcome_reports" WHERE "ad_id" = ?',
                            (ad_id,),
                        ).fetchall()
                    confirmed_rows = [
                        r
                        for r in out_recs
                        if str(r["status"] or "").strip().lower() in {"", "confirmed", "settled", "final", "complete", "completed"}
                        and r["outcomes"] is not None
                        and (not cutoff or not r["report_date"] or str(r["report_date"])[:10] <= cutoff)
                        and (not cutoff or not has_we or not r["window_end"] or str(r["window_end"])[:10] <= cutoff)
                    ]
                    if not confirmed_rows:
                        _record(
                            "ERROR",
                            cid,
                            "pending_or_missing_outcome",
                            f"Ad '{ad_id}' allocated without confirmed outcome report within cutoff.",
                        )

                # Verify delivery_report has at least one confirmed record within cutoff.
                if "delivery_report" in schema and "status" in schema["delivery_report"]:
                    if "case_id" in schema["delivery_report"]:
                        del_recs = conn.execute(
                            'SELECT status, report_date, spend_usd FROM "delivery_report" WHERE "case_id" = ? AND "ad_id" = ?',
                            (cid, ad_id),
                        ).fetchall()
                    else:
                        del_recs = conn.execute(
                            'SELECT status, report_date, spend_usd FROM "delivery_report" WHERE "ad_id" = ?',
                            (ad_id,),
                        ).fetchall()
                    confirmed_del = [
                        r
                        for r in del_recs
                        if str(r["status"] or "").strip().lower() in {"", "confirmed", "settled", "final", "complete", "completed"}
                        and r["spend_usd"] is not None
                        and (not cutoff or not r["report_date"] or str(r["report_date"])[:10] <= cutoff)
                    ]
                    if not confirmed_del:
                        _record(
                            "ERROR",
                            cid,
                            "pending_or_missing_delivery",
                            f"Ad '{ad_id}' allocated without confirmed delivery report within cutoff.",
                        )

                # Verify secondary_reports threshold compliance independently.
                if sec_max is not None and "secondary_reports" in schema:
                    if "case_id" in schema["secondary_reports"]:
                        sec_recs = conn.execute(
                            'SELECT * FROM "secondary_reports" WHERE "case_id" = ? AND "ad_id" = ?',
                            (cid, ad_id),
                        ).fetchall()
                    else:
                        sec_recs = conn.execute(
                            'SELECT * FROM "secondary_reports" WHERE "ad_id" = ?',
                            (ad_id,),
                        ).fetchall()
                    num_sum = 0.0
                    den_sum = 0.0
                    rate_vals: list[float] = []
                    for sr in sec_recs:
                        st = str(sr["status"] or "").strip().lower() if "status" in schema["secondary_reports"] else "confirmed"
                        if st not in {"", "confirmed", "settled", "final", "complete", "completed"}:
                            continue
                        if (
                            "numerator" in schema["secondary_reports"]
                            and "denominator" in schema["secondary_reports"]
                            and sr["numerator"] is not None
                            and sr["denominator"] is not None
                            and float(sr["denominator"]) > 0
                        ):
                            num_sum += float(sr["numerator"])
                            den_sum += float(sr["denominator"])
                        elif "rate" in schema["secondary_reports"] and sr["rate"] is not None:
                            rate_vals.append(float(sr["rate"]))
                    observed_rate = (
                        (num_sum / den_sum)
                        if den_sum > 0
                        else (sum(rate_vals) / len(rate_vals) if rate_vals else None)
                    )
                    if observed_rate is not None and observed_rate > sec_max + 1e-6:
                        _record(
                            "ERROR",
                            cid,
                            "secondary_violation",
                            f"Ad '{ad_id}' secondary rate {observed_rate:.4f} exceeds max {sec_max:.4f}.",
                        )

            # Verify scope spend caps.
            for sc_id, sc_total in scope_totals.items():
                sr = scope_rows.get(sc_id)
                if sr is not None and "scope_cap_usd" in schema["case_scopes"] and sr["scope_cap_usd"] is not None:
                    cap_val = float(sr["scope_cap_usd"])
                    if sc_total > cap_val + 0.01:
                        _record(
                            "ERROR",
                            cid,
                            "scope_cap_violation",
                            f"Scope '{sc_id}' spend ${sc_total:.2f} exceeds cap ${cap_val:.2f}.",
                        )

            # Verify evidence presence for allocated ads.
            if allocs and not (
                isinstance(evidence_obj, dict) and evidence_obj.get("allocated_evidence_refs")
            ):
                _record(
                    "ERROR",
                    cid,
                    "missing_evidence_refs",
                    "Allocations exist but allocated_evidence_refs is empty.",
                )

    finally:
        conn.close()

    error_count = sum(1 for f in findings if f["severity"] == "ERROR")
    return {
        "status": "PASSED" if error_count == 0 else "FAILED",
        "audited_rows": len(out_rows),
        "error_count": error_count,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Independent SQL audit of output.csv.")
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

    if requests_csv is None or db_path is None:
        print(
            "STATUS: BLOCKED — Source CSV/SQLite database not found for independent audit.\n"
            f"Searched directory: {dataset_dir}",
            file=sys.stderr,
        )
        return 2

    report = run_independent_audit(
        output_csv=output_csv,
        requests_csv=requests_csv,
        db_path=db_path,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASSED" else (2 if report["status"] == "BLOCKED" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
