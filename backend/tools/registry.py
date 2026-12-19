"""Universal API Connector Registry, Document Extractor, Data Analysis, and Marketing Optimizer bridge."""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from ..config import BackendSettings
from ..database.db import Database, utc_now
from ..security.ssrf import validate_safe_url


class APIConnectorRegistry:
    """Registered REST API connector store with server-side secrets & health metrics."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def register(
        self,
        *,
        name: str,
        base_url: str,
        auth_type: str = "none",
        auth_env_var: str | None = None,
        allowed_methods: str = "GET",
        description: str = "",
    ) -> dict[str, Any]:
        validate_safe_url(base_url, resolve_dns=False)
        cid = str(uuid.uuid4())
        now = utc_now()
        methods = ",".join(
            sorted({m.strip().upper() for m in allowed_methods.split(",") if m.strip().upper() in {"GET", "POST"}})
        ) or "GET"
        self.db.execute(
            """
            INSERT INTO api_connectors
            (id, name, base_url, auth_type, auth_env_var, allowed_methods, description, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (cid, name.strip(), base_url.strip(), auth_type.strip().lower(), auth_env_var, methods, description, now),
        )
        return self.get_public(cid) or {}

    def _mask(self, row: dict[str, Any]) -> dict[str, Any]:
        env_var = row.get("auth_env_var")
        return {
            "id": row["id"],
            "name": row["name"],
            "base_url": row["base_url"],
            "auth_type": row["auth_type"],
            "auth_configured": True if row["auth_type"] == "none" else bool(env_var and os.getenv(str(env_var))),
            "allowed_methods": row["allowed_methods"],
            "description": row.get("description") or "",
            "enabled": bool(row["enabled"]),
            "request_count": int(row["request_count"]),
            "error_count": int(row["error_count"]),
            "avg_latency_ms": float(row["avg_latency_ms"] or 0.0),
            "health_status": row["health_status"],
            "created_at": row["created_at"],
        }

    def list_public(self) -> list[dict[str, Any]]:
        return [self._mask(r) for r in self.db.fetch_all("SELECT * FROM api_connectors ORDER BY created_at DESC")]

    def get_public(self, connector_id: str) -> dict[str, Any] | None:
        r = self.db.fetch_one("SELECT * FROM api_connectors WHERE id = ?", (connector_id,))
        return self._mask(r) if r else None

    def delete(self, connector_id: str) -> bool:
        if self.db.fetch_one("SELECT id FROM api_connectors WHERE id = ?", (connector_id,)) is None:
            return False
        self.db.execute("DELETE FROM api_connectors WHERE id = ?", (connector_id,))
        return True

    def call(
        self,
        connector_id: str,
        *,
        method: str = "GET",
        path: str = "",
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_seconds: float = 12.0,
    ) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM api_connectors WHERE id = ?", (connector_id,))
        if row is None:
            raise ValueError("Connector not found.")
        if not row["enabled"]:
            raise ValueError("Connector is disabled.")
        m = method.strip().upper()
        allowed = {x.strip().upper() for x in str(row["allowed_methods"]).split(",")}
        if m not in allowed:
            raise ValueError(f"Method '{m}' not permitted for connector '{row['name']}'.")

        target_url = str(row["base_url"]).rstrip("/") + ("/" + path.lstrip("/") if path else "")
        validate_safe_url(target_url, resolve_dns=True)

        headers: dict[str, str] = {}
        auth_type = str(row["auth_type"]).lower()
        env_var = row.get("auth_env_var")
        secret_val = os.getenv(str(env_var), "").strip() if env_var else ""
        if auth_type == "bearer" and secret_val:
            headers["Authorization"] = f"Bearer {secret_val}"
        elif auth_type == "api_key" and secret_val:
            headers["X-API-Key"] = secret_val

        start = time.perf_counter()
        ok = False
        try:
            with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
                if m == "GET":
                    resp = client.get(target_url, params=params, headers=headers)
                else:
                    resp = client.post(target_url, params=params, json=json_body, headers=headers)
                resp.raise_for_status()
                ctype = (resp.headers.get("content-type") or "").lower()
                payload: Any = resp.json() if "json" in ctype else resp.text[:4000]
            ok = True
            return {"status_code": resp.status_code, "data": payload, "url": target_url}
        finally:
            lat = round((time.perf_counter() - start) * 1000.0, 2)
            req_n = int(row["request_count"]) + 1
            err_n = int(row["error_count"]) + (0 if ok else 1)
            prev_avg = float(row["avg_latency_ms"] or 0.0)
            new_avg = round(((prev_avg * (req_n - 1)) + lat) / req_n, 2)
            self.db.execute(
                """
                UPDATE api_connectors
                SET request_count = ?, error_count = ?, avg_latency_ms = ?, health_status = ?
                WHERE id = ?
                """,
                (req_n, err_n, new_avg, "healthy" if ok else "degraded", connector_id),
            )


