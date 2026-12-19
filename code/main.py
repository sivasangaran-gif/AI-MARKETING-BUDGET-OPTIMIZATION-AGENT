"""CLI entrypoint for the Marketing Budget Optimization Agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agent import MarketingOptimizationAgent
from .config import load_settings
from .data_retrieval import discover_dataset_files
from .exceptions import AppError
from .logging_config import configure_logging, get_logger, install_exception_hook

logger = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the Marketing Budget Optimization Agent pipeline."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help="Directory containing marketing_requests.csv and SQLite DB (defaults to DATASET_DIR).",
    )
    parser.add_argument(
        "--requests-csv",
        type=Path,
        default=None,
        help="Explicit path to marketing requests CSV.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Explicit path to source SQLite database.",
    )
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=None,
        help="Destination path for output.csv (defaults to OUTPUT_CSV_PATH).",
    )
    parser.add_argument(
        "--mode",
        choices=("hybrid", "greedy", "bundle"),
        default="hybrid",
        help="Budget optimization mode.",
    )
    parser.add_argument(
        "--scene-catalog",
        type=Path,
        default=None,
        help="Optional path to a hand-tagged JSON scene catalog.",
    )
    parser.add_argument(
        "--source-label",
        default="unspecified",
        help="Label identifying data origin (e.g., 'development_synthetic' or 'official_challenge').",
    )
    parser.add_argument(
        "--test-gemini",
        action="store_true",
        help="Run a standalone Gemini API connection smoke test without requiring any dataset.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    configure_logging(
        level=settings.log_level,
        log_dir=settings.log_dir,
        log_file=settings.log_file,
        json_output=settings.log_json,
    )
    install_exception_hook(logger)

    if args.test_gemini:
        import json
        from .llm_client import test_gemini_connection

        res = test_gemini_connection(settings)
        print(json.dumps(res, indent=2))
        return 0 if res["status"] == "CONNECTED" else (2 if res["status"] == "NOT_CONFIGURED" else 1)

    dataset_dir = args.dataset_dir or settings.dataset_dir
    discovered_csv, discovered_db = discover_dataset_files(dataset_dir)
    requests_csv = args.requests_csv or discovered_csv
    db_path = args.db_path or discovered_db
    output_csv = args.output_csv or settings.output_csv_path

    if requests_csv is None or db_path is None:
        print(
            "STATUS: BLOCKED — Official dataset files were not found.\n"
            f"Searched dataset directory: {dataset_dir}\n"
            f"Found CSV: {requests_csv}\n"
            f"Found SQLite DB: {db_path}\n"
            "No synthetic output.csv was generated. Place verified source files in dataset/ "
            "or pass --requests-csv and --db-path explicitly.",
            file=sys.stderr,
        )
        return 2

    try:
        agent = MarketingOptimizationAgent(
            settings,
            scene_catalog_path=args.scene_catalog,
            optimization_mode=args.mode,
        )
        reports, warnings = agent.run_batch(
            requests_csv=requests_csv,
            db_path=db_path,
            output_csv=output_csv,
            data_source_label=args.source_label,
        )
        print(f"Processed {len(reports)} campaign request(s) -> {output_csv}")
        for w in warnings:
            print(f"[WARN] {w}")
        return 0
    except AppError as exc:
        logger.error("Agent execution failed: %s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
