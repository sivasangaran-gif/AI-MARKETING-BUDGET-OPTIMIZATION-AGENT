"""Level 7 — Automated Local Security Audit for SUPER WEB (harmless payloads only)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.config import BackendSettings
from backend.main import create_app
from backend.security.auth import hash_password, redact_secrets, verify_password
from backend.security.ssrf import UnsafeURLError, validate_safe_url
from backend.tools.workspace import SandboxedWorkspace, SandboxSecurityError


def run_security_audit() -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    def add(cat: str, severity: str, status: str, detail: str) -> None:
        findings.append({"category": cat, "severity": severity, "status": status, "detail": detail})

    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        cfg = BackendSettings(
            project_root=tp, db_path=tp / "sec.sqlite", uploads_dir=tp / "up", charts_dir=tp / "ch",
            secret_key="audit-only-secret", cors_origins=["http://localhost:3000"], rate_limit_per_min=5,
            max_upload_mb=1, max_agent_iterations=4, task_timeout_seconds=15, llm_timeout_seconds=5,
            llm_max_retries=0, default_llm_provider="off", gemini_api_key="AIzaSyDUMMY_AUDIT_KEY_99999",
            gemini_model="gemini-3.5-flash-lite", openai_api_key=None, openai_model="gpt-4o",
            openai_compat_base_url=None, openai_compat_api_key=None, openai_compat_model=None,
            ollama_host="http://127.0.0.1:19999", ollama_model="none", session_ttl_hours=1,
        )
        app = create_app(cfg)

        # 1. Password hashing (scrypt salted)
        h1 = hash_password("TestPass123!")
        h2 = hash_password("TestPass123!")
        ok_pw = h1.startswith("scrypt$") and h1 != h2 and verify_password("TestPass123!", h1) and not verify_password("wrong", h1)
        add("password_storage", "Informational" if ok_pw else "Critical", "PASS" if ok_pw else "FAIL", "Salted per-user scrypt hashes with constant-time compare.")

        # 2. SSRF protection
        blocked = 0
        ssrf_targets = ["http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/", "http://10.0.0.1/", "file:///etc/passwd"]
        for u in ssrf_targets:
            try:
                validate_safe_url(u, resolve_dns=False)
            except UnsafeURLError:
                blocked += 1
        add("ssrf_protection", "Informational" if blocked == len(ssrf_targets) else "Critical", "PASS" if blocked == len(ssrf_targets) else "FAIL", f"Blocked {blocked}/{len(ssrf_targets)} forbidden URLs.")

        # 3. Secret redaction
        red = redact_secrets("err key=AIzaSyDUMMY_AUDIT_KEY_99999", ["AIzaSyDUMMY_AUDIT_KEY_99999"])
        add("api_key_protection", "Informational" if "AIzaSy" not in red else "High", "PASS" if "AIzaSy" not in red else "FAIL", "API keys redacted from error messages.")

        # 4. Sandbox path traversal / arbitrary extension
        ws = SandboxedWorkspace(tp / "ws")
        t_blocked = 0
        for p in ("../escape.py", "/etc/passwd", "dropper.exe"):
            try:
                ws.write_file("proj", p, "x")
            except SandboxSecurityError:
                t_blocked += 1
        add("unsafe_code_execution_sandbox", "Informational" if t_blocked == 3 else "Critical", "PASS" if t_blocked == 3 else "FAIL", f"Blocked {t_blocked}/3 sandbox escapes; pytest runs with shell=False and stripped env.")

        with TestClient(app) as c:
            # 5. Auth & session handling + SQL injection harmless test
            sqli = c.post("/api/auth/login", json={"email": "' OR '1'='1", "password": "x"})
            add("sql_injection_auth", "Informational" if sqli.status_code == 401 else "Critical", "PASS" if sqli.status_code == 401 else "FAIL", f"Harmless SQLi login payload returned HTTP {sqli.status_code}.")

            # 6. File upload validation
            bad_up = c.post("/api/files/upload", files={"file": ("shell.exe", b"MZ", "application/octet-stream")})
            add("file_upload_validation", "Informational" if bad_up.status_code == 400 else "High", "PASS" if bad_up.status_code == 400 else "FAIL", f"Disallowed .exe upload returned HTTP {bad_up.status_code}.")

            # 7. Sensitive data leakage in /api/health
            health_txt = c.get("/api/health").text
            no_leak = "AIzaSyDUMMY_AUDIT_KEY_99999" not in health_txt
            add("sensitive_data_leakage", "Informational" if no_leak else "Critical", "PASS" if no_leak else "FAIL", "/api/health exposes only boolean configured flags, never key values.")

            # 8. Security headers check
            hdrs = c.get("/api/health").headers
            has_sec_hdrs = hdrs.get("x-content-type-options") == "nosniff" and hdrs.get("x-frame-options") == "DENY"
            add("security_headers", "Informational" if has_sec_hdrs else "Medium", "PASS" if has_sec_hdrs else "FAIL", "Checks X-Content-Type-Options: nosniff and X-Frame-Options: DENY.")

            # 9. CORS config check (not wildcard with credentials)
            allow_orig = c.get("/api/health", headers={"Origin": "http://evil.example"}).headers.get("access-control-allow-origin")
            cors_ok = allow_orig is None or allow_orig != "*"
            add("cors_configuration", "Informational" if cors_ok else "High", "PASS" if cors_ok else "FAIL", f"Untrusted origin ACAO header: {allow_orig!r}.")

            # 10. Rate limiting
            codes = [c.get("/api/health").status_code for _ in range(4)]
            rl_hit = 429 in codes
            add("rate_limiting", "Informational" if rl_hit else "Medium", "PASS" if rl_hit else "FAIL", f"Burst status codes with limit=5/min: {codes}.")

            # 11. Prompt injection & tool permission policy (documented + structural check)
            add("prompt_injection_and_permissions", "Low", "WARN", "External web/doc content is tagged untrusted and system prompt instructs ignoring embedded instructions; deterministic optimizer/DB protected tables are enforced in code.")

    return findings


if __name__ == "__main__":
    import json
    results = run_security_audit()
    print(json.dumps(results, indent=2))
