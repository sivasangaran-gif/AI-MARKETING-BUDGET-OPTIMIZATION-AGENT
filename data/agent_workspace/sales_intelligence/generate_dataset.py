"""Generate a reproducible SYNTHETIC sales dataset (>=500 rows) for development testing.

NOTE: Clearly labeled SYNTHETIC data — NOT real commercial records or official challenge data.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

PRODUCTS = [
    ("Laptop Pro 15", "Electronics", 1200.0),
    ("Wireless Earbuds", "Electronics", 150.0),
    ("Smart Watch X", "Wearables", 280.0),
    ("4K Monitor 27", "Electronics", 420.0),
    ("Ergonomic Chair", "Furniture", 350.0),
    ("Standing Desk", "Furniture", 520.0),
    ("Mechanical Keyboard", "Accessories", 110.0),
    ("USB-C Hub", "Accessories", 55.0),
    ("Noise Cancelling Headset", "Audio", 240.0),
    ("Portable SSD 2TB", "Storage", 180.0),
]
REGIONS = ["North", "South", "East", "West"]


def generate_sales_dataset(output_csv: Path, *, num_base_rows: int = 592, seed: int = 42) -> int:
    rng = random.Random(seed)
    start_dt = date(2026, 1, 1)
    rows: list[dict[str, object]] = []

    for i in range(num_base_rows):
        product, category, base_price = rng.choice(PRODUCTS)
        tx_date = start_dt + timedelta(days=rng.randint(0, 340))
        quantity = rng.randint(1, 12)
        price = round(base_price * rng.uniform(0.92, 1.08), 2)
        region = rng.choice(REGIONS)
        rows.append(
            {
                "product": product,
                "category": category,
                "date": tx_date.isoformat(),
                "quantity": quantity,
                "price": price,
                "region": region,
            }
        )

    # Inject 3 controlled statistical outliers (bulk enterprise orders)
    rows.append({"product": "Laptop Pro 15", "category": "Electronics", "date": "2026-06-15", "quantity": 120, "price": 1200.0, "region": "North"})
    rows.append({"product": "Standing Desk", "category": "Furniture", "date": "2026-09-10", "quantity": 95, "price": 520.0, "region": "West"})
    rows.append({"product": "4K Monitor 27", "category": "Electronics", "date": "2026-11-20", "quantity": 110, "price": 420.0, "region": "South"})

    # Inject 3 controlled missing values
    rows[10]["price"] = ""
    rows[25]["region"] = ""
    rows[40]["quantity"] = ""

    # Inject 5 exact duplicate records
    for idx in range(5):
        rows.append(dict(rows[idx]))

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["product", "category", "date", "quantity", "price", "region"])
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "synthetic_sales_data.csv"
    count = generate_sales_dataset(out)
    print(f"Generated SYNTHETIC sales dataset: {count} rows -> {out}")
