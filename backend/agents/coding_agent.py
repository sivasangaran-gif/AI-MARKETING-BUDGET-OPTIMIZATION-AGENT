"""Autonomous CodingAgent that creates real sandboxed projects, runs pytest, and repairs failures."""

from __future__ import annotations

import json
import re
from typing import Any

from ..llm.registry import MultiLLMRegistry
from ..tools.workspace import SandboxedWorkspace, SandboxSecurityError, sanitize_slug

FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


def _derive_project_name(prompt: str) -> str:
    low = prompt.lower()
    if "calculator" in low:
        return "python_calculator"
    m = re.search(r"(?:project|app|package|module|script)\s+(?:named|called)\s+([a-zA-Z0-9_-]{2,40})", prompt, re.IGNORECASE)
    if m:
        return sanitize_slug(m.group(1))
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", low) if w not in {"create", "build", "make", "small", "simple", "write", "with", "tests", "pytest", "python", "project", "please", "that", "and", "the", "for"}]
    return sanitize_slug("_".join(words[:3]) or "generated_project")


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = FENCE_RE.sub("", raw.strip()).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(cleaned[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("LLM did not return a valid JSON object.")


def _calculator_offline_files() -> list[dict[str, str]]:
    """Deterministic starter scaffold used ONLY when no live LLM is available."""
    return [
        {
            "path": "calculator.py",
            "content": (
                '"""Basic arithmetic calculator module."""\n\n'
                "def add(a: float, b: float) -> float:\n    return a + b\n\n"
                "def subtract(a: float, b: float) -> float:\n    return a - b\n\n"
                "def multiply(a: float, b: float) -> float:\n    return a * b\n\n"
                "def divide(a: float, b: float) -> float:\n"
                "    if b == 0:\n"
                '        raise ValueError("Cannot divide by zero.")\n'
                "    return a / b\n"
            ),
        },
        {
            "path": "test_calculator.py",
            "content": (
                "import pytest\n"
                "from calculator import add, divide, multiply, subtract\n\n"
                "def test_add() -> None:\n    assert add(2, 3) == 5\n\n"
                "def test_subtract() -> None:\n    assert subtract(10, 4) == 6\n\n"
                "def test_multiply() -> None:\n    assert multiply(3, 7) == 21\n\n"
                "def test_divide() -> None:\n    assert divide(9, 3) == 3\n\n"
                "def test_divide_by_zero() -> None:\n"
                "    with pytest.raises(ValueError):\n"
                "        divide(1, 0)\n"
            ),
        },
        {
            "path": "README.md",
            "content": "# Python Calculator\n\nGenerated offline fallback scaffold inside `data/agent_workspace/python_calculator/`.\n\nRun tests:\n```bash\npytest -v\n```\n",
        },
    ]


class AutonomousCodingAgent:
    """Generates, writes, tests, and iteratively repairs Python projects in a sandbox."""

    def __init__(self, workspace: SandboxedWorkspace, llm: MultiLLMRegistry) -> None:
        self.workspace = workspace
        self.llm = llm

    def execute_project_task(
        self,
        prompt: str,
        *,
        preferred_model: str | None = None,
        task_id: str | None = None,
        max_repair_attempts: int = 2,
    ) -> dict[str, Any]:
        project_name = _derive_project_name(prompt)
        files_changed: list[dict[str, Any]] = []
        test_runs: list[dict[str, Any]] = []
        errors: list[str] = []
        generation_mode = "llm_generated"
        model_used = "deterministic:offline"

        gen_prompt = (
            "You are an autonomous software engineer. Create a clean, complete, runnable Python project "
            "satisfying the user's request below. Include pytest unit tests that import local modules cleanly "
            "when run via `python -m pytest -v --tb=short` from the project directory.\n"
            "Return STRICT JSON ONLY with this exact schema:\n"
            '{"project_name":"snake_case_name","files":[{"path":"relative/path.py","content":"file contents"}]}\n'
            "Rules:\n"
            "- Only relative paths (no leading slash, no `..`).\n"
            "- Include at least one source `.py` file and one `test_*.py` file.\n"
            "- Do NOT use external third-party packages beyond stdlib and pytest.\n\n"
            f"USER REQUEST:\n{prompt}"
        )

        llm_files: list[dict[str, str]] | None = None
        llm_res = self.llm.generate(
            gen_prompt,
            system="Return strict JSON only. No markdown commentary outside JSON.",
            preferred_model=preferred_model,
            task_id=task_id,
        )
        model_used = f"{llm_res.provider}:{llm_res.model}"

        if llm_res.provider != "deterministic":
            try:
                parsed = _extract_json_object(llm_res.text)
                if parsed.get("project_name"):
                    project_name = sanitize_slug(str(parsed["project_name"]))
                raw_files = parsed.get("files")
                if isinstance(raw_files, list) and raw_files:
                    llm_files = [
                        {"path": str(f["path"]), "content": str(f["content"])}
                        for f in raw_files
                        if isinstance(f, dict) and f.get("path") and f.get("content") is not None
                    ]
            except Exception as exc:
                errors.append(f"LLM JSON parse failed ({exc}); falling back to safe scaffold if applicable.")
        else:
            errors.append(llm_res.error_reason or "No live LLM provider available.")

        if llm_files is None:
            if "calculator" in prompt.lower():
                llm_files = _calculator_offline_files()
                generation_mode = "offline_template"
            else:
                return {
                    "status": "blocked",
                    "project_name": project_name,
                    "project_dir": f"data/agent_workspace/{project_name}",
                    "generation_mode": "blocked_no_llm",
                    "model_used": model_used,
                    "files_changed": [],
                    "all_files": self.workspace.list_files(project_name),
                    "test_runs": [],
                    "final_test_result": None,
                    "errors": errors + ["Cannot generate arbitrary custom code without a working LLM provider."],
                }

        # Ensure project dir and write real files inside sandbox.
        self.workspace.ensure_project(project_name)
        for item in llm_files:
            try:
                meta = self.workspace.write_file(project_name, item["path"], item["content"])
                files_changed.append(meta)
            except SandboxSecurityError as exc:
                errors.append(f"Blocked unsafe file '{item['path']}': {exc}")

        # Run real pytest inside sandbox.
        run = self.workspace.run_pytest(project_name)
        test_runs.append(run)

        # Bounded auto-repair loop if tests fail and a live LLM is available.
        repair_attempt = 0
        while not run["passed"] and repair_attempt < max_repair_attempts and llm_res.provider != "deterministic":
            repair_attempt += 1
            current_files = {}
            for rel in self.workspace.list_files(project_name):
                try:
                    current_files[rel] = self.workspace.read_file(project_name, rel)
                except Exception:
                    continue
            repair_prompt = (
                "Fix the failing pytest tests in this Python project. Return STRICT JSON ONLY:\n"
                '{"files":[{"path":"relative/path.py","content":"full updated file content"}]}\n\n'
                f"PYTEST STDOUT:\n{run['stdout'][-3000:]}\n\n"
                f"PYTEST STDERR:\n{run['stderr'][-1500:]}\n\n"
                f"CURRENT FILES:\n{json.dumps(current_files)[:8000]}"
            )
            fix_res = self.llm.generate(
                repair_prompt,
                system="Return strict JSON containing updated files only.",
                preferred_model=preferred_model,
                task_id=task_id,
            )
            if fix_res.provider == "deterministic":
                errors.append("Repair loop stopped: LLM unavailable.")
                break
            try:
                fix_obj = _extract_json_object(fix_res.text)
                for f in fix_obj.get("files", []):
                    if isinstance(f, dict) and f.get("path") and f.get("content") is not None:
                        meta = self.workspace.write_file(project_name, str(f["path"]), str(f["content"]))
                        files_changed.append(meta)
            except Exception as exc:
                errors.append(f"Repair attempt {repair_attempt} parse failed: {exc}")
                break
            run = self.workspace.run_pytest(project_name)
            test_runs.append(run)

        return {
            "status": "completed" if run["passed"] else "failed",
            "project_name": project_name,
            "project_dir": f"data/agent_workspace/{project_name}",
            "generation_mode": generation_mode,
            "model_used": model_used,
            "files_changed": files_changed,
            "all_files": self.workspace.list_files(project_name),
            "test_runs": test_runs,
            "final_test_result": run,
            "repair_attempts": repair_attempt,
            "errors": errors,
        }
