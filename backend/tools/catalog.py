"""Dynamic live tool discovery catalog for SUPER WEB.

Checks real runtime availability before planning so agents never falsely claim
that available tools are missing or unavailable tools exist.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ..config import BackendSettings
from ..database.db import Database


def discover_tools(settings: BackendSettings, db: Database) -> list[dict[str, Any]]:
    """Return every registered SUPER WEB tool with live availability status."""
    connectors = db.fetch_all("SELECT id, name, enabled FROM api_connectors")
    enabled_connectors = [c for c in connectors if c["enabled"]]
    files_count = int((db.fetch_one("SELECT COUNT(*) AS n FROM uploaded_files") or {}).get("n") or 0)
    memory_count = int((db.fetch_one("SELECT COUNT(*) AS n FROM memory_records") or {}).get("n") or 0)

    dataset_dir = settings.project_root / "dataset"
    has_csv = bool(list(dataset_dir.glob("*.csv"))) if dataset_dir.is_dir() else False
    has_db = bool(
        list(dataset_dir.glob("*.sqlite"))
        + list(dataset_dir.glob("*.sqlite3"))
        + list(dataset_dir.glob("*.db"))
    ) if dataset_dir.is_dir() else False

    pytest_available = importlib.util.find_spec("pytest") is not None
    workspace_root = settings.project_root / "data" / "agent_workspace"
    existing_projects = (
        sorted(p.name for p in workspace_root.iterdir() if p.is_dir())
        if workspace_root.is_dir()
        else []
    )

    return [
        {
            "name": "workspace_fs",
            "category": "coding",
            "description": "Create directories, read, write, and list project files strictly inside the sandboxed data/agent_workspace/ directory.",
            "permission": "sandbox_read_write",
            "requires_approval": False,
            "available": True,
            "status_detail": f"Ready. Root={workspace_root.name}/ ({len(existing_projects)} project(s): {', '.join(existing_projects[:6]) or 'none'}).",
        },
        {
            "name": "pytest_runner",
            "category": "verification",
            "description": "Execute pytest inside a sandboxed project directory (shell=False, stripped env, timeout-enforced) and capture real stdout/stderr/exit code.",
            "permission": "sandbox_test_exec",
            "requires_approval": False,
            "available": pytest_available,
            "status_detail": "pytest module available in Python environment." if pytest_available else "pytest not installed.",
        },
        {
            "name": "web_search",
            "category": "research",
            "description": "Run grounded web searches via Google Gemini Search grounding and return real attributed citations.",
            "permission": "external_read",
            "requires_approval": False,
            "available": bool(settings.gemini_api_key),
            "status_detail": f"Configured via Gemini ({settings.gemini_model})." if settings.gemini_api_key else "Unavailable: GEMINI_API_KEY not configured.",
        },
        {
            "name": "url_fetch",
            "category": "research",
            "description": "Safely fetch and parse public HTTP(S) web pages with SSRF blocking, redirect re-validation, and HTML extraction.",
            "permission": "external_read",
            "requires_approval": False,
            "available": True,
            "status_detail": "Ready (private/loopback/metadata IPs blocked).",
        },
        {
            "name": "api_connectors",
            "category": "api",
            "description": "Discover and invoke registered external REST API connectors (GET permitted automatically; POST requires explicit approval).",
            "permission": "registered_api_read",
            "requires_approval": False,
            "available": len(enabled_connectors) > 0,
            "status_detail": (
                f"{len(enabled_connectors)} enabled connector(s): {', '.join(str(c['name']) for c in enabled_connectors[:6])}"
                if enabled_connectors
                else "0 enabled connectors registered in API Registry."
            ),
        },
        {
            "name": "database_inspector",
            "category": "database",
            "description": "Inspect SQLite schemas/row counts read-only and perform permitted CRUD on approved memory_records table.",
            "permission": "db_inspect_and_memory_crud",
            "requires_approval": False,
            "available": settings.db_path.is_file(),
            "status_detail": f"Connected to {settings.db_path.name} ({memory_count} memory record(s))." if settings.db_path.is_file() else "Database file missing.",
        },
        {
            "name": "memory_store",
            "category": "memory",
            "description": "Save, search (TF-IDF cosine similarity), update, and delete long-term approved memory records.",
            "permission": "memory_read_write",
            "requires_approval": False,
            "available": True,
            "status_detail": f"{memory_count} stored memory record(s).",
        },
        {
            "name": "document_extractor",
            "category": "documents",
            "description": "Extract text and metadata from uploaded PDF, DOCX, TXT, MD, CSV, XLSX, JSON, and image files.",
            "permission": "uploads_read",
            "requires_approval": False,
            "available": True,
            "status_detail": f"{files_count} uploaded file(s) currently stored.",
        },
        {
            "name": "csv_analyzer",
            "category": "data",
            "description": "Compute real descriptive statistics and render Matplotlib distribution charts for uploaded CSV datasets.",
            "permission": "uploads_read_chart_write",
            "requires_approval": False,
            "available": True,
            "status_detail": f"Ready ({files_count} uploaded file(s) available).",
        },
        {
            "name": "marketing_optimizer",
            "category": "domain",
            "description": "Execute the authoritative deterministic Marketing Budget Optimization Agent (greedy + exact bundle solver, A/B stats, SQLite audit).",
            "permission": "deterministic_read_write_output",
            "requires_approval": False,
            "available": has_csv and has_db,
            "status_detail": (
                "Ready (dataset CSV and SQLite DB found)."
                if (has_csv and has_db)
                else "BLOCKED: dataset/ is missing source CSV and/or SQLite DB."
            ),
        },
    ]
