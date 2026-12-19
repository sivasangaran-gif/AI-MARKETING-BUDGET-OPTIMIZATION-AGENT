"""Level 6 — AI-Powered Smart Education Platform Backend (FastAPI + SQLite + scrypt auth)."""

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

DB_DEFAULT = Path(__file__).resolve().parent / "smart_education.sqlite"


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify_pw(pw: str, stored: str) -> bool:
    try:
        _, sh, hh = stored.split("$", 2)
        dk = hashlib.scrypt(pw.encode("utf-8"), salt=bytes.fromhex(sh), n=2**14, r=8, p=1)
        return hmac.compare_digest(dk, bytes.fromhex(hh))
    except Exception:
        return False


def _tok_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode("utf-8")).hexdigest()


class RegisterReq(BaseModel):
    email: str
    name: str
    password: str = Field(..., min_length=8)


class LoginReq(BaseModel):
    email: str
    password: str


class TaskReq(BaseModel):
    title: str
    subject: str = "General"
    due_date: str | None = None
    priority: str = "medium"
    estimated_hours: float = 1.0


class NoteReq(BaseModel):
    title: str
    content: str
    subject: str = "General"


def _breakdown_task(title: str, estimated_hours: float) -> list[dict[str, Any]]:
    hrs = max(0.5, estimated_hours)
    return [
        {"step": 1, "title": f"Review core concepts for '{title}'", "duration_hours": round(hrs * 0.25, 2)},
        {"step": 2, "title": f"Practice worked examples / exercises for '{title}'", "duration_hours": round(hrs * 0.5, 2)},
        {"step": 3, "title": f"Self-quiz & summarize key takeaways for '{title}'", "duration_hours": round(hrs * 0.25, 2)},
    ]


def _summarize_note(content: str) -> str:
    sents = [s.strip() for s in content.replace("\n", " ").split(".") if s.strip()]
    return ". ".join(sents[:2]) + ("." if sents else "")


