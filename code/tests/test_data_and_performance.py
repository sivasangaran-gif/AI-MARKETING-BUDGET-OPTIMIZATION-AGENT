"""SYNTHETIC DEVELOPMENT TESTS for data_retrieval and performance_engine.

These tests create temporary SQLite databases and CSV files strictly inside
pytest's ``tmp_path``. They are NOT official HackerRank challenge data.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from code.data_retrieval import DataRepository, load_marketing_requests
from code.exceptions import DatasetNotFoundError
from code.models import CampaignRequest, EvidenceStatus
from code.performance_engine import (
    analyze_case_performance,
    estimate_projected_performance,
)


def _create_synthetic_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE case_scopes (
            case_id TEXT, scope_id TEXT, scope_name TEXT, eligible INTEGER, scope_cap_usd REAL
        );
        CREATE TABLE ads (
            ad_id TEXT, case_id TEXT, scope_id TEXT, eligible INTEGER, media_path TEXT
        );
        CREATE TABLE ad_limits (
            ad_id TEXT, case_id TEXT, max_spend_usd REAL, min_spend_usd REAL, remaining_capacity REAL
        );
        CREATE TABLE delivery_report (
            report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, window_end TEXT,
            status TEXT, spend_usd REAL, impressions INTEGER, clicks INTEGER
        );
        CREATE TABLE outcome_reports (
            report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, window_end TEXT,
            status TEXT, metric_name TEXT, outcomes REAL, net_value_usd REAL
        );
        CREATE TABLE secondary_reports (
            report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, window_end TEXT,
            status TEXT, metric_name TEXT, numerator REAL, denominator REAL, rate REAL
        );

        INSERT INTO case_scopes VALUES ('C1', 'US', 'United States', 1, 800.0);
        INSERT INTO case_scopes VALUES ('C1', 'BLOCKED', 'Restricted', 0, 500.0);

        -- AD_GOOD: confirmed, low secondary rate
        INSERT INTO ads VALUES ('AD_GOOD', 'C1', 'US', 1, NULL);
        INSERT INTO ad_limits VALUES ('AD_GOOD', 'C1', 600.0, NULL, 100.0);
        INSERT INTO delivery_report VALUES ('D1', 'AD_GOOD', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 200.0, 10000, 500);
        -- Exact duplicate should be deduplicated cleanly
        INSERT INTO delivery_report VALUES ('D1', 'AD_GOOD', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 200.0, 10000, 500);
        -- Post-cutoff row must be excluded
        INSERT INTO delivery_report VALUES ('D1_LATE', 'AD_GOOD', 'C1', '2026-12-20', '2026-12-20', 'confirmed', 999.0, 9999, 999);
        INSERT INTO outcome_reports VALUES ('O1', 'AD_GOOD', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 'purchases', 20.0, 1200.0);
        INSERT INTO secondary_reports VALUES ('S1', 'AD_GOOD', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 'return_rate', 2.0, 100.0, 0.02);

        -- AD_CHEAP_BAD_SEC: lower CPO ($5) but violates secondary threshold (>0.05)
        INSERT INTO ads VALUES ('AD_CHEAP_BAD_SEC', 'C1', 'US', 1, NULL);
        INSERT INTO delivery_report VALUES ('D2', 'AD_CHEAP_BAD_SEC', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 100.0, 5000, 250);
        INSERT INTO outcome_reports VALUES ('O2', 'AD_CHEAP_BAD_SEC', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 'purchases', 20.0, 1000.0);
        INSERT INTO secondary_reports VALUES ('S2', 'AD_CHEAP_BAD_SEC', 'C1', '2026-12-01', '2026-12-01', 'confirmed', 'return_rate', 12.0, 100.0, 0.12);

        -- AD_PENDING: report pending, must NOT become zero or confirmed
        INSERT INTO ads VALUES ('AD_PENDING', 'C1', 'US', 1, NULL);
        INSERT INTO delivery_report VALUES ('D3', 'AD_PENDING', 'C1', '2026-12-05', '2026-12-05', 'confirmed', 150.0, 3000, 150);
        INSERT INTO outcome_reports VALUES ('O3', 'AD_PENDING', 'C1', '2026-12-05', '2026-12-05', 'pending', 'purchases', 5.0, NULL);

        -- AD_PARTIAL: window extends beyond cutoff -> partial_window
        INSERT INTO ads VALUES ('AD_PARTIAL', 'C1', 'US', 1, NULL);
        INSERT INTO delivery_report VALUES ('D4', 'AD_PARTIAL', 'C1', '2026-12-08', '2026-12-15', 'confirmed', 100.0, 2000, 100);
        INSERT INTO outcome_reports VALUES ('O4', 'AD_PARTIAL', 'C1', '2026-12-08', '2026-12-15', 'confirmed', 'purchases', 10.0, 400.0);

        -- AD_NO_DATA: unavailable evidence
        INSERT INTO ads VALUES ('AD_NO_DATA', 'C1', 'US', 1, NULL);
        """
    )
    conn.commit()
    conn.close()


def test_csv_loading_handles_duplicates_and_missing_budget(tmp_path: Path) -> None:
    csv_path = tmp_path / "marketing_requests.csv"
    csv_path.write_text(
        "case_id,budget_usd,primary_objective\n"
        "C1,1000,purchases\n"
        "C1,2000,purchases\n"
        "C2,,installs\n"
        ",500,clicks\n",
        encoding="utf-8",
    )
    reqs, warnings = load_marketing_requests(csv_path)
    assert len(reqs) == 1
    assert reqs[0].case_id == "C1"
    assert reqs[0].budget_usd == 1000.0
    assert any("Duplicate case_id" in w for w in warnings)
    assert any("missing/invalid budget_usd" in w for w in warnings)


