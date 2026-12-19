"""Generate 3 publication-quality PNG charts for Sales Data Intelligence."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from data_analyzer import analyze_sales_df


def generate_charts(csv_path: Path, out_dir: Path) -> list[str]:
    df = pd.read_csv(csv_path)
    res = analyze_sales_df(df)
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[str] = []

    # 1. Top 5 products bar chart
    prods = res["top_5_products"]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.barh([p["product"] for p in reversed(prods)], [p["revenue"] for p in reversed(prods)], color="#2563eb")
    ax.set_title("Top 5 Products by Revenue (SYNTHETIC Data)")
    ax.set_xlabel("Revenue (USD)")
    fig.tight_layout()
    p1 = out_dir / "top_products.png"
    fig.savefig(p1, dpi=130)
    plt.close(fig)
    created.append(p1.name)

    # 2. Regional revenue bar chart
    reg = res["regional_performance"]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(list(reg.keys()), list(reg.values()), color=["#7c3aed", "#06b6d4", "#10b981", "#2563eb"])
    ax.set_title("Regional Sales Revenue (SYNTHETIC Data)")
    ax.set_ylabel("Revenue (USD)")
    fig.tight_layout()
    p2 = out_dir / "regional_revenue.png"
    fig.savefig(p2, dpi=130)
    plt.close(fig)
    created.append(p2.name)

    # 3. Monthly trend line chart
    trend = res["monthly_revenue_trend"]
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(list(trend.keys()), list(trend.values()), marker="o", linewidth=2.2, color="#7c3aed")
    ax.set_title("Monthly Revenue Trend (SYNTHETIC Data)")
    ax.set_ylabel("Revenue (USD)")
    plt.xticks(rotation=35, ha="right")
    fig.tight_layout()
    p3 = out_dir / "monthly_revenue_trend.png"
    fig.savefig(p3, dpi=130)
    plt.close(fig)
    created.append(p3.name)

    return created


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    charts = generate_charts(base / "synthetic_sales_data.csv", base / "charts")
    print("Generated charts:", charts)
