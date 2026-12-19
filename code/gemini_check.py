"""Standalone CLI to test live Google Gemini API connectivity without any dataset."""

from __future__ import annotations

import json
import sys

from .config import load_settings
from .llm_client import test_gemini_connection
from .logging_config import configure_logging


def main() -> int:
    settings = load_settings()
    configure_logging(level=settings.log_level, log_dir=None, log_file=None)
    result = test_gemini_connection(settings)
    print(json.dumps(result, indent=2))
    status = result.get("status")
    if status == "CONNECTED":
        return 0
    if status == "NOT_CONFIGURED":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
