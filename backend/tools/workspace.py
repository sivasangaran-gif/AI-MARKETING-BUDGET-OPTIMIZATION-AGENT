"""Sandboxed coding workspace and controlled pytest runner.

Security guarantees:
- All filesystem reads/writes are strictly confined to ``data/agent_workspace/``.
- Path traversal (``..``), drive letters, and symlinks escaping the sandbox are blocked.
- Subprocess execution runs ONLY ``sys.executable -m pytest`` with ``shell=False``,
  fixed timeout, and a sanitized minimal environment (no API keys or secrets).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ALLOWED_CODE_EXTENSIONS = frozenset(
    {".py", ".md", ".txt", ".json", ".csv", ".toml", ".yml", ".yaml", ".ini", ".cfg", ".html", ".css", ".js", ".ts"}
)
SLUG_RE = re.compile(r"[^a-z0-9_-]+")


class SandboxSecurityError(ValueError):
    """Raised when an agent attempts to escape the permitted workspace sandbox."""


def sanitize_slug(name: str, default: str = "project") -> str:
    cleaned = SLUG_RE.sub("_", name.strip().lower()).strip("_-")
    return (cleaned[:48] or default)


class SandboxedWorkspace:
    """Confined directory manager for CodingAgent file and pytest operations."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _safe_project_dir(self, project_name: str) -> Path:
        slug = sanitize_slug(project_name)
        target = (self.root_dir / slug).resolve()
        if not target.is_relative_to(self.root_dir) or target == self.root_dir:
            raise SandboxSecurityError(f"Invalid project path '{project_name}'.")
        return target

    def _safe_file_path(self, project_dir: Path, rel_path: str) -> Path:
        raw = rel_path.strip().replace("\\", "/")
        if not raw or raw.startswith("/") or ":" in raw:
            raise SandboxSecurityError(f"Absolute or invalid path rejected: '{rel_path}'.")
        target = (project_dir / raw).resolve()
        if not target.is_relative_to(project_dir.resolve()):
            raise SandboxSecurityError(f"Path traversal blocked: '{rel_path}'.")
        ext = target.suffix.lower()
        if ext not in ALLOWED_CODE_EXTENSIONS:
            raise SandboxSecurityError(
                f"File extension '{ext}' is not permitted in workspace ({sorted(ALLOWED_CODE_EXTENSIONS)})."
            )
        return target

    def ensure_project(self, project_name: str) -> Path:
        proj = self._safe_project_dir(project_name)
        proj.mkdir(parents=True, exist_ok=True)
        return proj

    def write_file(self, project_name: str, rel_path: str, content: str) -> dict[str, Any]:
        proj = self.ensure_project(project_name)
        target = self._safe_file_path(proj, rel_path)
        existed = target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8")
        if len(data) > 250_000:
            raise SandboxSecurityError(f"File '{rel_path}' exceeds 250 KB sandbox limit.")
        target.write_bytes(data)
        return {
            "project": proj.name,
            "path": target.relative_to(proj).as_posix(),
            "action": "modified" if existed else "created",
            "size_bytes": len(data),
        }

    def read_file(self, project_name: str, rel_path: str) -> str:
        proj = self._safe_project_dir(project_name)
        target = self._safe_file_path(proj, rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: '{rel_path}'")
        return target.read_text(encoding="utf-8", errors="replace")[:50_000]

    def list_projects(self) -> list[dict[str, Any]]:
        if not self.root_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for entry in sorted(self.root_dir.iterdir()):
            if entry.is_dir() and entry.resolve().is_relative_to(self.root_dir):
                files = [
                    p.relative_to(entry).as_posix()
                    for p in sorted(entry.rglob("*"))
                    if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts
                ]
                items.append({"name": entry.name, "file_count": len(files), "files": files})
        return items

    def list_files(self, project_name: str) -> list[str]:
        proj = self._safe_project_dir(project_name)
        if not proj.is_dir():
            return []
        return [
            p.relative_to(proj).as_posix()
            for p in sorted(proj.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts
        ]

    def run_pytest(self, project_name: str, *, timeout_seconds: int = 30) -> dict[str, Any]:
        """Execute pytest strictly inside ``project_name`` with secrets stripped."""
        proj = self._safe_project_dir(project_name)
        if not proj.is_dir():
            return {
                "command": "pytest",
                "exit_code": 2,
                "passed": False,
                "stdout": "",
                "stderr": f"Project directory '{proj.name}' does not exist.",
                "duration_ms": 0.0,
            }

        # Strip API keys and secrets from child process environment.
        safe_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "SYSTEMDRIVE": os.environ.get("SYSTEMDRIVE", "C:"),
            "PROGRAMDATA": os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
            "PYTHONPATH": str(proj),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cmd = [sys.executable, "-m", "pytest", "-v", "--tb=short"]
        start = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(proj),
                env=safe_env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
            )
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return {
                "command": "python -m pytest -v --tb=short",
                "cwd": f"data/agent_workspace/{proj.name}",
                "exit_code": proc.returncode,
                "passed": proc.returncode == 0,
                "stdout": (proc.stdout or "")[-12000:],
                "stderr": (proc.stderr or "")[-6000:],
                "duration_ms": duration_ms,
            }
        except subprocess.TimeoutExpired:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return {
                "command": "python -m pytest -v --tb=short",
                "cwd": f"data/agent_workspace/{proj.name}",
                "exit_code": -1,
                "passed": False,
                "stdout": "",
                "stderr": f"pytest timed out after {timeout_seconds}s.",
                "duration_ms": duration_ms,
            }
