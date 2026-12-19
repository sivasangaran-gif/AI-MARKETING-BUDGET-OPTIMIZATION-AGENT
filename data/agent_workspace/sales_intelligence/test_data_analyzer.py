import pandas as pd
import pytest
from data_analyzer import analyze_sales_df


def test_revenue_matches_independent_calculation() -> None:
    df = pd.DataFrame(
        [
            {"product": "A", "category": "C1", "date": "2026-01-10", "quantity": 2, "price": 50.0, "region": "North"},
            {"product": "B", "category": "C2", "date": "2026-02-10", "quantity": 3, "price": 20.0, "region": "South"},
        ]
    )
    res = analyze_sales_df(df)
    assert res["total_revenue"] == pytest.approx(160.0)
    assert res["top_5_products"][0]["product"] == "A"
    assert res["regional_performance"]["North"] == pytest.approx(100.0)


def test_missing_and_duplicate_detection() -> None:
    row = {"product": "A", "category": "C1", "date": "2026-01-10", "quantity": 2, "price": 10.0, "region": "North"}
    df = pd.DataFrame([row, row, {**row, "price": None}])
    res = analyze_sales_df(df)
    assert res["duplicate_count"] == 1
    assert res["missing_values"]["price"] == 1
    assert res["clean_row_count"] == 1
    assert res["total_revenue"] == pytest.approx(20.0)


def test_empty_dataset() -> None:
    df = pd.DataFrame(columns=["product", "category", "date", "quantity", "price", "region"])
    res = analyze_sales_df(df)
    assert res["raw_row_count"] == 0
    assert res["total_revenue"] == 0.0
    assert res["top_5_products"] == []


def test_invalid_missing_columns() -> None:
    with pytest.raises(ValueError):
        analyze_sales_df(pd.DataFrame([{"foo": 1}]))


def test_outlier_detection() -> None:
    rows = [
        {"product": "P", "category": "C", "date": "2026-01-01", "quantity": 1, "price": 10.0 + i, "region": "East"}
        for i in range(20)
    ]
    rows.append({"product": "WHALE", "category": "C", "date": "2026-01-05", "quantity": 100, "price": 500.0, "region": "North"})
    res = analyze_sales_df(pd.DataFrame(rows))
    assert res["summary_stats"]["outlier_count"] >= 1
    assert res["outliers"][0]["product"] == "WHALE"
