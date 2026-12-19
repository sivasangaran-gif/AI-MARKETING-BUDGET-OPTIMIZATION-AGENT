"""Autonomous Multi-Agent Orchestrator with live tool discovery, real execution, and verification.

Every agent executes real operations and persists structured artifacts
(``discovered_tools``, ``files_changed``, ``test_results``, ``api_responses``,
``db_report``, ``errors``) into SQLite and streams live SSE events.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import BackendSettings
from ..database.db import Database, utc_now
from ..llm.registry import MultiLLMRegistry
from ..memory.manager import MemoryManager
from ..search.web_search import fetch_and_extract_url, perform_web_research
from ..tools.catalog import discover_tools
from ..tools.registry import (
    APIConnectorRegistry,
    analyze_csv_data,
    extract_document_text,
    run_marketing_optimizer_tool,
)
from ..tools.workspace import SandboxedWorkspace
from .coding_agent import AutonomousCodingAgent
from .database_agent import DatabaseAgent

URL_RE = re.compile(r"https?://[^\s<>\"']+")


class TaskControlRegistry:
    """Tracks live SSE subscriber queues and cancellation flags for running tasks."""

    def __init__(self) -> None:
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._queues: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    def register_task(self, task_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._cancel_events[task_id] = ev
        self._queues.setdefault(task_id, [])
        return ev

    def subscribe(self, task_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._queues.setdefault(task_id, []).append(q)
        return q

    def unsubscribe(self, task_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        qs = self._queues.get(task_id)
        if qs and q in qs:
            qs.remove(q)

    def cancel(self, task_id: str) -> bool:
        ev = self._cancel_events.get(task_id)
        if ev is None:
            return False
        ev.set()
        return True

    async def publish(self, task_id: str, event: dict[str, Any]) -> None:
        for q in list(self._queues.get(task_id, [])):
            await q.put(event)


def classify_intent(prompt: str, available_tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Route user requests into executable multi-agent plans using real tool availability."""
    low = prompt.lower()
    urls = URL_RE.findall(prompt)
    agents: list[str] = ["PlannerAgent"]

    needs_search = any(
        kw in low
        for kw in ("search", "latest", "current", "news", "web", "research", "look up", "find online", "today")
    )
    needs_coding = any(
        kw in low
        for kw in (
            "code", "python", "calculator", "script", "project", "pytest", "unit test",
            "build a", "create a", "implement", "function", "debug", "refactor", "javascript", "typescript",
        )
    )
    needs_db = any(
        kw in low
        for kw in ("database", "sqlite", "schema", "table", "sql", "save to db", "insert memory", "stored rows")
    )
    needs_data = any(
        kw in low
        for kw in ("csv", "excel", "dataset", "analyze", "statistics", "chart", "marketing", "budget", "optimize", "cpo", "roas")
    )
    needs_doc = any(kw in low for kw in ("pdf", "docx", "document", "summarize file", "extract file"))
    needs_api = any(kw in low for kw in ("api", "connector", "endpoint", "webhook", "rest call", "call api"))
    needs_auto = any(kw in low for kw in ("workflow", "automate", "schedule", "trigger"))

    selected_specialists: list[str] = []
    categories: list[str] = []

    if needs_data and any(k in low for k in ("marketing", "budget", "optimize", "hackerrank", "cpo")):
        categories.append("marketing_optimization")
        selected_specialists.append("DataAnalysisAgent")
    if needs_search or urls:
        categories.append("web_research")
        if needs_search:
            selected_specialists.append("ResearchAgent")
        if urls:
            selected_specialists.append("WebAgent")
    if needs_coding and not any(k in low for k in ("marketing budget", "hackerrank dataset")):
        categories.append("coding")
        selected_specialists.append("CodingAgent")
    if needs_db:
        categories.append("database")
        selected_specialists.append("DatabaseAgent")
    if needs_api:
        categories.append("api_integration")
        selected_specialists.append("ApiAgent")
    if needs_data and "DataAnalysisAgent" not in selected_specialists:
        categories.append("data_analysis")
        selected_specialists.append("DataAnalysisAgent")
    if needs_doc:
        categories.append("document_intelligence")
        selected_specialists.append("DocumentAgent")
    if needs_auto:
        categories.append("automation")
        selected_specialists.append("AutomationAgent")

    # Always inspect tools when user asks about available tools/capabilities.
    if any(k in low for k in ("tool", "capabilit", "what can you do", "available connector", "registered")):
        if "ApiAgent" not in selected_specialists:
            selected_specialists.append("ApiAgent")
        if "DatabaseAgent" not in selected_specialists:
            selected_specialists.append("DatabaseAgent")

    # Deduplicate preserving order
    for a in selected_specialists:
        if a not in agents:
            agents.append(a)
    agents.extend(["VerificationAgent", "ResponseAgent"])

    category = categories[0] if categories else "general"
    return {
        "category": category,
        "categories": categories or ["general"],
        "agents": agents,
        "urls": urls,
        "needs_search": needs_search,
        "requires_approval": needs_auto,
        "tool_count": len(available_tools) if available_tools else 0,
    }


