"""Real DatabaseAgent for read-only schema inspection and permitted memory CRUD."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..database.db import Database
from ..memory.manager import MemoryManager


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    posix = db_path.resolve().as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    uri = f"file:{quote(posix, safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


class DatabaseAgent:
    """Inspects live SQLite schemas and executes safe, verified CRUD on ``memory_records``."""

    def __init__(self, db: Database, memory: MemoryManager) -> None:
        self.db = db
        self.memory = memory

    def inspect_schema(self) -> dict[str, Any]:
        conn = _open_readonly(self.db.db_path)
        try:
            tables_cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            table_names = [str(r[0]) for r in tables_cur.fetchall()]
            details: list[dict[str, Any]] = []
            for t in table_names:
                q = t.replace('"', '""')
                cols = [
                    {"name": str(c[1]), "type": str(c[2]), "notnull": bool(c[3]), "pk": bool(c[5])}
                    for c in conn.execute(f'PRAGMA table_info("{q}")').fetchall()
                ]
                count = int(conn.execute(f'SELECT COUNT(*) FROM "{q}"').fetchone()[0])
                details.append({"table": t, "row_count": count, "columns": cols})
            return {
                "database": self.db.db_path.name,
                "table_count": len(details),
                "tables": details,
                "read_only_inspection": True,
            }
        finally:
            conn.close()

    def execute_request(self, prompt: str, *, user_id: str | None = None) -> dict[str, Any]:
        schema = self.inspect_schema()
        low = prompt.lower()
        crud_action: dict[str, Any] | None = None
        if any(k in low for k in ("save to db", "insert memory", "store note", "save memory", "remember")):
            saved = self.memory.save_memory(
                content=prompt,
                scope="project",
                category="database_agent_note",
                user_id=user_id,
                tags=["agent_saved"],
            )
            verified = self.memory.get_memory(str(saved["id"]))
            crud_action = {
                "operation": "INSERT",
                "table": "memory_records",
                "record_id": saved["id"],
                "persisted_verified": verified is not None,
            }
        return {
            "schema": schema,
            "crud_action": crud_action,
            "protected_tables_blocked_from_agent_writes": ["users", "sessions", "audit_logs", "api_connectors"],
        }
