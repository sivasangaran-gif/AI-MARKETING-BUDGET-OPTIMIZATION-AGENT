"""SYNTHETIC DEVELOPMENT TESTS for A/B testing, creative analysis, demo,
end-to-end agent, evaluation engine, and independent SQL audit.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from code.ab_testing import (
    analyze_case_ab_tests,
    analyze_completed_ab_test,
    estimate_sample_size_per_arm,
    plan_ab_experiment,
)
from code.agent import MarketingOptimizationAgent
from code.config import load_settings
from code.creative_analyzer import analyze_ad_creative
from code.demo import format_case_report
from code.evaluation.independent_audit import run_independent_audit
from code.evaluation.main import evaluate_output_csv
from code.main import main as cli_main
from code.models import (
    OFFICIAL_OUTPUT_COLUMNS,
    ABTestRecord,
    AdRecord,
    CampaignRequest,
    CaseBundle,
    ExperimentStatus,
    VideoSegmentMetric,
)


def test_ab_testing_completed_and_planning() -> None:
    n_arm = estimate_sample_size_per_arm(0.05, 0.02, alpha=0.05, power=0.80)
    assert 1000 < n_arm < 3000

    # Clearly significant completed test
    sig = analyze_completed_ab_test(
        ABTestRecord(
            test_id="T1",
            control_ad_id="C",
            treatment_ad_id="T",
            control_conversions=50,
            control_total=1000,
            treatment_conversions=95,
            treatment_total=1000,
        )
    )
    assert sig.status is ExperimentStatus.COMPLETED
    assert sig.statistically_significant is True
    assert sig.p_value is not None and sig.p_value < 0.01
    assert sig.confidence_interval_95 is not None and sig.confidence_interval_95[0] > 0

    # Small sample <30 must NOT claim statistical significance
    small = analyze_completed_ab_test(
        ABTestRecord(
            test_id="T_SMALL",
            control_ad_id="C",
            treatment_ad_id="T",
            control_conversions=0,
            control_total=15,
            treatment_conversions=10,
            treatment_total=15,
        )
    )
    assert small.statistically_significant is False
    assert any("Small sample" in r for r in small.reasons)

    # Budget-infeasible plan
    infeasible = plan_ab_experiment(
        ABTestRecord(
            test_id="T_INF",
            control_ad_id="C",
            treatment_ad_id="T",
            daily_sample_capacity=100.0,
            cost_per_sample_usd=5.0,
        ),
        baseline_rate=0.05,
        mde_absolute=0.02,
        available_budget_usd=500.0,
        remaining_days=60.0,
    )
    assert infeasible.status is ExperimentStatus.INFEASIBLE
    assert infeasible.budget_feasible is False
    assert infeasible.is_projected_plan is True

    # Missing baseline -> blocked
    blocked = plan_ab_experiment(
        ABTestRecord(test_id="T_BLK", control_ad_id="C", treatment_ad_id="T"),
        baseline_rate=None,
    )
    assert blocked.status is ExperimentStatus.BLOCKED


def test_ab_case_classification_preserves_blocked() -> None:
    bundle = CaseBundle(
        request=CampaignRequest(
            case_id="AB1",
            budget_usd=50000.0,
            reporting_cutoff_date=date(2026, 12, 1),
            deadline_date=date(2026, 12, 31),
        ),
        ab_tests=[
            ABTestRecord(
                test_id="EX_BLK",
                control_ad_id="A1",
                treatment_ad_id="A2",
                status="blocked",
            ),
            ABTestRecord(
                test_id="EX_PROP",
                control_ad_id="A1",
                treatment_ad_id="A3",
                daily_sample_capacity=500.0,
                cost_per_sample_usd=0.5,
            ),
        ],
    )
    res = analyze_case_ab_tests(bundle, default_baseline_rates={"A1": 0.08})
    assert res[0].status is ExperimentStatus.BLOCKED
    assert res[1].status is ExperimentStatus.PROPOSED


def test_creative_analyzer_real_image_and_missing_media(tmp_path: Path) -> None:
    img_path = tmp_path / "dark_ad.png"
    arr = np.full((64, 128, 3), 30, dtype=np.uint8)
    Image.fromarray(arr, mode="RGB").save(img_path)

    res = analyze_ad_creative(
        AdRecord(ad_id="A_IMG", media_path=str(img_path), language="en", script_text="Shop now"),
        video_segments=[
            VideoSegmentMetric(
                ad_id="A_IMG",
                segment_id="SEG1",
                start_sec=0.0,
                end_sec=3.0,
                retention_rate=0.55,
                drop_off_rate=0.45,
                scene_label="opening_hook",
                evidence_ref="video_segment_metrics:SEG1",
            )
        ],
    )
    assert res.analyzed is True
    assert res.media_type == "image"
    assert res.metadata["width"] == 128
    assert res.metadata["height"] == 64
    assert res.brightness_mean == pytest.approx(30.0)
    assert res.script_present is True
    assert any("Low measured brightness" in r for r in res.recommendations)
    assert any("High measured drop-off" in r for r in res.recommendations)

    missing = analyze_ad_creative(AdRecord(ad_id="A_MISS", media_path="nonexistent.mp4"))
    assert missing.analyzed is False
    assert missing.media_type == "missing"


def test_creative_analyzer_real_video_scene_change(tmp_path: Path) -> None:
    import cv2

    video_path = tmp_path / "sample.avi"
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(video_path), fourcc, 10.0, (64, 64))
    assert writer.isOpened()
    # 10 dark frames then 10 bright frames -> clear scene transition around 1.0s
    dark = np.full((64, 64, 3), 20, dtype=np.uint8)
    bright = np.full((64, 64, 3), 220, dtype=np.uint8)
    for _ in range(10):
        writer.write(dark)
    for _ in range(10):
        writer.write(bright)
    writer.release()

    res = analyze_ad_creative(
        AdRecord(ad_id="A_VID", media_path=str(video_path)),
    )
    assert res.analyzed is True
    assert res.media_type == "video"
    assert res.scene_count is not None and res.scene_count >= 2
    assert len(res.scene_transitions_sec) >= 1
    assert res.opening_scene_brightness is not None and res.opening_scene_brightness < 40.0


def test_end_to_end_agent_eval_and_independent_audit(tmp_path: Path) -> None:
    req_csv = tmp_path / "marketing_requests.csv"
    req_csv.write_text(
        "case_id,campaign_name,budget_usd,primary_objective,secondary_metric_name,secondary_max_rate,reporting_cutoff_date\n"
        "C1,SynthLaunch,1000,purchases,return_rate,0.05,2026-12-10\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "synth.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE case_scopes (case_id TEXT, scope_id TEXT, eligible INTEGER, scope_cap_usd REAL);
        CREATE TABLE ads (ad_id TEXT, case_id TEXT, scope_id TEXT, eligible INTEGER, media_path TEXT);
        CREATE TABLE ad_limits (ad_id TEXT, case_id TEXT, max_spend_usd REAL, remaining_capacity REAL);
        CREATE TABLE delivery_report (report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, status TEXT, spend_usd REAL, impressions INTEGER, clicks INTEGER);
        CREATE TABLE outcome_reports (report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, status TEXT, outcomes REAL, net_value_usd REAL);
        CREATE TABLE secondary_reports (report_id TEXT, ad_id TEXT, case_id TEXT, report_date TEXT, status TEXT, metric_name TEXT, numerator REAL, denominator REAL, rate REAL);

        INSERT INTO case_scopes VALUES ('C1', 'US', 1, 700.0);
        INSERT INTO ads VALUES ('AD1', 'C1', 'US', 1, NULL);
        INSERT INTO ads VALUES ('AD_PEND', 'C1', 'US', 1, NULL);
        INSERT INTO ads VALUES ('AD_VIOL', 'C1', 'US', 1, NULL);

        INSERT INTO ad_limits VALUES ('AD1', 'C1', 500.0, 200.0);
        INSERT INTO delivery_report VALUES ('D1', 'AD1', 'C1', '2026-12-01', 'confirmed', 200.0, 5000, 250);
        INSERT INTO outcome_reports VALUES ('O1', 'AD1', 'C1', '2026-12-01', 'confirmed', 25.0, 1500.0);
        INSERT INTO secondary_reports VALUES ('S1', 'AD1', 'C1', '2026-12-01', 'confirmed', 'return_rate', 2.0, 100.0, 0.02);

        INSERT INTO delivery_report VALUES ('D2', 'AD_PEND', 'C1', '2026-12-02', 'confirmed', 100.0, 2000, 80);
        INSERT INTO outcome_reports VALUES ('O2', 'AD_PEND', 'C1', '2026-12-02', 'pending', 10.0, 500.0);

        INSERT INTO delivery_report VALUES ('D3', 'AD_VIOL', 'C1', '2026-12-02', 'confirmed', 50.0, 2000, 100);
        INSERT INTO outcome_reports VALUES ('O3', 'AD_VIOL', 'C1', '2026-12-02', 'confirmed', 25.0, 800.0);
        INSERT INTO secondary_reports VALUES ('S3', 'AD_VIOL', 'C1', '2026-12-02', 'confirmed', 'return_rate', 15.0, 100.0, 0.15);
        """
    )
    conn.commit()
    conn.close()

    output_csv = tmp_path / "output.csv"
    settings = load_settings()
    # Force deterministic offline mode for reproducible test.
    from dataclasses import replace

    settings = replace(settings, llm_provider="off", media_dir=tmp_path)
    agent = MarketingOptimizationAgent(settings)
    reports, warnings = agent.run_batch(
        requests_csv=req_csv,
        db_path=db_path,
        output_csv=output_csv,
        data_source_label="synthetic_dev_test",
    )
    assert len(reports) == 1
    assert reports[0].optimization.total_allocated_usd == pytest.approx(500.0)
    assert reports[0].optimization.unallocated_budget_usd == pytest.approx(500.0)
    assert "AD1" in [a.ad_id for a in reports[0].optimization.allocations]
    assert "AD_PEND" in reports[0].optimization.rejected_ads
    assert "AD_VIOL" in reports[0].optimization.rejected_ads

    # Verify demo formatter renders cleanly
    demo_txt = format_case_report(reports[0])
    assert "SynthLaunch" in demo_txt
    assert "AD1: $500.00" in demo_txt

    # Verify exact 8-column header & compact JSON
    with output_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert tuple(reader.fieldnames or ()) == OFFICIAL_OUTPUT_COLUMNS
        rows = list(reader)
        assert len(rows) == 1
        assert "\n" not in rows[0]["allocations_json"]

    # Evaluation engine & independent SQL audit both pass
    eval_report = evaluate_output_csv(output_csv=output_csv, requests_csv=req_csv, db_path=db_path)
    assert eval_report["status"] == "PASSED"
    assert eval_report["passed_requests"] == 1

    # Tamper with output.csv and confirm independent SQL audit catches violations!
    tampered_csv = tmp_path / "tampered.csv"
    bad_allocs = [
        {"ad_id": "AD1", "scope_id": "US", "allocated_usd": 900.0},
        {"ad_id": "AD_PEND", "scope_id": "US", "allocated_usd": 50.0},
        {"ad_id": "AD_VIOL", "scope_id": "US", "allocated_usd": 50.0},
    ]
    rows[0]["allocations_json"] = json.dumps(bad_allocs)
    rows[0]["unallocated_budget_usd"] = "0.00"
    with tampered_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(OFFICIAL_OUTPUT_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)

    bad_audit = run_independent_audit(output_csv=tampered_csv, requests_csv=req_csv, db_path=db_path)
    assert bad_audit["status"] == "FAILED"
    cats = {f["category"] for f in bad_audit["findings"]}
    assert "ad_limit_violation" in cats
    assert "scope_cap_violation" in cats
    assert "pending_or_missing_outcome" in cats
    assert "secondary_violation" in cats

    # Also verify duplicate split-ad bypass is caught by independent audit.
    dup_csv = tmp_path / "dup.csv"
    dup_allocs = [
        {"ad_id": "AD1", "scope_id": "US", "allocated_usd": 300.0},
        {"ad_id": "AD1", "scope_id": "US", "allocated_usd": 300.0},
    ]
    rows[0]["allocations_json"] = json.dumps(dup_allocs)
    rows[0]["unallocated_budget_usd"] = "400.00"
    with dup_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(OFFICIAL_OUTPUT_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    dup_audit = run_independent_audit(output_csv=dup_csv, requests_csv=req_csv, db_path=db_path)
    assert dup_audit["status"] == "FAILED"
    dup_cats = {f["category"] for f in dup_audit["findings"]}
    assert "duplicate_ad_allocation" in dup_cats
    assert "ad_limit_violation" in dup_cats


def test_cli_reports_blocked_when_dataset_empty(tmp_path: Path) -> None:
    rc = cli_main(["--dataset-dir", str(tmp_path), "--output-csv", str(tmp_path / "out.csv")])
    assert rc == 2
    assert not (tmp_path / "out.csv").exists()
