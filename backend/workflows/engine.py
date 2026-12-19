"""Workflow automation engine with explicit user approval for sensitive actions."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from ..database.db import Database, utc_now


class WorkflowEngine:
    """Manages sequential/conditional workflows with mandatory approval gates."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        *,
        name: str,
        description: str = "",
        trigger_type: str = "manual",
        schedule_cron: str | None = None,
        requires_approval: bool = True,
        steps: list[dict[str, Any]] | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        wid = str(uuid.uuid4())
        now = utc_now()
        self.db.execute(
            """
            INSERT INTO workflows
            (id, user_id, name, description, trigger_type, schedule_cron, requires_approval, steps_json, enabled, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                wid,
                user_id,
                name.strip(),
                description.strip(),
                trigger_type,
                schedule_cron,
                1 if requires_approval else 0,
                json.dumps(steps or [], ensure_ascii=False),
                now,
                now,
            ),
        )
        return self.get(wid) or {}

    def get(self, workflow_id: str) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            return None
        row["steps"] = json.loads(row.pop("steps_json", "[]"))
        row["requires_approval"] = bool(row["requires_approval"])
        row["enabled"] = bool(row["enabled"])
        return row

    def list_all(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM workflows ORDER BY updated_at DESC")
        for r in rows:
            r["steps"] = json.loads(r.pop("steps_json", "[]"))
            r["requires_approval"] = bool(r["requires_approval"])
            r["enabled"] = bool(r["enabled"])
        return rows

    def delete(self, workflow_id: str) -> bool:
        if self.get(workflow_id) is None:
            return False
        self.db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        return True

    def execute(self, workflow_id: str, *, approved: bool = False, approved_by: str | None = None) -> dict[str, Any]:
        wf = self.get(workflow_id)
        if wf is None:
            raise ValueError("Workflow not found.")
        exec_id = str(uuid.uuid4())
        start = time.perf_counter()

        if wf["requires_approval"] and not approved:
            log = [{"step": "approval_gate", "status": "awaiting_approval", "message": "Explicit user approval required before execution."}]
            self.db.execute(
                """
                INSERT INTO workflow_executions (id, workflow_id, status, approved_by, log_json, duration_ms, created_at)
                VALUES (?, ?, 'awaiting_approval', NULL, ?, 0.0, ?)
                """,
                (exec_id, workflow_id, json.dumps(log), utc_now()),
            )
            return {"execution_id": exec_id, "workflow_id": workflow_id, "status": "awaiting_approval", "log": log}

        log_entries: list[dict[str, Any]] = []
        for idx, step in enumerate(wf["steps"], start=1):
            log_entries.append(
                {
                    "step_index": idx,
                    "agent": step.get("agent", "PlannerAgent"),
                    "action": step.get("action", "noop"),
                    "condition": step.get("condition"),
                    "status": "executed",
                }
            )
        dur = round((time.perf_counter() - start) * 1000, 2)
        self.db.execute(
            """
            INSERT INTO workflow_executions (id, workflow_id, status, approved_by, log_json, duration_ms, created_at)
            VALUES (?, ?, 'completed', ?, ?, ?, ?)
            """,
            (exec_id, workflow_id, approved_by or "explicit_user", json.dumps(log_entries), dur, utc_now()),
        )
        return {"execution_id": exec_id, "workflow_id": workflow_id, "status": "completed", "duration_ms": dur, "log": log_entries}

    def list_executions(self, workflow_id: str | None = None) -> list[dict[str, Any]]:
        if workflow_id:
            rows = self.db.fetch_all(
                "SELECT * FROM workflow_executions WHERE workflow_id = ? ORDER BY created_at DESC LIMIT 50",
                (workflow_id,),
            )
        else:
            rows = self.db.fetch_all("SELECT * FROM workflow_executions ORDER BY created_at DESC LIMIT 50")
        for r in rows:
            r["log"] = json.loads(r.pop("log_json", "[]"))
        return rows
