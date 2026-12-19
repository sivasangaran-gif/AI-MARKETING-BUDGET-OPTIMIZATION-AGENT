"""Read-only CSV and SQLite data retrieval engine.

Design guarantees:
- Opens SQLite databases strictly in read-only URI mode (``?mode=ro``).
- Inspects ``sqlite_master`` and ``PRAGMA table_info`` before querying; never
  assumes candidate tables or columns exist.
- Uses parameterized SQL values for all filters.
- Applies reporting cutoff dates and detects missing or duplicate records.
- Preserves traceable ``evidence_ref`` strings for every retrieved record.
- Never fabricates performance values when tables or records are missing.
"""

from __future__ import annotations

import csv
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .exceptions import DatabaseError, DatasetNotFoundError, ValidationError
from .logging_config import get_logger
from .models import (
    ABTestRecord,
    AdLimitRecord,
    AdRecord,
    CampaignRequest,
    CaseBundle,
    DeliveryReport,
    OutcomeReport,
    ScopeRecord,
    SecondaryReport,
    VideoSegmentMetric,
)

logger = get_logger(__name__)

EXPECTED_TABLES: tuple[str, ...] = (
    "case_scopes",
    "ads",
    "ad_limits",
    "delivery_report",
    "outcome_reports",
    "secondary_reports",
    "ab_tests",
    "video_segment_metrics",
)

PENDING_STATUS_TOKENS = frozenset({"pending", "in_progress", "processing", "unsettled", "open"})
PARTIAL_STATUS_TOKENS = frozenset({"partial", "partial_window", "incomplete", "truncated"})
CONFIRMED_STATUS_TOKENS = frozenset({"confirmed", "settled", "final", "complete", "completed"})


def parse_optional_date(value: Any) -> date | None:
    """Parse ISO-like date strings cleanly; return None for blank/invalid values."""
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_optional_float(value: Any) -> float | None:
    """Parse a nullable float without turning missing values into 0.0."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text or text.lower() in {"na", "n/a", "null", "none", "nan"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_optional_int(value: Any) -> int | None:
    """Parse a nullable integer without turning missing values into 0."""
    parsed = parse_optional_float(value)
    if parsed is None:
        return None
    return int(round(parsed))


def parse_optional_bool(value: Any, *, default: bool = True) -> bool:
    """Parse common truthy/falsy representations."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "y", "eligible", "active"}:
        return True
    if text in {"0", "false", "no", "n", "ineligible", "inactive", "blocked"}:
        return False
    return default


def _build_evidence_ref(table: str, row: dict[str, Any], idx: int) -> str:
    explicit = row.get("evidence_ref")
    if explicit and str(explicit).strip():
        return str(explicit).strip()
    for key in ("report_id", "test_id", "segment_id", "id", "row_id"):
        val = row.get(key)
        if val is not None and str(val).strip():
            return f"{table}:{str(val).strip()}"
    ad_id = row.get("ad_id") or row.get("control_ad_id") or "na"
    rdate = row.get("report_date") or row.get("window_end") or f"row{idx}"
    return f"{table}:{ad_id}:{rdate}"


