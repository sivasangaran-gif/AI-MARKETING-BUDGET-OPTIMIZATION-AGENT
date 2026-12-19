"""Automated tests for SUPER WEB FastAPI backend (mocked/offline safe)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import BackendSettings
from backend.main import create_app
from backend.security.ssrf import UnsafeURLError, validate_safe_url


def _make_client(tmp_path: Path) -> TestClient:
    settings = BackendSettings(
        project_root=tmp_path,
        db_path=tmp_path / "test_superweb.sqlite",
        uploads_dir=tmp_path / "uploads",
        charts_dir=tmp_path / "charts",
        secret_key="test-secret-key-only",
        cors_origins=["http://localhost:3000"],
        rate_limit_per_min=500,
        max_upload_mb=5,
        max_agent_iterations=8,
        task_timeout_seconds=30,
        llm_timeout_seconds=5,
        llm_max_retries=0,
        default_llm_provider="off",
        gemini_api_key=None,
        gemini_model="gemini-2.5-flash",
        openai_api_key=None,
        openai_model="gpt-4o-mini",
        openai_compat_base_url=None,
        openai_compat_api_key=None,
        openai_compat_model=None,
        ollama_host="http://127.0.0.1:19999",
        ollama_model="none",
        session_ttl_hours=24,
    )
    app = create_app(settings)
    return TestClient(app)


def test_ssrf_protection_blocks_private_and_metadata_urls() -> None:
    bad_urls = [
        "http://localhost/admin",
        "http://127.0.0.1:8000/api/health",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/internal",
        "file:///etc/passwd",
        "http://service.internal/",
    ]
    for url in bad_urls:
        try:
            validate_safe_url(url, resolve_dns=False)
            assert False, f"Expected UnsafeURLError for {url}"
        except UnsafeURLError:
            pass


def test_health_models_and_honest_not_configured(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        h = client.get("/api/health").json()
        assert h["status"] == "ok"
        assert h["providers"]["gemini_configured"] is False
        models = client.get("/api/models").json()["models"]
        assert any(m["provider"] == "gemini" for m in models)
        assert any(m["provider"] == "deterministic" for m in models)
        gh = client.post("/api/models/gemini/health").json()
        assert gh["status"] == "not_configured"


def test_auth_register_login_me_logout(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        r = client.post("/api/auth/register", json={"email": "dev@example.com", "display_name": "Dev", "password": "StrongPassword123!"})
        assert r.status_code == 200
        token = r.json()["token"]

        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        assert me["authenticated"] is True
        assert me["user"]["email"] == "dev@example.com"

        bad = client.post("/api/auth/login", json={"email": "dev@example.com", "password": "wrong"})
        assert bad.status_code == 401

        client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        me2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        assert me2["authenticated"] is False


def test_memory_crud_and_tfidf_search(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        m1 = client.post("/api/memories", json={"content": "Marketing budget uses deterministic greedy and bundle solver.", "tags": ["optimizer"]}).json()["memory"]
        client.post("/api/memories", json={"content": "Next.js frontend uses light glassmorphism palette.", "tags": ["ui"]})
        hits = client.get("/api/memories", params={"q": "budget bundle optimizer"}).json()["memories"]
        assert len(hits) >= 1
        assert hits[0]["id"] == m1["id"]

        upd = client.put(f"/api/memories/{m1['id']}", json={"content": "Updated optimizer rule."}).json()["memory"]
        assert "Updated" in upd["content"]
        assert client.delete(f"/api/memories/{m1['id']}").json()["deleted"] is True


def test_connectors_ssrf_and_masking(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        bad = client.post("/api/connectors", json={"name": "evil", "base_url": "http://127.0.0.1:8080"})
        assert bad.status_code == 400
        ok = client.post(
            "/api/connectors",
            json={
                "name": "ExampleAPI",
                "base_url": "https://api.example.com",
                "auth_type": "bearer",
                "auth_env_var": "MY_FAKE_TOKEN_ENV",
                "allowed_methods": "GET",
            },
        )
        assert ok.status_code == 200
        conn = ok.json()["connector"]
        assert conn["auth_configured"] is False
        assert "auth_env_var" not in conn  # never leaks secret env var names
        assert client.delete(f"/api/connectors/{conn['id']}").json()["deleted"] is True


def test_workflow_requires_explicit_approval(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        wf = client.post(
            "/api/workflows",
            json={
                "name": "Deploy Report",
                "requires_approval": True,
                "steps": [{"agent": "ResearchAgent", "action": "gather"}],
            },
        ).json()["workflow"]
        r1 = client.post(f"/api/workflows/{wf['id']}/execute", json={"approved": False}).json()
        assert r1["status"] == "awaiting_approval"
        r2 = client.post(f"/api/workflows/{wf['id']}/execute", json={"approved": True}).json()
        assert r2["status"] == "completed"


def test_file_upload_validation_and_csv_analysis(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        bad = client.post("/api/files/upload", files={"file": ("malware.exe", b"MZ", "application/octet-stream")})
        assert bad.status_code == 400

        csv_bytes = b"campaign,spend,outcomes\nA,100,10\nB,200,25\nC,150,15\n"
        up = client.post("/api/files/upload", files={"file": ("metrics.csv", csv_bytes, "text/csv")})
        assert up.status_code == 200
        fid = up.json()["file_id"]
        analysis = client.post(f"/api/files/{fid}/analyze-csv").json()
        assert analysis["rows"] == 3
        assert analysis["numeric_summary"]["spend"]["sum"] == 450.0
        assert analysis["chart_filename"] is not None
        img = client.get(f"/api/charts/{analysis['chart_filename']}")
        assert img.status_code == 200


def test_orchestrator_task_marketing_bridge_and_analytics(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        created = client.post(
            "/api/tasks",
            json={"prompt": "Optimize my marketing budget using the HackerRank dataset", "preferred_model": "deterministic:offline"},
        ).json()
        tid = created["task_id"]

        # Poll briefly until background task finishes (deterministic offline is <100ms).
        import time

        task_data = None
        for _ in range(40):
            resp = client.get(f"/api/tasks/{tid}").json()
            if resp["task"]["status"] in {"completed", "failed"}:
                task_data = resp
                break
            time.sleep(0.05)

        assert task_data is not None
        assert task_data["task"]["status"] == "completed"
        assert "BLOCKED" in (task_data["task"]["result_text"] or "")
        agent_names = [a["agent_name"] for a in task_data["agent_executions"]]
        assert "PlannerAgent" in agent_names
        assert "DataAnalysisAgent" in agent_names
        assert "VerificationAgent" in agent_names
        assert "ResponseAgent" in agent_names

        analytics = client.get("/api/analytics").json()
        assert analytics["total_requests"] == 1
        assert analytics["completed_tasks"] == 1
        assert analytics["agent_success_rate"] == 100.0


def test_tool_discovery_and_sandbox_security(tmp_path: Path) -> None:
    from backend.tools.workspace import SandboxedWorkspace, SandboxSecurityError

    ws = SandboxedWorkspace(tmp_path / "agent_workspace")
    ws.write_file("demo_proj", "hello.py", "def greet(): return 'hi'\n")
    assert ws.read_file("demo_proj", "hello.py") == "def greet(): return 'hi'\n"

    # Block path traversal and disallowed extensions
    for bad in ("../escape.py", "/etc/passwd", "evil.exe", "C:/Windows/win.ini"):
        try:
            ws.write_file("demo_proj", bad, "nope")
            assert False, f"Expected SandboxSecurityError for {bad}"
        except SandboxSecurityError:
            pass

    with _make_client(tmp_path) as client:
        tools_res = client.get("/api/tools").json()
        assert tools_res["total"] >= 10
        names = {t["name"] for t in tools_res["tools"]}
        assert "workspace_fs" in names
        assert "pytest_runner" in names
        assert "database_inspector" in names
        assert "api_connectors" in names

        # Bad traversal via API endpoint rejected with 400
        bad_api = client.get("/api/workspace/demo_proj/file", params={"path": "../secret.py"})
        assert bad_api.status_code == 400


def test_autonomous_coding_agent_creates_and_runs_pytest(tmp_path: Path) -> None:
    import time

    with _make_client(tmp_path) as client:
        created = client.post(
            "/api/tasks",
            json={
                "prompt": "Create a small Python calculator project with pytest tests and run pytest.",
                "preferred_model": "deterministic:offline",
            },
        ).json()
        tid = created["task_id"]
        task_data = None
        for _ in range(80):
            resp = client.get(f"/api/tasks/{tid}").json()
            if resp["task"]["status"] in {"completed", "failed"}:
                task_data = resp
                break
            time.sleep(0.1)

        assert task_data is not None
        assert task_data["task"]["status"] == "completed"
        arts = task_data["task"]["artifacts"]
        assert len(arts["discovered_tools"]) >= 10
        assert len(arts["files_changed"]) >= 2
        assert len(arts["test_results"]) >= 1
        assert arts["test_results"][-1]["passed"] is True
        assert arts["test_results"][-1]["exit_code"] == 0
        assert task_data["task"]["verification"]["passed"] is True

        # Verify files actually exist on disk and are readable via API.
        proj = arts["project_name"]
        files_api = client.get(f"/api/workspace/{proj}/files").json()
        assert "calculator.py" in files_api["files"]
        assert "test_calculator.py" in files_api["files"]

