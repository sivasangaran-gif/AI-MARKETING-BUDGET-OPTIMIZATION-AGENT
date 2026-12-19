from pathlib import Path
from fastapi.testclient import TestClient
from app import create_education_app


def test_smart_education_full_flow(tmp_path: Path) -> None:
    app = create_education_app(tmp_path / "edu.sqlite")
    with TestClient(app) as client:
        # Unauthenticated blocked
        assert client.get("/api/dashboard").status_code == 401

        reg = client.post("/api/auth/register", json={"email": "student@edu.test", "name": "Priya", "password": "SecurePassword123!"})
        assert reg.status_code == 200
        tok = reg.json()["token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        t = client.post("/api/tasks", json={"title": "Linear Algebra Eigenvalues", "subject": "Math", "due_date": "2026-12-22", "estimated_hours": 4.0}, headers=hdr)
        assert t.status_code == 200
        assert len(t.json()["breakdown"]) == 3
        tid = t.json()["id"]

        n = client.post("/api/notes", json={"title": "Eigenvalues", "subject": "Math", "content": "Av = lambda v. Eigenvalues reveal matrix scaling factors. Eigenvectors keep direction."}, headers=hdr)
        assert n.status_code == 200
        assert "Av = lambda v" in n.json()["summary"]

        assert client.post(f"/api/tasks/{tid}/complete", headers=hdr).json()["completed"] is True

        dash = client.get("/api/dashboard", headers=hdr).json()
        assert dash["analytics"]["total_tasks"] == 1
        assert dash["analytics"]["completed_tasks"] == 1
        assert dash["analytics"]["completion_rate_pct"] == 100.0
        assert len(dash["reminders"]) == 1
