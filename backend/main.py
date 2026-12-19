"""SUPER WEB FastAPI Backend Application.

Provides REST APIs, Server-Sent Events (SSE), WebSocket streaming, auth,
multi-LLM routing, grounded web research, SSRF-safe URL extraction, universal
API connector registry, memory management, file intelligence, workflows,
real SQLite-aggregated analytics, and deterministic marketing optimizer bridge.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .agents.orchestrator import MainOrchestrator, TaskControlRegistry
from .config import BackendSettings, get_backend_settings
from .database.db import Database, utc_now
from .llm.registry import MultiLLMRegistry
from .memory.manager import MemoryManager
from .search.web_search import fetch_and_extract_url, perform_web_research
from .security.auth import (
    authenticate_user,
    create_session,
    create_user,
    get_session_user,
    revoke_session,
)
from .security.rate_limit import SlidingWindowRateLimiter, validate_upload_file
from .security.ssrf import UnsafeURLError
from .tools.catalog import discover_tools
from .tools.registry import (
    APIConnectorRegistry,
    analyze_csv_data,
    extract_document_text,
    run_marketing_optimizer_tool,
)
from .tools.workspace import SandboxSecurityError
from .workflows.engine import WorkflowEngine


class RegisterBody(BaseModel):
    email: str
    display_name: str = ""
    password: str = Field(..., min_length=8)


class LoginBody(BaseModel):
    email: str
    password: str


class TaskCreateBody(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=8000)
    preferred_model: str | None = None
    conversation_id: str | None = None
    attached_file_id: str | None = None
    connector_id: str | None = None
    approved_actions: bool = False


class ResearchBody(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    urls: list[str] = Field(default_factory=list)


class URLFetchBody(BaseModel):
    url: str


class ConnectorBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    base_url: str
    auth_type: str = "none"
    auth_env_var: str | None = None
    allowed_methods: str = "GET"
    description: str = ""


class MemoryCreateBody(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)
    scope: str = "project"
    category: str = "knowledge"
    tags: list[str] = Field(default_factory=list)
    approved: bool = True


class MemoryUpdateBody(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)
    tags: list[str] | None = None


class WorkflowBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    trigger_type: str = "manual"
    schedule_cron: str | None = None
    requires_approval: bool = True
    steps: list[dict[str, Any]] = Field(default_factory=list)


class WorkflowRunBody(BaseModel):
    approved: bool = False


class AppState:
    def __init__(self, settings: BackendSettings | None = None) -> None:
        self.settings = settings or get_backend_settings()
        self.db = Database(self.settings.db_path)
        self.llm = MultiLLMRegistry(self.settings, self.db)
        self.memory = MemoryManager(self.db)
        self.apis = APIConnectorRegistry(self.db)
        self.workflows = WorkflowEngine(self.db)
        self.control = TaskControlRegistry()
        self.orchestrator = MainOrchestrator(
            self.settings, self.db, self.llm, self.memory, self.apis, self.control
        )
        self.limiter = SlidingWindowRateLimiter(max_requests=self.settings.rate_limit_per_min)


def create_app(settings: BackendSettings | None = None) -> FastAPI:
    state = AppState(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        state.settings.charts_dir.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(title="SUPER WEB AI Agent Platform", version="1.0.0", lifespan=lifespan)
    app.state.core = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=state.settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next: Any) -> Any:
        client_ip = request.client.host if request.client else "unknown"
        if not state.limiter.allow(client_ip):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded."})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def optional_user(authorization: str | None = Header(default=None)) -> dict[str, Any] | None:
        if not authorization or not authorization.lower().startswith("bearer "):
            return None
        token = authorization[7:].strip()
        return get_session_user(state.db, token)

    # --- Health & Models ---
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "SUPER WEB",
            "version": "1.0.0",
            "providers": {
                "gemini_configured": bool(state.settings.gemini_api_key),
                "openai_configured": bool(state.settings.openai_api_key),
                "ollama_host": state.settings.ollama_host,
                "openai_compat_configured": bool(state.settings.openai_compat_base_url),
            },
        }

    @app.get("/api/tools")
    def list_tools() -> dict[str, Any]:
        tools = discover_tools(state.settings, state.db)
        return {
            "tools": tools,
            "total": len(tools),
            "available_count": sum(1 for t in tools if t["available"]),
        }

    @app.get("/api/workspace")
    def list_workspace_projects() -> dict[str, Any]:
        return {"projects": state.orchestrator.workspace.list_projects()}

    @app.get("/api/workspace/{project}/files")
    def list_project_files(project: str) -> dict[str, Any]:
        try:
            return {"project": project, "files": state.orchestrator.workspace.list_files(project)}
        except SandboxSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/workspace/{project}/file")
    def read_project_file(project: str, path: str) -> dict[str, Any]:
        try:
            content = state.orchestrator.workspace.read_file(project, path)
            return {"project": project, "path": path, "content": content}
        except SandboxSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/models")
    def list_models() -> dict[str, Any]:
        return {"models": state.llm.list_models()}

    @app.post("/api/models/{provider}/health")
    def check_model_health(provider: str) -> dict[str, Any]:
        return state.llm.check_health(provider)

    # --- Auth ---
    @app.post("/api/auth/register")
    def register(body: RegisterBody) -> dict[str, Any]:
        try:
            user = create_user(
                state.db,
                email=body.email,
                display_name=body.display_name,
                password=body.password,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        token = create_session(state.db, user_id=user["id"], ttl_hours=state.settings.session_ttl_hours)
        state.db.log_audit(action="register", status="success", user_id=user["id"])
        return {"user": user, "token": token}

    @app.post("/api/auth/login")
    def login(body: LoginBody) -> dict[str, Any]:
        user = authenticate_user(state.db, email=body.email, password=body.password)
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        token = create_session(state.db, user_id=user["id"], ttl_hours=state.settings.session_ttl_hours)
        state.db.log_audit(action="login", status="success", user_id=user["id"])
        return {"user": user, "token": token}

    @app.post("/api/auth/logout")
    def logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
        if authorization and authorization.lower().startswith("bearer "):
            revoke_session(state.db, authorization[7:].strip())
        return {"status": "logged_out"}

    @app.get("/api/auth/me")
    def me(user: dict[str, Any] | None = Depends(optional_user)) -> dict[str, Any]:
        return {"authenticated": user is not None, "user": user}

    # --- Conversations & Tasks (Autonomous Agent Engine + Live SSE) ---
    @app.get("/api/conversations")
    def list_conversations() -> dict[str, Any]:
        rows = state.db.fetch_all("SELECT * FROM conversations ORDER BY updated_at DESC LIMIT 50")
        return {"conversations": rows}

    @app.get("/api/conversations/{conversation_id}/messages")
    def get_messages(conversation_id: str) -> dict[str, Any]:
        rows = state.db.fetch_all(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conversation_id,),
        )
        for r in rows:
            r["citations"] = json.loads(r.pop("citations_json", "[]"))
            r["tool_calls"] = json.loads(r.pop("tool_calls_json", "[]"))
        return {"messages": rows}

    @app.post("/api/tasks")
    async def create_task(
        body: TaskCreateBody,
        user: dict[str, Any] | None = Depends(optional_user),
    ) -> dict[str, Any]:
        task_id = str(uuid.uuid4())
        conv_id = body.conversation_id
        now = utc_now()
        user_id = user["id"] if user else None

        if not conv_id:
            conv_id = str(uuid.uuid4())
            state.db.execute(
                "INSERT INTO conversations (id, user_id, title, model_preference, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (conv_id, user_id, body.prompt[:60], body.preferred_model, now, now),
            )
        state.db.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
            (str(uuid.uuid4()), conv_id, body.prompt, now),
        )
        state.db.execute(
            """
            INSERT INTO tasks (id, user_id, conversation_id, prompt, status, active_agent, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'queued', 'PlannerAgent', ?, ?)
            """,
            (task_id, user_id, conv_id, body.prompt, now, now),
        )

        asyncio.create_task(
            state.orchestrator.run_task(
                task_id=task_id,
                prompt=body.prompt,
                preferred_model=body.preferred_model,
                user_id=user_id,
                conversation_id=conv_id,
                attached_file_id=body.attached_file_id,
                connector_id=body.connector_id,
                approved_actions=body.approved_actions,
            )
        )
        return {"task_id": task_id, "conversation_id": conv_id, "status": "queued"}

    @app.get("/api/tasks")
    def list_tasks() -> dict[str, Any]:
        rows = state.db.fetch_all("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 100")
        for r in rows:
            r["plan"] = json.loads(r.pop("plan_json", "[]"))
            r["citations"] = json.loads(r.pop("citations_json", "[]"))
            r["verification"] = json.loads(r.pop("verification_json", "{}"))
            r["artifacts"] = json.loads(r.pop("artifacts_json", "{}") or "{}")
        return {"tasks": rows}

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> dict[str, Any]:
        row = state.db.fetch_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Task not found.")
        row["plan"] = json.loads(row.pop("plan_json", "[]"))
        row["citations"] = json.loads(row.pop("citations_json", "[]"))
        row["verification"] = json.loads(row.pop("verification_json", "{}"))
        row["artifacts"] = json.loads(row.pop("artifacts_json", "{}") or "{}")
        agents = state.db.fetch_all(
            "SELECT * FROM agent_executions WHERE task_id = ? ORDER BY created_at ASC", (task_id,)
        )
        for a in agents:
            a["payload"] = json.loads(a.pop("payload_json", "{}"))
        tools = state.db.fetch_all(
            "SELECT * FROM tool_executions WHERE task_id = ? ORDER BY created_at ASC", (task_id,)
        )
        return {"task": row, "agent_executions": agents, "tool_executions": tools}

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel_task(task_id: str) -> dict[str, Any]:
        ok = state.control.cancel(task_id)
        return {"task_id": task_id, "cancel_requested": ok}

    @app.get("/api/tasks/{task_id}/stream")
    async def stream_task(task_id: str) -> StreamingResponse:
        q = state.control.subscribe(task_id)

        async def _events() -> AsyncIterator[str]:
            try:
                existing = state.db.fetch_one("SELECT status, result_text, active_agent FROM tasks WHERE id = ?", (task_id,))
                if existing and existing["status"] in {"completed", "failed", "cancelled"}:
                    payload = {"type": existing["status"], "task_id": task_id, "result_text": existing["result_text"]}
                    yield f"data: {json.dumps(payload)}\n\n"
                    return
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=20.0)
                        yield f"data: {json.dumps(ev)}\n\n"
                        if ev.get("type") in {"completed", "failed", "cancelled"}:
                            return
                    except asyncio.TimeoutError:
                        yield f"data: {json.dumps({'type': 'heartbeat', 'task_id': task_id})}\n\n"
            finally:
                state.control.unsubscribe(task_id, q)

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.websocket("/ws/tasks/{task_id}")
    async def ws_task(websocket: WebSocket, task_id: str) -> None:
        await websocket.accept()
        q = state.control.subscribe(task_id)
        try:
            while True:
                ev = await asyncio.wait_for(q.get(), timeout=25.0)
                await websocket.send_json(ev)
                if ev.get("type") in {"completed", "failed", "cancelled"}:
                    break
        except (WebSocketDisconnect, asyncio.TimeoutError):
            pass
        finally:
            state.control.unsubscribe(task_id, q)

    # --- Web Research ---
    @app.post("/api/research")
    def research(body: ResearchBody) -> dict[str, Any]:
        return perform_web_research(body.query, state.llm, urls=body.urls)

    @app.post("/api/research/fetch")
    def fetch_url(body: URLFetchBody) -> dict[str, Any]:
        try:
            return fetch_and_extract_url(body.url)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # --- API Connectors ---
    @app.get("/api/connectors")
    def list_connectors() -> dict[str, Any]:
        return {"connectors": state.apis.list_public()}

    @app.post("/api/connectors")
    def add_connector(body: ConnectorBody) -> dict[str, Any]:
        try:
            return {"connector": state.apis.register(**body.model_dump())}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/connectors/{connector_id}")
    def remove_connector(connector_id: str) -> dict[str, bool]:
        return {"deleted": state.apis.delete(connector_id)}

    @app.post("/api/connectors/{connector_id}/call")
    def call_connector(connector_id: str, method: str = "GET", path: str = "") -> dict[str, Any]:
        try:
            return state.apis.call(connector_id, method=method, path=path)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # --- Memory ---
    @app.get("/api/memories")
    def get_memories(q: str | None = None, scope: str | None = None) -> dict[str, Any]:
        if q:
            return {"memories": state.memory.search_memories(q, limit=20)}
        return {"memories": state.memory.list_memories(scope=scope)}

    @app.post("/api/memories")
    def add_memory(body: MemoryCreateBody, user: dict[str, Any] | None = Depends(optional_user)) -> dict[str, Any]:
        return {"memory": state.memory.save_memory(**body.model_dump(), user_id=user["id"] if user else None)}

    @app.put("/api/memories/{memory_id}")
    def edit_memory(memory_id: str, body: MemoryUpdateBody) -> dict[str, Any]:
        updated = state.memory.update_memory(memory_id, content=body.content, tags=body.tags)
        if updated is None:
            raise HTTPException(status_code=404, detail="Memory not found.")
        return {"memory": updated}

    @app.delete("/api/memories/{memory_id}")
    def remove_memory(memory_id: str) -> dict[str, bool]:
        return {"deleted": state.memory.delete_memory(memory_id)}

    # --- Files & Data Intelligence ---
    @app.post("/api/files/upload")
    async def upload_file(file: UploadFile = File(...), user: dict[str, Any] | None = Depends(optional_user)) -> dict[str, Any]:
        content = await file.read()
        try:
            ext = validate_upload_file(file.filename or "", len(content), max_mb=state.settings.max_upload_mb)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        fid = str(uuid.uuid4())
        state.settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        stored = state.settings.uploads_dir / f"{fid}{ext}"
        stored.write_bytes(content)
        extracted, status = extract_document_text(stored)
        state.db.execute(
            """
            INSERT INTO uploaded_files
            (id, user_id, filename, content_type, size_bytes, stored_path, extracted_chars, extracted_preview, extraction_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                user["id"] if user else None,
                Path(file.filename or "upload").name,
                file.content_type,
                len(content),
                str(stored),
                len(extracted),
                extracted[:1000],
                status,
                utc_now(),
            ),
        )
        return {
            "file_id": fid,
            "filename": Path(file.filename or "upload").name,
            "size_bytes": len(content),
            "extraction_status": status,
            "extracted_chars": len(extracted),
            "preview": extracted[:600],
        }

    @app.post("/api/files/{file_id}/analyze-csv")
    def analyze_file_csv(file_id: str) -> dict[str, Any]:
        row = state.db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", (file_id,))
        if not row:
            raise HTTPException(status_code=404, detail="File not found.")
        p = Path(str(row["stored_path"]))
        if p.suffix.lower() != ".csv":
            raise HTTPException(status_code=400, detail="File is not a CSV.")
        return analyze_csv_data(p, chart_out_dir=state.settings.charts_dir)

    @app.get("/api/charts/{filename}")
    def get_chart(filename: str) -> FileResponse:
        safe = Path(filename).name
        target = state.settings.charts_dir / safe
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Chart not found.")
        return FileResponse(target, media_type="image/png")

    # --- Workflows ---
    @app.get("/api/workflows")
    def list_workflows() -> dict[str, Any]:
        return {"workflows": state.workflows.list_all(), "executions": state.workflows.list_executions()}

    @app.post("/api/workflows")
    def create_workflow(body: WorkflowBody, user: dict[str, Any] | None = Depends(optional_user)) -> dict[str, Any]:
        return {"workflow": state.workflows.create(**body.model_dump(), user_id=user["id"] if user else None)}

    @app.post("/api/workflows/{workflow_id}/execute")
    def execute_workflow(workflow_id: str, body: WorkflowRunBody, user: dict[str, Any] | None = Depends(optional_user)) -> dict[str, Any]:
        try:
            return state.workflows.execute(
                workflow_id,
                approved=body.approved,
                approved_by=(user["email"] if user else "local_user") if body.approved else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/workflows/{workflow_id}")
    def delete_workflow(workflow_id: str) -> dict[str, bool]:
        return {"deleted": state.workflows.delete(workflow_id)}

    # --- Existing Marketing Budget Optimization Agent Bridge ---
    @app.post("/api/marketing/run")
    def marketing_run() -> dict[str, Any]:
        return run_marketing_optimizer_tool(state.settings)

    # --- Real SQLite-Aggregated Analytics (NO hardcoded demo metrics) ---
    @app.get("/api/analytics")
    def analytics() -> dict[str, Any]:
        task_counts = state.db.fetch_one(
            """
            SELECT
                COUNT(*) AS total_tasks,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_tasks,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_tasks,
                AVG(CASE WHEN duration_ms > 0 THEN duration_ms END) AS avg_task_ms
            FROM tasks
            """
        ) or {}
        usage_totals = state.db.fetch_one(
            """
            SELECT
                COUNT(*) AS llm_calls,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COALESCE(SUM(estimated_cost_usd), 0.0) AS total_cost_usd,
                AVG(latency_ms) AS avg_llm_ms,
                SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failed_llm_calls
            FROM usage_metrics
            """
        ) or {}
        by_model = state.db.fetch_all(
            """
            SELECT provider, model, COUNT(*) AS calls,
                   COALESCE(SUM(total_tokens), 0) AS tokens,
                   COALESCE(SUM(estimated_cost_usd), 0.0) AS cost_usd,
                   AVG(latency_ms) AS avg_latency_ms
            FROM usage_metrics
            GROUP BY provider, model
            ORDER BY calls DESC
            """
        )
        total_t = int(task_counts.get("total_tasks") or 0)
        comp_t = int(task_counts.get("completed_tasks") or 0)
        return {
            "total_requests": total_t,
            "completed_tasks": comp_t,
            "failed_operations": int(task_counts.get("failed_tasks") or 0) + int(usage_totals.get("failed_llm_calls") or 0),
            "agent_success_rate": round((comp_t / total_t) * 100.0, 2) if total_t > 0 else 0.0,
            "avg_response_time_ms": round(float(task_counts.get("avg_task_ms") or 0.0), 2),
            "llm_calls": int(usage_totals.get("llm_calls") or 0),
            "total_tokens": int(usage_totals.get("total_tokens") or 0),
            "estimated_cost_usd": round(float(usage_totals.get("total_cost_usd") or 0.0), 6),
            "avg_llm_latency_ms": round(float(usage_totals.get("avg_llm_ms") or 0.0), 2),
            "model_usage": by_model,
            "connector_count": len(state.apis.list_public()),
            "memory_count": len(state.memory.list_memories()),
        }

    return app


app = create_app()