def _dedupe_rows(rows: list[dict[str, Any]], table: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Remove exact duplicate rows and emit warnings describing dropped copies."""
    seen: set[tuple[tuple[str, Any], ...]] = set()
    unique: list[dict[str, Any]] = []
    duplicates = 0
    for row in rows:
        key = tuple(sorted((k, repr(v)) for k, v in row.items()))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(row)
    warnings: list[str] = []
    if duplicates:
        warnings.append(f"Dropped {duplicates} exact duplicate row(s) from table '{table}'.")
    return unique, warnings


def _filter_by_cutoff(
    rows: list[dict[str, Any]],
    cutoff: date | None,
    table: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Exclude rows whose report_date strictly exceeds the reporting cutoff."""
    if cutoff is None:
        return rows, []
    kept: list[dict[str, Any]] = []
    excluded = 0
    for row in rows:
        rdate = parse_optional_date(row.get("report_date"))
        if rdate is not None and rdate > cutoff:
            excluded += 1
            continue
        kept.append(row)
    warnings: list[str] = []
    if excluded:
        warnings.append(
            f"Excluded {excluded} post-cutoff row(s) from '{table}' (cutoff={cutoff.isoformat()})."
        )
    return kept, warnings


def load_marketing_requests(csv_path: Path) -> tuple[list[CampaignRequest], list[str]]:
    """Load campaign requests from a CSV file, detecting duplicates and bad rows."""
    if not csv_path.is_file():
        raise DatasetNotFoundError(
            f"Marketing requests CSV not found: {csv_path}",
            context={"path": str(csv_path)},
        )

    requests: list[CampaignRequest] = []
    warnings: list[str] = []
    seen_case_ids: set[str] = set()

    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise ValidationError(
                    f"CSV file has no header row: {csv_path}",
                    context={"path": str(csv_path)},
                )
            for line_num, raw in enumerate(reader, start=2):
                case_id = (raw.get("case_id") or "").strip()
                if not case_id:
                    warnings.append(f"Skipped CSV line {line_num}: missing case_id.")
                    continue
                if case_id in seen_case_ids:
                    warnings.append(
                        f"Duplicate case_id '{case_id}' at CSV line {line_num}; keeping first occurrence."
                    )
                    continue
                budget = parse_optional_float(raw.get("budget_usd"))
                if budget is None:
                    warnings.append(
                        f"Skipped case_id '{case_id}' at CSV line {line_num}: missing/invalid budget_usd."
                    )
                    continue
                seen_case_ids.add(case_id)
                extra = {
                    k: v
                    for k, v in raw.items()
                    if k
                    not in {
                        "case_id",
                        "campaign_name",
                        "budget_usd",
                        "primary_objective",
                        "secondary_metric_name",
                        "secondary_max_rate",
                        "reporting_cutoff_date",
                        "deadline_date",
                        "notes",
                    }
                }
                requests.append(
                    CampaignRequest(
                        case_id=case_id,
                        campaign_name=(raw.get("campaign_name") or "").strip() or None,
                        budget_usd=budget,
                        primary_objective=(raw.get("primary_objective") or "acquisition").strip(),
                        secondary_metric_name=(raw.get("secondary_metric_name") or "").strip()
                        or None,
                        secondary_max_rate=parse_optional_float(raw.get("secondary_max_rate")),
                        reporting_cutoff_date=parse_optional_date(raw.get("reporting_cutoff_date")),
                        deadline_date=parse_optional_date(raw.get("deadline_date")),
                        notes=(raw.get("notes") or "").strip() or None,
                        **extra,
                    )
                )
    except (OSError, csv.Error) as exc:
        raise DatabaseError(
            f"Failed to read marketing requests CSV: {exc}",
            context={"path": str(csv_path)},
        ) from exc

    return requests, warnings


class DataRepository:
    """Read-only SQLite repository with runtime schema inspection."""

    def __init__(self, db_path: Path, *, data_source_label: str = "unspecified") -> None:
        self.db_path = Path(db_path)
        self.data_source_label = data_source_label
        if not self.db_path.is_file():
            raise DatasetNotFoundError(
                f"SQLite database not found: {self.db_path}",
                context={"db_path": str(self.db_path)},
            )
        self._schema: dict[str, list[str]] = self.inspect_schema()

    def _connect_readonly(self) -> sqlite3.Connection:
        resolved = self.db_path.resolve()
        # Use proper RFC-style file URI encoding for Windows paths with spaces.
        posix = resolved.as_posix()
        if not posix.startswith("/"):
            posix = "/" + posix
        uri = f"file:{quote(posix, safe='/:')}?mode=ro"
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=10.0)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(
                f"Unable to open SQLite database in read-only mode: {exc}",
                context={"db_path": str(self.db_path)},
            ) from exc

    def inspect_schema(self) -> dict[str, list[str]]:
        """Discover actual tables and columns from ``sqlite_master``."""
        conn = self._connect_readonly()
        try:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            tables = [str(row[0]) for row in cur.fetchall()]
            schema: dict[str, list[str]] = {}
            for table in tables:
                # Table name comes directly from sqlite_master; quote safely for PRAGMA.
                quoted = table.replace('"', '""')
                col_cur = conn.execute(f'PRAGMA table_info("{quoted}")')
                schema[table] = [str(col[1]) for col in col_cur.fetchall()]
            return schema
        except sqlite3.Error as exc:
            raise DatabaseError(
                f"Failed to inspect SQLite schema: {exc}",
                context={"db_path": str(self.db_path)},
            ) from exc
        finally:
            conn.close()

    @property
    def schema(self) -> dict[str, list[str]]:
        """Return discovered table -> column list mapping."""
        return {k: list(v) for k, v in self._schema.items()}

    def missing_expected_tables(self) -> list[str]:
        """Return candidate tables not present in this database."""
        return [t for t in EXPECTED_TABLES if t not in self._schema]

    def _query_table(
        self,
        table: str,
        *,
        case_id: str | None = None,
        ad_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a safe parameterized SELECT on a verified table."""
        if table not in self._schema:
            return []
        columns = set(self._schema[table])
        quoted_table = table.replace('"', '""')
        clauses: list[str] = []
        params: list[Any] = []

        if case_id is not None and "case_id" in columns:
            clauses.append('"case_id" = ?')
            params.append(case_id)
        elif ad_ids is not None and "ad_id" in columns:
            if not ad_ids:
                return []
            placeholders = ",".join("?" for _ in ad_ids)
            clauses.append(f'"ad_id" IN ({placeholders})')
            params.extend(ad_ids)

        sql = f'SELECT * FROM "{quoted_table}"'
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)

        conn = self._connect_readonly()
        try:
            cur = conn.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]
        except sqlite3.Error as exc:
            raise DatabaseError(
                f"Query failed on table '{table}': {exc}",
                context={"table": table, "case_id": case_id},
            ) from exc
        finally:
            conn.close()

    def load_case_bundle(self, request: CampaignRequest) -> CaseBundle:
        """Load all available records for a single campaign request."""
        warnings: list[str] = []
        missing_tables = self.missing_expected_tables()
        if missing_tables:
            warnings.append(
                f"Database does not contain optional/expected table(s): {', '.join(missing_tables)}."
            )

        cutoff = request.reporting_cutoff_date

        raw_scopes, w = _dedupe_rows(
            self._query_table("case_scopes", case_id=request.case_id), "case_scopes"
        )
        warnings.extend(w)
        scopes = [
            ScopeRecord(
                case_id=str(r.get("case_id", request.case_id)),
                scope_id=str(r.get("scope_id", "")),
                scope_name=r.get("scope_name"),
                eligible=parse_optional_bool(r.get("eligible"), default=True),
                scope_cap_usd=parse_optional_float(r.get("scope_cap_usd")),
                evidence_ref=_build_evidence_ref("case_scopes", r, i),
            )
            for i, r in enumerate(raw_scopes, start=1)
            if str(r.get("scope_id", "")).strip()
        ]

        raw_ads, w = _dedupe_rows(self._query_table("ads", case_id=request.case_id), "ads")
        warnings.extend(w)
        # If ads table lacks case_id column, filter by eligible scopes if present.
        if (
            "ads" in self._schema
            and "case_id" not in self._schema["ads"]
            and "scope_id" in self._schema["ads"]
            and scopes
        ):
            allowed_scopes = {s.scope_id for s in scopes if s.eligible}
            raw_ads = [r for r in raw_ads if str(r.get("scope_id", "")) in allowed_scopes]

        ads = [
            AdRecord(
                ad_id=str(r.get("ad_id", "")),
                case_id=r.get("case_id"),
                scope_id=str(r["scope_id"]) if r.get("scope_id") is not None else None,
                ad_name=r.get("ad_name"),
                channel=r.get("channel"),
                eligible=parse_optional_bool(r.get("eligible"), default=True),
                media_path=r.get("media_path"),
                language=r.get("language"),
                script_text=r.get("script_text"),
                fixed_cost_usd=parse_optional_float(r.get("fixed_cost_usd")),
                bundle_group=r.get("bundle_group"),
                evidence_ref=_build_evidence_ref("ads", r, i),
            )
            for i, r in enumerate(raw_ads, start=1)
            if str(r.get("ad_id", "")).strip()
        ]
        ad_ids = [a.ad_id for a in ads]

        raw_limits, w = _dedupe_rows(
            self._query_table("ad_limits", case_id=request.case_id, ad_ids=ad_ids), "ad_limits"
        )
        warnings.extend(w)
        ad_limits = [
            AdLimitRecord(
                ad_id=str(r.get("ad_id", "")),
                case_id=r.get("case_id"),
                max_spend_usd=parse_optional_float(r.get("max_spend_usd")),
                min_spend_usd=parse_optional_float(r.get("min_spend_usd")),
                remaining_capacity=parse_optional_float(r.get("remaining_capacity")),
                estimated_cost_per_unit=parse_optional_float(r.get("estimated_cost_per_unit")),
                evidence_ref=_build_evidence_ref("ad_limits", r, i),
            )
            for i, r in enumerate(raw_limits, start=1)
            if str(r.get("ad_id", "")).strip()
        ]

        raw_delivery, w = _dedupe_rows(
            self._query_table("delivery_report", case_id=request.case_id, ad_ids=ad_ids),
            "delivery_report",
        )
        warnings.extend(w)
        raw_delivery, w = _filter_by_cutoff(raw_delivery, cutoff, "delivery_report")
        warnings.extend(w)
        delivery_reports = [
            DeliveryReport(
                report_id=str(r["report_id"]) if r.get("report_id") is not None else None,
                ad_id=str(r.get("ad_id", "")),
                case_id=r.get("case_id"),
                report_date=parse_optional_date(r.get("report_date")),
                window_start=parse_optional_date(r.get("window_start")),
                window_end=parse_optional_date(r.get("window_end")),
                status=str(r["status"]).strip() if r.get("status") is not None else None,
                spend_usd=parse_optional_float(r.get("spend_usd")),
                impressions=parse_optional_int(r.get("impressions")),
                clicks=parse_optional_int(r.get("clicks")),
                evidence_ref=_build_evidence_ref("delivery_report", r, i),
            )
            for i, r in enumerate(raw_delivery, start=1)
            if str(r.get("ad_id", "")).strip()
        ]

        raw_outcomes, w = _dedupe_rows(
            self._query_table("outcome_reports", case_id=request.case_id, ad_ids=ad_ids),
            "outcome_reports",
        )
        warnings.extend(w)
        raw_outcomes, w = _filter_by_cutoff(raw_outcomes, cutoff, "outcome_reports")
        warnings.extend(w)
        outcome_reports = [
            OutcomeReport(
                report_id=str(r["report_id"]) if r.get("report_id") is not None else None,
                ad_id=str(r.get("ad_id", "")),
                case_id=r.get("case_id"),
                report_date=parse_optional_date(r.get("report_date")),
                window_start=parse_optional_date(r.get("window_start")),
                window_end=parse_optional_date(r.get("window_end")),
                status=str(r["status"]).strip() if r.get("status") is not None else None,
                metric_name=r.get("metric_name"),
                outcomes=parse_optional_float(r.get("outcomes")),
                gross_value_usd=parse_optional_float(r.get("gross_value_usd")),
                net_value_usd=parse_optional_float(r.get("net_value_usd")),
                evidence_ref=_build_evidence_ref("outcome_reports", r, i),
            )
            for i, r in enumerate(raw_outcomes, start=1)
            if str(r.get("ad_id", "")).strip()
        ]

        raw_secondary, w = _dedupe_rows(
            self._query_table("secondary_reports", case_id=request.case_id, ad_ids=ad_ids),
            "secondary_reports",
        )
        warnings.extend(w)
        raw_secondary, w = _filter_by_cutoff(raw_secondary, cutoff, "secondary_reports")
        warnings.extend(w)
        secondary_reports = [
            SecondaryReport(
                report_id=str(r["report_id"]) if r.get("report_id") is not None else None,
                ad_id=str(r.get("ad_id", "")),
                case_id=r.get("case_id"),
                report_date=parse_optional_date(r.get("report_date")),
                window_start=parse_optional_date(r.get("window_start")),
                window_end=parse_optional_date(r.get("window_end")),
                status=str(r["status"]).strip() if r.get("status") is not None else None,
                metric_name=r.get("metric_name"),
                numerator=parse_optional_float(r.get("numerator")),
                denominator=parse_optional_float(r.get("denominator")),
                rate=parse_optional_float(r.get("rate")),
                evidence_ref=_build_evidence_ref("secondary_reports", r, i),
            )
            for i, r in enumerate(raw_secondary, start=1)
            if str(r.get("ad_id", "")).strip()
        ]

        raw_ab, w = _dedupe_rows(
            self._query_table("ab_tests", case_id=request.case_id), "ab_tests"
        )
        warnings.extend(w)
        ab_tests = [
            ABTestRecord(
                test_id=str(r["test_id"]) if r.get("test_id") is not None else None,
                case_id=r.get("case_id"),
                control_ad_id=str(r.get("control_ad_id", "")),
                treatment_ad_id=str(r.get("treatment_ad_id", "")),
                changed_element=r.get("changed_element"),
                status=str(r["status"]).strip() if r.get("status") is not None else None,
                control_conversions=parse_optional_int(r.get("control_conversions")),
                control_total=parse_optional_int(r.get("control_total")),
                treatment_conversions=parse_optional_int(r.get("treatment_conversions")),
                treatment_total=parse_optional_int(r.get("treatment_total")),
                daily_sample_capacity=parse_optional_float(r.get("daily_sample_capacity")),
                cost_per_sample_usd=parse_optional_float(r.get("cost_per_sample_usd")),
                evidence_ref=_build_evidence_ref("ab_tests", r, i),
            )
            for i, r in enumerate(raw_ab, start=1)
            if str(r.get("control_ad_id", "")).strip() and str(r.get("treatment_ad_id", "")).strip()
        ]

        raw_video, w = _dedupe_rows(
            self._query_table("video_segment_metrics", case_id=request.case_id, ad_ids=ad_ids),
            "video_segment_metrics",
        )
        warnings.extend(w)
        video_segments = [
            VideoSegmentMetric(
                ad_id=str(r.get("ad_id", "")),
                segment_id=str(r["segment_id"]) if r.get("segment_id") is not None else None,
                start_sec=parse_optional_float(r.get("start_sec")),
                end_sec=parse_optional_float(r.get("end_sec")),
                retention_rate=parse_optional_float(r.get("retention_rate")),
                drop_off_rate=parse_optional_float(r.get("drop_off_rate")),
                ctr=parse_optional_float(r.get("ctr")),
                scene_label=r.get("scene_label"),
                evidence_ref=_build_evidence_ref("video_segment_metrics", r, i),
            )
            for i, r in enumerate(raw_video, start=1)
            if str(r.get("ad_id", "")).strip()
        ]

        return CaseBundle(
            request=request,
            scopes=scopes,
            ads=ads,
            ad_limits=ad_limits,
            delivery_reports=delivery_reports,
            outcome_reports=outcome_reports,
            secondary_reports=secondary_reports,
            ab_tests=ab_tests,
            video_segments=video_segments,
            warnings=warnings,
            data_source_label=self.data_source_label,
        )


def discover_dataset_files(dataset_dir: Path) -> tuple[Path | None, Path | None]:
    """Locate a marketing requests CSV and SQLite database inside ``dataset_dir``."""
    if not dataset_dir.is_dir():
        return None, None
    csv_candidates = sorted(dataset_dir.glob("*.csv"))
    preferred_csv = next(
        (p for p in csv_candidates if "request" in p.name.lower()),
        csv_candidates[0] if csv_candidates else None,
    )
    db_candidates = sorted(
        [*dataset_dir.glob("*.sqlite"), *dataset_dir.glob("*.sqlite3"), *dataset_dir.glob("*.db")]
    )
    preferred_db = db_candidates[0] if db_candidates else None
    return preferred_csv, preferred_db