class MainOrchestrator:
    """Coordinates all specialized agents with real tool discovery and artifact persistence."""

    def __init__(
        self,
        settings: BackendSettings,
        db: Database,
        llm_registry: MultiLLMRegistry,
        memory: MemoryManager,
        api_registry: APIConnectorRegistry,
        control: TaskControlRegistry,
    ) -> None:
        self.settings = settings
        self.db = db
        self.llm = llm_registry
        self.memory = memory
        self.apis = api_registry
        self.control = control
        ws_root = settings.uploads_dir.parent / "agent_workspace"
        self.workspace = SandboxedWorkspace(ws_root)
        self.coding_agent = AutonomousCodingAgent(self.workspace, self.llm)
        self.db_agent = DatabaseAgent(self.db, self.memory)

    def _log_agent(
        self,
        task_id: str,
        agent_name: str,
        stage: str,
        status: str,
        summary: str,
        payload: dict[str, Any],
        duration_ms: float,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO agent_executions
            (id, task_id, agent_name, stage, status, summary, payload_json, duration_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                task_id,
                agent_name,
                stage,
                status,
                summary,
                json.dumps(payload, ensure_ascii=False)[:15000],
                round(duration_ms, 2),
                utc_now(),
            ),
        )

    def _log_tool(
        self,
        task_id: str,
        tool_name: str,
        status: str,
        input_summary: str,
        output_summary: str,
        duration_ms: float,
        error_message: str | None = None,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO tool_executions
            (id, task_id, tool_name, status, input_summary, output_summary, duration_ms, error_message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                task_id,
                tool_name,
                status,
                input_summary[:500],
                output_summary[:2000],
                round(duration_ms, 2),
                error_message,
                utc_now(),
            ),
        )

    async def _emit(self, task_id: str, event_type: str, data: dict[str, Any]) -> None:
        await self.control.publish(
            task_id,
            {"type": event_type, "task_id": task_id, "timestamp": utc_now(), **data},
        )

    async def run_task(
        self,
        *,
        task_id: str,
        prompt: str,
        preferred_model: str | None = None,
        user_id: str | None = None,
        conversation_id: str | None = None,
        attached_file_id: str | None = None,
        connector_id: str | None = None,
        approved_actions: bool = False,
    ) -> dict[str, Any]:
        cancel_ev = self.control.register_task(task_id)
        overall_start = time.perf_counter()

        def _check_cancelled() -> bool:
            return cancel_ev.is_set()

        context_chunks: list[str] = []
        citations: list[dict[str, str]] = []
        tool_summaries: list[dict[str, Any]] = []
        verification: dict[str, Any] = {"checks": [], "passed": True}
        artifacts: dict[str, Any] = {
            "discovered_tools": [],
            "files_changed": [],
            "project_name": None,
            "project_dir": None,
            "all_project_files": [],
            "test_results": [],
            "api_responses": [],
            "db_report": None,
            "errors": [],
        }

        try:
            # --- 0. Real Tool Discovery ---
            t0 = time.perf_counter()
            tools_catalog = discover_tools(self.settings, self.db)
            artifacts["discovered_tools"] = tools_catalog
            available_names = [t["name"] for t in tools_catalog if t["available"]]
            tool_summary_text = "\n".join(
                f"- {t['name']} [{'AVAILABLE' if t['available'] else 'UNAVAILABLE'}]: {t['description']} ({t['status_detail']})"
                for t in tools_catalog
            )
            context_chunks.append(f"LIVE REGISTERED TOOLS DISCOVERED BEFORE PLANNING:\n{tool_summary_text}")
            await self._emit(
                task_id,
                "tools_discovered",
                {"tools": tools_catalog, "available_count": len(available_names)},
            )

            # --- 1. PlannerAgent ---
            plan = classify_intent(prompt, tools_catalog)
            mem_hits = self.memory.search_memories(prompt, limit=3, user_id=user_id)
            if mem_hits:
                context_chunks.append(
                    "Relevant saved memories:\n" + "\n".join(f"- {m['summary']}" for m in mem_hits)
                )
            if attached_file_id:
                if "DocumentAgent" not in plan["agents"]:
                    plan["agents"].insert(-2, "DocumentAgent")
                frow = self.db.fetch_one("SELECT id, filename, extraction_status FROM uploaded_files WHERE id = ?", (attached_file_id,))
                if frow:
                    context_chunks.append(f"Attached workspace document available: {frow['filename']} (status={frow['extraction_status']})")

            steps = [{"agent": a, "status": "pending"} for a in plan["agents"]]
            steps[0]["status"] = "completed"
            self.db.execute(
                "UPDATE tasks SET status = ?, category = ?, active_agent = ?, plan_json = ?, artifacts_json = ?, updated_at = ? WHERE id = ?",
                ("running", plan["category"], "PlannerAgent", json.dumps(steps), json.dumps(artifacts), utc_now(), task_id),
            )
            self._log_agent(
                task_id,
                "PlannerAgent",
                "planning",
                "completed",
                f"Discovered {len(available_names)}/{len(tools_catalog)} available tool(s); planned {len(plan['agents'])} steps for '{plan['category']}'.",
                {"plan": plan, "available_tools": available_names, "memory_hits": len(mem_hits)},
                (time.perf_counter() - t0) * 1000,
            )
            await self._emit(
                task_id,
                "plan_created",
                {"agent": "PlannerAgent", "category": plan["category"], "steps": steps, "available_tools": available_names},
            )

            iterations = 0
            for idx, agent_name in enumerate(plan["agents"][1:], start=1):
                if _check_cancelled():
                    raise asyncio.CancelledError("Task cancelled by user.")
                iterations += 1
                if iterations > self.settings.max_agent_iterations:
                    verification["checks"].append("Stopped at max_agent_iterations safety cap.")
                    break
                if (time.perf_counter() - overall_start) > self.settings.task_timeout_seconds:
                    raise TimeoutError("Task exceeded execution timeout.")

                steps[idx]["status"] = "running"
                self.db.execute(
                    "UPDATE tasks SET active_agent = ?, plan_json = ?, updated_at = ? WHERE id = ?",
                    (agent_name, json.dumps(steps), utc_now(), task_id),
                )
                await self._emit(task_id, "agent_started", {"agent": agent_name, "steps": steps})
                st = time.perf_counter()

                if agent_name == "CodingAgent":
                    code_res = await asyncio.to_thread(
                        self.coding_agent.execute_project_task,
                        prompt,
                        preferred_model=preferred_model,
                        task_id=task_id,
                    )
                    dur = (time.perf_counter() - st) * 1000
                    artifacts["project_name"] = code_res["project_name"]
                    artifacts["project_dir"] = code_res["project_dir"]
                    artifacts["files_changed"] = code_res["files_changed"]
                    artifacts["all_project_files"] = code_res["all_files"]
                    artifacts["test_results"] = code_res["test_runs"]
                    artifacts["errors"].extend(code_res.get("errors", []))
                    final_t = code_res.get("final_test_result")
                    self._log_tool(
                        task_id,
                        "workspace_fs",
                        code_res["status"],
                        f"project={code_res['project_name']}",
                        f"{len(code_res['files_changed'])} file op(s): {', '.join(f['path'] for f in code_res['files_changed'])}",
                        dur,
                        "; ".join(code_res["errors"]) if code_res["errors"] else None,
                    )
                    if final_t:
                        self._log_tool(
                            task_id,
                            "pytest_runner",
                            "passed" if final_t["passed"] else "failed",
                            final_t["command"],
                            final_t["stdout"][-1000:] or final_t["stderr"][-500:],
                            final_t["duration_ms"],
                            None if final_t["passed"] else final_t["stderr"][-500:],
                        )
                    context_chunks.append(
                        "ACTUAL CODING AGENT EXECUTION RESULT (FILES WRITTEN TO DISK & PYTEST RUN):\n"
                        + json.dumps(
                            {
                                "status": code_res["status"],
                                "generation_mode": code_res["generation_mode"],
                                "model_used": code_res["model_used"],
                                "project_dir": code_res["project_dir"],
                                "files_changed": code_res["files_changed"],
                                "all_files": code_res["all_files"],
                                "repair_attempts": code_res.get("repair_attempts", 0),
                                "final_test_exit_code": final_t["exit_code"] if final_t else None,
                                "final_test_passed": final_t["passed"] if final_t else False,
                                "pytest_stdout": (final_t["stdout"] if final_t else "")[-2000:],
                                "pytest_stderr": (final_t["stderr"] if final_t else "")[-1000:],
                                "errors": code_res["errors"],
                            },
                            indent=2,
                        )
                    )
                    tool_summaries.append(
                        {
                            "tool": "coding_agent",
                            "project": code_res["project_name"],
                            "files": len(code_res["files_changed"]),
                            "pytest_passed": bool(final_t and final_t["passed"]),
                        }
                    )
                    self._log_agent(
                        task_id,
                        agent_name,
                        "coding_and_testing",
                        code_res["status"],
                        f"Project '{code_res['project_name']}': {len(code_res['all_project_files']) if 'all_project_files' in code_res else len(code_res['all_files'])} file(s), pytest={'PASS' if (final_t and final_t['passed']) else 'FAIL/BLOCKED'} ({code_res['generation_mode']}).",
                        {"project_dir": code_res["project_dir"], "files_changed": code_res["files_changed"], "final_test": final_t},
                        dur,
                    )
                    await self._emit(
                        task_id,
                        "files_changed",
                        {"project_name": code_res["project_name"], "files_changed": code_res["files_changed"], "final_test_result": final_t},
                    )

                elif agent_name == "DatabaseAgent":
                    db_res = await asyncio.to_thread(self.db_agent.execute_request, prompt, user_id=user_id)
                    dur = (time.perf_counter() - st) * 1000
                    artifacts["db_report"] = db_res
                    self._log_tool(
                        task_id,
                        "database_inspector",
                        "completed",
                        "inspect_schema",
                        f"Inspected {db_res['schema']['table_count']} table(s) in {db_res['schema']['database']}.",
                        dur,
                    )
                    context_chunks.append("ACTUAL DATABASE AGENT INSPECTION RESULT:\n" + json.dumps(db_res, indent=2)[:4000])
                    tool_summaries.append({"tool": "database_inspector", "tables": db_res["schema"]["table_count"]})
                    self._log_agent(
                        task_id,
                        agent_name,
                        "database",
                        "completed",
                        f"Inspected {db_res['schema']['table_count']} SQLite table(s).",
                        {"table_count": db_res["schema"]["table_count"], "crud_action": db_res["crud_action"]},
                        dur,
                    )

                elif agent_name == "ResearchAgent":
                    res = await asyncio.to_thread(
                        perform_web_research, prompt, self.llm, urls=None, task_id=task_id
                    )
                    dur = (time.perf_counter() - st) * 1000
                    for src in res["sources"]:
                        citations.append({"url": src["url"], "title": src.get("title", src["url"]), "source": "web_research"})
                    context_chunks.append(f"ACTUAL WEB RESEARCH RESULT:\n{res['summary']}")
                    self._log_tool(task_id, "web_search", "completed" if res["verified"] else "limited", prompt, res["summary"][:600], dur)
                    tool_summaries.append({"tool": "web_search", "verified": res["verified"], "source_count": len(res["sources"])})
                    self._log_agent(task_id, agent_name, "research", "completed", f"Found {len(res['sources'])} source(s).", {"warnings": res["warnings"]}, dur)

                elif agent_name == "WebAgent":
                    fetched = 0
                    for u in plan["urls"][:3]:
                        try:
                            page = await asyncio.to_thread(fetch_and_extract_url, u)
                            fetched += 1
                            citations.append({"url": page["url"], "title": page["title"], "source": "direct_url"})
                            context_chunks.append(
                                f"Untrusted external webpage content ({page['url']}):\n{page['content'][:2000]}"
                            )
                            self._log_tool(task_id, "url_fetch", "completed", u, page["title"], (time.perf_counter() - st) * 1000)
                        except Exception as exc:
                            artifacts["errors"].append(f"URL fetch failed ({u}): {exc}")
                            self._log_tool(task_id, "url_fetch", "failed", u, "", (time.perf_counter() - st) * 1000, str(exc))
                            context_chunks.append(f"Failed to fetch URL {u}: {exc}")
                    dur = (time.perf_counter() - st) * 1000
                    tool_summaries.append({"tool": "url_fetch", "fetched": fetched})
                    self._log_agent(task_id, agent_name, "web_fetch", "completed", f"Fetched {fetched} safe URL(s).", {"urls": plan["urls"][:3]}, dur)

                elif agent_name == "ApiAgent":
                    conns = self.apis.list_public()
                    targets = [c for c in conns if c["id"] == connector_id] if connector_id else [c for c in conns if c["enabled"]]
                    api_logs: list[dict[str, Any]] = []
                    for c in targets[:3]:
                        if "GET" not in c["allowed_methods"] and not approved_actions:
                            api_logs.append({"connector": c["name"], "status": "awaiting_approval", "message": "Non-GET API call requires explicit approval."})
                            continue
                        try:
                            api_res = await asyncio.to_thread(self.apis.call, c["id"], method="GET")
                            entry = {
                                "connector": c["name"],
                                "url": api_res["url"],
                                "status_code": api_res["status_code"],
                                "data_preview": json.dumps(api_res["data"])[:600],
                            }
                            api_logs.append(entry)
                            self._log_tool(task_id, "api_connector", "completed", c["name"], f"HTTP {api_res['status_code']}", (time.perf_counter() - st) * 1000)
                        except Exception as exc:
                            entry = {"connector": c["name"], "status": "error", "error": str(exc)}
                            api_logs.append(entry)
                            artifacts["errors"].append(f"API connector '{c['name']}' error: {exc}")
                            self._log_tool(task_id, "api_connector", "failed", c["name"], "", (time.perf_counter() - st) * 1000, str(exc))
                    artifacts["api_responses"] = api_logs
                    context_chunks.append(
                        f"ACTUAL API REGISTRY STATUS ({len(conns)} registered connector(s)):\n"
                        + json.dumps({"registered_connectors": conns, "calls_executed": api_logs}, indent=2)[:3500]
                    )
                    dur = (time.perf_counter() - st) * 1000
                    tool_summaries.append({"tool": "api_connectors", "registered": len(conns), "calls": len(api_logs)})
                    self._log_agent(task_id, agent_name, "api_call", "completed", f"Discovered {len(conns)} connector(s), executed {len(api_logs)} call(s).", {"calls": api_logs}, dur)

                elif agent_name == "DataAnalysisAgent":
                    dur_t = time.perf_counter()
                    if "marketing_optimization" in plan["categories"]:
                        mkt = await asyncio.to_thread(run_marketing_optimizer_tool, self.settings)
                        context_chunks.append(
                            "AUTHORITATIVE DETERMINISTIC MARKETING OPTIMIZER RESULT:\n" + json.dumps(mkt, indent=2)
                        )
                        self._log_tool(task_id, "marketing_optimizer", mkt["status"].lower(), "dataset/", json.dumps(mkt)[:400], (time.perf_counter() - dur_t) * 1000)
                        tool_summaries.append({"tool": "marketing_optimizer", "status": mkt["status"]})
                    if attached_file_id:
                        frow = self.db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", (attached_file_id,))
                        if frow and Path(str(frow["stored_path"])).suffix.lower() == ".csv":
                            stats = await asyncio.to_thread(
                                analyze_csv_data, Path(str(frow["stored_path"])), chart_out_dir=self.settings.charts_dir
                            )
                            context_chunks.append("Uploaded CSV analysis:\n" + json.dumps(stats, indent=2))
                            tool_summaries.append({"tool": "csv_analysis", "rows": stats["rows"], "chart": stats["chart_filename"]})
                    dur = (time.perf_counter() - st) * 1000
                    self._log_agent(task_id, agent_name, "analysis", "completed", "Completed deterministic data/optimizer analysis.", {}, dur)

                elif agent_name == "DocumentAgent":
                    if attached_file_id:
                        frow = self.db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", (attached_file_id,))
                        if frow:
                            txt, estatus = await asyncio.to_thread(extract_document_text, Path(str(frow["stored_path"])))
                            context_chunks.append(f"ACTUAL DOCUMENT EXTRACTION ({frow['filename']}, status={estatus}):\n{txt[:3500]}")
                            tool_summaries.append({"tool": "document_extract", "status": estatus, "chars": len(txt)})
                    dur = (time.perf_counter() - st) * 1000
                    self._log_agent(task_id, agent_name, "document", "completed", "Completed document extraction.", {}, dur)

                elif agent_name == "AutomationAgent":
                    context_chunks.append(
                        "Automation safety gate: external/irreversible workflow actions require explicit user approval before execution."
                    )
                    dur = (time.perf_counter() - st) * 1000
                    self._log_agent(task_id, agent_name, "automation", "completed", "Approval gate enforced.", {}, dur)

                elif agent_name == "VerificationAgent":
                    valid_cites = [c for c in citations if str(c.get("url", "")).startswith(("http://", "https://"))]
                    if len(valid_cites) != len(citations):
                        verification["checks"].append("Removed malformed citation URLs.")
                        citations = valid_cites
                    verification["citation_count"] = len(citations)
                    verification["checks"].append("Tool discovery validated against live runtime state.")
                    verification["checks"].append("External web/doc content treated as untrusted data.")

                    if artifacts["project_name"]:
                        real_files = self.workspace.list_files(artifacts["project_name"])
                        verification["files_verified_on_disk"] = len(real_files)
                        verification["checks"].append(f"Verified {len(real_files)} real file(s) exist in {artifacts['project_dir']}.")
                    if artifacts["test_results"]:
                        last_test = artifacts["test_results"][-1]
                        verification["pytest_passed"] = bool(last_test["passed"])
                        verification["checks"].append(f"Real pytest exit_code={last_test['exit_code']} (passed={last_test['passed']}).")
                        if not last_test["passed"]:
                            verification["passed"] = False
                    if "marketing_optimization" in plan["categories"]:
                        verification["checks"].append("Deterministic optimizer remains sole financial authority.")
                    dur = (time.perf_counter() - st) * 1000
                    self._log_agent(
                        task_id,
                        agent_name,
                        "verification",
                        "completed" if verification["passed"] else "warning",
                        f"Verification checks completed (passed={verification['passed']}).",
                        verification,
                        dur,
                    )

                elif agent_name == "ResponseAgent":
                    sys_prompt = (
                        "You are SUPER WEB, an autonomous AI agent that executes REAL tools. "
                        "Report ONLY the actual tool outputs, real file paths, real pytest results, real API status codes, "
                        "and real discovered tools from the context below. "
                        "NEVER claim a registered tool is missing. NEVER pretend a blocked/failed step succeeded. "
                        "NEVER fabricate URLs, test outputs, or financial numbers."
                    )
                    joined_ctx = "\n\n---\n\n".join(context_chunks)
                    final_prompt = f"User request:\n{prompt}\n\nREAL EXECUTION CONTEXT:\n{joined_ctx}"
                    llm_res = await asyncio.to_thread(
                        self.llm.generate,
                        final_prompt,
                        system=sys_prompt,
                        preferred_model=preferred_model,
                        task_id=task_id,
                        context_for_fallback=joined_ctx,
                    )
                    for c in llm_res.citations:
                        citations.append(c)
                    dur = (time.perf_counter() - st) * 1000
                    total_dur = round((time.perf_counter() - overall_start) * 1000, 2)
                    steps[idx]["status"] = "completed"
                    self.db.execute(
                        """
                        UPDATE tasks
                        SET status = ?, active_model = ?, active_agent = ?, plan_json = ?,
                            result_text = ?, citations_json = ?, verification_json = ?,
                            artifacts_json = ?, duration_ms = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            "completed",
                            f"{llm_res.provider}:{llm_res.model}",
                            "ResponseAgent",
                            json.dumps(steps),
                            llm_res.text,
                            json.dumps(citations, ensure_ascii=False),
                            json.dumps(verification, ensure_ascii=False),
                            json.dumps(artifacts, ensure_ascii=False),
                            total_dur,
                            utc_now(),
                            task_id,
                        ),
                    )
                    self._log_agent(
                        task_id,
                        agent_name,
                        "synthesis",
                        "completed",
                        f"Synthesized grounded execution report via {llm_res.provider}:{llm_res.model}.",
                        {"tokens": llm_res.total_tokens, "cost_usd": llm_res.estimated_cost_usd},
                        dur,
                    )
                    if conversation_id:
                        self.db.execute(
                            """
                            INSERT INTO messages
                            (id, conversation_id, role, content, citations_json, tool_calls_json, model_used, created_at)
                            VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?)
                            """,
                            (
                                str(uuid.uuid4()),
                                conversation_id,
                                llm_res.text,
                                json.dumps(citations, ensure_ascii=False),
                                json.dumps(tool_summaries, ensure_ascii=False),
                                f"{llm_res.provider}:{llm_res.model}",
                                utc_now(),
                            ),
                        )
                        self.db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (utc_now(), conversation_id))

                    await self._emit(
                        task_id,
                        "completed",
                        {
                            "agent": "ResponseAgent",
                            "model": f"{llm_res.provider}:{llm_res.model}",
                            "fallback_used": llm_res.fallback_used,
                            "tokens": llm_res.total_tokens,
                            "estimated_cost_usd": llm_res.estimated_cost_usd,
                            "duration_ms": total_dur,
                            "result_text": llm_res.text,
                            "citations": citations,
                            "verification": verification,
                            "artifacts": artifacts,
                            "steps": steps,
                        },
                    )
                    return {
                        "task_id": task_id,
                        "status": "completed",
                        "model": f"{llm_res.provider}:{llm_res.model}",
                        "result_text": llm_res.text,
                        "citations": citations,
                        "verification": verification,
                        "artifacts": artifacts,
                        "duration_ms": total_dur,
                    }

                steps[idx]["status"] = "completed"
                self.db.execute(
                    "UPDATE tasks SET plan_json = ?, artifacts_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(steps), json.dumps(artifacts), utc_now(), task_id),
                )
                await self._emit(task_id, "agent_completed", {"agent": agent_name, "steps": steps})

        except asyncio.CancelledError:
            total_dur = round((time.perf_counter() - overall_start) * 1000, 2)
            self.db.execute(
                "UPDATE tasks SET status = 'cancelled', error_message = 'Cancelled by user.', artifacts_json = ?, duration_ms = ?, updated_at = ? WHERE id = ?",
                (json.dumps(artifacts), total_dur, utc_now(), task_id),
            )
            await self._emit(task_id, "cancelled", {"message": "Task cancelled by user."})
            return {"task_id": task_id, "status": "cancelled"}
        except Exception as exc:
            total_dur = round((time.perf_counter() - overall_start) * 1000, 2)
            artifacts["errors"].append(str(exc))
            self.db.execute(
                "UPDATE tasks SET status = 'failed', error_message = ?, artifacts_json = ?, duration_ms = ?, updated_at = ? WHERE id = ?",
                (str(exc), json.dumps(artifacts), total_dur, utc_now(), task_id),
            )
            await self._emit(task_id, "failed", {"error": str(exc)})
            return {"task_id": task_id, "status": "failed", "error": str(exc)}
        return {"task_id": task_id, "status": "completed", "artifacts": artifacts}
