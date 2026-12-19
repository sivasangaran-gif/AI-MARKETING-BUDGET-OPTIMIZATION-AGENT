"""Sales Data Intelligence analysis engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ("product", "category", "date", "quantity", "price", "region")


def analyze_sales_df(df: pd.DataFrame) -> dict[str, Any]:
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required column(s): {missing_cols}")

    raw_row_count = int(len(df))
    if raw_row_count == 0:
        return {
            "data_origin": "SYNTHETIC",
            "raw_row_count": 0,
            "clean_row_count": 0,
            "missing_values": {},
            "duplicate_count": 0,
            "total_revenue": 0.0,
            "top_5_products": [],
            "regional_performance": {},
            "monthly_revenue_trend": {},
            "outliers": [],
            "summary_stats": {},
        }

    missing_values = {
        col: int(df[col].isna().sum() + (df[col].astype(str).str.strip() == "").sum())
        for col in REQUIRED_COLUMNS
    }
    duplicate_count = int(df.duplicated().sum())

    # Clean copy: drop exact duplicates, coerce numerics, drop rows lacking quantity/price/date
    clean = df.drop_duplicates().copy()
    clean["quantity"] = pd.to_numeric(clean["quantity"], errors="coerce")
    clean["price"] = pd.to_numeric(clean["price"], errors="coerce")
    clean["date"] = pd.to_datetime(clean["date"], errors="coerce")
    clean = clean.dropna(subset=["quantity", "price", "date", "product", "region"])
    clean = clean[(clean["quantity"] > 0) & (clean["price"] >= 0)]
    clean["revenue"] = clean["quantity"] * clean["price"]
    clean["month"] = clean["date"].dt.to_period("M").astype(str)

    if clean.empty:
        return {
            "data_origin": "SYNTHETIC",
            "raw_row_count": raw_row_count,
            "clean_row_count": 0,
            "missing_values": missing_values,
            "duplicate_count": duplicate_count,
            "total_revenue": 0.0,
            "top_5_products": [],
            "regional_performance": {},
            "monthly_revenue_trend": {},
            "outliers": [],
            "summary_stats": {},
        }

    total_revenue = round(float(clean["revenue"].sum()), 2)

    top_products_s = clean.groupby("product")["revenue"].sum().sort_values(ascending=False).head(5)
    top_5_products = [
        {"product": str(prod), "revenue": round(float(rev), 2)}
        for prod, rev in top_products_s.items()
    ]

    reg_s = clean.groupby("region")["revenue"].sum().sort_values(ascending=False)
    regional_performance = {str(r): round(float(v), 2) for r, v in reg_s.items()}

    month_s = clean.groupby("month")["revenue"].sum().sort_index()
    monthly_revenue_trend = {str(m): round(float(v), 2) for m, v in month_s.items()}

    # IQR outlier detection on transaction revenue
    q1 = float(clean["revenue"].quantile(0.25))
    q3 = float(clean["revenue"].quantile(0.75))
    iqr = q3 - q1
    upper_bound = q3 + 1.5 * iqr
    lower_bound = q1 - 1.5 * iqr
    outlier_df = clean[(clean["revenue"] > upper_bound) | (clean["revenue"] < lower_bound)]
    outliers = [
        {
            "product": str(r["product"]),
            "region": str(r["region"]),
            "date": r["date"].date().isoformat(),
            "quantity": float(r["quantity"]),
            "price": float(r["price"]),
            "revenue": round(float(r["revenue"]), 2),
        }
        for _, r in outlier_df.sort_values("revenue", ascending=False).head(15).iterrows()
    ]

    rev_arr = clean["revenue"].to_numpy(dtype=float)
    summary_stats = {
        "mean_revenue": round(float(np.mean(rev_arr)), 2),
        "median_revenue": round(float(np.median(rev_arr)), 2),
        "std_revenue": round(float(np.std(rev_arr, ddof=1)), 2) if len(rev_arr) > 1 else 0.0,
        "min_revenue": round(float(np.min(rev_arr)), 2),
        "max_revenue": round(float(np.max(rev_arr)), 2),
        "iqr_upper_bound": round(upper_bound, 2),
        "outlier_count": int(len(outlier_df)),
    }

    return {
        "data_origin": "SYNTHETIC",
        "raw_row_count": raw_row_count,
        "clean_row_count": int(len(clean)),
        "missing_values": missing_values,
        "duplicate_count": duplicate_count,
        "total_revenue": total_revenue,
        "top_5_products": top_5_products,
        "regional_performance": regional_performance,
        "monthly_revenue_trend": monthly_revenue_trend,
        "outliers": outliers,
        "summary_stats": summary_stats,
    }


def export_report(results: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "analysis_summary.json"
    md_path = out_dir / "analysis_report.md"
    json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    lines = [
        "# Sales Data Intelligence Report (SYNTHETIC Dataset)",
        "",
        "> **Data Origin:** `SYNTHETIC` reproducible sample dataset generated by `generate_dataset.py` (seed=42).",
        "",
        "## Key Metrics",
        f"- Raw rows: **{results['raw_row_count']}**",
        f"- Valid clean rows: **{results['clean_row_count']}**",
        f"- Exact duplicates detected: **{results['duplicate_count']}**",
        f"- Total Revenue: **${results['total_revenue']:,.2f}**",
        f"- IQR Outliers detected: **{results['summary_stats'].get('outlier_count', 0)}**",
        "",
        "## Top 5 Products by Revenue",
    ]
    for p in results["top_5_products"]:
        lines.append(f"- {p['product']}: **${p['revenue']:,.2f}**")
    lines.append("")
    lines.append("## Regional Revenue Performance")
    for reg, val in results["regional_performance"].items():
        lines.append(f"- {reg}: **${val:,.2f}**")
    lines.append("")
    lines.append("## Missing Values Detected")
    for col, cnt in results["missing_values"].items():
        lines.append(f"- `{col}`: {cnt}")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    csv_path = base / "synthetic_sales_data.csv"
    df = pd.read_csv(csv_path, keep_default_na=True)
    res = analyze_sales_df(df)
    jp, mp = export_report(res, base)
    print(f"Total revenue: ${res['total_revenue']:,.2f} | clean={res['clean_row_count']} | dupes={res['duplicate_count']} | outliers={res['summary_stats']['outlier_count']}")
    print(f"Exported: {jp.name}, {mp.name}")
