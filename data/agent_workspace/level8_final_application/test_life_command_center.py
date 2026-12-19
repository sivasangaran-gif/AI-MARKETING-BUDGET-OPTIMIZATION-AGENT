from pathlib import Path
from fastapi.testclient import TestClient
from app import create_life_app


def test_life_command_center_end_to_end(tmp_path: Path) -> None:
    app = create_life_app(tmp_path / "life.sqlite")
    with TestClient(app) as client:
        assert client.get("/api/report").status_code == 401
        tok = client.post("/api/auth/register", json={"email": "owner@life.test", "name": "Siva", "password": "MyStrongPassword123!"}).json()["token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        proj = client.post("/api/projects", json={"name": "Q1 Goals", "description": "Personal AI roadmap"}, headers=hdr).json()
        t1 = client.post("/api/tasks", json={"title": "Finish ML notes", "project_id": proj["id"], "priority": "low", "estimated_minutes": 45}, headers=hdr).json()
        t2 = client.post("/api/tasks", json={"title": "Prepare pitch deck", "project_id": proj["id"], "priority": "high", "due_date": "2026-12-21", "estimated_minutes": 90}, headers=hdr).json()

        sched = client.get("/api/schedule", headers=hdr).json()
        assert sched["recommended_order"][0]["id"] == t2["id"]  # high priority scheduled first
        assert sched["total_estimated_minutes"] == 135

        doc = client.post("/api/documents/analyze", json={"title": "Weekly Plan", "content": "Ship backend tests. Review security report. Plan next sprint."}, headers=hdr).json()
        assert doc["word_count"] == 9

        assert client.post(f"/api/tasks/{t2['id']}/complete", headers=hdr).json()["done"] is True
        rep = client.get("/api/report", headers=hdr).json()
        assert rep["projects"] == 1
        assert rep["total_tasks"] == 2
        assert rep["completed_tasks"] == 1
        assert rep["completion_rate_pct"] == 50.0
        assert rep["documents_analyzed"] == 1