def extract_document_text(file_path: Path) -> tuple[str, str]:
    """Extract readable text from supported document/data/image files."""
    ext = file_path.suffix.lower()
    if ext in {".txt", ".md"}:
        return file_path.read_text(encoding="utf-8", errors="replace"), "extracted"
    if ext == ".json":
        obj = json.loads(file_path.read_text(encoding="utf-8"))
        return json.dumps(obj, indent=2)[:20000], "extracted"
    if ext == ".csv":
        df = pd.read_csv(file_path)
        summary = (
            f"CSV rows={len(df)}, columns={list(df.columns)}\n\n"
            f"Head:\n{df.head(10).to_string(index=False)}\n\n"
            f"Describe:\n{df.describe(include='all').to_string()}"
        )
        return summary[:20000], "extracted"
    if ext in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
        summary = (
            f"Excel rows={len(df)}, columns={list(df.columns)}\n\n"
            f"Head:\n{df.head(10).to_string(index=False)}"
        )
        return summary[:20000], "extracted"
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages = [page.extract_text() or "" for page in reader.pages[:40]]
        text = "\n\n".join(pages).strip()
        return (text[:20000], "extracted") if text else ("", "no_extractable_text")
    if ext == ".docx":
        from docx import Document

        doc = Document(str(file_path))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return text[:20000], "extracted"
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        import numpy as np
        from PIL import Image

        with Image.open(file_path) as img:
            rgb = img.convert("RGB")
            arr = np.asarray(rgb, dtype=np.float32)
            return (
                f"Image metadata: format={img.format}, mode={img.mode}, size={img.size[0]}x{img.size[1]}, "
                f"mean_brightness={arr.mean():.2f}/255, contrast_std={arr.std():.2f}",
                "extracted_metadata_only",
            )
    return "", "unsupported"


def analyze_csv_data(csv_path: Path, *, chart_out_dir: Path | None = None) -> dict[str, Any]:
    """Compute real descriptive statistics and optionally render a numeric distribution PNG."""
    df = pd.read_csv(csv_path)
    num_cols = list(df.select_dtypes(include="number").columns)
    stats: dict[str, Any] = {}
    for col in num_cols[:8]:
        series = df[col].dropna()
        if not series.empty:
            stats[col] = {
                "count": int(series.count()),
                "mean": round(float(series.mean()), 4),
                "min": round(float(series.min()), 4),
                "max": round(float(series.max()), 4),
                "sum": round(float(series.sum()), 4),
            }
    chart_file: str | None = None
    if chart_out_dir is not None and num_cols:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        chart_out_dir.mkdir(parents=True, exist_ok=True)
        col = num_cols[0]
        fname = f"chart_{uuid.uuid4().hex[:8]}.png"
        fpath = chart_out_dir / fname
        fig, ax = plt.subplots(figsize=(6, 3.5))
        df[col].dropna().plot(kind="hist", bins=15, ax=ax, color="#6366f1", edgecolor="white")
        ax.set_title(f"Distribution of {col}")
        ax.set_xlabel(col)
        fig.tight_layout()
        fig.savefig(fpath, dpi=120)
        plt.close(fig)
        chart_file = fname
    return {
        "rows": int(len(df)),
        "columns": list(df.columns),
        "missing_values": {k: int(v) for k, v in df.isna().sum().items() if int(v) > 0},
        "numeric_summary": stats,
        "chart_filename": chart_file,
        "data_origin": "uploaded_real_file",
    }


def run_marketing_optimizer_tool(settings: BackendSettings) -> dict[str, Any]:
    """Bridge to the existing deterministic Marketing Budget Optimization Agent.

    CRITICAL: Never modifies allocations via LLM; reports BLOCKED honestly when
    official dataset files are absent.
    """
    from code.config import load_settings as load_opt_settings
    from code.data_retrieval import discover_dataset_files

    opt_settings = load_opt_settings()
    csv_path, db_path = discover_dataset_files(opt_settings.dataset_dir)
    if csv_path is None or db_path is None:
        return {
            "status": "BLOCKED",
            "dataset_dir": str(opt_settings.dataset_dir),
            "official_compatibility_claimed": False,
            "message": (
                "Official HackerRank dataset CSV/SQLite database is missing in dataset/. "
                "The deterministic optimizer remains authoritative and will not invent campaign results."
            ),
        }

    from code.agent import MarketingOptimizationAgent

    safe_settings = replace(opt_settings, llm_provider="off")
    agent = MarketingOptimizationAgent(safe_settings)
    reports, warnings = agent.run_batch(
        requests_csv=csv_path,
        db_path=db_path,
        output_csv=opt_settings.output_csv_path,
        data_source_label="superweb_tool_bridge",
    )
    return {
        "status": "COMPLETED",
        "processed_cases": len(reports),
        "output_csv": str(opt_settings.output_csv_path),
        "warnings": warnings,
        "deterministic_authority_preserved": True,
    }
