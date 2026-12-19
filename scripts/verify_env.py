"""Phase 1 environment verification script.

Verifies Python 3.11+, project layout, infrastructure modules (config,
logging, exceptions), syntax compilation, SQLite stdlib support, dataset
presence status, and installed status of planned dependencies.
"""

from __future__ import annotations

import importlib.metadata
import py_compile
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

REQUIRED_DIRS = (
    "code",
    "code/evaluation",
    "code/tests",
    "dataset",
    "media",
    "output",
    "logs",
    "scripts",
)

REQUIRED_FILES = (
    ".python-version",
    ".gitignore",
    ".env.example",
    "pyproject.toml",
    "requirements.txt",
    "README.md",
    "FINAL_AUDIT.md",
    "code/__init__.py",
    "code/config.py",
    "code/exceptions.py",
    "code/logging_config.py",
    "code/models.py",
    "code/ab_testing.py",
    "code/main.py",
    "code/agent.py",
    "code/data_retrieval.py",
    "code/performance_engine.py",
    "code/optimizer.py",
    "code/creative_analyzer.py",
    "code/llm_client.py",
    "code/demo.py",
    "code/evaluation/__init__.py",
    "code/evaluation/main.py",
    "code/evaluation/independent_audit.py",
    "code/tests/__init__.py",
    "code/tests/test_data_and_performance.py",
    "code/tests/test_optimizer.py",
    "code/tests/test_demo_ab.py",
    "code/tests/test_hybrid_llm.py",
)

PLANNED_PACKAGES = (
    "pandas",
    "numpy",
    "pydantic",
    "python-dotenv",
    "httpx",
    "Pillow",
    "opencv-python",
    "matplotlib",
    "google-genai",
    "openai",
    "ollama",
    "pytest",
)


def check_python_version() -> bool:
    version = sys.version_info
    ok = (version.major, version.minor) >= (3, 11)
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] Python version: {sys.version.split()[0]} ({sys.executable})")
    return ok


def check_sqlite() -> bool:
    try:
        print(f"[PASS] SQLite stdlib version: {sqlite3.sqlite_version}")
        return True
    except Exception as exc:
        print(f"[FAIL] SQLite stdlib unavailable: {exc}")
        return False


def check_layout() -> bool:
    ok = True
    missing_dirs = [d for d in REQUIRED_DIRS if not (PROJECT_ROOT / d).is_dir()]
    missing_files = [f for f in REQUIRED_FILES if not (PROJECT_ROOT / f).is_file()]
    if missing_dirs:
        print(f"[FAIL] Missing directories: {missing_dirs}")
        ok = False
    if missing_files:
        print(f"[FAIL] Missing files: {missing_files}")
        ok = False
    if ok:
        print(
            f"[PASS] Project layout verified: "
            f"{len(REQUIRED_DIRS)} directories, {len(REQUIRED_FILES)} files present"
        )
    return ok


def check_compile_all() -> bool:
    py_files = sorted(
        p for p in PROJECT_ROOT.rglob("*.py") if ".venv" not in p.parts and "__pycache__" not in p.parts
    )
    errors: list[str] = []
    for path in py_files:
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{path.relative_to(PROJECT_ROOT)}: {exc}")
    if errors:
        print("[FAIL] Syntax compilation errors:")
        for err in errors:
            print(f"       - {err}")
        return False
    print(f"[PASS] Syntax check passed for {len(py_files)} Python files")
    return True


def check_infrastructure() -> bool:
    try:
        from code.config import load_settings
        from code.exceptions import ConfigurationError
        from code.logging_config import configure_logging, error_boundary, get_logger

        settings = load_settings()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            configure_logging(
                level="DEBUG",
                log_dir=tmp_path,
                log_file="verify.log",
                json_output=False,
            )
            logger = get_logger("verify_env")
            logger.info("Phase 1 logging check succeeded.")
            try:
                with error_boundary("verify_boundary", logger):
                    raise ConfigurationError("sample check", context={"check": True})
            except ConfigurationError as exc:
                assert exc.code == "CONFIG_ERROR"
                assert exc.to_dict()["context"] == {"check": True}
            log_file = tmp_path / "verify.log"
            assert log_file.is_file() and log_file.stat().st_size > 0
            # Reconfigure without file handler so temp dir can be removed cleanly on Windows.
            configure_logging(level="INFO", log_dir=None, log_file=None, json_output=False)

        print(
            f"[PASS] Infrastructure verified: config (llm_provider={settings.llm_provider}, "
            f"log_level={settings.log_level}), logging, and exceptions"
        )
        return True
    except Exception as exc:
        print(f"[FAIL] Infrastructure check failed: {exc}")
        return False


def check_dataset_status() -> None:
    dataset_dir = PROJECT_ROOT / "dataset"
    entries = [p for p in dataset_dir.iterdir() if p.name != ".gitkeep"]
    if not entries:
        print(
            "[WARN] dataset/ is empty (expected in Phase 1). "
            "Official challenge compatibility is NOT verified until original data and rules are restored."
        )
    else:
        print(f"[INFO] dataset/ contains {len(entries)} item(s).")


def check_planned_packages() -> None:
    installed: list[str] = []
    missing: list[str] = []
    for pkg in PLANNED_PACKAGES:
        try:
            ver = importlib.metadata.version(pkg)
            installed.append(f"{pkg}=={ver}")
        except importlib.metadata.PackageNotFoundError:
            missing.append(pkg)
    print(f"[INFO] Installed planned packages ({len(installed)}/{len(PLANNED_PACKAGES)}): "
          f"{', '.join(installed) if installed else 'none'}")
    if missing:
        print(f"[INFO] Not yet installed: {', '.join(missing)}")


def main() -> int:
    print("=== HackerRank Orchestrate Marketing Optimizer - Phase 1 Verification ===")
    checks = [
        check_python_version(),
        check_sqlite(),
        check_layout(),
        check_compile_all(),
        check_infrastructure(),
    ]
    check_dataset_status()
    check_planned_packages()

    if all(checks):
        print("=== RESULT: PHASE 1 VERIFICATION PASSED ===")
        return 0
    print("=== RESULT: PHASE 1 VERIFICATION FAILED ===")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