def test_missing_dataset_raises(tmp_path: Path) -> None:
    with pytest.raises(DatasetNotFoundError):
        DataRepository(tmp_path / "does_not_exist.sqlite")


def test_retrieval_and_performance_engine_rules(tmp_path: Path) -> None:
    db_path = tmp_path / "synth.sqlite"
    _create_synthetic_db(db_path)

    repo = DataRepository(db_path, data_source_label="synthetic_test")
    assert "ab_tests" in repo.missing_expected_tables()
    assert "video_segment_metrics" in repo.missing_expected_tables()

    req = CampaignRequest(
        case_id="C1",
        budget_usd=1000.0,
        primary_objective="purchases",
        secondary_metric_name="return_rate",
        secondary_max_rate=0.05,
        reporting_cutoff_date=date(2026, 12, 10),
    )
    bundle = repo.load_case_bundle(req)
    assert any("duplicate" in w.lower() for w in bundle.warnings)
    assert any("post-cutoff" in w.lower() for w in bundle.warnings)

    summaries = {s.ad_id: s for s in analyze_case_performance(bundle)}

    good = summaries["AD_GOOD"]
    assert good.evidence_status is EvidenceStatus.CONFIRMED
    assert good.spend_usd == pytest.approx(200.0)
    assert good.confirmed_outcomes == pytest.approx(20.0)
    assert good.cpo_usd == pytest.approx(10.0)
    assert good.ctr == pytest.approx(0.05)
    assert good.cpc_usd == pytest.approx(0.4)
    assert good.cvr == pytest.approx(0.04)
    assert good.secondary_rate == pytest.approx(0.02)
    assert good.eligible_for_allocation is True

    bad_sec = summaries["AD_CHEAP_BAD_SEC"]
    assert bad_sec.cpo_usd == pytest.approx(5.0)
    assert bad_sec.secondary_violated is True
    assert bad_sec.eligible_for_allocation is False
    assert any("secondary_constraint_violated" in r for r in bad_sec.rejection_reasons)

    pending = summaries["AD_PENDING"]
    assert pending.evidence_status is EvidenceStatus.PENDING
    assert pending.confirmed_outcomes is None  # NEVER converted to 0
    assert pending.eligible_for_allocation is False

    partial = summaries["AD_PARTIAL"]
    assert partial.evidence_status is EvidenceStatus.PARTIAL_WINDOW
    assert partial.eligible_for_allocation is False

    no_data = summaries["AD_NO_DATA"]
    assert no_data.evidence_status is EvidenceStatus.UNAVAILABLE
    assert no_data.cpo_usd is None
    assert no_data.eligible_for_allocation is False

    # Projection stays explicitly labeled projected and leaves original confirmed untouched.
    proj = estimate_projected_performance(
        good,
        historical_cpo_usd=10.0,
        assumption_note="synthetic sensitivity check",
    )
    assert proj.evidence_status is EvidenceStatus.PROJECTED
    assert proj.projected_outcomes_per_usd == pytest.approx(0.1)
    assert good.evidence_status is EvidenceStatus.CONFIRMED


def test_weighted_secondary_rate_uses_denominators(tmp_path: Path) -> None:
    db_path = tmp_path / "sec.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE ads (ad_id TEXT, case_id TEXT, scope_id TEXT, eligible INTEGER);
        CREATE TABLE delivery_report (report_id TEXT, ad_id TEXT, case_id TEXT, status TEXT, spend_usd REAL);
        CREATE TABLE outcome_reports (report_id TEXT, ad_id TEXT, case_id TEXT, status TEXT, outcomes REAL);
        CREATE TABLE secondary_reports (
            report_id TEXT, ad_id TEXT, case_id TEXT, status TEXT, metric_name TEXT,
            numerator REAL, denominator REAL, rate REAL
        );
        INSERT INTO ads VALUES ('A1', 'C1', 'S1', 1);
        INSERT INTO delivery_report VALUES ('D1', 'A1', 'C1', 'confirmed', 100.0);
        INSERT INTO outcome_reports VALUES ('O1', 'A1', 'C1', 'confirmed', 10.0);
        -- 1/10 (0.10) + 1/90 (0.0111) => weighted 2/100 = 0.02 (naive mean would be 0.0556!)
        INSERT INTO secondary_reports VALUES ('S1', 'A1', 'C1', 'confirmed', 'return_rate', 1.0, 10.0, 0.10);
        INSERT INTO secondary_reports VALUES ('S2', 'A1', 'C1', 'confirmed', 'return_rate', 1.0, 90.0, 0.0111);
        """
    )
    conn.commit()
    conn.close()

    repo = DataRepository(db_path)
    bundle = repo.load_case_bundle(
        CampaignRequest(
            case_id="C1",
            budget_usd=500.0,
            secondary_metric_name="return_rate",
            secondary_max_rate=0.05,
        )
    )
    summary = analyze_case_performance(bundle)[0]
    assert summary.secondary_rate == pytest.approx(0.02, abs=1e-4)
    assert summary.secondary_violated is False
    assert summary.eligible_for_allocation is True
