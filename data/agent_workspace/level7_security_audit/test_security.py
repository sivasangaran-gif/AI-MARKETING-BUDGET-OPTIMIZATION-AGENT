from security_audit import run_security_audit


def test_no_critical_or_high_security_failures() -> None:
    findings = run_security_audit()
    bad = [f for f in findings if f["status"] == "FAIL" and f["severity"] in ("Critical", "High", "Medium")]
    assert bad == [], f"Security failures found: {bad}"