def create_education_app(db_path: Path = DB_DEFAULT) -> FastAPI:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn_init = sqlite3.connect(str(db_path))
    conn_init.executescript(
        """
        CREATE TABLE IF NOT EXISTS students (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, pw_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (tok_hash TEXT PRIMARY KEY, student_id TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS study_tasks (id TEXT PRIMARY KEY, student_id TEXT NOT NULL, title TEXT NOT NULL, subject TEXT, due_date TEXT, priority TEXT, estimated_hours REAL, completed INTEGER DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, student_id TEXT NOT NULL, title TEXT NOT NULL, subject TEXT, content TEXT NOT NULL, summary TEXT, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reminders (id TEXT PRIMARY KEY, student_id TEXT NOT NULL, message TEXT NOT NULL, remind_at TEXT, created_at TEXT NOT NULL);
        """
    )
    conn_init.commit()
    conn_init.close()

    app = FastAPI(title="Smart Education Platform (Level 6)", version="1.0.0")

    def _conn() -> sqlite3.Connection:
        c = sqlite3.connect(str(db_path), timeout=10.0)
        c.row_factory = sqlite3.Row
        return c

    def _require_student(authorization: str | None) -> dict[str, Any]:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Authentication required.")
        tok = authorization[7:].strip()
        with _conn() as c:
            row = c.execute(
                "SELECT s.id, s.email, s.name FROM sessions se JOIN students s ON se.student_id = s.id WHERE se.tok_hash = ?",
                (_tok_hash(tok),),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=401, detail="Invalid session token.")
        return dict(row)

    @app.post("/api/auth/register")
    def register(body: RegisterReq) -> dict[str, Any]:
        sid = str(uuid.uuid4())
        tok = secrets.token_urlsafe(32)
        exp = (datetime.now(tz=timezone.utc) + timedelta(hours=24)).isoformat()
        try:
            with _conn() as c:
                c.execute(
                    "INSERT INTO students (id, email, name, pw_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (sid, body.email.strip().lower(), body.name.strip(), _hash_pw(body.password), _now()),
                )
                c.execute("INSERT INTO sessions (tok_hash, student_id, expires_at) VALUES (?, ?, ?)", (_tok_hash(tok), sid, exp))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=400, detail="Email already registered.") from exc
        return {"student": {"id": sid, "email": body.email.strip().lower(), "name": body.name.strip()}, "token": tok}

    @app.post("/api/auth/login")
    def login(body: LoginReq) -> dict[str, Any]:
        with _conn() as c:
            row = c.execute("SELECT * FROM students WHERE email = ?", (body.email.strip().lower(),)).fetchone()
            if not row or not _verify_pw(body.password, str(row["pw_hash"])):
                raise HTTPException(status_code=401, detail="Invalid credentials.")
            tok = secrets.token_urlsafe(32)
            exp = (datetime.now(tz=timezone.utc) + timedelta(hours=24)).isoformat()
            c.execute("INSERT INTO sessions (tok_hash, student_id, expires_at) VALUES (?, ?, ?)", (_tok_hash(tok), row["id"], exp))
        return {"student": {"id": row["id"], "email": row["email"], "name": row["name"]}, "token": tok}

    @app.post("/api/tasks")
    def add_task(body: TaskReq, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        st = _require_student(authorization)
        tid = str(uuid.uuid4())
        with _conn() as c:
            c.execute(
                "INSERT INTO study_tasks (id, student_id, title, subject, due_date, priority, estimated_hours, completed, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (tid, st["id"], body.title.strip(), body.subject, body.due_date, body.priority, body.estimated_hours, _now()),
            )
            if body.due_date:
                c.execute(
                    "INSERT INTO reminders (id, student_id, message, remind_at, created_at) VALUES (?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), st["id"], f"Study reminder: {body.title.strip()}", body.due_date, _now()),
                )
        return {"id": tid, "title": body.title.strip(), "breakdown": _breakdown_task(body.title, body.estimated_hours)}

    @app.post("/api/tasks/{task_id}/complete")
    def complete_task(task_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        st = _require_student(authorization)
        with _conn() as c:
            cur = c.execute("UPDATE study_tasks SET completed = 1 WHERE id = ? AND student_id = ?", (task_id, st["id"]))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Task not found.")
        return {"id": task_id, "completed": True}

    @app.post("/api/notes")
    def add_note(body: NoteReq, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        st = _require_student(authorization)
        nid = str(uuid.uuid4())
        summary = _summarize_note(body.content)
        with _conn() as c:
            c.execute(
                "INSERT INTO notes (id, student_id, title, subject, content, summary, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (nid, st["id"], body.title.strip(), body.subject, body.content, summary, _now()),
            )
        return {"id": nid, "title": body.title.strip(), "summary": summary}

    @app.get("/api/dashboard")
    def dashboard(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        st = _require_student(authorization)
        with _conn() as c:
            tasks = [dict(r) for r in c.execute("SELECT * FROM study_tasks WHERE student_id = ? ORDER BY due_date IS NULL, due_date ASC", (st["id"],)).fetchall()]
            notes = [dict(r) for r in c.execute("SELECT * FROM notes WHERE student_id = ? ORDER BY created_at DESC", (st["id"],)).fetchall()]
            reminders = [dict(r) for r in c.execute("SELECT * FROM reminders WHERE student_id = ?", (st["id"],)).fetchall()]
        total = len(tasks)
        done = sum(1 for t in tasks if t["completed"])
        total_hrs = round(sum(float(t["estimated_hours"] or 0) for t in tasks if not t["completed"]), 2)
        return {
            "student": st,
            "tasks": tasks,
            "notes": notes,
            "reminders": reminders,
            "analytics": {
                "total_tasks": total,
                "completed_tasks": done,
                "completion_rate_pct": round((done / total) * 100, 1) if total else 0.0,
                "remaining_study_hours": total_hrs,
                "notes_count": len(notes),
            },
        }

    return app


app = create_education_app()
