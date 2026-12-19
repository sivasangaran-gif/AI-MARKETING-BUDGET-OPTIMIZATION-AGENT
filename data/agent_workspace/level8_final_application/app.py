"""Level 8 — AI Life Command Center Backend (FastAPI + SQLite + Auth + Projects/Tasks/Schedule/Reports)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

DB_DEFAULT = Path(__file__).resolve().parent / "life_command_center.sqlite"


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


def _verify_pw(pw: str, stored: str) -> bool:
    try:
        _, sh, hh = stored.split("$", 2)
        return hmac.compare_digest(hashlib.scrypt(pw.encode(), salt=bytes.fromhex(sh), n=2**14, r=8, p=1), bytes.fromhex(hh))
    except Exception:
        return False


def _tok_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


class AuthBody(BaseModel):
    email: str
    password: str = Field(..., min_length=8)
    name: str = ""


class ProjectBody(BaseModel):
    name: str
    description: str = ""


class LifeTaskBody(BaseModel):
    title: str
    project_id: str | None = None
    priority: str = "medium"
    due_date: str | None = None
    estimated_minutes: int = 30


class DocAnalyzeBody(BaseModel):
    title: str
    content: str


def create_life_app(db_path: Path = DB_DEFAULT) -> FastAPI:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init = sqlite3.connect(str(db_path))
    init.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT, pw_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (tok_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, project_id TEXT, title TEXT NOT NULL, priority TEXT, due_date TEXT, estimated_minutes INTEGER, done INTEGER DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL, word_count INTEGER, summary TEXT, created_at TEXT NOT NULL);
        """
    )
    init.commit()
    init.close()

    app = FastAPI(title="AI Life Command Center (Level 8)", version="1.0.0")

    def _conn() -> sqlite3.Connection:
        c = sqlite3.connect(str(db_path), timeout=10.0)
        c.row_factory = sqlite3.Row
        return c

    def _user(authorization: str | None) -> dict[str, Any]:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Auth required.")
        tok = authorization[7:].strip()
        with _conn() as c:
            row = c.execute(
                "SELECT u.id, u.email, u.name FROM sessions s JOIN users u ON s.user_id = u.id WHERE s.tok_hash = ?",
                (_tok_hash(tok),),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid session.")
        return dict(row)

    @app.post("/api/auth/register")
    def register(body: AuthBody) -> dict[str, Any]:
        uid, tok = str(uuid.uuid4()), secrets.token_urlsafe(32)
        exp = (datetime.now(tz=timezone.utc) + timedelta(hours=48)).isoformat()
        with _conn() as c:
            c.execute("INSERT INTO users (id, email, name, pw_hash, created_at) VALUES (?, ?, ?, ?, ?)", (uid, body.email.lower(), body.name or body.email.split("@")[0], _hash_pw(body.password), _now()))
            c.execute("INSERT INTO sessions (tok_hash, user_id, expires_at) VALUES (?, ?, ?)", (_tok_hash(tok), uid, exp))
        return {"user": {"id": uid, "email": body.email.lower()}, "token": tok}

    @app.post("/api/projects")
    def create_project(body: ProjectBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        pid = str(uuid.uuid4())
        with _conn() as c:
            c.execute("INSERT INTO projects (id, user_id, name, description, created_at) VALUES (?, ?, ?, ?, ?)", (pid, u["id"], body.name, body.description, _now()))
        return {"id": pid, "name": body.name}

    @app.post("/api/tasks")
    def create_task(body: LifeTaskBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        tid = str(uuid.uuid4())
        with _conn() as c:
            c.execute(
                "INSERT INTO tasks (id, user_id, project_id, title, priority, due_date, estimated_minutes, done, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (tid, u["id"], body.project_id, body.title, body.priority, body.due_date, body.estimated_minutes, _now()),
            )
        return {"id": tid, "title": body.title}

    @app.post("/api/tasks/{tid}/complete")
    def complete_task(tid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        with _conn() as c:
            cur = c.execute("UPDATE tasks SET done = 1 WHERE id = ? AND user_id = ?", (tid, u["id"]))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Task not found.")
        return {"id": tid, "done": True}

    @app.post("/api/documents/analyze")
    def analyze_doc(body: DocAnalyzeBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        words = body.content.split()
        sents = [s.strip() for s in body.content.split(".") if s.strip()]
        summary = ". ".join(sents[:2]) + ("." if sents else "")
        did = str(uuid.uuid4())
        with _conn() as c:
            c.execute("INSERT INTO documents (id, user_id, title, word_count, summary, created_at) VALUES (?, ?, ?, ?, ?, ?)", (did, u["id"], body.title, len(words), summary, _now()))
        return {"id": did, "word_count": len(words), "summary": summary}

    @app.get("/api/schedule")
    def smart_schedule(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        prio_rank = {"high": 0, "medium": 1, "low": 2}
        with _conn() as c:
            open_tasks = [dict(r) for r in c.execute("SELECT * FROM tasks WHERE user_id = ? AND done = 0", (u["id"],)).fetchall()]
        open_tasks.sort(key=lambda t: (prio_rank.get(str(t["priority"]).lower(), 1), str(t["due_date"] or "9999")))
        return {"recommended_order": open_tasks, "total_estimated_minutes": sum(int(t["estimated_minutes"] or 0) for t in open_tasks)}

    @app.get("/api/report")
    def productivity_report(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        u = _user(authorization)
        with _conn() as c:
            total = int(c.execute("SELECT COUNT(*) FROM tasks WHERE user_id = ?", (u["id"],)).fetchone()[0])
            done = int(c.execute("SELECT COUNT(*) FROM tasks WHERE user_id = ? AND done = 1", (u["id"],)).fetchone()[0])
            projects = int(c.execute("SELECT COUNT(*) FROM projects WHERE user_id = ?", (u["id"],)).fetchone()[0])
            docs = int(c.execute("SELECT COUNT(*) FROM documents WHERE user_id = ?", (u["id"],)).fetchone()[0])
        return {
            "user": u["email"],
            "projects": projects,
            "total_tasks": total,
            "completed_tasks": done,
            "completion_rate_pct": round((done / total) * 100, 1) if total else 0.0,
            "documents_analyzed": docs,
        }

    return app


app = create_life_app()
